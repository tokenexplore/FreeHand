# 中文导读｜服务额度查询：通过服务方支持的途径读取剩余配额，供界面显示。
# 主流程：寻找可用辅助程序 → 发出受限状态查询 → 归一化额度窗口 → 缓存并显示结果。
# 设计原因：额度查询与 Agent 的 token 计数不同；本地累计消耗不能直接推算服务端套餐的剩余额度。
"""How much of a plan is left, for the services that can say.

One reader per service, keyed by the row ID of `Hub.credentials()`; a reader returns the same shape whatever is behind
it, so the page draws every service the same way and a new one is added here only:

    {"state": "ok", "plan": "plus", "source": "Codex CLI",
     "windows": [{"id": "primary", "minutes": 300, "used_percent": 4.0, "resets_at": 1796487151}]}

or a state that says why there is nothing: "missing" (the program that knows is not installed), "signed_out" or
"error", each with a `detail` the page can show. Nothing is estimated: a service without a reader has no row.

ChatGPT: the sign-in's own token cannot read the plan's limits (api.openai.com reports none, checked 2026-12-05), but
the Codex CLI can, through its app server (`account/rateLimits/read`). So that is asked, when it is installed and
signed in; its numbers are those of the account Codex is signed in to.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from freehand import __version__
from freehand.runtime import auth

# CODEX_TIMEOUT_S：codex超时s常量，集中定义以保持各处使用一致；此处设为 15。
CODEX_TIMEOUT_S = 15
# INSTALL_TIMEOUT_S：install超时s常量，集中定义以保持各处使用一致；此处设为 300。
INSTALL_TIMEOUT_S = 300
# CACHE_S：缓存s常量，集中定义以保持各处使用一致；此处设为 60。
CACHE_S = 60                    # the page may be opened often; the service is asked at most this often
# CODEX_INSTALL：codexinstall常量，集中定义以保持各处使用一致；此处设为 文本 'npm install -g @openai/codex'。
CODEX_INSTALL = "npm install -g @openai/codex"
# CODEX_LOGIN：codex登录常量，集中定义以保持各处使用一致；此处设为 文本 'codex login'。
CODEX_LOGIN = "codex login"

# _cache：缓存条目或缓存设置；此处设为 空字典。
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
# _lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
_lock = threading.Lock()


# find_codex：查找codex；封装服务额度查询中的这一处理环节。
def find_codex() -> str | None:
    """The Codex CLI: on PATH, or where npm puts global programs, which a server started from the desktop (with the
    short PATH of a graphical session) would not find by PATH alone."""
    # found：查询或匹配结果；此处设为 调用 shutil.which（文本 'codex'） 得到的结果。
    found = shutil.which("codex")
    # 分支条件：found。
    if found:
        # 将 found 返回给调用方；本函数到此结束。
        return found
    # places：部署参数；此处设为 包含 3 项的列表。
    places = [Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    # node：node；此处设为 调用 shutil.which（文本 'node'） 得到的结果。
    node = shutil.which("node")
    # 分支条件：node。
    if node:
        # places.insert：执行插入，传入 0, Path(os.path.realpath(node)).parent。
        places.insert(0, Path(os.path.realpath(node)).parent)
    # 遍历 places；逐项处理以保留条目之间的对应关系。
    # 循环变量 place：位置。
    for place in places:
        # 分支条件：调用 os.access（由 place / 'codex' 计算得到的值, os.X_OK） 得到的结果。
        if os.access(place / "codex", os.X_OK):
            # 将 转换成文本（由 place / 'codex' 计算得到的值） 返回给调用方；本函数到此结束。
            return str(place / "codex")
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# find_npm：查找npm；封装服务额度查询中的这一处理环节。
def find_npm() -> str | None:
    # found：查询或匹配结果；此处设为 调用 shutil.which（文本 'npm'） 得到的结果。
    found = shutil.which("npm")
    # 分支条件：found。
    if found:
        # 将 found 返回给调用方；本函数到此结束。
        return found
    # node：node；此处设为 调用 shutil.which（文本 'node'） 得到的结果。
    node = shutil.which("node")
    # beside：beside；此处设为 按 node 选择两个候选值之一。
    beside = Path(os.path.realpath(node)).parent / "npm" if node else None
    # 将 按 beside 且 调用 os.access（beside, os.X_OK） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return str(beside) if beside and os.access(beside, os.X_OK) else None


# install_codex：installcodex；封装服务额度查询中的这一处理环节。
def install_codex() -> dict[str, Any]:
    """Install the Codex CLI with npm, as the person asked with the page's button. The command is fixed: nothing the
    page sends becomes part of it."""
    # npm：npm；此处设为 调用 find_npm 得到的结果。
    npm = find_npm()
    # 分支条件：npm 不成立。
    if not npm:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"ok": False, "detail": "npm was not found. Install Node.js first, then try again."}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # done：是否完成或已完成对象；此处设为 调用 subprocess.run（包含 2 项的列表） 得到的结果。
        done = subprocess.run([npm, *CODEX_INSTALL.split()[1:]], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=INSTALL_TIMEOUT_S, stdin=subprocess.DEVNULL)
    # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
    except subprocess.TimeoutExpired:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"ok": False, "detail": "The installation did not finish in time."}
    # 捕获 OSError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except OSError as exc:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"ok": False, "detail": str(exc)[:300]}
    # tail：保留的尾部；此处设为 拼接片段：'\n'（(done.stderr or done.stdout or '').strip().spli…） 中 :600 对应的部分。
    tail = "\n".join((done.stderr or done.stdout or "").strip().splitlines()[-6:])[:600]
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"ok": done.returncode == 0 and find_codex() is not None, "detail": tail}


# _rpc：远程调用；封装服务额度查询中的这一处理环节。
# 参数 command：要执行的命令。
# 参数 calls：本次工具调用集合。
# 参数 timeout：允许等待的最长时间。
def _rpc(command: list[str], calls: list[tuple[str, dict[str, Any] | None]], timeout: float) -> list[dict[str, Any]]:
    """Run an app server over standard input and output (a JSON object a line) and return the reply to each call."""
    # proc：正在运行的子进程；此处设为 启动可监控的子进程：subprocess（command）。
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, encoding="utf-8")
    # timer：timer；此处设为 调用 threading.Timer（timeout, proc.kill） 得到的结果。
    timer = threading.Timer(timeout, proc.kill)         # a server that never answers must not hold the request
    # timer.start：启动后台操作。
    timer.start()
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # send：发送；封装服务额度查询中的这一处理环节。
        # 参数 obj：数据对象。
        def send(obj: dict[str, Any]) -> None:
            assert proc.stdin is not None
            # proc.stdin.write：把内容写到目标流。
            proc.stdin.write(json.dumps(obj) + "\n")
            # proc.stdin.flush：把缓冲内容提交到目标。
            proc.stdin.flush()

        # reply：回复；封装服务额度查询中的这一处理环节。
        # 参数 want：want。
        def reply(want: int) -> dict[str, Any]:
            assert proc.stdout is not None
            # 遍历 proc.stdout；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in proc.stdout:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # data：本次读写的数据；此处设为 解析 JSON 文本：json（line）。
                    data = json.loads(line)
                # 捕获 ValueError，在此执行对应的处理策略。
                except ValueError:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：调用 isinstance（data, dict） 得到的结果 且 从 data 读取键 'id'，缺失时得到 None 等于 want。
                if isinstance(data, dict) and data.get("id") == want:
                    # 将 data 返回给调用方；本函数到此结束。
                    return data
            # 抛出 调用 OSError（文本 'the app server closed before it answer…） 得到的结果，让上层按错误路径处理。
            raise OSError("the app server closed before it answered")

        # send：发送协议数据。
        send({"id": 0, "method": "initialize", "params": {"clientInfo": {
            "name": "freehand", "title": "Freehand", "version": __version__}}})
        # reply：执行回复，传入 0。
        reply(0)
        # send：发送协议数据。
        send({"method": "initialized"})
        # out：逐步构建的输出；此处设为 空列表。
        out = []
        # 遍历 同时取得序号和元素（calls, 1）；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 method：方法。
        # 循环变量 params：调用参数。
        for n, (method, params) in enumerate(calls, 1):
            # send：发送协议数据。
            send({"id": n, "method": method, **({"params": params} if params is not None else {})})
            # out.append：追加到集合，留给后续步骤处理。
            out.append(reply(n))
        # 将 out 返回给调用方；本函数到此结束。
        return out
    finally:
        # timer.cancel：发送取消请求，使正在等待的操作尽快停止。
        timer.cancel()
        # proc.kill：终止目标进程。
        proc.kill()
        # proc.wait：等待操作结束或收到信号。
        proc.wait()


# _codex_windows：codexwindows；封装服务额度查询中的这一处理环节。
# 参数 snapshot：快照。
def _codex_windows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    # windows：windows；此处设为 空列表。
    windows = []
    # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    for key in ("primary", "secondary"):
        # w：当前宽度或等待对象；此处设为 从 snapshot 读取键 key，缺失时得到 None。
        w = snapshot.get(key)
        # 分支条件：调用 isinstance（w, dict） 得到的结果 不成立 或 调用 isinstance（w.get('usedPercent'), (int, float)） 得到的结果 不成立。
        if not isinstance(w, dict) or not isinstance(w.get("usedPercent"), (int, float)):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # resets：resets；此处设为 从 w 读取键 文本 'resetsAt'，缺失时得到 None。
        # minutes：minutes；此处设为 从 w 读取键 文本 'windowDurationMins'，缺失时得到 None。
        resets, minutes = w.get("resetsAt"), w.get("windowDurationMins")
        # windows.append：追加到集合，留给后续步骤处理。
        windows.append({"id": key, "used_percent": max(0.0, min(100.0, float(w["usedPercent"]))),
                        "minutes": int(minutes) if isinstance(minutes, (int, float)) and minutes > 0 else None,
                        "resets_at": float(resets) if isinstance(resets, (int, float)) and resets > 0 else None})
    # 将 windows 返回给调用方；本函数到此结束。
    return windows


# chatgpt：chatgpt；封装服务额度查询中的这一处理环节。
def chatgpt() -> dict[str, Any]:
    """The ChatGPT plan's limits as the Codex CLI reports them."""
    # "service" is the name ui.service_text gives a session on this plan: how the page pairs the two
    # base：基准路径或基准状态；此处设为 按字段组织的字典。
    base = {"source": "Codex CLI", "manage": auth.USAGE_URL, "service": "ChatGPT plan"}
    # codex：codex；此处设为 调用 find_codex 得到的结果。
    codex = find_codex()
    # 分支条件：codex 不成立。
    if not codex:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**base, "state": "missing", "install": CODEX_INSTALL, "login": CODEX_LOGIN,
                "can_install": find_npm() is not None}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # account/read first: it refreshes a token that has expired since Codex was last used
        # _：内部辅助操作；此处设为 调用 _rpc（包含 2 项的列表, 包含 2 项的列表） 得到的结果。
        # limits：额度；此处设为 调用 _rpc（包含 2 项的列表, 包含 2 项的列表） 得到的结果。
        _, limits = _rpc([codex, "app-server"], [("account/read", {"refreshToken": True}),
                                                 ("account/rateLimits/read", None)], CODEX_TIMEOUT_S)
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except (OSError, ValueError) as exc:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**base, "state": "error", "detail": str(exc)[:200]}
    # 分支条件：文本 'error' 属于 limits。
    if "error" in limits:
        # message：消息文本或消息对象；此处设为 转换成文本（从 limits['error'] or {} 读取键 'message'，缺失时得到 Non…）。
        message = str((limits["error"] or {}).get("message") or "")
        # signed_out：signedout；此处设为 调用 any（遍历并筛选后生成 word in message.lower()） 得到的结果。
        # 推导式变量 word：从 ('401', 'unauthorized', 'not logged in', 'auth') 逐项取得；仅在本推导式中使用。
        signed_out = any(word in message.lower() for word in ("401", "unauthorized", "not logged in", "auth"))
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**base, "state": "signed_out" if signed_out else "error", "login": CODEX_LOGIN,
                "detail": message.splitlines()[0][:200] if message else ""}
    # result：处理结果；此处设为 从 limits 读取键 文本 'result'，缺失时得到 None 或 空字典。
    result = limits.get("result") or {}
    # snapshot：快照；此处设为 从 result.get('rateLimitsByLimitId') or {} 读取键 文本 'codex'，缺失时得到 None 或 从 resul…。
    snapshot = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits") or {}
    # windows：windows；此处设为 调用 _codex_windows（snapshot） 得到的结果。
    windows = _codex_windows(snapshot)
    # 分支条件：windows 不成立。
    if not windows:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**base, "state": "error", "detail": "Codex returned no limits for this account."}
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {**base, "state": "ok", "plan": str(snapshot.get("planType") or ""), "windows": windows}


# READERS：readers常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
READERS: dict[str, Callable[[], dict[str, Any]]] = {"chatgpt": chatgpt}


# INSTALLERS：installers常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
INSTALLERS: dict[str, Callable[[], dict[str, Any]]] = {"chatgpt": install_codex}


# install：install；封装服务额度查询中的这一处理环节。
# 参数 service：服务。
def install(service: str) -> dict[str, Any]:
    """Install the program that reports *service*'s limits, then forget what was read before it was there."""
    # installer：installer；此处设为 从 INSTALLERS 读取键 service，缺失时得到 None。
    installer = INSTALLERS.get(service)
    # 分支条件：installer 是同一对象 空值 None。
    if installer is None:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"ok": False, "detail": "Nothing to install for this service."}
    # result：处理结果；此处设为 调用 installer 得到的结果。
    result = installer()
    # 进入受管理区域：_lock；退出时由上下文管理器收尾。
    with _lock:
        # _cache.pop：取出并移除已处理的成员。
        _cache.pop(service, None)
    # 将 result 返回给调用方；本函数到此结束。
    return result


# read：读取；封装服务额度查询中的这一处理环节。
# 参数 service：服务。
# 参数 fresh：强制刷新。
def read(service: str, fresh: bool = False) -> dict[str, Any] | None:
    """The limits of one service, or None when nothing can report them. Cached for a minute unless *fresh*."""
    # reader：读取器；此处设为 从 READERS 读取键 service，缺失时得到 None。
    reader = READERS.get(service)
    # 分支条件：reader 是同一对象 空值 None。
    if reader is None:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # now：当前时刻；此处设为 读取当前时间戳：time。
    now = time.time()
    # 进入受管理区域：_lock；退出时由上下文管理器收尾。
    with _lock:
        # hit：命中；此处设为 从 _cache 读取键 service，缺失时得到 None。
        hit = _cache.get(service)
        # 分支条件：hit 且 fresh 不成立 且 由 now - hit[0] 计算得到的值 小于 CACHE_S。
        if hit and not fresh and now - hit[0] < CACHE_S:
            # 将 hit 中 1 对应的部分 返回给调用方；本函数到此结束。
            return hit[1]
    # value：当前待处理的值；此处设为 按字段组织的字典。
    value = {**reader(), "checked": now}
    # 进入受管理区域：_lock；退出时由上下文管理器收尾。
    with _lock:
        # 更新 _cache[service]，写入 包含 2 项的元组。
        _cache[service] = (now, value)
    # 将 value 返回给调用方；本函数到此结束。
    return value
