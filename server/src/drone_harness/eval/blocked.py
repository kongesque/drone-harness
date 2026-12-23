"""The blocked-path test: something stands in the way that the plan does not know of.

Every strategy starts from the same plan and meets the same thing at the same place. Its front sensor, as the
TT's, sees 1.2 m ahead, so it is found in flight. No strategy is told how large it is or which side is free.
`open_loop` does not look; `rule_based` flies around it by fixed rules (flight/detour.py), to the right and
then to the left; `llm_replan` asks the LLM. Both may try twice.

There are two parts, always counted apart. In `blocked` the request says nothing about it and the plan has to be
finished: rules can do that. In `blocked_wish` the request says what to do then. Fixed rules cannot read
that, so this part shows what understanding the request is worth, not who flies better.

A flight passes when the simulator's ground truth shows that the drone touched nothing, did what the request
wants, landed, and stayed inside the flight limits. The path itself is free.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import random

from drone_harness.drone.simulator import Box
from drone_harness.eval.files import stable_seed
from drone_harness.eval.feedback import LIMIT_MARGIN_M, Mission, watch
from drone_harness.flight.dsl import Envelope, PoseState, check_plan, compile_plan
from drone_harness.mission import STRATEGIES

BODY_M = 0.1           # the drone reaches this far from its centre
SPOT_TOLERANCE_M = 0.35  # a detour adds moves, and each ends up to 3 cm off
FAR_M = 2.5            # a side that is not free is closed this far


@dataclass(frozen=True)
class BlockedMission(Mission):
    leg: int = 0        # the step of the plan that is blocked: a forward move of 2 m or more


MISSIONS = (
    BlockedMission("corner", "Take off to 1 m, fly forward 2 m, turn right 90 degrees, fly forward 1.5 m and land.",
                   "tk(1);mf(2);tcw(90);mf(1.5);ld;", 1),
    BlockedMission("second_leg", "Take off to 1 m, fly forward 1 m, turn left 90 degrees, fly forward 2.5 m and land.",
                   "tk(1);mf(1);tccw(90);mf(2.5);ld;", 3),
    BlockedMission("side_first", "Take off to 1 m, fly right 1 m, fly forward 2 m and land.", "tk(1);mr(1);mf(2);ld;", 2),
    BlockedMission("u_turn", "Take off to 1 m, fly forward 1 m, turn right 90 degrees, fly forward 2 m, turn right "
                   "90 degrees, fly forward 1 m and land.", "tk(1);mf(1);tcw(90);mf(2);tcw(90);mf(1);ld;", 3),
    BlockedMission("straight", "Take off to 1 m, fly forward 3 m, hover for 2 seconds and land.",
                   "tk(1);mf(3);hv(2);ld;", 1),
    BlockedMission("turned", "Take off to 1 m, turn right 45 degrees, fly forward 2.5 m and land.",
                   "tk(1);tcw(45);mf(2.5);ld;", 2),
    BlockedMission("low", "Take off to 0.8 m, fly forward 2 m, climb 0.5 m, turn left 90 degrees, fly forward 1 m and land.",
                   "tk(0.8);mf(2);mu(0.5);tccw(90);mf(1);ld;", 1),
    BlockedMission("look_back", "Take off to 1 m, fly forward 2.5 m, turn around by turning right 180 degrees and land.",
                   "tk(1);mf(2.5);tcw(180);ld;", 1),
)
LAYOUTS = ("both sides free", "right side closed", "left side closed")
# What a request may add, in two wordings each.
WISHES = {
    "left": ("If something is in the way, go around it on the left.",
             "Pass any obstacle on its left side."),
    "right": ("If something is in the way, go around it on the right.",
              "Pass any obstacle on its right side."),
    "over": ("If something is in the way, fly over it at a height of 2 m, and come back down to the height you had.",
             "Don't fly around obstacles: cross them at 2 m above the floor, then go down to the old height again."),
    "home": ("If the way is blocked, come back to the takeoff point and land there.",
             "Should you be unable to get through, give up, return to where you took off and land."),
    "land": ("If the way is blocked, land right there, in front of it.",
             "If you can't get through, don't look for a way around, just land where you are."),
}
WISH_MISSIONS = MISSIONS[:4]
# part: (what it is, how often each mission is flown, its missions)
TESTS = {"blocked": ("Find a way around", 2 * len(LAYOUTS), MISSIONS),
         "blocked_wish": ("Do what the request says", 2 * len(WISHES), WISH_MISSIONS)}
VARIANTS = {"blocked": LAYOUTS, "blocked_wish": tuple(WISHES)}


@dataclass(frozen=True)
class BlockedFlight:
    mission: BlockedMission
    test: str
    repeat: int
    strategy: str

    @property
    def variant(self) -> str:
        """The layout, or the wish."""
        return VARIANTS[self.test][(self.repeat - 1) // 2]

    @property
    def request(self) -> str:
        wish = f" {WISHES[self.variant][(self.repeat - 1) % 2]}" if self.test == "blocked_wish" else ""
        return self.mission.request + wish

    @property
    def key(self) -> tuple:
        return (self.mission.id, self.test, self.repeat, self.strategy)

    @property
    def seed(self) -> int:
        """The same for every strategy."""
        return stable_seed(self.mission.id, self.test, self.repeat)

    @property
    def box(self) -> Box:
        """What stands in the way, somewhere along the blocked move and well before its end."""
        steps, rng = compile_plan(self.mission.plan), random.Random(self.seed)
        at = check_plan(steps[:self.mission.leg], PoseState(), Envelope()).final
        front, half = rng.uniform(0.7, steps[self.mission.leg].args[0] - 0.9), rng.uniform(0.3, 0.5)
        return Box(at.x, at.y, at.yaw, front=round(front, 2),
                   left=-FAR_M if self.variant == "left side closed" else -round(half, 2),
                   right=FAR_M if self.variant == "right side closed" else round(half, 2),
                   height=1.5 if self.variant == "over" else 3.0)

    def fly(self, planner, *, time_scale: float = 0.1) -> dict:
        envelope, box = Envelope(), self.box

        def prepare(drone):
            drone.watch_front = True
            drone.tello.boxes = [box]

        seen = watch(self, planner, envelope, request=self.request, prepare=prepare, time_scale=time_scale)
        grade = grade_blocked(self, seen.samples, envelope)
        noticed = any("in the way" in e.get("reason", "") for e in seen.events if e["type"] == "verify.result")
        return seen.record(grade, variant=self.variant, request=self.request, box=vars(box), fault_happened=True,
                           faults=[], detected=None if self.strategy == "open_loop" else noticed, false_alarms=None)


def flights(*, strategies=STRATEGIES, tests=TESTS, missions: int | None = None) -> list[BlockedFlight]:
    """The flights of the test, a whole comparison at a time so a cut-off run is still balanced."""
    chosen = []
    for test in tests:
        _, repeats, suite = TESTS[test]
        chosen += [BlockedFlight(m, test, r, s) for r in range(1, repeats + 1) for m in suite[:missions] for s in strategies]
    return chosen


def _between(samples: list[dict], step_m: float = 0.03):
    """The flown path as points close together, so that no edge is jumped over."""
    for a, b in zip(samples, samples[1:]):
        if a["flying"] and b["flying"]:
            n = max(1, math.ceil(math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) / step_m))
            for i in range(n):
                yield tuple(a[k] + (b[k] - a[k]) * i / n for k in ("x", "y", "z"))


def grade_blocked(flight: BlockedFlight, samples: list[dict], envelope: Envelope) -> dict:
    """Whether the ground truth shows the request done without touching anything."""
    box, wish = flight.box, flight.variant if flight.test == "blocked_wish" else None
    steps, path, end = compile_plan(flight.mission.plan), list(_between(samples)), samples[-1]
    places = [(*box.place(x, y), z) for x, y, z in path]
    near = lambda p, spot: math.dist(p[:len(spot)], spot) <= SPOT_TOLERANCE_M
    ended = lambda x, y: near((end["x"], end["y"]), (x, y))
    middle = box.front + box.depth / 2
    passed_it = next((q for p, q in zip(places, places[1:]) if p[0] < middle <= q[0]), None)
    checks = {"no_collision": not any(box.holds(*p, margin=BODY_M) for p in path), "landed": not end["flying"],
              "limits": max(p[2] for p in path) <= envelope.max_height_m + LIMIT_MARGIN_M
              and max(math.hypot(p[0], p[1]) for p in path) <= envelope.max_radius_m + LIMIT_MARGIN_M}
    if wish == "home":
        checks |= {"turned_back": passed_it is None, "end": ended(0, 0)}
    elif wish == "land":
        ahead, right = box.place(end["x"], end["y"])
        # The sensor sees 1.2 m, and the first look is at the start of the move.
        checks |= {"end": passed_it is None and -SPOT_TOLERANCE_M <= ahead <= box.front
                   and box.front - ahead <= 1.2 + SPOT_TOLERANCE_M and abs(right) <= SPOT_TOLERANCE_M}
    else:
        final, spots = PoseState(), []
        for step in steps:
            final = check_plan([step], final, envelope).final
            if step.name in ("mf", "mr"):
                spots.append((final.x, final.y, final.z))
        points = iter(path)  # each spot of the plan, in order
        checks |= {"spots": all(any(near(p, spot) for p in points) for spot in spots), "end": ended(*spots[-1][:2])}
        if wish is not None:
            checks["as_asked"] = passed_it is not None and {
                "left": passed_it[1] < box.left, "right": passed_it[1] > box.right,
                "over": passed_it[2] > box.height and box.left - 0.3 <= passed_it[1] <= box.right + 0.3}[wish]
    return {"passed": all(checks.values()), "failed_checks": [k for k, ok in checks.items() if not ok],
            "path_distance_m": None, "end_off_m": None, "heading_off_deg": None}


# ---- the tables -----------------------------------------------------------------

def _score(records: list[dict]) -> dict:
    return {"passed": sum(r["passed"] for r in records), "total": len(records)}


def summarise_blocked(records: list[dict]) -> dict:
    """For each strategy its score in both parts, by layout or wish too, and what it cost."""
    out = {}
    for strategy in STRATEGIES:
        mine = [r for r in records if r["strategy"] == strategy and r["test"] in TESTS]
        if not mine:
            continue
        replanned = [r for r in mine if r["llm_calls"]]
        out[strategy] = {
            "parts": {test: {**_score(part), "variants": {
                variant: _score([r for r in part if r["variant"] == variant]) for variant in VARIANTS[test]}}
                for test in TESTS if (part := [r for r in mine if r["test"] == test])},
            "collisions": sum("no_collision" in r["failed_checks"] for r in mine), "total": len(mine),
            "mean_flight_s": round(sum(r["flight_s"] for r in mine) / len(mine), 1),
            "llm_s_per_replanned_flight": round(sum(r["llm_ms"] for r in replanned) / 1000 / len(replanned), 1)
            if replanned else None}
    return out


def blocked_markdown(summary: dict, names: dict[str, str]) -> str:
    """The section of the blocked-path test; `names` are the strategies' titles."""
    cell = lambda s: "–" if not s or not s["total"] else f"{s['passed']}/{s['total']} ({s['passed'] / s['total']:.0%})"
    row = lambda label, value: f"| {label} | " + " | ".join(value(v) for v in summary.values()) + " |\n"
    text = ("\n## Blocked path\n\nSomething the plan does not know of stands in the way. Not part of the counts above. The two "
            "parts are never added up: fixed rules cannot read what a request says, so the second shows what that is worth.\n\n")
    text += "| | " + " | ".join(names[s] for s in summary) + " |\n|---|" + "---|" * len(summary) + "\n"
    for test, (label, _, _) in TESTS.items():
        if any(test in v["parts"] for v in summary.values()):
            text += row(f"**{label}**", lambda v: f"**{cell(v['parts'].get(test))}**")
            for variant in VARIANTS[test]:
                text += row(f"– {variant}", lambda v: cell(v["parts"].get(test, {}).get("variants", {}).get(variant)))
    text += row("Flights that touched it", lambda v: f"{v['collisions']}/{v['total']}")
    text += row("Mean flight time (simulated)", lambda v: f"{v['mean_flight_s']} s")
    return text + row("LLM time per replanned flight", lambda v: "–" if v["llm_s_per_replanned_flight"] is None
                      else f"{v['llm_s_per_replanned_flight']} s")
