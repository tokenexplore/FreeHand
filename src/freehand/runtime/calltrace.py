# 中文导读｜请求级跟踪：保存模型真正收到的请求与返回事件，并提供读取工具。
# 主流程：调用开始时写请求 → 追加流式事件 → 保存结束信息 → Reader 按编号重建记录。
# 设计原因：调用跟踪位于模型上下文之外，既可查缓存和协议问题，也不会因为展示诊断而不断膨胀模型输入。
"""A lossless record of what the model was sent and what came back, cheap enough to keep for every call.

The trace lives outside every directory the model reads or edits (trace_dir()): it holds the context the model
removed, so the model must not be able to look it up there. Two files:

    blobs.jsonl      every distinct JSON value once, keyed by the sha256 of its JSON: {"h": ..., "v": ...}
    requests.jsonl   per attempt to call the model, a request line and then its outcome:
        {"n": 7, "kind": "request", "ts": ..., "turn": 5, "frame": h, "key": "input", "keep": 41, "add": [h, ...],
         "items": 43, "sha": ..., "bytes": ...}
        {"n": 7, "kind": "response", "ts": ..., "ok": true, "latency_s": ..., "output": [h, ...], "usage": {...}}
        {"n": 8, "kind": "response", "ts": ..., "ok": false, "status": 429, "error": "<the whole error body>"}
                     per context edit, the hashes it removed, added (what the model wrote) and the list after it:
        {"kind": "edit", "ts": ..., "turn": 9, "when": "mid-turn", "removed": [h, ...], "added": [h, ...], "after": [...]}
                     and notes about a request, such as a streamed reasoning summary:
        {"n": 7, "kind": "summary", "ts": ..., "text": "**Checking the tests** ..."}
    A Claude request line may also carry "cache_points": [i, ...]: the items that were sent with a
    prompt-cache breakpoint on their last block. The items are stored unmarked, so a breakpoint that moves from call
    to call does not make an unchanged item look edited; body() puts the breakpoints back.

A request is its frame (everything but the item list: model, instructions, tools, settings) with the item list put
back under `key`; the list is the first `keep` items of the previous request's list followed by `add`. Retries and
the usual append-only growth therefore cost a few hashes per call, and the transcript's items are stored once however
often they are sent. `sha` is the sha256 of json.dumps(request), the bytes sent over HTTP, so rebuild() can be checked.

Nothing here is shown to the model; the record only grows (resumed sessions continue it).
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Iterator

# HOLE：hole常量，集中定义以保持各处使用一致；此处设为 文本 '<items>'。
HOLE = "<items>"                                       # where the item list sits in a stored frame


# trace_dir：跟踪目录；封装请求级跟踪中的这一处理环节。
# 参数 root：根目录或入口节点。
def trace_dir(root: Path) -> Path:
    """Where the trace of a run rooted at *root* goes: beside it, never inside. A Freehand session
    ($FREEHAND_HOME/sessions/<id>) uses $FREEHAND_HOME/trace/<id>; anything else a hidden sibling, .<name>.trace."""
    # 更新 root，采用 构造路径对象（root）。
    root = Path(root)
    # 分支条件：root.parent.name 等于 文本 'sessions'。
    if root.parent.name == "sessions":
        # 将 由 root.parent.parent / 'trace' / root.name 计算得到的值 返回给调用方；本函数到此结束。
        return root.parent.parent / "trace" / root.name
    # 将 由 root.parent / f'.{root.name}.trace' 计算得到的值 返回给调用方；本函数到此结束。
    return root.parent / f".{root.name}.trace"


# _json：JSON；封装请求级跟踪中的这一处理环节。
# 参数 v：遍历时对应的值。
def _json(v: Any) -> str:
    # 将 序列化为 JSON 文本：json（v） 返回给调用方；本函数到此结束。
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))   # key order kept: a rebuilt request is exact


# _sha：sha；封装请求级跟踪中的这一处理环节。
# 参数 text：当前文本。
def _sha(text: str | bytes) -> str:
    # 将 调用 hashlib.sha256(text.encode('utf-8') if isinstance(text, str) … 得到的结果 返回给调用方；本函数到此结束。
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


# mark_cache_points：标记缓存断点；封装请求级跟踪中的这一处理环节。
# 参数 items：待处理条目列表。
# 参数 points：断点。
def mark_cache_points(items: list[Any], points: list[int] | None) -> list[Any]:
    """*items* with a prompt-cache breakpoint on the last content block of each item in *points*; the items passed in
    are not changed."""
    # 分支条件：points 不成立。
    if not points:
        # 将 items 返回给调用方；本函数到此结束。
        return items
    # out：逐步构建的输出；此处设为 构造列表（items）。
    out = list(items)
    # 遍历 points；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i in points:
        # content：消息或文件内容；此处设为 构造列表（out 中 i 对应的部分 中 文本 'content' 对应的部分）。
        content = list(out[i]["content"])
        # 更新 content[-1]，写入 按字段组织的字典。
        content[-1] = {**content[-1], "cache_control": {"type": "ephemeral"}}
        # 更新 out[i]，写入 按字段组织的字典。
        out[i] = {**out[i], "content": content}
    # 将 out 返回给调用方；本函数到此结束。
    return out


# Trace：调用跟踪写入器：按请求编号记录实际发送内容和响应事件。
class Trace:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 directory：目标目录。
    def __init__(self, directory: Path) -> None:
        # self.dir：目录；此处设为 构造路径对象（directory）。
        self.dir = Path(directory)
        # self.dir.mkdir：创建所需目录。
        self.dir.mkdir(parents=True, exist_ok=True)
        # self.blobs：blobs；此处设为 由 self.dir / 'blobs.jsonl' 计算得到的值。
        # self.requests：请求；此处设为 由 self.dir / 'requests.jsonl' 计算得到的值。
        self.blobs, self.requests = self.dir / "blobs.jsonl", self.dir / "requests.jsonl"
        # self.seen：已经遇到的标识集合；此处设为 构造去重集合。
        self.seen: set[str] = set()
        # self.n：数量或长度；此处设为 0。
        # self.last：最后一项或上次状态；此处设为 空列表。
        self.n, self.last = 0, []                       # the last request's number and item hashes
        # 分支条件：检查路径是否存在：self.blobs。
        if self.blobs.exists():
            # 进入受管理区域：调用 open（self.blobs） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(self.blobs, encoding="utf-8") as f:
                # 遍历 f；逐项处理以保留条目之间的对应关系。
                # 循环变量 line：当前一行文本。
                for line in f:
                    # 分支条件：调用 line.startswith（文本 '{"h":"'） 得到的结果。
                    if line.startswith('{"h":"'):
                        # self.seen.add：加入集合，利用集合避免重复。
                        self.seen.add(line[6:70])
        # 遍历 调用 _lines（self.requests） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 rec：记录。
        for rec in _lines(self.requests):
            # 分支条件：从 rec 读取键 文本 'kind'，缺失时得到 None 等于 文本 'request'。
            if rec.get("kind") == "request":
                # 更新 self.n, self.last，采用 包含 2 项的元组。
                self.n, self.last = rec["n"], self.last[:rec["keep"]] + rec["add"]

    # put：put；封装请求级跟踪中的这一处理环节。
    # 参数 value：当前待处理的值。
    def put(self, value: Any) -> str:
        # text：当前文本；此处设为 调用 _json（value） 得到的结果。
        text = _json(value)
        # h：会话根目录或当前句柄；此处设为 调用 _sha（text） 得到的结果。
        h = _sha(text)
        # 分支条件：h 不属于 self.seen。
        if h not in self.seen:
            # 进入受管理区域：调用 open（self.blobs, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(self.blobs, "a", encoding="utf-8") as f:
                # f.write：把内容写到目标流。
                f.write(f'{{"h":"{h}","v":{text}}}\n')
            # self.seen.add：加入集合，利用集合避免重复。
            self.seen.add(h)
        # 将 h 返回给调用方；本函数到此结束。
        return h

    # request：记录真正发送的请求及关联编号，后续响应沿用编号配对。
    # 参数 body：请求、响应或文档正文。
    # 参数 key：查找键。
    # 参数 turn：轮次。
    # 参数 cache_points：缓存断点。
    def request(self, body: dict[str, Any], key: str, turn: int, cache_points: list[int] | None = None) -> int:
        """Record a request about to be sent (its items unmarked, *cache_points* beside them); returns its number for
        response()."""
        # hs：hs；此处设为 遍历并筛选后生成 self.put(it)。
        # 推导式变量 it：从 body.get(key) or [] 逐项取得；仅在本推导式中使用。
        hs = [self.put(it) for it in body.get(key) or []]
        # keep：保留；此处设为 0。
        keep = 0
        # 循环条件：keep 小于 调用 min（len(hs), len(self.last)） 得到的结果 且 hs 中 keep 对应的部分 等于 self.last 中 keep 对应的部分；退出由条件变化、break
        # 或返回控制。
        while keep < min(len(hs), len(self.last)) and hs[keep] == self.last[keep]:
            # 更新 keep：keep += 1；在原有值上应用本次变化。
            keep += 1
        # sent：已经发送的次数或序号；此处设为 按 cache_points 选择两个候选值之一。
        sent = {**body, key: mark_cache_points(body.get(key) or [], cache_points)} if cache_points else body
        # raw：尚未解析或规范化的原始输入；此处设为 把文本编码为字节：json.dumps(sent)（文本 'utf-8'）。
        raw = json.dumps(sent).encode("utf-8")
        # 更新 self.n：self.n += 1；在原有值上应用本次变化。
        self.n += 1
        # self._write：执行写入，传入 按字段组织的字典。
        # 推导式变量 k：从 body.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 body.items() 逐项取得；仅在本推导式中使用。
        self._write({"n": self.n, "kind": "request", "ts": round(time.time(), 3), "turn": turn,
                     "frame": self.put({k: HOLE if k == key else v for k, v in body.items()}), "key": key,
                     "keep": keep, "add": hs[keep:], "items": len(hs), "sha": _sha(raw), "bytes": len(raw),
                     **({"cache_points": list(cache_points)} if cache_points else {})})
        # self.last：最后一项或上次状态；此处设为 hs。
        self.last = hs
        # 将 self.n 返回给调用方；本函数到此结束。
        return self.n

    # 处理模型响应结果
    # 参数 n：数量或长度。
    # 参数 ok：是否成功。
    # 参数 fields：附加字段字典。
    def response(self, n: int, ok: bool, **fields: Any) -> None:
        # 分支条件：调用 isinstance（从 fields 读取键 文本 'output'，缺失时得到 None, list） 得到的结果。
        if isinstance(fields.get("output"), list):
            # 更新 fields['output']，写入 遍历并筛选后生成 self.put(it)。
            # 推导式变量 it：从 fields['output'] 逐项取得；仅在本推导式中使用。
            fields["output"] = [self.put(it) for it in fields["output"]]
        # self._write：执行写入，传入 按字段组织的字典。在这个项目里，now() 内部就是 return time.time()，所以当前两者没有区别：都返回 Unix 时间戳，单位是秒
        self._write({"n": n, "kind": "response", "ts": round(time.time(), 3), "ok": ok, **fields})

    # note：说明；封装请求级跟踪中的这一处理环节。
    # 参数 n：数量或长度。
    # 参数 kind：条目或事件类型。
    # 参数 fields：附加字段字典。
    def note(self, n: int | None, kind: str, **fields: Any) -> None:
        """Something else about request n, e.g. a streamed reasoning summary ("summary", text=...)."""
        # self._write：执行写入，传入 按字段组织的字典。
        self._write({"n": n, "kind": kind, "ts": round(time.time(), 3), **fields})

    # edit：记录工作历史发生的变更，方便解释后续请求为何出现不同前缀。
    # 参数 turn：轮次。
    # 参数 when：发生时机。
    # 参数 old：旧值或旧状态。
    # 参数 new：新值或新状态。
    def edit(self, turn: int, when: str, old: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:
        """A context edit: the items before it (`old`, without this turn's tail) and after it (`new`)."""
        # before：变更前的状态；此处设为 遍历并筛选后生成 self.put(it)。
        # after：变更后的状态；此处设为 遍历并筛选后生成 self.put(it)。
        # 推导式变量 it：从 old 逐项取得；仅在本推导式中使用。
        # 推导式变量 it：从 new 逐项取得；仅在本推导式中使用。
        before, after = [self.put(it) for it in old], [self.put(it) for it in new]
        # in_before：内部之前；此处设为 构造去重集合（before）。
        # in_after：内部之后；此处设为 构造去重集合（after）。
        in_before, in_after = set(before), set(after)
        # self._write：执行写入，传入 按字段组织的字典。
        # 推导式变量 h：从 before 逐项取得；仅在本推导式中使用。
        # 推导式变量 h：从 after 逐项取得；仅在本推导式中使用。
        self._write({"kind": "edit", "ts": round(time.time(), 3), "turn": turn, "when": when,
                     "removed": [h for h in before if h not in in_after], "added": [h for h in after if h not in in_before],
                     "after": after})

    # _write：写入；封装请求级跟踪中的这一处理环节。
    # 参数 rec：记录。
    def _write(self, rec: dict[str, Any]) -> None:
        # 进入受管理区域：调用 open（self.requests, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.requests, "a", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(_json(rec) + "\n")


# ---- reading ---------------------------------------------------------------------------------------------------- #
# _lines：行；封装请求级跟踪中的这一处理环节。
# 参数 path：文件或资源路径。
def _lines(path: Path) -> Iterator[dict[str, Any]]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # f：当前文件句柄或回调；此处设为 调用 open（path） 得到的结果。
        f = open(path, encoding="utf-8")
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # 进入受管理区域：f；退出时由上下文管理器收尾。
    with f:
        # 遍历 f；逐项处理以保留条目之间的对应关系。
        # 循环变量 line：当前一行文本。
        for line in f:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 逐项产出 解析 JSON 文本：json（line），由调用方按需消费。
                yield json.loads(line)
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:                        # a line cut by a crash mid-write
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue


# Reader：调用跟踪读取器：还原请求记录并检查内容引用。
class Reader:
    """Rebuilds what a run's model calls sent and received, and what its context edits did, from its trace dir."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 directory：目标目录。
    def __init__(self, directory: Path) -> None:
        # d：当前目录或记录；此处设为 构造路径对象（directory）。
        d = Path(directory)
        # self.blobs：blobs；此处设为 遍历并筛选后生成 rec['v']。
        # 推导式变量 rec：从 _lines(d / 'blobs.jsonl') 逐项取得；仅在本推导式中使用。
        self.blobs = {rec["h"]: rec["v"] for rec in _lines(d / "blobs.jsonl")}
        # self.requests：请求；此处设为 空字典。
        self.requests: dict[int, dict[str, Any]] = {}
        # self.responses：响应；此处设为 空字典。
        self.responses: dict[int, list[dict[str, Any]]] = {}
        # self.edits：edits；此处设为 空列表。
        self.edits: list[dict[str, Any]] = []
        # self.notes：待追加说明集合；此处设为 空列表。
        self.notes: list[dict[str, Any]] = []             # e.g. reasoning summaries
        # last：最后一项或上次状态；此处设为 空列表。
        last: list[str] = []
        # 遍历 调用 _lines（由 d / 'requests.jsonl' 计算得到的值） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 rec：记录。
        for rec in _lines(d / "requests.jsonl"):
            # 分支条件：从 rec 读取键 文本 'kind'，缺失时得到 None 等于 文本 'request'。
            if rec.get("kind") == "request":
                # 更新 last，采用 由 last[:rec['keep']] + rec['add'] 计算得到的值。
                rec["list"] = last = last[:rec["keep"]] + rec["add"]
                # 更新 self.requests[rec['n']]，写入 rec。
                self.requests[rec["n"]] = rec
            # 分支条件：从 rec 读取键 文本 'kind'，缺失时得到 None 等于 文本 'edit'。
            elif rec.get("kind") == "edit":
                # self.edits.append：追加到集合，留给后续步骤处理。
                self.edits.append(rec)
            # 分支条件：从 rec 读取键 文本 'kind'，缺失时得到 None 等于 文本 'response'。
            elif rec.get("kind") == "response":
                # self.responses.setdefault(rec['n'], []).append：追加到集合，留给后续步骤处理。
                self.responses.setdefault(rec["n"], []).append(rec)
            else:
                # self.notes.append：追加到集合，留给后续步骤处理。
                self.notes.append(rec)

    # body：重建指定编号的请求体，供命令行诊断查看。
    # 参数 n：数量或长度。
    def body(self, n: int) -> dict[str, Any]:
        """Request n exactly as it was sent."""
        # rec：记录；此处设为 self.requests 中 n 对应的部分。
        rec = self.requests[n]
        # frame：帧；此处设为 构造字典副本或新字典（self.blobs 中 rec 中 'frame' 对应的部分 对应的部分）。
        frame = dict(self.blobs[rec["frame"]])
        # 更新 frame[rec['key']]，写入 调用 mark_cache_points（遍历并筛选后生成 self.blobs[h], 从 rec 读取键 文本 'cache…。
        # 推导式变量 h：从 rec['list'] 逐项取得；仅在本推导式中使用。
        frame[rec["key"]] = mark_cache_points([self.blobs[h] for h in rec["list"]], rec.get("cache_points"))
        # 将 frame 返回给调用方；本函数到此结束。
        return frame

    # check：检查跟踪引用是否完整，识别丢失或损坏的内容记录。
    # 参数 n：数量或长度。
    def check(self, n: int) -> bool:
        # 将 调用 _sha（把文本编码为字节：json.dumps(self.body(n))（'utf-8'）） 得到的结果 等于 self.requests 中 n 对应的部分 中 文本 'sha'…
        # 返回给调用方；本函数到此结束。
        return _sha(json.dumps(self.body(n)).encode("utf-8")) == self.requests[n]["sha"]

    # output：输出；封装请求级跟踪中的这一处理环节。
    # 参数 n：数量或长度。
    def output(self, n: int) -> list[Any] | None:
        # 遍历 从 self.responses 读取键 n，缺失时用 空列表；逐项处理以保留条目之间的对应关系。
        # 循环变量 rec：记录。
        for rec in self.responses.get(n, []):
            # 分支条件：从 rec 读取键 文本 'ok'，缺失时得到 None 且 调用 isinstance（从 rec 读取键 'output'，缺失时得到 None, list） 得到的结果。
            if rec.get("ok") and isinstance(rec.get("output"), list):
                # 将 遍历并筛选后生成 self.blobs[h] 返回给调用方；本函数到此结束。
                # 推导式变量 h：从 rec['output'] 逐项取得；仅在本推导式中使用。
                return [self.blobs[h] for h in rec["output"]]
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
