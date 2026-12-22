"""Local models: Ollama's API behind the calls the planner makes. No Ollama needed: a stub server answers."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

import pytest

from conftest import ok_review
from drone_harness.flight import Envelope
from drone_harness.planner import LLMError, OllamaClient, OllamaError, Planner, create_planner, is_local


class StubOllama:
    def __init__(self):
        self.requests, self.replies, self.status = [], [], 200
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
                    "/api/tags": {"models": [{"name": "tiny:1b", "digest": "abc"}]},
                    "/api/ps": {"models": [{"name": "tiny:1b", "size": 200, "size_vram": 150}]},
                }[self.path]).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append((self.path, body))
                if self.path == "/api/pull":
                    lines = [{"status": "pulling"}, {"digest": "a", "total": 100, "completed": 50},
                             {"digest": "b", "total": 100}, {"digest": "a", "total": 100, "completed": 100}]
                    return self._send(b"\n".join(json.dumps(line).encode() for line in lines))
                if self.path == "/api/generate":
                    return self._send(b'{"done": true}')
                if stub.status != 200:
                    return self._send(json.dumps({"error": "model not found"}).encode(), stub.status)
                reply = stub.replies.pop(0)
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


def test_a_local_model_plans_and_reviews_with_every_setting_sent(ollama):
    ollama.replies = ["```\ntk(1);mf(1);\n```", "Here it is:\n```json\n" + json.dumps(ok_review()) + "\n```"]
    planner = create_planner(Envelope(), model="ollama/tiny:1b")
    draft = planner.plan("go", {}, [])
    assert draft.text == "tk(1);mf(1);" and draft.call.model == "ollama/tiny:1b"
    assert (draft.call.prompt_tokens, draft.call.completion_tokens) == (900, 12)
    review = planner.review("go", draft.text, {}, [])
    assert review.valid and review.summary == "Plan matches the request."
    path, body = ollama.requests[0]
    assert path == "/api/chat" and body["model"] == "tiny:1b" and body["think"] is False and body["stream"] is False
    assert body["options"] == {"num_ctx": 8192, "seed": 1, "temperature": 0, "presence_penalty": 0,
                               "frequency_penalty": 0, "repeat_penalty": 1.0, "num_predict": 400}
    assert "format" not in ollama.requests[1][1]  # a review is asked for JSON in words, not forced to it
    ollama.replies = ["tk(1);"]
    planner.with_effort("low").plan("go", {}, [])
    assert ollama.requests[-1][1]["think"] is True


def test_a_reply_that_is_no_json_keeps_the_plan_and_says_so(ollama):
    ollama.replies = ["The plan looks good to me!"]
    review = create_planner(model="ollama/tiny:1b").review("go", "tk(1);", {}, [])
    assert not review.valid and not review.revised_dsl


def test_an_empty_reply_is_the_models_fault_and_a_refused_request_the_servers(ollama):
    planner = create_planner(model="ollama/tiny:1b")
    ollama.replies = [""]
    with pytest.raises(LLMError, match="empty"):
        planner.plan("go", {}, [])
    ollama.status = 404
    with pytest.raises(OllamaError, match="404: model not found"):
        planner.plan("go", {}, [])
    with pytest.raises(OllamaError, match="No answer from Ollama"):
        Planner(OllamaClient("http://127.0.0.1:9", timeout=2), model="ollama/x").plan("go", {}, [])


def test_the_model_name_chooses_the_server(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DRONE_HARNESS_MODEL", raising=False)
    assert create_planner() is None  # DeepSeek without a key
    monkeypatch.setenv("DRONE_HARNESS_MODEL", "ollama/tiny:1b")
    planner = create_planner()
    assert isinstance(planner.client, OllamaClient) and is_local(planner.model)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setenv("DRONE_HARNESS_MODEL", "deepseek-v4-pro")
    assert not isinstance(create_planner().client, OllamaClient)


def test_setup_calls(ollama):
    client, seen = OllamaClient(), []
    assert client.version() == "0.40.25" and client.installed() == {"tiny:1b": "abc"}
    assert client.gpu_share("ollama/tiny:1b") == 0.75 and client.gpu_share("other") is None
    client.load("ollama/tiny:1b")
    assert ollama.requests[-1][1]["options"]["num_ctx"] == 8192  # or it would load again for the first reply
    client.pull("ollama/new:1b", lambda done, total: seen.append((done, total)))
    assert ollama.requests[-1] == ("/api/pull", {"model": "new:1b"}) and seen[-1] == (100, 200)
