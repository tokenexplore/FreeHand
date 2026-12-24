"""Two workbench contracts: conflict-aware undo and revisioned drafts."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path


class Workspace:
    def __init__(self, root, names=("hello.txt", "notes.txt")):
        root.mkdir(parents=True, exist_ok=True)
        self.root = root.resolve()
        self.names = tuple(names)

    def target(self, name):
        if name not in self.names or Path(name).name != name or name in {".", ".."}:
            raise ValueError("该名称超出练习工作区的文件集合")
        path = self.root / name
        if path.is_symlink():
            raise ValueError("练习工作区拒绝符号链接")
        return path

    def snapshot(self):
        result = {}
        for name in self.names:
            path = self.target(name)
            result[name] = path.read_text(encoding="utf-8") if path.is_file() else None
        return result

    def undo(self, before, after):
        affected = [name for name in self.names if before[name] != after[name]]
        current = self.snapshot()
        conflicts = [name for name in affected if current[name] != after[name]]
        if conflicts:
            return {"restored": [], "conflicts": conflicts}
        for name in affected:
            path = self.target(name)
            if before[name] is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(before[name], encoding="utf-8")
        return {"restored": affected, "conflicts": []}


class Drafts:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS drafts (session TEXT PRIMARY KEY, text TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS revisions (
                client TEXT, session TEXT, seq INTEGER, PRIMARY KEY(client, session))""")

    def patch(self, client, session, seq, text):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT seq FROM revisions WHERE client=? AND session=?", (client, session)).fetchone()
            if prior and seq <= prior[0]:
                return False
            db.execute("INSERT OR REPLACE INTO revisions VALUES (?,?,?)", (client, session, seq))
            if text is None:
                db.execute("DELETE FROM drafts WHERE session=?", (session,))
            else:
                db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?)", (session, text))
            return True

    def read(self):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("SELECT session,text FROM drafts"))


def workspace_example(root):
    work = Workspace(root)
    before = work.snapshot()
    work.target("hello.txt").write_text("模型写入\n", encoding="utf-8")
    after = work.snapshot()
    work.target("notes.txt").write_text("用户的独立改动\n", encoding="utf-8")
    result = work.undo(before, after)
    drafts = Drafts(root / "drafts.sqlite")
    drafts.patch("A", "s1", 1, "初稿")
    drafts.patch("A", "s1", 3, None)
    drafts.patch("A", "s1", 2, "迟到的写入")
    drafts.patch("B", "s2", 1, "另一个会话")
    return {"撤销结果": result, "最后文件": work.snapshot(), "保存的草稿": drafts.read()}


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        print(json.dumps(workspace_example(Path(folder)), ensure_ascii=False, indent=2))
