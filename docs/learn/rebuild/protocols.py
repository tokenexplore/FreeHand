"""Small protocol adapters independent of the upstream runtime and network."""
from __future__ import annotations

import json

from harness import Call, Reply, ScriptedProvider, fixture_harness


def wire(items, dialect):
    """Construct the provider-specific request history from the teaching implementation."""
    if dialect not in {"responses", "chat", "messages"}:
        raise ValueError("未知模型协议")
    result = []
    for item in items:
        kind = item["type"]
        if kind == "message":
            if dialect == "responses":
                part = "input_text" if item["role"] == "user" else "output_text"
                chunk = {"type": part, "text": item["text"]}
                result.append({"type": "message", "role": item["role"], "content": [chunk]})
            else:
                result.append({"role": item["role"], "content": item["text"]})
        elif kind == "call":
            args = {"command": item["command"]}
            call_id = item["call_id"]
            if dialect == "responses":
                result.append({"type": "function_call", "call_id": call_id,
                               "name": "bash", "arguments": json.dumps(args)})
            elif dialect == "chat":
                result.append({"role": "assistant", "content": None, "tool_calls": [{
                    "id": call_id, "type": "function", "function": {"name": "bash", "arguments": json.dumps(args)},
                }]})
            else:
                result.append({"role": "assistant", "content": [{
                    "type": "tool_use", "id": call_id, "name": "bash", "input": args,
                }]})
        elif kind == "result":
            output = item["output"]
            call_id = item["call_id"]
            if dialect == "responses":
                result.append({"type": "function_call_output", "call_id": call_id, "output": output})
            elif dialect == "chat":
                result.append({"role": "tool", "tool_call_id": call_id, "content": output})
            else:
                result.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": call_id, "content": output},
                ]})
    return result


def digest_responses(response):
    calls = []
    text = []
    for item in response["output"]:
        if item["type"] == "function_call":
            args = json.loads(item["arguments"])
            calls.append(Call(item["call_id"], args["command"]))
        elif item["type"] == "message":
            text.extend(part["text"] for part in item["content"] if part.get("type") == "output_text")
    return Reply("".join(text), tuple(calls), response.get("status") == "completed")


def sse(event):
    return f"id: {event['seq']}\nevent: {event['kind']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


class RpcError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def dispatch_rpc(request, dispatch):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "无效的协议请求"}}
    request_id = request.get("id")
    try:
        if not isinstance(request.get("method"), str) or not isinstance(request.get("params", {}), dict):
            raise RpcError(-32600, "无效的协议请求")
        result = dispatch(request["method"], request.get("params", {}))
    except RpcError as exc:
        fields = {"error": {"code": exc.code, "message": str(exc)}}
    else:
        fields = {"result": result}
    return {"jsonrpc": "2.0", "id": request_id, **fields} if "id" in request else None


class DemoMCP:
    def handle(self, method, params):
        if method == "initialize":
            return {"protocolVersion": params.get("protocolVersion", "2025-03-26"),
                    "serverInfo": {"name": "learn", "version": "1"}, "capabilities": {"tools": {}}}
        if method == "notifications/initialized":
            return {}
        if method == "tools/list":
            return {"tools": [{"name": "greet", "description": "返回固定问候", "inputSchema": {"type": "object"}}]}
        if method == "tools/call" and params.get("name") == "greet":
            return {"content": [{"type": "text", "text": "你好，Freehand"}]}
        raise RpcError(-32601, "未知的 MCP 方法或工具")


class DemoACP:
    def __init__(self, root, notify):
        self.root = root
        self.notify = notify
        self.session = None
        self.session_id = ""
        self.sessions_created = 0
        self.turn = 0

    def handle(self, method, params):
        if method == "initialize":
            return {"protocolVersion": 1}
        if method == "session/new":
            self.sessions_created += 1
            self.session_id = f"demo-{self.sessions_created}"
            self.session = fixture_harness(self.root / self.session_id)
            return {"sessionId": self.session_id}
        if params.get("sessionId") != self.session_id or self.session is None:
            raise RpcError(-32602, "请先创建教学会话")
        if method == "session/prompt":
            self.turn += 1
            self.session.provider = ScriptedProvider([
                Reply("先写文件。", (Call(f"acp-{self.turn}", "write_hello"),)),
                Reply("文件已写好。"),
            ])
            before = len(self.session.journal.after())
            outcome = self.session.run("运行预设写文件任务")
            for event in self.session.journal.after(before):
                if event["kind"] == "assistant":
                    self.notify({"jsonrpc": "2.0", "method": "session/update", "params": {
                        "sessionId": self.session_id, "update": {"sessionUpdate": "agent_message_chunk",
                                                        "content": {"type": "text", "text": event["text"]}},
                    }})
            return {"stopReason": "end_turn" if outcome.status == "done" else "max_turn_requests"}
        raise RpcError(-32601, "未知的 ACP 方法")
