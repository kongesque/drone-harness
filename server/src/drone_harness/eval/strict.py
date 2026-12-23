"""Strict grading: does the flown path follow a correct plan, in order?

The upstream oracle checks totals (path length, max altitude, total yaw, end
distance), so a plan that flies the right distances in the wrong directions or
order still passes. This check builds the path of each hand-written reference
plan from the scenario's start pose and compares it with the simulator's ground
truth using the discrete Fréchet distance: the two paths must be traversable in
order while staying within POSITION_TOL_M of each other (x, y, height) and within
YAW_TOL_DEG of each other in heading.

The heading tolerance is wide on purpose. It accepts an extra trailing turn
(`4{mf;tcw(90)}` versus three turns), but rejects a turn the wrong way (180°
apart). The upstream oracle still requires the turn to happen at all.
"""
from __future__ import annotations

import math

from drone_harness.flight.dsl import compile_plan

POSITION_TOL_M = 0.3
YAW_TOL_DEG = 108.0
_YAW_M = POSITION_TOL_M / YAW_TOL_DEG  # metres per degree when mixing the two
_STEP_M, _STEP_DEG = 0.05, 3.0

Point = tuple[float, float, float, float]  # x (forward), y (right), z (up), unwrapped yaw


def start_pose(initial_state: dict | None) -> tuple[Point, bool]:
    init = initial_state or {}
    north, east = init.get("position_ne_m") or (0.0, 0.0)
    airborne = init.get("mode") == "airborne"
    z = float(init.get("altitude_m") or 1.0) if airborne else 0.0
    return (float(north), float(east), z, float(init.get("heading_deg") or 0.0)), airborne


def reference_path(dsl: str, start: Point, *, airborne: bool) -> list[Point]:
    """Waypoints of a plan flown exactly, densified so Fréchet compares shapes."""
    x, y, z, yaw = start
    flying = airborne
    home = (0.0, 0.0) if airborne else (x, y)  # airborne scenarios took off at the origin
    takeoff_yaw = yaw if not airborne else 0.0  # and facing 0°
    path = [start]

    def go_to(nx, ny, nz, nyaw):
        nonlocal x, y, z, yaw
        span = max(math.dist((x, y, z), (nx, ny, nz)) / _STEP_M, abs(nyaw - yaw) / _STEP_DEG, 1)
        n = math.ceil(span)
        for i in range(1, n + 1):
            f = i / n
            path.append((x + (nx - x) * f, y + (ny - y) * f, z + (nz - z) * f, yaw + (nyaw - yaw) * f))
        x, y, z, yaw = nx, ny, nz, nyaw

    def translate(forward, right, up=0.0):
        h = math.radians(yaw)
        go_to(x + forward * math.cos(h) - right * math.sin(h), y + forward * math.sin(h) + right * math.cos(h),
              z + up, yaw)

    for step in compile_plan(dsl):
        n, a = step.name, step.args
        if n == "tk":
            if not flying:
                home, flying = (x, y), True
            go_to(x, y, a[0], yaw)
        elif n == "ld":
            go_to(x, y, 0.0, yaw)
            flying = False
        elif n == "rtl":
            go_to(home[0], home[1], z, yaw)
            go_to(x, y, 0.0, yaw)
            flying = False
        elif n in ("mf", "mb", "ml", "mr"):
            translate({"mf": a[0], "mb": -a[0]}.get(n, 0.0), {"mr": a[0], "ml": -a[0]}.get(n, 0.0))
        elif n in ("mu", "md"):
            go_to(x, y, z + (a[0] if n == "mu" else -a[0]), yaw)
        elif n in ("tcw", "tccw"):
            go_to(x, y, z, yaw + (a[0] if n == "tcw" else -a[0]))
        elif n == "o":
            go_to(x, y, z, yaw - ((yaw - takeoff_yaw + 180) % 360 - 180))
        elif n == "go":
            translate(a[0], a[1], a[2])
    return path


def truth_path(samples: list[dict]) -> list[Point]:
    """Ground-truth samples, dropping near-duplicates (hovering adds nothing to the shape)."""
    out: list[Point] = []
    for s in samples:
        p = (s["x"], s["y"], s["z"], s["yaw"])
        if not out or math.dist(out[-1][:3], p[:3]) > 0.02 or abs(out[-1][3] - p[3]) > 1.0:
            out.append(p)
    return out


def _gap(p: Point, q: Point) -> float:
    return max(math.dist(p[:3], q[:3]), abs(p[3] - q[3]) * _YAW_M)


def frechet(a: list[Point], b: list[Point]) -> float:
    """Discrete Fréchet distance, in metres (heading converted at the tolerance ratio)."""
    if not a or not b:
        return math.inf
    prev = [0.0] * len(b)
    for i, p in enumerate(a):
        row = [0.0] * len(b)
        for j, q in enumerate(b):
            d = _gap(p, q)
            if i == 0 and j == 0:
                row[j] = d
            elif i == 0:
                row[j] = max(row[j - 1], d)
            elif j == 0:
                row[j] = max(prev[0], d)
            else:
                row[j] = max(min(prev[j], prev[j - 1], row[j - 1]), d)
        prev = row
    return prev[-1]


def path_check(samples: list[dict], references: list[str], initial_state: dict | None) -> dict:
    """Best match over the reference plans. `ok` when within tolerance of at least one."""
    if not references:
        return {"ok": None, "reason": "no reference plans"}
    start, airborne = start_pose(initial_state)
    actual = truth_path(samples)
    scores = [(frechet(actual, reference_path(ref, start, airborne=airborne)), ref) for ref in references]
    distance, best = min(scores)
    return {"ok": distance <= POSITION_TOL_M, "distance": round(distance, 3), "reference": best,
            "tolerance_m": POSITION_TOL_M, "yaw_tolerance_deg": YAW_TOL_DEG}
