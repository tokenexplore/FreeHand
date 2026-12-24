"""A loopback browser shell for the teaching implementation."""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from harness import Call, Reply, ScriptedProvider, fixture_harness
from protocols import sse

PAGE = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>复刻练习 · 运行时间线</title>
<h1>智能体运行时间线</h1>
<button id="start">运行写文件用例</button>
<p id="state" role="status"></p>
<pre id="events"></pre>
<script src="/app.js"></script>
</html>"""

CLIENT = """'use strict'
const start = document.querySelector('#start')
const events = document.querySelector('#events')
const state = document.querySelector('#state')
const labels = {
  user: '用户提交', model_call: '请求模型', assistant: '模型回复',
  tool_start: '运行工具', tool_end: '工具结果', finish: '本轮结束',
}
start.onclick = async () => {
  start.disabled = true
  events.textContent = ''
  state.textContent = '运行中'
  try {
    const res = await fetch('/run', { method: 'POST' })
    if (!res.ok) throw new Error('已有任务运行或服务不可用')
    const { after } = await res.json()
    const stream = new EventSource('/events?after=' + after)
    for (const [kind, label] of Object.entries(labels)) {
      stream.addEventListener(kind, event => {
        const row = JSON.parse(event.data)
        events.textContent += row.seq + ' · ' + label + ' ' + (row.text ?? row.output ?? '') + '\\n'
        if (kind === 'finish') {
          stream.close()
          state.textContent = row.status === 'done' ? '已完成' : '任务已停止'
          start.disabled = false
        }
      })
    }
    stream.onerror = () => {
      const closed = stream.readyState === EventSource.CLOSED
      state.textContent = closed ? '事件流已关闭' : '等待续接事件流'
      start.disabled = !closed
    }
  } catch (err) {
    state.textContent = err.message
    start.disabled = false
  }
}
"""


class Controller:
    def __init__(self, root):
        self.agent = fixture_harness(root)
        self.lock = threading.Lock()
        self.worker = None
        self.count = 0

    def start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return None
            self.count += 1
            self.agent.provider = ScriptedProvider([
                Reply("先写文件。", (Call(f"web-{self.count}", "write_hello"),)),
                Reply("已检查文件内容。"),
            ])
            cursor = len(self.agent.journal.after())
            self.worker = threading.Thread(target=self.agent.run, args=("写入并确认 hello.txt",), daemon=True)
            self.worker.start()
            return cursor

    def events(self, cursor):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            for event in self.agent.journal.after(cursor):
                yield event
                cursor = event["seq"]
                if event["kind"] == "finish":
                    return
            time.sleep(0.025)


def make_server(root, port=0):
    controller = Controller(root)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def is_local(self):
            host = self.headers.get("Host")
            port = self.server.server_port
            return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and (
                self.headers.get("Origin") in {None, f"http://{host}"})

        def send(self, status, mime, payload):
            data = payload.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if not self.is_local():
                return self.send(403, "text/plain", "只接受本机页面的请求")
            if self.path != "/run":
                return self.send(404, "text/plain", "没有对应接口")
            cursor = controller.start()
            if cursor is None:
                return self.send(409, "text/plain", "已有任务运行")
            self.send(200, "application/json", json.dumps({"after": cursor}))

        def do_GET(self):
            if not self.is_local():
                return self.send(403, "text/plain", "只接受本机页面的请求")
            if self.path == "/":
                return self.send(200, "text/html", PAGE)
            if self.path == "/app.js":
                return self.send(200, "text/javascript", CLIENT)
            path, _, query = self.path.partition("?after=")
            if path != "/events":
                return self.send(404, "text/plain", "没有对应接口")
            try:
                cursor = max(0, int(query or 0), int(self.headers.get("Last-Event-ID", "0")))
            except ValueError:
                return self.send(400, "text/plain", "事件游标应为整数")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for event in controller.events(cursor):
                    self.wfile.write(sse(event).encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="运行复刻工程的浏览器界面")
    parser.add_argument("--port", type=int, default=18766)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="freehand-rebuild-") as folder, make_server(Path(folder), args.port) as server:
        print(f"复刻工程  http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
