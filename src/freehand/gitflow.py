# 中文导读｜用户发起的 Git 流程：封装提交、推送、PR 和工作树操作，供界面明确操作时调用。
# 主流程：读取仓库和远端状态 → 构造操作计划 → 核对预期目标 → 执行 Git 或 gh → 返回新的状态。
# 设计原因：先计算目标再执行能识别界面过期造成的目标变化；分支和远端名被当作参数传递，避免被解释为额外命令。
"""Git actions the person starts from the page's header and composer: the one-click action (commit, push, open a
pull request), the branch, and a worktree of its own for a new conversation. Nothing here runs for the model."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from freehand import workbench
from freehand.runtime import auth
from freehand.workbench import (WorkbenchError, filters, git, git_root, push_target, read_git, require, run,
                                status_rows)

# _PRS：prs常量，集中定义以保持各处使用一致；此处设为 空字典。
_PRS: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}
# _PRS_LOCK：prs互斥锁常量，集中定义以保持各处使用一致；此处设为 创建互斥锁以协调并发访问：threading。
_PRS_LOCK = threading.Lock()
# PR_TTL：拉取请求ttl常量，集中定义以保持各处使用一致；此处设为 60.0。
PR_TTL = 60.0


# web_url：webURL；封装用户发起的 Git 流程中的这一处理环节。
# 参数 remote：Git 远端。
def web_url(remote: str) -> str | None:
    """The web page of a GitHub (or GitHub-like) remote, for its compare and pull request pages."""
    # 更新 remote，采用 移除首尾指定字符：remote。
    remote = remote.strip()
    # found：查询或匹配结果；此处设为 检查整个文本是否符合规则：re（文本 '[\\w.-]+@([\\w.-]+):([\\w./-]+?)(?:\\.…, re…） 或 检查整个文本是否符…。
    found = (re.fullmatch(r"[\w.-]+@([\w.-]+):([\w./-]+?)(?:\.git)?/?", remote)
             or re.fullmatch(r"(?:https|ssh)://(?:[^@/]+@)?([\w.-]+)(?::\d+)?/([\w./-]+?)(?:\.git)?/?", remote))
    # 将 按 found 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"https://{found.group(1)}/{found.group(2)}" if found else None


# _try：try；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 args：解析后的参数。
def _try(root: Path, *args: str) -> str:
    """A read the header makes by itself: nothing the repository's config names is run (workbench.read_git)."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # names=[]: none of the commands the header reads with converts file contents, so no filter applies
        # 将 移除首尾指定字符：read_git(root, *args, names=[]) 返回给调用方；本函数到此结束。
        return read_git(root, *args, names=[]).strip()
    # 捕获 WorkbenchError，在此执行对应的处理策略。
    except WorkbenchError:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""


# default_branch：默认分支；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 remote：Git 远端。
def default_branch(root: Path, remote: str) -> str:
    # head：保留的头部；此处设为 按 remote 选择两个候选值之一。
    head = _try(root, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD") if remote else ""
    # 分支条件：head。
    if head:
        # 将 按分隔符拆分文本：head（文本 '/', 1） 中 -1 对应的部分 返回给调用方；本函数到此结束。
        return head.split("/", 1)[-1]
    # branches：分支；此处设为 构造去重集合（调用 _try(root, 'for-each-ref', '--format=%(refna…）。
    branches = set(_try(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines())
    # 将 调用 next（遍历并筛选后生成 b, 文本 ''） 得到的结果 返回给调用方；本函数到此结束。
    # 推导式变量 b：从 ('main', 'master', 'trunk') 逐项取得；仅在本推导式中使用。
    return next((b for b in ("main", "master", "trunk") if b in branches), "")


# pull_request：拉取请求；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 branch：Git 分支名。
def pull_request(root: Path, branch: str) -> dict[str, Any] | None:
    """The open or last pull request of *branch*, through the GitHub CLI when it is installed and signed in. A
    minute's cache: the header asks after every turn, and `gh` asks the network."""
    # 分支条件：branch 不成立 或 调用 branch.startswith（文本 '-'） 得到的结果 或 调用 shutil.which（'gh'） 得到的结果 不成立。
    if not branch or branch.startswith("-") or not shutil.which("gh"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # key：查找键；此处设为 包含 2 项的元组。
    key = (str(root), branch)
    # 进入受管理区域：_PRS_LOCK；退出时由上下文管理器收尾。
    with _PRS_LOCK:
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 从 _PRS 读取键 key，缺失时得到 None。
        cached = _PRS.get(key)
        # 分支条件：cached 且 由 time.monotonic() - cached[0] 计算得到的值 小于 PR_TTL。
        if cached and time.monotonic() - cached[0] < PR_TTL:
            # 将 cached 中 1 对应的部分 返回给调用方；本函数到此结束。
            return cached[1]
    # found：查询或匹配结果；此处设为 空值 None。
    found = None
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # out：逐步构建的输出；此处设为 调用 run（root, 包含 6 项的列表） 得到的结果。
        out = run(root, ["gh", "pr", "view", branch, "--json", "number,url,state,title"], timeout=8)
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（out）。
        data = json.loads(out)
        # 分支条件：调用 isinstance（data, dict） 得到的结果 且 从 data 读取键 文本 'url'，缺失时得到 None。
        if isinstance(data, dict) and data.get("url"):
            # 更新 found，采用 遍历并筛选后生成 data.get(k)。
            # 推导式变量 k：从 ('number', 'url', 'state', 'title') 逐项取得；仅在本推导式中使用。
            found = {k: data.get(k) for k in ("number", "url", "state", "title")}
    # 捕获 (WorkbenchError, ValueError)，在此执行对应的处理策略。
    except (WorkbenchError, ValueError):
        # 更新 found，采用 空值 None。
        found = None
    # 进入受管理区域：_PRS_LOCK；退出时由上下文管理器收尾。
    with _PRS_LOCK:
        # 更新 _PRS[key]，写入 包含 2 项的元组。
        _PRS[key] = (time.monotonic(), found)
    # 将 found 返回给调用方；本函数到此结束。
    return found


# forget_pull_request：forget拉取请求；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 branch：Git 分支名。
def forget_pull_request(root: Path, branch: str) -> None:
    # 进入受管理区域：_PRS_LOCK；退出时由上下文管理器收尾。
    with _PRS_LOCK:
        # _PRS.pop：取出并移除已处理的成员。
        _PRS.pop((str(root), branch), None)


# main_worktree：主入口工作树；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
def main_worktree(root: Path) -> Path:
    # first：首项或首次处理标记；此处设为 按分隔符拆分文本：_try(root, 'worktree', 'list', '--porcelain')（文本 '\n', 1） 中 0 对应的部分。
    first = _try(root, "worktree", "list", "--porcelain").split("\n", 1)[0]
    # 将 按 调用 first.startswith（文本 'worktree '） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return Path(first[len("worktree "):]).resolve() if first.startswith("worktree ") else root


# summary：摘要；封装用户发起的 Git 流程中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 pr：拉取请求。
def summary(cwd: Path, pr: bool = True) -> dict[str, Any]:
    """What the header and the composer show about the repository *cwd* is in, and the one action offered."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # root：根目录或入口节点；此处设为 调用 git_root（cwd） 得到的结果。
        root = git_root(cwd)
    # 捕获 WorkbenchError，在此执行对应的处理策略。
    except WorkbenchError:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"repo": False}
    # branch：Git 分支名；此处设为 调用 _try（root, 文本 'branch'） 得到的结果。
    branch = _try(root, "branch", "--show-current")
    # files：文件集合；此处设为 遍历并筛选后生成 r['path']。
    # 推导式变量 r：从 status_rows(root, filters(root)) 逐项取得；仅在本推导式中使用。
    files = [r["path"] for r in status_rows(root, filters(root))]
    # remotes：远端；此处设为 按换行拆分文本：_try(root, 'remote')。
    remotes = _try(root, "remote").splitlines()
    # upstream：上游；此处设为 调用 _try（root, 文本 'rev-parse'） 得到的结果。
    upstream = _try(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    # ahead：领先提交数；此处设为 0。
    # behind：落后提交数；此处设为 0。
    ahead = behind = 0
    # 分支条件：upstream。
    if upstream:
        # counts：数量；此处设为 调用 _try(root, 'rev-list', '--left-right', '--count', 'HEAD...@{u… 得到的结果。
        counts = _try(root, "rev-list", "--left-right", "--count", "HEAD...@{upstream}").split()
        # 分支条件：计算长度（counts） 等于 2。
        if len(counts) == 2:
            # 更新 ahead, behind，采用 包含 2 项的元组。
            ahead, behind = int(counts[0]), int(counts[1])
    else:
        # 更新 ahead，采用 按 branch 选择两个候选值之一。
        ahead = int(_try(root, "rev-list", "--count", "HEAD") or 0) if branch else 0
    # remote：Git 远端；此处设为 按 upstream 选择两个候选值之一。
    remote = upstream.split("/", 1)[0] if upstream else ("origin" if "origin" in remotes else
                                                           (remotes[0] if remotes else ""))
    # base：基准路径或基准状态；此处设为 调用 default_branch（root, remote） 得到的结果。
    base = default_branch(root, remote)
    # main：主入口；此处设为 调用 main_worktree（root） 得到的结果。
    main = main_worktree(root)
    # out：逐步构建的输出；此处设为 按字段组织的字典。
    out = {"repo": True, "root": str(root), "branch": branch, "changes": len(files), "upstream": upstream,
           "changed": files[:20],
           "ahead": ahead, "behind": behind, "remote": remote, "default": base,
           "web": web_url(_try(root, "remote", "get-url", remote)) if remote else None,
           "worktree": main != root, "main": str(main), "gh": bool(shutil.which("gh")),
           "branches": _try(root, "for-each-ref", "--sort=-committerdate",
                            "--format=%(refname:short)", "refs/heads").splitlines(),
           "pr": pull_request(root, branch) if pr and remote and branch and branch != base else None}
    # target：目标位置或对象；此处设为 按 upstream 选择两个候选值之一。
    target = push_target(root, branch) if upstream else None
    # 更新 out['push_to']，写入 按 target 选择两个候选值之一。
    out["push_to"] = (f"{target[0]}/{target[1][len('refs/heads/'):]}" if target
                      else f"{remote}/{branch}" if remote and branch and not upstream else "")
    # 更新 out['quick']，写入 调用 quick_action（out） 得到的结果。
    out["quick"] = quick_action(out)
    # 将 out 返回给调用方；本函数到此结束。
    return out


# quick_action：quick操作；封装用户发起的 Git 流程中的这一处理环节。
# 参数 s：当前字符串或状态对象。
def quick_action(s: dict[str, Any]) -> dict[str, Any]:
    """The header's one button, after the state of the branch: what most people do next with it. The person still
    confirms what it does (a commit asks for its message, a push or a pull request says where it goes)."""
    # hint：提示；封装用户发起的 Git 流程中的这一处理环节。
    # 参数 label：用于显示的简短标签。
    # 参数 why：why。
    def hint(label: str, why: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": label, "action": None, "hint": why}

    # 分支条件：从 s 读取键 文本 'repo'，缺失时得到 None 不成立。
    if not s.get("repo"):
        # 将 调用 hint（文本 'Commit', 文本 'This folder is not a Git repos…） 得到的结果 返回给调用方；本函数到此结束。
        return hint("Commit", "This folder is not a Git repository.")
    # 分支条件：s 中 文本 'branch' 对应的部分 不成立。
    if not s["branch"]:
        # 将 调用 hint（文本 'Commit', 文本 'Switch to a branch first (the …） 得到的结果 返回给调用方；本函数到此结束。
        return hint("Commit", "Switch to a branch first (the repository is on a detached HEAD).")
    # open_pr：打开拉取请求；此处设为 转换成真假值（从 s 读取键 'pr'，缺失时得到 None 且 str(s['pr'].get('stat…）。
    open_pr = bool(s.get("pr") and str(s["pr"].get("state", "")).upper() == "OPEN")
    # on_default：响应默认；此处设为 s 中 文本 'branch' 对应的部分 等于 从 s 读取键 文本 'default'，缺失时得到 None。
    on_default = s["branch"] == s.get("default")
    # 分支条件：s 中 文本 'changes' 对应的部分。
    if s["changes"]:
        # 分支条件：s 中 'remote' 对应的部分 不成立 或 s 中 文本 'behind' 对应的部分。
        if not s["remote"] or s["behind"]:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"label": "Commit", "action": "commit"}
        # 分支条件：open_pr 或 on_default。
        if open_pr or on_default:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"label": "Commit & push", "action": "commit-push"}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": "Commit, push & PR", "action": "commit-push-pr"}
    # 分支条件：s 中 文本 'remote' 对应的部分 不成立。
    if not s["remote"]:
        # 将 调用 hint（文本 'Commit', 文本 'Nothing to commit, and no remo…） 得到的结果 返回给调用方；本函数到此结束。
        return hint("Commit", "Nothing to commit, and no remote to push to.")
    # 分支条件：s 中 文本 'behind' 对应的部分 且 s 中 文本 'ahead' 对应的部分。
    if s["behind"] and s["ahead"]:
        # 将 调用 hint（文本 'Sync', 文本 'The branch and its upstream have…） 得到的结果 返回给调用方；本函数到此结束。
        return hint("Sync", "The branch and its upstream have diverged: pull or rebase in the terminal.")
    # 分支条件：s 中 文本 'behind' 对应的部分。
    if s["behind"]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": "Pull", "action": "pull"}
    # 分支条件：s 中 文本 'ahead' 对应的部分。
    if s["ahead"]:
        # 分支条件：open_pr 或 on_default。
        if open_pr or on_default:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"label": "Push", "action": "push"}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": "Push & create PR", "action": "push-pr"}
    # 分支条件：open_pr。
    if open_pr:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": "View PR", "action": "view-pr"}
    # 分支条件：on_default 不成立 且 从 s 读取键 文本 'upstream'，缺失时得到 None。
    if not on_default and s.get("upstream"):
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"label": "Create PR", "action": "pr"}
    # 将 调用 hint（文本 'Up to date', 文本 'Nothing to commit or push.'） 得到的结果 返回给调用方；本函数到此结束。
    return hint("Up to date", "Nothing to commit or push.")


# commit_all：提交全部；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 message：消息文本或消息对象。
def commit_all(root: Path, message: str) -> str:
    # require：执行require，传入 调用 isinstance（message, str） 得到的结果 且 移除首尾指定字符：message, 文本 'Write …。
    require(isinstance(message, str) and message.strip(), "Write a commit message.")
    # git：执行Git，传入 root, 文本 'add', 文本 '--all'。
    git(root, "add", "--all")
    # 将 调用 git（root, 文本 'commit'） 得到的结果 返回给调用方；本函数到此结束。
    return git(root, "commit", "-m", message[:10000], timeout=120)


# REMOTE_NAME：远端名称常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}'） 得到的结果。
REMOTE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")


# remote_name：远端名称；封装用户发起的 Git 流程中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 remotes：远端。
def remote_name(raw: Any, remotes: list[str]) -> str:
    """A remote the repository has configured, by its exact name: never an option, an empty or an unknown name."""
    # require：执行require，传入 调用 isinstance（raw, str） 得到的结果 且 检查整个文本是否符合规则：REMOTE_NAME（raw） 且 …。
    require(isinstance(raw, str) and REMOTE_NAME.fullmatch(raw) and ".." not in raw, "Invalid remote name.")
    # require：执行require，传入 raw 属于 remotes, 文本 'Choose a configured remote.'。
    require(raw in remotes, "Choose a configured remote.")
    # 将 raw 返回给调用方；本函数到此结束。
    return raw


# _valid_branch：有效分支；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 name：当前名称。
def _valid_branch(root: Path, name: str) -> bool:
    # 将 转换成真假值（name） 且 调用 name.startswith（'-'） 得到的结果 不成立 且 调用 _try（root, 'check-ref-format'） 得到的结果 等于 n…
    # 返回给调用方；本函数到此结束。
    return bool(name) and not name.startswith("-") and _try(root, "check-ref-format", "--branch", name) == name


# push_plan：推送plan；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 upstream：上游。
def push_plan(root: Path, upstream: Any = None) -> tuple[str, str, str, bool]:
    """Where a push of the current branch goes: (branch, remote, remote branch, set upstream). Read from the
    repository's state alone, so it can be shown before the person confirms and checked again right before."""
    # branch：Git 分支名；此处设为 调用 _try（root, 文本 'branch'） 得到的结果。
    branch = _try(root, "branch", "--show-current")
    # require：执行require，传入 branch, 文本 'Switch to a branch before pushing.'。
    require(branch, "Switch to a branch before pushing.")
    # require：执行require，传入 调用 _valid_branch（root, branch） 得到的结果, 文本 'Invalid branch name.'。
    require(_valid_branch(root, branch), "Invalid branch name.")
    # remotes：远端；此处设为 按换行拆分文本：_try(root, 'remote')。
    remotes = _try(root, "remote").splitlines()
    # require：执行require，传入 remotes, 文本 'Add a remote in the Git panel before p…。
    require(remotes, "Add a remote in the Git panel before pushing.")
    # 分支条件：upstream 不是同一对象 空值 None。
    if upstream is not None:
        # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
        return branch, remote_name(upstream, remotes), branch, True
    # 分支条件：调用 _try（root, 文本 'rev-parse'） 得到的结果。
    if _try(root, "rev-parse", "--abbrev-ref", "@{upstream}"):
        # target：目标位置或对象；此处设为 调用 push_target（root, branch） 得到的结果。
        target = push_target(root, branch)
        # require：执行require，传入 target, 文本 "Git's configuration does not name one …, 409。
        require(target, "Git's configuration does not name one branch this push would update. Push from a terminal.",
                409)
        # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
        return branch, remote_name(target[0], remotes), target[1][len("refs/heads/"):], False
    # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
    return branch, remote_name("origin" if "origin" in remotes else remotes[0], remotes), branch, True


# push：推送；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 upstream：上游。
# 参数 expect：预期值。
def push(root: Path, upstream: Any = None, expect: Any = None) -> str:
    """Push the current branch to the one remote branch push_plan() names, as one explicit refspec after `--`: a
    remote or branch name can never be read as an option, and push.default or a remote's push refspecs cannot
    widen it. *expect* ("remote/branch", as the confirmation showed it) must still be the target, or nothing is
    pushed and the person confirms again."""
    # branch：Git 分支名；此处设为 调用 push_plan（root, upstream） 得到的结果。
    # remote：Git 远端；此处设为 调用 push_plan（root, upstream） 得到的结果。
    # into：into；此处设为 调用 push_plan（root, upstream） 得到的结果。
    # track：跟踪；此处设为 调用 push_plan（root, upstream） 得到的结果。
    branch, remote, into, track = push_plan(root, upstream)
    # 分支条件：expect 不是同一对象 空值 None。
    if expect is not None:
        # require：执行require，传入 调用 isinstance（expect, str） 得到的结果 且 expect 等于 按变量插值得到的文本, 按变量插值得到…。
        require(isinstance(expect, str) and expect == f"{remote}/{into}",
                f"The push target changed to {remote}/{into} after you confirmed. Nothing was pushed; "
                "check the branch and remote, then push again.", 409)
    # require：执行require，传入 调用 _valid_branch（root, into） 得到的结果, 文本 'Invalid remote branch na…。
    require(_valid_branch(root, into), "Invalid remote branch name.")
    # The repository's config does not choose the program run on the other side of a local or SSH remote (a
    # command-line --receive-pack wins over remote.<name>.receivepack; a -c one would not), nor an ext:: transport.
    # 将 调用 run（root, 包含 9 项的列表） 得到的结果 返回给调用方；本函数到此结束。
    return run(root, [*workbench.GIT, "-c", "protocol.ext.allow=never", "push", "--receive-pack=git-receive-pack",
                      *(["--set-upstream"] if track else []), "--", remote,
                      f"refs/heads/{branch}:refs/heads/{into}"], timeout=120)


# create_pr：创建拉取请求；封装用户发起的 Git 流程中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 title：界面标题。
# 参数 body：请求、响应或文档正文。
# 参数 expect：预期值。
def create_pr(root: Path, title: str = "", body: str = "", expect: Any = None) -> dict[str, Any]:
    """A pull request of the current branch into the default one: with the GitHub CLI when there is one, else the
    compare page in the browser, where the person writes it."""
    # s：当前字符串或状态对象；此处设为 调用 summary（root） 得到的结果。
    s = summary(root, pr=False)
    # require：执行require，传入 s 中 文本 'branch' 对应的部分 且 s 中 'branch' 对应的部分 不等于 s 中 'default' 对应的…。
    require(s["branch"] and s["branch"] != s["default"],
            f"Create a branch for this work first: pull requests go into {s['default'] or 'the default branch'}.")
    # 分支条件：s 中 'upstream' 对应的部分 不成立 或 s 中 文本 'ahead' 对应的部分。
    if not s["upstream"] or s["ahead"]:
        # push：执行推送，传入 root。
        push(root, expect=expect)
    # forget_pull_request：执行forget拉取请求，传入 root, s 中 文本 'branch' 对应的部分。
    forget_pull_request(root, s["branch"])
    # 分支条件：s 中 文本 'gh' 对应的部分。
    if s["gh"]:
        # args：解析后的参数；此处设为 包含 5 项的列表。
        args = ["gh", "pr", "create", "--head", s["branch"]]
        # 更新 args：args += ['--base', s['default']] if s['default'] else []；在原有值上应用本次变化。
        args += ["--base", s["default"]] if s["default"] else []
        # 更新 args：args += ['--title', title[:300], '--body', body[:20000]] if t…；在原有值上应用本次变化。
        args += ["--title", title[:300], "--body", body[:20000]] if title.strip() else ["--fill"]
        # out：逐步构建的输出；此处设为 调用 run（root, args） 得到的结果。
        out = run(root, args, timeout=120)
        # url：目标 URL；此处设为 调用 next（遍历并筛选后生成 w, 文本 ''） 得到的结果。
        # 推导式变量 w：从 reversed(out.split()) 逐项取得；仅在本推导式中使用。
        url = next((w for w in reversed(out.split()) if w.startswith("https://")), "")
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"url": url, "output": out, "created": True}
    # require：执行require，传入 s 中 文本 'web' 对应的部分, 文本 'Install the GitHub CLI (gh), or add a …。
    require(s["web"], "Install the GitHub CLI (gh), or add a GitHub remote, to open a pull request from here.")
    # base：基准路径或基准状态；此处设为 调用 quote（s 中 'default' 对应的部分 或 文本 'main'） 得到的结果。
    # head：保留的头部；此处设为 调用 quote（s 中 文本 'branch' 对应的部分） 得到的结果。
    base, head = quote(s["default"] or "main", safe=""), quote(s["branch"], safe="")
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"url": f"{s['web']}/compare/{base}...{head}?expand=1", "created": False}


# branch_name：分支名称；封装用户发起的 Git 流程中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
def branch_name(raw: Any) -> str:
    # require：执行require，传入 调用 isinstance（raw, str） 得到的结果 且 移除首尾指定字符：raw, 文本 'Name the branc…。
    require(isinstance(raw, str) and raw.strip(), "Name the branch.")
    # name：当前名称；此处设为 移除首尾指定字符：raw。
    name = raw.strip()
    # require：执行require，传入 调用 name.startswith（'-'） 得到的结果 不成立 且 计算长度（name） 不大于 200, 文本 'Inva…。
    require(not name.startswith("-") and len(name) <= 200, "Invalid branch name.")
    # 将 name 返回给调用方；本函数到此结束。
    return name


# new_worktree：新建工作树；封装用户发起的 Git 流程中的这一处理环节。
# 参数 project：当前项目。
# 参数 branch：Git 分支名。
# 参数 base：基准路径或基准状态。
def new_worktree(project: Path, branch: str, base: str = "") -> Path:
    """A worktree of *project*'s repository on a new *branch* (from *base*, else from what is checked out), in
    ~/.freehand/worktrees/<repository>/: its own files and index, the same history."""
    # root：根目录或入口节点；此处设为 调用 git_root（project） 得到的结果。
    root = git_root(project)
    # 更新 branch，采用 调用 branch_name（branch） 得到的结果。
    branch = branch_name(branch)
    # git：执行Git，传入 root, 文本 'check-ref-format', 文本 '--branch', branch。
    git(root, "check-ref-format", "--branch", branch)
    # require：执行require，传入 branch 不属于 调用 _try(root, 'for-each-ref', '--format=%(refname:sho…。
    require(branch not in _try(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines(),
            f"A branch named {branch} already exists. Choose another name.", 409)
    # 分支条件：base。
    if base:
        # require：执行require，传入 调用 base.startswith（文本 '-'） 得到的结果 不成立, 文本 'Invalid base branch.'。
        require(not base.startswith("-"), "Invalid base branch.")
        # git：执行Git，传入 root, 文本 'rev-parse', 文本 '--verify', 文本 '--quiet', 由 base + '^{c…。
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    # parent：父级；此处设为 由 auth.home() / 'worktrees' / (re.sub('[^A-Za-z0-9_.-]', '-', r… 计算得到的值。
    parent = auth.home() / "worktrees" / (re.sub(r"[^A-Za-z0-9_.-]", "-", root.name) or "repository")
    # parent.mkdir：创建所需目录。
    parent.mkdir(parents=True, exist_ok=True)
    # target：目标位置或对象；此处设为 由 parent / (re.sub('[^A-Za-z0-9_.-]', '-', branch)[:60] + '-' +… 计算得到的值。
    target = parent / (re.sub(r"[^A-Za-z0-9_.-]", "-", branch)[:60] + "-" + format(time.time_ns() % 16**6, "06x"))
    # git：执行Git，传入 root, 文本 'worktree', 文本 'add', 文本 '-b', branch, 转换成文本（target）, *…。
    git(root, "worktree", "add", "-b", branch, str(target), *([base] if base else []), timeout=120)
    # 将 解析实际路径：target 返回给调用方；本函数到此结束。
    return target.resolve()


# merge_back：合并back；封装用户发起的 Git 流程中的这一处理环节。
# 参数 worktree：工作树。
def merge_back(worktree: Path) -> dict[str, Any]:
    """Merge the branch of a linked worktree into the branch checked out in the repository's main folder. Refused,
    not half done, when the main folder has changes of its own; a merge that conflicts is aborted."""
    # root：根目录或入口节点；此处设为 调用 git_root（worktree） 得到的结果。
    root = git_root(worktree)
    # main：主入口；此处设为 调用 main_worktree（root） 得到的结果。
    main = main_worktree(root)
    # require：执行require，传入 main 不等于 root, 文本 'This conversation is not in a linked w…。
    require(main != root, "This conversation is not in a linked worktree.")
    # branch：Git 分支名；此处设为 调用 _try（root, 文本 'branch'） 得到的结果。
    branch = _try(root, "branch", "--show-current")
    # require：执行require，传入 branch, 文本 'The worktree is not on a branch.'。
    require(branch, "The worktree is not on a branch.")
    # require：执行require，传入 调用 branch.startswith（文本 '-'） 得到的结果 不成立, 文本 'Invalid branch name.'。
    require(not branch.startswith("-"), "Invalid branch name.")
    # require：执行require，传入 调用 git(root, 'status', '--porcelain=v1', '--untracked-files=no')…。
    require(not git(root, "status", "--porcelain=v1", "--untracked-files=no").strip(),
            "Commit the worktree's changes first: only commits are merged.", 409)
    # target：目标位置或对象；此处设为 调用 _try（main, 文本 'branch'） 得到的结果。
    target = _try(main, "branch", "--show-current")
    # require：执行require，传入 target, 文本 'The main folder is not on a branch.', 409。
    require(target, "The main folder is not on a branch.", 409)
    # require：执行require，传入 target 不等于 branch, 文本 'The main folder has this branch checke…, …。
    require(target != branch, "The main folder has this branch checked out already.", 409)
    # require：执行require，传入 调用 git(main, 'status', '--porcelain=v1', '--untracked-files=no')…。
    require(not git(main, "status", "--porcelain=v1", "--untracked-files=no").strip(),
            f"The main folder ({main}) has uncommitted changes. Commit or stash them, then merge again.", 409)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # out：逐步构建的输出；此处设为 调用 git（main, 文本 'merge'） 得到的结果。
        out = git(main, "merge", "--no-ff", "--no-edit", branch, timeout=120)
    # 捕获 WorkbenchError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except WorkbenchError as exc:
        # _try：执行try，传入 main, 文本 'merge', 文本 '--abort'。
        _try(main, "merge", "--abort")
        # 抛出 调用 WorkbenchError（按变量插值得到的文本, 409） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError(f"The merge into {target} conflicts, so it was undone; nothing changed in {main}. "
                             f"Merge in a terminal to resolve it.\n\n{exc}", 409) from None
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"output": out, "into": target, "main": str(main), "branch": branch}
