"""Run the scenario suite against the simulator and grade every episode.

Each episode gets a fresh simulated TT and flight session, so nothing carries
over between episodes except what the scenario seeds as conversation history.
The planner cannot ask the operator anything: a clarification question fails
the episode, as in the upstream baseline. Results are written continuously.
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
from drone_harness.eval.grading import TruthRecorder, grade
from drone_harness.eval.scenarios import Scenario
from drone_harness.eval.strict import path_check

CSV_FIELDS = ["index", "repetition", "scenario", "category", "passed", "strict_passed", "path_distance_m",
              "run_result", "provider_error",
              "plan", "path_length_m", "end_distance_m", "max_alt_m", "yaw_total_abs_deg",
              "hover_s", "failed_checks", "llm_calls", "llm_ms", "wall_s", "summary"]


def _write_json(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str))
    tmp.replace(path)


class BaselineRunner:
    def __init__(self, planner, scenarios: list[Scenario], *, repetitions: int = 5, time_scale: float = 0.1,
                 one_shot: bool = False, envelope: Envelope | None = None, speed_cm_s: int = 50,
                 runtime_dir: Path, on_session=None, suite: str = "tt"):
        self.planner = planner
        self.scenarios = scenarios
        self.repetitions = repetitions
        self.time_scale = time_scale
        self.one_shot = one_shot
        self.envelope = envelope or Envelope()
        self.speed_cm_s = speed_cm_s
        self.suite = suite
        self.on_session = on_session or (lambda session: None)
        self.folder = runtime_dir / "baselines" / datetime.now().strftime("%Y%m%d_%H%M%S")
        self.folder.mkdir(parents=True)
        (self.folder / "episodes").mkdir()
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self.session: FlightSession | None = None
        self._started = time.time()
        self.progress = {
            "status": "running", "mode": "one_shot" if one_shot else "agentic", "suite": suite,
            "model": getattr(planner, "model", None), "thinking": getattr(planner, "effort", None),
            "started": self._started, "scenario_count": len(scenarios),
            "repetitions": repetitions, "total": len(scenarios) * repetitions, "completed": 0,
            "passed": 0, "failed": 0, "strict_passed": 0, "provider_errors": 0, "by_category": {}, "current": None,
            "elapsed_s": 0, "results_path": str(self.folder), "cancel_requested": False, "error": None,
        }
        _write_json(self.folder / "config.json", {
            "mode": self.progress["mode"], "suite": suite, "model": self.progress["model"],
            "thinking": self.progress["thinking"], "repetitions": repetitions,
            "time_scale": time_scale, "speed_cm_s": speed_cm_s, "envelope": vars(self.envelope),
            "scenarios": [asdict(s) for s in scenarios], "started": self._started})
        with (self.folder / "results.csv").open("w", newline="") as handle:
            csv.DictWriter(handle, CSV_FIELDS).writeheader()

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
        index = 0
        try:
            for repetition in range(1, self.repetitions + 1):
                for scenario in self.scenarios:
                    if self._cancel.is_set():
                        break
                    index += 1
                    with self._lock:
                        self.progress["current"] = {"index": index, "repetition": repetition, "id": scenario.id,
                                                    "category": scenario.category, "command": scenario.command}
                    record = self._episode(index, repetition, scenario)
                    if record is not None:
                        self._record(record)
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
            _write_json(self.folder / "summary.json", final)
        except OSError:
            pass
        with self._lock:
            self.progress.update(status=status, current=None, elapsed_s=elapsed)
        return self.snapshot()

    def _episode(self, index: int, repetition: int, scenario: Scenario) -> dict | None:
        if self._cancel.is_set():
            return None
        ts = self.time_scale
        driver = TelloDriver.open("sim", time_scale=ts, speed_cm_s=self.speed_cm_s, keepalive_s=5 * ts)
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
        session = FlightSession(driver, planner=self.planner, envelope=self.envelope, review=True,
                                interactive=False, one_shot=self.one_shot)
        session.history = [{"role": "assistant", "kind": "history_seed", "content": line}
                           for line in scenario.visible_history]
        with self._lock:
            if self._cancel.is_set():
                session.close()
                return None
            self.session = session
        self.on_session(session)
        started = time.monotonic()
        executing = lambda: session.run is not None and session.run.phase == "executing"
        with TruthRecorder(sim, time_scale=ts, active=executing) as recorder:
            with self._lock:
                if self._cancel.is_set():
                    self.session = None
                    session.close()
                    return None
                session.submit(scenario.command)
            deadline = started + max(60.0, scenario.timeout_s)
            time.sleep(0.05)
            while session.busy and not self._cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.05)
            timed_out = session.busy and not self._cancel.is_set()
            if timed_out:
                session.land()
            land_deadline = time.monotonic() + 15.0
            while session.busy and time.monotonic() < land_deadline:
                time.sleep(0.05)
        run = session.run
        events = session.events_after(0)
        llm = [e for e in events if e["type"] == "llm.call_finished"]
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
            "review": run.review if run else None, "summary": summary, "metrics": metrics, "checks": checks,
            "llm_calls": len(llm), "llm_ms": sum(e.get("latency_ms") or 0 for e in llm),
            "wall_s": round(time.monotonic() - started, 1),
        }
        _write_json(self.folder / "episodes" / f"{index:03d}_r{repetition}_{scenario.id}.json",
                    {**record, "oracle": scenario.oracle, "initial_state": scenario.initial_state,
                     "visible_history": scenario.visible_history, "events": events, "truth": recorder.samples})
        return record

    def _record(self, record: dict):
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
        with (self.folder / "results.jsonl").open("a") as handle:
            handle.write(json.dumps(record, default=str) + "\n")
        row = {k: record.get(k) for k in CSV_FIELDS}
        row.update({k: record["metrics"].get(k) for k in ("path_length_m", "end_distance_m", "max_alt_m",
                                                          "yaw_total_abs_deg", "hover_s")})
        row["failed_checks"] = ";".join(k for k, c in record["checks"].items() if not c["ok"])
        with (self.folder / "results.csv").open("a", newline="") as handle:
            csv.DictWriter(handle, CSV_FIELDS).writerow(row)
        _write_json(self.folder / "summary.json", self.snapshot())
