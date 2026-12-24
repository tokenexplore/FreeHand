"""A small, independent Freehand-style loop for the Chinese workbook."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock
from typing import Protocol


def message(role, text):
    return {"type": "message", "role": role, "text": text}


@dataclass(frozen=True)
class Call:
    call_id: str
    command: str

    def item(self):
        return {"type": "call", "call_id": self.call_id, "command": self.command}


@dataclass(frozen=True)
class Reply:
    text: str = ""
    calls: tuple[Call, ...] = ()
    complete: bool = True


class HistoryRejected(ValueError):
    """The provider cannot accept the submitted message sequence."""


class Provider(Protocol):
    def ask(self, items: list[dict]) -> Reply: ...


def pairs(items):
    seen = set()
    pending = set()
    for item in items:
        kind = item.get("type")
        key = item.get("call_id")
        if kind not in ("call", "result"):
            continue
        if not isinstance(key, str) or not key:
            raise HistoryRejected("工具调用必须有标识")
        if kind == "call":
            if key in seen:
                raise HistoryRejected("重复的调用标识")
            seen.add(key)
            pending.add(key)
        elif key in pending:
            pending.remove(key)
        else:
            raise HistoryRejected("结果缺少对应调用")
    return pending


class ScriptedProvider:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests: list[list[dict]] = []

    def ask(self, items):
        self.requests.append(copy.deepcopy(items))
        if pairs(items):
            raise HistoryRejected("存在尚未返回结果的工具调用")
        return next(self.replies, Reply("已完成预设场景"))


def atomic_write(path, content):
    # Use the same directory so replace stays on the same filesystem.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        scratch = Path(file.name)
        try:
            file.write(content)
            file.close()
            scratch.replace(path)
        finally:
            scratch.unlink(missing_ok=True)


class Transcript:
    def __init__(self, root):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "transcript.json"
        self.good = root / "last_good.json"
        self.items: list[dict] = []
        self.saved_hash = b""
        self.saved_len = 0
        self.pending_edit = False
        if self.path.exists():
            self.adopt_edit()

    def _set_base(self, raw):
        self.saved_hash = hashlib.sha256(raw).digest()
        self.saved_len = len(self.items)

    def save(self, accepted=False):
        raw = json.dumps({"items": self.items}, ensure_ascii=False).encode("utf-8")
        atomic_write(self.path, raw)
        self._set_base(raw)
        if accepted:
            atomic_write(self.good, raw)
            self.pending_edit = False

    @staticmethod
    def decode(raw):
        doc = json.loads(raw)
        items = doc.get("items") if isinstance(doc, dict) else None
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise ValueError("历史应为含有 items 列表的 JSON 对象")
        return items

    def adopt_edit(self):
        if not self.path.exists():
            return "相同"
        raw = self.path.read_bytes()
        digest = hashlib.sha256(raw).digest()
        if digest == self.saved_hash:
            return "相同"
        try:
            edited = self.decode(raw)
        except (ValueError, UnicodeError):
            return "格式错误，保留内存历史"
        tail = self.items[self.saved_len:]
        self.items = edited + tail
        self.saved_hash = digest
        self.saved_len = len(edited)
        self.pending_edit = True
        return "接受编辑"

    def restore(self):
        if not self.pending_edit or not self.good.is_file():
            return False
        self.items = self.decode(self.good.read_bytes())
        self.pending_edit = False
        self.save()
        return True

    def repair(self):
        missing = pairs(self.items)
        for item in self.items[:]:
            if item.get("type") == "call" and item["call_id"] in missing:
                self.items.append(tool_result(item["call_id"], "上次运行停止，未取得结果"))
        return len(missing)


class Journal:
    def __init__(self, path):
        self.path = path
        self.lock = Lock()
        rows = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        self.events = [json.loads(row) for row in rows]

    def emit(self, kind, **fields):
        with self.lock:
            item = {"seq": len(self.events) + 1, "kind": kind, **fields}
            with self.path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(item, ensure_ascii=False) + "\n")
            self.events.append(item)

    def after(self, cursor=0):
        with self.lock:
            return [item.copy() for item in self.events if item["seq"] > cursor]


class FixtureTools:
    commands = {
        "write_hello": "printf 'hello\\n' > hello.txt && cat hello.txt",
        "read_hello": "cat hello.txt",
        "fail": "printf 'missing input\\n'; exit 3",
        "slow": "sleep 3; printf 'late\\n'",
    }

    def __init__(self, workdir, timeout=0.5):
        workdir.mkdir(parents=True, exist_ok=True)
        self.workdir = workdir
        self.timeout = timeout
        self.started = 0

    def run(self, call):
        command = self.commands.get(call.command)
        if command is None:
            return "未知的教学命令"
        self.started += 1
        with subprocess.Popen(
            ["/bin/bash", "-c", command], cwd=self.workdir, env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
        ) as proc:
            try:
                output, _ = proc.communicate(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                output, _ = proc.communicate()
                status = "超时，已结束进程组"
            else:
                status = f"退出码 {proc.returncode}"
        (self.workdir / "tool-output.txt").write_bytes(output)
        short = output[:256].decode("utf-8", errors="replace").rstrip()
        return f"{short}\n[{status}]".strip()


def tool_result(call_id, output):
    return {"type": "result", "call_id": call_id, "output": output}


@dataclass(frozen=True)
class Outcome:
    status: str
    turns: int
    answer: str = ""


class Harness:
    def __init__(self, root, provider: Provider, tools):
        self.history = Transcript(root)
        self.journal = Journal(root / "journal.jsonl")
        self.provider = provider
        self.tools = tools
        self.cancelled = Event()

    def run(self, task, max_turns=5, before_reply=None):
        edit = self.history.adopt_edit()
        if edit != "相同":
            self.journal.emit("history_edit", result=edit)
        try:
            repaired = self.history.repair()
        except HistoryRejected as exc:
            if not self.history.restore():
                self.journal.emit("finish", status="rejected_history", answer=str(exc))
                return Outcome("rejected_history", 0, str(exc))
            self.journal.emit("history_reverted")
            repaired = self.history.repair()
        if repaired:
            self.journal.emit("repair", count=repaired)
        self.history.items.append(message("user", task))
        self.history.save()
        self.journal.emit("user", text=task)
        outcome = self._loop(max_turns, before_reply)
        self.journal.emit("finish", status=outcome.status, answer=outcome.answer)
        return outcome

    def _loop(self, max_turns, before_reply):
        empty = 0
        turns = 0
        while turns < max_turns:
            if self.cancelled.is_set():
                return Outcome("cancelled", turns)
            self.history.adopt_edit()
            turns += 1
            self.journal.emit("model_call", turn=turns)
            try:
                reply = self.provider.ask(self.history.items)
            except HistoryRejected as exc:
                if self.history.restore():
                    self.journal.emit("history_reverted")
                    continue
                return Outcome("rejected_history", turns, str(exc))
            self.history.save(accepted=True)
            if before_reply:
                before_reply(turns, self.history.path)
            if reply.complete and not (reply.calls or reply.text.strip()):
                empty += 1
                if empty >= 3:
                    return Outcome("empty_replies", turns)
                continue
            empty = 0

            if reply.text:
                self.history.items.append(message("assistant", reply.text))
                self.journal.emit("assistant", text=reply.text)
            for call in reply.calls:
                if self.cancelled.is_set():
                    self.history.save()
                    return Outcome("cancelled", turns)
                self.history.items.append(call.item())
                self.journal.emit("tool_start", call_id=call.call_id)
                try:
                    output = self.tools.run(call)
                except OSError as exc:
                    output = f"执行失败（{type(exc).__name__}）"
                self.history.items.append(tool_result(call.call_id, output))
                self.journal.emit("tool_end", call_id=call.call_id, output=output)
            edit = self.history.adopt_edit()
            if edit != "相同":
                self.journal.emit("history_edit", result=edit)
            self.history.save()
            if reply.complete and not reply.calls:
                return Outcome("done", turns, reply.text)
        return Outcome("max_turns", turns)


def fixture_harness(root):
    return Harness(root / "session", ScriptedProvider([
        Reply("先写文件。", (Call("c1", "write_hello"),)),
        Reply("文件已写好。"),
    ]), FixtureTools(root / "work"))
