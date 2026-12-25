"""LLM planning and replanning: DeepSeek by default, or a local model through Ollama."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from importlib.resources import files
import json
import os
import re
import time
from typing import TYPE_CHECKING

from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, compile_plan, skills_for_prompt
from drone_harness.planner.ollama import OllamaClient, is_local
from drone_harness.planner.situation import situation

if TYPE_CHECKING:
    from drone_harness.planner.providers import Providers

DEFAULT_MODEL = "deepseek-flash"
DEFAULT_BASE_URL = "https://api.deepseek.com"
PLACEHOLDER_KEY = "your_deepseek_api_key_here"
# "instant" turns reasoning off, "auto" leaves it to the model, and "on" is for a model with no finer choice.
# The others are the usual reasoning_effort levels. Which ones a model takes, its provider says (providers.py).
EFFORTS = ("instant", "auto", "on", "low", "medium", "high", "max")
# Reasoning tokens count against max_tokens, and their number swings widely: even "low" used
# 1,800 to 8,500 on hard requests. A tight limit returns no answer at all, so this one only stops
# a runaway (it is DeepSeek's own default for thinking). The time limit bounds the wait.
THINKING_MAX_TOKENS = 65536
# About twice the slowest reply measured on hard requests: low 30 s, high 63 s, max 110 s.
# The client retries once, so a dead request can take twice this to fail. Land and Hold do not wait.
THINKING_TIMEOUT_S = {"low": 60, "medium": 120, "high": 120, "on": 120, "auto": 120, "max": 180}


def api_key() -> str | None:
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    return key if key and key != PLACEHOLDER_KEY else None


def create_client(*, timeout: float = 60.0, key: str | None = None, url: str | None = None):
    """DeepSeek's client, for the key and address in .env unless others are given."""
    from openai import OpenAI

    key = key or api_key()
    if not key:
        raise ValueError("Set DEEPSEEK_API_KEY in server/.env to plan from natural language.")
    return OpenAI(api_key=key, base_url=url or os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL,
                  timeout=timeout, max_retries=1)


def create_planner(envelope: Envelope | None = None, *, model: str | None = None) -> Planner | None:
    """The planner for one `model` (else DRONE_HARNESS_MODEL, else DeepSeek), set up by .env alone: for the
    evaluation and scripts. The flight server's comes from Settings (Providers.planner). `ollama/<name>` is
    a local model and needs no API key; DeepSeek without a key gives None."""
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
        # An answer the flight area has no room for is not offered.
        plan = re.sub(r"\|(\d+(?:\.\d+)?) m(?=[|\"])", lambda m: m[0] if float(m[1]) <= envelope.max_radius_m else "",
                      example["plan"])
        state = {"flying": pose.flying, "height_m": pose.z, "heading_deg_from_takeoff": pose.yaw,
                 "position_m_from_takeoff": {"forward": pose.x, "right": pose.y}}
        history = [{"role": "assistant", "content": plan} for plan in example.get("flown", [])]
        turns += [{"role": "user", "content": situation(example["request"], state, history)},
                  {"role": "assistant", "content": f"Parts: {example['parts']}\nPlan: {plan}"}]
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


_QUESTION = re.compile(r"""^l\(\s*(['"])(.*)\1\s*\)\s*;?$""", re.S)


MAX_OPTIONS = 4
OPTION_LENGTH = 60


def _question(text: str) -> Draft:
    """A question, with the suggested answers the planner put after its pipes: `How high?|1 m|2 m`."""
    question, *rest = (part.strip() for part in text.split("|"))
    options = [option[:OPTION_LENGTH].rstrip() for option in rest if option]
    return Draft("question", question, options=options[:MAX_OPTIONS])


def _is_dsl(text: str) -> bool:
    try:
        compile_plan(text)
    except PlanError:
        return False
    return not _QUESTION.match(text)


def parse_draft(raw: str) -> Draft:
    """Normalise a planner reply to one DSL line or one question."""
    text = raw.strip().strip("`").strip()
    text = re.sub(r"^(?:dsl|text)\s*\n", "", text, flags=re.I)
    lines = [line.strip().strip("`") for line in text.splitlines() if line.strip().strip("`")]
    line = lines[0] if lines else ""
    for more in lines[1:]:  # a plan written one command a line
        if not _is_dsl(line) or not _is_dsl(more):
            break
        line = f"{line.rstrip(';')};{more}"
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
                 thinking: bool | None = None, providers: Providers | None = None):
        self.client = client
        self.providers = providers  # where its other models come from; None: it has only this one
        self.model = model or os.getenv("DRONE_HARNESS_MODEL") or DEFAULT_MODEL
        self.envelope = envelope or Envelope()
        # DeepSeek models think by default; reasoning tokens count against max_tokens and
        # can use the whole budget before any answer is written. Off unless asked for.
        thinking = _env_flag("DRONE_HARNESS_THINKING") if thinking is None else thinking
        self.effort = "high" if thinking else "instant"  # high is DeepSeek's own default
        self.wanted = self.effort   # the level asked for; `effort` is the nearest one the model has
        self.plain = False

    def offers(self, model: str) -> bool:
        return model == self.model or self.providers is not None and model in self.providers.offered()

    def with_model(self, model: str) -> Planner:
        """This planner on another model, for one run. ValueError if that model is not offered."""
        if model == self.model:
            return self
        if self.providers is None:
            raise ValueError(f"Model {model!r} is not available.")
        planner = copy.copy(self)
        planner.model, planner.client = model, self.providers.client(model)
        return planner.with_effort(self.wanted)

    def with_envelope(self, envelope: Envelope) -> Planner:
        """This planner told of other flight limits, sharing its client."""
        planner = copy.copy(self)
        planner.envelope = envelope
        return planner

    def with_effort(self, effort: str) -> Planner:
        """This planner at another thinking level, or the nearest one its model has, sharing its client.
        For one run."""
        if effort not in EFFORTS:
            raise ValueError(f"Unknown thinking level {effort!r}.")
        wanted = effort
        if self.providers is not None:
            from drone_harness.planner.providers import nearest_level

            effort = nearest_level(effort, self.providers.levels(self.model))
        if (effort, wanted) == (self.effort, self.wanted):
            return self
        planner = copy.copy(self)
        planner.effort, planner.wanted = effort, wanted
        return planner

    def as_plain(self) -> Planner:
        """This planner as a plain LLM, the evaluation's baseline: a basic prompt with the raw state and
        history, answered with the plan alone. For one try only: it takes no refused or doubted plan."""
        planner = copy.copy(self)
        planner.plain = True
        return planner

    def _complete(self, purpose: str, messages: list[dict], *, max_tokens: int, **extra) -> tuple[str, LLMCall]:
        started = time.monotonic()
        if self.effort != "instant" and purpose != "title":  # a mission name needs no reasoning
            max_tokens = THINKING_MAX_TOKENS
            if self.effort != "auto":  # whose client looks for it in the answer alone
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
                           (" (cut off at its length limit)" if reason == "length" else f" (finish reason: {reason})"))
        return content, call

    def plan(self, task: str, state: dict, history: list[dict], refused: tuple[str, str] | None = None,
             doubted: tuple[str, str] | None = None) -> Draft:
        """Plan the request from the situation in words. The reply first works out the parts of the request,
        then writes the plan. `refused` is the last plan and why the drone cannot fly it, `doubted` the last
        plan and why it may not be the one asked for."""
        if self.plain:
            if refused or doubted:
                raise ValueError("The plain planner has one try.")
            user = f"{_context(state, history)}\n\nOperator request:\n{task}"
            raw, call = self._complete("plan", [{"role": "system", "content": _prompt("plain.txt", self.envelope)},
                                                {"role": "user", "content": user}], max_tokens=400)
            draft = parse_draft(raw)
            draft.call = call
            return draft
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
        system = _prompt("recover.txt", self.envelope) + (_prompt("blocked.txt", self.envelope) if "way_ahead" in report else "")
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
