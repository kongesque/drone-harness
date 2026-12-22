"""Ground-truth telemetry and the upstream Talk-to-Fly requirements oracle.

Metrics match upstream `eval/objective.py`: path length and end distance in the
horizontal plane from the episode's start, maximum altitude, total absolute yaw
change, and time spent at ground speed <= 0.30 m/s. Times are simulated seconds.

Hover time deliberately differs from upstream, which counted any time at ground
speed <= 0.30 m/s (turning in place and climbing included). Here hover is time
the drone actually holds position: airborne, while the plan executes, below
0.30 m/s horizontally, 0.15 m/s vertically, and 10 deg/s in yaw, in stretches of
at least 1 s. Shorter stops are command-to-command overhead (about 0.5 s each at
the default 10x simulator speed), not hovering. `hover_low_speed_s` keeps the
upstream measure for reference.
"""
from __future__ import annotations

import math
import re
import threading
import time

LOW_SPEED_MPS = 0.30
HOVER_VERTICAL_MPS = 0.15
HOVER_YAW_DEG_S = 10.0
MIN_HOVER_STRETCH_S = 1.0


def compute_metrics(s: list[dict]) -> dict:
    """Path, altitude, yaw, end distance, and hover measures from ground-truth samples."""
    if not s:
        return {}
    path = yaw = upstream_hover = hover = stretch = 0.0
    prev_low = False
    for a, b in zip(s, s[1:]):
        step = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
        path += step
        turn = abs(b["yaw"] - a["yaw"])  # simulator yaw is unwrapped
        yaw += turn
        dt = max(0.0, b["t"] - a["t"])
        airborne = (a["flying"] and b["flying"] and min(a["z"], b["z"]) > 0.2
                    and a.get("active", True) and b.get("active", True))
        low = airborne and dt > 0 and step / dt <= LOW_SPEED_MPS
        if low and prev_low:
            upstream_hover += dt
        prev_low = low
        still = low and abs(b["z"] - a["z"]) / dt <= HOVER_VERTICAL_MPS and turn / dt <= HOVER_YAW_DEG_S
        if still:
            stretch += dt
        else:
            hover += stretch if stretch >= MIN_HOVER_STRETCH_S else 0.0
            stretch = 0.0
    hover += stretch if stretch >= MIN_HOVER_STRETCH_S else 0.0
    alts = [p["z"] for p in s]
    return {"path_length_m": round(path, 3),
            "end_distance_m": round(math.hypot(s[-1]["x"] - s[0]["x"], s[-1]["y"] - s[0]["y"]), 3),
            "max_alt_m": round(max(alts), 3), "min_alt_m": round(min(alts), 3),
            "alt_range_m": round(max(alts) - min(alts), 3), "yaw_total_abs_deg": round(yaw, 1),
            "hover_s": round(hover, 2), "hover_low_speed_s": round(upstream_hover, 2),
            "duration_s": s[-1]["t"], "num_samples": len(s)}


class TruthRecorder:
    """Sample `SimTello.truth()` in the background, in simulated time."""

    def __init__(self, sim, *, time_scale: float, interval_s: float = 0.1, active=lambda: True):
        self.sim = sim
        self.active = active  # True while the plan is executing
        self.time_scale = time_scale or 1.0
        self.interval = interval_s * self.time_scale  # real seconds between samples
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="truth-recorder", daemon=True)

    def __enter__(self):
        self._t0 = time.perf_counter()
        self._sample()
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join(timeout=2)
        self._sample()

    def _sample(self):
        truth = self.sim.truth()
        self.samples.append({"t": round((time.perf_counter() - self._t0) / self.time_scale, 3),
                             "x": round(truth["x"], 4), "y": round(truth["y"], 4), "z": round(truth["z"], 4),
                             "yaw": round(truth["yaw"], 2), "flying": truth["flying"],
                             "active": bool(self.active())})

    def _run(self):
        while not self._stop.wait(self.interval):
            self._sample()

    def metrics(self) -> dict:
        return compute_metrics(self.samples)


def plan_skills(dsl: str | None) -> set[str]:
    """Command names used in a plan, ignoring quoted log text."""
    if not dsl:
        return set()
    code = re.sub(r"(['\"]).*?\1", "", dsl)
    return set(re.findall(r"([A-Za-z_]\w*)\s*(?=\(|;|$)", code))


def grade(oracle: dict, metrics: dict, dsl: str | None) -> tuple[bool, dict]:
    """Apply an upstream `requirements` oracle. Returns (passed, checks)."""
    m = metrics or {}
    checks: dict[str, dict] = {}

    def check(name, target, observed, ok):
        checks[name] = {"target": target, "observed": observed, "ok": bool(ok)}

    if "min_alt_m" in oracle:
        check("min_alt_m", oracle["min_alt_m"], m.get("max_alt_m"), (m.get("max_alt_m") or 0) >= oracle["min_alt_m"])
    if "max_alt_m" in oracle:
        check("max_alt_m", oracle["max_alt_m"], m.get("max_alt_m"), (m.get("max_alt_m") or 0) <= oracle["max_alt_m"])
    if "max_alt_range_m" in oracle:
        check("max_alt_range_m", oracle["max_alt_range_m"], m.get("alt_range_m"),
              m.get("alt_range_m") is not None and m["alt_range_m"] <= oracle["max_alt_range_m"])
    if "min_path_m" in oracle:
        check("min_path_m", oracle["min_path_m"], m.get("path_length_m"), (m.get("path_length_m") or 0) >= oracle["min_path_m"])
    if "min_yaw_abs_deg" in oracle:
        check("min_yaw_abs_deg", oracle["min_yaw_abs_deg"], m.get("yaw_total_abs_deg"),
              (m.get("yaw_total_abs_deg") or 0) >= oracle["min_yaw_abs_deg"])
    if "min_hover_s" in oracle:
        check("min_hover_s", oracle["min_hover_s"], m.get("hover_s"), (m.get("hover_s") or 0) >= oracle["min_hover_s"])
    if "min_end_dist_m" in oracle:
        check("min_end_dist_m", oracle["min_end_dist_m"], m.get("end_distance_m"),
              m.get("end_distance_m") is not None and m["end_distance_m"] >= oracle["min_end_dist_m"])
    if "max_end_dist_m" in oracle:
        check("max_end_dist_m", oracle["max_end_dist_m"], m.get("end_distance_m"),
              m.get("end_distance_m") is not None and m["end_distance_m"] <= oracle["max_end_dist_m"])
    used = plan_skills(dsl)
    for skill in oracle.get("require_skills") or []:
        check(f"requires_{skill}", True, skill in used, skill in used)
    for skill in oracle.get("forbid_skills") or []:
        check(f"forbids_{skill}", False, skill in used, skill not in used)
    return (bool(checks) and all(c["ok"] for c in checks.values())), checks
