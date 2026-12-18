# 中文导读｜模型协议适配：在 Responses、Chat、Anthropic 和 Copilot 协议间封装请求、流式响应与历史格式。
# 主流程：Agent 调用 send → 组装认证和请求体 → 读取 SSE 或 WebSocket → 归一化响应 → digest 分出历史、工具和文本。
# 设计原因：主循环依赖统一接口而保留服务商原生历史；缓存键和断点帮助复用前缀，但不能保证编辑旧历史后仍命中。
"""Model providers: how the transcript is sent to an API and how the reply is added back to it.

Each provider keeps the transcript in its own API's native format, so what the model edits in transcript.json is what
is sent. The agent loop only uses this interface:

  image_part                  what an image is called in this API's transcript format (fills {image_part} in the prompt)
  user(parts)                 a user message from Responses-style parts (input_text / input_image)
  note(text)                  a harness note or status line; add_note(agent, text) appends one where the API allows
  tool_result(call_id, text)  the result of one tool call
  digest(resp)                (items to append, tool calls, reply text) from a normalized response
  open_calls(items)           call IDs that have no result yet (after an interrupt)
  pair_calls(items, text)     give every call without a result an error result in place (after a crash); returns count
  strip_images / strip_reasoning(items)   recoveries after the API rejects an image or a reasoning item
  send(agent, token, kind)    one model call; returns the normalized response or raises

A normalized response is a dict with "output" (provider-native output), "usage" in the Responses shape
(input_tokens incl. cached, input_tokens_details.cached_tokens / cache_write_tokens, output_tokens), "status"
("completed" or "incomplete"), "incomplete_details" and "model".

Standard library only, except the Anthropic provider, which imports the official `anthropic` SDK when it is used.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import base64
import copy
import hashlib
import http.client
import json
import math
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterator

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:                                   # imported as freehand.runtime.providers
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    from . import auth as _auth, imagefiles
    from .calltrace import mark_cache_points
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:                    # run as a script (container mode)
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import auth as _auth  # noqa: E402
    import imagefiles  # noqa: E402
    from calltrace import mark_cache_points  # noqa: E402

# COPILOT：copilot常量，集中定义以保持各处使用一致；此处设为 文本 'copilot'。
COPILOT = "copilot"
# RESPONSES：响应常量，集中定义以保持各处使用一致；此处设为 文本 'openai-responses'。
# ANTHROPIC：anthropic常量，集中定义以保持各处使用一致；此处设为 文本 'anthropic'。
# CHAT：chat常量，集中定义以保持各处使用一致；此处设为 文本 'openai-chat'。
RESPONSES, ANTHROPIC, CHAT = "openai-responses", "anthropic", "openai-chat"


# StreamFailure：自定义异常类型：让调用方识别并单独处理StreamFailure这一类失败。
class StreamFailure(Exception):
    """The stream reported a failure (`response.failed` or an `error` event) after the HTTP 200."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 code：状态码、代码文本或错误代号。
    # 参数 body：请求、响应或文档正文。
    # 参数 retry_after：重试之后。
    def __init__(self, code: str | None, body: str, retry_after: float | None = None):
        # super().__init__：执行init，传入 按变量插值得到的文本。
        super().__init__(f"{code or 'error'}: {body[:2000]}")
        # self.code：状态码、代码文本或错误代号；此处设为 code。
        self.code = code
        # self.body：请求、响应或文档正文；此处设为 body。
        self.body = body
        # self.retry_after：重试之后；此处设为 retry_after。
        self.retry_after = retry_after
        # 分支条件：retry_after 是同一对象 空值 None。
        if retry_after is None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # data：本次读写的数据；此处设为 解析 JSON 文本：json（body）。
                data = json.loads(body)
                # error：捕获的错误或错误数据；此处设为 从 data 读取键 文本 'error'，缺失时得到 None 或 data。
                error = data.get("error") or data
                # 更新 self.retry_after，采用 调用 _retry_after（按字段组织的字典） 得到的结果。
                self.retry_after = _retry_after({"Retry-After": float(error["retry_after_ms"]) / 1000})
            # 捕获 (ValueError, TypeError, KeyError, AttributeError)，在此执行对应的处理策略。
            except (ValueError, TypeError, KeyError, AttributeError):
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass


# StreamInterrupted：自定义异常类型：让调用方识别并单独处理StreamInterrupted这一类失败。
class StreamInterrupted(Exception):
    """The stream ended before its final event; the request did not succeed."""


# StreamStalled：自定义异常类型：让调用方识别并单独处理StreamStalled这一类失败。
class StreamStalled(TimeoutError):
    """The connection stayed alive on keep-alives, but no part of the reply came within the idle limit."""


# iter_sse：逐行拼装 SSE 事件；空行表示一个事件结束，网络分片不等于事件边界。
# 参数 lines：文本行集合。
def iter_sse(lines: Any) -> Iterator[tuple[str | None, str]]:
    """(event, data) pairs from a server-sent-events byte stream."""
    # event：当前事件；此处设为 空值 None。
    event: str | None = None
    # data：本次读写的数据；此处设为 空列表。
    data: list[str] = []
    # 遍历 lines；逐项处理以保留条目之间的对应关系。
    # 循环变量 raw：尚未解析或规范化的原始输入。
    for raw in lines:
        # line：当前一行文本；此处设为 移除右侧指定字符：raw.decode('utf-8', 'replace')（文本 '\r\n'）。
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        # 分支条件：line 不成立。
        if not line:
            # 分支条件：data。
            if data:
                # 逐项产出 包含 2 项的元组，由调用方按需消费。
                yield event, "\n".join(data)
            # 更新 event, data，采用 包含 2 项的元组。
            event, data = None, []
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：调用 line.startswith（文本 ':'） 得到的结果。
        if line.startswith(":"):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # field：字段；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        # _：内部辅助操作；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        # value：当前待处理的值；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        field, _, value = line.partition(":")
        # 更新 value，采用 按 调用 value.startswith（文本 ' '） 得到的结果 选择两个候选值之一。
        value = value[1:] if value.startswith(" ") else value
        # 分支条件：field 等于 文本 'event'。
        if field == "event":
            # 更新 event，采用 value。
            event = value
        # 分支条件：field 等于 文本 'data'。
        elif field == "data":
            # data.append：追加到集合，留给后续步骤处理。
            data.append(value)
    # 分支条件：data。
    if data:
        # 逐项产出 包含 2 项的元组，由调用方按需消费。
        yield event, "\n".join(data)


# read_stream：读取完整 SSE 生命周期；HTTP 200 后的错误事件与缺失结束事件仍按失败处理。
# 参数 lines：文本行集合。
# 参数 listener：流式事件监听函数。
def read_stream(lines: Any, listener: Callable[[str, dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """Assemble a streamed Responses API call into the response object a non-streamed call returns.
    Output items come from `response.output_item.done` (complete items, including encrypted reasoning); the final
    `response.completed` (or `response.incomplete`) supplies status and usage. Anything else is a failure."""
    # items：待处理条目列表；此处设为 空列表。
    items: list[tuple[int, dict[str, Any]]] = []
    # 遍历 调用 iter_sse（lines） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 event：当前事件。
    # 循环变量 data：本次读写的数据。
    for event, data in iter_sse(lines):
        # 分支条件：移除首尾指定字符：data 等于 文本 '[DONE]'。
        if data.strip() == "[DONE]":
            # 结束当前循环，转到循环后面的处理。
            break
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # d：当前目录或记录；此处设为 解析 JSON 文本：json（data）。
            d = json.loads(data)
        # 捕获 json.JSONDecodeError，在此执行对应的处理策略。
        except json.JSONDecodeError:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # kind：条目或事件类型；此处设为 从 d 读取键 文本 'type'，缺失时得到 None 或 event 或 文本 ''。
        kind = d.get("type") or event or ""
        # 分支条件：listener。
        if listener:
            # listener：执行监听器，传入 kind, d。
            listener(kind, d)
        # 分支条件：kind 等于 文本 'response.output_item.done' 且 调用 isinstance（从 d 读取键 'item'，缺失时得到 None, dict） 得到的结果。
        if kind == "response.output_item.done" and isinstance(d.get("item"), dict):
            # items.append：追加到集合，留给后续步骤处理。
            items.append((int(d.get("output_index", len(items))), d["item"]))
        # 分支条件：kind 属于 包含 2 项的元组。
        elif kind in ("response.completed", "response.incomplete"):
            # final：最终值；此处设为 构造字典副本或新字典（从 d 读取键 'response'，缺失时得到 None 或 空字典）。
            final = dict(d.get("response") or {})
            # 分支条件：items。
            if items:
                # 更新 final['output']，写入 遍历并筛选后生成 it。
                # 推导式变量 _：从 sorted(items, key=lambda p: p[0]) 逐项取得；仅在本推导式中使用。
                # 推导式变量 it：从 sorted(items, key=lambda p: p[0]) 逐项取得；仅在本推导式中使用。
                # 回调参数 p：当前路径或处理对象；调用匿名函数时才传入。
                final["output"] = [it for _, it in sorted(items, key=lambda p: p[0])]
            # 将 final 返回给调用方；本函数到此结束。
            return final
        # 分支条件：kind 等于 文本 'response.failed'。
        elif kind == "response.failed":
            # err：错误信息；此处设为 从 d.get('response') or {} 读取键 文本 'error'，缺失时得到 None 或 空字典。
            err = (d.get("response") or {}).get("error") or {}
            # 抛出 调用 StreamFailure（从 err 读取键 文本 'code'，缺失时得到 None, 序列化为 JSON 文本：js…） 得到的结果，让上层按错误路径处理。
            raise StreamFailure(err.get("code"), json.dumps({"error": err}))
        # 分支条件：kind 等于 文本 'error'。
        elif kind == "error":
            # 抛出 调用 StreamFailure（从 d 读取键 'code'，缺失时得到 None 或 从 d.get('error') or…） 得到的结果，让上层按错误路径处理。
            raise StreamFailure(d.get("code") or (d.get("error") or {}).get("code"), data)
    # 抛出 调用 StreamInterrupted（文本 'the stream ended before response.compl…） 得到的结果，让上层按错误路径处理。
    raise StreamInterrupted("the stream ended before response.completed")


# check_json_reply：校验非流式返回的结构与完成状态，避免把服务端错误包装成成功响应。
# 参数 data：本次读写的数据。
# 参数 complete：完成。
def check_json_reply(data: Any, complete: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """A non-streamed reply that came with HTTP 200. Some services (gateways, compatible APIs) report failures in a
    200 body, or a connection cut short leaves a body that parses but is not a finished response: an "error" body is
    a StreamFailure, anything *complete* does not accept a StreamInterrupted, so the call is retried rather than a
    partial reply kept in the transcript."""
    # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
    if not isinstance(data, dict):
        # 抛出 调用 StreamInterrupted（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise StreamInterrupted(f"the API returned {type(data).__name__} instead of a response object")
    # 分支条件：从 data 读取键 文本 'error'，缺失时得到 None。
    if data.get("error"):
        # err：错误信息；此处设为 按 调用 isinstance（data 中 'error' 对应的部分, dict） 得到… 选择两个候选值之一。
        err = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
        # 抛出 调用 StreamFailure（从 err 读取键 'code'，缺失时得到 None 或 从 err 读取键 'type'，…） 得到的结果，让上层按错误路径处理。
        raise StreamFailure(err.get("code") or err.get("type"), json.dumps({"error": err}))
    # 分支条件：调用 complete（data） 得到的结果 不成立。
    if not complete(data):
        # 抛出 调用 StreamInterrupted（由 'the API returned an unfinished response: ' +…） 得到的结果，让上层按错误路径处理。
        raise StreamInterrupted("the API returned an unfinished response: " + json.dumps(data)[:500])
    # 将 data 返回给调用方；本函数到此结束。
    return data


# HTTPStatusError：自定义异常类型：让调用方识别并单独处理HTTPStatusError这一类失败。
class HTTPStatusError(Exception):
    """An API answered with an error status. call_model turns it into a ModelError and decides on retries."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 status：操作状态。
    # 参数 body：请求、响应或文档正文。
    # 参数 retry_after：重试之后。
    def __init__(self, status: int, body: str, retry_after: float | None = None) -> None:
        # super().__init__：执行init，传入 按变量插值得到的文本。
        super().__init__(f"HTTP {status}")
        # self.status：操作状态；此处设为 status。
        # self.body：请求、响应或文档正文；此处设为 body。
        # self.retry_after：重试之后；此处设为 retry_after。
        self.status, self.body, self.retry_after = status, body, retry_after


# _retry_after：重试之后；封装模型协议适配中的这一处理环节。
# 参数 headers：HTTP 请求或响应头。
def _retry_after(headers: Any) -> float | None:
    # raw：尚未解析或规范化的原始输入；此处设为 按 headers 选择两个候选值之一。
    raw = headers.get("Retry-After") if headers else None
    # 分支条件：raw 是同一对象 空值 None 且 headers。
    if raw is None and headers:
        # 更新 raw，采用 从 headers 读取键 文本 'retry-after'，缺失时得到 None。
        raw = headers.get("retry-after")
    # 分支条件：raw 是同一对象 空值 None。
    if raw is None:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # seconds：秒数；此处设为 转换成浮点数（raw）。
        seconds = float(raw)
    # 捕获 (TypeError, ValueError)，在此执行对应的处理策略。
    except (TypeError, ValueError):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 seconds，采用 由 parsedate_to_datetime(str(raw)).timestamp() - time.time() 计算得到的值。
            seconds = parsedate_to_datetime(str(raw)).timestamp() - time.time()
        # 捕获 (TypeError, ValueError, OverflowError)，在此执行对应的处理策略。
        except (TypeError, ValueError, OverflowError):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
    # 将 按 调用 math.isfinite（seconds） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return max(0.0, seconds) if math.isfinite(seconds) else None


# response_timeout：响应超时；封装模型协议适配中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def response_timeout(agent: Any) -> float:
    # value：当前待处理的值；此处设为 从 agent.cfg 读取键 文本 'stream_idle_timeout_ms'，缺失时得到 None。
    value = agent.cfg.get("stream_idle_timeout_ms")
    # 将 调用 max（0.001, 由 float(300000 if value is None else val…） 得到的结果 返回给调用方；本函数到此结束。
    return max(0.001, float(300000 if value is None else value) / 1000)


# A model can be quiet for minutes while the service shows it is alive: Claude thinking with the thinking text omitted
# sends nothing but pings until the block is signed, and a long tool argument is held back until it is whole. So a
# connection with keep-alives gets several times the silent one's limit, enough for any reply, but not forever.
# KEEPALIVE_GRACE：保活grace常量，集中定义以保持各处使用一致；此处设为 4。
KEEPALIVE_GRACE = 4


# stall_timeout：stall超时；封装模型协议适配中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def stall_timeout(agent: Any) -> float:
    """Seconds a stream may carry keep-alives without any part of the reply."""
    # 将 由 response_timeout(agent) * KEEPALIVE_GRACE 计算得到的值 返回给调用方；本函数到此结束。
    return response_timeout(agent) * KEEPALIVE_GRACE


# image_mime：图片媒体类型；此处设为 imagefiles.image_mime。
image_mime = imagefiles.image_mime


# _data_url：数据URL；封装模型协议适配中的这一处理环节。
# 参数 url：目标 URL。
def _data_url(url: str) -> tuple[str, str] | None:
    """(media type, base64 data) from a data: URL."""
    # 分支条件：调用 url.startswith（'data:'） 得到的结果 不成立 或 文本 ';base64,' 不属于 url。
    if not url.startswith("data:") or ";base64," not in url:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # head：保留的头部；此处设为 按分隔符拆分文本：url[5:]（文本 ';base64,', 1）。
    # data：本次读写的数据；此处设为 按分隔符拆分文本：url[5:]（文本 ';base64,', 1）。
    head, data = url[5:].split(";base64,", 1)
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return head, data


# _text：文本；封装模型协议适配中的这一处理环节。
# 参数 parts：拆分后的内容片段。
def _text(parts: Any) -> str:
    # 分支条件：调用 isinstance（parts, str） 得到的结果。
    if isinstance(parts, str):
        # 将 parts 返回给调用方；本函数到此结束。
        return parts
    # 将 拼接片段：''（遍历并筛选后生成 p.get('text', '')） 返回给调用方；本函数到此结束。
    # 推导式变量 p：从 parts or [] 逐项取得；仅在本推导式中使用。
    return "".join(p.get("text", "") for p in parts or [] if isinstance(p, dict) and p.get("type") in ("text", "output_text"))


# IMAGE_REMOVED：图片removed常量，集中定义以保持各处使用一致；此处设为 文本 '[harness] an attached image was remove…。
IMAGE_REMOVED = "[harness] an attached image was removed because the API rejected it as invalid image data]"


# ----------------------------------------------------------------------------------------------------------------- #
# Responses：Responses 协议适配器：保留原生 input 条目并统一请求与响应接口。
class Responses:
    """OpenAI Responses API (also the ChatGPT sign-in route). The transcript is the `input` item list."""

    # name：当前名称；此处设为 RESPONSES。
    name = RESPONSES
    # api_base：模型服务地址；此处设为 文本 'https://api.openai.com/v1'。
    api_base = "https://api.openai.com/v1"
    # api_key_env：API键环境；此处设为 文本 'OPENAI_API_KEY'。
    api_key_env = "OPENAI_API_KEY"
    # image_part：图片片段；此处设为 文本 'an input_image part'。
    image_part = "an input_image part"

    # user：用户；封装模型协议适配中的这一处理环节。
    # 参数 parts：拆分后的内容片段。
    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "message", "role": "user", "content": parts}

    # note：说明；封装模型协议适配中的这一处理环节。
    # 参数 text：当前文本。
    def note(self, text: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]}

    # add_note：加入说明；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 text：当前文本。
    def add_note(self, agent: Any, text: str) -> None:
        # agent.items.append：追加到集合，留给后续步骤处理。
        agent.items.append(self.note(text))

    # pair_calls：为未完成调用补上结果，恢复 API 要求的消息配对结构。
    # 参数 items：待处理条目列表。
    # 参数 text：当前文本。
    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Each output goes after the run of calls and outputs its call belongs to."""
        # have：have；此处设为 遍历并筛选后生成 it.get('call_id')。
        # 推导式变量 it：从 items 逐项取得；仅在本推导式中使用。
        have = {it.get("call_id") for it in items if it.get("type") == "function_call_output"}
        # out：逐步构建的输出；此处设为 空列表。
        out: list[dict[str, Any]] = []
        # pending：尚待处理的内容；此处设为 空列表。
        pending: list[Any] = []
        # added：新加入的内容；此处设为 0。
        added = 0
        # 遍历 由 items + [{}] 计算得到的值；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items + [{}]:
            # 分支条件：pending 且 从 it 读取键 'type'，缺失时得到 None 不属于 包含 2 项的元组。
            if pending and it.get("type") not in ("function_call", "function_call_output"):
                # 更新 out：out += [{'type': 'function_call_output', 'call_id': c, 'outpu…；在原有值上应用本次变化。
                # 推导式变量 c：从 pending 逐项取得；仅在本推导式中使用。
                out += [{"type": "function_call_output", "call_id": c, "output": text} for c in pending]
                # 更新 added：added += len(pending)；在原有值上应用本次变化。
                added += len(pending)
                # 更新 pending，采用 空列表。
                pending = []
            # 分支条件：it。
            if it:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(it)
            # 分支条件：从 it 读取键 'type'，缺失时得到 None 等于 文本 'function_call' 且 从 it 读取键 'call_id'，缺失时得到 None 不属于 have。
            if it.get("type") == "function_call" and it.get("call_id") not in have:
                # pending.append：追加到集合，留给后续步骤处理。
                pending.append(it.get("call_id"))
        # 更新 items[:]，写入 out。
        items[:] = out
        # 将 added 返回给调用方；本函数到此结束。
        return added

    # tool_result：用调用标识包装工具结果，使模型能把输出与先前调用关联。
    # 参数 call_id：关联工具请求与结果的唯一标识。
    # 参数 output：输出内容。
    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "function_call_output", "call_id": call_id, "output": output}

    # digest：把服务商响应拆为新增历史、工具调用和回复文字，让主循环不依赖协议细节。
    # 参数 resp：服务端响应对象。
    # 参数 keep_reasoning：保留推理。
    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        # kept：保留下来的条目；此处设为 空列表。
        kept: list[dict[str, Any]] = []
        # text：当前文本；此处设为 文本 ''。
        text = ""
        # 遍历 从 resp 读取键 文本 'output'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in resp.get("output") or []:
            # t：当前文本片段或时间值；此处设为 从 it 读取键 文本 'type'，缺失时得到 None。
            t = it.get("type")
            # 分支条件：t 等于 文本 'reasoning'。
            if t == "reasoning":
                # 分支条件：keep_reasoning 且 从 it 读取键 文本 'encrypted_content'，缺失时得到 None。
                if keep_reasoning and it.get("encrypted_content"):
                    # kept.append：追加到集合，留给后续步骤处理。
                    # 推导式变量 k：从 ('type', 'id', 'summary', 'encrypted_content', 'conten… 逐项取得；仅在本推导式中使用。
                    kept.append({k: it[k] for k in ("type", "id", "summary", "encrypted_content", "content") if k in it})
            # 分支条件：t 等于 文本 'message' 且 从 it 读取键 'role'，缺失时得到 None 等于 文本 'user'。
            elif t == "message" and it.get("role") == "user":     # steered in mid-turn: the person's words
                # kept.append：追加到集合，留给后续步骤处理。
                kept.append(it)
            # 分支条件：t 等于 文本 'message'。
            elif t == "message":
                # kept.append：追加到集合，留给后续步骤处理。
                kept.append({"type": "message", "role": it.get("role", "assistant"), "id": it.get("id"),
                             "content": it.get("content", [])})
                # 更新 text：text += _text(it.get('content'))；在原有值上应用本次变化。
                text += _text(it.get("content"))
            # 分支条件：t 等于 文本 'function_call'。
            elif t == "function_call":
                # kept.append：追加到集合，留给后续步骤处理。
                # 推导式变量 k：从 ('type', 'id', 'call_id', 'name', 'arguments') 逐项取得；仅在本推导式中使用。
                kept.append({k: it[k] for k in ("type", "id", "call_id", "name", "arguments") if k in it})
            else:
                # kept.append：追加到集合，留给后续步骤处理。
                kept.append(it)
        # calls：本次工具调用集合；此处设为 遍历并筛选后生成 {'call_id': it.get('call_id'), 'name': it.get('…。
        # 推导式变量 it：从 resp.get('output') or [] 逐项取得；仅在本推导式中使用。
        calls = [{"call_id": it.get("call_id"), "name": it.get("name"), "arguments": it.get("arguments") or "{}"}
                 for it in resp.get("output") or [] if it.get("type") == "function_call"]
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return kept, calls, text

    # open_calls：找出没有对应结果的工具调用，用于中断恢复。
    # 参数 items：待处理条目列表。
    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        # answered：已响应；此处设为 遍历并筛选后生成 i.get('call_id')。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        answered = {i.get("call_id") for i in items if i.get("type") == "function_call_output"}
        # 将 遍历并筛选后生成 i.get('call_id') 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        return [i.get("call_id") for i in items if i.get("type") == "function_call" and i.get("call_id") not in answered]

    # strip_images：移除被拒绝的图片输入，防止同一坏图片导致后续请求持续失败。
    # 参数 items：待处理条目列表。
    def strip_images(self, items: list[dict[str, Any]]) -> int:
        # removed：被移除的条目或数量；此处设为 0。
        removed = 0
        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items:
            # content：消息或文件内容；此处设为 从 it 读取键 文本 'content'，缺失时得到 None。
            content = it.get("content")
            # 分支条件：调用 isinstance（content, list） 得到的结果 不成立。
            if not isinstance(content, list):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # kept：保留下来的条目；此处设为 空列表。
            kept: list[dict[str, Any]] = []
            # 遍历 content；逐项处理以保留条目之间的对应关系。
            # 循环变量 part：当前内容片段。
            for part in content:
                # 分支条件：调用 isinstance（part, dict） 得到的结果 且 从 part 读取键 'type'，缺失时得到 None 等于 文本 'input_image'。
                if isinstance(part, dict) and part.get("type") == "input_image":
                    # 更新 removed：removed += 1；在原有值上应用本次变化。
                    removed += 1
                    # kept.append：追加到集合，留给后续步骤处理。
                    kept.append({"type": "input_text", "text": IMAGE_REMOVED})
                else:
                    # kept.append：追加到集合，留给后续步骤处理。
                    kept.append(part)
            # 更新 it['content']，写入 kept。
            it["content"] = kept
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # strip_reasoning：移除 API 拒绝的历史推理块，让切换模型后的会话有机会继续。
    # 参数 items：待处理条目列表。
    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        # kept：保留下来的条目；此处设为 遍历并筛选后生成 it。
        # 推导式变量 it：从 items 逐项取得；仅在本推导式中使用。
        kept = [it for it in items if it.get("type") != "reasoning"]
        # removed：被移除的条目或数量；此处设为 由 len(items) - len(kept) 计算得到的值。
        removed = len(items) - len(kept)
        # 更新 items[:]，写入 kept。
        items[:] = kept
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # Output items go back without their IDs: with store=false nothing refers to them, and an
    # upstream that pools connections rejects an ID minted on another connection
    # ("input item ID does not belong to this connection", 2 of 6 replays of one request, 0 of 6 without IDs).
    # UNSENT_ID：unsentid常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
    UNSENT_ID = ("message", "reasoning", "function_call")

    # sendable：sendable；封装模型协议适配中的这一处理环节。
    # 参数 items：待处理条目列表。
    @staticmethod
    def sendable(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What of the transcript can go out. With store=false a reasoning item verifies only by its encrypted content,
        so one without it (cut off, or written by hand) would fail every later request; it stays in the transcript."""
        # 将 遍历并筛选后生成 it 返回给调用方；本函数到此结束。
        # 推导式变量 it：从 items 逐项取得；仅在本推导式中使用。
        return [it for it in items if not (isinstance(it, dict) and it.get("type") == "reasoning"
                                           and not it.get("encrypted_content"))]

    # body：正文；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 plan：plan。
    def body(self, agent: Any, plan: bool) -> dict[str, Any]:
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # items：待处理条目列表；此处设为 遍历并筛选后生成 {k: v for k, v in it.items() if k != 'id'} if i…。
        # 推导式变量 k：从 it.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 it.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 it：从 self.sendable(imagefiles.outgoing(agent, self.name)) 逐项取得；仅在本推导式中使用。
        items = [{k: v for k, v in it.items() if k != "id"} if it.get("type") in self.UNSENT_ID and "id" in it else it
                 for it in self.sendable(imagefiles.outgoing(agent, self.name))]
        # effort：推理强度；此处设为 从 cfg 读取键 文本 'reasoning_effort'，缺失时得到 None 或 文本 'medium'。
        effort = cfg.get("reasoning_effort") or "medium"
        # body：请求、响应或文档正文；此处设为 按字段组织的字典。
        body: dict[str, Any] = {
            "model": deployment(cfg["model"], cfg.get("accounts")), "instructions": agent.prompt, "input": items, "tools": agent.tools,
            "parallel_tool_calls": bool(cfg.get("parallel_tool_calls", True)),
            "reasoning": {"effort": effort},
            "store": False, "include": ["reasoning.encrypted_content"],
            "stream": bool(cfg.get("stream", True)) or plan,       # a ChatGPT sign-in requires streaming
        }
        # 分支条件：从 cfg 读取键 文本 'service_tier'，缺失时得到 None 不是同一对象 空值 None。
        if cfg.get("service_tier") is not None:
            # 更新 body['service_tier']，写入 cfg 中 文本 'service_tier' 对应的部分。
            body["service_tier"] = cfg["service_tier"]
        # 分支条件：从 cfg 读取键 文本 'reasoning_summary'，缺失时得到 None。
        if cfg.get("reasoning_summary"):
            # 更新 body['reasoning']['summary']，写入 cfg 中 文本 'reasoning_summary' 对应的部分。
            body["reasoning"]["summary"] = cfg["reasoning_summary"]
        # 分支条件：从 cfg 读取键 文本 'prompt_cache_key'，缺失时用 真值 True。
        if cfg.get("prompt_cache_key", True):
            # 更新 body['prompt_cache_key']，写入 agent.meta 中 文本 'session_id' 对应的部分。
            body["prompt_cache_key"] = agent.meta["session_id"]
        # 分支条件：从 cfg 读取键 文本 'max_output_tokens'，缺失时得到 None 且 plan 不成立。
        if cfg.get("max_output_tokens") and not plan:            # rejected with a ChatGPT sign-in
            # 更新 body['max_output_tokens']，写入 转换成整数（cfg 中 文本 'max_output_tokens' 对应的部分）。
            body["max_output_tokens"] = int(cfg["max_output_tokens"])
        # 将 body 返回给调用方；本函数到此结束。
        return body

    # send：按当前协议发送模型请求，并归一化响应与用量。
    # 参数 agent：当前 Agent 实例。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：条目或事件类型。
    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # body：请求、响应或文档正文；此处设为 调用 self.body（agent, kind 等于 文本 'chatgpt'） 得到的结果。
        body = self.body(agent, kind == "chatgpt")
        # headers：HTTP 请求或响应头；此处设为 按字段组织的字典。
        headers = {"Content-Type": "application/json"}
        # 分支条件：token。
        if token:
            # 更新 headers['Authorization']，写入 按变量插值得到的文本。
            headers["Authorization"] = f"Bearer {token}"
        # 分支条件：从 cfg 读取键 文本 'prompt_cache_key'，缺失时用 真值 True。
        if cfg.get("prompt_cache_key", True):
            # Session affinity. Without this header the ChatGPT sign-in route sent each call to a different cache:
            # 0 of 4 calls hit it on a 8K-token prefix; with it, 98% of the prefix was cached (2026-10-11).
            # 更新 headers['session_id']，写入 转换成文本（调用 uuid.UUID（agent.meta 中 'session_id' 对应的部分） 得…）。
            headers["session_id"] = str(uuid.UUID(agent.meta["session_id"]))
        # url：目标 URL；此处设为 由 str(cfg['api_base']).rstrip('/') + '/responses' 计算得到的值。
        url = str(cfg["api_base"]).rstrip("/") + "/responses"
        # agent.sending：执行sending，传入 body, 文本 'input'。
        agent.sending(body, "input")
        # 分支条件：调用 self.steerable（agent） 得到的结果。
        if self.steerable(agent):
            # ws：ws；此处设为 调用 _wsclient 得到的结果。
            ws = _wsclient()
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 调用 self.send_ws（agent, url） 得到的结果 返回给调用方；本函数到此结束。
                return self.send_ws(agent, url, headers, body)
            # 捕获 ws.HandshakeError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ws.HandshakeError as exc:
                # 分支条件：exc.status 属于 包含 2 项的元组 或 exc.status 不小于 500。
                if exc.status in (401, 429) or exc.status >= 500:
                    # 抛出 调用 HTTPStatusError（exc.status, exc.body） 得到的结果，让上层按错误路径处理。
                    raise HTTPStatusError(exc.status, exc.body, _retry_after(exc.headers)) from None
                # agent.fallback_http：执行备用HTTP，传入 按变量插值得到的文本。
                agent.fallback_http(f"WebSocket mode refused (HTTP {exc.status}).")
            # 捕获 (ws.Closed, OSError, TimeoutError)，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except (ws.Closed, OSError, TimeoutError) as exc:
                # agent._check_cancel：在继续昂贵操作前响应用户取消。
                agent._check_cancel()
                # Corporate proxies or firewalls often block WebSocket upgrades or direct TCP; fall back to HTTP SSE.
                # agent.fallback_http：执行备用HTTP，传入 按变量插值得到的文本。
                agent.fallback_http(f"WebSocket connection failed ({exc}).")
        # 更新 agent._last_transport，写入 文本 'http'。
        agent._last_transport = "http"
        # 更新 agent._response_started，写入 假值 False。
        agent._response_started = False
        # out：逐步构建的输出；此处设为 调用 _post（agent, url） 得到的结果。
        # 回调参数 resp：服务端响应对象；调用匿名函数时才传入。
        out = _post(agent, url, headers, body, lambda resp: read_stream(resp, agent._on_stream))
        # read_stream returns only a completed or incomplete response; a service that ignored "stream" (or a JSON
        # route) answers with one object, which must be one too.
        # 将 调用 check_json_reply（out, 延后调用的匿名函数） 得到的结果 返回给调用方；本函数到此结束。
        # 回调参数 d：当前目录或记录；调用匿名函数时才传入。
        return check_json_reply(out, lambda d: d.get("status") in ("completed", "incomplete")
                                and isinstance(d.get("output", []), list))


    # steerable：steerable；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    def steerable(self, agent: Any) -> bool:
        """Whether this call goes over the WebSocket mode, where a message typed while the model works steers the
        running response (`response.steer`) instead of waiting for the next call. Only for an interface someone types
        into, and by default only where it exists: the GPT-6 family at OpenAI itself. `mid_turn_steering`: "auto",
        true or false."""
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # setting：设置项；此处设为 从 cfg 读取键 文本 'mid_turn_steering'，缺失时用 文本 'auto'。
        setting = cfg.get("mid_turn_steering", "auto")
        # 分支条件：setting 属于 包含 2 项的元组 或 调用 getattr（agent, 'steerable'） 得到的结果 不成立 或 调用 getattr（agent, 文本 '_ws_off'） 得…。
        if setting in (False, "off") or not getattr(agent, "steerable", False) or getattr(agent, "_ws_off", False):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 分支条件：setting 属于 包含 2 项的元组。
        if setting in (True, "on"):
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # host：目标主机名；此处设为 urllib.parse.urlparse(str(cfg.get('api_base') or '')).hostname。
        host = urllib.parse.urlparse(str(cfg.get("api_base") or "")).hostname
        # slug：规范化名称；此处设为 转成小写便于比较：str(cfg.get('model') or '').split('/')[-1]。
        slug = str(cfg.get("model") or "").split("/")[-1].lower()
        # 将 host 等于 文本 'api.openai.com' 且 转换成真假值（从起始位置尝试正则匹配：re（'gpt-(?:[6-9]|\\d{2,})(?:[.\\-]|…） 返回给调用方；本函数到此结束。
        return host == "api.openai.com" and bool(re.match(r"gpt-(?:[6-9]|\d{2,})(?:[.\-]|$)", slug))

    # send_ws：发送ws；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 url：目标 URL。
    # 参数 headers：HTTP 请求或响应头。
    # 参数 body：请求、响应或文档正文。
    def send_ws(self, agent: Any, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        """One model call over a WebSocket, steerable while it runs. A message the person sends meanwhile goes out as
        `response.steer`; once accepted, the service ends the response at its current item and continues in a new
        one that has the message. The responses of such a chain come back as one: their output items in order, with
        each steered message as a user message where it went in (`_steered` lists them, so the agent takes them out
        of its inbox), and the last one's status and usage (the earlier ones are counted here). A response that ends
        in a tool call is not continued by the service: what was steered at it stays in the inbox for the next call."""
        # ws_mod：wsmod；此处设为 调用 _wsclient 得到的结果。
        ws_mod = _wsclient()
        # 进入受管理区域：调用 _SocketTracker（agent） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
        with _SocketTracker(agent) as tracker:
            # 更新 agent._last_transport，写入 文本 'websocket'。
            agent._last_transport = "websocket"
            # ws：ws；此处设为 调用 ws_mod.WebSocket（按 调用 url.startswith（'http'） 得到的结果 选择两个候选值之一, he…） 得到的结果。
            ws = ws_mod.WebSocket("ws" + url[len("http"):] if url.startswith("http") else url, headers,
                                  timeout=response_timeout(agent), on_socket=tracker.track)
            # 更新 agent._response_started，写入 真值 True。
            agent._response_started = True
            # request：请求数据；此处设为 遍历并筛选后生成 v。
            # 推导式变量 k：从 body.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 body.items() 逐项取得；仅在本推导式中使用。
            request = {k: v for k, v in body.items() if k not in ("stream", "background")}
            # 更新 request['type']，写入 文本 'response.create'。
            request["type"] = "response.create"
            # lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
            lock = threading.Lock()
            # state：当前状态；此处设为 按字段组织的字典。
            state: dict[str, Any] = {"current": None, "pending": [], "accepted": [], "early": [], "open": True}

            # send_steer：发送steer；封装模型协议适配中的这一处理环节。
            # 参数 text：当前文本。
            def send_steer(text: str) -> bool:        # with the lock held
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # ws.send_json：执行发送JSON，传入 按字段组织的字典。
                    ws.send_json({"type": "response.steer", "previous_response_id": state["current"], "input": text})
                # 捕获 Exception，在此执行对应的处理策略。
                except Exception:  # noqa: BLE001  -- not steered: it waits in the inbox for the next call
                    # 将 假值 False 返回给调用方；本函数到此结束。
                    return False
                # state['pending'].append：追加到集合，留给后续步骤处理。
                state["pending"].append(text)
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True

            # steer：steer；封装模型协议适配中的这一处理环节。
            # 参数 text：当前文本。
            def steer(text: str) -> bool:
                # 进入受管理区域：lock；退出时由上下文管理器收尾。
                with lock:
                    # 分支条件：state 中 文本 'open' 对应的部分 不成立。
                    if not state["open"]:
                        # 将 假值 False 返回给调用方；本函数到此结束。
                        return False
                    # 分支条件：state 中 文本 'current' 对应的部分 是同一对象 空值 None。
                    if state["current"] is None:      # before the response has an id: sent as soon as it has one
                        # state['early'].append：追加到集合，留给后续步骤处理。
                        state["early"].append(text)
                        # 将 真值 True 返回给调用方；本函数到此结束。
                        return True
                    # 将 调用 send_steer（text） 得到的结果 返回给调用方；本函数到此结束。
                    return send_steer(text)

            # output：输出内容；此处设为 空列表。
            output: list[dict[str, Any]] = []
            # consumed：consumed；此处设为 空列表。
            consumed: list[str] = []
            # items：待处理条目列表；此处设为 空列表。
            items: list[tuple[int, dict[str, Any]]] = []
            # last：最后一项或上次状态；此处设为 空值 None。
            last: dict[str, Any] | None = None
            # streaming：流式状态；此处设为 真值 True。
            streaming = True                                  # a response of the chain is under way
            # 更新 agent._resp，写入 ws。
            agent._resp = ws
            # watch：监视器；此处设为 调用 _StallWatch（tracker, 调用 stall_timeout（agent） 得到的结果） 得到的结果。
            watch = _StallWatch(tracker, stall_timeout(agent))     # recv_json answers pings without returning
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 agent._steer，写入 steer。
                agent._steer = steer                          # before the request: a message typed at once is not lost
                # ws.send_json：执行发送JSON，传入 request。
                ws.send_json(request)
                # watch.start：启动后台操作。
                watch.start()
                # 循环条件：真值 True；退出由条件变化、break 或返回控制。
                while True:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # d：当前目录或记录；此处设为 调用 ws.recv_json 得到的结果。
                        d = ws.recv_json()
                    # 捕获 (ws_mod.Closed, OSError)，在此执行对应的处理策略。
                    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                    except (ws_mod.Closed, OSError) as exc:
                        # 分支条件：watch.fired。
                        if watch.fired:       # like a silent socket: a retry here, not the fallback to HTTP
                            # 抛出 调用 StreamInterrupted（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                            raise StreamInterrupted(f"the WebSocket stalled: {watch.error()}") from None
                        # 抛出 调用 StreamInterrupted（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                        raise StreamInterrupted(f"the WebSocket closed before the response finished ({exc})") from None
                    # watch.data：执行数据，传入 。
                    watch.data()
                    # 分支条件：调用 isinstance（d, dict） 得到的结果 不成立。
                    if not isinstance(d, dict):
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
                    # kind：条目或事件类型；此处设为 转换成文本（从 d 读取键 'type'，缺失时得到 None 或 文本 ''）。
                    kind = str(d.get("type") or "")
                    # ended：结束状态；此处设为 假值 False。
                    ended = False
                    # 分支条件：kind 等于 文本 'response.steer.accepted'。
                    if kind == "response.steer.accepted":
                        # 进入受管理区域：lock；退出时由上下文管理器收尾。
                        with lock:
                            # 分支条件：state 中 文本 'pending' 对应的部分。
                            if state["pending"]:
                                # state['accepted'].append：追加到集合，留给后续步骤处理。
                                state["accepted"].append(state["pending"].pop(0))
                    # 分支条件：kind 等于 文本 'response.steer.failed'。
                    elif kind == "response.steer.failed":
                        # 进入受管理区域：lock；退出时由上下文管理器收尾。
                        with lock:
                            # 分支条件：state 中 文本 'pending' 对应的部分。
                            if state["pending"]:
                                # state['pending'].pop：取出并移除已处理的成员。
                                state["pending"].pop(0)
                    else:
                        # 分支条件：kind 等于 文本 'response.created'。
                        if kind == "response.created":
                            # 进入受管理区域：lock；退出时由上下文管理器收尾。
                            with lock:
                                # 分支条件：state 中 文本 'current' 对应的部分 不是同一对象 空值 None。
                                if state["current"] is not None:      # a continuation: it carries what was steered in
                                    # output.extend：批量合并到集合，保留原有顺序。
                                    # 推导式变量 t：从 state['accepted'] 逐项取得；仅在本推导式中使用。
                                    output.extend(self.user([{"type": "input_text", "text": t}])
                                                  for t in state["accepted"])
                                    # consumed.extend：批量合并到集合，保留原有顺序。
                                    consumed.extend(state["accepted"])
                                    # 更新 state['accepted']，写入 空列表。
                                    state["accepted"] = []
                                # 更新 state['current']，写入 从 d.get('response') or {} 读取键 文本 'id'，缺失时得到 None。
                                state["current"] = (d.get("response") or {}).get("id")
                                # early：early；此处设为 state 中 文本 'early' 对应的部分。
                                early, state["early"] = state["early"], []
                                # 遍历 early；逐项处理以保留条目之间的对应关系。
                                # 循环变量 text：当前文本。
                                for text in early:
                                    # send_steer：执行发送steer，传入 text。
                                    send_steer(text)
                            # 更新 items, streaming，采用 包含 2 项的元组。
                            items, streaming = [], True
                        # agent._on_stream：执行响应流式数据，传入 kind, d。
                        agent._on_stream(kind, d)
                        # 分支条件：kind 等于 文本 'response.output_item.done' 且 调用 isinstance（从 d 读取键 'item'，缺失时得到 None, dict）
                        # 得到的结果。
                        if kind == "response.output_item.done" and isinstance(d.get("item"), dict):
                            # items.append：追加到集合，留给后续步骤处理。
                            items.append((int(d.get("output_index", len(items))), d["item"]))
                        # 分支条件：kind 属于 包含 2 项的元组。
                        elif kind in ("response.completed", "response.incomplete"):
                            # final：最终值；此处设为 构造字典副本或新字典（从 d 读取键 'response'，缺失时得到 None 或 空字典）。
                            final = dict(d.get("response") or {})
                            # 分支条件：items。
                            if items:
                                # 更新 final['output']，写入 遍历并筛选后生成 it。
                                # 推导式变量 _：从 sorted(items, key=lambda p: p[0]) 逐项取得；仅在本推导式中使用。
                                # 推导式变量 it：从 sorted(items, key=lambda p: p[0]) 逐项取得；仅在本推导式中使用。
                                # 回调参数 p：当前路径或处理对象；调用匿名函数时才传入。
                                final["output"] = [it for _, it in sorted(items, key=lambda p: p[0])]
                            # output.extend：批量合并到集合，保留原有顺序。
                            output.extend(final.get("output") or [])
                            # 分支条件：last 不是同一对象 空值 None。
                            if last is not None:
                                # agent.account：累计请求用量与费用，供预算检查和界面展示。
                                agent.account(last)               # an earlier response of the chain
                            # 更新 last, streaming，采用 包含 2 项的元组。
                            last, streaming = final, False
                            # 更新 ended，采用 真值 True。
                            ended = True
                        # 分支条件：kind 等于 文本 'response.failed'。
                        elif kind == "response.failed":
                            # err：错误信息；此处设为 从 d.get('response') or {} 读取键 文本 'error'，缺失时得到 None 或 空字典。
                            err = (d.get("response") or {}).get("error") or {}
                            # 抛出 调用 StreamFailure（从 err 读取键 文本 'code'，缺失时得到 None, 序列化为 JSON 文本：js…） 得到的结果，让上层按错误路径处理。
                            raise StreamFailure(err.get("code"), json.dumps({"error": err}))
                        # 分支条件：kind 等于 文本 'error'。
                        elif kind == "error":
                            # 抛出 调用 StreamFailure（从 d 读取键 'code'，缺失时得到 None 或 从 d.get('error') or…） 得到的结果，让上层按错误路径处理。
                            raise StreamFailure(d.get("code") or (d.get("error") or {}).get("code"), json.dumps(d))
                    # 分支条件：streaming 不成立 且 （ended 或 调用 kind.startswith（'response.steer.'） 得到的结果）。
                    if not streaming and (ended or kind.startswith("response.steer.")):
                        # 进入受管理区域：lock；退出时由上下文管理器收尾。
                        with lock:
                            # calls：本次工具调用集合；此处设为 调用 any（遍历并筛选后生成 it.get('type') == 'function_call'） 得到的结果。
                            # 推导式变量 it：从 last.get('output') or [] 逐项取得；仅在本推导式中使用。
                            calls = any(it.get("type") == "function_call" for it in last.get("output") or [])
                            # 分支条件：calls 或 state['pending'] 或 state['accepted'] 不成立。
                            if calls or not (state["pending"] or state["accepted"]):
                                # 更新 (state['current'], state['open'])，写入 包含 2 项的元组。
                                state["current"], state["open"] = None, False   # what is left waits in the inbox
                                # 结束当前循环，转到循环后面的处理。
                                break
                            # else a steer is still to be answered, or its continuation is still to come
            finally:
                # watch.stop：执行停止，传入 。
                watch.stop()
                # 进入受管理区域：lock；退出时由上下文管理器收尾。
                with lock:
                    # 更新 state['open']，写入 假值 False。
                    state["open"] = False
                # 更新 agent._steer，写入 空值 None。
                agent._steer = None
                # 更新 agent._resp，写入 空值 None。
                agent._resp = None
                # ws.close：关闭资源，释放连接或文件句柄。
                ws.close()
        # result：处理结果；此处设为 构造字典副本或新字典（last 或 空字典）。
        result = dict(last or {})
        # 更新 result['output']，写入 output。
        result["output"] = output
        # 更新 result['_steered']，写入 consumed。
        result["_steered"] = consumed
        # 将 result 返回给调用方；本函数到此结束。
        return result


# _wsclient：wsclient；封装模型协议适配中的这一处理环节。
def _wsclient() -> Any:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
        from . import wsclient
    # 捕获 ImportError，在此执行对应的处理策略。
    except ImportError:                  # the runtime run as a script: its own directory holds the siblings
        # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
        import wsclient  # type: ignore[no-redef]
    # 将 wsclient 返回给调用方；本函数到此结束。
    return wsclient


# _abort_socket：中断套接字；封装模型协议适配中的这一处理环节。
# 参数 sock：网络套接字。
def _abort_socket(sock: Any) -> None:
    """Wake a thread blocked in connect/handshake/recv without waiting for a socket timeout."""
    # 分支条件：sock 是同一对象 空值 None。
    if sock is None:
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # sock.shutdown：执行关闭服务，传入 socket.SHUT_RDWR。
        sock.shutdown(socket.SHUT_RDWR)
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # sock.close：关闭资源，释放连接或文件句柄。
            sock.close()
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass


# _SocketTracker：集中管理SocketTracker相关状态与操作。
class _SocketTracker:
    """Tracks live sockets of one in-flight call so cancel() cuts it even before response headers arrive."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 agent：当前 Agent 实例。
    def __init__(self, agent: Any) -> None:
        # self.agent：当前 Agent 实例；此处设为 agent。
        self.agent = agent
        # self._lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self._lock = threading.Lock()
        # self._socks：socks；此处设为 空列表。
        self._socks: list[Any] = []
        # self._aborted：已中断；此处设为 假值 False。
        self._aborted = False

    # track：跟踪；封装模型协议适配中的这一处理环节。
    # 参数 sock：网络套接字。
    def track(self, sock: Any) -> Any:
        # 分支条件：sock 是同一对象 空值 None。
        if sock is None:
            # 将 sock 返回给调用方；本函数到此结束。
            return sock
        # 进入受管理区域：self._lock；退出时由上下文管理器收尾。
        with self._lock:
            # 分支条件：self._aborted 或 （调用 hasattr（self.agent, '_cancel'） 得到的结果 且 调用 self.agent._cancel.is_set 得到的结果）。
            if self._aborted or (hasattr(self.agent, "_cancel") and self.agent._cancel.is_set()):
                # _abort_socket：执行中断套接字，传入 sock。
                _abort_socket(sock)
                # 抛出 调用 OSError（文本 'cancelled'） 得到的结果，让上层按错误路径处理。
                raise OSError("cancelled")
            # self._socks.append：追加到集合，留给后续步骤处理。
            self._socks.append(sock)
        # 将 sock 返回给调用方；本函数到此结束。
        return sock

    # abort：中断；封装模型协议适配中的这一处理环节。
    def abort(self) -> None:
        # 进入受管理区域：self._lock；退出时由上下文管理器收尾。
        with self._lock:
            # self._aborted：已中断；此处设为 真值 True。
            self._aborted = True
            # live：存活状态；此处设为 构造列表（self._socks）。
            live = list(self._socks)
        # 遍历 live；逐项处理以保留条目之间的对应关系。
        # 循环变量 sock：网络套接字。
        for sock in live:
            # _abort_socket：执行中断套接字，传入 sock。
            _abort_socket(sock)

    # __enter__：进入 with 代码块时准备资源。
    def __enter__(self) -> _SocketTracker:
        # setter：setter；此处设为 调用 getattr（self.agent, 文本 '_set_abort'） 得到的结果。
        setter = getattr(self.agent, "_set_abort", None)
        # 分支条件：setter 不是同一对象 空值 None。
        if setter is not None:
            # setter：执行setter，传入 self.abort。
            setter(self.abort)
        # 将 self 返回给调用方；本函数到此结束。
        return self

    # __exit__：离开 with 代码块时释放资源，即使中途抛出异常也会执行。
    # 参数 _：内部辅助操作。
    def __exit__(self, *_: Any) -> None:
        # setter：setter；此处设为 调用 getattr（self.agent, 文本 '_set_abort'） 得到的结果。
        setter = getattr(self.agent, "_set_abort", None)
        # 分支条件：setter 不是同一对象 空值 None。
        if setter is not None:
            # setter：执行setter，传入 空值 None。
            setter(None)


# _KEEPALIVE_DATA：保活数据常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（b'data:\\s*\\{\\s*"type"\\s*:\\s*"(?:ping|keepa…） 得到的结果。
_KEEPALIVE_DATA = re.compile(rb'data:\s*\{\s*"type"\s*:\s*"(?:ping|keepalive)"')


# _StallWatch：集中管理StallWatch相关状态与操作。
class _StallWatch:
    """The idle limit of a stream, counted in reply data rather than in bytes.

    The socket timeout is reset by anything that arrives, and a service (or a proxy in front of it) that has stopped
    producing a reply can go on sending keep-alives for hours: SSE comments, ping events, WebSocket pings. The call
    then neither fails nor is retried, and the session waits until the person stops it. data() is called for what
    belongs to the reply; once none has come for *limit* seconds (stall_timeout) the call's sockets are cut, and
    what the blocked read then reports becomes the timeout a silent connection would have raised."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
    # 参数 limit：本次操作上限。
    def __init__(self, tracker: _SocketTracker, limit: float) -> None:
        # self._tracker：跟踪活动套接字或请求的对象，供取消操作使用；此处设为 tracker。
        # self._limit：本次操作上限；此处设为 limit。
        self._tracker, self._limit = tracker, limit
        # self._seen：已经遇到的标识集合；此处设为 读取不受系统校时影响的计时值：time。
        self._seen = time.monotonic()
        # self._lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self._lock = threading.Lock()
        # self._done：是否完成或已完成对象；此处设为 创建跨线程信号：threading。
        self._done = threading.Event()
        # self.fired：fired；此处设为 假值 False。
        self.fired = False

    # data：数据；封装模型协议适配中的这一处理环节。
    def data(self) -> None:
        # self._seen：已经遇到的标识集合；此处设为 读取不受系统校时影响的计时值：time。
        self._seen = time.monotonic()

    # lines：行；封装模型协议适配中的这一处理环节。
    # 参数 lines：文本行集合。
    def lines(self, lines: Any) -> Iterator[bytes]:
        """The lines of an SSE body, counting as data the `data:` lines of everything but a ping or keepalive event."""
        # 遍历 lines；逐项处理以保留条目之间的对应关系。
        # 循环变量 raw：尚未解析或规范化的原始输入。
        for raw in lines:
            # 分支条件：调用 raw.startswith（b'data:'） 得到的结果 且 从起始位置尝试正则匹配：_KEEPALIVE_DATA（raw） 不成立。
            if raw.startswith(b"data:") and not _KEEPALIVE_DATA.match(raw):
                # self.data：执行数据，传入 。
                self.data()
            # 逐项产出 raw，由调用方按需消费。
            yield raw
        # self.ended：执行结束状态，传入 。
        self.ended()

    # ended：结束状态；封装模型协议适配中的这一处理环节。
    def ended(self) -> None:
        """The stream ended without an error: a socket cut here can read as a clean end of the body."""
        # 分支条件：self.fired。
        if self.fired:
            # 抛出 调用 self.error 得到的结果，让上层按错误路径处理。
            raise self.error()

    # error：错误；封装模型协议适配中的这一处理环节。
    def error(self) -> StreamStalled:
        # 将 调用 StreamStalled（按变量插值得到的文本） 得到的结果 返回给调用方；本函数到此结束。
        return StreamStalled(f"only keep-alives and no reply data for {self._limit:g} s")

    # _run：运行；封装模型协议适配中的这一处理环节。
    def _run(self) -> None:
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # left：左侧内容或剩余量；此处设为 由 self._seen + self._limit - time.monotonic() 计算得到的值。
            left = self._seen + self._limit - time.monotonic()
            # 分支条件：left 大于 0。
            if left > 0:
                # 分支条件：调用 self._done.wait（left） 得到的结果。
                if self._done.wait(left):
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 进入受管理区域：self._lock；退出时由上下文管理器收尾。
            with self._lock:                     # not after the call is over: its sockets are no longer ours to cut
                # 分支条件：调用 self._done.is_set 得到的结果。
                if self._done.is_set():
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # self.fired：fired；此处设为 真值 True。
                self.fired = True
            # self._tracker.abort：执行中断，传入 。
            self._tracker.abort()
            # 将 空值 返回给调用方；本函数到此结束。
            return

    # start：开始；封装模型协议适配中的这一处理环节。
    def start(self) -> _StallWatch:
        # self.data：执行数据，传入 。
        self.data()
        # threading.Thread(target=self._run, name='stream-stall-watch',…：执行run, name='stream-stall-watch',…，传入 。
        threading.Thread(target=self._run, name="stream-stall-watch", daemon=True).start()
        # 将 self 返回给调用方；本函数到此结束。
        return self

    # stop：停止；封装模型协议适配中的这一处理环节。
    def stop(self) -> None:
        # 进入受管理区域：self._lock；退出时由上下文管理器收尾。
        with self._lock:
            # self._done.set：发出信号或设置状态，通知其他等待方。
            self._done.set()

    # __enter__：进入 with 代码块时准备资源。
    def __enter__(self) -> _StallWatch:
        # 将 调用 self.start 得到的结果 返回给调用方；本函数到此结束。
        return self.start()

    # __exit__：离开 with 代码块时释放资源，即使中途抛出异常也会执行。
    # 参数 _kind：条目或事件类型。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    # 参数 _tb：tb。
    def __exit__(self, _kind: Any, exc: Any, _tb: Any) -> None:
        # self.stop：执行停止，传入 。
        self.stop()
        # A failure the service reported is kept; anything else after the cut is the cut itself.
        # 分支条件：self.fired 且 调用 isinstance（exc, Exception） 得到的结果 且 调用 isinstance（exc, (StreamFailure, HTTPStatusErr…。
        if self.fired and isinstance(exc, Exception) and not isinstance(exc, (StreamFailure, HTTPStatusError)):
            # 抛出 调用 self.error 得到的结果，让上层按错误路径处理。
            raise self.error() from None


# _abortable_opener：可中断opener；封装模型协议适配中的这一处理环节。
# 参数 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
def _abortable_opener(tracker: _SocketTracker) -> urllib.request.OpenerDirector:
    # wrap_create：包装创建；封装模型协议适配中的这一处理环节。
    # 参数 orig：orig。
    def wrap_create(orig: Any) -> Any:
        # create：创建；封装模型协议适配中的这一处理环节。
        # 参数 args：解析后的参数。
        # 参数 kwargs：按名称传入的附加参数字典。
        def create(*args: Any, **kwargs: Any) -> Any:
            # 将 调用 tracker.track（调用 orig（*args） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return tracker.track(orig(*args, **kwargs))
        # 将 create 返回给调用方；本函数到此结束。
        return create

    # _HTTPConn：集中管理HTTPConn相关状态与操作。
    class _HTTPConn(http.client.HTTPConnection):
        # connect：连接；封装模型协议适配中的这一处理环节。
        def connect(self) -> None:
            # self._create_connection：创建连接；此处设为 调用 wrap_create（self._create_connection） 得到的结果。
            self._create_connection = wrap_create(self._create_connection)
            # super().connect：执行连接，传入 。
            super().connect()

    # _HTTPSConn：集中管理HTTPSConn相关状态与操作。
    class _HTTPSConn(http.client.HTTPSConnection):
        # connect：连接；封装模型协议适配中的这一处理环节。
        def connect(self) -> None:
            # self._create_connection：创建连接；此处设为 调用 wrap_create（self._create_connection） 得到的结果。
            self._create_connection = wrap_create(self._create_connection)
            # super().connect：执行连接，传入 。
            super().connect()
            # tracker.track：执行跟踪，传入 self.sock。
            tracker.track(self.sock)

    # _HTTPHandler：集中管理HTTPHandler相关状态与操作。
    class _HTTPHandler(urllib.request.HTTPHandler):
        # http_open：HTTP打开；封装模型协议适配中的这一处理环节。
        # 参数 req：当前请求。
        def http_open(self, req: urllib.request.Request) -> Any:
            # 将 调用 self.do_open（_HTTPConn, req） 得到的结果 返回给调用方；本函数到此结束。
            return self.do_open(_HTTPConn, req)

    # _HTTPSHandler：集中管理HTTPSHandler相关状态与操作。
    class _HTTPSHandler(urllib.request.HTTPSHandler):
        # https_open：https打开；封装模型协议适配中的这一处理环节。
        # 参数 req：当前请求。
        def https_open(self, req: urllib.request.Request) -> Any:
            # Only the context: Python 3.12 dropped HTTPSHandler._check_hostname and HTTPSConnection's
            # check_hostname argument (the context carries it), and passing either fails every HTTPS call there.
            # 将 调用 self.do_open（_HTTPSConn, req） 得到的结果 返回给调用方；本函数到此结束。
            return self.do_open(_HTTPSConn, req, context=self._context)

    # 将 调用 urllib.request.build_opener（调用 _HTTPHandler 得到的结果, 调用 _HTTPSHandler 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
    return urllib.request.build_opener(_HTTPHandler(), _HTTPSHandler())


# _TrackedNetStream：集中管理TrackedNetStream相关状态与操作。
class _TrackedNetStream:
    """Wraps an httpcore NetworkStream so raw and TLS-upgraded sockets are registered for cancel()."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 inner：内部数据。
    # 参数 track：跟踪。
    def __init__(self, inner: Any, track: Callable[[Any], Any]) -> None:
        # self._inner：内部数据；此处设为 inner。
        self._inner = inner
        # self._track：跟踪；此处设为 track。
        self._track = track
        # sock：网络套接字；此处设为 调用 getattr（inner, 文本 '_sock'） 得到的结果。
        sock = getattr(inner, "_sock", None)
        # 分支条件：sock 是同一对象 空值 None 且 调用 hasattr（inner, 文本 'get_extra_info'） 得到的结果。
        if sock is None and hasattr(inner, "get_extra_info"):
            # 更新 sock，采用 调用 inner.get_extra_info（文本 'socket'） 得到的结果。
            sock = inner.get_extra_info("socket")
        # track：执行跟踪，传入 sock。
        track(sock)

    # start_tls：开始tls；封装模型协议适配中的这一处理环节。
    # 参数 args：解析后的参数。
    # 参数 kwargs：按名称传入的附加参数字典。
    def start_tls(self, *args: Any, **kwargs: Any) -> Any:
        # 将 调用 _TrackedNetStream（调用 self._inner.start_tls（*args） 得到的结果, self._tr…） 得到的结果 返回给调用方；本函数到此结束。
        return _TrackedNetStream(self._inner.start_tls(*args, **kwargs), self._track)

    # __getattr__：getattr；封装模型协议适配中的这一处理环节。
    # 参数 name：当前名称。
    def __getattr__(self, name: str) -> Any:
        # 将 调用 getattr（self._inner, name） 得到的结果 返回给调用方；本函数到此结束。
        return getattr(self._inner, name)


# _hook_httpx_sockets：hookhttpxsockets；封装模型协议适配中的这一处理环节。
# 参数 client：客户端实例或客户端标识。
# 参数 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
def _hook_httpx_sockets(client: Any, tracker: _SocketTracker) -> None:
    # http_client：HTTP客户端；此处设为 调用 getattr（client, 文本 '_client'） 得到的结果。
    http_client = getattr(client, "_client", None)
    # 分支条件：http_client 是同一对象 空值 None。
    if http_client is None:
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # transports：transports；此处设为 包含 1 项的列表。
    transports = [getattr(http_client, "_transport", None)]
    # mounts：mounts；此处设为 调用 getattr（http_client, 文本 '_mounts'） 得到的结果。
    mounts = getattr(http_client, "_mounts", None)
    # 分支条件：调用 isinstance（mounts, dict） 得到的结果。
    if isinstance(mounts, dict):
        # transports.extend：批量合并到集合，保留原有顺序。
        transports.extend(mounts.values())
    # seen：已经遇到的标识集合；此处设为 构造去重集合。
    seen: set[int] = set()
    # 遍历 transports；逐项处理以保留条目之间的对应关系。
    # 循环变量 transport：transport。
    for transport in transports:
        # backend：backend；此处设为 调用 getattr（调用 getattr（transport, 文本 '_pool'） 得到的结果, 文本 '_n…） 得到的结果。
        backend = getattr(getattr(transport, "_pool", None), "_network_backend", None)
        # 分支条件：backend 是同一对象 空值 None 或 调用 id（backend） 得到的结果 属于 seen 或 调用 hasattr（backend, 'connect_tcp'） 得到的结果 不成立。
        if backend is None or id(backend) in seen or not hasattr(backend, "connect_tcp"):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # seen.add：加入集合，利用集合避免重复。
        seen.add(id(backend))
        # orig：orig；此处设为 backend.connect_tcp。
        orig = backend.connect_tcp

        # connect_tcp：连接tcp；封装模型协议适配中的这一处理环节。
        # 参数 _orig：orig。
        # 参数 args：解析后的参数。
        # 参数 kwargs：按名称传入的附加参数字典。
        def connect_tcp(*args: Any, _orig: Any = orig, **kwargs: Any) -> Any:
            # 将 调用 _TrackedNetStream（调用 _orig（*args） 得到的结果, tracker.track） 得到的结果 返回给调用方；本函数到此结束。
            return _TrackedNetStream(_orig(*args, **kwargs), tracker.track)

        # 更新 backend.connect_tcp，写入 connect_tcp。
        backend.connect_tcp = connect_tcp


# _post：统一执行可取消的 HTTP 请求，并把传输错误转换为调用方可分类的异常。
# 参数 agent：当前 Agent 实例。
# 参数 url：目标 URL。
# 参数 headers：HTTP 请求或响应头。
# 参数 body：请求、响应或文档正文。
# 参数 read_stream：读取流式数据。
def _post(agent: Any, url: str, headers: dict[str, str], body: dict[str, Any], read_stream: Any) -> dict[str, Any]:
    """POST a JSON body; read a stream when one was asked for (the ChatGPT route sends no Content-Type), else JSON."""
    # req：当前请求；此处设为 调用 urllib.request.Request（url） 得到的结果。
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers=headers)
    # 分支条件：调用 req.has_header（文本 'User-agent'） 得到的结果 不成立。
    if not req.has_header("User-agent"):
        # req.add_header：执行加入header，传入 文本 'User-Agent', agent.user_agent。
        req.add_header("User-Agent", agent.user_agent)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：调用 _SocketTracker（agent） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
        with _SocketTracker(agent) as tracker:
            # 进入受管理区域：调用 _abortable_opener(tracker).open（req） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 resp：服务端响应对象。
            with _abortable_opener(tracker).open(req, timeout=response_timeout(agent)) as resp:
                # 更新 agent._response_started，写入 真值 True。
                agent._response_started = True
                # 更新 agent._resp，写入 resp。
                agent._resp = resp
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # ctype：ctype；此处设为 从 resp.headers 读取键 文本 'Content-Type'，缺失时得到 None 或 文本 ''。
                    ctype = resp.headers.get("Content-Type") or ""
                    # 分支条件：文本 'event-stream' 属于 ctype 或 （从 body 读取键 'stream'，缺失时得到 None 且 'json' 不属于 ctype）。
                    if "event-stream" in ctype or (body.get("stream") and "json" not in ctype):
                        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                        try:
                            # 进入受管理区域：调用 _StallWatch（tracker, 调用 stall_timeout（agent） 得到的结果） 得到的结果；退出时由上下文管理器收尾。
                            # 区域变量 watch：监视器。
                            with _StallWatch(tracker, stall_timeout(agent)) as watch:
                                # 将 调用 read_stream（调用 watch.lines（resp） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
                                return read_stream(watch.lines(resp))
                        # 捕获 StreamFailure，在此执行对应的处理策略。
                        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                        except StreamFailure as exc:
                            # 分支条件：exc.retry_after 是同一对象 空值 None。
                            if exc.retry_after is None:
                                # 更新 exc.retry_after，写入 调用 _retry_after（resp.headers） 得到的结果。
                                exc.retry_after = _retry_after(resp.headers)
                            # 继续向上抛出当前异常，保留原始错误上下文。
                            raise
                    # 将 解析 JSON 文本：json（把字节解码为文本：resp.read()（文本 'utf-8'）） 返回给调用方；本函数到此结束。
                    return json.loads(resp.read().decode("utf-8"))
                finally:
                    # 更新 agent._resp，写入 空值 None。
                    agent._resp = None
    # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except urllib.error.HTTPError as exc:
        # 抛出 调用 HTTPStatusError（exc.code, 把字节解码为文本：exc.read()（文本 'utf-8', 文本 'r…） 得到的结果，让上层按错误路径处理。
        raise HTTPStatusError(exc.code, exc.read().decode("utf-8", "replace"), _retry_after(exc.headers)) from None


# ----------------------------------------------------------------------------------------------------------------- #
# _INTERLEAVED_HOSTS：interleavedhosts常量，集中定义以保持各处使用一致；此处设为 包含 12 项的元组。
_INTERLEAVED_HOSTS = ("deepseek.com", "moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com", "bigmodel.cn", "z.ai",
                      "minimax.io", "minimax.cn", "minimaxi.com", "aliyuncs.com", "qwencloud.com")
# _INTERLEAVED_RE：interleavedre常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^(?:deepseek-(?:reasoner|r\\d|v3\\.2|v…, re…）
# 得到的结果。
_INTERLEAVED_RE = re.compile(
    r"^(?:deepseek-(?:reasoner|r\d|v3\.2|v[4-9]|flash)|kimi-k[2-9]|glm-(?:4\.[5-9]|[5-9])|"
    r"minimax-m[2-9]|qwen[3-9]|qwq)", re.I)
# _MISTRAL_MODELS：mistral模型常量，集中定义以保持各处使用一致；此处设为 包含 5 项的元组。
_MISTRAL_MODELS = ("mistral", "codestral", "devstral", "ministral", "pixtral")


# _chat_target：chat目标；封装模型协议适配中的这一处理环节。
# 参数 api_base：模型服务地址。
# 参数 model：模型标识。
def _chat_target(api_base: Any, model: Any) -> tuple[str, str, str]:
    # host：目标主机名；此处设为 调用 (urllib.parse.urlparse(str(api_base or '')).hostname or '').l… 得到的结果。
    host = (urllib.parse.urlparse(str(api_base or "")).hostname or "").lower()
    # raw：尚未解析或规范化的原始输入；此处设为 转成小写便于比较：str(model or '')。
    raw = str(model or "").lower()
    # slug：规范化名称；此处设为 按分隔符拆分文本：raw.rsplit('/', 1)[-1]（文本 '@', 1） 中 0 对应的部分。
    slug = raw.rsplit("/", 1)[-1].split("@", 1)[0]
    # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
    return host, raw, slug


# _chat_sends_reasoning：chatsends推理；封装模型协议适配中的这一处理环节。
# 参数 setting：设置项。
# 参数 host：目标主机名。
# 参数 slug：规范化名称。
# 参数 items：待处理条目列表。
def _chat_sends_reasoning(setting: Any, host: str, slug: str, items: list[dict[str, Any]]) -> tuple[bool, bool]:
    """(send_reasoning, fill_empty_on_tool_calls). DeepSeek, Moonshot/Kimi, Z.ai/GLM, MiniMax and Qwen expect earlier
    `reasoning_content` back during tool-call turns (DeepSeek and Kimi reject a missing field with HTTP 400); OpenRouter
    verifies `reasoning_details`. Generic compatible servers often reject unknown fields on assistant messages."""
    # interleaved：interleaved；此处设为 调用 any（遍历并筛选后生成 host.endswith(h)） 得到的结果 或 转换成真假值（从起始位置尝试正则匹配：_INTERLEAVED_RE（…。
    # 推导式变量 h：从 _INTERLEAVED_HOSTS 逐项取得；仅在本推导式中使用。
    # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
    interleaved = (any(host.endswith(h) for h in _INTERLEAVED_HOSTS)
                   or bool(_INTERLEAVED_RE.match(slug))
                   or any(isinstance(i, dict) and i.get("reasoning_details") for i in items))
    # fill_empty：填充空；此处设为 调用 any（遍历并筛选后生成 host.endswith(h)） 得到的结果 或 转换成真假值（从起始位置尝试正则匹配：re（'^(?:deepseek…。
    # 推导式变量 h：从 ('deepseek.com', 'moonshot.ai', 'moonshot.cn', 'kimi.a… 逐项取得；仅在本推导式中使用。
    fill_empty = (any(host.endswith(h) for h in ("deepseek.com", "moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com",
                                                 "bigmodel.cn", "z.ai"))
                  or bool(re.match(r"^(?:deepseek-(?:reasoner|r\d|v[4-9])|kimi-k[2-9]|glm-)", slug)))
    # 分支条件：setting 属于 包含 4 项的元组。
    if setting in (True, "on", "true", "always"):
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return True, fill_empty
    # 分支条件：setting 属于 包含 4 项的元组。
    if setting in (False, "off", "false", "never"):
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return False, False
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return interleaved or "openrouter.ai" in host, fill_empty


# _chat_effort：按目标服务和模型转换推理强度字段，兼容不同 Chat 接口的参数要求。
# 参数 effort：推理强度。
# 参数 host：目标主机名。
# 参数 slug：规范化名称。
def _chat_effort(effort: Any, host: str, slug: str) -> dict[str, Any]:
    """Use the provider's field names without changing effort levels. `request_extra` overrides these fields."""
    # 分支条件：effort 不成立。
    if not effort:
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # eff：eff；此处设为 转换成文本（effort）。
    eff = str(effort)
    # off：off；此处设为 eff 属于 包含 2 项的元组。
    off = eff in ("none", "off")
    # 分支条件：文本 'openrouter.ai' 属于 host。
    if "openrouter.ai" in host:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"reasoning": {"effort": "none" if off else eff}}
    # 分支条件：调用 host.endswith（文本 '.mistral.ai'） 得到的结果 且 调用 slug.startswith（文本 'deepseek-v4'） 得到的结果。
    if host.endswith(".mistral.ai") and slug.startswith("deepseek-v4"):
        # Hosted DeepSeek takes Mistral's effort field, not the native DeepSeek thinking toggle.
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"reasoning_effort": "none" if off else eff}
    # 分支条件：调用 host.endswith（文本 'deepseek.com'） 得到的结果 或 调用 slug.startswith（包含 3 项的元组） 得到的结果。
    if host.endswith("deepseek.com") or slug.startswith(("deepseek-reasoner", "deepseek-v3.2", "deepseek-v4")):
        # 分支条件：off。
        if off:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "disabled"}}
        # out：逐步构建的输出；此处设为 按字段组织的字典。
        out: dict[str, Any] = {"thinking": {"type": "enabled"}}
        # 分支条件：调用 slug.startswith（包含 2 项的元组） 得到的结果。
        if slug.startswith(("deepseek-v4", "deepseek-flash")):
            # 更新 out['reasoning_effort']，写入 eff。
            out["reasoning_effort"] = eff
        # 将 out 返回给调用方；本函数到此结束。
        return out
    # 分支条件：调用 host.endswith（包含 4 项的元组） 得到的结果 或 调用 slug.startswith（包含 2 项的元组） 得到的结果。
    if host.endswith(("moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com")) or slug.startswith(("kimi-k2", "kimi-k3")):
        # 分支条件：调用 slug.startswith（文本 'kimi-k3'） 得到的结果。
        if slug.startswith("kimi-k3"):
            # 将 按 off 选择两个候选值之一 返回给调用方；本函数到此结束。
            return {} if off else {"reasoning_effort": eff}
        # 分支条件：调用 slug.startswith（文本 'kimi-k2.7'） 得到的结果。
        if slug.startswith("kimi-k2.7"):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "enabled"}}
        # 分支条件：调用 slug.startswith（包含 2 项的元组） 得到的结果。
        if slug.startswith(("kimi-k2.5", "kimi-k2.6")):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "disabled" if off else "enabled"}}
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 分支条件：调用 host.endswith（包含 2 项的元组） 得到的结果 或 调用 slug.startswith（包含 4 项的元组） 得到的结果。
    if host.endswith(("bigmodel.cn", "z.ai")) or slug.startswith(("glm-4.5", "glm-4.6", "glm-4.7", "glm-5")):
        # 分支条件：从起始位置尝试正则匹配：re（文本 'glm-(?:5\\.[3-9]|[6-9])', slug）。
        if re.match(r"glm-(?:5\.[3-9]|[6-9])", slug):     # GLM-5.3 and later always think; disabled -> error
            # 将 按 off 选择两个候选值之一 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "enabled"}} if off else {"thinking": {"type": "enabled"},
                                                                  "reasoning_effort": eff}
        # 分支条件：调用 slug.startswith（文本 'glm-5.2'） 得到的结果 且 off 不成立。
        if slug.startswith("glm-5.2") and not off:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "enabled"}, "reasoning_effort": eff}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"thinking": {"type": "disabled" if off else "enabled"}}
    # 分支条件：slug 等于 文本 'minimax-m4' 且 host 属于 包含 3 项的元组。
    if slug == "minimax-m4" and host in ("api.minimax.io", "api.minimax.cn", "api.minimaxi.com"):
        # M4 always reasons adaptively; off/none are not valid effort values.
        # 将 按 eff 属于 包含 5 项的元组 选择两个候选值之一 返回给调用方；本函数到此结束。
        return {"reasoning_effort": eff} if eff in ("low", "medium", "high", "xhigh", "max") else {}
    # 分支条件：调用 host.endswith（包含 3 项的元组） 得到的结果 或 调用 slug.startswith（包含 2 项的元组） 得到的结果。
    if host.endswith(("minimax.io", "minimax.cn", "minimaxi.com")) or slug.startswith(("minimax-m2", "minimax-m3")):
        # 分支条件：调用 slug.startswith（文本 'minimax-m3.1'） 得到的结果。
        if slug.startswith("minimax-m3.1"):                # always thinks, low to max; disabled/none -> 400
            # 将 按 off 选择两个候选值之一 返回给调用方；本函数到此结束。
            return {} if off else {"reasoning_effort": eff}
        # 分支条件：调用 slug.startswith（文本 'minimax-m3'） 得到的结果。
        if slug.startswith("minimax-m3"):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"thinking": {"type": "disabled" if off else "adaptive"}}
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}                                              # MiniMax-M2.x always thinks
    # 分支条件：调用 host.endswith（包含 2 项的元组） 得到的结果。
    if host.endswith(("aliyuncs.com", "qwencloud.com")):
        # 分支条件：off。
        if off:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"enable_thinking": False}
        # qwen_out：qwenout；此处设为 按字段组织的字典。
        qwen_out: dict[str, Any] = {"enable_thinking": True}
        # 分支条件：调用 slug.startswith（包含 2 项的元组） 得到的结果。
        if slug.startswith(("qwen3.8", "qwen4")):
            # 更新 qwen_out['reasoning_effort']，写入 eff。
            qwen_out["reasoning_effort"] = eff
        # 将 qwen_out 返回给调用方；本函数到此结束。
        return qwen_out
    # 分支条件：调用 host.endswith（文本 'mistral.ai'） 得到的结果 或 调用 slug.startswith（包含 3 项的元组） 得到的结果。
    if host.endswith("mistral.ai") or slug.startswith(("mistral-large-4", "mistral-medium-26", "mistral-medium-3")):
        # 分支条件：调用 slug.startswith（文本 'mistral-large-4'） 得到的结果。
        if slug.startswith("mistral-large-4"):
            # 将 按 off 选择两个候选值之一 返回给调用方；本函数到此结束。
            return {} if off else {"reasoning_effort": eff}
        # 分支条件：调用 slug.startswith（包含 2 项的元组） 得到的结果。
        if slug.startswith(("mistral-medium-26", "mistral-medium-3")):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"reasoning_effort": "none" if off else eff}
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 分支条件：调用 host.endswith（文本 'groq.com'） 得到的结果 且 调用 slug.startswith（包含 2 项的元组） 得到的结果。
    if host.endswith("groq.com") and slug.startswith(("gpt-oss", "qwen3")):
        # 分支条件：off。
        if off:
            # 将 按 调用 slug.startswith（文本 'qwen3'） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
            return {"reasoning_effort": "none"} if slug.startswith("qwen3") else {}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"reasoning_effort": eff}
    # 分支条件：文本 'generativelanguage.googleapis.com' 属于 host 或 调用 slug.startswith（包含 12 项的元组） 得到的结果。
    if ("generativelanguage.googleapis.com" in host or slug.startswith(("gemini-2.5", "gemini-3", "gemini-4",
                                                                         "o1", "o3", "o4", "gpt-5", "gpt-6",
                                                                         "grok-3-mini", "grok-4", "qwen3", "qwen4"))):
        # 分支条件：off 且 文本 'generativelanguage.googleapis.com' 属于 host。
        if off and "generativelanguage.googleapis.com" in host:
            # 将 空字典 返回给调用方；本函数到此结束。
            return {}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"reasoning_effort": eff}
    # 将 空字典 返回给调用方；本函数到此结束。
    return {}


# _mistral_id：mistralid；封装模型协议适配中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 mapping：原值到新值的映射表。
def _mistral_id(raw: Any, mapping: dict[str, str]) -> str:
    # s：当前字符串或状态对象；此处设为 转换成文本（raw 或 文本 ''）。
    s = str(raw or "")
    # 分支条件：s 属于 mapping。
    if s in mapping:
        # 将 mapping 中 s 对应的部分 返回给调用方；本函数到此结束。
        return mapping[s]
    # clean：清理；此处设为 拼接片段：''（遍历并筛选后生成 ch）。
    # 推导式变量 ch：从 s 逐项取得；仅在本推导式中使用。
    clean = "".join(ch for ch in s if ch.isalnum())
    # digest：拆解响应；此处设为 把摘要转为可保存的十六进制文本：hashlib.sha256(s.encode('utf-8'))。
    digest = hashlib.sha256(s.encode("utf-8")).hexdigest()
    # cand：候选；此处设为 按 len(clean) 不小于 9 选择两个候选值之一 或 文本 'call00001'。
    cand = (clean[:9] if len(clean) >= 9 else (clean + digest)[:9]) or "call00001"
    # used：已消耗的额度；此处设为 构造去重集合（调用 mapping.values 得到的结果）。
    used = set(mapping.values())
    # 循环条件：cand 属于 used；退出由条件变化、break 或返回控制。
    while cand in used:
        # 更新 cand，采用 把摘要转为可保存的十六进制文本：hashlib.sha256((cand + 'x').encode('utf-8')) 中 :9 对应的部分。
        cand = hashlib.sha256((cand + "x").encode("utf-8")).hexdigest()[:9]
    # 更新 mapping[s]，写入 cand。
    mapping[s] = cand
    # 将 cand 返回给调用方；本函数到此结束。
    return cand


# _merge_stream_list：把按索引到达的增量字段合并为完整条目，保留分片工具参数。
# 参数 acc：acc。
# 参数 incoming：incoming。
def _merge_stream_list(acc: list[dict[str, Any]], incoming: Any) -> None:
    """Accumulate streamed indexed dicts (such as OpenRouter `reasoning_details`)."""
    # 分支条件：调用 isinstance（incoming, list） 得到的结果 不成立。
    if not isinstance(incoming, list):
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # 遍历 incoming；逐项处理以保留条目之间的对应关系。
    # 循环变量 item：当前条目。
    for item in incoming:
        # 分支条件：调用 isinstance（item, dict） 得到的结果 不成立。
        if not isinstance(item, dict):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # idx：当前索引；此处设为 从 item 读取键 文本 'index'，缺失时得到 None。
        idx = item.get("index")
        # 分支条件：调用 isinstance（idx, int） 得到的结果 且 0 不大于 idx，且 小于 计算长度（acc） 且 从 acc[idx] 读取键 'type'，缺失时得到 None 等于 从 it…。
        if isinstance(idx, int) and 0 <= idx < len(acc) and acc[idx].get("type") == item.get("type"):
            # cur：cur；此处设为 acc 中 idx 对应的部分。
            cur = acc[idx]
            # 遍历 调用 item.items 得到的结果；逐项处理以保留条目之间的对应关系。
            # 循环变量 k：遍历时的键或位置。
            # 循环变量 v：遍历时对应的值。
            for k, v in item.items():
                # 分支条件：k 属于 包含 4 项的元组 且 调用 isinstance（v, str） 得到的结果。
                if k in ("text", "summary", "data", "signature") and isinstance(v, str):
                    # 更新 cur[k]，写入 由 str(cur.get(k) or '') + v 计算得到的值。
                    cur[k] = str(cur.get(k) or "") + v
                # 分支条件：v 不是同一对象 空值 None。
                elif v is not None:
                    # 更新 cur[k]，写入 v。
                    cur[k] = v
        else:
            # acc.append：追加到集合，留给后续步骤处理。
            acc.append(dict(item))


# _chat_mark_anthropic_cache：为经兼容 Chat 接口转发的 Anthropic 消息添加缓存断点。
# 参数 messages：消息列表。
def _chat_mark_anthropic_cache(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenRouter forwards Anthropic `cache_control` breakpoints on `anthropic/*` models."""
    # out：逐步构建的输出；此处设为 遍历并筛选后生成 dict(m)。
    # 推导式变量 m：从 messages 逐项取得；仅在本推导式中使用。
    out = [dict(m) for m in messages]
    # targets：targets；此处设为 由 [0] + ([len(out) - 1] if len(out) > 1 else []) 计算得到的值。
    targets = [0] + ([len(out) - 1] if len(out) > 1 else [])
    # 遍历 targets；逐项处理以保留条目之间的对应关系。
    # 循环变量 idx：当前索引。
    for idx in targets:
        # c：当前字符或组件；此处设为 从 out[idx] 读取键 文本 'content'，缺失时得到 None。
        c = out[idx].get("content")
        # 分支条件：调用 isinstance（c, str） 得到的结果 且 c。
        if isinstance(c, str) and c:
            # 更新 out[idx]，写入 按字段组织的字典。
            out[idx] = {**out[idx], "content": [{"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}]}
        # 分支条件：调用 isinstance（c, list） 得到的结果 且 c 且 调用 isinstance（c 中 -1 对应的部分, dict） 得到的结果 且 文本 'cache_control' 不属于…。
        elif isinstance(c, list) and c and isinstance(c[-1], dict) and "cache_control" not in c[-1]:
            # blocks：内容块列表；此处设为 构造列表（c）。
            blocks = list(c)
            # 更新 blocks[-1]，写入 按字段组织的字典。
            blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
            # 更新 out[idx]，写入 按字段组织的字典。
            out[idx] = {**out[idx], "content": blocks}
    # 将 out 返回给调用方；本函数到此结束。
    return out


# Chat：Chat Completions 适配器：处理 messages、tool_calls 与兼容服务差异。
class Chat:
    """OpenAI-compatible Chat Completions (OpenRouter, Gemini, DeepSeek, Kimi, Qwen, vLLM, Ollama, ...). The transcript
    is the `messages` list without the system message, which comes from prompt.md."""

    # name：当前名称；此处设为 CHAT。
    name = CHAT
    # api_base：模型服务地址；此处设为 文本 ''。
    api_base = ""                 # no default: set api_base for the service you use
    # api_key_env：API键环境；此处设为 文本 'OPENAI_API_KEY'。
    api_key_env = "OPENAI_API_KEY"
    # image_part：图片片段；此处设为 文本 'an image_url part'。
    image_part = "an image_url part"

    # user：用户；封装模型协议适配中的这一处理环节。
    # 参数 parts：拆分后的内容片段。
    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        # 分支条件：调用 all（遍历并筛选后生成 p.get('type') == 'input_text'） 得到的结果。
        # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
        if all(p.get("type") == "input_text" for p in parts):
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
            return {"role": "user", "content": "".join(p.get("text", "") for p in parts)}
        # content：消息或文件内容；此处设为 空列表。
        content = []
        # 遍历 parts；逐项处理以保留条目之间的对应关系。
        # 循环变量 p：当前路径或处理对象。
        for p in parts:
            # 分支条件：从 p 读取键 文本 'type'，缺失时得到 None 等于 文本 'input_image'。
            if p.get("type") == "input_image":
                # content.append：追加到集合，留给后续步骤处理。
                content.append({"type": "image_url", "image_url": {"url": p.get("image_url")}})
            else:
                # content.append：追加到集合，留给后续步骤处理。
                content.append({"type": "text", "text": p.get("text", "")})
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "user", "content": content}

    # note：说明；封装模型协议适配中的这一处理环节。
    # 参数 text：当前文本。
    def note(self, text: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "user", "content": text}

    # add_note：加入说明；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 text：当前文本。
    def add_note(self, agent: Any, text: str) -> None:
        # agent.items.append：追加到集合，留给后续步骤处理。
        agent.items.append(self.note(text))

    # tool_result：用调用标识包装工具结果，使模型能把输出与先前调用关联。
    # 参数 call_id：关联工具请求与结果的唯一标识。
    # 参数 output：输出内容。
    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "tool", "tool_call_id": call_id, "content": output}

    # pair_calls：为未完成调用补上结果，恢复 API 要求的消息配对结构。
    # 参数 items：待处理条目列表。
    # 参数 text：当前文本。
    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Missing tool messages go right after their assistant message, which must be followed by tool messages."""
        # missing：缺失项；此处设为 构造去重集合（调用 self.open_calls（items） 得到的结果）。
        missing = set(self.open_calls(items))
        # added：新加入的内容；此处设为 0。
        added = 0
        # i：当前遍历位置；此处设为 0。
        i = 0
        # 循环条件：i 小于 计算长度（items）；退出由条件变化、break 或返回控制。
        while i < len(items):
            # ids：ids；此处设为 按 从 items[i] 读取键 'role'，缺失时得到 None 等于 文本 'assi… 选择两个候选值之一。
            # 推导式变量 c：从 items[i].get('tool_calls') or [] 逐项取得；仅在本推导式中使用。
            ids = [c.get("id") for c in items[i].get("tool_calls") or []] if items[i].get("role") == "assistant" else []
            # new：新值或新状态；此处设为 遍历并筛选后生成 {'role': 'tool', 'tool_call_id': c, 'content': …。
            # 推导式变量 c：从 ids 逐项取得；仅在本推导式中使用。
            new = [{"role": "tool", "tool_call_id": c, "content": text} for c in ids if c in missing]
            # 更新 items[i + 1:i + 1]，写入 new。
            items[i + 1:i + 1] = new
            # 更新 added：added += len(new)；在原有值上应用本次变化。
            added += len(new)
            # 更新 i：i += 1 + len(new)；在原有值上应用本次变化。
            i += 1 + len(new)
        # 将 added 返回给调用方；本函数到此结束。
        return added

    # digest：把服务商响应拆为新增历史、工具调用和回复文字，让主循环不依赖协议细节。
    # 参数 resp：服务端响应对象。
    # 参数 keep_reasoning：保留推理。
    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        # msg：当前消息；此处设为 构造字典副本或新字典（从 resp 读取键 'output'，缺失时得到 None 或 按字段组织的字典）。
        msg = dict(resp.get("output") or {"role": "assistant", "content": ""})
        # 分支条件：keep_reasoning 不成立。
        if not keep_reasoning:
            # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 k：遍历时的键或位置。
            for k in ("reasoning_content", "reasoning", "reasoning_details"):
                # msg.pop：取出并移除已处理的成员。
                msg.pop(k, None)
        # calls：本次工具调用集合；此处设为 遍历并筛选后生成 {'call_id': c.get('id'), 'name': (c.get('functi…。
        # 推导式变量 c：从 msg.get('tool_calls') or [] 逐项取得；仅在本推导式中使用。
        calls = [{"call_id": c.get("id"), "name": (c.get("function") or {}).get("name"),
                  "arguments": (c.get("function") or {}).get("arguments") or "{}"} for c in msg.get("tool_calls") or []]
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return [msg], calls, _text(msg.get("content"))

    # open_calls：找出没有对应结果的工具调用，用于中断恢复。
    # 参数 items：待处理条目列表。
    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        # answered：已响应；此处设为 遍历并筛选后生成 i.get('tool_call_id')。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        answered = {i.get("tool_call_id") for i in items if i.get("role") == "tool"}
        # 将 遍历并筛选后生成 c.get('id') 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        # 推导式变量 c：从 i.get('tool_calls') or [] 逐项取得；仅在本推导式中使用。
        return [c.get("id") for i in items if i.get("role") == "assistant" for c in i.get("tool_calls") or []
                if c.get("id") not in answered]

    # strip_images：移除被拒绝的图片输入，防止同一坏图片导致后续请求持续失败。
    # 参数 items：待处理条目列表。
    def strip_images(self, items: list[dict[str, Any]]) -> int:
        # removed：被移除的条目或数量；此处设为 0。
        removed = 0
        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items:
            # 分支条件：调用 isinstance（从 it 读取键 文本 'content'，缺失时得到 None, list） 得到的结果。
            if isinstance(it.get("content"), list):
                # new：新值或新状态；此处设为 空列表。
                new = []
                # 遍历 it 中 文本 'content' 对应的部分；逐项处理以保留条目之间的对应关系。
                # 循环变量 part：当前内容片段。
                for part in it["content"]:
                    # 分支条件：调用 isinstance（part, dict） 得到的结果 且 从 part 读取键 'type'，缺失时得到 None 属于 包含 3 项的元组。
                    if isinstance(part, dict) and part.get("type") in ("image_url", "input_image", "image"):
                        # 更新 removed：removed += 1；在原有值上应用本次变化。
                        removed += 1
                        # new.append：追加到集合，留给后续步骤处理。
                        new.append({"type": "text", "text": IMAGE_REMOVED})
                    else:
                        # new.append：追加到集合，留给后续步骤处理。
                        new.append(part)
                # 更新 it['content']，写入 new。
                it["content"] = new
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # strip_reasoning：移除 API 拒绝的历史推理块，让切换模型后的会话有机会继续。
    # 参数 items：待处理条目列表。
    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        # removed：被移除的条目或数量；此处设为 0。
        removed = 0
        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items:
            # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 key：查找键。
            for key in ("reasoning_content", "reasoning", "reasoning_details"):
                # 分支条件：key 属于 it。
                if key in it:
                    # 删除 it[key]，避免后续继续使用这些旧状态。
                    del it[key]
                    # 更新 removed：removed += 1；在原有值上应用本次变化。
                    removed += 1
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # tools：工具；封装模型协议适配中的这一处理环节。
    # 参数 specs：协议定义。
    def tools(self, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # 将 遍历并筛选后生成 {'type': 'function', 'function': {'name': t['na… 返回给调用方；本函数到此结束。
        # 推导式变量 t：从 specs 逐项取得；仅在本推导式中使用。
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["parameters"]}} for t in specs]

    # normalize_parts：规范化片段；封装模型协议适配中的这一处理环节。
    # 参数 items：待处理条目列表。
    @staticmethod
    def normalize_parts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Repair known content-part wrappers on send; the editable transcript keeps the original attachments
        and block names."""
        # part：片段；封装模型协议适配中的这一处理环节。
        # 参数 block：当前内容块。
        def part(block: Any) -> Any:
            # 分支条件：调用 isinstance（block, dict） 得到的结果 不成立。
            if not isinstance(block, dict):
                # 将 block 返回给调用方；本函数到此结束。
                return block
            # kind：条目或事件类型；此处设为 从 block 读取键 文本 'type'，缺失时得到 None。
            kind = block.get("type")
            # cache：缓存条目或缓存设置；此处设为 按 文本 'cache_control' 属于 block 选择两个候选值之一。
            cache = {"cache_control": block["cache_control"]} if "cache_control" in block else {}
            # 分支条件：kind 属于 包含 2 项的元组 且 调用 isinstance（从 block 读取键 'text'，缺失时得到 None, str） 得到的结果。
            if kind in ("input_text", "output_text") and isinstance(block.get("text"), str):
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"type": "text", "text": block["text"], **cache}
            # 分支条件：kind 不属于 包含 3 项的元组。
            if kind not in ("image_url", "input_image", "image"):
                # 将 block 返回给调用方；本函数到此结束。
                return block
            # raw：尚未解析或规范化的原始输入；此处设为 从 block 读取键 文本 'image_url'，缺失时得到 None。
            raw = block.get("image_url")
            # 分支条件：kind 等于 文本 'image_url' 且 调用 isinstance（raw, dict） 得到的结果 且 调用 isinstance（从 raw 读取键 'url'，缺失时得到
            # None,…。
            if (kind == "image_url" and isinstance(raw, dict)
                    and isinstance(raw.get("url"), str) and raw["url"]):
                # 将 block 返回给调用方；本函数到此结束。
                return block
            # detail：详细信息；此处设为 从 block 读取键 文本 'detail'，缺失时得到 None。
            detail = block.get("detail")
            # 分支条件：kind 等于 文本 'image'。
            if kind == "image":
                # source：原始来源；此处设为 从 block 读取键 文本 'source'，缺失时得到 None。
                source = block.get("source")
                # 更新 raw，采用 空值 None。
                raw = None
                # 分支条件：调用 Anthropic.valid_image_source（source） 得到的结果。
                if Anthropic.valid_image_source(source):
                    # 更新 raw，采用 按 source 中 'type' 对应的部分 等于 文本 'url' 选择两个候选值之一。
                    raw = (source["url"] if source["type"] == "url" else
                           f"data:{source['media_type']};base64,{source['data']}")
            # Models sometimes paste an entire image block into its own image_url field.
            # 循环条件：调用 isinstance（raw, dict） 得到的结果；退出由条件变化、break 或返回控制。
            while isinstance(raw, dict):
                # 更新 detail，采用 从 raw 读取键 文本 'detail'，缺失时用 detail。
                detail = raw.get("detail", detail)
                # 分支条件：调用 isinstance（从 raw 读取键 'url'，缺失时得到 None, str） 得到的结果 且 raw 中 文本 'url' 对应的部分。
                if isinstance(raw.get("url"), str) and raw["url"]:
                    # 更新 raw，采用 raw 中 文本 'url' 对应的部分。
                    raw = raw["url"]
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 更新 raw，采用 从 raw 读取键 文本 'image_url'，缺失时得到 None。
                raw = raw.get("image_url")
            # 分支条件：调用 isinstance（raw, str） 得到的结果 且 raw。
            if isinstance(raw, str) and raw:
                # url：目标 URL；此处设为 按字段组织的字典。
                url = {"url": raw}
                # 分支条件：detail 属于 包含 3 项的元组。
                if detail in ("auto", "low", "high"):
                    # 更新 url['detail']，写入 detail。
                    url["detail"] = detail
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"type": "image_url", "image_url": url, **cache}
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"type": "text", "text": "[harness] image not sent: missing or invalid image URL or source.",
                    **cache}

        # 将 遍历并筛选后生成 {**m, 'content': [part(b) for b in m['content']… 返回给调用方；本函数到此结束。
        # 推导式变量 b：从 m['content'] 逐项取得；仅在本推导式中使用。
        # 推导式变量 m：从 items 逐项取得；仅在本推导式中使用。
        return [{**m, "content": [part(b) for b in m["content"]]} if isinstance(m.get("content"), list) else m
                for m in items]

    # body：正文；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    def body(self, agent: Any) -> dict[str, Any]:
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # host：目标主机名；此处设为 调用 _chat_target（从 cfg 读取键 文本 'api_base'，缺失时得到 None, 从 cfg 读取键 文…） 得到的结果。
        # raw：尚未解析或规范化的原始输入；此处设为 调用 _chat_target（从 cfg 读取键 文本 'api_base'，缺失时得到 None, 从 cfg 读取键 文…） 得到的结果。
        # slug：规范化名称；此处设为 调用 _chat_target（从 cfg 读取键 文本 'api_base'，缺失时得到 None, 从 cfg 读取键 文…） 得到的结果。
        host, raw, slug = _chat_target(cfg.get("api_base"), cfg.get("model"))
        # send_reasoning：发送推理；此处设为 调用 _chat_sends_reasoning（从 cfg 读取键 文本 'send_reasoning'，缺失时用 文本 'auto', h…） 得到…。
        # fill_empty：填充空；此处设为 调用 _chat_sends_reasoning（从 cfg 读取键 文本 'send_reasoning'，缺失时用 文本 'auto', h…） 得到…。
        send_reasoning, fill_empty = _chat_sends_reasoning(cfg.get("send_reasoning", "auto"), host, slug, agent.items)
        # mistral：mistral；此处设为 调用 host.endswith（文本 'mistral.ai'） 得到的结果 或 调用 slug.startswith（_MISTRAL_MODELS）…。
        mistral = host.endswith("mistral.ai") or slug.startswith(_MISTRAL_MODELS)
        # id_map：id映射；此处设为 空字典。
        id_map: dict[str, str] = {}
        # messages：消息列表；此处设为 包含 1 项的列表。
        messages: list[dict[str, Any]] = [{"role": "system", "content": agent.prompt}]
        # 遍历 调用 self.normalize_parts（调用 imagefiles.outgoing（agent, self.name） 得到的结果） 得到…；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in self.normalize_parts(imagefiles.outgoing(agent, self.name)):
            # role：消息角色；此处设为 从 it 读取键 文本 'role'，缺失时得到 None。
            role = it.get("role")
            # 分支条件：role 等于 文本 'assistant'。
            if role == "assistant":
                # m：当前元数据或正则匹配结果；此处设为 按 send_reasoning 选择两个候选值之一。
                # 推导式变量 k：从 it.items() 逐项取得；仅在本推导式中使用。
                # 推导式变量 v：从 it.items() 逐项取得；仅在本推导式中使用。
                m = dict(it) if send_reasoning else {
                    k: v for k, v in it.items() if k not in ("reasoning_content", "reasoning", "reasoning_details")}
                # has_reasoning：记录是否推理；此处设为 转换成真假值（从 m 读取键 'reasoning_content'，缺失时得到 None 或 从 m 读取…）。
                has_reasoning = bool(m.get("reasoning_content") or m.get("reasoning") or m.get("reasoning_details"))
                # 分支条件：从 m 读取键 'content'，缺失时得到 None 不成立 且 从 m 读取键 'tool_calls'，缺失时得到 None 不成立 且 send_reasoning 且
                # has_reaso…。
                if not m.get("content") and not m.get("tool_calls") and not (send_reasoning and has_reasoning):
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue                # nothing to send (a cut-off reply); most APIs reject it
                # 分支条件：从 m 读取键 文本 'content'，缺失时得到 None 是同一对象 空值 None。
                if m.get("content") is None:
                    # 更新 m['content']，写入 文本 ''。
                    m["content"] = ""       # several OpenAI-compatible gateways reject null assistant content
                # 分支条件：send_reasoning 且 fill_empty 且 从 m 读取键 文本 'tool_calls'，缺失时得到 None 且 文本 'reasoning_content' 不属于
                # m。
                if send_reasoning and fill_empty and m.get("tool_calls") and "reasoning_content" not in m:
                    # 更新 m['reasoning_content']，写入 转换成文本（从 m 读取键 'reasoning'，缺失时得到 None 或 文本 ''）。
                    m["reasoning_content"] = str(m.get("reasoning") or "")
                # 分支条件：mistral 且 从 m 读取键 文本 'tool_calls'，缺失时得到 None。
                if mistral and m.get("tool_calls"):
                    # 更新 m['tool_calls']，写入 遍历并筛选后生成 {**tc, 'id': _mistral_id(tc.get('id'), id_map)}。
                    # 推导式变量 tc：从 m['tool_calls'] 逐项取得；仅在本推导式中使用。
                    m["tool_calls"] = [{**tc, "id": _mistral_id(tc.get("id"), id_map)} for tc in m["tool_calls"]]
                # messages.append：追加到集合，留给后续步骤处理。
                messages.append(m)
            # 分支条件：role 等于 文本 'tool' 且 mistral。
            elif role == "tool" and mistral:
                # messages.append：追加到集合，留给后续步骤处理。
                messages.append({**it, "tool_call_id": _mistral_id(it.get("tool_call_id"), id_map)})
            else:
                # 分支条件：mistral 且 role 等于 文本 'user' 且 messages 且 从 messages[-1] 读取键 'role'，缺失时得到 None 等于 文本 'tool'。
                if mistral and role == "user" and messages and messages[-1].get("role") == "tool":
                    # messages.append：追加到集合，留给后续步骤处理。
                    messages.append({"role": "assistant", "content": "Done."})
                # A tool result the model wrote as content parts is refused by a gateway that wants a
                # string there; the transcript keeps what the model wrote.
                # messages.append：追加到集合，留给后续步骤处理。
                messages.append({**it, "content": _plain(it.get("content"))} if role == "tool" else it)
        # 分支条件：文本 'openrouter.ai' 属于 host 且 （'anthropic/' 属于 raw 或 调用 slug.startswith（'claude-'） 得到的结果）。
        if "openrouter.ai" in host and ("anthropic/" in raw or slug.startswith("claude-")):
            # 更新 messages，采用 调用 _chat_mark_anthropic_cache（messages） 得到的结果。
            messages = _chat_mark_anthropic_cache(messages)
        # stream：流式连接；此处设为 转换成真假值（从 cfg 读取键 文本 'stream'，缺失时用 真值 True）。
        stream = bool(cfg.get("stream", True))
        # body：请求、响应或文档正文；此处设为 按字段组织的字典。
        body: dict[str, Any] = {"model": deployment(cfg["model"], cfg.get("accounts")), "messages": messages,
                                "tools": self.tools(agent.tools), "stream": stream}
        # 分支条件：stream 且 调用 getattr（agent, '_no_stream_options'） 得到的结果 不成立。
        if stream and not getattr(agent, "_no_stream_options", False):
            # 更新 body['stream_options']，写入 按字段组织的字典。
            body["stream_options"] = {"include_usage": True}
        # 分支条件：从 cfg 读取键 文本 'max_output_tokens'，缺失时得到 None。
        if cfg.get("max_output_tokens"):
            # key：查找键；此处设为 按 调用 slug.startswith（包含 5 项的元组） 得到的结果 选择两个候选值之一。
            key = "max_completion_tokens" if slug.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6")) else "max_tokens"
            # 更新 body[key]，写入 转换成整数（cfg 中 文本 'max_output_tokens' 对应的部分）。
            body[key] = int(cfg["max_output_tokens"])
        # body.update：合并新字段或新成员。
        body.update(_chat_effort(cfg.get("reasoning_effort"), host, slug))
        # body.update：合并新字段或新成员。
        body.update(cfg.get("request_extra") or {})            # explicit user fields always win
        # 将 body 返回给调用方；本函数到此结束。
        return body

    # send：按当前协议发送模型请求，并归一化响应与用量。
    # 参数 agent：当前 Agent 实例。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：条目或事件类型。
    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        # 分支条件：从 agent.cfg 读取键 文本 'api_base'，缺失时得到 None 不成立。
        if not agent.cfg.get("api_base"):
            # 抛出 调用 HTTPStatusError（400, 序列化为 JSON 文本：json（按字段组织的字典）） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(400, json.dumps({"error": {"message": "openai-chat needs api_base, e.g. "
                                                             "https://openrouter.ai/api/v1"}}))
        # headers：HTTP 请求或响应头；此处设为 按字段组织的字典。
        headers = {"Content-Type": "application/json"}
        # 分支条件：token。
        if token:
            # 更新 headers['Authorization']，写入 按变量插值得到的文本。
            headers["Authorization"] = f"Bearer {token}"
        # 分支条件：文本 'openrouter.ai' 属于 调用 (urllib.parse.urlparse(str(agent.cfg['api_base'])).hostname o… 得到的结果。
        if "openrouter.ai" in (urllib.parse.urlparse(str(agent.cfg["api_base"])).hostname or "").lower():
            # 更新 headers['x-session-id']，写入 转换成文本（调用 uuid.UUID（agent.meta 中 'session_id' 对应的部分） 得…）。
            headers["x-session-id"] = str(uuid.UUID(agent.meta["session_id"]))
        # url：目标 URL；此处设为 由 str(agent.cfg['api_base']).rstrip('/') + '/chat/completions' 计算得到的值。
        url = str(agent.cfg["api_base"]).rstrip("/") + "/chat/completions"
        # body：请求、响应或文档正文；此处设为 调用 self.body（agent） 得到的结果。
        body = self.body(agent)
        # agent.sending：执行sending，传入 body, 文本 'messages'。
        agent.sending(body, "messages")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # out：逐步构建的输出；此处设为 调用 _post（agent, url） 得到的结果。
            # 回调参数 resp：服务端响应对象；调用匿名函数时才传入。
            out = _post(agent, url, headers, body, lambda resp: self.read_stream(resp, agent))
        # 捕获 HTTPStatusError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except HTTPStatusError as exc:
            # 分支条件：exc.status 等于 400 且 文本 'stream_options' 属于 exc.body 且 从 body 读取键 文本 'stream_options'，缺失时得到 None。
            if exc.status == 400 and "stream_options" in exc.body and body.get("stream_options"):
                # 更新 agent._no_stream_options，写入 真值 True。
                agent._no_stream_options = True
                # 更新 body，采用 调用 self.body（agent） 得到的结果。
                body = self.body(agent)
                # agent.sending：执行sending，传入 body, 文本 'messages'。
                agent.sending(body, "messages")
                # 更新 out，采用 调用 _post（agent, url） 得到的结果。
                # 回调参数 resp：服务端响应对象；调用匿名函数时才传入。
                out = _post(agent, url, headers, body, lambda resp: self.read_stream(resp, agent))
            else:
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
        # 分支条件：调用 isinstance（out, dict） 得到的结果 且 文本 'output' 属于 out 且 文本 'usage' 属于 out。
        if isinstance(out, dict) and "output" in out and "usage" in out:   # assembled by read_stream
            # 将 out 返回给调用方；本函数到此结束。
            return out
        # A service that ignored "stream" answers with one JSON response, which must be a finished one.
        # 将 调用 self.from_json（调用 check_json_reply（out, 延后调用的匿名函数） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        # 回调参数 d：当前目录或记录；调用匿名函数时才传入。
        return self.from_json(check_json_reply(out, lambda d: bool(d.get("choices")) and isinstance(
            (d["choices"][0] or {}).get("message"), dict) and (d["choices"][0] or {}).get("finish_reason") is not None))

    # from_json：来自JSON；封装模型协议适配中的这一处理环节。
    # 参数 data：本次读写的数据。
    def from_json(self, data: dict[str, Any]) -> dict[str, Any]:
        # choice：选项；此处设为 从 data 读取键 'choices'，缺失时得到 None 或 包含 1 项的列表 中 0 对应的部分。
        choice = (data.get("choices") or [{}])[0]
        # msg：当前消息；此处设为 从 choice 读取键 文本 'message'，缺失时得到 None 或 空字典。
        msg = choice.get("message") or {}
        # out：逐步构建的输出；此处设为 按字段组织的字典。
        out: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
        # 分支条件：从 msg 读取键 文本 'tool_calls'，缺失时得到 None。
        if msg.get("tool_calls"):
            # 更新 out['tool_calls']，写入 msg 中 文本 'tool_calls' 对应的部分。
            out["tool_calls"] = msg["tool_calls"]
        # 分支条件：从 msg 读取键 文本 'reasoning_content'，缺失时得到 None 或 从 msg 读取键 文本 'reasoning'，缺失时得到 None。
        if msg.get("reasoning_content") or msg.get("reasoning"):
            # 更新 out['reasoning_content']，写入 从 msg 读取键 文本 'reasoning_content'，缺失时得到 None 或 从 msg 读取键 文本 'reas…。
            out["reasoning_content"] = msg.get("reasoning_content") or msg.get("reasoning")
        # 分支条件：从 msg 读取键 文本 'reasoning_details'，缺失时得到 None。
        if msg.get("reasoning_details"):
            # 更新 out['reasoning_details']，写入 msg 中 文本 'reasoning_details' 对应的部分。
            out["reasoning_details"] = msg["reasoning_details"]
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"output": out, "usage": self.usage(data.get("usage") or {}), "model": data.get("model"),
                "status": "incomplete" if choice.get("finish_reason") == "length" else "completed",
                "refusal": {"type": "refusal"} if msg.get("refusal") or choice.get("finish_reason") == "content_filter"
                else None,
                "incomplete_details": {"reason": "length"} if choice.get("finish_reason") == "length" else None}

    # usage：用量；封装模型协议适配中的这一处理环节。
    # 参数 u：当前用量或归一化进度。
    @staticmethod
    def usage(u: dict[str, Any]) -> dict[str, Any]:
        # details：细节；此处设为 从 u 读取键 文本 'prompt_tokens_details'，缺失时得到 None 或 空字典。
        details = u.get("prompt_tokens_details") or {}
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 转换成整数（从 details 读取键 'cached_tokens'，缺失时得到 None 或 从 u …）。
        cached = int(details.get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0)
        # written：缓存写入量或已写入数量；此处设为 转换成整数（从 details 读取键 'cache_write_tokens'，缺失时得到 None 或…）。
        written = int(details.get("cache_write_tokens") or 0)
        # out：逐步构建的输出；此处设为 按字段组织的字典。
        out: dict[str, Any] = {
            "input_tokens": int(u.get("prompt_tokens") or 0),
            "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written},
            "output_tokens": int(u.get("completion_tokens") or 0),
            "output_tokens_details": {"reasoning_tokens": int(
                (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)},
        }
        # 分支条件：调用 isinstance（从 u 读取键 文本 'cost'，缺失时得到 None, 包含 2 项的元组） 得到的结果。
        if isinstance(u.get("cost"), (int, float)):
            # 更新 out['cost_usd']，写入 转换成浮点数（u 中 文本 'cost' 对应的部分）。
            out["cost_usd"] = float(u["cost"])
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # read_stream：读取完整 SSE 生命周期；HTTP 200 后的错误事件与缺失结束事件仍按失败处理。
    # 参数 lines：文本行集合。
    # 参数 agent：当前 Agent 实例。
    def read_stream(self, lines: Any, agent: Any) -> dict[str, Any]:
        # content：消息或文件内容；此处设为 文本 ''。
        # reasoning：推理；此处设为 文本 ''。
        # model：模型标识；此处设为 空值 None。
        # finish：收尾；此处设为 空值 None。
        content, reasoning, model, finish = "", "", None, None
        # reasoning_details：推理细节；此处设为 空列表。
        reasoning_details: list[dict[str, Any]] = []
        # calls：本次工具调用集合；此处设为 空字典。
        calls: dict[int, dict[str, Any]] = {}
        # usage：用量；此处设为 空字典。
        usage: dict[str, Any] = {}
        # done：是否完成或已完成对象；此处设为 假值 False。
        done = False
        # started_reasoning：开始时间推理；此处设为 假值 False。
        started_reasoning = False
        # refused：拒绝；此处设为 假值 False。
        refused = False
        # 遍历 调用 iter_sse（lines） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 _event：当前事件。
        # 循环变量 data：本次读写的数据。
        for _event, data in iter_sse(lines):
            # 分支条件：移除首尾指定字符：data 等于 文本 '[DONE]'。
            if data.strip() == "[DONE]":
                # 更新 done，采用 真值 True。
                done = True
                # 结束当前循环，转到循环后面的处理。
                break
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # chunk：本次读到的数据片段；此处设为 解析 JSON 文本：json（data）。
                chunk = json.loads(data)
            # 捕获 json.JSONDecodeError，在此执行对应的处理策略。
            except json.JSONDecodeError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：从 chunk 读取键 文本 'error'，缺失时得到 None。
            if chunk.get("error"):
                # err：错误信息；此处设为 按 调用 isinstance（chunk 中 'error' 对应的部分, dict） 得… 选择两个候选值之一。
                err = chunk["error"] if isinstance(chunk["error"], dict) else {"message": str(chunk["error"])}
                # 抛出 调用 StreamFailure（从 err 读取键 'code'，缺失时得到 None 或 从 err 读取键 'type'，…） 得到的结果，让上层按错误路径处理。
                raise StreamFailure(err.get("code") or err.get("type"), json.dumps({"error": err}))
            # 更新 model，采用 从 chunk 读取键 文本 'model'，缺失时得到 None 或 model。
            model = chunk.get("model") or model
            # 分支条件：从 chunk 读取键 文本 'usage'，缺失时得到 None。
            if chunk.get("usage"):
                # 更新 usage，采用 chunk 中 文本 'usage' 对应的部分。
                usage = chunk["usage"]
            # 遍历 从 chunk 读取键 文本 'choices'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
            # 循环变量 choice：选项。
            for choice in chunk.get("choices") or []:
                # delta：delta；此处设为 从 choice 读取键 文本 'delta'，缺失时得到 None 或 空字典。
                delta = choice.get("delta") or {}
                # 更新 refused，采用 refused 或 转换成真假值（从 delta 读取键 'refusal'，缺失时得到 None）。
                refused = refused or bool(delta.get("refusal"))
                # 分支条件：从 delta 读取键 文本 'reasoning_details'，缺失时得到 None。
                if delta.get("reasoning_details"):
                    # _merge_stream_list：执行合并流式数据列表，传入 reasoning_details, delta 中 文本 'reasoning_details' 对应的部分。
                    _merge_stream_list(reasoning_details, delta["reasoning_details"])
                # 分支条件：从 delta 读取键 文本 'reasoning_content'，缺失时得到 None 或 从 delta 读取键 文本 'reasoning'，缺失时得到 None。
                if delta.get("reasoning_content") or delta.get("reasoning"):
                    # piece：片段；此处设为 从 delta 读取键 文本 'reasoning_content'，缺失时得到 None 或 从 delta 读取键 文本 'reasoning'，缺失…。
                    piece = delta.get("reasoning_content") or delta.get("reasoning")
                    # 分支条件：调用 isinstance（piece, str） 得到的结果。
                    if isinstance(piece, str):
                        # 分支条件：started_reasoning 不成立。
                        if not started_reasoning:
                            # 更新 started_reasoning，采用 真值 True。
                            started_reasoning = True
                            # agent._on_stream：执行响应流式数据，传入 文本 'response.reasoning_summary_part.added', 空字典。
                            agent._on_stream("response.reasoning_summary_part.added", {})
                        # 更新 reasoning：reasoning += piece；在原有值上应用本次变化。
                        reasoning += piece
                        # agent._on_stream：执行响应流式数据，传入 文本 'response.reasoning_summary_text.delta', 按字段组织的字典。
                        agent._on_stream("response.reasoning_summary_text.delta", {"delta": piece})
                # 分支条件：从 delta 读取键 文本 'content'，缺失时得到 None。
                if delta.get("content"):
                    # 更新 content：content += delta['content']；在原有值上应用本次变化。
                    content += delta["content"]
                    # agent._on_stream：执行响应流式数据，传入 文本 'response.output_text.delta', 按字段组织的字典。
                    agent._on_stream("response.output_text.delta", {"delta": delta["content"]})
                # 遍历 从 delta 读取键 文本 'tool_calls'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
                # 循环变量 tc：工具调用。
                for tc in delta.get("tool_calls") or []:
                    # slot：连接槽；此处设为 调用 calls.setdefault（转换成整数（从 tc 读取键 'index'，缺失时用 len(calls)）, 按字段组织的…） 得到的结果。
                    slot = calls.setdefault(int(tc.get("index", len(calls))),
                                            {"id": None, "type": "function", "function": {"name": "", "arguments": ""}})
                    # 更新 slot['id']，写入 从 tc 读取键 文本 'id'，缺失时得到 None 或 slot 中 文本 'id' 对应的部分。
                    slot["id"] = tc.get("id") or slot["id"]
                    # fn：待调用函数；此处设为 从 tc 读取键 文本 'function'，缺失时得到 None 或 空字典。
                    fn = tc.get("function") or {}
                    # 更新 slot['function']['name']：slot['function']['name'] += fn.get('name') or ''；在原有值上应用本次变化。
                    slot["function"]["name"] += fn.get("name") or ""
                    # 更新 slot['function']['arguments']：slot['function']['arguments'] += fn.get('arguments') or
                    # ''；在原有值上应用本次变化。
                    slot["function"]["arguments"] += fn.get("arguments") or ""
                    # Keep vendor tool-call fields (e.g. Gemini 2.5/3 `extra_content.google.thought_signature`).
                    # 遍历 调用 tc.items 得到的结果；逐项处理以保留条目之间的对应关系。
                    # 循环变量 k：遍历时的键或位置。
                    # 循环变量 v：遍历时对应的值。
                    for k, v in tc.items():
                        # 分支条件：k 不属于 包含 4 项的元组 且 v 不是同一对象 空值 None。
                        if k not in ("index", "id", "type", "function") and v is not None:
                            # 分支条件：调用 isinstance（v, dict） 得到的结果 且 调用 isinstance（从 slot 读取键 k，缺失时得到 None, dict） 得到的结果。
                            if isinstance(v, dict) and isinstance(slot.get(k), dict):
                                # 更新 slot[k]，写入 按字段组织的字典。
                                slot[k] = {**slot[k], **v}
                            else:
                                # 更新 slot[k]，写入 v。
                                slot[k] = v
                # 更新 finish，采用 从 choice 读取键 文本 'finish_reason'，缺失时得到 None 或 finish。
                finish = choice.get("finish_reason") or finish
        # 分支条件：done 不成立 且 finish 是同一对象 空值 None。
        if not done and finish is None:
            # 抛出 调用 StreamInterrupted（文本 'the stream ended before its final chun…） 得到的结果，让上层按错误路径处理。
            raise StreamInterrupted("the stream ended before its final chunk")
        # 分支条件：started_reasoning。
        if started_reasoning:
            # agent._on_stream：执行响应流式数据，传入 文本 'response.reasoning_summary_part.done', 空字典。
            agent._on_stream("response.reasoning_summary_part.done", {})
        # agent._on_stream：执行响应流式数据，传入 文本 'response.output_item.done', 空字典。
        agent._on_stream("response.output_item.done", {})
        # agent._on_stream：执行响应流式数据，传入 文本 'response.completed', 空字典。
        agent._on_stream("response.completed", {})
        # msg：当前消息；此处设为 按字段组织的字典。
        msg: dict[str, Any] = {"role": "assistant", "content": content or ("" if calls else None)}
        # 分支条件：calls。
        if calls:
            # 更新 msg['tool_calls']，写入 遍历并筛选后生成 calls[i]。
            # 推导式变量 i：从 sorted(calls) 逐项取得；仅在本推导式中使用。
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
            # 遍历 同时取得序号和元素（msg 中 文本 'tool_calls' 对应的部分）；逐项处理以保留条目之间的对应关系。
            # 循环变量 n：数量或长度。
            # 循环变量 c：当前字符或组件。
            for n, c in enumerate(msg["tool_calls"]):
                # 更新 c['id']，写入 c 中 文本 'id' 对应的部分 或 按变量插值得到的文本。
                c["id"] = c["id"] or f"call_{n}"
        # 分支条件：reasoning。
        if reasoning:
            # 更新 msg['reasoning_content']，写入 reasoning。
            msg["reasoning_content"] = reasoning
        # 分支条件：reasoning_details。
        if reasoning_details:
            # 更新 msg['reasoning_details']，写入 reasoning_details。
            msg["reasoning_details"] = reasoning_details
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"output": msg, "usage": self.usage(usage), "model": model,
                "status": "incomplete" if finish == "length" else "completed",
                "refusal": {"type": "refusal"} if refused or finish == "content_filter" else None,
                "incomplete_details": {"reason": "length"} if finish == "length" else None}

# ----------------------------------------------------------------------------------------------------------------- #
# Claude: adaptive thinking without block_binding (thinking blocks are kept with their signatures, and an edited
# transcript keeps them as it keeps reasoning items on GPT), the model's maximum output, harness notes as
# mid-conversation system messages, and prompt-cache breakpoints where the last requests ended. A response that a
# safety classifier stops ends the turn (agent.handle_refusal); it is never retried on another model.
# MAX_TOKENS：最大token常量，集中定义以保持各处使用一致；此处设为 128000。
MAX_TOKENS = 128000                    # max_output_tokens null = the model's maximum
# CACHE_BREAKPOINTS：缓存breakpoints常量，集中定义以保持各处使用一致；此处设为 4。
CACHE_BREAKPOINTS = 4                  # the API's limit per request, the top-level automatic breakpoint included
# Models that take mid-conversation system messages; the others get harness notes as user text.
# SYSTEM_MESSAGES：系统消息常量，集中定义以保持各处使用一致；此处设为 包含 9 项的元组。
SYSTEM_MESSAGES = ("claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5", "claude-haiku-5-5",
                   "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5", "claude-mythos")


# claude_name：claude名称；封装模型协议适配中的这一处理环节。
# 参数 model：模型标识。
def claude_name(model: Any) -> str:
    """The Claude model name inside a gateway's (my-gateway-claude-opus-5-5 -> claude-opus-5-5)."""
    # name：当前名称；此处设为 转换成文本（model 或 文本 ''）。
    name = str(model or "")
    # i：当前遍历位置；此处设为 调用 name.find（文本 'claude-'） 得到的结果。
    i = name.find("claude-")
    # 将 按 i 不小于 0 选择两个候选值之一 返回给调用方；本函数到此结束。
    return name[i:] if i >= 0 else name


# deployment：部署；封装模型协议适配中的这一处理环节。
# 参数 model：模型标识。
# 参数 accounts：账户集合。
def deployment(model: Any, accounts: Any) -> str:
    """The name a request carries for *model*. *accounts* (config "accounts") maps a gateway prefix to one account
    behind it; LiteLLM names that deployment <prefix without its dash>/<model>@<account>:
    {"gw-": "team-a"} sends gw-gpt-6-astra as gw/gpt-6-astra@team-a. Everything else (display, price,
    context window) keeps the configured name; a model under no listed prefix goes as it is."""
    # name：当前名称；此处设为 转换成文本（model 或 文本 ''）。
    name = str(model or "")
    # 遍历 按 调用 isinstance（accounts, dict） 得到的结果 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
    # 循环变量 prefix：前缀。
    # 循环变量 account：账户。
    for prefix, account in (accounts or {}).items() if isinstance(accounts, dict) else ():
        # 分支条件：prefix 且 account 且 调用 name.startswith（prefix） 得到的结果 且 计算长度（name） 大于 计算长度（prefix）。
        if prefix and account and name.startswith(prefix) and len(name) > len(prefix):
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{prefix.rstrip('-')}/{name[len(prefix):]}@{account}"
    # 将 name 返回给调用方；本函数到此结束。
    return name


# takes_system：takes系统；封装模型协议适配中的这一处理环节。
# 参数 model：模型标识。
def takes_system(model: str) -> bool:
    # name：当前名称；此处设为 转成小写便于比较：claude_name(model)。
    name = claude_name(model).lower()
    # 将 调用 name.startswith（SYSTEM_MESSAGES） 得到的结果 或 转换成真假值（从起始位置尝试正则匹配：re（'^claude-(?:opus|sonnet|haiku…
    # 返回给调用方；本函数到此结束。
    return name.startswith(SYSTEM_MESSAGES) or bool(
        re.match(r"^claude-(?:opus|sonnet|haiku|fable)-(?:[6-9]|\d{2,})", name)
    )


# NO_ADAPTIVE_THINKING：noadaptive思考常量，集中定义以保持各处使用一致；此处设为 包含 7 项的元组。
NO_ADAPTIVE_THINKING = ("claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5", "claude-opus-4-1", "claude-opus-4-0",
                        "claude-sonnet-4-0", "claude-3")


# VERTEX：vertex常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '(?P<root>https?://[^/]+/v1)/projects/(…） 得到的结果。
VERTEX = re.compile(r"(?P<root>https?://[^/]+/v1)/projects/(?P<project>[^/]+)/locations/(?P<location>[^/]+)/?")


# anthropic_client：anthropic客户端；封装模型协议适配中的这一处理环节。
# 参数 api_key：服务访问密钥。
# 参数 base_url：基础URL。
# 参数 max_retries：最大重试。
# 参数 timeout：允许等待的最长时间。
# 参数 google：Google认证。
def anthropic_client(api_key: str, base_url: str, max_retries: int = 0, timeout: float = 300,
                     google: bool = False) -> Any:
    """An SDK client. Loopback addresses (a local gateway, a test double) never go through a proxy: the SDK mounts the
    system proxy for every host, and unlike urllib it ignores the macOS proxy exception list, so 127.0.0.1 would be
    sent to the proxy. A mount of None is httpx's own "no proxy" rule (the same one NO_PROXY produces).

    *google*: *api_key* is a Google access token and *base_url* a Vertex AI location
    (https://aiplatform.googleapis.com/v1/projects/<project>/locations/<location>); the SDK's Vertex client puts
    the model in the path and the API version in the body."""
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import anthropic
    # kwargs：按名称传入的附加参数字典；此处设为 按字段组织的字典。
    kwargs: dict[str, Any] = {"base_url": base_url, "max_retries": max_retries, "timeout": timeout}
    # 分支条件：urllib.parse.urlsplit(base_url).hostname 属于 包含 3 项的元组。
    if urllib.parse.urlsplit(base_url).hostname in ("127.0.0.1", "localhost", "::1"):
        # 更新 kwargs['http_client']，写入 调用 anthropic.DefaultHttpxClient 得到的结果。
        kwargs["http_client"] = anthropic.DefaultHttpxClient(
            mounts={"all://127.0.0.1": None, "all://localhost": None, "all://[::1]": None})
    # vertex：vertex；此处设为 按 google 选择两个候选值之一。
    vertex = VERTEX.fullmatch(base_url) if google else None
    # 分支条件：google 且 vertex 不成立。
    if google and not vertex:
        # 抛出 调用 ValueError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise ValueError(f"{base_url} is not a Vertex AI address like "
                         "https://aiplatform.googleapis.com/v1/projects/<project>/locations/global")
    # 分支条件：vertex。
    if vertex:
        # 将 调用 anthropic.AnthropicVertex 得到的结果 返回给调用方；本函数到此结束。
        return anthropic.AnthropicVertex(access_token=api_key, project_id=vertex["project"],
                                         region=vertex["location"], **{**kwargs, "base_url": vertex["root"]})
    # 将 调用 anthropic.Anthropic 得到的结果 返回给调用方；本函数到此结束。
    return anthropic.Anthropic(api_key=api_key, **kwargs)


# Anthropic：Anthropic Messages 适配器：处理内容块、推理签名和缓存断点。
class Anthropic:
    """Claude through the Messages API, using the official `anthropic` SDK. The transcript is the `messages` list
    (assistant turns are kept exactly as returned, thinking blocks and signatures included)."""

    # name：当前名称；此处设为 ANTHROPIC。
    name = ANTHROPIC
    # api_base：模型服务地址；此处设为 文本 'https://api.anthropic.com'。
    api_base = "https://api.anthropic.com"
    # api_key_env：API键环境；此处设为 文本 'ANTHROPIC_API_KEY'。
    api_key_env = "ANTHROPIC_API_KEY"
    # image_part：图片片段；此处设为 文本 'an image block'。
    image_part = "an image block"

    # user：用户；封装模型协议适配中的这一处理环节。
    # 参数 parts：拆分后的内容片段。
    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        # content：消息或文件内容；此处设为 空列表。
        content = []
        # 遍历 parts；逐项处理以保留条目之间的对应关系。
        # 循环变量 p：当前路径或处理对象。
        for p in parts:
            # 分支条件：从 p 读取键 'type'，缺失时得到 None 等于 文本 'input_image' 且 调用 _data_url（转换成文本（p.get('image_url', '')）） 得到的结果。
            if p.get("type") == "input_image" and _data_url(str(p.get("image_url", ""))):
                # media：media；此处设为 调用 _data_url（转换成文本（p 中 'image_url' 对应的部分）） 得到的结果。
                # data：本次读写的数据；此处设为 调用 _data_url（转换成文本（p 中 'image_url' 对应的部分）） 得到的结果。
                media, data = _data_url(str(p["image_url"]))  # type: ignore[misc]
                # content.append：追加到集合，留给后续步骤处理。
                content.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
            else:
                # content.append：追加到集合，留给后续步骤处理。
                content.append({"type": "text", "text": p.get("text", "")})
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "user", "content": content}

    # note：说明；封装模型协议适配中的这一处理环节。
    # 参数 text：当前文本。
    def note(self, text: str) -> dict[str, Any]:
        # A text block after the tool results, earlier copies left in place: append-only, so later thinking stays valid.
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "user", "content": [{"type": "text", "text": text}]}

    # add_note：加入说明；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 text：当前文本。
    def add_note(self, agent: Any, text: str) -> None:
        """A mid-conversation system message where the model takes one: only after a user message (one right after a
        system message is merged into it). Anywhere else the note is user text."""
        # items：待处理条目列表；此处设为 agent.items。
        items = agent.items
        # last：最后一项或上次状态；此处设为 按 items 选择两个候选值之一。
        last = items[-1] if items else {}
        # system：系统；此处设为 调用 takes_system（agent.cfg 中 文本 'model' 对应的部分） 得到的结果。
        system = takes_system(agent.cfg["model"])
        # 分支条件：system 且 从 last 读取键 'role'，缺失时得到 None 等于 文本 'system' 且 调用 isinstance（从 last 读取键 'content'，缺失时得到 Non…。
        if system and last.get("role") == "system" and isinstance(last.get("content"), str):
            # 更新 last['content']：last['content'] += '\n' + text；在原有值上应用本次变化。
            last["content"] += "\n" + text
        # 分支条件：system 且 从 last 读取键 'role'，缺失时得到 None 等于 文本 'user'。
        elif system and last.get("role") == "user":
            # items.append：追加到集合，留给后续步骤处理。
            items.append({"role": "system", "content": text})
        else:
            # items.append：追加到集合，留给后续步骤处理。
            items.append(self.note(text))

    # pair_calls：为未完成调用补上结果，恢复 API 要求的消息配对结构。
    # 参数 items：待处理条目列表。
    # 参数 text：当前文本。
    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Missing results go in a user message right after their assistant message. On the wire it is joined with
        the results that follow (joined_results), and the API merges it with a user message after it, so the
        tool_result blocks come first, as they must."""
        # missing：缺失项；此处设为 构造去重集合（调用 self.open_calls（items） 得到的结果）。
        missing = set(self.open_calls(items))
        # added：新加入的内容；此处设为 0。
        added = 0
        # i：当前遍历位置；此处设为 0。
        i = 0
        # 循环条件：i 小于 计算长度（items）；退出由条件变化、break 或返回控制。
        while i < len(items):
            # content：消息或文件内容；此处设为 从 items[i] 读取键 文本 'content'，缺失时得到 None。
            content = items[i].get("content")
            # ids：ids；此处设为 按 items[i].get('role') 等于 'assistant' 且 调用 isi… 选择两个候选值之一。
            # 推导式变量 b：从 content 逐项取得；仅在本推导式中使用。
            ids = [b.get("id") for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] \
                if items[i].get("role") == "assistant" and isinstance(content, list) else []
            # blocks：内容块列表；此处设为 遍历并筛选后生成 {'type': 'tool_result', 'tool_use_id': t, 'cont…。
            # 推导式变量 t：从 ids 逐项取得；仅在本推导式中使用。
            blocks = [{"type": "tool_result", "tool_use_id": t, "content": text, "is_error": True}
                      for t in ids if t in missing]
            # 分支条件：blocks。
            if blocks:
                # items.insert：执行插入，传入 由 i + 1 计算得到的值, 按字段组织的字典。
                items.insert(i + 1, {"role": "user", "content": blocks})
                # 更新 added：added += len(blocks)；在原有值上应用本次变化。
                added += len(blocks)
                # 更新 i：i += 1；在原有值上应用本次变化。
                i += 1
            # 更新 i：i += 1；在原有值上应用本次变化。
            i += 1
        # 将 added 返回给调用方；本函数到此结束。
        return added

    # cache_points：在近期请求边界选择缓存断点；编辑靠后的历史时仍可能复用前面的缓存前缀。
    # 参数 ends：结束位置。
    # 参数 messages：消息列表。
    @staticmethod
    def cache_points(ends: list[int], messages: list[dict[str, Any]]) -> list[int]:
        """Messages that get an explicit prompt-cache breakpoint: where each of the last three requests ended.

        The top-level automatic breakpoint caches every request whole, but a read only finds an entry written at an
        earlier breakpoint within about 20 blocks. When the transcript is edited near its end (the model swapping images
        in and out through transcript.json), the last request's entry no longer matches and the edit is usually
        further back than that, so the whole prefix would be written again at the cache-write price. A breakpoint
        where each earlier request ended leaves an entry from before the edit. Breakpoints already in the transcript
        count against the API's limit."""
        # cacheable：cacheable；封装模型协议适配中的这一处理环节。
        # 参数 m：当前元数据或正则匹配结果。
        def cacheable(m: dict[str, Any]) -> bool:
            # c：当前字符或组件；此处设为 从 m 读取键 文本 'content'，缺失时得到 None。
            c = m.get("content")
            # 分支条件：从 m 读取键 'role'，缺失时得到 None 不属于 包含 2 项的元组 或 调用 isinstance（c, list） 得到的结果 不成立 或 c 不成立。
            if m.get("role") not in ("user", "assistant") or not isinstance(c, list) or not c:
                # 将 假值 False 返回给调用方；本函数到此结束。
                return False
            # last：最后一项或上次状态；此处设为 c 中 -1 对应的部分。
            last = c[-1]
            # 将 调用 isinstance（last, dict） 得到的结果 且 从 last 读取键 'type'，缺失时得到 None 不属于 包含 2 项的元组 且 last.get('type')…
            # 返回给调用方；本函数到此结束。
            return (isinstance(last, dict) and last.get("type") not in ("thinking", "redacted_thinking")
                    and not (last.get("type") == "text" and not last.get("text")) and "cache_control" not in last)
        # used：已消耗的额度；此处设为 调用 sum（遍历并筛选后生成 1） 得到的结果。
        # 推导式变量 m：从 messages 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 m['content'] 逐项取得；仅在本推导式中使用。
        used = sum(1 for m in messages if isinstance(m.get("content"), list)
                   for b in m["content"] if isinstance(b, dict) and "cache_control" in b)
        # points：断点；此处设为 空列表。
        points: list[int] = []
        # 遍历 排序后生成新列表（构造去重集合（ends））；逐项处理以保留条目之间的对应关系。
        # 循环变量 end：结束位置。
        for end in sorted(set(ends), reverse=True):
            # 分支条件：计算长度（points） 不小于 由 CACHE_BREAKPOINTS - 1 - used 计算得到的值。
            if len(points) >= CACHE_BREAKPOINTS - 1 - used:
                # 结束当前循环，转到循环后面的处理。
                break
            # i：当前遍历位置；此处设为 调用 min（由 end - 1 计算得到的值, 由 len(messages) - 2 计算得到的值） 得到的结果。
            i = min(end - 1, len(messages) - 2)       # the final message has the automatic breakpoint
            # 循环条件：i 不小于 0 且 调用 cacheable（messages[i]） 得到的结果 不成立；退出由条件变化、break 或返回控制。
            while i >= 0 and not cacheable(messages[i]):
                # 更新 i：i -= 1；在原有值上应用本次变化。
                i -= 1
            # 分支条件：i 不小于 0 且 i 不属于 points。
            if i >= 0 and i not in points:
                # points.append：追加到集合，留给后续步骤处理。
                points.append(i)
        # 将 排序后生成新列表（points） 返回给调用方；本函数到此结束。
        return sorted(points)

    # tool_result：用调用标识包装工具结果，使模型能把输出与先前调用关联。
    # 参数 call_id：关联工具请求与结果的唯一标识。
    # 参数 output：输出内容。
    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": output}]}

    # clean_block：清理内容块；封装模型协议适配中的这一处理环节。
    # 参数 block：当前内容块。
    @staticmethod
    def clean_block(block: dict[str, Any]) -> dict[str, Any]:
        # 将 遍历并筛选后生成 v 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 block.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 block.items() 逐项取得；仅在本推导式中使用。
        return {k: v for k, v in block.items() if v is not None}

    # digest：把服务商响应拆为新增历史、工具调用和回复文字，让主循环不依赖协议细节。
    # 参数 resp：服务端响应对象。
    # 参数 keep_reasoning：保留推理。
    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        # blocks：内容块列表；此处设为 遍历并筛选后生成 self.clean_block(b)。
        # 推导式变量 b：从 resp.get('output') or [] 逐项取得；仅在本推导式中使用。
        blocks = [self.clean_block(b) for b in resp.get("output") or []
                  if keep_reasoning or b.get("type") not in ("thinking", "redacted_thinking")]
        # text：当前文本；此处设为 拼接片段：''（遍历并筛选后生成 b.get('text', '')）。
        # 推导式变量 b：从 blocks 逐项取得；仅在本推导式中使用。
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        # calls：本次工具调用集合；此处设为 空列表。
        calls = []
        # cut：截断或切分位置；此处设为 从 resp 读取键 文本 'stop_reason'，缺失时得到 None 属于 包含 2 项的元组。
        cut = resp.get("stop_reason") in ("max_tokens", "refusal")
        # 遍历 blocks；逐项处理以保留条目之间的对应关系。
        # 循环变量 b：第二个操作数或当前对象。
        for b in blocks:
            # 分支条件：从 b 读取键 文本 'type'，缺失时得到 None 等于 文本 'tool_use'。
            if b.get("type") == "tool_use":
                # calls.append：追加到集合，留给后续步骤处理。
                calls.append({"call_id": b.get("id"), "name": b.get("name"), "arguments": json.dumps(b.get("input")),
                              "invalid": "the response was cut off before this call was complete; it was not run"
                              if cut else None})
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return ([{"role": "assistant", "content": blocks}] if blocks else []), calls, text

    # open_calls：找出没有对应结果的工具调用，用于中断恢复。
    # 参数 items：待处理条目列表。
    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        # answered：已响应；此处设为 遍历并筛选后生成 b.get('tool_use_id')。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 i['content'] 逐项取得；仅在本推导式中使用。
        answered = {b.get("tool_use_id") for i in items if i.get("role") == "user" and isinstance(i.get("content"), list)
                    for b in i["content"] if isinstance(b, dict) and b.get("type") == "tool_result"}
        # 将 遍历并筛选后生成 b.get('id') 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 i['content'] 逐项取得；仅在本推导式中使用。
        return [b.get("id") for i in items if i.get("role") == "assistant" and isinstance(i.get("content"), list)
                for b in i["content"] if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") not in answered]

    # strip_images：移除被拒绝的图片输入，防止同一坏图片导致后续请求持续失败。
    # 参数 items：待处理条目列表。
    def strip_images(self, items: list[dict[str, Any]]) -> int:
        # removed：被移除的条目或数量；此处设为 0。
        removed = 0

        # clean：清理；封装模型协议适配中的这一处理环节。
        # 参数 content：消息或文件内容。
        def clean(content: list[Any]) -> list[Any]:
            # 声明 removed 使用外层已有绑定，赋值将更新共享状态。
            nonlocal removed
            # out：逐步构建的输出；此处设为 空列表。
            out = []
            # 遍历 content；逐项处理以保留条目之间的对应关系。
            # 循环变量 b：第二个操作数或当前对象。
            for b in content:
                # 分支条件：调用 isinstance（b, dict） 得到的结果 且 从 b 读取键 'type'，缺失时得到 None 等于 文本 'image'。
                if isinstance(b, dict) and b.get("type") == "image":
                    # 更新 removed：removed += 1；在原有值上应用本次变化。
                    removed += 1
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({"type": "text", "text": IMAGE_REMOVED})
                # 分支条件：调用 isinstance（b, dict） 得到的结果 且 从 b 读取键 'type'，缺失时得到 None 等于 文本 'tool_result' 且 调用 isinstance（从
                # b 读取…。
                elif isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({**b, "content": clean(b["content"])})
                else:
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append(b)
            # 将 out 返回给调用方；本函数到此结束。
            return out

        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items:
            # 分支条件：调用 isinstance（从 it 读取键 文本 'content'，缺失时得到 None, list） 得到的结果。
            if isinstance(it.get("content"), list):
                # 更新 it['content']，写入 调用 clean（it 中 文本 'content' 对应的部分） 得到的结果。
                it["content"] = clean(it["content"])
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # strip_reasoning：移除 API 拒绝的历史推理块，让切换模型后的会话有机会继续。
    # 参数 items：待处理条目列表。
    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        # removed：被移除的条目或数量；此处设为 0。
        removed = 0
        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 it：当前条目或迭代器。
        for it in items:
            # 分支条件：从 it 读取键 'role'，缺失时得到 None 等于 文本 'assistant' 且 调用 isinstance（从 it 读取键 'content'，缺失时得到 None, list）
            # 得…。
            if it.get("role") == "assistant" and isinstance(it.get("content"), list):
                # kept：保留下来的条目；此处设为 遍历并筛选后生成 b。
                # 推导式变量 b：从 it['content'] 逐项取得；仅在本推导式中使用。
                kept = [b for b in it["content"] if not (isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))]
                # 更新 removed：removed += len(it['content']) - len(kept)；在原有值上应用本次变化。
                removed += len(it["content"]) - len(kept)
                # 更新 it['content']，写入 kept。
                it["content"] = kept
        # 将 removed 返回给调用方；本函数到此结束。
        return removed

    # sendable：sendable；封装模型协议适配中的这一处理环节。
    # 参数 items：待处理条目列表。
    @staticmethod
    def sendable(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What of the transcript can go out; the transcript itself keeps everything. The API rejects a thinking block
        without its signature (a reply cut off mid-thinking), redacted thinking without data and an empty text block,
        and a message left with no content; any of them would fail every later request of the session."""
        # ok：ok；封装模型协议适配中的这一处理环节。
        # 参数 b：第二个操作数或当前对象。
        def ok(b: Any) -> bool:
            # 分支条件：调用 isinstance（b, dict） 得到的结果 不成立。
            if not isinstance(b, dict):
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True
            # kind：条目或事件类型；此处设为 从 b 读取键 文本 'type'，缺失时得到 None。
            kind = b.get("type")
            # 分支条件：kind 等于 文本 'thinking'。
            if kind == "thinking":
                # 将 转换成真假值（从 b 读取键 文本 'signature'，缺失时得到 None） 返回给调用方；本函数到此结束。
                return bool(b.get("signature"))
            # 分支条件：kind 等于 文本 'redacted_thinking'。
            if kind == "redacted_thinking":
                # 将 转换成真假值（从 b 读取键 文本 'data'，缺失时得到 None） 返回给调用方；本函数到此结束。
                return bool(b.get("data"))
            # 分支条件：kind 等于 文本 'text'。
            if kind == "text":
                # 将 转换成真假值（从 b 读取键 文本 'text'，缺失时得到 None） 返回给调用方；本函数到此结束。
                return bool(b.get("text"))
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # out：逐步构建的输出；此处设为 空列表。
        out = []
        # 遍历 items；逐项处理以保留条目之间的对应关系。
        # 循环变量 m：当前元数据或正则匹配结果。
        for m in items:
            # c：当前字符或组件；此处设为 从 m 读取键 文本 'content'，缺失时得到 None。
            c = m.get("content")
            # 分支条件：调用 isinstance（c, list） 得到的结果。
            if isinstance(c, list):
                # kept：保留下来的条目；此处设为 遍历并筛选后生成 b。
                # 推导式变量 b：从 c 逐项取得；仅在本推导式中使用。
                kept = [b for b in c if ok(b)]
                # 分支条件：kept 不成立。
                if not kept:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 更新 m，采用 按 计算长度（kept） 等于 计算长度（c） 选择两个候选值之一。
                m = m if len(kept) == len(c) else {**m, "content": kept}
            # 分支条件：c 不成立。
            elif not c:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # out.append：追加到集合，留给后续步骤处理。
            out.append(m)
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # joined_results：joined结果；封装模型协议适配中的这一处理环节。
    # 参数 messages：消息列表。
    @staticmethod
    def joined_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Consecutive user messages made only of tool results go out as one; the transcript keeps one per result.
        Anthropic's API joins them itself. An Anthropic-compatible endpoint that does not finds the later results of
        parallel calls missing from the message after the calls and refuses every request of the session."""
        # results：结果；封装模型协议适配中的这一处理环节。
        # 参数 m：当前元数据或正则匹配结果。
        def results(m: dict[str, Any]) -> bool:
            # c：当前字符或组件；此处设为 从 m 读取键 文本 'content'，缺失时得到 None。
            c = m.get("content")
            # 将 从 m 读取键 'role'，缺失时得到 None 等于 文本 'user' 且 调用 isinstance（c, list） 得到的结果 且 转换成真假值（c） 且 调用 all（遍历并筛…
            # 返回给调用方；本函数到此结束。
            # 推导式变量 b：从 c 逐项取得；仅在本推导式中使用。
            return (m.get("role") == "user" and isinstance(c, list) and bool(c)
                    and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in c))
        # out：逐步构建的输出；此处设为 空列表。
        out: list[dict[str, Any]] = []
        # 遍历 messages；逐项处理以保留条目之间的对应关系。
        # 循环变量 m：当前元数据或正则匹配结果。
        for m in messages:
            # 分支条件：out 且 调用 results（m） 得到的结果 且 调用 results（out 中 -1 对应的部分） 得到的结果。
            if out and results(m) and results(out[-1]):
                # 更新 out[-1]，写入 按字段组织的字典。
                out[-1] = {**out[-1], "content": out[-1]["content"] + m["content"]}
            else:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(m)
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # tools：工具；封装模型协议适配中的这一处理环节。
    # 参数 specs：协议定义。
    def tools(self, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Streamed requests: tool inputs (patches can be long) stream as generated; they are validated before running.
        # 将 遍历并筛选后生成 {'name': t['name'], 'description': t['descripti… 返回给调用方；本函数到此结束。
        # 推导式变量 t：从 specs 逐项取得；仅在本推导式中使用。
        return [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"],
                 "eager_input_streaming": True} for t in specs]

    # valid_image_source：有效图片来源；封装模型协议适配中的这一处理环节。
    # 参数 source：原始来源。
    @staticmethod
    def valid_image_source(source: Any) -> bool:
        """Check the source schema, not the payload: existing API-native images must keep their bytes and URLs."""
        # 分支条件：调用 isinstance（source, dict） 得到的结果 不成立。
        if not isinstance(source, dict):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 分支条件：从 source 读取键 文本 'type'，缺失时得到 None 等于 文本 'url'。
        if source.get("type") == "url":
            # 将 调用 isinstance（从 source 读取键 'url'，缺失时得到 None, str） 得到的结果 且 转换成真假值（source 中 'url' 对应的部分） 返回给调用方；本函数到此结束。
            return isinstance(source.get("url"), str) and bool(source["url"])
        # 将 从 source 读取键 'type'，缺失时得到 None 等于 文本 'base64' 且 从 source 读取键 'media_type'，缺失时得到 None 属于 包含 4 项的…
        # 返回给调用方；本函数到此结束。
        return (source.get("type") == "base64"
                and source.get("media_type") in ("image/png", "image/jpeg", "image/gif", "image/webp")
                and isinstance(source.get("data"), str) and bool(source["data"]))

    # materialize_images：materialize图片；封装模型协议适配中的这一处理环节。
    # 参数 items：待处理条目列表。
    # 参数 workdir：任务工作目录。
    def materialize_images(self, items: list[dict[str, Any]], workdir: str) -> list[dict[str, Any]]:
        """Resolve local image blocks only on the wire, so a bad attachment cannot poison later turns."""
        # image：图片；封装模型协议适配中的这一处理环节。
        # 参数 block：当前内容块。
        def image(block: dict[str, Any]) -> dict[str, Any]:
            # 分支条件：调用 self.valid_image_source（从 block 读取键 文本 'source'，缺失时得到 None） 得到的结果。
            if self.valid_image_source(block.get("source")):
                # 将 block 返回给调用方；本函数到此结束。
                return block
            # cache：缓存条目或缓存设置；此处设为 按 文本 'cache_control' 属于 block 选择两个候选值之一。
            cache = {"cache_control": block["cache_control"]} if "cache_control" in block else {}

            # unavailable：unavailable；封装模型协议适配中的这一处理环节。
            # 参数 reason：状态或错误原因。
            def unavailable(reason: str) -> dict[str, Any]:
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"type": "text", "text": "[harness] image not sent: " + reason, **cache}

            # raw：尚未解析或规范化的原始输入；此处设为 从 block 读取键 文本 'path'，缺失时得到 None。
            raw = block.get("path")
            # 分支条件：调用 isinstance（raw, str） 得到的结果 不成立 或 raw 不成立。
            if not isinstance(raw, str) or not raw:
                # 将 调用 unavailable（文本 'missing or invalid source and no local…） 得到的结果 返回给调用方；本函数到此结束。
                return unavailable("missing or invalid source and no local image path.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # data：本次读写的数据；此处设为 调用 imagefiles.local_data（raw, 构造路径对象（workdir）） 得到的结果。
                data = imagefiles.local_data(raw, Path(workdir))
                # mime：内容的媒体类型；此处设为 调用 image_mime（data） 得到的结果。
                mime = image_mime(data)
            # 捕获 (OSError, ValueError, RuntimeError)，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except (OSError, ValueError, RuntimeError) as exc:
                # 将 调用 unavailable（转换成文本（exc）） 得到的结果 返回给调用方；本函数到此结束。
                return unavailable(str(exc))
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"type": "image", "source": {"type": "base64", "media_type": mime,
                                               "data": base64.b64encode(data).decode("ascii")}, **cache}

        # content：内容；封装模型协议适配中的这一处理环节。
        # 参数 blocks：内容块列表。
        def content(blocks: list[Any]) -> list[Any]:
            # out：逐步构建的输出；此处设为 空列表。
            out = []
            # 遍历 blocks；逐项处理以保留条目之间的对应关系。
            # 循环变量 b：第二个操作数或当前对象。
            for b in blocks:
                # 分支条件：调用 isinstance（b, dict） 得到的结果 且 从 b 读取键 'type'，缺失时得到 None 等于 文本 'image'。
                if isinstance(b, dict) and b.get("type") == "image":
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append(image(b))
                # 分支条件：调用 isinstance（b, dict） 得到的结果 且 从 b 读取键 'type'，缺失时得到 None 等于 文本 'tool_result' 且 调用 isinstance（从
                # b 读取…。
                elif isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({**b, "content": content(b["content"])})
                else:
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append(b)
            # 将 out 返回给调用方；本函数到此结束。
            return out

        # 将 遍历并筛选后生成 {**m, 'content': content(m['content'])} if isin… 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 items 逐项取得；仅在本推导式中使用。
        return [{**m, "content": content(m["content"])} if isinstance(m.get("content"), list) else m for m in items]

    # params：params；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    def params(self, agent: Any) -> dict[str, Any]:
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # model：模型标识；此处设为 cfg 中 文本 'model' 对应的部分。
        model = cfg["model"]
        # old：旧值或旧状态；此处设为 调用 claude_name(model).startswith（NO_ADAPTIVE_THINKING） 得到的结果。
        old = claude_name(model).startswith(NO_ADAPTIVE_THINKING)
        # max_tokens：最大的 token 数；此处设为 转换成整数（从 cfg 读取键 'max_output_tokens'，缺失时得到 None 或 按 ol…）。
        max_tokens = int(cfg.get("max_output_tokens") or (64000 if old else MAX_TOKENS))
        # messages：消息列表；此处设为 调用 self.materialize_images（调用 self.joined_results（调用 self.sendable（imagefi…） …。
        messages = self.materialize_images(self.joined_results(self.sendable(imagefiles.outgoing(agent, self.name))),
                                           cfg.get("workdir") or "/app")
        # system：系统；此处设为 调用 takes_system（model） 得到的结果。
        system = takes_system(model)
        # A system message must precede an assistant message or end the list. One that does not (the person's next
        # message, or an item the model appended to its transcript, follows it), and every one on a model that takes
        # none, goes as user text on the wire; the transcript keeps it as it is.
        # 更新 messages，采用 遍历并筛选后生成 dict(m, role='user') if m.get('role') == 'syste…。
        # 推导式变量 i：从 enumerate(messages) 逐项取得；仅在本推导式中使用。
        # 推导式变量 m：从 enumerate(messages) 逐项取得；仅在本推导式中使用。
        messages = [dict(m, role="user") if m.get("role") == "system" and not (
            system and (i + 1 == len(messages) or messages[i + 1].get("role") == "assistant")) else m
            for i, m in enumerate(messages)]
        # params：调用参数；此处设为 按字段组织的字典。
        params: dict[str, Any] = {
            "model": deployment(model, cfg.get("accounts")), "max_tokens": max_tokens, "system": agent.prompt, "messages": messages,
            "tools": self.tools(agent.tools), "cache_control": {"type": "ephemeral"},
        }
        # effort：推理强度；此处设为 转换成文本（从 cfg 读取键 'reasoning_effort'，缺失时得到 None 或 文本 'm…）。
        effort = str(cfg.get("reasoning_effort") or "medium")
        # 分支条件：old 不成立 且 effort 属于 包含 2 项的元组。
        if not old and effort in ("none", "off"):    # Claude has no "none" effort: thinking is turned off instead
            # 更新 params['thinking']，写入 按字段组织的字典。
            params["thinking"] = {"type": "disabled"}
        # 分支条件：old 不成立。
        elif not old:
            # thinking：思考；此处设为 按字段组织的字典。
            thinking: dict[str, Any] = {"type": "adaptive"}
            # 分支条件：从 cfg 读取键 文本 'reasoning_summary'，缺失时得到 None。
            if cfg.get("reasoning_summary"):
                # 更新 thinking['display']，写入 文本 'summarized'。
                thinking["display"] = "summarized"
            # 更新 params['thinking']，写入 thinking。
            params["thinking"] = thinking
            # 更新 params['output_config']，写入 按字段组织的字典。
            params["output_config"] = {"effort": effort}
        # 分支条件：从 cfg 读取键 文本 'parallel_tool_calls'，缺失时用 真值 True 不成立。
        if not cfg.get("parallel_tool_calls", True):
            # 更新 params['tool_choice']，写入 按字段组织的字典。
            params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        # 将 params 返回给调用方；本函数到此结束。
        return params

    # send：按当前协议发送模型请求，并归一化响应与用量。
    # 参数 agent：当前 Agent 实例。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：条目或事件类型。
    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
            import anthropic
        # 捕获 ImportError，在此执行对应的处理策略。
        except ImportError:
            # 抛出 调用 HTTPStatusError（400, 序列化为 JSON 文本：json（按字段组织的字典）） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(400, json.dumps({"error": {"message": "the Anthropic provider needs the anthropic "
                                                             "package: pip install anthropic"}})) from None
        # 分支条件：token 不成立。
        if not token:
            # env：子进程环境变量；此处设为 调用 key_env（agent.cfg, self） 得到的结果。
            env = key_env(agent.cfg, self)
            # need：需要；此处设为 按 env 选择两个候选值之一。
            need = f"set {env}" if env else 'name the variable that holds the key for this address ("api_key_env")'
            # 抛出 调用 HTTPStatusError（401, 序列化为 JSON 文本：json（按字段组织的字典）） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(401, json.dumps({"error": {"type": "authentication_error", "message": need}}))
        # client：客户端实例或客户端标识；此处设为 调用 anthropic_client（token, 转换成文本（agent.cfg.get('api_base') 或 self.a…） 得到的结果。
        client = anthropic_client(token, str(agent.cfg.get("api_base") or self.api_base),
                                  timeout=response_timeout(agent), google=agent.cfg.get("auth") == "google")
        # params：调用参数；此处设为 调用 self.params（agent） 得到的结果。
        params = self.params(agent)
        # points：断点；此处设为 调用 self.cache_points（agent.request_ends, params 中 文本 'messages' 对应的部分） 得到的结果。
        points = self.cache_points(agent.request_ends, params["messages"])
        # agent.sending：执行sending，传入 params, 文本 'messages', points。
        agent.sending(params, "messages", points)  # the SDK's own serialization may differ from json.dumps(params)
        # wire：实际发送到服务商的请求结构；此处设为 按 points 选择两个候选值之一。
        wire = {**params, "messages": mark_cache_points(params["messages"], points)} if points else params
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：调用 _SocketTracker（agent） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
            with _SocketTracker(agent) as tracker:
                # _hook_httpx_sockets：执行hookhttpxsockets，传入 client, tracker。
                _hook_httpx_sockets(client, tracker)
                # started：开始时间；此处设为 读取不受系统校时影响的计时值：time。
                started = time.monotonic()  # generation time counts against the cache lifetime
                # 进入受管理区域：调用 client.beta.messages.stream 得到的结果；退出时由上下文管理器收尾。
                # 区域变量 stream：流式连接。
                with client.beta.messages.stream(**wire) as stream:
                    # 更新 agent._response_started，写入 真值 True。
                    agent._response_started = True
                    # 更新 agent._resp，写入 stream。
                    agent._resp = stream
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # kinds：kinds；此处设为 空字典。
                        kinds: dict[int, str] = {}
                        # The SDK drops ping events and SSE comments, so only reply events reach this loop.
                        # 进入受管理区域：调用 _StallWatch（tracker, 调用 stall_timeout（agent） 得到的结果） 得到的结果；退出时由上下文管理器收尾。
                        # 区域变量 watch：监视器。
                        with _StallWatch(tracker, stall_timeout(agent)) as watch:
                            # 遍历 stream；逐项处理以保留条目之间的对应关系。
                            # 循环变量 event：当前事件。
                            for event in stream:
                                # watch.data：执行数据，传入 。
                                watch.data()
                                # self.relay：执行relay，传入 agent, event, kinds。
                                self.relay(agent, event, kinds)
                            # watch.ended：执行结束状态，传入 。
                            watch.ended()
                        # msg：当前消息；此处设为 调用 stream.get_final_message 得到的结果。
                        msg = stream.get_final_message()
                    finally:
                        # 更新 agent._resp，写入 空值 None。
                        agent._resp = None
        # 捕获 anthropic.APIStatusError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except anthropic.APIStatusError as exc:
            # body：请求、响应或文档正文；此处设为 按 调用 isinstance（exc.body, 包含 2 项的元组） 得到的结果 选择两个候选值之一。
            body = json.dumps(exc.body) if isinstance(exc.body, (dict, list)) else str(exc.body or exc.message)
            # 抛出 调用 HTTPStatusError（exc.status_code, body） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(exc.status_code, body, _retry_after(getattr(exc.response, "headers", None))) from None
        # 捕获 anthropic.APITimeoutError，在此执行对应的处理策略。
        except anthropic.APITimeoutError:
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()
            # 抛出 调用 TimeoutError（文本 'the Anthropic API timed out'） 得到的结果，让上层按错误路径处理。
            raise TimeoutError("the Anthropic API timed out") from None
        # 捕获 anthropic.APIConnectionError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except anthropic.APIConnectionError as exc:
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()
            # cause：异常原因；此处设为 按 exc.__cause__ 选择两个候选值之一。
            cause = f" ({exc.__cause__})" if exc.__cause__ else ""     # "Connection refused" is said only there
            # 抛出 调用 ConnectionError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ConnectionError(f"Anthropic API connection failed: {exc}{cause}") from None
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()                 # a stream closed by cancel() surfaces as some transport error
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        finally:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # client.close：关闭资源，释放连接或文件句柄。
                client.close()
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # data：本次读写的数据；此处设为 调用 msg.to_dict 得到的结果。
        data = msg.to_dict()
        # 分支条件：从 data 读取键 文本 'stop_reason'，缺失时得到 None 不成立。
        if not data.get("stop_reason"):
            # The SDK assembles whatever arrived: a stream cut before message_delta/message_stop (a dropped connection,
            # a proxy that closes cleanly on an upstream failure) yields a message with no stop reason, often a thinking
            # block without its signature. It is not a reply; retry rather than keep it.
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()
            # 抛出 调用 StreamInterrupted（文本 'the stream ended before message_stop (…） 得到的结果，让上层按错误路径处理。
            raise StreamInterrupted("the stream ended before message_stop (no stop_reason)")
        # 更新 agent.request_ends，写入 由 agent.request_ends + [len(params['messages'])] 计算得到的值 中 -3: 对应…。
        agent.request_ends = (agent.request_ends + [len(params["messages"])])[-3:]
        # u：当前用量或归一化进度；此处设为 调用 self.usage（data） 得到的结果。
        u = self.usage(data)
        # stop：停止；此处设为 从 data 读取键 文本 'stop_reason'，缺失时得到 None。
        stop = data.get("stop_reason")
        # 更新 agent._last_wire，写入 空值 None。
        agent._last_wire = None
        # 分支条件：stop 等于 文本 'tool_use' 且 从 agent.cfg 读取键 文本 'cache_keepalive_s'，缺失时得到 None 且 agent._keepalive_off 不成立。
        if stop == "tool_use" and agent.cfg.get("cache_keepalive_s") and not agent._keepalive_off:
            # tokens：token；此处设为 u 中 文本 'input_tokens_details' 对应的部分。
            tokens = u["input_tokens_details"]
            # 更新 agent._last_cache_tokens，写入 由 tokens['cached_tokens'] + tokens['cache_write_tokens'] 计算得到的值。
            agent._last_cache_tokens = tokens["cached_tokens"] + tokens["cache_write_tokens"]
            # 分支条件：agent._last_cache_tokens。
            if agent._last_cache_tokens:
                # The transcript can change after the call. A different prefix would pay for a new write.
                # 更新 agent._last_wire，写入 建立深副本，隔离嵌套对象：copy（wire）。
                agent._last_wire = copy.deepcopy(wire)
                # 更新 agent._cache_t0，写入 started。
                agent._cache_t0 = started
        # details：细节；此处设为 按字段组织的字典。
        details = {"reason": stop, **({"stop_details": data["stop_details"]} if data.get("stop_details") else {})}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"output": data.get("content") or [], "model": data.get("model"), "stop_reason": stop,
                "status": "incomplete" if stop in ("max_tokens", "model_context_window_exceeded") else "completed",
                "incomplete_details": details if stop in ("max_tokens", "refusal", "model_context_window_exceeded")
                else None,
                "refusal": (data.get("stop_details") or {"type": "refusal"}) if stop == "refusal" else None,
                "input_transformations": data.get("input_transformations"), "usage": u}

    # usage：用量；封装模型协议适配中的这一处理环节。
    # 参数 data：本次读写的数据。
    @staticmethod
    def usage(data: dict[str, Any]) -> dict[str, Any]:
        # u：当前用量或归一化进度；此处设为 从 data 读取键 文本 'usage'，缺失时得到 None 或 空字典。
        u = data.get("usage") or {}
        # read：读取；此处设为 转换成整数（从 u 读取键 'cache_read_input_tokens'，缺失时得到 None 或 0）。
        # written：缓存写入量或已写入数量；此处设为 转换成整数（从 u 读取键 'cache_creation_input_tokens'，缺失时得到 Non…）。
        read, written = int(u.get("cache_read_input_tokens") or 0), int(u.get("cache_creation_input_tokens") or 0)
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"input_tokens": int(u.get("input_tokens") or 0) + read + written,
                "input_tokens_details": {"cached_tokens": read, "cache_write_tokens": written},
                "output_tokens": int(u.get("output_tokens") or 0), "output_tokens_details": {"reasoning_tokens": 0}}

    # keepalive：保活；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 wire：实际发送到服务商的请求结构。
    # 参数 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
    def keepalive(self, agent: Any, token: str, wire: dict[str, Any], tracker: _SocketTracker) -> dict[str, Any]:
        # The zero-output Messages API is non-streaming. Never fall back to generating a reply.
        # url：目标 URL；此处设为 转换成文本（从 agent.cfg 读取键 'api_base'，缺失时得到 None 或 self.ap…）。
        url = str(agent.cfg.get("api_base") or self.api_base)
        # google：Google认证；此处设为 从 agent.cfg 读取键 文本 'auth'，缺失时得到 None 等于 文本 'google'。
        google = agent.cfg.get("auth") == "google"
        # 进入受管理区域：调用 anthropic_client（token, url） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 client：客户端实例或客户端标识。
        with anthropic_client(token, url, timeout=min(response_timeout(agent), 30), google=google) as client:
            # _hook_httpx_sockets：执行hookhttpxsockets，传入 client, tracker。
            _hook_httpx_sockets(client, tracker)
            # msg：当前消息；此处设为 调用 client.beta.messages.create 得到的结果。
            msg = client.beta.messages.create(**{**wire, "max_tokens": 0})
            # 将 调用 self.usage（调用 msg.to_dict 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return self.usage(msg.to_dict())

    # relay：relay；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    # 参数 event：当前事件。
    # 参数 kinds：kinds。
    @staticmethod
    def relay(agent: Any, event: Any, kinds: dict[int, str]) -> None:
        """Pass streamed events on in the Responses event names the display understands."""
        # t：当前文本片段或时间值；此处设为 调用 getattr（event, 文本 'type'） 得到的结果。
        t = getattr(event, "type", "")
        # 分支条件：t 等于 文本 'content_block_start'。
        if t == "content_block_start":
            # 更新 kinds[event.index]，写入 event.content_block.type。
            kinds[event.index] = event.content_block.type
            # 分支条件：event.content_block.type 等于 文本 'thinking'。
            if event.content_block.type == "thinking":
                # agent._on_stream：执行响应流式数据，传入 文本 'response.reasoning_summary_part.added', 空字典。
                agent._on_stream("response.reasoning_summary_part.added", {})
        # 分支条件：t 等于 文本 'content_block_delta'。
        elif t == "content_block_delta":
            # d：当前目录或记录；此处设为 event.delta。
            d = event.delta
            # 分支条件：d.type 等于 文本 'text_delta'。
            if d.type == "text_delta":
                # agent._on_stream：执行响应流式数据，传入 文本 'response.output_text.delta', 按字段组织的字典。
                agent._on_stream("response.output_text.delta", {"delta": d.text})
            # 分支条件：d.type 等于 文本 'thinking_delta'。
            elif d.type == "thinking_delta":
                # agent._on_stream：执行响应流式数据，传入 文本 'response.reasoning_summary_text.delta', 按字段组织的字典。
                agent._on_stream("response.reasoning_summary_text.delta", {"delta": d.thinking})
            else:
                # agent._check_cancel：在继续昂贵操作前响应用户取消。
                agent._check_cancel()
        # 分支条件：t 等于 文本 'content_block_stop'。
        elif t == "content_block_stop":
            # kind：条目或事件类型；此处设为 从 kinds 读取键 event.index，缺失时得到 None。
            kind = kinds.get(event.index)
            # agent._on_stream：执行响应流式数据，传入 按 kind 等于 文本 'thinking' 选择两个候选值之一, 空字典。
            agent._on_stream("response.reasoning_summary_part.done" if kind == "thinking"
                             else "response.output_item.done", {})
        # 分支条件：t 等于 文本 'message_stop'。
        elif t == "message_stop":
            # agent._on_stream：执行响应流式数据，传入 文本 'response.completed', 空字典。
            agent._on_stream("response.completed", {})
        else:
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()


# Copilot：Copilot 适配器：通过独立桥进程调用可选 SDK。
class Copilot(Chat):
    """Official SDK inference, using Chat-shaped editable history and Freehand-owned tool execution."""

    # name：当前名称；此处设为 COPILOT。
    name = COPILOT
    # api_base：模型服务地址；此处设为 文本 'https://api.githubcopilot.com'。
    api_base = "https://api.githubcopilot.com"
    # api_key_env：API键环境；此处设为 文本 'COPILOT_GITHUB_TOKEN'。
    api_key_env = "COPILOT_GITHUB_TOKEN"

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self) -> None:
        # self.bridge：桥接；此处设为 空值 None。
        self.bridge = None
        # self._applied：applied；此处设为 空值 None。
        self._applied: tuple[Any, Any] | None = None
        # self._ceiling：ceiling；此处设为 0。
        self._ceiling = 0

    # apply_window：apply窗口；封装模型协议适配中的这一处理环节。
    # 参数 agent：当前 Agent 实例。
    def apply_window(self, agent: Any) -> None:
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # sample：sample；此处设为 从 agent.meta 读取键 文本 'copilot_window'，缺失时得到 None。
        sample = agent.meta.get("copilot_window")
        # 分支条件：调用 isinstance（sample, dict） 得到的结果 不成立 或 从 sample 读取键 'model'，缺失时得到 None 不等于 从 cfg 读取键 'model'，缺失时得到…。
        if not isinstance(sample, dict) or sample.get("model") != cfg.get("model"):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # limit：本次操作上限；此处设为 从 sample 读取键 文本 'limit'，缺失时得到 None。
        limit = sample.get("limit")
        # 分支条件：调用 type（limit） 得到的结果 不是同一对象 int 或 limit 不大于 0。
        if type(limit) is not int or limit <= 0:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # A previous measurement must not become a permanent ceiling if the active tier changes.
        # 分支条件：self._applied 不等于 包含 2 项的元组。
        if self._applied != (cfg["model"], cfg.get("context_window")):
            # configured：configured；此处设为 从 cfg 读取键 文本 'context_window'，缺失时得到 None。
            configured = cfg.get("context_window")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self._ceiling：ceiling；此处设为 按 调用 isinstance（configured, bool） 得到的结果 不成立 选择两个候选值之一。
                self._ceiling = int(configured) if not isinstance(configured, bool) else 0
            # 捕获 (TypeError, ValueError, OverflowError)，在此执行对应的处理策略。
            except (TypeError, ValueError, OverflowError):
                # 更新 self._ceiling，采用 0。
                self._ceiling = 0
        # 更新 cfg['context_window']，写入 按 self._ceiling 大于 0 选择两个候选值之一。
        cfg["context_window"] = min(limit, self._ceiling) if self._ceiling > 0 else limit
        # self._applied：applied；此处设为 包含 2 项的元组。
        self._applied = (cfg["model"], cfg["context_window"])

    # close：关闭；封装模型协议适配中的这一处理环节。
    def close(self) -> None:
        # 分支条件：self.bridge 不是同一对象 空值 None。
        if self.bridge is not None:
            # self.bridge.close：关闭资源，释放连接或文件句柄。
            self.bridge.close()

    # send：按当前协议发送模型请求，并归一化响应与用量。
    # 参数 agent：当前 Agent 实例。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：条目或事件类型。
    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
            from . import copilot
        # 捕获 ImportError，在此执行对应的处理策略。
        except ImportError:
            # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
            import copilot
        # cfg：运行配置；此处设为 agent.cfg。
        cfg = agent.cfg
        # 分支条件：从 cfg 读取键 文本 'gateway'，缺失时得到 None 或 移除右侧指定字符：cfg.get('api_base') or self.api_base（'/'） 不等于 self.api…。
        if (cfg.get("gateway") or (cfg.get("api_base") or self.api_base).rstrip("/") != self.api_base
                or cfg.get("auth") not in (None, "auto") or cfg.get("request_extra")
                or cfg.get("max_output_tokens")):
            # 抛出 调用 HTTPStatusError（400, 文本 'Copilot uses the official SDK sign-in;…） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(400, "Copilot uses the official SDK sign-in; custom endpoints, authentication "
                                  "modes, request_extra and max_output_tokens are not supported.")
        # 分支条件：self.bridge 是同一对象 空值 None。
        if self.bridge is None:
            # self.bridge：桥接；此处设为 调用 copilot.Bridge 得到的结果。
            self.bridge = copilot.Bridge()
        # body：请求、响应或文档正文；此处设为 按字段组织的字典。
        body = {"model": cfg["model"], "prompt": agent.prompt, "items": imagefiles.outgoing(agent, self.name),
                "tools": agent.tools, "effort": cfg.get("reasoning_effort")}
        # agent.sending：执行sending，传入 body, 文本 'items'。
        agent.sending(body, "items")
        # 更新 agent._last_transport，写入 文本 'copilot-sdk'。
        agent._last_transport = "copilot-sdk"
        # 更新 agent._resp，写入 self.bridge。
        agent._resp = self.bridge

        # notify：通知；封装模型协议适配中的这一处理环节。
        # 参数 message：消息文本或消息对象。
        def notify(message: dict[str, Any]) -> None:
            # 分支条件：从 message 读取键 文本 'event'，缺失时得到 None。
            if message.get("event"):
                # 更新 agent._response_started，写入 真值 True。
                agent._response_started = True
                # agent._on_stream：执行响应流式数据，传入 message 中 文本 'event' 对应的部分, 从 message 读取键 文本 'data'，缺失时得到 None 或…。
                agent._on_stream(message["event"], message.get("data") or {})
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # result：处理结果；此处设为 调用 self.bridge.request（文本 'call', body） 得到的结果。
            result = self.bridge.request("call", body, timeout=response_timeout(agent), notify=notify,
                                         check=agent._check_cancel)
            # limit：本次操作上限；此处设为 从 result 读取键 文本 '_provider_context_window'，缺失时得到 None。
            limit = result.get("_provider_context_window")
            # 分支条件：调用 type（limit） 得到的结果 是同一对象 int 且 limit 大于 0 且 从 cfg 读取键 'model'，缺失时得到 None 等于 body 中 'model' 对应的部分。
            if type(limit) is int and limit > 0 and cfg.get("model") == body["model"]:
                # 更新 agent.meta['copilot_window']，写入 按字段组织的字典。
                agent.meta["copilot_window"] = {"model": body["model"], "limit": limit}
                # self.apply_window：执行apply窗口，传入 agent。
                self.apply_window(agent)
            # 将 result 返回给调用方；本函数到此结束。
            return result
        # 捕获 copilot.CopilotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except copilot.CopilotError as exc:
            # agent._check_cancel：在继续昂贵操作前响应用户取消。
            agent._check_cancel()
            # 抛出 调用 HTTPStatusError（exc.status, 转换成文本（exc）） 得到的结果，让上层按错误路径处理。
            raise HTTPStatusError(exc.status, str(exc)) from None
        finally:
            # 更新 agent._resp，写入 空值 None。
            agent._resp = None


# PROVIDERS：providers常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
PROVIDERS = {RESPONSES: Responses, CHAT: Chat, ANTHROPIC: Anthropic, COPILOT: Copilot}


# ---- switching APIs mid-session (/model across Responses, Anthropic Messages and Chat Completions) ----------------- #
# FORMAT_NAMES：格式化名称常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
FORMAT_NAMES = {RESPONSES: "OpenAI Responses", ANTHROPIC: "Anthropic Messages", CHAT: "Chat Completions"}
# _OTHER_URL_IMAGE：另一个URL图片常量，集中定义以保持各处使用一致；此处设为 文本 '[harness] an image that was not inline…。
_OTHER_URL_IMAGE = "[harness] an image that was not inline data was left out when the transcript changed format"
# _ANTHROPIC_TOOL_ID：anthropic工具id常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^[a-zA-Z0-9_-]{1,64}$'） 得到的结果。
_ANTHROPIC_TOOL_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


# _anthropic_id：anthropicid；封装模型协议适配中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 mapping：原值到新值的映射表。
def _anthropic_id(raw: Any, mapping: dict[str, str]) -> str:
    """Anthropic rejects tool_use IDs outside `^[a-zA-Z0-9_-]{1,64}$` (Responses IDs may have `|` or >64 chars)."""
    # s：当前字符串或状态对象；此处设为 转换成文本（raw 或 文本 ''）。
    s = str(raw or "")
    # 分支条件：s 属于 mapping。
    if s in mapping:
        # 将 mapping 中 s 对应的部分 返回给调用方；本函数到此结束。
        return mapping[s]
    # 分支条件：从起始位置尝试正则匹配：_ANTHROPIC_TOOL_ID（s） 且 s 不属于 调用 mapping.values 得到的结果。
    if _ANTHROPIC_TOOL_ID.match(s) and s not in mapping.values():
        # 更新 mapping[s]，写入 s。
        mapping[s] = s
        # 将 s 返回给调用方；本函数到此结束。
        return s
    # stem：stem；此处设为 移除首尾指定字符：re.sub('[^a-zA-Z0-9_-]', '_', s)[:48]（文本 '_'） 或 文本 'call'。
    stem = re.sub(r"[^a-zA-Z0-9_-]", "_", s)[:48].strip("_") or "call"
    # cand：候选；此处设为 按变量插值得到的文本 中 :64 对应的部分。
    cand = f"{stem}_{hashlib.sha256(s.encode('utf-8')).hexdigest()[:12]}"[:64]
    # 更新 mapping[s]，写入 cand。
    mapping[s] = cand
    # 将 cand 返回给调用方；本函数到此结束。
    return cand


# _plain：纯文本；封装模型协议适配中的这一处理环节。
# 参数 content：消息或文件内容。
def _plain(content: Any) -> str:
    # 分支条件：调用 isinstance（content, str） 得到的结果。
    if isinstance(content, str):
        # 将 content 返回给调用方；本函数到此结束。
        return content
    # 将 拼接片段：''（遍历并筛选后生成 str(p.get('text') or '')） 返回给调用方；本函数到此结束。
    # 推导式变量 p：从 content or [] 逐项取得；仅在本推导式中使用。
    return "".join(str(p.get("text") or "") for p in content or []
                   if isinstance(p, dict) and p.get("type") in ("text", "input_text", "output_text"))


# _anthropic_parts：anthropic片段；封装模型协议适配中的这一处理环节。
# 参数 content：消息或文件内容。
def _anthropic_parts(content: Any) -> list[dict[str, Any]]:
    # 分支条件：调用 isinstance（content, str） 得到的结果。
    if isinstance(content, str):
        # 将 按 content 选择两个候选值之一 返回给调用方；本函数到此结束。
        return [{"type": "text", "text": content}] if content else []
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 content 或 空列表；逐项处理以保留条目之间的对应关系。
    # 循环变量 p：当前路径或处理对象。
    for p in content or []:
        # t：当前文本片段或时间值；此处设为 按 调用 isinstance（p, dict） 得到的结果 选择两个候选值之一。
        t = p.get("type") if isinstance(p, dict) else None
        # 分支条件：t 属于 包含 3 项的元组 且 从 p 读取键 文本 'text'，缺失时得到 None。
        if t in ("input_text", "output_text", "text") and p.get("text"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "text", "text": p["text"]})
        # 分支条件：t 等于 文本 'refusal' 且 从 p 读取键 文本 'refusal'，缺失时得到 None。
        elif t == "refusal" and p.get("refusal"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "text", "text": p["refusal"]})
        # 分支条件：t 属于 包含 2 项的元组。
        elif t in ("input_image", "image_url"):
            # raw_url：原始URL；此处设为 从 p 读取键 文本 'image_url'，缺失时得到 None。
            raw_url = p.get("image_url")
            # url：目标 URL；此处设为 按 调用 isinstance（raw_url, dict） 得到的结果 选择两个候选值之一。
            url = raw_url.get("url") if isinstance(raw_url, dict) else raw_url
            # 分支条件：调用 isinstance（url, str） 得到的结果 且 调用 url.startswith（imagefiles.PREFIX） 得到的结果。
            if isinstance(url, str) and url.startswith(imagefiles.PREFIX):
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "image", "source": {"type": "url", "url": url}})
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # data：本次读写的数据；此处设为 调用 _data_url（转换成文本（url 或 ''）） 得到的结果。
            data = _data_url(str(url or ""))
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "image", "source": {"type": "base64", "media_type": data[0], "data": data[1]}}
                       if data else {"type": "text", "text": _OTHER_URL_IMAGE})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# to_anthropic：转为anthropic；封装模型协议适配中的这一处理环节。
# 参数 items：待处理条目列表。
def to_anthropic(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Responses transcript as Messages API messages. Encrypted reasoning only works for the model that wrote it,
    so it is left out; calls and their outputs become tool_use / tool_result blocks with valid IDs."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # id_map：id映射；此处设为 空字典。
    id_map: dict[str, str] = {}

    # push：推送；封装模型协议适配中的这一处理环节。
    # 参数 role：消息角色。
    # 参数 blocks：内容块列表。
    def push(role: str, blocks: list[dict[str, Any]]) -> None:
        # 分支条件：blocks 不成立。
        if not blocks:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：role 等于 文本 'assistant' 且 out 且 out[-1] 中 'role' 对应的部分 等于 文本 'assistant'。
        if role == "assistant" and out and out[-1]["role"] == "assistant":
            # out[-1]['content'].extend：批量合并到集合，保留原有顺序。
            out[-1]["content"].extend(blocks)
        else:
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"role": role, "content": list(blocks)})

    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in items:
        # t：当前文本片段或时间值；此处设为 从 it 读取键 文本 'type'，缺失时得到 None。
        # role：消息角色；此处设为 从 it 读取键 文本 'role'，缺失时得到 None。
        t, role = it.get("type"), it.get("role")
        # 分支条件：t 等于 文本 'function_call'。
        if t == "function_call":
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # inp：输入 token 数；此处设为 解析 JSON 文本：json（从 it 读取键 'arguments'，缺失时得到 None 或 文本 '{}'）。
                inp = json.loads(it.get("arguments") or "{}")
            # 捕获 ValueError，在此执行对应的处理策略。
            except ValueError:
                # 更新 inp，采用 空字典。
                inp = {}
            # push：执行推送，传入 文本 'assistant', 包含 1 项的列表。
            push("assistant", [{"type": "tool_use", "id": _anthropic_id(it.get("call_id"), id_map),
                                "name": it.get("name"), "input": inp if isinstance(inp, dict) else {}}])
        # 分支条件：t 等于 文本 'function_call_output'。
        elif t == "function_call_output":
            # o：当前对象；此处设为 从 it 读取键 文本 'output'，缺失时得到 None。
            o = it.get("output")
            # push：执行推送，传入 文本 'user', 包含 1 项的列表。
            push("user", [{"type": "tool_result", "tool_use_id": _anthropic_id(it.get("call_id"), id_map),
                           "content": o if isinstance(o, str) else (_anthropic_parts(o) or "")}])
        # 分支条件：t 等于 文本 'reasoning'。
        elif t == "reasoning":
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：role 属于 包含 2 项的元组。
        elif role in ("developer", "system"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"role": "system", "content": _plain(it.get("content"))})
        # 分支条件：role 属于 包含 2 项的元组。
        elif role in ("user", "assistant"):
            # push：执行推送，传入 role, 调用 _anthropic_parts（从 it 读取键 文本 'content'，缺失时得到 None） 得到的结果。
            push(role, _anthropic_parts(it.get("content")))
    # 将 out 返回给调用方；本函数到此结束。
    return out


# _responses_parts：响应片段；封装模型协议适配中的这一处理环节。
# 参数 blocks：内容块列表。
def _responses_parts(blocks: list[Any]) -> list[dict[str, Any]]:
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 blocks；逐项处理以保留条目之间的对应关系。
    # 循环变量 b：第二个操作数或当前对象。
    for b in blocks:
        # t：当前文本片段或时间值；此处设为 按 调用 isinstance（b, dict） 得到的结果 选择两个候选值之一。
        t = b.get("type") if isinstance(b, dict) else None
        # 分支条件：t 属于 包含 3 项的元组 且 从 b 读取键 文本 'text'，缺失时得到 None。
        if t in ("text", "input_text", "output_text") and b.get("text"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "input_text", "text": b["text"]})
        # 分支条件：t 等于 文本 'image'。
        elif t == "image":
            # src：来源；此处设为 从 b 读取键 文本 'source'，缺失时得到 None 或 空字典。
            src = b.get("source") or {}
            # 分支条件：从 src 读取键 'type'，缺失时得到 None 等于 文本 'url' 且 调用 str(src.get('url')).startswith（imagefiles.PREFIX）
            # 得到的结果。
            if src.get("type") == "url" and str(src.get("url")).startswith(imagefiles.PREFIX):
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "input_image", "image_url": src["url"]})
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "input_image", "image_url": f"data:{src.get('media_type')};base64,{src.get('data')}"}
                       if src.get("type") == "base64" else {"type": "input_text", "text": _OTHER_URL_IMAGE})
        # 分支条件：t 等于 文本 'image_url'。
        elif t == "image_url":
            # raw_url：原始URL；此处设为 从 b 读取键 文本 'image_url'，缺失时得到 None。
            raw_url = b.get("image_url")
            # url：目标 URL；此处设为 按 调用 isinstance（raw_url, dict） 得到的结果 选择两个候选值之一。
            url = raw_url.get("url") if isinstance(raw_url, dict) else raw_url
            # 分支条件：url。
            if url:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "input_image", "image_url": str(url)})
        # 分支条件：t 等于 文本 'input_image' 且 从 b 读取键 文本 'image_url'，缺失时得到 None。
        elif t == "input_image" and b.get("image_url"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "input_image", "image_url": str(b["image_url"])})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# to_responses：转为响应；封装模型协议适配中的这一处理环节。
# 参数 items：待处理条目列表。
def to_responses(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Messages API transcript as Responses items. Thinking blocks only verify for the model that wrote them, so
    they are left out; an image inside a tool result follows the output as a user message."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in items:
        # role：消息角色；此处设为 从 it 读取键 文本 'role'，缺失时得到 None。
        # c：当前字符或组件；此处设为 从 it 读取键 文本 'content'，缺失时得到 None。
        role, c = it.get("role"), it.get("content")
        # 分支条件：role 等于 文本 'system'。
        if role == "system":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": _plain(c)}]})
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # blocks：内容块列表；此处设为 按 调用 isinstance（c, str） 得到的结果 选择两个候选值之一。
        # 推导式变量 b：从 c or [] 逐项取得；仅在本推导式中使用。
        blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [b for b in c or [] if isinstance(b, dict)]
        # 分支条件：role 等于 文本 'assistant'。
        if role == "assistant":
            # texts：待合并文本集合；此处设为 空列表。
            texts: list[dict[str, Any]] = []
            # 遍历 blocks；逐项处理以保留条目之间的对应关系。
            # 循环变量 b：第二个操作数或当前对象。
            for b in blocks:
                # 分支条件：从 b 读取键 'type'，缺失时得到 None 等于 文本 'text' 且 从 b 读取键 文本 'text'，缺失时得到 None。
                if b.get("type") == "text" and b.get("text"):
                    # texts.append：追加到集合，留给后续步骤处理。
                    texts.append({"type": "output_text", "text": b["text"]})
                # 分支条件：从 b 读取键 文本 'type'，缺失时得到 None 等于 文本 'tool_use'。
                elif b.get("type") == "tool_use":
                    # 分支条件：texts。
                    if texts:
                        # out.append：追加到集合，留给后续步骤处理。
                        out.append({"type": "message", "role": "assistant", "content": texts})
                        # 更新 texts，采用 空列表。
                        texts = []
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({"type": "function_call", "call_id": b.get("id"), "name": b.get("name"),
                                "arguments": json.dumps(b.get("input") or {})})
            # 分支条件：texts。
            if texts:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "message", "role": "assistant", "content": texts})
        # 分支条件：role 等于 文本 'user'。
        elif role == "user":
            # parts：拆分后的内容片段；此处设为 空列表。
            parts: list[dict[str, Any]] = []
            # 遍历 blocks；逐项处理以保留条目之间的对应关系。
            for b in blocks:
                # 分支条件：从 b 读取键 文本 'type'，缺失时得到 None 等于 文本 'tool_result'。
                if b.get("type") == "tool_result":
                    # rc：子进程退出码；此处设为 从 b 读取键 文本 'content'，缺失时得到 None。
                    rc = b.get("content")
                    # sub：sub；此处设为 按 调用 isinstance（rc, list） 得到的结果 选择两个候选值之一。
                    sub = _responses_parts(rc) if isinstance(rc, list) else []
                    # text：当前文本；此处设为 按 调用 isinstance（rc, list） 得到的结果 选择两个候选值之一。
                    text = _plain(rc) if isinstance(rc, list) else str(rc or "")
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({"type": "function_call_output", "call_id": b.get("tool_use_id"), "output": text})
                    # images：随消息携带的图片；此处设为 遍历并筛选后生成 p。
                    # 推导式变量 p：从 sub 逐项取得；仅在本推导式中使用。
                    images = [p for p in sub if p["type"] == "input_image"]
                    # 分支条件：images。
                    if images:
                        # out.append：追加到集合，留给后续步骤处理。
                        out.append({"type": "message", "role": "user", "content": images})
                else:
                    # 更新 parts：parts += _responses_parts([b])；在原有值上应用本次变化。
                    parts += _responses_parts([b])
            # 分支条件：parts。
            if parts:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "message", "role": "user", "content": parts})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# responses_to_chat：响应转为chat；封装模型协议适配中的这一处理环节。
# 参数 items：待处理条目列表。
def responses_to_chat(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Responses transcript as Chat Completions messages. Encrypted reasoning is dropped."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # chat：chat；此处设为 调用 Chat 得到的结果。
    chat = Chat()
    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in items:
        # t：当前文本片段或时间值；此处设为 从 it 读取键 文本 'type'，缺失时得到 None。
        # role：消息角色；此处设为 从 it 读取键 文本 'role'，缺失时得到 None。
        t, role = it.get("type"), it.get("role")
        # 分支条件：t 等于 文本 'reasoning'。
        if t == "reasoning":
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：t 等于 文本 'function_call'。
        if t == "function_call":
            # call：工具调用或协议调用；此处设为 按字段组织的字典。
            call = {"id": it.get("call_id"), "type": "function",
                    "function": {"name": it.get("name") or "", "arguments": it.get("arguments") or "{}"}}
            # 分支条件：out 且 从 out[-1] 读取键 'role'，缺失时得到 None 等于 文本 'assistant'。
            if out and out[-1].get("role") == "assistant":
                # out[-1].setdefault('tool_calls', []).append：追加到集合，留给后续步骤处理。
                out[-1].setdefault("tool_calls", []).append(call)
            else:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"role": "assistant", "content": "", "tool_calls": [call]})
        # 分支条件：t 等于 文本 'function_call_output'。
        elif t == "function_call_output":
            # o：当前对象；此处设为 从 it 读取键 文本 'output'，缺失时得到 None。
            o = it.get("output")
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"role": "tool", "tool_call_id": it.get("call_id"),
                        "content": o if isinstance(o, str) else _plain(o)})
        # 分支条件：role 属于 包含 2 项的元组。
        elif role in ("developer", "system"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append(chat.note(_plain(it.get("content"))))
        # 分支条件：role 等于 文本 'user'。
        elif role == "user":
            # c：当前字符或组件；此处设为 从 it 读取键 文本 'content'，缺失时得到 None。
            c = it.get("content")
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"role": "user", "content": c} if isinstance(c, str) else chat.user(_responses_parts(c or [])))
        # 分支条件：role 等于 文本 'assistant'。
        elif role == "assistant":
            # text：当前文本；此处设为 调用 _plain（从 it 读取键 文本 'content'，缺失时得到 None） 得到的结果。
            text = _plain(it.get("content"))
            # 分支条件：text。
            if text:
                # 分支条件：out 且 从 out[-1] 读取键 'role'，缺失时得到 None 等于 文本 'assistant' 且 从 out[-1] 读取键 'tool_calls'，缺失时得到 None
                # 不成立。
                if out and out[-1].get("role") == "assistant" and not out[-1].get("tool_calls"):
                    # 更新 out[-1]['content']，写入 由 (out[-1].get('content') or '') + text 计算得到的值。
                    out[-1]["content"] = (out[-1].get("content") or "") + text
                else:
                    # out.append：追加到集合，留给后续步骤处理。
                    out.append({"role": "assistant", "content": text})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# chat_to_responses：chat转为响应；封装模型协议适配中的这一处理环节。
# 参数 items：待处理条目列表。
def chat_to_responses(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Chat Completions transcript as Responses items. Vendor-specific reasoning fields are left out."""
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in items:
        # role：消息角色；此处设为 从 it 读取键 文本 'role'，缺失时得到 None。
        # c：当前字符或组件；此处设为 从 it 读取键 文本 'content'，缺失时得到 None。
        role, c = it.get("role"), it.get("content")
        # 分支条件：role 属于 包含 2 项的元组。
        if role in ("system", "developer"):
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": _plain(c)}]})
        # 分支条件：role 等于 文本 'user'。
        elif role == "user":
            # parts：拆分后的内容片段；此处设为 按 调用 isinstance（c, str） 得到的结果 选择两个候选值之一。
            parts = [{"type": "input_text", "text": c}] if isinstance(c, str) else _responses_parts(c or [])
            # 分支条件：parts。
            if parts:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "message", "role": "user", "content": parts})
        # 分支条件：role 等于 文本 'assistant'。
        elif role == "assistant":
            # text：当前文本；此处设为 调用 _plain（c） 得到的结果。
            text = _plain(c)
            # 分支条件：text。
            if text:
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]})
            # 遍历 从 it 读取键 文本 'tool_calls'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
            # 循环变量 tc：工具调用。
            for tc in it.get("tool_calls") or []:
                # fn：待调用函数；此处设为 从 tc 读取键 文本 'function'，缺失时得到 None 或 空字典。
                fn = tc.get("function") or {}
                # out.append：追加到集合，留给后续步骤处理。
                out.append({"type": "function_call", "call_id": tc.get("id"), "name": fn.get("name"),
                            "arguments": fn.get("arguments") or "{}"})
        # 分支条件：role 等于 文本 'tool'。
        elif role == "tool":
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"type": "function_call_output", "call_id": it.get("tool_call_id"),
                        "output": c if isinstance(c, str) else _plain(c)})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# convert：按源与目标协议选择历史转换；无法转换时明确返回失败而不伪造消息。
# 参数 items：待处理条目列表。
# 参数 src：来源。
# 参数 dst：dst。
def convert(items: list[dict[str, Any]], src: str, dst: str) -> list[dict[str, Any]] | None:
    """*items* in the transcript format of *dst*, or None when *src* or *dst* is unknown."""
    # 分支条件：src 等于 dst 且 src 属于 PROVIDERS。
    if src == dst and src in PROVIDERS:
        # 将 items 返回给调用方；本函数到此结束。
        return items
    # to_resp：转为resp；此处设为 调用 {RESPONSES: lambda x: x, ANTHROPIC: to_responses, CHAT: chat_…（src） 得到的结果。
    # 回调参数 x：当前输入值或横坐标；调用匿名函数时才传入。
    to_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_responses,
               CHAT: chat_to_responses, COPILOT: chat_to_responses}.get(src)
    # from_resp：来自resp；此处设为 调用 {RESPONSES: lambda x: x, ANTHROPIC: to_anthropic, CHAT: respo…（dst） 得到的结果。
    # 回调参数 x：当前输入值或横坐标；调用匿名函数时才传入。
    from_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_anthropic,
                 CHAT: responses_to_chat, COPILOT: responses_to_chat}.get(dst)
    # 将 按 to_resp 且 from_resp 选择两个候选值之一 返回给调用方；本函数到此结束。
    return from_resp(to_resp(items)) if to_resp and from_resp else None

# get：获取；封装模型协议适配中的这一处理环节。
# 参数 name：当前名称。
def get(name: str | None) -> Any:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 PROVIDERS[name or RESPONSES] 得到的结果 返回给调用方；本函数到此结束。
        return PROVIDERS[name or RESPONSES]()
    # 捕获 KeyError，在此执行对应的处理策略。
    except KeyError:
        # 抛出 调用 ValueError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise ValueError(f"unknown provider {name!r}; choose one of {', '.join(PROVIDERS)}") from None


# key_env：为当前服务选择正确的密钥环境变量，避免沿用另一服务的默认值。
# 参数 cfg：运行配置。
# 参数 provider：模型协议适配器。
def key_env(cfg: dict[str, Any], provider: Any) -> str | None:
    """The variable that holds the API key of a session with this config. One the config names is used as named. The
    provider's own (OPENAI_API_KEY, ANTHROPIC_API_KEY) stands in only at the provider's own address: that key is
    that service's, and an address set for another service must name the key it is to be sent."""
    # named：命名项；此处设为 从 cfg 读取键 文本 'api_key_env'，缺失时得到 None。
    named = cfg.get("api_key_env")
    # 分支条件：named。
    if named:
        # 将 转换成文本（named） 返回给调用方；本函数到此结束。
        return str(named)
    # own：自身；此处设为 移除右侧指定字符：str(provider.api_base or '')（文本 '/'）。
    own = str(provider.api_base or "").rstrip("/")
    # 将 按 own 且 str(cfg.get('api_base') or own).rstrip… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return provider.api_key_env if own and str(cfg.get("api_base") or own).rstrip("/") == own else None


# api_key：API键；封装模型协议适配中的这一处理环节。
# 参数 env_name：保存密钥的环境变量名。
def api_key(env_name: str | None) -> str | None:
    """The key named *env_name*: from the environment, else the one saved under that name with `freehand login
    <provider>` (auth.json)."""
    # 分支条件：env_name 不成立。
    if not env_name:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：从 os.environ 读取键 env_name，缺失时得到 None。
    if os.environ.get(env_name):
        # 将 os.environ 中 env_name 对应的部分 返回给调用方；本函数到此结束。
        return os.environ[env_name]
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 从 _auth.Store().api_keys() 读取键 env_name，缺失时得到 None 返回给调用方；本函数到此结束。
        return _auth.Store().api_keys().get(env_name)
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001  (a task container without a home directory: there is nothing saved to find)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

