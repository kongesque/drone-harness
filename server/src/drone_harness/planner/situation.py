"""The drone's state and the earlier commands in plain words, for the planner.

Small models misread the raw state and history: they take off again in the air, or lose track of which
command came when. Here code works it out instead: how many commands ago each one was, what its plan
flew, which shape is unfinished, where the takeoff point is.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from drone_harness.flight.describe import home_offset, in_words, number, short_dsl
from drone_harness.flight.dsl import SKILLS, PlanError, PoseState, Step, compile_plan

_STATEMENT = (r"(?:\d+\s*\{(?:[^{}]|\{[^{}]*\})*\}|(?<!\w)(?:" + "|".join(sorted(SKILLS, key=len, reverse=True)) +
              r")\([^()]*\)|(?<!\w)(?:ld|rtl|tk|o)(?!\w)|(?<!\w)near(?=\s*;))")
_PLAN = re.compile(rf"{_STATEMENT}(?:[\s;]*{_STATEMENT})*\s*;?")
_ASKED = re.compile(r"""^\s*l\(\s*(['"])(.*)\1\s*\)\s*;?\s*$""", re.S)
_LABEL = re.compile(r"^\s*[A-Z][A-Za-z ]{0,30}:\s*")          # "User: ", "Previous successful plan: "
_EMPTY_LABEL = re.compile(r"\s*\b[A-Z][A-Za-z ]{0,30}:[\s.;]*$")  # what is left of "Plan: tk(1);" without the plan
_RESULT = re.compile(r"^\s*Executed:(.*?)(?:Outcome:\s*(\w+).*)?$", re.S | re.I)  # as FlightSession writes it
_ENDS = {"cancelled": "it was cancelled", "failed": "it failed", "rejected": "it was refused"}
SHOWN = 12           # the most earlier commands the planner is told of
AT_HOME_M = 0.15     # nearer than this counts as over the takeoff point
SAME_HEADING_DEG = 3


@dataclass
class Command:
    """An earlier command: what the operator said, if known, and what was flown for it, if known."""
    words: str = ""
    steps: list[Step] | None = None
    note: str = ""       # how it ended, when it did not go as planned
    asked: str = ""      # the planner's question about it that is not answered yet
    ended: bool = False


def _split(text: str) -> tuple[list[Step] | None, str]:
    """The plan in a line of history, if it has one, and the words around it."""
    for match in sorted(_PLAN.finditer(text), key=lambda m: len(m.group()), reverse=True):
        try:
            steps = compile_plan(match.group())
        except PlanError:
            continue
        return steps, f"{text[:match.start()]} {text[match.end():]}"
    return None, text


def _flown(text: str) -> list[Step] | None:
    """The steps in what follows `Executed:`, or None for nothing."""
    try:
        return compile_plan(text.strip(" ."))
    except PlanError:
        return _split(text)[0]


def earlier_commands(history: list[dict]) -> list[Command]:
    """The commands in a conversation history, oldest first. A plan or a result that follows the
    operator's words belongs to them; so do a question about them and its answer. The operator's own
    entries (role `user`) are taken as they are; a line of any other may have a label and hold a plan."""
    commands: list[Command] = []
    for entry in history:
        text, last = str(entry.get("content") or ""), commands[-1] if commands else None
        own = entry.get("role") == "user"  # words, whatever they look like
        question, result = (None, None) if own else (_ASKED.match(text), _RESULT.match(text))
        if question:
            if last:
                last.asked = question.group(2).split("|")[0].strip()
            continue
        if result:
            if last is None or last.ended:
                commands.append(last := Command())
            last.steps, last.ended, last.asked = _flown(result.group(1)), True, ""
            why = _ENDS.get((result.group(2) or "").lower())
            if why:
                last.note = f"then {why}" if last.steps else f"nothing was flown: {why}"
            continue
        steps, words = None, text.strip()
        if not own:
            steps, words = _split(text)
            words = _EMPTY_LABEL.sub("", _LABEL.sub("", words)).strip(" .;()\n")
        if last and last.asked:
            last.words += f' (you asked "{last.asked}", the answer was "{words}")'
            last.asked = ""
        elif last and steps and not words and last.steps is None and not last.ended:
            last.steps = steps
        else:
            commands.append(Command(words, steps))
    return commands


def _where(state: dict) -> str:
    if not state.get("flying"):
        return "The drone is on the ground, so the plan starts with tk: tk(1) if the request gives no takeoff height."
    height, heading = state.get("height_m") or 0.0, state.get("heading_deg_from_takeoff") or 0
    at = state.get("position_m_from_takeoff") or {}
    text = f"The drone is flying at {number(height)} m, so the plan must not use tk."
    if abs(heading) <= SAME_HEADING_DEG:
        text += " It faces the takeoff heading"
    else:
        text += f" It is turned {abs(heading)}° {'right' if heading > 0 else 'left'} of the takeoff heading"
    forward, right = (0.0 if abs(v) < AT_HOME_M else v for v in
                      home_offset(PoseState(True, at.get("forward", 0.0), at.get("right", 0.0), height, heading)))
    ahead = f" The last find found: {state['found']}. near; flies up to it." if state.get("found") else ""
    if not forward and not right:
        return f"{text} and is over the takeoff point.{ahead}"
    ways = [f"{number(abs(v))} m {names[v < 0]}"
            for v, names in ((forward, ("ahead", "behind")), (right, ("to its right", "to its left"))) if v]
    return f"{text} and the takeoff point is {' and '.join(ways)}.{ahead}"


def situation(task: str, state: dict, history: list[dict]) -> str:
    """What the planner needs to know for the operator's request, in words."""
    commands = earlier_commands(history)
    request = task
    if commands and commands[-1].asked:  # the request answers a question about the command before it
        open_ = commands.pop()
        request = f'{open_.words}\nYou asked: "{open_.asked}" The operator answered: {task}'
    lines = [f"State: {_where(state)}"]
    commands = commands[-SHOWN:]
    if commands:
        lines.append("Earlier commands, oldest first:")
    for ago, command in zip(range(len(commands), 0, -1), commands):
        line = f"- {ago} commands ago:" if ago > 1 else "- 1 command ago (the previous command):"
        if command.words:
            line += f' "{command.words}"'
        if command.steps:
            line += f" {short_dsl(command.steps)} ({in_words(command.steps)})"
        lines.append(line + (f" ({command.note})" if command.note else ""))
    return "\n".join([*lines, f"Request: {request}"])
