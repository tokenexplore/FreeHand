"""Run fixed examples against this checkout in a temporary process started by serve.py."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from fakes import FakeResponses, call, make_session, meta, say, transcript
from freehand import workbench_state
from freehand.runtime import compaction, providers
from freehand.runtime.agent import Agent, truncate_middle


def result(metrics, evidence):
    return {"metrics": metrics, "evidence": [{"name": name, "value": value} for name, value in evidence]}


def run_agent(case):
    command = "printf 'hello\n' > hello.txt && cat hello.txt"
    args = {"command": command}
    if case == "invalid":
        args["timeout_s"] = "soon"
    if case == "nonzero":
        args["command"] = "printf 'missing input\n'; exit 3"
    if case == "timeout":
        args = {"command": "sleep 5; printf 'late\n'", "timeout_s": 1}
    final = {
        "invalid": "参数校验失败，命令未运行。",
        "nonzero": "命令执行失败，退出码为 3。",
        "timeout": "命令超过时间限制。",
    }.get(case, "hello.txt written")
    with_agent = [say("准备运行命令。"), call("bash", 1, **args)]
    fake = FakeResponses([with_agent, [say(final)]])
    try:
        root = Path.cwd()
        args = {"max_turns": 1} if case == "budget" else {}
        h = make_session(root, fake.url + "/v1", auth="api_key", stream=True, **args)
        code = Agent(h).run()
    finally:
        fake.close()

    history = transcript(h)
    meta_data = meta(h)
    calls = [i for i in history if i.get("type") in {"function_call", "function_call_output"}]
    file = root / "work" / "hello.txt"
    exports = {"hello.txt": file.read_text() if file.exists() else None}
    requests = [
        {
            "path": path,
            "model": wire["model"],
            "tool_names": [tool["name"] for tool in wire["tools"]],
            "input": wire["input"],
        }
        for path, wire in zip(fake.paths, fake.requests)
    ]
    prompt = fake.requests[0]["instructions"].replace(str(h), "<实验会话>")
    fields = {"turn", "kind", "tool", "status", "exit_code", "killed"}
    journal = [
        {key: value for key, value in record.items() if key in fields}
        for line in (h / "log" / "journal.jsonl").read_text().splitlines()
        if (record := json.loads(line))["kind"] in {"assistant", "tool_call", "tool_result", "finish"}
    ]
    return result(
        [["status", meta_data["status"]], ["退出码", code], ["HTTP 请求", len(requests)],
         ["工具请求", meta_data["tool_calls"]], ["bash 执行", meta_data["bash_calls"]]],
        [("模型请求", requests), ("提示词", prompt), ("调用与结果", calls), ("文件状态", exports),
         ("journal.jsonl", journal), ("result.md", (h / "log" / "result.md").read_text())],
    )


def bounded_int(body, name, low, high):
    val = body.get(name)
    if type(val) is not int or not low <= val <= high:
        raise ValueError(f"{name} 需要是 {low} 到 {high} 的整数。")
    return val


def edit_history(case):
    h = Path.cwd() / "session"
    h.mkdir()
    agent = Agent(h)
    agent.provider = providers.get(providers.RESPONSES)
    start = agent.provider.user([{"type": "input_text", "text": "保留 hello.txt 和验证证据。"}])
    pair = [call("bash", 1, command="ls"), agent.provider.tool_result("call_bash_1", "很长的目录列表")]
    agent.items = [start, *pair]
    agent.save_transcript()
    # The model output and the result from the current turn have not been saved yet.
    agent.items += [call("bash", 2, command="cat hello.txt"), agent.provider.tool_result("call_bash_2", "hello")]
    edited = [start, *pair[:1]] if case == "orphan" else [start]
    content = '{"items":' if case == "invalid" else json.dumps({"items": edited}, ensure_ascii=False)
    (h / "transcript.json").write_text(content, encoding="utf-8")
    agent.load_transcript_if_edited(when="mid-turn")
    pending = agent.provider.open_calls(agent.items)
    restored = agent.repair_tool_pairs() if pending else 0
    return result(
        [["最初条目", 3], ["保留的当前轮条目", 2], ["历史改写", agent.meta["transcript_edits"]],
         ["补齐的调用", restored]],
        [("磁盘编辑", content), ("运行时条目", agent.items), ("新报告", agent.notes)],
    )


def wire_formats(case):
    adapter = providers.get(providers.RESPONSES)
    history = [
        adapter.user([{"type": "input_text", "text": "查看 hello.txt"}]),
        {"type": "reasoning", "encrypted_content": "illustration-only"},
        call("bash", 1, command="cat hello.txt"),
        adapter.tool_result("call_bash_1", "hello\n[exit 0, 0.0s]"),
    ]
    converted = providers.convert(history, providers.RESPONSES, case)
    roundtrip = providers.convert(converted, case, providers.RESPONSES)
    return result(
        [["目标协议", case], ["原始条目", len(history)], ["目标条目", len(converted)]],
        [("Responses 原始历史", history), ("转换后", converted), ("转回 Responses", roundtrip)],
    )


def truncate(body):
    value = body.get("text")
    if not isinstance(value, str) or len(value) > 400:
        raise ValueError("文本限 400 个字符。")
    limit = bounded_int(body, "limit", 0, 400)
    output = truncate_middle(value, limit, "log/outputs/demo.txt")
    return result(
        [["输入字符", len(value)], ["保留限制", limit], ["返回字符", len(output)]],
        [("模型收到的输出", output), ("完整输出", value)],
    )


def window(body):
    total = bounded_int(body, "window", 1024, 1_000_000)
    reserve = bounded_int(body, "reserve", 1, 1_000_000)
    fixed = bounded_int(body, "fixed", 0, 1_000_000)
    estimate = bounded_int(body, "estimate", 0, 1_000_000)
    cfg = {"context_window": total, "compaction": {
        "enabled": True, "reserve_tokens": reserve, "threshold_tokens": fixed or None,
    }}
    resolved = compaction.settings(cfg)
    trigger = compaction.threshold(cfg, resolved)
    return result(
        [["触发阈值", trigger], ["当前估算", estimate], ["是否超过", "是" if estimate > trigger else "否"]],
        [("窗口与配置", cfg), ("解析后配置", resolved)],
    )


def drafts(case):
    key = "freehand.drafts"
    plan = [("A", 1, {"s1": "草稿 A1"}), ("B", 1, {"s2": "草稿 B1"})]
    if case == "late":
        plan += [("A", 3, {"s1": "草稿 A3"}), ("A", 2, {"s1": "旧草稿 A2"})]
    if case == "delete":
        plan += [("A", 3, {"s1": None}), ("A", 2, {"s1": "旧草稿尝试恢复"})]
    evidence = []
    for client, seq, updates in plan:
        workbench_state.patch({key: updates}, client, seq)
        snapshot = json.loads(workbench_state.read()[key])
        evidence.append((f"客户端 {client} · seq {seq}", {"patch": updates, "stored": snapshot}))
    return result([["请求", len(plan)], ["保存的草稿", len(snapshot)]], evidence)


def run(body):
    demo = body.get("demo")
    case = body.get("case")
    if demo == "agent" and case in ("ok", "budget", "invalid", "nonzero", "timeout"):
        return run_agent(case)
    if demo == "history" and case in ("edit", "invalid", "orphan"):
        return edit_history(case)
    if demo == "formats" and case in (providers.RESPONSES, providers.CHAT, providers.ANTHROPIC):
        return wire_formats(case)
    if demo == "drafts" and case in ("merge", "late", "delete"):
        return drafts(case)
    if demo == "truncate":
        return truncate(body)
    if demo == "window":
        return window(body)
    if demo == "rebuild":
        sys.path.insert(0, str(Path(__file__).with_name("rebuild")))
        from checks import STAGES, check

        if isinstance(case, str) and case in STAGES:
            return result([["验收状态", "通过"], ["阶段", case]], list(check(case).items()))
    raise ValueError("请选择已定义的实验和场景。")


if __name__ == "__main__":
    out = sys.stdout
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            data = run(json.load(sys.stdin))
    except ValueError as exc:
        data = {"error": str(exc)}
    out.write(json.dumps(data, ensure_ascii=True))
