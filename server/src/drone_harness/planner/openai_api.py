"""Any service with an OpenAI-compatible API, behind the same calls the planner makes to DeepSeek.

These services agree on the basics and differ in the details: which settings a model takes, and how its
thinking is set. A request the service refuses because of one setting is sent again without it, and
a thinking level a model turns out not to have is not offered again.
"""
from __future__ import annotations

from collections.abc import Callable
import re
from types import SimpleNamespace

from openai import APIStatusError, OpenAI

from .thinking import UNKNOWN, after_refusal, nearest_level

TIMEOUT_S = 60.0
# A model may think without being asked to, and that counts here. Every large service takes this many.
MIN_TOKENS, AUTO_TOKENS = 2048, 16384
LIMITS = ("max_completion_tokens", "max_tokens")


def _without(request: dict, complaint: str) -> dict | None:
    """The request without the setting the service complains about, or None if it is about something else."""
    text, fixed = complaint.lower(), dict(request)
    if "max_completion_tokens" in text and "max_tokens" in fixed:  # OpenAI's newer models renamed it
        fixed["max_completion_tokens"] = fixed.pop("max_tokens")
        return fixed
    for name in (*LIMITS, "temperature"):
        if name in fixed and name in text:
            del fixed[name]
            return fixed
    return None


class OpenAIClient:
    """The part of the OpenAI client the planner uses: `chat.completions.create(...)`. Models are named
    `<prefix><the service's own name>`."""

    def __init__(self, url: str, key: str | None, prefix: str, *, openrouter: bool = False,
                 levels: Callable[[str], list[str]] = lambda model: list(UNKNOWN),
                 learned: Callable[[str, list[str]], None] = lambda model, levels: None):
        """`levels` gives the thinking levels of a model, and `learned` hears when they are others."""
        # A service on this computer often needs no key, but the library insists on one.
        self.client = OpenAI(api_key=key or "none", base_url=url, timeout=TIMEOUT_S, max_retries=1)
        self.prefix, self.openrouter, self.levels, self.learned = prefix, openrouter, levels, learned
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _thinking(self, level: str, levels: list[str]) -> dict:
        """The setting for a thinking level. Nothing is sent to a model that has no choice of one."""
        if level == "auto" or levels == ["instant"]:
            return {}
        if self.openrouter:
            return {"extra_body": {"reasoning": {"enabled": level == "on"} if level in ("instant", "on") else
                                   {"effort": level}}}
        return {"reasoning_effort": {"instant": "none", "on": "medium"}.get(level, level)}

    def _create(self, *, model: str, messages: list[dict], max_tokens: int, temperature: float = 0,
                reasoning_effort: str | None = None, stop: list[str] | None = None, timeout: float = TIMEOUT_S,
                **ignored):  # `extra_body` is DeepSeek's own way to turn thinking off
        had = levels = self.levels(model)
        level = nearest_level(reasoning_effort or "instant", levels)
        # A service that does not list its levels may leave "none" unread, and the model then thinks anyway.
        least = AUTO_TOKENS if level != "instant" or "auto" in levels else MIN_TOKENS
        limit = AUTO_TOKENS if level == "auto" else max(max_tokens, least)
        basics = {"model": model.removeprefix(self.prefix), "messages": messages, "temperature": temperature,
                  "max_tokens": limit, "timeout": timeout}
        refused: set[str] = set()
        blind = None  # a refusal that gave no reason, while the request is tried without a thinking level
        while True:
            thinking = {} if blind else self._thinking(level, levels)
            try:
                response = self.client.chat.completions.create(**basics, **thinking)
                break
            except APIStatusError as exc:
                if blind:
                    raise blind from None  # it was not the level
                if exc.status_code not in (400, 422):
                    raise
                complaint = str(exc)
                fewer = _without(basics, complaint)  # one setting or level fewer each time, so this ends
                if fewer:
                    basics = fewer
                elif not thinking:
                    raise
                elif re.search("reasoning|thinking|effort", complaint, re.I):
                    refused.add(level)
                    levels = after_refusal(refused, levels, complaint)
                    level = nearest_level(reasoning_effort or "instant", levels)
                    if level != "instant":
                        basics.update({name: max(limit, AUTO_TOKENS) for name in LIMITS if name in basics})
                else:
                    blind = exc
        if blind:
            levels = after_refusal({*refused, level}, levels, "")
        if levels != had:
            self.learned(model, levels)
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
