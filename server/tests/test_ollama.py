"""Local models: Ollama's API behind the calls the planner makes. No Ollama needed: a stub server answers."""

import json
import socket
import sys
import time

import pytest

from drone_harness.flight import Envelope
from drone_harness.mission import FlightSession
from drone_harness.planner import LLMError, OllamaClient, OllamaError, Planner, create_planner, is_local
from drone_harness.planner import ollama as ollama_api
from drone_harness.planner.providers import Providers

GEMMA = "ollama/gemma4:e4b-it-qat"


def test_a_local_model_plans_with_every_setting_sent(ollama):
    ollama.replies = ["```\ntk(1);mf(1);\n```"]
    planner = create_planner(Envelope(), model="ollama/tiny:1b")
    draft = planner.plan("go", {}, [])
    assert draft.text == "tk(1);mf(1);" and draft.call.model == "ollama/tiny:1b"
    assert (draft.call.prompt_tokens, draft.call.completion_tokens) == (900, 12)
    path, body = ollama.requests[0]
    assert path == "/api/chat" and body["model"] == "tiny:1b" and body["think"] is False and body["stream"] is False
    assert body["options"] == {"num_ctx": 8192, "seed": 1, "temperature": 0, "presence_penalty": 0,
                               "frequency_penalty": 0, "repeat_penalty": 1.0, "num_predict": 400, "stop": [";\n"]}
    ollama.replies = ["tk(1);"]
    planner.with_effort("low").plan("go", {}, [])
    body = ollama.requests[-1][1]
    assert body["think"] is True and "stop" not in body["options"]  # it could end the reasoning


def test_an_empty_reply_is_the_models_fault_and_a_refused_request_the_servers(ollama):
    planner = create_planner(model="ollama/tiny:1b")
    ollama.replies = [""]
    with pytest.raises(LLMError, match="empty"):
        planner.plan("go", {}, [])
    ollama.status = 404
    with pytest.raises(OllamaError, match="404: model not found"):
        planner.plan("go", {}, [])
    with pytest.raises(OllamaError, match="does not answer at .* Start it with"):
        # Windows takes about 2 s to say that nothing is there.
        Planner(OllamaClient("http://127.0.0.1:9", timeout=20), model="ollama/x").plan("go", {}, [])


def save_deepseek(path):
    path.write_text(json.dumps({"default": "", "providers": [
        {"id": "deepseek", "name": "DeepSeek", "url": "https://api.deepseek.com", "key": "sk-test", "on": ["deepseek-flash"],
         "models": [{"id": "deepseek-flash", "name": "Flash", "thinking": ["instant", "high"]}]},
        {"id": "ollama", "name": "Ollama", "url": ollama_api.DEFAULT_URL, "on": ["gemma4:e4b-it-qat"],
         "models": [{"id": "gemma4:e4b-it-qat", "name": "Gemma", "thinking": ["instant", "on"]}]}]}))


def test_the_model_name_chooses_the_server(own_providers):
    assert create_planner() is None  # DeepSeek without a key
    assert isinstance(create_planner(model="ollama/any:1b").client, OllamaClient)
    save_deepseek(own_providers)
    planner = create_planner()
    assert planner.model == "deepseek-flash" and planner.client.api_key == "sk-test"
    assert not isinstance(create_planner(model="deepseek-v4-pro").client, OllamaClient)


def test_a_mission_can_switch_to_gemma_and_back(ollama, own_providers):
    save_deepseek(own_providers)
    providers = Providers(own_providers)
    deepseek = providers.planner(Envelope())
    assert deepseek.model == "deepseek-flash"
    gemma = deepseek.with_model(GEMMA)
    ollama.replies = ["tk(1);ld;"]
    draft = gemma.plan("hop", {}, [])
    assert draft.text == "tk(1);ld;" and draft.call.model == GEMMA
    assert ollama.requests[0][1]["model"] == "gemma4:e4b-it-qat"
    assert not isinstance(deepseek.client, OllamaClient)  # the server's own planner is as it was
    assert not isinstance(gemma.with_model("deepseek-flash").client, OllamaClient)
    providers.remove("deepseek")
    with pytest.raises(ValueError, match="not available"):
        gemma.with_model("deepseek-flash")


def test_a_mission_says_what_to_do_without_ollama(sim_drone, monkeypatch):
    monkeypatch.setattr(ollama_api, "DEFAULT_URL", "http://127.0.0.1:9")
    session = FlightSession(sim_drone, planner=Planner(object(), model="deepseek-flash", thinking=False,
                                                        providers=Providers()))
    try:
        session.submit("hop", model=GEMMA)
        deadline = time.monotonic() + 30
        while session.busy and time.monotonic() < deadline:
            time.sleep(0.02)
        finished = [e for e in session.events.after(0) if e["type"] == "run.finished"][-1]
        assert "Install it from ollama.com" in finished["summary"]
        assert not sim_drone.flying
    finally:
        session.close()


def test_a_mission_cannot_switch_to_any_other_local_model():
    with pytest.raises(ValueError, match="not available"):
        Planner(None, model="deepseek-flash").with_model("ollama/tiny:1b")


def test_setup_calls(ollama):
    client, seen = OllamaClient(), []
    assert client.version() == "0.40.25" and client.installed() == {"tiny:1b": "abc"}
    assert client.gpu_share("ollama/tiny:1b") == 0.75 and client.gpu_share("other") is None
    client.load("ollama/tiny:1b")
    assert ollama.requests[-1][1]["options"]["num_ctx"] == 8192  # or it would load again for the first reply
    client.pull("ollama/new:1b", lambda done, total: seen.append((done, total)))
    assert ollama.requests[-1] == ("/api/pull", {"model": "new:1b"}) and seen[-1] == (100, 200)


FAKE_OLLAMA = """#!{python}
import http.server, os
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{{"version": "1"}}')
host, port = os.environ["OLLAMA_HOST"].split(":")
server = http.server.HTTPServer((host, int(port)), Handler)
open(os.environ["STARTS"], "a").write("started\\n")
server.timeout = 20
for _ in range({answers}):
    server.handle_request()
"""


def fake_ollama(monkeypatch, tmp_path, *, answers):
    """An `ollama` that ends by itself after so many answers. Returns its address and the file it writes on starting."""
    program, starts = tmp_path / "ollama", tmp_path / "starts"
    program.write_text(FAKE_OLLAMA.format(python=sys.executable, answers=answers))
    program.chmod(0o755)
    monkeypatch.setenv("STARTS", str(starts))
    monkeypatch.setattr(ollama_api.shutil, "which", lambda name: str(program))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{free.getsockname()[1]}", starts


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in program is a script")
def test_ollama_is_started_when_a_request_needs_it(monkeypatch, tmp_path):
    url, starts = fake_ollama(monkeypatch, tmp_path, answers=3)
    client = OllamaClient(url, starts=True)
    assert client.version() == "1"  # asked, started, asked again
    assert client.version() == "1"
    assert starts.read_text() == "started\n"


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in program is a script")
def test_an_ollama_that_cannot_start_says_so_at_once(monkeypatch, tmp_path):
    url, _ = fake_ollama(monkeypatch, tmp_path, answers=0)
    with pytest.raises(OllamaError, match="could not be started. Run `ollama serve`"):
        OllamaClient(url, starts=True).version()


def test_ollama_on_another_computer_is_not_started_here(monkeypatch):
    monkeypatch.setattr(ollama_api.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    assert "that computer" in ollama_api.start("http://192.168.1.9:11434")
