# 中文导读｜编辑器私有 MCP 连接：管理编辑器传入、只在本次 ACP 生命周期内存在的 MCP 服务配置和后台代理。
# 主流程：校验客户端配置 → 建立私有绑定 → Broker 分配连接槽位 → worker 转发调用 → 生命周期结束时释放。
# 设计原因：客户端注入的 MCP 设置不能永久污染用户全局配置；进程隔离让运行时继续保持 Python 3.9 和标准库边界。
"""Private, lifetime-bound MCP connections supplied by an ACP client.

Only names and a socket address are persisted. Connection details travel over private pipes, never argv or config.
A separate process group per server lets cancellation stop HTTP requests as well as stdio server descendants.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from freehand import mcp, session
from freehand.runtime import pylaunch

# MAX_BYTES：最大字节常量，集中定义以保持各处使用一致；此处设为 由 16 * 1024 * 1024 计算得到的值。
MAX_BYTES = 16 * 1024 * 1024
# MARKER：标记常量，集中定义以保持各处使用一致；此处设为 文本 '.state/acp-mcp.json'。
MARKER = ".state/acp-mcp.json"


# validate：校验；封装编辑器私有 MCP 连接中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 cwd：命令执行的工作目录。
def validate(raw: Any, cwd: Path) -> dict[str, dict[str, Any]]:
    # 分支条件：调用 isinstance（raw, list） 得到的结果 不成立 或 计算长度（raw） 大于 64。
    if not isinstance(raw, list) or len(raw) > 64:
        # 抛出 调用 ValueError（文本 'mcpServers must be a list of at most 6…） 得到的结果，让上层按错误路径处理。
        raise ValueError("mcpServers must be a list of at most 64 servers.")
    # out：逐步构建的输出；此处设为 空字典。
    out = {}
    # global_names：global名称；此处设为 调用 mcp.servers（调用 session.load_settings 得到的结果） 得到的结果。
    global_names = mcp.servers(session.load_settings())
    # 遍历 raw；逐项处理以保留条目之间的对应关系。
    # 循环变量 item：当前条目。
    for item in raw:
        # 分支条件：调用 isinstance（item, dict） 得到的结果 不成立。
        if not isinstance(item, dict):
            # 抛出 调用 ValueError（文本 'Each MCP server must be an object.'） 得到的结果，让上层按错误路径处理。
            raise ValueError("Each MCP server must be an object.")
        # name：当前名称；此处设为 从 item 读取键 文本 'name'，缺失时得到 None。
        name = item.get("name")
        # 分支条件：调用 isinstance（name, str） 得到的结果 不成立 或 检查整个文本是否符合规则：re（'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name） 不成立。
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
            # 抛出 调用 ValueError（文本 'MCP names must use letters, digits, un…） 得到的结果，让上层按错误路径处理。
            raise ValueError("MCP names must use letters, digits, underscore, dot or hyphen.")
        # 分支条件：name 属于 out 或 name 属于 global_names。
        if name in out or name in global_names:
            # 抛出 调用 ValueError（文本 'MCP server names must be unique and mu…） 得到的结果，让上层按错误路径处理。
            raise ValueError("MCP server names must be unique and must not shadow global servers.")
        # kind：条目或事件类型；此处设为 从 item 读取键 文本 'type'，缺失时用 文本 'stdio'。
        kind = item.get("type", "stdio")
        # field：字段；此处设为 按 kind 等于 文本 'http' 选择两个候选值之一。
        field = "headers" if kind == "http" else "env"
        # pairs：配对；此处设为 从 item 读取键 field，缺失时得到 None。
        pairs = item.get(field)
        # 分支条件：调用 isinstance（pairs, list） 得到的结果 不成立。
        if not isinstance(pairs, list):
            # 抛出 调用 ValueError（文本 'MCP env/headers must be lists of name/…） 得到的结果，让上层按错误路径处理。
            raise ValueError("MCP env/headers must be lists of name/value pairs.")
        # values：值集合；此处设为 空字典。
        values = {}
        # 遍历 pairs；逐项处理以保留条目之间的对应关系。
        # 循环变量 pair：配对。
        for pair in pairs:
            # 分支条件：调用 isinstance（pair, dict） 得到的结果 不成立 或 调用 isinstance（pair.get('name'), str） 得到的结果 不成立 或 pair 中
            # 'name…。
            if (not isinstance(pair, dict) or not isinstance(pair.get("name"), str) or not pair["name"]
                    or not isinstance(pair.get("value"), str) or pair["name"] in values
                    or "\x00" in pair["name"] + pair["value"]):
                # 抛出 调用 ValueError（文本 'Invalid MCP env/header pair.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("Invalid MCP env/header pair.")
            # 分支条件：kind 等于 文本 'http' 且 （re.fullmatch("[!#$%&'*+.^_`|~0-9A-Za-z-]+", pair['name']) 不成立 或 调用 any（(c in
            # p…。
            # 推导式变量 c：从 '\r\n' 逐项取得；仅在本推导式中使用。
            if kind == "http" and (not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", pair["name"])
                                   or any(c in pair["value"] for c in "\r\n")):
                # 抛出 调用 ValueError（文本 'Invalid MCP HTTP header.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("Invalid MCP HTTP header.")
            # 更新 values[pair['name']]，写入 pair 中 文本 'value' 对应的部分。
            values[pair["name"]] = pair["value"]
        # 分支条件：kind 等于 文本 'http'。
        if kind == "http":
            # url：目标 URL；此处设为 从 item 读取键 文本 'url'，缺失时得到 None。
            url = item.get("url")
            # 分支条件：调用 isinstance（url, str） 得到的结果 不成立。
            if not isinstance(url, str):
                # 抛出 调用 ValueError（文本 'MCP HTTP servers require a URL.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("MCP HTTP servers require a URL.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # parsed：解析结果；此处设为 调用 urlsplit（url） 得到的结果。
                parsed = urlsplit(url)
                # valid：有效；此处设为 parsed.scheme 属于 包含 2 项的元组 且 parsed.hostname 且 parsed.fragment 不成立。
                valid = parsed.scheme in ("http", "https") and parsed.hostname and not parsed.fragment
                # 更新 valid，采用 valid 且 parsed.username 不成立 且 parsed.password 不成立 且 parsed.port 不等于 0。
                valid = valid and not parsed.username and not parsed.password and parsed.port != 0
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # 更新 valid，采用 假值 False。
                valid = False
            # 分支条件：valid 不成立。
            if not valid:
                # 抛出 调用 ValueError（文本 'MCP URLs must use HTTP(S), without use…） 得到的结果，让上层按错误路径处理。
                raise ValueError("MCP URLs must use HTTP(S), without userinfo or fragments.")
            # spec：协议配置；此处设为 按字段组织的字典。
            spec = {"url": url, "headers": values}
        # 分支条件：kind 等于 文本 'stdio'。
        elif kind == "stdio":
            # command：要执行的命令；此处设为 从 item 读取键 文本 'command'，缺失时得到 None。
            # args：解析后的参数；此处设为 从 item 读取键 文本 'args'，缺失时得到 None。
            command, args = item.get("command"), item.get("args")
            # 分支条件：调用 isinstance（command, str） 得到的结果 不成立 或 command 不成立 或 文本 '\x00' 属于 command 或 调用 isinstance（args,
            # li…。
            # 推导式变量 a：从 args 逐项取得；仅在本推导式中使用。
            # 推导式变量 key：从 values 逐项取得；仅在本推导式中使用。
            if (not isinstance(command, str) or not command or "\x00" in command
                    or not isinstance(args, list) or any(not isinstance(a, str) or "\x00" in a for a in args)
                    or any("=" in key for key in values)):
                # 抛出 调用 ValueError（文本 'MCP stdio servers require command, arg…） 得到的结果，让上层按错误路径处理。
                raise ValueError("MCP stdio servers require command, args and env.")
            # 更新 spec，采用 按字段组织的字典。
            spec = {"command": command, "args": args, "env": values, "cwd": str(cwd)}
        else:
            # 抛出 调用 ValueError（文本 'Only MCP stdio and Streamable HTTP are…） 得到的结果，让上层按错误路径处理。
            raise ValueError("Only MCP stdio and Streamable HTTP are supported, not legacy SSE.")
        # 更新 out[name]，写入 按字段组织的字典。
        out[name] = {**spec, "_literal": True}
    # 将 out 返回给调用方；本函数到此结束。
    return out


# metadata：元数据；封装编辑器私有 MCP 连接中的这一处理环节。
# 参数 directory：目标目录。
def metadata(directory: Path) -> dict[str, Any]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：directory / 'session.json'）。
        data = json.loads((directory / "session.json").read_text(encoding="utf-8"))
        # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
        if not isinstance(data, dict):
            # 抛出 ValueError，让上层按错误路径处理。
            raise ValueError
        # 将 data 返回给调用方；本函数到此结束。
        return data
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# binding：绑定；封装编辑器私有 MCP 连接中的这一处理环节。
# 参数 directory：目标目录。
# 参数 reconnect：reconnect。
def binding(directory: Path, *, reconnect: bool = False) -> dict[str, Any] | None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # info：当前对象的说明信息；此处设为 调用 metadata（directory） 得到的结果。
        info = metadata(directory)
        # historic：historic；此处设为 从 info 读取键 文本 'acp_mcp_names'，缺失时用 空列表。
        historic = info.get("acp_mcp_names", [])
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：directory / MARKER）。
            data = json.loads((directory / MARKER).read_text(encoding="utf-8"))
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 分支条件：文本 'acp_mcp_names' 不属于 info。
            if "acp_mcp_names" not in info:
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 分支条件：reconnect 不成立。
            if not reconnect:
                # 抛出 ValueError，让上层按错误路径处理。
                raise ValueError
            # 更新 data，采用 按字段组织的字典。
            data = {"names": [], "removed": historic, "socket": ""}
        # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立 或 调用 isinstance（data['names'], list） 得到的结果 不成立 或 调用 isinstance（…。
        if not isinstance(data, dict) or not isinstance(data["names"], list) or not isinstance(data["socket"], str):
            # 抛出 ValueError，让上层按错误路径处理。
            raise ValueError
        # names：名称集合；此处设为 由 data['names'] + data.get('removed', []) + historic 计算得到的值。
        names = data["names"] + data.get("removed", []) + historic
        # 分支条件：调用 any（遍历并筛选后生成 not isinstance(n, str) or not re.fullm…） 得到的结果。
        # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
        if any(not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", n) for n in names):
            # 抛出 ValueError，让上层按错误路径处理。
            raise ValueError
        # 更新 data['removed']，写入 排序后生成新列表（由 set(names) - set(data['names']) 计算得到的值）。
        data["removed"] = sorted(set(names) - set(data["names"]))
        # 将 data 返回给调用方；本函数到此结束。
        return data
    # 捕获 (OSError, ValueError, KeyError, TypeError)，在此执行对应的处理策略。
    except (OSError, ValueError, KeyError, TypeError):
        # 抛出 调用 mcp.McpError（文本 'The session MCP binding is unreadable;…） 得到的结果，让上层按错误路径处理。
        raise mcp.McpError("The session MCP binding is unreadable; reconnect the ACP client.") from None


# servers：servers；封装编辑器私有 MCP 连接中的这一处理环节。
# 参数 settings：用户设置。
# 参数 directory：目标目录。
def servers(settings: dict[str, Any], directory: Path) -> dict[str, dict[str, Any]]:
    # known：已经掌握的映射或集合；此处设为 调用 mcp.servers（settings） 得到的结果。
    known = mcp.servers(settings)
    # bound：边界；此处设为 调用 binding（directory） 得到的结果。
    bound = binding(directory)
    # 分支条件：bound 不是同一对象 空值 None。
    if bound is not None:
        # Tombstones prevent removed client servers from silently becoming global servers on a later load.
        # 遍历 构造去重集合（由 bound['names'] + bound.get('removed', []) 计算得…）；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in set(bound["names"] + bound.get("removed", [])):
            # 更新 known[name]，写入 按字段组织的字典。
            known[name] = {"_acp_socket": bound["socket"], "_acp_removed": name not in bound["names"]}
    # 将 known 返回给调用方；本函数到此结束。
    return known


# Remote：集中管理Remote相关状态与操作。
class Remote:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 name：当前名称。
    # 参数 spec：协议配置。
    # 参数 timeout：允许等待的最长时间。
    def __init__(self, name: str, spec: dict[str, Any], timeout: float):
        # self.name：当前名称；此处设为 name。
        # self.spec：协议配置；此处设为 spec。
        # self.timeout：允许等待的最长时间；此处设为 timeout。
        self.name, self.spec, self.timeout = name, spec, timeout

    # __enter__：进入 with 代码块时准备资源。
    def __enter__(self) -> Remote:
        # 将 self 返回给调用方；本函数到此结束。
        return self

    # __exit__：离开 with 代码块时释放资源，即使中途抛出异常也会执行。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    def __exit__(self, *exc: Any) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # request：请求；封装编辑器私有 MCP 连接中的这一处理环节。
    # 参数 method：方法。
    # 参数 params：调用参数。
    def request(self, method: str, **params: Any) -> Any:
        # 分支条件：从 self.spec 读取键 文本 '_acp_removed'，缺失时得到 None。
        if self.spec.get("_acp_removed"):
            # 抛出 调用 mcp.McpError（文本 'This MCP server is no longer supplied …） 得到的结果，让上层按错误路径处理。
            raise mcp.McpError("This MCP server is no longer supplied by the ACP client.")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 mcp._sock_call（构造路径对象（self.spec['_acp_socket']）, 按字段组织的字典） 得到的结果 中 文本 'result' 对应的部分
            # 返回给调用方；本函数到此结束。
            return mcp._sock_call(Path(self.spec["_acp_socket"]),
                                  {"name": self.name, "method": method, "timeout": self.timeout, **params},
                                  self.timeout + 2)["result"]
        # 捕获 (OSError, ValueError, KeyError, mcp.McpError)，在此执行对应的处理策略。
        except (OSError, ValueError, KeyError, mcp.McpError):
            # 抛出 调用 mcp.McpError（文本 'Session MCP request failed or disconne…） 得到的结果，让上层按错误路径处理。
            raise mcp.McpError("Session MCP request failed or disconnected; reconnect the ACP client.") from None

    # tools：工具；封装编辑器私有 MCP 连接中的这一处理环节。
    def tools(self) -> list[dict[str, Any]]:
        # 将 调用 self.request（文本 'tools'） 得到的结果 返回给调用方；本函数到此结束。
        return self.request("tools")

    # call：调用；封装编辑器私有 MCP 连接中的这一处理环节。
    # 参数 tool：工具。
    # 参数 arguments：调用参数。
    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        # 将 调用 self.request（文本 'call'） 得到的结果 返回给调用方；本函数到此结束。
        return self.request("call", tool=tool, arguments=arguments)


# Slot：集中管理Slot相关状态与操作。
class Slot:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 name：当前名称。
    # 参数 spec：协议配置。
    def __init__(self, name: str, spec: dict[str, Any]):
        # self.name：当前名称；此处设为 name。
        # self.spec：协议配置；此处设为 spec。
        self.name, self.spec = name, spec
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self.guard：guard；此处设为 创建可重入互斥锁：threading。
        self.guard = threading.RLock()
        # self.proc：正在运行的子进程；此处设为 空值 None。
        self.proc: subprocess.Popen | None = None
        # self.active：活跃；此处设为 假值 False。
        self.active = False
        # self.replies：replies；此处设为 调用 queue.Queue 得到的结果。
        self.replies: queue.Queue = queue.Queue(maxsize=1)

    # stop：停止；封装编辑器私有 MCP 连接中的这一处理环节。
    def stop(self) -> None:
        # 进入受管理区域：self.guard；退出时由上下文管理器收尾。
        with self.guard:
            # proc：正在运行的子进程；此处设为 self.proc。
            # self.proc：正在运行的子进程；此处设为 空值 None。
            proc, self.proc = self.proc, None
            # 分支条件：proc。
            if proc:
                # Killing the whole group also closes any browser/MCP descendants started by the server.
                # 进入受管理区域：调用 contextlib.suppress（ProcessLookupError） 得到的结果；退出时由上下文管理器收尾。
                with contextlib.suppress(ProcessLookupError):
                    # os.killpg：终止整个进程组，避免遗留子进程。
                    os.killpg(proc.pid, signal.SIGKILL)
                # proc.wait：等待操作结束或收到信号。
                proc.wait()
                # proc.stdin.close：关闭资源，释放连接或文件句柄。
                proc.stdin.close()
                # proc.stdout.close：关闭资源，释放连接或文件句柄。
                proc.stdout.close()

    # request：请求；封装编辑器私有 MCP 连接中的这一处理环节。
    # 参数 msg：当前消息。
    # 参数 allowed：允许。
    def request(self, msg: dict[str, Any], allowed: Callable[[], bool]) -> Any:
        # Do not execute queued tool calls after their CLI process has timed out or its turn was cancelled.
        # 分支条件：调用 self.lock.acquire 得到的结果 不成立。
        if not self.lock.acquire(blocking=False):
            # 抛出 调用 mcp.McpError（文本 'This session MCP server is busy.'） 得到的结果，让上层按错误路径处理。
            raise mcp.McpError("This session MCP server is busy.")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：self.guard；退出时由上下文管理器收尾。
            with self.guard:
                # 分支条件：调用 allowed 得到的结果 不成立。
                if not allowed():
                    # 抛出 调用 mcp.McpError（文本 'Session MCP request cancelled.'） 得到的结果，让上层按错误路径处理。
                    raise mcp.McpError("Session MCP request cancelled.")
                # self.active：活跃；此处设为 真值 True。
                self.active = True
                # 分支条件：self.proc 是同一对象 空值 None。
                if self.proc is None:
                    # self.replies：replies；此处设为 调用 queue.Queue 得到的结果。
                    self.replies = queue.Queue(maxsize=1)
                    # a frozen desktop CLI has no -m: its entry point (desktop/bundle_entry.py) runs the worker
                    # command：要执行的命令；此处设为 按 调用 getattr（sys, 文本 'frozen'） 得到的结果 选择两个候选值之一。
                    command = ([sys.executable, "__acp_mcp__"] if getattr(sys, "frozen", False)
                               else pylaunch.module_command("freehand.acp_mcp"))
                    # self.proc：正在运行的子进程；此处设为 启动可监控的子进程：subprocess（command）。
                    self.proc = subprocess.Popen(command, env=pylaunch.child_env(),
                                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                 stderr=subprocess.DEVNULL, start_new_session=True)
                    # proc：正在运行的子进程；此处设为 self.proc。
                    # replies：replies；此处设为 self.replies。
                    proc, replies = self.proc, self.replies
                    # proc.stdin.write：把内容写到目标流。
                    proc.stdin.write((json.dumps({"name": self.name, "spec": self.spec}) + "\n").encode())

                    # read：读取；封装编辑器私有 MCP 连接中的这一处理环节。
                    def read() -> None:
                        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                        try:
                            # 循环条件：(line := proc.stdout.readline(MAX_BYTES + 1))；退出由条件变化、break 或返回控制。
                            # line：当前一行文本；在条件计算时保存 调用 proc.stdout.readline（由 MAX_BYTES + 1 计算得到的值） 得到的结果。
                            while line := proc.stdout.readline(MAX_BYTES + 1):
                                # replies.put：执行put，传入 line。
                                replies.put(line)
                        # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
                        except (OSError, ValueError):
                            # 此分支不追加操作；是否继续或结束由外层流程决定。
                            pass
                        finally:
                            # 进入受管理区域：调用 contextlib.suppress（queue.Full） 得到的结果；退出时由上下文管理器收尾。
                            with contextlib.suppress(queue.Full):
                                # replies.put_nowait：执行putnowait，传入 b''。
                                replies.put_nowait(b"")

                    # threading.Thread(target=read, daemon=True).start：启动后台操作。
                    threading.Thread(target=read, daemon=True).start()
                # 更新 proc，采用 self.proc。
                proc = self.proc
                # proc.stdin.write：把内容写到目标流。
                proc.stdin.write((json.dumps(msg) + "\n").encode())
                # proc.stdin.flush：把缓冲内容提交到目标。
                proc.stdin.flush()
            # raw：尚未解析或规范化的原始输入；此处设为 从 self.replies 读取键 ，缺失时得到 None。
            raw = self.replies.get(timeout=max(.1, min(float(msg.get("timeout", 120)), 120)))
            # result：处理结果；此处设为 解析 JSON 文本：json（raw）。
            result = json.loads(raw)
            # 分支条件：文本 'error' 属于 result。
            if "error" in result:
                # 抛出 调用 mcp.McpError（文本 'Session MCP request failed.'） 得到的结果，让上层按错误路径处理。
                raise mcp.McpError("Session MCP request failed.")
            # 将 result 中 文本 'result' 对应的部分 返回给调用方；本函数到此结束。
            return result["result"]
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # self.stop：执行停止，传入 。
            self.stop()
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        finally:
            # 更新 self.active，采用 假值 False。
            self.active = False
            # self.lock.release：释放占用资源或锁，让其他等待方能够继续。
            self.lock.release()


# Broker：集中管理Broker相关状态与操作。
class Broker:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 directory：目标目录。
    # 参数 specs：协议定义。
    def __init__(self, directory: Path, specs: dict[str, dict[str, Any]]):
        # self.directory：目标目录；此处设为 directory。
        self.directory = directory
        # state：当前状态；此处设为 由 directory / '.state' 计算得到的值。
        state = directory / ".state"
        # state.mkdir：创建所需目录。
        state.mkdir(exist_ok=True)
        # self.lease：lease；此处设为 调用 (state / 'acp.lock').open（文本 'a'） 得到的结果。
        self.lease = (state / "acp.lock").open("a")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # fcntl.flock：执行flock，传入 self.lease, 由 fcntl.LOCK_EX | fcntl.LOCK_NB 计算得到的值。
            fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # self.lease.close：关闭资源，释放连接或文件句柄。
            self.lease.close()
            # 抛出 调用 ValueError（文本 'This session is already connected to a…） 得到的结果，让上层按错误路径处理。
            raise ValueError("This session is already connected to another ACP client.") from None
        # self.closed：closed；此处设为 创建跨线程信号：threading。
        self.closed = threading.Event()
        # self.epoch：epoch；此处设为 0。
        self.epoch = 0
        # self.capacity：capacity；此处设为 调用 threading.BoundedSemaphore（32） 得到的结果。
        self.capacity = threading.BoundedSemaphore(32)
        # self.slots：连接槽；此处设为 遍历并筛选后生成 Slot(name, spec)。
        # 推导式变量 name：从 specs.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 spec：从 specs.items() 逐项取得；仅在本推导式中使用。
        self.slots = {name: Slot(name, spec) for name, spec in specs.items()}
        # self.root：根目录或入口节点；此处设为 空值 None。
        self.root: Path | None = None
        # self.sock：网络套接字；此处设为 空值 None。
        self.sock: socket.socket | None = None
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # old：旧值或旧状态；此处设为 调用 binding（directory） 得到的结果 或 空字典。
            old = binding(directory, reconnect=True) or {}
            # 更新 self.root，采用 构造路径对象（调用 tempfile.mkdtemp 得到的结果）。
            self.root = Path(tempfile.mkdtemp(prefix="freehand-acp-", dir="/tmp"))
            # self.path：文件或资源路径；此处设为 由 self.root / 'mcp.sock' 计算得到的值。
            self.path = self.root / "mcp.sock"
            # 更新 self.sock，采用 调用 socket.socket（socket.AF_UNIX, socket.SOCK_STREAM） 得到的结果。
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            # self.sock.bind：执行bind，传入 转换成文本（self.path）。
            self.sock.bind(str(self.path))
            # self.sock.listen：执行监听，传入 16。
            self.sock.listen(16)
            # self.sock.settimeout：执行settimeout，传入 0.1。
            self.sock.settimeout(.1)
            # removed：被移除的条目或数量；此处设为 排序后生成新列表（由 set(old.get('names', []) + old.get('removed',…）。
            removed = sorted(set(old.get("names", []) + old.get("removed", [])) - specs.keys())
            # Keep names outside transient state too: losing the socket marker must not enable global fallback.
            # info：当前对象的说明信息；此处设为 调用 metadata（directory） 得到的结果。
            info = metadata(directory)
            # 更新 info['acp_mcp_names']，写入 排序后生成新列表（由 set(removed) | specs.keys() 计算得到的值）。
            info["acp_mcp_names"] = sorted(set(removed) | specs.keys())
            # session._atomic_write_json：执行原子写入写入JSON，传入 由 directory / 'session.json' 计算得到的值, info。
            session._atomic_write_json(directory / "session.json", info)
            # session._atomic_write_json：执行原子写入写入JSON，传入 由 directory / MARKER 计算得到的值, 按字段组织的字典。
            session._atomic_write_json(directory / MARKER, {"socket": str(self.path), "names": list(specs),
                                                           "removed": removed})
            # self.thread：thread；此处设为 调用 threading.Thread 得到的结果。
            self.thread = threading.Thread(target=self.serve, name="freehand-acp-mcp", daemon=True)
            # self.thread.start：启动后台操作。
            self.thread.start()
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # 分支条件：self.sock。
            if self.sock:
                # self.sock.close：关闭资源，释放连接或文件句柄。
                self.sock.close()
            # 分支条件：self.root。
            if self.root:
                # shutil.rmtree：执行rmtree，传入 self.root。
                shutil.rmtree(self.root)
            # self.lease.close：关闭资源，释放连接或文件句柄。
            self.lease.close()
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise

    # serve：提供服务；封装编辑器私有 MCP 连接中的这一处理环节。
    def serve(self) -> None:
        # 循环条件：调用 self.closed.is_set 得到的结果 不成立；退出由条件变化、break 或返回控制。
        while not self.closed.is_set():
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # conn：连接；此处设为 调用 self.sock.accept 得到的结果。
                # _：内部辅助操作；此处设为 调用 self.sock.accept 得到的结果。
                conn, _ = self.sock.accept()
            # 捕获 socket.timeout，在此执行对应的处理策略。
            except socket.timeout:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 结束当前循环，转到循环后面的处理。
                break
            # 分支条件：调用 self.capacity.acquire 得到的结果 不成立。
            if not self.capacity.acquire(blocking=False):
                # conn.close：关闭资源，释放连接或文件句柄。
                conn.close()
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # threading.Thread(target=self.handle, args=(conn, self.epoch),…：执行epoch),…，传入 。
            threading.Thread(target=self.handle, args=(conn, self.epoch), daemon=True).start()

    # handle：处理；封装编辑器私有 MCP 连接中的这一处理环节。
    # 参数 conn：连接。
    # 参数 epoch：epoch。
    def handle(self, conn: socket.socket, epoch: int) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：conn；退出时由上下文管理器收尾。
            with conn:
                # conn.settimeout：执行settimeout，传入 5。
                conn.settimeout(5)
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 进入受管理区域：调用 conn.makefile（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
                    # 区域变量 stream：流式连接。
                    with conn.makefile("rb") as stream:
                        # msg：当前消息；此处设为 解析 JSON 文本：json（调用 stream.readline（由 MAX_BYTES + 1 计算得到的值） 得到的结果）。
                        msg = json.loads(stream.readline(MAX_BYTES + 1))
                    # 分支条件：调用 self.closed.is_set 得到的结果。
                    if self.closed.is_set():
                        # 将 空值 返回给调用方；本函数到此结束。
                        return
                    # result：处理结果；此处设为 调用 self.slots[msg['name']].request（msg, 延后调用的匿名函数） 得到的结果。
                    result = self.slots[msg["name"]].request(
                        msg, lambda: not self.closed.is_set() and self.epoch == epoch)
                    # answer：回答；此处设为 按字段组织的字典。
                    answer = {"result": result}
                # 捕获 Exception，在此执行对应的处理策略。
                except Exception:
                    # Servers can put authorization headers or URLs in their errors. Never echo those to the model.
                    # 更新 answer，采用 按字段组织的字典。
                    answer = {"error": "Session MCP request failed."}
                # 进入受管理区域：调用 contextlib.suppress（OSError） 得到的结果；退出时由上下文管理器收尾。
                with contextlib.suppress(OSError):
                    # conn.sendall：确保完整发送字节内容。
                    conn.sendall((json.dumps(answer) + "\n").encode())
        finally:
            # self.capacity.release：释放占用资源或锁，让其他等待方能够继续。
            self.capacity.release()

    # cancel：取消；封装编辑器私有 MCP 连接中的这一处理环节。
    def cancel(self) -> None:
        # 更新 self.epoch：self.epoch += 1；在原有值上应用本次变化。
        self.epoch += 1
        # 遍历 调用 self.slots.values 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 slot：连接槽。
        for slot in self.slots.values():
            # 分支条件：slot.active。
            if slot.active:
                # slot.stop：执行停止，传入 。
                slot.stop()

    # close：关闭；封装编辑器私有 MCP 连接中的这一处理环节。
    def close(self) -> None:
        # self.closed.set：发出信号或设置状态，通知其他等待方。
        self.closed.set()
        # self.sock.close：关闭资源，释放连接或文件句柄。
        self.sock.close()
        # 遍历 调用 self.slots.values 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 slot：连接槽。
        for slot in self.slots.values():
            # slot.stop：执行停止，传入 。
            slot.stop()
        # self.thread.join：等待工作线程或进程结束。
        self.thread.join(1)
        # shutil.rmtree：执行rmtree，传入 self.root。
        shutil.rmtree(self.root)
        # self.lease.close：关闭资源，释放连接或文件句柄。
        self.lease.close()


# worker：工作进程；封装编辑器私有 MCP 连接中的这一处理环节。
def worker() -> None:
    # hello：hello；此处设为 解析 JSON 文本：json（调用 sys.stdin.buffer.readline（由 MAX_BYTES + 1 计算…）。
    hello = json.loads(sys.stdin.buffer.readline(MAX_BYTES + 1))
    # 进入受管理区域：调用 mcp.Client（hello 中 文本 'name' 对应的部分, hello 中 文本 'spec' 对应的部分） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 client：客户端实例或客户端标识。
    with mcp.Client(hello["name"], hello["spec"]) as client:
        # 遍历 sys.stdin.buffer；逐项处理以保留条目之间的对应关系。
        # 循环变量 raw：尚未解析或规范化的原始输入。
        for raw in sys.stdin.buffer:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # msg：当前消息；此处设为 解析 JSON 文本：json（raw）。
                msg = json.loads(raw)
                # result：处理结果；此处设为 按 msg 中 'method' 对应的部分 等于 文本 'tools' 选择两个候选值之一。
                result = (client.tools() if msg["method"] == "tools"
                          else client.call(msg["tool"], msg["arguments"]))
                # reply：模型回复或服务响应；此处设为 按字段组织的字典。
                reply = {"result": result}
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:
                # 更新 reply，采用 按字段组织的字典。
                reply = {"error": "Session MCP request failed."}
            # sys.stdout.write：把内容写到目标流。
            sys.stdout.write(json.dumps(reply) + "\n")
            # sys.stdout.flush：把缓冲内容提交到目标。
            sys.stdout.flush()


# main：主入口；封装编辑器私有 MCP 连接中的这一处理环节。
def main() -> None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # worker：执行工作进程，传入 。
        worker()
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:
        # sys.exit：执行退出，传入 1。
        sys.exit(1)


# 只在直接运行此文件时启动入口；作为模块导入时不会自动执行任务。
if __name__ == "__main__":
    # main：执行主入口，传入 。
    main()
