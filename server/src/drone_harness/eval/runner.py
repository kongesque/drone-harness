"""Run the scenario suite against the simulator and grade every episode.

Each episode gets a fresh simulated TT and flight session, so nothing carries
over between episodes except what the scenario seeds as conversation history.
The planner cannot ask the operator anything: a clarification question fails
the episode, as in the upstream baseline. Results are written continuously, and a
run that was cut off can go on where it stopped (`resume`).
"""
from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import threading
import time

from drone_harness.drone.driver import TelloDriver
from drone_harness.flight.dsl import Envelope
from drone_harness.mission import FlightSession
from drone_harness.eval.files import code_version, computer, read_json, read_lines, stable_seed, write_json
from drone_harness.eval.grading import TruthRecorder, grade
from drone_harness.eval.scenarios import Scenario
from drone_harness.eval.strict import path_check

CSV_FIELDS = ["index", "repetition", "scenario", "category", "passed", "strict_passed", "path_distance_m",
              "run_result", "provider_error",
              "plan", "path_length_m", "end_distance_m", "max_alt_m", "yaw_total_abs_deg",
              "hover_s", "failed_checks", "llm_calls", "llm_ms", "wall_s", "summary",
              "plans_rejected", "replies_empty", "requests_failed", "recoveries",
              "prompt_tokens", "completion_tokens"]
# What must match for a run to go on: anything else would mix two experiments in one table.
RESUME_KEYS = ("mode", "suite", "model", "thinking", "repetitions", "time_scale", "speed_cm_s", "envelope",
               "scenarios", "provider", "strategy")
# What a run flies, each with one layer more than the one before: a plain LLM's plan, a plan made with the
# harness's planner (both as written, from one try), and the whole harness. The value is the run's `mode`.
PLANS = {"plain": "plain", "context": "context", "harness": "agentic"}
HUNG_EPISODE_S = 1800.0  # an episode that takes this long, the model's time included, is ended


def llm_counts(events: list[dict]) -> dict:
    """How the model's replies held up, from a session's events."""
    calls = [e for e in events if e["type"] == "llm.call_finished"]
    failed = [e.get("error") for e in calls if e.get("outcome") == "error"]
    return {"llm_calls": len(calls), "llm_ms": sum(e.get("latency_ms") or 0 for e in calls),
            "prompt_tokens": sum(e.get("prompt_tokens") or 0 for e in calls),
            "completion_tokens": sum(e.get("completion_tokens") or 0 for e in calls),
            "plans_rejected": sum(e["type"] == "plan.rejected" for e in events),
            "replies_empty": failed.count("empty"), "requests_failed": failed.count("request")}


class FlightClock:
    """Time a session has spent flying, so that a slow model does not use up an episode's time limit."""

    def __init__(self, session: FlightSession):
        self.session, self.flown_s, self._last = session, 0.0, time.perf_counter()

    def tick(self) -> float:
        now = time.perf_counter()
        run = self.session.run
        if run is not None and run.phase == "executing":
            self.flown_s += now - self._last
        self._last = now
        return self.flown_s


class BaselineRunner:
    def __init__(self, planner, scenarios: list[Scenario], *, repetitions: int = 3, time_scale: float = 0.1,
                 plan: str = "harness", envelope: Envelope | None = None, speed_cm_s: int = 50,
                 runtime_dir: Path, on_session=None, suite: str = "tt", strategy: str | None = None,
                 folder: Path | None = None, resume: bool = False, provider: dict | None = None,
                 max_failed_requests: int | None = None, on_episode=None, prepare=None):
        """`plan` is one of PLANS. `folder` is where results go (default: a new one named by the time). With `resume`, a run
        already there goes on: finished episodes are kept, those spoilt by a failed request are flown
        again. `provider` describes the model server for the record. After `max_failed_requests`
        episodes in a row whose request failed, the run stops with an error. `prepare` is called once
        before the first episode and is not timed; if it fails, the run ends with that error."""
        self.planner = planner.as_plain() if plan == "plain" else planner
        self.scenarios = scenarios
        self.repetitions = repetitions
        self.time_scale = time_scale
        self.one_shot = one_shot = plan != "harness"
        self.envelope = envelope or Envelope()
        self.speed_cm_s = speed_cm_s
        self.suite = suite
        self.on_session = on_session or (lambda session: None)
        self.on_episode = on_episode or (lambda record: None)
        self.strategy = strategy
        self.prepare = prepare
        self.max_failed_requests = max_failed_requests
        self.folder = folder or runtime_dir / "baselines" / datetime.now().strftime("%Y%m%d_%H%M%S")
        self.folder.mkdir(parents=True, exist_ok=resume)
        (self.folder / "episodes").mkdir(exist_ok=resume)
        self._done: dict[tuple[int, str], dict] = {}  # finished episodes of a resumed run
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self.session: FlightSession | None = None
        self._started = time.time()
        self.progress = {
            "status": "running", "mode": PLANS[plan], "suite": suite,
            "model": getattr(planner, "model", None), "thinking": getattr(planner, "effort", None),
            "started": self._started, "scenario_count": len(scenarios),
            "repetitions": repetitions, "total": len(scenarios) * repetitions, "completed": 0,
            "passed": 0, "failed": 0, "strict_passed": 0, "provider_errors": 0, "by_category": {}, "current": None,
            "elapsed_s": 0, "results_path": str(self.folder), "cancel_requested": False, "error": None,
        }
        if prepare is not None:
            self.progress["preparing"] = True
        config = {
            "mode": self.progress["mode"], "suite": suite, "model": self.progress["model"],
            "thinking": self.progress["thinking"], "repetitions": repetitions,
            "time_scale": time_scale, "speed_cm_s": speed_cm_s, "envelope": vars(self.envelope),
            "strategy": strategy or ("rule_based" if one_shot else "llm_replan"), "provider": provider or {},
            "code": code_version(), "computer": computer(),
            "scenarios": [asdict(s) for s in scenarios], "started": self._started}
        if resume and (self.folder / "config.json").is_file():
            self._go_on(config)
        else:
            write_json(self.folder / "config.json", config)
        self._write_kept()

    def _go_on(self, config: dict):
        """Take over the finished episodes of the run in the folder, if it is the same experiment."""
        old = read_json(self.folder / "config.json") or {}
        now = json.loads(json.dumps(config, default=str))
        differs = [key for key in RESUME_KEYS if old.get(key) != now.get(key)]
        if (old.get("code") or {}).get("commit") != (now.get("code") or {}).get("commit"):
            differs.append("code version")
        if differs:
            raise ValueError(f"{self.folder} holds a different run ({', '.join(differs)} changed). "
                             "Move that folder away to start over.")
        for record in read_lines(self.folder / "results.jsonl"):
            if not record.get("requests_failed"):
                self._done[(record["repetition"], record["scenario"])] = record

    def _write_kept(self):
        with (self.folder / "results.jsonl").open("w", encoding="utf-8") as lines, \
                (self.folder / "results.csv").open("w", newline="", encoding="utf-8") as table:
            writer = csv.DictWriter(table, CSV_FIELDS)
            writer.writeheader()
            for record in self._done.values():
                lines.write(json.dumps(record, default=str) + "\n")
                writer.writerow(self._row(record))
                self._count(record)

    # ---- control -------------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            elapsed = (round(time.time() - self._started)
                       if self.progress["status"] == "running" else self.progress["elapsed_s"])
            return {**self.progress, "elapsed_s": elapsed,
                    "by_category": {k: dict(v) for k, v in self.progress["by_category"].items()}}

    def cancel(self):
        with self._lock:
            self.progress["cancel_requested"] = True
            self._cancel.set()
            session = self.session
        if session is not None and not session.drone.emergency_requested:
            session.land()

    @property
    def running(self) -> bool:
        with self._lock:
            return self.progress["status"] == "running"

    # ---- run -----------------------------------------------------------------
    def run(self):
        index = failing = 0
        try:
            if self.prepare is not None:
                try:
                    self.prepare()
                finally:
                    with self._lock:
                        self.progress["preparing"] = False
                        self._started = time.time()
            for repetition in range(1, self.repetitions + 1):
                for scenario in self.scenarios:
                    if self._cancel.is_set():
                        break
                    index += 1
                    if (repetition, scenario.id) in self._done:
                        continue
                    with self._lock:
                        self.progress["current"] = {"index": index, "repetition": repetition, "id": scenario.id,
                                                    "category": scenario.category, "command": scenario.command}
                    record = self._episode(index, repetition, scenario)
                    if record is not None:
                        self._record(record)
                        self.on_episode(record)
                        failing = failing + 1 if record["requests_failed"] else 0
                        if failing == self.max_failed_requests:
                            raise RuntimeError(f"The model server failed {failing} episodes in a row. "
                                               f"Last: {record['summary']}")
                if self._cancel.is_set():
                    break
            status = "cancelled" if self._cancel.is_set() else "completed"
        except Exception as exc:  # keep partial results; report why it stopped
            status = "error"
            with self._lock:
                self.progress["error"] = f"{type(exc).__name__}: {exc}"
        elapsed = round(time.time() - self._started)
        with self._lock:
            final = {**self.progress, "status": status, "current": None, "elapsed_s": elapsed,
                     "by_category": {k: dict(v) for k, v in self.progress["by_category"].items()}}
        try:
            write_json(self.folder / "summary.json", final)
        except OSError:
            pass
        with self._lock:
            self.progress.update(status=status, current=None, elapsed_s=elapsed)
        return self.snapshot()

    def _episode(self, index: int, repetition: int, scenario: Scenario) -> dict | None:
        if self._cancel.is_set():
            return None
        ts = self.time_scale
        driver = TelloDriver.open("sim", time_scale=ts, speed_cm_s=self.speed_cm_s, keepalive_s=5 * ts,
                                  seed=stable_seed(scenario.id, repetition))
        driver.connect()
        if self._cancel.is_set():
            driver.close()
            return None
        sim = driver.tello
        init = scenario.initial_state or {}
        north, east = (init.get("position_ne_m") or [0.0, 0.0])
        heading = init.get("heading_deg")
        if scenario.airborne:
            driver.takeoff()  # sets the heading reference; the scenario heading is relative to it
            sim.teleport(x_m=north, y_m=east, z_m=init.get("altitude_m") or 1.0, yaw_deg=heading or 0.0)
            driver.set_position_estimate(north, east)
        else:
            sim.teleport(x_m=north, y_m=east, yaw_deg=heading or 0.0)
        session = FlightSession(driver, planner=self.planner, envelope=self.envelope,
                                interactive=False, one_shot=self.one_shot, strategy=self.strategy)
        session.history = [{"role": "assistant", "kind": "history_seed", "content": line}
                           for line in scenario.visible_history]
        with self._lock:
            if self._cancel.is_set():
                session.close()
                return None
            self.session = session
        self.on_session(session)
        started = time.perf_counter()
        clock = FlightClock(session)
        executing = lambda: session.run is not None and session.run.phase == "executing"
        with TruthRecorder(sim, time_scale=ts, active=executing) as recorder:
            with self._lock:
                if self._cancel.is_set():
                    self.session = None
                    session.close()
                    return None
                session.submit(scenario.command)
            limit = max(60.0, scenario.timeout_s)
            time.sleep(0.05)
            while session.busy and not self._cancel.is_set() and clock.tick() < limit \
                    and time.perf_counter() - started < HUNG_EPISODE_S:
                time.sleep(0.05)
            timed_out = session.busy and not self._cancel.is_set()
            if timed_out:
                session.land()
            land_deadline = time.monotonic() + 15.0
            while session.busy and time.monotonic() < land_deadline:
                time.sleep(0.05)
        run = session.run
        events = session.events_after(0)
        with self._lock:
            self.session = None
        session.close()  # lands if still flying (cleanup is not graded)
        if not timed_out and self._cancel.is_set() and (run is None or run.result == "cancelled"):
            return None
        metrics = recorder.metrics()
        passed, checks = grade(scenario.oracle, metrics, run.plan if run else None)
        strict = path_check(recorder.samples, scenario.reference_plans, scenario.initial_state)
        summary = run.summary if run else "No run"
        record = {
            "index": index, "repetition": repetition, "scenario": scenario.id, "category": scenario.category,
            "command": scenario.command, "passed": passed, "strict_passed": bool(passed and strict["ok"]),
            "strict": strict, "path_distance_m": strict.get("distance"),
            "run_result": "timeout" if timed_out else (run.result if run else None),
            "provider_error": bool(run and run.summary.startswith("Planner request failed")),
            "plan": run.plan if run else None, "steps": run.steps if run else [],
            "summary": summary, "metrics": metrics, "checks": checks,
            **llm_counts(events), "recoveries": len(run.recoveries) if run else 0,
            "wall_s": round(time.perf_counter() - started, 1),
        }
        write_json(self.folder / "episodes" / f"{index:03d}_r{repetition}_{scenario.id}.json",
                    {**record, "oracle": scenario.oracle, "initial_state": scenario.initial_state,
                     "visible_history": scenario.visible_history, "events": events, "truth": recorder.samples})
        return record

    def _count(self, record: dict):
        with self._lock:
            p = self.progress
            p["completed"] += 1
            p["passed" if record["passed"] else "failed"] += 1
            p["provider_errors"] += int(record["provider_error"])
            p["strict_passed"] += int(record["strict_passed"])
            cat = p["by_category"].setdefault(record["category"], {"passed": 0, "strict_passed": 0, "total": 0})
            cat["total"] += 1
            cat["passed"] += int(record["passed"])
            cat["strict_passed"] += int(record["strict_passed"])

    @staticmethod
    def _row(record: dict) -> dict:
        row = {k: record.get(k) for k in CSV_FIELDS}
        row.update({k: record["metrics"].get(k) for k in ("path_length_m", "end_distance_m", "max_alt_m",
                                                          "yaw_total_abs_deg", "hover_s")})
        row["failed_checks"] = ";".join(k for k, c in record["checks"].items() if not c["ok"])
        return row

    def _record(self, record: dict):
        self._count(record)
        with (self.folder / "results.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, default=str) + "\n")
        with (self.folder / "results.csv").open("a", newline="", encoding="utf-8") as handle:
            csv.DictWriter(handle, CSV_FIELDS).writerow(self._row(record))
        write_json(self.folder / "summary.json", self.snapshot())
