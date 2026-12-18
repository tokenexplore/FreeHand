"""Offline journeys through the standalone Chinese course. No model service or web server required."""
from pathlib import Path

from test_web_e2e import CDPPage


def test_learn_offline(chrome_binary):
    page = CDPPage(chrome_binary)
    path = Path(__file__).resolve().parents[1] / "docs" / "learn" / "index.html"

    def click(selector):
        page.eval(f"""document.querySelector('{selector}').click()""")

    try:
        page.call("Page.navigate", {"url": path.as_uri()})
        page.wait_for("document.querySelectorAll('.course-link').length === 18")
        assert page.eval("lessons.every(l => l.refs.every(key => sources[key] || links[key]))")
        assert page.eval("Object.keys(sources).every(k => groups.some(g => g[1].split(' ').includes(k)))")
        click(".hero .primary")
        page.wait_for("!!document.querySelector('#quiz')")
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
