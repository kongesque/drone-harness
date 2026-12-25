"""The model providers set up in the web UI (Settings, Models), and the file that keeps them.

A provider is a service that answers model requests: Ollama on this computer, or anything with an
OpenAI-compatible API. Each has an address, usually an API key, and the models it said it has. Only the
models turned on are offered for missions. The file holds API keys, so only its owner may read it, git
ignores it, and `view` never shows a key.

Until something is saved, the settings in .env count: DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL,
DRONE_HARNESS_OLLAMA_URL and DRONE_HARNESS_MODEL.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import threading
from urllib.parse import urlparse

from drone_harness.flight.dsl import Envelope

from . import llm
from .ollama import DEFAULT_URL as OLLAMA_URL, OllamaClient, OllamaError, OllamaUnreachable
from .openai_api import OpenAIClient

LIST_TIMEOUT_S = 10.0
TURN_ON_ALL = 10        # a new provider with no more models than this starts with all of them on

# The providers offered by name: (id, name, address, whether it needs a key).
PRESETS = (
    ("deepseek", "DeepSeek", llm.DEFAULT_BASE_URL, True),
    ("openai", "OpenAI", "https://api.openai.com/v1", True),
    ("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", True),
    ("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", True),
    ("ollama", "Ollama", OLLAMA_URL, False),
    ("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1", False),
)
OTHER = "other"         # any other OpenAI-compatible service, with a name and address of its own

# What a model's thinking can be set to when its provider does not say.
UNKNOWN_LEVELS = ["auto", "low", "medium", "high"]
DEEPSEEK_LEVELS = ["instant", "low", "high", "max"]
_STRENGTH = {"low": 1, "medium": 2, "high": 3, "on": 3, "max": 4}

# Models that cannot plan a flight: they make sound, pictures or numbers.
_NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|moderation|image|transcribe|realtime|audio|rerank|sora|veo", re.I)


class ProviderError(ValueError):
    """Why a change was refused, in words for the operator."""


def nearest_level(wanted: str, levels: list[str]) -> str:
    """The level of `levels` closest to `wanted`: a model set only on or off thinks when asked to think "high"."""
    if wanted in levels or not levels:
        return wanted if wanted in levels else "instant"
    strengths = {level: _STRENGTH[level] for level in levels if level in _STRENGTH}
    if wanted not in _STRENGTH or not strengths:
        return levels[0]  # the least it can think
    return min(strengths, key=lambda level: abs(strengths[level] - _STRENGTH[wanted]))


@dataclass
class Model:
    id: str                          # the provider's own name for it
    name: str
    thinking: list[str]              # the levels it can be set to, the least first; one level is no choice
    detail: str = ""                 # its size, for a local model


@dataclass
class Provider:
    id: str
    name: str
    url: str
    key: str | None = None
    models: list[Model] = field(default_factory=list)
    on: list[str] = field(default_factory=list)

    @property
    def prefix(self) -> str:
        """What its models' names start with elsewhere. DeepSeek's never had a prefix, and saved missions and
        the evaluation name them without."""
        return "" if self.id == "deepseek" else f"{self.id}/"

    def secret(self) -> str | None:
        """Its API key: the saved one, or for DeepSeek at .env's address the one in .env."""
        if self.key or self.id != "deepseek" or self.url != _deepseek_url():
            return self.key
        return llm.api_key()

    @property
    def ready(self) -> bool:
        """DeepSeek without a key answers nothing. Another provider may not need one."""
        return self.id != "deepseek" or self.secret() is not None


def _deepseek_url() -> str:
    return (os.getenv("DEEPSEEK_BASE_URL") or llm.DEFAULT_BASE_URL).rstrip("/")


def tidy_url(url: str, *, ollama: bool = False) -> str:
    """An address as people paste it, made into the one to call."""
    url = url.strip()
    if "://" not in url:
        host = url.split("/")[0].rsplit(":", 1)[0]
        near = host == "localhost" or host.endswith(".local") or re.fullmatch(r"[\d.]+", host)
        url = ("http://" if near else "https://") + url
    url = re.sub(r"/(chat/completions|models)$", "", url.rstrip("/"))
    if ollama:
        url = re.sub(r"/(v1|api)$", "", url)
    try:
        parts = urlparse(url)
        ok = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
    except ValueError:
        ok = False
    if not ok or parts.username or re.search(r"\s", url):
        raise ProviderError("That address is not valid. Example: http://localhost:8000/v1")
    return url


def _ollama_models(url: str, key: str | None) -> list[Model]:
    client = OllamaClient(url, key=key, timeout=LIST_TIMEOUT_S)
    models = []
    try:
        for entry in client.json("/api/tags").get("models", []):
            shown = client.json("/api/show", {"model": entry["name"]})
            can = shown.get("capabilities") or ["completion"]
            if "completion" not in can:
                continue
            values = (shown.get("thinking") or {}).get("values")
            if values is None:  # an older Ollama says only whether it can
                values = [False, True] if "thinking" in can else [False]
            words = {False: "instant", True: "on"}
            levels = [words[v] if isinstance(v, bool) else v for v in values]
            models.append(Model(entry["name"], entry["name"].removesuffix(":latest"), _known(levels) or ["instant"],
                                _size((shown.get("details") or {}).get("parameter_size"))))
    except OllamaUnreachable:
        raise ProviderError(f"Ollama does not answer at {url}. Start it with `ollama serve`.") from None
    except (OllamaError, KeyError, TypeError, AttributeError) as exc:
        raise ProviderError(f"Could not list the models: {exc}") from exc
    return models


def _size(parameters) -> str:
    """How many parameters a model has, in short: 7.5B, 752M."""
    found = re.fullmatch(r"([\d.]+)([MB])", str(parameters or ""))
    return f"{float(found[1]):.{1 if found[2] == 'B' else 0}f}{found[2]}" if found else ""


def _known(levels) -> list[str]:
    """The levels this program knows, the least first."""
    order = ["instant", "auto", "low", "medium", "high", "on", "max"]
    return sorted({level for level in levels if level in order}, key=order.index)


def _advertised_levels(provider: str, entry: dict) -> list[str]:
    """The thinking levels a provider's own model list gives for a model."""
    if provider == "deepseek":
        listed = _known((entry.get("effort") or {}).get("supported_levels") or [])
        return ["instant", *listed] if listed else list(DEEPSEEK_LEVELS)
    if provider == "openrouter":
        thinking = entry.get("reasoning")
        if not thinking and "reasoning" not in (entry.get("supported_parameters") or []):
            return ["instant"]
        thinking = thinking or {}
        levels = _known(thinking.get("supported_efforts") or []) or ["on"]
        return levels if thinking.get("mandatory") else ["instant", *levels]
    return list(UNKNOWN_LEVELS)


def _openai_models(provider: str, url: str, key: str | None) -> tuple[str, list[Model]]:
    """The models an OpenAI-compatible service lists, and its address, with the /v1 people often leave out."""
    from openai import APIConnectionError, APIStatusError, OpenAI

    addresses = [url] if re.search(r"/v\d", url) or provider == "deepseek" else [url, url + "/v1"]
    problem = "It did not send a list of models. Check the address."
    for address in addresses:
        client = OpenAI(api_key=key or "none", base_url=address, timeout=LIST_TIMEOUT_S, max_retries=0)
        try:
            entries = [entry.model_dump() for entry in client.models.list().data]
            if provider == "openrouter":  # it lists its models to anyone, so this is what tests the key
                client.get("/key", cast_to=object)
        except APIConnectionError:
            raise ProviderError(f"Nothing answers at {url}. Check the address, and that it is running or the "
                                "internet works.") from None
        except APIStatusError as exc:
            if exc.status_code in (401, 403) or "api key" in str(exc).lower():  # Google answers 400
                raise ProviderError("The API key was refused." if key else "This provider needs an API key.") from None
            if exc.status_code != 404:
                problem = f"It answered with error {exc.status_code}."
            continue
        except Exception:  # a web page, say, instead of a list
            continue
        models = [Model(e["id"], str(e.get("name") or e["id"].removeprefix("models/")), _advertised_levels(provider, e))
                  for e in entries if isinstance(e.get("id"), str) and not _NOT_CHAT.search(e["id"])]
        if models:
            return address, models
    raise ProviderError(problem)


class Providers:
    """The providers in use. Every change is saved before it counts."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self._lock = threading.RLock()
        self._clients: dict[str, object] = {}
        self._problems: dict[str, str] = {}  # why a provider could not be reached the last time
        self.default = ""
        self.providers = self._load() if path is not None and path.exists() else self._from_env()

    # ---- the file ------------------------------------------------------------
    def _from_env(self) -> list[Provider]:
        """What .env sets up, with the models this project has flown."""
        found = []
        if llm.api_key():
            models = [Model("deepseek-flash", "DeepSeek-V4.1-Flash", list(DEEPSEEK_LEVELS)),
                      Model("deepseek-v4-pro", "DeepSeek-V4-Pro", list(DEEPSEEK_LEVELS))]
            found.append(Provider("deepseek", "DeepSeek", _deepseek_url(), models=models, on=[m.id for m in models]))
        gemma = Model("gemma4:e4b-it-qat", "gemma4:e4b-it-qat", ["instant", "on"], "7.5B")
        url = (os.getenv("DRONE_HARNESS_OLLAMA_URL") or OLLAMA_URL).rstrip("/")
        found.append(Provider("ollama", "Ollama", url, models=[gemma], on=[gemma.id]))
        wanted = os.getenv("DRONE_HARNESS_MODEL") or ""
        for provider in found:  # a model named in .env is on, whatever it is
            name = wanted.removeprefix(provider.prefix)
            if provider.id == ("ollama" if wanted.startswith("ollama/") else "deepseek") and name \
                    and name not in provider.on:
                levels = ["instant", "on"] if provider.id == "ollama" else list(DEEPSEEK_LEVELS)
                provider.models.append(Model(name, name, levels))
                provider.on.append(name)
        return found

    def _load(self) -> list[Provider]:
        """ValueError if the file cannot be used."""
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.default = saved.get("default") or ""
            return [Provider(**{**p, "models": [Model(**m) for m in p["models"]]}) for p in saved["providers"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Could not read {self.path}: {type(exc).__name__}") from exc

    def _save(self, providers: list[Provider], default: str):
        """Keep a change, then use it. The file is replaced whole, so a crash never leaves half of one."""
        if self.path is not None:
            real = self.path.resolve()  # it may be a link to the file another checkout uses
            part = real.with_name(real.name + ".part")
            body = json.dumps({"default": default, "providers": [asdict(p) for p in providers]}, indent=1) + "\n"
            try:
                part.unlink(missing_ok=True)
                with open(os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as file:
                    file.write(body)
                os.replace(part, real)
            except OSError as exc:
                raise ProviderError(f"The change could not be saved: {exc.strerror}.") from exc
        self.providers, self.default = providers, default
        self._clients.clear()

    # ---- what is offered -----------------------------------------------------
    def _find(self, provider_id) -> Provider:
        for provider in self.providers:
            if provider.id == provider_id:
                return provider
        raise ProviderError("That provider is not set up.")

    def _of(self, model: str) -> tuple[Provider, Model] | None:
        """Whose model this is, if it is turned on."""
        prefixed = [p for p in self.providers if p.prefix and model.startswith(p.prefix)]
        for provider in prefixed or [p for p in self.providers if not p.prefix]:
            name = model.removeprefix(provider.prefix)
            if name in provider.on and provider.ready:
                return provider, next(m for m in provider.models if m.id == name)
        return None

    def offered(self) -> list[str]:
        return [p.prefix + m.id for p in self.providers if p.ready for m in p.models if m.id in p.on]

    def default_model(self) -> str | None:
        """The model a request gets when it names none: the one chosen in Settings, else .env's, else any."""
        offered = self.offered()
        for model in (self.default, os.getenv("DRONE_HARNESS_MODEL"), llm.DEFAULT_MODEL):
            if model in offered:
                return model
        return offered[0] if offered else None

    def levels(self, model: str) -> list[str]:
        found = self._of(model)
        return found[1].thinking if found else ["instant"]

    def client(self, model: str):
        """What answers requests to `model`. ValueError if it is not offered."""
        with self._lock:
            found = self._of(model)
            if found is None:
                raise ValueError(f"Model {model!r} is not available. Turn it on in Settings, Models.")
            provider = found[0]
            if provider.id not in self._clients:
                self._clients[provider.id] = self._connect(provider)
            return self._clients[provider.id]

    def _connect(self, provider: Provider):
        key = provider.secret()
        if provider.id == "ollama":
            named = {m.id for m in provider.models if set(m.thinking) & {"low", "medium", "high", "max"}}
            return OllamaClient(provider.url, key=key, named_levels=named)
        if provider.id == "deepseek":
            return llm.create_client(key=key, url=provider.url)
        return OpenAIClient(provider.url, key, provider.prefix, openrouter=provider.id == "openrouter")

    def planner(self, envelope: Envelope) -> llm.Planner | None:
        """The planner for the default model, which can change to any other one offered. None without a model."""
        model = self.default_model()
        if model is None:
            return None
        planner = llm.Planner(self.client(model), model=model, envelope=envelope, providers=self)
        return planner.with_effort(planner.wanted)

    def view(self) -> dict:
        """Everything the web UI shows. A key is only said to be there, and where it was set. `usual` is the
        thinking level a model gets when a request names none."""
        with self._lock:
            used = {p.id for p in self.providers}
            usual = "high" if llm._env_flag("DRONE_HARNESS_THINKING") else "instant"
            return {
                "default": self.default_model(),
                "providers": [{
                    "id": p.id, "name": p.name, "url": p.url, "problem": self._problems.get(p.id),
                    "key": "saved" if p.key else ".env" if p.secret() else None,
                    "models": [{"id": p.prefix + m.id, "name": m.name, "detail": m.detail, "thinking": m.thinking,
                                "usual": nearest_level(usual, m.thinking), "on": m.id in p.on} for m in p.models]} for p in self.providers],
                "presets": [{"id": i, "name": name, "url": url, "needsKey": needs}
                            for i, name, url, needs in PRESETS if i not in used]}

    # ---- changes -------------------------------------------------------------
    # Asking a provider for its models takes seconds, so each change comes in two steps: `reach` asks and
    # changes nothing, and what it returns makes the change at once, at a moment the caller picks.
    def reach(self, *, id: str | None = None, preset: str | None = None, name: str = "", url: str = "",
              key: str = ""):
        """Ask a new provider (`preset`), or one already set up (`id`), for its models. An empty `url` or `key`
        keeps what is there. Returns the step that adds or updates it."""
        old = self._find(id) if id else None
        if old:
            provider = copy.deepcopy(old)
        elif preset == OTHER:
            name = name.strip()[:40]
            if not name:
                raise ProviderError("Give the provider a name.")
            taken = {p.id for p in self.providers} | {p[0] for p in PRESETS} | {OTHER}
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "provider"
            while slug in taken:
                slug += "-2"
            provider = Provider(slug, name, "")
        else:
            known = next((p for p in PRESETS if p[0] == preset), None)
            if known is None:
                raise ProviderError("Choose a provider.")
            if any(p.id == preset for p in self.providers):
                raise ProviderError(f"{known[1]} is already set up.")
            provider = Provider(known[0], known[1], known[2])
        ollama = provider.id == "ollama"
        address = tidy_url(url, ollama=ollama) if url.strip() else provider.url
        if not address:
            raise ProviderError("Enter the provider's address.")
        if address != provider.url and not key.strip():
            provider.key = None  # a saved key goes only to the address it was saved for
        provider.url = address
        provider.key = key.strip() or provider.key
        if any(p[0] == provider.id and p[3] for p in PRESETS) and not provider.secret():
            raise ProviderError("Enter an API key.")
        try:
            if provider.key and not provider.key.isascii():
                raise ProviderError("The API key was refused.")
            if ollama:
                models = _ollama_models(provider.url, provider.secret())
            else:
                provider.url, models = _openai_models(provider.id, provider.url, provider.secret())
        except ProviderError as exc:
            if old:
                self._problems[old.id] = str(exc)
            raise
        provider.models = models
        names = [m.id for m in models]

        def apply():
            with self._lock:
                self._problems.pop(provider.id, None)
                now = next((p for p in self.providers if p.id == provider.id), None)
                if old and now is None:
                    raise ProviderError("That provider was removed.")
                if now:  # what was turned on or off meanwhile stays so
                    provider.on = [m for m in now.on if m in names]
                elif len(names) <= TURN_ON_ALL:
                    provider.on = names
                if now == provider:
                    return
                others = [provider if p is now else p for p in self.providers]
                self._save(others if now else [*others, provider], self.default)
        return apply

    def remove(self, provider_id):
        with self._lock:
            gone = self._find(provider_id)
            self._save([p for p in self.providers if p is not gone], self.default)

    def turn(self, model, on: bool):
        """Offer a model for missions, or stop offering it."""
        with self._lock:
            providers = copy.deepcopy(self.providers)
            for provider in providers:
                for known in provider.models:
                    if provider.prefix + known.id == model:
                        chosen = {*provider.on, known.id} if on else {*provider.on} - {known.id}
                        provider.on = [m.id for m in provider.models if m.id in chosen]
                        return self._save(providers, self.default)
            raise ProviderError("That model is not in the list any more.")

    def choose_default(self, model):
        with self._lock:
            if model not in self.offered():
                raise ProviderError("Turn the model on first.")
            self._save(self.providers, model)
