"""Model providers set up in the web UI (Settings, Models). Stub servers answer: no network."""
import json
import os
import stat
import sys

import pytest

from drone_harness.api.server import WebApp
from drone_harness.flight import Envelope
from drone_harness.mission import FlightSession
from drone_harness.planner.openai_api import NoThinkingLevels
from drone_harness.planner.providers import ProviderError, Providers, _advertised_levels, _size, nearest_level, tidy_url

GEMMA = "ollama/gemma4:e4b-it-qat"
ON_OFF = {"capabilities": ["completion", "thinking"], "thinking": {"values": [False, True], "default": True},
          "details": {"parameter_size": "7.5B"}}


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DRONE_HARNESS_MODEL", "DRONE_HARNESS_THINKING"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def providers(tmp_path):
    return Providers(tmp_path / "providers.json")


def add(providers, service, name="My Lab", key="sk-right"):
    providers.reach(preset="other", name=name, url=service.url, key=key)()


def test_env_alone_offers_what_it_always_did(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-in-env")
    providers = Providers(tmp_path / "providers.json")
    assert providers.offered() == ["deepseek-flash", "deepseek-v4-pro", GEMMA]
    assert providers.default_model() == "deepseek-flash"
    view = providers.view()
    assert [p["key"] for p in view["providers"]] == [".env", None] and "secret-in-env" not in json.dumps(view)
    assert not providers.path.exists()  # nothing was changed, so nothing is saved
    providers.turn("deepseek-v4-pro", False)
    assert "secret-in-env" not in providers.path.read_text()  # .env's key stays in .env
    assert Providers(providers.path).offered() == ["deepseek-flash", GEMMA]
    monkeypatch.setenv("DRONE_HARNESS_MODEL", "ollama/own:1b")
    assert Providers().default_model() == "ollama/own:1b"


def test_without_a_key_deepseek_is_not_offered(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    providers = Providers(tmp_path / "providers.json")
    providers.choose_default("deepseek-flash")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    again = Providers(providers.path)
    assert again.offered() == [GEMMA] and again.planner(Envelope()).model == GEMMA


def test_a_service_is_added_by_address_and_key(providers, service):
    add(providers, service)
    assert providers.offered() == [GEMMA, "my-lab/small", "my-lab/large"]  # no embeddings; few, so all are on
    shown = providers.view()["providers"][1]
    assert (shown["name"], shown["url"], shown["key"]) == ("My Lab", service.url + "/v1", "saved")
    assert shown["models"][1] == {"id": "my-lab/large", "name": "Large One", "detail": "", "on": True,
                                  "thinking": ["auto", "low", "medium", "high"], "usual": "auto"}
    assert "sk-right" not in json.dumps(providers.view())
    again = Providers(providers.path)
    assert again.providers == providers.providers
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(providers.path).st_mode) == 0o600
    add(providers, service)  # the same name again is another provider
    assert "my-lab-2/small" in providers.offered()


def test_a_provider_that_cannot_be_reached_is_not_added(providers, service):
    with pytest.raises(ProviderError, match="API key was refused"):
        add(providers, service, key="sk-wrong")
    with pytest.raises(ProviderError, match="needs an API key"):
        add(providers, service, key="")
    with pytest.raises(ProviderError, match="Nothing answers"):
        providers.reach(preset="other", name="x", url="127.0.0.1:9")
    with pytest.raises(ProviderError, match="Enter an API key"):
        providers.reach(preset="openai")
    with pytest.raises(ProviderError, match="ollama serve"):
        providers.reach(id="ollama", url="http://127.0.0.1:9")
    assert "ollama serve" in providers.view()["providers"][0]["problem"]
    assert providers.offered() == [GEMMA] and not providers.path.exists()


def test_many_models_start_off_and_choices_survive_a_refresh(providers, service):
    service.models = [{"id": f"m{n}"} for n in range(30)]
    add(providers, service)
    assert providers.offered() == [GEMMA]
    providers.turn("my-lab/m3", True)
    providers.turn("my-lab/m1", True)
    assert providers.offered() == [GEMMA, "my-lab/m1", "my-lab/m3"]
    service.models = [{"id": "m3"}, {"id": "new"}]
    providers.reach(id="my-lab")()
    assert providers.offered() == [GEMMA, "my-lab/m3"]


def test_a_saved_key_is_not_sent_to_another_address(providers, service):
    add(providers, service)
    with pytest.raises(ProviderError, match="needs an API key"):
        providers.reach(id="my-lab", url=service.url.replace("127.0.0.1", "localhost"))
    providers.reach(id="my-lab", url=service.url.replace("127.0.0.1", "localhost"), key="sk-right")()
    assert "localhost" in providers.view()["providers"][1]["url"]


def test_the_default_model(providers, service):
    add(providers, service)
    providers.choose_default("my-lab/large")
    assert Providers(providers.path).default_model() == "my-lab/large"
    providers.turn("my-lab/large", False)
    assert providers.default_model() == GEMMA
    with pytest.raises(ProviderError, match="Turn the model on"):
        providers.choose_default("my-lab/large")
    providers.remove("my-lab")
    providers.remove("ollama")
    assert providers.default_model() is None and providers.planner(Envelope()) is None


def test_a_broken_file_is_not_replaced(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text('{"providers": [{"key": "sk-1"')
    with pytest.raises(ValueError, match="Could not read") as failure:
        Providers(path)
    assert "sk-1" not in str(failure.value) and "sk-1" in path.read_text()


def test_ollama_says_which_models_can_think(ollama, monkeypatch, tmp_path):
    providers = Providers(tmp_path / "providers.json")
    ollama.models = [{"name": n} for n in ("gemma4:e4b-it-qat", "gpt-oss:latest", "plain:1b", "embed:1b", "old:1b")]
    ollama.shown = {"gemma4:e4b-it-qat": ON_OFF, "embed:1b": {"capabilities": ["embedding"]},
                    "gpt-oss:latest": {"capabilities": ["completion"], "thinking": {"values": ["low", "medium", "high"]}},
                    "old:1b": {"capabilities": ["completion", "thinking"]}}
    providers.reach(id="ollama", url=ollama.url + "/v1/")()
    listed = {m["name"]: m["thinking"] for m in providers.view()["providers"][0]["models"]}
    assert listed == {"gemma4:e4b-it-qat": ["instant", "on"], "gpt-oss": ["low", "medium", "high"],
                      "plain:1b": ["instant"], "old:1b": ["instant", "on"]}
    assert providers.offered() == [GEMMA]  # the others are the operator's to turn on
    for name in ("gpt-oss:latest", "plain:1b"):
        providers.turn("ollama/" + name, True)

    def think(model, effort):
        planner = providers.planner(Envelope()).with_model(model).with_effort(effort)
        planner.plan("go", {}, [])
        return planner.effort, ollama.requests[-1][1]["think"]

    assert think(GEMMA, "high") == ("on", True) and think(GEMMA, "instant") == ("instant", False)
    assert think("ollama/gpt-oss:latest", "medium") == ("medium", "medium")
    assert think("ollama/gpt-oss:latest", "instant") == ("low", "low")  # it cannot be turned off
    assert think("ollama/plain:1b", "max") == ("instant", False)
    providers.choose_default("ollama/gpt-oss:latest")  # that has to think, but the others still do not
    planner = providers.planner(Envelope())
    assert planner.effort == "low" and planner.with_model(GEMMA).effort == "instant"


def test_sizes_are_short():
    assert [_size(p) for p in ("7.5B", "752.39M", "", None, "big")] == ["7.5B", "752M", "", "", ""]


def test_the_nearest_thinking_level():
    assert nearest_level("max", ["auto", "low", "medium", "high"]) == "high"
    assert nearest_level("instant", ["auto", "low"]) == "auto" and nearest_level("on", ["instant", "low", "high"]) == "high"
    assert nearest_level("high", []) == "instant" and nearest_level("low", ["instant", "on"]) == "on"


def test_levels_a_provider_lists():
    assert _advertised_levels("deepseek", {"effort": {"supported_levels": ["low", "high", "max"]}}) == \
        ["instant", "low", "high", "max"]
    assert _advertised_levels("openrouter", {"supported_parameters": ["temperature"]}) == ["instant"]
    assert _advertised_levels("openrouter", {"reasoning": {"supported_efforts": ["xhigh", "high", "low"]}}) == \
        ["instant", "low", "high"]
    assert _advertised_levels("openrouter", {"reasoning": {"mandatory": True, "supported_efforts": None}}) == ["on"]


@pytest.mark.parametrize("typed, called", [
    ("localhost:8000/v1/", "http://localhost:8000/v1"), ("192.168.1.5:11434", "http://192.168.1.5:11434"),
    ("api.example.com/v1/chat/completions", "https://api.example.com/v1"), (" https://a.b/v1 ", "https://a.b/v1"),
])
def test_addresses_as_people_paste_them(typed, called):
    assert tidy_url(typed) == called


@pytest.mark.parametrize("typed", ["ftp://a.b", "http://", "http://user:pass@a.b", "a b", "http://a:port"])
def test_addresses_that_are_not(typed):
    with pytest.raises(ProviderError, match="not valid"):
        tidy_url(typed)


def test_a_service_plans_whatever_settings_it_takes(providers, service):
    add(providers, service)
    planner = providers.planner(Envelope()).with_model("my-lab/small")
    assert planner.effort == "auto"  # the service does not say how to turn thinking off
    service.replies = ["<think>tk(9);\nPlan: no</think>Parts: up: tk(1) | on: mf(1)\nPlan: tk(1);mf(1);\nand more; tk(2);"]
    draft = planner.plan("go", {}, [])
    assert draft.text == "tk(1);mf(1)" and draft.call.model == "my-lab/small"
    assert service.requests[0]["model"] == "small" and not {"stop", "thinking", "reasoning_effort"} & set(service.requests[0])
    # OpenAI's newer models: another name for the token limit, and no temperature.
    service.refuses = {"max_tokens": "Use 'max_completion_tokens' instead.", "temperature": "Unsupported value: 'temperature'"}
    assert planner.with_effort("high").plan("go", {}, []).text == "tk(1);ld;"
    sent = service.requests[-1]
    assert sent["reasoning_effort"] == "high" and "max_completion_tokens" in sent and "temperature" not in sent
    service.refuses = {"reasoning_effort": "Unrecognized argument: reasoning_effort"}
    with pytest.raises(NoThinkingLevels, match="choose another"):
        planner.with_effort("low").plan("go", {}, [])
    service.refuses = {"messages": "too long"}
    with pytest.raises(Exception, match="too long"):
        planner.plan("go", {}, [])


# ---- through the flight server ------------------------------------------------
@pytest.fixture
def app(sim_drone, providers):
    web = WebApp(FlightSession(sim_drone, planner=providers.planner(Envelope())), port=0, providers=providers)
    yield web
    web.session.close()
    web.bridge.close()
    web.server.server_close()


def test_a_provider_works_without_a_restart(app, service):
    connect = {"type": "provider.connect", "preset": "other", "name": "My Lab", "url": service.url, "key": "sk-right"}
    assert app.change_models({**connect, "key": "no"}) == (False, "The API key was refused.")
    assert app.change_models(connect) == (True, None)
    assert app.change_models({"type": "model.default", "id": "my-lab/small"}) == (True, None)
    app.session.submit("take off and land", effort="max")
    seq, seen = 0, []
    while not any(e["type"] == "run.finished" for e in seen):
        events = app.bridge.wait(seq, timeout=5)
        assert events, "the run did not finish"
        seq, seen = events[-1]["seq"], seen + events
    started = next(e for e in seen if e["type"] == "run.started")
    assert started["model"] == {"id": "my-lab/small", "effort": "high"}
    assert seen[-1]["outcome"] == "success" and "sk-right" not in json.dumps(seen)


def test_the_last_provider_can_go_and_one_can_come_back(app, service):
    assert app.change_models({"type": "provider.remove", "id": "ollama"}) == (True, None)
    assert app.session.planner is None
    with pytest.raises(Exception, match="Settings, Models"):
        app.session.submit("hop")
    assert app.change_models({"type": "provider.connect", "preset": "other", "name": "L", "url": service.url,
                              "key": "sk-right"})[0]
    assert app.session.planner.model == "l/small"


def test_models_do_not_change_during_a_mission(app):
    app.session._busy = True
    try:
        for message in ({"type": "model.turn", "id": GEMMA, "on": False}, {"type": "provider.remove", "id": "ollama"}):
            accepted, reason = app.change_models(message)
            assert not accepted and "Finish the mission" in reason
        assert app.providers.offered() == [GEMMA]
    finally:
        app.session._busy = False


@pytest.mark.parametrize("message", [
    {"type": "provider.nothing"}, {"type": "model.turn", "id": GEMMA}, {"type": "model.turn", "id": "x", "on": True},
    {"type": "provider.connect", "preset": ["openai"]}, {"type": "provider.connect"}, {"type": "provider.refresh", "id": "no"},
])
def test_requests_that_make_no_sense(app, message):
    assert app.change_models(message)[0] is False
