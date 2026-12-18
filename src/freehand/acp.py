# 中文导读｜编辑器 ACP 接口：通过标准输入输出实现 ACP JSON-RPC，把编辑器操作转换成会话操作。
# 主流程：Stdio 读取一行 JSON → Server 分派方法 → Conversation 管理会话 → 将事件编码为协议通知。
# 设计原因：stdout 是协议通道，不能混入调试文本；协议适配器复用 Agent，不重写工具循环。
"""ACP v1 over newline-delimited JSON-RPC on stdio; no changes to the agent's tools or loop."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import queue
import re
import select
import signal
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from freehand import __version__, acp_mcp, control, mcp, session
from freehand.runtime.agent import image_part

# MAX_BYTES：最大字节常量，集中定义以保持各处使用一致；此处设为 由 16 * 1024 * 1024 计算得到的值。
MAX_BYTES = 16 * 1024 * 1024


# RpcError：自定义异常类型：让调用方识别并单独处理RpcError这一类失败。
class RpcError(Exception):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 code：状态码、代码文本或错误代号。
    # 参数 message：消息文本或消息对象。
    def __init__(self, code: int, message: str):
        # self.code：状态码、代码文本或错误代号；此处设为 code。
        # self.message：消息文本或消息对象；此处设为 message。
        self.code, self.message = code, message


# string：字符串；封装编辑器 ACP 接口中的这一处理环节。
# 参数 obj：数据对象。
# 参数 key：查找键。
def string(obj: dict[str, Any], key: str) -> str:
    # value：当前待处理的值；此处设为 从 obj 读取键 key，缺失时得到 None。
    value = obj.get(key)
    # 分支条件：调用 isinstance（value, str） 得到的结果 不成立 或 value 不成立 或 文本 '\x00' 属于 value。
    if not isinstance(value, str) or not value or "\x00" in value:
        # 抛出 调用 RpcError（-32602, 按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise RpcError(-32602, f"{key} must be a nonempty string.")
    # 将 value 返回给调用方；本函数到此结束。
    return value


# content：内容；封装编辑器 ACP 接口中的这一处理环节。
# 参数 blocks：内容块列表。
def content(blocks: Any) -> tuple[str, list[tuple[str, bytes]]]:
    # 分支条件：调用 isinstance（blocks, list） 得到的结果 不成立 或 blocks 不成立。
    if not isinstance(blocks, list) or not blocks:
        # 抛出 调用 RpcError（-32602, 文本 'prompt must be a nonempty list of c…） 得到的结果，让上层按错误路径处理。
        raise RpcError(-32602, "prompt must be a nonempty list of content blocks.")
    # texts：待合并文本集合；此处设为 空列表。
    # images：随消息携带的图片；此处设为 空列表。
    texts, images = [], []
    # 遍历 blocks；逐项处理以保留条目之间的对应关系。
    # 循环变量 block：当前内容块。
    for block in blocks:
        # 分支条件：调用 isinstance（block, dict） 得到的结果 不成立。
        if not isinstance(block, dict):
            # 抛出 调用 RpcError（-32602, 文本 'Content blocks must be objects.'） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32602, "Content blocks must be objects.")
        # kind：条目或事件类型；此处设为 从 block 读取键 文本 'type'，缺失时得到 None。
        kind = block.get("type")
        # 分支条件：kind 等于 文本 'text'。
        if kind == "text":
            # text：当前文本；此处设为 从 block 读取键 文本 'text'，缺失时得到 None。
            text = block.get("text")
            # 分支条件：调用 isinstance（text, str） 得到的结果 不成立。
            if not isinstance(text, str):
                # 抛出 调用 RpcError（-32602, 文本 'Text content must be a string.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "Text content must be a string.")
            # texts.append：追加到集合，留给后续步骤处理。
            texts.append(text)
        # 分支条件：kind 等于 文本 'resource_link'。
        elif kind == "resource_link":
            # texts.append：追加到集合，留给后续步骤处理。
            texts.append(f"{string(block, 'name')}: {string(block, 'uri')}")
        # 分支条件：kind 属于 包含 2 项的元组。
        elif kind in ("image", "resource"):
            # resource：resource；此处设为 按 kind 等于 文本 'image' 选择两个候选值之一。
            resource = block if kind == "image" else block.get("resource")
            # 分支条件：调用 isinstance（resource, dict） 得到的结果 不成立。
            if not isinstance(resource, dict):
                # 抛出 调用 RpcError（-32602, 文本 'resource must be an object.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "resource must be an object.")
            # label：用于显示的简短标签；此处设为 按 kind 等于 文本 'image' 选择两个候选值之一。
            label = "image" if kind == "image" else string(resource, "uri")
            # 分支条件：kind 等于 文本 'resource' 且 调用 isinstance（从 resource 读取键 'text'，缺失时得到 None, str） 得到的结果。
            if kind == "resource" and isinstance(resource.get("text"), str):
                # texts.append：追加到集合，留给后续步骤处理。
                texts.append(f"{label}:\n{resource['text']}")
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # data：本次读写的数据；此处设为 调用 base64.b64decode（调用 string（resource, 按 kind == 'image' 选择两个候选值之一…） 得到的结果。
                data = base64.b64decode(string(resource, "data" if kind == "image" else "blob"), validate=True)
            # 捕获 (ValueError, binascii.Error)，在此执行对应的处理策略。
            except (ValueError, binascii.Error):
                # 抛出 调用 RpcError（-32602, 文本 'Invalid base64 content.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "Invalid base64 content.") from None
            # mime：内容的媒体类型；此处设为 从 resource 读取键 文本 'mimeType'，缺失时用 文本 ''。
            mime = resource.get("mimeType", "")
            # 分支条件：调用 isinstance（mime, str） 得到的结果 且 调用 mime.startswith（文本 'image/'） 得到的结果。
            if isinstance(mime, str) and mime.startswith("image/"):
                # part：当前内容片段；此处设为 调用 image_part（data） 得到的结果。
                part = image_part(data)
                # 分支条件：part 不成立 或 调用 part['image_url'].startswith（f'data:{mime};'） 得到的结果 不成立。
                if not part or not part["image_url"].startswith(f"data:{mime};"):
                    # 抛出 调用 RpcError（-32602, 文本 'Unsupported image format or mismatc…） 得到的结果，让上层按错误路径处理。
                    raise RpcError(-32602, "Unsupported image format or mismatched MIME type.")
                # images.append：追加到集合，留给后续步骤处理。
                images.append((label, data))
            # 分支条件：kind 等于 文本 'resource'。
            elif kind == "resource":
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # texts.append：追加到集合，留给后续步骤处理。
                    texts.append(f"{label}:\n{data.decode('utf-8')}")
                # 捕获 UnicodeDecodeError，在此执行对应的处理策略。
                except UnicodeDecodeError:
                    # 抛出 调用 RpcError（-32602, 文本 'Binary resources other than images …） 得到的结果，让上层按错误路径处理。
                    raise RpcError(-32602, "Binary resources other than images are not supported.") from None
            else:
                # 抛出 调用 RpcError（-32602, 文本 'Image content requires a supported …） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "Image content requires a supported image MIME type.")
        else:
            # 抛出 调用 RpcError（-32602, 文本 'Unsupported prompt content type.'） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32602, "Unsupported prompt content type.")
    # 更新 text，采用 拼接片段：'\n\n'（texts）。
    text = "\n\n".join(texts)
    # 分支条件：计算长度（images） 大于 control.IMAGES_MAX 或 text.strip() 或 images 不成立。
    if len(images) > control.IMAGES_MAX or not (text.strip() or images):
        # 抛出 调用 RpcError（-32602, 文本 'The prompt is empty or contains too…） 得到的结果，让上层按错误路径处理。
        raise RpcError(-32602, "The prompt is empty or contains too many images (maximum 8).")
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return text, images


# Conversation：集中管理Conversation相关状态与操作。
class Conversation:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 ctl：ctl。
    # 参数 broker：代理。
    # 参数 write：写入。
    def __init__(self, ctl: control.Controller, broker: acp_mcp.Broker, write: Callable[[dict], None]):
        # self.ctl：ctl；此处设为 ctl。
        # self.broker：代理；此处设为 broker。
        # self.write：写入；此处设为 write。
        self.ctl, self.broker, self.write = ctl, broker, write
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()
        # self.active：活跃；此处设为 假值 False。
        self.active = False
        # self.cancelled：cancelled；此处设为 假值 False。
        self.cancelled = False
        # self.cancel_done：取消完成；此处设为 创建跨线程信号：threading。
        self.cancel_done = threading.Event()
        # self.cancel_done.set：发出信号或设置状态，通知其他等待方。
        self.cancel_done.set()
        # self.status：操作状态；此处设为 文本 'error'。
        self.status = "error"
        # self.not_sent：not已发送；此处设为 假值 False。
        self.not_sent = False               # the turn ended before the prompt was recorded
        # self.tool：工具；此处设为 空值 None。
        self.tool: str | None = None
        # self.output：输出内容；此处设为 文本 ''。
        self.output = ""
        # self.finished：finished；此处设为 空值 None。
        self.finished: threading.Thread | None = None
        # ctl.listeners.append：追加到集合，留给后续步骤处理。
        ctl.listeners.append(self.event)

    # update：更新；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 update：更新。
    def update(self, **update: Any) -> None:
        # self.write：把内容写到目标流。
        self.write({"jsonrpc": "2.0", "method": "session/update",
                    "params": {"sessionId": self.ctl.dir.name, "update": update}})

    # text：文本；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 text：当前文本。
    def text(self, kind: str, text: str) -> None:
        # 分支条件：text。
        if text:
            # self.update：合并新字段或新成员。
            self.update(sessionUpdate=kind, content={"type": "text", "text": text})

    # start_tool：开始工具；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 event：当前事件。
    def start_tool(self, event: dict[str, Any]) -> None:
        # self.tool：工具；此处设为 uuid.uuid4().hex。
        self.tool = uuid.uuid4().hex
        # self.output：输出内容；此处设为 文本 ''。
        self.output = ""
        # args：解析后的参数；此处设为 从 event 读取键 文本 'args'，缺失时得到 None 或 空字典。
        args = event.get("args") or {}
        # name：当前名称；此处设为 从 event 读取键 文本 'name'，缺失时用 文本 'tool'。
        name = event.get("name", "tool")
        # self.update：合并新字段或新成员。
        self.update(sessionUpdate="tool_call", toolCallId=self.tool, title=str(args.get("description") or name),
                    kind="execute" if name == "bash" else "other", status="in_progress", rawInput=args)

    # tool_update：工具更新；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 status：操作状态。
    def tool_update(self, text: str, status: str) -> None:
        # 分支条件：self.tool。
        if self.tool:
            # self.update：合并新字段或新成员。
            self.update(sessionUpdate="tool_call_update", toolCallId=self.tool, status=status,
                        content=[{"type": "content", "content": {"type": "text", "text": text}}])

    # event：事件；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 event：当前事件。
    def event(self, event: dict[str, Any]) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.active 不成立。
            if not self.active:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # kind：条目或事件类型；此处设为 event 中 文本 'type' 对应的部分。
            kind = event["type"]
            # 分支条件：kind 属于 包含 2 项的元组。
            if kind in ("text", "reasoning"):
                # self.text：执行文本，传入 按 kind 等于 文本 'text' 选择两个候选值之一, 从 event 读取键 文本 'delta'，缺失时用 文本 ''。
                self.text("agent_message_chunk" if kind == "text" else "agent_thought_chunk", event.get("delta", ""))
            # 分支条件：kind 属于 包含 2 项的元组。
            elif kind in ("retry", "transport_fallback"):
                # ACP chunks cannot be retracted; separate a restarted response from its partial predecessor.
                # self.text：执行文本，传入 文本 'agent_message_chunk', 文本 '\n\n[Retrying the model request; p…。
                self.text("agent_message_chunk", "\n\n[Retrying the model request; partial output may repeat.]\n\n")
            # 分支条件：kind 等于 文本 'tool_start'。
            elif kind == "tool_start":
                # self.start_tool：执行开始工具，传入 event。
                self.start_tool(event)
            # 分支条件：kind 等于 文本 'tool_output' 且 self.tool。
            elif kind == "tool_output" and self.tool:
                # self.output：输出内容；此处设为 由 self.output + event.get('delta', '') 计算得到的值 中 :control.OUTPUT_MAX 对应的部分。
                self.output = (self.output + event.get("delta", ""))[:control.OUTPUT_MAX]
                # self.tool_update：执行工具更新，传入 self.output, 文本 'in_progress'。
                self.tool_update(self.output, "in_progress")
            # 分支条件：kind 等于 文本 'tool_end'。
            elif kind == "tool_end":
                # self.tool_update：执行工具更新，传入 从 event 读取键 文本 'output'，缺失时用 文本 '', 按 从 event 读取键 文本 'ok'，缺失时得到 …。
                self.tool_update(event.get("output", ""), "completed" if event.get("ok") else "failed")
                # self.tool：工具；此处设为 空值 None。
                self.tool = None
            # 分支条件：kind 等于 文本 'turn_end'。
            elif kind == "turn_end":
                # self.status：操作状态；此处设为 event 中 文本 'status' 对应的部分。
                self.status = event["status"]
                # only a session another process took first ends in an error with the message handed back
                # self.not_sent：not已发送；此处设为 self.status 等于 文本 'error' 且 转换成真假值（从 event 读取键 'not_sent'，缺失时得到 None）。
                self.not_sent = self.status == "error" and bool(event.get("not_sent"))
                # 分支条件：self.status 不属于 包含 3 项的元组。
                if self.status not in ("replied", "interrupted", "error"):
                    # self.text：执行文本，传入 文本 'agent_message_chunk', 从 event 读取键 文本 'summary'，缺失时用 文本 ''。
                    self.text("agent_message_chunk", event.get("summary", ""))

    # prompt：提示；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 rid：请求编号。
    # 参数 blocks：内容块列表。
    # 参数 finish：收尾。
    def prompt(self, rid: Any, blocks: Any, finish: Callable[[Any, dict], None]) -> None:
        # text：当前文本；此处设为 调用 content（blocks） 得到的结果。
        # images：随消息携带的图片；此处设为 调用 content（blocks） 得到的结果。
        text, images = content(blocks)
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.active。
            if self.active:
                # 抛出 调用 RpcError（-32000, 文本 'A prompt is already running in this…） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32000, "A prompt is already running in this session.")
            # 分支条件：调用 session.credentials_problem（self.ctl.agent.cfg） 得到的结果。
            if session.credentials_problem(self.ctl.agent.cfg):
                # 抛出 调用 RpcError（-32000, 文本 'Authentication required. Run `freeh…） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32000, "Authentication required. Run `freehand login` in a terminal first.")
            # self.active：活跃；此处设为 真值 True。
            # self.cancelled：cancelled；此处设为 假值 False。
            # self.status：操作状态；此处设为 文本 'error'。
            # self.not_sent：not已发送；此处设为 假值 False。
            self.active, self.cancelled, self.status, self.not_sent = True, False, "error", False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.ctl.send：发送协议数据。
            self.ctl.send(text, images)
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # 更新 self.active，采用 假值 False。
            self.active = False
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise

        # wait：等待；封装编辑器 ACP 接口中的这一处理环节。
        def wait() -> None:
            # self.ctl.worker.join：等待工作线程或进程结束。
            self.ctl.worker.join()
            # 循环条件：真值 True；退出由条件变化、break 或返回控制。
            while True:
                # self.cancel_done.wait：等待操作结束或收到信号。
                self.cancel_done.wait()
                # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
                with self.lock:
                    # 分支条件：调用 self.cancel_done.is_set 得到的结果 不成立。
                    if not self.cancel_done.is_set():
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue
                    # 分支条件：self.tool。
                    if self.tool:
                        # self.tool_update：执行工具更新，传入 self.output, 文本 'failed'。
                        self.tool_update(self.output, "failed")
                        # self.tool：工具；此处设为 空值 None。
                        self.tool = None
                    # reasons：reasons；此处设为 按字段组织的字典。
                    reasons = {"replied": "end_turn", "done": "end_turn", "stopped_refusal": "refusal",
                               "stopped_max_turns": "max_turn_requests", "context_full": "max_tokens"}
                    # 分支条件：self.not_sent。
                    if self.not_sent:
                        # -32000 as for the busy check in prompt(): nothing was recorded, so the client may resend
                        # reply：模型回复或服务响应；此处设为 按字段组织的字典。
                        reply = {"error": {"code": -32000, "message": "Session is running in another Freehand "
                                                                      "process; the prompt was not sent."}}
                    # 分支条件：self.cancelled 或 self.status 等于 文本 'interrupted'。
                    elif self.cancelled or self.status == "interrupted":
                        # 更新 reply，采用 按字段组织的字典。
                        reply = {"result": {"stopReason": "cancelled"}}
                    # 分支条件：self.status 属于 reasons。
                    elif self.status in reasons:
                        # 更新 reply，采用 按字段组织的字典。
                        reply = {"result": {"stopReason": reasons[self.status]}}
                    else:
                        # 更新 reply，采用 按字段组织的字典。
                        reply = {"error": {"code": -32603,
                                           "message": "The Freehand turn failed or reached a usage limit."}}
                    # self.active：活跃；此处设为 假值 False。
                    self.active = False
                    # finish：执行收尾，传入 rid, reply。
                    finish(rid, reply)
                    # 将 空值 返回给调用方；本函数到此结束。
                    return

        # self.finished：finished；此处设为 调用 threading.Thread 得到的结果。
        self.finished = threading.Thread(target=wait, name="freehand-acp-prompt", daemon=True)
        # self.finished.start：启动后台操作。
        self.finished.start()

    # cancel：取消；封装编辑器 ACP 接口中的这一处理环节。
    def cancel(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.active 不成立。
            if not self.active:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.cancelled：cancelled；此处设为 真值 True。
            self.cancelled = True
            # self.cancel_done.clear：清空已有状态，为下一阶段准备。
            self.cancel_done.clear()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.ctl.interrupt：执行interrupt，传入 。
            self.ctl.interrupt()
            # self.broker.cancel：发送取消请求，使正在等待的操作尽快停止。
            self.broker.cancel()
        finally:
            # self.cancel_done.set：发出信号或设置状态，通知其他等待方。
            self.cancel_done.set()

    # replay：replay；封装编辑器 ACP 接口中的这一处理环节。
    def replay(self) -> None:
        # 遍历 调用 control.history（self.ctl.dir） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 event：当前事件。
        for event in control.history(self.ctl.dir):
            # kind：条目或事件类型；此处设为 event 中 文本 'type' 对应的部分。
            kind = event["type"]
            # 分支条件：kind 属于 包含 3 项的元组。
            if kind in ("user", "assistant", "thought"):
                # self.text：执行文本，传入 按字段组织的字典 中 kind 对应的部分, 从 event 读取键 文本 'text'，缺失时用 文本 ''。
                self.text({"user": "user_message_chunk", "assistant": "agent_message_chunk",
                           "thought": "agent_thought_chunk"}[kind], event.get("text", ""))
                # 遍历 从 event 读取键 文本 'pictures'，缺失时用 空列表；逐项处理以保留条目之间的对应关系。
                # 循环变量 name：当前名称。
                for name in event.get("pictures", []):
                    # data：本次读写的数据；此处设为 调用 self.ctl.image_file（转换成文本（由 self.ctl.dir / 'images' / name 计算得到的值）） 得到的结果。
                    # mime：内容的媒体类型；此处设为 调用 self.ctl.image_file（转换成文本（由 self.ctl.dir / 'images' / name 计算得到的值）） 得到的结果。
                    data, mime = self.ctl.image_file(str(self.ctl.dir / "images" / name))
                    # self.update：合并新字段或新成员。
                    self.update(sessionUpdate="user_message_chunk", content={"type": "image", "mimeType": mime,
                                                                            "data": base64.b64encode(data).decode()})
            # 分支条件：kind 等于 文本 'tool'。
            elif kind == "tool":
                # self.start_tool：执行开始工具，传入 event。
                self.start_tool(event)
                # self.tool_update：执行工具更新，传入 从 event 读取键 文本 'output'，缺失时用 文本 '', 按 从 event 读取键 文本 'ok'，缺失时得到 …。
                self.tool_update(event.get("output", ""), "completed" if event.get("ok") else "failed")
                # self.tool：工具；此处设为 空值 None。
                self.tool = None

    # close：关闭；封装编辑器 ACP 接口中的这一处理环节。
    def close(self) -> None:
        # self.cancel：发送取消请求，使正在等待的操作尽快停止。
        self.cancel()
        # 更新 self.ctl.closed，写入 真值 True。
        self.ctl.closed = True
        # self.ctl.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
        self.ctl.suggestions.cancel()
        # 分支条件：self.ctl.tail。
        if self.ctl.tail:
            # self.ctl.tail.set：发出信号或设置状态，通知其他等待方。
            self.ctl.tail.set()
        # 分支条件：self.finished。
        if self.finished:
            # self.finished.join：等待工作线程或进程结束。
            self.finished.join(10)
        # self.broker.close：关闭资源，释放连接或文件句柄。
        self.broker.close()
        # self.ctl.listeners.remove：执行移除，传入 self.event。
        self.ctl.listeners.remove(self.event)


# Server：集中管理Server相关状态与操作。
class Server:
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 write：写入。
    # 参数 overrides：本次调用覆盖默认配置的键值。
    def __init__(self, write: Callable[[dict], None], overrides: dict[str, Any] | None = None):
        # self.write：写入；此处设为 write。
        # self.overrides：本次调用覆盖默认配置的键值；此处设为 overrides 或 空字典。
        self.write, self.overrides = write, overrides or {}
        # self.initialized：initialized；此处设为 假值 False。
        self.initialized = False
        # self.sessions：会话；此处设为 空字典。
        self.sessions: dict[str, Conversation] = {}
        # self.pending：尚待处理的内容；此处设为 构造去重集合。
        self.pending: set[Any] = set()
        # self.lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.lock = threading.Lock()

    # finish：收尾；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 rid：请求编号。
    # 参数 reply：模型回复或服务响应。
    def finish(self, rid: Any, reply: dict[str, Any]) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.write：把内容写到目标流。
            self.write({"jsonrpc": "2.0", "id": rid, **reply})
            # self.pending.discard：执行discard，传入 rid。
            self.pending.discard(rid)

    # receive：接收；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 raw：尚未解析或规范化的原始输入。
    def receive(self, raw: bytes) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # msg：当前消息；此处设为 解析 JSON 文本：json（把字节解码为文本：raw（文本 'utf-8'））。
            msg = json.loads(raw.decode("utf-8"))
        # 捕获 (ValueError, UnicodeDecodeError)，在此执行对应的处理策略。
        except (ValueError, UnicodeDecodeError):
            # self.write：把内容写到目标流。
            self.write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：调用 isinstance（msg, dict） 得到的结果 不成立 或 从 msg 读取键 'jsonrpc'，缺失时得到 None 不等于 文本 '2.0' 或 调用 isinstance（ms…。
        if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str)
                or ("id" in msg and type(msg["id"]) not in (int, str, type(None)))):
            # self.write：把内容写到目标流。
            self.write({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}})
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # method：方法；此处设为 msg 中 文本 'method' 对应的部分。
        # rid：请求编号；此处设为 从 msg 读取键 文本 'id'，缺失时得到 None。
        method, rid = msg["method"], msg.get("id")
        # notification：notification；此处设为 文本 'id' 不属于 msg。
        notification = "id" not in msg
        # 分支条件：notification 且 method 不等于 文本 'session/cancel'。
        if notification and method != "session/cancel":
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：notification 不成立。
        if not notification:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # 分支条件：rid 属于 self.pending。
                if rid in self.pending:
                    # Do not send a second response bearing the id of the still-running request.
                    # self.write：把内容写到目标流。
                    self.write({"jsonrpc": "2.0", "id": None,
                                "error": {"code": -32600, "message": "Duplicate outstanding request id"}})
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # self.pending.add：加入集合，利用集合避免重复。
                self.pending.add(rid)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # params：调用参数；此处设为 从 msg 读取键 文本 'params'，缺失时用 空字典。
            params = msg.get("params", {})
            # 分支条件：调用 isinstance（params, dict） 得到的结果 不成立。
            if not isinstance(params, dict):
                # 抛出 调用 RpcError（-32602, 文本 'params must be an object.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "params must be an object.")
            # result：处理结果；此处设为 调用 self.dispatch（method, params） 得到的结果。
            result = self.dispatch(method, params, rid)
            # 分支条件：method 等于 文本 'session/prompt'。
            if method == "session/prompt":
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # reply：模型回复或服务响应；此处设为 按字段组织的字典。
            reply = {"result": result}
        # 捕获 RpcError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except RpcError as exc:
            # 更新 reply，采用 按字段组织的字典。
            reply = {"error": {"code": exc.code, "message": exc.message}}
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 更新 reply，采用 按字段组织的字典。
            reply = {"error": {"code": -32602, "message": "Invalid session or MCP configuration."}}
        # 捕获 control.ControlError，在此执行对应的处理策略。
        except control.ControlError:
            # 更新 reply，采用 按字段组织的字典。
            reply = {"error": {"code": -32000, "message": "Session is busy or unavailable."}}
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # Client MCP values and provider errors may carry secrets. Protocol diagnostics must not echo them.
            # 更新 reply，采用 按字段组织的字典。
            reply = {"error": {"code": -32603, "message": "Freehand could not complete the request."}}
        # 分支条件：notification 不成立。
        if not notification:
            # self.finish：执行收尾，传入 rid, reply。
            self.finish(rid, reply)

    # dispatch：dispatch；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 method：方法。
    # 参数 params：调用参数。
    # 参数 rid：请求编号。
    def dispatch(self, method: str, params: dict[str, Any], rid: Any) -> dict[str, Any]:
        # 分支条件：method 等于 文本 'initialize'。
        if method == "initialize":
            # 分支条件：self.initialized。
            if self.initialized:
                # 抛出 调用 RpcError（-32600, 文本 'Already initialized.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32600, "Already initialized.")
            # 分支条件：调用 type（params.get('protocolVersion')） 得到的结果 不是同一对象 int 或 params 中 'protocolVersion' 对应的部分 小于 1。
            if type(params.get("protocolVersion")) is not int or params["protocolVersion"] < 1:
                # 抛出 调用 RpcError（-32602, 文本 'protocolVersion must be a positive …） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "protocolVersion must be a positive integer.")
            # 分支条件：调用 isinstance（从 params 读取键 'clientCapabilities'，缺失时用 {}, dict） 得到的结果 不成立。
            if not isinstance(params.get("clientCapabilities", {}), dict):
                # 抛出 调用 RpcError（-32602, 文本 'clientCapabilities must be an objec…） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "clientCapabilities must be an object.")
            # self.initialized：initialized；此处设为 真值 True。
            self.initialized = True
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"protocolVersion": 1, "agentInfo": {"name": "freehand", "version": __version__},
                    "agentCapabilities": {"loadSession": True,
                                          "promptCapabilities": {"image": True, "embeddedContext": True},
                                          "mcpCapabilities": {"http": True, "sse": False}}, "authMethods": []}
        # 分支条件：self.initialized 不成立。
        if not self.initialized:
            # 抛出 调用 RpcError（-32600, 文本 'Initialize the connection first.'） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32600, "Initialize the connection first.")
        # 分支条件：method 属于 包含 2 项的元组。
        if method in ("session/new", "session/load"):
            # 将 调用 self.open（params） 得到的结果 返回给调用方；本函数到此结束。
            return self.open(params, load=method == "session/load")
        # 分支条件：method 不属于 包含 2 项的元组。
        if method not in ("session/prompt", "session/cancel"):
            # 抛出 调用 RpcError（-32601, 文本 'Method not found'） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32601, "Method not found")
        # sid：会话编号；此处设为 调用 string（params, 文本 'sessionId'） 得到的结果。
        sid = string(params, "sessionId")
        # conv：会话；此处设为 从 self.sessions 读取键 sid，缺失时得到 None。
        conv = self.sessions.get(sid)
        # 分支条件：conv 是同一对象 空值 None。
        if conv is None:
            # 抛出 调用 RpcError（-32602, 文本 'Unknown sessionId; create or load t…） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32602, "Unknown sessionId; create or load the session first.")
        # 分支条件：method 等于 文本 'session/cancel'。
        if method == "session/cancel":
            # conv.cancel：发送取消请求，使正在等待的操作尽快停止。
            conv.cancel()
        else:
            # conv.prompt：执行提示，传入 rid, 从 params 读取键 文本 'prompt'，缺失时得到 None, self.finish。
            conv.prompt(rid, params.get("prompt"), self.finish)
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}

    # open：打开；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 params：调用参数。
    # 参数 load：加载。
    def open(self, params: dict[str, Any], *, load: bool) -> dict[str, Any]:
        # 分支条件：计算长度（self.sessions） 不小于 64 且 （load 不成立 或 params.get('sessionId') 不属于 self.sessions）。
        if len(self.sessions) >= 64 and (not load or params.get("sessionId") not in self.sessions):
            # 抛出 调用 RpcError（-32001, 文本 'Too many open sessions; start anoth…） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32001, "Too many open sessions; start another ACP connection.")
        # cwd：命令执行的工作目录；此处设为 构造路径对象（调用 string（params, 文本 'cwd'） 得到的结果）。
        cwd = Path(string(params, "cwd"))
        # 分支条件：调用 cwd.is_absolute 得到的结果 不成立 或 调用 cwd.is_dir 得到的结果 不成立。
        if not cwd.is_absolute() or not cwd.is_dir():
            # 抛出 调用 RpcError（-32602, 文本 'cwd must be an existing absolute di…） 得到的结果，让上层按错误路径处理。
            raise RpcError(-32602, "cwd must be an existing absolute directory.")
        # 更新 cwd，采用 解析实际路径：cwd。
        cwd = cwd.resolve()
        # specs：协议定义；此处设为 调用 acp_mcp.validate（从 params 读取键 文本 'mcpServers'，缺失时得到 None, cwd） 得到的结果。
        specs = acp_mcp.validate(params.get("mcpServers"), cwd)
        # 分支条件：load。
        if load:
            # sid：会话编号；此处设为 调用 string（params, 文本 'sessionId'） 得到的结果。
            sid = string(params, "sessionId")
            # 分支条件：检查整个文本是否符合规则：re（文本 '[A-Za-z0-9][A-Za-z0-9_.-]*', sid） 不成立。
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", sid):
                # 抛出 调用 RpcError（-32602, 文本 'Invalid sessionId.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "Invalid sessionId.")
            # directory：目标目录；此处设为 由 session.sessions_dir() / sid 计算得到的值。
            directory = session.sessions_dir() / sid
            # 分支条件：调用 directory.is_symlink 得到的结果 或 检查是否为普通文件：directory / 'config.json' 不成立。
            if directory.is_symlink() or not (directory / "config.json").is_file():
                # 抛出 调用 RpcError（-32602, 文本 'Session not found.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "Session not found.")
            # config：配置对象；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：directory / 'config.json'）。
            config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
            # 分支条件：解析实际路径：Path(config['workdir']) 不等于 cwd。
            if Path(config["workdir"]).resolve() != cwd:
                # 抛出 调用 RpcError（-32602, 文本 'cwd does not match the saved sessio…） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32602, "cwd does not match the saved session directory.")
            # old：旧值或旧状态；此处设为 从 self.sessions 读取键 sid，缺失时得到 None。
            old = self.sessions.get(sid)
            # 分支条件：old。
            if old:
                # 分支条件：old.active。
                if old.active:
                    # 抛出 调用 RpcError（-32000, 文本 'Cannot load a session while a promp…） 得到的结果，让上层按错误路径处理。
                    raise RpcError(-32000, "Cannot load a session while a prompt is running.")
                # old.close：关闭资源，释放连接或文件句柄。
                old.close()
                # 删除 self.sessions[sid]，避免后续继续使用这些旧状态。
                del self.sessions[sid]
        else:
            # 更新 directory，采用 调用 session.create（cwd） 得到的结果。
            directory = session.create(cwd, interactive=True, overrides=self.overrides)
        # broker：代理；此处设为 调用 acp_mcp.Broker（directory, specs） 得到的结果。
        broker = acp_mcp.Broker(directory, specs)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # ctl：ctl；此处设为 调用 control.Controller（directory, cwd） 得到的结果。
            ctl = control.Controller(directory, cwd)
            # 分支条件：调用 ctl.locked_elsewhere 得到的结果。
            if ctl.locked_elsewhere():
                # 更新 ctl.closed，写入 真值 True。
                ctl.closed = True
                # 抛出 调用 RpcError（-32000, 文本 'Session is running in another Freeh…） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32000, "Session is running in another Freehand process.")
            # known：已经掌握的映射或集合；此处设为 调用 acp_mcp.servers（调用 session.load_settings 得到的结果, directory） 得到的结果。
            known = acp_mcp.servers(session.load_settings(), directory)
            # names：名称集合；此处设为 遍历并筛选后生成 name。
            # 推导式变量 name：从 known.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 spec：从 known.items() 逐项取得；仅在本推导式中使用。
            names = [name for name, spec in known.items() if not spec.get("_acp_removed")]
            # 更新 ctl.mcp_names，写入 names。
            ctl.mcp_names = names
            # 分支条件：load 且 ctl.fresh 不成立。
            if load and not ctl.fresh:
                # 更新 ctl.mcp_refresh，写入 由 '<context>\nMCP connections have been refreshed for this sess……。
                ctl.mcp_refresh = ("<context>\nMCP connections have been refreshed for this session. "
                                   "The current server list replaces the earlier list.\n"
                                   + (mcp.note(names, session.own_command() + " mcp") if names else "No MCP servers.")
                                   + "\n</context>")
            # conv：会话；此处设为 调用 Conversation（ctl, broker） 得到的结果。
            conv = Conversation(ctl, broker, self.write)
            # 分支条件：load。
            if load:
                # conv.replay：执行replay，传入 。
                conv.replay()
            # 更新 self.sessions[directory.name]，写入 conv。
            self.sessions[directory.name] = conv
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:
            # 分支条件：文本 'ctl' 属于 调用 locals 得到的结果。
            if "ctl" in locals():
                # 更新 ctl.closed，写入 真值 True。
                ctl.closed = True
                # ctl.suggestions.cancel：发送取消请求，使正在等待的操作尽快停止。
                ctl.suggestions.cancel()
            # broker.close：关闭资源，释放连接或文件句柄。
            broker.close()
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        # 将 按 load 选择两个候选值之一 返回给调用方；本函数到此结束。
        return {} if load else {"sessionId": directory.name}

    # close：关闭；封装编辑器 ACP 接口中的这一处理环节。
    def close(self) -> None:
        # 遍历 调用 self.sessions.values 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 conv：会话。
        for conv in self.sessions.values():
            # conv.cancel：发送取消请求，使正在等待的操作尽快停止。
            conv.cancel()
        # 遍历 调用 self.sessions.values 得到的结果；逐项处理以保留条目之间的对应关系。
        for conv in self.sessions.values():
            # conv.close：关闭资源，释放连接或文件句柄。
            conv.close()


# Stdio：集中管理Stdio相关状态与操作。
class Stdio:
    """Bounded output: memory stays bounded however slowly the client reads, and a client that stops reading holds up a
    sender (and with it a cancellation) for at most STALL_S, after which it counts as gone."""
    # STALL_S：stalls常量，集中定义以保持各处使用一致；此处设为 5。
    STALL_S = 5                      # how long the client may leave one message unread before it counts as gone

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self):
        # self.queue：队列；此处设为 调用 queue.Queue 得到的结果。
        self.queue: queue.Queue[bytes] = queue.Queue(maxsize=128)
        # self.stopped：stopped；此处设为 创建跨线程信号：threading。
        self.stopped = threading.Event()
        # self.done：是否完成或已完成对象；此处设为 创建跨线程信号：threading。
        self.done = threading.Event()
        # self.thread：thread；此处设为 调用 threading.Thread 得到的结果。
        self.thread = threading.Thread(target=self.write, name="freehand-acp-stdout", daemon=True)
        # self.thread.start：启动后台操作。
        self.thread.start()

    # send：发送；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 msg：当前消息。
    def send(self, msg: dict[str, Any]) -> None:
        # 分支条件：调用 self.stopped.is_set 得到的结果。
        if self.stopped.is_set():
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # data：本次读写的数据；此处设为 把文本编码为字节：json.dumps(msg, ensure_ascii=False) + '\n'（文本 'utf-8'）。
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        # A burst, such as the replay of a long session on session/load, outruns the writer even while the client
        # reads: wait for room. write() decides when the client has stopped reading, and sets stopped then.
        # 循环条件：调用 self.stopped.is_set 得到的结果 不成立；退出由条件变化、break 或返回控制。
        while not self.stopped.is_set():
            # 进入受管理区域：调用 contextlib.suppress（queue.Full） 得到的结果；退出时由上下文管理器收尾。
            with contextlib.suppress(queue.Full):
                # self.queue.put：执行put，传入 data。
                self.queue.put(data, timeout=.1)
                # 将 空值 返回给调用方；本函数到此结束。
                return

    # write：写入；封装编辑器 ACP 接口中的这一处理环节。
    def write(self) -> None:
        # fd：文件描述符；此处设为 调用 sys.stdout.fileno 得到的结果。
        fd = sys.stdout.fileno()
        # os.set_blocking：执行设置blocking，传入 fd, 假值 False。
        os.set_blocking(fd, False)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 循环条件：调用 self.stopped.is_set 得到的结果 不成立；退出由条件变化、break 或返回控制。
            while not self.stopped.is_set():
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # data：本次读写的数据；此处设为 调用 memoryview（从 self.queue 读取键 ，缺失时得到 None） 得到的结果。
                    data = memoryview(self.queue.get(timeout=.1))
                # 捕获 queue.Empty，在此执行对应的处理策略。
                except queue.Empty:
                    # 分支条件：调用 self.done.is_set 得到的结果。
                    if self.done.is_set():
                        # 将 空值 返回给调用方；本函数到此结束。
                        return
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # deadline：本次等待的截止时间；此处设为 由 time.monotonic() + self.STALL_S 计算得到的值。
                deadline = time.monotonic() + self.STALL_S
                # 循环条件：data 且 调用 self.stopped.is_set 得到的结果 不成立；退出由条件变化、break 或返回控制。
                while data and not self.stopped.is_set():
                    # 分支条件：读取不受系统校时影响的计时值：time 大于 deadline。
                    if time.monotonic() > deadline:
                        # self.stopped.set：发出信号或设置状态，通知其他等待方。
                        self.stopped.set()
                        # 结束当前循环，转到循环后面的处理。
                        break
                    # 分支条件：调用 select.select（空列表, 包含 1 项的列表） 得到的结果 中 1 对应的部分。
                    if select.select([], [fd], [], .1)[1]:
                        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                        try:
                            # 更新 data，采用 data 中 os.write(fd, data): 对应的部分。
                            data = data[os.write(fd, data):]
                        # 捕获 BlockingIOError，在此执行对应的处理策略。
                        except BlockingIOError:
                            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                            continue
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        finally:
            # self.stopped.set：发出信号或设置状态，通知其他等待方。
            self.stopped.set()                 # however the writer ends, no sender is left waiting for room


# run：运行；封装编辑器 ACP 接口中的这一处理环节。
# 参数 overrides：本次调用覆盖默认配置的键值。
def run(overrides: dict[str, Any] | None = None) -> int:
    # wire：实际发送到服务商的请求结构；此处设为 调用 Stdio 得到的结果。
    wire = Stdio()
    # server：服务端对象；此处设为 调用 Server（wire.send, overrides） 得到的结果。
    server = Server(wire.send, overrides)
    # buffer：缓冲；此处设为 b''。
    buffer = b""
    # previous：上一次的值；此处设为 调用 signal.getsignal（signal.SIGTERM） 得到的结果。
    previous = signal.getsignal(signal.SIGTERM)

    # stop：停止；封装编辑器 ACP 接口中的这一处理环节。
    # 参数 _：内部辅助操作。
    def stop(*_: Any) -> None:
        # 抛出 KeyboardInterrupt，让上层按错误路径处理。
        raise KeyboardInterrupt

    # signal.signal：执行信号，传入 signal.SIGTERM, stop。
    signal.signal(signal.SIGTERM, stop)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # fd：文件描述符；此处设为 调用 sys.stdin.fileno 得到的结果。
        fd = sys.stdin.fileno()
        # 循环条件：调用 wire.stopped.is_set 得到的结果 不成立；退出由条件变化、break 或返回控制。
        while not wire.stopped.is_set():
            # 分支条件：调用 select.select（[fd], []） 得到的结果 中 0 对应的部分 不成立。
            if not select.select([fd], [], [], .1)[0]:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # chunk：本次读到的数据片段；此处设为 调用 os.read（fd, 65536） 得到的结果。
            chunk = os.read(fd, 65536)
            # 分支条件：chunk 不成立。
            if not chunk:
                # 结束当前循环，转到循环后面的处理。
                break
            # 更新 buffer：buffer += chunk；在原有值上应用本次变化。
            buffer += chunk
            # 循环条件：b'\n' 属于 buffer；退出由条件变化、break 或返回控制。
            while b"\n" in buffer:
                # raw：尚未解析或规范化的原始输入；此处设为 按分隔符拆分文本：buffer（b'\n', 1）。
                raw, buffer = buffer.split(b"\n", 1)
                # 分支条件：计算长度（raw） 大于 MAX_BYTES。
                if len(raw) > MAX_BYTES:
                    # 抛出 调用 RpcError（-32600, 文本 'ACP message exceeds 16 MiB.'） 得到的结果，让上层按错误路径处理。
                    raise RpcError(-32600, "ACP message exceeds 16 MiB.")
                # server.receive：执行接收，传入 raw。
                server.receive(raw)
            # 分支条件：计算长度（buffer） 大于 MAX_BYTES。
            if len(buffer) > MAX_BYTES:
                # 抛出 调用 RpcError（-32600, 文本 'ACP message exceeds 16 MiB.'） 得到的结果，让上层按错误路径处理。
                raise RpcError(-32600, "ACP message exceeds 16 MiB.")
    # 捕获 RpcError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except RpcError as exc:
        # wire.send：发送协议数据。
        wire.send({"jsonrpc": "2.0", "id": None, "error": {"code": exc.code, "message": exc.message}})
    # 捕获 (KeyboardInterrupt, BrokenPipeError)，在此执行对应的处理策略。
    except (KeyboardInterrupt, BrokenPipeError):
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    finally:
        # 进入受管理区域：调用 contextlib.suppress（KeyboardInterrupt） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(KeyboardInterrupt):
            # server.close：关闭资源，释放连接或文件句柄。
            server.close()
        # wire.done.set：发出信号或设置状态，通知其他等待方。
        wire.done.set()
        # wire.thread.join：等待工作线程或进程结束。
        wire.thread.join(6)
        # signal.signal：执行信号，传入 signal.SIGTERM, previous。
        signal.signal(signal.SIGTERM, previous)
    # 将 0 返回给调用方；本函数到此结束。
    return 0
