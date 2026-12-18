# 中文导读｜文件与 Git 工作台：实现人操作的文件浏览、Git 状态、脚本、工作树和设置接口。
# 主流程：解析项目根目录 → 校验路径或参数 → 执行文件或 Git 操作 → 返回结构化结果给网页面板。
# 设计原因：人操作的工作台不向 Agent 增加工具；路径约束、锁和 Git 过滤器检查集中处理，避免各界面各自实现一遍。
"""The person's workbench: files, Git, terminals and app management. No agent tools or context changes."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import csv
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from freehand import __version__, attachments, limits, safepath, session, workbench_state
from freehand.runtime import auth
from freehand.terminals import Terminal


# WorkbenchError：自定义异常类型：让调用方识别并单独处理WorkbenchError这一类失败。
class WorkbenchError(ValueError):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 message：消息文本或消息对象。
    # 参数 status：操作状态。
    # 参数 code：状态码、代码文本或错误代号。
    def __init__(self, message: str, status: int = 400, *, code: str = "workbench") -> None:
        # super().__init__：执行init，传入 message。
        super().__init__(message)
        # self.status：操作状态；此处设为 status。
        self.status = status
        # self.code：状态码、代码文本或错误代号；此处设为 code。
        self.code = code


# require：require；封装文件与 Git 工作台中的这一处理环节。
# 参数 condition：condition。
# 参数 message：消息文本或消息对象。
# 参数 status：操作状态。
def require(condition: Any, message: str, status: int = 400) -> None:
    # 分支条件：condition 不成立。
    if not condition:
        # 抛出 调用 WorkbenchError（message, status） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError(message, status)


# read_json：读取JSON；封装文件与 Git 工作台中的这一处理环节。
# 参数 path：文件或资源路径。
def read_json(path: Path) -> dict:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # value：当前待处理的值；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path）。
        value = json.loads(path.read_text(encoding="utf-8"))
        # 将 按 调用 isinstance（value, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return value if isinstance(value, dict) else {}
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# inside：inside；封装文件与 Git 工作台中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 exists：exists。
def inside(root: Path, raw: str = ".", exists: bool = True) -> Path:
    # require：执行require，传入 调用 isinstance（raw, str） 得到的结果 且 调用 any（(ord(c) < 32 for c in raw…。
    # 推导式变量 c：从 raw 逐项取得；仅在本推导式中使用。
    require(isinstance(raw, str) and not any(ord(c) < 32 for c in raw), "Invalid path.")
    # 更新 root，采用 解析实际路径：root。
    root = root.resolve()
    # path：文件或资源路径；此处设为 解析实际路径：root / raw。
    path = (root / raw).resolve()
    # require：执行require，传入 path 等于 root 或 root 属于 path.parents, 文本 'That path is outside th…。
    require(path == root or root in path.parents, "That path is outside this working folder.", 403)
    # require：执行require，传入 exists 不成立 或 检查路径是否存在：path, 文本 'That path no longer exists.', 404。
    require(not exists or path.exists(), "That path no longer exists.", 404)
    # 将 path 返回给调用方；本函数到此结束。
    return path


# inventory：inventory；封装文件与 Git 工作台中的这一处理环节。
# 参数 root：根目录或入口节点。
def inventory(root: Path) -> tuple[int, int, bool]:
    # size：当前大小；此处设为 0。
    # count：已处理数量；此处设为 0。
    size = count = 0
    # 遍历 调用 os.walk（root） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 folder：项目目录。
    # 循环变量 dirs：目录。
    # 循环变量 files：文件集合。
    for folder, dirs, files in os.walk(root, followlinks=False):
        # 更新 dirs[:]，写入 遍历并筛选后生成 d。
        # 推导式变量 d：从 dirs 逐项取得；仅在本推导式中使用。
        dirs[:] = [d for d in dirs if not (Path(folder) / d).is_symlink()]
        # 遍历 files；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in files:
            # path：文件或资源路径；此处设为 由 Path(folder) / name 计算得到的值。
            path = Path(folder) / name
            # 分支条件：调用 path.is_symlink 得到的结果。
            if path.is_symlink():
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 size：size += path.stat().st_size；在原有值上应用本次变化。
                size += path.stat().st_size
                # 更新 count：count += 1；在原有值上应用本次变化。
                count += 1
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            # 分支条件：count 不小于 200000。
            if count >= 200_000:
                # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
                return size, count, True
    # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
    return size, count, False


# all_records：全部records；封装文件与 Git 工作台中的这一处理环节。
# 参数 trash：移入回收站。
def all_records(trash: bool = False) -> list[dict]:
    # root：根目录或入口节点；此处设为 由 auth.home() / ('trash' if trash else 'sessions') 计算得到的值。
    root = auth.home() / ("trash" if trash else "sessions")
    # 将 遍历并筛选后生成 {**session.info(p), 'id': p.name, 'trash': tras… 返回给调用方；本函数到此结束。
    # 推导式变量 p：从 root.glob('*') 逐项取得；仅在本推导式中使用。
    return [{**session.info(p), "id": p.name, "trash": trash} for p in root.glob("*")
            if p.is_dir() and not p.is_symlink() and (p / "session.json").is_file()]


# run：运行；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 args：解析后的参数。
# 参数 timeout：允许等待的最长时间。
def run(cwd: Path, args: list[str], timeout: int = 20) -> str:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # result：处理结果；此处设为 调用 subprocess.run（args） 得到的结果。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        result = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=timeout,
                                env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                     "GIT_LITERAL_PATHSPECS": "1", "GIT_TERMINAL_PROMPT": "0"})
    # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
    except subprocess.TimeoutExpired:
        # 抛出 调用 WorkbenchError（文本 'The operation timed out. Check the ter…, 409） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError("The operation timed out. Check the terminal before trying it again.", 409) from None
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 抛出 调用 WorkbenchError（按变量插值得到的文本, 409） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError(f"Could not start {args[0]}. Is it installed?", 409) from None
    # require：执行require，传入 result.returncode 等于 0, result.stderr 或 result.stdout 或 文本 'The …。
    require(result.returncode == 0, (result.stderr or result.stdout or "The operation failed.")[-4000:], 409)
    # 将 result.stdout 中 :1000000 对应的部分 返回给调用方；本函数到此结束。
    return result.stdout[:1_000_000]


# GIT：Git常量，集中定义以保持各处使用一致；此处设为 包含 3 项的列表。
GIT = [*session.GIT, "-c", "credential.interactive=false"]
# What reading a repository never needs, and what its own config could otherwise make a read start: hooks (a status
# that refreshes the index runs post-index-change), a signature check (log.showSignature runs gpg.program), an
# external diff. A refresh only reads, so it takes no optional lock and writes no index either.
# READ_ONLY：读取仅保留常量，集中定义以保持各处使用一致；此处设为 包含 5 项的列表。
READ_ONLY = ["--no-optional-locks", "-c", f"core.hooksPath={os.devnull}", "-c", "log.showSignature=false"]


# git：Git；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 timeout：允许等待的最长时间。
# 参数 args：解析后的参数。
def git(cwd: Path, *args: str, timeout: int = 20) -> str:
    """Git for what the person asked for (commit, push, merge...): their hooks, signing and credentials apply."""
    # 将 调用 run（cwd, 包含 2 项的列表） 得到的结果 返回给调用方；本函数到此结束。
    return run(cwd, [*GIT, *args], timeout)


# filters：过滤器；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def filters(cwd: Path) -> list[str]:
    """The content filters Git is configured with here (`filter.<name>.clean/smudge/process`), from any config file."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 6 项的列表） 得到的结果。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        out = subprocess.run([*GIT, "config", "-z", "--includes", "--get-regexp", r"^filter\."], cwd=cwd,
                             stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                             timeout=5, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
    except (OSError, subprocess.SubprocessError):
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # names：名称集合；此处设为 构造去重集合。
    names = set()
    # 遍历 按分隔符拆分文本：out.stdout（文本 '\x00'）；逐项处理以保留条目之间的对应关系。
    # 循环变量 entry：当前记录。
    for entry in out.stdout.split("\0"):
        # key：查找键；此处设为 按分隔符拆分文本：entry（文本 '\n', 1） 中 0 对应的部分。
        key = entry.split("\n", 1)[0]
        # 分支条件：调用 key.startswith（文本 'filter.'） 得到的结果 且 调用 key.count（'.'） 得到的结果 不小于 2。
        if key.startswith("filter.") and key.count(".") >= 2:
            # names.add：加入集合，利用集合避免重复。
            names.add(key[len("filter."):key.rindex(".")])
    # 将 排序后生成新列表（names） 返回给调用方；本函数到此结束。
    return sorted(names)


# no_filters：no过滤器；封装文件与 Git 工作台中的这一处理环节。
# 参数 names：名称集合。
def no_filters(names: list[str]) -> list[str]:
    # 将 遍历并筛选后生成 arg 返回给调用方；本函数到此结束。
    # 推导式变量 name：从 names 逐项取得；仅在本推导式中使用。
    # 推导式变量 var：从 (('clean', ''), ('smudge', ''), ('process', ''), ('req… 逐项取得；仅在本推导式中使用。
    # 推导式变量 value：从 (('clean', ''), ('smudge', ''), ('process', ''), ('req… 逐项取得；仅在本推导式中使用。
    # 推导式变量 arg：从 ('-c', f'filter.{name}.{var}={value}') 逐项取得；仅在本推导式中使用。
    return [arg for name in names for var, value in (("clean", ""), ("smudge", ""), ("process", ""),
                                                      ("required", "false"))
            for arg in ("-c", f"filter.{name}.{var}={value}")]


# read_git：读取Git；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 timeout：允许等待的最长时间。
# 参数 names：名称集合。
# 参数 args：解析后的参数。
def read_git(cwd: Path, *args: str, timeout: int = 20, names: list[str] | None = None) -> str:
    """Git that only reads, for what the panels show by themselves (opening, switching, refreshing): no command the
    repository's config names is run. Content filters are turned off, so a file one of them would have to convert
    may look changed; git_status() marks such files as not checked rather than guess."""
    # 更新 names，采用 按 names 是同一对象 空值 None 选择两个候选值之一。
    names = filters(cwd) if names is None else names
    # 将 调用 run（cwd, 包含 4 项的列表） 得到的结果 返回给调用方；本函数到此结束。
    return run(cwd, [*GIT, *READ_ONLY, *no_filters(names), *args], timeout)


# in_related_worktree：内部related工作树；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 path：文件或资源路径。
def in_related_worktree(cwd: Path, path: Path) -> bool:
    """Allow a resolved reply file only in another live, registered worktree of cwd's repository."""
    # identity：身份标识；封装文件与 Git 工作台中的这一处理环节。
    # 参数 folder：项目目录。
    def identity(folder: Path) -> tuple[Path, Path] | None:
        # lines：文本行集合；此处设为 调用 git(folder, 'rev-parse', '--show-toplevel', '--git-common-dir… 得到的结果。
        lines = git(folder, "rev-parse", "--show-toplevel", "--git-common-dir", timeout=2).splitlines()
        # 分支条件：计算长度（lines） 不等于 2 或 调用 all（lines） 得到的结果 不成立。
        if len(lines) != 2 or not all(lines):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return (folder / lines[0]).resolve(), (folder / lines[1]).resolve()

    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # listing：列表结果；此处设为 调用 git（cwd, 文本 'worktree'） 得到的结果。
        listing = git(cwd, "worktree", "list", "--porcelain", "-z", timeout=2)
        # NUL framing preserves spaces, quotes and Unicode; truncated output must not grant access.
        # 分支条件：调用 listing.endswith（文本 '\x00\x00'） 得到的结果 不成立。
        if not listing.endswith("\0\0"):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 遍历 按分隔符拆分文本：listing（文本 '\x00\x00'）；逐项处理以保留条目之间的对应关系。
        # 循环变量 block：当前内容块。
        for block in listing.split("\0\0"):
            # fields：附加字段字典；此处设为 构造字典副本或新字典（遍历并筛选后生成 field.split(' ', 1) if ' ' in field el…）。
            # 推导式变量 field：从 block.split('\x00') 逐项取得；仅在本推导式中使用。
            fields = dict(field.split(" ", 1) if " " in field else (field, "") for field in block.split("\0"))
            # raw：尚未解析或规范化的原始输入；此处设为 从 fields 读取键 文本 'worktree'，缺失时得到 None。
            raw = fields.get("worktree")
            # 分支条件：raw 不成立 或 文本 'bare' 属于 fields 或 文本 'prunable' 属于 fields。
            if not raw or "bare" in fields or "prunable" in fields:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # root：根目录或入口节点；此处设为 解析实际路径：Path(raw)。
            root = Path(raw).resolve()
            # 分支条件：root 不属于 path.parents。
            if root not in path.parents:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # source：原始来源；此处设为 调用 identity（cwd） 得到的结果。
            source = identity(cwd)
            # 分支条件：source 不成立 或 root 等于 source 中 0 对应的部分。
            if not source or root == source[0]:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # A stale registration or a replaced/symlinked directory is not an authorization.
            # 将 调用 identity（root） 得到的结果 等于 包含 2 项的元组 返回给调用方；本函数到此结束。
            return identity(root) == (root, source[1])
    # 捕获 (WorkbenchError, OSError, ValueError, RuntimeError)，在此执行对应的处理策略。
    except (WorkbenchError, OSError, ValueError, RuntimeError):
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False
    # 将 假值 False 返回给调用方；本函数到此结束。
    return False


# git_root：Git根目录；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def git_root(cwd: Path) -> Path:
    # 将 调用 Path(read_git(cwd, 'rev-parse', '--show-toplevel', names=[]).… 得到的结果 返回给调用方；本函数到此结束。
    return Path(read_git(cwd, "rev-parse", "--show-toplevel", names=[]).strip()).resolve()


# status_rows：状态行；封装文件与 Git 工作台中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 names：名称集合。
def status_rows(root: Path, names: list[str]) -> list[dict]:
    """`git status`, read only. Submodules are compared by the commit they are at, not by running a status in each
    (their own config is not read). A changed file whose attributes name a filter that was turned off is marked
    `unchecked`: it may not really have changed."""
    # fields：附加字段字典；此处设为 调用 read_git(root, 'status', '--porcelain=v1', '-z', '--untracked…（文本 '\x00'） …。
    fields = read_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=dirty",
                      names=names).split("\0")
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 循环条件：fields；退出由条件变化、break 或返回控制。
    while fields:
        # row：当前行；此处设为 调用 fields.pop（0） 得到的结果。
        row = fields.pop(0)
        # 分支条件：row 不成立。
        if not row:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # old：旧值或旧状态；此处设为 按 row[0] 属于 'RC' 或 row[1] 属于 'RC' 选择两个候选值之一。
        old = fields.pop(0) if row[0] in "RC" or row[1] in "RC" else None
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append({"index": row[0], "worktree": row[1], "path": row[3:], "from": old})
    # 分支条件：names 且 rows。
    if names and rows:
        # wanted：期望值；此处设为 构造去重集合（names）。
        # filtered：filtered；此处设为 构造去重集合。
        wanted, filtered = set(names), set()
        # paths：待处理路径集合；此处设为 遍历并筛选后生成 r['path']。
        # 推导式变量 r：从 rows 逐项取得；仅在本推导式中使用。
        paths = [r["path"] for r in rows]
        # 遍历 生成整数遍历范围（0, 计算长度（paths））；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        for i in range(0, len(paths), 200):
            # out：逐步构建的输出；此处设为 调用 read_git(root, 'check-attr', '-z', 'filter', '--', *paths[i:i…（文本 '\x00'） …。
            out = read_git(root, "check-attr", "-z", "filter", "--", *paths[i:i + 200], names=names).split("\0")
            # 更新 filtered：filtered |= {out[j] for j in range(0, len(out) - 2, 3) if out…；在原有值上应用本次变化。
            # 推导式变量 j：从 range(0, len(out) - 2, 3) 逐项取得；仅在本推导式中使用。
            filtered |= {out[j] for j in range(0, len(out) - 2, 3) if out[j + 2] in wanted}
        # 遍历 rows；逐项处理以保留条目之间的对应关系。
        # 循环变量 r：当前记录或红色通道。
        for r in rows:
            # 更新 r['unchecked']，写入 r 中 'path' 对应的部分 属于 filtered 且 r 中 'worktree' 对应的部分 不属于 文本 '?D'。
            r["unchecked"] = r["path"] in filtered and r["worktree"] not in "?D"
    # 将 rows 返回给调用方；本函数到此结束。
    return rows


# push_target：推送目标；封装文件与 Git 工作台中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 branch：Git 分支名。
# 参数 names：名称集合。
def push_target(root: Path, branch: str, names: list[str] | None = None) -> tuple[str, str] | None:
    """(remote, remote ref) a push of *branch* that has an upstream goes to: the remote Git pushes to
    (branch.<name>.pushRemote, remote.pushDefault, else its upstream's remote), and there the branch it tracks
    when that is the upstream's remote, else the same name. Freehand pushes exactly this one refspec, so it is also
    what the person is shown before confirming. None without an upstream."""
    # 分支条件：branch 不成立 或 调用 branch.startswith（文本 '-'） 得到的结果。
    if not branch or branch.startswith("-"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # config：配置；封装文件与 Git 工作台中的这一处理环节。
    # 参数 key：查找键。
    def config(key: str) -> str:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 移除首尾指定字符：read_git(root, 'config', '--get', key, names=[]) 返回给调用方；本函数到此结束。
            return read_git(root, "config", "--get", key, names=[]).strip()
        # 捕获 WorkbenchError，在此执行对应的处理策略。
        except WorkbenchError:
            # 将 文本 '' 返回给调用方；本函数到此结束。
            return ""

    # upstream_remote：上游远端；此处设为 调用 config（按变量插值得到的文本） 得到的结果。
    upstream_remote = config(f"branch.{branch}.remote")
    # 分支条件：upstream_remote 不成立 或 upstream_remote 等于 文本 '.'。
    if not upstream_remote or upstream_remote == ".":
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # remote：Git 远端；此处设为 调用 config（按变量插值得到的文本） 得到的结果 或 调用 config（文本 'remote.pushDefault'） 得到的结果 或 upst…。
    remote = config(f"branch.{branch}.pushRemote") or config("remote.pushDefault") or upstream_remote
    # merge：合并；此处设为 调用 config（按变量插值得到的文本） 得到的结果。
    merge = config(f"branch.{branch}.merge")
    # ref：ref；此处设为 按 remote 等于 upstream_remote 且 调用 merge.startsw… 选择两个候选值之一。
    ref = merge if remote == upstream_remote and merge.startswith("refs/heads/") else f"refs/heads/{branch}"
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return remote, ref


# git_status：Git状态；封装文件与 Git 工作台中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def git_status(cwd: Path) -> dict:
    # root：根目录或入口节点；此处设为 调用 git_root（cwd） 得到的结果。
    root = git_root(cwd)
    # names：名称集合；此处设为 调用 filters（root） 得到的结果。
    names = filters(root)
    # rows：行记录或屏幕行数；此处设为 调用 status_rows（root, names） 得到的结果。
    rows = status_rows(root, names)

    # read：读取；封装文件与 Git 工作台中的这一处理环节。
    # 参数 args：解析后的参数。
    def read(*args: str) -> str:
        # 将 调用 read_git（root, *args） 得到的结果 返回给调用方；本函数到此结束。
        return read_git(root, *args, names=[])        # refs and history only: no file contents are converted

    # branch：Git 分支名；此处设为 移除首尾指定字符：read('branch', '--show-current')。
    branch = read("branch", "--show-current").strip()
    # branches：分支；此处设为 调用 read('for-each-ref', '--format=%(refname:short)', 'refs/heads… 得到的结果。
    branches = read("for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
    # worktrees：worktrees；此处设为 空列表。
    worktrees = []
    # 遍历 按分隔符拆分文本：read('worktree', 'list', '--porcelain').strip()（文本 '\n\n'）；逐项处理以保留条目之间的对应关系。
    # 循环变量 block：当前内容块。
    for block in read("worktree", "list", "--porcelain").strip().split("\n\n"):
        # entry：当前记录；此处设为 构造字典副本或新字典（遍历并筛选后生成 line.partition(' ')[::2]）。
        # 推导式变量 line：从 block.splitlines() 逐项取得；仅在本推导式中使用。
        entry = dict(line.partition(" ")[::2] for line in block.splitlines())
        # 分支条件：从 entry 读取键 文本 'worktree'，缺失时得到 None。
        if entry.get("worktree"):
            # worktrees.append：追加到集合，留给后续步骤处理。
            worktrees.append(entry)
    # log：日志；此处设为 按 branches 选择两个候选值之一。
    log = read("log", "-30", "--format=%h%x09%an%x09%ar%x09%s") if branches else ""
    # upstream：上游；此处设为 文本 ''。
    # ahead：领先提交数；此处设为 0。
    # behind：落后提交数；此处设为 0。
    upstream, ahead, behind = "", 0, 0
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 更新 upstream，采用 移除首尾指定字符：read('rev-parse', '--abbrev-ref', '@{upstream}')。
        upstream = read("rev-parse", "--abbrev-ref", "@{upstream}").strip()
        # 更新 ahead, behind，采用 调用 map（int, 调用 read('rev-list', '--left-right', '--cou…） 得到的结果。
        ahead, behind = map(int, read("rev-list", "--left-right", "--count", "HEAD...@{upstream}").split())
    # 捕获 WorkbenchError，在此执行对应的处理策略。
    except WorkbenchError:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # target：目标位置或对象；此处设为 按 upstream 选择两个候选值之一。
    target = push_target(root, branch, names) if upstream else None
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"root": str(root), "branch": branch, "branches": branches, "files": rows, "log": log,
            "upstream": upstream, "ahead": ahead, "behind": behind, "worktrees": worktrees,
            "push_to": f"{target[0]}/{target[1][len('refs/heads/'):]}" if target else "",
            "remotes": read("remote").splitlines(), "stashes": read("stash", "list").splitlines()}


# endpoint：端点；封装文件与 Git 工作台中的这一处理环节。
# 参数 value：当前待处理的值。
def endpoint(value: Any) -> str:
    # require：执行require，传入 调用 isinstance（value, str） 得到的结果, 文本 'An endpoint must be a URL.'。
    require(isinstance(value, str), "An endpoint must be a URL.")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # parsed：解析结果；此处设为 调用 urlsplit（value） 得到的结果。
        parsed = urlsplit(value)
        # require：执行require，传入 parsed.scheme 属于 包含 2 项的元组 且 parsed.hostname 且 parsed.username 不…。
        require(parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username
                and not parsed.password and not parsed.query and not parsed.fragment,
                "Use an http(s) endpoint without credentials, query parameters or fragments.")
        # require：执行require，传入 parsed.scheme 等于 文本 'https' 或 parsed.hostname 属于 包含 3 项的元组, 文本 '…。
        require(parsed.scheme == "https" or parsed.hostname in ("127.0.0.1", "localhost", "::1"),
                "Remote endpoints must use HTTPS. HTTP is allowed only on loopback.")
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 抛出 调用 WorkbenchError（文本 'Invalid endpoint URL.'） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError("Invalid endpoint URL.") from None
    # 将 移除右侧指定字符：value（文本 '/'） 返回给调用方；本函数到此结束。
    return value.rstrip("/")


# parse_mcp：解析mcp；封装文件与 Git 工作台中的这一处理环节。
# 参数 command：要执行的命令。
# 参数 pairs：配对。
def parse_mcp(command: str, pairs: str) -> tuple[list[str], dict[str, str]]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # argv：命令行参数列表；此处设为 按分隔符拆分文本：shlex（command）。
        # entries：记录列表；此处设为 按分隔符拆分文本：shlex（pairs）。
        argv, entries = shlex.split(command), shlex.split(pairs)
    # 捕获 ValueError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except ValueError as exc:
        # 抛出 调用 WorkbenchError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError(f"Check the quotes: {exc}") from None
    # require：执行require，传入 调用 all（遍历并筛选后生成 '=' in item and item.split('=', 1)[0]） 得到的结果, 文本…。
    # 推导式变量 item：从 entries 逐项取得；仅在本推导式中使用。
    require(all("=" in item and item.split("=", 1)[0] for item in entries), "Use NAME=VALUE for each entry.")
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    # 推导式变量 item：从 entries 逐项取得；仅在本推导式中使用。
    return argv, dict(item.split("=", 1) for item in entries)


# scripts：scripts；封装文件与 Git 工作台中的这一处理环节。
# 参数 project：当前项目。
def scripts(project: str | None) -> list[dict]:
    """The person's own commands for a project (Run in the header), from their config.json, never from the
    repository: opening a folder runs nothing from it."""
    # saved：已保存；此处设为 从 session.load_settings() 读取键 文本 'project_scripts'，缺失时得到 None。
    saved = session.load_settings().get("project_scripts")
    # items：待处理条目列表；此处设为 按 project 且 调用 isinstance（saved, dict） 得到的结果 选择两个候选值之一。
    items = saved.get(project) if project and isinstance(saved, dict) else None
    # 将 按 调用 isinstance（items, list） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


# save_scripts：保存scripts；封装文件与 Git 工作台中的这一处理环节。
# 参数 project：当前项目。
# 参数 items：待处理条目列表。
def save_scripts(project: str, items: Any) -> list[dict]:
    # require：执行require，传入 调用 isinstance（items, list） 得到的结果 且 计算长度（items） 不大于 30, 文本 'Save …。
    require(isinstance(items, list) and len(items) <= 30, "Save up to 30 scripts.")
    # clean：清理；此处设为 空列表。
    clean = []
    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 item：当前条目。
    for item in items:
        # require：执行require，传入 调用 isinstance（item, dict） 得到的结果, 文本 'Invalid script.'。
        require(isinstance(item, dict), "Invalid script.")
        # name：当前名称；此处设为 移除首尾指定字符：str(item.get('name') or '')。
        # command：要执行的命令；此处设为 移除首尾指定字符：str(item.get('command') or '')。
        name, command = str(item.get("name") or "").strip(), str(item.get("command") or "").strip()
        # require：执行require，传入 name 且 command 且 计算长度（name） 不大于 60 且 计算长度（command） 不大于 4000 且 文本…。
        require(name and command and len(name) <= 60 and len(command) <= 4000 and "\n" not in command,
                "Each script needs a name (up to 60 characters) and one command line.")
        # clean.append：追加到集合，留给后续步骤处理。
        clean.append({"name": name, "command": command, "setup": bool(item.get("setup"))})
    # saved：已保存；此处设为 从 session.load_settings() 读取键 文本 'project_scripts'，缺失时得到 None。
    saved = session.load_settings().get("project_scripts")
    # 更新 saved，采用 按 调用 isinstance（saved, dict） 得到的结果 选择两个候选值之一。
    saved = dict(saved) if isinstance(saved, dict) else {}
    # 分支条件：clean。
    if clean:
        # 更新 saved[project]，写入 clean。
        saved[project] = clean
    else:
        # saved.pop：取出并移除已处理的成员。
        saved.pop(project, None)
    # session.save_setting：执行保存设置项，传入 文本 'project_scripts', saved。
    session.save_setting("project_scripts", saved)
    # 将 clean 返回给调用方；本函数到此结束。
    return clean


# ADVANCED：advanced常量，集中定义以保持各处使用一致；此处设为 包含 21 项的集合。
ADVANCED = {"provider", "model", "api_base", "api_key_env", "auth", "reasoning_effort", "gateway",
            "request_extra", "bash_timeout_s", "retry_budget_s", "shell_environment_policy", "request_max_retries",
            "stream_max_retries", "unbounded_connection_retries", "stream_idle_timeout_ms", "compaction",
            "context_window", "max_output_tokens", "image_max_bytes", "model_options", "service_tier"}


# validate_advanced：校验advanced；封装文件与 Git 工作台中的这一处理环节。
# 参数 values：值集合。
def validate_advanced(values: dict) -> None:
    # 遍历 调用 values.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    # 循环变量 value：当前待处理的值。
    for key, value in values.items():
        # 分支条件：value 是同一对象 空值 None。
        if value is None:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：key 等于 文本 'compaction'。
        if key == "compaction":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.runtime.compaction import validate
            # validate：执行校验，传入 value。
            validate(value)
        # 分支条件：key 等于 文本 'api_base'。
        elif key == "api_base":
            # endpoint：执行端点，传入 value。
            endpoint(value)
        # 分支条件：key 等于 文本 'gateway'。
        elif key == "gateway":
            # require：执行require，传入 调用 isinstance（value, dict） 得到的结果 且 构造去重集合（value） 不大于 包含 4 项的集合, …。
            require(isinstance(value, dict)
                    and set(value) <= {"api_base", "api_key_env", "accounts", "anthropic_api_base"},
                    "Gateway uses api_base, api_key_env, accounts and optional anthropic_api_base.")
            # endpoint：执行端点，传入 从 value 读取键 文本 'api_base'，缺失时得到 None。
            endpoint(value.get("api_base"))
            # 分支条件：文本 'anthropic_api_base' 属于 value。
            if "anthropic_api_base" in value:
                # endpoint：执行端点，传入 value 中 文本 'anthropic_api_base' 对应的部分。
                endpoint(value["anthropic_api_base"])
            # accounts：账户集合；此处设为 从 value 读取键 文本 'accounts'，缺失时用 空字典。
            accounts = value.get("accounts", {})
            # require：执行require，传入 调用 isinstance（accounts, dict） 得到的结果 且 计算长度（accounts） 不大于 100 且 调…。
            # 推导式变量 k：从 accounts.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 accounts.items() 逐项取得；仅在本推导式中使用。
            require(isinstance(accounts, dict) and len(accounts) <= 100
                    and all(isinstance(k, str) and isinstance(v, str) for k, v in accounts.items()),
                    "Gateway accounts must map model prefixes to account names.")
            # key_env：键环境；此处设为 从 value 读取键 文本 'api_key_env'，缺失时用 文本 'OPENAI_API_KEY'。
            key_env = value.get("api_key_env", "OPENAI_API_KEY")
            # require：执行require，传入 调用 isinstance（key_env, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z_…。
            require(isinstance(key_env, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env),
                    "Choose the environment variable containing the gateway key.")
        # 分支条件：key 等于 文本 'provider'。
        elif key == "provider":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.runtime import providers
            # require：执行require，传入 value 属于 providers.PROVIDERS, 文本 'Unknown provider.'。
            require(value in providers.PROVIDERS, "Unknown provider.")
        # 分支条件：key 等于 文本 'auth'。
        elif key == "auth":
            # require：执行require，传入 value 属于 包含 5 项的元组, 文本 'Unknown authentication method.'。
            require(value in ("auto", "chatgpt", "api_key", "google", "none"), "Unknown authentication method.")
        # 分支条件：key 等于 文本 'api_key_env'。
        elif key == "api_key_env":
            # require：执行require，传入 调用 isinstance（value, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z_][…。
            require(isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value),
                    "Choose the environment variable containing the API key.")
        # 分支条件：key 等于 文本 'service_tier'。
        elif key == "service_tier":
            # require：执行require，传入 调用 isinstance（value, str） 得到的结果 且 0 小于 计算长度（value），且 不大于 100 且 调…。
            # 推导式变量 c：从 value 逐项取得；仅在本推导式中使用。
            require(isinstance(value, str) and 0 < len(value) <= 100 and not any(c.isspace() for c in value),
                    "Service tier must be a nonempty name, or null to leave it unspecified.")
        # 分支条件：key 属于 包含 2 项的元组。
        elif key in ("context_window", "max_output_tokens"):
            # require：执行require，传入 调用 type（value） 得到的结果 是同一对象 int 且 1 不大于 value，且 不大于 100000000, 按变…。
            require(type(value) is int and 1 <= value <= 100_000_000, f"Invalid {key} token limit.")
        # 分支条件：key 等于 文本 'image_max_bytes'。
        elif key == "image_max_bytes":
            # require：执行require，传入 调用 type（value） 得到的结果 是同一对象 int 且 attachments.OUTPUT_MIN 不大于 valu…。
            require(type(value) is int and attachments.OUTPUT_MIN <= value <= attachments.OUTPUT_MAX,
                    "Invalid image byte limit.")
        # 分支条件：key 等于 文本 'model_options'。
        elif key == "model_options":
            # require：执行require，传入 调用 isinstance（value, dict） 得到的结果 且 计算长度（value） 不大于 200, 文本 'Mode…。
            require(isinstance(value, dict) and len(value) <= 200, "Model options must be an object of model IDs.")
            # allowed：允许；此处设为 包含 6 项的集合。
            allowed = {"context_window", "max_output_tokens", "image_max_bytes", "reasoning_effort",
                       "request_extra", "service_tier"}
            # 遍历 调用 value.items 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 model：模型标识。
            # 循环变量 options：选项集合。
            for model, options in value.items():
                # require：执行require，传入 调用 isinstance（model, str） 得到的结果 且 0 小于 计算长度（model），且 不大于 1000 且 …。
                require(isinstance(model, str) and 0 < len(model) <= 1000 and isinstance(options, dict)
                        and set(options) <= allowed, "Invalid model options.")
                # validate_advanced：执行校验advanced，传入 options。
                validate_advanced(options)
        # 分支条件：key 属于 包含 2 项的元组。
        elif key in ("request_extra", "shell_environment_policy"):
            # require：执行require，传入 调用 isinstance（value, dict） 得到的结果, 按变量插值得到的文本。
            require(isinstance(value, dict), f"{key} must be a JSON object.")
        # 分支条件：key 属于 包含 2 项的元组。
        elif key in ("bash_timeout_s", "retry_budget_s"):
            # require：执行require，传入 调用 type（value） 得到的结果 属于 包含 2 项的元组 且 1 不大于 value，且 不大于 86400, 按变量…。
            require(type(value) in (int, float) and 1 <= value <= 86400, f"{key} must be 1–86400 seconds.")
        # 分支条件：key 属于 包含 2 项的元组。
        elif key in ("request_max_retries", "stream_max_retries"):
            # require：执行require，传入 调用 type（value） 得到的结果 是同一对象 int 且 0 不大于 value，且 不大于 100, 按变量插值得到的…。
            require(type(value) is int and 0 <= value <= 100, f"{key} must be 0–100 retries.")
        # 分支条件：key 等于 文本 'stream_idle_timeout_ms'。
        elif key == "stream_idle_timeout_ms":
            # require：执行require，传入 调用 type（value） 得到的结果 是同一对象 int 且 1 不大于 value，且 不大于 86400000, 按变量…。
            require(type(value) is int and 1 <= value <= 86400000, f"{key} must be 1–86400000 milliseconds.")
        # 分支条件：key 等于 文本 'unbounded_connection_retries'。
        elif key == "unbounded_connection_retries":
            # require：执行require，传入 调用 type（value） 得到的结果 是同一对象 bool, 按变量插值得到的文本。
            require(type(value) is bool, f"{key} must be true or false.")
        else:
            # require：执行require，传入 调用 isinstance（value, str） 得到的结果 且 计算长度（value） 不大于 1000, 按变量插值得到的…。
            require(isinstance(value, str) and len(value) <= 1000, f"Invalid {key}.")


# locked：加锁；封装文件与 Git 工作台中的这一处理环节。
# 参数 path：文件或资源路径。
def locked(path: Path) -> bool:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import fcntl
        # 进入受管理区域：调用 (path / '.state' / 'session.lock').open（文本 'r'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 stream：流式连接。
        with (path / ".state" / "session.lock").open("r") as stream:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # fcntl.flock：执行flock，传入 stream, 由 fcntl.LOCK_SH | fcntl.LOCK_NB 计算得到的值。
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                # fcntl.flock：执行flock，传入 stream, fcntl.LOCK_UN。
                fcntl.flock(stream, fcntl.LOCK_UN)
            # 捕获 BlockingIOError，在此执行对应的处理策略。
            except BlockingIOError:
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True
    # 捕获 (ImportError, OSError)，在此执行对应的处理策略。
    except (ImportError, OSError):
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # 将 假值 False 返回给调用方；本函数到此结束。
    return False


# Workbench：人侧工作台：处理文件、Git、终端和设置，不增加模型工具。
class Workbench:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 hub：管理本机多个会话控制器的对象。
    def __init__(self, hub: Any) -> None:
        # self.hub：管理本机多个会话控制器的对象；此处设为 hub。
        self.hub = hub
        # auth.home().mkdir：创建所需目录。
        auth.home().mkdir(parents=True, exist_ok=True, mode=0o700)
        # self.started：开始时间；此处设为 读取当前时间戳：time。
        self.started = time.time()
        # self.terminals：terminals；此处设为 空字典。
        self.terminals: dict[str, Terminal] = {}
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()

    # context：上下文；封装文件与 Git 工作台中的这一处理环节。
    # 参数 data：本次读写的数据。
    def context(self, data: dict) -> tuple[Any, Path]:
        # sid：会话编号；此处设为 从 data 读取键 文本 'session'，缺失时得到 None。
        sid = data.get("session")
        # require：执行require，传入 调用 isinstance（sid, str） 得到的结果 且 sid, 文本 'Open or create a conver…。
        require(isinstance(sid, str) and sid, "Open or create a conversation first.", 409)
        # c：当前字符或组件；此处设为 调用 self.hub.controller（sid） 得到的结果。
        c = self.hub.controller(sid)
        # cwd：命令执行的工作目录；此处设为 解析实际路径：Path(c.agent.cfg.get('workdir') or c.cwd)。
        cwd = Path(c.agent.cfg.get("workdir") or c.cwd).resolve()
        # require：执行require，传入 调用 cwd.is_dir 得到的结果, 文本 'The working folder is missing. Restore……。
        require(cwd.is_dir(),
          "The working folder is missing. Restore it or start a conversation in another folder.", 409)
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return c, cwd

    # place：位置；封装文件与 Git 工作台中的这一处理环节。
    # 参数 data：本次读写的数据。
    def place(self, data: dict) -> tuple[Any, Path, str | None]:
        """A conversation's folder and project, or, before there is a conversation, a project of the sidebar."""
        # 分支条件：从 data 读取键 文本 'session'，缺失时得到 None。
        if data.get("session"):
            # c：当前字符或组件；此处设为 调用 self.context（data） 得到的结果。
            # cwd：命令执行的工作目录；此处设为 调用 self.context（data） 得到的结果。
            c, cwd = self.context(data)
            # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
            return c, cwd, session.project_path(session.info(c.dir))
        # raw：尚未解析或规范化的原始输入；此处设为 从 data 读取键 文本 'folder'，缺失时得到 None。
        raw = data.get("folder")
        # require：执行require，传入 调用 isinstance（raw, str） 得到的结果 且 raw, 文本 'Choose a project first.…。
        require(isinstance(raw, str) and raw, "Choose a project first.", 409)
        # folder：项目目录；此处设为 解析实际路径：Path(raw).expanduser()。
        folder = Path(raw).expanduser().resolve()
        # listed：已列出；此处设为 遍历并筛选后生成 str(Path(p['path']).resolve())。
        # 推导式变量 p：从 self.hub.projects(self.hub.cwd, limit=10 ** 6) 逐项取得；仅在本推导式中使用。
        listed = {str(Path(p["path"]).resolve()) for p in self.hub.projects(self.hub.cwd, limit=10**6)}
        # require：执行require，传入 转换成文本（folder） 属于 listed 且 调用 folder.is_dir 得到的结果, 文本 'That folde…。
        require(str(folder) in listed and folder.is_dir(), "That folder is not a project of the sidebar.", 404)
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return None, folder, str(folder)

    # idle_folder：空闲folder；封装文件与 Git 工作台中的这一处理环节。
    # 参数 cwd：命令执行的工作目录。
    # 参数 terminals：terminals。
    def idle_folder(self, cwd: Path, terminals: bool = False) -> None:
        # 分支条件：terminals。
        if terminals:
            # require：执行require，传入 调用 any（遍历并筛选后生成 Path(t.cwd) == cwd.resolve() and t.pro…） 得到的结果 不…。
            # 推导式变量 t：从 list(self.terminals.values()) 逐项取得；仅在本推导式中使用。
            require(not any(Path(t.cwd) == cwd.resolve() and t.process.poll() is None
                            for t in list(self.terminals.values())),
                    "Close terminals in this working folder before moving or removing it.", 409)
        # 遍历 构造列表（调用 self.hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 c：当前字符或组件。
        for c in list(self.hub.controllers.values()):
            # 分支条件：解析实际路径：Path(c.agent.cfg.get('workdir') or c.cwd) 等于 解析实际路径：cwd。
            if Path(c.agent.cfg.get("workdir") or c.cwd).resolve() == cwd.resolve():
                # c.idle：执行空闲，传入 。
                c.idle()
        # 遍历 调用 all_records 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 record：当前持久记录。
        for record in all_records():
            # 分支条件：解析实际路径：Path(record.get('cwd') or '/') 等于 解析实际路径：cwd。
            if Path(record.get("cwd") or "/").resolve() == cwd.resolve():
                # require：执行require，传入 调用 locked（record 中 'path' 对应的部分） 得到的结果 不成立, 文本 'A session is wor…。
                require(not locked(record["path"]), "A session is working in this folder.", 409)

    # get：获取；封装文件与 Git 工作台中的这一处理环节。
    # 参数 action：操作。
    # 参数 data：本次读写的数据。
    def get(self, action: str, data: dict) -> dict:
        # 分支条件：action 等于 文本 'connections'。
        if action == "connections":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import connections
            # 将 调用 connections.overview 得到的结果 返回给调用方；本函数到此结束。
            return connections.overview()
        # 分支条件：action 等于 文本 'state'。
        if action == "state":
            # 将 调用 workbench_state.read 得到的结果 返回给调用方；本函数到此结束。
            return workbench_state.read()
        # 分支条件：action 等于 文本 'health'。
        if action == "health":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"version": __version__, "pid": os.getpid(), "started": self.started,
                    "busy": self.hub.busy(), "build": self.hub.build, "home": str(auth.home()),
                    "git": bool(shutil.which("git")), "disk_free": shutil.disk_usage(auth.home()).free,
                    "ui_bytes": workbench_state.size(), "terminals": len(self.terminals),
                    "config_ok": self.config_problem() is None, "config_error": self.config_problem()}
        # 分支条件：action 等于 文本 'trash'。
        if action == "trash":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            # 推导式变量 s：从 all_records(True) 逐项取得；仅在本推导式中使用。
            return {"items": [{"id": s["id"], "title": s.get("title"), "cwd": s.get("cwd"),
                               "updated": s.get("updated")} for s in all_records(True)]}
        # 分支条件：action 等于 文本 'workspaces'。
        if action == "workspaces":
            # records：持久记录集合；此处设为 由 all_records() + all_records(True) 计算得到的值。
            records = all_records() + all_records(True)
            # rows：行记录或屏幕行数；此处设为 空列表。
            rows = []
            # 遍历 排序后生成新列表（调用 (auth.home() / 'workspaces').glob（文本 '*'） 得到…）；逐项处理以保留条目之间的对应关系。
            # 循环变量 path：文件或资源路径。
            for path in sorted((auth.home() / "workspaces").glob("*")):
                # 分支条件：调用 path.is_dir 得到的结果 不成立 或 调用 path.is_symlink 得到的结果。
                if not path.is_dir() or path.is_symlink():
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # size：当前大小；此处设为 调用 inventory（path） 得到的结果。
                # count：已处理数量；此处设为 调用 inventory（path） 得到的结果。
                # cut：截断或切分位置；此处设为 调用 inventory（path） 得到的结果。
                size, count, cut = inventory(path)
                # owners：owners；此处设为 遍历并筛选后生成 {'id': s['id'], 'title': s.get('title'), 'trash…。
                # 推导式变量 s：从 records 逐项取得；仅在本推导式中使用。
                owners = [{"id": s["id"], "title": s.get("title"), "trash": s["trash"]} for s in records
                          if Path(s.get("cwd") or "/").resolve() == path.resolve()]
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append({"id": path.name, "path": str(path), "bytes": size, "files": count,
                             "partial": cut, "owners": owners})
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"items": rows, "free": shutil.disk_usage(auth.home()).free}
        # 分支条件：action 属于 包含 2 项的元组。
        if action in ("usage", "tasks"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import ui                 # here, not at the top: ui is heavy and imports half the package
            # 更新 rows，采用 空列表。
            rows = []
            # seen：已经遇到的标识集合；此处设为 解析 JSON 文本：json（从 workbench_state.read() 读取键 文本 'freehand.seen'…）。
            seen = json.loads(workbench_state.read().get("freehand.seen", "{}"))
            # 遍历 调用 self.hub.listed_sessions 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 s：当前字符串或状态对象。
            for s in self.hub.listed_sessions():
                # row：当前行；此处设为 调用 self.hub.row（s） 得到的结果。
                row = self.hub.row(s)
                # meta：会话统计与状态元数据；此处设为 从 s 读取键 文本 'meta'，缺失时得到 None 或 空字典。
                meta = s.get("meta") or {}
                # 更新 row['busy']，写入 row 中 文本 'busy' 对应的部分 或 调用 locked（s 中 'path' 对应的部分） 得到的结果。
                row["busy"] = row["busy"] or locked(s["path"])
                # ended：结束状态；此处设为 调用 read_json（由 s['path'] / '.state' / 'workbench.json' 计算得到的值） 得到的结果。
                ended = read_json(s["path"] / ".state" / "workbench.json")
                # outcome：outcome；此处设为 从 ended 读取键 文本 'outcome'，缺失时得到 None。
                outcome = ended.get("outcome")
                # state：当前状态；此处设为 outcome 或 从 meta 读取键 文本 'status'，缺失时用 文本 ''。
                state = outcome or meta.get("status", "")
                # 分支条件：row 中 'busy' 对应的部分 不成立 且 从 meta 读取键 'status'，缺失时得到 None 等于 文本 'running'。
                if not row["busy"] and meta.get("status") == "running":
                    # 更新 state，采用 文本 'interrupted'。
                    state = "interrupted"
                # config：配置对象；此处设为 调用 read_json（由 s['path'] / 'config.json' 计算得到的值） 得到的结果。
                config = read_json(s["path"] / "config.json")
                # service：服务；此处设为 调用 ui.service_text（config, 转换成文本（meta.get('auth') 或 ''）） 得到的结果。
                service = ui.service_text(config, str(meta.get("auth") or ""))
                # row.update：合并新字段或新成员。
                row.update({"updated": s["updated"], "cost": meta.get("cost_usd", 0),
                            "cost_known": meta.get("cost_known", True), "model": config.get("model", ""),
                            # a plan is not billed by the token: its cost is what the same use would cost by key
                            "service": service, "plan": service in ui.PLAN_SERVICES,
                            "input": meta.get("input_tokens", 0), "output": meta.get("output_tokens", 0),
                            "status": state, "seen": seen.get(s["id"], 0),
                            "summary": str(ended.get("summary") or "") if outcome == state else ""})
                # c：当前字符或组件；此处设为 从 self.hub.controllers 读取键 s 中 文本 'id' 对应的部分，缺失时得到 None。
                c = self.hub.controllers.get(s["id"])
                # 分支条件：row 中 文本 'busy' 对应的部分。
                if row["busy"]:                         # for Activity: since when, and what it is at now
                    # live：存活状态；此处设为 按 c 选择两个候选值之一 或 meta。
                    live = (c.agent.meta if c else None) or meta
                    # row.update：合并新字段或新成员。
                    row.update({"since": (c and (c.asked_at or c.elsewhere_since)) or s.get("asked") or s["updated"],
                                "doing": c.doing if c and c.busy else None,
                                "steps": live.get("model_calls", 0), "commands": live.get("bash_calls", 0)})
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append(row)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"items": rows,
              "note": "Local session estimates, not a provider bill or remaining subscription quota."}
        # 分支条件：action 等于 文本 'limits'。
        if action == "limits":
            # 更新 rows，采用 空列表。
            rows = []
            # 遍历 调用 self.hub.credentials 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 cred：cred。
            for cred in self.hub.credentials():      # a service nothing can report on has no row: none is made up
                # found：查询或匹配结果；此处设为 按 cred 中 文本 'present' 对应的部分 选择两个候选值之一。
                found = limits.read(cred["id"], data.get("fresh") == "1") if cred["present"] else None
                # 分支条件：found。
                if found:
                    # rows.append：追加到集合，留给后续步骤处理。
                    rows.append({"id": cred["id"], "name": cred["name"], **found})
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"items": rows}
        # 分支条件：action 等于 文本 'model-metadata'。
        if action == "model-metadata":
            # model：模型标识；此处设为 从 data 读取键 文本 'model'，缺失时用 文本 ''。
            model = data.get("model", "")
            # require：执行require，传入 调用 isinstance（model, str） 得到的结果 且 计算长度（model） 不大于 500, 文本 'Inval…。
            require(isinstance(model, str) and len(model) <= 500, "Invalid model ID.")
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"model": model, "metadata": session.model_metadata(model)}
        # 分支条件：action 等于 文本 'advanced'。
        if action == "advanced":
            # settings：用户设置；此处设为 调用 session.read_settings 得到的结果。
            settings = session.read_settings()
            # Arbitrary request bodies may contain credentials. Only the routing/knob allowlist is returned.
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            # 推导式变量 k：从 settings.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 settings.items() 逐项取得；仅在本推导式中使用。
            return {"values": {k: v for k, v in settings.items() if k in ADVANCED},
                    "defaults": {"models": session.DEFAULT_MODELS,
                                 "reasoning_effort": session.DEFAULT_CONFIG["reasoning_effort"]},
                    "providers": ["openai-responses", "openai-chat", "anthropic", "copilot"]}
        # 分支条件：action 等于 文本 'skills'。
        if action == "skills":
            # root：根目录或入口节点；此处设为 由 auth.home() / 'skills' 计算得到的值。
            root = auth.home() / "skills"
            # 更新 rows，采用 空列表。
            rows = []
            # 遍历 排序后生成新列表（调用 root.glob（文本 '*/SKILL.md'） 得到的结果）；逐项处理以保留条目之间的对应关系。
            for path in sorted(root.glob("*/SKILL.md")):
                # 分支条件：调用 path.is_symlink 得到的结果 或 调用 path.parent.is_symlink 得到的结果 或 path.stat().st_size 大于 1000000。
                if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > 1_000_000:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append({"name": path.parent.name, "text": path.read_text(encoding="utf-8"), "path": str(path)})
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"items": rows}
        # 分支条件：action 属于 包含 2 项的元组。
        if action in ("git-summary", "scripts"):
            # _：内部辅助操作；此处设为 调用 self.place（data） 得到的结果。
            # cwd：命令执行的工作目录；此处设为 调用 self.place（data） 得到的结果。
            # project：当前项目；此处设为 调用 self.place（data） 得到的结果。
            _, cwd, project = self.place(data)
            # 分支条件：action 等于 文本 'scripts'。
            if action == "scripts":
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"items": scripts(project), "project": project}
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import gitflow
            # 将 调用 gitflow.summary（cwd） 得到的结果 返回给调用方；本函数到此结束。
            return gitflow.summary(cwd, pr=data.get("pr") != "0")
        # 更新 c, cwd，采用 调用 self.context（data） 得到的结果。
        c, cwd = self.context(data)
        # 分支条件：action 等于 文本 'files'。
        if action == "files":
            # base：基准路径或基准状态；此处设为 按 从 data 读取键 'root'，缺失时得到 None 等于 文本 'session' 选择两个候选值之一。
            base = c.dir if data.get("root") == "session" else cwd
            # folder：项目目录；此处设为 调用 inside（base, 从 data 读取键 'path'，缺失时得到 None 或 文本 '.'） 得到的结果。
            folder = inside(base, data.get("path") or ".")
            # require：执行require，传入 调用 folder.is_dir 得到的结果, 文本 'Select a directory.'。
            require(folder.is_dir(), "Select a directory.")
            # 更新 rows，采用 空列表。
            rows = []
            # 遍历 排序后生成新列表（调用 folder.iterdir 得到的结果）；逐项处理以保留条目之间的对应关系。
            # 回调参数 p：当前路径或处理对象；调用匿名函数时才传入。
            for path in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                # 分支条件：计算长度（rows） 不小于 2000。
                if len(rows) >= 2000:
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 分支条件：path.name 等于 文本 '.git' 或 path.resolve() == base 或 base in path.resolve().parents 不成立。
                if path.name == ".git" or not (path.resolve() == base or base in path.resolve().parents):
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # stat：stat；此处设为 读取文件元数据：path。
                    stat = path.stat()
                    # rows.append：追加到集合，留给后续步骤处理。
                    rows.append({"name": path.name, "path": str(path), "directory": path.is_dir(),
                                 "bytes": stat.st_size, "modified": stat.st_mtime, "symlink": path.is_symlink()})
                # 捕获 OSError，在此执行对应的处理策略。
                except OSError:
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"root": str(base), "folder": str(folder), "items": rows, "cut": len(rows) == 2000}
        # 分支条件：action 等于 文本 'git'。
        if action == "git":
            # 将 调用 git_status（cwd） 得到的结果 返回给调用方；本函数到此结束。
            return git_status(cwd)
        # 分支条件：action 等于 文本 'git-commit'。
        if action == "git-commit":
            # revision：revision；此处设为 从 data 读取键 文本 'commit'，缺失时用 文本 ''。
            revision = data.get("commit", "")
            # require：执行require，传入 调用 isinstance（revision, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[a-fA-F…。
            require(isinstance(revision, str) and re.fullmatch(r"[a-fA-F0-9]{4,64}", revision), "Invalid commit ID.")
            # patch：待处理差异或补丁；此处设为 调用 read_git（调用 git_root（cwd） 得到的结果, 文本 'show'） 得到的结果。
            patch = read_git(git_root(cwd), "show", "--no-ext-diff", "--no-textconv", "--no-color", revision, "--")
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"patch": patch[:400_000], "cut": len(patch) > 400_000}
        # 分支条件：action 等于 文本 'git-diff'。
        if action == "git-diff":
            # 更新 root，采用 调用 git_root（cwd） 得到的结果。
            root = git_root(cwd)
            # 更新 path，采用 转换成文本（调用 inside(root, data.get('path') or '.', exists…）。
            path = str(inside(root, data.get("path") or ".", exists=False).relative_to(root))
            # staged：staged；此处设为 从 data 读取键 文本 'staged'，缺失时得到 None 等于 文本 '1'。
            staged = data.get("staged") == "1"
            # 分支条件：从 data 读取键 文本 'untracked'，缺失时得到 None 等于 文本 '1'。
            if data.get("untracked") == "1":
                # file：当前文件；此处设为 调用 inside（root, path） 得到的结果。
                file = inside(root, path)
                # require：执行require，传入 检查是否为普通文件：file 且 file.stat().st_size 不大于 1000000, 文本 'This file …。
                require(file.is_file() and file.stat().st_size <= 1_000_000,
                  "This file is too large to show as a diff.")
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 更新 patch，采用 拼接片段：'\n'（遍历并筛选后生成 '+' + line）。
                    # 推导式变量 line：从 file.read_text(encoding='utf-8').splitlines() 逐项取得；仅在本推导式中使用。
                    patch = "\n".join("+" + line for line in file.read_text(encoding="utf-8").splitlines())
                # 捕获 UnicodeError，在此执行对应的处理策略。
                except UnicodeError:
                    # 更新 patch，采用 文本 'Binary file. Open the file preview ins…。
                    patch = "Binary file. Open the file preview instead."
            else:
                # 更新 patch，采用 调用 read_git（root, 文本 'diff'） 得到的结果。
                patch = read_git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                                 "--ignore-submodules=dirty", *(["--cached"] if staged else []), "--", path)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"patch": patch[:400_000], "cut": len(patch) > 400_000, "path": path}
        # 分支条件：action 等于 文本 'terminals'。
        if action == "terminals":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            # 推导式变量 t：从 self.terminals.values() 逐项取得；仅在本推导式中使用。
            return {"items": [t.read(int(data.get("after") or 0)) for t in self.terminals.values()
                              if t.owner == c.dir.name and (not data.get("id") or data["id"] == t.id)]}
        # 分支条件：action 等于 文本 'csv'。
        if action == "csv":
            # 更新 path，采用 调用 inside（cwd, 从 data 读取键 文本 'path'，缺失时用 文本 ''） 得到的结果。
            path = inside(cwd, data.get("path", ""))
            # require：执行require，传入 检查是否为普通文件：path 且 path.stat().st_size 不大于 2000000, 文本 'CSV previe…。
            require(path.is_file() and path.stat().st_size <= 2_000_000, "CSV preview is limited to 2 MB.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # text：当前文本；此处设为 读取 UTF-8 等指定编码的文本：path。
                text = path.read_text(encoding="utf-8-sig")
            # 捕获 UnicodeError，在此执行对应的处理策略。
            except UnicodeError:
                # 抛出 调用 WorkbenchError（文本 'CSV must be UTF-8 encoded.'） 得到的结果，让上层按错误路径处理。
                raise WorkbenchError("CSV must be UTF-8 encoded.") from None
            # delimiter：delimiter；此处设为 按 转成小写便于比较：path.suffix 等于 文本 '.tsv' 选择两个候选值之一。
            delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
            # 更新 rows，采用 空列表。
            rows = []
            # 遍历 调用 csv.reader（调用 io.StringIO（text） 得到的结果） 得到的结果；逐项处理以保留条目之间的对应关系。
            for row in csv.reader(io.StringIO(text), delimiter=delimiter):
                # rows.append：追加到集合，留给后续步骤处理。
                rows.append(row[:100])
                # 分支条件：计算长度（rows） 大于 1000。
                if len(rows) > 1000:
                    # 结束当前循环，转到循环后面的处理。
                    break
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"rows": rows[:1000], "cut": len(rows) > 1000, "path": str(path)}
        # 抛出 调用 WorkbenchError（文本 'Not found.', 404） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError("Not found.", 404)

    # config_problem：配置问题；封装文件与 Git 工作台中的这一处理环节。
    @staticmethod
    def config_problem() -> str | None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # session.read_settings：执行读取设置，传入 。
            session.read_settings()
        # 捕获 session.SettingsError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except session.SettingsError as exc:
            # 将 转换成文本（exc） 返回给调用方；本函数到此结束。
            return str(exc)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # post：后置；封装文件与 Git 工作台中的这一处理环节。
    # 参数 action：操作。
    # 参数 data：本次读写的数据。
    def post(self, action: str, data: dict) -> dict:
        # 分支条件：action 属于 包含 6 项的元组。
        if action in ("state", "endpoint-key", "advanced", "connection", "connection-models", "limits-install"):
            # 将 调用 self._post（action, data） 得到的结果 返回给调用方；本函数到此结束。
            return self._post(action, data)
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 调用 self._post（action, data） 得到的结果 返回给调用方；本函数到此结束。
            return self._post(action, data)

    # _post：后置；封装文件与 Git 工作台中的这一处理环节。
    # 参数 action：操作。
    # 参数 data：本次读写的数据。
    def _post(self, action: str, data: dict) -> dict:
        # 分支条件：action 属于 包含 2 项的元组。
        if action in ("connection", "connection-models"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import connections
            # 分支条件：action 等于 文本 'connection-models'。
            if action == "connection-models":
                # 将 调用 connections.models（data, self.hub.cwd） 得到的结果 返回给调用方；本函数到此结束。
                return connections.models(data, self.hub.cwd)
            # 将 调用 connections.mutate（data） 得到的结果 返回给调用方；本函数到此结束。
            return connections.mutate(data)
        # 分支条件：action 等于 文本 'limits-install'。
        if action == "limits-install":           # minutes of npm: not under the lock the other actions share
            # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm th…。
            require(data.get("confirm") is True, "Confirm the installation first.")
            # 将 调用 limits.install（转换成文本（data.get('service') 或 ''）） 得到的结果 返回给调用方；本函数到此结束。
            return limits.install(str(data.get("service") or ""))
        # 分支条件：action 等于 文本 'state'。
        if action == "state":
            # 将 调用 workbench_state.patch（从 data 读取键 文本 'changes'，缺失时得到 None, 从 data 读取键 …） 得到的结果 返回给调用方；本函数到此结束。
            return workbench_state.patch(data.get("changes"), data.get("client", ""), data.get("seq", 0))
        # 分支条件：action 等于 文本 'restore'。
        if action == "restore":
            # name：当前名称；此处设为 从 data 读取键 文本 'id'，缺失时得到 None。
            name = data.get("id")
            # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z0-9_…。
            require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", name), "Invalid trash entry.")
            # source：原始来源；此处设为 调用 inside（由 auth.home() / 'trash' 计算得到的值, name） 得到的结果。
            source = inside(auth.home() / "trash", name)
            # require：执行require，传入 调用 source.is_dir 得到的结果 且 检查是否为普通文件：source / 'session.json', 文本 '…。
            require(source.is_dir() and (source / "session.json").is_file(), "Not a session.")
            # target：目标位置或对象；此处设为 由 session.sessions_dir() / name 计算得到的值。
            target = session.sessions_dir() / name
            # require：执行require，传入 检查路径是否存在：target 不成立, 文本 'A session already has this name; nothi……。
            require(not target.exists(), "A session already has this name; nothing was overwritten.", 409)
            # shutil.move：执行move，传入 转换成文本（source）, 转换成文本（target）。
            shutil.move(str(source), str(target))
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"id": name}
        # 分支条件：action 等于 文本 'cleanup'。
        if action == "cleanup":
            # root：根目录或入口节点；此处设为 由 auth.home() / 'workspaces' 计算得到的值。
            root = auth.home() / "workspaces"
            # path：文件或资源路径；此处设为 调用 inside（root, 从 data 读取键 文本 'id'，缺失时用 文本 ''） 得到的结果。
            path = inside(root, data.get("id", ""))
            # require：执行require，传入 path.parent 等于 解析实际路径：root 且 调用 path.is_dir 得到的结果, 文本 'Select a …。
            require(path.parent == root.resolve() and path.is_dir(), "Select a workspace.")
            # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 等于 path.name, 文本 'Type the wo…。
            require(data.get("confirm") == path.name, "Type the workspace ID to confirm removal.")
            # refs：refs；此处设为 遍历并筛选后生成 s。
            # 推导式变量 s：从 all_records() + all_records(True) 逐项取得；仅在本推导式中使用。
            refs = [s for s in all_records() + all_records(True)
                    if Path(s.get("cwd") or "/").resolve() == path.resolve()]
            # require：执行require，传入 refs 不成立, 文本 'This workspace is still owned by sessi…, 409。
            require(not refs,
              "This workspace is still owned by sessions (including Trash). Restore or remove them first.",
                    409)
            # self.idle_folder：执行空闲folder，传入 path。
            self.idle_folder(path, terminals=True)
            # By its own name under the folder, not the resolved path: a link there is removed, never followed.
            # safepath.remove：执行移除，传入 root, 由 root / path.name 计算得到的值。
            safepath.remove(root, root / path.name)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'purge'。
        if action == "purge":
            # 更新 name，采用 从 data 读取键 文本 'id'，缺失时得到 None。
            name = data.get("id")
            # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z0-9_…。
            require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", name), "Invalid trash entry.")
            # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 等于 name, 文本 'Type the session…。
            require(data.get("confirm") == name, "Type the session ID to permanently delete it.")
            # 更新 path，采用 调用 inside（由 auth.home() / 'trash' 计算得到的值, name） 得到的结果。
            path = inside(auth.home() / "trash", name)
            # require：执行require，传入 检查是否为普通文件：path / 'session.json', 文本 'Not a session.'。
            require((path / "session.json").is_file(), "Not a session.")
            # trash：移入回收站；此处设为 由 auth.home() / 'trash' 计算得到的值。
            trash = auth.home() / "trash"
            # require：执行require，传入 调用 (trash / name).is_symlink 得到的结果 不成立, 文本 'Not a session.'。
            require(not (trash / name).is_symlink(), "Not a session.")
            # safepath.remove：执行移除，传入 trash, 由 trash / name 计算得到的值。
            safepath.remove(trash, trash / name)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'endpoint-key'。
        if action == "endpoint-key":
            # key：查找键；此处设为 从 data 读取键 文本 'key'，缺失时得到 None。
            name, key = data.get("name"), data.get("key")
            # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Z_][A-Z0…。
            require(isinstance(name, str) and re.fullmatch(r"[A-Z_][A-Z0-9_]{0,100}", name),
                    "Use an uppercase environment-variable name, such as CUSTOM_API_KEY.")
            # require：执行require，传入 key 是同一对象 空值 None 或 （调用 isinstance（key, str） 得到的结果 且 0 小于 len(ke…。
            require(key is None or isinstance(key, str) and 0 < len(key.strip()) <= 20000, "Invalid API key.")
            # auth.Store().set_api_key：执行设置API键，传入 name, 按 key 选择两个候选值之一。
            auth.Store().set_api_key(name, key.strip() if key else None)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'advanced'。
        if action == "advanced":
            # values：值集合；此处设为 从 data 读取键 文本 'values'，缺失时得到 None。
            values = data.get("values")
            # require：执行require，传入 调用 isinstance（values, dict） 得到的结果 且 由 set(values) - ADVANCED 计算得…。
            require(isinstance(values, dict) and not (set(values) - ADVANCED), "Unknown advanced setting.")
            # require：执行require，传入 计算长度（序列化为 JSON 文本：json（values）） 不大于 100000, 文本 'Settings are too…。
            require(len(json.dumps(values)) <= 100_000, "Settings are too large.")
            # validate_advanced：执行校验advanced，传入 values。
            validate_advanced(values)
            # 进入受管理区域：调用 session._settings_lock 得到的结果；退出时由上下文管理器收尾。
            with session._settings_lock():
                # settings：用户设置；此处设为 调用 session.read_settings 得到的结果。
                settings = session.read_settings()
                # 遍历 调用 values.items 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 value：当前待处理的值。
                for key, value in values.items():
                    # 分支条件：value 是同一对象 空值 None。
                    if value is None:
                        # settings.pop：取出并移除已处理的成员。
                        settings.pop(key, None)
                    else:
                        # 更新 settings[key]，写入 value。
                        settings[key] = value
                # session.sync_connection：执行sync连接，传入 settings。
                session.sync_connection(settings)
                # session.write_settings：执行写入设置，传入 settings。
                session.write_settings(settings)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'skill'。
        if action == "skill":
            # 更新 name，采用 从 data 读取键 文本 'name'，缺失时用 文本 ''。
            name = data.get("name", "")
            # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z0-9]…。
            require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", name),
                    "Use letters, numbers, dots, underscores or dashes for the skill name.")
            # 更新 root，采用 由 auth.home() / 'skills' 计算得到的值。
            root = auth.home() / "skills"
            # 更新 path，采用 调用 inside（root, name） 得到的结果。
            path = inside(root, name, exists=False)
            # require：执行require，传入 path.parent 等于 解析实际路径：root 且 调用 path.is_symlink 得到的结果 不成立, 文本 'I…。
            require(path.parent == root.resolve() and not path.is_symlink(), "Invalid skill folder.")
            # 更新 target，采用 由 path / 'SKILL.md' 计算得到的值。
            target = path / "SKILL.md"
            # require：执行require，传入 调用 target.is_symlink 得到的结果 不成立, 文本 'A linked skill cannot be edi…。
            require(not target.is_symlink(), "A linked skill cannot be edited here.")
            # 分支条件：从 data 读取键 文本 'remove'，缺失时得到 None。
            if data.get("remove"):
                # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm re…。
                require(data.get("confirm") is True, "Confirm removal.")
                # target.unlink：移除指定文件。
                target.unlink()
            else:
                # text：当前文本；此处设为 从 data 读取键 文本 'text'，缺失时得到 None。
                text = data.get("text")
                # require：执行require，传入 调用 isinstance（text, str） 得到的结果 且 0 小于 计算长度（text.encode()），且 不大于 …。
                require(isinstance(text, str) and 0 < len(text.encode()) <= 1_000_000,
                  "Skill text is empty or too large.")
                # require：执行require，传入 检查路径是否存在：target 不成立 或 从 data 读取键 'replace'，缺失时得到 None 是同一对象 真值 T…。
                require(not target.exists() or data.get("replace") is True,
                  "This skill exists. Confirm replacement.", 409)
                # path.mkdir：创建所需目录。
                path.mkdir(parents=True, exist_ok=True)
                # temp：temp；此处设为 由 path / '.SKILL.md.tmp' 计算得到的值。
                temp = path / ".SKILL.md.tmp"
                # temp.write_text：将文本保存到磁盘。
                temp.write_text(text, encoding="utf-8")
                # os.replace：执行替换，传入 temp, target。
                os.replace(temp, target)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'repair-config'。
        if action == "repair-config":
            # require：执行require，传入 从 data 读取键 'confirm'，缺失时得到 None 是同一对象 真值 True 且 调用 self.config_p…。
            require(data.get("confirm") is True and self.config_problem(), "Only an invalid config can be reset here.")
            # 更新 path，采用 调用 session.settings_path 得到的结果。
            path = session.settings_path()
            # backup：backup；此处设为 调用 path.with_name（按变量插值得到的文本） 得到的结果。
            backup = path.with_name(f"config.recovery-{time.time_ns()}.json")
            # path.rename：执行rename，传入 backup。
            path.rename(backup)
            # session.write_settings：执行写入设置，传入 空字典。
            session.write_settings({})
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"backup": str(backup)}
        # 分支条件：action 等于 文本 'scripts'。
        if action == "scripts":
            # _：内部辅助操作；此处设为 调用 self.place（data） 得到的结果。
            # project：当前项目；此处设为 调用 self.place（data） 得到的结果。
            _, _, project = self.place(data)
            # require：执行require，传入 project, 文本 'Project scripts belong to a project; t…, 409。
            require(project, "Project scripts belong to a project; this conversation has none.", 409)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"items": save_scripts(project, data.get("items"))}
        # c：当前字符或组件；此处设为 调用 self.context（data） 得到的结果。
        # cwd：命令执行的工作目录；此处设为 调用 self.context（data） 得到的结果。
        c, cwd = self.context(data)
        # 分支条件：action 等于 文本 'terminal'。
        if action == "terminal":
            # operation：操作；此处设为 从 data 读取键 文本 'action'，缺失时得到 None。
            operation = data.get("action")
            # 分支条件：operation 等于 文本 'start'。
            if operation == "start":
                # require：执行require，传入 计算长度（self.terminals） 小于 12, 文本 'Close a terminal before opening …。
                require(len(self.terminals) < 12,
                        "Close a terminal before opening another (maximum 12).", 409)
                # command：要执行的命令；此处设为 从 data 读取键 文本 'command'，缺失时得到 None。
                command, name = data.get("command"), data.get("name")
                # require：执行require，传入 command 是同一对象 空值 None 或 （调用 isinstance（command, str） 得到的结果 且 len…。
                require(command is None or (isinstance(command, str) and len(command) <= 4000),
                        "A script is one command line of up to 4000 characters.")
                # term：终端；此处设为 调用 Terminal（cwd, c.dir.name） 得到的结果。
                term = Terminal(cwd, c.dir.name)
                # 更新 term.name，写入 按 调用 isinstance（name, str） 得到的结果 选择两个候选值之一。
                term.name = str(name)[:60] if isinstance(name, str) else ""
                # 更新 self.terminals[term.id]，写入 term。
                self.terminals[term.id] = term
                # 分支条件：command。
                if command:
                    # term.write：把内容写到目标流。
                    term.write(command.strip() + "\r")
                # 将 调用 term.read 得到的结果 返回给调用方；本函数到此结束。
                return term.read()
            # 更新 term，采用 从 self.terminals 读取键 从 data 读取键 文本 'id'，缺失时得到 None，缺失时得到 None。
            term = self.terminals.get(data.get("id"))
            # require：执行require，传入 term 且 term.owner 等于 c.dir.name, 文本 'No such terminal in this se…。
            require(term and term.owner == c.dir.name, "No such terminal in this session.", 404)
            # 分支条件：operation 等于 文本 'input'。
            if operation == "input":
                # require：执行require，传入 调用 isinstance（从 data 读取键 文本 'text'，缺失时得到 None, str） 得到的结果, 文本 'T…。
                require(isinstance(data.get("text"), str), "Terminal input must be text.")
                # term.write：把内容写到目标流。
                term.write(data["text"])
            # 分支条件：operation 等于 文本 'resize'。
            elif operation == "resize":
                # term.resize：执行resize，传入 转换成整数（从 data 读取键 文本 'rows'，缺失时用 30）, 转换成整数（从 data 读取键 文本 'cols'，…。
                term.resize(int(data.get("rows", 30)), int(data.get("cols", 100)))
            # 分支条件：operation 等于 文本 'close'。
            elif operation == "close":
                # term.close：关闭资源，释放连接或文件句柄。
                term.close()
                # self.terminals.pop：取出并移除已处理的成员。
                self.terminals.pop(term.id)
            else:
                # 抛出 调用 WorkbenchError（文本 'Unknown terminal operation.'） 得到的结果，让上层按错误路径处理。
                raise WorkbenchError("Unknown terminal operation.")
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'open-folder'。
        if action == "open-folder":
            # run：执行运行，传入 cwd, 按 sys.platform 等于 文本 'darwin' 选择两个候选值之一。
            run(cwd, ["/usr/bin/open", str(cwd)] if sys.platform == "darwin" else ["xdg-open", str(cwd)])
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 等于 文本 'editor'。
        if action == "editor":
            # editor：编辑器；此处设为 从 data 读取键 文本 'editor'，缺失时得到 None 或 文本 'code'。
            editor = data.get("editor") or "code"
            # require：执行require，传入 editor 属于 包含 4 项的元组, 文本 'Choose a supported editor.'。
            require(editor in ("code", "cursor", "windsurf", "zed"), "Choose a supported editor.")
            # 更新 target，采用 调用 inside（cwd, 从 data 读取键 'path'，缺失时得到 None 或 文本 '.'） 得到的结果。
            target = inside(cwd, data.get("path") or ".")
            # line：当前一行文本；此处设为 转换成整数（从 data 读取键 'line'，缺失时得到 None 或 1）。
            line = int(data.get("line") or 1)
            # args：解析后的参数；此处设为 包含 2 项的列表。
            args = [editor, str(target)]
            # 分支条件：检查是否为普通文件：target 且 editor 不等于 文本 'zed'。
            if target.is_file() and editor != "zed":
                # 更新 args，采用 包含 3 项的列表。
                args = [editor, "--goto", f"{target}:{max(1, line)}"]
            # run：执行运行，传入 cwd, args。
            run(cwd, args)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"ok": True}
        # 分支条件：action 属于 包含 2 项的元组。
        if action in ("save-as", "promote"):
            # self.idle_folder：执行空闲folder，传入 cwd。
            self.idle_folder(cwd)
            # 更新 source，采用 调用 inside（cwd, 从 data 读取键 'path'，缺失时得到 None 或 文本 '.'） 得到的结果。
            source = inside(cwd, data.get("path") or ".")
            # raw：尚未解析或规范化的原始输入；此处设为 从 data 读取键 文本 'destination'，缺失时得到 None。
            raw = data.get("destination")
            # require：执行require，传入 调用 isinstance（raw, str） 得到的结果 且 调用 raw.startswith（包含 2 项的元组） 得到的…。
            require(isinstance(raw, str) and raw.startswith(("/", "~")), "Choose an absolute destination path.")
            # 更新 target，采用 解析实际路径：Path(raw).expanduser()。
            target = Path(raw).expanduser().resolve()
            # require：执行require，传入 检查路径是否存在：target 不成立, 文本 'The destination already exists. Choose……。
            require(not target.exists(),
              "The destination already exists. Choose a new name; nothing was overwritten.", 409)
            # require：执行require，传入 调用 target.parent.is_dir 得到的结果, 文本 "The destination's parent fold…。
            require(target.parent.is_dir(), "The destination's parent folder does not exist.")
            # require：执行require，传入 target 不等于 source 且 source 不属于 target.parents, 文本 'Choose a dest…。
            require(target != source and source not in target.parents, "Choose a destination outside the source.")
            # 分支条件：action 等于 文本 'promote'。
            if action == "promote":
                # require：执行require，传入 调用 session.project_path（调用 session.info（c.dir） 得到的结果） 得到的结果 是同一对…。
                require(session.project_path(session.info(c.dir)) is None,
                  "Only No project workspaces can be moved here.")
                # require：执行require，传入 source 等于 cwd, 文本 'Move the whole workspace, not a subdir…。
                require(source == cwd, "Move the whole workspace, not a subdirectory.")
            # 分支条件：action 等于 文本 'promote' 且 从 data 读取键 文本 'move'，缺失时得到 None。
            if action == "promote" and data.get("move"):
                # self.idle_folder：执行空闲folder，传入 cwd。
                self.idle_folder(cwd, terminals=True)
                # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm mo…。
                require(data.get("confirm") is True, "Confirm moving the files; the old conversation stays in place.")
                # 更新 refs，采用 遍历并筛选后生成 s。
                # 推导式变量 s：从 all_records() + all_records(True) 逐项取得；仅在本推导式中使用。
                refs = [s for s in all_records() + all_records(True)
                        if Path(s.get("cwd") or "/").resolve() == cwd]
                # require：执行require，传入 计算长度（refs） 等于 1, 文本 'This workspace is shared with another …, 409。
                require(len(refs) == 1, "This workspace is shared with another conversation or Trash entry. "
                        "Copy it instead, so the other conversation keeps its files.", 409)
                # require：执行require，传入 检查是否为普通文件：cwd / '.git' 不成立, 文本 'This is a linked worktree. Manag…。
                require(not (cwd / ".git").is_file(), "This is a linked worktree. Manage its location in Git instead.")
                # shutil.move：执行move，传入 转换成文本（cwd）, 转换成文本（target）。
                shutil.move(str(cwd), str(target))
                # cwd.mkdir：创建所需目录。
                cwd.mkdir(parents=True, exist_ok=True)
                # self.hub.list_project：执行列表项目，传入 转换成文本（target）, 真值 True。
                self.hub.list_project(str(target), True)
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"path": str(target), "needs_trust": True, "original_kept": False}
            # Never follow links out of the selected tree while exporting an artifact.
            # 分支条件：调用 source.is_dir 得到的结果。
            if source.is_dir():
                # shutil.copytree：执行copytree，传入 source, target。
                shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            else:
                # shutil.copy2：执行copy2，传入 source, target。
                shutil.copy2(source, target)
            # 分支条件：action 等于 文本 'promote'。
            if action == "promote":
                # Preserve the old working directory/context. The new project gets a fresh conversation.
                # self.hub.list_project：执行列表项目，传入 转换成文本（target）, 真值 True。
                self.hub.list_project(str(target), True)
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"path": str(target), "needs_trust": True, "original_kept": True}
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"path": str(target)}
        # 分支条件：action 等于 文本 'git'。
        if action == "git":
            # self.idle_folder：执行空闲folder，传入 cwd。
            self.idle_folder(cwd)
            # 更新 root，采用 调用 git_root（cwd） 得到的结果。
            root = git_root(cwd)
            # 更新 operation，采用 从 data 读取键 文本 'action'，缺失时得到 None。
            operation = data.get("action")
            # paths：待处理路径集合；此处设为 从 data 读取键 文本 'paths'，缺失时得到 None 或 空列表。
            paths = data.get("paths") or []
            # require：执行require，传入 调用 isinstance（paths, list） 得到的结果 且 调用 all（遍历并筛选后生成 isinstance(p,…。
            # 推导式变量 p：从 paths 逐项取得；仅在本推导式中使用。
            require(isinstance(paths, list) and all(isinstance(p, str) for p in paths), "Invalid paths.")
            # 更新 paths，采用 遍历并筛选后生成 str(inside(root, p, exists=False).relative_to(r…。
            # 推导式变量 p：从 paths 逐项取得；仅在本推导式中使用。
            paths = [str(inside(root, p, exists=False).relative_to(root)) for p in paths]
            # ref：ref；此处设为 转换成文本（从 data 读取键 'branch'，缺失时得到 None 或 文本 ''）。
            ref = str(data.get("branch") or "")
            # 分支条件：operation 属于 包含 3 项的元组。
            if operation in ("stage", "unstage", "discard"):
                # require：执行require，传入 paths, 文本 'Select at least one file.'。
                require(paths, "Select at least one file.")
                # 分支条件：operation 等于 文本 'stage'。
                if operation == "stage":
                    # out：逐步构建的输出；此处设为 调用 git（root, 文本 'add'） 得到的结果。
                    out = git(root, "add", "--", *paths)
                # 分支条件：operation 等于 文本 'unstage'。
                elif operation == "unstage":
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # git：执行Git，传入 root, 文本 'rev-parse', 文本 '--verify', 文本 'HEAD'。
                        git(root, "rev-parse", "--verify", "HEAD")
                        # 更新 out，采用 调用 git（root, 文本 'restore'） 得到的结果。
                        out = git(root, "restore", "--staged", "--", *paths)
                    # 捕获 WorkbenchError，在此执行对应的处理策略。
                    except WorkbenchError:
                        # 更新 out，采用 调用 git（root, 文本 'rm'） 得到的结果。
                        out = git(root, "rm", "--cached", "--", *paths)
                else:
                    # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm di…。
                    require(data.get("confirm") is True, "Confirm discarding these unstaged changes.")
                    # 更新 out，采用 调用 git（root, 文本 'restore'） 得到的结果。
                    out = git(root, "restore", "--worktree", "--", *paths)
            # 分支条件：operation 属于 包含 5 项的元组。
            elif operation in ("commit-all", "commit-push", "push-auto", "create-pr", "merge-back"):
                # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
                from freehand import gitflow
                # 更新 out，采用 文本 ''。
                out = ""
                # require：执行require，传入 operation 等于 文本 'commit-all' 或 从 data 读取键 'confirm'，缺失时得到 None 是…。
                require(operation == "commit-all" or data.get("confirm") is True, "Confirm the push.")
                # 分支条件：operation 属于 包含 2 项的元组。
                if operation in ("commit-all", "commit-push"):
                    # 更新 out，采用 调用 gitflow.commit_all（root, 从 data 读取键 文本 'message'，缺失时得到 None） 得到的结果。
                    out = gitflow.commit_all(root, data.get("message"))
                # 分支条件：operation 属于 包含 2 项的元组。
                if operation in ("commit-push", "push-auto"):
                    # 更新 out：out += gitflow.push(root, expect=data.get('expect'))；在原有值上应用本次变化。
                    out += gitflow.push(root, expect=data.get("expect"))
                # 分支条件：operation 等于 文本 'create-pr'。
                if operation == "create-pr":
                    # 分支条件：调用 isinstance（从 data 读取键 'message'，缺失时得到 None, str） 得到的结果 且 移除首尾指定字符：data['message']。
                    if isinstance(data.get("message"), str) and data["message"].strip():
                        # 更新 out，采用 调用 gitflow.commit_all（root, data 中 文本 'message' 对应的部分） 得到的结果。
                        out = gitflow.commit_all(root, data["message"])
                    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                    return {**gitflow.create_pr(root, str(data.get("title") or ""), str(data.get("body") or ""),
                                                expect=data.get("expect")),
                            "commit": out}
                # 分支条件：operation 等于 文本 'merge-back'。
                if operation == "merge-back":
                    # 将 调用 gitflow.merge_back（root） 得到的结果 返回给调用方；本函数到此结束。
                    return gitflow.merge_back(root)
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"output": out}
            # 分支条件：operation 等于 文本 'commit'。
            elif operation == "commit":
                # message：消息文本或消息对象；此处设为 从 data 读取键 文本 'message'，缺失时得到 None。
                message = data.get("message")
                # require：执行require，传入 调用 isinstance（message, str） 得到的结果 且 移除首尾指定字符：message, 文本 'Write …。
                require(isinstance(message, str) and message.strip(), "Write a commit message.")
                # 更新 out，采用 调用 git（root, 文本 'commit'） 得到的结果。
                out = git(root, "commit", "-m", message[:10000], timeout=120)
            # 分支条件：operation 属于 包含 2 项的元组。
            elif operation in ("remote-add", "remote-remove"):
                # 更新 name，采用 从 data 读取键 文本 'name'，缺失时用 文本 ''。
                name = data.get("name", "")
                # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 检查整个文本是否符合规则：re（文本 '[A-Za-z0-9]…。
                require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name),
                        "Choose a valid remote name.")
                # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm th…。
                require(data.get("confirm") is True, "Confirm the remote configuration change.")
                # 分支条件：operation 等于 文本 'remote-add'。
                if operation == "remote-add":
                    # url：目标 URL；此处设为 从 data 读取键 文本 'url'，缺失时用 文本 ''。
                    url = data.get("url", "")
                    # require：执行require，传入 调用 isinstance（url, str） 得到的结果 且 （调用 url.startswith（'https://'） 得…。
                    require(isinstance(url, str) and (url.startswith("https://")
                            or re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+", url)),
                            "Use an HTTPS or user@host:repository Git URL.")
                    # 分支条件：调用 url.startswith（文本 'https://'） 得到的结果。
                    if url.startswith("https://"):
                        # endpoint：执行端点，传入 url。
                        endpoint(url)
                    # 更新 out，采用 调用 git（root, 文本 'remote'） 得到的结果。
                    out = git(root, "remote", "add", name, url)
                else:
                    # 更新 out，采用 调用 git（root, 文本 'remote'） 得到的结果。
                    out = git(root, "remote", "remove", name)
            # 分支条件：operation 等于 文本 'branch-delete'。
            elif operation == "branch-delete":
                # git：执行Git，传入 root, 文本 'check-ref-format', 文本 '--branch', ref。
                git(root, "check-ref-format", "--branch", ref)
                # require：执行require，传入 从 data 读取键 'confirm'，缺失时得到 None 是同一对象 真值 True 且 调用 ref.startswit…。
                require(data.get("confirm") is True and not ref.startswith("-"), "Confirm deleting the merged branch.")
                # 更新 out，采用 调用 git（root, 文本 'branch'） 得到的结果。
                out = git(root, "branch", "--delete", "--", ref)
            # 分支条件：operation 属于 包含 3 项的元组。
            elif operation in ("fetch", "pull", "push"):
                # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm th…。
                require(data.get("confirm") is True, "Confirm the remote operation.")
                # extra：附加；此处设为 按 operation 等于 文本 'pull' 选择两个候选值之一。
                extra = ["--ff-only"] if operation == "pull" else []
                # 分支条件：operation 等于 文本 'push'。
                if operation == "push":
                    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
                    from freehand import gitflow
                    # 更新 out，采用 调用 gitflow.push（root） 得到的结果。
                    out = gitflow.push(root, upstream=data.get("upstream") or None, expect=data.get("expect"))
                else:
                    # 更新 out，采用 调用 git（root, operation） 得到的结果。
                    out = git(root, operation, *extra, timeout=120)
            # 分支条件：operation 属于 包含 4 项的元组。
            elif operation in ("switch", "branch", "merge", "worktree-add"):
                # git：执行Git，传入 root, 文本 'check-ref-format', 文本 '--branch', ref。
                git(root, "check-ref-format", "--branch", ref)
                # require：执行require，传入 调用 ref.startswith（文本 '-'） 得到的结果 不成立, 文本 'Invalid branch.'。
                require(not ref.startswith("-"), "Invalid branch.")
                # 分支条件：operation 等于 文本 'worktree-add'。
                if operation == "worktree-add":
                    # parent：父级；此处设为 由 auth.home() / 'worktrees' 计算得到的值。
                    parent = auth.home() / "worktrees"
                    # parent.mkdir：创建所需目录。
                    parent.mkdir(parents=True, exist_ok=True)
                    # 更新 target，采用 由 parent / (re.sub('[^A-Za-z0-9_.-]', '-', ref)[:60] + '-' + st… 计算得到的值。
                    target = parent / (re.sub(r"[^A-Za-z0-9_.-]", "-", ref)[:60] + "-" + str(time.time_ns()))
                    # 更新 out，采用 调用 git（root, 文本 'worktree'） 得到的结果。
                    out = git(root, "worktree", "add", "-b", ref, str(target))
                    # self.hub.list_project：执行列表项目，传入 转换成文本（target）, 真值 True。
                    self.hub.list_project(str(target), True)
                    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                    return {"output": out, "path": str(target)}
                # 更新 out，采用 调用 git（root, *{'switch': ['switch', ref], 'branch': ['…） 得到的结果。
                out = git(root, *({"switch": ["switch", ref], "branch": ["switch", "-c", ref],
                                  "merge": ["merge", "--no-edit", ref]}[operation]), timeout=120)
            # 分支条件：operation 等于 文本 'worktree-remove'。
            elif operation == "worktree-remove":
                # 更新 raw，采用 从 data 读取键 文本 'path'，缺失时得到 None。
                raw = data.get("path")
                # require：执行require，传入 调用 isinstance（raw, str） 得到的结果, 文本 'Select a worktree.'。
                require(isinstance(raw, str), "Select a worktree.")
                # 更新 target，采用 解析实际路径：Path(raw)。
                target = Path(raw).resolve()
                # worktrees：worktrees；此处设为 调用 git_status（root） 得到的结果 中 文本 'worktrees' 对应的部分。
                worktrees = git_status(root)["worktrees"]
                # require：执行require，传入 调用 any（遍历并筛选后生成 Path(w['worktree']).resolve() == target） 得到的结果, …。
                # 推导式变量 w：从 worktrees 逐项取得；仅在本推导式中使用。
                require(any(Path(w["worktree"]).resolve() == target for w in worktrees), "Unknown worktree.")
                # require：执行require，传入 target 不等于 root, 文本 'Cannot remove the current worktree.'。
                require(target != root, "Cannot remove the current worktree.")
                # require：执行require，传入 从 data 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm re…。
                require(data.get("confirm") is True, "Confirm removing the clean worktree.")
                # self.idle_folder：执行空闲folder，传入 target。
                self.idle_folder(target, terminals=True)
                # require：执行require，传入 调用 any（遍历并筛选后生成 Path(s.get('cwd') or '/').resolve() ==…） 得到的结果 不…。
                # 推导式变量 s：从 all_records() 逐项取得；仅在本推导式中使用。
                require(not any(Path(s.get("cwd") or "/").resolve() == target for s in all_records()),
                        "Move active conversations to Trash before removing their worktree.", 409)
                # 更新 out，采用 调用 git（root, 文本 'worktree'） 得到的结果。
                out = git(root, "worktree", "remove", "--", str(target))
            # 分支条件：operation 属于 包含 2 项的元组。
            elif operation in ("stash", "stash-pop"):
                # 更新 out，采用 调用 git（root, 文本 'stash'） 得到的结果。
                out = git(root, "stash", *(["push", "-u"] if operation == "stash" else ["pop"]))
            else:
                # 抛出 调用 WorkbenchError（文本 'Unknown Git operation.'） 得到的结果，让上层按错误路径处理。
                raise WorkbenchError("Unknown Git operation.")
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"output": out}
        # 抛出 调用 WorkbenchError（文本 'Not found.', 404） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError("Not found.", 404)

    # terminals_running：terminalsrunning；封装文件与 Git 工作台中的这一处理环节。
    def terminals_running(self) -> bool:
        # 将 调用 any（遍历并筛选后生成 t.process.poll() is None） 得到的结果 返回给调用方；本函数到此结束。
        # 推导式变量 t：从 list(self.terminals.values()) 逐项取得；仅在本推导式中使用。
        return any(t.process.poll() is None for t in list(self.terminals.values()))

    # close：关闭；封装文件与 Git 工作台中的这一处理环节。
    def close(self) -> None:
        # 遍历 构造列表（调用 self.terminals.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 term：终端。
        for term in list(self.terminals.values()):
            # term.close：关闭资源，释放连接或文件句柄。
            term.close()
