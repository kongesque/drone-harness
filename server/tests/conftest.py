from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from drone_harness.drone import SimTello, TelloDriver


# Windows' clock moves in 16 ms steps (Python 3.12), which at 200x speed is 3 simulated seconds: longer
# than a pad reading, and most of the way between keepalives. There the tests fly nearer to the 10x speed
# the evaluation uses. DRONE_HARNESS_SLOW_TESTS=1 does the same elsewhere.
SLOWER = 8 if sys.platform == "win32" or os.getenv("DRONE_HARNESS_SLOW_TESTS") else 1


def speed(time_scale: float) -> float:
    """The time scale for a test that wants `time_scale`, no faster than this computer's clock can follow."""
    return max(time_scale, min(time_scale * SLOWER, 0.1))


class FakeLLM:
    """OpenAI-compatible client stub returning scripted replies in order."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, dict):
            reply = json.dumps(reply)
        return SimpleNamespace(model=request["model"], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


def ok_review(**extra):
    return {"requires_clarification": False, "clarification_question": "", "plan_issues": [],
            "safety_risks": [], "suggested_revision_needed": False, "revised_dsl": "",
            "summary": "Plan matches the request.", **extra}


def serve(app):
    """Serves `app` on a free port; returns get and post helpers for its HTTP API."""
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    threading.Thread(target=app.serve_forever, daemon=True).start()
    host = app.url.removeprefix("http://")

    def call(path, body=None):
        headers = {"Host": host}
        data = None
        if body is not None:
            headers.update({"Origin": app.url, "Content-Type": "application/json"})
            data = json.dumps(body).encode()
        try:
            with urlopen(Request(app.url + path, data=data, headers=headers)) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    return (lambda path: call(path)), (lambda body: call("/api/ui/command", body))


def wait_until_done(host, timeout=30.0):
    deadline = time.monotonic() + timeout
    while host.running and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not host.running


@pytest.fixture
def sim_drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    yield driver


class StubOllama:
    """Ollama's API as far as the harness uses it. Without scripted `replies` it plans and reviews well."""

    def __init__(self):
        self.requests, self.replies, self.status = [], [], 200
        self.models = [{"name": "tiny:1b", "digest": "abc"}]
        self.abilities = {}         # what /api/show says of a model; others can chat
        self.load_error = None      # what loading a model answers instead of loading it
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, data: bytes, status: int = 200):
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send(json.dumps({
                    "/api/version": {"version": "0.40.25"},
                    "/api/tags": {"models": stub.models},
                    "/api/ps": {"models": [{"name": "tiny:1b", "size": 200, "size_vram": 150}]},
                }[self.path]).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append((self.path, body))
                if self.path == "/api/pull":
                    lines = [{"status": "pulling"}, {"digest": "a", "total": 100, "completed": 50},
                             {"digest": "b", "total": 100}, {"digest": "a", "total": 100, "completed": 100}]
                    return self._send(b"\n".join(json.dumps(line).encode() for line in lines))
                if self.path == "/api/show":
                    abilities = stub.abilities.get(body["model"], ["completion"])
                    return self._send(json.dumps({"capabilities": abilities}).encode())
                if self.path == "/api/generate" and stub.load_error and body["keep_alive"]:
                    return self._send(json.dumps({"error": stub.load_error}).encode(), 500)
                if self.path == "/api/generate":
                    return self._send(b'{"done": true}')
                if stub.status != 200:
                    return self._send(json.dumps({"error": "model not found"}).encode(), stub.status)
                review = body["messages"][0]["content"].startswith("You review")
                reply = stub.replies.pop(0) if stub.replies else json.dumps(ok_review()) if review else "tk(1);ld;"
                self._send(json.dumps({"model": body["model"], "message": {"content": reply}, "done_reason": "stop",
                                       "prompt_eval_count": 900, "eval_count": 12}).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def ollama(monkeypatch):
    stub = StubOllama()
    monkeypatch.setenv("DRONE_HARNESS_OLLAMA_URL", stub.url)
    yield stub
    stub.server.shutdown()
    stub.server.server_close()
