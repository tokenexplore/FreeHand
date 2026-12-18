# 中文导读｜工具环境过滤：根据 shell_environment_policy 筛选 bash 子进程继承的环境变量。
# 主流程：读取策略 → 按继承模式选择变量 → 应用排除、保留和显式设置 → 返回新的环境字典。
# 设计原因：返回副本而不修改父进程环境；网络认证环境与工具环境可以有不同的暴露范围。
"""The environment bash commands get (`shell_environment_policy`). Standard library only.

Freehand does not sandbox commands, so this is not a security boundary; it keeps API keys and tokens out of commands
for people who ask for that, so the model does not see them in a command's output by accident.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import fnmatch
from typing import Any

# CORE_ENV：最小常用环境变量名集合，供 core 继承模式使用；此处设为 包含 13 项的集合。
CORE_ENV = {"HOME", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "SHELL", "TERM", "TMPDIR", "USER", "TZ",
            "FREEHAND_HOME", "FREEHAND_SESSION"}
# DEFAULT_ENV_EXCLUDES：默认排除的敏感变量名匹配模式；此处设为 包含 3 项的元组。
DEFAULT_ENV_EXCLUDES = ("*KEY*", "*SECRET*", "*TOKEN*")


# filter_env：筛选环境；封装工具环境过滤中的这一处理环节。
# 参数 env：子进程环境变量。
# 参数 env_policy：环境变量筛选策略。
def filter_env(env: dict[str, str], env_policy: dict[str, Any] | None = None) -> dict[str, str]:
    """Subprocess environment filtering according to `shell_environment_policy`.

    Defaults to inherit="all" with ignore_default_excludes=True so user workflows keep working out of the box;
    setting ignore_default_excludes=False drops variables matching *KEY*, *SECRET*, *TOKEN* (case-insensitive).
    """
    # 分支条件：调用 isinstance（env_policy, dict） 得到的结果 不成立 或 env_policy 不成立。
    if not isinstance(env_policy, dict) or not env_policy:
        # 将 构造字典副本或新字典（env） 返回给调用方；本函数到此结束。
        return dict(env)
    # inherit：环境变量继承模式（all、core 或 none）；此处设为 转成小写便于比较：str(env_policy.get('inherit') or 'all')。
    inherit = str(env_policy.get("inherit") or "all").lower()
    # 分支条件：inherit 等于 文本 'none'。
    if inherit == "none":
        # out：逐步构建的输出；此处设为 空字典。
        out: dict[str, str] = {}
    # 分支条件：inherit 等于 文本 'core'。
    elif inherit == "core":
        # 更新 out，采用 遍历并筛选后生成 v。
        # 推导式变量 k：从 env.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 env.items() 逐项取得；仅在本推导式中使用。
        out = {k: v for k, v in env.items() if k in CORE_ENV}
    else:
        # 更新 out，采用 构造字典副本或新字典（env）。
        out = dict(env)
    # ignore_defaults：是否跳过默认敏感变量排除规则；此处设为 从 env_policy 读取键 文本 'ignore_default_excludes'，缺失时用 真值 True。
    ignore_defaults = env_policy.get("ignore_default_excludes", True)
    # excludes：要排除的环境变量名称模式；此处设为 按 ignore_defaults 是同一对象 假值 False 选择两个候选值之一。
    excludes = list(DEFAULT_ENV_EXCLUDES) if ignore_defaults is False else []
    # 更新 excludes：excludes += [str(p) for p in env_policy.get('exclude') or [] …；在原有值上应用本次变化。
    # 推导式变量 p：从 env_policy.get('exclude') or [] 逐项取得；仅在本推导式中使用。
    excludes += [str(p) for p in (env_policy.get("exclude") or []) if isinstance(p, str)]
    # 分支条件：excludes。
    if excludes:
        # pats：用于匹配的规范化模式列表；此处设为 遍历并筛选后生成 p.upper()。
        # 推导式变量 p：从 excludes 逐项取得；仅在本推导式中使用。
        pats = [p.upper() for p in excludes]
        # 更新 out，采用 遍历并筛选后生成 v。
        # 推导式变量 k：从 out.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 out.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 pats 逐项取得；仅在本推导式中使用。
        out = {k: v for k, v in out.items() if not any(fnmatch.fnmatchcase(k.upper(), p) for p in pats)}
    # only：仅允许保留的名称模式；此处设为 遍历并筛选后生成 str(p).upper()。
    # 推导式变量 p：从 env_policy.get('include_only') or [] 逐项取得；仅在本推导式中使用。
    only = [str(p).upper() for p in (env_policy.get("include_only") or []) if isinstance(p, str)]
    # 分支条件：only。
    if only:
        # 更新 out，采用 遍历并筛选后生成 v。
        # 推导式变量 k：从 out.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 out.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 only 逐项取得；仅在本推导式中使用。
        out = {k: v for k, v in out.items() if any(fnmatch.fnmatchcase(k.upper(), p) for p in only)}
    # 遍历 调用 (env_policy.get('set') or {}).items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 k：遍历时的键或位置。
    # 循环变量 v：遍历时对应的值。
    for k, v in (env_policy.get("set") or {}).items():
        # 分支条件：调用 isinstance（k, str） 得到的结果 且 v 不是同一对象 空值 None。
        if isinstance(k, str) and v is not None:
            # 更新 out[k]，写入 转换成文本（v）。
            out[k] = str(v)
    # 将 out 返回给调用方；本函数到此结束。
    return out
