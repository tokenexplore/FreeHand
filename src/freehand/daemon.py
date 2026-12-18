# 中文导读｜桌面后台服务：让桌面壳找到已启动的本地网页服务，必要时启动新实例。
# 主流程：读取服务状态文件 → 用本地请求探活 → 比较构建标识 → 复用或启动后台服务。
# 设计原因：进程状态文件可能过期，必须通过探活确认；后台服务生命周期与单个窗口分离，关闭窗口不会等同于取消任务。
"""The browser interface's server kept running in the background, for the desktop app.

Quitting the app (or closing its window) leaves the server, and every turn running in it, going; opening the app
again finds the server through ~/.freehand/web.json and shows the same page. The server ends by itself once nothing
has run in it and no page has been open for IDLE_S. A server of an older build is replaced when it is idle, and
kept (and used) while it is working, so an update never cuts a running turn.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import hashlib
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from freehand.runtime import auth, pylaunch

# a server with nothing running and no page open this long ends (FREEHAND_WEB_IDLE_S: for tests)
# IDLE_S：空闲s常量，集中定义以保持各处使用一致；此处设为 转换成浮点数（从 os.environ 读取键 'FREEHAND_WEB_IDLE_S'，缺失时得到 No…）。
IDLE_S = float(os.environ.get("FREEHAND_WEB_IDLE_S") or 600)
# START_TIMEOUT_S：开始超时s常量，集中定义以保持各处使用一致；此处设为 45.0。
START_TIMEOUT_S = 45.0


# state_path：状态路径；封装桌面后台服务中的这一处理环节。
def state_path() -> Path:
    # 将 由 auth.home() / 'web.json' 计算得到的值 返回给调用方；本函数到此结束。
    return auth.home() / "web.json"


# build_id：构建id；封装桌面后台服务中的这一处理环节。
def build_id() -> str:
    """What this installation's code is: changes with any file of the package, unlike the version number."""
    # 分支条件：从 os.environ 读取键 文本 'FREEHAND_WEB_BUILD'，缺失时得到 None。
    if os.environ.get("FREEHAND_WEB_BUILD"):          # for tests: two builds without two installations
        # 将 os.environ 中 文本 'FREEHAND_WEB_BUILD' 对应的部分 返回给调用方；本函数到此结束。
        return os.environ["FREEHAND_WEB_BUILD"]
    # root：根目录或入口节点；此处设为 Path(__file__).resolve().parent。
    root = Path(__file__).resolve().parent
    # h：会话根目录或当前句柄；此处设为 计算内容指纹，用于比较内容是否变化：hashlib。
    h = hashlib.sha256()
    # 分支条件：调用 getattr（sys, 文本 'frozen'） 得到的结果。
    if getattr(sys, "frozen", False):
        # 进入受管理区域：调用 open（sys.executable, 文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 binary：二进制。
        with open(sys.executable, "rb") as binary:
            # 遍历 调用 iter（延后调用的匿名函数, b''） 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 block：当前内容块。
            for block in iter(lambda: binary.read(1_000_000), b""):
                # h.update：合并新字段或新成员。
                h.update(block)
    # 遍历 排序后生成新列表（调用 root.rglob（文本 '*'） 得到的结果）；逐项处理以保留条目之间的对应关系。
    # 循环变量 p：当前路径或处理对象。
    for p in sorted(root.rglob("*")):
        # 分支条件：检查是否为普通文件：p 且 文本 '__pycache__' 不属于 p.parts 且 p.suffix 不属于 包含 1 项的元组。
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc",):
            # h.update：合并新字段或新成员。
            h.update(str(p.relative_to(root)).encode())
            # h.update：合并新字段或新成员。
            h.update(p.read_bytes())
    # 将 把摘要转为可保存的十六进制文本：h 中 :16 对应的部分 返回给调用方；本函数到此结束。
    return h.hexdigest()[:16]


# read_state：读取状态；封装桌面后台服务中的这一处理环节。
def read_state() -> dict[str, Any] | None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # state：当前状态；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：state_path()）。
        state = json.loads(state_path().read_text(encoding="utf-8"))
        # 将 按 调用 isinstance（state, dict） 得到的结果 且 从 state 读… 选择两个候选值之一 返回给调用方；本函数到此结束。
        return state if isinstance(state, dict) and state.get("url") and state.get("token") else None
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None


# _call：调用；封装桌面后台服务中的这一处理环节。
# 参数 state：当前状态。
# 参数 path：文件或资源路径。
# 参数 body：请求、响应或文档正文。
# 参数 timeout：允许等待的最长时间。
def _call(state: dict[str, Any], path: str, body: dict[str, Any] | None = None, timeout: float = 3.0) -> Any:
    # base：基准路径或基准状态；此处设为 按分隔符拆分文本：state['url']（文本 '/?', 1） 中 0 对应的部分。
    base = state["url"].split("/?", 1)[0]
    # req：当前请求；此处设为 调用 urllib.request.Request（由 base + path 计算得到的值） 得到的结果。
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST",
                                 headers={"Authorization": f"Bearer {state['token']}", "Content-Type": "application/json"})
    # 进入受管理区域：调用 urllib.request.urlopen（req） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 resp：服务端响应对象。
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        # 将 解析 JSON 文本：json（调用 resp.read 得到的结果 或 b'{}'） 返回给调用方；本函数到此结束。
        return json.loads(resp.read() or b"{}")


# ping：探活；封装桌面后台服务中的这一处理环节。
# 参数 state：当前状态。
def ping(state: dict[str, Any]) -> dict[str, Any] | None:
    """The running server's answer (its build, whether it works), or None when nothing answers there."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 _call（state, 文本 '/api/ping'） 得到的结果 返回给调用方；本函数到此结束。
        return _call(state, "/api/ping")
    # 捕获 (OSError, ValueError, urllib.error.URLError, http.client.HTTP…，在此执行对应的处理策略。
    except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None


# ensure：确保；封装桌面后台服务中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def ensure(cwd: Path) -> dict[str, Any]:
    """The address of a background server of this build, started when there is none. {"url", "version", "reused",
    "stale"}: stale when an older build is kept because something is running in it."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import __version__
    # build：构建；此处设为 调用 build_id 得到的结果。
    build = build_id()
    # state：当前状态；此处设为 调用 read_state 得到的结果。
    state = read_state()
    # answer：回答；此处设为 按 state 选择两个候选值之一。
    answer = ping(state) if state else None
    # 分支条件：answer 不是同一对象 空值 None。
    if answer is not None:
        # 分支条件：从 answer 读取键 文本 'build'，缺失时得到 None 等于 build。
        if answer.get("build") == build:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"url": state["url"], "version": __version__, "reused": True, "stale": False}
        # 分支条件：从 answer 读取键 文本 'busy'，缺失时得到 None。
        if answer.get("busy"):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"url": state["url"], "version": answer.get("version"), "reused": True, "stale": True}
        # Older servers can exit before the shutdown response finishes arriving.
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:                                              # idle and out of date: replaced
            # _call：执行调用，传入 state, 文本 '/api/shutdown', 空字典。
            _call(state, "/api/shutdown", {})
        # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except urllib.error.HTTPError as exc:
            # 分支条件：exc.code 不等于 409。
            if exc.code != 409:
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # A task started after the ping: keep tracking this server rather than starting a second one.
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"url": state["url"], "version": answer.get("version"), "reused": True, "stale": True}
        # 捕获 (OSError, ValueError, urllib.error.URLError, http.client.HTTP…，在此执行对应的处理策略。
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # end：结束位置；此处设为 由 time.time() + 10 计算得到的值。
        end = time.time() + 10
        # 循环条件：读取当前时间戳：time 小于 end 且 调用 ping（state） 得到的结果 不是同一对象 空值 None；退出由条件变化、break 或返回控制。
        while time.time() < end and ping(state) is not None:
            # time.sleep：等待指定时间，避免立即重试造成忙循环。
            time.sleep(0.1)
    # auth.home().mkdir：创建所需目录。
    auth.home().mkdir(parents=True, exist_ok=True, mode=0o700)
    # log_path：日志路径；此处设为 由 auth.home() / 'web.log' 计算得到的值。
    log_path = auth.home() / "web.log"
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：检查路径是否存在：log_path 且 log_path.stat().st_size 大于 5000000。
        if log_path.exists() and log_path.stat().st_size > 5_000_000:
            # os.replace：执行替换，传入 log_path, 由 auth.home() / 'web.log.1' 计算得到的值。
            os.replace(log_path, auth.home() / "web.log.1")
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # log_fd：日志fd；此处设为 调用 os.open（log_path, 由 os.O_WRONLY | os.O_CREAT | os.O_APP…） 得到的结果。
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    # 进入受管理区域：调用 os.fdopen（log_fd, 文本 'ab'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 log：日志。
    with os.fdopen(log_fd, "ab") as log:
        # command：要执行的命令；此处设为 按 调用 getattr（sys, 文本 'frozen'） 得到的结果 选择两个候选值之一。
        command = ([sys.executable, "web", "--daemon"] if getattr(sys, "frozen", False)
                   else pylaunch.module_command("freehand", "web", "--daemon"))
        # subprocess.Popen：执行Popen，传入 command。
        subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL, env=pylaunch.child_env(),
                         stdout=log, stderr=log, start_new_session=True)   # its own session: it outlives the app
    # 更新 end，采用 由 time.time() + START_TIMEOUT_S 计算得到的值。
    end = time.time() + START_TIMEOUT_S
    # 循环条件：读取当前时间戳：time 小于 end；退出由条件变化、break 或返回控制。
    while time.time() < end:
        # 更新 state，采用 调用 read_state 得到的结果。
        state = read_state()
        # 分支条件：state 且 从 state 读取键 'build'，缺失时得到 None 等于 build 且 调用 ping（state） 得到的结果 不是同一对象 空值 None。
        if state and state.get("build") == build and ping(state) is not None:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"url": state["url"], "version": __version__, "reused": False, "stale": False}
        # time.sleep：等待指定时间，避免立即重试造成忙循环。
        time.sleep(0.1)
    # detail：详细信息；此处设为 文本 ''。
    detail = ""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # tail：保留的尾部；此处设为 调用 log_path.read_text(encoding='utf-8', errors='replace').strip(… 得到的结果 中 -5:…。
        tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
        # 分支条件：tail。
        if tail:
            # 更新 detail，采用 由 ': ' + ' | '.join(tail) 计算得到的值。
            detail = ": " + " | ".join(tail)
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # 抛出 调用 RuntimeError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
    raise RuntimeError(f"the background server did not start; see {log_path}{detail}")


# serve：提供服务；封装桌面后台服务中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def serve(cwd: Path) -> int:
    """Run as the background server: say where in web.json (readable by this account only), end when idle."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import __version__, server
    # httpd：本机 HTTP 服务实例；此处设为 调用 server.make_server（cwd, 0） 得到的结果。
    # hub：管理本机多个会话控制器的对象；此处设为 调用 server.make_server（cwd, 0） 得到的结果。
    httpd, hub = server.make_server(cwd, 0)
    # build：构建；此处设为 调用 build_id 得到的结果。
    build = build_id()
    # 更新 hub.build，写入 build。
    hub.build = build
    # state：当前状态；此处设为 按字段组织的字典。
    state = {"url": server.address(httpd, hub), "token": hub.token, "pid": os.getpid(), "build": build,
             "version": __version__, "started": time.time()}
    # path：文件或资源路径；此处设为 调用 state_path 得到的结果。
    path = state_path()
    # path.parent.mkdir：创建所需目录。
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # tmp：临时；此处设为 调用 path.with_name（按变量插值得到的文本） 得到的结果。
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    # fd：文件描述符；此处设为 调用 os.open（tmp, 由 os.O_WRONLY | os.O_CREAT | os.O_TRUNC 计算…） 得到的结果。
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    # 进入受管理区域：调用 os.fdopen（fd, 文本 'w'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        # f.write：把内容写到目标流。
        f.write(json.dumps(state))
        # f.flush：把缓冲内容提交到目标。
        f.flush()
        # os.fsync：执行fsync，传入 调用 f.fileno 得到的结果。
        os.fsync(f.fileno())
    # os.replace：执行替换，传入 tmp, path。
    os.replace(tmp, path)
    # os.chmod：执行chmod，传入 path, 384。
    os.chmod(path, 0o600)

    # watch：监视器；封装桌面后台服务中的这一处理环节。
    def watch() -> None:
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # time.sleep：等待指定时间，避免立即重试造成忙循环。
            time.sleep(min(30.0, IDLE_S / 4))
            # 分支条件：调用 hub.idle_for 得到的结果 不小于 IDLE_S。
            if hub.idle_for() >= IDLE_S:
                # httpd.shutdown：执行关闭服务，传入 。
                httpd.shutdown()
                # 将 空值 返回给调用方；本函数到此结束。
                return
    # threading.Thread(target=watch, name='freehand-idle', daemon=T…：执行Thread(target=watch, name='freehand-idle',
    # daemon=T…，传入 。
    threading.Thread(target=watch, name="freehand-idle", daemon=True).start()
    # 更新 hub.on_shutdown，写入 延后调用的匿名函数。
    hub.on_shutdown = lambda: threading.Thread(target=httpd.shutdown, daemon=True).start()
    import signal
    # signal.signal：执行信号，传入 signal.SIGTERM, 延后调用的匿名函数。
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=httpd.shutdown, daemon=True).start())
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # httpd.serve_forever：执行提供服务forever，传入 。
        httpd.serve_forever()
    finally:
        # 遍历 构造列表（调用 hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 c：当前字符或组件。
        for c in list(hub.controllers.values()):         # stop what is running so every transcript is left closed
            # c.interrupt：执行interrupt，传入 。
            c.interrupt()
        # 遍历 构造列表（调用 hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        for c in list(hub.controllers.values()):
            # 分支条件：c.worker。
            if c.worker:
                # c.worker.join：等待工作线程或进程结束。
                c.worker.join(15)
        # httpd.server_close：执行服务端关闭，传入 。
        httpd.server_close()
        # current：当前有效对象；此处设为 调用 read_state 得到的结果。
        current = read_state()
        # 分支条件：current 且 从 current 读取键 'pid'，缺失时得到 None 等于 调用 os.getpid 得到的结果。
        if current and current.get("pid") == os.getpid():
            # path.unlink：移除指定文件。
            path.unlink(missing_ok=True)
    # 将 0 返回给调用方；本函数到此结束。
    return 0
