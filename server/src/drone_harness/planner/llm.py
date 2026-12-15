"""LLM planning and plan review over an OpenAI-compatible API (DeepSeek by default)."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from importlib.resources import files
import json
import os
import re
import time
from typing import Literal

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAIError

from drone_harness.flight.dsl import Envelope, skills_for_prompt

DEFAULT_MODEL = "deepseek-flash"
DEFAULT_BASE_URL = "https://api.deepseek.com"
PLACEHOLDER_KEY = "your_deepseek_api_key_here"
OPENAI_THINKING_MODELS = ("gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano")
PROVIDER_MODEL_CHOICES: dict[str, tuple[tuple[str, str], ...]] = {
    "deepseek": (
        (DEFAULT_MODEL, "DeepSeek V4.1 Flash"),
        ("deepseek-v4-pro", "DeepSeek V4 Pro"),
    ),
}
ThinkingEffort = Literal["low", "high", "max"]
THINKING_EFFORTS = ("low", "high", "max")
_THINKING_BUDGETS = {"low": 2048, "high": 8192, "max": 16384}
_THINKING_TIMEOUTS = {"high": 120, "max": 180}


def api_key() -> str | None:
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    return key if key and key != PLACEHOLDER_KEY else None


def _prompt(name: str, envelope: Envelope) -> str:
    text = files("drone_harness.planner").joinpath(f"prompts/{name}.txt").read_text(encoding="utf-8")
    values = {"skills": skills_for_prompt(), "min_height": envelope.min_height_m,
              "max_height": envelope.max_height_m, "max_radius": envelope.max_radius_m,
              "max_hover": int(envelope.max_hover_s)}
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


@dataclass
class LLMCall:
    purpose: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass
class Draft:
    kind: str                 # "plan" or "question"
    text: str                 # DSL, or the question for the operator
    call: LLMCall | None = None
    options: list[str] = field(default_factory=list)  # suggested answers to a question


@dataclass
class Review:
    requires_clarification: bool = False
    clarification_question: str = ""
    plan_issues: list[str] = field(default_factory=list)
    safety_risks: list[str] = field(default_factory=list)
    revised_dsl: str = ""
    summary: str = ""
    call: LLMCall | None = None

    def to_dict(self) -> dict:
        return {"requires_clarification": self.requires_clarification,
                "clarification_question": self.clarification_question,
                "plan_issues": self.plan_issues, "safety_risks": self.safety_risks,
                "revised_dsl": self.revised_dsl, "summary": self.summary}


_QUESTION = re.compile(r"""^l\(\s*(['"])(.*)\1\s*\)\s*;?$""", re.S)


MAX_OPTIONS = 4
OPTION_LENGTH = 60


def _question(text: str) -> Draft:
    """A question, with the suggested answers the planner put after its pipes: `How high?|1 m|2 m`."""
    question, *rest = (part.strip() for part in text.split("|"))
    options = [option[:OPTION_LENGTH].rstrip() for option in rest if option]
    return Draft("question", question, options=options[:MAX_OPTIONS])


def parse_draft(raw: str) -> Draft:
    """Normalise a planner reply to one DSL line or one question."""
    text = raw.strip().strip("`").strip()
    text = re.sub(r"^(?:dsl|text)\s*\n", "", text, flags=re.I)
    lines = [line.strip().strip("`") for line in text.splitlines() if line.strip().strip("`")]
    line = lines[0] if lines else ""
    if line.lower().startswith("advice:"):
        return _question(line.split(":", 1)[1].strip())
    question = _QUESTION.match(line)
    if question:
        return _question(question.group(2).strip())
    return Draft("plan", line)


TITLE_LENGTH = 48


def clean_title(raw: str) -> str:
    """A model's mission name as one tidy line: no quotes, markdown, or trailing punctuation."""
    line = next((part for part in raw.strip().splitlines() if part.strip()), "")
    line = re.sub(r"^(?:title|name)\s*:\s*", "", line.strip(), flags=re.I)
    line = " ".join(line.strip(" \t`*_\"'“”‘’").split()).rstrip(".!?:;,")
    return line[:TITLE_LENGTH].rstrip()


def _context(state: dict, history: list[dict]) -> str:
    return (f"Current state:\n{json.dumps(state, indent=1)}\n\n"
            f"Conversation history (oldest first):\n{json.dumps(history[-12:], indent=1)}")


class LLMError(RuntimeError):
    """The model returned no usable answer (for example, it ran out of tokens)."""


def _provider_error(error: OpenAIError) -> str:
    if isinstance(error, APITimeoutError):
        return "The model provider timed out."
    if isinstance(error, APIConnectionError):
        return "Could not reach the model provider. Check the base URL and network connection."
    if isinstance(error, APIStatusError):
        messages = {
            400: "The provider rejected the request. Check that the model supports Chat Completions.",
            401: "The provider rejected the API key.",
            402: "The provider reported insufficient balance.",
            403: "The API key does not have access to this model.",
            404: "The provider did not find the model or Chat Completions endpoint.",
            429: "The provider reported a rate or quota limit.",
        }
        return messages.get(error.status_code, f"The model provider returned HTTP {error.status_code}.")
    return "The model provider returned an invalid response."


def _env_flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in ("1", "true", "yes", "on")


def supports_thinking(provider: str, model: str) -> bool:
    return provider == "deepseek" or (
        provider == "openai" and re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model) in OPENAI_THINKING_MODELS
    )


def available_model_choices(provider: str, active_model: str) -> tuple[tuple[str, str], ...]:
    """Models offered for the active provider connection, always including the configured model."""
    choices = list(PROVIDER_MODEL_CHOICES.get(provider, ()))
    if active_model and not any(model_id == active_model for model_id, _ in choices):
        choices.append((active_model, active_model))
    return tuple(choices)


_LEADING_THINK_BLOCK = re.compile(r"^<think\s*>.*?</think\s*>\s*", re.IGNORECASE | re.DOTALL)
_THINK_TAG = re.compile(r"</?think\b", re.IGNORECASE)


class Planner:
    def __init__(self, client, *, model: str | None = None, envelope: Envelope | None = None,
                 thinking: bool | None = None, provider: str = "deepseek"):
        self.client = client
        self.provider = provider
        self.model = model or os.getenv("DRONE_HARNESS_MODEL") or DEFAULT_MODEL
        self.envelope = envelope or Envelope()
        # DeepSeek models think by default; reasoning tokens count against max_tokens and
        # can use the whole budget before any answer is written. Off unless asked for.
        self.thinking = _env_flag("DRONE_HARNESS_THINKING") if thinking is None else thinking
        self.thinking_effort: ThinkingEffort = "low"

    @property
    def supports_thinking(self) -> bool:
        return supports_thinking(self.provider, self.model)

    def for_run(self, *, model: str | None = None, thinking: bool | ThinkingEffort | None = None) -> Planner:
        """This planner for one run's model and response mode, sharing its configured client."""
        planner = self
        if model is not None and model != self.model:
            if not any(choice_id == model for choice_id, _ in available_model_choices(self.provider, self.model)):
                raise ValueError(f"Model {model!r} is not available for the active provider.")
            planner = copy.copy(self)
            planner.model = model
        if thinking is not None:
            return planner.with_thinking(thinking)
        if planner.thinking and not planner.supports_thinking:
            return planner.with_thinking(False)
        return planner

    def with_thinking(self, thinking: bool | ThinkingEffort) -> Planner:
        """This planner in another response mode, sharing its client. For one run's request."""
        enabled = thinking is not False
        effort = thinking if isinstance(thinking, str) else "low"
        if enabled and not self.supports_thinking:
            raise ValueError("Thinking is unavailable for this model. Choose Instant.")
        if enabled == self.thinking and effort == self.thinking_effort:
            return self
        planner = copy.copy(self)
        planner.thinking = enabled
        planner.thinking_effort = effort
        return planner

    def _complete(self, purpose: str, messages: list[dict], *, max_tokens: int, **extra) -> tuple[str, LLMCall]:
        started = time.monotonic()
        supports_reasoning = self.supports_thinking
        thinking = self.thinking and purpose != "title" and supports_reasoning
        if thinking:
            effort = self.thinking_effort
            max_tokens = max(max_tokens * 8, _THINKING_BUDGETS[effort])
            extra["reasoning_effort"] = "xhigh" if self.provider == "openai" and effort == "max" else effort
            if effort in _THINKING_TIMEOUTS:
                extra["timeout"] = _THINKING_TIMEOUTS[effort]
        if self.provider == "deepseek":
            extra["extra_body"] = {"thinking": {"type": "enabled" if thinking else "disabled"}}
            if not thinking:
                extra["temperature"] = 0
        if self.provider == "openai":
            if not thinking and supports_reasoning:
                extra["reasoning_effort"] = "none"
            extra["max_completion_tokens"] = max_tokens
        else:
            extra["max_tokens"] = max_tokens
        try:
            response = self.client.chat.completions.create(model=self.model, messages=messages, **extra)
        except OpenAIError as exc:
            # Provider error bodies can echo credentials. Reports and connection tests use safe summaries.
            raise LLMError(_provider_error(exc)) from None
        usage = getattr(response, "usage", None)
        call = LLMCall(purpose, getattr(response, "model", None) or self.model,
                       int((time.monotonic() - started) * 1000),
                       getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))
        if not getattr(response, "choices", None):
            raise LLMError("The provider did not return a chat completion.")
        choice = response.choices[0]
        reason = getattr(choice, "finish_reason", None)
        if reason == "length":
            raise LLMError(f"The {purpose} reply was cut off at {max_tokens} tokens before it finished.")
        if reason not in (None, "stop"):
            raise LLMError(f"The provider did not finish the {purpose} reply.")
        # Provider reasoning fields are intentionally ignored. Some compatible servers put
        # reasoning in a leading <think> block. An incomplete or ambiguous block is unusable.
        content = getattr(choice.message, "content", None)
        content = _LEADING_THINK_BLOCK.sub("", content.strip(), count=1) if isinstance(content, str) else ""
        if _THINK_TAG.search(content):
            raise LLMError(f"The provider did not separate reasoning from the final {purpose} reply.")
        if not content:
            raise LLMError(f"The {purpose} reply was empty.")
        return content, call

    def test_connection(self) -> int:
        _, call = self._complete("connection test", [{"role": "user", "content": "Reply with OK."}], max_tokens=128)
        return call.latency_ms

    def plan(self, task: str, state: dict, history: list[dict], feedback: str | None = None) -> Draft:
        user = f"{_context(state, history)}\n\nOperator request:\n{task}"
        if feedback:
            user += f"\n\nYour previous plan was rejected: {feedback}\nReturn a corrected plan or a question."
        raw, call = self._complete("plan", [{"role": "system", "content": _prompt("planner", self.envelope)},
                                            {"role": "user", "content": user}], max_tokens=400)
        draft = parse_draft(raw)
        draft.call = call
        return draft

    def title(self, request: str) -> str:
        """A short name for a mission, from its first request (for the list of saved missions)."""
        raw, _ = self._complete("title", [{"role": "system", "content": _prompt("title", self.envelope)},
                                          {"role": "user", "content": f"Request: {request}"}], max_tokens=24)
        name = clean_title(raw)
        if not name:
            raise LLMError("The title reply was empty")
        return name

    def review(self, task: str, dsl: str, state: dict, history: list[dict]) -> Review:
        user = f"{_context(state, history)}\n\nOperator request:\n{task}\n\nPlan to review:\n{dsl}"
        # Compatible servers may support chat completions without the JSON-mode extension.
        extra = {} if self.provider == "compatible" else {"response_format": {"type": "json_object"}}
        raw, call = self._complete("review", [{"role": "system", "content": _prompt("review", self.envelope)},
                                              {"role": "user", "content": user}],
                                   max_tokens=600, **extra)
        try:
            data = json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
        except ValueError:
            return Review(summary="The review reply was not valid JSON; the plan was kept.", call=call)
        as_list = lambda v: [str(x) for x in v] if isinstance(v, list) else []
        revised = str(data.get("revised_dsl") or "").strip() if data.get("suggested_revision_needed") else ""
        return Review(requires_clarification=bool(data.get("requires_clarification")),
                      clarification_question=str(data.get("clarification_question") or "").strip(),
                      plan_issues=as_list(data.get("plan_issues")), safety_risks=as_list(data.get("safety_risks")),
                      revised_dsl=revised if revised != dsl else "", summary=str(data.get("summary") or ""),
                      call=call)
