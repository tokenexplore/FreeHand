# 中文导读｜独立运行时包：标明能被复制到任务容器执行的运行时边界。
# 主流程：应用可以按包导入；容器也可以直接执行 agent.py。
# 设计原因：运行时主体保持标准库和 Python 3.9 可导入；可选 SDK 在实际使用时才加载。
"""Stdlib-only agent runtime. agent.py also runs as a script inside task containers (see run.sh)."""
