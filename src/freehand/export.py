# 中文导读｜历史重放与导出：从追加式 journal 重建适合人阅读的时间线，生成终端回放和 HTML 导出。
# 主流程：读取事件 → 关联工具调用与结果 → 恢复图片引用 → 转义 Markdown 和差异 → 生成展示内容。
# 设计原因：journal 服务审计和显示，transcript 服务模型输入；编辑 transcript 不等于删除已发生的 journal 事件。
"""A session's history from its journal, for the resume replay and the HTML export.

The journal records everything that happened, including what the model later cut from its own context. Attached
images are stored in the session's images/ directory in the order they were sent; each user entry says how many it
carried.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import base64
import html
import json
import re
import time
from pathlib import Path
from typing import Any, Iterable, Iterator

from freehand import __version__, session
from freehand.runtime.agent import image_mime

# MAX_OUTPUT_LINES：最大输出行常量，集中定义以保持各处使用一致；此处设为 400。
MAX_OUTPUT_LINES = 400


# journal：读取追加式事件记录，供恢复回放和导出使用；不把当前 transcript 当作完整审计历史。
# 参数 d：当前目录或记录。
def journal(d: Path) -> Iterator[dict[str, Any]]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # lines：文本行集合；此处设为 调用 (d / 'log' / 'journal.jsonl').read_text(encoding='utf-8').spl… 得到的结果。
        lines = (d / "log" / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # 遍历 lines；逐项处理以保留条目之间的对应关系。
    # 循环变量 raw：尚未解析或规范化的原始输入。
    for raw in lines:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 逐项产出 解析 JSON 文本：json（raw），由调用方按需消费。
            yield json.loads(raw)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue


# _args：参数；封装历史重放与导出中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 known：已经掌握的映射或集合。
def _args(raw: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    """A tool call's arguments from the journal. Before 0.1 the journal kept only the first 3000 characters of their
    JSON (with non-ASCII escaped, so a few hundred characters of Chinese); such a call is found whole in transcript.json
    when it is still there (`known`), otherwise its first string value is read as far as it goes ("_partial")."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # args：解析后的参数；此处设为 解析 JSON 文本：json（raw 或 文本 '{}'）。
        args = json.loads(raw or "{}")
        # 将 按 调用 isinstance（args, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return args if isinstance(args, dict) else {}
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # 分支条件：known 且 raw 属于 known。
    if known and raw in known:
        # 将 known 中 raw 对应的部分 返回给调用方；本函数到此结束。
        return known[raw]
    # m：当前元数据或正则匹配结果；此处设为 从起始位置尝试正则匹配：re（文本 '\\{"(\\w+)": "', raw）。
    m = re.match(r'\{"(\w+)": "', raw)
    # 分支条件：m。
    if m:
        # body：请求、响应或文档正文；此处设为 raw 中 m.end(): 对应的部分。
        body = raw[m.end():]
        # 遍历 生成整数遍历范围（0, 8）；逐项处理以保留条目之间的对应关系。
        # 循环变量 cut：截断或切分位置。
        for cut in range(0, 8):                       # back off past a half-written escape at the cut
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {m.group(1): json.loads('"' + body[:len(body) - cut] + '"'), "_partial": True}
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"_truncated": raw}


# user_text：用户文本；封装历史重放与导出中的这一处理环节。
# 参数 text：当前文本。
def user_text(text: str) -> str:
    """A message as the person wrote it: without the project context Freehand put before the first one (only there;
    a "</context>" inside a pasted text stays)."""
    # 分支条件：调用 text.startswith（文本 '<context>'） 得到的结果。
    if text.startswith("<context>"):
        # 更新 text，采用 按 文本 '</context>' 属于 text 选择两个候选值之一。
        text = text.split("</context>", 1)[1] if "</context>" in text else ""
    # 将 移除首尾指定字符：text 返回给调用方；本函数到此结束。
    return text.strip()


# OLD_TEXT_CUT：old文本截取常量，集中定义以保持各处使用一致；此处设为 4000。
OLD_TEXT_CUT = 4000                                    # before 0.1 the journal kept this many characters of a reply


# _known_calls：已知调用；封装历史重放与导出中的这一处理环节。
# 参数 d：当前目录或记录。
def _known_calls(d: Path) -> dict[str, Any]:
    """Tool calls and replies still in transcript.json, keyed the way the old journal cut them, to restore them."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'transcript.json'）。
        data = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # out：逐步构建的输出；此处设为 空字典。
    out: dict[str, Any] = {}
    # 遍历 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一 或 空列表；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in (data.get("items") if isinstance(data, dict) else data) or []:
        # 分支条件：调用 isinstance（it, dict） 得到的结果 且 从 it 读取键 'role'，缺失时得到 None 等于 文本 'assistant' 且 调用 isinstance（从 it 读…。
        if isinstance(it, dict) and it.get("role") == "assistant" and isinstance(it.get("content"), list):
            # text：当前文本；此处设为 拼接片段：''（遍历并筛选后生成 str(c.get('text') or '')）。
            # 推导式变量 c：从 it['content'] 逐项取得；仅在本推导式中使用。
            text = "".join(str(c.get("text") or "") for c in it["content"] if isinstance(c, dict))
            # 分支条件：计算长度（text） 大于 OLD_TEXT_CUT。
            if len(text) > OLD_TEXT_CUT:
                # 更新 out['text:' + text[:OLD_TEXT_CUT]]，写入 text。
                out["text:" + text[:OLD_TEXT_CUT]] = text
        # 分支条件：调用 isinstance（it, dict） 得到的结果 且 调用 isinstance（从 it 读取键 'arguments'，缺失时得到 None, str） 得到的结果。
        if isinstance(it, dict) and isinstance(it.get("arguments"), str):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # args：解析后的参数；此处设为 解析 JSON 文本：json（it 中 文本 'arguments' 对应的部分）。
                args = json.loads(it["arguments"])
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：调用 isinstance（args, dict） 得到的结果。
            if isinstance(args, dict):
                # 更新 out[json.dumps(args)[:3000]]，写入 args。
                out[json.dumps(args)[:3000]] = args
    # 将 out 返回给调用方；本函数到此结束。
    return out


# timeline：把事件整理成按用户与工具关联的展示时间线。
# 参数 d：当前目录或记录。
# 参数 events：事件。
# 参数 first：首项或首次处理标记。
def timeline(d: Path, events: Iterable[dict[str, Any]] | None = None, first: int = 0) -> Iterator[dict[str, Any]]:
    """Entries: user, shared, assistant, reasoning, bash, apply_patch, view_image, finish, edit, interrupt, refusal,
    changes, step, turn_end. A rewind (Esc Esc) takes back everything from the message it went back before."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 调用 _timeline（d, 按 events 是同一对象 None 选择两个候选值之一） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 e：当前事件或异常。
    for e in _timeline(d, journal(d) if events is None else events):
        # 分支条件：e 中 文本 'kind' 对应的部分 不等于 文本 'rewind'。
        if e["kind"] != "rewind":
            # out.append：追加到集合，留给后续步骤处理。
            out.append(e)
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # starts：起始位置；此处设为 遍历并筛选后生成 i。
        # 推导式变量 i：从 enumerate(out) 逐项取得；仅在本推导式中使用。
        # 推导式变量 x：从 enumerate(out) 逐项取得；仅在本推导式中使用。
        starts = [i for i, x in enumerate(out) if x["kind"] == "user" and not x.get("queued")]
        # n：数量或长度；此处设为 调用 max（0, 由 int(e.get('users') or 0) - first 计算得到的值） 得到的结果。
        n = max(0, int(e.get("users") or 0) - first)
        # 删除 out[starts[n] if n < len(starts) else len(out):]，避免后续继续使用这些旧状态。
        del out[starts[n] if n < len(starts) else len(out):]
    # 逐项产出 out，由调用方按需消费。
    yield from out


# _timeline：timeline；封装历史重放与导出中的这一处理环节。
# 参数 d：当前目录或记录。
# 参数 events：事件。
def _timeline(d: Path, events: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    # pending：尚待处理的内容；此处设为 空值 None。
    pending: dict[str, Any] | None = None
    # Only old, clipped entries need a (potentially large) transcript to recover the missing text.
    # known：已经掌握的映射或集合；此处设为 空值 None。
    known = None
    # 遍历 events；逐项处理以保留条目之间的对应关系。
    # 循环变量 ev：当前事件。
    for ev in events:
        # kind：条目或事件类型；此处设为 从 ev 读取键 文本 'kind'，缺失时得到 None。
        kind = ev.get("kind")
        # 分支条件：kind 属于 包含 4 项的元组 且 pending。
        if kind in ("user", "interrupt", "assistant", "rewind") and pending:   # a tool call that never got a result
            # 更新 pending['stopped']，写入 kind 等于 文本 'interrupt'。
            pending["stopped"] = kind == "interrupt"
            # 逐项产出 pending，由调用方按需消费。
            yield pending
            # 更新 pending，采用 空值 None。
            pending = None
        # 分支条件：kind 等于 文本 'user'。
        if kind == "user":
            # text：当前文本；此处设为 转换成文本（从 ev 读取键 文本 'text'，缺失时用 文本 ''）。
            text = str(ev.get("text", ""))
            # 分支条件：从 ev 读取键 文本 'context_only'，缺失时得到 None。
            if ev.get("context_only"):
                # 逐项产出 按字段组织的字典，由调用方按需消费。
                yield {"kind": "shared", "text": text}
            else:
                # 逐项产出 按字段组织的字典，由调用方按需消费。
                yield {"kind": "user", "text": user_text(text), "queued": bool(ev.get("queued")),
                       "images": int(ev.get("images") or 0), "ts": ev.get("ts")}
        # 分支条件：kind 等于 文本 'assistant'。
        elif kind == "assistant":
            # 更新 text，采用 转换成文本（从 ev 读取键 文本 'text'，缺失时用 文本 ''）。
            text = str(ev.get("text", ""))
            # 分支条件：计算长度（text） 等于 OLD_TEXT_CUT 且 known 是同一对象 空值 None。
            if len(text) == OLD_TEXT_CUT and known is None:
                # 更新 known，采用 调用 _known_calls（d） 得到的结果。
                known = _known_calls(d)
            # whole：完整内容；此处设为 按 known 且 len(text) 等于 OLD_TEXT_CUT 选择两个候选值之一。
            whole = known.get("text:" + text) if known and len(text) == OLD_TEXT_CUT else None
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "assistant", "text": whole or text, "partial": len(text) == OLD_TEXT_CUT and not whole,
                   "ts": ev.get("ts")}
        # 分支条件：kind 等于 文本 'tool_call'。
        elif kind == "tool_call":
            # 分支条件：pending。
            if pending:
                # 逐项产出 pending，由调用方按需消费。
                yield pending
            # raw：尚未解析或规范化的原始输入；此处设为 转换成文本（从 ev 读取键 'args'，缺失时得到 None 或 文本 ''）。
            raw = str(ev.get("args") or "")
            # 分支条件：计算长度（raw） 等于 3000 且 known 是同一对象 空值 None。
            if len(raw) == 3000 and known is None:
                # 更新 known，采用 调用 _known_calls（d） 得到的结果。
                known = _known_calls(d)
            # args：解析后的参数；此处设为 调用 _args（raw, known） 得到的结果。
            args = _args(raw, known)
            # 分支条件：从 ev 读取键 文本 'tool'，缺失时得到 None 等于 文本 'finish'。
            if ev.get("tool") == "finish":          # sessions recorded while the model ended a task with finish
                # 更新 pending，采用 空值 None。
                pending = None
                # 逐项产出 按字段组织的字典，由调用方按需消费。
                yield {"kind": "finish", "summary": str(args.get("summary", "")), "partial": bool(args.get("_partial")),
                       "ts": ev.get("ts")}
            else:
                # 更新 pending，采用 按字段组织的字典。
                pending = {"kind": str(ev.get("tool")), "args": args, "result": None}
        # 分支条件：kind 等于 文本 'tool_result'。
        elif kind == "tool_result":
            # 分支条件：pending 且 pending 中 'kind' 对应的部分 等于 从 ev 读取键 'tool'，缺失时得到 None。
            if pending and pending["kind"] == ev.get("tool"):
                # 更新 pending['result']，写入 ev。
                pending["result"] = ev
                # 逐项产出 pending，由调用方按需消费。
                yield pending
                # 更新 pending，采用 空值 None。
                pending = None
        # 分支条件：kind 等于 文本 'transcript_edit'。
        elif kind == "transcript_edit":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "edit", "you": ev.get("when") == "between turns", "before": ev.get("items_before"),
                   "after": ev.get("items_after"), "tokens_before": ev.get("tokens_before"),
                   "tokens_after_est": ev.get("tokens_after_est"), "images_before": ev.get("images_before"),
                   "images_after": ev.get("images_after"), "viewed": ev.get("viewed")}
        # 分支条件：kind 属于 包含 2 项的元组。
        elif kind in ("compaction", "compaction_failed"):
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            # 推导式变量 k：从 ('tokens_before', 'estimated_tokens_after', 'error', '… 逐项取得；仅在本推导式中使用。
            yield {"kind": kind, **{k: ev.get(k) for k in ("tokens_before", "estimated_tokens_after", "error", "archive")}}
        # 分支条件：kind 等于 文本 'interrupt'。
        elif kind == "interrupt":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "interrupt", "ts": ev.get("ts")}
        # 分支条件：kind 等于 文本 'reasoning'。
        elif kind == "reasoning":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "reasoning", "text": str(ev.get("text", "")), "ts": ev.get("ts")}
        # 分支条件：kind 等于 文本 'changes'。
        elif kind == "changes":                      # the files a turn changed, as the web interface recorded them
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "changes", "files": ev.get("files") or [], "commit": ev.get("commit"), "to": ev.get("to")}
        # 分支条件：kind 等于 文本 'rewind'。
        elif kind == "rewind":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "rewind", "users": ev.get("users")}
        # 分支条件：kind 等于 文本 'refusal'。
        elif kind == "refusal":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "refusal", "details": ev.get("details")}
        # 分支条件：kind 等于 文本 'turn_end'。
        elif kind == "turn_end":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            yield {"kind": "turn_end", "status": ev.get("status"), "summary": ev.get("summary", ""),
                   "ts": ev.get("ts")}
        # 分支条件：kind 等于 文本 'model_call'。
        elif kind == "model_call":
            # 逐项产出 按字段组织的字典，由调用方按需消费。
            # 推导式变量 k：从 ('model', 'input_tokens', 'cached_tokens', 'output_tok… 逐项取得；仅在本推导式中使用。
            yield {"kind": "step", **{k: ev.get(k) for k in ("model", "input_tokens", "cached_tokens", "output_tokens")}}
    # 分支条件：pending。
    if pending:
        # 逐项产出 pending，由调用方按需消费。
        yield pending


# bash_output：bash输出；封装历史重放与导出中的这一处理环节。
# 参数 entry：当前记录。
def bash_output(entry: dict[str, Any]) -> str:
    """The command's full output from its output file, without the "$ command" line the file starts with."""
    # result：处理结果；此处设为 从 entry 读取键 文本 'result'，缺失时得到 None 或 空字典。
    result = entry.get("result") or {}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # text：当前文本；此处设为 读取 UTF-8 等指定编码的文本：Path(str(result.get('output')))。
        text = Path(str(result.get("output"))).read_text(encoding="utf-8", errors="replace")
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # command：要执行的命令；此处设为 从 entry['args'] 读取键 文本 'command'，缺失时得到 None。
    command = entry["args"].get("command")
    # prefix：前缀；此处设为 按 调用 isinstance（command, str） 得到的结果 选择两个候选值之一。
    prefix = f"$ {command}\n" if isinstance(command, str) else None
    # 将 按 prefix 且 调用 text.startswith（prefix） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return text[len(prefix):] if prefix and text.startswith(prefix) else text.split("\n", 1)[-1]


# stored_images：stored图片；封装历史重放与导出中的这一处理环节。
# 参数 d：当前目录或记录。
def stored_images(d: Path) -> list[Path]:
    # folder：项目目录；此处设为 由 d / 'images' 计算得到的值。
    folder = d / "images"
    # 将 按 调用 folder.is_dir 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return sorted(folder.iterdir()) if folder.is_dir() else []


# store_image：store图片；封装历史重放与导出中的这一处理环节。
# 参数 d：当前目录或记录。
# 参数 data：本次读写的数据。
def store_image(d: Path, data: bytes) -> Path:
    # folder：项目目录；此处设为 由 d / 'images' 计算得到的值。
    folder = d / "images"
    # folder.mkdir：创建所需目录。
    folder.mkdir(parents=True, exist_ok=True)
    # ext：扩展名；此处设为 调用 {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gi…（调用 image_mi…。
    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}.get(image_mime(data), ".bin")
    # number：编号；此处设为 由 max((int(p.stem) for p in folder.iterdir() if p.stem.isdecima… 计算得到的值。
    # 推导式变量 p：从 folder.iterdir() 逐项取得；仅在本推导式中使用。
    number = max((int(p.stem) for p in folder.iterdir() if p.stem.isdecimal()), default=0) + 1
    # 循环条件：真值 True；退出由条件变化、break 或返回控制。
    while True:
        # path：文件或资源路径；此处设为 由 folder / f'{number:04d}{ext}' 计算得到的值。
        path = folder / f"{number:04d}{ext}"
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：调用 path.open（文本 'xb'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 stream：流式连接。
            with path.open("xb") as stream:
                # stream.write：把内容写到目标流。
                stream.write(data)
            # 将 path 返回给调用方；本函数到此结束。
            return path
        # 捕获 FileExistsError，在此执行对应的处理策略。
        except FileExistsError:                         # another writer may have chosen this number meanwhile
            # 更新 number：number += 1；在原有值上应用本次变化。
            number += 1


# ---- HTML -------------------------------------------------------------------------------------------------------- #
# CSS：css常量，集中定义以保持各处使用一致；此处设为 文本 '\n:root { --bg:#ffffff; --fg:#1f2328; …。
CSS = """
:root { --bg:#ffffff; --fg:#1f2328; --dim:#6e7781; --card:#f6f8fa; --line:#d8dee4; --accent:#0e8a7e; --ok:#1a7f37;
  --err:#cf222e; --add:#dafbe1; --del:#ffebe9; --code:#eff1f3; --you:#eef6f5; }
@media (prefers-color-scheme: dark) { :root { --bg:#0d1117; --fg:#e6edf3; --dim:#8b949e; --card:#161b22; --line:#30363d;
  --accent:#4fd1c5; --ok:#4eba65; --err:#ff6b6b; --add:#12301d; --del:#3d1a20; --code:#1f242c; --you:#122624; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",
  Helvetica,Arial,sans-serif; }
main { max-width:880px; margin:0 auto; padding:40px 20px 80px; }
header h1 { font-size:24px; line-height:1.3; margin:0 0 8px; }
.meta { color:var(--dim); font-size:13px; }
.stats { display:flex; flex-wrap:wrap; gap:8px; margin:16px 0 32px; }
.stat { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:6px 12px; font-size:13px; }
.stat b { display:block; font-size:16px; }
.entry { margin:18px 0; }
.you { background:var(--you); border-left:3px solid var(--accent); border-radius:6px; padding:10px 14px;
  white-space:pre-wrap; overflow-wrap:anywhere; }
.label { font-size:12px; color:var(--dim); text-transform:uppercase; letter-spacing:.04em; margin-bottom:4px; }
.reply > :first-child { margin-top:0; } .reply > :last-child { margin-bottom:0; }
.reply pre, pre.out { background:var(--code); border-radius:6px; padding:10px 12px; overflow-x:auto; font-size:13px;
  line-height:1.45; }
code { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:.92em; }
.reply :not(pre) > code { background:var(--code); padding:1px 5px; border-radius:4px; }
.reply table { border-collapse:collapse; } .reply td, .reply th { border:1px solid var(--line); padding:4px 10px; }
details.tool { border:1px solid var(--line); border-radius:8px; background:var(--card); }
details.tool > summary { cursor:pointer; padding:8px 12px; list-style:none; display:flex; gap:8px; align-items:baseline;
  font-size:14px; }
details.tool > summary::-webkit-details-marker { display:none; }
details.tool[open] > summary { border-bottom:1px solid var(--line); }
.dot { color:var(--ok); } .bad .dot { color:var(--err); }
.name { font-weight:600; } .arg { font-family:ui-monospace,Menlo,monospace; font-size:13px; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; flex:1; min-width:0; } .side { color:var(--dim); font-size:12px; white-space:nowrap; }
details.tool .body { padding:4px 12px 12px; }
pre.out { margin:8px 0 0; white-space:pre-wrap; overflow-wrap:anywhere; }
.diff { font-family:ui-monospace,Menlo,monospace; font-size:13px; line-height:1.45; overflow-x:auto; margin-top:8px; }
.diff div { white-space:pre; padding:0 8px; } .diff .a { background:var(--add); } .diff .d { background:var(--del); }
.diff .f { color:var(--dim); padding-top:6px; }
.note { color:var(--dim); font-size:13px; text-align:center; margin:22px 0; }
.note::before, .note::after { content:"—"; margin:0 8px; color:var(--line); }
.done { border-left:3px solid var(--ok); padding:2px 14px; }
img.att { max-width:100%; border-radius:6px; border:1px solid var(--line); margin-top:8px; display:block; }
footer { color:var(--dim); font-size:12px; margin-top:48px; text-align:center; }
"""


# _md：Markdown；封装历史重放与导出中的这一处理环节。
# 参数 text：当前文本。
def _md(text: str) -> str:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from markdown_it import MarkdownIt
    # 将 调用 MarkdownIt('commonmark', {'html': False, 'linkify': False}).e…（text） 得到的结果 返回给调用方；本函数到此结束。
    return MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").enable("strikethrough").render(text)


# _img：img；封装历史重放与导出中的这一处理环节。
# 参数 path：文件或资源路径。
def _img(path: Path) -> str:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 读取原始字节：path。
        data = path.read_bytes()
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # mime：内容的媒体类型；此处设为 调用 image_mime（data） 得到的结果。
    mime = image_mime(data)
    # 分支条件：mime 不成立 或 计算长度（data） 大于 8000000。
    if not mime or len(data) > 8_000_000:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f'<img class="att" alt="{html.escape(path.name)}" src="data:{mime};base64,{base64.b64encode(data).decode()}">'


# _tool：工具；封装历史重放与导出中的这一处理环节。
# 参数 name：当前名称。
# 参数 arg：当前参数。
# 参数 side：side。
# 参数 body：请求、响应或文档正文。
# 参数 open_：打开。
def _tool(cls: str, name: str, arg: str, side: str, body: str, open_: bool = False) -> str:
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return (f'<details class="tool {cls}"{" open" if open_ else ""}><summary><span class="dot">●</span>'
            f'<span class="name">{html.escape(name)}</span><span class="arg">{html.escape(arg)}</span>'
            f'<span class="side">{html.escape(side)}</span></summary><div class="body">{body}</div></details>')


# _diff：差异；封装历史重放与导出中的这一处理环节。
# 参数 patch：待处理差异或补丁。
def _diff(patch: str) -> str:
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 遍历 按换行拆分文本：patch；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in patch.splitlines():
        # 分支条件：line 属于 包含 2 项的元组。
        if line in ("*** Begin Patch", "*** End Patch"):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 更新 cls，采用 按 调用 line.startswith（'***'） 得到的结果 或 调用 line.st… 选择两个候选值之一。
        cls = "f" if line.startswith("***") or line.startswith("@@") else "a" if line.startswith("+") else \
            "d" if line.startswith("-") else ""
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append(f'<div class="{cls}">{html.escape(line) or " "}</div>')
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f'<div class="diff">{"".join(rows)}</div>'


# export_html：把历史、图片和工具结果生成可独立阅读的 HTML，并转义不可信文本。
# 参数 d：当前目录或记录。
def export_html(d: Path) -> str:
    # s：当前字符串或状态对象；此处设为 调用 session.info（d） 得到的结果。
    s = session.info(d)
    # meta：会话统计与状态元数据；此处设为 从 s 读取键 文本 'meta'，缺失时得到 None 或 空字典。
    meta = s.get("meta") or {}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'config.json'）。
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 更新 cfg，采用 空字典。
        cfg = {}
    # title：界面标题；此处设为 从 s 读取键 文本 'title'，缺失时得到 None 或 d.name。
    title = s.get("title") or d.name
    # images：随消息携带的图片；此处设为 调用 iter（调用 stored_images（d） 得到的结果） 得到的结果。
    images = iter(stored_images(d))
    # cwd：命令执行的工作目录；此处设为 构造路径对象（转换成文本（s.get('cwd') 或 '/'））。
    cwd = Path(str(s.get("cwd") or "/"))

    # rel：rel；封装历史重放与导出中的这一处理环节。
    # 参数 path：文件或资源路径。
    def rel(path: str) -> str:
        # p：当前路径或处理对象；此处设为 构造路径对象（path）。
        p = Path(path)
        # 将 按 调用 p.is_absolute 得到的结果 且 调用 p.is_relative_to… 选择两个候选值之一 返回给调用方；本函数到此结束。
        return str(p.relative_to(cwd)) if p.is_absolute() and p.is_relative_to(cwd) else path

    # out：逐步构建的输出；此处设为 空列表。
    out: list[str] = []
    # 遍历 调用 timeline（d） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 e：当前事件或异常。
    for e in timeline(d):
        # k：遍历时的键或位置；此处设为 e 中 文本 'kind' 对应的部分。
        k = e["kind"]
        # 分支条件：k 等于 文本 'user'。
        if k == "user":
            # pics：pics；此处设为 拼接片段：''（遍历并筛选后生成 _img(p)）。
            # 推导式变量 p：从 [next(images, None) for _ in range(e['images'])] 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 range(e['images']) 逐项取得；仅在本推导式中使用。
            pics = "".join(_img(p) for p in [next(images, None) for _ in range(e["images"])] if p)
            # label：用于显示的简短标签；此处设为 由 'You' + (' · sent while the model worked' if e.get('queued') … 计算得到的值。
            label = "You" + (" · sent while the model worked" if e.get("queued") else "")
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="entry"><div class="label">{label}</div><div class="you">{html.escape(e["text"])}'
                       f'</div>{pics}</div>')
        # 分支条件：k 等于 文本 'shared'。
        elif k == "shared":
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="entry"><div class="label">You · shared output</div><pre class="out">'
                       f'{html.escape(e["text"])}</pre></div>')
        # 分支条件：k 等于 文本 'assistant'。
        elif k == "assistant":
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="entry reply">{_md(e["text"])}</div>')
        # 分支条件：k 等于 文本 'bash'。
        elif k == "bash":
            # r：当前记录或红色通道；此处设为 从 e 读取键 文本 'result'，缺失时得到 None 或 空字典。
            r = e.get("result") or {}
            # command：要执行的命令；此处设为 转换成文本（从 e['args'] 读取键 'command'，缺失时得到 None 或 从 e['arg…）。
            command = str(e["args"].get("command") or e["args"].get("_truncated") or "")    # _truncated: unreadable
            # ok：是否成功；此处设为 从 r 读取键 'exit_code'，缺失时得到 None 等于 0 且 从 r 读取键 'killed'，缺失时得到 None 不成立。
            ok = r.get("exit_code") == 0 and not r.get("killed")
            # side：side；此处设为 按 r 选择两个候选值之一。
            side = ("killed (timeout)" if r.get("killed") else f"exit {r.get('exit_code')}") + (
                f" · {r.get('duration_s')}s" if r.get("duration_s") is not None else "") if r else "interrupted"
            # lines：文本行集合；此处设为 按换行拆分文本：bash_output(e).rstrip('\n')。
            lines = bash_output(e).rstrip("\n").splitlines()
            # 分支条件：计算长度（lines） 大于 MAX_OUTPUT_LINES。
            if len(lines) > MAX_OUTPUT_LINES:
                # half：half；此处设为 由 MAX_OUTPUT_LINES // 2 计算得到的值。
                half = MAX_OUTPUT_LINES // 2
                # 更新 lines，采用 由 lines[:half] + [f'… {len(lines) - MAX_OUTPUT_LINES} lines …']… 计算得到的值。
                lines = lines[:half] + [f"… {len(lines) - MAX_OUTPUT_LINES} lines …"] + lines[-half:]
            # body：请求、响应或文档正文；此处设为 由 f'<pre class="out"><code>$ {html.escape(command)}</code></pre… 计算得到的值。
            body = (f'<pre class="out"><code>$ {html.escape(command)}</code></pre>'
                    + (f'<pre class="out">{html.escape(chr(10).join(lines))}</pre>' if lines else ""))
            # out.append：追加到集合，留给后续步骤处理。
            out.append('<div class="entry">' + _tool("" if ok else "bad", "Bash", command.splitlines()[0] if command else "",
                                                     side, body) + "</div>")
        # 分支条件：k 等于 文本 'apply_patch'。
        elif k == "apply_patch":
            # 更新 r，采用 从 e 读取键 文本 'result'，缺失时得到 None 或 空字典。
            r = e.get("result") or {}
            # patch：待处理差异或补丁；此处设为 转换成文本（从 e['args'] 读取键 'patch'，缺失时得到 None 或 从 e['args'…）。
            patch = str(e["args"].get("patch") or e["args"].get("_truncated") or "")
            # files：文件集合；此处设为 从 r 读取键 文本 'files'，缺失时得到 None 或 遍历并筛选后生成 ln.split(':', 1)[1].strip()。
            # 推导式变量 ln：从 patch.splitlines() 逐项取得；仅在本推导式中使用。
            files = r.get("files") or [ln.split(":", 1)[1].strip() for ln in patch.splitlines()
                                        if ln.startswith(("*** Update File:", "*** Add File:", "*** Delete File:"))]
            # adds：adds；此处设为 调用 sum（遍历并筛选后生成 1） 得到的结果。
            # 推导式变量 ln：从 patch.splitlines() 逐项取得；仅在本推导式中使用。
            adds = sum(1 for ln in patch.splitlines() if ln.startswith("+"))
            # dels：dels；此处设为 调用 sum（遍历并筛选后生成 1） 得到的结果。
            # 推导式变量 ln：从 patch.splitlines() 逐项取得；仅在本推导式中使用。
            dels = sum(1 for ln in patch.splitlines() if ln.startswith("-"))
            # 更新 ok，采用 从 r 读取键 文本 'ok'，缺失时用 真值 True 不是同一对象 假值 False。
            ok = r.get("ok", True) is not False
            # 更新 body，采用 由 _diff(patch) + ('' if ok else f"""<pre class="out">{html.esca… 计算得到的值。
            body = _diff(patch) + ("" if ok else f'<pre class="out">{html.escape(str(r.get("error", "")))}</pre>')
            # out.append：追加到集合，留给后续步骤处理。
            # 推导式变量 f：从 files 逐项取得；仅在本推导式中使用。
            out.append('<div class="entry">' + _tool("" if ok else "bad", "Edit", ", ".join(rel(f) for f in files),
                                                     f"+{adds} −{dels}",
                                                     body) + "</div>")
        # 分支条件：k 等于 文本 'view_image'。
        elif k == "view_image":
            # 更新 r，采用 从 e 读取键 文本 'result'，缺失时得到 None 或 空字典。
            r = e.get("result") or {}
            # path：文件或资源路径；此处设为 构造路径对象（转换成文本（r.get('path') 或 e['args'].get('path') 或 '…）。
            path = Path(str(r.get("path") or e["args"].get("path") or ""))
            # 更新 ok，采用 从 r 读取键 文本 'ok'，缺失时用 真值 True 不是同一对象 假值 False。
            ok = r.get("ok", True) is not False
            # out.append：追加到集合，留给后续步骤处理。
            out.append('<div class="entry">' + _tool("" if ok else "bad", "View", rel(str(path)), "", _img(path) if ok else "")
                       + "</div>")
        # 分支条件：k 等于 文本 'finish'。
        elif k == "finish":
            # cut：截断或切分位置；此处设为 按 从 e 读取键 文本 'partial'，缺失时得到 None 选择两个候选值之一。
            cut = '<p class="note">… the rest of this reply was not kept in the log</p>' if e.get("partial") else ""
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="entry done reply">{_md(e["summary"])}{cut}</div>')
        # 分支条件：k 等于 文本 'edit' 且 从 e 读取键 文本 'viewed'，缺失时得到 None。
        elif k == "edit" and e.get("viewed"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.ui import viewed_note
            # out.append：追加到集合，留给后续步骤处理。
            out.append('<div class="entry">' + _tool("", "View", viewed_note(e["viewed"]), "", "") + "</div>")
        # 分支条件：k 等于 文本 'edit'。
        elif k == "edit":
            # who：主体；此处设为 按 e 中 文本 'you' 对应的部分 选择两个候选值之一。
            who = "You edited the context" if e["you"] else "The model edited its context"
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.ui import edit_note
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="note">✂ {who}: {html.escape(edit_note(e))}</div>')
        # 分支条件：k 属于 包含 2 项的元组。
        elif k in ("compaction", "compaction_failed"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.ui import compaction_note
            # out.append：追加到集合，留给后续步骤处理。
            out.append(f'<div class="note">{html.escape(compaction_note(e))}</div>')
        # 分支条件：k 等于 文本 'interrupt'。
        elif k == "interrupt":
            # out.append：追加到集合，留给后续步骤处理。
            out.append('<div class="note">Interrupted</div>')
        # 分支条件：k 等于 文本 'refusal'。
        elif k == "refusal":
            # out.append：追加到集合，留给后续步骤处理。
            out.append('<div class="note">The model declined to continue</div>')
    # stats：统计；此处设为 空列表。
    stats = []
    # 分支条件：meta。
    if meta:
        # inp：输入 token 数；此处设为 转换成整数（从 meta 读取键 'input_tokens'，缺失时得到 None 或 0）。
        inp = int(meta.get("input_tokens") or 0)
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 inp 选择两个候选值之一。
        cached = f"{100 * int(meta.get('cached_tokens') or 0) / inp:.0f}%" if inp else "–"
        # cost：本次计算的费用；此处设为 按 从 meta 读取键 文本 'cost_known'，缺失时用 真值 True 选择两个候选值之一。
        cost = (("≈" if meta.get("auth") == "chatgpt" else "") + f"${float(meta.get('cost_usd') or 0):.2f}"
                if meta.get("cost_known", True) else "unknown")
        # 更新 stats，采用 包含 7 项的列表。
        stats = [("Model calls", str(meta.get("model_calls", 0))), ("Tool calls", str(meta.get("tool_calls", 0))),
                 ("Input tokens", f"{inp:,}"), ("Cached", cached), ("Output tokens", f"{int(meta.get('output_tokens') or 0):,}"),
                 ("Cost at API prices" if meta.get("auth") == "chatgpt" else "Cost", cost),
                 ("Context edits", str(meta.get("transcript_edits", 0)))]
    # started：开始时间；此处设为 替换匹配片段：str(s.get('created') or '')（文本 'T', 文本 ' '） 中 :16 对应的部分。
    started = str(s.get("created") or "").replace("T", " ")[:16]
    # head：保留的头部；此处设为 由 f"""<header><h1>{html.escape(title)}</h1><div class="meta">{h… 计算得到的值。
    # 推导式变量 k：从 stats 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 stats 逐项取得；仅在本推导式中使用。
    head = (f'<header><h1>{html.escape(title)}</h1><div class="meta">{html.escape(str(cfg.get("model") or ""))} · '
            f'{html.escape(str(cfg.get("reasoning_effort") or ""))} · {html.escape(str(s.get("cwd") or ""))} · '
            f'started {html.escape(str(started))}</div></header>'
            + '<div class="stats">' + "".join(f'<div class="stat"><b>{html.escape(v)}</b>{html.escape(k)}</div>'
                                              for k, v in stats) + "</div>")
    # 将 由 f'<!doctype html><html lang="en"><head><meta charset="utf-8">… 计算得到的值 返回给调用方；本函数到此结束。
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{html.escape(title)} · Freehand</title><style>{CSS}</style></head><body><main>{head}"
            + "\n".join(out)
            + f"<footer>Exported from Freehand {__version__} on {time.strftime('%Y-%m-%d %H:%M')} · session "
              f"{html.escape(d.name)}</footer></main></body></html>\n")
