"""Executable acceptance checks for the eight reconstruction steps."""
from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.request
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory


def verify(condition, description):
    if not condition:
        raise AssertionError(description)


def tool_items(items):
    return [item for item in items if item["type"] in {"call", "result"}]


def loop(root):
    from harness import fixture_harness

    agent = fixture_harness(root)
    end = agent.run("把 hello 写入 hello.txt 并检查")
    requests = agent.provider.requests
    calls = tool_items(requests[1])
    verify(end.status == "done" and end.turns == 2 and agent.tools.started == 1, "应结束在第二次模型请求")
    verify([item["type"] for item in calls] == ["call", "result"], "第二次请求应包括工具调用与结果")
    verify(calls[0]["call_id"] == calls[1]["call_id"], "工具标识应匹配")
    contents = (root / "work" / "hello.txt").read_text(encoding="utf-8")
    verify(contents == "hello\n", "文件内容应来自实际工具进程")
    return {"两次模型请求": requests, "文件内容": contents, "结果": asdict(end),
            "运行事件": agent.journal.after()}


def tools(root):
    from harness import Call, FixtureTools, Harness, Reply, ScriptedProvider

    evidence = {}
    for command in ("invalid", "fail", "slow", "write_hello"):
        work = root / command
        fake = ScriptedProvider([Reply(calls=(Call("c1", command),)), Reply("读到了工具结果")])
        runner = FixtureTools(work / "work", timeout=0.25 if command == "slow" else 2)
        agent = Harness(work / "session", fake, runner)
        end = agent.run("运行教学用例", max_turns=1 if command == "write_hello" else 2)
        output = tool_items(agent.history.items)[1]["output"]
        evidence[command] = {"执行次数": runner.started, "工具输出": output, "状态": end.status}
    verify(evidence["invalid"]["执行次数"] == 0, "未通过检查的参数不得启动进程")
    verify("退出码 3" in evidence["fail"]["工具输出"], "普通非零退出应进入工具结果")
    verify("超时" in evidence["slow"]["工具输出"], "超时应结束进程组并给出结果")
    verify(evidence["write_hello"]["状态"] == "max_turns" and (root / "write_hello/work/hello.txt").is_file(),
           "轮数上限阻止续问，已执行的写入仍保留")
    return {"四种结果": evidence}


def history(root):
    from harness import Call, FixtureTools, Harness, Reply, ScriptedProvider, Transcript, message, tool_result

    store = Transcript(root / "session")
    first = message("user", "请保留验证结果")
    store.items = [first, message("assistant", "这一段可以缩短")]
    store.save(accepted=True)
    running = [Call("new", "read_hello").item(), tool_result("new", "hello")]
    store.items.extend(running)
    store.path.write_text(json.dumps({"items": [first]}), encoding="utf-8")
    verify(store.adopt_edit() == "接受编辑" and store.items == [first, *running], "必须保留这一轮的新尾部")
    shortened = store.items[:]
    store.path.write_text("{broken", encoding="utf-8")
    verify("格式错误" in store.adopt_edit() and store.items == shortened, "坏 JSON 应保留内存工作状态")
    verify(store.restore() and len(store.items) == 2, "拒绝编辑时应恢复最后接受的版本")

    interrupted = Transcript(root / "interrupted")
    interrupted.items = [first, Call("c1", "write_hello").item()]
    interrupted.save()
    resumed = Transcript(root / "interrupted")
    verify(resumed.repair() == 1 and resumed.repair() == 0, "重开会话后只补一次缺失结果")
    fake = ScriptedProvider([Reply(calls=(Call("c1", "write_hello"),)), Reply("已恢复")])
    agent = Harness(root / "reject", fake, FixtureTools(root / "work"))

    def edit_after_first(turn, file):
        if turn == 1:
            orphan = tool_result("never-called", "非法配对")
            file.write_text(json.dumps({"items": [first, orphan]}), encoding="utf-8")

    result = agent.run("用固定脚本处理编辑冲突", before_reply=edit_after_first)
    verify(result.status == "done" and result.turns == 3, "拒收后应回滚并再次请求")
    verify(agent.tools.started == 1, "恢复过程中不应重放已执行的命令")
    return {"缩短后的历史": shortened, "重开后配对": resumed.items, "回退事件": agent.journal.after()}


def codecs(_root):
    from harness import Call, message, tool_result
    from protocols import digest_responses, wire

    entries = [message("user", "读文件"), Call("c1", "read_hello").item(), tool_result("c1", "hello")]
    payloads = {name: wire(entries, name) for name in ("responses", "chat", "messages")}
    verify(payloads["responses"][-1]["call_id"] == "c1", "Responses 调用标识")
    verify(payloads["chat"][-1]["tool_call_id"] == "c1", "Chat 调用标识")
    verify(payloads["messages"][-1]["content"][0]["tool_use_id"] == "c1", "Messages 调用标识")
    reply = digest_responses({"status": "incomplete", "output": [{
        "type": "function_call", "call_id": "c2", "arguments": '{"command":"read_hello"}',
    }]})
    verify(reply.calls[0].call_id == "c2" and not reply.complete, "截断响应需要保留完成标记")
    return {"请求历史": payloads, "规范化回复": asdict(reply)}


def browser(root):
    from surfaces import make_server

    with make_server(root) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/run", method="POST"), timeout=2) as response:
                after = json.load(response)["after"]
            with urllib.request.urlopen(url + f"/events?after={after}", timeout=5) as response:
                rows = response.read().decode().splitlines()
                events = [json.loads(row[6:]) for row in rows if row.startswith("data: ")]
            cursor = events[-2]["seq"]
            request = urllib.request.Request(url + f"/events?after={after}", headers={"Last-Event-ID": str(cursor)})
            with urllib.request.urlopen(request, timeout=5) as response:
                replay = [row for row in response.read().decode().splitlines() if row.startswith("data: ")]
        finally:
            server.shutdown()
            thread.join()
    kinds = [event["kind"] for event in events]
    verify(kinds == ["user", "model_call", "assistant", "tool_start", "tool_end", "model_call", "assistant", "finish"],
           "浏览器与工具循环的事件次序应一致")
    verify(len(replay) == 1 and json.loads(replay[0][6:])["kind"] == "finish", "重连应续读游标之后的事件")
    return {"浏览器接收": events, "重连后的事件": [json.loads(row[6:]) for row in replay]}


def workspace(root):
    from workspace import Drafts, Workspace, workspace_example

    result = workspace_example(root)
    verify(result["撤销结果"]["restored"] == ["hello.txt"], "撤销应只恢复本轮变更文件")
    verify(result["最后文件"]["notes.txt"] == "用户的独立改动\n", "其他文件的用户改动应保留")
    verify(result["保存的草稿"] == {"s2": "另一个会话"}, "迟到写入不可恢复已删除草稿")
    work = Workspace(root)
    before = work.snapshot()
    work.target("hello.txt").write_text("新文件\n", encoding="utf-8")
    after = work.snapshot()
    work.target("hello.txt").write_text("用户修改\n", encoding="utf-8")
    conflict = work.undo(before, after)
    verify(conflict["conflicts"] == ["hello.txt"] and work.snapshot()["hello.txt"] == "用户修改\n",
           "同一文件上的后续用户修改应阻止撤销")
    verify(Drafts(root / "drafts.sqlite").read() == {"s2": "另一个会话"}, "草稿应跨连接保存")
    return {**result, "冲突示例": conflict}


def protocols(root):
    from protocols import DemoACP, DemoMCP, dispatch_rpc

    def rpc(target, number, method, **params):
        return dispatch_rpc({"jsonrpc": "2.0", "id": number, "method": method, "params": params}, target.handle)

    mcp = DemoMCP()
    discovered = rpc(mcp, 1, "tools/list")
    called = rpc(mcp, 2, "tools/call", name="greet")
    notices = []
    acp = DemoACP(root, notices.append)
    session_id = rpc(acp, 3, "session/new")["result"]["sessionId"]
    prompt = rpc(acp, 4, "session/prompt", sessionId=session_id, prompt=[{"type": "text", "text": "写入样例"}])
    again = rpc(acp, 5, "session/prompt", sessionId=session_id)
    verify(discovered["result"]["tools"][0]["name"] == "greet", "应先能发现工具")
    verify(called["id"] == 2 and called["result"]["content"][0]["text"] == "你好，Freehand", "调用应匹配请求标识")
    verify(prompt["result"]["stopReason"] == again["result"]["stopReason"] == "end_turn", "会话应继续接受任务")
    verify(len(notices) == 4 and notices[0]["params"]["sessionId"] == session_id, "通知应归属对应会话")
    return {"MCP 工具列表": discovered, "MCP 工具结果": called, "ACP 完成响应": prompt, "ACP 通知": notices}


def assembled(root):
    from harness import Transcript, fixture_harness

    sample = fixture_harness(root)
    end = sample.run("完成贯穿练习")
    reopened = Transcript(root / "session")
    verify(end.status == "done" and reopened.repair() == 0, "完成的会话应可以从磁盘重新载入")
    events = sample.journal.after()
    verify(events[-1]["kind"] == "finish", "时间线必须有结束事件")
    return {"可读产物": sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()),
            "重新读入的消息": reopened.items, "最后状态": asdict(end)}


STAGES = {"loop": loop, "tools": tools, "history": history, "wire": codecs, "browser": browser,
          "workspace": workspace, "protocols": protocols, "assemble": assembled}


def check(stage):
    with TemporaryDirectory(prefix="freehand-rebuild-") as folder:
        return STAGES[stage](Path(folder))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*STAGES, "all"), nargs="?", default="all")
    args = parser.parse_args()
    stages = STAGES if args.stage == "all" else {args.stage: STAGES[args.stage]}
    for stage in stages:
        try:
            print(json.dumps({"验收": stage, "结果": "通过", "证据": check(stage)}, ensure_ascii=False, indent=2))
        except AssertionError as exc:
            print(f"{stage} 未通过：{exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
