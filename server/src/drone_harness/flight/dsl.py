"""Drone Harness flight-plan DSL for the RoboMaster TT.

A plan is one line of `;`-separated commands, for example `tk(1);4{mf(1);tcw(90)};ld;`.
Units are metres, degrees, and seconds. Loops are `N{...}`; high-level skills such
as `sq` expand to low-level steps before anything flies. The upstream DSL's
variables and conditionals are not supported (their conditions were `eval`ed).

`compile_plan` returns flat steps; `check_plan` dry-runs them against the flight
envelope so an unsafe or impossible plan is rejected before takeoff.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import re

from drone_harness.drone.driver import MAX_MOVE_M, MIN_MOVE_M


class PlanError(ValueError):
    """The plan cannot be parsed, or it leaves the allowed flight envelope."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    args: tuple[tuple[str, type, str], ...] = ()   # (name, type, units)
    expand: object = None                          # callable -> DSL text, for high-level skills
    expansion_note: str = ""

    @property
    def high_level(self) -> bool:
        return self.expand is not None


def _polygon(radius: float, sides: int, turn: str) -> str:
    sides = int(sides)
    if sides < 3:
        raise PlanError("A circle needs at least 3 segments")
    return f"{sides}{{mf({2 * math.pi * radius / sides:.3f});{turn}({360 / sides:.3f})}};"


_M = ("distance", float, "metres")
SKILLS: dict[str, Skill] = {s.name: s for s in [
    Skill("tk", "Take off, then climb or descend to the given height", (("height", float, "metres"),)),
    Skill("ld", "Land and stop the motors"),
    Skill("rtl", "Fly back to the takeoff point (dead-reckoned) and land"),
    Skill("mf", "Move forward", (_M,)),
    Skill("mb", "Move backward", (_M,)),
    Skill("ml", "Move left", (_M,)),
    Skill("mr", "Move right", (_M,)),
    Skill("mu", "Ascend", (_M,)),
    Skill("md", "Descend", (_M,)),
    Skill("tcw", "Turn clockwise", (("angle", float, "degrees"),)),
    Skill("tccw", "Turn counter-clockwise", (("angle", float, "degrees"),)),
    Skill("o", "Turn to face the takeoff heading"),
    Skill("hv", "Hover in place", (("time", float, "seconds"),)),
    Skill("go", "Fly a straight line relative to the current position and heading",
          (("forward", float, "metres"), ("right", float, "metres"), ("up", float, "metres"))),
    Skill("flip", "Flip in a direction: f, b, l, or r (needs >50% battery)", (("direction", str, "f|b|l|r"),)),
    Skill("l", "Log a message to the operator", (("message", str, "text"),)),
    Skill("sq", "Fly a square clockwise", (("side", float, "metres"),),
          lambda side: f"4{{mf({side});tcw(90)}};", "4{mf(side);tcw(90)};"),
    Skill("sqccw", "Fly a square counter-clockwise", (("side", float, "metres"),),
          lambda side: f"4{{mf({side});tccw(90)}};", "4{mf(side);tccw(90)};"),
    Skill("crc", "Fly a circle clockwise (10-sided polygon)", (("radius", float, "metres"),),
          lambda r: _polygon(r, 10, "tcw"), "10{mf(2*pi*radius/10);tcw(36)};"),
    Skill("crcccw", "Fly a circle counter-clockwise (10-sided polygon)", (("radius", float, "metres"),),
          lambda r: _polygon(r, 10, "tccw"), "10{mf(2*pi*radius/10);tccw(36)};"),
    Skill("circlen", "Fly a clockwise circle with N segments",
          (("radius", float, "metres"), ("segments", int, "count")),
          lambda r, n: _polygon(r, n, "tcw"), "N{mf(2*pi*radius/N);tcw(360/N)};"),
]}

MAX_STEPS = 200


@dataclass(frozen=True)
class Step:
    name: str
    args: tuple = ()

    @property
    def rendered(self) -> str:
        if not self.args:
            return f"{self.name};"
        if self.name == "l":
            return f"l({self.args[0]!r});"
        return f"{self.name}({','.join(_fmt(a) for a in self.args)});"


def _fmt(value) -> str:
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    return str(value)


def _split_top_level(code: str) -> list[str]:
    """Split on `;` outside quotes, parentheses, and braces; keep `N{...}` blocks whole."""
    parts, depth, quote, current = [], 0, None, []
    i = 0
    while i < len(code):
        ch = code[i]
        current.append(ch)
        if quote:
            if ch == "\\" and i + 1 < len(code):
                current.append(code[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
            if depth < 0:
                raise PlanError("Unbalanced brackets")
            if depth == 0 and ch == "}":
                parts.append("".join(current))
                current = []
        elif ch == ";" and depth == 0:
            current.pop()
            parts.append("".join(current))
            current = []
        i += 1
    if quote or depth:
        raise PlanError("Unclosed quote or bracket")
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


_CALL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?$", re.S)
_LOOP = re.compile(r"^(\d+)\s*\{(.*)\}$", re.S)


def _parse_args(skill: Skill, raw: str | None) -> tuple:
    if skill.name == "l":
        text = (raw or "").strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
            text = text[1:-1]
        return (text,)
    values = [a.strip() for a in raw.split(",")] if raw and raw.strip() else []
    if skill.name == "tk" and not values:
        values = ["1"]  # bare `tk` takes off to 1 m
    if len(values) != len(skill.args):
        raise PlanError(f"{skill.name} expects {len(skill.args)} argument(s), got {len(values)}")
    parsed = []
    for value, (name, kind, _) in zip(values, skill.args):
        try:
            parsed.append(kind(value.strip("'\"")) if kind is str else kind(float(value)))
        except (ValueError, OverflowError):
            raise PlanError(f"{skill.name}: {name} must be a {kind.__name__}, got {value!r}") from None
        if kind is float and not math.isfinite(parsed[-1]):
            raise PlanError(f"{skill.name}: {name} must be finite")
    return tuple(parsed)


def compile_plan(code: str) -> list[Step]:
    """Parse DSL text into low-level steps. Moves longer than 5 m are split for the TT."""
    steps: list[Step] = []

    def emit(step: Step):
        if len(steps) >= MAX_STEPS:
            raise PlanError(f"Plan expands to more than {MAX_STEPS} steps")
        steps.append(step)

    def walk(text: str, depth: int):
        if depth > 8:
            raise PlanError("Loops are nested too deeply")
        for statement in _split_top_level(text):
            loop = _LOOP.match(statement)
            if loop:
                count = int(loop.group(1))
                if not 1 <= count <= 50:
                    raise PlanError("Loop counts must be 1–50")
                for _ in range(count):
                    flown = len(steps)
                    walk(loop.group(2), depth + 1)
                    if len(steps) == flown:  # nested ones would also go round for ever
                        raise PlanError("A loop has no commands in it")
                continue
            if statement.startswith(("?", "->")) or re.match(r"^_?\w+\s*=", statement):
                raise PlanError(f"Conditionals and variables are not supported: {statement}")
            call = _CALL.match(statement)
            if not call:
                raise PlanError(f"Cannot parse {statement!r}")
            name, raw = call.group(1), call.group(2)
            skill = SKILLS.get(name)
            if skill is None:
                raise PlanError(f"Unknown command: {name}")
            args = _parse_args(skill, raw)
            if skill.high_level:
                walk(skill.expand(*args), depth + 1)
            elif name in ("mf", "mb", "ml", "mr", "mu", "md") and args[0] > MAX_MOVE_M:
                pieces = math.ceil(args[0] / MAX_MOVE_M)
                for _ in range(pieces):
                    emit(Step(name, (args[0] / pieces,)))
            else:
                emit(Step(name, args))

    walk(code.strip(), 0)
    if not steps:
        raise PlanError("The plan is empty")
    return steps


@dataclass
class Envelope:
    """Flight limits checked before a plan is flown, and the settings the drone flies with."""
    max_height_m: float = 2.5
    min_height_m: float = 0.3
    max_radius_m: float = 5.0
    max_hover_s: float = 60.0
    min_battery_pct: int = 20     # takeoff is refused below this
    allow_flips: bool = False     # plans with a flip are refused unless this is on
    speed_cm_s: int = 50          # the SDK `speed` for moves
    land_battery_pct: int = 10    # in flight, the drone lands at this battery or below
    approve_plans: bool = True    # on the drone, each plan waits for the operator; off flies checked plans at once
    mission_pads: bool = False    # measure horizontal moves with mission pads (drone/pads.py) and correct them once
    pad_gap_m: float = 0.8        # between the facing edges of neighbouring pads, as laid out with a tape


@dataclass
class PoseState:
    flying: bool = False
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    yaw: float = 0.0  # degrees clockwise from the takeoff heading


@dataclass
class PlanCheck:
    final: PoseState     # in the frame of the latest takeoff, as the drone counts
    path: list[tuple[float, float, float]] = field(default_factory=list)  # in the frame the plan starts in


def check_plan(steps: list[Step], start: PoseState, envelope: Envelope) -> PlanCheck:
    """Dry-run the steps from `start`; raise PlanError at the first violation."""
    s = PoseState(**vars(start))
    path, landed = [(s.x, s.y, s.z)], False
    # Every takeoff starts a new frame, in the drone and so here: this is where the latest one is in the
    # frame the plan starts in, as (x, y, yaw). The flight area holds in both.
    base = (0.0, 0.0, 0.0)

    def fail(index: int, step: Step, message: str):
        raise PlanError(f"Step {index} {step.rendered} {message}")

    def translate(forward: float, right: float):
        yaw = math.radians(s.yaw)
        s.x += forward * math.cos(yaw) - right * math.sin(yaw)
        s.y += forward * math.sin(yaw) + right * math.cos(yaw)

    def from_start() -> tuple[float, float]:
        yaw = math.radians(base[2])
        return base[0] + s.x * math.cos(yaw) - s.y * math.sin(yaw), base[1] + s.x * math.sin(yaw) + s.y * math.cos(yaw)

    for i, step in enumerate(steps, start=1):
        n, a = step.name, step.args
        if n in ("l",):
            continue
        if n == "tk":
            if not envelope.min_height_m <= a[0] <= envelope.max_height_m:
                fail(i, step, f"needs a height between {envelope.min_height_m} and {envelope.max_height_m} m")
            if not s.flying:
                if landed:
                    base = (*from_start(), base[2] + s.yaw)
                s.x = s.y = s.yaw = 0.0
            s.flying, s.z = True, a[0]
        elif not s.flying:
            fail(i, step, "needs the drone to be flying; " + ("the plan has landed before it: land once, at the very end"
                                                              if landed else "take off first with tk(height)"))
        elif n == "ld":
            s.flying, s.z, landed = False, 0.0, True
        elif n == "rtl":
            s.x = s.y = 0.0
            s.flying, s.z, landed = False, 0.0, True
        elif n in ("mf", "mb", "ml", "mr", "mu", "md"):
            if not MIN_MOVE_M <= a[0] <= MAX_MOVE_M:
                fail(i, step, f"moves must be {MIN_MOVE_M}–{MAX_MOVE_M} m on the TT")
            if n in ("mu", "md"):
                s.z += a[0] if n == "mu" else -a[0]
            else:
                translate({"mf": a[0], "mb": -a[0]}.get(n, 0.0), {"mr": a[0], "ml": -a[0]}.get(n, 0.0))
        elif n in ("tcw", "tccw"):
            if not 1 <= abs(a[0]) <= 360:
                fail(i, step, "turns must be 1–360°")
            s.yaw = (s.yaw + (a[0] if n == "tcw" else -a[0]) + 180) % 360 - 180
        elif n == "o":
            s.yaw = 0.0
        elif n == "hv":
            if not 0 < a[0] <= envelope.max_hover_s:
                fail(i, step, f"hover time must be 0–{envelope.max_hover_s:.0f} s")
        elif n == "go":
            if not all(abs(v) <= MAX_MOVE_M for v in a) or all(abs(v) <= MIN_MOVE_M for v in a):
                fail(i, step, "needs each axis within ±5 m and one axis beyond ±0.2 m")
            translate(a[0], a[1])
            s.z += a[2]
        elif n == "flip":
            if not envelope.allow_flips:
                fail(i, step, "is not allowed: flips are turned off in Settings, Safety")
            if a[0] not in ("f", "b", "l", "r"):
                fail(i, step, "direction must be f, b, l, or r")
        if s.flying:
            if s.z > envelope.max_height_m + 1e-6:
                fail(i, step, f"would climb to {s.z:.2f} m, above the {envelope.max_height_m} m limit")
            if s.z < envelope.min_height_m - 1e-6:
                fail(i, step, f"would descend to {s.z:.2f} m; use ld to land")
            far = max(math.hypot(s.x, s.y), math.hypot(*from_start()))
            if far > envelope.max_radius_m + 1e-6:
                fail(i, step, f"would fly {far:.2f} m from takeoff, beyond the {envelope.max_radius_m} m limit")
        path.append((*from_start(), s.z))
    return PlanCheck(final=s, path=path)


def check_draft(steps: list[Step], flying: bool, request: str = ""):
    """PlanError for what `check_plan` lets pass but nobody can have asked for: a takeoff in the air, which is
    flown as a change of height (`tk(1)` at 1.8 m would descend), and a question between commands, which is
    flown as a message that nobody can answer (unless its words are in the `request`: a message to log)."""
    for i, step in enumerate(steps, start=1):
        if step.name == "tk" and flying:
            raise PlanError(f"Step {i} {step.rendered} takes off, but the drone is already flying; "
                            "leave it out, or change the height with mu or md")
        asks = step.name == "l" and (
            "|" in step.args[0] or step.args[0].rstrip().endswith("?") and step.args[0].lower() not in request.lower())
        if asks and len(steps) > 1:
            raise PlanError(f"Step {i} asks a question, but the other steps would fly before it is answered; "
                            "the plan is either commands or one question")
        flying = step.name not in ("ld", "rtl") and (flying or step.name == "tk")


def skills_for_prompt(expansions: bool = True) -> str:
    """The skills, a line each; `expansions` adds the loops that sq, crc and the like stand for."""
    lines = []
    for skill in SKILLS.values():
        args = ", ".join(f"{name} ({units})" for name, _, units in skill.args)
        call = f"{skill.name}({args})" if args else skill.name
        extra = f" Expands to {skill.expansion_note}" if expansions and skill.expansion_note else ""
        lines.append(f"- `{call}`: {skill.description}.{extra}")
    return "\n".join(lines)
