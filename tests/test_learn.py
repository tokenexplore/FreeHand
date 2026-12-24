"""Offline journeys through the Chinese course and its loopback-only practice service."""
import json
import runpy
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from test_web_e2e import CDPPage

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs" / "learn"


@pytest.fixture()
def learn_server():
    routes = runpy.run_path(str(SITE / "serve.py"))
    with ThreadingHTTPServer(("127.0.0.1", 0), routes["Handler"]) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def test_learn_offline(chrome_binary):
    page = CDPPage(chrome_binary)
    path = SITE / "index.html"

    def click(selector):
        page.eval(f"""document.querySelector('{selector}').click()""")

    try:
        page.call("Page.navigate", {"url": path.as_uri() + "#foundation"})
        page.wait_for("document.querySelector('.engineer-head .primary')?.hash === '#flows/tool'")
        assert page.eval("lessons.every(l => l.refs.every(key => sources[key] || links[key]))")
        assert page.eval("Object.keys(sources).every(k => groups.some(g => g[1].split(' ').includes(k)))")
        page.eval("location.hash = '#lesson/1'")
        page.wait_for("!!document.querySelector('#quiz')")
        assert page.eval("document.querySelector('#finish-bar .next-unit').hash") == "#flows/tool"
        click('[data-answer="0"]')
        assert page.eval("document.querySelector('#finish').disabled")
        click('[data-answer="1"]')
        click("#finish")
        page.call("Page.reload")
        page.wait_for("document.querySelector('progress')?.value === 1")
        click(".task a")
        page.wait_for("!!document.querySelector('.lab')")
        click('button[data-jump="3"]')
        assert page.eval("document.querySelectorAll('.stats strong')[3].textContent") == "hello"
        page.eval("""const budget = document.querySelector('#budget')
                     budget.value = '1'
                     budget.dispatchEvent(new Event('change', {bubbles: true}))""")
        click(".flow button:last-child")
        assert page.eval("document.querySelector('.stats div:last-child strong').textContent") == "stopped_max_turns"
        click('[data-mode="bad"]')
        click(".flow button:last-child")
        assert page.eval("document.querySelectorAll('.stats strong')[2].textContent") == "0"
        click('[data-mode="crash"]')
        click(".flow button:last-child")
        assert page.eval("document.querySelector('.stats div:last-child strong').textContent") == "done"
        click(".frame a")
        page.wait_for("!!document.querySelector('.files')")
        assert page.eval("document.querySelector('.source-map article > a').href").endswith("agent.py#L1703-L1720")
        page.eval("location.hash = '#lesson/8'")
        page.wait_for("!!document.querySelector('#memory')")
        click('[data-item="1"]')
        assert "不配对" in page.eval("document.querySelector('#memory output').textContent")
        click('[data-item="2"]')
        assert "精简成功" in page.eval("document.querySelector('#memory output').textContent")
        page.eval("location.hash = '#lesson/14'")
        page.wait_for("!!document.querySelector('#cut')")
        for guess, feedback in [("ghi", "再算"), ("fghi", "正确")]:
            page.eval(f"document.querySelector('#cut input').value = '{guess}'")
            click("#cut button")
            assert feedback in page.eval("document.querySelector('#cut output').textContent")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()


def test_learn_architecture_covers_sources_and_supports_navigation(chrome_binary):
    root = Path(__file__).resolve().parents[1]
    source_root = root / "src" / "freehand"
    code_types = {".py", ".js", ".css", ".html", ".sh"}
    expected = sorted(p.relative_to(source_root).as_posix() for p in source_root.rglob("*")
                      if p.suffix in code_types)
    page = CDPPage(chrome_binary)
    try:
        page.call("Page.navigate", {"url": (root / "docs" / "learn" / "index.html").as_uri()})
        page.wait_for("!!document.querySelector('nav a[href=\"#architecture\"]')")
        assert page.eval("moduleNotes.map(m => m.path).sort()") == expected
        assert page.eval("moduleNotes.every(m => m.role && m.flow && m.why)")
        assert page.eval("architectureGuides.every(g => g.files.every(p => moduleNotes.some(m => m.path === p)))")
        assert page.eval("moduleNotes.every(m => moduleLayers.filter(layer => layer[2](m)).length === 1)")

        page.eval("document.querySelector('nav a[href=\"#architecture\"]').click()")
        page.wait_for("!!document.querySelector('.module-directory')")
        assert page.eval("document.querySelectorAll('.module-list a').length") == len(expected)
        page.eval("document.querySelector('a[href=\"#architecture/module-runtime-agent-py\"]').click()")
        page.wait_for("document.querySelector('.guide-article h2')?.textContent === 'Agent 核心循环'")
        assert "call_model" in page.eval("document.querySelector('.guide-article').textContent")

        page.eval("location.hash = '#architecture/memory'")
        page.wait_for("!!document.querySelector('.architecture-flow')")
        assert "相同前缀" in page.eval("document.querySelector('.guide-article').textContent")
        page.eval("document.querySelector('#search').click()")
        page.eval("""const input = document.querySelector('dialog input');
                     input.value = 'compaction.py';
                     input.dispatchEvent(new Event('input', {bubbles: true}))""")
        page.eval("document.querySelector('#results a[href=\"#architecture/module-runtime-compaction-py\"]').click()")
        page.wait_for("document.querySelector('.guide-article h2')?.textContent === '可选上下文摘要'")

        page.call("Emulation.setDeviceMetricsOverride", {
            "width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False,
        })
        page.eval("location.hash = '#architecture'")
        page.wait_for("!!document.querySelector('.module-directory')")
        assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()


def experiment(base, **body):
    request = urllib.request.Request(base + "api/run", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=18) as response:
        data = json.load(response)
    return dict(data["metrics"]), {item["name"]: item["value"] for item in data["evidence"]}


@pytest.mark.parametrize(("case", "requests", "executed", "status"), [
    ("ok", 2, 1, "done"), ("budget", 1, 1, "stopped_max_turns"),
    ("invalid", 2, 0, "done"), ("nonzero", 2, 1, "done"), ("timeout", 2, 1, "done"),
])
def test_learn_runs_real_runtime_against_fake_http(learn_server, case, requests, executed, status):
    metrics, evidence = experiment(learn_server, demo="agent", case=case)
    assert metrics["status"] == status
    assert metrics["HTTP 请求"] == requests
    assert metrics["bash 执行"] == executed
    assert evidence["文件状态"]["hello.txt"] == ("hello\n" if case in {"budget", "ok"} else None)
    assert "<实验会话>/transcript.json" in evidence["提示词"]
    pair = evidence["调用与结果"]
    assert len(pair) == 2 and pair[0]["call_id"] == pair[1]["call_id"]
    if requests == 2:
        assert pair[1] in evidence["模型请求"][1]["input"]
    if case == "invalid":
        assert "must be a number" in pair[1]["output"]
    if case == "nonzero":
        assert "[exit 3" in pair[1]["output"]
    if case == "timeout":
        assert "killed after 1s timeout" in pair[1]["output"]


def test_learn_history_formats_and_window_use_current_implementation(learn_server):
    for case, edits, repairs in [("edit", 1, 0), ("invalid", 0, 0), ("orphan", 1, 1)]:
        metrics, evidence = experiment(learn_server, demo="history", case=case)
        assert metrics["历史改写"] == edits and metrics["补齐的调用"] == repairs
        assert any(it.get("call_id") == "call_bash_2" and it.get("output") == "hello" for it in evidence["运行时条目"])
    for case, key in [("openai-responses", "call_id"), ("openai-chat", "tool_call_id"), ("anthropic", "tool_use_id")]:
        _, evidence = experiment(learn_server, demo="formats", case=case)
        assert key in json.dumps(evidence["转换后"])
        assert any(it.get("type") == "function_call_output" and it["call_id"] == "call_bash_1"
                   for it in evidence["转回 Responses"])
    metrics, _ = experiment(learn_server, demo="window", window=120000, reserve=20000, fixed=110000, estimate=100000)
    assert metrics == {"触发阈值": 100000, "当前估算": 100000, "是否超过": "否"}
    _, output = experiment(learn_server, demo="truncate", text="abcdefghi", limit=5)
    assert output["模型收到的输出"].startswith("ab\n") and output["模型收到的输出"].endswith("ghi")


def test_learn_draft_revisions_do_not_leak_between_runs(learn_server):
    for case, expected in [("delete", {"s2": "草稿 B1"}), ("late", {"s1": "草稿 A3", "s2": "草稿 B1"}),
                           ("merge", {"s1": "草稿 A1", "s2": "草稿 B1"})]:
        _, evidence = experiment(learn_server, demo="drafts", case=case)
        assert list(evidence.values())[-1]["stored"] == expected


@pytest.mark.parametrize(("case", "artifact"), [
    ("loop", "文件内容"), ("tools", "四种结果"), ("history", "回退事件"), ("wire", "请求历史"),
    ("browser", "重连后的事件"), ("workspace", "冲突示例"), ("protocols", "ACP 通知"), ("assemble", "可读产物"),
])
def test_learn_reconstruction_stage_returns_checkable_evidence(learn_server, case, artifact):
    metrics, evidence = experiment(learn_server, demo="rebuild", case=case)
    assert metrics == {"验收状态": "通过", "阶段": case}
    assert evidence[artifact]
    if case == "loop":
        assert evidence[artifact] == "hello\n"
    if case == "history":
        assert sum(event["kind"] == "tool_start" for event in evidence[artifact]) == 1
        assert any(event["kind"] == "history_reverted" for event in evidence[artifact])


def test_learn_only_serves_public_files_and_known_demo_inputs(learn_server):
    with pytest.raises(urllib.error.HTTPError) as missing:
        urllib.request.urlopen(learn_server + "../../src/freehand/prompt.md", timeout=5)
    assert missing.value.code == 404
    for body in [{"demo": "custom"}, {"demo": "agent", "case": ["ok"]}, {"demo": "truncate", "text": "abc"},
                 {"demo": "rebuild", "case": "all"}, {"demo": "rebuild", "case": ["loop"]}]:
        with pytest.raises(urllib.error.HTTPError) as unknown:
            experiment(learn_server, **body)
        assert unknown.value.code == 400
    request = urllib.request.Request(
        learn_server + "api/run", data=b'{"demo":"agent","case":"ok"}',
        headers={"Content-Type": "application/json", "Origin": "http://example.test"},
    )
    with pytest.raises(urllib.error.HTTPError) as denied:
        urllib.request.urlopen(request, timeout=5)
    assert denied.value.code == 403


def test_learn_engineering_navigation_and_live_evidence(chrome_binary, learn_server):
    page = CDPPage(chrome_binary)
    try:
        page.call("Page.navigate", {"url": learn_server + "#modules"})
        page.wait_for("document.querySelectorAll('.study-modules a').length === 16")
        content = page.eval("""({
            files: [...new Set([...modules.flatMap(m => m.files), ...Object.values(anchors).map(a => a[0]),
              ...appendices.flatMap(a => a[1]), ...extensionIndex.flatMap(g => g[2].map(row => row[0]))])],
            contentOK: modules.every(m => m.flow.every(s => anchors[s[1]]) && m.quiz.length === 4 &&
              m.files.length >= 4 && m.exercise.checks.length >= 2 && lessons[m.beginner - 1] &&
              (!m.demo || experiments[m.demo.split('/')[0]])),
            featuresOK: capabilities.flatMap(g => g.rows).every(
              r => anchors[r[2]] && modules.some(m => m.id === r[3]))
        })""")
        assert content["contentOK"] and content["featuresOK"]
        assert all((ROOT / path).is_file() for path in content["files"])
        page.eval("document.querySelector('.study-modules a[href=\"#module/entry\"]').click()")
        page.wait_for("!!document.querySelector('[data-module=entry]')")
        page.eval("document.querySelector('[data-flow-step=\"2\"]').click()")
        assert "context_block" in page.eval("document.querySelector('#flow-detail').innerText")
        page.eval("document.querySelector('[data-module-answer=\"1\"]').click()")
        page.eval("document.querySelector('[data-module-finish]').click()")
        page.call("Page.reload")
        page.wait_for("document.querySelector('.outline-progress')?.textContent.includes('1 / 16')")
        page.eval("location.hash = '#lab/agent/budget'")
        page.wait_for("document.querySelector('#demo-case')?.value === 'budget'")
        page.eval("document.querySelector('#demo-run button').click()")
        page.wait_for("document.querySelector('.run-metrics')?.textContent.includes('stopped_max_turns')")
        page.eval("Array.from(document.querySelectorAll('[data-evidence]')).find(e => e.textContent.trim() "
                  "=== '文件状态').click()")
        assert '"hello.txt": "hello' in page.eval("document.querySelector('#evidence code').textContent")
        page.eval("location.hash = '#features/files'")
        page.wait_for("document.querySelector('.capability-list')?.textContent.includes('worktree')")
        page.eval("location.hash = '#branches'")
        page.wait_for("document.querySelector('.branch-track')?.textContent.includes('54f5506')")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()


def test_learn_guided_route_integrates_concepts_code_lab_and_progress(chrome_binary, learn_server):
    page = CDPPage(chrome_binary)
    try:
        page.call("Page.navigate", {"url": learn_server})
        page.wait_for("document.querySelectorAll('.learning-stage').length === 6")
        plan = page.eval("learningUnits.map(u => u.id)")
        assert len(plan) == len(set(plan)) == 32
        assert plan[:3] == ["tool", "launch", "script"]
        assert plan[-2:] == ["harbor-release", "contribute"]
        assert page.eval("coreFlows.every(flow => unitForFlow(flow.id))")
        assert page.eval("modules.every(module => unitForModule(module.id))")
        assert page.eval("lessons.every((_, i) => learningUnits.filter(u => u.concepts.includes(i + 1)).length === 1)")
        assert page.eval("document.documentElement.lang") == "zh-CN"
        page.eval("""localStorage.setItem('freehand.learn.v1', JSON.stringify({
            done: [1], notes: {1: '原来的概念记录'}, answers: {1: 1},
            engineering: {done: ['loop'], notes: {loop: '原来的工程记录'}, answers: {}}
        }))""")
        page.call("Page.reload")
        page.wait_for("document.querySelector('.engineer-head .primary')?.hash === '#flows/tool'")
        page.eval("document.querySelector('.engineer-head .primary').click()")
        page.wait_for("!!document.querySelector('[data-workflow=tool]')")
        assert page.eval("document.querySelector('header nav a[aria-current=page]').hash") == "#home"
        assert "什么是智能体运行框架？" in page.eval("document.querySelector('#unit-concepts').parentElement.textContent")
        assert "共 32 课" in page.eval("document.querySelector('.learning-context').textContent")
        assert page.eval("document.querySelectorAll('.prior-note').length") == 2
        page.eval("document.querySelector('.unit-simulation [data-jump=\"3\"]').click()")
        assert page.eval("document.querySelectorAll('.unit-simulation .stats strong')[3].textContent") == "hello"
        page.eval("document.querySelector('details[data-inline-method=run-turn] summary').click()")
        page.wait_for("!!document.querySelector('[data-inline-reader][data-reading=run-turn] [data-line=\"3328\"]')")
        page.eval("document.querySelector('[data-inline-reader][data-reading=run-turn] "
                  ".reading-tabs button[data-reading-block=\"6\"]').click()")
        assert page.eval("!!document.querySelector('[data-inline-reader][data-reading=run-turn] [data-line=\"3648\"]')")
        assert page.eval("!!document.querySelector('[data-inline-reader][data-reading=submit] [data-line=\"3237\"]')")
        assert page.eval("location.hash") == "#flows/tool"
        page.eval("document.querySelector('#demo-run button').click()")
        page.wait_for("document.querySelector('#evidence .run-metrics')?.textContent.includes('done')")
        page.eval("""Array.from(document.querySelectorAll('#evidence [data-evidence]')).find(b =>
            b.textContent.trim() === '文件状态').click()""")
        assert 'hello' in page.eval("document.querySelector('#evidence code').textContent")
        page.eval("""const note = document.querySelector('#unit-note')
            note.value = '两个请求共用同一个调用标识'
            note.dispatchEvent(new Event('input', {bubbles: true}))""")
        page.eval("document.querySelector('[data-unit-answer=\"0\"]').click()")
        assert page.eval("document.querySelector('[data-unit-finish]').disabled")
        page.eval("document.querySelector('[data-unit-answer=\"1\"]').click()")
        page.eval("document.querySelector('[data-unit-finish]').click()")
        assert page.eval("document.querySelector('#unit-footer .next-unit').hash") == "#flows/launch"
        page.eval("document.querySelector('#unit-footer .next-unit').click()")
        page.wait_for("!!document.querySelector('[data-workflow=launch]')")
        page.eval("location.hash = '#home'")
        page.wait_for("document.querySelector('.engineer-head .primary')?.hash === '#flows/launch'")
        assert page.eval("document.querySelector('.study-progress progress').value") == 1
        page.call("Page.reload")
        page.wait_for("document.querySelector('.engineer-head .primary')?.hash === '#flows/launch'")
        page.eval("location.hash = '#flows/tool'")
        page.wait_for("document.querySelector('#unit-note')?.value === '两个请求共用同一个调用标识'")
        notes = page.eval("""(() => {
            const create = URL.createObjectURL
            const click = HTMLAnchorElement.prototype.click
            let contents
            URL.createObjectURL = file => { contents = file.text(); return 'blob:learning-export' }
            HTMLAnchorElement.prototype.click = () => {}
            try { document.querySelector('#export').click() }
            finally { URL.createObjectURL = create; HTMLAnchorElement.prototype.click = click }
            return contents
        })()""")
        assert all(text in notes for text in ("原来的概念记录", "原来的工程记录", "两个请求共用同一个调用标识"))
        page.eval("location.hash = '#flows/record'")
        page.wait_for("!!document.querySelector('#memory')")
        page.eval("location.hash = '#flows/regression'")
        page.wait_for("!!document.querySelector('#cut')")
        page.eval("location.hash = '#flows/contribute'")
        page.wait_for("document.querySelector('#draft-block code')?.textContent.includes('## 验证方法与结果')")
        assert page.eval("document.querySelector('#unit-footer .next-unit').hash === '#home'")
        assert "最小用例" in page.eval("document.querySelector('.unit-stage-evidence').textContent")
        for width in (320, 393, 768, 1280):
            page.call("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": 844, "deviceScaleFactor": 1, "mobile": False,
            })
            page.eval("location.hash = '#home'")
            page.wait_for("!!document.querySelector('.learning-stage[open]')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
            page.eval("location.hash = '#flows/tool'")
            page.wait_for("!!document.querySelector('[data-workflow=tool]')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()


def test_learn_source_reading_links_to_original_lines_and_rebuilds_evidence(chrome_binary, learn_server):
    page = CDPPage(chrome_binary)
    try:
        page.call("Page.navigate", {"url": learn_server})
        page.wait_for("!!document.querySelector('.depth-links a[href=\"#deep/run-turn\"]')")
        page.eval("document.querySelector('.depth-links a[href=\"#deep/run-turn\"]').click()")
        page.wait_for("document.querySelector('[data-reading=run-turn] .source-excerpt code')"
                      "?.textContent.includes('start_turn')")
        assert page.eval("""modules.every(m => readings.some(r => r.module === m.id))
            && readings.reduce((sum, r) => sum + r.blocks.length, 0) >= 100""")
        assert "为什么这样写" in page.eval("document.querySelector('.block-explanation').textContent")
        page.eval("""Array.from(document.querySelectorAll('.reading-tabs button')).find(b =>
            b.textContent.includes('每个工具请求')).click()""")
        page.wait_for("!!document.querySelector('.source-line[data-line=\"3648\"]')")
        assert page.eval("document.querySelector('.source-excerpt a').href") == page.eval(
            "studyURL('src/freehand/runtime/agent.py') + '#L3648-L3698'")
        assert page.eval("location.hash") == "#deep/run-turn/7"
        page.call("Page.reload")
        page.wait_for("!!document.querySelector('.source-line[data-line=\"3648\"]')")
        page.eval("document.querySelector('.reading-article .refs a[href=\"#build/loop\"]').click()")
        page.wait_for("!!document.querySelector('[data-demo=rebuild]')")
        assert "max_turns_resets_for_each_submission" in page.eval(
            "document.querySelector('.original-checks').textContent")
        assert page.eval("document.querySelector('.rebuild-files [data-rebuild-file=\"harness.py\"]')"
                         ".closest('details').querySelector('code').textContent.includes('class Harness')")
        page.eval("document.querySelector('#demo-run button').click()")
        page.wait_for("document.querySelector('.run-metrics')?.textContent.includes('通过')")
        page.eval("""Array.from(document.querySelectorAll('[data-evidence]')).find(b =>
            b.textContent.trim() === '文件内容').click()""")
        assert 'hello' in page.eval("document.querySelector('#evidence code').textContent")
        page.eval("""document.querySelector('#search').click()
            const input = document.querySelector('dialog input')
            input.value = 'max_turns_resets_for_each_submission'
            input.dispatchEvent(new Event('input', {bubbles: true}))""")
        assert page.eval("!!document.querySelector('#results a[href=\"#build/loop\"]')")
        page.eval("document.querySelector('dialog').close()")
        for width in (320, 393, 768, 1280):
            page.call("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": 844, "deviceScaleFactor": 1, "mobile": False,
            })
            page.eval("location.hash = '#deep/run-turn/7'")
            page.wait_for("!!document.querySelector('.source-line[data-line=\"3648\"]')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
            page.eval("location.hash = '#build/loop'")
            page.wait_for("!!document.querySelector('[data-demo=rebuild]')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()


def test_learn_core_workflows_cover_capabilities_and_keep_context(chrome_binary, learn_server):
    page = CDPPage(chrome_binary)
    try:
        page.call("Page.navigate", {"url": learn_server + "#flows"})
        page.wait_for("document.querySelector('main h1')?.textContent.trim() === 'Freehand 核心流程'")
        assert page.eval("document.querySelectorAll('.flow-grid a').length === coreFlows.length")
        assert page.eval("""modules.every(module => coreFlows.some(flow => flow.module === module.id))
            && readings.every(reading => coreFlows.some(flow => workflowIncludes(flow, reading.id)))
            && coreFlows.every(flow => workflowTestLines[flow.id] > 0
                && [...flow.steps.map(([id]) => id), ...flow.branches.map(([, id]) => id)]
                    .every(id => readingCode[id]?.length))
            && capabilities.flatMap(group => group.rows).every(([, , , , id, method]) =>
                workflowFor(id) && workflowIncludes(workflowFor(id), method))""")
        page.eval("document.querySelector('.flow-grid a[href=\"#flows/tool\"]').click()")
        page.wait_for("!!document.querySelector('[data-workflow=tool]')")
        assert page.eval("document.querySelector('.workflow-check .block code').textContent").endswith(
            "test_runtime.py::test_loop_runs_bash_then_finishes_and_carries_reasoning")
        assert page.eval("document.querySelector('.workflow-check a[target=_blank]').href").endswith(
            "tests/test_runtime.py#L48")
        page.eval("document.querySelector('.workflow-steps a[href=\"#deep/run-turn/1/tool\"]').click()")
        page.wait_for("!!document.querySelector('[data-reading=run-turn][data-reading-flow=tool]')")
        page.eval("document.querySelector('.reading-tabs button[data-reading-block=\"6\"]').click()")
        assert page.eval("location.hash") == "#deep/run-turn/7/tool"
        page.call("Page.reload")
        page.wait_for("!!document.querySelector('.source-line[data-line=\"3648\"]')")
        page.eval("document.querySelector('.reading-flow-strip a[href=\"#deep/model-retry/1/tool\"]').click()")
        page.wait_for("!!document.querySelector('[data-reading=model-retry]')")
        page.eval("location.hash = '#features/models'")
        page.wait_for("!!document.querySelector('.capability-list a[href=\"#deep/acp-turn/1/acp\"]')")
        page.eval("document.querySelector('.capability-list a[href=\"#flows/acp\"]').click()")
        page.wait_for("!!document.querySelector('[data-workflow=acp]')")
        for width in (320, 393, 768):
            page.call("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": 844, "deviceScaleFactor": 1, "mobile": False,
            })
            page.eval("location.hash = '#flows'")
            page.wait_for("!!document.querySelector('.flow-grid')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
            page.eval("location.hash = '#flows/chat'")
            page.wait_for("!!document.querySelector('[data-workflow=chat]')")
            assert page.eval("document.documentElement.scrollWidth <= innerWidth")
        assert not page.exceptions and not page.console_errors
    finally:
        page.close()
