from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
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
    """OpenAI-compatible client stub returning scripted replies in order. `finish` is why each reply ended."""

    def __init__(self, *replies, finish="stop"):
        self.replies, self.finish = list(replies), finish
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, dict):
            reply = json.dumps(reply)
        return SimpleNamespace(model=request["model"], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=reply), finish_reason=self.finish)])


@pytest.fixture(autouse=True)
def own_providers(monkeypatch, tmp_path_factory):
    """No test sees the models and API keys of whoever runs it, or starts their Ollama."""
    path = tmp_path_factory.mktemp("setup") / "providers.json"
    monkeypatch.setattr("drone_harness.planner.providers.FILE", path)
    monkeypatch.setattr("drone_harness.planner.ollama.shutil.which", lambda name: None)
    return path


@pytest.fixture(autouse=True)
def patient_drone(request, monkeypatch):
    """The TT lands itself after 15 s without a command. At 200x speed that is 75 ms, so a busy computer that stops the
    tests for a moment would land it in the middle of one. Only the tests of the landing itself keep the 15 s."""
    if request.module.__name__.rpartition(".")[2] not in ("test_drone", "test_real_drone"):
        monkeypatch.setattr(SimTello, "AUTO_LAND_S", 150.0)


@pytest.fixture
def sim_drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    yield driver


class StubOllama:
    """Ollama's API as far as the harness uses it. Without scripted `replies` it plans well."""

    def __init__(self):
        self.requests, self.replies, self.status = [], [], 200
        self.models = [{"name": "tiny:1b", "digest": "abc"}]
        self.shown = {}             # what /api/show says of a model; the rest can only write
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
                if self.path == "/api/show":
                    return self._send(json.dumps(stub.shown.get(body["model"], {"capabilities": ["completion"]})).encode())
                if self.path == "/api/pull":
                    lines = [{"status": "pulling"}, {"digest": "a", "total": 100, "completed": 50},
                             {"digest": "b", "total": 100}, {"digest": "a", "total": 100, "completed": 100}]
                    return self._send(b"\n".join(json.dumps(line).encode() for line in lines))
                if self.path == "/api/generate" and stub.load_error and body["keep_alive"]:
                    return self._send(json.dumps({"error": stub.load_error}).encode(), 500)
                if self.path == "/api/generate":
                    return self._send(b'{"done": true}')
                if stub.status != 200:
                    return self._send(json.dumps({"error": "model not found"}).encode(), stub.status)
                reply = stub.replies.pop(0) if stub.replies else "tk(1);ld;"
                self._send(json.dumps({"model": body["model"], "message": {"content": reply}, "done_reason": "stop",
                                       "prompt_eval_count": 900, "eval_count": 12}).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def ollama(monkeypatch):
    stub = StubOllama()
    monkeypatch.setattr("drone_harness.planner.ollama.DEFAULT_URL", stub.url)
    yield stub
    stub.server.shutdown()
    stub.server.server_close()


class StubProvider:
    """A service with an OpenAI-compatible API, at `url` + /v1. It refuses the settings in `refuses`:
    a message, or a function from the value to one."""

    def __init__(self):
        self.requests, self.replies = [], []
        self.models = [{"id": "small"}, {"id": "large", "name": "Large One"}, {"id": "text-embedding-1"}]
        self.key, self.refuses, self.native = "sk-right", {}, None
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, body, status: int = 200):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _refused(self) -> bool:
                if stub.key and self.headers.get("Authorization") != f"Bearer {stub.key}":
                    self._send({"error": {"message": "wrong key"}}, 401)
                    return True
                return False

            def do_GET(self):
                if self.path == "/api/v1/models" and stub.native:  # LM Studio's own
                    return self._send(stub.native)
                if self.path != "/v1/models":
                    return self._send({"error": "not here"}, 404)
                self._refused() or self._send({"object": "list", "data": stub.models})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(body)
                if self._refused():
                    return
                for name, message in stub.refuses.items():
                    if callable(message) and name in body:
                        message = message(body[name])
                    if name in body and message:
                        return self._send({"error": {"message": message}}, 400)
                reply = stub.replies.pop(0) if stub.replies else "tk(1);ld;"
                self._send({"id": "1", "object": "chat.completion", "created": 1, "model": body["model"],
                            "choices": [{"index": 0, "finish_reason": "stop",
                                         "message": {"role": "assistant", "content": reply}}],
                            "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def service():
    stub = StubProvider()
    yield stub
    stub.server.shutdown()
    stub.server.server_close()
