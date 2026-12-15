import json
import stat
from unittest.mock import Mock

import pytest
from openai import APIError

from conftest import FakeLLM
from drone_harness.planner import LLMError, Planner
from drone_harness.planner.providers import ProviderConfig, ProviderSettings, ProviderStore


CONFIG = {"provider": "deepseek", "model": "deepseek-test", "apiKey": "fake-test-key"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    store = ProviderStore(tmp_path / "settings" / "provider.json")
    monkeypatch.setattr(store, "_keyring", lambda: None)
    return store


def test_keychain_stores_the_active_settings_without_a_file(store, monkeypatch):
    secret = {}
    backend = Mock()
    backend.set_password.side_effect = lambda service, account, raw: secret.update({(service, account): raw})
    backend.get_password.side_effect = lambda service, account: secret.get((service, account))
    monkeypatch.setattr(store, "_keyring", lambda: backend)
    config = ProviderConfig("deepseek", "deepseek-test", "https://api.deepseek.com", "fake-test-key")

    assert store.save(config) == "keychain"
    assert not store.path.exists()
    assert store.load() == (config, "keychain")
    public = ProviderSettings(store).public()
    assert public["hasApiKey"] and public["storage"] == "keychain"
    assert "fake-test-key" not in json.dumps(public)


def test_saved_private_file_has_owner_only_permissions_and_loads_again(store):
    config = ProviderConfig("openai", "openai-test", "https://api.openai.com/v1", "fake-test-key")
    assert store.save(config) == "private-file"
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700
    assert store.load() == (config, "private-file")


def test_saved_key_is_reused_only_on_the_same_endpoint(store, monkeypatch):
    settings = ProviderSettings(store)
    build = Mock(side_effect=lambda config, **_: Planner(FakeClient("OK"), model=config.model))
    monkeypatch.setattr(ProviderConfig, "planner", lambda config, *args, **kwargs: build(config, **kwargs))
    activate = Mock()
    settings.save(CONFIG, None, activate)
    settings.test({**CONFIG, "apiKey": "", "baseUrl": "https://api.deepseek.com/"})
    assert build.call_args.args[0].api_key == "fake-test-key"
    with pytest.raises(ValueError, match="Enter an API key"):
        settings.test({**CONFIG, "apiKey": "", "baseUrl": "https://different.example/v1"})
    with pytest.raises(ValueError, match="Use HTTPS"):
        settings.test({**CONFIG, "baseUrl": "http://different.example/v1"})
    assert build.call_count == 2
    activate.assert_called_once()


class FakeClient(FakeLLM):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def test_thinking_is_opt_in_and_persists_with_a_saved_connection(store, monkeypatch):
    monkeypatch.setattr(ProviderConfig, "planner", lambda config, *args, **kwargs: Planner(
        FakeClient("OK"), model=config.model, provider=config.provider, thinking=config.thinking,
    ))
    settings = ProviderSettings(store)
    activate = Mock()
    assert settings.public()["thinking"] is False
    settings.test({**CONFIG, "thinking": True})
    assert settings.public()["thinking"] is False
    assert settings.save({**CONFIG, "thinking": True}, None, activate)["thinking"] is True
    assert activate.call_args.args[0].thinking is True
    assert ProviderSettings(store).public()["thinking"] is True
    assert settings.save({**CONFIG, "apiKey": "", "thinking": False}, None, activate)["thinking"] is False
    with pytest.raises(ValueError, match="unavailable"):
        settings.test({**CONFIG, "provider": "openai", "model": "gpt-4.1", "thinking": True})


@pytest.mark.parametrize(("thinking", "effort", "budget"), [
    (False, "none", 128), (True, "low", 2048), ("high", "high", 8192), ("max", "xhigh", 16384),
])
def test_openai_reasoning_parameters_follow_the_mode(thinking, effort, budget):
    client = FakeClient("OK")
    planner = Planner(client, provider="openai", model="gpt-5.4-mini-2026-03-17", thinking=False)
    planner.with_thinking(thinking).test_connection()
    [request] = client.requests
    assert request["reasoning_effort"] == effort
    assert request["max_completion_tokens"] == budget
    assert "extra_body" not in request


def test_switching_deepseek_models_reuses_the_connection(store):
    settings = ProviderSettings(store)
    activated = []
    initial = settings.save({**CONFIG, "model": "deepseek-flash"}, None, activated.append)
    deepseek = next(provider for provider in initial["providers"] if provider["id"] == "deepseek")
    assert [option["id"] for option in deepseek["modelChoices"]] == ["deepseek-flash", "deepseek-v4-pro"]

    # Per-run override shares the active client without modifying saved settings or credentials.
    per_run = activated[0].for_run(model="deepseek-v4-pro", thinking="high")
    assert per_run.client is activated[0].client
    assert per_run.model == "deepseek-v4-pro" and per_run.thinking is True and per_run.thinking_effort == "high"
    assert settings.public()["model"] == "deepseek-flash"
    assert store.load()[0].model == "deepseek-flash"

    active = settings.save({**CONFIG, "model": "deepseek-v4-pro", "apiKey": ""}, None, activated.append)
    try:
        assert active["model"] == "deepseek-v4-pro" and active["supportsThinking"]
        assert store.load()[0].api_key == CONFIG["apiKey"]
    finally:
        for planner in activated:
            planner.client.close()


@pytest.mark.parametrize(("provider", "token_arg", "has_thinking"), [
    ("deepseek", "max_tokens", True),
    ("openai", "max_completion_tokens", False),
    ("compatible", "max_tokens", False),
])
def test_connection_test_uses_the_provider_chat_completion_arguments(provider, token_arg, has_thinking):
    client = FakeClient("OK")
    assert Planner(client, model="test-model", provider=provider, thinking=False).test_connection() >= 0
    [request] = client.requests
    assert request["model"] == "test-model" and token_arg in request
    assert ("extra_body" in request) is has_thinking


def test_provider_error_body_is_never_returned(store, monkeypatch):
    client = FakeClient()
    request = Mock(headers={})
    client.chat.completions.create = Mock(side_effect=APIError("Echoed fake-test-key", request, body=None))
    monkeypatch.setattr(ProviderConfig, "planner", lambda *args, **kwargs: Planner(client, model="test-model"))

    with pytest.raises(LLMError, match="returned an invalid response") as err:
        ProviderSettings(store).test(CONFIG)
    assert "fake-test-key" not in str(err.value)
    assert not store.path.exists()
