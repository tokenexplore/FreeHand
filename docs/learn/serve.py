"""Serve the learning site and its local, offline Python demos."""
from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).resolve().parent
ASSETS = {
    "index.html", "style.css", "engineer.css", "cat.svg", "trail.png", "app.js", "art.js",
    "course.js", "lab.js", "architecture.js", "curriculum.js", "engineering.js", "workshop.js", "references.js",
    "capabilities.js",
    "deep.css", "deep-content.js", "build-content.js", "deep-data.js", "deep.js",
    "core-readings.js", "core-surfaces.js", "core-integrations.js", "flow-content.js", "flows.js",
    "learning-plan.js", "learn-unit.js",
}
WORKERS = threading.BoundedSemaphore(2)


def run_demo(body: dict) -> tuple[dict, int]:
    if not WORKERS.acquire(blocking=False):
        return {"error": "实验正在运行，请稍后重试。"}, 503
    try:
        with tempfile.TemporaryDirectory(prefix="freehand-learn-") as folder:
            env = {
                "HOME": folder, "FREEHAND_HOME": folder + "/data", "TMPDIR": folder,
                "PATH": "/usr/bin:/bin", "LC_ALL": "C", "NO_PROXY": "127.0.0.1",
            }
            process = subprocess.run(
                [sys.executable, "-I", "-B", str(SITE / "demos.py")],
                input=json.dumps(body), encoding="utf-8", cwd=folder, env=env,
                capture_output=True, timeout=15, check=True,
            )
            data = json.loads(process.stdout)
            return data, 400 if "error" in data else 200
    except subprocess.TimeoutExpired:
        return {"error": "实验超过 15 秒，已停止。"}, 504
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        logging.warning("Offline demo failed (%s).", type(exc).__name__)
        return {"error": "本机实验运行失败。请确认用 Python 3.10+ 启动，且仓库的 src 和 tests 都在。"}, 500
    finally:
        WORKERS.release()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_args):
        pass

    def send_bytes(self, data, status, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, data, status=200):
        self.send_bytes(json.dumps(data).encode(), status, "application/json")

    def same_site(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.send_json({"error": "请通过本机地址访问学习站。"}, 403)
            return False
        if self.headers.get("Origin") not in (None, f"http://{host}"):
            self.send_json({"error": "请从学习站页面发起实验。"}, 403)
            return False
        return True

    def do_GET(self):
        if not self.same_site():
            return
        path = self.path.partition("?")[0]
        if path == "/api/status":
            self.send_json({"offlinePython": True})
            return
        asset = "index.html" if path == "/" else path.removeprefix("/")
        if asset not in ASSETS:
            self.send_json({"error": "页面不存在。"}, 404)
            return
        try:
            data = (SITE / asset).read_bytes()
        except OSError:
            self.send_json({"error": "页面不存在。"}, 404)
            return
        mime = mimetypes.guess_type(asset)[0] or "application/octet-stream"
        if mime.startswith("text/") or asset.endswith(".js"):
            mime += "; charset=utf-8"
        self.send_bytes(data, 200, mime)

    do_HEAD = do_GET

    def do_POST(self):
        if not self.same_site():
            return
        if self.path != "/api/run":
            self.send_json({"error": "接口不存在。"}, 404)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json({"error": "实验参数必须是 JSON。"}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                self.send_json({"error": "实验参数长度无效。"}, 413)
                return
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, RecursionError, TimeoutError):
            self.send_json({"error": "请检查实验参数。"}, 400)
            return
        result, status = run_demo(body)
        self.send_json(result, status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Freehand 学习站  http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
