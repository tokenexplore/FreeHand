# 中文导读｜隔离的 HTML 预览：在单独的回环地址上只读展示项目 HTML 文档。
# 主流程：创建预览映射 → 校验请求路径 → 返回文档资源 → 不携带主应用认证上下文。
# 设计原因：项目 HTML 可以执行 JavaScript；分离 origin 可阻断它直接访问带认证的主应用接口。
"""Read-only web documents on a separate loopback origin, never on the authenticated application origin."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import threading
from urllib.parse import quote, unquote, urlsplit


# HTML_FILES：HTML文件常量，集中定义以保持各处使用一致；此处设为 包含 2 项的集合。
HTML_FILES = {".html", ".htm"}
# TYPES：types常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".json": "application/json",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".avif": "image/avif",
         ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
         ".mp4": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg", ".wav": "audio/wav"}
# ASSET_MAX：asset最大常量，集中定义以保持各处使用一致；此处设为 30000000。
ASSET_MAX = 30_000_000


# HTMLPreviews：集中管理HTMLPreviews相关状态与操作。
class HTMLPreviews:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self) -> None:
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self.roots：根目录；此处设为 空字典。
        self.roots: dict[str, Path] = {}
        # self.httpd：本机 HTTP 服务实例；此处设为 空值 None。
        self.httpd: ThreadingHTTPServer | None = None

    # url：URL；封装隔离的 HTML 预览中的这一处理环节。
    # 参数 path：文件或资源路径。
    def url(self, path: Path) -> str:
        # Only the authenticated file endpoints mint a grant, after resolving the session's allowed roots.
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.httpd 是同一对象 空值 None。
            if self.httpd is None:
                # handler：处理器；此处设为 调用 type（文本 'DocumentHandler', 包含 1 项的元组） 得到的结果。
                handler = type("DocumentHandler", (PreviewHandler,), {"previews": self})
                # self.httpd：本机 HTTP 服务实例；此处设为 调用 ThreadingHTTPServer（包含 2 项的元组, handler） 得到的结果。
                self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                # 更新 self.httpd.daemon_threads，写入 真值 True。
                self.httpd.daemon_threads = True
                # threading.Thread(target=self.httpd.serve_forever, kwargs={'po…：执行提供服务forever, kwargs={'po…，传入 。
                threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": .1}, daemon=True).start()
            # root：根目录或入口节点；此处设为 path.parent。
            root = path.parent
            # grant：授权；此处设为 调用 next（遍历并筛选后生成 key, 空值 None） 得到的结果。
            # 推导式变量 key：从 self.roots.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 value：从 self.roots.items() 逐项取得；仅在本推导式中使用。
            grant = next((key for key, value in self.roots.items() if value == root), None)
            # 分支条件：grant 是同一对象 空值 None。
            if grant is None:
                # 更新 grant，采用 调用 secrets.token_urlsafe（24） 得到的结果。
                grant = secrets.token_urlsafe(24)
                # 分支条件：计算长度（self.roots） 不小于 128。
                if len(self.roots) >= 128:
                    # self.roots.pop：取出并移除已处理的成员。
                    self.roots.pop(next(iter(self.roots)))
                # 更新 self.roots[grant]，写入 root。
                self.roots[grant] = root
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"http://127.0.0.1:{self.httpd.server_port}/{grant}/{quote(path.name, safe='')}"

    # close：关闭；封装隔离的 HTML 预览中的这一处理环节。
    def close(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # httpd：本机 HTTP 服务实例；此处设为 self.httpd。
            # self.httpd：本机 HTTP 服务实例；此处设为 空值 None。
            httpd, self.httpd = self.httpd, None
            # self.roots.clear：清空已有状态，为下一阶段准备。
            self.roots.clear()
        # 分支条件：httpd 不是同一对象 空值 None。
        if httpd is not None:
            # httpd.shutdown：执行关闭服务，传入 。
            httpd.shutdown()
            # httpd.server_close：执行服务端关闭，传入 。
            httpd.server_close()


# PreviewHandler：集中管理PreviewHandler相关状态与操作。
class PreviewHandler(BaseHTTPRequestHandler):
    # previews：previews；此处先声明类型，实际值由后续流程提供。
    previews: HTMLPreviews

    # log_message：日志消息；封装隔离的 HTML 预览中的这一处理环节。
    # 参数 args：解析后的参数。
    def log_message(self, *args: object) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # respond：respond；封装隔离的 HTML 预览中的这一处理环节。
    # 参数 status：操作状态。
    # 参数 body：请求、响应或文档正文。
    # 参数 kind：条目或事件类型。
    # 参数 grant：授权。
    def respond(self, status: int, body: bytes, kind: str = "text/plain; charset=utf-8", grant: str = "") -> None:
        # self.send_response：写入 HTTP 状态码。
        self.send_response(status)
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Content-Type", kind)
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Content-Length", str(len(body)))
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Cache-Control", "no-store")
        # self.send_header：写入 HTTP 响应头。
        self.send_header("X-Content-Type-Options", "nosniff")
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Referrer-Policy", "no-referrer")
        # The opaque sandbox can read its own static assets, including ES modules, but carries no app authority.
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Access-Control-Allow-Origin", "*")
        # source：原始来源；此处设为 按 grant 选择两个候选值之一。
        source = f"http://127.0.0.1:{self.server.server_port}/{grant}/" if grant else "'none'"
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Content-Security-Policy", "sandbox allow-scripts; default-src 'none'; "
                         f"script-src 'unsafe-inline' {source}; style-src 'unsafe-inline' {source}; "
                         f"img-src data: blob: {source}; font-src data: {source}; media-src {source}; "
                         f"connect-src {source}; base-uri 'none'; form-action 'none'; object-src 'none'")
        # self.end_headers：结束 HTTP 响应头，后续开始发送正文。
        self.end_headers()
        # self.wfile.write：把内容写到目标流。
        self.wfile.write(body)

    # do_GET：处理GET；封装隔离的 HTML 预览中的这一处理环节。
    def do_GET(self) -> None:
        # 分支条件：从 self.headers 读取键 文本 'Host'，缺失时得到 None 不等于 按变量插值得到的文本。
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            # self.respond：执行respond，传入 403, b'Not a local preview address.'。
            self.respond(403, b"Not a local preview address.")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # parts：拆分后的内容片段；此处设为 按分隔符拆分文本：unquote(urlsplit(self.path).path)（文本 '/'）。
            parts = unquote(urlsplit(self.path).path).split("/")
            # grant：授权；此处设为 按 计算长度（parts） 大于 2 选择两个候选值之一。
            grant = parts[1] if len(parts) > 2 else ""
            # relative：相对路径；此处设为 parts 中 2: 对应的部分。
            relative = parts[2:]
            # 进入受管理区域：self.previews.lock；退出时由上下文管理器收尾。
            with self.previews.lock:
                # root：根目录或入口节点；此处设为 从 self.previews.roots 读取键 grant，缺失时得到 None。
                root = self.previews.roots.get(grant)
            # Hidden folders may hold credentials, not page assets. Recheck symlinks after files change on disk.
            # 分支条件：root 是同一对象 空值 None 或 relative 不成立 或 调用 any（遍历并筛选后生成 not p or p.startswith('.') or '\\' in …） 得到的结果。
            # 推导式变量 c：从 p 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 relative 逐项取得；仅在本推导式中使用。
            if (root is None or not relative or any(not p or p.startswith(".") or "\\" in p
                                                    or any(ord(c) < 32 for c in p) for p in relative)):
                # self.respond：执行respond，传入 404, b'Preview file not found.'。
                self.respond(404, b"Preview file not found.")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # path：文件或资源路径；此处设为 解析实际路径：root.joinpath(*relative)。
            path = root.joinpath(*relative).resolve()
            # 分支条件：root 不属于 path.parents 或 转成小写便于比较：path.suffix 不属于 TYPES 或 检查是否为普通文件：path 不成立。
            if root not in path.parents or path.suffix.lower() not in TYPES or not path.is_file():
                # self.respond：执行respond，传入 404, b'Preview file not found.'。
                self.respond(404, b"Preview file not found.")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 stream：流式连接。
            with path.open("rb") as stream:
                # 分支条件：path.stat().st_size 大于 ASSET_MAX。
                if path.stat().st_size > ASSET_MAX:
                    # self.respond：执行respond，传入 413, b'This preview asset is too large.'。
                    self.respond(413, b"This preview asset is too large.")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # body：请求、响应或文档正文；此处设为 调用 stream.read（由 ASSET_MAX + 1 计算得到的值） 得到的结果。
                body = stream.read(ASSET_MAX + 1)
            # 分支条件：计算长度（body） 大于 ASSET_MAX。
            if len(body) > ASSET_MAX:
                # self.respond：执行respond，传入 413, b'This preview asset is too large.'。
                self.respond(413, b"This preview asset is too large.")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.respond：执行respond，传入 200, body, TYPES 中 转成小写便于比较：path.suffix 对应的部分, grant。
            self.respond(200, body, TYPES[path.suffix.lower()], grant)
        # 捕获 (OSError, ValueError, RuntimeError)，在此执行对应的处理策略。
        except (OSError, ValueError, RuntimeError):
            # self.respond：执行respond，传入 404, b'Preview file not found.'。
            self.respond(404, b"Preview file not found.")
