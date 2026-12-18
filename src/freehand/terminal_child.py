# 中文导读｜PTY 子进程入口：在全新解释器中创建控制终端，再替换为用户 shell。
# 主流程：启动独立进程 → 建立会话与控制终端 → exec 用户 shell。
# 设计原因：线程化 Web 服务里使用 preexec_fn 容易死锁，独立解释器把 fork 后的终端配置移到安全位置。
"""Acquire the PTY in a fresh interpreter, not a preexec_fn inside the threaded web server."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import os
import sys


# main：主入口；封装PTY 子进程入口中的这一处理环节。
def main() -> None:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import fcntl
    import termios
    # fcntl.ioctl：执行ioctl，传入 0, termios.TIOCSCTTY, 0。
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    # shell：shell；此处设为 sys.argv 中 -1 对应的部分。
    shell = sys.argv[-1]
    # os.execv：执行execv，传入 shell, 包含 2 项的列表。
    os.execv(shell, [shell, "-i"])


# 只在直接运行此文件时启动入口；作为模块导入时不会自动执行任务。
if __name__ == "__main__":
    # main：执行主入口，传入 。
    main()
