# 中文导读｜命令行 MCP 客户端：发现并调用 MCP 服务工具，支持标准输入输出和 HTTP 传输。
# 主流程：读取命名服务 → 展开环境引用 → initialize 握手 → list_tools 或 call_tool → 把结果整理成命令输出。
# 设计原因：模型通过 bash 调用 freehand mcp；MCP 工具没有直接加入模型 tools。持久连接避免每条命令都重启服务并丢失状态。
"""MCP servers, reached from the command line: `freehand mcp tools <server>`, `freehand mcp call <server> <tool>`.

Freehand gives the model one tool, bash, and that does not change here. A session whose person has set up MCP
servers is told their names and these two commands in its first message; the model lists a server's tools when it
wants them and calls one like any other command. No tool schema is in the context until the model asks for it.

Servers are named under "mcp_servers" in ~/.freehand/config.json:

    {"mcp_servers": {"files": {"command": "npx", "args": ["-y", "some-mcp-server"], "env": {"TOKEN": "${MY_TOKEN}"}},
                     "docs":  {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ${DOCS_TOKEN}"}}}}

A server with "command" is started for each call and spoken to over its standard input and output; one with "url" is
spoken to over HTTP (the streamable HTTP transport: a POST per message, answered as JSON or as an event stream).
`${NAME}` in env and headers is taken from the environment, so no secret has to be in the file. A repository cannot
add servers: like every setting, they are the person's own.

Standard library only. This client asks for tools and nothing else: a server's own requests (sampling, roots,
elicitation) are answered "not supported".
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

from freehand import __version__
from freehand.runtime import auth, pylaunch

# PROTOCOL：协议常量，集中定义以保持各处使用一致；此处设为 文本 '2025-06-18'。
PROTOCOL = "2025-06-18"
# TIMEOUT_S：超时s常量，集中定义以保持各处使用一致；此处设为 120.0。
TIMEOUT_S = 120.0
# DAEMON_IDLE_S：daemon空闲s常量，集中定义以保持各处使用一致；此处设为 300.0。
DAEMON_IDLE_S = 300.0
# _SAFE_EXT：安全范围扩展名常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^[a-z0-9]{1,10}$'） 得到的结果。
_SAFE_EXT = re.compile(r"^[a-z0-9]{1,10}$")


# _NoRedirect：集中管理NoRedirect相关状态与操作。
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would re-send the configured headers to whatever address a redirect names; a redirect is an error."""

    # redirect_request：redirect请求；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 args：解析后的参数。
    # 参数 kwargs：按名称传入的附加参数字典。
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None


# _OPENER：opener常量，集中定义以保持各处使用一致；此处设为 调用 urllib.request.build_opener（_NoRedirect） 得到的结果。
_OPENER = urllib.request.build_opener(_NoRedirect)


# McpError：自定义异常类型：让调用方识别并单独处理McpError这一类失败。
class McpError(Exception):
    """What went wrong with a server, in words for whoever ran the command."""


# expand：展开；封装命令行 MCP 客户端中的这一处理环节。
# 参数 value：当前待处理的值。
def expand(value: Any) -> str:
    """`${NAME}` from the environment; a name that is not set becomes nothing."""
    # 将 调用 re.sub（文本 '\\$\\{([A-Za-z_][A-Za-z0-9_]*)\\}', 延后调用的匿名…） 得到的结果 返回给调用方；本函数到此结束。
    # 回调参数 m：当前元数据或正则匹配结果；调用匿名函数时才传入。
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda m: os.environ.get(m.group(1), ""), str(value))


# servers：servers；封装命令行 MCP 客户端中的这一处理环节。
# 参数 settings：用户设置。
def servers(settings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    # found：查询或匹配结果；此处设为 从 settings 读取键 文本 'mcp_servers'，缺失时得到 None。
    found = settings.get("mcp_servers")
    # 将 按 调用 isinstance（found, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    # 推导式变量 k：从 found.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 found.items() 逐项取得；仅在本推导式中使用。
    return {str(k): v for k, v in found.items() if isinstance(v, dict) and (v.get("command") or v.get("url"))} \
        if isinstance(found, dict) else {}


# describe：describe；封装命令行 MCP 客户端中的这一处理环节。
# 参数 spec：协议配置。
def describe(spec: dict[str, Any]) -> str:
    # 分支条件：从 spec 读取键 文本 'url'，缺失时得到 None。
    if spec.get("url"):
        # 将 转换成文本（spec 中 文本 'url' 对应的部分） 返回给调用方；本函数到此结束。
        return str(spec["url"])
    # 将 拼接片段：' '（包含 2 项的列表） 返回给调用方；本函数到此结束。
    return " ".join([str(spec["command"]), *map(str, spec.get("args") or [])])


# ---- transports --------------------------------------------------------------------------------------------------- #
# Stdio：集中管理Stdio相关状态与操作。
class Stdio:
    """A server started as a process: one JSON message per line, in and out."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 spec：协议配置。
    def __init__(self, spec: dict[str, Any]) -> None:
        # value：当前待处理的值；此处设为 按 从 spec 读取键 文本 '_literal'，缺失时得到 None 选择两个候选值之一。
        value = str if spec.get("_literal") else expand
        # env：子进程环境变量；此处设为 按字段组织的字典。
        # 推导式变量 k：从 (spec.get('env') or {}).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 (spec.get('env') or {}).items() 逐项取得；仅在本推导式中使用。
        env = {**os.environ, **{str(k): value(v) for k, v in (spec.get("env") or {}).items()}}
        # argv：命令行参数列表；此处设为 包含 2 项的列表。
        argv = [str(spec["command"]), *map(str, spec.get("args") or [])]
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.proc：正在运行的子进程；此处设为 启动可监控的子进程：subprocess（argv）。
            self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         env=env, cwd=spec.get("cwd") or None)
        # 捕获 OSError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except OSError as exc:
            # 抛出 调用 McpError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise McpError(f"could not start `{' '.join(argv)}` ({exc.strerror or exc})") from None
        # self.inbox：inbox；此处设为 调用 queue.Queue 得到的结果。
        self.inbox: queue.Queue[Any] = queue.Queue()
        # self.errors：errors；此处设为 调用 deque 得到的结果。
        self.errors: deque[str] = deque(maxlen=40)
        # self._broken：broken；此处设为 假值 False。
        self._broken = False
        # threading.Thread(target=self._read, daemon=True).start：启动后台操作。
        threading.Thread(target=self._read, daemon=True).start()
        # threading.Thread(target=self._drain, daemon=True).start：启动后台操作。
        threading.Thread(target=self._drain, daemon=True).start()

    # _read：读取；封装命令行 MCP 客户端中的这一处理环节。
    def _read(self) -> None:
        assert self.proc.stdout is not None
        # 遍历 self.proc.stdout；逐项处理以保留条目之间的对应关系。
        # 循环变量 raw：尚未解析或规范化的原始输入。
        for raw in self.proc.stdout:
            # line：当前一行文本；此处设为 移除首尾指定字符：raw.decode('utf-8', 'replace')。
            line = raw.decode("utf-8", "replace").strip()
            # 分支条件：line 不成立。
            if not line:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # message：消息文本或消息对象；此处设为 解析 JSON 文本：json（line）。
                message = json.loads(line)
                # 分支条件：调用 isinstance（message, dict） 得到的结果。
                if isinstance(message, dict):
                    # self.inbox.put：执行put，传入 message。
                    self.inbox.put(message)
                else:
                    # self.errors.append：追加到集合，留给后续步骤处理。
                    self.errors.append(line)
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:                       # a server that prints something else on stdout: not a message
                # self.errors.append：追加到集合，留给后续步骤处理。
                self.errors.append(line)
        # self._broken：broken；此处设为 真值 True。
        self._broken = True
        # self.inbox.put：执行put，传入 空值 None。
        self.inbox.put(None)

    # _drain：排空；封装命令行 MCP 客户端中的这一处理环节。
    def _drain(self) -> None:
        assert self.proc.stderr is not None
        # 遍历 self.proc.stderr；逐项处理以保留条目之间的对应关系。
        # 循环变量 raw：尚未解析或规范化的原始输入。
        for raw in self.proc.stderr:
            # self.errors.append：追加到集合，留给后续步骤处理。
            self.errors.append(raw.decode("utf-8", "replace").rstrip())

    # said：已输出；封装命令行 MCP 客户端中的这一处理环节。
    def said(self) -> str:
        # tail：保留的尾部；此处设为 移除首尾指定字符：'\n'.join(self.errors)。
        tail = "\n".join(self.errors).strip()
        # 将 按 tail 选择两个候选值之一 返回给调用方；本函数到此结束。
        return f"; it said:\n{tail[-2000:]}" if tail else ""

    # alive：存活；封装命令行 MCP 客户端中的这一处理环节。
    def alive(self) -> bool:
        # 将 调用 self.proc.poll 得到的结果 是同一对象 空值 None 且 self._broken 不成立 返回给调用方；本函数到此结束。
        return self.proc.poll() is None and not self._broken

    # send：发送；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 message：消息文本或消息对象。
    def send(self, message: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.proc.stdin.write：把内容写到目标流。
            self.proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            # self.proc.stdin.flush：把缓冲内容提交到目标。
            self.proc.stdin.flush()
        # 捕获 (BrokenPipeError, OSError)，在此执行对应的处理策略。
        except (BrokenPipeError, OSError):
            # self._broken：broken；此处设为 真值 True。
            self._broken = True
            # 抛出 调用 McpError（由 'the server stopped' + self.said() 计算得到的值） 得到的结果，让上层按错误路径处理。
            raise McpError("the server stopped" + self.said()) from None

    # receive：接收；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 timeout：允许等待的最长时间。
    def receive(self, timeout: float) -> dict[str, Any]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # message：消息文本或消息对象；此处设为 从 self.inbox 读取键 ，缺失时得到 None。
            message = self.inbox.get(timeout=timeout)
        # 捕获 queue.Empty，在此执行对应的处理策略。
        except queue.Empty:
            # 抛出 调用 McpError（由 f'no answer from the server in {timeout:g} se…） 得到的结果，让上层按错误路径处理。
            raise McpError(f"no answer from the server in {timeout:g} seconds" + self.said()) from None
        # 分支条件：message 是同一对象 空值 None。
        if message is None:
            # self.inbox.put：执行put，传入 空值 None。
            self.inbox.put(None)
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.proc.wait：等待操作结束或收到信号。
                self.proc.wait(min(timeout, 0.1))
            # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
            except subprocess.TimeoutExpired:
                # 抛出 调用 McpError（由 'the server closed its output before replying…） 得到的结果，让上层按错误路径处理。
                raise McpError("the server closed its output before replying" + self.said()) from None
            # 抛出 调用 McpError（由 f'the server stopped (exit status {self.proc.…） 得到的结果，让上层按错误路径处理。
            raise McpError(f"the server stopped (exit status {self.proc.returncode})" + self.said())
        # 将 message 返回给调用方；本函数到此结束。
        return message

    # close：关闭；封装命令行 MCP 客户端中的这一处理环节。
    def close(self) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 分支条件：self.proc.stdin。
            if self.proc.stdin:
                # self.proc.stdin.close：关闭资源，释放连接或文件句柄。
                self.proc.stdin.close()
            # self.proc.wait：等待操作结束或收到信号。
            self.proc.wait(3)
        # 捕获 (OSError, subprocess.TimeoutExpired)，在此执行对应的处理策略。
        except (OSError, subprocess.TimeoutExpired):
            # self.proc.kill：终止目标进程。
            self.proc.kill()


# Http：集中管理Http相关状态与操作。
class Http:
    """A server at a URL: each message is a POST; its answer is one JSON message, or an event stream of them."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 spec：协议配置。
    def __init__(self, spec: dict[str, Any]) -> None:
        # self.url：目标 URL；此处设为 转换成文本（spec 中 文本 'url' 对应的部分）。
        self.url = str(spec["url"])
        # value：当前待处理的值；此处设为 按 从 spec 读取键 文本 '_literal'，缺失时得到 None 选择两个候选值之一。
        value = str if spec.get("_literal") else expand
        # self.headers：HTTP 请求或响应头；此处设为 遍历并筛选后生成 value(v)。
        # 推导式变量 k：从 (spec.get('headers') or {}).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 (spec.get('headers') or {}).items() 逐项取得；仅在本推导式中使用。
        self.headers = {str(k): value(v) for k, v in (spec.get("headers") or {}).items()}
        # self.session：会话对象或会话标识；此处设为 空值 None。
        self.session: str | None = None
        # self.version：版本；此处设为 空值 None。
        self.version: str | None = None
        # self.inbox：inbox；此处设为 调用 deque 得到的结果。
        self.inbox: deque[dict[str, Any]] = deque()
        # self.timeout：允许等待的最长时间；此处设为 TIMEOUT_S。
        self.timeout = TIMEOUT_S

    # send：发送；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 message：消息文本或消息对象。
    def send(self, message: dict[str, Any]) -> None:
        # headers：HTTP 请求或响应头；此处设为 按字段组织的字典。
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "User-Agent": f"freehand/{__version__}", **self.headers}
        # 分支条件：self.session。
        if self.session:
            # 更新 headers['Mcp-Session-Id']，写入 self.session。
            headers["Mcp-Session-Id"] = self.session
        # 分支条件：self.version。
        if self.version:
            # 更新 headers['MCP-Protocol-Version']，写入 self.version。
            headers["MCP-Protocol-Version"] = self.version
        # req：当前请求；此处设为 调用 urllib.request.Request（self.url） 得到的结果。
        req = urllib.request.Request(self.url, data=json.dumps(message).encode("utf-8"), headers=headers, method="POST")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：调用 _OPENER.open（req） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 resp：服务端响应对象。
            with _OPENER.open(req, timeout=self.timeout) as resp:
                # self.session：会话对象或会话标识；此处设为 从 resp.headers 读取键 文本 'Mcp-Session-Id'，缺失时得到 None 或 self.session。
                self.session = resp.headers.get("Mcp-Session-Id") or self.session
                # kind：条目或事件类型；此处设为 移除首尾指定字符：(resp.headers.get('Content-Type') or '').split(';')[0]。
                kind = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
                # 分支条件：kind 等于 文本 'text/event-stream'。
                if kind == "text/event-stream":
                    # data：本次读写的数据；此处设为 空列表。
                    data: list[str] = []
                    # wanted：期望值；此处设为 按 文本 'method' 属于 message 选择两个候选值之一。
                    wanted = message.get("id") if "method" in message else None
                    # 遍历 resp；逐项处理以保留条目之间的对应关系。
                    # 循环变量 raw：尚未解析或规范化的原始输入。
                    for raw in resp:
                        # line：当前一行文本；此处设为 移除右侧指定字符：raw.decode('utf-8', 'replace')（文本 '\r\n'）。
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        # 分支条件：调用 line.startswith（文本 'data:'） 得到的结果。
                        if line.startswith("data:"):
                            # data.append：追加到集合，留给后续步骤处理。
                            data.append(line[5:].lstrip())
                        # 分支条件：line 不成立 且 data。
                        elif not line and data:
                            # self._take：执行取出，传入 拼接片段：'\n'（data）。
                            self._take("\n".join(data))
                            # 更新 data，采用 空列表。
                            data = []
                            # 分支条件：wanted 不是同一对象 空值 None 且 调用 any（遍历并筛选后生成 m.get('id') == wanted and 'method' not…）
                            # 得到的结果。
                            # 推导式变量 m：从 self.inbox 逐项取得；仅在本推导式中使用。
                            if wanted is not None and any(m.get("id") == wanted and "method" not in m
                                                         and ("result" in m or "error" in m) for m in self.inbox):
                                # 结束当前循环，转到循环后面的处理。
                                break
                    # 分支条件：data。
                    if data:
                        # self._take：执行取出，传入 拼接片段：'\n'（data）。
                        self._take("\n".join(data))
                else:
                    # body：请求、响应或文档正文；此处设为 调用 resp.read 得到的结果。
                    body = resp.read()
                    # 分支条件：移除首尾指定字符：body。
                    if body.strip():
                        # self._take：执行取出，传入 把字节解码为文本：body（文本 'utf-8', 文本 'replace'）。
                        self._take(body.decode("utf-8", "replace"))
        # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except urllib.error.HTTPError as exc:
            # 分支条件：exc.code 属于 包含 5 项的元组。
            if exc.code in (301, 302, 303, 307, 308):
                # where：目标位置；此处设为 从 exc.headers 读取键 文本 'Location'，缺失时得到 None 或 文本 'another address'。
                where = exc.headers.get("Location") or "another address"
                # 抛出 调用 McpError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise McpError(f"the server redirected (HTTP {exc.code}) to {where}; redirects are not followed, "
                               "because the configured headers are for this address only. Check the complete "
                               "endpoint with the service provider before changing the server's url") from None
            # detail：详细信息；此处设为 移除首尾指定字符：exc.read().decode('utf-8', 'replace')[:500]。
            detail = exc.read().decode("utf-8", "replace")[:500].strip()
            # 抛出 调用 McpError（由 f'the server answered HTTP {exc.code}' + (f':…） 得到的结果，让上层按错误路径处理。
            raise McpError(f"the server answered HTTP {exc.code}" + (f": {detail}" if detail else "")) from None
        # 捕获 (urllib.error.URLError, TimeoutError, OSError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # 抛出 调用 McpError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise McpError(f"could not reach {self.url} ({getattr(exc, 'reason', exc)})") from None

    # _take：取出；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 text：当前文本。
    def _take(self, text: str) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # parsed：解析结果；此处设为 解析 JSON 文本：json（text）。
            parsed = json.loads(text)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.inbox.extend：批量合并到集合，保留原有顺序。
        # 推导式变量 m：从 parsed if isinstance(parsed, list) else [parsed] 逐项取得；仅在本推导式中使用。
        self.inbox.extend(m for m in (parsed if isinstance(parsed, list) else [parsed]) if isinstance(m, dict))

    # receive：接收；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 timeout：允许等待的最长时间。
    def receive(self, timeout: float) -> dict[str, Any]:
        # 分支条件：self.inbox 不成立。
        if not self.inbox:
            # 抛出 调用 McpError（文本 "the server's answer did not hold the r…） 得到的结果，让上层按错误路径处理。
            raise McpError("the server's answer did not hold the reply that was asked for")
        # 将 调用 self.inbox.popleft 得到的结果 返回给调用方；本函数到此结束。
        return self.inbox.popleft()

    # close：关闭；封装命令行 MCP 客户端中的这一处理环节。
    def close(self) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass


# ---- client ------------------------------------------------------------------------------------------------------- #
# Client：集中管理Client相关状态与操作。
class Client:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 name：当前名称。
    # 参数 spec：协议配置。
    # 参数 timeout：允许等待的最长时间。
    def __init__(self, name: str, spec: dict[str, Any], timeout: float = TIMEOUT_S) -> None:
        # self.name：当前名称；此处设为 name。
        # self.timeout：允许等待的最长时间；此处设为 timeout。
        # self.n：数量或长度；此处设为 0。
        self.name, self.timeout, self.n = name, timeout, 0
        # self.transport：transport；此处设为 按 从 spec 读取键 文本 'url'，缺失时得到 None 选择两个候选值之一。
        self.transport: Any = Http(spec) if spec.get("url") else Stdio(spec)
        # 分支条件：调用 isinstance（self.transport, Http） 得到的结果。
        if isinstance(self.transport, Http):
            # 更新 self.transport.timeout，写入 timeout。
            self.transport.timeout = timeout

    # __enter__：进入 with 代码块时准备资源。
    def __enter__(self) -> "Client":
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # hello：hello；此处设为 调用 self.request（文本 'initialize', 按字段组织的字典） 得到的结果。
            hello = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                                "clientInfo": {"name": "freehand", "version": __version__}})
            # 分支条件：调用 isinstance（self.transport, Http） 得到的结果。
            if isinstance(self.transport, Http):
                # 更新 self.transport.version，写入 转换成文本（从 hello 读取键 'protocolVersion'，缺失时得到 None 或 PROT…）。
                self.transport.version = str(hello.get("protocolVersion") or PROTOCOL)
            # self.transport.send：发送协议数据。
            self.transport.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # 捕获 BaseException，在此执行对应的处理策略。
        except BaseException:
            # self.transport.close：关闭资源，释放连接或文件句柄。
            self.transport.close()
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        # 将 self 返回给调用方；本函数到此结束。
        return self

    # __exit__：离开 with 代码块时释放资源，即使中途抛出异常也会执行。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    def __exit__(self, *exc: Any) -> None:
        # self.transport.close：关闭资源，释放连接或文件句柄。
        self.transport.close()

    # request：请求；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 method：方法。
    # 参数 params：调用参数。
    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        # 更新 self.n：self.n += 1；在原有值上应用本次变化。
        self.n += 1
        # wanted：期望值；此处设为 self.n。
        wanted = self.n
        # self.transport.send：发送协议数据。
        self.transport.send({"jsonrpc": "2.0", "id": wanted, "method": method,
                             **({"params": params} if params else {})})
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # message：消息文本或消息对象；此处设为 调用 self.transport.receive（self.timeout） 得到的结果。
            message = self.transport.receive(self.timeout)
            # 分支条件：文本 'method' 属于 message。
            if "method" in message:                  # the server's own request or notification, not our answer
                # 分支条件：文本 'id' 属于 message。
                if "id" in message:
                    # reply：模型回复或服务响应；此处设为 按 message 中 'method' 对应的部分 等于 文本 'ping' 选择两个候选值之一。
                    reply = ({"result": {}} if message["method"] == "ping" else
                             {"error": {"code": -32601, "message": "not supported by this client"}})
                    # self.transport.send：发送协议数据。
                    self.transport.send({"jsonrpc": "2.0", "id": message["id"], **reply})
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：从 message 读取键 文本 'id'，缺失时得到 None 不等于 wanted。
            if message.get("id") != wanted:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：从 message 读取键 文本 'error'，缺失时得到 None。
            if message.get("error"):
                # err：错误信息；此处设为 message 中 文本 'error' 对应的部分。
                err = message["error"]
                # 抛出 调用 McpError（转换成文本（按 isinstance(err, dict) 选择两个候选值之一）） 得到的结果，让上层按错误路径处理。
                raise McpError(str(err.get("message") if isinstance(err, dict) else err))
            # result：处理结果；此处设为 从 message 读取键 文本 'result'，缺失时得到 None。
            result = message.get("result")
            # 将 按 调用 isinstance（result, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
            return result if isinstance(result, dict) else {}

    # tools：工具；封装命令行 MCP 客户端中的这一处理环节。
    def tools(self) -> list[dict[str, Any]]:
        # found：查询或匹配结果；此处设为 空列表。
        found: list[dict[str, Any]] = []
        # cursor：光标；此处设为 空值 None。
        cursor = None
        # cursors：cursors；此处设为 构造去重集合。
        cursors: set[str] = set()
        # 遍历 生成整数遍历范围（50）；逐项处理以保留条目之间的对应关系。
        # 循环变量 _：内部辅助操作。
        for _ in range(50):                          # pages; no real server has this many
            # page：页面；此处设为 调用 self.request（文本 'tools/list', 按 cursor 选择两个候选值之一） 得到的结果。
            page = self.request("tools/list", {"cursor": cursor} if cursor else None)
            # 更新 found：found += [t for t in page.get('tools') or [] if isinstance(t,…；在原有值上应用本次变化。
            # 推导式变量 t：从 page.get('tools') or [] 逐项取得；仅在本推导式中使用。
            found += [t for t in page.get("tools") or [] if isinstance(t, dict) and t.get("name")]
            # 更新 cursor，采用 从 page 读取键 文本 'nextCursor'，缺失时得到 None。
            cursor = page.get("nextCursor")
            # 分支条件：cursor 不成立。
            if not cursor:
                # 结束当前循环，转到循环后面的处理。
                break
            # 分支条件：调用 isinstance（cursor, str） 得到的结果 不成立 或 cursor 属于 cursors。
            if not isinstance(cursor, str) or cursor in cursors:
                # 抛出 调用 McpError（文本 'the server returned an invalid or repe…） 得到的结果，让上层按错误路径处理。
                raise McpError("the server returned an invalid or repeated tools/list cursor")
            # cursors.add：加入集合，利用集合避免重复。
            cursors.add(cursor)
        else:
            # 抛出 调用 McpError（文本 "the server's tool list exceeded 50 pag…） 得到的结果，让上层按错误路径处理。
            raise McpError("the server's tool list exceeded 50 pages; the list is incomplete")
        # 将 found 返回给调用方；本函数到此结束。
        return found

    # call：调用；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 tool：工具。
    # 参数 arguments：调用参数。
    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        # 将 调用 self.request（文本 'tools/call', 按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
        return self.request("tools/call", {"name": tool, "arguments": arguments})


# _socket_path：套接字路径；封装命令行 MCP 客户端中的这一处理环节。
# 参数 name：当前名称。
# 参数 spec：协议配置。
def _socket_path(name: str, spec: dict[str, Any]) -> Path:
    """Stable Unix socket path for a persistent stdio server (changes when its command, args or env change)."""
    # sig：sig；此处设为 调用 hashlib.sha256(json.dumps({'command': spec.get('command'), 'a… 得到的结果 中 :12…。
    # 推导式变量 k：从 sorted((spec.get('env') or {}).items()) 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 sorted((spec.get('env') or {}).items()) 逐项取得；仅在本推导式中使用。
    sig = hashlib.sha256(json.dumps({
        "command": spec.get("command"), "args": spec.get("args") or [],
        "cwd": spec.get("cwd"), "env": {str(k): expand(v) for k, v in sorted((spec.get("env") or {}).items())},
    }, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    # root：根目录或入口节点；此处设为 由 auth.home() / 'mcp' 计算得到的值。
    root = auth.home() / "mcp"
    # root.mkdir：创建所需目录。
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Unix socket paths are limited (~104 bytes on macOS), so keep the basename short.
    # short：简短；此处设为 调用 re.sub（文本 '[^A-Za-z0-9_.-]', 文本 '_'） 得到的结果 中 :20 对应的部分。
    short = re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:20]
    # path：文件或资源路径；此处设为 由 root / f'{short}-{sig}.sock' 计算得到的值。
    path = root / f"{short}-{sig}.sock"
    # 分支条件：计算长度（调用 os.fsencode（path） 得到的结果） 大于 96。
    if len(os.fsencode(path)) > 96:
        # 更新 path，采用 由 Path(tempfile.gettempdir()) / f"fh-mcp-{(os.getuid() if hasat… 计算得到的值。
        path = Path(tempfile.gettempdir()) / f"fh-mcp-{os.getuid() if hasattr(os, 'getuid') else 0}-{sig}.sock"
    # 将 path 返回给调用方；本函数到此结束。
    return path


# _sock_call：套接字调用；封装命令行 MCP 客户端中的这一处理环节。
# 参数 sock_path：套接字路径。
# 参数 payload：传输或事件载荷。
# 参数 timeout：允许等待的最长时间。
def _sock_call(sock_path: Path, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    # 分支条件：调用 isinstance（timeout, bool） 得到的结果 或 0 小于 timeout，且 小于 float('inf') 不成立。
    if isinstance(timeout, bool) or not (0 < timeout < float("inf")):
        # 抛出 调用 McpError（文本 'timeout must be a positive finite numb…） 得到的结果，让上层按错误路径处理。
        raise McpError("timeout must be a positive finite number")
    # body：请求、响应或文档正文；此处设为 把文本编码为字节：json.dumps(payload, ensure_ascii=False) + '\n'（文本 'utf-8'）。
    body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    # buf：缓冲区；此处设为 调用 bytearray 得到的结果。
    buf = bytearray()
    # 进入受管理区域：调用 socket.socket（socket.AF_UNIX, socket.SOCK_STREAM） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 s：当前字符串或状态对象。
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        # s.settimeout：执行settimeout，传入 timeout。
        s.settimeout(timeout)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # s.connect：执行连接，传入 转换成文本（sock_path）。
            s.connect(str(sock_path))
            # s.sendall：确保完整发送字节内容。
            s.sendall(body)
            # s.shutdown：执行关闭服务，传入 socket.SHUT_WR。
            s.shutdown(socket.SHUT_WR)
            # 循环条件：(chunk := s.recv(65536))；退出由条件变化、break 或返回控制。
            # chunk：本次读到的数据片段；在条件计算时保存 调用 s.recv（65536） 得到的结果。
            while chunk := s.recv(65536):
                # buf.extend：批量合并到集合，保留原有顺序。
                buf.extend(chunk)
        # 捕获 TimeoutError，在此执行对应的处理策略。
        except TimeoutError:
            # 抛出 调用 McpError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise McpError(f"no answer from the server in {timeout:g} seconds") from None
        # 捕获 OSError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except OSError as exc:
            # 抛出 调用 McpError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise McpError(f"the persistent MCP proxy could not be reached ({exc.strerror or exc})") from None
    # raw：尚未解析或规范化的原始输入；此处设为 移除首尾指定字符：buf.decode('utf-8', 'replace')。
    raw = buf.decode("utf-8", "replace").strip()
    # 分支条件：raw 不成立。
    if not raw:
        # 抛出 调用 McpError（文本 'the persistent MCP proxy closed withou…） 得到的结果，让上层按错误路径处理。
        raise McpError("the persistent MCP proxy closed without answering")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（raw）。
        data = json.loads(raw)
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 抛出 调用 McpError（文本 'the persistent MCP proxy returned an i…） 得到的结果，让上层按错误路径处理。
        raise McpError("the persistent MCP proxy returned an invalid reply") from None
    # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
    if not isinstance(data, dict):
        # 抛出 调用 McpError（文本 'the persistent MCP proxy returned an i…） 得到的结果，让上层按错误路径处理。
        raise McpError("the persistent MCP proxy returned an invalid reply")
    # 分支条件：从 data 读取键 文本 'error'，缺失时得到 None。
    if data.get("error"):
        # 抛出 调用 McpError（转换成文本（data 中 'error' 对应的部分）） 得到的结果，让上层按错误路径处理。
        raise McpError(str(data["error"]))
    # 将 data 返回给调用方；本函数到此结束。
    return data


# _client_alive：客户端存活；封装命令行 MCP 客户端中的这一处理环节。
# 参数 client：客户端实例或客户端标识。
def _client_alive(client: Client) -> bool:
    # 将 按 调用 isinstance（client.transport, Stdio） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return client.transport.alive() if isinstance(client.transport, Stdio) else True


# _socket_id：套接字id；封装命令行 MCP 客户端中的这一处理环节。
# 参数 path：文件或资源路径。
def _socket_id(path: Path) -> tuple[int, int] | None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # st：当前状态；此处设为 读取文件元数据：path。
        st = path.stat()
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return (st.st_dev, st.st_ino)


# _unlink_socket：删除前核对套接字身份，避免旧进程清理时删掉新服务的同名套接字。
# 参数 path：文件或资源路径。
# 参数 ident：ident。
def _unlink_socket(path: Path, ident: tuple[int, int] | None) -> None:
    # Match device and inode so a dying daemon or racing client never removes a fresh daemon's socket.
    # 分支条件：ident 不是同一对象 空值 None 且 调用 _socket_id（path） 得到的结果 等于 ident。
    if ident is not None and _socket_id(path) == ident:
        # path.unlink：移除指定文件。
        path.unlink(missing_ok=True)


# serve_daemon：保持 MCP 连接以跨命令复用服务状态，空闲超时后释放进程和套接字。
# 参数 name：当前名称。
# 参数 spec：协议配置。
# 参数 idle_s：空闲，单位为秒。
def serve_daemon(name: str, spec: dict[str, Any], idle_s: float = DAEMON_IDLE_S) -> int:
    """Keep one stdio MCP server alive behind a 0600 Unix domain socket until idle for *idle_s* seconds."""
    # 分支条件：调用 hasattr（socket, 文本 'AF_UNIX'） 得到的结果 不成立。
    if not hasattr(socket, "AF_UNIX"):
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # sock_path：套接字路径；此处设为 调用 _socket_path（name, spec） 得到的结果。
    sock_path = _socket_path(name, spec)
    # sock_path.unlink：移除指定文件。
    sock_path.unlink(missing_ok=True)
    # srv：srv；此处设为 调用 socket.socket（socket.AF_UNIX, socket.SOCK_STREAM） 得到的结果。
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # sock_id：套接字标识；此处设为 空值 None。
    sock_id: tuple[int, int] | None = None
    # old_umask：oldumask；此处设为 调用 os.umask（127） 得到的结果。
    old_umask = os.umask(0o177)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # srv.bind：执行bind，传入 转换成文本（sock_path）。
        srv.bind(str(sock_path))
        # 更新 sock_id，采用 调用 _socket_id（sock_path） 得到的结果。
        sock_id = _socket_id(sock_path)
        # os.chmod：执行chmod，传入 sock_path, 384。
        os.chmod(sock_path, 0o600)
    finally:
        # os.umask：执行umask，传入 old_umask。
        os.umask(old_umask)
    # srv.listen：执行监听，传入 16。
    srv.listen(16)
    # srv.settimeout：执行settimeout，传入 1.0。
    srv.settimeout(1.0)
    # lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
    lock = threading.Lock()
    # last_active：上次活跃；此处设为 读取当前时间戳：time。
    last_active = time.time()

    # _release_socket：release套接字；封装命令行 MCP 客户端中的这一处理环节。
    def _release_socket() -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # srv.close：关闭资源，释放连接或文件句柄。
            srv.close()
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # _unlink_socket：执行unlink套接字，传入 sock_path, sock_id。
        _unlink_socket(sock_path, sock_id)

    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：调用 Client（name, 按字段组织的字典） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 client：客户端实例或客户端标识。
        with Client(name, {**spec, "persistent": False}) as client:
            # 循环条件：由 time.time() - last_active 计算得到的值 小于 idle_s 且 调用 _client_alive（client） 得到的结果；退出由条件变化、break 或返回控制。
            while time.time() - last_active < idle_s and _client_alive(client):
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # conn：连接；此处设为 调用 srv.accept 得到的结果。
                    # _：内部辅助操作；此处设为 调用 srv.accept 得到的结果。
                    conn, _ = srv.accept()
                # 捕获 socket.timeout，在此执行对应的处理策略。
                except socket.timeout:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 更新 last_active，采用 读取当前时间戳：time。
                last_active = time.time()
                # 进入受管理区域：conn；退出时由上下文管理器收尾。
                with conn:
                    # conn.settimeout：执行settimeout，传入 TIMEOUT_S。
                    conn.settimeout(TIMEOUT_S)
                    # buf：缓冲区；此处设为 b''。
                    buf = b""
                    # 循环条件：调用 buf.endswith（b'\n'） 得到的结果 不成立；退出由条件变化、break 或返回控制。
                    while not buf.endswith(b"\n"):
                        # chunk：本次读到的数据片段；此处设为 调用 conn.recv（65536） 得到的结果。
                        chunk = conn.recv(65536)
                        # 分支条件：chunk 不成立。
                        if not chunk:
                            # 结束当前循环，转到循环后面的处理。
                            break
                        # 更新 buf：buf += chunk；在原有值上应用本次变化。
                        buf += chunk
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # req：当前请求；此处设为 解析 JSON 文本：json（把字节解码为文本：buf（'utf-8', 'replace'） 或 文本 '{}'）。
                        req = json.loads(buf.decode("utf-8", "replace") or "{}")
                        # op：操作码；此处设为 从 req 读取键 文本 'op'，缺失时得到 None。
                        op = req.get("op")
                        # req_timeout：req超时；此处设为 从 req 读取键 文本 'timeout'，缺失时得到 None。
                        req_timeout = req.get("timeout")
                        # 进入受管理区域：lock；退出时由上下文管理器收尾。
                        with lock:
                            # 更新 client.timeout，写入 按 调用 isinstance（req_timeout, (int, float)） 得到的… 选择两个候选值之一。
                            client.timeout = (float(req_timeout)
                                              if isinstance(req_timeout, (int, float))
                                              and not isinstance(req_timeout, bool)
                                              and 0 < req_timeout < float("inf")
                                              else TIMEOUT_S)
                            # 分支条件：op 等于 文本 'ping'。
                            if op == "ping":
                                # reply：模型回复或服务响应；此处设为 按 调用 _client_alive（client） 得到的结果 选择两个候选值之一。
                                reply: dict[str, Any] = (
                                    {"ok": True} if _client_alive(client) else {"error": "the server stopped"}
                                )
                            # 分支条件：op 等于 文本 'tools'。
                            elif op == "tools":
                                # 更新 reply，采用 按字段组织的字典。
                                reply = {"tools": client.tools()}
                            # 分支条件：op 等于 文本 'call'。
                            elif op == "call":
                                # 更新 reply，采用 按字段组织的字典。
                                reply = {"result": client.call(str(req.get("tool") or ""),
                                                               dict(req.get("arguments") or {}))}
                            # 分支条件：op 等于 文本 'stop'。
                            elif op == "stop":
                                # _release_socket：执行release套接字，传入 。
                                _release_socket()
                                # conn.sendall：确保完整发送字节内容。
                                conn.sendall(b'{"ok":true}\n')
                                # 结束当前循环，转到循环后面的处理。
                                break
                            else:
                                # 更新 reply，采用 按字段组织的字典。
                                reply = {"error": f"unknown op {op!r}"}
                    # 捕获 Exception，在此执行对应的处理策略。
                    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                    except Exception as exc:  # noqa: BLE001
                        # 更新 reply，采用 按字段组织的字典。
                        reply = {"error": str(exc) or exc.__class__.__name__}
                    # dead：dead；此处设为 调用 _client_alive（client） 得到的结果 不成立。
                    dead = not _client_alive(client)
                    # 分支条件：dead。
                    if dead:
                        # Release the path before replying so the next call starts a fresh daemon right away.
                        # _release_socket：执行release套接字，传入 。
                        _release_socket()
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # conn.sendall：确保完整发送字节内容。
                        conn.sendall((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
                    # 捕获 OSError，在此执行对应的处理策略。
                    except OSError:
                        # 此分支不追加操作；是否继续或结束由外层流程决定。
                        pass
                    # 分支条件：dead。
                    if dead:
                        # 结束当前循环，转到循环后面的处理。
                        break
                # 更新 last_active，采用 读取当前时间戳：time。
                last_active = time.time()
    finally:
        # _release_socket：执行release套接字，传入 。
        _release_socket()
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# PersistentClient：集中管理PersistentClient相关状态与操作。
class PersistentClient:
    """Talks to a persistent stdio MCP daemon (starting it on demand); same interface as Client."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 name：当前名称。
    # 参数 spec：协议配置。
    # 参数 timeout：允许等待的最长时间。
    def __init__(self, name: str, spec: dict[str, Any], timeout: float = TIMEOUT_S) -> None:
        # self.name：当前名称；此处设为 name。
        # self.spec：协议配置；此处设为 spec。
        # self.timeout：允许等待的最长时间；此处设为 timeout。
        self.name, self.spec, self.timeout = name, spec, timeout
        # self.sock：网络套接字；此处设为 调用 _socket_path（name, spec） 得到的结果。
        self.sock = _socket_path(name, spec)

    # _ensure：确保；封装命令行 MCP 客户端中的这一处理环节。
    def _ensure(self) -> None:
        # 分支条件：检查路径是否存在：self.sock。
        if self.sock.exists():
            # sock_id：套接字标识；此处设为 调用 _socket_id（self.sock） 得到的结果。
            sock_id = _socket_id(self.sock)
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # _sock_call：执行套接字调用，传入 self.sock, 按字段组织的字典。
                _sock_call(self.sock, {"op": "ping"}, timeout=2.0)
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 捕获 (OSError, McpError, ValueError)，在此执行对应的处理策略。
            except (OSError, McpError, ValueError):
                # _unlink_socket：执行unlink套接字，传入 self.sock, sock_id。
                _unlink_socket(self.sock, sock_id)
        # The desktop app's bundled CLI is a frozen binary that takes Freehand's arguments, not Python's -m.
        # command：要执行的命令；此处设为 按 调用 getattr（sys, 文本 'frozen'） 得到的结果 选择两个候选值之一。
        command = ([sys.executable, "mcp", "_daemon", self.name] if getattr(sys, "frozen", False)
                   else pylaunch.module_command("freehand", "mcp", "_daemon", self.name))
        # subprocess.Popen：执行Popen，传入 command。
        subprocess.Popen(command, env=pylaunch.child_env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        # deadline：本次等待的截止时间；此处设为 由 time.time() + min(15.0, self.timeout) 计算得到的值。
        deadline = time.time() + min(15.0, self.timeout)
        # 循环条件：读取当前时间戳：time 小于 deadline；退出由条件变化、break 或返回控制。
        while time.time() < deadline:
            # 分支条件：检查路径是否存在：self.sock。
            if self.sock.exists():
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # _sock_call：执行套接字调用，传入 self.sock, 按字段组织的字典。
                    _sock_call(self.sock, {"op": "ping"}, timeout=2.0)
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # 捕获 (OSError, McpError, ValueError)，在此执行对应的处理策略。
                except (OSError, McpError, ValueError):
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
            # time.sleep：等待指定时间，避免立即重试造成忙循环。
            time.sleep(0.05)
        # 抛出 调用 McpError（文本 'the persistent server did not start in…） 得到的结果，让上层按错误路径处理。
        raise McpError("the persistent server did not start in time")

    # __enter__：进入 with 代码块时准备资源。
    def __enter__(self) -> "PersistentClient":
        # self._ensure：执行确保，传入 。
        self._ensure()
        # 将 self 返回给调用方；本函数到此结束。
        return self

    # __exit__：离开 with 代码块时释放资源，即使中途抛出异常也会执行。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    def __exit__(self, *exc: Any) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # tools：工具；封装命令行 MCP 客户端中的这一处理环节。
    def tools(self) -> list[dict[str, Any]]:
        # 将 构造列表（调用 _sock_call(self.sock, {'op': 'tools', 'timeo…） 返回给调用方；本函数到此结束。
        return list(_sock_call(self.sock, {"op": "tools", "timeout": self.timeout}, self.timeout).get("tools") or [])

    # call：调用；封装命令行 MCP 客户端中的这一处理环节。
    # 参数 tool：工具。
    # 参数 arguments：调用参数。
    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        # payload：传输或事件载荷；此处设为 按字段组织的字典。
        payload = {"op": "call", "tool": tool, "arguments": arguments, "timeout": self.timeout}
        # 将 构造字典副本或新字典（从 _sock_call(self.sock, payload, self.timeout) …） 返回给调用方；本函数到此结束。
        return dict(_sock_call(self.sock, payload, self.timeout).get("result") or {})


# open_client：按服务配置选传输并完成初始化，使命令行发现和调用共用连接逻辑。
# 参数 name：当前名称。
# 参数 spec：协议配置。
# 参数 timeout：允许等待的最长时间。
def open_client(name: str, spec: dict[str, Any], timeout: float = TIMEOUT_S) -> Any:
    """Use PersistentClient when *spec* opts into persistent stdio mode on a POSIX host, else a fresh Client."""
    # 分支条件：文本 '_acp_socket' 属于 spec。
    if "_acp_socket" in spec:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.acp_mcp import Remote
        # 将 调用 Remote（name, spec） 得到的结果 返回给调用方；本函数到此结束。
        return Remote(name, spec, timeout)
    # 分支条件：从 spec 读取键 文本 'persistent'，缺失时得到 None 且 从 spec 读取键 'url'，缺失时得到 None 不成立 且 调用 hasattr（socket, 文本 'AF…。
    if spec.get("persistent") and not spec.get("url") and hasattr(socket, "AF_UNIX"):
        # 将 调用 PersistentClient（name, spec） 得到的结果 返回给调用方；本函数到此结束。
        return PersistentClient(name, spec, timeout=timeout)
    # 将 调用 Client（name, spec） 得到的结果 返回给调用方；本函数到此结束。
    return Client(name, spec, timeout=timeout)


# result_text：把文本与附件结果整理为命令输出，必要时把二进制内容保存到文件。
# 参数 result：处理结果。
# 参数 save_dir：保存目录。
def result_text(result: dict[str, Any], save_dir: Path | None = None) -> str:
    """A tool's result as text: its text parts, and for anything else (an image, a resource) where it was saved or
    what it is."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import base64
    # out：逐步构建的输出；此处设为 空列表。
    out: list[str] = []
    # 遍历 从 result 读取键 文本 'content'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
    # 循环变量 part：当前内容片段。
    for part in result.get("content") or []:
        # 分支条件：调用 isinstance（part, dict） 得到的结果 不成立。
        if not isinstance(part, dict):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # kind：条目或事件类型；此处设为 从 part 读取键 文本 'type'，缺失时得到 None。
        kind = part.get("type")
        # 分支条件：kind 等于 文本 'text'。
        if kind == "text":
            # out.append：追加到集合，留给后续步骤处理。
            out.append(str(part.get("text", "")))
        # 分支条件：kind 属于 包含 2 项的元组 且 从 part 读取键 文本 'data'，缺失时得到 None。
        elif kind in ("image", "audio") and part.get("data"):
            # mime：内容的媒体类型；此处设为 转换成文本（从 part 读取键 'mimeType'，缺失时得到 None 或 文本 'applicat…）。
            mime = str(part.get("mimeType") or "application/octet-stream")
            # subtype：subtype；此处设为 按 文本 '/' 属于 mime 选择两个候选值之一。
            subtype = mime.split("/", 1)[1] if "/" in mime else mime
            # raw_ext：原始扩展名；此处设为 转成小写便于比较：subtype.split('+', 1)[0].split(';', 1)[0].strip()。
            raw_ext = subtype.split("+", 1)[0].split(";", 1)[0].strip().lower()
            # ext：扩展名；此处设为 按 检查整个文本是否符合规则：_SAFE_EXT（raw_ext） 选择两个候选值之一。
            ext = raw_ext if _SAFE_EXT.fullmatch(raw_ext) else "bin"
            # folder：项目目录；此处设为 save_dir 或 构造路径对象（调用 tempfile.mkdtemp 得到的结果）。
            folder = save_dir or Path(tempfile.mkdtemp(prefix="freehand-mcp-"))
            # path：文件或资源路径；此处设为 由 folder / f'{kind}-{len(out) + 1}.{ext}' 计算得到的值。
            path = folder / f"{kind}-{len(out) + 1}.{ext}"
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # path.write_bytes：将原始字节保存到磁盘。
                path.write_bytes(base64.b64decode(part["data"]))
                # out.append：追加到集合，留给后续步骤处理。
                out.append(f"[{kind} ({mime}) saved to {path}]")
            # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except (OSError, ValueError) as exc:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(f"[{kind} ({mime}) could not be saved: {exc}]")
        # 分支条件：kind 等于 文本 'resource' 且 调用 isinstance（从 part 读取键 'resource'，缺失时得到 None, dict） 得到的结果。
        elif kind == "resource" and isinstance(part.get("resource"), dict):
            # res：res；此处设为 part 中 文本 'resource' 对应的部分。
            res = part["resource"]
            # out.append：追加到集合，留给后续步骤处理。
            out.append(str(res.get("text")) if res.get("text") is not None else f"[resource {res.get('uri')}]")
        # 分支条件：kind 等于 文本 'resource_link'。
        elif kind == "resource_link":
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f"[resource {part.get('uri')}]")
        else:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(json.dumps(part, ensure_ascii=False))
    # 分支条件：out 不成立 且 从 result 读取键 'structuredContent'，缺失时得到 None 不是同一对象 空值 None。
    if not out and result.get("structuredContent") is not None:
        # out.append：追加到集合，留给后续步骤处理。
        out.append(json.dumps(result["structuredContent"], ensure_ascii=False, indent=1))
    # 将 拼接片段：'\n'（out） 返回给调用方；本函数到此结束。
    return "\n".join(out)


# note：说明；封装命令行 MCP 客户端中的这一处理环节。
# 参数 names：名称集合。
# 参数 command：要执行的命令。
def note(names: list[str], command: str) -> str:
    """What a session's first message says about the servers: their names, and how bash reaches them."""
    # 将 由 f"<mcp_servers>\nMCP servers the person has set up, reached f… 计算得到的值 返回给调用方；本函数到此结束。
    # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
    return ("<mcp_servers>\nMCP servers the person has set up, reached from bash: "
            f"`{command} tools <server>` lists a server's tools, `{command} tools <server> <tool>` shows one with its "
            f"input schema, and `{command} call <server> <tool> '<JSON arguments>'` calls it.\n"
            + "\n".join(f"- {n}" for n in names) + "\n</mcp_servers>")
