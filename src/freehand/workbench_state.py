# 中文导读｜界面持久状态：把草稿、折叠状态等浏览器偏好保存在本机 SQLite 中。
# 主流程：连接数据库 → 建表 → 校验补丁 → 按客户端序号合并键值 → 在事务内提交。
# 设计原因：端口变化不会丢草稿；字典按会话逐项合并，多标签页保存不同草稿时不会互相覆盖。这些数据不进入模型历史。
"""Human-side UI state, independent of the HTTP port. Never part of a model's context."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from freehand.runtime import auth

# KEYS：允许持久化的界面状态键集合；此处设为 包含 8 项的集合。
KEYS = {"folded", "next", "theme", "sidebar", "drawer", "codeWrap", "wide", "noside"}
# LIMIT：上限常量，集中定义以保持各处使用一致；此处设为 48000000。
LIMIT = 48_000_000


# connect：创建带权限限制的 SQLite 存储，并用上下文管理器保证事务与连接收尾。
@contextlib.contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    # root：根目录或入口节点；此处设为 调用 auth.home 得到的结果。
    root = auth.home()
    # root.mkdir：创建所需目录。
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # path：文件或资源路径；此处设为 由 root / 'workbench.sqlite3' 计算得到的值。
    path = root / "workbench.sqlite3"
    # db：SQLite 数据库连接；此处设为 调用 sqlite3.connect（path） 得到的结果。
    db = sqlite3.connect(path, timeout=10)
    # path.chmod：执行chmod，传入 384。
    path.chmod(0o600)
    # db.execute：在当前数据库事务中执行 SQL。
    db.execute("CREATE TABLE IF NOT EXISTS ui (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    # db.execute：在当前数据库事务中执行 SQL。
    db.execute("CREATE TABLE IF NOT EXISTS revisions (key TEXT, client TEXT, seq INTEGER, PRIMARY KEY (key, client))")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：db；退出时由上下文管理器收尾。
        with db:
            # 逐项产出 db，由调用方按需消费。
            yield db
    finally:
        # db.close：关闭资源，释放连接或文件句柄。
        db.close()


# read：读取；封装界面持久状态中的这一处理环节。
def read() -> dict[str, str]:
    # 进入受管理区域：调用 connect 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 db：SQLite 数据库连接。
    with connect() as db:
        # 将 构造字典副本或新字典（调用 db.execute（文本 'SELECT key, value FROM ui'） 得…） 返回给调用方；本函数到此结束。
        return dict(db.execute("SELECT key, value FROM ui"))


# patch：在事务中合并界面补丁，按客户端递增序号拒绝迟到的旧修订。
# 参数 changes：待应用的变更。
# 参数 client：客户端实例或客户端标识。
# 参数 seq：客户端递增修订号，供乱序请求检测。
def patch(changes: dict[str, Any], client: str = "", seq: int = 0) -> dict[str, bool]:
    # 分支条件：调用 isinstance（changes, dict） 得到的结果 不成立 或 计算长度（changes） 大于 100。
    if not isinstance(changes, dict) or len(changes) > 100:
        # 抛出 调用 ValueError（文本 'Invalid UI state patch.'） 得到的结果，让上层按错误路径处理。
        raise ValueError("Invalid UI state patch.")
    # 分支条件：调用 isinstance（client, str） 得到的结果 不成立 或 计算长度（client） 大于 80 或 调用 type（seq） 得到的结果 不是同一对象 int 或 seq 小于 0。
    if not isinstance(client, str) or len(client) > 80 or type(seq) is not int or seq < 0:
        # 抛出 调用 ValueError（文本 'Invalid draft revision.'） 得到的结果，让上层按错误路径处理。
        raise ValueError("Invalid draft revision.")
    # 进入受管理区域：调用 connect 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 db：SQLite 数据库连接。
    with connect() as db:
        # db.execute：在当前数据库事务中执行 SQL。
        db.execute("BEGIN IMMEDIATE")

        # newer：比较并记录该键的客户端修订号，使旧请求不能覆盖新状态。
        # 参数 key：查找键。
        def newer(key: str) -> bool:
            # 分支条件：client 不成立。
            if not client:
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True
            # old：旧值或旧状态；此处设为 调用 db.execute('SELECT seq FROM revisions WHERE key = ? AND clien… 得到的结果。
            old = db.execute("SELECT seq FROM revisions WHERE key = ? AND client = ?", (key, client)).fetchone()
            # 分支条件：old 且 old 中 0 对应的部分 不小于 seq。
            if old and old[0] >= seq:
                # 将 假值 False 返回给调用方；本函数到此结束。
                return False
            # db.execute：在当前数据库事务中执行 SQL。
            db.execute("INSERT OR REPLACE INTO revisions VALUES (?, ?, ?)", (key, client, seq))
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # 遍历 调用 changes.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        # 循环变量 value：当前待处理的值。
        for key, value in changes.items():
            # 分支条件：调用 isinstance（key, str） 得到的结果 不成立 或 计算长度（key） 大于 200 或 key.startswith('freehand.') 或 key in KEYS
            # 不成立。
            if not isinstance(key, str) or len(key) > 200 or not (key.startswith("freehand.") or key in KEYS):
                # 抛出 调用 ValueError（文本 'Unknown UI state key.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("Unknown UI state key.")
            # 分支条件：调用 isinstance（value, dict） 得到的结果。
            if isinstance(value, dict):
                # Patch individual drafts, not the whole dictionary: two tabs can save different sessions safely.
                # old：旧值或旧状态；此处设为 调用 db.execute('SELECT value FROM ui WHERE key = ?', (key,)).fetc… 得到的结果。
                old = db.execute("SELECT value FROM ui WHERE key = ?", (key,)).fetchone()
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # merged：按规则合并后的结果；此处设为 按 old 选择两个候选值之一。
                    merged = json.loads(old[0]) if old else {}
                    # 分支条件：调用 isinstance（merged, dict） 得到的结果 不成立。
                    if not isinstance(merged, dict):
                        # 更新 merged，采用 空字典。
                        merged = {}
                # 捕获 ValueError，在此执行对应的处理策略。
                except ValueError:
                    # 更新 merged，采用 空字典。
                    merged = {}
                # 遍历 调用 value.items 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 name：当前名称。
                # 循环变量 item：当前条目。
                for name, item in value.items():
                    # 分支条件：调用 newer（由 key + '\x1f' + name 计算得到的值） 得到的结果 不成立。
                    if not newer(key + "\x1f" + name):
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
                    # 分支条件：item 是同一对象 空值 None。
                    if item is None:
                        # merged.pop：取出并移除已处理的成员。
                        merged.pop(name, None)
                    else:
                        # 更新 merged[name]，写入 item。
                        merged[name] = item
                # 更新 value，采用 序列化为 JSON 文本：json（merged）。
                value = json.dumps(merged, ensure_ascii=False)
            # 分支条件：调用 newer（key） 得到的结果 不成立。
            elif not newer(key):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：value 是同一对象 空值 None。
            if value is None:
                # db.execute：在当前数据库事务中执行 SQL。
                db.execute("DELETE FROM ui WHERE key = ?", (key,))
            # 分支条件：调用 isinstance（value, str） 得到的结果 且 计算长度（value.encode()） 不大于 LIMIT。
            elif isinstance(value, str) and len(value.encode()) <= LIMIT:
                # db.execute：在当前数据库事务中执行 SQL。
                db.execute("INSERT OR REPLACE INTO ui VALUES (?, ?)", (key, value))
            else:
                # 抛出 调用 ValueError（文本 'UI state is too large or invalid.'） 得到的结果，让上层按错误路径处理。
                raise ValueError("UI state is too large or invalid.")
        # size：当前大小；此处设为 调用 db.execute('SELECT COALESCE(SUM(length(CAST(value AS BLOB))),… 得到的结果 中 0 对…。
        size = db.execute("SELECT COALESCE(SUM(length(CAST(value AS BLOB))), 0) FROM ui").fetchone()[0]
        # 分支条件：size 大于 96000000。
        if size > 96_000_000:
            # 抛出 调用 ValueError（文本 'Saved drafts exceed 96 MB. Remove some…） 得到的结果，让上层按错误路径处理。
            raise ValueError("Saved drafts exceed 96 MB. Remove some attachments before saving more.")
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"ok": True}


# size：大小；封装界面持久状态中的这一处理环节。
def size() -> int:
    # path：文件或资源路径；此处设为 由 auth.home() / 'workbench.sqlite3' 计算得到的值。
    path: Path = auth.home() / "workbench.sqlite3"
    # 将 按 检查路径是否存在：path 选择两个候选值之一 返回给调用方；本函数到此结束。
    return path.stat().st_size if path.exists() else 0
