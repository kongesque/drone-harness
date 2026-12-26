"""The model providers set up in the web UI (Settings, Models), and the file that keeps them.

A provider is a service that answers model requests: Ollama on this computer, or anything with an
OpenAI-compatible API. Each has an address, usually an API key, and the models it said it has. Only the
models turned on are offered for missions. The file holds API keys, so only its owner may read it, git
ignores it, and `view` never shows a key.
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
from drone_harness.paths import ROOT
from drone_harness.vision.judge import Viewer

from . import llm, ollama as ollama_api
from .ollama import OllamaClient, OllamaError, OllamaUnreachable, is_local
from .openai_api import OpenAIClient
from .thinking import UNKNOWN, known, nearest_level

FILE = ROOT / "providers.json"
LIST_TIMEOUT_S = 10.0
TURN_ON_ALL = 10        # a new provider with no more models than this starts with all of them on

# The providers offered by name: (id, name, address, whether it needs a key).
PRESETS = (
    ("deepseek", "DeepSeek", llm.DEFAULT_BASE_URL, True),
    ("openai", "OpenAI", "https://api.openai.com/v1", True),
    ("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", True),
    ("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", True),
    ("ollama", "Ollama", ollama_api.DEFAULT_URL, False),
    ("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1", False),
)
# Models that see pictures, for the check of what `find` found, in the order they are asked: (provider, model, name).
# Of 34 questions about simulated pictures ("is it a red bottle?") DeepSeek had 34 right in 0.7 s each, and of 26
# Qwen 3.5 2B on this computer had 25 in 0.3 s. Gemma 4 E2B said no to most things.
VIEWERS = (("deepseek", "deepseek-flash", "DeepSeek"), ("ollama", "qwen3.5:2b-q4_K_M", "Qwen"))
OTHER = "other"         # any other OpenAI-compatible service, with a name and address of its own

# Models that cannot plan a flight: they make sound, pictures or numbers.
_NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|moderation|image|transcribe|realtime|audio|rerank|sora|veo", re.I)


class ProviderError(ValueError):
    """Why a change was refused, in words for the operator."""


@dataclass
class Model:
    id: str                          # the provider's own name for it
    name: str
    thinking: list[str]              # the levels it can be set to (thinking.py); one level is no choice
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

    @property
    def ready(self) -> bool:
        """A provider that needs a key answers nothing without one."""
        return bool(self.key) or not any(p[0] == self.id and p[3] for p in PRESETS)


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
    client = OllamaClient(url, key=key, timeout=LIST_TIMEOUT_S, starts=True)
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
            models.append(Model(entry["name"], entry["name"].removesuffix(":latest"), known(values) or ["instant"],
                                _size((shown.get("details") or {}).get("parameter_size"))))
    except OllamaUnreachable as exc:
        raise ProviderError(str(exc)) from None
    except (OllamaError, KeyError, TypeError, AttributeError) as exc:
        raise ProviderError(f"Could not list the models: {exc}") from exc
    return models


def _size(parameters) -> str:
    """How many parameters a model has, in short: 7.5B, 752M."""
    found = re.fullmatch(r"([\d.]+)([MB])", str(parameters or ""))
    return f"{float(found[1]):.{1 if found[2] == 'B' else 0}f}{found[2]}" if found else ""


def _advertised_levels(provider: str, entry: dict) -> list[str]:
    """The thinking levels a provider's own model list gives for a model; none if it does not say."""
    if provider == "openrouter":
        thinking = entry.get("reasoning")
        if not thinking and "reasoning" not in (entry.get("supported_parameters") or []):
            return ["instant"]
        thinking = thinking or {}
        levels = known(thinking.get("supported_efforts") or ["on"])
        return [level for level in levels if level != "instant"] if thinking.get("mandatory") else known(["none", *levels])
    levels = known((entry.get("effort") or {}).get("supported_levels") or [])  # DeepSeek
    return known(["none", *levels]) if levels else []


def _lm_studio_levels(client, url: str) -> dict[str, list[str]]:
    """What LM Studio's own API says of each model. Nothing from a version that does not say."""
    try:
        entries = client.get(re.sub(r"/v1$", "/api/v1/models", url), cast_to=object)["models"]
        return {e["key"]: known(((e.get("capabilities") or {}).get("reasoning") or {}).get("allowed_options") or ["off"])
                for e in entries}
    except Exception:  # another service at this address, say
        return {}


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
        said = _lm_studio_levels(client, address) if provider == "lmstudio" else {}
        models = [Model(e["id"], str(e.get("name") or e["id"].removeprefix("models/")),
                        said.get(e["id"]) or _advertised_levels(provider, e))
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
        self.providers = self._load() if path is not None and path.exists() else self._at_first()

    # ---- the file ------------------------------------------------------------
    def _at_first(self) -> list[Provider]:
        """Before anything is set up: the one model that needs no key."""
        gemma = Model("gemma4:e4b-it-qat", "gemma4:e4b-it-qat", ["instant", "on"], "7.5B")
        return [Provider("ollama", "Ollama", ollama_api.DEFAULT_URL, models=[gemma], on=[gemma.id])]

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
        """The model a request gets when it names none: the one chosen in Settings, else the first."""
        offered = self.offered()
        return self.default if self.default in offered else offered[0] if offered else None

    def levels(self, model: str) -> list[str]:
        found = self._of(model)
        return found[1].thinking if found else ["instant"]

    def _learned(self, model: str, levels: list[str]):
        """A provider that lists no levels refused one, and so told which `model` has."""
        with self._lock:
            providers = copy.deepcopy(self.providers)
            for provider in providers:
                for each in provider.models:
                    if provider.prefix + each.id == model:
                        each.thinking = levels
            try:
                self._save(providers, self.default)
            except ProviderError:
                pass  # it is learned again next time

    def client(self, model: str):
        """What answers requests to `model`. ValueError if it is not offered."""
        with self._lock:
            found = self._of(model)
            if found is None:
                raise ValueError(f"Model {model!r} is not available. Turn it on in Settings, Models.")
            return self._client_of(found[0])

    def _client_of(self, provider: Provider):
        if provider.id not in self._clients:
            self._clients[provider.id] = self._connect(provider)
        return self._clients[provider.id]

    def viewers(self) -> list[Viewer]:
        """The models to show pictures to, the one to ask first in front. Qwen saw things in whole pictures that were not
        there (6 of 122), and it needs the graphics card that YOLO runs on, so it only judges what YOLO found. They need not be turned on: that is for
        the models that plan."""
        with self._lock:
            return [Viewer(name, model, self._client_of(p), scans=provider != "ollama") for provider, model, name in VIEWERS
                    for p in self.providers if p.id == provider and p.ready and any(m.id == model for m in p.models)]

    def _connect(self, provider: Provider):
        key = provider.key
        if provider.id == "ollama":
            named = {m.id for m in provider.models if set(m.thinking) - {"instant", "on"}}
            return OllamaClient(provider.url, key=key, named_levels=named, starts=True)
        if provider.id == "deepseek":
            return llm.create_client(key, provider.url)
        return OpenAIClient(provider.url, key, provider.prefix, openrouter=provider.id == "openrouter",
                            levels=self.levels, learned=self._learned)

    def planner(self, envelope: Envelope) -> llm.Planner | None:
        """The planner for the default model, which can change to any other one offered. None without a model."""
        model = self.default_model()
        if model is None:
            return None
        planner = llm.Planner(self.client(model), model=model, envelope=envelope, providers=self)
        return planner.with_effort(planner.wanted)

    def view(self) -> dict:
        """Everything the web UI shows. A key is only said to be there. `usual` is the
        thinking level a model gets when a request names none."""
        with self._lock:
            used = {p.id for p in self.providers}
            return {
                "default": self.default_model(),
                "providers": [{
                    "id": p.id, "name": p.name, "url": p.url, "problem": self._problems.get(p.id),
                    "key": "saved" if p.key else None if p.ready else "missing",
                    "models": [{"id": p.prefix + m.id, "name": m.name, "detail": m.detail, "thinking": m.thinking,
                                "usual": nearest_level("instant", m.thinking), "on": m.id in p.on} for m in p.models]} for p in self.providers],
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
        try:
            if not provider.ready:
                raise ProviderError("Enter an API key.")
            if provider.key and not provider.key.isascii():
                raise ProviderError("The API key was refused.")
            if ollama:
                models = _ollama_models(provider.url, provider.key)
            else:
                provider.url, models = _openai_models(provider.id, provider.url, provider.key)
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
                learned = {m.id: m.thinking for m in now.models} if now else {}
                for model in provider.models:
                    model.thinking = model.thinking or learned.get(model.id) or list(UNKNOWN)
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


# ---- for the evaluation and scripts ------------------------------------------
def create_planner(envelope: Envelope | None = None, *, model: str | None = None) -> llm.Planner | None:
    """A planner for one `model`, turned on or not: `ollama/<name>`, or DeepSeek's (the default) with the key
    saved in Settings. None if DeepSeek is not set up."""
    model = model or llm.DEFAULT_MODEL
    if is_local(model):
        return llm.Planner(local_client(), model=model, envelope=envelope)
    for provider in Providers(FILE).providers:
        if provider.id == "deepseek" and provider.ready:
            return llm.Planner(llm.create_client(provider.key, provider.url), model=model, envelope=envelope)
    return None


def local_client() -> OllamaClient:
    """Ollama, at the address saved in Settings."""
    for provider in Providers(FILE).providers:
        if provider.id == "ollama":
            return OllamaClient(provider.url, key=provider.key)
    return OllamaClient()
