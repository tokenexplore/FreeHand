# 中文导读｜终端输入辅助：处理斜杠命令、文件补全、图片路径和用户主动执行的感叹号命令。
# 主流程：索引项目文件 → 根据光标提供候选 → 提取消息里的图片 → 必要时启动用户 shell 并收集输出。
# 设计原因：补全和图片识别不替用户提交内容；进程停止以进程组为单位，避免只结束外壳却留下子进程。
"""What the person types: slash-command and @file completion, image paths in a message, and `!command`."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Any, Iterable

from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import FileHistory

from freehand import attachments
from freehand.runtime.agent import truncate_middle
from freehand.session import GIT

# SKIP_DIRS：skip目录常量，集中定义以保持各处使用一致；此处设为 包含 12 项的集合。
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
             ".tox", ".next", "target"}
# MAX_FILES：最大文件常量，集中定义以保持各处使用一致；此处设为 20000。
MAX_FILES = 20000
# Written by tools, never by a person: left out of @ suggestions even where nothing ignores them (no .gitignore).
# GENERATED：generated常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '(^|/)(__pycache__|\\.pytest_cache|\\.m…） 得到的结果。
GENERATED = re.compile(r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|node_modules)/"
                       r"|\.py[co]$|\.DS_Store$")
# Unquoted, a path runs to the first space a shell would split it at. No-break spaces are not such a space: macOS
# names screenshots "Screenshot 2026-11-03 at 11.27.37\u202fAM.png", and a terminal escapes the plain spaces of a
# dragged-in file but not that one.
# IMAGE_RE：图片re常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\'([^\']+?\\.(?:png|jpe?g|gif|webp))\'…, re…） 得到的结果。
IMAGE_RE = re.compile(r"""'([^']+?\.(?:png|jpe?g|gif|webp))'|"([^"]+?\.(?:png|jpe?g|gif|webp))"|"""
                      r"""((?:[^\s'"\\]|[\u00a0\u202f]|\\.)+\.(?:png|jpe?g|gif|webp))(?=$|[\s,.;:)!?])""", re.I)


# existing：existing；封装终端输入辅助中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 cwd：命令执行的工作目录。
def existing(raw: str, cwd: Path) -> Path | None:
    """The file *raw* names, relative to *cwd* unless absolute; a typed or copied screenshot name with a plain space
    before AM/PM also finds the file macOS wrote with a narrow no-break space there, and the other way round."""
    # path：文件或资源路径；此处设为 调用 Path(raw).expanduser 得到的结果。
    path = Path(raw).expanduser()
    # 更新 path，采用 按 调用 path.is_absolute 得到的结果 选择两个候选值之一。
    path = path if path.is_absolute() else cwd / path
    # 分支条件：检查是否为普通文件：path。
    if path.is_file():
        # 将 path 返回给调用方；本函数到此结束。
        return path
    # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 a：第一个操作数或当前对象。
    # 循环变量 b：第二个操作数或当前对象。
    for a, b in ((" ", "\u202f"), ("\u202f", " ")):
        # other：另一个；此处设为 构造路径对象（调用 re.sub（由 a + '(?=[AP]M\\.\\w+$)' 计算得到的值, b） …）。
        other = Path(re.sub(a + r"(?=[AP]M\.\w+$)", b, str(path)))
        # 分支条件：other 不等于 path 且 检查是否为普通文件：other。
        if other != path and other.is_file():
            # 将 other 返回给调用方；本函数到此结束。
            return other
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# _image_file：图片文件；封装终端输入辅助中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 cwd：命令执行的工作目录。
# 参数 shell_escaped：shellescaped。
def _image_file(raw: str, cwd: Path, *, shell_escaped: bool) -> Path | None:
    """Try the literal filename first: backslashes may be part of a POSIX name or a Windows path separator."""
    # path：文件或资源路径；此处设为 调用 existing（raw, cwd） 得到的结果。
    path = existing(raw, cwd)
    # 分支条件：path 不是同一对象 空值 None。
    if path is not None:
        # 将 path 返回给调用方；本函数到此结束。
        return path
    # 分支条件：调用 PureWindowsPath(raw).is_absolute 得到的结果。
    if PureWindowsPath(raw).is_absolute():
        # Terminal can paste Windows paths into WSL unchanged; wslpath knows the actual drive and UNC mounts.
        # 分支条件：sys.platform 不等于 文本 'linux'。
        if sys.platform != "linux":
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 4 项的列表） 得到的结果。
            out = subprocess.run(["wslpath", "-a", "-u", raw], capture_output=True, text=True, timeout=2)
        # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
        except (OSError, subprocess.SubprocessError):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # translated：translated；此处设为 移除右侧指定字符：out.stdout（文本 '\r\n'）。
        translated = out.stdout.rstrip("\r\n")
        # 分支条件：out.returncode 等于 0 且 调用 Path(translated).is_absolute 得到的结果。
        if out.returncode == 0 and Path(translated).is_absolute():
            # 将 调用 existing（translated, cwd） 得到的结果 返回给调用方；本函数到此结束。
            return existing(translated, cwd)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：shell_escaped。
    if shell_escaped:
        # unescaped：unescaped；此处设为 调用 re.sub（文本 '\\\\(.)', 文本 '\\1'） 得到的结果。
        unescaped = re.sub(r"\\(.)", r"\1", raw)
        # 分支条件：unescaped 不等于 raw。
        if unescaped != raw:
            # 将 调用 existing（unescaped, cwd） 得到的结果 返回给调用方；本函数到此结束。
            return existing(unescaped, cwd)
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# FileIndex：集中管理FileIndex相关状态与操作。
class FileIndex:
    """The project's files for @ completion: `git ls-files` (tracked and untracked, not ignored) in a repository,
    otherwise a walk that skips hidden and dependency directories. Refreshed at most every 15 seconds."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 root：根目录或入口节点。
    def __init__(self, root: Path) -> None:
        # self.root：根目录或入口节点；此处设为 root。
        self.root = root
        # self.files：文件集合；此处设为 空列表。
        self.files: list[str] = []
        # self.dirs：目录；此处设为 空列表。
        self.dirs: list[str] = []
        # self.loaded：loaded；此处设为 0.0。
        self.loaded = 0.0

    # list：列表；封装终端输入辅助中的这一处理环节。
    def list(self) -> list[str]:
        # 分支条件：由 time.time() - self.loaded 计算得到的值 大于 15。
        if time.time() - self.loaded > 15:
            # self.files：文件集合；此处设为 调用 self._scan 得到的结果。
            # self.loaded：loaded；此处设为 读取当前时间戳：time。
            self.files, self.loaded = self._scan(), time.time()
            # the folders the files are in, as "src/" ("look at @src/" is asked as often as about one file)
            # self.dirs：目录；此处设为 排序后生成新列表（遍历并筛选后生成 f.rsplit('/', i)[0] + '/'）。
            # 推导式变量 f：从 self.files 逐项取得；仅在本推导式中使用。
            # 推导式变量 i：从 range(1, f.count('/') + 1) 逐项取得；仅在本推导式中使用。
            self.dirs = sorted({f.rsplit("/", i)[0] + "/" for f in self.files
                                for i in range(1, f.count("/") + 1)})
        # 将 self.files 返回给调用方；本函数到此结束。
        return self.files

    # _scan：scan；封装终端输入辅助中的这一处理环节。
    def _scan(self) -> list[str]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # NUL delimiters preserve names that Git otherwise quotes, including tabs, quotes and backslashes.
            # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 5 项的列表） 得到的结果。
            out = subprocess.run([*GIT, "ls-files", "-z", "-co", "--exclude-standard"],
                                 cwd=self.root, capture_output=True, text=True, timeout=5)
            # 分支条件：out.returncode 等于 0。
            if out.returncode == 0:
                # 将 遍历并筛选后生成 f 中 :MAX_FILES 对应的部分 返回给调用方；本函数到此结束。
                # 推导式变量 f：从 out.stdout.split('\x00') 逐项取得；仅在本推导式中使用。
                return [f for f in out.stdout.split("\0") if f and not GENERATED.search(f)][:MAX_FILES]
        # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
        except (OSError, subprocess.SubprocessError):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # found：查询或匹配结果；此处设为 空列表。
        found: list[str] = []
        # 遍历 调用 os.walk（self.root） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 dirpath：dirpath。
        # 循环变量 dirnames：dirnames。
        # 循环变量 filenames：filenames。
        for dirpath, dirnames, filenames in os.walk(self.root):
            # 更新 dirnames[:]，写入 遍历并筛选后生成 d。
            # 推导式变量 d：从 dirnames 逐项取得；仅在本推导式中使用。
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            # rel：rel；此处设为 调用 os.path.relpath（dirpath, self.root） 得到的结果。
            rel = os.path.relpath(dirpath, self.root)
            # 更新 found：found += [p for p in (f if rel == '.' else f'{rel}/{f}' for f…；在原有值上应用本次变化。
            # 推导式变量 p：从 (f if rel == '.' else f'{rel}/{f}' for f in filenames) 逐项取得；仅在本推导式中使用。
            # 推导式变量 f：从 filenames 逐项取得；仅在本推导式中使用。
            found += [p for p in (f if rel == "." else f"{rel}/{f}" for f in filenames) if not GENERATED.search(p)]
            # 分支条件：计算长度（found） 不小于 MAX_FILES。
            if len(found) >= MAX_FILES:
                # 结束当前循环，转到循环后面的处理。
                break
        # 将 found 中 :MAX_FILES 对应的部分 返回给调用方；本函数到此结束。
        return found[:MAX_FILES]

    # matches：匹配集合；封装终端输入辅助中的这一处理环节。
    # 参数 query：查询参数或搜索文本。
    # 参数 limit：本次操作上限。
    def matches(self, query: str, limit: int = 30) -> list[str]:
        # q：当前查询或队列；此处设为 转成小写便于比较：query。
        q = query.lower()

        # rank：rank；封装终端输入辅助中的这一处理环节。
        # 参数 path：文件或资源路径。
        def rank(path: str) -> int | None:
            # p：当前路径或处理对象；此处设为 转成小写便于比较：path。
            # base：基准路径或基准状态；此处设为 转成小写便于比较：path.rsplit('/', 1)[-1]。
            p, base = path.lower(), path.rsplit("/", 1)[-1].lower()
            # 分支条件：调用 p.startswith（q） 得到的结果。
            if p.startswith(q):
                # 将 0 返回给调用方；本函数到此结束。
                return 0
            # 分支条件：调用 base.startswith（q） 得到的结果。
            if base.startswith(q):
                # 将 1 返回给调用方；本函数到此结束。
                return 1
            # 分支条件：q 属于 base。
            if q in base:
                # 将 2 返回给调用方；本函数到此结束。
                return 2
            # 分支条件：q 属于 p。
            if q in p:
                # 将 3 返回给调用方；本函数到此结束。
                return 3
            # it：当前条目或迭代器；此处设为 调用 iter（p） 得到的结果。
            it = iter(p)
            # 将 按 调用 all（遍历并筛选后生成 ch in it） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
            # 推导式变量 ch：从 q 逐项取得；仅在本推导式中使用。
            return 4 if all(ch in it for ch in q) else None     # the letters in order: a loose fuzzy match

        # files：文件集合；此处设为 构造列表：self。
        files = self.list()
        # scored：scored；此处设为 遍历并筛选后生成 (r, len(p), p)。
        # 推导式变量 p：从 files + self.dirs 逐项取得；仅在本推导式中使用。
        # 推导式变量 r：从 [rank(p.rstrip('/'))] 逐项取得；仅在本推导式中使用。
        scored = [(r, len(p), p) for p in files + self.dirs for r in [rank(p.rstrip("/"))] if r is not None]
        # 将 遍历并筛选后生成 p 返回给调用方；本函数到此结束。
        # 推导式变量 _：从 sorted(scored)[:limit] 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 sorted(scored)[:limit] 逐项取得；仅在本推导式中使用。
        return [p for _, _, p in sorted(scored)[:limit]]


# ProjectHistory：集中管理ProjectHistory相关状态与操作。
class ProjectHistory(FileHistory):
    """What was sent, from every folder, in one file (FileHistory's format, each entry's comment line naming the
    folder it was sent from): ↑ and Ctrl-R go through this folder's messages first, newest first, then the rest."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 filename：filename。
    # 参数 cwd：命令执行的工作目录。
    def __init__(self, filename: str, cwd: Path) -> None:
        # self.cwd：命令执行的工作目录；此处设为 转换成文本（cwd）。
        self.cwd = str(cwd)
        # super().__init__：执行init，传入 filename。
        super().__init__(filename)

    # load_history_strings：加载历史strings；封装终端输入辅助中的这一处理环节。
    def load_history_strings(self) -> Iterable[str]:
        # here：当前位置；此处设为 空列表。
        here: list[str] = []
        # elsewhere：elsewhere；此处设为 空列表。
        elsewhere: list[str] = []
        # lines：文本行集合；此处设为 空列表。
        lines: list[str] = []
        # where：目标位置；此处设为 文本 ''。
        where = ""

        # add：加入；封装终端输入辅助中的这一处理环节。
        def add() -> None:
            # 分支条件：lines。
            if lines:
                # (here if where == self.cwd else elsewhere).append：追加到集合，留给后续步骤处理。
                (here if where == self.cwd else elsewhere).append("".join(lines)[:-1])

        # 分支条件：检查路径是否存在：os.path（self.filename）。
        if os.path.exists(self.filename):
            # 进入受管理区域：调用 open（self.filename, 文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(self.filename, "rb") as f:
                # 遍历 f；逐项处理以保留条目之间的对应关系。
                # 循环变量 raw：尚未解析或规范化的原始输入。
                for raw in f:
                    # line：当前一行文本；此处设为 把字节解码为文本：raw（文本 'utf-8'）。
                    line = raw.decode("utf-8", errors="replace")
                    # 分支条件：调用 line.startswith（文本 '+'） 得到的结果。
                    if line.startswith("+"):
                        # lines.append：追加到集合，留给后续步骤处理。
                        lines.append(line[1:])
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
                    # add：加入集合，利用集合避免重复。
                    add()
                    # 更新 lines，采用 空列表。
                    lines = []
                    # 分支条件：调用 line.startswith（文本 '# '） 得到的结果。
                    if line.startswith("# "):
                        # 更新 where，采用 按 文本 ' · ' 属于 line 选择两个候选值之一。
                        where = line[2:].split(" · ", 1)[1].strip() if " · " in line else ""
            # add：加入集合，利用集合避免重复。
            add()
        # 将 由 list(reversed(here)) + list(reversed(elsewhere)) 计算得到的值 返回给调用方；本函数到此结束。
        return list(reversed(here)) + list(reversed(elsewhere))          # newest first: this folder's are newer

    # store_string：store字符串；封装终端输入辅助中的这一处理环节。
    # 参数 string：字符串。
    def store_string(self, string: str) -> None:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import datetime
        # 进入受管理区域：调用 open（self.filename, 文本 'ab'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.filename, "ab") as f:
            # f.write：把内容写到目标流。
            f.write(f"\n# {datetime.datetime.now()} · {self.cwd}\n".encode("utf-8", errors="replace"))
            # 遍历 按分隔符拆分文本：string（文本 '\n'）；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in string.split("\n"):
                # f.write：把内容写到目标流。
                f.write(f"+{line}\n".encode("utf-8", errors="replace"))


# InputCompleter：集中管理InputCompleter相关状态与操作。
class InputCompleter(Completer):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 commands：命令集合。
    # 参数 files：文件集合。
    def __init__(self, commands: Iterable[str], files: FileIndex) -> None:
        # self.commands：命令集合；此处设为 排序后生成新列表（commands）。
        self.commands = sorted(commands)
        # self.files：文件集合；此处设为 files。
        self.files = files

    # get_completions：获取completions；封装终端输入辅助中的这一处理环节。
    # 参数 document：文档。
    # 参数 complete_event：完成事件。
    def get_completions(self, document: Any, complete_event: Any) -> Iterable[Completion]:
        # text：当前文本；此处设为 document.text_before_cursor。
        text = document.text_before_cursor
        # 分支条件：调用 text.startswith（文本 '/'） 得到的结果 且 文本 ' ' 不属于 text。
        if text.startswith("/") and " " not in text:
            # 遍历 self.commands；逐项处理以保留条目之间的对应关系。
            # 循环变量 cmd：待启动命令。
            for cmd in self.commands:
                # 分支条件：调用 cmd.startswith（text） 得到的结果。
                if cmd.startswith(text):
                    # 逐项产出 调用 Completion（cmd） 得到的结果，由调用方按需消费。
                    yield Completion(cmd, start_position=-len(text))
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # word：当前单词；此处设为 按 text 且 text[-1].isspace() 不成立 选择两个候选值之一。
        word = text.split()[-1] if text and not text[-1].isspace() else ""
        # 分支条件：调用 word.startswith（文本 '@'） 得到的结果。
        if word.startswith("@"):
            # 遍历 调用 self.files.matches（word 中 1: 对应的部分） 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 path：文件或资源路径。
            for path in self.files.matches(word[1:]):
                # 逐项产出 调用 Completion（由 '@' + path 计算得到的值） 得到的结果，由调用方按需消费。
                yield Completion("@" + path, start_position=-len(word), display=path)


# find_images：查找图片；封装终端输入辅助中的这一处理环节。
# 参数 text：当前文本。
# 参数 cwd：命令执行的工作目录。
# 参数 max_bytes：允许读取的字节数。
# 参数 remaining：剩余量。
def find_images(text: str, cwd: Path, max_bytes: int = attachments.OUTPUT_MAX, *,
                remaining: int = attachments.IMAGES_MAX) -> tuple[list[tuple[Path, bytes]], list[str]]:
    """Return the prepared bytes, so sending never reopens the unoptimized file."""
    # images：随消息携带的图片；此处设为 空列表。
    images: list[tuple[Path, bytes]] = []
    # problems：问题；此处设为 空列表。
    problems: list[str] = []
    # seen：已经遇到的标识集合；此处设为 构造去重集合。
    seen: set[Path] = set()
    # 遍历 调用 IMAGE_RE.finditer（text） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 match：正则匹配结果。
    for match in IMAGE_RE.finditer(text):
        # raw：尚未解析或规范化的原始输入；此处设为 调用 match.group（1） 得到的结果 或 调用 match.group（2） 得到的结果 或 调用 match.group（3） 得到的结果。
        raw = match.group(1) or match.group(2) or match.group(3)
        # path：文件或资源路径；此处设为 调用 _image_file（raw, cwd） 得到的结果。
        path = _image_file(raw, cwd, shell_escaped=match.group(3) is not None)
        # 分支条件：path 是同一对象 空值 None 或 path 属于 seen。
        if path is None or path in seen:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # seen.add：加入集合，利用集合避免重复。
        seen.add(path)
        # 分支条件：计算长度（images） 不小于 remaining。
        if len(images) >= remaining:
            # problems.append：追加到集合，留给后续步骤处理。
            problems.append(f"Only {attachments.IMAGES_MAX} images can be attached per message.")
            # 结束当前循环，转到循环后面的处理。
            break
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # images.append：追加到集合，留给后续步骤处理。
            images.append((path, attachments.prepare(attachments.read(path), max_bytes)))
        # 捕获 (ValueError, OSError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (ValueError, OSError) as exc:
            # problems.append：追加到集合，留给后续步骤处理。
            problems.append(f"{path} was not attached ({exc})")
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return images, problems


# clipboard_image：剪贴板图片；封装终端输入辅助中的这一处理环节。
def clipboard_image() -> bytes | None:
    """The image on the clipboard as PNG bytes, or None. macOS reads it with osascript (PNG, or TIFF converted with
    sips); Linux with wl-paste on Wayland or xclip on X11."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：sys.platform 等于 文本 'darwin'。
        if sys.platform == "darwin":
            # 进入受管理区域：调用 tempfile.TemporaryDirectory 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 tmp：临时。
            with tempfile.TemporaryDirectory() as tmp:
                # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
                # 循环变量 name：当前名称。
                for cls, name in (("PNGf", "clip.png"), ("TIFF", "clip.tiff")):
                    # path：文件或资源路径；此处设为 拼接片段：os.path（tmp, name）。
                    path = os.path.join(tmp, name)
                    # script：script；此处设为 按变量插值得到的文本。
                    script = (f'set f to (open for access POSIX file "{path}" with write permission)\n'
                              f'try\nwrite (the clipboard as «class {cls}») to f\nend try\nclose access f')
                    # subprocess.run：执行运行，传入 包含 3 项的列表。
                    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
                    # 分支条件：按 检查路径是否存在：os.path（path） 选择两个候选值之一。
                    if os.path.getsize(path) if os.path.exists(path) else 0:
                        # 分支条件：cls 等于 文本 'TIFF'。
                        if cls == "TIFF":
                            # png：png；此处设为 拼接片段：os.path（tmp, 文本 'clip.png'）。
                            png = os.path.join(tmp, "clip.png")
                            # subprocess.run：执行运行，传入 包含 7 项的列表。
                            subprocess.run(["sips", "-s", "format", "png", path, "--out", png], capture_output=True,
                                           timeout=10)
                            # 更新 path，采用 png。
                            path = png
                        # data：本次读写的数据；此处设为 读取原始字节：Path(path)。
                        data = Path(path).read_bytes()
                        # 将 data 或 空值 None 返回给调用方；本函数到此结束。
                        return data or None
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 分支条件：从 os.environ 读取键 文本 'WAYLAND_DISPLAY'，缺失时得到 None 且 调用 shutil.which（文本 'wl-paste'） 得到的结果。
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
            # types：types；此处设为 subprocess.run(['wl-paste', '--list-types'], capture_output=T…。
            types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=5).stdout
            # 分支条件：文本 'image/png' 属于 按分隔符拆分文本：types。
            if "image/png" in types.split():
                # 将 subprocess.run(['wl-paste', '--type', 'image/png'], capture_o… 或 空值 None 返回给调用方；本函数到此结束。
                return subprocess.run(["wl-paste", "--type", "image/png"], capture_output=True, timeout=5).stdout or None
        # 分支条件：调用 shutil.which（文本 'xclip'） 得到的结果。
        if shutil.which("xclip"):
            # targets：targets；此处设为 subprocess.run(['xclip', '-selection', 'clipboard', '-t', 'TA…。
            targets = subprocess.run(["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"], capture_output=True,
                                     text=True, timeout=5).stdout
            # 分支条件：文本 'image/png' 属于 按分隔符拆分文本：targets。
            if "image/png" in targets.split():
                # 将 subprocess.run(['xclip', '-selection', 'clipboard', '-t', 'im… 或 空值 None 返回给调用方；本函数到此结束。
                return subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"], capture_output=True,
                                      timeout=5).stdout or None
    # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
    except (OSError, subprocess.SubprocessError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# image_path：图片路径；封装终端输入辅助中的这一处理环节。
# 参数 text：当前文本。
# 参数 cwd：命令执行的工作目录。
def image_path(text: str, cwd: Path) -> Path | None:
    """The image file that *text* names, when the whole text is one path (a file dragged into the terminal)."""
    # raw：尚未解析或规范化的原始输入；此处设为 移除首尾指定字符：text。
    raw = text.strip()
    # quoted：quoted；此处设为 计算长度（raw） 大于 1 且 raw 中 0 对应的部分 等于 raw 中 -1 对应的部分 且 raw 中 0 对应的部分 属于 文本 '\'"'。
    quoted = len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "'\""
    # 分支条件：quoted。
    if quoted:
        # 更新 raw，采用 raw 中 1:-1 对应的部分。
        raw = raw[1:-1]
    # 分支条件：文本 '\n' 属于 raw 或 搜索正则匹配：re（'\\.(png|jpe?g|gif|webp)$', raw） 不成立。
    if "\n" in raw or not re.search(r"\.(png|jpe?g|gif|webp)$", raw, re.I):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 调用 _image_file（raw, cwd） 得到的结果 返回给调用方；本函数到此结束。
    return _image_file(raw, cwd, shell_escaped=not quoted)


# run_shell：运行shell；封装终端输入辅助中的这一处理环节。
# 参数 command：要执行的命令。
# 参数 cwd：命令执行的工作目录。
# 参数 max_chars：允许保留的字符数。
# 参数 started：开始时间。
# 参数 output：输出内容。
def run_shell(command: str, cwd: Path, max_chars: int = 40000,
              started: Any = None, output: list[bytes] | None = None) -> tuple[int, str]:
    """Run the person's own `!command` in their shell environment. Returns (exit code, output, middle-truncated).
    *started* is given the process, so that it can be stopped (the page's Esc); it runs in a group of its own, so
    stopping it stops what it started too. *output* gets the output as it comes, for the screen to show it live."""
    # proc：正在运行的子进程；此处设为 启动可监控的子进程：subprocess（包含 3 项的列表）。
    proc = subprocess.Popen(["bash", "-lc", command], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, start_new_session=True)
    # 分支条件：started。
    if started:
        # started：执行开始时间，传入 proc。
        started(proc)
    # chunks：已收到的数据片段；此处设为 按 output 不是同一对象 空值 None 选择两个候选值之一。
    chunks = output if output is not None else []
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        assert proc.stdout is not None
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # chunk：本次读到的数据片段；此处设为 调用 proc.stdout.read1（65536） 得到的结果。
            chunk = proc.stdout.read1(65536)
            # 分支条件：chunk 不成立。
            if not chunk:
                # 结束当前循环，转到循环后面的处理。
                break
            # chunks.append：追加到集合，留给后续步骤处理。
            chunks.append(chunk)
        # proc.wait：等待操作结束或收到信号。
        proc.wait()
    # 捕获 BaseException，在此执行对应的处理策略。
    except BaseException:                         # Ctrl-C in the terminal: the command goes with it
        # stop_shell：执行停止shell，传入 proc。
        stop_shell(proc)
        # 继续向上抛出当前异常，保留原始错误上下文。
        raise
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return proc.returncode, truncate_middle(b"".join(chunks).decode("utf-8", "replace"), max_chars, None)


# shown_so_far：已显示sofar；封装终端输入辅助中的这一处理环节。
# 参数 chunks：已收到的数据片段。
# 参数 limit：本次操作上限。
def shown_so_far(chunks: list[bytes], limit: int = 200_000) -> str:
    """The end of what a running command has written, as text, for its live tail: a line a progress bar redraws
    with carriage returns as it now stands."""
    # text：当前文本；此处设为 调用 b''.join(chunks[-200:])[-limit:].decode('utf-8', 'replace').r…（文本 '\r\n', …。
    text = b"".join(chunks[-200:])[-limit:].decode("utf-8", "replace").replace("\r\n", "\n")
    # 将 拼接片段：'\n'（遍历并筛选后生成 line.rstrip('\r').rsplit('\r', 1)[-1]） 返回给调用方；本函数到此结束。
    # 推导式变量 line：从 text.split('\n') 逐项取得；仅在本推导式中使用。
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.split("\n"))


# stop_shell：停止shell；封装终端输入辅助中的这一处理环节。
# 参数 proc：正在运行的子进程。
def stop_shell(proc: Any) -> None:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import signal
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # os.killpg：终止整个进程组，避免遗留子进程。
        os.killpg(proc.pid, signal.SIGTERM)
        # proc.wait：等待操作结束或收到信号。
        proc.wait(2)
    # 捕获 (OSError, subprocess.TimeoutExpired)，在此执行对应的处理策略。
    except (OSError, subprocess.TimeoutExpired):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # os.killpg：终止整个进程组，避免遗留子进程。
            os.killpg(proc.pid, signal.SIGKILL)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
    # proc.wait：等待操作结束或收到信号。
    proc.wait()
