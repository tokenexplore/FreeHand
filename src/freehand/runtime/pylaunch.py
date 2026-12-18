# 中文导读｜辅助 Python 启动：构造可靠的模块启动命令与子进程环境。
# 主流程：定位解释器 → 以 -c 运行启动片段 → 从 sys.path 移除当前目录 → runpy 加载目标模块。
# 设计原因：直接用 -m 启动会把工作目录放进模块搜索路径，项目中的 json.py 或 freehand 目录可能遮蔽真实模块；启动片段先清理路径，子进程环境也只保留绝对 PYTHONPATH 项。
"""How Freehand starts a Python helper of its own (a terminal, an MCP worker, the web server, the Copilot adapter).

`python -m module` puts the working directory first on sys.path, and these helpers run in the project folder: a
project that has a `freehand/` folder, or a file named like a standard module (`json.py`, `fcntl.py`), would then be
imported in place of Freehand's own code just by opening the project. The helper is started with `-c` instead, and
its first act is to drop that entry before anything else is imported. Standard library only: the runtime is also
copied on its own into task containers.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import os
import sys

# `import sys` and `import runpy` resolve to the interpreter's own modules: sys is built in, and the working directory
# has been taken off sys.path before runpy is looked up.
# BOOT：辅助解释器启动代码：先从模块搜索路径移除当前目录，再加载目标模块；此处设为 文本 "import sys\nif sys.path and sys.path[0…。
BOOT = ("import sys\n"
        "if sys.path and sys.path[0] in ('', '.'):\n"
        "    del sys.path[0]\n"
        "module = sys.argv.pop(1)\n"
        "import runpy\n"
        "runpy.run_module(module, run_name='__main__', alter_sys=True)\n")


# module_command：构造 -c 启动命令；先移除当前目录的模块搜索项，再用 runpy 加载模块。
# 参数 module：module。
# 参数 python：python。
# 参数 args：解析后的参数。
def module_command(module: str, *args: str, python: str | None = None) -> list[str]:
    """The command that runs *module* like `python -m module args`, without importing from the working directory."""
    # 将 包含 5 项的列表 返回给调用方；本函数到此结束。
    return [python or sys.executable, "-c", BOOT, module, *args]


# child_env：复制子进程环境，只保留绝对 PYTHONPATH 项，避免项目目录遮蔽真实模块。
# 参数 env：子进程环境变量。
def child_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """*env* (default: this process's) without PYTHONPATH entries that would be read relative to the project folder."""
    # out：逐步构建的输出；此处设为 构造字典副本或新字典（按 env 是同一对象 None 选择两个候选值之一）。
    out = dict(os.environ if env is None else env)
    # raw：尚未解析或规范化的原始输入；此处设为 从 out 读取键 文本 'PYTHONPATH'，缺失时得到 None。
    raw = out.get("PYTHONPATH")
    # 分支条件：raw 不是同一对象 空值 None。
    if raw is not None:
        # kept：保留下来的条目；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 raw.split(os.pathsep) 逐项取得；仅在本推导式中使用。
        kept = [p for p in raw.split(os.pathsep) if p and os.path.isabs(p)]
        # 分支条件：kept。
        if kept:
            # 更新 out['PYTHONPATH']，写入 拼接片段：os.pathsep（kept）。
            out["PYTHONPATH"] = os.pathsep.join(kept)
        else:
            # out.pop：取出并移除已处理的成员。
            out.pop("PYTHONPATH")
    # 将 out 返回给调用方；本函数到此结束。
    return out
