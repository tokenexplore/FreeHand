# 中文导读｜用户终端会话：管理伪终端进程、输入输出、窗口尺寸和关闭操作。
# 主流程：创建 PTY → 启动 terminal_child → 读取字节输出 → 接收用户键盘输入 → 调整大小或结束进程。
# 设计原因：这是用户直接操作的终端；它的命令和输出不会自动加入 Agent 上下文。
"""User-operated PTYs. They do not send commands or output to the agent."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import codecs
import os
import select
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from freehand.runtime import pylaunch


# Terminal：用户 PTY 会话：把键盘输入与进程字节输出连接起来。
class Terminal:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 cwd：命令执行的工作目录。
    # 参数 owner：owner。
    def __init__(self, cwd: Path, owner: str) -> None:
        # 分支条件：os.name 不等于 文本 'posix'。
        if os.name != "posix":
            # 抛出 调用 ValueError（文本 'Integrated terminals currently require…） 得到的结果，让上层按错误路径处理。
            raise ValueError("Integrated terminals currently require macOS or Linux.")
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import fcntl
        import termios
        # self.id：id；此处设为 uuid.uuid4().hex。
        # self.owner：owner；此处设为 owner。
        # self.cwd：命令执行的工作目录；此处设为 转换成文本（cwd）。
        # self.name：当前名称；此处设为 文本 ''。
        self.id, self.owner, self.cwd, self.name = uuid.uuid4().hex, owner, str(cwd), ""
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self.output：输出内容；此处设为 文本 ''。
        # self.offset：偏移；此处设为 0。
        self.output, self.offset = "", 0
        # self.started：开始时间；此处设为 读取当前时间戳：time。
        self.started = time.time()
        # self.fd：文件描述符；此处设为 调用 os.openpty 得到的结果。
        # slave：slave；此处设为 调用 os.openpty 得到的结果。
        self.fd, slave = os.openpty()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # os.set_blocking：执行设置blocking，传入 self.fd, 假值 False。
            os.set_blocking(self.fd, False)
            # fcntl.ioctl：执行ioctl，传入 slave, termios.TIOCSWINSZ, 调用 struct.pack（文本 'HHHH', 30） 得到的结果。
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
            # shell：shell；此处设为 从 os.environ 读取键 文本 'SHELL'，缺失时得到 None 或 文本 '/bin/bash'。
            shell = os.environ.get("SHELL") or "/bin/bash"
            # env：子进程环境变量；此处设为 按字段组织的字典。
            env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor"}
            # command：要执行的命令；此处设为 按 调用 getattr（sys, 文本 'frozen'） 得到的结果 选择两个候选值之一。
            command = ([sys.executable, "__terminal__", shell] if getattr(sys, "frozen", False)
                       else pylaunch.module_command("freehand.terminal_child", shell))
            # self.process：子进程对象；此处设为 启动可监控的子进程：subprocess（command）。
            self.process = subprocess.Popen(command, cwd=cwd, stdin=slave, stdout=slave, stderr=slave,
                                            start_new_session=True, env=env)
        # 捕获 BaseException，在此执行对应的处理策略。
        except BaseException:
            # os.close：关闭资源，释放连接或文件句柄。
            os.close(self.fd)
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        finally:
            # os.close：关闭资源，释放连接或文件句柄。
            os.close(slave)
        # threading.Thread(target=self._read, daemon=True, name='freeha…：执行read, daemon=True, name='freeha…，传入 。
        threading.Thread(target=self._read, daemon=True, name="freehand-terminal").start()

    # _read：读取；封装用户终端会话中的这一处理环节。
    def _read(self) -> None:
        # decoder：解码器；此处设为 调用 codecs.getincrementaldecoder('utf-8')（文本 'replace'） 得到的结果。
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 循环条件：真值 True；退出由条件变化、break 或返回控制。
            while True:
                # select.select：执行选择，传入 包含 1 项的列表, 空列表, 空列表。
                select.select([self.fd], [], [])
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # data：本次读写的数据；此处设为 调用 os.read（self.fd, 16384） 得到的结果。
                    data = os.read(self.fd, 16384)
                # 捕获 BlockingIOError，在此执行对应的处理策略。
                except BlockingIOError:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：data 不成立。
                if not data:
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
                with self.lock:
                    # 更新 self.output：self.output += decoder.decode(data)；在原有值上应用本次变化。
                    self.output += decoder.decode(data)
                    # cut：截断或切分位置；此处设为 调用 max（0, 由 len(self.output) - 1000000 计算得到的值） 得到的结果。
                    cut = max(0, len(self.output) - 1_000_000)
                    # self.output：输出内容；此处设为 self.output 中 cut: 对应的部分。
                    self.output = self.output[cut:]
                    # 更新 self.offset：self.offset += cut；在原有值上应用本次变化。
                    self.offset += cut
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        finally:
            # self.process.wait：等待操作结束或收到信号。
            self.process.wait()
            # os.close：关闭资源，释放连接或文件句柄。
            os.close(self.fd)

    # read：读取；封装用户终端会话中的这一处理环节。
    # 参数 after：变更后的状态。
    def read(self, after: int = 0) -> dict[str, Any]:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"id": self.id, "cwd": self.cwd, "owner": self.owner, "started": self.started, "name": self.name,
                    "output": self.output[max(0, after - self.offset):], "reset": after < self.offset,
                    "cursor": self.offset + len(self.output), "exit": self.process.poll()}

    # write：写入；封装用户终端会话中的这一处理环节。
    # 参数 text：当前文本。
    def write(self, text: str) -> None:
        # 分支条件：调用 self.process.poll 得到的结果 不是同一对象 空值 None。
        if self.process.poll() is not None:
            # 抛出 调用 ValueError（文本 'This terminal has exited. Start a new …） 得到的结果，让上层按错误路径处理。
            raise ValueError("This terminal has exited. Start a new terminal.")
        # data：本次读写的数据；此处设为 把文本编码为字节：text。
        data = text.encode()
        # 分支条件：计算长度（data） 大于 65536。
        if len(data) > 65536:
            # 抛出 调用 ValueError（文本 'Terminal input is limited to 64 KB.'） 得到的结果，让上层按错误路径处理。
            raise ValueError("Terminal input is limited to 64 KB.")
        # deadline：本次等待的截止时间；此处设为 由 time.monotonic() + 2 计算得到的值。
        deadline = time.monotonic() + 2
        # 循环条件：data；退出由条件变化、break 或返回控制。
        while data:
            # 分支条件：读取不受系统校时影响的计时值：time 不小于 deadline。
            if time.monotonic() >= deadline:
                # 抛出 调用 ValueError（文本 'Terminal input is blocked; only part o…） 得到的结果，让上层按错误路径处理。
                raise ValueError("Terminal input is blocked; only part of the paste may have been accepted.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 data，采用 data 中 os.write(self.fd, data): 对应的部分。
                data = data[os.write(self.fd, data):]
            # 捕获 BlockingIOError，在此执行对应的处理策略。
            except BlockingIOError:
                # select.select：执行选择，传入 空列表, 包含 1 项的列表, 空列表, 0.1。
                select.select([], [self.fd], [], 0.1)
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 抛出 调用 ValueError（文本 'This terminal has closed.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("This terminal has closed.") from None

    # resize：resize；封装用户终端会话中的这一处理环节。
    # 参数 rows：行记录或屏幕行数。
    # 参数 cols：终端列数。
    def resize(self, rows: int, cols: int) -> None:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import fcntl
        import termios
        # 分支条件：调用 self.process.poll 得到的结果 是同一对象 空值 None。
        if self.process.poll() is None:
            # fcntl.ioctl：执行ioctl，传入 self.fd, termios.TIOCSWINSZ, 调用 struct.pack（文本 'HHHH', 调用 max（2,…。
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                        struct.pack("HHHH", max(2, min(rows, 200)), max(10, min(cols, 500)), 0, 0))
            # os.killpg：终止整个进程组，避免遗留子进程。
            os.killpg(self.process.pid, signal.SIGWINCH)

    # close：关闭；封装用户终端会话中的这一处理环节。
    def close(self) -> None:
        # 分支条件：调用 self.process.poll 得到的结果 不是同一对象 空值 None。
        if self.process.poll() is not None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # os.killpg：终止整个进程组，避免遗留子进程。
            os.killpg(self.process.pid, signal.SIGHUP)
            # self.process.wait：等待操作结束或收到信号。
            self.process.wait(timeout=2)
        # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
        except subprocess.TimeoutExpired:
            # os.killpg：终止整个进程组，避免遗留子进程。
            os.killpg(self.process.pid, signal.SIGKILL)
            # self.process.wait：等待操作结束或收到信号。
            self.process.wait(timeout=2)
        # 捕获 ProcessLookupError，在此执行对应的处理策略。
        except ProcessLookupError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
