"""Local models through Ollama's own HTTP API, behind the same calls the planner makes to DeepSeek.

Ollama also has an OpenAI-compatible endpoint, but it cannot set the context length, which then
depends on how each computer is set up, and a prompt that does not fit is cut without a word.
Every setting that changes an answer is therefore sent with each request (OPTIONS).
"""
from __future__ import annotations

from collections.abc import Collection
from http.client import HTTPException
import json
import os
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace
import urllib.error
from urllib.parse import urlparse
import urllib.request

PREFIX = "ollama/"            # `ollama/qwen3.5:9b-q4_K_M` names a local model
DEFAULT_URL = "http://127.0.0.1:11434"
START_S = 15.0                # how long Ollama gets to start; it takes about a second
TIMEOUT_S = 300.0             # a model that does not fit on the GPU is slow, not broken
OPTIONS = {"num_ctx": 8192, "seed": 1, "temperature": 0,
           # Some models ship with penalties on repeated words, and flight plans repeat commands.
           "presence_penalty": 0, "frequency_penalty": 0, "repeat_penalty": 1.0}


class OllamaError(RuntimeError):
    """Ollama could not be reached or refused the request."""


class OllamaUnreachable(OllamaError):
    """Nothing answers where Ollama should be."""


_starting = threading.Lock()


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/api/version", timeout=2):
            return True
    except (OSError, HTTPException):
        return False


def start(url: str) -> str | None:
    """Start Ollama, if `url` is this computer and nothing answers there. Returns None once it answers,
    else what the operator can do."""
    place = urlparse(url)
    if place.hostname not in ("localhost", "127.0.0.1", "::1"):
        return "Check the address, and that Ollama is running on that computer."
    with _starting:  # two requests at once start one
        if _answers(url):
            return None
        program = shutil.which("ollama")
        if program is None:
            return "Install it from ollama.com, or choose another model."
        try:
            # In a session of its own, so Ctrl+C in the server's terminal, which lands the drone, does not end it.
            process = subprocess.Popen([program, "serve"], env={**os.environ, "OLLAMA_HOST": place.netloc},
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            return f"It could not be started: {exc.strerror}."
        end = time.monotonic() + START_S
        while time.monotonic() < end and process.poll() is None:
            if _answers(url):
                return None
            time.sleep(0.1)
        return "It could not be started. Run `ollama serve` in a terminal to see why."


def is_local(model: str | None) -> bool:
    return bool(model) and model.startswith(PREFIX)


class OllamaClient:
    """The part of the OpenAI client the planner uses: `chat.completions.create(...)`."""

    def __init__(self, url: str | None = None, *, key: str | None = None, timeout: float = TIMEOUT_S,
                 named_levels: Collection[str] = (), starts: bool = False):
        """`named_levels` are the models whose thinking is set by name ("low"), not just on or off. With
        `starts`, an Ollama on this computer that is not running is started for the request."""
        self.key, self.named_levels, self.starts = key, named_levels, starts
        self.url = (url or DEFAULT_URL).rstrip("/")
        self.timeout = timeout
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def request(self, path: str, body: dict | None = None, *, timeout: float | None = None):
        """An open response; a body makes it a POST."""
        try:
            return self._open(path, body, timeout)
        except OllamaUnreachable as exc:
            advice = start(self.url) if self.starts else "Start it with `ollama serve`."
            if advice:
                raise OllamaUnreachable(f"Ollama does not answer at {self.url}. {advice}") from exc
        return self._open(path, body, timeout)

    def _open(self, path: str, body: dict | None, timeout: float | None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}
        request = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read()).get("error", "")
            except (ValueError, AttributeError, OSError):
                detail = ""
            raise OllamaError(f"Ollama answered {exc.code}: {detail or exc.reason}") from exc
        except OSError as exc:  # URLError and timeouts included
            reason = getattr(exc, "reason", None) or exc
            late = isinstance(reason, TimeoutError)  # it is there, only slow
            raise (OllamaError if late else OllamaUnreachable)(f"No answer from Ollama at {self.url} ({reason})") from exc

    def json(self, path: str, body: dict | None = None, *, timeout: float | None = None) -> dict:
        with self.request(path, body, timeout=timeout) as response:
            try:
                return json.loads(response.read())
            except (ValueError, OSError) as exc:
                raise OllamaError(f"Ollama's answer could not be read ({exc})") from exc

    @staticmethod
    def _with_pictures(message: dict) -> dict:
        """A message whose content comes in parts, some of them pictures, as Ollama takes it."""
        parts = message["content"]
        if isinstance(parts, str):
            return message
        return {"role": message["role"], "content": "\n".join(p["text"] for p in parts if p["type"] == "text"),
                "images": [p["image_url"]["url"].split(",", 1)[1] for p in parts if p["type"] == "image_url"]}

    def _create(self, *, model: str, messages: list[dict], max_tokens: int, temperature: float = 0,
                reasoning_effort: str | None = None, stop: list[str] | None = None, **ignored):
        # `response_format` is among the ignored: with it, some local models return nothing useful.
        name = model.removeprefix(PREFIX)
        think = reasoning_effort if name in self.named_levels and reasoning_effort != "on" else True
        reply = self.json("/api/chat", {
            "model": name, "messages": [self._with_pictures(m) for m in messages], "stream": False,
            "think": think if reasoning_effort else False, "keep_alive": "30m",
            "options": {**OPTIONS, "temperature": temperature, "num_predict": max_tokens,
                        **({"stop": stop} if stop else {})}})
        content = (reply.get("message") or {}).get("content") or ""
        return SimpleNamespace(
            model=PREFIX + (reply.get("model") or name),
            usage=SimpleNamespace(prompt_tokens=reply.get("prompt_eval_count"),
                                  completion_tokens=reply.get("eval_count")),
            choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                                     finish_reason=reply.get("done_reason"))])

    # ---- setting up an evaluation ---------------------------------------------
    def version(self) -> str:
        return self.json("/api/version", timeout=5).get("version", "unknown")

    def installed(self) -> dict[str, str]:
        """The models on this computer, each with the digest that identifies its exact weights."""
        return {m["name"]: m.get("digest", "") for m in self.json("/api/tags", timeout=10).get("models", [])}

    def pull(self, model: str, on_progress=lambda done, total: None):
        """Download a model, reporting the bytes of all its parts so far."""
        parts: dict[str, tuple[int, int]] = {}
        with self.request("/api/pull", {"model": model.removeprefix(PREFIX)}, timeout=600) as response:
            for line in response:
                update = json.loads(line)
                if update.get("error"):
                    raise OllamaError(f"Could not download {model}: {update['error']}")
                if update.get("total"):
                    parts[update.get("digest", "")] = (update.get("completed", 0), update["total"])
                    on_progress(*(sum(p[i] for p in parts.values()) for i in (0, 1)))

    def load(self, model: str):
        """Load a model ready to answer, so that its first reply is not timed with the loading."""
        self.json("/api/generate", {"model": model.removeprefix(PREFIX), "keep_alive": "30m", "options": OPTIONS})

    def gpu_share(self, model: str) -> float | None:
        """How much of a loaded model sits on the GPU, 0 to 1. None if it is not loaded."""
        for m in self.json("/api/ps", timeout=10).get("models", []):
            if m.get("name") == model.removeprefix(PREFIX) and m.get("size"):
                return m.get("size_vram", 0) / m["size"]
        return None

    def unload(self, model: str):
        """Free the GPU before the next model loads."""
        self.json("/api/generate", {"model": model.removeprefix(PREFIX), "keep_alive": 0}, timeout=60)
