# 中文导读｜标准库 Copilot 传输：从运行时启动独立的 Copilot 桥进程，交换登录、状态和模型调用消息。
# 主流程：检查桥接环境 → 启动 Bridge → 写入请求 → 读取事件 → 归还结果或传播错误与取消。
# 设计原因：可选 SDK 留在进程外，运行时不必跟随 SDK 升级 Python；结构化边界也方便测试替身。
"""Standard-library transport to the optional, out-of-process official Copilot SDK."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import atexit
import importlib.util
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    from . import auth, pylaunch
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import auth
    import pylaunch

# IDLE_SECONDS：空闲秒常量，集中定义以保持各处使用一致；此处设为 60。
IDLE_SECONDS = 60
# INSTALL：install常量，集中定义以保持各处使用一致；此处设为 文本 'Install Copilot support with Python 3.…。
INSTALL = 'Install Copilot support with Python 3.11+: uv tool install --python 3.12 "freehand-ai[copilot]".'


# CopilotError：自定义异常类型：让调用方识别并单独处理CopilotError这一类失败。
class CopilotError(Exception):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 message：消息文本或消息对象。
    # 参数 status：操作状态。
    def __init__(self, message: str, status: int = 400):
        # super().__init__：执行init，传入 message。
        super().__init__(message)
        # self.status：操作状态；此处设为 status。
        self.status = status


# available：可用；封装标准库 Copilot 传输中的这一处理环节。
def available() -> bool:
    # 将 转换成真假值（从 os.environ 读取键 'FREEHAND_COPILOT_PYTHON'，缺失时得…） 或 （sys.version_info 不小于 (3, 11) 且 impo…
    # 返回给调用方；本函数到此结束。
    return bool(os.environ.get("FREEHAND_COPILOT_PYTHON")) or (
        sys.version_info >= (3, 11) and importlib.util.find_spec("copilot") is not None)


# cached_status：已缓存状态；封装标准库 Copilot 传输中的这一处理环节。
def cached_status() -> dict[str, Any]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：auth.home() / 'copilot-status…）。
        data = json.loads((auth.home() / "copilot-status.json").read_text(encoding="utf-8"))
        # 将 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return data if isinstance(data, dict) else {}
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# remember：记录；封装标准库 Copilot 传输中的这一处理环节。
# 参数 status：操作状态。
def remember(status: dict[str, Any]) -> None:
    # Only display metadata lives here. Credentials remain in the official runtime's credential store.
    # data：本次读写的数据；此处设为 按字段组织的字典。
    data = {"authenticated": bool(status.get("authenticated")), "login": str(status.get("login") or "")}
    # path：文件或资源路径；此处设为 由 auth.home() / 'copilot-status.json' 计算得到的值。
    path = auth.home() / "copilot-status.json"
    # path.parent.mkdir：创建所需目录。
    path.parent.mkdir(parents=True, exist_ok=True)
    # temp：temp；此处设为 调用 path.with_suffix（按变量插值得到的文本） 得到的结果。
    temp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：调用 temp.open（文本 'w'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with temp.open("w", encoding="utf-8") as f:
            # json.dump：执行dump，传入 data, f。
            json.dump(data, f)
        # temp.replace：执行替换，传入 path。
        temp.replace(path)
    finally:
        # temp.unlink：移除指定文件。
        temp.unlink(missing_ok=True)


# storage：存储；封装标准库 Copilot 传输中的这一处理环节。
def storage() -> Any:
    """Where the official runtime keeps a device-code sign-in. Freehand starts it with its system keychain turned
    off, so the sign-in is a file here and the person is asked before one is written."""
    # 将 由 auth.home() / 'copilot-sdk' 计算得到的值 返回给调用方；本函数到此结束。
    return auth.home() / "copilot-sdk"


# storage_notice：存储notice；封装标准库 Copilot 传输中的这一处理环节。
def storage_notice() -> str:
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return ("Freehand runs the official Copilot runtime with its system keychain turned off, so your GitHub sign-in "
            f"is kept in a file under {storage()} instead of the keychain.")


# ready：就绪；封装标准库 Copilot 传输中的这一处理环节。
def ready() -> bool:
    # 将 调用 available 得到的结果 且 （转换成真假值（cached_status().get('authenticated')） 或 调用 any（(os.environ.get(k) …
    # 返回给调用方；本函数到此结束。
    # 推导式变量 k：从 ('COPILOT_GITHUB_TOKEN', 'GH_TOKEN', 'GITHUB_TOKEN') 逐项取得；仅在本推导式中使用。
    return available() and (bool(cached_status().get("authenticated")) or any(
        os.environ.get(k) for k in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")))


# Bridge：集中管理Bridge相关状态与操作。
class Bridge:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self) -> None:
        # self.process：子进程对象；此处设为 空值 None。
        self.process: Any = None
        # self.events：事件；此处设为 调用 queue.Queue 得到的结果。
        self.events: Any = queue.Queue()
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self.identity：身份标识；此处设为 空值 None。
        self.identity: Any = None
        # self.idle：空闲；此处设为 空值 None。
        self.idle: Any = None

    # start：开始；封装标准库 Copilot 传输中的这一处理环节。
    def start(self) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # metadata：元数据；此处设为 读取文件元数据：auth.home() / 'copilot-status.json'。
            metadata = (auth.home() / "copilot-status.json").stat()
            # identity：身份标识；此处设为 包含 2 项的元组。
            identity = (metadata.st_ino, metadata.st_mtime_ns)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 更新 identity，采用 空值 None。
            identity = None
        # 分支条件：self.process 不是同一对象 空值 None。
        if self.process is not None:
            # 分支条件：调用 self.process.poll 得到的结果 是同一对象 空值 None 且 self.identity 等于 identity。
            if self.process.poll() is None and self.identity == identity:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.close：关闭资源，释放连接或文件句柄。
            self.close()
        # self.identity：身份标识；此处设为 identity。
        self.identity = identity
        # 分支条件：调用 available 得到的结果 不成立。
        if not available():
            # 抛出 调用 CopilotError（INSTALL） 得到的结果，让上层按错误路径处理。
            raise CopilotError(INSTALL)
        # env：子进程环境变量；此处设为 构造字典副本或新字典（os.environ）。
        env = dict(os.environ)
        # A Copilot connection must not silently become BYOK or a private HTTP proxy through ambient settings.
        # 遍历 构造列表（env）；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        for key in list(env):
            # 分支条件：调用 key.startswith（文本 'COPILOT_PROVIDER'） 得到的结果 或 key 属于 包含 2 项的元组。
            if key.startswith("COPILOT_PROVIDER") or key in ("GITHUB_COPILOT_API_TOKEN", "COPILOT_API_URL"):
                # env.pop：取出并移除已处理的成员。
                env.pop(key)
        # python：python；此处设为 从 env 读取键 文本 'FREEHAND_COPILOT_PYTHON'，缺失时得到 None 或 sys.executable。
        python = env.get("FREEHAND_COPILOT_PYTHON") or sys.executable
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # proc：正在运行的子进程；此处设为 启动可监控的子进程：subprocess（调用 pylaunch.module_command（文本 'freehand.copilot…）。
            proc = subprocess.Popen(pylaunch.module_command("freehand.copilot_bridge", python=python),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, encoding="utf-8", env={**pylaunch.child_env(env), "PYTHONUNBUFFERED": "1"}, start_new_session=os.name != "nt")
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 抛出 调用 CopilotError（由 'Could not start the Copilot SDK adapter. ' +…） 得到的结果，让上层按错误路径处理。
            raise CopilotError("Could not start the Copilot SDK adapter. " + INSTALL) from None
        # self.process：子进程对象；此处设为 proc。
        self.process = proc
        # atexit.register：执行登记，传入 self.close。
        atexit.register(self.close)
        # events：事件；此处设为 调用 queue.Queue 得到的结果。
        events: Any = queue.Queue()
        # self.events：事件；此处设为 events。
        self.events = events

        # read：读取；封装标准库 Copilot 传输中的这一处理环节。
        def read() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 遍历 proc.stdout；逐项处理以保留条目之间的对应关系。
                # 循环变量 line：当前一行文本。
                for line in proc.stdout:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # message：消息文本或消息对象；此处设为 解析 JSON 文本：json（line）。
                        message = json.loads(line)
                    # 捕获 ValueError，在此执行对应的处理策略。
                    except ValueError:
                        # events.put：执行put，传入 按字段组织的字典。
                        events.put({"error": "The Copilot adapter sent an invalid response."})
                        # 将 空值 返回给调用方；本函数到此结束。
                        return
                    # events.put：执行put，传入 message。
                    events.put(message)
            # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
            except (OSError, ValueError):
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            finally:
                # events.put：执行put，传入 按字段组织的字典。
                events.put({"error": "The Copilot adapter stopped. Check its installation. " + INSTALL})
        # threading.Thread(target=read, name='freehand-copilot', daemon…：执行Thread(target=read,
        # name='freehand-copilot', daemon…，传入 。
        threading.Thread(target=read, name="freehand-copilot", daemon=True).start()

    # request：请求；封装标准库 Copilot 传输中的这一处理环节。
    # 参数 operation：操作。
    # 参数 data：本次读写的数据。
    # 参数 timeout：允许等待的最长时间。
    # 参数 notify：通知。
    # 参数 check：检查。
    def request(self, operation: str, data: dict[str, Any] | None = None, *, timeout: float = 300,
                notify: Callable[[dict[str, Any]], Any] | None = None,
                check: Callable[[], Any] | None = None) -> Any:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.idle。
            if self.idle:
                # self.idle.cancel：发送取消请求，使正在等待的操作尽快停止。
                self.idle.cancel()
            # self.start：启动后台操作。
            self.start()
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # proc：正在运行的子进程；此处设为 self.process。
                # events：事件；此处设为 self.events。
                proc, events = self.process, self.events
                # payload：传输或事件载荷；此处设为 由 json.dumps({'operation': operation, **(data or {})}) + '\n' 计算得到的值。
                payload = json.dumps({"operation": operation, **(data or {})}) + "\n"

                # write：写入；封装标准库 Copilot 传输中的这一处理环节。
                def write() -> None:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # proc.stdin.write：把内容写到目标流。
                        proc.stdin.write(payload)
                        # proc.stdin.flush：把缓冲内容提交到目标。
                        proc.stdin.flush()
                    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
                    except (OSError, ValueError):
                        # events.put：执行put，传入 按字段组织的字典。
                        events.put({"error": "Could not send the request to the Copilot adapter."})
                # Large editable transcripts must remain cancellable while the SDK is starting or busy.
                # threading.Thread(target=write, name='freehand-copilot-write',…：执行Thread(target=write,
                # name='freehand-copilot-write',…，传入 。
                threading.Thread(target=write, name="freehand-copilot-write", daemon=True).start()
                # deadline：本次等待的截止时间；此处设为 由 time.monotonic() + timeout 计算得到的值。
                deadline = time.monotonic() + timeout
                # 循环条件：真值 True；退出由条件变化、break 或返回控制。
                while True:
                    # 分支条件：check。
                    if check:
                        # check：执行检查，传入 。
                        check()
                    # remaining：剩余量；此处设为 由 deadline - time.monotonic() 计算得到的值。
                    remaining = deadline - time.monotonic()
                    # 分支条件：remaining 不大于 0。
                    if remaining <= 0:
                        # 抛出 调用 CopilotError（文本 'Copilot timed out; retry or check your…, 408） 得到的结果，让上层按错误路径处理。
                        raise CopilotError("Copilot timed out; retry or check your connection.", 408)
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # message：消息文本或消息对象；此处设为 从 self.events 读取键 ，缺失时得到 None。
                        message = self.events.get(timeout=min(remaining, 0.1))
                    # 捕获 queue.Empty，在此执行对应的处理策略。
                    except queue.Empty:
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
                    # 分支条件：调用 isinstance（message, dict） 得到的结果 不成立。
                    if not isinstance(message, dict):
                        # 抛出 调用 CopilotError（文本 'The Copilot adapter sent an invalid re…） 得到的结果，让上层按错误路径处理。
                        raise CopilotError("The Copilot adapter sent an invalid response.")
                    # 分支条件：文本 'error' 属于 message。
                    if "error" in message:
                        # 抛出 调用 CopilotError（转换成文本（message 中 'error' 对应的部分）, 转换成整数（message.g…） 得到的结果，让上层按错误路径处理。
                        raise CopilotError(str(message["error"]), int(message.get("status") or 400))
                    # 分支条件：文本 'result' 属于 message。
                    if "result" in message:
                        # self.idle：空闲；此处设为 调用 threading.Timer（IDLE_SECONDS, self._idle_close） 得到的结果。
                        self.idle = threading.Timer(IDLE_SECONDS, self._idle_close)
                        # 更新 self.idle.daemon，写入 真值 True。
                        self.idle.daemon = True
                        # self.idle.start：启动后台操作。
                        self.idle.start()
                        # 将 message 中 文本 'result' 对应的部分 返回给调用方；本函数到此结束。
                        return message["result"]
                    # 分支条件：operation 等于 文本 'call'。
                    if operation == "call":
                        # 更新 deadline，采用 由 time.monotonic() + timeout 计算得到的值。
                        deadline = time.monotonic() + timeout
                    # 分支条件：notify。
                    if notify:
                        # notify：执行通知，传入 message。
                        notify(message)
            # 捕获 BaseException，在此执行对应的处理策略。
            except BaseException:
                # self.close：关闭资源，释放连接或文件句柄。
                self.close()
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise

    # _idle_close：空闲关闭；封装标准库 Copilot 传输中的这一处理环节。
    def _idle_close(self) -> None:
        # 分支条件：调用 self.lock.acquire 得到的结果。
        if self.lock.acquire(blocking=False):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.close：关闭资源，释放连接或文件句柄。
                self.close()
            finally:
                # self.lock.release：释放占用资源或锁，让其他等待方能够继续。
                self.lock.release()

    # close：关闭；封装标准库 Copilot 传输中的这一处理环节。
    def close(self) -> None:
        # 分支条件：self.idle。
        if self.idle:
            # self.idle.cancel：发送取消请求，使正在等待的操作尽快停止。
            self.idle.cancel()
        # atexit.unregister：执行unregister，传入 self.close。
        atexit.unregister(self.close)
        # proc：正在运行的子进程；此处设为 self.process。
        # self.process：子进程对象；此处设为 空值 None。
        proc, self.process = self.process, None
        # 分支条件：proc 是同一对象 空值 None。
        if proc is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 分支条件：调用 proc.poll 得到的结果 是同一对象 空值 None。
            if proc.poll() is None:
                # 分支条件：os.name 等于 文本 'nt'。
                if os.name == "nt":
                    # proc.kill：终止目标进程。
                    proc.kill()
                else:
                    # os.killpg：终止整个进程组，避免遗留子进程。
                    os.killpg(proc.pid, signal.SIGKILL)
            # proc.wait：等待操作结束或收到信号。
            proc.wait(timeout=5)
        # 捕获 (OSError, subprocess.TimeoutExpired)，在此执行对应的处理策略。
        except (OSError, subprocess.TimeoutExpired):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 pipe：pipe。
        for pipe in (proc.stdin, proc.stdout):
            # 分支条件：pipe。
            if pipe:
                # pipe.close：关闭资源，释放连接或文件句柄。
                pipe.close()


# invoke：调用；封装标准库 Copilot 传输中的这一处理环节。
# 参数 operation：操作。
# 参数 notify：通知。
# 参数 timeout：允许等待的最长时间。
# 参数 data：本次读写的数据。
def invoke(operation: str, *, notify: Callable[[dict[str, Any]], Any] | None = None,
           timeout: float = 300, data: dict[str, Any] | None = None) -> Any:
    # bridge：桥接；此处设为 调用 Bridge 得到的结果。
    bridge = Bridge()
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # result：处理结果；此处设为 调用 bridge.request（operation, data） 得到的结果。
        result = bridge.request(operation, data, notify=notify, timeout=timeout)
        # 分支条件：operation 属于 包含 3 项的元组。
        if operation in ("login", "status", "logout"):
            # remember：执行记录，传入 result。
            remember(result)
        # 将 result 返回给调用方；本函数到此结束。
        return result
    finally:
        # bridge.close：关闭资源，释放连接或文件句柄。
        bridge.close()
