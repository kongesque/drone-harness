"""The models the Evaluation page offers, and whether each one can be used now.

DeepSeek's models need an API key; the local ones need Ollama running with the model downloaded.
Ollama is asked with a short time limit and its answer is kept for a few seconds, so the page
opens at once whether or not Ollama runs.
"""
from __future__ import annotations

from http.client import HTTPException
import time

from drone_harness.eval.models import LOCAL_MODELS
from drone_harness.planner import OllamaClient, OllamaError, api_key, is_local
from drone_harness.planner.llm import MODELS
from drone_harness.planner.ollama import PREFIX

ASK_TIMEOUT_S = 1.5
KEEP_S = 5.0
NO_KEY, NOT_RUNNING, NOT_DOWNLOADED = "No API key", "Ollama is not running", "Not downloaded"
HOW_TO_FIX = {NO_KEY: "Set DEEPSEEK_API_KEY in server/.env and restart the server.",
              NOT_RUNNING: "Ollama is not running. Start it, then try again.",
              NOT_DOWNLOADED: "The model is not downloaded. Run `ollama pull {name}` first."}
OLLAMA_FAULTS = (OllamaError, OSError, HTTPException, ValueError, TypeError, AttributeError, KeyError)


class ModelCatalog:
    def __init__(self, client: OllamaClient | None = None):
        self.client = client or OllamaClient(timeout=ASK_TIMEOUT_S)
        self._answer: tuple[float, dict[str, str] | None] | None = None
        self._chats: dict[str, bool] = {}  # by digest, which names exact weights: asked once

    def installed(self, *, fresh: bool = False) -> dict[str, str] | None:
        """The digest of each model on this computer that can chat, or None when Ollama does not answer."""
        kept = self._answer
        if not fresh and kept is not None and time.monotonic() - kept[0] < KEEP_S:
            return kept[1]
        try:
            listed = self.client.json("/api/tags", timeout=ASK_TIMEOUT_S).get("models") or []
            # A model with a remote host runs on Ollama's servers, not here.
            found = {str(m["name"]): str(m.get("digest") or "") for m in listed if not m.get("remote_host")}
        except OLLAMA_FAULTS:
            found = None
        if found is not None:
            deadline = time.monotonic() + 2 * ASK_TIMEOUT_S
            found = {name: digest for name, digest in found.items()
                     if name in LOCAL_MODELS or self._can_chat(name, digest, deadline)}
        self._answer = (time.monotonic(), found)
        return found

    def _can_chat(self, name: str, digest: str, deadline: float) -> bool:
        """Whether a model answers in words; an embedding model does not."""
        key = digest or name
        if key not in self._chats:
            if time.monotonic() > deadline:
                return False
            try:
                abilities = self.client.json("/api/show", {"model": name}, timeout=ASK_TIMEOUT_S).get("capabilities")
                self._chats[key] = "completion" in abilities if abilities else "embed" not in name
            except OLLAMA_FAULTS:
                return False
        return self._chats[key]

    def models(self, default=None) -> list[dict]:
        """Every model, in the order of the comparison. `default` is the server's own planner."""
        installed = self.installed()
        names = [PREFIX + name for name in (*LOCAL_MODELS, *sorted(set(installed or ()) - set(LOCAL_MODELS)))]
        ids = [*MODELS, *names]
        own = getattr(default, "model", None)
        if own and own not in ids:
            ids.append(own)
        rows = []
        for model in ids:
            reason = self._reason(model, installed, default)
            rows.append({"id": model, "local": is_local(model), "available": reason is None, "reason": reason})
        return rows

    @staticmethod
    def _reason(model: str, installed: dict[str, str] | None, default) -> str | None:
        if is_local(model):
            if installed is None:
                return NOT_RUNNING
            return None if model.removeprefix(PREFIX) in installed else NOT_DOWNLOADED
        has_client = default is not None and not is_local(getattr(default, "model", None))
        return None if has_client or api_key() else NO_KEY

    def require_local(self, model: str) -> str:
        """The digest of a local model that can be used now. ValueError says why it cannot."""
        installed = self.installed(fresh=True)
        reason = self._reason(model, installed, None)
        if reason is not None:
            raise ValueError(HOW_TO_FIX[reason].format(name=model.removeprefix(PREFIX)))
        return installed[model.removeprefix(PREFIX)]
