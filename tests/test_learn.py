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
