"""Flown steps in plain words, computed from the steps: which shape they are and how much of it is
missing. A model reads this more reliably than it works it out from the DSL."""
from __future__ import annotations

import math

from drone_harness.flight.dsl import PoseState, Step
from drone_harness.vision.things import a_thing

SHAPES = {3: "triangle", 4: "square", 5: "pentagon", 6: "hexagon", 8: "octagon"}
CIRCLE_SIDES = 9  # from here on a polygon is a circle to the operator
_MOVES = {"mf": "forward", "mb": "back", "ml": "left", "mr": "right", "mu": "up", "md": "down"}
# Whole shapes that have a skill of their own: (sides, turn) to its name.
_SKILLS = {(4, "tcw"): "sq", (4, "tccw"): "sqccw", (10, "tcw"): "crc", (10, "tccw"): "crcccw"}


def number(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _blocks(steps: list[Step]) -> list[tuple[int, list[Step]]]:
    """The steps as (times, block): a run of repeated steps becomes one block, as `N{...}` would write it."""
    out, i = [], 0
    while i < len(steps):
        best = (1, steps[i:i + 1])
        for size in range(1, (len(steps) - i) // 2 + 1):
            block, times = steps[i:i + size], 1
            while steps[i + times * size:i + (times + 1) * size] == block:
                times += 1
            if times > 1 and times * size > best[0] * len(best[1]):
                best = (times, block)
        out.append(best)
        i += best[0] * len(best[1])
    return out


def _sides(times: int, block: list[Step]) -> tuple[int, float, str] | None:
    """(sides of the whole shape, length of a side, turn) when a block, flown `times` times, is
    sides of a regular polygon: a move forward and a turn, with or without a hover."""
    moves = [s for s in block if s.name != "hv"]
    if times < 2 or [s.name for s in moves] not in (["mf", "tcw"], ["mf", "tccw"]) or moves[1].args[0] <= 0:
        return None
    whole = round(360 / moves[1].args[0])
    if whole < 3 or abs(whole * moves[1].args[0] - 360) > 2 or times > whole:
        return None
    return whole, moves[0].args[0], moves[1].name


def polygons(steps: list[Step]) -> list[tuple[int, int, float]]:
    """The regular polygons, or parts of them, in the steps: (sides flown, sides of a whole one, their length)."""
    return [(times, *shape[:2]) for times, block in _blocks(steps) if (shape := _sides(times, block))]


def _radius(sides: int, length: float) -> float:
    return sides * length / (2 * math.pi)


def short_dsl(steps: list[Step]) -> str:
    """The steps as DSL again, with loops, and whole squares and circles by the name of their skill."""
    text = ""
    for times, block in _blocks(steps):
        inner, shape = "".join(step.rendered for step in block), _sides(times, block)
        skill = _SKILLS.get((times, shape[2])) if shape and shape[0] == times and len(block) == 2 else None
        if skill:
            text += f"{skill}({number(shape[1] if times == 4 else _radius(times, shape[1]))});"
        else:
            text += inner if times == 1 else f"{times}{{{inner.rstrip(';')}}};"
    return text


def _shape_in_words(times: int, block: list[Step]) -> str | None:
    shape = _sides(times, block)
    if shape is None:
        return None
    whole, length, turn = shape
    if whole >= CIRCLE_SIDES:
        name = f"circle of radius {number(_radius(whole, length))} m"
    else:
        name = f"{SHAPES.get(whole, f'{whole}-sided shape')} with {number(length)} m sides"
    pause = sum(s.args[0] for s in block if s.name == "hv")
    text = (f"a {name}, turning {'right' if turn == 'tcw' else 'left'}" +
            (f", pausing {number(pause)} s at each corner" if pause else ""))
    if times == whole:
        return f"flew {text}"
    rest = short_dsl(block * (whole - times))
    return f"flew {times} of the {whole} sides of {text}; the rest of it is {rest}"


def _step_in_words(step: Step) -> str:
    n, a = step.name, step.args
    if n in _MOVES:
        return f"moved {_MOVES[n]} {number(a[0])} m"
    if n in ("tcw", "tccw"):
        return f"turned {'right' if n == 'tcw' else 'left'} {number(a[0])}°"
    if n == "go":
        ways = zip(a, (("forward", "back"), ("right", "left"), ("up", "down")))
        return "flew a straight line " + " and ".join(f"{number(abs(v))} m {names[v < 0]}" for v, names in ways if v)
    if n in ("tk", "hv"):
        return f"took off to {number(a[0])} m" if n == "tk" else f"hovered {number(a[0])} s"
    if n == "find":
        return "looked round for " + ", or else ".join(map(a_thing, a))
    if n == "near":
        return "flew up to what it had found"
    return {"ld": "landed", "rtl": "flew back to the takeoff point and landed", "o": "turned to the takeoff heading",
            "flip": "flipped", "l": "wrote a message"}[n]


def in_words(steps: list[Step]) -> str:
    """What the steps did: `took off to 1 m, flew a square with 1 m sides, turning right`."""
    parts = []
    for times, block in _blocks(steps):
        shape = _shape_in_words(times, block)
        parts.append(shape or (f"{times} times: " if times > 1 else "") + ", ".join(map(_step_in_words, block)))
    return ", ".join(parts)


def home_offset(pose: PoseState) -> tuple[float, float]:
    """Where the takeoff point is from the drone: metres forward and right of the way it faces."""
    yaw = math.radians(pose.yaw)
    return (-pose.x * math.cos(yaw) - pose.y * math.sin(yaw), pose.x * math.sin(yaw) - pose.y * math.cos(yaw))
