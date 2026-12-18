# 中文导读｜逐轮文件快照：记录工作目录在用户提交前后的状态，为撤销和差异展示提供依据。
# 主流程：建立独立快照存储 → 记录文件树 → 比较旧新状态 → 检查冲突 → 恢复选定内容。
# 设计原因：快照存储与用户 Git 仓库分离；恢复前检查后续改动，避免撤销任务时覆盖用户刚写的新内容。
"""Per-turn snapshots of the working directory, for /undo.

Every folder worked in has one private git repository under ~/.freehand/snapshots/, shared by all its sessions: its
work tree is the folder, and before every turn the current files are committed there; /undo compares that
checkpoint with the files now and restores what the turn changed. A session only keeps the list of its own
checkpoints (snapshots.json), so a second session in a folder adds what changed, not another copy of everything.
In a git repository the private one borrows the project's object store (objects/info/alternates): files the project
has committed are already there and are not stored again. Nothing is ever written
to the project's own repository, index or branches. Files the project's .gitignore excludes are not snapshotted (and
so not restored). Sessions from before this keep their own <session>/snapshots.git.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import contextlib
import difflib
import hashlib
import itertools
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from freehand import safepath

# TIMEOUT_S：超时s常量，集中定义以保持各处使用一致；此处设为 30。
TIMEOUT_S = 30
# Left out of snapshots: a file larger than this (data, media, archives: rarely what a turn edits, and copying them
# into every session cost seconds before the first model call and hundreds of megabytes per session), and what
# can be made again. A file once left out stays out for the session, so undo never mistakes it for a new file.
# MAX_FILE_BYTES：最大文件字节常量，集中定义以保持各处使用一致；此处设为 由 1024 * 1024 计算得到的值。
MAX_FILE_BYTES = 1024 * 1024
# ALWAYS_LEFT_OUT：alwaysleftout常量，集中定义以保持各处使用一致；此处设为 包含 10 项的列表。
ALWAYS_LEFT_OUT = ["node_modules/", ".venv/", "venv/", "__pycache__/", "*.pyc", ".mypy_cache/", ".pytest_cache/",
                   ".ruff_cache/", ".tox/", ".DS_Store"]
# The project's own .git/config is read by rev-parse here, and core.fsmonitor there would run a command it names.
# GIT：Git常量，集中定义以保持各处使用一致；此处设为 包含 5 项的元组。
GIT = ("git", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false")   # paths as they are: 说明.md, not "\350…"
# IDENTITY：身份标识常量，集中定义以保持各处使用一致；此处设为 包含 6 项的列表。
IDENTITY = ["-c", "user.name=freehand", "-c", "user.email=freehand@localhost", "-c", "commit.gpgsign=false"]


# SnapshotError：自定义异常类型：让调用方识别并单独处理SnapshotError这一类失败。
class SnapshotError(Exception):
    # 此分支不追加操作；是否继续或结束由外层流程决定。
    pass


# SnapshotTimeout：自定义异常类型：让调用方识别并单独处理SnapshotTimeout这一类失败。
class SnapshotTimeout(SnapshotError):
    # 此分支不追加操作；是否继续或结束由外层流程决定。
    pass


# SnapshotConflict：自定义异常类型：让调用方识别并单独处理SnapshotConflict这一类失败。
class SnapshotConflict(SnapshotError):
    """Someone changed the same lines a turn changed. Nothing was restored; force=True overwrites *paths*."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 paths：待处理路径集合。
    def __init__(self, paths: list[str]) -> None:
        # self.paths：待处理路径集合；此处设为 paths。
        self.paths = paths
        # shown：最终展示内容；此处设为 由 ', '.join(paths[:10]) + (f' and {len(paths) - 10} more' if le… 计算得到的值。
        shown = ", ".join(paths[:10]) + (f" and {len(paths) - 10} more" if len(paths) > 10 else "")
        # super().__init__：执行init，传入 按变量插值得到的文本。
        super().__init__(f"{shown} changed after the agent edited {'them' if len(paths) > 1 else 'it'}, in the same "
                         "places. Nothing was restored, so those changes are kept.")


# store_for：store用于；封装逐轮文件快照中的这一处理环节。
# 参数 workdir：任务工作目录。
def store_for(workdir: Path) -> Path:
    """The folder's snapshot repository, shared by every session that works in it."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime.auth import home
        # root：根目录或入口节点；此处设为 调用 home 得到的结果。
        root = home()
    # 捕获 ImportError，在此执行对应的处理策略。
    except ImportError:                              # pragma: no cover  (the runtime copied without its package)
        # 更新 root，采用 由 Path.home() / '.freehand' 计算得到的值。
        root = Path.home() / ".freehand"
    # key：查找键；此处设为 调用 hashlib.sha256(str(workdir.resolve()).encode('utf-8')).hexdig… 得到的结果 中 :16…。
    key = hashlib.sha256(str(workdir.resolve()).encode("utf-8")).hexdigest()[:16]
    # 将 由 root / 'snapshots' / f"{workdir.resolve().name or 'root'}-{ke… 计算得到的值 返回给调用方；本函数到此结束。
    return root / "snapshots" / f"{workdir.resolve().name or 'root'}-{key}"


# ignores_case：ignorescase；封装逐轮文件快照中的这一处理环节。
# 参数 folder：项目目录。
def ignores_case(folder: Path) -> bool:
    """Whether names in *folder* ignore case, as on a Windows drive in WSL. An entry with a letter in its name tells
    (the same file under the name with its case swapped); the folder's own name speaks for its parent, as a fallback."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # entries：记录列表；此处设为 构造列表（调用 itertools.islice（调用 folder.iterdir 得到的结果, 20…）。
        entries = list(itertools.islice(folder.iterdir(), 200))
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False
    # 遍历 包含 2 项的列表；逐项处理以保留条目之间的对应关系。
    # 循环变量 path：文件或资源路径。
    for path in [*entries, folder]:
        # swapped：swapped；此处设为 调用 path.name.swapcase 得到的结果。
        swapped = path.name.swapcase()
        # 分支条件：swapped 等于 path.name。
        if swapped == path.name:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # own：自身；此处设为 调用 os.lstat（path） 得到的结果。
            own = os.lstat(path)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # other：另一个；此处设为 调用 os.lstat（调用 path.with_name（swapped） 得到的结果） 得到的结果。
            other = os.lstat(path.with_name(swapped))
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 将 包含 2 项的元组 等于 包含 2 项的元组 返回给调用方；本函数到此结束。
        return (own.st_dev, own.st_ino) == (other.st_dev, other.st_ino)
    # 将 假值 False 返回给调用方；本函数到此结束。
    return False


# Snapshots：文件恢复基线：使用独立存储记录工作树，恢复前检查后续改动。
class Snapshots:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 session_dir：当前会话目录。
    # 参数 workdir：任务工作目录。
    def __init__(self, session_dir: Path, workdir: Path) -> None:
        # own：自身；此处设为 由 session_dir / 'snapshots.git' 计算得到的值。
        own = session_dir / "snapshots.git"          # a session from before the shared store keeps its own
        # self.git_dir：Git目录；此处设为 按 检查路径是否存在：own / 'HEAD' 选择两个候选值之一。
        self.git_dir = own if (own / "HEAD").exists() else store_for(workdir)
        # self.index：索引或索引表；此处设为 由 session_dir / 'snapshots.json' 计算得到的值。
        self.index = session_dir / "snapshots.json"
        # self.workdir：任务工作目录；此处设为 workdir。
        self.workdir = workdir
        # self.disabled：已禁用；此处设为 空值 None。
        self.disabled: str | None = None
        # self._permanent_disabled：permanent已禁用；此处设为 假值 False。
        self._permanent_disabled = False
        # self._consecutive_timeouts：consecutivetimeouts；此处设为 0。
        self._consecutive_timeouts = 0
        # self.overwritten：overwritten；此处设为 空值 None。
        self.overwritten: tuple[str, list[str]] | None = None   # (commit of the files before, paths) after force
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()                # a diff asked for from another thread while a turn checkpoints
        # self._held：已持有；此处设为 0。
        self._held = 0                               # how deep this process is inside the file lock
        # self._flocked：文件锁已持有；此处设为 假值 False。
        self._flocked = False
        # self._ignore_case：忽略case；此处设为 空值 None。
        self._ignore_case: bool | None = None
        # home：用户数据目录；此处设为 解析实际路径：Path.home()。
        home = Path.home().resolve()
        # 分支条件：解析实际路径：workdir 属于 包含 2 项的元组。
        if workdir.resolve() in (home, Path("/")):
            # 更新 self.disabled，采用 按变量插值得到的文本。
            self.disabled = f"undo is off when working directly in {workdir}"
            # 更新 self._permanent_disabled，采用 真值 True。
            self._permanent_disabled = True

    # _clear_stale_index_lock：清空stale索引互斥锁；封装逐轮文件快照中的这一处理环节。
    def _clear_stale_index_lock(self) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # (self.git_dir / 'index.lock').unlink：移除指定文件。
            (self.git_dir / "index.lock").unlink(missing_ok=True)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass

    # _locked：加锁；封装逐轮文件快照中的这一处理环节。
    @contextlib.contextmanager
    def _locked(self) -> Any:
        """One git at a time in the repository: across threads (the lock) and across processes (a file lock, as the
        terminal and the browser may work in the same folder at once)."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self._held。
            if self._held:
                # 更新 self._held：self._held += 1；在原有值上应用本次变化。
                self._held += 1
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 逐项产出 空值，由调用方按需消费。
                    yield
                finally:
                    # 更新 self._held：self._held -= 1；在原有值上应用本次变化。
                    self._held -= 1
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.git_dir.mkdir：创建所需目录。
            self.git_dir.mkdir(parents=True, exist_ok=True)
            # 进入受管理区域：调用 open（由 self.git_dir / 'freehand.lock' 计算得到的值, 文本 'a+'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(self.git_dir / "freehand.lock", "a+") as f:
                # flocked：文件锁已持有；此处设为 假值 False。
                flocked = False
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
                    import fcntl
                    # fcntl.flock：执行flock，传入 f, fcntl.LOCK_EX。
                    fcntl.flock(f, fcntl.LOCK_EX)
                    # 更新 flocked，采用 真值 True。
                    flocked = True
                # 捕获 (ImportError, OSError)，在此执行对应的处理策略。
                except (ImportError, OSError):   # pragma: no cover  (no flock: the thread lock still holds)
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
                # self._held：已持有；此处设为 1。
                self._held = 1
                # self._flocked：文件锁已持有；此处设为 flocked。
                self._flocked = flocked
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 分支条件：flocked。
                    if flocked:
                        # self._clear_stale_index_lock：执行清空stale索引互斥锁，传入 。
                        self._clear_stale_index_lock()
                    # 逐项产出 空值，由调用方按需消费。
                    yield
                finally:
                    # 更新 self._held，采用 0。
                    self._held = 0
                    # 更新 self._flocked，采用 假值 False。
                    self._flocked = False

    # _git：Git；封装逐轮文件快照中的这一处理环节。
    # 参数 check：检查。
    # 参数 args：解析后的参数。
    def _git(self, *args: str, check: bool = True) -> str:
        # env：子进程环境变量；此处设为 遍历并筛选后生成 v。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        # The repository sits on FREEHAND_HOME's file system. Where the work tree's ignores case and that one does
        # not (a Windows drive in WSL), git must compare names as the work tree does: otherwise a case-only rename
        # looks like a new file beside the old one, and undo deletes the only copy. Given on every call, so
        # repositories made before this are covered too.
        # 分支条件：self._ignore_case 是同一对象 空值 None。
        if self._ignore_case is None:
            # self._ignore_case：忽略case；此处设为 调用 ignores_case（self.workdir） 得到的结果。
            self._ignore_case = ignores_case(self.workdir)
        # case：case；此处设为 按 self._ignore_case 选择两个候选值之一。
        case = ["-c", "core.ignorecase=true"] if self._ignore_case else []
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 6 项的列表） 得到的结果。
                out = subprocess.run(
                    [*GIT, *case, f"--git-dir={self.git_dir}", f"--work-tree={self.workdir}", *IDENTITY, *args],
                    cwd=self.workdir, capture_output=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S,
                    env=env)
            # 捕获 FileNotFoundError，在此执行对应的处理策略。
            except FileNotFoundError:
                # self._permanent_disabled：permanent已禁用；此处设为 真值 True。
                self._permanent_disabled = True
                # 抛出 调用 SnapshotError（文本 'git is not installed'） 得到的结果，让上层按错误路径处理。
                raise SnapshotError("git is not installed") from None
            # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
            except subprocess.TimeoutExpired:
                # 分支条件：self._flocked。
                if self._flocked:
                    # self._clear_stale_index_lock：执行清空stale索引互斥锁，传入 。
                    self._clear_stale_index_lock()
                # 抛出 调用 SnapshotTimeout（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise SnapshotTimeout(f"snapshot took longer than {TIMEOUT_S}s (too many files?)") from None
        # 分支条件：check 且 out.returncode 不等于 0。
        if check and out.returncode != 0:
            # 抛出 调用 SnapshotError（移除首尾指定字符：out.stderr or out.stdout 中 :500 对应的部分） 得到的结果，让上层按错误路径处理。
            raise SnapshotError((out.stderr or out.stdout).strip()[:500])
        # 将 out.stdout 返回给调用方；本函数到此结束。
        return out.stdout

    # entries：entries；封装逐轮文件快照中的这一处理环节。
    def entries(self) -> list[dict[str, Any]]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.index） 返回给调用方；本函数到此结束。
            return json.loads(self.index.read_text(encoding="utf-8"))
        # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
        except (FileNotFoundError, ValueError):
            # 将 空列表 返回给调用方；本函数到此结束。
            return []

    # _save：保存；封装逐轮文件快照中的这一处理环节。
    # 参数 entries：记录列表。
    def _save(self, entries: list[dict[str, Any]]) -> None:
        # self.index.write_text：将文本保存到磁盘。
        self.index.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")

    # _commit：提交；封装逐轮文件快照中的这一处理环节。
    # 参数 message：消息文本或消息对象。
    def _commit(self, message: str) -> str:
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # 分支条件：检查路径是否存在：self.git_dir / 'HEAD' 不成立。
            if not (self.git_dir / "HEAD").exists():
                # self._git：执行Git，传入 文本 'init', 文本 '-q'。
                self._git("init", "-q")
                # (self.git_dir / 'info').mkdir：创建所需目录。
                (self.git_dir / "info").mkdir(exist_ok=True)
                # 进入受管理区域：调用 open（由 self.git_dir / 'info' / 'exclude' 计算得到的值, 文本 …） 得到的结果；退出时由上下文管理器收尾。
                # 区域变量 f：当前文件句柄或回调。
                with open(self.git_dir / "info" / "exclude", "a", encoding="utf-8") as f:
                    # f.write：把内容写到目标流。
                    f.write("\n".join(ALWAYS_LEFT_OUT) + "\n")
                # (self.git_dir / 'workdir').write_text：将文本保存到磁盘。
                (self.git_dir / "workdir").write_text(str(self.workdir.resolve()) + "\n", encoding="utf-8")
                # self._borrow_objects：执行borrow对象，传入 。
                self._borrow_objects()
            # A nested repository with no commit yet cannot be a gitlink, and `add -A` fails on it (which turned undo
            # off). It is skipped only until it has a commit, so the restore check still sees it then.
            # unborn：unborn；此处设为 遍历并筛选后生成 p。
            # 推导式变量 p：从 self._leave_out_large() 逐项取得；仅在本推导式中使用。
            unborn = [p for p in self._leave_out_large() if not self._has_commit(p)]
            # self._git：执行Git，传入 文本 'add', 文本 '-A', 文本 '--', 文本 '.', *(f":(exclude,literal){p.rst…。
            # 推导式变量 p：从 unborn 逐项取得；仅在本推导式中使用。
            self._git("add", "-A", "--", ".", *(f":(exclude,literal){p.rstrip('/')}" for p in unborn))
            # self._git：执行Git，传入 文本 'commit', 文本 '-q', 文本 '--allow-empty', 文本 '--no-verify', 文本 '…。
            self._git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
            # 将 移除首尾指定字符：self._git('rev-parse', 'HEAD') 返回给调用方；本函数到此结束。
            return self._git("rev-parse", "HEAD").strip()

    # _borrow_objects：borrow对象；封装逐轮文件快照中的这一处理环节。
    def _borrow_objects(self) -> None:
        """In a git repository: read the project's objects instead of storing a copy (never written to)."""
        # env：子进程环境变量；此处设为 遍历并筛选后生成 v。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 3 项的列表） 得到的结果。
            out = subprocess.run([*GIT, "rev-parse", "--git-common-dir"], cwd=self.workdir, capture_output=True,
                                 text=True, timeout=TIMEOUT_S, env=env)
        # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
        except (OSError, subprocess.SubprocessError):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # common：common；此处设为 按 out.returncode 等于 0 选择两个候选值之一。
        common = out.stdout.strip() if out.returncode == 0 else ""
        # objects：对象；此处设为 按 common 选择两个候选值之一。
        objects = (self.workdir / common).resolve() / "objects" if common else None
        # 分支条件：objects 且 调用 objects.is_dir 得到的结果 且 解析实际路径：objects 不等于 解析实际路径：self.git_dir / 'objects'。
        if objects and objects.is_dir() and objects.resolve() != (self.git_dir / "objects").resolve():
            # (self.git_dir / 'objects' / 'info').mkdir：创建所需目录。
            (self.git_dir / "objects" / "info").mkdir(parents=True, exist_ok=True)
            # (self.git_dir / 'objects' / 'info' / 'alternates').write_text：将文本保存到磁盘。
            (self.git_dir / "objects" / "info" / "alternates").write_text(str(objects) + "\n", encoding="utf-8")

    # _has_commit：是否包含提交；封装逐轮文件快照中的这一处理环节。
    # 参数 path：文件或资源路径。
    def _has_commit(self, path: str) -> bool:
        # env：子进程环境变量；此处设为 遍历并筛选后生成 v。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 subprocess.run([*GIT, 'rev-parse', '--verify', '-q', 'HEAD'],… 等于 0 返回给调用方；本函数到此结束。
            return subprocess.run([*GIT, "rev-parse", "--verify", "-q", "HEAD"], cwd=self.workdir / path,
                                  capture_output=True, timeout=TIMEOUT_S, env=env).returncode == 0
        # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
        except (OSError, subprocess.SubprocessError):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False

    # _leave_out_large：把超过预算的大文件排除在快照提交之外，控制存储开销。
    def _leave_out_large(self) -> list[str]:
        """Files not in the snapshots yet that are larger than MAX_FILE_BYTES: excluded for good (see above).
        Returns the nested git repositories not in the snapshots yet (listed as "name/")."""
        # big：big；此处设为 空列表。
        # nested：nested；此处设为 空列表。
        big, nested = [], []
        # 遍历 调用 self._git('ls-files', '--others', '--exclude-standard', '-z')…（文本 '\x00…；逐项处理以保留条目之间的对应关系。
        # 循环变量 path：文件或资源路径。
        for path in self._git("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
            # 分支条件：调用 path.endswith（文本 '/'） 得到的结果。
            if path.endswith("/"):
                # nested.append：追加到集合，留给后续步骤处理。
                nested.append(path)
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 分支条件：path 且 (self.workdir / path).stat().st_size 大于 MAX_FILE_BYTES。
                if path and (self.workdir / path).stat().st_size > MAX_FILE_BYTES:
                    # big.append：追加到集合，留给后续步骤处理。
                    big.append(path)
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
        # 分支条件：big。
        if big:
            # 进入受管理区域：调用 open（由 self.git_dir / 'info' / 'exclude' 计算得到的值, 文本 …） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(self.git_dir / "info" / "exclude", "a", encoding="utf-8") as f:
                # f.write：把内容写到目标流。
                # 推导式变量 p：从 big 逐项取得；仅在本推导式中使用。
                f.write("".join("/" + _literal(p) + "\n" for p in big))
        # self.left_out：leftout；此处设为 由 getattr(self, 'left_out', 0) + len(big) 计算得到的值。
        self.left_out = getattr(self, "left_out", 0) + len(big)
        # 将 nested 返回给调用方；本函数到此结束。
        return nested

    # checkpoint_async：在后台建立快照，让界面保持响应，同时保留完成前的同步边界。
    # 参数 label：用于显示的简短标签。
    # 参数 then：then。
    # 参数 lock：互斥锁。
    def checkpoint_async(self, label: str, then: Any, lock: Any = None) -> threading.Event:
        """checkpoint() in a thread of its own, so a turn's first model call does not wait for it; *then* gets the
        commit. The event is set once both are done: the agent runs no command before (Agent.tools_gate)."""
        # done：是否完成或已完成对象；此处设为 创建跨线程信号：threading。
        done = threading.Event()

        # run：运行；封装逐轮文件快照中的这一处理环节。
        def run() -> None:
            # commit：Git 提交标识；此处设为 空值 None。
            commit = None
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 分支条件：lock 不是同一对象 空值 None。
                if lock is not None:
                    # 进入受管理区域：lock；退出时由上下文管理器收尾。
                    with lock:
                        # 更新 commit，采用 调用 self.checkpoint（label） 得到的结果。
                        commit = self.checkpoint(label)
                else:
                    # 更新 commit，采用 调用 self.checkpoint（label） 得到的结果。
                    commit = self.checkpoint(label)
            finally:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # then：执行then，传入 commit。
                    then(commit)
                finally:
                    # done.set：发出信号或设置状态，通知其他等待方。
                    done.set()
        # threading.Thread(target=run, name='freehand-snapshot', daemon…：执行Thread(target=run,
        # name='freehand-snapshot', daemon…，传入 。
        threading.Thread(target=run, name="freehand-snapshot", daemon=True).start()
        # 将 done 返回给调用方；本函数到此结束。
        return done

    # checkpoint：为当前工作目录建立恢复基线，不修改用户自己的 Git 提交历史。
    # 参数 label：用于显示的简短标签。
    def checkpoint(self, label: str) -> str | None:
        """Record the files as they are before a turn. Returns the commit, or None when undo is unavailable."""
        # 分支条件：self._permanent_disabled。
        if self._permanent_disabled:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # commit：Git 提交标识；此处设为 调用 self._commit（按变量插值得到的文本） 得到的结果。
            commit = self._commit(f"before: {label[:200]}")
        # 捕获 SnapshotTimeout，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotTimeout as exc:
            # 更新 self._consecutive_timeouts：self._consecutive_timeouts += 1；在原有值上应用本次变化。
            self._consecutive_timeouts += 1
            # 分支条件：self._consecutive_timeouts 不小于 2。
            if self._consecutive_timeouts >= 2:
                # self._permanent_disabled：permanent已禁用；此处设为 真值 True。
                self._permanent_disabled = True
                # self.disabled：已禁用；此处设为 按变量插值得到的文本。
                self.disabled = f"undo is off for this session: {exc}"
            else:
                # 更新 self.disabled，采用 按变量插值得到的文本。
                self.disabled = f"undo is off until the next checkpoint succeeds: {exc}"
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # self._consecutive_timeouts：consecutivetimeouts；此处设为 0。
            self._consecutive_timeouts = 0
            # reason：状态或错误原因；此处设为 按 self._permanent_disabled 选择两个候选值之一。
            reason = "for this session" if self._permanent_disabled else "until the next checkpoint succeeds"
            # self.disabled：已禁用；此处设为 按变量插值得到的文本。
            self.disabled = f"undo is off {reason}: {exc}"
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # self._consecutive_timeouts：consecutivetimeouts；此处设为 0。
        self._consecutive_timeouts = 0
        # self.disabled：已禁用；此处设为 空值 None。
        self.disabled = None
        # entries：记录列表；此处设为 调用 self.entries 得到的结果。
        entries = self.entries()
        # entries.append：追加到集合，留给后续步骤处理。
        entries.append({"commit": commit, "label": label[:200], "time": time.time(),
                        "owner": self.index.parent.name})
        # self._save：执行保存，传入 entries。
        self._save(entries)
        # 将 commit 返回给调用方；本函数到此结束。
        return commit

    # finish：收尾；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 end：结束位置。
    def finish(self, commit: str, end: str) -> None:
        """Record the end of a turn, so undo cannot claim later edits as that turn's work."""
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # entries：记录列表；此处设为 调用 self.entries 得到的结果。
            entries = self.entries()
            # 遍历 entries；逐项处理以保留条目之间的对应关系。
            # 循环变量 entry：当前记录。
            for entry in entries:
                # 分支条件：entry 中 文本 'commit' 对应的部分 等于 commit。
                if entry["commit"] == commit:
                    # entry.update：合并新字段或新成员。
                    entry.update(end=end, end_time=time.time())
            # self._save：执行保存，传入 entries。
            self._save(entries)

    # plan：plan；封装逐轮文件快照中的这一处理环节。
    # 参数 entries：记录列表。
    def plan(self, entries: list[dict[str, Any]]) -> tuple[str, list[tuple[str, str, Any, str]]] | None:
        """What going back before *entries* (oldest first) does to each file they changed, as (path, how, result,
        source). The turns' own edits are taken back newest first, as `git revert` would, so what changed between
        and after them stays. *how*: "restore" (no one else touched it), "kept" (taken back around someone else's
        change), "conflict" (someone changed the same lines; *result* is then the file before the first turn).
        *result*: (mode, object) from commit *source*, merged bytes, or None (no file). Also returns the commit of
        the files now. None for older checkpoints without an end boundary."""
        # 分支条件：entries 不成立 或 调用 all（(e.get('end') for e in entries)） 得到的结果 不成立。
        # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
        if not entries or not all(e.get("end") for e in entries):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None  # Older snapshots have no end boundary; their original semantics are retained.
        # first：首项或首次处理标记；此处设为 entries 中 0 对应的部分。
        # last：最后一项或上次状态；此处设为 entries 中 -1 对应的部分。
        first, last = entries[0], entries[-1]
        # Checkpoints can overlap across processes. A whole-folder snapshot cannot establish authorship then.
        # root：根目录或入口节点；此处设为 self.index.parent.parent。
        root = self.index.parent.parent
        # 遍历 调用 root.glob（文本 '*/snapshots.json'） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 index：索引或索引表。
        for index in root.glob("*/snapshots.json"):
            # 分支条件：index 等于 self.index。
            if index == self.index:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # others：其余条目；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：index）。
                others = json.loads(index.read_text(encoding="utf-8"))
                # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：index.parent / 'config.json'）。
                cfg = json.loads((index.parent / "config.json").read_text(encoding="utf-8"))
            # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
            except (OSError, ValueError):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：解析实际路径：Path(cfg.get('workdir') or '/') 不等于 解析实际路径：self.workdir。
            if Path(cfg.get("workdir") or "/").resolve() != self.workdir.resolve():
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 遍历 others；逐项处理以保留条目之间的对应关系。
            # 循环变量 other：另一个。
            for other in others:
                # 分支条件：从 other 读取键 'owner'，缺失时得到 None 不等于 index.parent.name 或 从 other 读取键 'commit'，缺失时得到 None 属于
                # 遍历并筛选后生成 …。
                # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
                if other.get("owner") != index.parent.name or other.get("commit") in {e["commit"] for e in entries}:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：从 other 读取键 'time'，缺失时用 0 小于 last 中 'end_time' 对应的部分 且 从 other 读取键 'end_time'，缺失时用 float('inf')
                # 大于 …。
                if other.get("time", 0) < last["end_time"] and other.get("end_time", float("inf")) > first["time"]:
                    # 抛出 调用 SnapshotError（文本 'Another session overlapped this turn i…） 得到的结果，让上层按错误路径处理。
                    raise SnapshotError("Another session overlapped this turn in the same folder. Authorship is "
                                        "ambiguous; review the diff and restore individual changes in Git, or use "
                                        "separate worktrees for parallel work.")
        # now：当前时刻；此处设为 调用 self._commit（文本 'before safe restore'） 得到的结果。
        now = self._commit("before safe restore")
        # owned：归属状态；此处设为 排序后生成新列表（遍历并筛选后生成 p）。
        # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 self._pairs(self._git('diff', '--name-status', '--no-r… 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 self._pairs(self._git('diff', '--name-status', '--no-r… 逐项取得；仅在本推导式中使用。
        owned = sorted({p for e in entries for _, p in self._pairs(self._git(
            "diff", "--name-status", "--no-renames", "-z", e["commit"], e["end"]))})
        # trees：trees；此处设为 遍历并筛选后生成 self._tree(c, owned)。
        # 推导式变量 c：从 {now, *(e[k] for e in entries for k in ('commit', 'end… 逐项取得；仅在本推导式中使用。
        # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
        # 推导式变量 k：从 ('commit', 'end') 逐项取得；仅在本推导式中使用。
        trees = {c: self._tree(c, owned) for c in {now, *(e[k] for e in entries for k in ("commit", "end"))}}
        # out：逐步构建的输出；此处设为 空列表。
        out = []
        # 遍历 owned；逐项处理以保留条目之间的对应关系。
        # 循环变量 path：文件或资源路径。
        for path in owned:
            # result：处理结果；此处设为 从 trees[now] 读取键 path，缺失时得到 None。
            result: Any = trees[now].get(path)
            # how：处理方式；此处设为 文本 'restore'。
            # source：原始来源；此处设为 now。
            how, source = "restore", now
            # 遍历 调用 reversed（entries） 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 entry：当前记录。
            for entry in reversed(entries):
                # before：变更前的状态；此处设为 从 trees[entry['commit']] 读取键 path，缺失时得到 None。
                # after：变更后的状态；此处设为 从 trees[entry['end']] 读取键 path，缺失时得到 None。
                before, after = trees[entry["commit"]].get(path), trees[entry["end"]].get(path)
                # 分支条件：before 等于 after。
                if before == after:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：result 等于 after。
                if result == after:
                    # 更新 result, source，采用 包含 2 项的元组。
                    result, source = before, entry["commit"]
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # merged：按规则合并后的结果；此处设为 调用 self._merge（result, after） 得到的结果。
                merged = self._merge(result, after, before)
                # 分支条件：merged 是同一对象 空值 None。
                if merged is None:
                    # 更新 how, source，采用 包含 2 项的元组。
                    how, source = "conflict", first["commit"]
                    # 更新 result，采用 从 trees[source] 读取键 path，缺失时得到 None。
                    result = trees[source].get(path)
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 更新 result, how，采用 包含 2 项的元组。
                result, how = merged, "kept"
            # unchanged：unchanged；此处设为 result 等于 从 trees[now] 读取键 path，缺失时得到 None 或 （调用 isinstance（result, bytes） 得到…。
            unchanged = (result == trees[now].get(path) or isinstance(result, bytes)
                         and result == self._text(trees[now].get(path)))
            # 分支条件：unchanged 不成立。
            if not unchanged:
                # out.append：追加到集合，留给后续步骤处理。
                out.append((path, how, result, source))
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return now, out

    # _tree：tree；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 paths：待处理路径集合。
    def _tree(self, commit: str, paths: list[str]) -> dict[str, tuple[str, str]]:
        """path -> (mode, object id) in *commit*, for those of *paths* it has."""
        # wanted：期望值；此处设为 构造去重集合（paths）。
        # found：查询或匹配结果；此处设为 空字典。
        wanted, found = set(paths), {}
        # 遍历 生成整数遍历范围（0, 计算长度（paths））；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        for i in range(0, len(paths), 200):
            # 遍历 调用 self._git('ls-tree', '-r', '-z', '--full-tree', commit, '--',…（文本 '\x00…；逐项处理以保留条目之间的对应关系。
            # 循环变量 row：当前行。
            for row in self._git("ls-tree", "-r", "-z", "--full-tree", commit, "--", *paths[i:i + 200]).split("\0"):
                # meta：会话统计与状态元数据；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                # _：内部辅助操作；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                # path：文件或资源路径；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                meta, _, path = row.partition("\t")
                # 分支条件：path 属于 wanted。
                if path in wanted:
                    # mode：当前处理模式；此处设为 按分隔符拆分文本：meta（文本 ' '）。
                    # oid：对象标识；此处设为 按分隔符拆分文本：meta（文本 ' '）。
                    mode, _, oid = meta.split(" ")
                    # 更新 found[path]，写入 包含 2 项的元组。
                    found[path] = (mode, oid)
        # 将 found 返回给调用方；本函数到此结束。
        return found

    # _blob：blob；封装逐轮文件快照中的这一处理环节。
    # 参数 oid：对象标识。
    def _blob(self, oid: str) -> bytes:
        # env：子进程环境变量；此处设为 遍历并筛选后生成 v。
        # 推导式变量 k：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 os.environ.items() 逐项取得；仅在本推导式中使用。
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 5 项的列表） 得到的结果。
        out = subprocess.run([*GIT, f"--git-dir={self.git_dir}", "cat-file", "blob", oid], capture_output=True,
                             timeout=TIMEOUT_S, env=env)
        # 分支条件：out.returncode 不等于 0。
        if out.returncode != 0:
            # 抛出 调用 SnapshotError（移除首尾指定字符：out.stderr.decode('utf-8', 'replace') …） 得到的结果，让上层按错误路径处理。
            raise SnapshotError(out.stderr.decode("utf-8", "replace").strip()[:500])
        # 将 out.stdout 返回给调用方；本函数到此结束。
        return out.stdout

    # _text：文本；封装逐轮文件快照中的这一处理环节。
    # 参数 version：版本。
    def _text(self, version: Any) -> bytes | None:
        """A version's bytes when lines can be merged: not absent, binary, a link or a nested repository."""
        # 分支条件：调用 isinstance（version, tuple） 得到的结果。
        if isinstance(version, tuple):
            # 更新 version，采用 按 version 中 0 对应的部分 属于 包含 2 项的元组 选择两个候选值之一。
            version = self._blob(version[1]) if version[0] in ("100644", "100755") else None
        # 将 按 调用 isinstance（version, bytes） 得到的结果 且 b'\x00… 选择两个候选值之一 返回给调用方；本函数到此结束。
        return version if isinstance(version, bytes) and b"\0" not in version else None

    # _merge：合并；封装逐轮文件快照中的这一处理环节。
    # 参数 ours：ours。
    # 参数 base：基准路径或基准状态。
    # 参数 theirs：另一方内容。
    def _merge(self, ours: Any, base: Any, theirs: Any) -> bytes | None:
        """*ours* with the change from *base* to *theirs* applied, or None when they overlap."""
        # texts：待合并文本集合；此处设为 遍历并筛选后生成 self._text(v)。
        # 推导式变量 v：从 (ours, base, theirs) 逐项取得；仅在本推导式中使用。
        texts = [self._text(v) for v in (ours, base, theirs)]
        # 分支条件：调用 any（遍历并筛选后生成 t is None） 得到的结果。
        # 推导式变量 t：从 texts 逐项取得；仅在本推导式中使用。
        if any(t is None for t in texts):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 进入受管理区域：调用 tempfile.TemporaryDirectory 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 tmp：临时。
        with tempfile.TemporaryDirectory(prefix="freehand-merge-") as tmp:
            # names：名称集合；此处设为 空列表。
            names = []
            # 遍历 对齐多个序列（包含 3 项的元组, texts）；逐项处理以保留条目之间的对应关系。
            # 循环变量 name：当前名称。
            # 循环变量 data：本次读写的数据。
            for name, data in zip(("current", "turn-end", "turn-start"), texts):
                # (Path(tmp) / name).write_bytes：将原始字节保存到磁盘。
                (Path(tmp) / name).write_bytes(data)
                # names.append：追加到集合，留给后续步骤处理。
                names.append(str(Path(tmp) / name))
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 4 项的列表） 得到的结果。
                out = subprocess.run([*GIT, "merge-file", "-p", *names], capture_output=True, timeout=TIMEOUT_S)
            # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
            except (OSError, subprocess.SubprocessError):
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
        # 将 按 out.returncode 等于 0 选择两个候选值之一 返回给调用方；本函数到此结束。
        return out.stdout if out.returncode == 0 else None

    # changes_since：变更起点；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    def changes_since(self, commit: str) -> list[tuple[str, str]]:
        """(status, path) for every file that differs between *commit* and the files now: A added, M modified,
        D deleted since the checkpoint."""
        # now：当前时刻；此处设为 调用 self._commit（文本 'now'） 得到的结果。
        now = self._commit("now")
        # out：逐步构建的输出；此处设为 调用 self._git（文本 'diff', 文本 '--name-status'） 得到的结果。
        out = self._git("diff", "--name-status", "--no-renames", "-z", commit, now)
        # parts：拆分后的内容片段；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 out.split('\x00') 逐项取得；仅在本推导式中使用。
        parts = [p for p in out.split("\0") if p]
        # 将 遍历并筛选后生成 (parts[i], parts[i + 1]) 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 range(0, len(parts) - 1, 2) 逐项取得；仅在本推导式中使用。
        return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]

    # diff：差异；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 to：转为。
    # 参数 max_chars：允许保留的字符数。
    # 参数 path：文件或资源路径。
    # 参数 paths：待处理路径集合。
    def diff(self, commit: str, to: str | None = None, max_chars: int = 400_000, path: str = "",
             paths: list[str] | None = None) -> dict[str, Any]:
        """What changed between *commit* and *to* (the files now when None): each file with its status and line
        counts, and the unified diff (cut at *max_chars*). *path* narrows it to a file or a folder."""
        # spec：协议配置；此处设为 按 path 选择两个候选值之一。
        # 推导式变量 p：从 paths 逐项取得；仅在本推导式中使用。
        spec = ["--", path] if path else ["--", *(f":(literal){p}" for p in paths)] if paths else []
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # 更新 to，采用 to 或 调用 self._commit（文本 'now'） 得到的结果。
            to = to or self._commit("now")
            # status：操作状态；此处设为 构造字典副本或新字典（遍历并筛选后生成 reversed(pair)）。
            # 推导式变量 pair：从 self._pairs(self._git('diff', '--name-status', '--no-r… 逐项取得；仅在本推导式中使用。
            status = dict(reversed(pair) for pair in self._pairs(
                self._git("diff", "--name-status", "--no-renames", "-z", commit, to, *spec)))
            # files：文件集合；此处设为 空列表。
            files = []
            # 遍历 调用 self._git('diff', '--numstat', '--no-renames', '-z', commit, …（文本 '\x00…；逐项处理以保留条目之间的对应关系。
            # 循环变量 row：当前行。
            for row in self._git("diff", "--numstat", "--no-renames", "-z", commit, to, *spec).split("\0"):
                # added：新加入的内容；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                # _：内部辅助操作；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                # rest：剩余待处理内容；此处设为 调用 row.partition（文本 '\t'） 得到的结果。
                added, _, rest = row.partition("\t")
                # deleted：已删除；此处设为 调用 rest.partition（文本 '\t'） 得到的结果。
                deleted, _, path = rest.partition("\t")
                # 分支条件：path。
                if path:
                    # files.append：追加到集合，留给后续步骤处理。
                    files.append({"path": path, "status": status.get(path, "M"), "binary": added == "-",
                                  "added": int(added) if added.isdigit() else 0,
                                  "deleted": int(deleted) if deleted.isdigit() else 0})
            # patch：待处理差异或补丁；此处设为 按 max_chars 选择两个候选值之一。
            patch = (self._git("diff", "--no-renames", "--no-color", "--no-ext-diff", "--unified=3", commit, to, *spec)
                     if max_chars else "")
        # cut：截断或切分位置；此处设为 计算长度（patch） 大于 max_chars。
        cut = len(patch) > max_chars
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"commit": commit, "to": to, "files": files, "patch": patch[:max_chars], "cut": cut}

    # _pairs：配对；封装逐轮文件快照中的这一处理环节。
    # 参数 out：逐步构建的输出。
    @staticmethod
    def _pairs(out: str) -> list[tuple[str, str]]:
        # parts：拆分后的内容片段；此处设为 遍历并筛选后生成 p。
        # 推导式变量 p：从 out.split('\x00') 逐项取得；仅在本推导式中使用。
        parts = [p for p in out.split("\0") if p]
        # 将 遍历并筛选后生成 (parts[i], parts[i + 1]) 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 range(0, len(parts) - 1, 2) 逐项取得；仅在本推导式中使用。
        return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]

    # undo：undo；封装逐轮文件快照中的这一处理环节。
    # 参数 require_end：require结束。
    # 参数 force：是否强制尝试此操作。
    def undo(self, require_end: bool = False,
             force: bool = False) -> tuple[dict[str, Any], list[tuple[str, str]]] | None:
        """Take back the last turn's edits and drop its checkpoint. Returns (checkpoint, changes), or None."""
        # entries：记录列表；此处设为 调用 self.entries 得到的结果。
        entries = self.entries()
        # 分支条件：entries 不成立。
        if not entries:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # last：最后一项或上次状态；此处设为 entries 中 -1 对应的部分。
        last = entries[-1]
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # planned：计划结果；此处设为 调用 self.plan（包含 1 项的列表） 得到的结果。
            planned = self.plan([last])
            # 分支条件：require_end 且 planned 是同一对象 空值 None。
            if require_end and planned is None:
                # 抛出 调用 SnapshotError（文本 'This checkpoint has no recorded turn e…） 得到的结果，让上层按错误路径处理。
                raise SnapshotError("This checkpoint has no recorded turn end. Its authorship cannot be established; "
                                    "inspect the diff and restore individual files in Git instead.")
            # changes：待应用的变更；此处设为 按 planned 是同一对象 空值 None 选择两个候选值之一。
            changes = self._restore(last["commit"]) if planned is None else self._apply(*planned, force=force)
            # self._save：执行保存，传入 entries 中 :-1 对应的部分。
            self._save(entries[:-1])
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return last, changes

    # preview_restore_to：预览恢复转为；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    def preview_restore_to(self, commit: str) -> list[dict[str, Any]]:
        """What rewinding to *commit* would do to each file, without doing it: its status and line counts, and
        whether someone else's change in it is "kept" or in "conflict" with the turns' own edits."""
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # entries：记录列表；此处设为 调用 self.entries 得到的结果。
            entries = self.entries()
            # at：当前处理位置或索引；此处设为 调用 next（遍历并筛选后生成 i, 计算长度（entries）） 得到的结果。
            # 推导式变量 i：从 enumerate(entries) 逐项取得；仅在本推导式中使用。
            # 推导式变量 e：从 enumerate(entries) 逐项取得；仅在本推导式中使用。
            at = next((i for i, e in enumerate(entries) if e["commit"] == commit), len(entries))
            # planned：计划结果；此处设为 调用 self.plan（entries 中 at: 对应的部分） 得到的结果。
            planned = self.plan(entries[at:])
            # 分支条件：planned 是同一对象 空值 None。
            if planned is None:
                # 抛出 调用 SnapshotError（文本 'These checkpoints have no recorded tur…） 得到的结果，让上层按错误路径处理。
                raise SnapshotError("These checkpoints have no recorded turn end. Use Git to restore reviewed files.")
            # now：当前时刻；此处设为 planned。
            # steps：步骤；此处设为 planned。
            now, steps = planned
            # current：当前有效对象；此处设为 调用 self._tree（now, 遍历并筛选后生成 path） 得到的结果。
            # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
            current = self._tree(now, [path for path, *_ in steps])
            # self._check_restore：执行检查恢复，传入 遍历并筛选后生成 (_status(current.get(path), result), path)。
            # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 result：从 steps 逐项取得；仅在本推导式中使用。
            self._check_restore([(_status(current.get(path), result), path) for path, _, result, _ in steps])
            # stats：统计；此处设为 空字典。
            stats: dict[str, dict[str, Any]] = {}
            # 遍历 遍历并筛选后生成 source；逐项处理以保留条目之间的对应关系。
            # 循环变量 source：原始来源。
            # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 how：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 result：从 steps 逐项取得；仅在本推导式中使用。
            # 推导式变量 source：从 steps 逐项取得；仅在本推导式中使用。
            for source in {source for _, how, result, source in steps if not isinstance(result, bytes)}:
                # paths：待处理路径集合；此处设为 遍历并筛选后生成 path。
                # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
                # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
                # 推导式变量 result：从 steps 逐项取得；仅在本推导式中使用。
                # 推导式变量 s：从 steps 逐项取得；仅在本推导式中使用。
                paths = [path for path, _, result, s in steps if s == source and not isinstance(result, bytes)]
                # stats.update：合并新字段或新成员。
                # 推导式变量 f：从 self.diff(now, source, max_chars=0, paths=paths)['file… 逐项取得；仅在本推导式中使用。
                stats.update({f["path"]: f for f in self.diff(now, source, max_chars=0, paths=paths)["files"]})
            # files：文件集合；此处设为 空列表。
            files = []
            # 遍历 steps；逐项处理以保留条目之间的对应关系。
            # 循环变量 path：文件或资源路径。
            # 循环变量 how：处理方式。
            # 循环变量 result：处理结果。
            # 循环变量 _：内部辅助操作。
            for path, how, result, _ in steps:
                # row：当前行；此处设为 按字段组织的字典。
                row = {"path": path, "status": _status(current.get(path), result), "kept": how == "kept",
                       "conflict": how == "conflict", "binary": False, "added": 0, "deleted": 0}
                # 分支条件：调用 isinstance（result, bytes） 得到的结果。
                if isinstance(result, bytes):
                    # old：旧值或旧状态；此处设为 调用 self._text（从 current 读取键 path，缺失时得到 None） 得到的结果 或 b''。
                    old = self._text(current.get(path)) or b""
                    # row.update：合并新字段或新成员。
                    row.update(zip(("added", "deleted"), _counts(old, result)))
                # 分支条件：path 属于 stats。
                elif path in stats:
                    # row.update：合并新字段或新成员。
                    # 推导式变量 k：从 ('binary', 'added', 'deleted') 逐项取得；仅在本推导式中使用。
                    row.update({k: stats[path][k] for k in ("binary", "added", "deleted")})
                # files.append：追加到集合，留给后续步骤处理。
                files.append(row)
            # 将 files 返回给调用方；本函数到此结束。
            return files

    # restore_to：恢复转为；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 require_end：require结束。
    # 参数 force：是否强制尝试此操作。
    def restore_to(self, commit: str, require_end: bool = False, force: bool = False) -> list[tuple[str, str]]:
        """Rewind: take back the edits of the turns from *commit* on, which and the later checkpoints are dropped.
        A change someone else made to the same lines stops it (SnapshotConflict) unless *force*; the files as they
        were are then in `overwritten` for restore_paths()."""
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # entries：记录列表；此处设为 调用 self.entries 得到的结果。
            entries = self.entries()
            # at：当前处理位置或索引；此处设为 调用 next（遍历并筛选后生成 i, 计算长度（entries）） 得到的结果。
            # 推导式变量 i：从 enumerate(entries) 逐项取得；仅在本推导式中使用。
            # 推导式变量 e：从 enumerate(entries) 逐项取得；仅在本推导式中使用。
            at = next((i for i, e in enumerate(entries) if e["commit"] == commit), len(entries))
            # planned：计划结果；此处设为 调用 self.plan（entries 中 at: 对应的部分） 得到的结果。
            planned = self.plan(entries[at:])
            # 分支条件：require_end 且 planned 是同一对象 空值 None。
            if require_end and planned is None:
                # 抛出 调用 SnapshotError（文本 'These checkpoints have no recorded tur…） 得到的结果，让上层按错误路径处理。
                raise SnapshotError("These checkpoints have no recorded turn end. Use Git to restore reviewed files.")
            # changes：待应用的变更；此处设为 按 planned 是同一对象 空值 None 选择两个候选值之一。
            changes = self._restore(commit) if planned is None else self._apply(*planned, force=force)
            # self._save：执行保存，传入 entries 中 :at 对应的部分。
            self._save(entries[:at])
        # 将 changes 返回给调用方；本函数到此结束。
        return changes

    # _apply：apply；封装逐轮文件快照中的这一处理环节。
    # 参数 now：当前时刻。
    # 参数 steps：步骤。
    # 参数 force：是否强制尝试此操作。
    def _apply(self, now: str, steps: list[tuple[str, str, Any, str]], force: bool = False) -> list[tuple[str, str]]:
        # conflicts：conflicts；此处设为 遍历并筛选后生成 path。
        # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
        # 推导式变量 how：从 steps 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
        conflicts = [path for path, how, _, _ in steps if how == "conflict"]
        # 分支条件：conflicts 且 force 不成立。
        if conflicts and not force:
            # 抛出 调用 SnapshotConflict（conflicts） 得到的结果，让上层按错误路径处理。
            raise SnapshotConflict(conflicts)
        # current：当前有效对象；此处设为 调用 self._tree（now, 遍历并筛选后生成 path） 得到的结果。
        # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
        current = self._tree(now, [path for path, *_ in steps])
        # changes：待应用的变更；此处设为 遍历并筛选后生成 (_status(current.get(path), result), path)。
        # 推导式变量 path：从 steps 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 steps 逐项取得；仅在本推导式中使用。
        # 推导式变量 result：从 steps 逐项取得；仅在本推导式中使用。
        changes = [(_status(current.get(path), result), path) for path, _, result, _ in steps]
        # self._check_restore：执行检查恢复，传入 changes。
        self._check_restore(changes)
        # by_source：依据来源；此处设为 空字典。
        by_source: dict[str, list[str]] = {}
        # 遍历 steps；逐项处理以保留条目之间的对应关系。
        # 循环变量 path：文件或资源路径。
        # 循环变量 _：内部辅助操作。
        # 循环变量 result：处理结果。
        # 循环变量 source：原始来源。
        for path, _, result, source in steps:
            # 分支条件：result 是同一对象 空值 None。
            if result is None:
                # self._remove：执行移除，传入 path。
                self._remove(path)
            # 分支条件：调用 isinstance（result, bytes） 得到的结果。
            elif isinstance(result, bytes):
                # self._clear_dir：执行清空目录，传入 path。
                self._clear_dir(path)
                # safepath.write_bytes：将原始字节保存到磁盘。
                safepath.write_bytes(self.workdir, self.workdir / path, result)
            else:
                # self._clear_dir：执行清空目录，传入 path。
                self._clear_dir(path)
                # by_source.setdefault(source, []).append：追加到集合，留给后续步骤处理。
                by_source.setdefault(source, []).append(path)
        # 遍历 调用 by_source.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 paths：待处理路径集合。
        for source, paths in by_source.items():
            # 遍历 生成整数遍历范围（0, 计算长度（paths））；逐项处理以保留条目之间的对应关系。
            # 循环变量 i：当前遍历位置。
            for i in range(0, len(paths), 200):
                # self._git：执行Git，传入 文本 'checkout', source, 文本 '--', *(f':(literal){p}' for p in path…。
                # 推导式变量 p：从 paths[i:i + 200] 逐项取得；仅在本推导式中使用。
                self._git("checkout", source, "--", *(f":(literal){p}" for p in paths[i:i + 200]))
        # The files as they were, should the person want back what the overwrite replaced.
        # self.overwritten：overwritten；此处设为 按 conflicts 选择两个候选值之一。
        self.overwritten = (now, conflicts) if conflicts else None
        # 将 changes 返回给调用方；本函数到此结束。
        return changes

    # restore_paths：只恢复用户选定的路径，不把整份快照无差别覆盖回去。
    # 参数 commit：Git 提交标识。
    # 参数 paths：待处理路径集合。
    def restore_paths(self, commit: str, paths: list[str]) -> list[tuple[str, str]]:
        """Put back only *paths*, of the files that changed since *commit*; the checkpoint stays."""
        # wanted：期望值；此处设为 构造去重集合（paths）。
        wanted = set(paths)
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # 将 调用 self._restore（commit, 遍历并筛选后生成 c） 得到的结果 返回给调用方；本函数到此结束。
            # 推导式变量 c：从 self.changes_since(commit) 逐项取得；仅在本推导式中使用。
            return self._restore(commit, [c for c in self.changes_since(commit) if c[1] in wanted])

    # restore：恢复；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    def restore(self, commit: str) -> list[tuple[str, str]]:
        """Put back every file that changed since *commit*. Returns those changes."""
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # 将 调用 self._restore（commit） 得到的结果 返回给调用方；本函数到此结束。
            return self._restore(commit)

    # _check_restore：恢复前核对当前文件是否符合预期，发现后续用户改动时报告冲突。
    # 参数 changes：待应用的变更。
    def _check_restore(self, changes: list[tuple[str, str]]) -> None:
        """Gitlinks save commit IDs, not the repositories that a directory replacement would erase."""
        # check：检查；封装逐轮文件快照中的这一处理环节。
        # 参数 directory：目标目录。
        def check(directory: Path) -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # (directory / '.git').lstat：执行lstat，传入 。
                (directory / ".git").lstat()
            # 捕获 (FileNotFoundError, NotADirectoryError)，在此执行对应的处理策略。
            except (FileNotFoundError, NotADirectoryError):
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # path：文件或资源路径；此处设为 调用 directory.relative_to(self.workdir).as_posix 得到的结果。
            path = directory.relative_to(self.workdir).as_posix()
            # 抛出 调用 SnapshotError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise SnapshotError(f"Cannot restore files: nested Git repository at {path}. "
                                "The checkpoint does not contain its files or history. "
                                "No files were changed; checkpoints were kept. "
                                "Restore other files individually or use Git for this repository.")

        # unreadable：unreadable；封装逐轮文件快照中的这一处理环节。
        # 参数 error：捕获的错误或错误数据。
        def unreadable(error: OSError) -> None:
            # 抛出 error，让上层按错误路径处理。
            raise error

        # checked：checked；此处设为 构造去重集合。
        checked: set[Path] = set()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 遍历 changes；逐项处理以保留条目之间的对应关系。
            # 循环变量 _：内部辅助操作。
            # 循环变量 path：文件或资源路径。
            for _, path in changes:
                # target：目标位置或对象；此处设为 由 self.workdir / path 计算得到的值。
                target = self.workdir / path
                # Every path is checked before anything changes: a link on the way would carry the restore out of
                # the working folder, so the whole restore is refused rather than done in part.
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # safepath.check_within：执行检查范围内，传入 self.workdir, target。
                    safepath.check_within(self.workdir, target)
                # 捕获 safepath.OutsideRoot，在此执行对应的处理策略。
                except safepath.OutsideRoot:
                    # 抛出 调用 SnapshotError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                    raise SnapshotError(f"Cannot restore files: {path} is reached through a link or lies outside "
                                        f"{self.workdir}. No files were changed; checkpoints were kept.") from None
                # Old file paths can now be inside a repository, even when that repository is not selected.
                # 遍历 target.parents；逐项处理以保留条目之间的对应关系。
                # 循环变量 parent：父级。
                for parent in target.parents:
                    # 分支条件：parent 等于 self.workdir 或 parent 属于 checked。
                    if parent == self.workdir or parent in checked:
                        # 结束当前循环，转到循环后面的处理。
                        break
                    # check：执行检查，传入 parent。
                    check(parent)
                    # checked.add：加入集合，利用集合避免重复。
                    checked.add(parent)
                # 分支条件：调用 target.is_dir 得到的结果 且 调用 target.is_symlink 得到的结果 不成立。
                if target.is_dir() and not target.is_symlink():
                    # Do not follow links: removing a link does not remove the repository it points to.
                    # 遍历 调用 os.walk（target） 得到的结果；逐项处理以保留条目之间的对应关系。
                    # 循环变量 directory：目标目录。
                    for directory, _, _ in os.walk(target, onerror=unreadable, followlinks=False):
                        # check：执行检查，传入 构造路径对象（directory）。
                        check(Path(directory))
        # 捕获 OSError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except OSError as exc:
            # 抛出 调用 SnapshotError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise SnapshotError(f"Cannot check restore paths: {exc}. "
                                "No files were changed; checkpoints were kept.") from None

    # _remove：移除；封装逐轮文件快照中的这一处理环节。
    # 参数 path：文件或资源路径。
    def _remove(self, path: str) -> None:
        # target：目标位置或对象；此处设为 由 self.workdir / path 计算得到的值。
        target = self.workdir / path
        # safepath.remove：执行移除，传入 self.workdir, target。
        safepath.remove(self.workdir, target)
        # parent：父级；此处设为 target.parent。
        parent = target.parent
        # 循环条件：parent 不等于 self.workdir 且 调用 parent.is_symlink 得到的结果 不成立 且 调用 parent.is_dir 得到的结果 且 调用
        # any（pa…；退出由条件变化、break 或返回控制。
        while parent != self.workdir and not parent.is_symlink() and parent.is_dir() and not any(parent.iterdir()):
            # parent.rmdir：执行rmdir，传入 。
            parent.rmdir()
            # 更新 parent，采用 parent.parent。
            parent = parent.parent

    # _clear_dir：清空目录；封装逐轮文件快照中的这一处理环节。
    # 参数 path：文件或资源路径。
    def _clear_dir(self, path: str) -> None:
        # target：目标位置或对象；此处设为 由 self.workdir / path 计算得到的值。
        target = self.workdir / path
        # 分支条件：调用 target.is_dir 得到的结果 且 调用 target.is_symlink 得到的结果 不成立。
        if target.is_dir() and not target.is_symlink():
            # safepath.remove：执行移除，传入 self.workdir, target。
            safepath.remove(self.workdir, target)

    # _restore：恢复；封装逐轮文件快照中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 changes：待应用的变更。
    def _restore(self, commit: str, changes: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
        # 分支条件：changes 是同一对象 空值 None。
        if changes is None:
            # 更新 changes，采用 调用 self.changes_since（commit） 得到的结果。
            changes = self.changes_since(commit)
        # self._check_restore：执行检查恢复，传入 changes。
        self._check_restore(changes)
        # to_checkout：转为checkout；此处设为 空列表。
        to_checkout: list[str] = []
        # 遍历 changes；逐项处理以保留条目之间的对应关系。
        # 循环变量 status：操作状态。
        # 循环变量 path：文件或资源路径。
        for status, path in changes:
            # 分支条件：status 等于 文本 'A'。
            if status == "A":
                # self._remove：执行移除，传入 path。
                self._remove(path)
            else:
                # self._clear_dir：执行清空目录，传入 path。
                self._clear_dir(path)
                # to_checkout.append：追加到集合，留给后续步骤处理。
                to_checkout.append(path)
        # 遍历 生成整数遍历范围（0, 计算长度（to_checkout））；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        for i in range(0, len(to_checkout), 200):
            # self._git：执行Git，传入 文本 'checkout', commit, 文本 '--', *(f':(literal){p}' for p in to_c…。
            # 推导式变量 p：从 to_checkout[i:i + 200] 逐项取得；仅在本推导式中使用。
            self._git("checkout", commit, "--", *(f":(literal){p}" for p in to_checkout[i:i + 200]))
        # 将 changes 返回给调用方；本函数到此结束。
        return changes


# _status：状态；封装逐轮文件快照中的这一处理环节。
# 参数 now：当前时刻。
# 参数 result：处理结果。
def _status(now: Any, result: Any) -> str:
    """As changes_since() says it: A (the file is there now, and goes), D (it is not, and comes back), M."""
    # 将 按 now 是同一对象 空值 None 选择两个候选值之一 返回给调用方；本函数到此结束。
    return "D" if now is None else "A" if result is None else "M"


# _counts：数量；封装逐轮文件快照中的这一处理环节。
# 参数 old：旧值或旧状态。
# 参数 new：新值或新状态。
def _counts(old: bytes, new: bytes) -> tuple[int, int]:
    # added：新加入的内容；此处设为 0。
    # deleted：已删除；此处设为 0。
    added = deleted = 0
    # 遍历 调用 difflib.SequenceMatcher(None, old.splitlines(), new.splitline… 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 op：操作码。
    # 循环变量 i1：i1。
    # 循环变量 i2：i2。
    # 循环变量 j1：j1。
    # 循环变量 j2：j2。
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(),
                                                      autojunk=False).get_opcodes():
        # 更新 deleted：deleted += i2 - i1 if op in ('replace', 'delete') else 0；在原有值上应用本次变化。
        deleted += (i2 - i1) if op in ("replace", "delete") else 0
        # 更新 added：added += j2 - j1 if op in ('replace', 'insert') else 0；在原有值上应用本次变化。
        added += (j2 - j1) if op in ("replace", "insert") else 0
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return added, deleted


# _literal：字面值；封装逐轮文件快照中的这一处理环节。
# 参数 path：文件或资源路径。
def _literal(path: str) -> str:
    """A path as a gitignore pattern that matches only itself."""
    # out：逐步构建的输出；此处设为 拼接片段：''（遍历并筛选后生成 '\\' + ch if ch in '*?[]\\!#' else ch）。
    # 推导式变量 ch：从 path 逐项取得；仅在本推导式中使用。
    out = "".join("\\" + ch if ch in "*?[]\\!#" else ch for ch in path)
    # 将 按 调用 out.endswith（文本 ' '） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return out[:-1] + "\\ " if out.endswith(" ") else out
