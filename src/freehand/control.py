# 中文导读｜会话控制层：把 Agent 包装成程序可调用的会话，供网页和桌面界面发消息、停止、引导、编辑与读取历史。
# 主流程：Controller 加载会话 → 后台运行提交 → 观察运行时事件 → 更新历史索引与状态 → 由服务端推送给界面。
# 设计原因：界面事件与模型消息分别管理；HistoryIndex 复用已读记录，避免每次刷新都扫描整个 journal。
"""A session driven by a program instead of the terminal interface: the web and desktop interface (server.py).

A Controller owns one session's Agent. It runs each turn in a thread, as the terminal interface does (a snapshot of
the files first, the environment and instructions in front of the first message, messages typed meanwhile delivered at
the model's next step), and reports what happens as plain dicts to whoever listens. What has happened before is read
back from the journal with history(), in the same shapes.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import base64
import codecs
import json
import os
import shutil
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, NamedTuple

from freehand import attachments, export, hooks, inputs, session, ui
from freehand.runtime import imagefiles
from freehand.runtime.agent import Agent, Cancelled, SessionBusy, image_part
from freehand.snapshots import SnapshotError, Snapshots
from freehand.suggestions import Suggestions

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import fcntl
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:  # Windows: no session lock to look at, and so no turn of another process to follow
    # fcntl：文件锁模块；不支持该模块的平台使用空值作为兼容标记；此处设为 空值 None。
    fcntl = None  # type: ignore[assignment]

# OUTPUT_MAX：输出最大常量，集中定义以保持各处使用一致；此处设为 20000。
OUTPUT_MAX = 20000            # characters of a command's output sent to an interface; the whole is in the session
# TAIL_EVERY_S：tail每项s常量，集中定义以保持各处使用一致；此处设为 0.2。
TAIL_EVERY_S = 0.2            # how often a running command's output file is read for the interface
# WATCH_EVERY_S：监视器每项s常量，集中定义以保持各处使用一致；此处设为 0.5。
WATCH_EVERY_S = 0.5           # how often the journal is looked at for what another Freehand process does
# IMAGES_MAX：图片最大常量，集中定义以保持各处使用一致；此处设为 attachments.IMAGES_MAX。
IMAGES_MAX = attachments.IMAGES_MAX



# doing：当前活动；封装会话控制层中的这一处理环节。
# 参数 event：当前事件。
# 参数 was：was。
def doing(event: dict[str, Any], was: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a turn is at after *event*: thinking, writing, running a command (its first line) or another tool,
    retrying, compacting; None once it ended. Events that say nothing new keep *was*.

    *label* is the description of the turn's latest step, kept while the model thinks between steps, as the
    conversation's own live line keeps it: what Activity shows, so it says what the conversation says."""
    # kind：条目或事件类型；此处设为 从 event 读取键 文本 'type'，缺失时得到 None。
    kind = event.get("type")
    # label：用于显示的简短标签；此处设为 按 was 且 从 was 读取键 'label'，缺失时得到 None 选择两个候选值之一。
    label = {"label": was["label"]} if was and was.get("label") else {}
    # 分支条件：kind 属于 包含 4 项的元组。
    if kind in ("model_call", "reasoning", "tool_end", "retry_end"):
        # 将 按 kind 等于 'reasoning' 且 was 且 was['kind'] 等于 '… 选择两个候选值之一 返回给调用方；本函数到此结束。
        return was if kind == "reasoning" and was and was["kind"] == "thinking" else {"kind": "thinking", **label}
    # 分支条件：kind 等于 文本 'text'。
    if kind == "text":
        # 将 按 was 且 was['kind'] 等于 'writing' 选择两个候选值之一 返回给调用方；本函数到此结束。
        return was if was and was["kind"] == "writing" else {"kind": "writing", **label}
    # 分支条件：kind 等于 文本 'tool_start'。
    if kind == "tool_start":
        # args：解析后的参数；此处设为 按 调用 isinstance（从 event 读取键 'args'，缺失时得到 None,… 选择两个候选值之一。
        args = event.get("args") if isinstance(event.get("args"), dict) else {}
        # description：description；此处设为 从 args 读取键 文本 'description'，缺失时得到 None。
        description = args.get("description")
        # 更新 description，采用 按 调用 isinstance（description, str） 得到的结果 选择两个候选值之一。
        description = " ".join(description.split())[:120] if isinstance(description, str) else ""
        # line：当前一行文本；此处设为 description 或 调用 next（遍历并筛选后生成 ln.strip(), 文本 ''） 得到的结果。
        # 推导式变量 ln：从 str(args.get('command') or '').splitlines() 逐项取得；仅在本推导式中使用。
        line = description or next((ln.strip() for ln in str(args.get("command") or "").splitlines() if ln.strip()), "")
        # 分支条件：description。
        if description:
            # 更新 label，采用 按字段组织的字典。
            label = {"label": description}
        # 将 按 从 event 读取键 'name'，缺失时得到 None 等于 文本 'bash' 选择两个候选值之一 返回给调用方；本函数到此结束。
        return ({"kind": "command", "text": line[:160], **label} if event.get("name") == "bash"
                else {"kind": "tool", "text": str(event.get("name") or ""), **label})
    # 分支条件：kind 等于 文本 'retry'。
    if kind == "retry":
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"kind": "retrying", **label}
    # 分支条件：kind 等于 文本 'compaction_start'。
    if kind == "compaction_start":
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"kind": "compacting", **label}
    # 分支条件：kind 属于 包含 3 项的元组。
    if kind in ("turn_end", "idle", "interrupt"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 was 返回给调用方；本函数到此结束。
    return was

# ControlError：自定义异常类型：让调用方识别并单独处理ControlError这一类失败。
class ControlError(Exception):
    """Something the person has to know about before a turn can start; the message is for them, *detail* (what a
    tool said) for a bug report."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 message：消息文本或消息对象。
    # 参数 detail：详细信息。
    def __init__(self, message: str = "", detail: str = "") -> None:
        # super().__init__：执行init，传入 message。
        super().__init__(message)
        # self.detail：详细信息；此处设为 detail。
        self.detail = detail


# clip：截断；封装会话控制层中的这一处理环节。
# 参数 text：当前文本。
# 参数 limit：本次操作上限。
def clip(text: str, limit: int = OUTPUT_MAX) -> str:
    # 分支条件：计算长度（text） 不大于 limit。
    if len(text) <= limit:
        # 将 text 返回给调用方；本函数到此结束。
        return text
    # 将 由 text[:limit // 2] + f'\n… {len(text) - limit:,} characters …\… 计算得到的值 返回给调用方；本函数到此结束。
    return text[: limit // 2] + f"\n… {len(text) - limit:,} characters …\n" + text[-limit // 2:]


# edit_event：编辑事件；封装会话控制层中的这一处理环节。
# 参数 data：本次读写的数据。
# 参数 you：you。
def edit_event(data: dict[str, Any], you: bool) -> dict[str, Any]:
    # 分支条件：从 data 读取键 文本 'viewed'，缺失时得到 None。
    if data.get("viewed"):
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "context_edit", "viewed": True, "note": ui.viewed_note(data["viewed"])}
    # before：变更前的状态；此处设为 从 data 读取键 文本 'tokens_before'，缺失时得到 None。
    # after：变更后的状态；此处设为 从 data 读取键 文本 'tokens_after_est'，缺失时得到 None。
    before, after = data.get("tokens_before"), data.get("tokens_after_est")
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"type": "context_edit", "you": you, "note": ui.edit_note(data),
            "tokens_before": before, "tokens_after": after}


# TurnStart：集中管理TurnStart相关状态与操作。
class TurnStart(NamedTuple):
    # offset：偏移；此处先声明类型，实际值由后续流程提供。
    offset: int
    # line：当前一行文本；此处先声明类型，实际值由后续流程提供。
    line: int
    # images：随消息携带的图片；此处先声明类型，实际值由后续流程提供。
    images: int
    # preview：预览；此处设为 文本 ''。
    preview: str = ""
    # at：当前处理位置或索引；此处设为 0。
    at: float = 0


# HistoryIndex：事件历史索引：增量读取日志并按需分页，避免每次重复全量解析。
class HistoryIndex:
    """Keep turn boundaries and a small parsed tail, never the (much larger) command outputs.

    Journal writes append, even a rewind. Image files from withdrawn messages still occupy their original slots.
    Older pages end at the next visible question, so a queued message and its work always travel together.
    """
    # LINES：行常量，集中定义以保持各处使用一致；此处设为 420。
    LINES = 420
    # BYTES：字节常量，集中定义以保持各处使用一致；此处设为 由 512 * 1024 计算得到的值。
    BYTES = 512 * 1024
    # TURNS：turns常量，集中定义以保持各处使用一致；此处设为 32。
    TURNS = 32

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self) -> None:
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()
        # self.stamp：stamp；此处设为 空值 None。
        self.stamp: os.stat_result | None = None
        # self.turns：turns；此处设为 空列表。
        self.turns: list[TurnStart] = []
        # self.tail：保留的尾部；此处设为 调用 deque 得到的结果。
        self.tail: deque[tuple[int, dict[str, Any]]] = deque(maxlen=self.LINES)
        # self.lines：文本行集合；此处设为 0。
        # self.images：随消息携带的图片；此处设为 0。
        self.lines = self.images = 0

    # _extend：extend；封装会话控制层中的这一处理环节。
    # 参数 stream：流式连接。
    # 参数 stamp：stamp。
    def _extend(self, stream, stamp: os.stat_result) -> None:
        # prev：前值；此处设为 self.stamp。
        prev = self.stamp
        # 分支条件：prev 且 调用 os.path.samestat（prev, stamp） 得到的结果。
        if prev and os.path.samestat(prev, stamp):
            # 分支条件：prev.st_size 等于 stamp.st_size 且 prev.st_mtime_ns 等于 stamp.st_mtime_ns。
            if prev.st_size == stamp.st_size and prev.st_mtime_ns == stamp.st_mtime_ns:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 分支条件：prev.st_size 小于 stamp.st_size。
            if prev.st_size < stamp.st_size:
                # stream.seek：执行seek，传入 prev.st_size。
                stream.seek(prev.st_size)
        # 分支条件：调用 stream.tell 得到的结果 不成立。
        if not stream.tell():
            # self.turns.clear：清空已有状态，为下一阶段准备。
            self.turns.clear()
            # self.tail.clear：清空已有状态，为下一阶段准备。
            self.tail.clear()
            # self.lines：文本行集合；此处设为 0。
            # self.images：随消息携带的图片；此处设为 0。
            self.lines = self.images = 0
        # self.stamp：stamp；此处设为 空值 None。
        self.stamp = None
        # complete：完成；此处设为 真值 True。
        complete = True
        # 循环条件：(offset := stream.tell()) 小于 stamp.st_size；退出由条件变化、break 或返回控制。
        # offset：偏移；在条件计算时保存 调用 stream.tell 得到的结果。
        while (offset := stream.tell()) < stamp.st_size:
            # raw：尚未解析或规范化的原始输入；此处设为 调用 stream.readline（由 stamp.st_size - offset 计算得到的值） 得到的结果。
            raw = stream.readline(stamp.st_size - offset)
            # 分支条件：raw 不成立。
            if not raw:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 分支条件：调用 raw.endswith（b'\n'） 得到的结果 不成立。
            if not raw.endswith(b"\n"):
                # A writer can still be finishing a record. Never cache that boundary.
                # 更新 complete，采用 假值 False。
                complete = False
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # ev：当前事件；此处设为 解析 JSON 文本：json（raw）。
                ev = json.loads(raw)
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：从 ev 读取键 文本 'kind'，缺失时得到 None 等于 文本 'user'。
            if ev.get("kind") == "user":
                # 分支条件：从 ev 读取键 'queued'，缺失时得到 None 不成立 且 从 ev 读取键 'context_only'，缺失时得到 None 不成立。
                if not ev.get("queued") and not ev.get("context_only"):
                    # preview：预览；此处设为 调用 export.user_text（转换成文本（ev.get('text', '')）） 得到的结果 中 :240 对应的部分。
                    preview = export.user_text(str(ev.get("text", "")))[:240]
                    # self.turns.append：追加到集合，留给后续步骤处理。
                    self.turns.append(TurnStart(offset, self.lines, self.images, preview, ev.get("ts") or 0))
                # 更新 self.images：self.images += int(ev.get('images') or 0)；在原有值上应用本次变化。
                self.images += int(ev.get("images") or 0)
            # 分支条件：从 ev 读取键 文本 'kind'，缺失时得到 None 等于 文本 'rewind'。
            elif ev.get("kind") == "rewind":
                # 删除 self.turns[max(0, int(ev.get('users') or 0)):]，避免后续继续使用这些旧状态。
                del self.turns[max(0, int(ev.get("users") or 0)):]
            # 更新 self.lines：self.lines += 1；在原有值上应用本次变化。
            self.lines += 1
            # self.tail.append：追加到集合，留给后续步骤处理。
            self.tail.append((offset, ev))
            # 循环条件：self.tail 且 由 stream.tell() - self.tail[0][0] 计算得到的值 大于 self.BYTES；退出由条件变化、break 或返回控制。
            while self.tail and stream.tell() - self.tail[0][0] > self.BYTES:
                # self.tail.popleft：执行popleft，传入 。
                self.tail.popleft()
        # 分支条件：complete。
        if complete:
            # 更新 self.stamp，采用 stamp。
            self.stamp = stamp

    # page：页面；封装会话控制层中的这一处理环节。
    # 参数 d：当前目录或记录。
    # 参数 before：变更前的状态。
    # 参数 sent_only：已发送仅保留。
    def page(self, d: Path, before: str = "", *, sent_only: bool = False) -> dict[str, Any] | None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # stream：流式连接；此处设为 调用 (d / 'log' / 'journal.jsonl').open（文本 'rb'） 得到的结果。
            stream = (d / "log" / "journal.jsonl").open("rb")
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 将 按 before 选择两个候选值之一 返回给调用方；本函数到此结束。
            return None if before else {"history": [], "older": None}
        # 进入受管理区域：stream；self.lock；退出时由上下文管理器收尾。
        with stream, self.lock:
            # stamp：stamp；此处设为 调用 os.fstat（调用 stream.fileno 得到的结果） 得到的结果。
            stamp = os.fstat(stream.fileno())
            # self._extend：执行extend，传入 stream, stamp。
            self._extend(stream, stamp)
            # end：结束位置；此处设为 计算长度（self.turns）。
            end = len(self.turns)
            # stop：停止；此处设为 调用 TurnStart（stamp.st_size, self.lines） 得到的结果。
            stop = TurnStart(stamp.st_size, self.lines, self.images)
            # 分支条件：before。
            if before:
                # 更新 end，采用 转换成整数（按分隔符拆分文本：before（':'） 中 0 对应的部分）。
                end = int(before.split(":")[0])
                # 分支条件：0 小于 end，且 小于 len(self.turns) 不成立 或 before 不等于 按变量插值得到的文本。
                if not 0 < end < len(self.turns) or before != f"{end}:{self.turns[end].offset}":
                    # 将 空值 None 返回给调用方；本函数到此结束。
                    return None  # the selected turn was rewound, not merely followed by more turns
                # 更新 stop，采用 self.turns 中 end 对应的部分。
                stop = self.turns[end]
            # first：首项或首次处理标记；此处设为 调用 max（0, 由 end - 1 计算得到的值） 得到的结果。
            first = max(0, end - 1)
            # 循环条件：first 大于 调用 max（0, 由 end - self.TURNS 计算得到的值） 得到的结果；退出由条件变化、break 或返回控制。
            while first > max(0, end - self.TURNS):
                # prev：前值；此处设为 self.turns 中 由 first - 1 计算得到的值 对应的部分。
                prev = self.turns[first - 1]
                # 分支条件：由 stop.line - prev.line 计算得到的值 大于 self.LINES 或 由 stop.offset - prev.offset 计算得到的值 大于
                # self.BYTES。
                if stop.line - prev.line > self.LINES or stop.offset - prev.offset > self.BYTES:
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 更新 first：first -= 1；在原有值上应用本次变化。
                first -= 1
            # start：起始位置或起始状态；此处设为 按 first 选择两个候选值之一。
            start = self.turns[first] if first else TurnStart(0, 0, 0)
            # previews：previews；此处设为 按 before 选择两个候选值之一。
            # 推导式变量 t：从 self.turns[:first] 逐项取得；仅在本推导式中使用。
            previews = [] if before else [{"text": t.preview, "at": t.at} for t in self.turns[:first]]
            # 分支条件：self.tail 且 start.offset 不小于 self.tail[0] 中 0 对应的部分。
            if self.tail and start.offset >= self.tail[0][0]:
                # records：持久记录集合；此处设为 遍历并筛选后生成 ev。
                # 推导式变量 pos：从 self.tail 逐项取得；仅在本推导式中使用。
                # 推导式变量 ev：从 self.tail 逐项取得；仅在本推导式中使用。
                records = [ev for pos, ev in self.tail if start.offset <= pos < stop.offset]
            else:
                # stream.seek：执行seek，传入 start.offset。
                stream.seek(start.offset)
                # 更新 records，采用 空列表。
                records = []
                # 遍历 按换行拆分文本：stream.read(stop.offset - start.offset)；逐项处理以保留条目之间的对应关系。
                # 循环变量 raw：尚未解析或规范化的原始输入。
                for raw in stream.read(stop.offset - start.offset).splitlines():
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # records.append：追加到集合，留给后续步骤处理。
                        records.append(json.loads(raw))
                    # 捕获 ValueError，在此执行对应的处理策略。
                    except ValueError:
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
        # older：older；此处设为 按 first 选择两个候选值之一。
        older = f"{first}:{start.offset}" if first else None
        # 分支条件：sent_only。
        if sent_only:
            # The composer needs full messages, including queued ones, but not the work between them.
            # inputs：inputs；此处设为 遍历并筛选后生成 ev。
            # 推导式变量 ev：从 records 逐项取得；仅在本推导式中使用。
            inputs = (ev for ev in records if ev.get("kind") in ("user", "rewind"))
            # sent：已经发送的次数或序号；此处设为 遍历并筛选后生成 e['text']。
            # 推导式变量 e：从 export.timeline(d, inputs, first) 逐项取得；仅在本推导式中使用。
            sent = [e["text"] for e in export.timeline(d, inputs, first) if e["kind"] == "user"]
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"sent": sent, "older": older}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"history": history(d, records, first, start.images), "previews": previews, "older": older}


# history：历史；封装会话控制层中的这一处理环节。
# 参数 d：当前目录或记录。
# 参数 records：持久记录集合。
# 参数 first：首项或首次处理标记。
# 参数 image_offset：图片偏移。
def history(d: Path, records: list[dict[str, Any]] | None = None, first: int = 0,
            image_offset: int = 0) -> list[dict[str, Any]]:
    """The session so far as the events an interface shows, from its journal. "at" is when each happened, where the
    journal says: how long a turn took is read from it."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # asked：用户请求；此处设为 first。
    asked = first
    # 分支条件：records 是同一对象 空值 None。
    if records is None:
        # 更新 records，采用 构造列表（调用 export.journal（d） 得到的结果）。
        records = list(export.journal(d))
    # the images sent with each message, stored in order: matched to the messages by when they were sent (a rewound
    # message keeps its images in the folder, so counting the messages shown would go wrong after a rewind)
    # stored：读取已存值的函数或已存数据；此处设为 调用 iter（调用 export.stored_images（d） 得到的结果 中 image_offset…） 得到的结果。
    stored = iter(export.stored_images(d)[image_offset:])
    # pictures：图片；此处设为 空字典。
    pictures: dict[Any, list[str]] = {}
    # 遍历 records；逐项处理以保留条目之间的对应关系。
    # 循环变量 ev：当前事件。
    for ev in records:
        # 分支条件：从 ev 读取键 'kind'，缺失时得到 None 等于 文本 'user' 且 转换成整数（ev.get('images') 或 0）。
        if ev.get("kind") == "user" and int(ev.get("images") or 0):
            # 更新 pictures[ev.get('ts')]，写入 遍历并筛选后生成 p.name。
            # 推导式变量 p：从 (next(stored, None) for _ in range(int(ev['images']))) 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 range(int(ev['images'])) 逐项取得；仅在本推导式中使用。
            pictures[ev.get("ts")] = [p.name for p in (next(stored, None) for _ in range(int(ev["images"]))) if p]
    # 遍历 调用 export.timeline（d, records） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 e：当前事件或异常。
    for e in export.timeline(d, records, first):
        # k：遍历时的键或位置；此处设为 e 中 文本 'kind' 对应的部分。
        k = e["kind"]
        # 分支条件：k 等于 文本 'user'。
        if k == "user":
            # entry：当前记录；此处设为 按字段组织的字典。
            entry = {"type": "user", "text": e["text"], "queued": bool(e.get("queued")), "images": e.get("images", 0),
                     "at": e.get("ts"), "pictures": pictures.get(e.get("ts"), [])}
            # 分支条件：从 e 读取键 文本 'queued'，缺失时得到 None 不成立。
            if not e.get("queued"):
                # 更新 entry['n']，写入 asked。
                entry["n"] = asked               # which of the person's messages this is: what a rewind names
                # 更新 asked：asked += 1；在原有值上应用本次变化。
                asked += 1
            # out.append：追加到集合，留给后续步骤处理。
            out.append(entry)
        # 分支条件：k 等于 文本 'shared'。
        elif k == "shared":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "shared", "text": clip(e["text"])})
        # 分支条件：k 等于 文本 'assistant'。
        elif k == "assistant":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "assistant", "text": e["text"], "at": e.get("ts")})
        # 分支条件：k 等于 文本 'reasoning'。
        elif k == "reasoning":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "thought", "text": e["text"], "at": e.get("ts")})
        # 分支条件：k 等于 文本 'finish'。
        elif k == "finish":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "finish", "summary": e["summary"], "at": e.get("ts")})
        # 分支条件：k 等于 文本 'edit'。
        elif k == "edit":
            # keys：键集合；此处设为 包含 7 项的元组。
            keys = ("tokens_before", "tokens_after_est", "before", "after", "viewed", "images_before", "images_after")
            # out.append：追加到集合，留给后续步骤处理。
            # 推导式变量 key：从 keys 逐项取得；仅在本推导式中使用。
            out.append(edit_event({key: e.get(key) for key in keys}, bool(e.get("you"))))
        # 分支条件：k 属于 包含 2 项的元组。
        elif k in ("compaction", "compaction_failed"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "compaction", "note": ui.compaction_note(e)})
        # 分支条件：k 等于 文本 'interrupt'。
        elif k == "interrupt":
            # 分支条件：out 且 out[-1] 中 'type' 对应的部分 等于 文本 'assistant'。
            if out and out[-1]["type"] == "assistant":
                # 更新 out[-1]['cut']，写入 真值 True。
                out[-1]["cut"] = True                    # what the model was writing when it was stopped
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "interrupt", "at": e.get("ts")})
        # 分支条件：k 等于 文本 'refusal'。
        elif k == "refusal":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "turn_end", "status": "stopped_refusal", "summary": ""})
        # 分支条件：k 等于 文本 'turn_end'。
        elif k == "turn_end":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "turn_end", "status": e["status"], "summary": e["summary"], "at": e.get("ts")})
        # 分支条件：k 等于 文本 'changes'。
        elif k == "changes":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "changes", "files": e["files"], "commit": e.get("commit"), "to": e.get("to")})
        # 分支条件：k 属于 包含 3 项的元组。
        elif k in ("bash", "apply_patch", "view_image"):
            # r：当前记录或红色通道；此处设为 从 e 读取键 文本 'result'，缺失时得到 None 或 空字典。
            r = e.get("result") or {}
            # args：解析后的参数；此处设为 按 文本 '_truncated' 不属于 e 中 'args' 对应的部分 选择两个候选值之一。
            args = e["args"] if "_truncated" not in e["args"] else {"command": e["args"]["_truncated"]}
            # 更新 entry，采用 按字段组织的字典。
            entry = {"type": "tool", "name": k, "args": args, "done": bool(r), "ok": True, "status": "",
                     "at": r.get("ts")}
            # 分支条件：k 等于 文本 'bash' 且 r。
            if k == "bash" and r:
                # took：took；此处设为 按变量插值得到的文本。
                took = f"{float(r.get('duration_s') or 0):.1f}s"
                # ok：是否成功；此处设为 从 r 读取键 'exit_code'，缺失时得到 None 等于 0 且 从 r 读取键 'killed'，缺失时得到 None 不成立。
                ok = r.get("exit_code") == 0 and not r.get("killed")
                # entry.update：合并新字段或新成员。
                entry.update(output=clip(export.bash_output(e).rstrip("\n")), ok=ok,
                             status=(f"killed after {took}" if r.get("killed") else took if ok
                                     else f"exit {r.get('exit_code')} · {took}"))
            # 分支条件：r 不成立。
            elif not r:
                # entry.update：合并新字段或新成员。
                entry.update(ok=False, status="stopped" if e.get("stopped") else "no result")
            # out.append：追加到集合，留给后续步骤处理。
            out.append(entry)
    # 将 out 返回给调用方；本函数到此结束。
    return out


# item_summary：条目摘要；封装会话控制层中的这一处理环节。
# 参数 item：当前条目。
def item_summary(item: Any) -> dict[str, Any]:
    """One item of the transcript for the context view: what it is, how big, and how it starts. The three APIs keep
    different shapes; this reads all of them."""
    # size：当前大小；此处设为 计算长度（序列化为 JSON 文本：json（item））。
    size = len(json.dumps(item, ensure_ascii=False))
    # kind：条目或事件类型；此处设为 文本 'note'。
    # texts：待合并文本集合；此处设为 空列表。
    kind, texts = "note", []
    # 分支条件：调用 isinstance（item, dict） 得到的结果。
    if isinstance(item, dict):
        # role：消息角色；此处设为 从 item 读取键 文本 'role'，缺失时得到 None。
        # typ：typ；此处设为 从 item 读取键 文本 'type'，缺失时得到 None。
        role, typ = item.get("role"), item.get("type")
        # content：消息或文件内容；此处设为 从 item 读取键 文本 'content'，缺失时得到 None。
        content = item.get("content")
        # blocks：内容块列表；此处设为 按 调用 isinstance（content, list） 得到的结果 选择两个候选值之一。
        blocks = content if isinstance(content, list) else []
        # types：types；此处设为 遍历并筛选后生成 b.get('type')。
        # 推导式变量 b：从 blocks 逐项取得；仅在本推导式中使用。
        types = {b.get("type") for b in blocks if isinstance(b, dict)}
        # 分支条件：typ 等于 文本 'reasoning' 或 （由 types & {'thinking', 'redacted_thinking'} 计算得到的值 且 types & {'text', 'too…。
        if typ == "reasoning" or types & {"thinking", "redacted_thinking"} and not types & {"text", "tool_use"}:
            # 更新 kind，采用 文本 'reasoning'。
            kind = "reasoning"
        # 分支条件：typ 等于 文本 'function_call' 或 （role 等于 'assistant' 且 （item.get('tool_calls') 或 'tool_use' in types））。
        elif typ == "function_call" or role == "assistant" and (item.get("tool_calls") or "tool_use" in types):
            # 更新 kind，采用 文本 'call'。
            kind = "call"
        # 分支条件：typ 等于 文本 'function_call_output' 或 role 等于 文本 'tool' 或 文本 'tool_result' 属于 types。
        elif typ == "function_call_output" or role == "tool" or "tool_result" in types:
            # 更新 kind，采用 文本 'result'。
            kind = "result"
        # 分支条件：role 等于 文本 'user'。
        elif role == "user":
            # 更新 kind，采用 文本 'user'。
            kind = "user"
        # 分支条件：role 等于 文本 'assistant'。
        elif role == "assistant":
            # 更新 kind，采用 文本 'assistant'。
            kind = "assistant"
        # 分支条件：调用 isinstance（content, str） 得到的结果。
        if isinstance(content, str):
            # texts.append：追加到集合，留给后续步骤处理。
            texts.append(content)
        # 遍历 blocks；逐项处理以保留条目之间的对应关系。
        # 循环变量 b：第二个操作数或当前对象。
        for b in blocks:
            # 分支条件：调用 isinstance（b, dict） 得到的结果。
            if isinstance(b, dict):
                # texts.append：追加到集合，留给后续步骤处理。
                texts.append(str(b.get("text") or b.get("content") or (b.get("input") or {}).get("command") or ""))
        # texts.append：追加到集合，留给后续步骤处理。
        texts.append(str(item.get("output") or ""))
        # 更新 texts：texts += [str(part.get('text') or '') for part in item.get('s…；在原有值上应用本次变化。
        # 推导式变量 part：从 item.get('summary') or [] 逐项取得；仅在本推导式中使用。
        texts += [str(part.get("text") or "") for part in item.get("summary") or [] if isinstance(part, dict)]
        # 分支条件：typ 等于 文本 'function_call'。
        if typ == "function_call":
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # texts.append：追加到集合，留给后续步骤处理。
                texts.append(str(json.loads(item.get("arguments") or "{}").get("command") or item.get("arguments")))
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # texts.append：追加到集合，留给后续步骤处理。
                texts.append(str(item.get("arguments")))
        # 遍历 从 item 读取键 文本 'tool_calls'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
        # 循环变量 call：工具调用或协议调用。
        for call in item.get("tool_calls") or []:
            # texts.append：追加到集合，留给后续步骤处理。
            texts.append(str((call.get("function") or {}).get("arguments") or ""))
    # images：随消息携带的图片；此处设为 按 size 小于 5000000 选择两个候选值之一。
    images = json.dumps(item).count('"input_image"') + json.dumps(item).count('"image"') if size < 5_000_000 else 0
    # preview：预览；此处设为 拼接片段：' '（按分隔符拆分文本：' '.join((t for t in texts if t))） 中 :160 对应的部分。
    # 推导式变量 t：从 texts 逐项取得；仅在本推导式中使用。
    preview = " ".join(" ".join(t for t in texts if t).split())[:160]
    # 分支条件：kind 等于 文本 'user' 且 调用 preview.startswith（文本 '[harness]'） 得到的结果。
    if kind == "user" and preview.startswith("[harness]"):
        # 更新 kind，采用 文本 'note'。
        kind = "note"
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"kind": kind, "chars": size, "preview": preview, "images": images}


# said_item：已输出条目；此处设为 ui.said_item。
said_item = ui.said_item


# Controller：人侧会话控制器：协调后台执行、界面事件与历史操作。
class Controller:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 session_dir：当前会话目录。
    # 参数 cwd：命令执行的工作目录。
    def __init__(self, session_dir: Path, cwd: Path) -> None:
        # self.dir：目录；此处设为 session_dir。
        # self.cwd：命令执行的工作目录；此处设为 cwd。
        self.dir, self.cwd = session_dir, cwd
        # self.history_index：历史索引；此处设为 调用 HistoryIndex 得到的结果。
        self.history_index = HistoryIndex()
        # self.agent：当前 Agent 实例；此处设为 调用 Agent（session_dir） 得到的结果。
        self.agent = Agent(session_dir)
        # 更新 self.agent.log_to_stderr，写入 假值 False。
        self.agent.log_to_stderr = False
        # 更新 self.agent.observer，写入 self.observe。
        self.agent.observer = self.observe
        # 更新 self.agent.steerable，写入 真值 True。
        self.agent.steerable = True                # someone types here: a message can steer a running response
        # hooks.attach：执行挂接，传入 self.agent, session_dir, cwd。
        hooks.attach(self.agent, session_dir, cwd)
        # resumed：恢复状态；此处设为 转换成真假值（调用 self.agent.start 得到的结果）。
        resumed = bool(self.agent.start())
        # self.fresh：强制刷新；此处设为 resumed 不成立 或 self.agent.items 不成立。
        self.fresh = not resumed or not self.agent.items
        # self.snaps：snaps；此处设为 调用 Snapshots（session_dir, 构造路径对象（self.agent.cfg.get('workdir…） 得到的结果。
        self.snaps = Snapshots(session_dir, Path(self.agent.cfg.get("workdir") or cwd))
        # self.listeners：listeners；此处设为 空列表。
        self.listeners: list[Callable[[dict[str, Any]], Any]] = []
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()
        # self.busy：busy；此处设为 假值 False。
        self.busy = False
        # self.stopping：stopping；此处设为 假值 False。
        self.stopping = False
        # self._interrupted_event：中断事件；此处设为 空值 None。
        self._interrupted_event: dict[str, Any] | None = None
        # self.worker：工作进程；此处设为 空值 None。
        self.worker: threading.Thread | None = None
        # self.queued：已排队；此处设为 空列表。
        self.queued: list[str] = []
        # self.waiting：waiting；此处设为 空列表。
        self.waiting: list[dict[str, Any]] = []
        # self.deferred：deferred；此处设为 空列表。
        self.deferred: list[tuple[str, list[tuple[str, bytes]]]] = []
        # self.shell_proc：shellproc；此处设为 空值 None。
        self.shell_proc: list[Any] | None = None       # the `!command` running, for Esc to stop
        # self.shell_cancel：shell取消；此处设为 空值 None。
        self.shell_cancel: threading.Event | None = None
        # self.pending：尚待处理的内容；此处设为 空字典。
        self.pending: dict[str, Any] = {}       # settings chosen mid-turn take effect once it is over
        # self.tail：保留的尾部；此处设为 空值 None。
        self.tail: threading.Event | None = None          # set to stop reading the running command's output
        # self._last_snap：上次快照；此处设为 空值 None。
        self._last_snap: threading.Event | None = None    # latest background snapshot, awaited by undo/rewind/branch
        # self._turn_tools：轮次工具；此处设为 0。
        self._turn_tools = 0                              # tools started in this turn (0 -> files unchanged)
        # self.retry：重试；此处设为 空值 None。
        self.retry: dict[str, Any] | None = None
        # self.doing：当前活动；此处设为 空值 None。
        self.doing: dict[str, Any] | None = None          # what a working turn is at now, for Activity to show
        # self.transport_notice：transportnotice；此处设为 空值 None。
        self.transport_notice: dict[str, Any] | None = None
        # self.seq：客户端递增修订号，供乱序请求检测；此处设为 0。
        self.seq = 0
        # self.buffer：缓冲；此处设为 调用 deque 得到的结果。
        self.buffer: deque[dict[str, Any]] = deque(maxlen=500)   # recent events for SSE Last-Event-ID replay
        # self.titling：titling；此处设为 假值 False。
        self.titling = False
        # self.asked_at：用户请求位置；此处设为 0.0。
        self.asked_at = 0.0                               # when the person last sent a message that started a turn
        # self._said：已输出；此处设为 文本 ''。
        # self._said_at：已输出位置；此处设为 -1。
        self._said, self._said_at = "", -1                # the reply being streamed, and the items before it
        # Another Freehand process (the terminal, a second server) may run a turn of this session: it holds the
        # session's lock, and what it does goes into the journal. A watcher follows it for the page.
        # self.elsewhere：elsewhere；此处设为 调用 self.locked_elsewhere 得到的结果。
        self.elsewhere = self.locked_elsewhere()
        # self.elsewhere_since：elsewhere起点；此处设为 空值 None。
        self.elsewhere_since: float | None = None
        # self.journal_size：事件日志大小；此处设为 调用 self._journal_size 得到的结果。
        self.journal_size = self._journal_size()          # how much of the journal this process has accounted for
        # self.closed：closed；此处设为 假值 False。
        self.closed = False
        # self.mcp_names：mcp名称；此处设为 空值 None。
        self.mcp_names: list[str] | None = None
        # self.mcp_refresh：mcp刷新；此处设为 空值 None。
        self.mcp_refresh: str | None = None
        # self.suggestions：建议；此处设为 调用 Suggestions（由 self.dir / '.state' / 'suggestion.json' 计算得到的…） 得到的结果。
        self.suggestions = Suggestions(self.dir / ".state" / "suggestion.json", self.publish_suggestion)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # marker：标记；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.dir / '.state' / 'workbe…）。
            marker = json.loads((self.dir / ".state" / "workbench.json").read_text(encoding="utf-8"))
        # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
        except (OSError, ValueError):
            # 更新 marker，采用 空字典。
            marker = {}
        # self.suggestion_turn：建议轮次；此处设为 按 调用 isinstance（marker, dict） 得到的结果 且 marker.g… 选择两个候选值之一。
        self.suggestion_turn = (marker.get("turn_id") if isinstance(marker, dict)
                                and marker.get("outcome") in ("replied", "done") else None)
        # threading.Thread(target=self.watch, name='freehand-watch', da…：执行watch, name='freehand-watch', da…，传入 。
        threading.Thread(target=self.watch, name="freehand-watch", daemon=True).start()

    # ---- what listeners get --------------------------------------------------------------------------------------- #
    # emit：发布带序号的界面事件，使订阅方能够增量刷新或断线后补播。
    # 参数 event：当前事件。
    def emit(self, event: dict[str, Any]) -> None:
        # 分支条件：从 event 读取键 文本 'type'，缺失时得到 None 等于 文本 'turn_end'。
        if event.get("type") == "turn_end":
            # self.suggestion_turn：建议轮次；此处设为 按 从 event 读取键 'status'，缺失时得到 None 属于 包含 2 项的元组 选择两个候选值之一。
            self.suggestion_turn = uuid.uuid4().hex if event.get("status") in ("replied", "done") else None
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # session._atomic_write_json：执行原子写入写入JSON，传入 由 self.dir / '.state' / 'workbench.json' 计算得到的值,
                # 按字段组织的字典。
                session._atomic_write_json(self.dir / ".state" / "workbench.json",
                                           {"outcome": event.get("status"), "time": time.time(),
                                            "turn_id": self.suggestion_turn,
                                            "summary": str(event.get("summary") or "")[:300]})
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass  # An optional inbox marker must not make an otherwise completed turn fail.
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # kind：条目或事件类型；此处设为 从 event 读取键 文本 'type'，缺失时得到 None。
            kind = event.get("type")
            # 分支条件：kind 等于 文本 'retry'。
            if kind == "retry":
                # self.retry：重试；此处设为 构造字典副本或新字典（event）。
                self.retry = dict(event)
            # 分支条件：kind 属于 包含 7 项的元组。
            elif kind in ("model_call", "text", "reasoning", "tool_start", "retry_end", "turn_end",
                          "transport_fallback"):
                # 更新 self.retry，采用 空值 None。
                self.retry = None
            # self.doing：当前活动；此处设为 调用 doing（event, self.doing） 得到的结果。
            self.doing = doing(event, self.doing)
            # 分支条件：kind 等于 文本 'transport_fallback'。
            if kind == "transport_fallback":
                # self.transport_notice：transportnotice；此处设为 构造字典副本或新字典（event）。
                self.transport_notice = dict(event)
            # 分支条件：kind 属于 包含 2 项的元组。
            elif kind in ("model_call", "turn_end"):
                # 更新 self.transport_notice，采用 空值 None。
                self.transport_notice = None
            # 更新 self.seq：self.seq += 1；在原有值上应用本次变化。
            self.seq += 1
            # 更新 event，采用 按字段组织的字典。
            event = {**event, "seq": self.seq}
            # self.buffer.append：追加到集合，留给后续步骤处理。
            self.buffer.append(event)
            # listeners：listeners；此处设为 构造列表（self.listeners）。
            listeners = list(self.listeners)
        # 遍历 listeners；逐项处理以保留条目之间的对应关系。
        # 循环变量 listener：流式事件监听函数。
        for listener in listeners:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # listener：执行监听器，传入 event。
                listener(event)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001  (an interface that went away must not stop the turn)
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

    # replay_after：replay之后；封装会话控制层中的这一处理环节。
    # 参数 last_seq：上次修订号。
    def replay_after(self, last_seq: int) -> list[dict[str, Any]] | None:
        """Events emitted after *last_seq* when still in the ring buffer, or None if the gap is too old."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：last_seq 小于 0 或 last_seq 大于 self.seq。
            if last_seq < 0 or last_seq > self.seq:
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 分支条件：last_seq 等于 self.seq。
            if last_seq == self.seq:
                # 将 空列表 返回给调用方；本函数到此结束。
                return []
            # 分支条件：self.buffer 不成立 或 self.buffer[0] 中 'seq' 对应的部分 大于 由 last_seq + 1 计算得到的值。
            if not self.buffer or self.buffer[0]["seq"] > last_seq + 1:
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 将 遍历并筛选后生成 ev 返回给调用方；本函数到此结束。
            # 推导式变量 ev：从 self.buffer 逐项取得；仅在本推导式中使用。
            return [ev for ev in self.buffer if ev["seq"] > last_seq]

    # state：收集当前会话的可展示状态，供客户端重连后恢复界面。
    def state(self) -> dict[str, Any]:
        """What an interface shows around the conversation: the model, the context, the cost."""
        # cfg：运行配置；此处设为 self.agent.cfg。
        # m：当前元数据或正则匹配结果；此处设为 self.agent.meta。
        cfg, m = self.agent.cfg, self.agent.meta
        # info：当前对象的说明信息；此处设为 调用 session.info（self.dir） 得到的结果。
        info = session.info(self.dir)
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # queued：已排队；此处设为 构造列表（self.queued）。
            # waiting：waiting；此处设为 构造列表（self.waiting）。
            queued, waiting = list(self.queued), list(self.waiting)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"id": self.dir.name, "title": info.get("title") or "", "cwd": str(self.cwd), "busy": self.busy,
                "project": session.project_path(info), "stopping": self.stopping,
                "retry": self.retry, "transport_notice": self.transport_notice,
                "elsewhere": bool(self.elsewhere and not self.busy),
                "pinned": bool(info.get("pinned")), "archived": bool(info.get("archived")),
                "image_max_bytes": attachments.budget(cfg),
                "model": cfg.get("model"), "reasoning_effort": cfg.get("reasoning_effort"),
                "efforts": session.model_efforts(cfg, self.pending.get("model") or cfg.get("model")),
                "compaction": cfg.get("compaction"), "progress_updates": cfg.get("progress_updates") is True,
                "next_question": cfg.get("next_question") is True, "suggestion_turn": self.suggestion_turn,
                "provider": cfg.get("provider") or "openai-responses", "models_scope": ui.models_scope(cfg),
                # which saved connection it runs on: the picker keeps recent and favorite models per connection
                "connection": cfg.get("connection_id") or "current",
                "account": self.account(), "service": ui.service_text(cfg, str(m.get("auth") or "")),
                "context_tokens": m.get("last_context_tokens") or 0, "context_window": cfg.get("context_window"),
                "context_share": ui.context_share(self.agent), "cost": ui.cost_text(self.agent, long=False),
                "model_calls": m.get("model_calls", 0),
                "since": self.asked_at if self.busy else self.elsewhere_since if self.elsewhere else None,
                "steer": bool(hasattr(self.agent.provider, "steerable") and self.agent.provider.steerable(self.agent)),
                "commands": m.get("bash_calls", 0), "items": len(self.agent.items),
                "undo_off": self.snaps.disabled, "queued": queued,
                "queued_messages": waiting, "pending": dict(self.pending)}

    # invalidate_suggestion：invalidate建议；封装会话控制层中的这一处理环节。
    # 参数 persist：persist。
    def invalidate_suggestion(self, *, persist: bool = True) -> None:
        # self.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
        self.suggestions.cancel()
        # self.suggestion_turn：建议轮次；此处设为 空值 None。
        self.suggestion_turn = None
        # 分支条件：persist 不成立。
        if not persist:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # path：文件或资源路径；此处设为 由 self.dir / '.state' / 'workbench.json' 计算得到的值。
        path = self.dir / ".state" / "workbench.json"
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # marker：标记；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path）。
            marker = json.loads(path.read_text(encoding="utf-8"))
            # 分支条件：调用 isinstance（marker, dict） 得到的结果 不成立。
            if not isinstance(marker, dict):
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # marker.pop：取出并移除已处理的成员。
            marker.pop("turn_id", None)
            # session._atomic_write_json：执行原子写入写入JSON，传入 path, marker。
            session._atomic_write_json(path, marker)
        # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
        except (OSError, ValueError):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass

    # suggest：suggest；封装会话控制层中的这一处理环节。
    # 参数 turn：轮次。
    # 参数 cancel：取消。
    def suggest(self, turn: str, *, cancel: bool = False) -> dict[str, Any]:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：turn 不成立 或 turn 不等于 self.suggestion_turn。
            if not turn or turn != self.suggestion_turn:
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"turn": turn, "status": "stale", "text": ""}
            # 分支条件：cancel。
            if cancel:
                # self.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
                self.suggestions.cancel(turn)
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"turn": turn, "status": "cancelled", "text": ""}
            # 分支条件：self.closed 或 self.busy 或 self.elsewhere 或 从 self.agent.cfg 读取键 'next_question'，缺失时得到 None 不是同一对象
            # 真…。
            if self.closed or self.busy or self.elsewhere or self.agent.cfg.get("next_question") is not True:
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"turn": turn, "status": "disabled", "text": ""}
            # 将 调用 self.suggestions.request（turn, self.agent.cfg） 得到的结果 返回给调用方；本函数到此结束。
            return self.suggestions.request(turn, self.agent.cfg, history(self.dir))

    # publish_suggestion：publish建议；封装会话控制层中的这一处理环节。
    # 参数 result：处理结果。
    def publish_suggestion(self, result: dict[str, Any]) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.closed 不成立 且 self.busy 不成立 且 result 中 'turn' 对应的部分 等于 self.suggestion_turn 且 从 self.agent.cfg
            # …。
            if (not self.closed and not self.busy and result["turn"] == self.suggestion_turn
                    and self.agent.cfg.get("next_question") is True):
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "suggestion", **result})

    # account：账户；封装会话控制层中的这一处理环节。
    def account(self) -> str:
        """How this session signs its requests, in the page's words: the terminal's commands are not where a person
        in the browser signs in, and a service of its own address that needs no key is not "not signed in"."""
        # text：当前文本；此处设为 调用 ui.plan_text（self.agent） 得到的结果。
        text = ui.plan_text(self.agent)
        # 分支条件：调用 session.credentials_problem（self.agent.cfg） 得到的结果 是同一对象 空值 None 且 （调用 text.startswith（'Not signe…。
        if session.credentials_problem(self.agent.cfg) is None and (text.startswith("Not signed in")
                                                                     or text.endswith(("no API key", ui.NAME_A_KEY))):
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"Using {self.agent.cfg.get('api_base') or 'the configured service'}"
        # 将 调用 text.replace('/login, or set', 'sign in under Settings, or se…（文本 'no key: freehand login an…
        # 返回给调用方；本函数到此结束。
        return (text.replace("/login, or set", "sign in under Settings, or set")
                .replace("no key: freehand login anthropic", "no key: add one under Settings"))

    # ---- another process at work on this session ------------------------------------------------------------------ #
    # _journal_size：事件日志大小；封装会话控制层中的这一处理环节。
    def _journal_size(self) -> int:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 (self.dir / 'log' / 'journal.jsonl').stat().st_size 返回给调用方；本函数到此结束。
            return (self.dir / "log" / "journal.jsonl").stat().st_size
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 0 返回给调用方；本函数到此结束。
            return 0

    # locked_elsewhere：加锁elsewhere；封装会话控制层中的这一处理环节。
    def locked_elsewhere(self) -> bool:
        """Whether another Freehand process runs a turn of this session now: it holds the session's lock. Looked at
        with a shared lock let go at once, and only when there is reason to (see watch), since the other process
        could not take the lock in the moment this one holds it."""
        # 分支条件：fcntl 是同一对象 空值 None 或 self.busy。
        if fcntl is None or self.busy:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # fd：文件描述符；此处设为 调用 os.open（由 self.agent.state_dir / 'session.lock' 计算得到的值,…） 得到的结果。
            fd = os.open(self.agent.state_dir / "session.lock", os.O_RDONLY)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # fcntl.flock：执行flock，传入 fd, 由 fcntl.LOCK_SH | fcntl.LOCK_NB 计算得到的值。
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        else:
            # fcntl.flock：执行flock，传入 fd, fcntl.LOCK_UN。
            fcntl.flock(fd, fcntl.LOCK_UN)
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        finally:
            # os.close：关闭资源，释放连接或文件句柄。
            os.close(fd)

    # mine：本方内容；封装会话控制层中的这一处理环节。
    def mine(self) -> None:
        """What this process wrote to the journal is not another's work."""
        # self.journal_size：事件日志大小；此处设为 调用 self._journal_size 得到的结果。
        self.journal_size = self._journal_size()

    # watch：监视器；封装会话控制层中的这一处理环节。
    def watch(self) -> None:
        """Follow another process's turn: when the journal grows while nothing runs here, the page gets the session
        again as it now is ("external"), with whether that turn still runs; once it ends, this agent takes up its
        transcript, so the next message here goes on from it."""
        # 循环条件：self.closed 不成立；退出由条件变化、break 或返回控制。
        while not self.closed:
            # time.sleep：等待指定时间，避免立即重试造成忙循环。
            time.sleep(WATCH_EVERY_S)
            # 分支条件：self.busy。
            if self.busy:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # size：当前大小；此处设为 调用 self._journal_size 得到的结果。
            size = self._journal_size()
            # 分支条件：size 等于 self.journal_size 且 self.elsewhere 不成立。
            if size == self.journal_size and not self.elsewhere:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # was：was；此处设为 self.elsewhere。
            was = self.elsewhere
            # now：当前时刻；此处设为 调用 self.locked_elsewhere 得到的结果。
            now = self.locked_elsewhere()
            # 分支条件：size 等于 self.journal_size 且 now 等于 was。
            if size == self.journal_size and now == was:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # 分支条件：self.busy 或 self.closed。
                if self.busy or self.closed:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # shown：最终展示内容；此处设为 调用 history（self.dir） 得到的结果。
                    shown = history(self.dir)
                # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
                except (OSError, ValueError):      # a line half written as it was read: looked at again next time
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # self.invalidate_suggestion：执行invalidate建议，传入 。
                self.invalidate_suggestion(persist=False)
                # self.journal_size：事件日志大小；此处设为 size。
                self.journal_size = size
                # self.elsewhere：elsewhere；此处设为 now。
                self.elsewhere = now
                # 分支条件：now 不成立。
                if not now:
                    # self.agent.sync：执行sync，传入 。
                    self.agent.sync()
                    # self.fresh：强制刷新；此处设为 self.fresh 且 self.agent.items 不成立。
                    self.fresh = self.fresh and not self.agent.items
                # asks：asks；此处设为 遍历并筛选后生成 e。
                # 推导式变量 e：从 shown 逐项取得；仅在本推导式中使用。
                asks = [e for e in shown if e["type"] == "user" and not e.get("queued")]
                # self.elsewhere_since：elsewhere起点；此处设为 按 now 选择两个候选值之一。
                self.elsewhere_since = ((asks[-1].get("at") if asks else None) or time.time()) if now else None
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "external", "state": self.state(), "history": shown, "done": was and not now})

    # observe：把运行时观察事件转换为控制层状态与界面通知。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def observe(self, kind: str, data: dict[str, Any]) -> None:
        # 分支条件：kind 等于 文本 'model_call'。
        if kind == "model_call":
            # self._said：已输出；此处设为 文本 ''。
            # self._said_at：已输出位置；此处设为 计算长度（self.agent.items）。
            self._said, self._said_at = "", len(self.agent.items)
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "model_call", "turn": data.get("turn")})
        # 分支条件：kind 等于 文本 'stream'。
        elif kind == "stream":
            # 分支条件：self.retry。
            if self.retry:
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "retry_end"})
            # event：当前事件；此处设为 data 中 文本 'event' 对应的部分。
            # d：当前目录或记录；此处设为 data 中 文本 'data' 对应的部分。
            event, d = data["event"], data["data"]
            # 分支条件：event 等于 文本 'response.output_text.delta'。
            if event == "response.output_text.delta":
                # 更新 self._said：self._said += d.get('delta', '')；在原有值上应用本次变化。
                self._said += d.get("delta", "")
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "text", "delta": d.get("delta", "")})
            # 分支条件：event 等于 文本 'response.reasoning_summary_text.delta'。
            elif event == "response.reasoning_summary_text.delta":
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "reasoning", "delta": d.get("delta", "")})
            # 分支条件：event 属于 包含 3 项的元组。
            elif event in ("response.output_item.done", "response.completed", "response.reasoning_summary_part.done"):
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "block_end"})
        # 分支条件：kind 等于 文本 'tool_start'。
        elif kind == "tool_start":
            # 更新 self._turn_tools：self._turn_tools += 1；在原有值上应用本次变化。
            self._turn_tools += 1
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "tool_start", "name": data["name"], "args": data["args"]})
            # 分支条件：data 中 文本 'name' 对应的部分 等于 文本 'bash'。
            if data["name"] == "bash":
                # self.follow_output：执行follow输出，传入 。
                self.follow_output()
        # 分支条件：kind 等于 文本 'tool_end'。
        elif kind == "tool_end":
            # 分支条件：self.tail。
            if self.tail:
                # self.tail.set：发出信号或设置状态，通知其他等待方。
                self.tail.set()
            # output：输出内容；此处设为 转换成文本（data 中 文本 'result' 对应的部分）。
            # ok：是否成功；此处设为 真值 True。
            # status：操作状态；此处设为 文本 ''。
            output, ok, status = str(data["result"]), True, ""
            # 分支条件：data 中 文本 'name' 对应的部分 等于 文本 'bash'。
            if data["name"] == "bash":
                # 更新 output, ok, status，采用 调用 ui.bash_parts（output） 得到的结果。
                output, ok, status = ui.bash_parts(output)
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "tool_end", "name": data["name"], "output": clip(output), "ok": ok, "status": status})
        # 分支条件：kind 等于 文本 'compaction_start'。
        elif kind == "compaction_start":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": kind})
        # 分支条件：kind 属于 包含 2 项的元组。
        elif kind in ("compaction", "compaction_failed"):
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "compaction", "note": ui.compaction_note(data), "state": self.state()})
        # 分支条件：kind 等于 文本 'transcript_edit'。
        elif kind == "transcript_edit":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({**edit_event(data, data.get("when") == "between turns"), "state": self.state()})
        # 分支条件：kind 等于 文本 'delivered'。
        elif kind == "delivered":
            # text：当前文本；此处设为 转换成文本（从 data 读取键 文本 'text'，缺失时用 文本 ''）。
            text = str(data.get("text", ""))
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # entry：当前记录；此处设为 调用 self.forget_waiting（text, 文本 'steer'） 得到的结果。
                entry = self.forget_waiting(text, "steer")
                # pictures：图片；此处设为 遍历并筛选后生成 export.store_image(self.dir, base64.b64decode(p…。
                # 推导式变量 p：从 data.get('images', []) 逐项取得；仅在本推导式中使用。
                pictures = [export.store_image(self.dir, base64.b64decode(p["image_url"].split(",", 1)[1])).name
                            for p in data.get("images", [])]
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "user", "text": text, "queued": True,
                       "queue_id": entry.get("id") if entry else None, "images": len(pictures), "pictures": pictures})
        # 分支条件：kind 等于 文本 'retry'。
        elif kind == "retry":
            # 更新 self._said，采用 文本 ''。
            self._said = ""                               # the call streams the whole reply again
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "retry", **data})
        # 分支条件：kind 等于 文本 'transport_fallback'。
        elif kind == "transport_fallback":
            # 更新 self._said，采用 文本 ''。
            self._said = ""
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": kind, **data})

    # follow_output：follow输出；封装会话控制层中的这一处理环节。
    def follow_output(self) -> None:
        """While a command runs, pass on what it prints. The runtime writes a command's output to a file of its own
        as it comes; that file is read here, so the runtime does not have to know anybody is watching."""
        # out_dir：out目录；此处设为 self.agent.out_dir。
        out_dir = self.agent.out_dir
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # before：变更前的状态；此处设为 构造去重集合（调用 os.listdir（out_dir） 得到的结果）。
            before = set(os.listdir(out_dir))
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # stop：停止；此处设为 创建跨线程信号：threading。
        # self.tail：保留的尾部；此处设为 创建跨线程信号：threading。
        stop = self.tail = threading.Event()

        # read：读取；封装会话控制层中的这一处理环节。
        def read() -> None:
            # path：文件或资源路径；此处设为 空值 None。
            # sent：已经发送的次数或序号；此处设为 0。
            # skipped：skipped；此处设为 假值 False。
            path, sent, skipped = None, 0, False
            # decoder：解码器；此处设为 调用 codecs.getincrementaldecoder('utf-8')（文本 'replace'） 得到的结果。
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            # 循环条件：sent 小于 OUTPUT_MAX；退出由条件变化、break 或返回控制。
            while sent < OUTPUT_MAX:
                # done：是否完成或已完成对象；此处设为 调用 stop.wait（TAIL_EVERY_S） 得到的结果。
                done = stop.wait(TAIL_EVERY_S)
                # 分支条件：path 是同一对象 空值 None。
                if path is None:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # new：新值或新状态；此处设为 排序后生成新列表（由 set(os.listdir(out_dir)) - before 计算得到的值）。
                        new = sorted(set(os.listdir(out_dir)) - before)
                    # 捕获 OSError，在此执行对应的处理策略。
                    except OSError:
                        # 更新 new，采用 空列表。
                        new = []
                    # 更新 path，采用 按 new 选择两个候选值之一。
                    path = out_dir / new[-1] if new else None
                # 分支条件：path 不是同一对象 空值 None。
                if path is not None:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # 进入受管理区域：调用 open（path, 文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
                        # 区域变量 f：当前文件句柄或回调。
                        with open(path, "rb") as f:
                            # f.seek：执行seek，传入 decoder_pos 中 0 对应的部分。
                            f.seek(decoder_pos[0])
                            # raw：尚未解析或规范化的原始输入；此处设为 调用 f.read（由 OUTPUT_MAX * 4 计算得到的值） 得到的结果。
                            raw = f.read(OUTPUT_MAX * 4)
                    # 捕获 OSError，在此执行对应的处理策略。
                    except OSError:
                        # 更新 raw，采用 b''。
                        raw = b""
                    # 更新 decoder_pos[0]：decoder_pos[0] += len(raw)；在原有值上应用本次变化。
                    decoder_pos[0] += len(raw)
                    # text：当前文本；此处设为 把字节解码为文本：decoder（raw）。
                    text = decoder.decode(raw)
                    # 分支条件：skipped 不成立 且 文本 '\n' 属于 text。
                    if not skipped and "\n" in text:       # the file's first line is the command itself
                        # 更新 text, skipped，采用 包含 2 项的元组。
                        text, skipped = text.split("\n", 1)[1], True
                    # 分支条件：skipped 不成立。
                    elif not skipped:
                        # 更新 text，采用 文本 ''。
                        text = ""
                    # 分支条件：text 且 done 不成立。
                    if text and not done:
                        # 更新 sent：sent += len(text)；在原有值上应用本次变化。
                        sent += len(text)
                        # self.emit：执行发送事件，传入 按字段组织的字典。
                        self.emit({"type": "tool_output", "delta": text})
                # 分支条件：done。
                if done:
                    # 将 空值 返回给调用方；本函数到此结束。
                    return

        # decoder_pos：解码器位置；此处设为 包含 1 项的列表。
        decoder_pos = [0]
        # threading.Thread(target=read, name='freehand-tail', daemon=Tr…：执行Thread(target=read, name='freehand-tail',
        # daemon=Tr…，传入 。
        threading.Thread(target=read, name="freehand-tail", daemon=True).start()

    # ---- turns ---------------------------------------------------------------------------------------------------- #
    # send：接收界面提交的消息；依据当前运行状态决定启动、排队或引导。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    # 参数 mode：当前处理模式。
    def send(self, text: str, images: list[tuple[str, bytes]] | None = None, mode: str = "steer") -> str:
        """Start a turn, steer the running one, or defer a separate turn until it finishes.
        Returns "started" or "queued". Raises ControlError when there is nothing to sign a request with."""
        # 分支条件：mode 不属于 包含 2 项的元组。
        if mode not in ("steer", "queue"):
            # 抛出 调用 ControlError（文本 'Message mode must be steer or queue.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("Message mode must be steer or queue.")
        # 更新 text，采用 移除首尾指定字符：text。
        text = text.strip()
        # 分支条件：text 不成立 且 images 不成立。
        if not text and not images:
            # 抛出 调用 ControlError（文本 'The message is empty.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("The message is empty.")
        # 更新 text，采用 text 或 文本 '(see the image)'。
        text = text or "(see the image)"
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.busy。
            if self.busy:
                # parts：拆分后的内容片段；此处设为 遍历并筛选后生成 image_part(data)。
                # 推导式变量 _：从 images or [] 逐项取得；仅在本推导式中使用。
                # 推导式变量 data：从 images or [] 逐项取得；仅在本推导式中使用。
                parts = [image_part(data) for _, data in images or []]
                # attachments：附件；此处设为 遍历并筛选后生成 {'name': name, 'picture': export.store_image(se…。
                # 推导式变量 name：从 images or [] 逐项取得；仅在本推导式中使用。
                # 推导式变量 data：从 images or [] 逐项取得；仅在本推导式中使用。
                attachments = [{"name": name, "picture": export.store_image(self.dir / ".state" / "queue", data).name}
                               for name, data in images or []]
                # self.queued.append：追加到集合，留给后续步骤处理。
                self.queued.append(text)
                # self.waiting.append：追加到集合，留给后续步骤处理。
                self.waiting.append({"id": uuid.uuid4().hex, "text": text, "mode": mode, "images": attachments})
                # 分支条件：mode 等于 文本 'queue'。
                if mode == "queue":
                    # self.deferred.append：追加到集合，留给后续步骤处理。
                    self.deferred.append((text, list(images or [])))
                else:
                    # self.agent.queue_message：执行队列消息，传入 text, 遍历并筛选后生成 p。
                    # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
                    self.agent.queue_message(text, [p for p in parts if p])
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "queue_changed", "state": self.state()})
                # 将 文本 'queued' 返回给调用方；本函数到此结束。
                return "queued"
            # 分支条件：调用 self.locked_elsewhere 得到的结果。
            if self.locked_elsewhere():
                # self.elsewhere：elsewhere；此处设为 真值 True。
                self.elsewhere = True
                # 抛出 调用 ControlError（文本 'The model is working on this session i…） 得到的结果，让上层按错误路径处理。
                raise ControlError("The model is working on this session in another Freehand window or terminal. "
                                   "Your message stays in the input: send it once that turn is done.")
            # problem：问题；此处设为 调用 session.credentials_problem（self.agent.cfg） 得到的结果。
            problem = session.credentials_problem(self.agent.cfg)
            # 分支条件：problem。
            if problem:
                # 抛出 调用 ControlError（problem） 得到的结果，让上层按错误路径处理。
                raise ControlError(problem)
            # self.invalidate_suggestion：执行invalidate建议，传入 。
            self.invalidate_suggestion()
            # self.agent.reset_cancel：执行重置取消，传入 。
            self.agent.reset_cancel()
            # self.stopping：stopping；此处设为 假值 False。
            self.stopping = False
            # self.busy：busy；此处设为 真值 True。
            self.busy = True
            # self.asked_at：用户请求位置；此处设为 读取当前时间戳：time。
            self.asked_at = time.time()
        # self.emit：执行发送事件，传入 按字段组织的字典。
        self.emit({"type": "user", "text": text, "images": len(images or []), "n": len(self.asked())})
        # self.worker：工作进程；此处设为 调用 threading.Thread 得到的结果。
        self.worker = threading.Thread(target=self.work, args=(text, images or []), name="freehand-turn", daemon=True)
        # self.worker.start：启动后台操作。
        self.worker.start()
        # 将 文本 'started' 返回给调用方；本函数到此结束。
        return "started"

    # forget_waiting：forgetwaiting；封装会话控制层中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 mode：当前处理模式。
    # 参数 latest：latest。
    def forget_waiting(self, text: str, mode: str, latest: bool = False) -> dict[str, Any] | None:
        """Delivery and withdrawal must not consume an identical message queued in the other mode."""
        # indices：indices；此处设为 按 latest 选择两个候选值之一。
        indices = range(len(self.waiting) - 1, -1, -1) if latest else range(len(self.waiting))
        # entry：当前记录；此处设为 调用 next（遍历并筛选后生成 self.waiting.pop(i), 空值 None） 得到的结果。
        # 推导式变量 i：从 indices 逐项取得；仅在本推导式中使用。
        entry = next((self.waiting.pop(i) for i in indices
                      if self.waiting[i]["text"] == text and self.waiting[i]["mode"] == mode), None)
        # 分支条件：entry 不是同一对象 空值 None 且 text 属于 self.queued。
        if entry is not None and text in self.queued:
            # self.queued.remove：执行移除，传入 text。
            self.queued.remove(text)
        # 将 entry 返回给调用方；本函数到此结束。
        return entry

    # unqueue：unqueue；封装会话控制层中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 queue_id：队列标识。
    def unqueue(self, text: str, queue_id: str = "") -> None:
        """An ID identifies a particular follow-up even when several have identical text."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # entry：当前记录；此处设为 按 queue_id 选择两个候选值之一。
            # 推导式变量 e：从 self.waiting 逐项取得；仅在本推导式中使用。
            entry = next((e for e in self.waiting if e["id"] == queue_id), None) if queue_id else None
            # 分支条件：queue_id 且 entry 是同一对象 空值 None。
            if queue_id and entry is None:
                # 抛出 调用 ControlError（文本 'The model has read it already.'） 得到的结果，让上层按错误路径处理。
                raise ControlError("The model has read it already.")
            # 分支条件：entry 不是同一对象 空值 None。
            if entry is not None:
                # 更新 text，采用 entry 中 文本 'text' 对应的部分。
                text = entry["text"]
            # 分支条件：entry 是同一对象 空值 None 或 entry 中 'mode' 对应的部分 等于 文本 'queue'。
            if entry is None or entry["mode"] == "queue":
                # deferred：deferred；此处设为 遍历并筛选后生成 e。
                # 推导式变量 e：从 self.waiting 逐项取得；仅在本推导式中使用。
                deferred = [e for e in self.waiting if e["mode"] == "queue"]
                # index：索引或索引表；此处设为 调用 next（遍历并筛选后生成 i, 空值 None） 得到的结果。
                # 推导式变量 i：从 range(len(self.deferred) - 1, -1, -1) 逐项取得；仅在本推导式中使用。
                index = next((i for i in range(len(self.deferred) - 1, -1, -1)
                              if (deferred[i]["id"] == queue_id if queue_id else self.deferred[i][0] == text)), None)
                # 分支条件：index 不是同一对象 空值 None。
                if index is not None:
                    # 删除 self.deferred[index]，避免后续继续使用这些旧状态。
                    del self.deferred[index]
                    # removed：被移除的条目或数量；此处设为 按 index 小于 计算长度（deferred） 选择两个候选值之一。
                    removed = deferred[index] if index < len(deferred) else None
                    # 分支条件：removed。
                    if removed:
                        # self.waiting.remove：执行移除，传入 removed。
                        self.waiting.remove(removed)
                    # self.queued.remove：执行移除，传入 text。
                    self.queued.remove(text)
                    # self.emit：执行发送事件，传入 按字段组织的字典。
                    self.emit({"type": "unqueued", "text": text, "queue_id": removed["id"] if removed else None,
                               "state": self.state()})
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
            # 分支条件：entry 不是同一对象 空值 None。
            if entry is not None:
                # matches：匹配集合；此处设为 遍历并筛选后生成 e。
                # 推导式变量 e：从 self.waiting 逐项取得；仅在本推导式中使用。
                matches = [e for e in self.waiting if e["mode"] == "steer" and e["text"] == text]
                # 分支条件：matches 中 -1 对应的部分 不是同一对象 entry。
                if matches[-1] is not entry:
                    # 抛出 调用 ControlError（文本 'Take back the newest matching message …） 得到的结果，让上层按错误路径处理。
                    raise ControlError("Take back the newest matching message first.")
            # 分支条件：text 不属于 self.queued 或 调用 self.agent.unqueue（text） 得到的结果 不成立。
            if text not in self.queued or not self.agent.unqueue(text):
                # 抛出 调用 ControlError（文本 'The model has read it already.'） 得到的结果，让上层按错误路径处理。
                raise ControlError("The model has read it already.")
            # 更新 removed，采用 调用 self.forget_waiting（text, 文本 'steer'） 得到的结果。
            removed = self.forget_waiting(text, "steer", latest=True)
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "unqueued", "text": text, "queue_id": removed["id"] if removed else None,
                       "state": self.state()})

    # name：名称；封装会话控制层中的这一处理环节。
    def name(self) -> None:
        """The session's name, from its first exchange, when the person has not given it one."""
        # title：界面标题；此处设为 调用 session.auto_title（self.dir） 得到的结果。
        title = session.auto_title(self.dir)
        # 分支条件：title。
        if title:
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "title", "title": title})

    # asked：用户请求；封装会话控制层中的这一处理环节。
    def asked(self) -> list[dict[str, Any]]:
        """The messages the person sent as turns (not the ones delivered mid-turn), oldest first."""
        # 将 遍历并筛选后生成 e 返回给调用方；本函数到此结束。
        # 推导式变量 e：从 export.timeline(self.dir) 逐项取得；仅在本推导式中使用。
        return [e for e in export.timeline(self.dir) if e["kind"] == "user" and not e.get("queued")]

    # work：后台任务；封装会话控制层中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    def work(self, text: str, images: list[tuple[str, bytes]]) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # message：消息文本或消息对象；此处设为 text。
            message: str | None = text
            # 循环条件：message；退出由条件变化、break 或返回控制。
            while message:
                # 分支条件：调用 self.turn（message, images） 得到的结果 不成立。
                if not self.turn(message, images):
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
                with self.lock:
                    # leftovers：leftovers；此处设为 调用 self.agent.take_pending 得到的结果。
                    leftovers = self.agent.take_pending(limit=1)
                    # parts：拆分后的内容片段；此处设为 按 leftovers 选择两个候选值之一。
                    message, parts = leftovers[0] if leftovers else (None, [])
                    # mode：当前处理模式；此处设为 文本 'steer'。
                    mode = "steer"
                    # 更新 images，采用 遍历并筛选后生成 ('image', base64.b64decode(p['image_url'].split…。
                    # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
                    images = [("image", base64.b64decode(p["image_url"].split(",", 1)[1])) for p in parts]
                    # 分支条件：message 是同一对象 空值 None 且 self.deferred。
                    if message is None and self.deferred:
                        # 更新 message, images，采用 调用 self.deferred.pop（0） 得到的结果。
                        message, images = self.deferred.pop(0)
                        # 更新 mode，采用 文本 'queue'。
                        mode = "queue"
                        # 更新 parts，采用 遍历并筛选后生成 image_part(data)。
                        # 推导式变量 _：从 images 逐项取得；仅在本推导式中使用。
                        # 推导式变量 data：从 images 逐项取得；仅在本推导式中使用。
                        parts = [image_part(data) for _, data in images]
                        # 更新 parts，采用 遍历并筛选后生成 p。
                        # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
                        parts = [p for p in parts if p]
                    # 分支条件：message。
                    if message:
                        # entry：当前记录；此处设为 调用 self.forget_waiting（message, mode） 得到的结果。
                        entry = self.forget_waiting(message, mode)
                        # self.emit：执行发送事件，传入 按字段组织的字典。
                        # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
                        self.emit({"type": "user", "text": message, "images": len(images),
                                   "queue_id": entry.get("id") if entry else None,
                                   "pics": [p["image_url"] for p in parts], "n": len(self.asked())})
                    else:
                        # 结束当前循环，转到循环后面的处理。
                        break
        finally:
            # 分支条件：self.tail。
            if self.tail:
                # self.tail.set：发出信号或设置状态，通知其他等待方。
                self.tail.set()
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # self.mine：执行本方内容，传入 。
                self.mine()
                # self.busy：busy；此处设为 假值 False。
                self.busy = False
                # self.stopping：stopping；此处设为 假值 False。
                self.stopping = False
                # 分支条件：self.deferred。
                if self.deferred:
                    # A failed turn must not silently discard the follow-ups it never started.
                    # self.emit：执行发送事件，传入 按字段组织的字典。
                    # 推导式变量 text：从 self.deferred 逐项取得；仅在本推导式中使用。
                    # 推导式变量 _：从 self.deferred 逐项取得；仅在本推导式中使用。
                    # 推导式变量 images：从 self.deferred 逐项取得；仅在本推导式中使用。
                    # 推导式变量 name：从 images 逐项取得；仅在本推导式中使用。
                    # 推导式变量 data：从 images 逐项取得；仅在本推导式中使用。
                    self.emit({"type": "returned", "texts": [text for text, _ in self.deferred],
                               "images": [{"name": name, "data": base64.b64encode(data).decode("ascii"),
                                           "url": (image_part(data) or {}).get("image_url")}
                                          for _, images in self.deferred for name, data in images]})
                # self.queued.clear：清空已有状态，为下一阶段准备。
                self.queued.clear()
                # self.waiting.clear：清空已有状态，为下一阶段准备。
                self.waiting.clear()
                # self.deferred.clear：清空已有状态，为下一阶段准备。
                self.deferred.clear()
                # problem：问题；此处设为 调用 self.apply_pending 得到的结果。
                problem = self.apply_pending()
                # state：当前状态；此处设为 调用 self.state 得到的结果。
                state = self.state()
                # A visible "Stopped" receipt must mean rewind is safe, not that cleanup is still busy.
                # stopped：stopped；此处设为 self._interrupted_event。
                # self._interrupted_event：中断事件；此处设为 空值 None。
                stopped, self._interrupted_event = self._interrupted_event, None
                # 分支条件：stopped 不是同一对象 空值 None。
                if stopped is not None:
                    # self.emit：执行发送事件，传入 按字段组织的字典。
                    self.emit({**stopped, "state": state})
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": "idle", "state": state, **({"problem": problem} if problem else {})})

    # apply_pending：apply待处理；封装会话控制层中的这一处理环节。
    def apply_pending(self) -> str | None:
        """The model or effort chosen while the turn ran, set now that it is over (what could not be, said)."""
        # pending：尚待处理的内容；此处设为 self.pending。
        # self.pending：尚待处理的内容；此处设为 空字典。
        pending, self.pending = self.pending, {}
        # 遍历 排序后生成新列表（调用 pending.items 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        # 循环变量 value：当前待处理的值。
        # 回调参数 kv：kv；调用匿名函数时才传入。
        for key, value in sorted(pending.items(), key=lambda kv: kv[0] != "model"):    # the effort is the model's
            # 分支条件：key 等于 文本 'reasoning_effort'。
            if key == "reasoning_effort":
                # 更新 value，采用 调用 session.fit_effort（value, 调用 session.model_efforts（self.agent.cfg）…） 得到的结果。
                value = session.fit_effort(value, session.model_efforts(self.agent.cfg))
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.configure：执行configure，传入 key, value。
                self.configure(key, value)
            # 捕获 ControlError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ControlError as exc:
                # 将 转换成文本（exc） 返回给调用方；本函数到此结束。
                return str(exc)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # turn：在后台推进一次用户提交，连接运行时、快照、错误处理和结束通知。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    def turn(self, text: str, images: list[tuple[str, bytes]]) -> bool:
        # self.agent.sync：执行sync，传入 。
        self.agent.sync()                    # turns run meanwhile by another Freehand on this session come first
        # asked：用户请求；此处设为 text。
        # at：当前处理位置或索引；此处设为 计算长度（self.agent.items）。
        # sent：已经发送的次数或序号；此处设为 读取当前时间戳：time。
        asked, at, sent = text, len(self.agent.items), time.time()
        # snap：快照；此处设为 空字典。
        snap: dict[str, Any] = {}
        # self._turn_tools：轮次工具；此处设为 0。
        self._turn_tools = 0

        # record：record；封装会话控制层中的这一处理环节。
        # 参数 commit：Git 提交标识。
        def record(commit: str | None) -> None:
            # 更新 snap['commit']，写入 commit。
            snap["commit"] = commit
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # self.save_messages：执行保存消息，传入 由 self.messages() + [{'items': at, 'commit': commit, 'text': as……。
                self.save_messages(self.messages()
                                   + [{"items": at, "commit": commit, "text": asked[:4000], "time": sent}])
        # the snapshot of the files is taken while the model is first called: commands wait for it, the model does not
        # ready：是否已就绪；此处设为 调用 self.snaps.checkpoint_async（asked.splitlines() 中 0 对应的部分 中 :80 对应的部分, reco…。
        ready = self.snaps.checkpoint_async(asked.splitlines()[0][:80], record)
        # self._last_snap：上次快照；此处设为 ready。
        self._last_snap = ready
        # 更新 self.agent.tools_gate，写入 ready。
        self.agent.tools_gate = ready
        # parts：拆分后的内容片段；此处设为 空列表。
        parts = []
        # 遍历 images；逐项处理以保留条目之间的对应关系。
        # 循环变量 _：内部辅助操作。
        # 循环变量 data：本次读写的数据。
        for _, data in images:
            # export.store_image：执行store图片，传入 self.dir, data。
            export.store_image(self.dir, data)
            # parts.append：追加到集合，留给后续步骤处理。
            parts.append(image_part(data))
        # 分支条件：self.fresh。
        if self.fresh:
            # trusted：可信；此处设为 从 self.agent.cfg 读取键 文本 'project_instructions'，缺失时用 真值 True 不是同一对象 假值 False。
            trusted = self.agent.cfg.get("project_instructions", True) is not False
            # 更新 text，采用 由 session.context_block(self.cwd, project=trusted, mcp_names=se… 计算得到的值。
            text = session.context_block(self.cwd, project=trusted, mcp_names=self.mcp_names) + text
            # self.fresh：强制刷新；此处设为 假值 False。
            self.fresh = False
        # 分支条件：self.mcp_refresh 不是同一对象 空值 None。
        elif self.mcp_refresh is not None:
            # 更新 text，采用 由 self.mcp_refresh + '\n\n' + text 计算得到的值。
            text = self.mcp_refresh + "\n\n" + text
        # self.mcp_refresh：mcp刷新；此处设为 空值 None。
        self.mcp_refresh = None
        # t0：计时起点；此处设为 读取当前时间戳：time。
        t0 = time.time()
        # kept：保留下来的条目；此处设为 空值 None。
        kept: dict[str, Any] | None = None

        # stopped：stopped；封装会话控制层中的这一处理环节。
        def stopped() -> None:
            # Run by submit() while it still holds the session lock: saved after that, this could replace the turn
            # another window had started meanwhile.
            # The part of a reply on screen when it was stopped stays in the conversation, for the model too: what
            # the person read and answers is what the model goes on from. A call that had ended put its own there.
            # 声明 kept 使用外层已有绑定，赋值将更新共享状态。
            nonlocal kept
            # cut：截断或切分位置；此处设为 按 计算长度（self.agent.items） 等于 self._said_at 选择两个候选值之一。
            cut = self._said.strip() if len(self.agent.items) == self._said_at else ""
            # kept：保留下来的条目；此处设为 按 cut 选择两个候选值之一。
            kept = said_item(self.agent.provider.name, cut) if cut else None
            # 分支条件：kept。
            if kept:
                # self.agent.journal：追加事件日志，供历史回放与诊断使用。
                self.agent.journal("assistant", text=cut)
            # self.agent.interrupted：执行中断，传入 。
            self.agent.interrupted()
            # 分支条件：kept。
            if kept:
                # self.agent.items.append：追加到集合，留给后续步骤处理。
                self.agent.items.append(kept)
                # self.agent.save_transcript：把下一次模型要使用的历史持久化。
                self.agent.save_transcript()
                # self.agent.save_meta：保存计数和状态，供恢复会话读取。
                self.agent.save_meta()

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # status：操作状态；此处设为 调用 self.agent.submit（text, 遍历并筛选后生成 p） 得到的结果。
            # summary：摘要或简要状态；此处设为 调用 self.agent.submit（text, 遍历并筛选后生成 p） 得到的结果。
            # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
            status, summary = self.agent.submit(text, [p for p in parts if p], clear_cancel=False, on_cancel=stopped)
        # 捕获 (Cancelled, KeyboardInterrupt)，在此执行对应的处理策略。
        except (Cancelled, KeyboardInterrupt):
            # self._said：已输出；此处设为 文本 ''。
            self._said = ""
            # pending：尚待处理的内容；此处设为 调用 self.agent.take_pending 得到的结果。
            pending = self.agent.take_pending()
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # deferred：deferred；此处设为 self.deferred。
                # self.deferred：deferred；此处设为 空列表。
                deferred, self.deferred = self.deferred, []
            # 更新 pending：pending += [(text, [p for _, data in images if (p := image_pa…；在原有值上应用本次变化。
            # 推导式变量 _：从 images 逐项取得；仅在本推导式中使用。
            # 推导式变量 data：从 images 逐项取得；仅在本推导式中使用。
            # p：当前路径或处理对象；在条件计算时保存 调用 image_part（data） 得到的结果。
            # 推导式变量 text：从 deferred 逐项取得；仅在本推导式中使用。
            # 推导式变量 images：从 deferred 逐项取得；仅在本推导式中使用。
            pending += [(text, [p for _, data in images if (p := image_part(data))]) for text, images in deferred]
            # dropped：被丢弃的内容或数量；此处设为 遍历并筛选后生成 text。
            # 推导式变量 text：从 pending 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 pending 逐项取得；仅在本推导式中使用。
            dropped = [text for text, _ in pending]
            # returned_images：已返回图片；此处设为 遍历并筛选后生成 {'name': 'image', 'data': p['image_url'].split(…。
            # 推导式变量 _：从 pending 逐项取得；仅在本推导式中使用。
            # 推导式变量 parts：从 pending 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
            returned_images = [{"name": "image", "data": p["image_url"].split(",", 1)[1], "url": p["image_url"]}
                               for _, parts in pending for p in parts]
            # Never block stop on an unfinished initial snapshot, and skip diffing when no tool ran in this turn.
            # 分支条件：调用 ready.is_set 得到的结果 且 self._turn_tools 大于 0。
            if ready.is_set() and self._turn_tools > 0:
                # self.report_changes：执行报告变更，传入 从 snap 读取键 文本 'commit'，缺失时得到 None。
                self.report_changes(snap.get("commit"))
            # the person's own messages as typed go back to the input (not_sent also holds shared `!` output)
            # self._interrupted_event：中断事件；此处设为 按字段组织的字典。
            self._interrupted_event = {"type": "turn_end", "status": "interrupted", "summary": "",
                                       "not_sent": dropped, "give_back": list(self.queued),
                                       "returned_images": returned_images, "kept": bool(kept)}
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 捕获 SessionBusy，在此执行对应的处理策略。
        except SessionBusy:
            # ready.wait：等待操作结束或收到信号。
            ready.wait()
            # taken by another process just now: the message was not sent, and goes back to the input
            # self.elsewhere：elsewhere；此处设为 真值 True。
            self.elsewhere = True
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "turn_end", "status": "error", "not_sent": [asked], "give_back": [asked],
                       "summary": "The model is working on this session in another Freehand window or terminal; "
                                  "your message was not sent."})
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # ready.wait：等待操作结束或收到信号。
            ready.wait()
            # self.report_changes：执行报告变更，传入 从 snap 读取键 文本 'commit'，缺失时得到 None。
            self.report_changes(snap.get("commit"))
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "turn_end", "status": "error", "summary": repr(exc)})
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        finally:
            # 更新 self.agent.tools_gate，写入 空值 None。
            self.agent.tools_gate = None
        # ready.wait：等待操作结束或收到信号。
        ready.wait()
        # self.report_changes：执行报告变更，传入 从 snap 读取键 文本 'commit'，缺失时得到 None。
        self.report_changes(snap.get("commit"))
        # elapsed_s：elapsed，单位为秒；此处设为 调用 round（由 time.time() - t0 计算得到的值, 1） 得到的结果。
        elapsed_s = round(time.time() - t0, 1)
        # self.emit：执行发送事件，传入 按字段组织的字典。
        self.emit({"type": "turn_end", "status": status, "summary": summary if status != "replied" else "",
                   "elapsed_s": elapsed_s})
        # hooks.run_event：执行运行事件，传入 文本 'post_turn', 按字段组织的字典。
        hooks.run_event("post_turn", {"session": self.dir.name, "cwd": str(self.cwd), "status": status,
                                      "elapsed_s": elapsed_s}, cwd=self.cwd, blocking=False)
        # 分支条件：status 属于 包含 2 项的元组 且 self.titling 不成立 且 调用 session.auto_titles 得到的结果。
        if status in ("replied", "done") and not self.titling and session.auto_titles():
            # self.titling：titling；此处设为 真值 True。
            self.titling = True                           # one try per session opened: a failed one is not repeated
            # threading.Thread(target=self.name, name='freehand-title', dae…：执行name, name='freehand-title', dae…，传入 。
            threading.Thread(target=self.name, name="freehand-title", daemon=True).start()
        # 将 status 属于 包含 2 项的元组 返回给调用方；本函数到此结束。
        return status in ("replied", "done")

    # report_changes：报告变更；封装会话控制层中的这一处理环节。
    # 参数 commit：Git 提交标识。
    def report_changes(self, commit: str | None) -> None:
        """After a turn: which files it changed, kept in the journal so the conversation shows it again later."""
        # 分支条件：commit 不成立 或 self.snaps.disabled。
        if not commit or self.snaps.disabled:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # found：查询或匹配结果；此处设为 调用 self.snaps.diff（commit） 得到的结果。
            found = self.snaps.diff(commit, max_chars=0)
            # self.snaps.finish：执行收尾，传入 commit, found 中 文本 'to' 对应的部分。
            self.snaps.finish(commit, found["to"])
        # 捕获 SnapshotError，在此执行对应的处理策略。
        except SnapshotError:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：found 中 文本 'files' 对应的部分。
        if found["files"]:
            # self.agent.journal：追加事件日志，供历史回放与诊断使用。
            self.agent.journal("changes", files=found["files"][:200], commit=commit, to=found["to"])
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "changes", "files": found["files"][:200], "commit": commit, "to": found["to"]})

    # messages：读取供人查看或编辑的消息表示，不把界面结构直接当作服务商协议历史。
    def messages(self) -> list[dict[str, Any]]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.dir / 'messages.json'） 返回给调用方；本函数到此结束。
            return json.loads((self.dir / "messages.json").read_text(encoding="utf-8"))
        # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
        except (FileNotFoundError, ValueError):
            # 将 空列表 返回给调用方；本函数到此结束。
            return []

    # save_messages：保存消息；封装会话控制层中的这一处理环节。
    # 参数 records：持久记录集合。
    def save_messages(self, records: list[dict[str, Any]]) -> None:
        """messages.json, as the terminal interface keeps it: what a rewind and an undo go back to."""
        # session._atomic_write_json：执行原子写入写入JSON，传入 由 self.dir / 'messages.json' 计算得到的值, records。
        session._atomic_write_json(self.dir / "messages.json", records)

    # interrupt：请求运行时停止当前工作，同时协调后台任务和界面状态。
    def interrupt(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # shell：shell；此处设为 按 self.shell_proc 是同一对象 空值 None 选择两个候选值之一。
            shell = None if self.shell_proc is None else list(self.shell_proc)
            # 分支条件：self.shell_cancel 不是同一对象 空值 None。
            if self.shell_cancel is not None:
                # self.shell_cancel.set：发出信号或设置状态，通知其他等待方。
                self.shell_cancel.set()
        # 分支条件：shell 不是同一对象 空值 None。
        if shell is not None:
            # 分支条件：shell。
            if shell:
                # inputs.stop_shell：执行停止shell，传入 shell 中 0 对应的部分。
                inputs.stop_shell(shell[0])
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.busy 不成立。
            if not self.busy:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # first：首项或首次处理标记；此处设为 self.stopping 不成立。
            first = not self.stopping
            # self.stopping：stopping；此处设为 真值 True。
            self.stopping = True
        # 分支条件：first。
        if first:
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "stopping"})
        # self.agent.cancel：发送取消请求，使正在等待的操作尽快停止。
        self.agent.cancel()

    # _wait_snapshot：等待快照；封装会话控制层中的这一处理环节。
    def _wait_snapshot(self) -> None:
        # snap：快照；此处设为 self._last_snap。
        snap = self._last_snap
        # 分支条件：snap 不是同一对象 空值 None。
        if snap is not None:
            # snap.wait：等待操作结束或收到信号。
            snap.wait()

    # idle：空闲；封装会话控制层中的这一处理环节。
    def idle(self) -> None:
        # 分支条件：self.busy。
        if self.busy:
            # 抛出 调用 ControlError（文本 'This waits until the model is done.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("This waits until the model is done.")

    # ---- the person's own commands -------------------------------------------------------------------------------- #
    # shell：shell；封装会话控制层中的这一处理环节。
    # 参数 command：要执行的命令。
    # 参数 share：占比。
    def shell(self, command: str, share: bool = True) -> dict[str, Any]:
        """`!command`: run in the person's shell, in the working directory; the model gets the output with the next
        message unless *share* is off. The words the model reads are the terminal interface's."""
        # 更新 command，采用 移除首尾指定字符：command。
        command = command.strip()
        # 分支条件：command 不成立。
        if not command:
            # 抛出 调用 ControlError（文本 'There is no command.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("There is no command.")
        # box：容器；此处设为 空列表。
        box: list[Any] = []
        # cancel：取消；此处设为 创建跨线程信号：threading。
        cancel = threading.Event()
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.shell_proc 不是同一对象 空值 None。
            if self.shell_proc is not None:
                # 抛出 调用 ControlError（文本 'A shell command is already running. St…） 得到的结果，让上层按错误路径处理。
                raise ControlError("A shell command is already running. Stop it before starting another.")
            # self.invalidate_suggestion：执行invalidate建议，传入 。
            self.invalidate_suggestion()
            # self.shell_proc：shellproc；此处设为 box。
            # self.shell_cancel：shell取消；此处设为 cancel。
            self.shell_proc, self.shell_cancel = box, cancel

        # started：开始时间；封装会话控制层中的这一处理环节。
        # 参数 proc：正在运行的子进程。
        def started(proc: Any) -> None:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # box.append：追加到集合，留给后续步骤处理。
                box.append(proc)
            # 分支条件：调用 cancel.is_set 得到的结果。
            if cancel.is_set():
                # inputs.stop_shell：执行停止shell，传入 proc。
                inputs.stop_shell(proc)

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "shell_start", "command": command})
            # rc：子进程退出码；此处设为 调用 inputs.run_shell（command, self.cwd） 得到的结果。
            # output：输出内容；此处设为 调用 inputs.run_shell（command, self.cwd） 得到的结果。
            rc, output = inputs.run_shell(command, self.cwd, int(self.agent.cfg.get("tool_output_max_chars") or 40000),
                                          started=started)
        finally:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # 更新 self.shell_proc, self.shell_cancel，采用 空值 None。
                self.shell_proc = self.shell_cancel = None
        # 分支条件：box 且 box[0].returncode 不是同一对象 空值 None 且 box[0].returncode 小于 0。
        if box and box[0].returncode is not None and box[0].returncode < 0:
            # 更新 output：output += '\n[stopped]'；在原有值上应用本次变化。
            output += "\n[stopped]"
        # 分支条件：share。
        if share:
            # shared：共享；此处设为 按变量插值得到的文本。
            shared = f"I ran this command myself:\n$ {command}\n{output.rstrip()}\n[exit {rc}]"
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # 分支条件：self.busy。
                if self.busy:
                    # self.agent.queue_message：执行队列消息，传入 shared。
                    self.agent.queue_message(shared)
                else:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # self.agent.add_user_context：执行加入用户上下文，传入 shared。
                        self.agent.add_user_context(shared)
                    # 捕获 SessionBusy，在此执行对应的处理策略。
                    except SessionBusy:
                        # another window runs a turn of this session: its transcript is not this one's to write now
                        # self.elsewhere：elsewhere；此处设为 真值 True。
                        share, self.elsewhere = False, True
                    else:
                        # self.mine：执行本方内容，传入 。
                        self.mine()
        # event：当前事件；此处设为 按字段组织的字典。
        event = {"type": "shell", "command": command, "rc": rc, "output": clip(output.rstrip("\n")), "shared": share}
        # self.emit：执行发送事件，传入 event。
        self.emit(event)
        # 将 event 返回给调用方；本函数到此结束。
        return event

    # changes：变更；封装会话控制层中的这一处理环节。
    # 参数 commit：Git 提交标识。
    # 参数 to：转为。
    def changes(self, commit: str | None = None, to: str | None = None) -> dict[str, Any]:
        """A diff of the working directory: between two checkpoints of a turn, or (with neither) since the person's
        last message, which is what undo() would put back."""
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.disabled。
        if self.snaps.disabled:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"off": self.snaps.disabled, "files": [], "patch": "", "label": ""}
        # label：用于显示的简短标签；此处设为 文本 ''。
        label = ""
        # 分支条件：commit 是同一对象 空值 None。
        if commit is None:
            # entries：记录列表；此处设为 调用 self.snaps.entries 得到的结果。
            entries = self.snaps.entries()
            # 分支条件：entries 不成立。
            if not entries:
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"files": [], "patch": "", "label": ""}
            # 更新 commit, label，采用 包含 2 项的元组。
            commit, label = entries[-1]["commit"], entries[-1]["label"]
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {**self.snaps.diff(commit, to), "label": label}
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # 抛出 调用 ControlError（文本 "The saved checkpoint for these changes…） 得到的结果，让上层按错误路径处理。
            raise ControlError("The saved checkpoint for these changes could not be read, so they cannot be shown "
                               "here. The Git panel still shows the folder's uncommitted changes.",
                               detail=str(exc)) from None

    # undo：undo；封装会话控制层中的这一处理环节。
    def undo(self) -> dict[str, Any]:
        """Put the files back as they were before the person's last message; the model is told with the next one."""
        # self.idle：执行空闲，传入 。
        self.idle()
        # self.invalidate_suggestion：执行invalidate建议，传入 。
        self.invalidate_suggestion()
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.disabled。
        if self.snaps.disabled:
            # 抛出 调用 ControlError（self.snaps.disabled） 得到的结果，让上层按错误路径处理。
            raise ControlError(self.snaps.disabled)
        # entries：记录列表；此处设为 调用 self.snaps.entries 得到的结果。
        entries = self.snaps.entries()
        # 分支条件：entries 不成立。
        if not entries:
            # 抛出 调用 ControlError（文本 'Nothing to undo in this session.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("Nothing to undo in this session.")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # last：最后一项或上次状态；此处设为 调用 self.snaps.undo 得到的结果 或 包含 2 项的元组。
            # done：是否完成或已完成对象；此处设为 调用 self.snaps.undo 得到的结果 或 包含 2 项的元组。
            last, done = self.snaps.undo(require_end=True) or (entries[-1], [])
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ControlError(f"The files could not be restored: {exc}") from None
        # 分支条件：done。
        if done:
            # files：文件集合；此处设为 由 ', '.join((p for _, p in done[:20])) + (f' and {len(done) - 2… 计算得到的值。
            # 推导式变量 _：从 done[:20] 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 done[:20] 逐项取得；仅在本推导式中使用。
            files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user undid the file changes made since their message "
                                    f"“{last['label']}”; these files are back to their earlier state: {files}.")
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 s：从 done 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 done 逐项取得；仅在本推导式中使用。
        return {"label": last["label"], "files": [{"status": s, "path": p} for s, p in done]}

    # revert_files：回退文件；封装会话控制层中的这一处理环节。
    # 参数 paths：待处理路径集合。
    def revert_files(self, paths: list[str]) -> dict[str, Any]:
        """Put some of the files back as they were before the person's last message (a part of undo()); the model
        is told with the next message, in the words undo uses."""
        # self.idle：执行空闲，传入 。
        self.idle()
        # self.invalidate_suggestion：执行invalidate建议，传入 。
        self.invalidate_suggestion()
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.disabled。
        if self.snaps.disabled:
            # 抛出 调用 ControlError（self.snaps.disabled） 得到的结果，让上层按错误路径处理。
            raise ControlError(self.snaps.disabled)
        # entries：记录列表；此处设为 调用 self.snaps.entries 得到的结果。
        entries = self.snaps.entries()
        # 分支条件：entries 不成立。
        if not entries:
            # 抛出 调用 ControlError（文本 'There is no checkpoint to put these fi…） 得到的结果，让上层按错误路径处理。
            raise ControlError("There is no checkpoint to put these files back to.")
        # last：最后一项或上次状态；此处设为 entries 中 -1 对应的部分。
        last = entries[-1]
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.snaps.restore_paths（last 中 文本 'commit' 对应的部分, paths） 得到的结果。
            done = self.snaps.restore_paths(last["commit"], paths)
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ControlError(f"The files could not be restored: {exc}") from None
        # 分支条件：done。
        if done:
            # files：文件集合；此处设为 由 ', '.join((p for _, p in done[:20])) + (f' and {len(done) - 2… 计算得到的值。
            # 推导式变量 _：从 done[:20] 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 done[:20] 逐项取得；仅在本推导式中使用。
            files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user undid the file changes made since their message "
                                    f"“{last['label']}”; these files are back to their earlier state: {files}.")
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 s：从 done 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 done 逐项取得；仅在本推导式中使用。
        return {"label": last["label"], "files": [{"status": s, "path": p} for s, p in done]}

    # cut_point：截取point；封装会话控制层中的这一处理环节。
    # 参数 record：当前持久记录。
    # 参数 text：当前文本。
    # 参数 nth：序号。
    def cut_point(self, record: dict[str, Any] | None, text: str, nth: int) -> int | None:
        """Where the transcript goes back to: before the message's item. None when a context edit took it out."""
        # items：待处理条目列表；此处设为 self.agent.items。
        # snippet：摘录；此处设为 移除首尾指定字符：text 中 :200 对应的部分。
        items, snippet = self.agent.items, text.strip()[:200]
        # found：查询或匹配结果；此处设为 遍历并筛选后生成 i。
        # 推导式变量 i：从 enumerate(items) 逐项取得；仅在本推导式中使用。
        # 推导式变量 item：从 enumerate(items) 逐项取得；仅在本推导式中使用。
        found = [i for i, item in enumerate(items) if snippet and snippet in ui.user_item_text(item)]
        # 分支条件：record 不是同一对象 空值 None。
        if record is not None:
            # at：当前处理位置或索引；此处设为 转换成整数（从 record 读取键 'items'，缺失时得到 None 或 0）。
            at = int(record.get("items") or 0)
            # 分支条件：调用 any（遍历并筛选后生成 at <= i <= at + 2） 得到的结果。
            # 推导式变量 i：从 found 逐项取得；仅在本推导式中使用。
            if any(at <= i <= at + 2 for i in found):
                # 将 at 返回给调用方；本函数到此结束。
                return at
        # 将 按 found 选择两个候选值之一 返回给调用方；本函数到此结束。
        return found[min(nth, len(found) - 1)] if found else None

    # rewind_preview：先计算回到某条消息会影响哪些文件和历史，让用户看到具体范围。
    # 参数 n：数量或长度。
    def rewind_preview(self, n: int) -> dict[str, Any]:
        # self.idle：执行空闲，传入 。
        self.idle()
        # shown：最终展示内容；此处设为 调用 self.asked 得到的结果。
        # records：持久记录集合；此处设为 调用 self.messages 得到的结果。
        shown, records = self.asked(), self.messages()
        # 分支条件：0 不大于 n，且 小于 计算长度（shown） 不成立。
        if not 0 <= n < len(shown):
            # 抛出 调用 ControlError（文本 'There is no such message to go back to…） 得到的结果，让上层按错误路径处理。
            raise ControlError("There is no such message to go back to.")
        # at：当前处理位置或索引；此处设为 由 n - (len(shown) - len(records)) 计算得到的值。
        at = n - (len(shown) - len(records))
        # record：当前持久记录；此处设为 按 0 不大于 at，且 小于 计算长度（records） 选择两个候选值之一。
        record = records[at] if 0 <= at < len(records) else None
        # 分支条件：self._last_snap 不是同一对象 空值 None 且 调用 self._last_snap.is_set 得到的结果 不成立。
        if self._last_snap is not None and not self._last_snap.is_set():
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"files": [],
                    "off": "The file checkpoint is still being saved. Only the conversation will be undone."}
        # 分支条件：self.snaps.disabled 或 record 不成立 或 从 record 读取键 'commit'，缺失时得到 None 不成立。
        if self.snaps.disabled or not record or not record.get("commit"):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"files": [], "off": self.snaps.disabled or "No saved file checkpoint for this message."}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"files": self.snaps.preview_restore_to(record["commit"])}
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"files": [], "off": str(exc)}

    # rewind：执行已经选定的历史回退，并保持快照与会话记录对应。
    # 参数 n：数量或长度。
    # 参数 what：处理内容。
    # 参数 force：是否强制尝试此操作。
    def rewind(self, n: int, what: str, force: bool = False) -> dict[str, Any]:
        """Back to before the person's message number *n*: the "conversation", the "code", or "both". Returns the
        message's text, for the input, and the files whose changes by someone else *force* overwrote (put_back()
        restores them). The notes to the model are the terminal interface's."""
        # self.idle：执行空闲，传入 。
        self.idle()
        # self.invalidate_suggestion：执行invalidate建议，传入 。
        self.invalidate_suggestion()
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # shown：最终展示内容；此处设为 调用 self.asked 得到的结果。
        shown = self.asked()
        # 分支条件：0 不大于 n，且 小于 len(shown) 不成立 或 what 不属于 包含 3 项的元组。
        if not 0 <= n < len(shown) or what not in ("conversation", "code", "both"):
            # 抛出 调用 ControlError（文本 'There is no such message to go back to…） 得到的结果，让上层按错误路径处理。
            raise ControlError("There is no such message to go back to.")
        # records：持久记录集合；此处设为 调用 self.messages 得到的结果。
        records = self.messages()
        # offset：偏移；此处设为 由 len(shown) - len(records) 计算得到的值。
        offset = len(shown) - len(records)                 # records line up with the newest messages
        # record：当前持久记录；此处设为 按 0 不大于 由 n - offset 计算得到的值，且 小于 计算长度（records） 选择两个候选值之一。
        record = records[n - offset] if 0 <= n - offset < len(records) else None
        # firsts：起始项；此处设为 遍历并筛选后生成 (e['text'].strip().splitlines() or [''])[0]。
        # 推导式变量 e：从 shown 逐项取得；仅在本推导式中使用。
        firsts = [(e["text"].strip().splitlines() or [""])[0] for e in shown]
        # text：当前文本；此处设为 shown 中 n 对应的部分 中 文本 'text' 对应的部分。
        text = shown[n]["text"]
        # cut：截断或切分位置；此处设为 调用 self.cut_point（record, text） 得到的结果。
        # 推导式变量 f：从 firsts[:n] 逐项取得；仅在本推导式中使用。
        cut = self.cut_point(record, text, sum(1 for f in firsts[:n] if f == firsts[n]))
        # changes：待应用的变更；此处设为 空列表。
        changes: list[tuple[str, str]] = []
        # 分支条件：record 且 从 record 读取键 文本 'commit'，缺失时得到 None 且 self.snaps.disabled 不成立。
        if record and record.get("commit") and not self.snaps.disabled:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 changes，采用 调用 self.snaps.changes_since（record 中 文本 'commit' 对应的部分） 得到的结果。
                changes = self.snaps.changes_since(record["commit"])
            # 捕获 SnapshotError，在此执行对应的处理策略。
            except SnapshotError:
                # 更新 changes，采用 空列表。
                changes = []
        # code：状态码、代码文本或错误代号；此处设为 what 属于 包含 2 项的元组。
        # talk：talk；此处设为 what 属于 包含 2 项的元组。
        code, talk = what in ("code", "both"), what in ("conversation", "both")
        # 分支条件：talk 且 cut 是同一对象 空值 None。
        if talk and cut is None:
            # 抛出 调用 ControlError（文本 'A context edit took this message out o…） 得到的结果，让上层按错误路径处理。
            raise ControlError("A context edit took this message out of the transcript; only the files can go back.")
        # 分支条件：code 且 talk 不成立 且 changes 不成立。
        if code and not talk and not changes:
            # 抛出 调用 ControlError（文本 'The files have not changed since this …） 得到的结果，让上层按错误路径处理。
            raise ControlError("The files have not changed since this message.")
        # more：其余；此处设为 按 计算长度（changes） 大于 20 选择两个候选值之一。
        more = f" and {len(changes) - 20} more" if len(changes) > 20 else ""
        # listing：列表结果；此处设为 由 ', '.join((p for _, p in changes[:20])) + more 计算得到的值。
        # 推导式变量 _：从 changes[:20] 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 changes[:20] 逐项取得；仅在本推导式中使用。
        listing = ", ".join(p for _, p in changes[:20]) + more
        # overwritten：overwritten；此处设为 空列表。
        overwritten: list[str] = []
        # 分支条件：code 且 record 且 changes。
        if code and record and changes:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 changes，采用 调用 self.snaps.restore_to（record 中 文本 'commit' 对应的部分） 得到的结果。
                changes = self.snaps.restore_to(record["commit"], require_end=True, force=force)
                # 更新 overwritten，采用 按 self.snaps.overwritten 选择两个候选值之一。
                overwritten = self.snaps.overwritten[1] if self.snaps.overwritten else []
                # 更新 more，采用 按 计算长度（changes） 大于 20 选择两个候选值之一。
                more = f" and {len(changes) - 20} more" if len(changes) > 20 else ""
                # 更新 listing，采用 由 ', '.join((p for _, p in changes[:20])) + more 计算得到的值。
                # 推导式变量 _：从 changes[:20] 逐项取得；仅在本推导式中使用。
                # 推导式变量 p：从 changes[:20] 逐项取得；仅在本推导式中使用。
                listing = ", ".join(p for _, p in changes[:20]) + more
            # 捕获 SnapshotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except SnapshotError as exc:
                # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise ControlError(f"The files could not be restored: {exc}") from None
        # 分支条件：talk 且 cut 不是同一对象 空值 None。
        if talk and cut is not None:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # 更新 self.agent.items，写入 self.agent.items 中 :cut 对应的部分。
                self.agent.items = self.agent.items[:cut]
                # self.agent.save_transcript：把下一次模型要使用的历史持久化。
                self.agent.save_transcript()
                # self.agent.journal：追加事件日志，供历史回放与诊断使用。
                self.agent.journal("rewind", users=n)
                # self.agent.save_meta：保存计数和状态，供恢复会话读取。
                self.agent.save_meta()
                # self.mine：执行本方内容，传入 。
                self.mine()
            # self.save_messages：执行保存消息，传入 records 中 :max(n - offset, 0) 对应的部分。
            self.save_messages(records[:max(n - offset, 0)])
            # self.fresh：强制刷新；此处设为 self.fresh 或 cut 等于 0。
            self.fresh = self.fresh or cut == 0
            # 分支条件：code 不成立 且 changes。
            if not code and changes:
                # self.agent.notes.append：追加到集合，留给后续步骤处理。
                self.agent.notes.append("[harness] the user rewound the conversation to before one of their messages; "
                                        f"the files kept the changes made after it: {listing}.")
        # 分支条件：code 且 changes。
        elif code and changes:
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user put the files back as they were before their message "
                                    f"“{firsts[n][:80]}”: {listing}.")
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"text": text if talk else "", "files": len(changes) if code else 0, "conversation": talk,
                "overwritten": overwritten}

    # put_back：putback；封装会话控制层中的这一处理环节。
    def put_back(self) -> dict[str, Any]:
        """Put back the person's own changes that a forced rewind overwrote; the model is told with the next message."""
        # self.idle：执行空闲，传入 。
        self.idle()
        # self.invalidate_suggestion：执行invalidate建议，传入 。
        self.invalidate_suggestion()
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.overwritten 不成立。
        if not self.snaps.overwritten:
            # 抛出 调用 ControlError（文本 'There are no overwritten changes to pu…） 得到的结果，让上层按错误路径处理。
            raise ControlError("There are no overwritten changes to put back.")
        # before：变更前的状态；此处设为 self.snaps.overwritten。
        # paths：待处理路径集合；此处设为 self.snaps.overwritten。
        before, paths = self.snaps.overwritten
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.snaps.restore_paths（before, paths） 得到的结果。
            done = self.snaps.restore_paths(before, paths)
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ControlError(f"The files could not be restored: {exc}") from None
        # 更新 self.snaps.overwritten，写入 空值 None。
        self.snaps.overwritten = None
        # 分支条件：done。
        if done:
            # files：文件集合；此处设为 由 ', '.join((p for _, p in done[:20])) + (f' and {len(done) - 2… 计算得到的值。
            # 推导式变量 _：从 done[:20] 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 done[:20] 逐项取得；仅在本推导式中使用。
            files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user put back their own changes to these files: {files}.")
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 s：从 done 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 done 逐项取得；仅在本推导式中使用。
        return {"files": [{"status": s, "path": p} for s, p in done]}

    # branch：分支；封装会话控制层中的这一处理环节。
    # 参数 n：数量或长度。
    def branch(self, n: int) -> Path:
        """A new session holding this one up to the end of the turn the person's message number *n* started: the
        transcript, the journal it is shown from, the images and the file snapshots. This session is left as it is,
        and so are the files in the folder: both sessions work on them."""
        # 分支条件：self.busy。
        if self.busy:
            # 抛出 调用 ControlError（文本 'This waits until the model is done.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("This waits until the model is done.")
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # shown：最终展示内容；此处设为 调用 self.asked 得到的结果。
        shown = self.asked()
        # 分支条件：0 不大于 n，且 小于 计算长度（shown） 不成立。
        if not 0 <= n < len(shown):
            # 抛出 调用 ControlError（文本 'There is no such reply to branch from.'） 得到的结果，让上层按错误路径处理。
            raise ControlError("There is no such reply to branch from.")
        # records：持久记录集合；此处设为 调用 self.messages 得到的结果。
        records = self.messages()
        # offset：偏移；此处设为 由 len(shown) - len(records) 计算得到的值。
        offset = len(shown) - len(records)                 # records line up with the newest messages
        # items：待处理条目列表；此处设为 构造列表（self.agent.items）。
        # kept：保留下来的条目；此处设为 records 中 :max(n + 1 - offset, 0) 对应的部分。
        items, kept = list(self.agent.items), records[:max(n + 1 - offset, 0)]
        # 分支条件：由 n + 1 计算得到的值 小于 计算长度（shown）。
        if n + 1 < len(shown):                             # a reply before the last: cut before the next message
            # nxt：nxt；此处设为 由 n + 1 计算得到的值。
            nxt = n + 1
            # record：当前持久记录；此处设为 按 0 不大于 由 nxt - offset 计算得到的值，且 小于 计算长度（record… 选择两个候选值之一。
            record = records[nxt - offset] if 0 <= nxt - offset < len(records) else None
            # firsts：起始项；此处设为 遍历并筛选后生成 (e['text'].strip().splitlines() or [''])[0]。
            # 推导式变量 e：从 shown 逐项取得；仅在本推导式中使用。
            firsts = [(e["text"].strip().splitlines() or [""])[0] for e in shown]
            # cut：截断或切分位置；此处设为 调用 self.cut_point（record, shown 中 nxt 对应的部分 中 文本 'text' 对应的部分） 得到的结果。
            # 推导式变量 f：从 firsts[:nxt] 逐项取得；仅在本推导式中使用。
            cut = self.cut_point(record, shown[nxt]["text"], sum(1 for f in firsts[:nxt] if f == firsts[nxt]))
            # 分支条件：cut 是同一对象 空值 None。
            if cut is None:
                # 抛出 调用 ControlError（文本 'A context edit took the next message o…） 得到的结果，让上层按错误路径处理。
                raise ControlError("A context edit took the next message out of the transcript, so the conversation "
                                   "cannot be cut after this reply.")
            # 更新 items，采用 items 中 :cut 对应的部分。
            items = items[:cut]
        # d：当前目录或记录；此处设为 调用 session.create（self.cwd） 得到的结果。
        d = session.create(self.cwd, interactive=True, project=session.project_path(session.info(self.dir)) is not None)
        # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in ("config.json", "prompt.md", "snapshots.json"):
            # 分支条件：检查路径是否存在：self.dir / name。
            if (self.dir / name).exists():
                # shutil.copy2：执行copy2，传入 由 self.dir / name 计算得到的值, 由 d / name 计算得到的值。
                shutil.copy2(self.dir / name, d / name)
        # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
        for name in ("images", imagefiles.DIRECTORY, "snapshots.git"):
            # 分支条件：调用 (self.dir / name).is_dir 得到的结果。
            if (self.dir / name).is_dir():
                # shutil.copytree：执行copytree，传入 由 self.dir / name 计算得到的值, 由 d / name 计算得到的值。
                shutil.copytree(self.dir / name, d / name)
        # (d / 'log').mkdir：创建所需目录。
        (d / "log").mkdir(exist_ok=True)
        # journal：事件日志；此处设为 由 self.dir / 'log' / 'journal.jsonl' 计算得到的值。
        journal = self.dir / "log" / "journal.jsonl"
        # 分支条件：检查路径是否存在：journal。
        if journal.exists():
            # shutil.copy2：执行copy2，传入 journal, 由 d / 'log' / 'journal.jsonl' 计算得到的值。
            shutil.copy2(journal, d / "log" / "journal.jsonl")
        # 分支条件：由 n + 1 计算得到的值 小于 计算长度（shown）。
        if n + 1 < len(shown):                             # what came after, taken back as a rewind takes it back
            # 进入受管理区域：调用 open（由 d / 'log' / 'journal.jsonl' 计算得到的值, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(d / "log" / "journal.jsonl", "a", encoding="utf-8") as f:
                # f.write：把内容写到目标流。
                f.write(json.dumps({"ts": round(time.time(), 3), "turn": self.agent.meta.get("turn", 0),
                                    "kind": "rewind", "users": n + 1}) + "\n")
        # session._atomic_write_json：执行原子写入写入JSON，传入 由 d / 'messages.json' 计算得到的值, kept。
        session._atomic_write_json(d / "messages.json", kept)
        # (d / '.state').mkdir：创建所需目录。
        (d / ".state").mkdir(exist_ok=True)
        # meta：会话统计与状态元数据；此处设为 按字段组织的字典。
        meta = {**self.agent.meta, "status": "idle", "finish_summary": None}
        # session._atomic_write_json：执行原子写入写入JSON，传入 由 d / '.state' / 'meta.json' 计算得到的值, meta。
        session._atomic_write_json(d / ".state" / "meta.json", meta)
        # copy：复制；此处设为 调用 Agent（d） 得到的结果。
        copy = Agent(d)                                    # writes the transcript with its hash and last good copy
        # 更新 copy.log_to_stderr，写入 假值 False。
        copy.log_to_stderr = False
        # copy.start：启动后台操作。
        copy.start()
        # 更新 copy.items，写入 items。
        copy.items = items
        # copy.save_transcript：把下一次模型要使用的历史持久化。
        copy.save_transcript()
        # copy.save_meta：保存计数和状态，供恢复会话读取。
        copy.save_meta()
        # title：界面标题；此处设为 从 session.info(self.dir) 读取键 文本 'title'，缺失时得到 None 或 文本 'Untitled'。
        title = session.info(self.dir).get("title") or "Untitled"
        # session.set_title：执行设置标题，传入 d, 按 调用 title.endswith（文本 '(branch)'） 得到的结果 选择两个候选值之一。
        session.set_title(d, title if title.endswith("(branch)") else f"{title} (branch)")
        # 将 d 返回给调用方；本函数到此结束。
        return d

    # IMAGE_FILE_MAX：图片文件最大常量，集中定义以保持各处使用一致；此处设为 20000000。
    IMAGE_FILE_MAX = 20_000_000

    # image_file：图片文件；封装会话控制层中的这一处理环节。
    # 参数 raw：尚未解析或规范化的原始输入。
    def image_file(self, raw: str) -> tuple[bytes, str]:
        """An image the model shows in a reply (`![...](path)`): read for the page, but only an image (by its bytes),
        and only from the working directory, its Git worktrees, the session or the temp directories, so a reply
        cannot put an unrelated file of the machine on the page."""
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import tempfile
        from freehand import workbench
        from freehand.runtime.agent import image_mime
        from freehand.server import ApiError
        # workdir：任务工作目录；此处设为 调用 Path(self.agent.cfg.get('workdir') or self.cwd).expanduser().… 得到的结果。
        workdir = Path(self.agent.cfg.get("workdir") or self.cwd).expanduser().resolve()
        # path：文件或资源路径；此处设为 调用 Path(raw.removeprefix('file://')).expanduser 得到的结果。
        path = Path(raw.removeprefix("file://")).expanduser()
        # 更新 path，采用 解析实际路径：path if path.is_absolute() else workdir / path。
        path = (path if path.is_absolute() else workdir / path).resolve()
        # roots：根目录；此处设为 包含 4 项的集合。
        roots = {workdir.resolve(), self.dir.resolve(), Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}
        # 分支条件：检查是否为普通文件：path 不成立 或 （any((path == r or r in path.parents for r in roots)) 不成立 且 workbench.in_relat…。
        # 推导式变量 r：从 roots 逐项取得；仅在本推导式中使用。
        if (not path.is_file() or (not any(path == r or r in path.parents for r in roots)
                                  and not workbench.in_related_worktree(workdir, path))):
            # 抛出 调用 ApiError（404, 文本 'No such image here.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(404, "No such image here.")
        # 分支条件：path.stat().st_size 大于 self.IMAGE_FILE_MAX。
        if path.stat().st_size > self.IMAGE_FILE_MAX:
            # 抛出 调用 ApiError（413, 文本 'The image is too large to show.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(413, "The image is too large to show.")
        # data：本次读写的数据；此处设为 读取原始字节：path。
        data = path.read_bytes()
        # kind：条目或事件类型；此处设为 调用 image_mime（data） 得到的结果。
        kind = image_mime(data)
        # 分支条件：kind 不成立。
        if not kind:
            # 抛出 调用 ApiError（404, 文本 'That is not an image.'） 得到的结果，让上层按错误路径处理。
            raise ApiError(404, "That is not an image.")
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return data, kind

    # context：上下文；封装会话控制层中的这一处理环节。
    def context(self) -> dict[str, Any]:
        """The transcript the model edits, item by item, for looking at: nothing here changes it."""
        # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 item_summary(item)。
        # 推导式变量 item：从 self.agent.items 逐项取得；仅在本推导式中使用。
        rows = [item_summary(item) for item in self.agent.items]
        # total：累计总量；此处设为 调用 sum（遍历并筛选后生成 r['chars']） 得到的结果 或 1。
        # 推导式变量 r：从 rows 逐项取得；仅在本推导式中使用。
        total = sum(r["chars"] for r in rows) or 1
        # tokens：token；此处设为 从 self.agent.meta 读取键 文本 'last_context_tokens'，缺失时得到 None 或 0。
        tokens = self.agent.meta.get("last_context_tokens") or 0
        # 遍历 rows；逐项处理以保留条目之间的对应关系。
        # 循环变量 r：当前记录或红色通道。
        for r in rows:                               # the API counts tokens for the whole; an item gets its share
            # 更新 r['tokens']，写入 按 tokens 选择两个候选值之一。
            r["tokens"] = round(tokens * r["chars"] / total) if tokens else round(r["chars"] / 4)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"items": rows, "tokens": tokens, "window": self.agent.cfg.get("context_window"),
                "path": str(self.dir / "transcript.json")}

    # configure：configure；封装会话控制层中的这一处理环节。
    # 参数 key：查找键。
    # 参数 value：当前待处理的值。
    def configure(self, key: str, value: Any) -> None:
        """The model or the reasoning effort of this session (and, like /model, of new ones). Chosen while the model
        works, it is set when the turn is over: a turn does not change model halfway."""
        # 分支条件：key 等于 文本 'reasoning_effort'。
        if key == "reasoning_effort":
            # model：模型标识；此处设为 从 self.pending 读取键 文本 'model'，缺失时得到 None 或 从 self.agent.cfg 读取键 文本 'model'，缺失…。
            model = self.pending.get("model") or self.agent.cfg.get("model")
            # offered：当前服务或界面允许选择的候选值；此处设为 调用 session.model_efforts（self.agent.cfg, model） 得到的结果。
            offered = session.model_efforts(self.agent.cfg, model)
            # 分支条件：value 不属于 offered。
            if value not in offered:
                # 抛出 调用 ControlError（按 offered 选择两个候选值之一） 得到的结果，让上层按错误路径处理。
                raise ControlError(f"{model} takes the effort {ui.efforts_text(offered)}." if offered
                                   else f"The reasoning effort of {model} cannot be set.")
        # 分支条件：key 属于 包含 2 项的元组。
        if key in ("progress_updates", "next_question"):
            # 分支条件：调用 type（value） 得到的结果 不是同一对象 bool。
            if type(value) is not bool:
                # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise ControlError(f"{key} must be true or false.")
        # 分支条件：key 等于 文本 'compaction'。
        elif key == "compaction":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.runtime.compaction import validate
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 value，采用 调用 validate（value） 得到的结果。
                value = validate(value)
            # 捕获 ValueError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ValueError as exc:
                # 抛出 调用 ControlError（转换成文本（exc）） 得到的结果，让上层按错误路径处理。
                raise ControlError(str(exc)) from None
        # 分支条件：key 不属于 包含 2 项的元组 或 调用 isinstance（value, str） 得到的结果 不成立 或 value 不成立。
        elif key not in ("model", "reasoning_effort") or not isinstance(value, str) or not value:
            # 抛出 调用 ControlError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ControlError(f"{key} cannot be set here.")
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.busy。
            if self.busy:
                # 更新 self.pending[key]，写入 value。
                self.pending[key] = value
                # 将 空值 返回给调用方；本函数到此结束。
                return
        # self.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
        self.suggestions.cancel()
        # changes：待应用的变更；此处设为 按字段组织的字典。
        changes: dict[str, Any] = {key: value}
        # 分支条件：key 等于 文本 'model'。
        if key == "model":
            # gw：当前网关的路由和认证设置；此处设为 从 self.agent.cfg 读取键 文本 'gateway'，缺失时得到 None。
            gw = self.agent.cfg.get("gateway")
            # route：路由；此处设为 按 gw 选择两个候选值之一。
            route = session.gateway_route(value, gw) if gw else None
            # 分支条件：route 且 route 中 'provider' 对应的部分 不等于 self.agent.provider.name。
            if route and route["provider"] != self.agent.provider.name:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:                                 # e.g. GPT -> Claude through one gateway: another transcript format
                    # self.agent.switch_api：执行switchAPI，传入 value。
                    self.agent.switch_api(value, **route)
                # 捕获 ValueError，在此执行对应的处理策略。
                # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                except ValueError as exc:
                    # 抛出 调用 ControlError（转换成文本（exc）） 得到的结果，让上层按错误路径处理。
                    raise ControlError(str(exc)) from None
                # changes.update：合并新字段或新成员。
                changes.update(route)
            # changes.update：合并新字段或新成员。
            changes.update(session.model_changes(self.agent.cfg, value))
        # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.dir / 'config.json'）。
        cfg = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        # cfg.update：合并新字段或新成员。
        cfg.update(changes)
        # session._atomic_write_json：执行原子写入写入JSON，传入 由 self.dir / 'config.json' 计算得到的值, cfg。
        session._atomic_write_json(self.dir / "config.json", cfg)
        # self.agent.cfg.update：合并新字段或新成员。
        self.agent.cfg.update(changes)
        # 分支条件：key 等于 文本 'progress_updates'。
        if key == "progress_updates":
            # self.agent.load_prompt：执行加载提示，传入 。
            self.agent.load_prompt()
        # self.mine：执行本方内容，传入 。
        self.mine()                                  # a switch of API is journaled
        # 分支条件：key 属于 包含 2 项的元组。
        if key in ("model", "reasoning_effort"):
            # session.save_session_setting：执行保存会话设置项，传入 self.agent.cfg, key, value。
            session.save_session_setting(self.agent.cfg, key, value)
        else:
            # session.save_setting：执行保存设置项，传入 key, value。
            session.save_setting(key, value)
