"""Local configuration and credential storage for the active model provider."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from ipaddress import ip_address
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
from urllib.parse import urlsplit

from openai import DefaultHttpxClient, OpenAI

from drone_harness.flight.dsl import Envelope
from .llm import (
    DEFAULT_BASE_URL, DEFAULT_MODEL, OPENAI_THINKING_MODELS, LLMError, Planner, _env_flag, api_key, supports_thinking,
)


@dataclass(frozen=True)
class Provider:
    label: str
    base_url: str
    model: str
    thinking_models: tuple[str, ...] | None = ()  # None means all models for this provider.
    model_choices: tuple[tuple[str, str], ...] = ()


PROVIDERS = {
    "deepseek": Provider(
        "DeepSeek", DEFAULT_BASE_URL, DEFAULT_MODEL, thinking_models=None,
        model_choices=((DEFAULT_MODEL, "DeepSeek V4.1 Flash"), ("deepseek-v4-pro", "DeepSeek V4 Pro")),
    ),
    "openai": Provider("OpenAI", "https://api.openai.com/v1", "gpt-5.4-mini", thinking_models=OPENAI_THINKING_MODELS),
    "compatible": Provider("OpenAI-compatible", "", ""),
}


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    thinking: bool = False

    def planner(self, envelope: Envelope | None = None, *, probe: bool = False) -> Planner:
        local = _loopback(urlsplit(self.base_url).hostname or "")
        probe_timeout = 25 if self.thinking else 12
        client = OpenAI(
            api_key=self.api_key or "local",
            base_url=self.base_url,
            timeout=probe_timeout if probe else 60,
            max_retries=0 if probe else 1,
            http_client=DefaultHttpxClient(follow_redirects=False, trust_env=not local),
        )
        return Planner(client, provider=self.provider, model=self.model, envelope=envelope, thinking=self.thinking)


def _field(data: dict, name: str, limit: int, label: str) -> str:
    value = data.get(name, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Enter a valid {label}.")
    return value.strip()


def _parse_config(data: dict, saved: ProviderConfig | None = None) -> ProviderConfig:
    provider = _field(data, "provider", 32, "provider")
    if provider not in PROVIDERS:
        raise ValueError("Choose a model provider.")
    defaults = PROVIDERS[provider]
    model = _field(data, "model", 160, "model ID") or defaults.model
    if not model or not model.isprintable() or any(char.isspace() for char in model):
        raise ValueError("Enter the model ID used by your provider.")
    base_url = (_field(data, "baseUrl", 1024, "base URL") or defaults.base_url).rstrip("/")
    try:
        url = urlsplit(base_url)
        _ = url.port
        if (not url.hostname or url.username is not None or url.password is not None
                or any(char.isspace() or ord(char) < 32 for char in base_url)
                or any(char in base_url for char in ("?", "#", "\\"))):
            raise ValueError
    except ValueError:
        raise ValueError("Enter a base URL without credentials, a query, or a fragment.") from None
    local = _loopback(url.hostname)
    if url.scheme != "https" and not (url.scheme == "http" and local):
        raise ValueError("Use HTTPS for the base URL. HTTP is allowed on this computer's loopback address.")
    key = _field(data, "apiKey", 2048, "API key")
    if key and (not key.isascii() or any(not 33 <= ord(char) <= 126 for char in key)):
        raise ValueError("Enter an API key without spaces or control characters.")
    same_connection = saved is not None and (provider, base_url) == (saved.provider, saved.base_url)
    if not key and same_connection:
        key = saved.api_key
    if not key and not (provider == "compatible" and local):
        raise ValueError("Enter an API key for this provider and base URL.")
    thinking = data.get("thinking", saved.thinking if same_connection and model == saved.model else False)
    if type(thinking) is not bool:
        raise ValueError("Choose Instant or Thinking mode.")
    if thinking and not supports_thinking(provider, model):
        raise ValueError("Thinking mode is unavailable for this provider and model.")
    return ProviderConfig(provider, model, base_url, key, thinking)


def legacy_config() -> ProviderConfig | None:
    """Keep existing DeepSeek setups working until the user saves a provider in the app."""
    key = api_key()
    if not key:
        return None
    config = _parse_config({
        "provider": "deepseek",
        "model": os.getenv("DRONE_HARNESS_MODEL") or DEFAULT_MODEL,
        "baseUrl": os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL,
        "apiKey": key,
    })
    return replace(config, thinking=_env_flag("DRONE_HARNESS_THINKING"))


class ProviderStore:
    """Prefer the OS keychain. Keep a private file on hosts without a usable keychain."""

    SERVICE = "Drone Harness"
    ACCOUNT = "model-provider"

    def __init__(self, path: Path | None = None):
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        self.path = path if path is not None else config_home / "drone-harness" / "provider.json"

    def _keyring(self):
        try:
            import keyring

            backend = keyring.get_keyring()
            supported = {"SecretService", "macOS", "kwallet", "Windows", "libsecret"}
            for candidate in getattr(backend, "backends", [backend]):
                module = type(candidate).__module__
                if module.startswith("keyring.backends.") and module.rsplit(".", 1)[-1] in supported:
                    return candidate
        except Exception:  # An unavailable desktop credential store is normal on headless hosts.
            pass
        return None

    def load(self) -> tuple[ProviderConfig | None, str | None]:
        try:
            descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            backend = self._keyring()
            try:
                raw = backend.get_password(self.SERVICE, self.ACCOUNT) if backend else None
            except Exception:
                raw = None
            return (self._decode(raw), "keychain") if raw is not None else (None, None)
        with os.fdopen(descriptor) as saved:
            info = os.fstat(saved.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise OSError("The provider file must be owned by this user and private.")
            return self._decode(saved.read(8192)), "private-file"

    @staticmethod
    def _decode(raw: str) -> ProviderConfig:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Invalid provider settings.")
        return _parse_config({
            "provider": data.get("provider"), "baseUrl": data.get("base_url"),
            "model": data.get("model"), "apiKey": data.get("api_key"),
            "thinking": data.get("thinking", False),
        })

    def save(self, config: ProviderConfig) -> str:
        raw = json.dumps(asdict(config))
        # Once a host has switched to the fallback, it remains authoritative if the keychain returns.
        if not self.path.exists():
            backend = self._keyring()
            if backend:
                try:
                    backend.set_password(self.SERVICE, self.ACCOUNT, raw)
                    return "keychain"
                except Exception:
                    pass
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.parent.chmod(0o700)
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix=".provider-")
        temporary = Path(name)
        try:
            with os.fdopen(fd, "w") as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        return "private-file"


class ProviderSettings:
    def __init__(self, store: ProviderStore):
        self.store = store
        self._lock = threading.Lock()
        self.warning = None
        try:
            self._config, self._storage = store.load()
        except (OSError, ValueError):
            self._config, self._storage = None, None
            self.warning = "Saved provider settings could not be read. Save a new connection to replace them."
        if self._config is None:
            try:
                self._config = legacy_config()
            except ValueError:
                self.warning = "The previous environment configuration is invalid. Set a provider in Settings."
            if self._config is not None:
                self._storage = "environment"

    def planner(self, envelope: Envelope) -> Planner | None:
        config = self._config
        return config.planner(envelope) if config is not None else None

    def _public(self) -> dict:
        config = self._config
        provider = config.provider if config else "deepseek"
        defaults = PROVIDERS[provider]
        return {
            "provider": provider,
            "model": config.model if config else defaults.model,
            "thinking": config.thinking if config else False,
            "supportsThinking": bool(config and supports_thinking(config.provider, config.model)),
            "baseUrl": config.base_url if config and config.base_url != defaults.base_url else "",
            "hasApiKey": bool(config and config.api_key),
            "storage": self._storage,
            "warning": self.warning,
            "providers": [
                {"id": name, "label": spec.label, "baseUrl": spec.base_url, "model": spec.model,
                 "thinkingModels": spec.thinking_models,
                 "modelChoices": [{"id": model, "label": label} for model, label in spec.model_choices]}
                for name, spec in PROVIDERS.items()
            ],
        }

    def public(self) -> dict:
        with self._lock:
            return self._public()

    def test(self, data: dict) -> int:
        with self._lock:
            config = _parse_config(data, self._config)
        try:
            planner = config.planner(probe=True)
            with planner.client:
                return planner.test_connection()
        except LLMError:
            raise
        except Exception:
            raise LLMError("The provider could not complete the connection test.") from None

    def save(self, data: dict, envelope: Envelope, activate: Callable[[Planner], None]) -> dict:
        with self._lock:
            config = _parse_config(data, self._config)
            planner = config.planner(envelope)
            try:
                storage = self.store.save(config)
            except OSError:
                planner.client.close()
                raise
            self._config, self._storage = config, storage
            self.warning = None
            activate(planner)
            return self._public()
