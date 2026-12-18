# 中文导读｜本机 HTTP 服务：提供静态网页、会话 JSON API、事件流、文件访问和工作台操作。
# 主流程：make_server 创建 Hub 与 Handler → 验证请求来源和认证 → 路由到 Controller 或 Workbench → 返回 JSON 或事件流。
# 设计原因：浏览器只是客户端；文件路径和资源票据仍在服务端校验。HTML 预览使用另一个 origin，避免项目页面获得应用权限。
"""`freehand web`: the sessions of this machine in a browser window, and what the desktop app shows.

A small HTTP server on the loopback interface, standard library only. It serves the page in web/ and a JSON API over
the same sessions the terminal interface uses (control.py runs them), with one stream of events per session
(server-sent events).

Whoever can call this API can run commands as you, so three things keep it to the person who started it:
- it listens on 127.0.0.1 only;
- every request needs the token made at startup. The address `freehand web` opens carries it once; the page keeps
  it in this origin's storage and sends it with each request. URLs the browser loads itself (images, PDFs,
  EventSource, downloads and the UI bootstrap) use short-lived, path-scoped tickets instead of the token;
- the Host header must be this server's own, so a foreign name that was pointed at 127.0.0.1 (DNS rebinding) is
  refused, and a request that changes something must come from this server's own page (Origin).
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import base64
import binascii
import csv
import io
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from freehand import (__version__, attachments, connections, export, mcp, modelicons, session, ui, usercommands,
                      workbench)
from freehand.control import IMAGES_MAX, ControlError, Controller, history
from freehand.html_preview import HTML_FILES, HTMLPreviews
from freehand.runtime import auth, providers
from freehand.runtime.agent import plan_signs

# WEB：web常量，集中定义以保持各处使用一致；此处设为 由 Path(__file__).resolve().parent / 'web' 计算得到的值。
WEB = Path(__file__).resolve().parent / "web"
# TYPES：types常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
# every file of the page, by the address it is asked for at, read once: the page a server hands out is the one it
# was started with, so an update on disk does not pair a new page with the old API until the server restarts
# STATIC：static常量，集中定义以保持各处使用一致；此处设为 遍历并筛选后生成 (p.read_bytes(), TYPES[p.suffix])。
# 推导式变量 p：从 sorted(WEB.iterdir()) 逐项取得；仅在本推导式中使用。
STATIC = {"/" + ("" if p.name == "index.html" else p.name): (p.read_bytes(), TYPES[p.suffix])
          for p in sorted(WEB.iterdir()) if p.suffix in TYPES}
# themed：themed；封装本机 HTTP 服务中的这一处理环节。
# 参数 page：页面。
def themed(page: bytes) -> bytes:
    """The page with the chosen theme already on it: the opening animation and the first paint come before the
    script that asks for the settings, and would otherwise be in the system's colours."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # theme：当前主题；此处设为 从 session.load_settings() 读取键 文本 'web_theme'，缺失时得到 None 或 文本 'dark'。
        theme = session.load_settings().get("web_theme") or "dark"
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001 - keep the default when settings cannot be read
        # 更新 theme，采用 文本 'dark'。
        theme = "dark"
    # 分支条件：theme 不属于 包含 2 项的元组。
    if theme not in ("light", "dark"):
        # 将 page 返回给调用方；本函数到此结束。
        return page
    # 将 替换匹配片段：page（b'<html lang="en">', 由 b'<html lang="en" data-t…） 返回给调用方；本函数到此结束。
    return page.replace(b'<html lang="en">', b'<html lang="en" data-theme="' + theme.encode() + b'">', 1)


# PING_S：探活s常量，集中定义以保持各处使用一致；此处设为 15.0。
PING_S = 15.0                  # a comment line this often keeps an idle event stream open through proxies and sleeps
# TICKET_TTL_S：短期资源票据ttls常量，集中定义以保持各处使用一致；此处设为 1800.0。
TICKET_TTL_S = 1800.0          # a short-lived, path-scoped ticket for URLs that cannot carry an Authorization header
# TICKET_ROUTES：短期资源票据routes常量，集中定义以保持各处使用一致；此处设为 调用 frozenset（包含 5 项的集合） 得到的结果。
TICKET_ROUTES = frozenset({"images", "queued-images", "file", "pdf", "events"})
# BODY_MAX：正文最大常量，集中定义以保持各处使用一致；此处设为 64000000。
BODY_MAX = 64_000_000          # a message may carry a few images
# IMAGE_MAX：图片最大常量，集中定义以保持各处使用一致；此处设为 attachments.OUTPUT_MAX。
IMAGE_MAX = attachments.OUTPUT_MAX       # prepared attachments and local file previews
# FILES_MAX：文件最大常量，集中定义以保持各处使用一致；此处设为 20000。
FILES_MAX = 20000              # files looked through for an @ mention
# what the page may change in config.json, and the values each takes (None: back to the default)
# MAX_LISTED：最大已列出常量，集中定义以保持各处使用一致；此处设为 60。
MAX_LISTED = 60                                   # projects in the sidebar, and sessions sent for each, at first
# PICTURE：picture常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\d{4}\\.(png|jpg|gif|webp)'） 得到的结果。
PICTURE = re.compile(r"\d{4}\.(png|jpg|gif|webp)")    # an image kept with a session (export.store_image)
# the page's own slash commands: a command file or skill of the same name does not take their place
# PAGE_COMMANDS：页面命令常量，集中定义以保持各处使用一致；此处设为 包含 17 项的元组。
PAGE_COMMANDS = ("new", "model", "effort", "diff", "undo", "rewind", "context", "rename", "export", "copy", "mcp",
                 "skills", "login", "settings", "help", "pin", "archive")
# SETTINGS：设置常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
SETTINGS = {"show_thinking": (None, "titles", "full", "off"), "web_theme": (None, "system", "light", "dark"),
            "notify": (None, "bell", "system", "off"), "progress_updates": (None, False, True),
            "next_question": (None, False, True)}
# KEYS：允许持久化的界面状态键集合；此处设为 遍历并筛选后生成 (f"{spec['label']} API key", spec['provider'], …。
# 推导式变量 name：从 session.SERVICES.items() 逐项取得；仅在本推导式中使用。
# 推导式变量 spec：从 session.SERVICES.items() 逐项取得；仅在本推导式中使用。
KEYS = {name: (f"{spec['label']} API key", spec["provider"], spec["api_key_env"])
        for name, spec in session.SERVICES.items() if spec.get("api_key_env")}


# ApiError：自定义异常类型：让调用方识别并单独处理ApiError这一类失败。
class ApiError(Exception):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 status：操作状态。
    # 参数 message：消息文本或消息对象。
    # 参数 code：状态码、代码文本或错误代号。
    # 参数 extra：附加。
    def __init__(self, status: int, message: str, code: str = "error", **extra: Any) -> None:
        # super().__init__：执行init，传入 message。
        super().__init__(message)
        # self.status：操作状态；此处设为 status。
        # self.payload：传输或事件载荷；此处设为 按字段组织的字典。
        self.status, self.payload = status, {"error": message, "code": code, **extra}


# A reply may point at a document, not launch a program. Unknown types can still be revealed or downloaded.
# PREVIEW_FILES：预览文件常量，集中定义以保持各处使用一致；此处设为 包含 10 项的集合。
PREVIEW_FILES = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".heic"}
# OPEN_FILES：打开文件常量，集中定义以保持各处使用一致；此处设为 由 PREVIEW_FILES | {'.txt', '.md', '.csv', '.tsv', '.json', '.lo… 计算得到的值。
OPEN_FILES = PREVIEW_FILES | {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".rtf", ".docx", ".xlsx", ".pptx",
                              ".odt", ".ods", ".odp", ".svg"}
# EDITOR_FILES：编辑器文件常量，集中定义以保持各处使用一致；此处设为 由 {'.txt', '.md', '.markdown', '.json', '.jsonl', '.log', '.csv… 计算得到的值。
EDITOR_FILES = {".txt", ".md", ".markdown", ".json", ".jsonl", ".log", ".csv", ".tsv", ".yaml", ".yml", ".toml",
                ".ini", ".cfg", ".xml", ".svg", ".css", ".scss", ".less", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
                ".py", ".pyi", ".rb", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".swift", ".kt",
                ".sh", ".bash", ".zsh", ".sql", ".r", ".vue", ".svelte"} | HTML_FILES
# DOWNLOAD_MAX：download最大常量，集中定义以保持各处使用一致；此处设为 100000000。
DOWNLOAD_MAX = 100_000_000
# TEXT_PREVIEW_MAX：文本预览最大常量，集中定义以保持各处使用一致；此处设为 2000000。
TEXT_PREVIEW_MAX = 2_000_000


# linked_file：链接文件；封装本机 HTTP 服务中的这一处理环节。
# 参数 c：当前字符或组件。
# 参数 raw：尚未解析或规范化的原始输入。
def linked_file(c: Controller, raw: str) -> Path:
    """Use the session's actual cwd (also for No project), never the server's launch directory.

    Resolve symlinks before checking the same roots and registered Git worktrees used for reply images.
    A link in a reply is not permission to read or open unrelated files elsewhere on the machine.
    """
    # 分支条件：调用 isinstance（raw, str） 得到的结果 不成立 或 raw 不成立 或 调用 any（遍历并筛选后生成 ord(ch) < 32） 得到的结果。
    # 推导式变量 ch：从 raw 逐项取得；仅在本推导式中使用。
    if not isinstance(raw, str) or not raw or any(ord(ch) < 32 for ch in raw):
        # 抛出 调用 ApiError（400, 文本 'That is not a local file path.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(400, "That is not a local file path.")
    # 分支条件：调用 raw.lower().startswith（文本 'file:'） 得到的结果。
    if raw.lower().startswith("file:"):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # url：目标 URL；此处设为 调用 urllib.parse.urlsplit（raw） 得到的结果。
            url = urllib.parse.urlsplit(raw)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 抛出 调用 ApiError（400, 文本 'That is not a local file path.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "That is not a local file path.") from None
        # 分支条件：url.netloc 不属于 包含 2 项的元组 或 调用 url.path.startswith（'/'） 得到的结果 不成立。
        if url.netloc not in ("", "localhost") or not url.path.startswith("/"):
            # 抛出 调用 ApiError（400, 文本 'That is not a local file path.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "That is not a local file path.")
        # 更新 raw，采用 url.path。
        raw = url.path
        # 分支条件：os.name 等于 文本 'nt' 且 从起始位置尝试正则匹配：re（文本 '^/[a-zA-Z]:/', raw）。
        if os.name == "nt" and re.match(r"^/[a-zA-Z]:/", raw):
            # 更新 raw，采用 raw 中 1: 对应的部分。
            raw = raw[1:]
    # 分支条件：从起始位置尝试正则匹配：re（文本 '^[a-zA-Z][a-zA-Z0-9+.-]*:', raw） 且 os.name == 'nt' 且 re.match('^[a-zA-Z]:[/\\\\]…。
    elif (re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw)
          and not (os.name == "nt" and re.match(r"^[a-zA-Z]:[/\\]", raw))):
        # 抛出 调用 ApiError（400, 文本 'That is not a local file path.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(400, "That is not a local file path.")
    # 更新 raw，采用 调用 urllib.parse.unquote（raw） 得到的结果。
    raw = urllib.parse.unquote(raw)
    # 分支条件：调用 raw.startswith（包含 2 项的元组） 得到的结果 或 调用 any（遍历并筛选后生成 ord(ch) < 32） 得到的结果。
    # 推导式变量 ch：从 raw 逐项取得；仅在本推导式中使用。
    if raw.startswith(("//", "\\")) or any(ord(ch) < 32 for ch in raw):
        # 抛出 调用 ApiError（400, 文本 'That is not a local file path.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(400, "That is not a local file path.")
    # workdir：任务工作目录；此处设为 解析实际路径：Path(c.agent.cfg.get('workdir') or c.cwd).expanduser()。
    workdir = Path(c.agent.cfg.get("workdir") or c.cwd).expanduser().resolve()
    # roots：根目录；此处设为 包含 4 项的集合。
    roots = {workdir, c.dir.resolve(), Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # path：文件或资源路径；此处设为 调用 Path(raw).expanduser 得到的结果。
        path = Path(raw).expanduser()
        # 更新 path，采用 解析实际路径：path if path.is_absolute() else workdir / path。
        path = (path if path.is_absolute() else workdir / path).resolve()
        # 分支条件：调用 any（(path == r or r in path.parents for r in roots)） 得到的结果 不成立 且 调用 workbench.in_related_worktre…。
        # 推导式变量 r：从 roots 逐项取得；仅在本推导式中使用。
        if (not any(path == r or r in path.parents for r in roots)
                and not workbench.in_related_worktree(workdir, path)):
            # 抛出 调用 ApiError（404, 文本 "This file is outside the session's wor…） 得到的结果，让上层按错误路径处理。
            raise ApiError(404, "This file is outside the session's working directory, its Git worktrees, "
                           "and the session or temporary directories.")
        # 分支条件：检查是否为普通文件：path 不成立。
        if not path.is_file():
            # 抛出 调用 ApiError（404, 文本 'This file no longer exists, or is not …） 得到的结果，让上层按错误路径处理。
            raise ApiError(404, "This file no longer exists, or is not a regular file.")
        # 将 path 返回给调用方；本函数到此结束。
        return path
    # 捕获 (OSError, ValueError, RuntimeError)，在此执行对应的处理策略。
    except (OSError, ValueError, RuntimeError):
        # 抛出 调用 ApiError（404, 文本 'This file could not be found or read.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(404, "This file could not be found or read.") from None


# linked_file_info：链接文件信息；封装本机 HTTP 服务中的这一处理环节。
# 参数 path：文件或资源路径。
def linked_file_info(path: Path) -> dict[str, Any]:
    # The executable bit is not meaningful on Windows; the extension allowlist still applies there.
    # can_open：记录是否打开；此处设为 转成小写便于比较：path.suffix 属于 OPEN_FILES 且 （os.name 等于 'nt' 或 os.access(path, os.X_…。
    can_open = path.suffix.lower() in OPEN_FILES and (os.name == "nt" or not os.access(path, os.X_OK))
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"path": str(path), "name": path.name, "can_open": can_open,
            "can_browse": path.suffix.lower() in HTML_FILES,
            "can_edit": path.suffix.lower() in EDITOR_FILES or path.name in ("Makefile", "Dockerfile"),
            "can_preview": can_open and sys.platform == "darwin" and path.suffix.lower() in PREVIEW_FILES,
            "reveal_label": "Show in Finder" if sys.platform == "darwin" else "Show in folder"}


# file_preview：文件预览；封装本机 HTTP 服务中的这一处理环节。
# 参数 path：文件或资源路径。
def file_preview(path: Path) -> dict[str, Any]:
    """Only data; executable documents are served separately by HTMLPreviews."""
    # info：当前对象的说明信息；此处设为 调用 linked_file_info（path） 得到的结果。
    info = linked_file_info(path)
    # image：当前图片；此处设为 转成小写便于比较：path.suffix 属于 包含 5 项的集合。
    image = path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    # 分支条件：转成小写便于比较：path.suffix 属于 包含 7 项的集合。
    if path.suffix.lower() in {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".zip"}:
        # 抛出 调用 ApiError（415, 文本 'This document type has no inline previ…） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "This document type has no inline preview. "
                       "Download it or open it with an app instead.", file=info)
    # 分支条件：转成小写便于比较：path.suffix 等于 文本 '.pdf'。
    if path.suffix.lower() == ".pdf":
        # 分支条件：path.stat().st_size 大于 30000000。
        if path.stat().st_size > 30_000_000:
            # 抛出 调用 ApiError（413, 文本 'PDF preview is limited to 30 MB. Use D…） 得到的结果，让上层按错误路径处理。
            raise ApiError(413, "PDF preview is limited to 30 MB. Use Download or Open in app.", file=info)
        # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 stream：流式连接。
        with path.open("rb") as stream:
            # 分支条件：调用 stream.read(5).startswith（b'%PDF-'） 得到的结果 不成立。
            if not stream.read(5).startswith(b"%PDF-"):
                # 抛出 调用 ApiError（415, 文本 'This file does not look like a PDF.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(415, "This file does not look like a PDF.", file=info)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**info, "kind": "pdf", "size": path.stat().st_size}
    # limit：本次操作上限；此处设为 按 image 选择两个候选值之一。
    limit = IMAGE_MAX if image else TEXT_PREVIEW_MAX
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # size：当前大小；此处设为 path.stat().st_size。
        size = path.stat().st_size
        # 分支条件：size 大于 limit。
        if size > limit:
            # 抛出 调用 ApiError（413, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ApiError(413, f"This file is too large to preview (limit {limit // 1_000_000} MB). "
                           "Download it or open it with an app instead.", file=info)
        # 分支条件：image。
        if image:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {**info, "kind": "image", "size": size}
        # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with path.open("rb") as f:
            # data：本次读写的数据；此处设为 调用 f.read（由 limit + 1 计算得到的值） 得到的结果。
            data = f.read(limit + 1)
        # 分支条件：计算长度（data） 大于 limit。
        if len(data) > limit:
            # 抛出 调用 ApiError（413, 文本 'This file grew beyond the preview limi…） 得到的结果，让上层按错误路径处理。
            raise ApiError(413, "This file grew beyond the preview limit. Download it instead.", file=info)
        # text：当前文本；此处设为 把字节解码为文本：data（文本 'utf-8-sig'）。
        text = data.decode("utf-8-sig")
        # 分支条件：调用 any（遍历并筛选后生成 ord(c) < 32 and c not in '\n\r\t\x0c'） 得到的结果。
        # 推导式变量 c：从 text 逐项取得；仅在本推导式中使用。
        if any(ord(c) < 32 and c not in "\n\r\t\f" for c in text):
            # 抛出 ValueError，让上层按错误路径处理。
            raise ValueError
    # 捕获 (UnicodeError, ValueError)，在此执行对应的处理策略。
    except (UnicodeError, ValueError):
        # 抛出 调用 ApiError（415, 文本 'This is a binary file or not UTF-8 tex…） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "This is a binary file or not UTF-8 text. "
                       "Download it or open it with an app instead.", file=info) from None
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 抛出 调用 ApiError（404, 文本 'This file could not be found or read.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(404, "This file could not be found or read.") from None
    # 分支条件：转成小写便于比较：path.suffix 属于 包含 2 项的元组。
    if path.suffix.lower() in (".csv", ".tsv"):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # reader：读取器；此处设为 调用 csv.reader（调用 io.StringIO（text） 得到的结果） 得到的结果。
            reader = csv.reader(io.StringIO(text), delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
            # rows：行记录或屏幕行数；此处设为 空列表。
            rows = []
            # 遍历 reader；逐项处理以保留条目之间的对应关系。
            # 循环变量 row：当前行。
            for row in reader:
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append(row[:100])
                # 分支条件：计算长度（rows） 大于 1000。
                if len(rows) > 1000:
                    # 结束当前循环，转到循环后面的处理。
                    break
        # 捕获 csv.Error，在此执行对应的处理策略。
        except csv.Error:
            # 抛出 调用 ApiError（415, 文本 'The CSV could not be parsed.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(415, "The CSV could not be parsed.", file=info) from None
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**info, "kind": "csv", "size": len(data), "rows": rows[:1000], "cut": len(rows) > 1000}
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {**info, "kind": "html" if info["can_browse"] else "text", "size": len(data), "text": text}


# linked_file_action：链接文件操作；封装本机 HTTP 服务中的这一处理环节。
# 参数 path：文件或资源路径。
# 参数 action：操作。
# 参数 browser_url：browserURL。
# 参数 editor：编辑器。
def linked_file_action(path: Path, action: str, *, browser_url: str = "", editor: str = "code") -> None:
    # info：当前对象的说明信息；此处设为 调用 linked_file_info（path） 得到的结果。
    info = linked_file_info(path)
    # 分支条件：action 不属于 包含 5 项的元组。
    if action not in ("open", "reveal", "preview", "browser", "editor"):
        # 抛出 调用 ApiError（400, 文本 'Unknown file action.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(400, "Unknown file action.")
    # 分支条件：action 等于 文本 'open' 且 info 中 'can_open' 对应的部分 不成立。
    if action == "open" and not info["can_open"]:
        # 抛出 调用 ApiError（415, 文本 'This type of file is not opened automa…） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "This type of file is not opened automatically. Use Show in folder or Download instead.")
    # 分支条件：action 等于 文本 'preview' 且 info 中 'can_preview' 对应的部分 不成立。
    if action == "preview" and not info["can_preview"]:
        # 抛出 调用 ApiError（415, 文本 'Preview is available for PDFs and imag…） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "Preview is available for PDFs and images on macOS.")
    # 分支条件：action 等于 文本 'browser' 且 （info['can_browse'] 不成立 或 browser_url 不成立）。
    if action == "browser" and (not info["can_browse"] or not browser_url):
        # 抛出 调用 ApiError（415, 文本 'Open in browser is available for HTML …） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "Open in browser is available for HTML pages.")
    # 分支条件：action 等于 文本 'editor' 且 （info['can_edit'] 不成立 或 editor 不属于 ('code', 'cursor', 'windsurf', 'zed')）。
    if action == "editor" and (not info["can_edit"] or editor not in ("code", "cursor", "windsurf", "zed")):
        # 抛出 调用 ApiError（415, 文本 'Choose a supported editor and a text o…） 得到的结果，让上层按错误路径处理。
        raise ApiError(415, "Choose a supported editor and a text or code file.")
    # target：目标位置或对象；此处设为 按 action 等于 文本 'browser' 选择两个候选值之一。
    target = browser_url if action == "browser" else str(path)
    # 分支条件：action 等于 文本 'editor'。
    if action == "editor":
        # apps：apps；此处设为 按字段组织的字典。
        apps = {"code": "Visual Studio Code", "cursor": "Cursor", "windsurf": "Windsurf", "zed": "Zed"}
        # GUI installations on macOS need not install the optional shell command.
        # args：解析后的参数；此处设为 按 sys.platform 等于 文本 'darwin' 选择两个候选值之一。
        args = ["/usr/bin/open", "-a", apps[editor], str(path)] if sys.platform == "darwin" else [editor, str(path)]
    # 分支条件：sys.platform 等于 文本 'darwin'。
    elif sys.platform == "darwin":
        # 更新 args，采用 包含 3 项的列表。
        args = ["/usr/bin/open", *({"reveal": ["-R"], "preview": ["-a", "Preview"]}.get(action, [])), target]
    # 分支条件：sys.platform 等于 文本 'win32'。
    elif sys.platform == "win32":
        # 更新 args，采用 包含 3 项的列表。
        args = ["explorer.exe", "/select,", str(path)]
    else:
        # 更新 args，采用 包含 2 项的列表。
        args = ["xdg-open", str(path.parent) if action == "reveal" else target]
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：sys.platform 等于 文本 'win32' 且 action 属于 包含 2 项的元组。
        if sys.platform == "win32" and action in ("open", "browser"):
            # os.startfile：执行startfile，传入 target。
            os.startfile(target)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # Paths are absolute, separate argv entries: spaces, quotes and shell syntax are just filename characters.
        # result：处理结果；此处设为 调用 subprocess.run（args） 得到的结果。
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=10)
        # 分支条件：result.returncode。
        if result.returncode:
            # 抛出 调用 ApiError（409, 文本 'The system could not open this file. C…） 得到的结果，让上层按错误路径处理。
            raise ApiError(409, "The system could not open this file. Check that a suitable application is installed.")
    # 捕获 (OSError, subprocess.TimeoutExpired)，在此执行对应的处理策略。
    except (OSError, subprocess.TimeoutExpired):
        # 抛出 调用 ApiError（409, 文本 'The system could not open this file. U…） 得到的结果，让上层按错误路径处理。
        raise ApiError(409, "The system could not open this file. Use Download or Copy path instead.") from None


# Hub：本机多会话管理器：复用控制器并管理认证、项目与资源票据。
class Hub:
    """What one server process holds: the token, the folder it was started in, and the sessions it has open."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 cwd：命令执行的工作目录。
    def __init__(self, cwd: Path) -> None:
        # self.cwd：命令执行的工作目录；此处设为 解析实际路径：cwd。
        self.cwd = cwd.resolve()
        # self.token：当前认证令牌或协议标记；此处设为 调用 secrets.token_urlsafe（24） 得到的结果。
        self.token = secrets.token_urlsafe(24)
        # self.tickets：tickets；此处设为 空字典。
        self.tickets: dict[str, tuple[str, float]] = {}
        # self.controllers：controllers；此处设为 空字典。
        self.controllers: dict[str, Controller] = {}
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self._signin_lock：协调signin访问的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self._signin_lock = threading.Lock()
        # self.signin：signin；此处设为 空字典。
        self.signin: dict[str, Any] = {}             # the ChatGPT sign-in under way, if any: its address, how it ended
        # self.build：构建；此处设为 文本 ''。
        self.build = ""                              # set by a background server (daemon.py), for its client
        # self.active：活跃；此处设为 读取当前时间戳：time。
        self.active = time.time()                    # the last request: a background server ends once idle
        # self.workbench：工作台；此处设为 调用 workbench.Workbench（self） 得到的结果。
        self.workbench = workbench.Workbench(self)
        # self.html_previews：HTMLpreviews；此处设为 调用 HTMLPreviews 得到的结果。
        self.html_previews = HTMLPreviews()
        # self.on_shutdown：响应关闭服务；此处设为 空值 None。
        self.on_shutdown: Any = None                 # a background server: how /api/shutdown stops it

    # issue_ticket：签发带范围和有效期的资源票据，供图片和事件流等原生加载入口使用。
    # 参数 scope：票据或操作允许影响的路径范围。
    # 参数 held：已持有。
    def issue_ticket(self, scope: str, held: str = "") -> str:
        """A value for one GET scope, so an image/PDF/EventSource URL does not have to carry the session token.

        *held* is the ticket the page already has for this scope. While it is still good it is given more time
        rather than replaced, so the URLs the page built with it (an image not loaded yet, the event stream when it
        reconnects) stay good for as long as the page is open, and run out once it stops asking."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # now：当前时刻；此处设为 读取当前时间戳：time。
            now = time.time()
            # self.tickets：tickets；此处设为 遍历并筛选后生成 item。
            # 推导式变量 value：从 self.tickets.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 item：从 self.tickets.items() 逐项取得；仅在本推导式中使用。
            self.tickets = {value: item for value, item in self.tickets.items() if item[1] > now}
            # ticket：限定路径与有效期的资源访问票据；此处设为 按 held 且 self.tickets.get(held, ('', 0.0))[0] … 选择两个候选值之一。
            ticket = held if held and self.tickets.get(held, ("", 0.0))[0] == scope else secrets.token_urlsafe(24)
            # 更新 self.tickets[ticket]，写入 包含 2 项的元组。
            self.tickets[ticket] = (scope, now + TICKET_TTL_S)
        # 将 ticket 返回给调用方；本函数到此结束。
        return ticket

    # ticket_allows：核对票据有效期与请求路径，限制票据的可访问范围。
    # 参数 ticket：限定路径与有效期的资源访问票据。
    # 参数 path：文件或资源路径。
    def ticket_allows(self, ticket: str, path: str) -> bool:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # item：当前条目；此处设为 从 self.tickets 读取键 ticket，缺失时得到 None。
            item = self.tickets.get(ticket)
            # 分支条件：item 不成立 或 item 中 1 对应的部分 不大于 读取当前时间戳：time。
            if not item or item[1] <= time.time():
                # self.tickets.pop：取出并移除已处理的成员。
                self.tickets.pop(ticket, None)
                # 将 假值 False 返回给调用方；本函数到此结束。
                return False
            # scope：票据或操作允许影响的路径范围；此处设为 item 中 0 对应的部分。
            scope = item[0]
        # 分支条件：scope 等于 文本 '/api/workbench/bootstrap.js'。
        if scope == "/api/workbench/bootstrap.js":
            # 将 path 等于 scope 返回给调用方；本函数到此结束。
            return path == scope
        # 分支条件：调用 scope.startswith（文本 '/api/sessions/'） 得到的结果 且 调用 scope.endswith（文本 '/'） 得到的结果 且 调用 path.startswi…。
        if scope.startswith("/api/sessions/") and scope.endswith("/") and path.startswith(scope):
            # A ticket that ends up in a copied image URL must not read the whole session.
            # 将 按分隔符拆分文本：path[len(scope):]（'/', 1） 中 0 对应的部分 属于 TICKET_ROUTES 返回给调用方；本函数到此结束。
            return path[len(scope):].split("/", 1)[0] in TICKET_ROUTES
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False

    # busy：busy；封装本机 HTTP 服务中的这一处理环节。
    def busy(self) -> bool:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 调用 any（遍历并筛选后生成 c.busy） 得到的结果 返回给调用方；本函数到此结束。
            # 推导式变量 c：从 self.controllers.values() 逐项取得；仅在本推导式中使用。
            return any(c.busy for c in self.controllers.values())

    # idle_for：空闲用于；封装本机 HTTP 服务中的这一处理环节。
    def idle_for(self) -> float:
        """How long nothing has run and no page has been open (0 while either)."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # watched：watched；此处设为 调用 any（遍历并筛选后生成 c.listeners） 得到的结果。
            # 推导式变量 c：从 self.controllers.values() 逐项取得；仅在本推导式中使用。
            watched = any(c.listeners for c in self.controllers.values())
        # 分支条件：调用 self.busy 得到的结果 或 watched 或 调用 self.workbench.terminals_running 得到的结果。
        if self.busy() or watched or self.workbench.terminals_running():
            # self.active：活跃；此处设为 读取当前时间戳：time。
            self.active = time.time()
            # 将 0.0 返回给调用方；本函数到此结束。
            return 0.0
        # 将 由 time.time() - self.active 计算得到的值 返回给调用方；本函数到此结束。
        return time.time() - self.active

    # folder：folder；封装本机 HTTP 服务中的这一处理环节。
    # 参数 raw：尚未解析或规范化的原始输入。
    def folder(self, raw: Any) -> Path:
        # path：文件或资源路径；此处设为 按 raw 选择两个候选值之一。
        path = Path(str(raw)).expanduser() if raw else self.cwd
        # 分支条件：检查路径是否存在：path 不成立。
        if not path.exists():
            # 抛出 调用 ApiError（400, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, f"{path} does not exist.")
        # 分支条件：调用 path.is_dir 得到的结果 不成立。
        if not path.is_dir():
            # 抛出 调用 ApiError（400, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, f"{path} is not a folder.")
        # 将 解析实际路径：path 返回给调用方；本函数到此结束。
        return path.resolve()

    # location：location；封装本机 HTTP 服务中的这一处理环节。
    # 参数 data：本次读写的数据。
    def location(self, data: dict[str, Any]) -> Path | None:
        """An explicit No project selection is different from omitting cwd (the server's launch folder)."""
        # 分支条件：从 data 读取键 'no_project'，缺失时得到 None 属于 包含 2 项的元组 或 （'project' 属于 data 且 data['project'] 是同一对象 None）。
        if data.get("no_project") in (True, "1") or ("project" in data and data["project"] is None):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 将 调用 self.folder（从 data 读取键 文本 'cwd'，缺失时得到 None） 得到的结果 返回给调用方；本函数到此结束。
        return self.folder(data.get("cwd"))

    # controller：按会话目录复用控制器，使多个请求观察同一份执行状态。
    # 参数 sid：会话编号。
    def controller(self, sid: str) -> Controller:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：sid 不属于 self.controllers。
            if sid not in self.controllers:
                # d：当前目录或记录；此处设为 由 session.sessions_dir() / sid 计算得到的值。
                d = session.sessions_dir() / sid
                # 分支条件：文本 '/' 属于 sid 或 sid 属于 包含 2 项的元组 或 检查是否为普通文件：d / 'session.json' 不成立。
                if "/" in sid or sid in (".", "..") or not (d / "session.json").is_file():
                    # 抛出 调用 ApiError（404, 文本 'No such session.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(404, "No such session.")
                # 更新 self.controllers[sid]，写入 调用 Controller（d, 构造路径对象（session.info(d).get('cwd') 或 self.cwd）） …。
                self.controllers[sid] = Controller(d, Path(session.info(d).get("cwd") or self.cwd))
            # 将 self.controllers 中 sid 对应的部分 返回给调用方；本函数到此结束。
            return self.controllers[sid]

    # listed_sessions：已列出会话；封装本机 HTTP 服务中的这一处理环节。
    def listed_sessions(self) -> list[dict[str, Any]]:
        # found：查询或匹配结果；此处设为 调用 session.all_sessions 得到的结果。
        found = session.all_sessions()
        # known：已经掌握的映射或集合；此处设为 遍历并筛选后生成 s['id']。
        # 推导式变量 s：从 found 逐项取得；仅在本推导式中使用。
        known = {s["id"] for s in found}
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:                     # a first message being set up (snapshot, files) is not on disk yet
            # starting：starting；此处设为 遍历并筛选后生成 c。
            # 推导式变量 c：从 self.controllers.values() 逐项取得；仅在本推导式中使用。
            starting = [c for c in self.controllers.values() if c.busy and c.dir.name not in known]
        # 遍历 starting；逐项处理以保留条目之间的对应关系。
        # 循环变量 c：当前字符或组件。
        for c in starting:
            # s：当前字符串或状态对象；此处设为 调用 session.info（c.dir） 得到的结果。
            s = session.info(c.dir)
            # 分支条件：s。
            if s:
                # found.append：追加到集合，留给后续步骤处理。
                found.append({**s, "asked": c.asked_at or s["asked"]})
        # found.sort：执行排序，传入 。
        # 回调参数 s：当前字符串或状态对象；调用匿名函数时才传入。
        found.sort(key=lambda s: s["asked"], reverse=True)
        # 将 found 返回给调用方；本函数到此结束。
        return found

    # projects：项目；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 limit：本次操作上限。
    # 参数 every：每项。
    # 参数 found：查询或匹配结果。
    def projects(self, cwd: Path | None, limit: int = MAX_LISTED, every: Any = (),
                 found: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """The sidebar's projects, each a folder with its sessions: every folder an interactive session was started
        in and every folder added by hand, less the ones taken off the list. *cwd*, the folder being looked at, is
        always there. Folders with sessions come first, the one written to last at the top (a session that is working
        does not move it), then folders without a session yet. The first *limit* projects are listed, each with its
        first MAX_LISTED sessions, or all of them for a folder in *every* (the page asked for them); pinned sessions
        come first in their project, and archived ones are left out (search finds them)."""
        # saved：已保存；此处设为 从 session.load_settings() 读取键 文本 'web_projects'，缺失时得到 None 或 空字典。
        saved = session.load_settings().get("web_projects") or {}
        # rows：行记录或屏幕行数；此处设为 空字典。
        rows: dict[str, list[dict[str, Any]]] = {}
        # 更新 found，采用 按 found 是同一对象 空值 None 选择两个候选值之一。
        found = self.listed_sessions() if found is None else found
        # archived：归档项；此处设为 空字典。
        archived: dict[str, int] = {}
        # 遍历 found；逐项处理以保留条目之间的对应关系。
        # 循环变量 s：当前字符串或状态对象。
        for s in found:
            # folder：项目目录；此处设为 调用 session.project_path（s） 得到的结果。
            folder = session.project_path(s)
            # 分支条件：从 s 读取键 文本 'interactive'，缺失时得到 None 且 folder。
            if s.get("interactive") and folder:          # a worktree's conversations are listed under its project
                # 分支条件：从 s 读取键 文本 'archived'，缺失时得到 None。
                if s.get("archived"):
                    # 更新 archived[folder]，写入 由 archived.get(folder, 0) + 1 计算得到的值。
                    archived[folder] = archived.get(folder, 0) + 1
                    # rows.setdefault：执行setdefault，传入 folder, 空列表。
                    rows.setdefault(folder, [])
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # rows.setdefault(folder, []).append：追加到集合，留给后续步骤处理。
                rows.setdefault(folder, []).append(self.row(s))
        # 遍历 调用 rows.values 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 listed：已列出。
        for listed in rows.values():
            # listed.sort：执行排序，传入 。
            # 回调参数 r：当前记录或红色通道；调用匿名函数时才传入。
            listed.sort(key=lambda r: not r["pinned"])         # stable: pinned first, each part newest first
        # fresh：强制刷新；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 dict.fromkeys(([str(cwd)] if cwd else []) + list(rever… 逐项取得；仅在本推导式中使用。
        fresh = [p for p in dict.fromkeys(([str(cwd)] if cwd else []) + list(reversed(saved.get("added") or [])))
                 if p not in rows and Path(p).is_dir()]
        # hidden：隐藏；此处设为 由 set(saved.get('hidden') or []) - {str(cwd)} 计算得到的值。
        hidden = set(saved.get("hidden") or []) - {str(cwd)}
        # 更新 every，采用 构造去重集合（every）。
        every = set(every)
        # shown：最终展示内容；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 list(rows) + fresh 逐项取得；仅在本推导式中使用。
        shown = [p for p in list(rows) + fresh if p not in hidden]
        # two folders of one name (~/a/proj, ~/b/proj) read as two "proj": the one above tells them apart
        # names：名称集合；此处设为 遍历并筛选后生成 Path(p).name or p。
        # 推导式变量 p：从 shown 逐项取得；仅在本推导式中使用。
        names = [Path(p).name or p for p in shown]
        # twice：twice；此处设为 遍历并筛选后生成 n。
        # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
        twice = {n for n in names if names.count(n) > 1}
        # 将 遍历并筛选后生成 {'path': p, 'name': f'{Path(p).parent.name}/{n}… 返回给调用方；本函数到此结束。
        # 推导式变量 p：从 list(zip(shown, names))[:max(limit, 1)] 逐项取得；仅在本推导式中使用。
        # 推导式变量 n：从 list(zip(shown, names))[:max(limit, 1)] 逐项取得；仅在本推导式中使用。
        return [{"path": p, "name": f"{Path(p).parent.name}/{n}" if n in twice and Path(p).parent.name else n,
                 "missing": not Path(p).is_dir(),
                 "sessions": rows.get(p, []) if p in every else rows.get(p, [])[:MAX_LISTED],
                 "count": len(rows.get(p, [])), "archived": archived.get(p, 0)}
                for p, n in list(zip(shown, names))[:max(limit, 1)]]

    # row：行；封装本机 HTTP 服务中的这一处理环节。
    # 参数 s：当前字符串或状态对象。
    def row(self, s: dict[str, Any]) -> dict[str, Any]:
        """A session as the sidebar lists it."""
        # c：当前字符或组件；此处设为 从 self.controllers 读取键 s 中 文本 'id' 对应的部分，缺失时得到 None。
        c = self.controllers.get(s["id"])
        # folder：项目目录；此处设为 调用 session.project_path（s） 得到的结果。
        folder = session.project_path(s)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"id": s["id"], "title": s.get("title") or "", "updated": s["updated"], "asked": s["asked"],
                "project": Path(folder).name if folder else "No project",
                "branch": (s.get("worktree") or {}).get("branch") or "",
                "calls": s.get("turns", 0), "busy": bool(c and (c.busy or c.elsewhere)),
                "pinned": bool(s.get("pinned")), "archived": bool(s.get("archived"))}

    # flag：flag；封装本机 HTTP 服务中的这一处理环节。
    # 参数 sid：会话编号。
    # 参数 name：当前名称。
    # 参数 on：响应。
    def flag(self, sid: str, name: str, on: bool) -> None:
        """Pin a session to the top of its project, or archive it out of the list (search still finds it). Kept in
        its session.json, as its title is."""
        # c：当前字符或组件；此处设为 调用 self.controller（sid） 得到的结果。
        c = self.controller(sid)
        # path：文件或资源路径；此处设为 由 c.dir / 'session.json' 计算得到的值。
        path = c.dir / "session.json"
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path）。
        data = json.loads(path.read_text(encoding="utf-8"))
        # 分支条件：on。
        if on:
            # 更新 data[name]，写入 真值 True。
            data[name] = True
        else:
            # data.pop：取出并移除已处理的成员。
            data.pop(name, None)
        # 分支条件：name 等于 文本 'archived' 且 on。
        if name == "archived" and on:
            # data.pop：取出并移除已处理的成员。
            data.pop("pinned", None)                         # an archived session is out of the list, pins too
        # session._atomic_write_json：执行原子写入写入JSON，传入 path, data。
        session._atomic_write_json(path, data)
        # c.emit：执行发送事件，传入 按字段组织的字典。
        c.emit({"type": "flags", "state": c.state()})       # the other tabs

    # search：检索；封装本机 HTTP 服务中的这一处理环节。
    # 参数 q：当前查询或队列。
    # 参数 limit：本次操作上限。
    def search(self, q: str, limit: int = 40) -> list[dict[str, Any]]:
        """The sessions whose name, project or conversation (the person's messages and the replies) has *q* in it,
        newest first, with the line it is in: the sidebar's search, which otherwise only sees the names it lists.
        Archived sessions are found too, and say so."""
        # needle：搜索目标；此处设为 转成小写便于比较：q.strip()。
        needle = q.strip().lower()
        # 分支条件：needle 不成立。
        if not needle:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # hits：命中项；此处设为 空列表。
        hits: list[dict[str, Any]] = []
        # 遍历 调用 session.all_sessions 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 s：当前字符串或状态对象。
        for s in session.all_sessions():
            # 分支条件：从 s 读取键 'interactive'，缺失时得到 None 且 从 s 读取键 'cwd'，缺失时得到 None 不成立。
            if not (s.get("interactive") and s.get("cwd")):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # title：界面标题；此处设为 从 s 读取键 文本 'title'，缺失时得到 None 或 文本 ''。
            title = s.get("title") or ""
            # line：当前一行文本；此处设为 文本 ''。
            line = ""
            # project：当前项目；此处设为 调用 self.row（s） 得到的结果 中 文本 'project' 对应的部分。
            project = self.row(s)["project"]
            # 分支条件：needle 不属于 转成小写便于比较：title 且 needle 不属于 转成小写便于比较：project。
            if needle not in title.lower() and needle not in project.lower():
                # d：当前目录或记录；此处设为 由 session.sessions_dir() / s['id'] 计算得到的值。
                d = session.sessions_dir() / s["id"]
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # raw：尚未解析或规范化的原始输入；此处设为 读取 UTF-8 等指定编码的文本：d / 'log' / 'journal.jsonl'。
                    raw = (d / "log" / "journal.jsonl").read_text(encoding="utf-8", errors="replace")
                # 捕获 OSError，在此执行对应的处理策略。
                except OSError:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：needle 不属于 转成小写便于比较：raw。
                if needle not in raw.lower():                   # most sessions are passed over without parsing
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # said：已输出；此处设为 遍历并筛选后生成 e.get('text') or ''。
                # 推导式变量 e：从 export.timeline(d) 逐项取得；仅在本推导式中使用。
                said = (e.get("text") or "" for e in export.timeline(d) if e["kind"] in ("user", "assistant"))
                # 更新 line，采用 调用 next（遍历并筛选后生成 ln.strip(), 文本 ''） 得到的结果。
                # 推导式变量 text：从 said 逐项取得；仅在本推导式中使用。
                # 推导式变量 ln：从 text.splitlines() 逐项取得；仅在本推导式中使用。
                line = next((ln.strip() for text in said for ln in text.splitlines() if needle in ln.lower()), "")
                # 分支条件：line 不成立。
                if not line:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue                                    # only in commands or their output
                # at：当前处理位置或索引；此处设为 调用 line.lower().index（needle） 得到的结果。
                at = line.lower().index(needle)
                # 更新 line，采用 由 ('…' if at > 40 else '') + line[max(0, at - 40):at + 80] 计算得到的值。
                line = ("…" if at > 40 else "") + line[max(0, at - 40):at + 80]
            # hits.append：追加到集合，留给后续步骤处理。
            hits.append({**self.row(s), "line": line})
            # 分支条件：计算长度（hits） 不小于 limit。
            if len(hits) >= limit:
                # 结束当前循环，转到循环后面的处理。
                break
        # 将 hits 返回给调用方；本函数到此结束。
        return hits

    # list_project：列表项目；封装本机 HTTP 服务中的这一处理环节。
    # 参数 raw：尚未解析或规范化的原始输入。
    # 参数 listed：已列出。
    def list_project(self, raw: Any, listed: bool) -> str:
        """Put a folder on the sidebar's list of projects, or take it off. Its sessions are not touched."""
        # path：文件或资源路径；此处设为 按 listed 选择两个候选值之一。
        path = str(self.folder(raw)) if listed else str(raw or "")
        # 分支条件：path 不成立。
        if not path:
            # 抛出 调用 ApiError（400, 文本 'Which folder?'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "Which folder?")
        # saved：已保存；此处设为 从 session.load_settings() 读取键 文本 'web_projects'，缺失时得到 None 或 空字典。
        saved = session.load_settings().get("web_projects") or {}
        # added：新加入的内容；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 saved.get('added') or [] 逐项取得；仅在本推导式中使用。
        added = [p for p in saved.get("added") or [] if p != path]
        # hidden：隐藏；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 saved.get('hidden') or [] 逐项取得；仅在本推导式中使用。
        hidden = [p for p in saved.get("hidden") or [] if p != path]
        # session.save_setting：执行保存设置项，传入 文本 'web_projects', 按字段组织的字典。
        session.save_setting("web_projects", {"added": added + [path] if listed else added,
                                              "hidden": hidden if listed else hidden + [path]})
        # 将 path 返回给调用方；本函数到此结束。
        return path

    # found_projects：found项目；封装本机 HTTP 服务中的这一处理环节。
    # 参数 q：当前查询或队列。
    # 参数 cwd：命令执行的工作目录。
    def found_projects(self, q: str, cwd: Path | None) -> list[dict[str, Any]]:
        """The sidebar's projects whose folder name has *q* in it, for the search to offer them."""
        # needle：搜索目标；此处设为 转成小写便于比较：q.strip()。
        needle = q.strip().lower()
        # 分支条件：needle 不成立。
        if not needle:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # 将 遍历并筛选后生成 {'path': p['path'], 'name': p['name'], 'count':… 中 :10 对应的部分 返回给调用方；本函数到此结束。
        # 推导式变量 p：从 self.projects(cwd, limit=10 ** 6) 逐项取得；仅在本推导式中使用。
        return [{"path": p["path"], "name": p["name"], "count": p["count"]}
                for p in self.projects(cwd, limit=10**6) if needle in p["name"].lower() and not p["missing"]][:10]

    # overview：overview；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 limit：本次操作上限。
    # 参数 every：每项。
    def overview(self, cwd: Path | None, limit: int = MAX_LISTED, every: Any = ()) -> dict[str, Any]:
        # found：查询或匹配结果；此处设为 调用 self.listed_sessions 得到的结果。
        found = self.listed_sessions()
        # projects：项目；此处设为 调用 self.projects（cwd） 得到的结果。
        projects = self.projects(cwd, limit=10**6, every=every, found=found)
        # listed：已列出；此处设为 遍历并筛选后生成 p['path']。
        # 推导式变量 p：从 projects 逐项取得；仅在本推导式中使用。
        listed = {p["path"] for p in projects}           # a project taken off the sidebar takes its pins with it
        # loose：宽松匹配；此处设为 遍历并筛选后生成 s。
        # 推导式变量 s：从 found 逐项取得；仅在本推导式中使用。
        loose = [s for s in found if s.get("interactive") and session.project_path(s) is None]
        # archived：归档项；此处设为 调用 sum（遍历并筛选后生成 bool(s.get('archived'))） 得到的结果。
        # 推导式变量 s：从 loose 逐项取得；仅在本推导式中使用。
        archived = sum(bool(s.get("archived")) for s in loose)
        # 更新 loose，采用 排序后生成新列表（遍历并筛选后生成 self.row(s)）。
        # 推导式变量 s：从 loose 逐项取得；仅在本推导式中使用。
        # 回调参数 r：当前记录或红色通道；调用匿名函数时才传入。
        loose = sorted((self.row(s) for s in loose if not s.get("archived")), key=lambda r: not r["pinned"])
        # no_project：no项目；此处设为 按字段组织的字典。
        no_project = {"path": None, "name": "No project", "missing": False,
                      "sessions": loose if None in every else loose[:MAX_LISTED],
                      "count": len(loose), "archived": archived}
        # every pinned conversation, from any project or none, also above both lists: newest first, as found is
        # pinned：pinned；此处设为 遍历并筛选后生成 self.row(s)。
        # 推导式变量 s：从 found 逐项取得；仅在本推导式中使用。
        pinned = [self.row(s) for s in found if s.get("interactive") and s.get("pinned") and not s.get("archived")
                  and (session.project_path(s) is None or session.project_path(s) in listed)]
        # total：累计总量；此处设为 计算长度（projects）。
        total, projects = len(projects), projects[:max(limit, 1)]
        # rows：行记录或屏幕行数；此处设为 按 cwd 选择两个候选值之一。
        # 推导式变量 p：从 projects 逐项取得；仅在本推导式中使用。
        rows = next((p["sessions"] for p in projects if p["path"] == str(cwd)), []) if cwd else no_project["sessions"]
        # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
        settings = session.load_settings()
        # fresh：强制刷新；此处设为 调用 session.new_config（cwd 或 self.cwd） 得到的结果。
        fresh = session.new_config(cwd or self.cwd, interactive=True)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 cid：从 settings.get('connections', {}).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 profile：从 settings.get('connections', {}).items() 逐项取得；仅在本推导式中使用。
        return {"version": __version__, "message_modes": ["steer", "queue"],
                "cwd": str(cwd) if cwd else None, "no_project": no_project,
                "home": str(Path.home()), "sessions": rows,
                "image_input_max": attachments.INPUT_MAX, "image_max_bytes": attachments.budget(fresh),
                "model": fresh.get("model"), "reasoning_effort": fresh.get("reasoning_effort"),
                "models_scope": ui.models_scope(fresh), "service": ui.service_text(fresh),
                "connection": fresh.get("connection_id") or "current",
                # An open conversation can still use a different connection from the new-session default.
                "connection_names": {cid: profile["name"] for cid, profile in settings.get("connections", {}).items()
                                     if isinstance(profile, dict) and isinstance(profile.get("name"), str)},
                "projects": projects, "projects_total": total, "pinned": pinned,
                "trust": session.trust(cwd) if cwd else None, "project": session.project_key(cwd) if cwd else None,
                "efforts": session.model_efforts(fresh), "default_efforts": list(ui.EFFORTS),
                "theme": settings.get("web_theme") or "dark",
                # not set, the page shows thoughts as text (the terminal, short of room, shows their titles); the
                # work of a turn is folded into one line either way
                "show_thinking": settings.get("show_thinking") or "full",
                "ready": self.ready(settings), "git": bool(cwd and session.git_root(cwd) is not None)}

    # ready：就绪；封装本机 HTTP 服务中的这一处理环节。
    # 参数 settings：用户设置。
    def ready(self, settings: dict[str, Any]) -> bool:
        """Whether a new session would have something to sign its requests with."""
        # cfg：运行配置；此处设为 遍历并筛选后生成 settings.get(k)。
        # 推导式变量 k：从 ('provider', 'api_base', 'api_key_env', 'auth') 逐项取得；仅在本推导式中使用。
        cfg = {k: settings.get(k) for k in ("provider", "api_base", "api_key_env", "auth")}
        # 分支条件：从 settings 读取键 文本 'gateway'，缺失时得到 None。
        if settings.get("gateway"):
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # 分支条件：从 settings 读取键 文本 'active_connection'，缺失时得到 None。
        if settings.get("active_connection"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import connections
            # 将 调用 connections.credential（settings） 得到的结果 中 文本 'ready' 对应的部分 返回给调用方；本函数到此结束。
            return connections.credential(settings)["ready"]
        # 将 调用 session.credentials_problem（遍历并筛选后生成 v） 得到的结果 是同一对象 空值 None 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 cfg.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 cfg.items() 逐项取得；仅在本推导式中使用。
        return session.credentials_problem({k: v for k, v in cfg.items() if v is not None}) is None

    # credentials：credentials；封装本机 HTTP 服务中的这一处理环节。
    def credentials(self) -> list[dict[str, Any]]:
        """Every credential Freehand could use; never the credentials themselves."""
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # acct：账户记录；此处设为 调用 store.active 得到的结果 或 空字典。
        acct = store.active() or {}
        # signed_in：signed内部；此处设为 转换成真假值（从 acct 读取键 文本 'refresh_token'，缺失时得到 None）。
        signed_in = bool(acct.get("refresh_token"))
        # rows：行记录或屏幕行数；此处设为 包含 1 项的列表。
        rows = [{"id": "chatgpt", "label": "ChatGPT", "present": signed_in, "source": "sign-in" if signed_in else "",
                 "detail": str(acct.get("email") or acct.get("plan") or "") if signed_in else "", "primary": True}]
        # 更新 rows[0]['name']，写入 文本 'ChatGPT'。
        rows[0]["name"] = "ChatGPT"
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # ready：是否已就绪；此处设为 调用 copilot.ready 得到的结果。
        ready = copilot.ready()
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append({"id": "copilot", "name": "GitHub Copilot", "label": "GitHub Copilot",
                     "present": ready, "source": "sign-in" if ready else "",
                     "detail": copilot.cached_status().get("login", ""), "provider": providers.COPILOT,
                     "primary": True})
        # saved：已保存；此处设为 调用 store.api_keys 得到的结果。
        saved = store.api_keys()
        # 遍历 调用 KEYS.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        # 循环变量 label：用于显示的简短标签。
        # 循环变量 prov：当前协议适配器。
        # 循环变量 env：子进程环境变量。
        for name, (label, prov, env) in KEYS.items():
            # source：原始来源；此处设为 按 从 os.environ 读取键 env，缺失时得到 None 选择两个候选值之一。
            source = "environment" if os.environ.get(env) else "saved" if saved.get(env) else ""
            # rows.append：追加到集合，留给后续步骤处理。
            rows.append({"id": name, "label": label, "name": session.SERVICES[name]["label"], "present": bool(source),
                         "source": source, "detail": env, "provider": prov,
                         "primary": name in ("openai", "anthropic")})
        # google：Google认证；此处设为 调用 auth.google_problem 得到的结果 是同一对象 空值 None。
        google = auth.google_problem() is None                  # Vertex AI: the Google Cloud sign-in, no key
        # 遍历 调用 session.SERVICES.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 spec：协议配置。
        for name, spec in session.SERVICES.items():
            # 分支条件：从 spec 读取键 文本 'auth'，缺失时得到 None 等于 文本 'google'。
            if spec.get("auth") == "google":
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append({"id": name, "label": spec["label"], "name": spec["label"], "present": google,
                             "source": "sign-in" if google else "", "detail": "Google Cloud sign-in",
                             "provider": spec["provider"], "primary": False})
        # 将 rows 返回给调用方；本函数到此结束。
        return rows

    # current_service：当前服务；封装本机 HTTP 服务中的这一处理环节。
    # 参数 s：当前字符串或状态对象。
    @staticmethod
    def current_service(s: dict[str, Any]) -> str | None:
        """Which row of credentials() new sessions use: None for a gateway or an endpoint of the person's own."""
        # 分支条件：从 s 读取键 文本 'gateway'，缺失时得到 None。
        if s.get("gateway"):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # name：当前名称；此处设为 转换成文本（从 s 读取键 'provider'，缺失时得到 None 或 providers.RESPO…）。
        name = str(s.get("provider") or providers.RESPONSES)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # own：自身；此处设为 移除右侧指定字符：providers.get(name).api_base（文本 '/'）。
            own = providers.get(name).api_base.rstrip("/")
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:                       # a provider this version does not know: not one of the rows
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(s.get('api_base') or own)（文本 '/'）。
        base = str(s.get("api_base") or own).rstrip("/")
        # 分支条件：name 等于 providers.COPILOT。
        if name == providers.COPILOT:
            # 将 文本 'copilot' 返回给调用方；本函数到此结束。
            return "copilot"
        # 分支条件：name 等于 providers.RESPONSES 且 base 等于 own。
        if name == providers.RESPONSES and base == own:
            # 将 按 调用 plan_signs（s） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
            return "chatgpt" if plan_signs(s) else "openai"
        # 将 调用 session.service_of（name, base） 得到的结果 返回给调用方；本函数到此结束。
        return session.service_of(name, base)

    # settings：设置；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    def settings(self, cwd: Path | None) -> dict[str, Any]:
        """What the settings panel shows: credentials, the defaults of new sessions, MCP servers, skills."""
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import connections
        # s：当前字符串或状态对象；此处设为 调用 session.load_settings 得到的结果。
        s = session.load_settings()
        # user：用户；此处设为 调用 session.user_file 得到的结果。
        user = session.user_file()
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 ('url', 'error', 'done', 'code', 'service') 逐项取得；仅在本推导式中使用。
        # 推导式变量 k：从 SETTINGS 逐项取得；仅在本推导式中使用。
        # 推导式变量 n：从 mcp.servers(s).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 spec：从 mcp.servers(s).items() 逐项取得；仅在本推导式中使用。
        return {"credentials": self.credentials(),
                "signin": {k: self.signin.get(k) for k in ("url", "error", "done", "code", "service")},
                "provider": s.get("provider") or providers.RESPONSES,
                "model": session.new_config(cwd or self.cwd, interactive=True).get("model"),
                "current": self.current_service(s),
                "gateway": bool(s.get("gateway")), "api_base": s.get("api_base"),
                "connection_name": (s.get("connections", {}).get(s.get("active_connection")) or {}).get("name"),
                "connection_credential": connections.credential(s),
                "values": {k: s.get(k) for k in SETTINGS},
                "mcp": [{"name": n, "target": mcp.describe(spec), "kind": "url" if spec.get("url") else "command"}
                        for n, spec in mcp.servers(s).items()],
                "skills": session.skills(cwd or auth.home(), project=cwd is not None and session.trust(cwd) is True),
                "instructions": str(user) if user else None, "home": str(auth.home()), "version": __version__,
                "paths": {"config": str(session.settings_path()), "sessions": str(session.sessions_dir())}}

    # save_key：保存键；封装本机 HTTP 服务中的这一处理环节。
    # 参数 service：服务。
    # 参数 key：查找键。
    # 参数 make_default：构建默认。
    def save_key(self, service: str, key: str, make_default: bool = False) -> None:
        """An API key typed into the page: kept in auth.json like `freehand login <service>` keeps it. The only
        credential there is (or when *make_default* is set) becomes what new sessions use."""
        # 分支条件：service 不属于 KEYS 或 移除首尾指定字符：key 不成立。
        if service not in KEYS or not key.strip():
            # 抛出 调用 ApiError（400, 文本 'No key was given.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "No key was given.")
        # _：内部辅助操作；此处设为 KEYS 中 service 对应的部分。
        # provider：模型协议适配器；此处设为 KEYS 中 service 对应的部分。
        # env：子进程环境变量；此处设为 KEYS 中 service 对应的部分。
        _, provider, env = KEYS[service]
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # others：其余条目；此处设为 调用 store.has_login 得到的结果 或 调用 copilot.ready 得到的结果 或 调用 any（遍历并筛选后生成 providers…。
        # 推导式变量 v：从 KEYS.values() 逐项取得；仅在本推导式中使用。
        others = store.has_login() or copilot.ready() or any(providers.api_key(v[2]) for v in KEYS.values())
        # preset：预设；此处设为 按 make_default 或 others 不成立 选择两个候选值之一。
        preset = self.preset(service) if make_default or not others else None
        # store.set_api_key：执行设置API键，传入 env, 移除首尾指定字符：key。
        store.set_api_key(env, key.strip())
        # 分支条件：preset 不是同一对象 空值 None。
        if preset is not None:
            # session.set_default_provider：执行设置默认协议适配器，传入 provider, preset。
            session.set_default_provider(provider, preset)

    # use_service：use服务；封装本机 HTTP 服务中的这一处理环节。
    # 参数 service：服务。
    def use_service(self, service: str) -> None:
        """Make an already-configured built-in service (or chatgpt) the default for new sessions."""
        # 分支条件：service 等于 文本 'copilot'。
        if service == "copilot":
            # session.set_default_provider：执行设置默认协议适配器，传入 providers.COPILOT。
            session.set_default_provider(providers.COPILOT)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：service 等于 文本 'chatgpt'。
        if service == "chatgpt":
            # session.set_default_provider：执行设置默认协议适配器，传入 providers.RESPONSES, 调用 self.preset（service） 得到的结果。
            session.set_default_provider(providers.RESPONSES, self.preset(service))
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：service 不属于 KEYS。
        if service not in KEYS:
            # 抛出 调用 ApiError（400, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, f"Unknown service {service!r}.")
        # session.set_default_provider：执行设置默认协议适配器，传入 KEYS 中 service 对应的部分 中 1 对应的部分, 调用 self.preset（service） 得到的结果。
        session.set_default_provider(KEYS[service][1], self.preset(service))

    # preset：预设；封装本机 HTTP 服务中的这一处理环节。
    # 参数 service：服务。
    @staticmethod
    def preset(service: str) -> dict[str, Any]:
        """The settings that pick *service* out of the others on its provider. The sign-in and an OpenAI key share
        one provider, and auth says which of the two signs (without it the sign-in always would)."""
        # 分支条件：service 等于 文本 'chatgpt'。
        if service == "chatgpt":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"auth": "auto"}
        # 分支条件：service 等于 文本 'openai'。
        if service == "openai":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"auth": "api_key"}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 session.service_settings（service） 得到的结果 返回给调用方；本函数到此结束。
            return session.service_settings(service)
        # 捕获 ValueError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except ValueError as exc:            # an Azure resource's name: asked for where a connection is added
            # 抛出 调用 ApiError（400, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, f"{exc} Add it in Settings → Models.") from None

    # sign_out：signout；封装本机 HTTP 服务中的这一处理环节。
    # 参数 service：服务。
    def sign_out(self, service: str) -> None:
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # 分支条件：service 属于 KEYS。
        if service in KEYS:
            # store.set_api_key：执行设置API键，传入 KEYS 中 service 对应的部分 中 2 对应的部分, 空值 None。
            store.set_api_key(KEYS[service][2], None)
        # 分支条件：service 等于 文本 'copilot'。
        elif service == "copilot":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.runtime import copilot
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # copilot.invoke：执行调用，传入 文本 'logout'。
                copilot.invoke("logout")
            # 捕获 copilot.CopilotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except copilot.CopilotError as exc:
                # 抛出 调用 ApiError（400, 转换成文本（exc）） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, str(exc)) from None
        # 分支条件：service 等于 文本 'chatgpt'。
        elif service == "chatgpt":
            # auth.logout：执行退出登录，传入 store。
            auth.logout(store)
        else:
            # 抛出 调用 ApiError（400, 文本 'There is no such credential.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "There is no such credential.")

    # sign_in_copilot：sign内部copilot；封装本机 HTTP 服务中的这一处理环节。
    # 参数 allow_plaintext：允许plaintext。
    def sign_in_copilot(self, allow_plaintext: bool = False) -> dict[str, Any]:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 分支条件：调用 copilot.available 得到的结果 不成立。
        if not copilot.available():
            # 抛出 调用 ApiError（400, copilot.INSTALL） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, copilot.INSTALL)
        # 分支条件：allow_plaintext 不成立。
        if not allow_plaintext:
            # Nothing is started: the page asks first, so that no device code is issued for a sign-in that the
            # runtime, its keychain turned off, could then only keep in a file the person never agreed to.
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"service": "copilot", "consent": str(copilot.storage()), "url": None, "code": None,
                    "error": None, "done": False}
        # state：当前状态；此处设为 按字段组织的字典。
        state: dict[str, Any] = {"url": None, "code": None, "error": None, "done": False, "service": "copilot"}
        # ready：是否已就绪；此处设为 创建跨线程信号：threading。
        ready = threading.Event()

        # notify：通知；封装本机 HTTP 服务中的这一处理环节。
        # 参数 message：消息文本或消息对象。
        def notify(message: dict) -> None:
            # 分支条件：从 message 读取键 文本 'login'，缺失时得到 None。
            if message.get("login"):
                # state.update：合并新字段或新成员。
                state.update(message["login"])
                # ready.set：发出信号或设置状态，通知其他等待方。
                ready.set()

        # run：运行；封装本机 HTTP 服务中的这一处理环节。
        def run() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # result：处理结果；此处设为 调用 copilot.invoke（文本 'login'） 得到的结果。
                result = copilot.invoke("login", notify=notify, timeout=600, data={"allow_plaintext": True})
                # 分支条件：从 result 读取键 文本 'authenticated'，缺失时得到 None 不成立。
                if not result.get("authenticated"):
                    # 抛出 调用 copilot.CopilotError（文本 'GitHub Copilot sign-in was not complet…） 得到的结果，让上层按错误路径处理。
                    raise copilot.CopilotError("GitHub Copilot sign-in was not completed.")
                # 更新 state['done']，写入 真值 True。
                state["done"] = True
            # 捕获 copilot.CopilotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except copilot.CopilotError as exc:
                # 更新 state['error']，写入 转换成文本（exc）。
                state["error"] = str(exc)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:
                # 更新 state['error']，写入 文本 'Could not sign in with GitHub Copilot.…。
                state["error"] = "Could not sign in with GitHub Copilot. Check the SDK installation and network."
            finally:
                # ready.set：发出信号或设置状态，通知其他等待方。
                ready.set()
        # 进入受管理区域：self._signin_lock；退出时由上下文管理器收尾。
        with self._signin_lock:
            # 分支条件：从 self.signin 读取键 'service'，缺失时得到 None 等于 文本 'copilot' 且 self.signin.get('done') 或
            # self.signin.get(…。
            if self.signin.get("service") == "copilot" and not (self.signin.get("done") or self.signin.get("error")):
                # 将 构造字典副本或新字典（self.signin） 返回给调用方；本函数到此结束。
                return dict(self.signin)
            # self.signin：signin；此处设为 state。
            self.signin = state
        # threading.Thread(target=run, name='freehand-copilot-signin', …：执行Thread(target=run,
        # name='freehand-copilot-signin', …，传入 。
        threading.Thread(target=run, name="freehand-copilot-signin", daemon=True).start()
        # ready.wait：等待操作结束或收到信号。
        ready.wait(1)
        # 将 构造字典副本或新字典（state） 返回给调用方；本函数到此结束。
        return dict(state)

    # sign_in：sign内部；封装本机 HTTP 服务中的这一处理环节。
    def sign_in(self) -> dict[str, Any]:
        """Start the ChatGPT sign-in: the browser part happens at the address returned, and settings() says when
        it is done."""
        # state：当前状态；此处设为 按字段组织的字典。
        state: dict[str, Any] = {"url": None, "error": None, "done": False}
        # ready：是否已就绪；此处设为 创建跨线程信号：threading。
        ready = threading.Event()

        # opened：opened；封装本机 HTTP 服务中的这一处理环节。
        # 参数 url：目标 URL。
        def opened(url: str) -> None:
            # 更新 state['url']，写入 url。
            state["url"] = url
            # ready.set：发出信号或设置状态，通知其他等待方。
            ready.set()

        # run：运行；封装本机 HTTP 服务中的这一处理环节。
        def run() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # auth.login：执行登录，传入 调用 auth.Store 得到的结果。
                # 回调参数 text：当前文本；调用匿名函数时才传入。
                auth.login(auth.Store(), open_browser=opened, notify=lambda text: None)
                # 更新 state['done']，写入 真值 True。
                state["done"] = True
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:  # noqa: BLE001  (AuthError, a port in use, no network: all are told to the person)
                # 更新 state['error']，写入 转换成文本（exc） 或 exc.__class__.__name__。
                state["error"] = str(exc) or exc.__class__.__name__
            # ready.set：发出信号或设置状态，通知其他等待方。
            ready.set()

        # self.signin：signin；此处设为 state。
        self.signin = state
        # threading.Thread(target=run, name='freehand-signin', daemon=T…：执行Thread(target=run, name='freehand-signin',
        # daemon=T…，传入 。
        threading.Thread(target=run, name="freehand-signin", daemon=True).start()
        # ready.wait：等待操作结束或收到信号。
        ready.wait(20)
        # 将 遍历并筛选后生成 state.get(k) 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 ('url', 'error', 'done', 'code', 'service') 逐项取得；仅在本推导式中使用。
        return {k: state.get(k) for k in ("url", "error", "done", "code", "service")}

    # remove：移除；封装本机 HTTP 服务中的这一处理环节。
    # 参数 sid：会话编号。
    def remove(self, sid: str) -> None:
        """Take a session out of the list. Its directory is moved to trash/ under Freehand's home, not deleted."""
        # c：当前字符或组件；此处设为 调用 self.controller（sid） 得到的结果。
        c = self.controller(sid)
        # c.idle：执行空闲，传入 。
        c.idle()
        # 分支条件：调用 c.locked_elsewhere 得到的结果。
        if c.locked_elsewhere():
            # 抛出 调用 ApiError（409, 文本 'This session is working in another pro…） 得到的结果，让上层按错误路径处理。
            raise ApiError(409, "This session is working in another process. Stop it before deleting it.")
        # owned：归属状态；此处设为 遍历并筛选后生成 t。
        # 推导式变量 t：从 list(self.workbench.terminals.values()) 逐项取得；仅在本推导式中使用。
        owned = [t for t in list(self.workbench.terminals.values()) if t.owner == sid]
        # 分支条件：调用 any（遍历并筛选后生成 t.process.poll() is None） 得到的结果。
        # 推导式变量 t：从 owned 逐项取得；仅在本推导式中使用。
        if any(t.process.poll() is None for t in owned):
            # 抛出 调用 ApiError（409, 文本 "Close this conversation's integrated t…） 得到的结果，让上层按错误路径处理。
            raise ApiError(409, "Close this conversation's integrated terminals before deleting it.")
        # 遍历 owned；逐项处理以保留条目之间的对应关系。
        # 循环变量 terminal：终端。
        for terminal in owned:
            # self.workbench.terminals.pop：取出并移除已处理的成员。
            self.workbench.terminals.pop(terminal.id, None)
        # c.emit：执行发送事件，传入 按字段组织的字典。
        c.emit({"type": "deleted"})                     # a page open on it elsewhere moves on, and says why
        # 更新 c.closed，写入 真值 True。
        c.closed = True
        # c.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
        c.suggestions.cancel()
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.controllers.pop：取出并移除已处理的成员。
            self.controllers.pop(sid, None)
        # trash：移入回收站；此处设为 由 auth.home() / 'trash' 计算得到的值。
        trash = auth.home() / "trash"
        # trash.mkdir：创建所需目录。
        trash.mkdir(parents=True, exist_ok=True)
        # target：目标位置或对象；此处设为 由 trash / sid 计算得到的值。
        target = trash / sid
        # 分支条件：检查路径是否存在：target。
        if target.exists():
            # 更新 target，采用 由 trash / f'{sid}-{int(time.time())}' 计算得到的值。
            target = trash / f"{sid}-{int(time.time())}"
        # Write the timestamp before the session becomes visible to gc.
        # (c.dir / session.TRASHED_AT).touch：执行touch，传入 。
        (c.dir / session.TRASHED_AT).touch()
        # shutil.move：执行move，传入 转换成文本（c.dir）, 转换成文本（target）。
        shutil.move(str(c.dir), str(target))

    # files：文件；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 q：当前查询或队列。
    def files(self, cwd: Path, q: str) -> list[str]:
        """Paths in *cwd* that match what was typed after an @, best first: git's own list where there is one."""
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # -z: without it Git quotes and escapes a name with non-ASCII bytes, a quote, a backslash or a tab
            # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 6 项的列表） 得到的结果。
            out = subprocess.run([*session.GIT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                 cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", timeout=10)
            # names：名称集合；此处设为 按 out.returncode 等于 0 选择两个候选值之一。
            # 推导式变量 n：从 out.stdout.split('\x00') 逐项取得；仅在本推导式中使用。
            names = [n for n in out.stdout.split("\0") if n] if out.returncode == 0 else None
        # 捕获 (OSError, subprocess.TimeoutExpired)，在此执行对应的处理策略。
        except (OSError, subprocess.TimeoutExpired):
            # 更新 names，采用 空值 None。
            names = None
        # 分支条件：names 是同一对象 空值 None。
        if names is None:
            # 更新 names，采用 空列表。
            names = []
            # 遍历 调用 os.walk（cwd） 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 root：根目录或入口节点。
            # 循环变量 dirs：目录。
            # 循环变量 found：查询或匹配结果。
            for root, dirs, found in os.walk(cwd):
                # 更新 dirs[:]，写入 遍历并筛选后生成 d。
                # 推导式变量 d：从 dirs 逐项取得；仅在本推导式中使用。
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
                # 更新 names：names += [os.path.relpath(os.path.join(root, f), cwd) for f i…；在原有值上应用本次变化。
                # 推导式变量 f：从 found 逐项取得；仅在本推导式中使用。
                names += [os.path.relpath(os.path.join(root, f), cwd) for f in found]
                # 分支条件：计算长度（names） 大于 FILES_MAX。
                if len(names) > FILES_MAX:
                    # 结束当前循环，转到循环后面的处理。
                    break
        # 更新 q，采用 转成小写便于比较：q。
        q = q.lower()
        # hits：命中项；此处设为 遍历并筛选后生成 n。
        # 推导式变量 n：从 names[:FILES_MAX] 逐项取得；仅在本推导式中使用。
        hits = [n for n in names[:FILES_MAX] if q in n.lower()]
        # hits.sort：执行排序，传入 。
        # 回调参数 n：数量或长度；调用匿名函数时才传入。
        hits.sort(key=lambda n: (q not in os.path.basename(n).lower(), not os.path.basename(n).lower().startswith(q),
                                 len(n)))
        # 将 hits 中 :30 对应的部分 返回给调用方；本函数到此结束。
        return hits[:30]

    # commands：命令；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 c：当前字符或组件。
    def commands(self, cwd: Path | None, c: Controller | None) -> list[dict[str, str]]:
        """The slash commands that are messages (usercommands.py), for the page's `/` menu: the project's own only
        where the session (or, before there is one, the folder) is trusted, as for its skills."""
        # project：当前项目；此处设为 按 c 选择两个候选值之一。
        project = (c.agent.cfg.get("project_instructions", True) is not False if c
                   else cwd is not None and session.trust(cwd) is True)
        # 将 遍历并筛选后生成 {k: cmd[k] for k in ('name', 'description', 'ki… 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 ('name', 'description', 'kind') 逐项取得；仅在本推导式中使用。
        # 推导式变量 cmd：从 usercommands.available(c.cwd if c else cwd or auth.hom… 逐项取得；仅在本推导式中使用。
        return [{k: cmd[k] for k in ("name", "description", "kind")}
                for cmd in usercommands.available(c.cwd if c else cwd or auth.home(), project, PAGE_COMMANDS)]

    # expand：展开；封装本机 HTTP 服务中的这一处理环节。
    # 参数 c：当前字符或组件。
    # 参数 text：当前文本。
    def expand(self, c: Controller, text: str) -> str:
        """A message that starts with the name of a command (`/review this`): the text it stands for. Anything else
        is sent as it was written."""
        # 分支条件：调用 text.lstrip().startswith（文本 '/'） 得到的结果 不成立。
        if not text.lstrip().startswith("/"):
            # 将 text 返回给调用方；本函数到此结束。
            return text
        # project：当前项目；此处设为 从 c.agent.cfg 读取键 文本 'project_instructions'，缺失时用 真值 True 不是同一对象 假值 False。
        project = c.agent.cfg.get("project_instructions", True) is not False
        # 将 调用 usercommands.expand（c.cwd, text） 得到的结果 或 text 返回给调用方；本函数到此结束。
        return usercommands.expand(c.cwd, text, project, PAGE_COMMANDS) or text

    # pictures：图片；封装本机 HTTP 服务中的这一处理环节。
    # 参数 c：当前字符或组件。
    # 参数 names：名称集合。
    def pictures(self, c: Controller, names: Any) -> list[tuple[str, bytes]]:
        """Images kept with the session, by name, to send again (a message tried again or edited)."""
        # found：查询或匹配结果；此处设为 空列表。
        found = []
        # 遍历 按 调用 isinstance（names, list） 得到的结果 选择两个候选值之一 中 :IMAGES_MAX 对应的部分；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in (names if isinstance(names, list) else [])[:IMAGES_MAX]:
            # path：文件或资源路径；此处设为 由 c.dir / 'images' / str(name) 计算得到的值。
            path = c.dir / "images" / str(name)
            # 分支条件：检查整个文本是否符合规则：PICTURE（str(name)） 不成立 或 检查是否为普通文件：path 不成立。
            if not PICTURE.fullmatch(str(name)) or not path.is_file():
                # 抛出 调用 ApiError（404, 文本 'An image of that message is no longer …） 得到的结果，让上层按错误路径处理。
                raise ApiError(404, "An image of that message is no longer there.")
            # found.append：追加到集合，留给后续步骤处理。
            found.append((str(name), path.read_bytes()))
        # 将 found 返回给调用方；本函数到此结束。
        return found

    # create：创建；封装本机 HTTP 服务中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 worktree：工作树。
    def create(self, cwd: Path | None, worktree: Any = None) -> Controller:
        """A new session in *cwd*, started as the terminal interface starts one: whether the folder's AGENTS.md and
        skills are loaded follows whether it is trusted, and a folder nobody has decided about is asked about first
        (code "needs_trust")."""
        # 分支条件：调用 self.workbench.config_problem 得到的结果。
        if self.workbench.config_problem():
            # 抛出 调用 ApiError（409, 文本 'Fix the invalid configuration in Servi…） 得到的结果，让上层按错误路径处理。
            raise ApiError(409, "Fix the invalid configuration in Service health before starting a conversation.")
        # 分支条件：cwd 不是同一对象 空值 None 且 调用 session.trust（cwd） 得到的结果 是同一对象 空值 None。
        if cwd is not None and session.trust(cwd) is None:
            # 抛出 调用 ApiError（409, 文本 'Do you trust the files in this folder?'） 得到的结果，让上层按错误路径处理。
            raise ApiError(409, "Do you trust the files in this folder?", "needs_trust",
                           project=session.project_key(cwd))
        # 分支条件：worktree 且 cwd 不是同一对象 空值 None。
        if worktree and cwd is not None:              # a branch and folder of its own, then the session in it
            # 分支条件：调用 isinstance（worktree, dict） 得到的结果 不成立。
            if not isinstance(worktree, dict):
                # 抛出 调用 ApiError（400, 文本 'Invalid worktree.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, "Invalid worktree.")
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import gitflow
            # base：基准路径或基准状态；此处设为 转换成文本（从 worktree 读取键 'base'，缺失时得到 None 或 文本 ''）。
            base = str(worktree.get("base") or "")
            # target：目标位置或对象；此处设为 调用 gitflow.new_worktree（cwd, 从 worktree 读取键 文本 'branch'，缺失时得到 None） 得到的结果。
            target = gitflow.new_worktree(cwd, worktree.get("branch"), base)
            # d：当前目录或记录；此处设为 调用 session.create（target） 得到的结果。
            d = session.create(target, interactive=True, worktree={"project": cwd, "branch": worktree["branch"],
                                                                   "base": base}, web=True)
        else:
            # 更新 d，采用 调用 session.create（cwd） 得到的结果。
            d = session.create(cwd, interactive=True, web=True)
        # 分支条件：转换成文本（cwd） 属于 从 session.load_settings().get('web_projects') or {} 读取键 'hidden'，缺失时得到 None 或 空列表。
        if str(cwd) in ((session.load_settings().get("web_projects") or {}).get("hidden") or []):
            # self.list_project：执行列表项目，传入 cwd, 真值 True。
            self.list_project(cwd, True)              # worked in again: it is a project of the sidebar again
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 更新 self.controllers[d.name]，写入 调用 Controller（d, 构造路径对象（session.info(d) 中 'cwd' 对应的部分）） 得到的结果。
            self.controllers[d.name] = Controller(d, Path(session.info(d)["cwd"]))
            # 将 self.controllers 中 d.name 对应的部分 返回给调用方；本函数到此结束。
            return self.controllers[d.name]


# unexpected：unexpected；封装本机 HTTP 服务中的这一处理环节。
# 参数 exc：捕获的异常，供此分支诊断和分类。
def unexpected(exc: Exception) -> dict[str, Any]:
    """A failure nobody planned for, said as one: what to do first, and the technical detail kept apart for a bug
    report rather than shown as the message."""
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"error": "Something went wrong in Freehand's local service. Try again; if it happens again, Service "
                     "health in Settings has diagnostics to copy.",
            "detail": f"{exc.__class__.__name__}: {exc}"[:2000], "code": "error"}


# Handler：HTTP 请求处理器：在校验边界内把请求分派到业务对象。
class Handler(BaseHTTPRequestHandler):
    # server_version：服务端版本；此处设为 文本 'freehand'。
    server_version = "freehand"
    # protocol_version：协议版本；此处设为 文本 'HTTP/1.1'。
    protocol_version = "HTTP/1.1"
    # hub：管理本机多个会话控制器的对象；此处先声明类型，实际值由后续流程提供。
    hub: Hub

    # log_message：日志消息；封装本机 HTTP 服务中的这一处理环节。
    # 参数 args：解析后的参数。
    def log_message(self, *args: Any) -> None:     # the terminal that started the server stays quiet
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # ---- who is asking -------------------------------------------------------------------------------------------- #
    # own_origin：检查请求来源是否属于当前应用，阻止其他网页借本机浏览器代发操作。
    def own_origin(self) -> set[str]:
        # port：监听或连接端口；此处设为 self.server.server_address 中 1 对应的部分。
        port = self.server.server_address[1]
        # 将 包含 2 项的集合 返回给调用方；本函数到此结束。
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    # own_host：自身主机；封装本机 HTTP 服务中的这一处理环节。
    def own_host(self) -> bool:
        """The Host header must be this server's own, before any static file is served too (DNS rebinding)."""
        # 将 按变量插值得到的文本 属于 调用 self.own_origin 得到的结果 返回给调用方；本函数到此结束。
        return f"http://{self.headers.get('Host', '')}" in self.own_origin()

    # allowed：集中验证普通认证或限定路径的资源票据，再进入具体业务路由。
    # 参数 changing：changing。
    # 参数 query：查询参数或搜索文本。
    # 参数 path：文件或资源路径。
    def allowed(self, changing: bool, query: dict[str, str] | None = None, path: str = "") -> bool:
        # 分支条件：调用 self.own_host 得到的结果 不成立。
        if not self.own_host():
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # origin：来源；此处设为 从 self.headers 读取键 文本 'Origin'，缺失时得到 None。
        origin = self.headers.get("Origin")
        # 分支条件：origin 不是同一对象 空值 None 且 origin 不属于 调用 self.own_origin 得到的结果。
        if origin is not None and origin not in self.own_origin():
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 分支条件：changing 且 移除首尾指定字符：(self.headers.get('Content-Type') or '').split(';')[0] 不等于 文本 'application/json'。
        if changing and (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False                              # a plain form posted from another page cannot be JSON
        # 分支条件：changing 不成立 且 query。
        if not changing and query:
            # ticket：限定路径与有效期的资源访问票据；此处设为 转换成文本（从 query 读取键 'ticket'，缺失时得到 None 或 文本 ''）。
            ticket = str(query.get("ticket") or "")
            # 分支条件：ticket 且 调用 self.hub.ticket_allows（ticket, path） 得到的结果。
            if ticket and self.hub.ticket_allows(ticket, path):
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True                           # EventSource, images, PDF frames and downloads cannot set headers
        # given：调用方或地址明确传入的值；此处设为 文本 ''。
        given = ""
        # bearer：bearer；此处设为 从 self.headers 读取键 文本 'Authorization'，缺失时得到 None 或 文本 ''。
        bearer = self.headers.get("Authorization") or ""
        # 分支条件：调用 bearer.startswith（文本 'Bearer '） 得到的结果。
        if bearer.startswith("Bearer "):
            # 更新 given，采用 bearer 中 7: 对应的部分。
            given = bearer[7:]
        # 将 调用 hmac.compare_digest（把文本编码为字节：given, 把文本编码为字节：self.hub.token） 得到的结果 返回给调用方；本函数到此结束。
        return hmac.compare_digest(given.encode(), self.hub.token.encode())

    # ---- replies -------------------------------------------------------------------------------------------------- #
    # reply：回复；封装本机 HTTP 服务中的这一处理环节。
    # 参数 status：操作状态。
    # 参数 body：请求、响应或文档正文。
    # 参数 content_type：内容type。
    # 参数 headers：HTTP 请求或响应头。
    def reply(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
        # self.send_response：写入 HTTP 状态码。
        self.send_response(status)
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Content-Type", content_type)
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Content-Length", str(len(body)))
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Cache-Control", "no-store")
        # self.send_header：写入 HTTP 响应头。
        self.send_header("X-Content-Type-Options", "nosniff")
        # self.send_header：写入 HTTP 响应头。
        self.send_header("Referrer-Policy", "no-referrer")
        # 分支条件：self.close_connection。
        if self.close_connection:                     # so the browser opens another for what it sends next
            # self.send_header：写入 HTTP 响应头。
            self.send_header("Connection", "close")
        # 遍历 调用 (headers or {}).items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 k：遍历时的键或位置。
        # 循环变量 v：遍历时对应的值。
        for k, v in (headers or {}).items():
            # self.send_header：写入 HTTP 响应头。
            self.send_header(k, v)
        # self.end_headers：结束 HTTP 响应头，后续开始发送正文。
        self.end_headers()
        # self.wfile.write：把内容写到目标流。
        self.wfile.write(body)

    # json：JSON；封装本机 HTTP 服务中的这一处理环节。
    # 参数 payload：传输或事件载荷。
    # 参数 status：操作状态。
    def json(self, payload: Any, status: int = 200) -> None:
        # self.reply：执行回复，传入 status, 把文本编码为字节：json.dumps(payload, ensure_ascii=False)（文本 'utf…。
        self.reply(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    # body：正文；封装本机 HTTP 服务中的这一处理环节。
    def body(self) -> dict[str, Any]:
        # raw_len：原始长度；此处设为 移除首尾指定字符：self.headers.get('Content-Length') or '0'。
        raw_len = (self.headers.get("Content-Length") or "0").strip()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # n：数量或长度；此处设为 转换成整数（raw_len）。
            n = int(raw_len)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 抛出 调用 ApiError（400, 文本 'Invalid Content-Length header.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "Invalid Content-Length header.") from None
        # 分支条件：n 小于 0。
        if n < 0:
            # 抛出 调用 ApiError（400, 文本 'Invalid Content-Length header.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "Invalid Content-Length header.")
        # 分支条件：n 大于 BODY_MAX。
        if n > BODY_MAX:
            # 抛出 调用 ApiError（413, 文本 'The request is too large.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(413, "The request is too large.")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # data：本次读写的数据；此处设为 解析 JSON 文本：json（调用 self.rfile.read（n） 得到的结果 或 b'{}'）。
            data = json.loads(self.rfile.read(n) or b"{}")
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 抛出 调用 ApiError（400, 文本 'The request body is not JSON.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "The request body is not JSON.") from None
        # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
        if not isinstance(data, dict):
            # 抛出 调用 ApiError（400, 文本 'The request body must be a JSON object…） 得到的结果，让上层按错误路径处理。
            raise ApiError(400, "The request body must be a JSON object.")
        # 将 data 返回给调用方；本函数到此结束。
        return data

    # ---- routes --------------------------------------------------------------------------------------------------- #
    # do_GET：处理 HTTP GET；把认证与异常边界放在具体资源分派之外。
    def do_GET(self) -> None:
        # 更新 self.hub.active，写入 读取当前时间戳：time。
        self.hub.active = time.time()
        # url：目标 URL；此处设为 调用 urllib.parse.urlsplit（self.path） 得到的结果。
        url = urllib.parse.urlsplit(self.path)
        # query：查询参数或搜索文本；此处设为 遍历并筛选后生成 v[0]。
        # 推导式变量 k：从 urllib.parse.parse_qs(url.query).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 urllib.parse.parse_qs(url.query).items() 逐项取得；仅在本推导式中使用。
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        # 分支条件：调用 self.own_host 得到的结果 不成立。
        if not self.own_host():
            # self.reply：执行回复，传入 403, b"Not this server's host.\n", 文本 'text/plain; charset=utf-8'。
            self.reply(403, b"Not this server's host.\n", "text/plain; charset=utf-8")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：调用 url.path.startswith（文本 '/api/model-icons/'） 得到的结果 且 调用 url.path.endswith（文本 '.svg'） 得到的结果。
        if url.path.startswith("/api/model-icons/") and url.path.endswith(".svg"):
            # body：请求、响应或文档正文；此处设为 调用 modelicons.svg（url.path 中 len('/api/model-icons/'):-4 对应的部分） 得到的结果。
            body = modelicons.svg(url.path[len("/api/model-icons/"):-4])
            # 分支条件：body 是同一对象 空值 None。
            if body is None:
                # self.reply：执行回复，传入 404, b'No such icon.\n', 文本 'text/plain; charset=utf-8'。
                self.reply(404, b"No such icon.\n", "text/plain; charset=utf-8")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # Public brand assets; still behind Host so a rebound name cannot read them.
            # self.reply：执行回复，传入 200, body, 文本 'image/svg+xml', 按字段组织的字典。
            self.reply(200, body, "image/svg+xml", {"Cache-Control": "max-age=604800",
                                                    "Content-Security-Policy": "sandbox; default-src 'none'; "
                                                                               "style-src 'unsafe-inline'"})
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：url.path 属于 STATIC。
        if url.path in STATIC:
            # 分支条件：url.path 等于 文本 '/' 且 文本 'token' 属于 query。
            if url.path == "/" and "token" in query:
                # ok：是否成功；此处设为 调用 hmac.compare_digest（把文本编码为字节：query['token'], 把文本编码为字节：self.hub.token） 得到的结果。
                ok = hmac.compare_digest(query["token"].encode(), self.hub.token.encode())
                # 分支条件：ok 不成立。
                if not ok:
                    # self.reply：执行回复，传入 403, b'This link is not valid for the running server.\n', 文本 'te…。
                    self.reply(403, b"This link is not valid for the running server.\n", "text/plain; charset=utf-8")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
            # data：本次读写的数据；此处设为 STATIC 中 url.path 对应的部分。
            # kind：条目或事件类型；此处设为 STATIC 中 url.path 对应的部分。
            data, kind = STATIC[url.path]
            # 分支条件：url.path 等于 文本 '/'。
            if url.path == "/":
                # 更新 data，采用 调用 themed（data） 得到的结果。
                data = themed(data)
            # self.reply：执行回复，传入 200, data, kind, 按字段组织的字典。
            self.reply(200, data, kind, {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob: "
                                           # site icons of web links in replies (md.js `webIcon`)
                                           "https://www.google.com https://*.gstatic.com; "
                                           "frame-src 'self' blob: http://localhost:* http://127.0.0.1:*; "
                                           "frame-ancestors 'none'"})
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：调用 self.allowed 得到的结果 不成立。
        if not self.allowed(changing=False, query=query, path=url.path):
            # self.reply：执行回复，传入 403, b'Open Freehand with the address `freehand web` printed; th…。
            self.reply(403, b"Open Freehand with the address `freehand web` printed; this one carries no sign-in.\n",
                       "text/plain; charset=utf-8")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.get：执行获取，传入 url.path, query。
            self.get(url.path, query)
        # 捕获 workbench.WorkbenchError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except workbench.WorkbenchError as exc:
            # self.json：执行JSON，传入 按字段组织的字典, exc.status。
            self.json({"error": str(exc), "code": exc.code}, exc.status)
        # 捕获 ApiError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except ApiError as exc:
            # self.json：执行JSON，传入 exc.payload, exc.status。
            self.json(exc.payload, exc.status)
        # 捕获 (ControlError, session.SettingsError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (ControlError, session.SettingsError) as exc:
            # self.json：执行JSON，传入 按字段组织的字典, 409。
            self.json({"error": str(exc), "code": "refused", "detail": getattr(exc, "detail", "")}, 409)
        # 捕获 (BrokenPipeError, ConnectionResetError)，在此执行对应的处理策略。
        except (BrokenPipeError, ConnectionResetError):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # self.json：执行JSON，传入 调用 unexpected（exc） 得到的结果, 500。
            self.json(unexpected(exc), 500)

    # get：获取；封装本机 HTTP 服务中的这一处理环节。
    # 参数 path：文件或资源路径。
    # 参数 query：查询参数或搜索文本。
    def get(self, path: str, query: dict[str, str]) -> None:
        # hub：管理本机多个会话控制器的对象；此处设为 self.hub。
        hub = self.hub
        # parts：拆分后的内容片段；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 path.split('/') 逐项取得；仅在本推导式中使用。
        parts = [p for p in path.split("/") if p]
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "ticket"]:
            # scope：票据或操作允许影响的路径范围；此处设为 转换成文本（从 query 读取键 'scope'，缺失时得到 None 或 文本 ''）。
            scope = str(query.get("scope") or "")
            # 分支条件：scope 等于 '/api/workbench/bootstrap.js' 或 检查整个文本是否符合规则：re（'/api/sessions/[A-Za-z0-9_.-]+/', scope）
            # 不…。
            if not (scope == "/api/workbench/bootstrap.js"
                    or re.fullmatch(r"/api/sessions/[A-Za-z0-9_.-]+/", scope)):
                # 抛出 调用 ApiError（400, 文本 'That scope cannot receive a ticket.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, "That scope cannot receive a ticket.")
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"ticket": hub.issue_ticket(scope, str(query.get("held") or "")), "expires_in": TICKET_TTL_S})
        # 分支条件：parts 等于 包含 3 项的列表。
        elif parts == ["api", "workbench", "bootstrap.js"]:
            # values：值集合；此处设为 调用 json.dumps(workbench.workbench_state.read(), ensure_ascii=Tru…（文本 '<', 文本 …。
            values = json.dumps(workbench.workbench_state.read(), ensure_ascii=True).replace("<", "\\u003c")
            # self.reply：执行回复，传入 200, 把文本编码为字节：'window.freehandSavedState=' + values + ';', 文本 't…。
            self.reply(200, ("window.freehandSavedState=" + values + ";").encode(), "text/javascript; charset=utf-8")
        # 分支条件：计算长度（parts） 等于 3 且 parts 中 :2 对应的部分 等于 包含 2 项的列表。
        elif len(parts) == 3 and parts[:2] == ["api", "workbench"]:
            # self.json：执行JSON，传入 从 hub.workbench 读取键 parts 中 2 对应的部分，缺失时用 query。
            self.json(hub.workbench.get(parts[2], query))
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'pdf'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "pdf":
            # file：当前文件；此处设为 调用 linked_file（调用 hub.controller（parts 中 2 对应的部分） 得到的结果, 从 que…） 得到的结果。
            file = linked_file(hub.controller(parts[2]), query.get("path", ""))
            # info：当前对象的说明信息；此处设为 调用 file_preview（file） 得到的结果。
            info = file_preview(file)
            # 分支条件：info 中 文本 'kind' 对应的部分 不等于 文本 'pdf'。
            if info["kind"] != "pdf":
                # 抛出 调用 ApiError（415, 文本 'Not a PDF.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(415, "Not a PDF.")
            # 进入受管理区域：调用 file.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 stream：流式连接。
            with file.open("rb") as stream:
                # body：请求、响应或文档正文；此处设为 调用 stream.read（30000001） 得到的结果。
                body = stream.read(30_000_001)
            # 分支条件：计算长度（body） 大于 30000000。
            if len(body) > 30_000_000:
                # 抛出 调用 ApiError（413, 文本 'PDF is too large.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(413, "PDF is too large.")
            # self.reply：执行回复，传入 200, body, 文本 'application/pdf', 按字段组织的字典。
            self.reply(200, body, "application/pdf", {"Content-Disposition": "inline",
                       "Content-Security-Policy": "sandbox; frame-ancestors 'self'"})
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "ping"]:              # desktop heartbeat and build replacement safety
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"build": hub.build, "version": __version__,
                       "busy": hub.busy() or hub.workbench.terminals_running(), "pid": os.getpid()})
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "state"]:
            # limit：本次操作上限；此处设为 按 调用 str(query.get('projects') or '').isdigit … 选择两个候选值之一。
            limit = int(query["projects"]) if str(query.get("projects") or "").isdigit() else MAX_LISTED
            # every：每项；此处设为 遍历并筛选后生成 p。
            # 推导式变量 p：从 str(query.get('all') or '').split('\n') 逐项取得；仅在本推导式中使用。
            every = [p for p in str(query.get("all") or "").split("\n") if p]
            # 分支条件：从 query 读取键 文本 'all_no_project'，缺失时得到 None 等于 文本 '1'。
            if query.get("all_no_project") == "1":
                # every.append：追加到集合，留给后续步骤处理。
                every.append(None)
            # self.json：执行JSON，传入 调用 hub.overview（调用 hub.location（query） 得到的结果, limit） 得到的结果。
            self.json(hub.overview(hub.location(query), limit, every))
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "models"]:              # before there is a session: what one started here could use
            # cid：连接标识；此处设为 从 query 读取键 文本 'connection'，缺失时得到 None。
            cid = query.get("connection")
            # 分支条件：cid。
            if cid:                                   # another saved connection's models, grouped in the picker
                # cfg：运行配置；此处设为 调用 connections.picker_config（cid, 调用 hub.location（query） 得到的结果 或 hub.cwd） 得到的…。
                cfg = connections.picker_config(cid, hub.location(query) or hub.cwd)
            else:
                # 更新 cfg，采用 调用 session.new_config（调用 hub.location（query） 得到的结果 或 hub.cwd） 得到的结果。
                cfg = session.new_config(hub.location(query) or hub.cwd, interactive=True)
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.json：执行JSON，传入 调用 ui.models_reply（cfg） 得到的结果。
                self.json(ui.models_reply(cfg))
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:  # noqa: BLE001  (no key, no network, a service without a model list)
                # code：状态码、代码文本或错误代号；此处设为 调用 connections.discovery_error（exc） 得到的结果。
                # message：消息文本或消息对象；此处设为 调用 connections.discovery_error（exc） 得到的结果。
                code, message = connections.discovery_error(exc)
                # 抛出 调用 ApiError（502, message） 得到的结果，让上层按错误路径处理。
                raise ApiError(502, message, code="discovery_" + code) from None
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "archived"]:            # a project's archived sessions, which the list leaves out
            # project：当前项目；此处设为 按 从 query 读取键 'no_project'，缺失时得到 None 等于 文本 '1' 选择两个候选值之一。
            project = None if query.get("no_project") == "1" else str(query.get("path") or "")
            # self.json：执行JSON，传入 按字段组织的字典。
            # 推导式变量 s：从 session.all_sessions() 逐项取得；仅在本推导式中使用。
            self.json({"hits": [hub.row(s) for s in session.all_sessions()
                                if s.get("archived") and s.get("interactive") and session.project_path(s) == project]})
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "commands"]:
            # sid：会话编号；此处设为 转换成文本（从 query 读取键 'session'，缺失时得到 None 或 文本 ''）。
            sid = str(query.get("session") or "")
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"commands": hub.commands(hub.location(query), hub.controller(sid) if sid else None)})
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "settings"]:
            # self.json：执行JSON，传入 调用 hub.settings（调用 hub.location（query） 得到的结果） 得到的结果。
            self.json(hub.settings(hub.location(query)))
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "search"]:
            # q：当前查询或队列；此处设为 转换成文本（query.get('q') 或 ''） 中 :200 对应的部分。
            q = str(query.get("q") or "")[:200]
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"hits": hub.search(q), "projects": hub.found_projects(q, hub.location(query))})
        # 分支条件：parts 等于 包含 2 项的列表。
        elif parts == ["api", "files"]:
            # cwd：命令执行的工作目录；此处设为 调用 hub.location（query） 得到的结果。
            cwd = hub.location(query)
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"files": hub.files(cwd, query.get("q", "")) if cwd else []})
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'tools'。
        elif len(parts) == 4 and parts[:2] == ["api", "mcp"] and parts[3] == "tools":
            # spec：协议配置；此处设为 从 mcp.servers(session.load_settings()) 读取键 parts 中 2 对应的部分，缺失时得到 None。
            spec = mcp.servers(session.load_settings()).get(parts[2])
            # 分支条件：spec 是同一对象 空值 None。
            if spec is None:
                # 抛出 调用 ApiError（404, 文本 'No such MCP server.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(404, "No such MCP server.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 进入受管理区域：调用 mcp.open_client（parts 中 2 对应的部分, spec） 得到的结果；退出时由上下文管理器收尾。
                # 区域变量 client：客户端实例或客户端标识。
                with mcp.open_client(parts[2], spec, timeout=30) as client:
                    # tools：模型可调用的工具描述；此处设为 调用 client.tools 得到的结果。
                    tools = client.tools()
            # 捕获 mcp.McpError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except mcp.McpError as exc:
                # 抛出 调用 ApiError（502, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise ApiError(502, f"{parts[2]}: {exc}") from None
            # self.json：执行JSON，传入 按字段组织的字典。
            # 推导式变量 t：从 tools 逐项取得；仅在本推导式中使用。
            self.json({"tools": [{"name": t["name"], "description": str(t.get("description") or "").strip()[:400]}
                                 for t in tools]})
        # 分支条件：计算长度（parts） 等于 3 且 parts 中 :2 对应的部分 等于 包含 2 项的列表。
        elif len(parts) == 3 and parts[:2] == ["api", "sessions"]:
            # c：当前字符或组件；此处设为 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            c = hub.controller(parts[2])
            # 分支条件：从 query 读取键 文本 'history'，缺失时得到 None 属于 包含 2 项的元组。
            if query.get("history") in ("recent", "sent"):
                # before：变更前的状态；此处设为 从 query 读取键 文本 'before'，缺失时用 文本 ''。
                before = query.get("before", "")
                # sent_only：已发送仅保留；此处设为 query 中 文本 'history' 对应的部分 等于 文本 'sent'。
                sent_only = query["history"] == "sent"
                # 分支条件：（before 或 sent_only） 且 检查整个文本是否符合规则：re（'[0-9]{1,12}:[0-9]{1,20}', before） 不成立。
                if (before or sent_only) and not re.fullmatch(r"[0-9]{1,12}:[0-9]{1,20}", before):
                    # 抛出 调用 ApiError（400, 文本 'Invalid history cursor.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(400, "Invalid history cursor.")
                # page：页面；此处设为 调用 c.history_index.page（c.dir, before） 得到的结果。
                page = c.history_index.page(c.dir, before, sent_only=sent_only)
                # 分支条件：page 是同一对象 空值 None。
                if page is None:
                    # 抛出 调用 ApiError（409, 文本 'Conversation changed. Reopen it to see…） 得到的结果，让上层按错误路径处理。
                    raise ApiError(409, "Conversation changed. Reopen it to see earlier messages.", "history_changed")
                # 分支条件：before。
                if before:
                    # self.json：执行JSON，传入 page。
                    self.json(page)
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
            else:
                # 更新 page，采用 按字段组织的字典。
                page = {"history": history(c.dir)}
            # self.json：执行JSON，传入 按字段组织的字典。
            self.json({"state": c.state(), **page,
                       "asset_ticket": hub.issue_ticket(f"/api/sessions/{parts[2]}/"),
                       "asset_ticket_expires_in": TICKET_TTL_S})
        # 分支条件：计算长度（parts） 等于 5 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 属于 包含 2 项的元组。
        elif len(parts) == 5 and parts[:2] == ["api", "sessions"] and parts[3] in ("images", "queued-images"):
            # 分支条件：检查整个文本是否符合规则：PICTURE（parts 中 4 对应的部分） 不成立。
            if not PICTURE.fullmatch(parts[4]):
                # 抛出 调用 ApiError（404, 文本 'No such image.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(404, "No such image.")
            # folder：项目目录；此处设为 hub.controller(parts[2]).dir。
            folder = hub.controller(parts[2]).dir
            # 分支条件：parts 中 3 对应的部分 等于 文本 'queued-images'。
            if parts[3] == "queued-images":
                # 更新 folder，采用 由 folder / '.state' / 'queue' 计算得到的值。
                folder = folder / ".state" / "queue"
            # 更新 path，采用 由 folder / 'images' / parts[4] 计算得到的值。
            path = folder / "images" / parts[4]
            # 分支条件：检查是否为普通文件：path 不成立。
            if not path.is_file():
                # 抛出 调用 ApiError（404, 文本 'No such image.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(404, "No such image.")
            # kind：条目或事件类型；此处设为 按字段组织的字典。
            kind = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
            # self.reply：执行回复，传入 200, 读取原始字节：path, kind 中 path.suffix 中 1: 对应的部分 对应的部分, 按字段组织的字典。
            self.reply(200, path.read_bytes(), kind[path.suffix[1:]], {"Cache-Control": "private, max-age=86400"})
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'file'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "file":
            # data：本次读写的数据；此处设为 调用 hub.controller(parts[2]).image_file（从 query 读取键 文本 'path'，缺失时用 文本 ''） 得到的结果。
            data, kind = hub.controller(parts[2]).image_file(query.get("path", ""))
            # self.reply：执行回复，传入 200, data, kind, 按字段组织的字典。
            self.reply(200, data, kind, {"Cache-Control": "no-store"})
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 属于 包含 3 项的元组。
        elif (len(parts) == 4 and parts[:2] == ["api", "sessions"]
              and parts[3] in ("file-info", "file-preview", "download")):
            # 更新 path，采用 调用 linked_file（调用 hub.controller（parts 中 2 对应的部分） 得到的结果, 从 que…） 得到的结果。
            path = linked_file(hub.controller(parts[2]), query.get("path", ""))
            # 分支条件：parts 中 3 对应的部分 等于 文本 'file-info'。
            if parts[3] == "file-info":
                # self.json：执行JSON，传入 调用 linked_file_info（path） 得到的结果。
                self.json(linked_file_info(path))
            # 分支条件：parts 中 3 对应的部分 等于 文本 'file-preview'。
            elif parts[3] == "file-preview":
                # 更新 info，采用 调用 file_preview（path） 得到的结果。
                info = file_preview(path)
                # 分支条件：info 中 文本 'kind' 对应的部分 等于 文本 'html'。
                if info["kind"] == "html":
                    # 更新 info['preview_url']，写入 调用 hub.html_previews.url（path） 得到的结果。
                    info["preview_url"] = hub.html_previews.url(path)
                # self.json：执行JSON，传入 info。
                self.json(info)
            else:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
                    # 区域变量 f：当前文件句柄或回调。
                    with path.open("rb") as f:
                        # 分支条件：path.stat().st_size 大于 DOWNLOAD_MAX。
                        if path.stat().st_size > DOWNLOAD_MAX:
                            # 抛出 调用 ApiError（413, 文本 'This file is too large to download her…） 得到的结果，让上层按错误路径处理。
                            raise ApiError(413, "This file is too large to download here. Use Show in folder instead.")
                        # 更新 body，采用 调用 f.read（由 DOWNLOAD_MAX + 1 计算得到的值） 得到的结果。
                        body = f.read(DOWNLOAD_MAX + 1)
                    # 分支条件：计算长度（body） 大于 DOWNLOAD_MAX。
                    if len(body) > DOWNLOAD_MAX:
                        # 抛出 调用 ApiError（413, 文本 'This file is too large to download her…） 得到的结果，让上层按错误路径处理。
                        raise ApiError(413, "This file is too large to download here. Use Show in folder instead.")
                # 捕获 OSError，在此执行对应的处理策略。
                except OSError:
                    # 抛出 调用 ApiError（404, 文本 'This file could not be found or read.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(404, "This file could not be found or read.") from None
                # Never serve model-written HTML/SVG as our page's origin, even when opened outside the UI.
                # self.reply：执行回复，传入 200, body, 文本 'application/octet-stream', 按字段组织的字典。
                self.reply(200, body, "application/octet-stream", {
                    "Content-Disposition": "attachment; filename=download; filename*=UTF-8''"
                                           + urllib.parse.quote(path.name, safe=""),
                    "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'",
                })
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'changes'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "changes":
            # 更新 c，采用 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            c = hub.controller(parts[2])
            # sha：sha；此处设为 调用 re.compile（文本 '[0-9a-f]{7,64}'） 得到的结果。
            sha = re.compile(r"[0-9a-f]{7,64}")
            # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 name：当前名称。
            for name in ("commit", "to"):
                # 分支条件：从 query 读取键 name，缺失时得到 None 且 检查整个文本是否符合规则：sha（query[name]） 不成立。
                if query.get(name) and not sha.fullmatch(query[name]):
                    # 抛出 调用 ApiError（400, 文本 'That is not a checkpoint.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(400, "That is not a checkpoint.")
            # self.json：执行JSON，传入 调用 c.changes（从 query 读取键 文本 'commit'，缺失时得到 None, 从 query 读取键…） 得…。
            self.json(c.changes(query.get("commit"), query.get("to")))
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'rewind-preview'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "rewind-preview":
            # 更新 c，采用 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            c = hub.controller(parts[2])
            # preview：预览；此处设为 调用 c.rewind_preview（转换成整数（从 query 读取键 'n'，缺失时用 -1）） 得到的结果。
            preview = c.rewind_preview(int(query.get("n", -1)))
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # hub.workbench.idle_folder：执行空闲folder，传入 构造路径对象（从 c.agent.cfg 读取键 'workdir'，缺失时得到 None 或 c.cwd）。
                hub.workbench.idle_folder(Path(c.agent.cfg.get("workdir") or c.cwd))
            # 捕获 (ControlError, workbench.WorkbenchError)，在此执行对应的处理策略。
            except (ControlError, workbench.WorkbenchError):
                # 更新 preview，采用 按字段组织的字典。
                preview = {"files": [], "off": "Another conversation is working in this folder. "
                           "Only the conversation will be undone."}
            # self.json：执行JSON，传入 preview。
            self.json(preview)
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'context'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "context":
            # self.json：执行JSON，传入 调用 hub.controller(parts[2]).context 得到的结果。
            self.json(hub.controller(parts[2]).context())
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'export'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "export":
            # 更新 c，采用 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            c = hub.controller(parts[2])
            # md：Markdown；此处设为 从 query 读取键 文本 'format'，缺失时得到 None 等于 文本 'md'。
            md = query.get("format") == "md"
            # 更新 body，采用 按 md 选择两个候选值之一。
            body = session.export_markdown(c.dir) if md else export.export_html(c.dir)
            # ext：扩展名；此处设为 按 md 选择两个候选值之一。
            ext = "md" if md else "html"
            # named after the session's title, cleaned of what a file name cannot hold; an ASCII name for old browsers
            # title：界面标题；此处设为 调用 re.sub('[\\s.]+', '-', re.sub('[\\\\/:*?"<>|\\x00-\\x1f]+', '…（文本 '-_'） 得到…。
            title = re.sub(r"[\s.]+", "-", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", session.info(c.dir).get("title")
                                                  or "")).strip("-_")[:80]
            # plain：纯文本；此处设为 移除首尾指定字符：re.sub('[^A-Za-z0-9_-]+', '', title)（文本 '-_'） 或 c.dir.name。
            plain = re.sub(r"[^A-Za-z0-9_-]+", "", title).strip("-_") or c.dir.name
            # wide：wide；此处设为 调用 urllib.parse.quote（按变量插值得到的文本） 得到的结果。
            wide = urllib.parse.quote(f"freehand-{title or c.dir.name}.{ext}", safe="")
            # self.reply：执行回复，传入 200, 把文本编码为字节：body（文本 'utf-8'）, 按 md 选择两个候选值之一, 按字段组织的字典。
            self.reply(200, body.encode("utf-8"), "text/markdown; charset=utf-8" if md else "text/html; charset=utf-8",
                       {"Content-Disposition": f'attachment; filename="freehand-{plain}.{ext}"; '
                                               f"filename*=UTF-8''{wide}",
                        "Content-Security-Policy": "sandbox"})
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'models'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "models":
            # 更新 c，采用 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            c = hub.controller(parts[2])
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 cfg，采用 建立浅副本，保留原容器：c.agent.cfg。
                cfg = c.agent.cfg.copy()
                # self.json：执行JSON，传入 调用 ui.models_reply（cfg） 得到的结果。
                self.json(ui.models_reply(cfg))
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:  # noqa: BLE001  (no key, no network, a service without a model list)
                # code：状态码、代码文本或错误代号；此处设为 调用 connections.discovery_error（exc） 得到的结果。
                # message：消息文本或消息对象；此处设为 调用 connections.discovery_error（exc） 得到的结果。
                code, message = connections.discovery_error(exc)
                # 抛出 调用 ApiError（502, message） 得到的结果，让上层按错误路径处理。
                raise ApiError(502, message, code="discovery_" + code) from None
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表 且 parts 中 3 对应的部分 等于 文本 'events'。
        elif len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "events":
            # raw_after：原始之后；此处设为 从 self.headers 读取键 文本 'Last-Event-ID'，缺失时得到 None 或 从 query 读取键 文本 'after'，缺失时…。
            raw_after = self.headers.get("Last-Event-ID") or query.get("after")
            # after：变更后的状态；此处设为 按 raw_after 且 调用 raw_after.isdigit 得到的结果 选择两个候选值之一。
            after = int(raw_after) if raw_after and raw_after.isdigit() else None
            # self.events：执行事件，传入 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            self.events(hub.controller(parts[2]), after=after)
        else:
            # 抛出 调用 ApiError（404, 文本 'Not found.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(404, "Not found.")

    # events：将会话事件作为持续连接发送，并支持客户端在断线后续接。
    # 参数 c：当前字符或组件。
    # 参数 after：变更后的状态。
    def events(self, c: Controller, after: int | None = None) -> None:
        """Server-sent events: the session's state first, then any missed buffered events (Last-Event-ID), then live."""
        # inbox：inbox；此处设为 调用 queue.Queue 得到的结果。
        inbox: queue.Queue[dict[str, Any]] = queue.Queue()
        # 进入受管理区域：c.lock；退出时由上下文管理器收尾。
        with c.lock:
            # missed：missed；此处设为 按 after 不是同一对象 空值 None 选择两个候选值之一。
            missed = c.replay_after(after) if after is not None else None
            # c.listeners.append：追加到集合，留给后续步骤处理。
            c.listeners.append(inbox.put)
            # hello_seq：hello修订号；此处设为 c.seq。
            hello_seq = c.seq
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.send_response：写入 HTTP 状态码。
            self.send_response(200)
            # self.send_header：写入 HTTP 响应头。
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            # self.send_header：写入 HTTP 响应头。
            self.send_header("Cache-Control", "no-store")
            # self.send_header：写入 HTTP 响应头。
            self.send_header("Connection", "close")
            # self.end_headers：结束 HTTP 响应头，后续开始发送正文。
            self.end_headers()
            # self.close_connection：关闭连接；此处设为 真值 True。
            self.close_connection = True
            # pending：尚待处理的内容；此处设为 包含 2 项的列表。
            pending: list[dict[str, Any]] = [
                {"type": "hello", "state": c.state(), "resumed": missed is not None, "seq": hello_seq},
                *(missed or []),
            ]
            # 循环条件：真值 True；退出由条件变化、break 或返回控制。
            while True:
                # 分支条件：pending。
                if pending:
                    # event：当前事件；此处设为 调用 pending.pop（0） 得到的结果。
                    event: dict[str, Any] | None = pending.pop(0)
                else:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # 更新 event，采用 从 inbox 读取键 ，缺失时得到 None。
                        event = inbox.get(timeout=PING_S)
                    # 捕获 queue.Empty，在此执行对应的处理策略。
                    except queue.Empty:
                        # 更新 event，采用 空值 None。
                        event = None
                # 分支条件：event。
                if event:
                    # eid：eid；此处设为 按 文本 'seq' 属于 event 选择两个候选值之一。
                    eid = f"id: {event['seq']}\n" if "seq" in event else ""
                    # data：本次读写的数据；此处设为 按变量插值得到的文本。
                    data = f"{eid}data: {json.dumps(event, ensure_ascii=False)}\n\n"
                else:
                    # 更新 data，采用 文本 ': ping\n\n'。
                    data = ": ping\n\n"
                # self.wfile.write：把内容写到目标流。
                self.wfile.write(data.encode("utf-8"))
                # self.wfile.flush：把缓冲内容提交到目标。
                self.wfile.flush()
        # 捕获 (BrokenPipeError, ConnectionResetError, OSError)，在此执行对应的处理策略。
        except (BrokenPipeError, ConnectionResetError, OSError):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        finally:
            # 进入受管理区域：c.lock；退出时由上下文管理器收尾。
            with c.lock:
                # 分支条件：inbox.put 属于 c.listeners。
                if inbox.put in c.listeners:
                    # c.listeners.remove：执行移除，传入 inbox.put。
                    c.listeners.remove(inbox.put)

    # do_POST：处理 HTTP POST；先解析与校验请求，再分派会话或工作台操作。
    def do_POST(self) -> None:
        # 更新 self.hub.active，写入 读取当前时间戳：time。
        self.hub.active = time.time()
        # 分支条件：调用 self.allowed 得到的结果 不成立。
        if not self.allowed(changing=True):
            # the body is not read: the connection cannot carry another request, which would start inside it
            # self.close_connection：关闭连接；此处设为 真值 True。
            self.close_connection = True
            # self.json：执行JSON，传入 按字段组织的字典, 403。
            self.json({"error": "This request did not come from Freehand's own page.", "code": "forbidden"}, 403)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.json：执行JSON，传入 调用 self.post（遍历并筛选后生成 p, 调用 self.body 得到的结果） 得到的结果。
            # 推导式变量 p：从 urllib.parse.urlsplit(self.path).path.split('/') 逐项取得；仅在本推导式中使用。
            self.json(self.post([p for p in urllib.parse.urlsplit(self.path).path.split("/") if p], self.body()))
        # 捕获 ApiError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except ApiError as exc:
            # 分支条件：exc.status 属于 包含 2 项的元组。
            if exc.status in (400, 413):              # perhaps refused before the body was read: as above
                # 更新 self.close_connection，采用 真值 True。
                self.close_connection = True
            # self.json：执行JSON，传入 exc.payload, exc.status。
            self.json(exc.payload, exc.status)
        # 捕获 workbench.WorkbenchError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except workbench.WorkbenchError as exc:
            # self.json：执行JSON，传入 按字段组织的字典, exc.status。
            self.json({"error": str(exc), "code": exc.code}, exc.status)
        # 捕获 (ControlError, session.SettingsError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (ControlError, session.SettingsError) as exc:
            # self.json：执行JSON，传入 按字段组织的字典, 409。
            self.json({"error": str(exc), "code": "refused", "detail": getattr(exc, "detail", "")}, 409)
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # self.json：执行JSON，传入 调用 unexpected（exc） 得到的结果, 500。
            self.json(unexpected(exc), 500)

    # post：后置；封装本机 HTTP 服务中的这一处理环节。
    # 参数 parts：拆分后的内容片段。
    # 参数 data：本次读写的数据。
    def post(self, parts: list[str], data: dict[str, Any]) -> dict[str, Any]:
        # hub：管理本机多个会话控制器的对象；此处设为 self.hub。
        hub = self.hub
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "model-icons"]:          # the brand icons of model names, asked for in one batch
            # asked：用户请求；此处设为 按 调用 isinstance（从 data 读取键 'models'，缺失时得到 None… 选择两个候选值之一。
            asked = data.get("models") if isinstance(data.get("models"), list) else []
            # names：名称集合；此处设为 遍历并筛选后生成 str(n)[:200]。
            # 推导式变量 n：从 asked[:1000] 逐项取得；仅在本推导式中使用。
            names = [str(n)[:200] for n in asked[:1000] if n]
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"icons": modelicons.icons_for(names)}
        # 分支条件：计算长度（parts） 等于 3 且 parts 中 :2 对应的部分 等于 包含 2 项的列表。
        if len(parts) == 3 and parts[:2] == ["api", "workbench"]:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 调用 hub.workbench.post（parts 中 2 对应的部分, data） 得到的结果 返回给调用方；本函数到此结束。
                return hub.workbench.post(parts[2], data)
            # 捕获 ValueError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ValueError as exc:
                # 分支条件：调用 isinstance（exc, workbench.WorkbenchError） 得到的结果。
                if isinstance(exc, workbench.WorkbenchError):
                    # 继续向上抛出当前异常，保留原始错误上下文。
                    raise
                # 抛出 调用 workbench.WorkbenchError（转换成文本（exc）） 得到的结果，让上层按错误路径处理。
                raise workbench.WorkbenchError(str(exc)) from None
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "shutdown"]:             # a background server being replaced by a newer build
            # 分支条件：hub.on_shutdown 是同一对象 空值 None。
            if hub.on_shutdown is None:
                # 抛出 调用 ApiError（404, 文本 'Not found.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(404, "Not found.")
            # 分支条件：调用 hub.busy 得到的结果。
            if hub.busy():
                # 抛出 调用 ApiError（409, 文本 'Something is running here.'） 得到的结果，让上层按错误路径处理。
                raise ApiError(409, "Something is running here.")
            # hub.on_shutdown：执行响应关闭服务，传入 。
            hub.on_shutdown()
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "trust"]:
            # session.set_trust：执行设置信任，传入 调用 hub.folder（从 data 读取键 文本 'cwd'，缺失时得到 None） 得到的结果, 转换成真假值（从 da…。
            session.set_trust(hub.folder(data.get("cwd")), bool(data.get("trusted")))
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "sessions"]:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"id": hub.create(hub.location(data), data.get("worktree")).dir.name}
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "projects"]:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"path": hub.list_project(data.get("path"), not data.get("remove"))}
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "settings"]:
            # key：查找键；此处设为 转换成文本（从 data 读取键 文本 'key'，缺失时得到 None）。
            # value：当前待处理的值；此处设为 从 data 读取键 文本 'value'，缺失时得到 None。
            key, value = str(data.get("key")), data.get("value")
            # 分支条件：key 不属于 SETTINGS 或 value 不属于 SETTINGS 中 key 对应的部分 或 （key 属于 ('progress_updates', 'next_question')
            # 且…。
            if (key not in SETTINGS or value not in SETTINGS[key]
                    or (key in ("progress_updates", "next_question")
                        and value is not None and type(value) is not bool)):
                # 抛出 调用 ApiError（400, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, f"{key} cannot be set to that here.")
            # 分支条件：value 是同一对象 空值 None。
            if value is None:
                # kept：保留下来的条目；此处设为 调用 session.read_settings 得到的结果。
                kept = session.read_settings()
                # kept.pop：取出并移除已处理的成员。
                kept.pop(key, None)
                # session.write_settings：执行写入设置，传入 kept。
                session.write_settings(kept)
            else:
                # session.save_setting：执行保存设置项，传入 key, value。
                session.save_setting(key, value)
            # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return hub.settings(hub.location(data))
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "login"]:
            # 分支条件：从 data 读取键 文本 'service'，缺失时得到 None 等于 文本 'chatgpt'。
            if data.get("service") == "chatgpt":
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"signin": hub.sign_in()}
            # 分支条件：从 data 读取键 文本 'service'，缺失时得到 None 等于 文本 'copilot'。
            if data.get("service") == "copilot":
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"signin": hub.sign_in_copilot(data.get("allow_plaintext") is True)}
            # hub.save_key：执行保存键，传入 转换成文本（从 data 读取键 文本 'service'，缺失时得到 None）, 转换成文本（从 data 读取键 'key…。
            hub.save_key(str(data.get("service")), str(data.get("key") or ""),
                         make_default=bool(data.get("default")))
            # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return hub.settings(hub.location(data))
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "provider"]:
            # hub.use_service：执行use服务，传入 转换成文本（从 data 读取键 'service'，缺失时得到 None 或 文本 ''）。
            hub.use_service(str(data.get("service") or ""))
            # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return hub.settings(hub.location(data))
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "logout"]:
            # hub.sign_out：执行signout，传入 转换成文本（从 data 读取键 文本 'service'，缺失时得到 None）。
            hub.sign_out(str(data.get("service")))
            # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return hub.settings(hub.location(data))
        # 分支条件：parts 等于 包含 2 项的列表。
        if parts == ["api", "mcp"]:
            # name：当前名称；此处设为 转换成文本（从 data 读取键 'name'，缺失时得到 None 或 文本 ''）。
            # raw：尚未解析或规范化的原始输入；此处设为 从 session.read_settings() 读取键 文本 'mcp_servers'，缺失时得到 None。
            name, raw = str(data.get("name") or ""), session.read_settings().get("mcp_servers")
            # 更新 raw，采用 按 调用 isinstance（raw, dict） 得到的结果 选择两个候选值之一。
            raw = raw if isinstance(raw, dict) else {}
            # 分支条件：从 data 读取键 文本 'remove'，缺失时得到 None。
            if data.get("remove"):
                # session.save_setting：执行保存设置项，传入 文本 'mcp_servers', 遍历并筛选后生成 v。
                # 推导式变量 k：从 raw.items() 逐项取得；仅在本推导式中使用。
                # 推导式变量 v：从 raw.items() 逐项取得；仅在本推导式中使用。
                session.save_setting("mcp_servers", {k: v for k, v in raw.items() if k != name})
                # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
                return hub.settings(hub.location(data))
            # 分支条件：检查整个文本是否符合规则：re（文本 '[A-Za-z0-9][A-Za-z0-9_.-]*', name） 不成立。
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
                # 抛出 调用 ApiError（400, 文本 "A server's name is letters, digits, `_…） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, "A server's name is letters, digits, `_`, `.` and `-`.")
            # 分支条件：文本 'command_line' 属于 data 或 文本 'pairs_line' 属于 data。
            if "command_line" in data or "pairs_line" in data:
                # argv：命令行参数列表；此处设为 调用 workbench.parse_mcp（转换成文本（data.get('command_line') 或 ''）, 转换成文本（dat…） 得到的结果。
                # pairs：配对；此处设为 调用 workbench.parse_mcp（转换成文本（data.get('command_line') 或 ''）, 转换成文本（dat…） 得到的结果。
                argv, pairs = workbench.parse_mcp(str(data.get("command_line") or ""),
                                                   str(data.get("pairs_line") or ""))
                # 更新 data，采用 按字段组织的字典。
                data = {**data, "argv": argv, "pairs": pairs}
            # 更新 pairs，采用 遍历并筛选后生成 v。
            # 推导式变量 k：从 (data.get('pairs') or {}).items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 (data.get('pairs') or {}).items() 逐项取得；仅在本推导式中使用。
            pairs = {k: v for k, v in (data.get("pairs") or {}).items() if isinstance(k, str) and isinstance(v, str)}
            # 分支条件：调用 str(data.get('url') or '').startswith（包含 2 项的元组） 得到的结果。
            if str(data.get("url") or "").startswith(("http://", "https://")):
                # spec：协议配置；此处设为 按字段组织的字典。
                spec: dict[str, Any] = {"url": str(data["url"]), **({"headers": pairs} if pairs else {})}
            # 分支条件：调用 isinstance（从 data 读取键 'argv'，缺失时得到 None, list） 得到的结果 且 data 中 文本 'argv' 对应的部分 且 调用 all（遍历并筛选后生成
            # …。
            # 推导式变量 a：从 data['argv'] 逐项取得；仅在本推导式中使用。
            elif isinstance(data.get("argv"), list) and data["argv"] and all(isinstance(a, str) for a in data["argv"]):
                # 更新 spec，采用 按字段组织的字典。
                spec = {"command": data["argv"][0], "args": data["argv"][1:], **({"env": pairs} if pairs else {})}
            else:
                # 抛出 调用 ApiError（400, 文本 'Give the command that starts the serve…） 得到的结果，让上层按错误路径处理。
                raise ApiError(400, "Give the command that starts the server, or its http(s) address.")
            # session.save_setting：执行保存设置项，传入 文本 'mcp_servers', 按字段组织的字典。
            session.save_setting("mcp_servers", {**raw, name: spec})
            # 将 调用 hub.settings（调用 hub.location（data） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return hub.settings(hub.location(data))
        # 分支条件：计算长度（parts） 等于 4 且 parts 中 :2 对应的部分 等于 包含 2 项的列表。
        if len(parts) == 4 and parts[:2] == ["api", "sessions"]:
            # c：当前字符或组件；此处设为 调用 hub.controller（parts 中 2 对应的部分） 得到的结果。
            # action：操作；此处设为 parts 中 3 对应的部分。
            c, action = hub.controller(parts[2]), parts[3]
            # 分支条件：action 等于 文本 'file-action'。
            if action == "file-action":
                # path：文件或资源路径；此处设为 调用 linked_file（c, 从 data 读取键 文本 'path'，缺失时用 文本 ''） 得到的结果。
                path = linked_file(c, data.get("path", ""))
                # 更新 action，采用 转换成文本（从 data 读取键 文本 'action'，缺失时用 文本 ''）。
                action = str(data.get("action", ""))
                # url：目标 URL；此处设为 按 action 等于 'browser' 且 path.suffix.lower() 属于… 选择两个候选值之一。
                url = hub.html_previews.url(path) if action == "browser" and path.suffix.lower() in HTML_FILES else ""
                # linked_file_action：执行链接文件操作，传入 path, action。
                linked_file_action(path, action, browser_url=url, editor=str(data.get("editor", "code")))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"ok": True}
            # 分支条件：action 等于 文本 'message'。
            if action == "message":
                # images：随消息携带的图片；此处设为 空列表。
                images = []
                # 遍历 从 data 读取键 'images'，缺失时得到 None 或 空列表 中 :IMAGES_MAX 对应的部分；逐项处理以保留条目之间的对应关系。
                # 循环变量 img：img。
                for img in (data.get("images") or [])[:IMAGES_MAX]:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # 更新 raw，采用 调用 base64.b64decode（转换成文本（img.get('data') 或 ''）） 得到的结果。
                        raw = base64.b64decode(str(img.get("data") or ""), validate=True)
                    # 捕获 (binascii.Error, ValueError, AttributeError)，在此执行对应的处理策略。
                    except (binascii.Error, ValueError, AttributeError):
                        # 抛出 调用 ApiError（400, 文本 'An image could not be read.'） 得到的结果，让上层按错误路径处理。
                        raise ApiError(400, "An image could not be read.") from None
                    # 分支条件：计算长度（raw） 大于 IMAGE_MAX。
                    if len(raw) > IMAGE_MAX:
                        # 抛出 调用 ApiError（413, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                        raise ApiError(413, f"{img.get('name') or 'An image'} is larger than 4 MB.")
                    # images.append：追加到集合，留给后续步骤处理。
                    images.append((str(img.get("name") or "image"), raw))
                # 更新 images：images += hub.pictures(c, data.get('pictures'))；在原有值上应用本次变化。
                images += hub.pictures(c, data.get("pictures"))       # kept with the session: sent once more
                # mode：当前处理模式；此处设为 从 data 读取键 文本 'mode'，缺失时用 文本 'steer'。
                mode = data.get("mode", "steer")
                # 分支条件：mode 不属于 包含 2 项的元组。
                if mode not in ("steer", "queue"):
                    # 抛出 调用 ApiError（400, 文本 'Message mode must be steer or queue.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(400, "Message mode must be steer or queue.")
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"result": c.send(hub.expand(c, str(data.get("text") or "")),
                                         images[:IMAGES_MAX], mode=mode)}
            # 分支条件：action 等于 文本 'shell'。
            if action == "shell":
                # 将 调用 c.shell（转换成文本（data.get('command') 或 ''）） 得到的结果 返回给调用方；本函数到此结束。
                return c.shell(str(data.get("command") or ""), share=data.get("share") is not False)
            # 分支条件：action 等于 文本 'revert-files'。
            if action == "revert-files":
                # paths：待处理路径集合；此处设为 从 data 读取键 文本 'paths'，缺失时得到 None。
                paths = data.get("paths")
                # 分支条件：调用 isinstance（paths, list） 得到的结果 且 paths 且 调用 all（(isinstance(p, str) for p in paths)） 得到的结果
                # 不成立。
                # 推导式变量 p：从 paths 逐项取得；仅在本推导式中使用。
                if not (isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths)):
                    # 抛出 调用 ApiError（400, 文本 'Choose the files to put back.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(400, "Choose the files to put back.")
                # 将 调用 c.revert_files（paths） 得到的结果 返回给调用方；本函数到此结束。
                return c.revert_files(paths)
            # 分支条件：action 等于 文本 'put-back'。
            if action == "put-back":
                # hub.workbench.idle_folder：执行空闲folder，传入 构造路径对象（从 c.agent.cfg 读取键 'workdir'，缺失时得到 None 或 c.cwd）。
                hub.workbench.idle_folder(Path(c.agent.cfg.get("workdir") or c.cwd))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {**c.put_back(), "state": c.state()}
            # 分支条件：action 等于 文本 'undo'。
            if action == "undo":
                # hub.workbench.idle_folder：执行空闲folder，传入 构造路径对象（从 c.agent.cfg 读取键 'workdir'，缺失时得到 None 或 c.cwd）。
                hub.workbench.idle_folder(Path(c.agent.cfg.get("workdir") or c.cwd))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {**c.undo(), "state": c.state()}
            # 分支条件：action 等于 文本 'rewind'。
            if action == "rewind":
                # c.idle：执行空闲，传入 。
                c.idle()
                # 分支条件：从 data 读取键 文本 'what'，缺失时得到 None 属于 包含 2 项的元组。
                if data.get("what") in ("code", "both"):
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # hub.workbench.idle_folder：执行空闲folder，传入 构造路径对象（从 c.agent.cfg 读取键 'workdir'，缺失时得到 None 或
                        # c.cwd）。
                        hub.workbench.idle_folder(Path(c.agent.cfg.get("workdir") or c.cwd))
                    # 捕获 (ControlError, workbench.WorkbenchError)，在此执行对应的处理策略。
                    except (ControlError, workbench.WorkbenchError):
                        # 抛出 调用 ApiError（409, 文本 'Another conversation is working in thi…） 得到的结果，让上层按错误路径处理。
                        raise ApiError(409, "Another conversation is working in this folder. "
                                       "Uncheck ‘Revert file changes’ to undo the conversation only, "
                                       "or stop that conversation first.", code="folder_busy") from None
                # n：数量或长度；此处设为 转换成整数（从 data 读取键 文本 'n'，缺失时用 -1）。
                n = int(data.get("n", -1))
                # 更新 asked，采用 遍历并筛选后生成 e。
                # 推导式变量 e：从 history(c.dir) 逐项取得；仅在本推导式中使用。
                asked = [e for e in history(c.dir) if e["type"] == "user" and e.get("n") == n]
                # done：是否完成或已完成对象；此处设为 调用 c.rewind（n, 转换成文本（从 data 读取键 'what'，缺失时得到 None）） 得到的结果。
                done = c.rewind(n, str(data.get("what")), force=data.get("force") is True)
                # the message's images, for the input (or to send again): they stay in the session's folder
                # pictures：图片；此处设为 按 asked 且 done 中 'conversation' 对应的部分 选择两个候选值之一。
                pictures = asked[0].get("pictures", []) if asked and done["conversation"] else []
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {**done, "pictures": pictures, "state": c.state(), "history": history(c.dir)}
            # 分支条件：action 等于 文本 'flag'。
            if action == "flag":
                # 更新 name，采用 转换成文本（从 data 读取键 文本 'name'，缺失时得到 None）。
                name = str(data.get("name"))
                # 分支条件：name 不属于 包含 2 项的元组。
                if name not in ("pinned", "archived"):
                    # 抛出 调用 ApiError（400, 文本 'A session is pinned or archived.'） 得到的结果，让上层按错误路径处理。
                    raise ApiError(400, "A session is pinned or archived.")
                # hub.flag：执行flag，传入 parts 中 2 对应的部分, name, 转换成真假值（从 data 读取键 文本 'on'，缺失时得到 None）。
                hub.flag(parts[2], name, bool(data.get("on")))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"state": c.state()}
            # 分支条件：action 等于 文本 'branch'。
            if action == "branch":
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"id": c.branch(int(data.get("n", -1))).name}
            # 分支条件：action 等于 文本 'delete'。
            if action == "delete":
                # hub.remove：执行移除，传入 parts 中 2 对应的部分。
                hub.remove(parts[2])
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"ok": True}
            # 分支条件：action 等于 文本 'interrupt'。
            if action == "interrupt":
                # c.interrupt：执行interrupt，传入 。
                c.interrupt()
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"ok": True}
            # 分支条件：action 等于 文本 'unqueue'。
            if action == "unqueue":
                # c.unqueue：执行unqueue，传入 转换成文本（从 data 读取键 'text'，缺失时得到 None 或 文本 ''）。
                c.unqueue(str(data.get("text") or ""), queue_id=str(data.get("queue_id") or ""))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"state": c.state()}
            # 分支条件：action 等于 文本 'suggestion'。
            if action == "suggestion":
                # 将 调用 c.suggest（转换成文本（data.get('turn') 或 ''）） 得到的结果 返回给调用方；本函数到此结束。
                return c.suggest(str(data.get("turn") or ""), cancel=data.get("cancel") is True)
            # 分支条件：action 等于 文本 'config'。
            if action == "config":
                # c.configure：执行configure，传入 转换成文本（从 data 读取键 文本 'key'，缺失时得到 None）, 从 data 读取键 文本 'value'，缺失时…。
                c.configure(str(data.get("key")), data.get("value"))
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"state": c.state()}
            # 分支条件：action 等于 文本 'title'。
            if action == "title":
                # session.set_title：执行设置标题，传入 c.dir, 拼接片段：' '（按分隔符拆分文本：str(data.get('title') or '')） 中 :200 对应…。
                session.set_title(c.dir, " ".join(str(data.get("title") or "").split())[:200])
                # c.emit：执行发送事件，传入 按字段组织的字典。
                c.emit({"type": "title", "title": c.state().get("title") or ""})   # the other tabs
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"state": c.state()}
        # 抛出 调用 ApiError（404, 文本 'Not found.'） 得到的结果，让上层按错误路径处理。
        raise ApiError(404, "Not found.")


# make_server：创建会话 Hub 与 HTTP 服务实例，绑定本机界面的请求处理器。
# 参数 cwd：命令执行的工作目录。
# 参数 port：监听或连接端口。
def make_server(cwd: Path, port: int = 0) -> tuple[ThreadingHTTPServer, Hub]:
    # hub：管理本机多个会话控制器的对象；此处设为 调用 Hub（cwd） 得到的结果。
    hub = Hub(cwd)
    # handler：处理器；此处设为 调用 type（文本 'FreehandHandler', 包含 1 项的元组） 得到的结果。
    handler = type("FreehandHandler", (Handler,), {"hub": hub})
    # httpd：本机 HTTP 服务实例；此处设为 调用 ThreadingHTTPServer（包含 2 项的元组, handler） 得到的结果。
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    # 更新 httpd.daemon_threads，写入 真值 True。
    httpd.daemon_threads = True
    # close：关闭；此处设为 httpd.server_close。
    close = httpd.server_close

    # close_workbench：关闭工作台；封装本机 HTTP 服务中的这一处理环节。
    def close_workbench() -> None:
        # 遍历 构造列表（调用 hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 controller：controller。
        for controller in list(hub.controllers.values()):
            # 更新 controller.closed，写入 真值 True。
            controller.closed = True
            # controller.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
            controller.suggestions.cancel()
        # hub.workbench.close：关闭资源，释放连接或文件句柄。
        hub.workbench.close()
        # hub.html_previews.close：关闭资源，释放连接或文件句柄。
        hub.html_previews.close()
        # close：关闭资源，释放连接或文件句柄。
        close()

    # 更新 httpd.server_close，写入 close_workbench。
    httpd.server_close = close_workbench
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return httpd, hub


# address：地址；封装本机 HTTP 服务中的这一处理环节。
# 参数 httpd：本机 HTTP 服务实例。
# 参数 hub：管理本机多个会话控制器的对象。
def address(httpd: ThreadingHTTPServer, hub: Hub) -> str:
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"http://127.0.0.1:{httpd.server_address[1]}/?token={hub.token}"
