# 中文导读｜消息型自定义命令：把用户 Markdown 命令、技能名称和内置消息快捷方式展开成文本。
# 主流程：扫描命令目录 → 读取名称与正文 → 移除 front matter → 替换调用参数 → 返回消息文本。
# 设计原因：扩展发生在用户消息入口；命令文本与真正的运行时工具保持不同职责。
"""Slash commands that are messages: the person's own (a Markdown file each), the skills by name, and two that come
with Freehand (/init, /review). Typed as `/name more words`, they send their text to the model, with the words put
in at `$ARGUMENTS` (or after it). They decide nothing for the model: they are what the person would type, kept.

Where they are looked for, a later one replacing an earlier one of the same name:
  ~/.freehand/commands/NAME.md                     the person's own
  <repository>/.freehand/commands/NAME.md          the project's, in a folder the person trusts (as its skills)
A file may open with `---` lines holding `description: ...`, shown in the `/` menu."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from freehand import session
from freehand.runtime import auth

# NAME：名称常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '[a-z0-9][a-z0-9_-]{0,39}'） 得到的结果。
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
# BUILTIN：builtin常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
BUILTIN = {
    "init": ("write an AGENTS.md for this repository",
             "Look through this repository and write an AGENTS.md at its root for coding agents that work here: "
             "how to set it up, build, lint and run the tests (the exact commands), how the code is laid out, and "
             "the conventions and rules that matter here. Keep it short and specific to this repository. If there "
             "is an AGENTS.md already, improve it rather than starting over.\n\n$ARGUMENTS"),
    "review": ("review the uncommitted changes",
               "Review my uncommitted changes (`git diff` and `git diff --staged`, and new files) as a careful "
               "reviewer would: bugs, missed cases, and anything that does not do what it seems to mean, most "
               "important first, each with the file and line. Do not change any file.\n\n$ARGUMENTS"),
}


# command_dirs：命令目录；封装消息型自定义命令中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 project：当前项目。
def command_dirs(cwd: Path, project: bool = True) -> list[Path]:
    # dirs：目录；此处设为 包含 1 项的列表。
    dirs = [auth.home() / "commands"]
    # 分支条件：project。
    if project:
        # 更新 cwd，采用 解析实际路径：cwd。
        cwd = cwd.resolve()
        # 遍历 调用 dict.fromkeys（包含 2 项的列表） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 base：基准路径或基准状态。
        for base in dict.fromkeys([session.git_root(cwd) or cwd, cwd]):
            # dirs.append：追加到集合，留给后续步骤处理。
            dirs.append(base / ".freehand" / "commands")
    # 将 dirs 返回给调用方；本函数到此结束。
    return dirs


# available：可用；封装消息型自定义命令中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 project：当前项目。
# 参数 taken：已占用项。
def available(cwd: Path, project: bool = True, taken: Any = ()) -> list[dict[str, str]]:
    """Each command: name (without the /), description, kind ("builtin", "file" or "skill") and, for a file or a
    skill, its path. Names in *taken* (Freehand's own commands) are left out: those keep their meaning."""
    # found：查询或匹配结果；此处设为 空字典。
    found: dict[str, dict[str, str]] = {}
    # 遍历 调用 BUILTIN.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    # 循环变量 about：说明。
    # 循环变量 _：内部辅助操作。
    for name, (about, _) in BUILTIN.items():
        # 更新 found[name]，写入 按字段组织的字典。
        found[name] = {"name": name, "description": about, "kind": "builtin", "path": ""}
    # 遍历 调用 session.skills（cwd, project） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 skill：skill。
    for skill in session.skills(cwd, project):
        # 更新 name，采用 转成小写便于比较：skill['name']。
        name = skill["name"].lower()
        # 分支条件：检查整个文本是否符合规则：NAME（name）。
        if NAME.fullmatch(name):
            # 更新 found[name]，写入 按字段组织的字典。
            found[name] = {"name": name, "description": skill["description"][:200] or "a skill",
                           "kind": "skill", "path": skill["path"]}
    # 遍历 调用 command_dirs（cwd, project） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 root：根目录或入口节点。
    for root in command_dirs(cwd, project):
        # 遍历 按 调用 root.is_dir 得到的结果 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
        # 循环变量 f：当前文件句柄或回调。
        for f in sorted(root.glob("*.md")) if root.is_dir() else []:
            # 更新 name，采用 转成小写便于比较：f.stem。
            name = f.stem.lower()
            # 分支条件：检查整个文本是否符合规则：NAME（name） 不成立。
            if not NAME.fullmatch(name):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # text：当前文本；此处设为 读取 UTF-8 等指定编码的文本：f 中 :20000 对应的部分。
                text = f.read_text(encoding="utf-8", errors="replace")[:20000]
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 更新 about，采用 从 session.front_matter(text) 读取键 文本 'description'，缺失时得到 None 或 调用 _first_line（t…。
            about = session.front_matter(text).get("description") or _first_line(text)
            # 更新 found[name]，写入 按字段组织的字典。
            found[name] = {"name": name, "description": " ".join(about.split())[:200], "kind": "file",
                           "path": str(f)}
    # gone：移除内容；此处设为 遍历并筛选后生成 str(t).lstrip('/')。
    # 推导式变量 t：从 taken 逐项取得；仅在本推导式中使用。
    gone = {str(t).lstrip("/") for t in taken}
    # 将 排序后生成新列表（遍历并筛选后生成 c） 返回给调用方；本函数到此结束。
    # 推导式变量 c：从 found.values() 逐项取得；仅在本推导式中使用。
    # 回调参数 c：当前字符或组件；调用匿名函数时才传入。
    return sorted((c for c in found.values() if c["name"] not in gone), key=lambda c: c["name"])


# expand：展开；封装消息型自定义命令中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 text：当前文本。
# 参数 project：当前项目。
# 参数 taken：已占用项。
def expand(cwd: Path, text: str, project: bool = True, taken: Any = ()) -> str | None:
    """The message a `/name words` stands for, or None when no such command is here."""
    # head：保留的头部；此处设为 调用 text.strip().partition（文本 ' '） 得到的结果。
    # _：内部辅助操作；此处设为 调用 text.strip().partition（文本 ' '） 得到的结果。
    # rest：剩余待处理内容；此处设为 调用 text.strip().partition（文本 ' '） 得到的结果。
    head, _, rest = text.strip().partition(" ")
    # 分支条件：调用 head.startswith（文本 '/'） 得到的结果 不成立。
    if not head.startswith("/"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # name：当前名称；此处设为 转成小写便于比较：head[1:]。
    # args：解析后的参数；此处设为 移除首尾指定字符：rest。
    name, args = head[1:].lower(), rest.strip()
    # command：要执行的命令；此处设为 调用 next（遍历并筛选后生成 c, 空值 None） 得到的结果。
    # 推导式变量 c：从 available(cwd, project, taken) 逐项取得；仅在本推导式中使用。
    command = next((c for c in available(cwd, project, taken) if c["name"] == name), None)
    # 分支条件：command 是同一对象 空值 None。
    if command is None:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：command 中 文本 'kind' 对应的部分 等于 文本 'builtin'。
    if command["kind"] == "builtin":
        # body：请求、响应或文档正文；此处设为 BUILTIN 中 name 对应的部分 中 1 对应的部分。
        body = BUILTIN[name][1]
    # 分支条件：command 中 文本 'kind' 对应的部分 等于 文本 'skill'。
    elif command["kind"] == "skill":
        # 更新 body，采用 按变量插值得到的文本。
        body = f"Use the `{name}` skill: read {command['path']} first and follow it.\n\n$ARGUMENTS"
    else:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 body，采用 调用 _without_front_matter（读取 UTF-8 等指定编码的文本：Path(command['path'])） 得到的结果。
            body = _without_front_matter(Path(command["path"]).read_text(encoding="utf-8", errors="replace"))
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
    # 分支条件：文本 '$ARGUMENTS' 属于 body。
    if "$ARGUMENTS" in body:
        # 更新 body，采用 替换匹配片段：body（文本 '$ARGUMENTS', args）。
        body = body.replace("$ARGUMENTS", args)
    # 分支条件：args。
    elif args:
        # 更新 body，采用 由 body.rstrip() + '\n\n' + args 计算得到的值。
        body = body.rstrip() + "\n\n" + args
    # 将 移除首尾指定字符：body 返回给调用方；本函数到此结束。
    return body.strip()


# _without_front_matter：移除frontmatter；封装消息型自定义命令中的这一处理环节。
# 参数 text：当前文本。
def _without_front_matter(text: str) -> str:
    # lines：文本行集合；此处设为 按换行拆分文本：text。
    lines = text.splitlines()
    # 分支条件：lines 且 移除首尾指定字符：lines[0] 等于 文本 '---'。
    if lines and lines[0].strip() == "---":
        # 遍历 同时取得序号和元素（lines 中 1: 对应的部分, 1）；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        # 循环变量 line：当前一行文本。
        for i, line in enumerate(lines[1:], 1):
            # 分支条件：移除首尾指定字符：line 等于 文本 '---'。
            if line.strip() == "---":
                # 将 拼接片段：'\n'（lines 中 i + 1: 对应的部分） 返回给调用方；本函数到此结束。
                return "\n".join(lines[i + 1:])
    # 将 text 返回给调用方；本函数到此结束。
    return text


# _first_line：首次行；封装消息型自定义命令中的这一处理环节。
# 参数 text：当前文本。
def _first_line(text: str) -> str:
    # 遍历 按换行拆分文本：_without_front_matter(text)；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in _without_front_matter(text).splitlines():
        # 分支条件：移除首尾指定字符：line。
        if line.strip():
            # 将 移除首尾指定字符：line.strip().lstrip('#') 返回给调用方；本函数到此结束。
            return line.strip().lstrip("#").strip()
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""
