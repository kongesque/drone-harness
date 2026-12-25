"""Any service with an OpenAI-compatible API, behind the same calls the planner makes to DeepSeek.

These services agree on the basics and differ in the details: which settings a model takes, and how its
thinking is set. A request the service refuses because of one setting is sent again without it.
"""
from __future__ import annotations

from types import SimpleNamespace

from openai import APIStatusError, OpenAI

TIMEOUT_S = 60.0
# A model may think without being asked to, and that counts here. Every large service takes this many.
MIN_TOKENS, AUTO_TOKENS = 2048, 16384


class NoThinkingLevels(RuntimeError):
    """The model does not take the thinking level it was asked for."""


def _without(request: dict, complaint: str) -> dict | None:
    """The request without the setting the service complains about, or None if it is about something else."""
    text, fixed = complaint.lower(), dict(request)
    if "reasoning" in text and "extra_body" in fixed:
        del fixed["extra_body"]
        return fixed
    if "max_completion_tokens" in text and "max_tokens" in fixed:  # OpenAI's newer models renamed it
        fixed["max_completion_tokens"] = fixed.pop("max_tokens")
        return fixed
    for name in ("max_completion_tokens", "max_tokens", "temperature"):
        if name in fixed and name in text:
            del fixed[name]
            return fixed
    return None


class OpenAIClient:
    """The part of the OpenAI client the planner uses: `chat.completions.create(...)`. Models are named
    `<prefix><the service's own name>`."""

    def __init__(self, url: str, key: str | None, prefix: str, *, openrouter: bool = False):
        # A service on this computer often needs no key, but the library insists on one.
        self.client = OpenAI(api_key=key or "none", base_url=url, timeout=TIMEOUT_S, max_retries=1)
        self.prefix, self.openrouter = prefix, openrouter
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _thinking(self, effort: str | None) -> dict:
        """The setting for a thinking level. `effort` is None for off, and "auto" leaves it to the model."""
        if effort == "auto":
            return {}
        if self.openrouter:
            return {"extra_body": {"reasoning": {"enabled": effort is not None} if effort in (None, "on") else
                                   {"effort": effort}}}
        return {"reasoning_effort": effort} if effort else {}

    def _create(self, *, model: str, messages: list[dict], max_tokens: int, temperature: float = 0,
                reasoning_effort: str | None = None, stop: list[str] | None = None, timeout: float = TIMEOUT_S,
                **ignored):  # `extra_body` is DeepSeek's own way to turn thinking off
        limit = min(max_tokens, AUTO_TOKENS) if reasoning_effort == "auto" else max(max_tokens, MIN_TOKENS)
        request = {"model": model.removeprefix(self.prefix), "messages": messages, "temperature": temperature,
                   "max_tokens": limit, "timeout": timeout, **self._thinking(reasoning_effort)}
        while True:
            try:
                response = self.client.chat.completions.create(**request)
                break
            except APIStatusError as exc:
                if exc.status_code not in (400, 422):
                    raise
                if "reasoning" in str(exc).lower() and reasoning_effort not in (None, "auto"):
                    raise NoThinkingLevels(f"{request['model']} does not take the thinking level "
                                           f"{reasoning_effort!r}; choose another one") from exc
                request = _without(request, str(exc))  # one setting fewer each time, so this ends
                if request is None:
                    raise
        if not response.choices:
            raise RuntimeError("the service sent an empty answer")
        choice = response.choices[0]
        # Some local servers leave the thinking in the answer.
        content = (choice.message.content or "").split("</think>")[-1]
        for end in stop or ():  # not sent: many services would also stop at it in the thinking
            content = content.split(end)[0]
        return SimpleNamespace(model=self.prefix + model.removeprefix(self.prefix), usage=response.usage,
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                                                        finish_reason=choice.finish_reason)])
