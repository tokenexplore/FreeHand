# 中文导读｜标准库 WebSocket：实现 Responses WebSocket 需要的握手、帧收发、掩码、代理连接和关闭。
# 主流程：解析地址与代理 → 建立 TCP 或 TLS → 校验升级响应 → 收发帧并处理控制消息 → 关闭连接。
# 设计原因：不引入 WebSocket 依赖以维持容器运行时可移植性；客户端帧掩码和分片重组由本模块负责。
"""A WebSocket client for the Responses API's WebSocket mode, standard library only (the runtime runs on Python 3.9
with no packages). Text frames of JSON in both directions; enough of RFC 6455 for that: the handshake, masked client
frames, fragmented server messages, ping and close."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import urllib.parse
import urllib.request
from typing import Any, Callable

# GUID：guid常量，集中定义以保持各处使用一致；此处设为 文本 '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'。
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# HandshakeError：自定义异常类型：让调用方识别并单独处理HandshakeError这一类失败。
class HandshakeError(Exception):
    """The server did not switch protocols: *status* and *body* are its HTTP answer."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 status：操作状态。
    # 参数 body：请求、响应或文档正文。
    # 参数 headers：HTTP 请求或响应头。
    def __init__(self, status: int, body: str, headers: dict[str, str]) -> None:
        # super().__init__：执行init，传入 按变量插值得到的文本。
        super().__init__(f"HTTP {status}")
        # self.status：操作状态；此处设为 status。
        # self.body：请求、响应或文档正文；此处设为 body。
        # self.headers：HTTP 请求或响应头；此处设为 headers。
        self.status, self.body, self.headers = status, body, headers


# Closed：自定义异常类型：让调用方识别并单独处理Closed这一类失败。
class Closed(Exception):
    """The connection ended (a close frame, or the socket went away)."""


# _proxy_for：proxy用于；封装标准库 WebSocket中的这一处理环节。
# 参数 scheme：协议方案。
# 参数 host：目标主机名。
def _proxy_for(scheme: str, host: str) -> str | None:
    """Return an HTTP(S) proxy URL for *host* when configured and not bypassed by NO_PROXY."""
    # 分支条件：host 不成立 或 host 属于 包含 3 项的元组 或 调用 urllib.request.proxy_bypass（host） 得到的结果。
    if not host or host in ("127.0.0.1", "localhost", "::1") or urllib.request.proxy_bypass(host):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # proxies：proxies；此处设为 调用 urllib.request.getproxies 得到的结果。
    proxies = urllib.request.getproxies()
    # http_scheme：HTTP协议方案；此处设为 按 scheme 属于 包含 2 项的元组 选择两个候选值之一。
    http_scheme = "https" if scheme in ("wss", "https") else "http"
    # proxy：proxy；此处设为 从 proxies 读取键 http_scheme，缺失时得到 None 或 从 proxies 读取键 文本 'http'，缺失时得到 None。
    proxy = proxies.get(http_scheme) or proxies.get("http")
    # 将 按 proxy 且 调用 proxy.startswith（('http://', 'htt… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return proxy if proxy and proxy.startswith(("http://", "https://")) else None


# _connect：按目标协议与代理设置建立连接，并让调用方登记套接字以支持取消。
# 参数 host：目标主机名。
# 参数 port：监听或连接端口。
# 参数 scheme：协议方案。
# 参数 timeout：允许等待的最长时间。
# 参数 on_socket：响应套接字。
def _connect(host: str, port: int, scheme: str, timeout: float,
             on_socket: Callable[[socket.socket], Any] | None = None) -> socket.socket:
    # proxy_url：proxyURL；此处设为 调用 _proxy_for（scheme, host） 得到的结果。
    proxy_url = _proxy_for(scheme, host)
    # 分支条件：proxy_url 不成立。
    if not proxy_url:
        # raw：尚未解析或规范化的原始输入；此处设为 调用 socket.create_connection（包含 2 项的元组） 得到的结果。
        raw = socket.create_connection((host, port), timeout=timeout)
        # 分支条件：on_socket 不是同一对象 空值 None。
        if on_socket is not None:
            # on_socket：执行响应套接字，传入 raw。
            on_socket(raw)
        # 将 raw 返回给调用方；本函数到此结束。
        return raw
    # p：当前路径或处理对象；此处设为 调用 urllib.parse.urlparse（proxy_url） 得到的结果。
    p = urllib.parse.urlparse(proxy_url)
    # phost：phost；此处设为 p.hostname 或 文本 ''。
    # pport：pport；此处设为 p.port 或 按 p.scheme 等于 'https' 选择两个候选值之一。
    phost, pport = p.hostname or "", p.port or (443 if p.scheme == "https" else 8080)
    # 更新 raw，采用 调用 socket.create_connection（包含 2 项的元组） 得到的结果。
    raw = socket.create_connection((phost, pport), timeout=timeout)
    # 分支条件：on_socket 不是同一对象 空值 None。
    if on_socket is not None:
        # on_socket：执行响应套接字，传入 raw。
        on_socket(raw)
    # 分支条件：p.scheme 等于 文本 'https'。
    if p.scheme == "https":
        # 更新 raw，采用 调用 ssl.create_default_context().wrap_socket（raw） 得到的结果。
        raw = ssl.create_default_context().wrap_socket(raw, server_hostname=phost)
        # 分支条件：on_socket 不是同一对象 空值 None。
        if on_socket is not None:
            # on_socket：执行响应套接字，传入 raw。
            on_socket(raw)
    # authority：authority；此处设为 按 文本 ':' 属于 host 选择两个候选值之一。
    authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    # req：当前请求；此处设为 包含 2 项的列表。
    req = [f"CONNECT {authority} HTTP/1.1", f"Host: {authority}"]
    # 分支条件：p.username 不是同一对象 空值 None。
    if p.username is not None:
        # creds：凭据；此处设为 调用 f"{urllib.parse.unquote(p.username)}:{urllib.parse.unquote(p.…（文本 'utf-8'）…。
        creds = f"{urllib.parse.unquote(p.username)}:{urllib.parse.unquote(p.password or '')}".encode("utf-8")
        # req.append：追加到集合，留给后续步骤处理。
        req.append("Proxy-Authorization: Basic " + base64.b64encode(creds).decode("ascii"))
    # raw.sendall：确保完整发送字节内容。
    raw.sendall(("\r\n".join(req) + "\r\n\r\n").encode("utf-8"))
    # buf：缓冲区；此处设为 b''。
    buf = b""
    # 循环条件：调用 buf.endswith（b'\r\n\r\n'） 得到的结果 不成立；退出由条件变化、break 或返回控制。
    while not buf.endswith(b"\r\n\r\n"):
        # Read 1 byte at a time so we never consume tunnel payload bytes past the CONNECT header boundary.
        # chunk：本次读到的数据片段；此处设为 调用 raw.recv（1） 得到的结果。
        chunk = raw.recv(1)
        # 分支条件：chunk 不成立。
        if not chunk:
            # raw.close：关闭资源，释放连接或文件句柄。
            raw.close()
            # 抛出 调用 Closed（文本 'the proxy closed during CONNECT'） 得到的结果，让上层按错误路径处理。
            raise Closed("the proxy closed during CONNECT")
        # 更新 buf：buf += chunk；在原有值上应用本次变化。
        buf += chunk
        # 分支条件：计算长度（buf） 大于 65536。
        if len(buf) > 65536:
            # raw.close：关闭资源，释放连接或文件句柄。
            raw.close()
            # 抛出 调用 Closed（文本 'proxy CONNECT response too large'） 得到的结果，让上层按错误路径处理。
            raise Closed("proxy CONNECT response too large")
    # first：首项或首次处理标记；此处设为 把字节解码为文本：buf.split(b'\r\n', 1)[0]（文本 'latin-1'）。
    first = buf.split(b"\r\n", 1)[0].decode("latin-1")
    # parts：拆分后的内容片段；此处设为 按分隔符拆分文本：first。
    parts = first.split()
    # code：状态码、代码文本或错误代号；此处设为 按 len(parts) 大于 1 且 调用 parts[1].isdigit 得到的结果 选择两个候选值之一。
    code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    # 分支条件：code 不等于 200。
    if code != 200:
        # raw.close：关闭资源，释放连接或文件句柄。
        raw.close()
        # 抛出 调用 HandshakeError（code 或 502, first） 得到的结果，让上层按错误路径处理。
        raise HandshakeError(code or 502, first, {})
    # 将 raw 返回给调用方；本函数到此结束。
    return raw


# WebSocket：标准库 WebSocket 连接：负责握手、帧协议与关闭。
class WebSocket:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 url：目标 URL。
    # 参数 headers：HTTP 请求或响应头。
    # 参数 timeout：允许等待的最长时间。
    # 参数 handshake_timeout：handshake超时。
    # 参数 on_socket：响应套接字。
    def __init__(self, url: str, headers: dict[str, str], timeout: float = 1800.0,
                 handshake_timeout: float = 15.0,
                 on_socket: Callable[[socket.socket], Any] | None = None) -> None:
        # u：当前用量或归一化进度；此处设为 调用 urllib.parse.urlparse（url） 得到的结果。
        u = urllib.parse.urlparse(url)
        # secure：secure；此处设为 u.scheme 属于 包含 2 项的元组。
        secure = u.scheme in ("wss", "https")
        # host：目标主机名；此处设为 u.hostname 或 文本 ''。
        # port：监听或连接端口；此处设为 u.port 或 按 secure 选择两个候选值之一。
        host, port = u.hostname or "", u.port or (443 if secure else 80)
        # ht：高度；此处设为 调用 min（timeout, handshake_timeout） 得到的结果。
        ht = min(timeout, handshake_timeout)
        # raw：尚未解析或规范化的原始输入；此处设为 调用 _connect（host, port） 得到的结果。
        raw = _connect(host, port, u.scheme, ht, on_socket=on_socket)
        # self.sock：网络套接字；此处设为 按 secure 选择两个候选值之一。
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if secure else raw
        # 分支条件：secure 且 on_socket 不是同一对象 空值 None。
        if secure and on_socket is not None:
            # on_socket：执行响应套接字，传入 self.sock。
            on_socket(self.sock)
        # self.sock.settimeout：执行settimeout，传入 ht。
        self.sock.settimeout(ht)
        # self._send_lock：协调发送访问的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self._send_lock = threading.Lock()
        # self._buf：缓冲区；此处设为 b''。
        self._buf = b""
        # self.closed：closed；此处设为 假值 False。
        self.closed = False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # key：查找键；此处设为 把字节解码为文本：base64.b64encode(os.urandom(16))。
            key = base64.b64encode(os.urandom(16)).decode()
            # path：文件或资源路径；此处设为 由 (u.path or '/') + (f'?{u.query}' if u.query else '') 计算得到的值。
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            # lines：文本行集合；此处设为 包含 6 项的列表。
            lines = [f"GET {path} HTTP/1.1", f"Host: {u.netloc}", "Upgrade: websocket", "Connection: Upgrade",
                     f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
            # 更新 lines：lines += [f'{k}: {v}' for k, v in headers.items()]；在原有值上应用本次变化。
            # 推导式变量 k：从 headers.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 headers.items() 逐项取得；仅在本推导式中使用。
            lines += [f"{k}: {v}" for k, v in headers.items()]
            # self.sock.sendall：确保完整发送字节内容。
            self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))
            # 循环条件：b'\r\n\r\n' 不属于 self._buf；退出由条件变化、break 或返回控制。
            while b"\r\n\r\n" not in self._buf:
                # chunk：本次读到的数据片段；此处设为 调用 self.sock.recv（65536） 得到的结果。
                chunk = self.sock.recv(65536)
                # 分支条件：chunk 不成立。
                if not chunk:
                    # 抛出 调用 Closed（文本 'the connection closed during the hands…） 得到的结果，让上层按错误路径处理。
                    raise Closed("the connection closed during the handshake")
                # 更新 self._buf：self._buf += chunk；在原有值上应用本次变化。
                self._buf += chunk
            # head：保留的头部；此处设为 调用 self._buf.partition（b'\r\n\r\n'） 得到的结果。
            # _：内部辅助操作；此处设为 调用 self._buf.partition（b'\r\n\r\n'） 得到的结果。
            head, _, self._buf = self._buf.partition(b"\r\n\r\n")
            # first：首项或首次处理标记；此处设为 按分隔符拆分文本：head.decode('latin-1')（文本 '\r\n'）。
            # rest：剩余待处理内容；此处设为 按分隔符拆分文本：head.decode('latin-1')（文本 '\r\n'）。
            first, *rest = head.decode("latin-1").split("\r\n")
            # got：已取得；此处设为 遍历并筛选后生成 v.strip()。
            # 推导式变量 k：从 (h.partition(':') for h in rest) 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 (h.partition(':') for h in rest) 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 (h.partition(':') for h in rest) 逐项取得；仅在本推导式中使用。
            # 推导式变量 h：从 rest 逐项取得；仅在本推导式中使用。
            got = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in rest)}
            # status：操作状态；此处设为 按 len(first.split()) 大于 1 且 调用 first.split()[1… 选择两个候选值之一。
            status = int(first.split()[1]) if len(first.split()) > 1 and first.split()[1].isdigit() else 0
            # 分支条件：status 不等于 101。
            if status != 101:
                # body：请求、响应或文档正文；此处设为 self._buf。
                body = self._buf
                # want：want；此处设为 转换成整数（从 got 读取键 'content-length'，缺失时得到 None 或 0）。
                want = int(got.get("content-length") or 0)
                # 循环条件：计算长度（body） 小于 want；退出由条件变化、break 或返回控制。
                while len(body) < want:
                    # 更新 chunk，采用 调用 self.sock.recv（65536） 得到的结果。
                    chunk = self.sock.recv(65536)
                    # 分支条件：chunk 不成立。
                    if not chunk:
                        # 结束当前循环，转到循环后面的处理。
                        break
                    # 更新 body：body += chunk；在原有值上应用本次变化。
                    body += chunk
                # self.close：关闭资源，释放连接或文件句柄。
                self.close()
                # 抛出 调用 HandshakeError（status, 把字节解码为文本：body（文本 'utf-8', 文本 'replace'）） 得到的结果，让上层按错误路径处理。
                raise HandshakeError(status, body.decode("utf-8", "replace"), got)
            # accept：accept；此处设为 调用 base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()… 得到的结果。
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            # 分支条件：从 got 读取键 文本 'sec-websocket-accept'，缺失时得到 None 不等于 accept。
            if got.get("sec-websocket-accept") != accept:
                # self.close：关闭资源，释放连接或文件句柄。
                self.close()
                # 抛出 调用 Closed（文本 "the server's handshake did not match"） 得到的结果，让上层按错误路径处理。
                raise Closed("the server's handshake did not match")
            # self.sock.settimeout：执行settimeout，传入 timeout。
            self.sock.settimeout(timeout)
        # 捕获 BaseException，在此执行对应的处理策略。
        except BaseException:
            # self.close：关闭资源，释放连接或文件句柄。
            self.close()
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise

    # send_json：发送JSON；封装标准库 WebSocket中的这一处理环节。
    # 参数 obj：数据对象。
    def send_json(self, obj: Any) -> None:
        # self._send：执行发送，传入 1, 把文本编码为字节：json.dumps(obj)（文本 'utf-8'）。
        self._send(0x1, json.dumps(obj).encode("utf-8"))

    # _send：发送；封装标准库 WebSocket中的这一处理环节。
    # 参数 opcode：帧操作码。
    # 参数 data：本次读写的数据。
    def _send(self, opcode: int, data: bytes) -> None:
        # n：数量或长度；此处设为 计算长度（data）。
        # mask：掩码；此处设为 调用 os.urandom（4） 得到的结果。
        n, mask = len(data), os.urandom(4)
        # 分支条件：n 小于 126。
        if n < 126:
            # head：保留的头部；此处设为 调用 struct.pack（文本 '!BB', 由 128 | opcode 计算得到的值） 得到的结果。
            head = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
        # 分支条件：n 小于 65536。
        elif n < 65536:
            # 更新 head，采用 调用 struct.pack（文本 '!BBH', 由 128 | opcode 计算得到的值） 得到的结果。
            head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            # 更新 head，采用 调用 struct.pack（文本 '!BBQ', 由 128 | opcode 计算得到的值） 得到的结果。
            head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
        # masked：masked；此处设为 按 n 小于 4096 选择两个候选值之一。
        # 推导式变量 i：从 enumerate(data) 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 enumerate(data) 逐项取得；仅在本推导式中使用。
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if n < 4096 else _mask(data, mask)
        # 进入受管理区域：self._send_lock；退出时由上下文管理器收尾。
        with self._send_lock:                     # a steer is sent from another thread than the one reading
            # 分支条件：self.closed。
            if self.closed:
                # 抛出 调用 Closed（文本 'the connection is closed'） 得到的结果，让上层按错误路径处理。
                raise Closed("the connection is closed")
            # self.sock.sendall：确保完整发送字节内容。
            self.sock.sendall(head + mask + masked)

    # _read：读取；封装标准库 WebSocket中的这一处理环节。
    # 参数 n：数量或长度。
    def _read(self, n: int) -> bytes:
        # 循环条件：计算长度（self._buf） 小于 n；退出由条件变化、break 或返回控制。
        while len(self._buf) < n:
            # chunk：本次读到的数据片段；此处设为 调用 self.sock.recv（65536） 得到的结果。
            chunk = self.sock.recv(65536)
            # 分支条件：chunk 不成立。
            if not chunk:
                # 抛出 调用 Closed（文本 'the connection closed'） 得到的结果，让上层按错误路径处理。
                raise Closed("the connection closed")
            # 更新 self._buf：self._buf += chunk；在原有值上应用本次变化。
            self._buf += chunk
        # out：逐步构建的输出；此处设为 self._buf 中 :n 对应的部分。
        # self._buf：缓冲区；此处设为 self._buf 中 n: 对应的部分。
        out, self._buf = self._buf[:n], self._buf[n:]
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # recv_json：接收JSON；封装标准库 WebSocket中的这一处理环节。
    def recv_json(self) -> Any:
        # message：消息文本或消息对象；此处设为 b''。
        # opcode：帧操作码；此处设为 0。
        message, opcode = b"", 0
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # b1：b1；此处设为 调用 self._read（2） 得到的结果。
            # b2：b2；此处设为 调用 self._read（2） 得到的结果。
            b1, b2 = self._read(2)
            # n：数量或长度；此处设为 由 b2 & 127 计算得到的值。
            n = b2 & 0x7F
            # 分支条件：n 等于 126。
            if n == 126:
                # 更新 n，采用 调用 struct.unpack（文本 '!H', 调用 self._read（2） 得到的结果） 得到的结果 中 0 对应的部分。
                n = struct.unpack("!H", self._read(2))[0]
            # 分支条件：n 等于 127。
            elif n == 127:
                # 更新 n，采用 调用 struct.unpack（文本 '!Q', 调用 self._read（8） 得到的结果） 得到的结果 中 0 对应的部分。
                n = struct.unpack("!Q", self._read(8))[0]
            # mask：掩码；此处设为 按 由 b2 & 128 计算得到的值 选择两个候选值之一。
            mask = self._read(4) if b2 & 0x80 else b""
            # payload：传输或事件载荷；此处设为 调用 self._read（n） 得到的结果。
            payload = self._read(n)
            # 分支条件：mask。
            if mask:
                # 更新 payload，采用 调用 _mask（payload, mask） 得到的结果。
                payload = _mask(payload, mask)
            # op：操作码；此处设为 由 b1 & 15 计算得到的值。
            op = b1 & 0x0F
            # 分支条件：op 等于 9。
            if op == 0x9:                         # ping: answer, keep reading
                # self._send：执行发送，传入 10, payload。
                self._send(0xA, payload)
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：op 等于 10。
            if op == 0xA:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：op 等于 8。
            if op == 0x8:
                # code：状态码、代码文本或错误代号；此处设为 按 计算长度（payload） 不小于 2 选择两个候选值之一。
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 0
                # 抛出 调用 Closed（调用 f"closed by the server ({code}) {payload[2:]…） 得到的结果，让上层按错误路径处理。
                raise Closed(f"closed by the server ({code}) {payload[2:].decode('utf-8', 'replace')}".strip())
            # 分支条件：op 属于 包含 2 项的元组。
            if op in (0x1, 0x2):
                # 更新 opcode，采用 op。
                opcode = op
            # 更新 message：message += payload；在原有值上应用本次变化。
            message += payload
            # 分支条件：由 b1 & 128 计算得到的值。
            if b1 & 0x80:
                # 将 按 opcode 等于 1 选择两个候选值之一 返回给调用方；本函数到此结束。
                return json.loads(message.decode("utf-8")) if opcode == 0x1 else None

    # close：关闭；封装标准库 WebSocket中的这一处理环节。
    def close(self) -> None:
        # 进入受管理区域：self._send_lock；退出时由上下文管理器收尾。
        with self._send_lock:
            # 分支条件：self.closed。
            if self.closed:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.closed：closed；此处设为 真值 True。
            self.closed = True
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.sock.shutdown：执行关闭服务，传入 socket.SHUT_RDWR。
            self.sock.shutdown(socket.SHUT_RDWR)      # unblocks a read waiting in another thread
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.sock.close：关闭资源，释放连接或文件句柄。
            self.sock.close()
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass


# _mask：按 WebSocket 客户端规范对帧负载异或掩码，按位置循环使用四字节掩码。
# 参数 data：本次读写的数据。
# 参数 mask：掩码。
def _mask(data: bytes, mask: bytes) -> bytes:
    """XOR with the 4-byte mask, a word at a time (a request carries the whole transcript)."""
    # n：数量或长度；此处设为 计算长度（data）。
    n = len(data)
    # key：查找键；此处设为 按 n 选择两个候选值之一。
    key = int.from_bytes((mask * (n // 4 + 1))[:n], "big") if n else 0
    # 将 按 n 选择两个候选值之一 返回给调用方；本函数到此结束。
    return (int.from_bytes(data, "big") ^ key).to_bytes(n, "big") if n else b""
