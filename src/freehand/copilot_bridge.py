# 中文导读｜Copilot SDK 桥：在独立解释器中运行可选的官方 Copilot SDK，适配登录、请求与流式事件。
# 主流程：读取桥接请求 → 验证策略与存储选择 → 创建 SDK 会话 → 发送历史 → 把增量事件与结果写回父进程。
# 设计原因：SDK 的 Python 版本与依赖不影响标准库运行时；桥两侧传结构化消息，使取消和错误仍可回传。
"""One-turn adapter for the official Copilot SDK, isolated from the Python 3.9 agent runtime.

No tools execute here. Each request imports Freehand's current transcript into a fresh SDK session; the SDK's
pending tool calls are returned to Freehand, then the disposable session is aborted and deleted.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
from typing import Any, Callable

from freehand.runtime import auth
from freehand.runtime.copilot import CopilotError, INSTALL, storage


# history：历史；封装Copilot SDK 桥中的这一处理环节。
# 参数 items：待处理条目列表。
def history(items: list[dict]) -> list[dict]:
    # events：事件；此处设为 空列表。
    events = []
    # 遍历 同时取得序号和元素（items）；逐项处理以保留条目之间的对应关系。
    # 循环变量 index：索引或索引表。
    # 循环变量 item：当前条目。
    for index, item in enumerate(items):
        # role：消息角色；此处设为 从 item 读取键 文本 'role'，缺失时得到 None。
        # content：消息或文件内容；此处设为 从 item 读取键 文本 'content'，缺失时得到 None 或 文本 ''。
        role, content = item.get("role"), item.get("content") or ""
        # attachments：附件；此处设为 空列表。
        attachments = []
        # 分支条件：调用 isinstance（content, list） 得到的结果。
        if isinstance(content, list):
            # text：当前文本；此处设为 空列表。
            text = []
            # 遍历 content；逐项处理以保留条目之间的对应关系。
            # 循环变量 part：当前内容片段。
            for part in content:
                # 分支条件：从 part 读取键 文本 'type'，缺失时得到 None 等于 文本 'text'。
                if part.get("type") == "text":
                    # text.append：追加到集合，留给后续步骤处理。
                    text.append(part.get("text", ""))
                # 分支条件：从 part 读取键 文本 'type'，缺失时得到 None 等于 文本 'image_url'。
                elif part.get("type") == "image_url":
                    # url：目标 URL；此处设为 从 part.get('image_url') or {} 读取键 文本 'url'，缺失时用 文本 ''。
                    url = (part.get("image_url") or {}).get("url", "")
                    # 分支条件：调用 url.startswith（'data:'） 得到的结果 不成立 或 文本 ';base64,' 不属于 url。
                    if not url.startswith("data:") or ";base64," not in url:
                        # 抛出 调用 CopilotError（文本 'Copilot image inputs must be inline da…） 得到的结果，让上层按错误路径处理。
                        raise CopilotError("Copilot image inputs must be inline data URLs, not remote URLs or paths.")
                    # head：保留的头部；此处设为 按分隔符拆分文本：url（文本 ';base64,', 1）。
                    # data：本次读写的数据；此处设为 按分隔符拆分文本：url（文本 ';base64,', 1）。
                    head, data = url.split(";base64,", 1)
                    # attachments.append：追加到集合，留给后续步骤处理。
                    attachments.append({"type": "blob", "mimeType": head[5:], "data": data,
                                        "displayName": "image"})
                else:
                    # 抛出 调用 CopilotError（文本 'Unsupported Copilot message content; u…） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("Unsupported Copilot message content; use text or inline images.")
            # 更新 content，采用 拼接片段：''（text）。
            content = "".join(text)
        # 分支条件：role 等于 文本 'user'。
        if role == "user":
            # events.append：追加到集合，留给后续步骤处理。
            events.append({"type": "user.message", "data": {"content": content, "attachments": attachments}})
        # 分支条件：role 等于 文本 'assistant'。
        elif role == "assistant":
            # calls：本次工具调用集合；此处设为 遍历并筛选后生成 {'toolCallId': c['id'], 'name': c['function']['…。
            # 推导式变量 c：从 item.get('tool_calls') or [] 逐项取得；仅在本推导式中使用。
            calls = [{"toolCallId": c["id"], "name": c["function"]["name"],
                      "arguments": json.loads(c["function"].get("arguments") or "{}")}
                     for c in item.get("tool_calls") or []]
            # events.append：追加到集合，留给后续步骤处理。
            events.append({"type": "assistant.message", "data": {"messageId": f"freehand-{index}",
                           "content": content, "toolRequests": calls}})
            # events.extend：批量合并到集合，保留原有顺序。
            # 推导式变量 c：从 calls 逐项取得；仅在本推导式中使用。
            events.extend({"type": "tool.execution_start", "data": {"toolCallId": c["toolCallId"],
                           "toolName": c["name"], "arguments": c["arguments"]}} for c in calls)
        # 分支条件：role 等于 文本 'tool'。
        elif role == "tool":
            # events.append：追加到集合，留给后续步骤处理。
            events.append({"type": "tool.execution_complete", "data": {"toolCallId": item["tool_call_id"],
                           "success": True, "result": {"content": content}}})
        else:
            # 抛出 调用 CopilotError（文本 'Unsupported Copilot transcript role; e…） 得到的结果，让上层按错误路径处理。
            raise CopilotError("Unsupported Copilot transcript role; expected user, assistant or tool.")
    # 将 events 返回给调用方；本函数到此结束。
    return events


# check_policy：检查策略；封装Copilot SDK 桥中的这一处理环节。
# 参数 snapshot：快照。
def check_policy(snapshot: Any) -> None:
    # data：本次读写的数据；此处设为 按 调用 isinstance（snapshot, dict） 得到的结果 选择两个候选值之一。
    data = snapshot if isinstance(snapshot, dict) else snapshot.to_dict() if snapshot is not None else None
    # 分支条件：data 不成立 或 从 data 读取键 文本 'failClosed'，缺失时用 真值 True 或 从 data 读取键 文本 'managedKeys'，缺失时得到 None 或 从 dat…。
    if (not data or data.get("failClosed", True) or data.get("managedKeys")
            or data.get("bypassPermissionsDisabled") or data.get("policyHelperFailure")
            or data.get("sandboxEnabledByUndeterminedPolicy")):
        # 抛出 调用 CopilotError（文本 "This Copilot connection has managed se…, 403） 得到的结果，让上层按错误路径处理。
        raise CopilotError("This Copilot connection has managed settings or unresolved policy. "
                           "Freehand's external tool loop cannot enforce those controls; use an approved "
                           "Copilot client instead.", 403)


# Turn：集中管理Turn相关状态与操作。
class Turn:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 emit：发送事件。
    def __init__(self, emit: Callable[[dict], Any]):
        # self.emit：发送事件；此处设为 emit。
        self.emit = emit
        # self.done：是否完成或已完成对象；此处设为 创建跨线程信号：asyncio。
        self.done = asyncio.Event()
        # self.messages：消息列表；此处设为 空列表。
        self.messages: list[dict] = []
        # self.usage：用量；此处设为 空值 None。
        self.usage: dict | None = None
        # self.window：窗口；此处设为 空值 None。
        self.window: int | None = None
        # self.context：上下文；此处设为 空值 None。
        self.context: int | None = None
        # self.error：捕获的错误或错误数据；此处设为 空值 None。
        self.error: CopilotError | None = None
        # self.finish：收尾；此处设为 文本 ''。
        self.finish = ""
        # self.refusal：refusal；此处设为 假值 False。
        self.refusal = False
        # self.reasoning：推理；此处设为 假值 False。
        self.reasoning = False
        # self.active：活跃；此处设为 假值 False。
        self.active = False
        # self.complete：完成；此处设为 假值 False。
        self.complete = False

    # event：事件；封装Copilot SDK 桥中的这一处理环节。
    # 参数 event：当前事件。
    def event(self, event: Any) -> None:
        # 更新 event，采用 按 调用 isinstance（event, dict） 得到的结果 选择两个候选值之一。
        event = event if isinstance(event, dict) else event.to_dict()
        # kind：条目或事件类型；此处设为 从 event 读取键 文本 'type'，缺失时得到 None。
        # data：本次读写的数据；此处设为 从 event 读取键 文本 'data'，缺失时得到 None 或 空字典。
        kind, data = event.get("type"), event.get("data") or {}
        # 分支条件：从 event 读取键 文本 'agentId'，缺失时得到 None 或 从 data 读取键 文本 'agentId'，缺失时得到 None。
        if event.get("agentId") or data.get("agentId"):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：kind 等于 文本 'session.usage_info'。
        if kind == "session.usage_info":
            # This event can precede turn_start. Ignore invalid samples, not a previously valid limit.
            # limit：本次操作上限；此处设为 从 data 读取键 文本 'tokenLimit'，缺失时得到 None。
            limit = data.get("tokenLimit")
            # 分支条件：调用 type（limit） 得到的结果 是同一对象 int 且 limit 大于 0。
            if type(limit) is int and limit > 0:
                # self.window：窗口；此处设为 按 self.window 选择两个候选值之一。
                self.window = min(self.window, limit) if self.window else limit
        # 分支条件：kind 等于 文本 'assistant.turn_start'。
        if kind == "assistant.turn_start":
            # self.active：活跃；此处设为 真值 True。
            self.active = True
        # 分支条件：kind 等于 文本 'session.managed_settings_resolved'。
        if kind == "session.managed_settings_resolved":
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # check_policy：执行检查策略，传入 data。
                check_policy(data)
            # 捕获 CopilotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except CopilotError as exc:
                # self.error：捕获的错误或错误数据；此处设为 exc。
                self.error = exc
                # self.done.set：发出信号或设置状态，通知其他等待方。
                self.done.set()
        # 分支条件：self.active 不成立 且 kind 不等于 文本 'session.error'。
        if not self.active and kind != "session.error":
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：kind 等于 文本 'assistant.message_delta'。
        if kind == "assistant.message_delta":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"event": "response.output_text.delta", "data": {"delta": data.get("deltaContent", "")}})
        # 分支条件：kind 等于 文本 'assistant.reasoning_delta'。
        elif kind == "assistant.reasoning_delta":
            # 分支条件：self.reasoning 不成立。
            if not self.reasoning:
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"event": "response.reasoning_summary_part.added", "data": {}})
                # self.reasoning：推理；此处设为 真值 True。
                self.reasoning = True
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"event": "response.reasoning_summary_text.delta",
                       "data": {"delta": data.get("deltaContent", "")}})
        # 分支条件：kind 等于 文本 'assistant.message'。
        elif kind == "assistant.message":
            # self.messages.append：追加到集合，留给后续步骤处理。
            self.messages.append(data)
        # 分支条件：kind 等于 文本 'assistant.usage'。
        elif kind == "assistant.usage":
            # self.usage：用量；此处设为 按字段组织的字典。
            self.usage = {"input_tokens": data.get("inputTokens") or 0,
                          "output_tokens": data.get("outputTokens") or 0,
                          "input_tokens_details": {"cached_tokens": data.get("cacheReadTokens") or 0,
                                                   "cache_write_tokens": data.get("cacheWriteTokens") or 0}}
            # self.finish：收尾；此处设为 从 data 读取键 文本 'finishReason'，缺失时得到 None 或 文本 ''。
            self.finish = data.get("finishReason") or ""
            # self.refusal：refusal；此处设为 转换成真假值（从 data 读取键 'contentFilterTriggered'，缺失时得到 None） 或 self.finish 等于 文本
            # 'c…。
            self.refusal = bool(data.get("contentFilterTriggered")) or self.finish == "content_filter"
        # 分支条件：kind 等于 文本 'session.error'。
        elif kind == "session.error":
            # The deliberate one-turn SDK limit is the handoff to Freehand, not a failed model response.
            # 分支条件：从 data 读取键 'errorType'，缺失时得到 None 等于 文本 'max_tool_turns' 且 self.complete。
            if data.get("errorType") == "max_tool_turns" and self.complete:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # status：操作状态；此处设为 从 data 读取键 文本 'statusCode'，缺失时得到 None 或 400。
            status = data.get("statusCode") or 400
            # Service exceptions can contain headers, URLs or tokens. Only a fixed explanation crosses the pipe.
            # self.error：捕获的错误或错误数据；此处设为 调用 CopilotError（文本 'Copilot could not complete the request…, st…） 得到的结果。
            self.error = CopilotError("Copilot could not complete the request. Check the selected model, "
                                      "subscription, organization policies and network.", status)
            # self.done.set：发出信号或设置状态，通知其他等待方。
            self.done.set()
        # 分支条件：kind 等于 文本 'session.idle'。
        elif kind == "session.idle":
            # self.done.set：发出信号或设置状态，通知其他等待方。
            self.done.set()
        # 分支条件：self.messages 且 self.usage 不是同一对象 空值 None。
        if self.messages and self.usage is not None:
            # last：最后一项或上次状态；此处设为 self.messages 中 -1 对应的部分。
            last = self.messages[-1]
            # 分支条件：由 (last.get('chunkIndex') or 0) + 1 计算得到的值 不小于 从 last 读取键 'chunkCount'，缺失时得到 None 或 1。
            if (last.get("chunkIndex") or 0) + 1 >= (last.get("chunkCount") or 1):
                # self.complete：完成；此处设为 真值 True。
                self.complete = True
                # self.done.set：发出信号或设置状态，通知其他等待方。
                self.done.set()

    # result：结果；封装Copilot SDK 桥中的这一处理环节。
    # 参数 model：模型标识。
    def result(self, model: str) -> dict:
        # 分支条件：self.error。
        if self.error:
            # 抛出 self.error，让上层按错误路径处理。
            raise self.error
        # extra：附加；此处设为 空字典。
        extra = {}
        # 分支条件：self.window 不是同一对象 空值 None。
        if self.window is not None:
            # 更新 extra['_provider_context_window']，写入 self.window。
            extra["_provider_context_window"] = self.window
        # 分支条件：self.context 不是同一对象 空值 None。
        if self.context is not None:
            # 更新 extra['_provider_context_tokens']，写入 self.context。
            extra["_provider_context_tokens"] = self.context
        # 分支条件：self.refusal。
        if self.refusal:
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"output": {}, "usage": self.usage or {}, "status": "completed", "model": model,
                    "refusal": {"type": "content_filter"}, **extra}
        # 分支条件：self.messages 不成立。
        if not self.messages:
            # 抛出 调用 CopilotError（文本 'Copilot ended the request without an a…） 得到的结果，让上层按错误路径处理。
            raise CopilotError("Copilot ended the request without an assistant response.")
        # calls：本次工具调用集合；此处设为 空列表。
        # seen：已经遇到的标识集合；此处设为 构造去重集合。
        calls, seen = [], set()
        # 遍历 self.messages；逐项处理以保留条目之间的对应关系。
        # 循环变量 message：消息文本或消息对象。
        for message in self.messages:
            # 遍历 从 message 读取键 文本 'toolRequests'，缺失时得到 None 或 空列表；逐项处理以保留条目之间的对应关系。
            # 循环变量 call：工具调用或协议调用。
            for call in message.get("toolRequests") or []:
                # 分支条件：call 中 文本 'toolCallId' 对应的部分 不属于 seen。
                if call["toolCallId"] not in seen:
                    # seen.add：加入集合，利用集合避免重复。
                    seen.add(call["toolCallId"])
                    # calls.append：追加到集合，留给后续步骤处理。
                    calls.append({"id": call["toolCallId"], "type": "function", "function": {
                        "name": call["name"], "arguments": json.dumps(call.get("arguments") or {})}})
        # output：输出内容；此处设为 按字段组织的字典。
        # 推导式变量 m：从 self.messages 逐项取得；仅在本推导式中使用。
        output = {"role": "assistant", "content": "".join(m.get("content") or "" for m in self.messages)}
        # 分支条件：calls。
        if calls:
            # 更新 output['tool_calls']，写入 calls。
            output["tool_calls"] = calls
        # 分支条件：self.reasoning。
        if self.reasoning:
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"event": "response.reasoning_summary_part.done", "data": {}})
        # self.emit：执行发送事件，传入 按字段组织的字典。
        self.emit({"event": "response.output_item.done", "data": {}})
        # self.emit：执行发送事件，传入 按字段组织的字典。
        self.emit({"event": "response.completed", "data": {}})
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"output": output, "usage": self.usage or {}, "model": model,
                "status": "incomplete" if self.finish in ("length", "max_tokens") else "completed",
                "incomplete_details": {"reason": "max_output_tokens"} if self.finish in ("length", "max_tokens")
                else None, **extra}


# options：options；封装Copilot SDK 桥中的这一处理环节。
def options() -> dict:
    # Disable all ambient instruction/tool discovery: the existing Freehand prompt and tool schemas are authoritative.
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"enable_config_discovery": False, "instructions": {"skip_custom_instructions": True},
            "hooks": {"enable_repository_hooks": False, "enable_host_hooks": False},
            "state": {"infinite_sessions": {"enabled": False}, "memory": {"enabled": False},
                      "enable_cross_session_store": False, "skip_embedding_retrieval": True},
            "skills": {"enabled": False}, "execution": {"max_tool_turns": 1,
            "autopilot": {"continuation_enabled": False, "max_continues": 0}},
            "github": {"fetch_managed_settings": True}, "events": {"streaming": True}}


# call：调用；封装Copilot SDK 桥中的这一处理环节。
# 参数 client：客户端实例或客户端标识。
# 参数 sdk：sdk。
# 参数 request：请求数据。
# 参数 emit：发送事件。
async def call(client: Any, sdk: Any, request: dict, emit: Callable[[dict], Any]) -> dict:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from copilot.tools import Tool
    # turn：轮次；此处设为 调用 Turn（emit） 得到的结果。
    turn = Turn(emit)
    # params：调用参数；此处设为 调用 options 得到的结果。
    params = options()
    # params.update：合并新字段或新成员。
    # 推导式变量 t：从 request['tools'] 逐项取得；仅在本推导式中使用。
    params.update(model=request["model"], system_message={"mode": "replace", "content": request["prompt"]},
                  tools={"definitions": [Tool(name=t["name"], description=t["description"],
                         parameters=t["parameters"], handler=None, defer="never", overrides_built_in_tool=True)
                         for t in request["tools"]],
                         "available_tools": [f"custom:{t['name']}" for t in request["tools"]]})
    # 分支条件：从 request 读取键 文本 'effort'，缺失时得到 None。
    if request.get("effort"):
        # model：模型标识；此处设为 调用 next（遍历并筛选后生成 m, 空值 None） 得到的结果。
        # 推导式变量 m：从 await client.list_models() 逐项取得；仅在本推导式中使用。
        model = next((m for m in await client.list_models() if m.id == request["model"]), None)
        # supports：是否支持；此处设为 按 model 不是同一对象 空值 None 选择两个候选值之一。
        supports = model.capabilities.supports if model is not None else None
        # 分支条件：supports 不是同一对象 空值 None 且 supports.reasoning_effort。
        if supports is not None and supports.reasoning_effort:
            # 更新 params.setdefault('inference', {})['reasoning_effort']，写入 request 中 文本 'effort' 对应的部分。
            params.setdefault("inference", {})["reasoning_effort"] = request["effort"]
    # session：会话对象或会话标识；此处设为 等待 调用 client.create_session 得到的结果。
    session = await client.create_session(**params)
    # unsubscribe：unsubscribe；此处设为 调用 session.on（turn.event） 得到的结果。
    unsubscribe = session.on(turn.event)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # check_policy：执行检查策略，传入 等待 从 session.rpc.managed_settings 读取键 ，缺失时得到 None。
        check_policy(await session.rpc.managed_settings.get())
        # imported：imported；此处设为 调用 sdk.SessionHistoryImportConversationRequest.from_dict（按字段组织的字典） 得到的结果。
        imported = sdk.SessionHistoryImportConversationRequest.from_dict({"events": history(request["items"])})
        # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
        await session.rpc.history.import_conversation(imported)
        # Only the imported history reflects what Freehand will send again. Usage after SDK compaction
        # describes a shorter, disposable conversation. This experimental RPC may not be available.
        # 进入受管理区域：调用 contextlib.suppress（Exception） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(Exception):
            # info：当前对象的说明信息；此处设为 (await session.rpc.metadata.get_context_attribution(timeout=1…。
            info = (await session.rpc.metadata.get_context_attribution(timeout=1)).context_attribution
            # 分支条件：info 且 调用 type（info.prompt_token_limit） 得到的结果 是同一对象 int 且 info.prompt_token_limit 大于 0。
            if info and type(info.prompt_token_limit) is int and info.prompt_token_limit > 0:
                # 更新 turn.window，写入 info.prompt_token_limit。
                turn.window = info.prompt_token_limit
                # 分支条件：调用 type（info.total_tokens） 得到的结果 是同一对象 int 且 info.total_tokens 大于 0。
                if type(info.total_tokens) is int and info.total_tokens > 0:
                    # 更新 turn.context，写入 info.total_tokens。
                    turn.context = info.total_tokens
        # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
        await session.rpc.send_messages(sdk.SendMessagesRequest(messages=[], max_tool_turns=1))
        # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
        await turn.done.wait()
        # check_policy：执行检查策略，传入 等待 从 session.rpc.managed_settings 读取键 ，缺失时得到 None。
        check_policy(await session.rpc.managed_settings.get())
        # 将 调用 turn.result（request 中 文本 'model' 对应的部分） 得到的结果 返回给调用方；本函数到此结束。
        return turn.result(request["model"])
    finally:
        # unsubscribe：执行unsubscribe，传入 。
        unsubscribe()
        # A declaration-only tool has no handler. Abort it rather than submitting a made-up tool result.
        # 进入受管理区域：调用 contextlib.suppress（Exception） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(Exception):
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await asyncio.wait_for(session.abort(), 5)
        # 进入受管理区域：调用 contextlib.suppress（Exception） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(Exception):
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await asyncio.wait_for(client.delete_session(session.session_id), 5)


# status：状态；封装Copilot SDK 桥中的这一处理环节。
# 参数 client：客户端实例或客户端标识。
async def status(client: Any) -> dict:
    # info：当前对象的说明信息；此处设为 等待 调用 client.get_auth_status 得到的结果。
    info = await client.get_auth_status()
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"authenticated": info.is_authenticated, "login": info.login or ""}


# storage_decision：存储decision；封装Copilot SDK 桥中的这一处理环节。
# 参数 request：请求数据。
def storage_decision(request: dict) -> bool:
    # Only an explicit true is consent to a credential file; anything else leaves the sign-in unsaved.
    # 将 从 request 读取键 文本 'allow_plaintext'，缺失时得到 None 是同一对象 真值 True 返回给调用方；本函数到此结束。
    return request.get("allow_plaintext") is True


# login：登录；封装Copilot SDK 桥中的这一处理环节。
# 参数 client：客户端实例或客户端标识。
# 参数 sdk：sdk。
# 参数 internal：internal。
# 参数 emit：发送事件。
# 参数 allow_plaintext：允许plaintext。
async def login(client: Any, sdk: Any, internal: Any, emit: Callable[[dict], Any],
                allow_plaintext: bool = False) -> dict:
    # mode="empty" turns the runtime's keychain off, so a device login always ends by asking whether the sign-in may
    # be kept in a file. The session-scoped login API has no field for that answer; this server-scoped one does.
    # *internal* is its entry point, which the SDK does not export: the pinned version is checked by a test.
    # api：API；此处设为 internal(await client._started_client()).account.device_code_…。
    api = internal(await client._started_client()).account.device_code_login
    # flow：流程；此处设为 空值 None。
    # answered：已响应；此处设为 假值 False。
    flow, answered = None, False
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 更新 flow，采用 等待 调用 api._begin（调用 sdk.AccountDeviceCodeLoginBeginRequest 得到的结果） 得到的结果。
        flow = await api._begin(sdk.AccountDeviceCodeLoginBeginRequest(host="https://github.com"))
        # step：步长；此处设为 flow.step。
        step = flow.step
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # data：本次读写的数据；此处设为 调用 step.to_dict 得到的结果。
            data = step.to_dict()
            # kind：条目或事件类型；此处设为 从 data 读取键 文本 'kind'，缺失时得到 None。
            # outcome：outcome；此处设为 从 data.get('result') or {} 读取键 文本 'status'，缺失时得到 None。
            kind, outcome = data.get("kind"), (data.get("result") or {}).get("status")
            # 分支条件：kind 等于 文本 'completed' 且 outcome 等于 文本 'completed'。
            if kind == "completed" and outcome == "completed":
                # 更新 flow，采用 空值 None。
                flow = None                     # the runtime has closed it; cancelling now is a failed request
                # 将 等待 调用 status（client） 得到的结果 返回给调用方；本函数到此结束。
                return await status(client)
            # decision：decision；此处设为 空值 None。
            decision = None
            # 分支条件：outcome 等于 文本 'needs-plaintext-consent'。
            if outcome == "needs-plaintext-consent":
                # 分支条件：allow_plaintext 不成立 或 answered。
                if not allow_plaintext or answered:
                    # 抛出 调用 CopilotError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                    raise CopilotError(
                        "GitHub authorized the sign-in, but it was not saved. Freehand runs the Copilot runtime with "
                        f"its system keychain turned off, so the sign-in can only be kept in a file under {storage()}"
                        ", and that needs your agreement. Run `freehand login copilot` and agree, or use a supported "
                        "environment token; see docs/copilot.md.")
                # 更新 decision, answered，采用 真值 True。
                decision = answered = True
            # 分支条件：kind 等于 文本 'device-code'。
            elif kind == "device-code":
                # 分支条件：移除右侧指定字符：str(data.get('verificationUri') or '')（文本 '/'） 不等于 文本
                # 'https://github.com/login/device'。
                if str(data.get("verificationUri") or "").rstrip("/") != "https://github.com/login/device":
                    # 抛出 调用 CopilotError（文本 'Copilot returned an unexpected GitHub …） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("Copilot returned an unexpected GitHub verification address.")
                # emit：执行发送事件，传入 按字段组织的字典。
                emit({"login": {"url": data["verificationUri"], "code": data["userCode"]}})
            # 分支条件：kind 不等于 文本 'awaiting'。
            elif kind != "awaiting":
                # 分支条件：kind 等于 文本 'error'。
                if kind == "error":
                    # 抛出 调用 CopilotError（文本 'GitHub authorization failed or expired…） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("GitHub authorization failed or expired. Run `freehand login copilot` again.")
                # 分支条件：outcome 等于 文本 'declined'。
                if outcome == "declined":
                    # 抛出 调用 CopilotError（文本 'The GitHub sign-in was declined; nothi…） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("The GitHub sign-in was declined; nothing was saved.")
                # 分支条件：outcome 等于 文本 'needs-account-selection'。
                if outcome == "needs-account-selection":
                    # 抛出 调用 CopilotError（文本 'Copilot found several GitHub accounts …） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("Copilot found several GitHub accounts and Freehand cannot choose between "
                                       "them. Use a supported environment token instead; see docs/copilot.md.")
                # 抛出 调用 CopilotError（文本 'Copilot sign-in stopped at a step Free…） 得到的结果，让上层按错误路径处理。
                raise CopilotError("Copilot sign-in stopped at a step Freehand cannot answer. Use a supported "
                                   "environment token instead; see docs/copilot.md.")
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 step，采用 等待 调用 api._advance（调用 sdk.AccountDeviceCodeLoginAdvanceRequest 得到的…） 得到的结果。
                step = await api._advance(sdk.AccountDeviceCodeLoginAdvanceRequest(flow_id=flow.flow_id,
                                                                                  allow_plaintext=decision))
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:
                # The runtime reports an expired code by failing the request, not with an error step. Its text
                # only selects the message here; it is never shown, because it may carry service details.
                # 分支条件：decision 是同一对象 空值 None 且 文本 'expired' 属于 转成小写便于比较：str(exc)。
                if decision is None and "expired" in str(exc).lower():
                    # 抛出 调用 CopilotError（文本 'The GitHub device code expired before …） 得到的结果，让上层按错误路径处理。
                    raise CopilotError("The GitHub device code expired before it was authorized. "
                                       "Run `freehand login copilot` again.") from None
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
    finally:
        # 分支条件：flow。
        if flow:
            # 进入受管理区域：调用 contextlib.suppress（Exception） 得到的结果；退出时由上下文管理器收尾。
            with contextlib.suppress(Exception):
                # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                await api._cancel(sdk.AccountDeviceCodeLoginRequest(flow_id=flow.flow_id))


# serve：提供服务；封装Copilot SDK 桥中的这一处理环节。
# 参数 emit：发送事件。
async def serve(emit: Callable[[dict], Any]) -> None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from copilot import CopilotClient, RuntimeConnection
        import copilot.rpc as sdk
        from copilot._generated.rpc import _InternalServerRpc
    # 捕获 (ImportError, SyntaxError)，在此执行对应的处理策略。
    except (ImportError, SyntaxError):
        # emit：执行发送事件，传入 按字段组织的字典。
        emit({"error": INSTALL})
        # 将 空值 返回给调用方；本函数到此结束。
        return
    # client：客户端实例或客户端标识；此处设为 调用 CopilotClient 得到的结果。
    client = CopilotClient(mode="empty", runtime=RuntimeConnection.for_inprocess(
        base_directory=str(auth.home() / "copilot-sdk")))
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 循环条件：(line := (await asyncio.to_thread(sys.stdin.readline)))；退出由条件变化、break 或返回控制。
        # line：当前一行文本；在条件计算时保存 等待 调用 asyncio.to_thread（sys.stdin.readline） 得到的结果。
        while line := await asyncio.to_thread(sys.stdin.readline):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # request：请求数据；此处设为 解析 JSON 文本：json（line）。
                request = json.loads(line)
                # operation：操作；此处设为 request 中 文本 'operation' 对应的部分。
                operation = request["operation"]
                # 分支条件：operation 等于 文本 'login'。
                if operation == "login":
                    # result：处理结果；此处设为 等待 调用 login（client, sdk） 得到的结果。
                    result = await login(client, sdk, _InternalServerRpc, emit, storage_decision(request))
                # 分支条件：operation 等于 文本 'logout'。
                elif operation == "logout":
                    # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                    await client.start()
                    # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                    await client.rpc.account.logout_current()
                    # 更新 result，采用 等待 调用 status（client） 得到的结果。
                    result = await status(client)
                # 分支条件：operation 等于 文本 'status'。
                elif operation == "status":
                    # 更新 result，采用 等待 调用 status（client） 得到的结果。
                    result = await status(client)
                else:
                    # info：当前对象的说明信息；此处设为 等待 调用 status（client） 得到的结果。
                    info = await status(client)
                    # 分支条件：info 中 文本 'authenticated' 对应的部分 不成立。
                    if not info["authenticated"]:
                        # 抛出 调用 CopilotError（文本 'Not signed in with GitHub Copilot. Run…, 401） 得到的结果，让上层按错误路径处理。
                        raise CopilotError("Not signed in with GitHub Copilot. Run `freehand login copilot`.", 401)
                    # 分支条件：operation 等于 文本 'models'。
                    if operation == "models":
                        # 更新 result，采用 按字段组织的字典。
                        # 推导式变量 m：从 await client.list_models() 逐项取得；仅在本推导式中使用。
                        result = {"status": info, "models": [{"slug": m.id, "name": m.name}
                                                             for m in await client.list_models()]}
                    # 分支条件：operation 等于 文本 'call'。
                    elif operation == "call":
                        # 更新 result，采用 等待 调用 call（client, sdk） 得到的结果。
                        result = await call(client, sdk, request, emit)
                    else:
                        # 抛出 调用 CopilotError（文本 'Unknown Copilot adapter operation.'） 得到的结果，让上层按错误路径处理。
                        raise CopilotError("Unknown Copilot adapter operation.")
                # emit：执行发送事件，传入 按字段组织的字典。
                emit({"result": result})
            # 捕获 CopilotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except CopilotError as exc:
                # emit：执行发送事件，传入 按字段组织的字典。
                emit({"error": str(exc), "status": exc.status})
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:
                # emit：执行发送事件，传入 按字段组织的字典。
                emit({"error": "The Copilot SDK could not complete this operation. Check its runtime installation, "
                      "sign-in, model access and network; see docs/copilot.md.", "status": 400})
    finally:
        # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
        await client.stop()


# main：主入口；封装Copilot SDK 桥中的这一处理环节。
def main() -> None:
    # output：输出内容；此处设为 sys.stdout。
    output = sys.stdout
    # SDK diagnostics must not share the protocol stream, and may contain service-provided sensitive details.
    # 进入受管理区域：调用 open（os.devnull, 文本 'w'） 得到的结果；调用 contextlib.redirect_stdout（sink） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 sink：sink。
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
        # emit：发送事件；封装Copilot SDK 桥中的这一处理环节。
        # 参数 message：消息文本或消息对象。
        def emit(message: dict) -> None:
            # output.write：把内容写到目标流。
            output.write(json.dumps(message) + "\n")
            # output.flush：把缓冲内容提交到目标。
            output.flush()
        # asyncio.run：执行运行，传入 调用 serve（emit） 得到的结果。
        asyncio.run(serve(emit))


# 只在直接运行此文件时启动入口；作为模块导入时不会自动执行任务。
if __name__ == "__main__":
    # main：执行主入口，传入 。
    main()
