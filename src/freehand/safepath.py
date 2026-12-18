# 中文导读｜受约束的路径操作：把写入和删除限制在受信任的根目录内部。
# 主流程：从可信根开始逐段检查路径 → 拒绝越界和符号链接 → 建立目录或执行文件操作。
# 设计原因：仅做字符串前缀比较无法防住 ../ 和符号链接；逐段校验让实际访问的位置和校验的位置保持一致。
"""Removing what Freehand manages, and only that: a path is taken apart from a trusted root one name at a time, and
no symbolic link (or Windows reparse point) on the way is followed. Standard library only."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path


# OutsideRoot：自定义异常类型：让调用方识别并单独处理OutsideRoot这一类失败。
class OutsideRoot(OSError):
    """The path is not, without following links, a real entry under its root."""


# _is_link：判断是否link；封装受约束的路径操作中的这一处理环节。
# 参数 info：当前对象的说明信息。
def _is_link(info: os.stat_result) -> bool:
    # 将 调用 stat.S_ISLNK（info.st_mode） 得到的结果 或 转换成真假值（调用 getattr（info, 'st_reparse_tag'） 得到的结果） 返回给调用方；本函数到此结束。
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0))


# check_within：从可信根逐段校验目标，拒绝路径越界和符号链接跳转。
# 参数 root：根目录或入口节点。
# 参数 path：文件或资源路径。
# 参数 allow_root：允许根目录。
def check_within(root: Path, path: Path, *, allow_root: bool = False) -> Path:
    """*path* when it lies under *root* through real directories only (neither *root* nor any folder between them is a
    link). The last name itself may be anything; it is not followed. Raises OutsideRoot otherwise."""
    # given：调用方或地址明确传入的值；此处设为 构造路径对象（调用 os.path.abspath（root） 得到的结果）。
    given = Path(os.path.abspath(root))
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # relative：相对路径；此处设为 调用 Path(os.path.abspath(path)).relative_to（given） 得到的结果。
        relative = Path(os.path.abspath(path)).relative_to(given)
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise OutsideRoot(f"{path} is outside {root}") from None
    # 分支条件：relative.parts 不成立 且 allow_root 不成立。
    if not relative.parts and not allow_root:
        # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise OutsideRoot(f"{path} is the root itself")
    # 分支条件：调用 any（遍历并筛选后生成 part in ('..', '')） 得到的结果。
    # 推导式变量 part：从 relative.parts 逐项取得；仅在本推导式中使用。
    if any(part in ("..", "") for part in relative.parts):
        # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise OutsideRoot(f"{path} is not a plain path under {root}")
    # The root is the person's choice (a folder opened through a link is fine): it is resolved once, and everything
    # below it is checked without following anything.
    # 更新 root，采用 构造路径对象（调用 os.path.realpath（given） 得到的结果）。
    root = Path(os.path.realpath(given))
    # 分支条件：调用 root.is_dir 得到的结果 不成立。
    if not root.is_dir():
        # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise OutsideRoot(f"{root} is not a directory")
    # current：当前有效对象；此处设为 root。
    current = root
    # 遍历 relative.parts 中 :-1 对应的部分；逐项处理以保留条目之间的对应关系。
    # 循环变量 part：当前内容片段。
    for part in relative.parts[:-1]:
        # 更新 current，采用 由 current / part 计算得到的值。
        current = current / part
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # info：当前对象的说明信息；此处设为 调用 os.lstat（current） 得到的结果。
            info = os.lstat(current)
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 结束当前循环，转到循环后面的处理。
            break                                    # nothing further down exists yet, so nothing there is a link
        # 分支条件：调用 _is_link（info） 得到的结果 或 调用 stat.S_ISDIR（info.st_mode） 得到的结果 不成立。
        if _is_link(info) or not stat.S_ISDIR(info.st_mode):
            # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise OutsideRoot(f"{current} is a link or not a directory")
    # 将 调用 root.joinpath（*relative.parts） 得到的结果 返回给调用方；本函数到此结束。
    return root.joinpath(*relative.parts)


# make_parents：只在已检查的可信根内创建目录，避免父级路径被链接重定向。
# 参数 root：根目录或入口节点。
# 参数 path：文件或资源路径。
def make_parents(root: Path, path: Path) -> None:
    """Create the missing folders above *path*, below *root*, refusing any link on the way."""
    # 更新 path，采用 调用 check_within（root, path） 得到的结果。
    path = check_within(root, path)
    # real：real；此处设为 构造路径对象（调用 os.path.realpath（root） 得到的结果）。
    real = Path(os.path.realpath(root))
    # current：当前有效对象；此处设为 real。
    current = real
    # 遍历 path.relative_to(real).parts 中 :-1 对应的部分；逐项处理以保留条目之间的对应关系。
    # 循环变量 part：当前内容片段。
    for part in path.relative_to(real).parts[:-1]:
        # 更新 current，采用 由 current / part 计算得到的值。
        current = current / part
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # os.mkdir：创建所需目录。
            os.mkdir(current)
        # 捕获 FileExistsError，在此执行对应的处理策略。
        except FileExistsError:
            # info：当前对象的说明信息；此处设为 调用 os.lstat（current） 得到的结果。
            info = os.lstat(current)
            # 分支条件：调用 _is_link（info） 得到的结果 或 调用 stat.S_ISDIR（info.st_mode） 得到的结果 不成立。
            if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                # 抛出 调用 OutsideRoot（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise OutsideRoot(f"{current} is a link or not a directory") from None


# write_bytes：写入字节；封装受约束的路径操作中的这一处理环节。
# 参数 root：根目录或入口节点。
# 参数 path：文件或资源路径。
# 参数 data：本次读写的数据。
def write_bytes(root: Path, path: Path, data: bytes) -> None:
    """Write *path* under *root* as a new regular file: a link in its place is replaced, not written through."""
    # make_parents：执行构建parents，传入 root, path。
    make_parents(root, path)
    # 更新 path，采用 调用 check_within（root, path） 得到的结果。
    path = check_within(root, path)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # info：当前对象的说明信息；此处设为 调用 os.lstat（path） 得到的结果。
        info = os.lstat(path)
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 更新 info，采用 空值 None。
        info = None
    # 分支条件：info 不是同一对象 空值 None 且 （调用 _is_link（info） 得到的结果 或 stat.S_ISREG(info.st_mode) 不成立）。
    if info is not None and (_is_link(info) or not stat.S_ISREG(info.st_mode)):
        # remove：执行移除，传入 root, path。
        remove(root, path)
    # flags：标志位；此处设为 由 os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLL… 计算得到的值。
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    # fd：文件描述符；此处设为 调用 os.open（path, flags） 得到的结果。
    fd = os.open(path, flags, 0o666)
    # 进入受管理区域：调用 os.fdopen（fd, 文本 'wb'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with os.fdopen(fd, "wb") as f:
        # f.write：把内容写到目标流。
        f.write(data)


# remove：删除框架管理的范围内对象，逐段检查实际位置而不只比较字符串前缀。
# 参数 root：根目录或入口节点。
# 参数 path：文件或资源路径。
def remove(root: Path, path: Path) -> None:
    """Remove *path* (a file, a link, or a whole directory tree) when check_within(root, path) allows it. A link is
    removed itself, never what it points to; inside a tree nothing is followed (shutil.rmtree's fd-based walk)."""
    # 更新 path，采用 调用 check_within（root, path） 得到的结果。
    path = check_within(root, path)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # info：当前对象的说明信息；此处设为 调用 os.lstat（path） 得到的结果。
        info = os.lstat(path)
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # 分支条件：调用 stat.S_ISDIR（info.st_mode） 得到的结果 且 调用 _is_link（info） 得到的结果 不成立。
    if stat.S_ISDIR(info.st_mode) and not _is_link(info):
        # POSIX: an fd-based walk that never follows a link. Windows: rmtree removes junctions and links without
        # descending into them (Python 3.8+).
        # shutil.rmtree：执行rmtree，传入 path。
        shutil.rmtree(path)
    else:
        # os.unlink：移除指定文件。
        os.unlink(path)
