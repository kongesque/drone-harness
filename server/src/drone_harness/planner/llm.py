"""LLM planning and plan review: DeepSeek by default, or a local model through Ollama."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from importlib.resources import files
import json
import os
import re
import time

from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, compile_plan, skills_for_prompt
from drone_harness.planner.ollama import OllamaClient, is_local
from drone_harness.planner.situation import situation

DEFAULT_MODEL = "deepseek-flash"
DEFAULT_BASE_URL = "https://api.deepseek.com"
MODELS = (DEFAULT_MODEL, "deepseek-v4-pro")  # what a request may ask for
PLACEHOLDER_KEY = "your_deepseek_api_key_here"
# "instant" turns reasoning off; the others are DeepSeek's reasoning_effort levels.
EFFORTS = ("instant", "low", "high", "max")
# Reasoning tokens count against max_tokens, and their number swings widely: even "low" used
# 1,800 to 8,500 on hard requests. A tight limit returns no answer at all, so this one only stops
# a runaway (it is DeepSeek's own default for thinking). The time limit bounds the wait.
THINKING_MAX_TOKENS = 65536
# About twice the slowest reply measured on hard requests: low 30 s, high 63 s, max 110 s.
# The client retries once, so a dead request can take twice this to fail. Land and Hold do not wait.
THINKING_TIMEOUT_S = {"low": 60, "high": 120, "max": 180}


def api_key() -> str | None:
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    return key if key and key != PLACEHOLDER_KEY else None


def create_client(*, timeout: float = 60.0):
    from openai import OpenAI

    key = api_key()
    if not key:
        raise ValueError("Set DEEPSEEK_API_KEY in server/.env to plan from natural language.")
    return OpenAI(api_key=key, base_url=os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL,
                  timeout=timeout, max_retries=1)


def create_planner(envelope: Envelope | None = None, *, model: str | None = None) -> Planner | None:
    """The planner for `model` (else DRONE_HARNESS_MODEL, else DeepSeek). `ollama/<name>` is a local
    model and needs no API key; DeepSeek without a key gives None."""
    model = model or os.getenv("DRONE_HARNESS_MODEL") or DEFAULT_MODEL
    if is_local(model):
        return Planner(OllamaClient(), model=model, envelope=envelope)
    return Planner(create_client(), model=model, envelope=envelope) if api_key() else None


def _prompt(name: str, envelope: Envelope, short: bool = False) -> str:
    """A prompt file with the skills and limits filled in. `short` leaves out what `sq`, `crc` and the like
    expand to, which small models copy instead of the skill, and writes 5 m, not 5.0 m."""
    text = files("drone_harness.planner").joinpath("prompts", name).read_text(encoding="utf-8")
    offered = [f"{d:g} m" for d in (0.5, 1, 2, 3, 5) if d <= envelope.max_radius_m][-3:]
    values = {"skills": skills_for_prompt(expansions=not short), "min_height": envelope.min_height_m,
              "max_height": envelope.max_height_m, "max_radius": envelope.max_radius_m,
              "distances": "|".join(offered),  # answers that fit in the flight area
              "max_hover": int(envelope.max_hover_s),
              "flips": ("Flips need more than 50% battery." if envelope.allow_flips else
                        "Flips are turned off in Settings: never plan `flip`. If one is requested, ask instead.")}
    for key, value in values.items():
        text = text.replace("{" + key + "}", f"{value:g}" if short and isinstance(value, float) else str(value))
    return text


def _examples(envelope: Envelope) -> list[dict]:
    """Solved requests as earlier turns of the chat, each asked just as a real one is: a small model
    copies the form of an answer more surely than it follows a description of it. An example the
    flight limits now refuse is left out."""
    turns = []
    for example in json.loads(_prompt("examples.json", envelope, short=True)):
        height, (forward, right) = example.get("height_m"), example.get("position_m", (0.0, 0.0))
        pose = PoseState(height is not None, forward, right, height or 0.0, example.get("heading_deg", 0))
        try:
            if parse_draft(example["plan"]).kind == "plan":
                check_plan(compile_plan(example["plan"]), pose, envelope)
        except PlanError:
            continue
        state = {"flying": pose.flying, "height_m": pose.z, "heading_deg_from_takeoff": pose.yaw,
                 "position_m_from_takeoff": {"forward": pose.x, "right": pose.y}}
        history = [{"role": "assistant", "content": plan} for plan in example.get("flown", [])]
        turns += [{"role": "user", "content": situation(example["request"], state, history)},
                  {"role": "assistant", "content": f"Parts: {example['parts']}\nPlan: {example['plan']}"}]
    return turns


@dataclass
class LLMCall:
    purpose: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cut_off: bool = False     # the reply ran into its length limit, so its end is missing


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
    valid: bool = True        # False when the reply could not be read, so the plan was kept unreviewed


_QUESTION = re.compile(r"""^l\(\s*(['"])(.*)\1\s*\)\s*;?$""", re.S)


MAX_OPTIONS = 4
OPTION_LENGTH = 60


def _question(text: str) -> Draft:
    """A question, with the suggested answers the planner put after its pipes: `How high?|1 m|2 m`."""
    question, *rest = (part.strip() for part in text.split("|"))
    options = [option[:OPTION_LENGTH].rstrip() for option in rest if option]
    return Draft("question", question, options=options[:MAX_OPTIONS])


def _json_object(raw: str) -> dict | None:
    """The JSON object in a reply, also when a model wraps it in a code fence or a sentence."""
    start, end = raw.find("{"), raw.rfind("}")
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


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


_PLAN_LABEL = re.compile(r"Plan:|(?im:^\W*plan\W*:)")


def parse_worked(raw: str) -> Draft:
    """The plan or question in a reply that works out the parts first: what follows `Plan:`. A model that
    leaves that line out has written the plan last, or only the parts, each ending in its command."""
    if _PLAN_LABEL.search(raw):
        return parse_draft(_PLAN_LABEL.split(raw)[-1].strip(" *"))
    draft = parse_draft("\n".join([line for line in raw.splitlines() if line.strip(" `")][-1:]))
    if draft.kind == "plan" and (draft.text.startswith("Parts:") or " | " in draft.text):
        return parse_draft("".join(part.rsplit(": ", 1)[-1].strip(" ;") + ";" for part in draft.text.split(" | ")))
    return draft


TITLE_LENGTH = 48
HISTORY_ENTRIES = 12      # as much of the conversation as a recovery is shown


def clean_title(raw: str) -> str:
    """A model's mission name as one tidy line: no quotes, markdown, or trailing punctuation."""
    line = next((part for part in raw.strip().splitlines() if part.strip()), "")
    line = re.sub(r"^(?:title|name)\s*:\s*", "", line.strip(), flags=re.I)
    line = " ".join(line.strip(" \t`*_\"'“”‘’").split()).rstrip(".!?:;,")
    return line[:TITLE_LENGTH].rstrip()


def _context(state: dict, history: list[dict]) -> str:
    return (f"Current state:\n{json.dumps(state, indent=1)}\n\n"
            f"Conversation history (oldest first):\n{json.dumps(history[-HISTORY_ENTRIES:], indent=1)}")


REFUSED = ("If the mistake is yours, write the parts and the plan again, corrected. If it is what the operator asked "
           "for, do not fly less than that: ask instead, with answers that can be flown.")

# Only the plan line: the parts were worked out already, and writing them again takes most of a reply's time.
DOUBTED = ("If that is a mistake, correct the plan. If the plan is what the operator asked for, keep it. Write only the "
           "line `Plan:`.")


class LLMError(RuntimeError):
    """The model returned no usable answer (for example, it ran out of tokens)."""


def _env_flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in ("1", "true", "yes", "on")


class Planner:
    def __init__(self, client, *, model: str | None = None, envelope: Envelope | None = None,
                 thinking: bool | None = None):
        self.client = client
        self.model = model or os.getenv("DRONE_HARNESS_MODEL") or DEFAULT_MODEL
        self.envelope = envelope or Envelope()
        # DeepSeek models think by default; reasoning tokens count against max_tokens and
        # can use the whole budget before any answer is written. Off unless asked for.
        thinking = _env_flag("DRONE_HARNESS_THINKING") if thinking is None else thinking
        self.effort = "high" if thinking else "instant"  # high is DeepSeek's own default

    def with_model(self, model: str) -> Planner:
        """This planner on another model, sharing its client. For one run."""
        if model == self.model:
            return self
        if model not in MODELS:
            raise ValueError(f"Model {model!r} is not available.")
        planner = copy.copy(self)
        planner.model = model
        return planner

    def with_envelope(self, envelope: Envelope) -> Planner:
        """This planner told of other flight limits, sharing its client."""
        planner = copy.copy(self)
        planner.envelope = envelope
        return planner

    def with_effort(self, effort: str) -> Planner:
        """This planner at another thinking level, sharing its client. For one run."""
        if effort not in EFFORTS:
            raise ValueError(f"Unknown thinking level {effort!r}.")
        if effort == self.effort:
            return self
        planner = copy.copy(self)
        planner.effort = effort
        return planner

    def _complete(self, purpose: str, messages: list[dict], *, max_tokens: int, **extra) -> tuple[str, LLMCall]:
        started = time.monotonic()
        if self.effort != "instant" and purpose != "title":  # a mission name needs no reasoning
            max_tokens = THINKING_MAX_TOKENS
            extra.pop("stop", None)  # the reasoning may contain it
            extra["reasoning_effort"] = self.effort
            extra["timeout"] = THINKING_TIMEOUT_S[self.effort]
        else:
            extra["extra_body"] = {"thinking": {"type": "disabled"}}
        response = self.client.chat.completions.create(model=self.model, messages=messages, temperature=0,
                                                       max_tokens=max_tokens, **extra)
        usage = getattr(response, "usage", None)
        call = LLMCall(purpose, getattr(response, "model", None) or self.model,
                       int((time.monotonic() - started) * 1000),
                       getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))
        choice = response.choices[0]
        content, reason = (choice.message.content or "").strip(), getattr(choice, "finish_reason", None)
        call.cut_off = reason == "length"
        if not content:
            raise LLMError(f"The {purpose} reply was empty" +
                           (f" (cut off at {max_tokens} tokens)" if reason == "length" else f" (finish reason: {reason})"))
        return content, call

    def plan(self, task: str, state: dict, history: list[dict], refused: tuple[str, str] | None = None,
             doubted: tuple[str, str] | None = None) -> Draft:
        """Plan the request from the situation in words. The reply first works out the parts of the request,
        then writes the plan. `refused` is the last plan and why the drone cannot fly it, `doubted` the last
        plan and why it may not be the one asked for."""
        messages = [{"role": "system", "content": _prompt("planner.txt", self.envelope, short=True)},
                    *_examples(self.envelope),
                    {"role": "user", "content": situation(task, state, history)}]
        if refused:
            messages += [{"role": "assistant", "content": f"Plan: {refused[0]}"},
                         {"role": "user", "content": f"That plan is refused: {refused[1]}\n{REFUSED}"}]
        elif doubted:
            messages += [{"role": "assistant", "content": f"Plan: {doubted[0]}"},
                         {"role": "user", "content": f"Compare that plan with the request: {doubted[1]}.\n{DOUBTED}"}]
        # The plan is the last line, so the reply ends there; small models would go on. A request of many
        # parts needs a longer reply: about 25 tokens a part, which takes some four words to ask for.
        raw, call = self._complete("plan", messages, max_tokens=max(400, 10 * len(task.split())), stop=[";\n"])
        draft = parse_worked(raw)
        draft.call = call
        return draft

    def recover(self, task: str, state: dict, history: list[dict], report: dict, feedback: str | None = None) -> Draft:
        """A plan that finishes `task` from the state a failed step left the drone in. `report` is what
        the harness knows of the failure (see FlightSession._failure_report)."""
        user = f"{_context(state, history)}\n\nOriginal request:\n{task}\n\nReport:\n{json.dumps(report, indent=1)}"
        if feedback:
            user += f"\n\nYour previous recovery plan was rejected: {feedback}\nReturn a corrected plan, or `ld;`."
        system = _prompt("recover.txt", self.envelope)
        raw, call = self._complete("recover", [{"role": "system", "content": system},
                                               {"role": "user", "content": user}], max_tokens=400)
        draft = parse_draft(raw)
        draft.call = call
        return draft

    def title(self, request: str) -> str:
        """A short name for a mission, from its first request (for the list of saved missions)."""
        raw, _ = self._complete("title", [{"role": "system", "content": _prompt("title.txt", self.envelope)},
                                          {"role": "user", "content": f"Request: {request}"}], max_tokens=24)
        name = clean_title(raw)
        if not name:
            raise LLMError("The title reply was empty")
        return name

    def review(self, task: str, dsl: str, state: dict, history: list[dict], report: dict) -> Review:
        """Review a plan that recovers from the failure in `report`, before it flies."""
        user = (f"{_context(state, history)}\n\nOperator request:\n{task}\n\n"
                f"A step failed in flight. Report:\n{json.dumps(report, indent=1)}\n\n"
                "The plan below recovers from it. It must fly only what the failed step left undone and "
                "then the steps not flown yet, from the current state, or land. Steps already done must "
                f"not be flown again, so do not ask for them.\n\nPlan to review:\n{dsl}")
        raw, call = self._complete("review", [{"role": "system", "content": _prompt("review.txt", self.envelope)},
                                              {"role": "user", "content": user}],
                                   max_tokens=600, response_format={"type": "json_object"})
        data = _json_object(raw)
        if data is None:
            return Review(summary="The review reply was not valid JSON; the plan was kept.", call=call, valid=False)
        as_list = lambda v: [str(x) for x in v] if isinstance(v, list) else []
        revised = str(data.get("revised_dsl") or "").strip() if data.get("suggested_revision_needed") else ""
        return Review(requires_clarification=bool(data.get("requires_clarification")),
                      clarification_question=str(data.get("clarification_question") or "").strip(),
                      plan_issues=as_list(data.get("plan_issues")), safety_risks=as_list(data.get("safety_risks")),
                      revised_dsl=revised if revised != dsl else "", summary=str(data.get("summary") or ""),
                      call=call)
