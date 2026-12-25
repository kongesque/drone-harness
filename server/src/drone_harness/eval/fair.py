"""A fairer baseline for "do what the request says" (eval/blocked.py).

The fixed rules of the main test cannot read a request. Here the model reads it once, before the flight,
as one word (`PREFERENCE`), and fixed rules then do that when the way is blocked. This is `rule_pref`.
Compared with `llm_replan` it shows whether the model is needed in flight, or only to read the request.

The rules know the five kinds of wish the test has: that favours them, and belongs in any report of these
numbers. `NEW_WISHES` are wordings neither method was built or tuned on. They, the prompt and the rules
were written before anything was flown with them.

    python -m drone_harness.eval.fair OUT_FOLDER
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import sys

from drone_harness.eval import blocked, feedback
from drone_harness.eval.files import code_version
from drone_harness.flight.describe import number
from drone_harness.flight.detour import ASIDE_M, detour
from drone_harness.flight.dsl import PlanError, check_plan, compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import create_planner

PREFERENCE = ("A small drone is about to fly the operator's request. What does the request say it should do if "
              "something is in the way? Answer with exactly one word:\n"
              "left - go around it on the drone's left\n"
              "right - go around it on the drone's right\n"
              "over - fly over it at 2 m\n"
              "home - return to the takeoff point and land\n"
              "land - land where it is\n"
              "none - the request does not say")
CHOICES = ("left", "right", "over", "home", "land", "none")
OVER_M = 2.0

NEW_WISHES = {
    "left": ("If you run into something, swing out to the left to get past it.",
             "Whatever blocks you, pass it so that it stays on your right-hand side."),
    "right": ("If you run into something, swing out to the right to get past it.",
              "Whatever blocks you, pass it so that it stays on your left-hand side."),
    "over": ("If something blocks you, hop over the top of it: go up to 2 m, cross, then drop back to your "
             "earlier height.",
             "I'd rather you didn't steer sideways around things. Rise to 2 m, get past above them, and return "
             "to the height you were at."),
    "home": ("If you can't carry on, turn back to where you started and set down.",
             "Abort on any obstacle: return to the launch spot and land."),
    "land": ("If something stops you, just set down where you are.",
             "Don't try to get past an obstacle. End the flight right there."),
}


class PreferenceSession(FlightSession):
    """A session whose fixed rules do what `drone.preference` says. Without one it is a FlightSession."""

    def _detour(self, run, failed, remaining, flown):
        wish = getattr(self.drone, "preference", None)
        if wish is None or wish in ("right", "none"):  # the rules of the main test: right first, then left
            return super()._detour(run, failed, remaining, flown)
        rest = "".join(step.rendered for step in remaining)
        if wish == "home":
            dsl = "rtl;"
        elif wish == "land":
            dsl = "ld;"
        elif wish == "over":
            up = OVER_M - self._pose().z
            dsl = (f"mu({number(up)});" if up >= 0.2 else "") + failed.left + \
                  (f"md({number(up)});" if up >= 0.2 else "") + rest
        else:  # left: the mirror of the rules' detour
            again = bool(run.recoveries[:-1]) and flown == 2
            mirror = {"ml": "mr", "mr": "ml"}
            first, _, tail = detour(failed.left, remaining, again).partition(failed.left)
            back, _, after = tail.partition(";")
            dsl = (mirror[first[:2]] + first[2:] + failed.left
                   + mirror[back[:2]] + back[2:] + ";" + after)
        try:
            check_plan(compile_plan(dsl), self._pose(), self.envelope)
        except PlanError as exc:
            return None, f"the way around cannot be flown: {exc}"
        return dsl, ""


feedback.FlightSession = PreferenceSession  # `watch` makes its sessions from this name


@dataclass(frozen=True)
class WishFlight(blocked.BlockedFlight):
    wording: str = "old"  # "old": blocked.WISHES; "new": NEW_WISHES
    method: str = "llm_replan"

    @property
    def request(self) -> str:
        wishes = blocked.WISHES if self.wording == "old" else NEW_WISHES
        return f"{self.mission.request} {wishes[self.variant][(self.repeat - 1) % 2]}"

    @property
    def key(self) -> str:
        return f"{self.wording}-{self.method}-{self.mission.id}-{self.repeat}"


def read_preference(planner, request: str) -> str:
    raw, _ = planner._complete("preference", [{"role": "system", "content": PREFERENCE},
                                              {"role": "user", "content": request}], max_tokens=8)
    words = raw.lower().split()
    word = words[0].strip(".,!'\"`") if words else ""
    return word if word in CHOICES else "none"


def fly(flight: WishFlight, planner) -> dict:
    preference = read_preference(planner, flight.request) if flight.method == "rule_pref" else None
    envelope, box = blocked.Envelope(), flight.box

    def prepare(drone):
        drone.watch_front = True
        drone.tello.boxes = [box]
        drone.preference = preference

    seen = feedback.watch(flight, planner, envelope, request=flight.request, prepare=prepare, time_scale=0.1)
    grade = blocked.grade_blocked(flight, seen.samples, envelope)
    record = seen.record(grade, variant=flight.variant, request=flight.request, box=vars(box))
    record.update(strategy=flight.method, wording=flight.wording, preference=preference)
    return record


def plan_flights() -> list[WishFlight]:
    _, repeats, suite = blocked.TESTS["blocked_wish"]
    chosen = []
    for wording, methods in (("old", ("rule_pref", "llm_replan")), ("new", ("rule_pref", "llm_replan"))):
        for repeat in range(1, repeats + 1):
            for mission in suite:
                for method in methods:
                    session = "llm_replan" if method == "llm_replan" else "rule_based"
                    chosen.append(WishFlight(mission, "blocked_wish", repeat, session, wording, method))
    return chosen


def main(out: Path) -> None:
    planner = create_planner(model="deepseek-flash")
    if planner is None:
        raise SystemExit("Set DEEPSEEK_API_KEY.")
    planner = planner.with_effort("instant")
    out.mkdir(parents=True, exist_ok=True)
    flights = plan_flights()
    print(f"{len(flights)} simulated flights. Results: {out}", flush=True)
    with ThreadPoolExecutor(6) as pool, open(out / "results.jsonl", "w", encoding="utf-8") as sink:
        records = []
        for record in pool.map(lambda f: fly(f, planner), flights):
            records.append(record)
            sink.write(json.dumps(record, default=str) + "\n")
            sink.flush()
    table = {}
    for r in records:
        row = table.setdefault(f"{r['wording']} {r['strategy']}", {"passed": 0, "total": 0, "by_wish": {}})
        wish = row["by_wish"].setdefault(r["variant"], [0, 0])
        row["passed"] += r["passed"]
        row["total"] += 1
        wish[0] += r["passed"]
        wish[1] += 1
    misread = [(r["wording"], r["variant"], r["preference"], r["request"]) for r in records
               if r["strategy"] == "rule_pref" and r["preference"] != r["variant"]]
    summary = {"code": code_version(), "results": table, "misread": misread,
               "failed_model_requests": sum(bool(r.get("requests_failed")) for r in records),
               "timed_out": sum(r["timed_out"] for r in records)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
