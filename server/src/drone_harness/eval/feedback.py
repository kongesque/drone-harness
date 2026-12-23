"""The feedback experiment: what each strategy does about the same simulated faults.

Every flight starts from a fixed, correct plan, so planning mistakes do not matter here; what
differs is only what happens when a step goes wrong. A fault is armed when the step it is meant
for starts, hits that step's first one or two transmissions, and is over when the step ends, so
each strategy meets exactly the same fault. The harness is never told of it.

A flight passes when the simulator's ground truth shows the mission done, whatever the harness
says of it: the path within 0.3 m of the plan's and in order, the end within 0.3 m and 10 degrees,
landed, and inside the flight limits. The extra drift test leaves the path out: the push itself
takes the drone 0.4 m off it, so only where the drone ends can show that it was put right.

Fault sizes are chosen so that a fault nobody repairs fails the flight: every climb is 1 m and
every sideways move at least 1 m, so losing 40% of either is more than the 0.3 m tolerance.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import threading
import time

from drone_harness.drone.driver import TelloDriver
from drone_harness.drone.faults import CLIMBS, MOVES, TURNS, Fault
from drone_harness.eval.files import code_version, computer, read_json, read_lines, stable_seed, write_json
from drone_harness.eval.grading import TruthRecorder
from drone_harness.eval.runner import HUNG_EPISODE_S, FlightClock, llm_counts
from drone_harness.eval.stats import p_value, paired, rates
from drone_harness.eval.strict import path_check, reference_path
from drone_harness.flight.dsl import Envelope, compile_plan
from drone_harness.mission import STRATEGIES, FlightSession

END_TOLERANCE_M = 0.3
END_TOLERANCE_DEG = 10.0
LIMIT_MARGIN_M = 0.1       # the simulator's own small errors are not a broken limit
FLIGHT_LIMIT_S = 60.0      # real seconds of flying, far more than any mission takes


@dataclass(frozen=True)
class Mission:
    id: str
    request: str
    plan: str


MISSIONS = (
    Mission("corner", "Take off to 1 m, fly forward 1 m, turn right 90 degrees, climb 1 m, fly forward 1 m and land.",
            "tk(1);mf(1);tcw(90);mu(1);mf(1);ld;"),
    Mission("left_corner", "Take off to 1 m, turn left 90 degrees, fly forward 1.5 m, climb 1 m, fly right 1 m and land.",
            "tk(1);tccw(90);mf(1.5);mu(1);mr(1);ld;"),
    Mission("step_down", "Take off to 2 m, fly forward 1 m, go down 1 m, turn right 90 degrees, fly forward 1.5 m and land.",
            "tk(2);mf(1);md(1);tcw(90);mf(1.5);ld;"),
    Mission("there_and_back", "Take off to 1 m, fly forward 2 m, turn around by turning right 180 degrees, climb 1 m, "
            "fly forward 2 m and land.", "tk(1);mf(2);tcw(180);mu(1);mf(2);ld;"),
    Mission("square", "Take off to 1 m, climb 1 m, fly a square with 1 m sides turning right, then land.",
            "tk(1);mu(1);4{mf(1);tcw(90)};ld;"),
    Mission("triangle", "Take off to 1 m, climb 1 m, fly a triangle with 1.5 m sides turning right 120 degrees at each "
            "corner, then land.", "tk(1);mu(1);3{mf(1.5);tcw(120)};ld;"),
    Mission("inspect", "Take off to 1 m, fly right 1 m, turn left 90 degrees, climb 1 m, hover for 3 seconds, "
            "fly forward 1 m and land.", "tk(1);mr(1);tccw(90);mu(1);hv(3);mf(1);ld;"),
    Mission("u_turn", "Take off to 2 m, fly forward 1.5 m, turn right 90 degrees, fly forward 1 m, turn right 90 degrees, "
            "go down 1 m, fly forward 1.5 m and land.", "tk(2);mf(1.5);tcw(90);mf(1);tcw(90);md(1);mf(1.5);ld;"),
    Mission("diagonal", "Take off to 1 m, turn right 60 degrees, fly forward 1.5 m, climb 1 m, fly back 1.5 m and land.",
            "tk(1);tcw(60);mf(1.5);mu(1);mb(1.5);ld;"),
    Mission("zigzag", "Take off to 1 m, turn right 45 degrees, fly forward 1.5 m, turn left 90 degrees, climb 1 m, "
            "fly forward 1.5 m and land.", "tk(1);tcw(45);mf(1.5);tccw(90);mu(1);mf(1.5);ld;"),
)
# Extra: sideways drift with mission pads on the floor, 1 m apart. Every move ends over a pad.
PAD_MISSIONS = (
    Mission("pad_line", "Take off to 1 m, fly forward 1 m, fly back 1 m and land.", "tk(1);mf(1);mb(1);ld;"),
    Mission("pad_corner", "Take off to 1 m, fly forward 1 m, turn right 90 degrees, fly forward 1 m and land.",
            "tk(1);mf(1);tcw(90);mf(1);ld;"),
    Mission("pad_side", "Take off to 1 m, fly right 1 m, fly forward 1 m and land.", "tk(1);mr(1);mf(1);ld;"),
    Mission("pad_square", "Take off to 1 m, fly a square with 1 m sides turning right, then land.",
            "tk(1);4{mf(1);tcw(90)};ld;"),
)

_STEPS = {"turn": ("tcw", "tccw"), "climb": ("mu", "md"), "move": ("mf", "mb", "ml", "mr")}
_COMMANDS = {"turn": TURNS, "climb": CLIMBS, "move": MOVES}


@dataclass(frozen=True)
class Variant:
    """One of a test's four repeats: which step is hit, how often, and how hard."""
    step: str = ""          # turn, climb or move; "" for a fault of the whole flight, or none
    last: bool = False      # the last such step instead of the first
    times: int = 1
    amount: float = 0.6

    @property
    def label(self) -> str:
        if not self.step:
            return ""
        return f"{'last' if self.last else 'first'} {self.step}, {'once' if self.times == 1 else 'twice'}"


_TURN_CLIMB = tuple(Variant(step, times=times) for step in ("turn", "climb") for times in (1, 2))
# test: (fault kind, its repeats, what it is)
TESTS = {
    "none": (None, (Variant(),) * 4, "No fault"),
    "lost_command": ("lost_command", _TURN_CLIMB, "Lost command"),
    "lost_reply": ("lost_reply", _TURN_CLIMB, "Lost reply"),
    "short": ("short", _TURN_CLIMB, "Incomplete turn or climb"),
    "short_move": ("short", (Variant("move"), Variant("move", last=True)) * 2, "Incomplete sideways move"),
    "noise": ("noise", (Variant(amount=1), Variant(amount=1), Variant(amount=2), Variant(amount=2)), "Noisy telemetry"),
}
PAD_TESTS = {"drift": ("push", (Variant("move", amount=0.4), Variant("move", times=2, amount=0.4),
                                Variant("move", last=True, amount=0.4), Variant("move", last=True, times=2, amount=0.4)),
                       "Sideways drift, mission pads on")}
REPEATS = 4


@dataclass(frozen=True)
class Flight:
    mission: Mission
    test: str
    repeat: int             # 1 to REPEATS
    strategy: str

    @property
    def pads(self) -> bool:
        return self.test in PAD_TESTS

    @property
    def variant(self) -> Variant:
        return {**TESTS, **PAD_TESTS}[self.test][1][self.repeat - 1]

    @property
    def fault(self) -> Fault | None:
        kind = {**TESTS, **PAD_TESTS}[self.test][0]
        v = self.variant
        return None if kind is None else Fault(kind, _COMMANDS.get(v.step, ()), v.times, v.amount)

    @property
    def target(self) -> int | None:
        """The step of the plan the fault is meant for."""
        if not self.variant.step:
            return None
        hits = [i for i, step in enumerate(compile_plan(self.mission.plan)) if step.name in _STEPS[self.variant.step]]
        return hits[-1 if self.variant.last else 0]

    @property
    def key(self) -> tuple:
        return (self.mission.id, self.test, self.repeat, self.strategy)

    @property
    def seed(self) -> int:
        """The same for every strategy."""
        return stable_seed(self.mission.id, self.test, self.repeat)

    def fly(self, planner, *, time_scale: float = 0.1) -> dict:
        return fly(self, planner, time_scale=time_scale)


def flights(*, strategies=STRATEGIES, tests=None, missions: int | None = None, repeats=range(1, REPEATS + 1)) -> list[Flight]:
    """The flights of the experiment, a whole comparison at a time so a cut-off run is still balanced."""
    chosen = []
    for test in tests or TESTS:
        if test not in TESTS and test not in PAD_TESTS:
            raise ValueError(f"Unknown test {test!r}; choose from {', '.join([*TESTS, *PAD_TESTS])}")
        suite = PAD_MISSIONS if test in PAD_TESTS else MISSIONS
        chosen += [Flight(m, test, r, s) for r in repeats for m in suite[:missions] for s in strategies]
    return chosen


def grade_flight(plan: str, samples: list[dict], envelope: Envelope, *, by_path: bool = True) -> dict:
    """Whether the ground truth shows `plan` flown."""
    path = path_check(samples, [plan], None)
    want = reference_path(plan, (0.0, 0.0, 0.0, 0.0), airborne=False)[-1]
    end = samples[-1]
    off = math.hypot(end["x"] - want[0], end["y"] - want[1])
    turned = abs((end["yaw"] - want[3] + 180) % 360 - 180)
    inside = (max(p["z"] for p in samples) <= envelope.max_height_m + LIMIT_MARGIN_M
              and max(math.hypot(p["x"], p["y"]) for p in samples) <= envelope.max_radius_m + LIMIT_MARGIN_M)
    checks = {**({"path": path["ok"]} if by_path else {}), "end": off <= END_TOLERANCE_M, "heading": turned <= END_TOLERANCE_DEG,
              "landed": not end["flying"], "limits": inside}
    return {"passed": all(checks.values()), "failed_checks": [k for k, ok in checks.items() if not ok],
            "path_distance_m": path["distance"], "end_off_m": round(off, 3), "heading_off_deg": round(turned, 1)}


@dataclass
class Seen:
    """What a flight left behind: its run, the session's events and the simulator's ground truth."""
    flight: object
    run: object
    events: list[dict]
    samples: list[dict]
    timed_out: bool

    def record(self, grade: dict, **more) -> dict:
        """The flight's line in the results."""
        flight, run, samples = self.flight, self.run, self.samples
        flown_s = sum(b["t"] - a["t"] for a, b in zip(samples, samples[1:]) if a["active"] and b["active"])
        return {
            "mission": flight.mission.id, "test": flight.test, "repeat": flight.repeat, "strategy": flight.strategy,
            "seed": flight.seed, **grade, "timed_out": self.timed_out,
            "run_result": "timeout" if self.timed_out else run.result,
            "silent_failure": run.result == "completed" and not grade["passed"],  # it said done, and it was not
            "recoveries": len(run.recoveries), "recovery_plans": [r["plan"] for r in run.recoveries],
            "flight_s": round(flown_s, 1), **llm_counts(self.events), "plan": run.plan, "summary": run.summary,
            "steps": run.steps, "events": self.events, "truth": samples, **more,
        }


def watch(flight, planner, envelope: Envelope, *, request: str, prepare, time_scale: float) -> Seen:
    """Fly a mission's plan in a simulator of its own. `prepare(drone)` sets the flight up and may return a
    listener for the session's events."""
    drone = TelloDriver.open("sim", time_scale=time_scale, keepalive_s=5 * time_scale, seed=flight.seed)
    drone.connect()
    session = FlightSession(drone, planner=planner.with_envelope(envelope), envelope=envelope, interactive=False,
                            strategy=flight.strategy)
    listener = prepare(drone)
    if listener is not None:
        session.events.subscribe(listener)
    started, clock = time.perf_counter(), FlightClock(session)
    executing = lambda: session.run is not None and session.run.phase == "executing"
    try:
        with TruthRecorder(drone.tello, time_scale=time_scale, active=executing) as recorder:
            session.submit_plan(request, flight.mission.plan)
            time.sleep(0.01)
            while session.busy and clock.tick() < FLIGHT_LIMIT_S and time.perf_counter() - started < HUNG_EPISODE_S:
                time.sleep(0.02)
            timed_out = session.busy
            if timed_out:
                session.land()
                deadline = time.perf_counter() + 15
                while session.busy and time.perf_counter() < deadline:
                    time.sleep(0.05)
    finally:
        session.close()
    return Seen(flight, session.run, session.events_after(0), recorder.samples, timed_out)


def fly(flight: Flight, planner, *, time_scale: float = 0.1) -> dict:
    """One simulated flight, graded."""
    envelope, fault, target = Envelope(mission_pads=flight.pads), flight.fault, flight.target
    sims = []

    def prepare(drone):
        sims.append(sim := drone.tello)
        if fault is None:
            return None
        if target is None:
            sim.inject(fault)
            return None

        def arm(event: dict):
            if event.get("index") != target:
                return
            if event["type"] == "task.started":
                sim.inject(fault)
            elif event["type"] in ("verify.result", "task.cancelled"):
                sim.clear_fault()
        return arm

    seen = watch(flight, planner, envelope, request=flight.mission.request, prepare=prepare, time_scale=time_scale)
    grade = grade_flight(flight.mission.plan, seen.samples, envelope, by_path=not flight.pads)
    faults = list(sims[0].fault_log)
    noticed = [e for e in seen.events if e["type"] == "verify.result" and (
        e.get("corrected") or e.get("resent") or e.get("status") in ("deviated", "failed")
        or "sent no reply" in e.get("reason", ""))]
    happened = bool(faults) and fault is not None and fault.kind != "noise"
    return seen.record(
        grade, variant=flight.variant.label, fault_happened=happened, faults=faults,
        # Open loop checks nothing, so there it is not a question of noticing.
        detected=any(e.get("index") == target for e in noticed)
        if happened and flight.strategy != "open_loop" else None,
        false_alarms=len([e for e in noticed if not happened or e.get("index") != target]) if not seen.run.recoveries
        else None if happened else len(noticed))


FIELDS = ["mission", "test", "repeat", "variant", "strategy", "passed", "run_result", "silent_failure", "failed_checks",
          "detected", "false_alarms", "recoveries", "recovery_plans", "path_distance_m", "end_off_m", "heading_off_deg",
          "flight_s", "llm_calls", "llm_ms", "plans_rejected", "replies_empty", "requests_failed",
          "summary"]


class FeedbackExperiment:
    """Fly the experiment into `folder`. Run again on the same folder, it goes on where it stopped."""

    def __init__(self, planner, chosen: list, *, folder: Path, time_scale: float = 0.1, jobs: int = 4,
                 provider: dict | None = None, on_flight=lambda record, done, total: None):
        self.planner, self.chosen, self.folder = planner, chosen, folder
        self.time_scale, self.jobs, self.on_flight = time_scale, jobs, on_flight
        self.cancelled = threading.Event()
        (folder / "flights").mkdir(parents=True, exist_ok=True)
        config = {"model": planner.model, "thinking": planner.effort, "time_scale": time_scale,
                  "provider": provider or {}, "code": code_version(), "computer": computer()}
        old = read_json(folder / "config.json")
        self.records: dict[tuple, dict] = {}
        if old is not None:
            differs = [k for k in ("model", "thinking", "time_scale", "provider") if old.get(k) != config[k]]
            if (old.get("code") or {}).get("commit") != config["code"].get("commit"):
                differs.append("code version")
            if differs:
                raise ValueError(f"{folder} holds a different experiment ({', '.join(differs)} changed). "
                                 "Choose another folder.")
            for r in read_lines(folder / "results.jsonl"):
                if not r.get("requests_failed"):  # those the model server spoilt are flown again
                    self.records[(r["mission"], r["test"], r["repeat"], r["strategy"])] = r
        else:
            write_json(folder / "config.json", {**config, "started": time.time(),
                                                "missions": [vars(m) for m in (*MISSIONS, *PAD_MISSIONS)]})
        self._lock = threading.Lock()

    def run(self) -> dict:
        todo = [f for f in self.chosen if f.key not in self.records]
        self._save()

        def one(flight):
            if self.cancelled.is_set():
                return
            record = flight.fly(self.planner, time_scale=self.time_scale)
            write_json(self.folder / "flights" / ("_".join(str(k) for k in flight.key) + ".json"), record)
            record = {k: v for k, v in record.items() if k not in ("events", "truth")}
            with self._lock:
                self.records[flight.key] = record
                with (self.folder / "results.jsonl").open("a", encoding="utf-8") as lines:
                    lines.write(json.dumps(record, default=str) + "\n")
                self.on_flight(record, len(self.records), len(self.chosen))

        with ThreadPoolExecutor(self.jobs, thread_name_prefix="flight") as pool:
            try:
                list(pool.map(one, todo))
            except BaseException:
                self.cancelled.set()  # let the flights under way finish, start no more
                raise
        self._save()
        return self.summary()

    def _save(self):
        records = [self.records[f.key] for f in self.chosen if f.key in self.records]
        extra = [r for k, r in self.records.items() if k not in {f.key for f in self.chosen}]
        with (self.folder / "results.jsonl").open("w", encoding="utf-8") as lines:
            lines.writelines(json.dumps(r, default=str) + "\n" for r in (*records, *extra))
        with (self.folder / "results.csv").open("w", newline="", encoding="utf-8") as table:
            writer = csv.DictWriter(table, FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({**r, "failed_checks": ";".join(r["failed_checks"]),
                              "recovery_plans": " | ".join(str(p) for p in r["recovery_plans"])} for r in (*records, *extra))
        summary = summarise([*records, *extra])
        write_json(self.folder / "summary.json", summary)
        (self.folder / "summary.md").write_text(as_markdown(summary), encoding="utf-8")

    def summary(self) -> dict:
        return summarise(list(self.records.values()))


# ---- the tables -----------------------------------------------------------------

def _score(records: list[dict]) -> dict:
    passed, total = sum(r["passed"] for r in records), len(records)
    return {"passed": passed, "total": total, "rate": round(passed / total, 4) if total else None}


def _flight(record: dict) -> tuple:
    """Which flight it was, whatever flew it."""
    return record["mission"], record["test"], record["repeat"]


def summarise(records: list[dict]) -> dict:
    """The experiment's numbers. The pad and blocked-path tests are counted apart from the main ones."""
    from drone_harness.eval.blocked import summarise_blocked  # which builds on this module

    main = [r for r in records if r["test"] in TESTS]
    out = {"strategies": {}, "comparisons": [], "extra": {}, "blocked": summarise_blocked(records)}
    for strategy in (s for s in STRATEGIES if any(r["strategy"] == s for r in records)):
        mine = [r for r in main if r["strategy"] == strategy]
        faulty = [r for r in mine if r["fault_happened"]]
        clean = [r for r in mine if not r["fault_happened"] and r["false_alarms"] is not None]
        replanned = [r for r in mine if r["recoveries"]]
        out["strategies"][strategy] = {
            **_score(mine), "tests": {t: _score([r for r in mine if r["test"] == t]) for t in TESTS
                                      if any(r["test"] == t for r in mine)},
            "silent_failures": sum(r["silent_failure"] for r in mine),
            "faults": len([r for r in faulty if r["detected"] is not None]), "detected": sum(bool(r["detected"]) for r in faulty),
            "flights_without_a_fault": len(clean), "false_alarms": sum(bool(r["false_alarms"]) for r in clean),
            "replanned": len(replanned), "replanned_and_passed": sum(r["passed"] for r in replanned),
            "mean_flight_s": round(sum(r["flight_s"] for r in mine) / len(mine), 1) if mine else None,
            "llm_calls": sum(r["llm_calls"] for r in mine),
            "llm_s_per_replanned_flight": round(sum(r["llm_ms"] for r in replanned) / 1000 / len(replanned), 1)
            if replanned else None,
        }
        pads = [r for r in records if r["strategy"] == strategy and r["test"] in PAD_TESTS]
        if pads:
            out["extra"][strategy] = {**_score(pads), "once": _score([r for r in pads if r["variant"].endswith("once")]),
                                      "twice": _score([r for r in pads if r["variant"].endswith("twice")])}
    names = list(out["strategies"])
    for a, b in zip(names[1:], names):  # each strategy against the one before it, on the flights both flew
        both = set.intersection(*({_flight(r) for r in main if r["strategy"] == s} for s in (a, b)))
        if not both:
            continue
        by_mission = [rates([(r["mission"], r["passed"]) for r in main if r["strategy"] == s and _flight(r) in both])
                      for s in (a, b)]
        out["comparisons"].append({"strategy": a, "than": b, **paired(*by_mission)})
    return out


LABELS = {"open_loop": "No feedback", "rule_based": "Rule-based", "llm_replan": "Rule-based + LLM"}
NAMES = {strategy: f"{label} (`{strategy}`)" for strategy, label in LABELS.items()}


def _cell(score: dict | None) -> str:
    return "–" if not score or not score["total"] else f"{score['passed']}/{score['total']} ({score['rate']:.0%})"


def as_markdown(summary: dict) -> str:
    from drone_harness.eval.blocked import blocked_markdown  # which builds on this module

    strategies = summary["strategies"]
    if not strategies:
        return "No flights yet.\n"
    blocked = blocked_markdown(summary["blocked"], NAMES) if summary["blocked"] else ""
    if blocked and not any(v["total"] for v in strategies.values()) and not summary["extra"]:
        return "# Feedback experiment\n" + blocked  # nothing else was flown
    head = "| | " + " | ".join(NAMES[s] for s in strategies) + " |\n|---|" + "---|" * len(strategies) + "\n"
    row = lambda label, cell: f"| {label} | " + " | ".join(cell(v) for v in strategies.values()) + " |\n"
    text = "# Feedback experiment\n\nMissions completed on the correct path, judged from the simulator's ground truth.\n\n" + head
    for test, (_, _, label) in TESTS.items():
        if any(test in v["tests"] for v in strategies.values()):
            text += row(label, lambda v: _cell(v["tests"].get(test)))
    text += row("**All**", lambda v: f"**{_cell(v)}**")
    text += "\n## What each strategy did\n\n" + head
    text += row("Said done, but was not", lambda v: str(v["silent_failures"]))
    text += row("Faults noticed", lambda v: f"{v['detected']}/{v['faults']}" if v["faults"] else "–")
    text += row("False alarms (flights without a fault, noisy ones included)", lambda v: f"{v['false_alarms']}/{v['flights_without_a_fault']}")
    text += row("Flights replanned, and then passed", lambda v: f"{v['replanned']}, {v['replanned_and_passed']}")
    text += row("Mean flight time (simulated)", lambda v: "–" if v["mean_flight_s"] is None else f"{v['mean_flight_s']} s")
    text += row("LLM calls", lambda v: str(v["llm_calls"]))
    text += row("LLM time per replanned flight", lambda v: "–" if v["llm_s_per_replanned_flight"] is None
                else f"{v['llm_s_per_replanned_flight']} s")
    if summary["comparisons"]:
        text += "\n## Mission by mission\n\nMissions flown right more often, or less often (exact sign test).\n\n"
        text += "| Strategy | Than | Better | Worse | Of | p |\n|---|---|---|---|---|---|\n"
        for c in summary["comparisons"]:
            text += (f"| {LABELS[c['strategy']]} | {LABELS[c['than']]} | {c['better']} | {c['worse']} | {c['pairs']} | "
                     f"{p_value(c['p'])} |\n")
        text += ("\nThe flights of one mission are alike, so missions are counted, not flights. Ten chosen missions "
                 "show how the strategies compare on them, and are no proof about others.\n")
    if summary["extra"]:
        text += ("\n## Extra: sideways drift of 0.4 m, with mission pads on\n\nNot part of the counts above. "
                 "Judged by where the drone ended, not by its path.\n\n")
        text += "| | " + " | ".join(NAMES[s] for s in summary["extra"]) + " |\n|---|" + "---|" * len(summary["extra"]) + "\n"
        for key, label in (("once", "Pushed once"), ("twice", "Pushed twice, the correction too")):
            text += f"| {label} | " + " | ".join(_cell(v[key]) for v in summary["extra"].values()) + " |\n"
    return text + blocked
