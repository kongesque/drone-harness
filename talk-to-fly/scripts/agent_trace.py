"""Observe the upstream agent without changing planning, execution, or scoring."""
import json
import os
from pathlib import Path
import threading
import time


class AgentTrace:
    def __init__(self, folder, episode_index):
        self.folder = Path(folder)
        self.lock = threading.RLock()
        self.step_index = 0
        self.state = {"episode_index": episode_index, "phase": "setup", "summary": "Preparing the simulated vehicle.",
                      "plan": "", "plan_source": "initial", "steps": [], "events": [], "revision": 0}
        journal = self.folder / "agent-traces"
        journal.mkdir(exist_ok=True)
        self.journal = journal / f"trial_{episode_index:04d}.jsonl"
        self.emit("setup", phase="setup", summary=self.state["summary"])

    def emit(self, kind, *, phase=None, summary=None, **details):
        with self.lock:
            event = {"kind": kind, "time": time.time(), "summary": summary or "", **details}
            # Provider errors and generated text must never expose the local key.
            encoded = json.dumps(event, default=str)
            key = os.getenv("DEEPSEEK_API_KEY")
            if key:
                encoded = encoded.replace(key, "[redacted]")
            event = json.loads(encoded)
            if phase:
                self.state["phase"] = phase
            if summary:
                self.state["summary"] = event["summary"]
            self.state.update(updated_at=event["time"], revision=self.state["revision"] + 1)
            self.state["events"] = (self.state["events"] + [event])[-40:]
            with self.journal.open("a") as stream:
                stream.write(json.dumps(event) + "\n")
            temporary = self.folder / "agent-live.json.tmp"
            snapshot = json.dumps(self.state, default=str)
            temporary.write_text(snapshot.replace(key, "[redacted]") if key else snapshot)
            temporary.replace(self.folder / "agent-live.json")

    def begin_plan(self, source, mission, conversation_history, context_enabled):
        with self.lock:
            self.state["plan_source"] = source
            position = mission.last_state.get("position") or {}
            self.state["context"] = {"enabled": context_enabled,
                                     "conversation_messages": len(conversation_history or []) if context_enabled else 0,
                                     "completed_steps": len(mission.completed_steps) if context_enabled else 0,
                                     "replans": mission.replan_count, "max_replans": mission.max_replans,
                                     "altitude_m": position.get("alt_agl") if context_enabled else None,
                                     "armed": mission.last_state.get("armed") if context_enabled else None}
            failure = (mission.last_failure or {}).get("reason")
            summary = ("Planning from the operator's clarification." if source.startswith("clarification_") else
                       f"Replanning after: {failure}") if source != "initial" else (
                "Planning with the current flight state and conversation history." if context_enabled else
                "Generating one upfront plan without runtime context.")
            self.emit("replan" if source != "initial" else "planning", phase="planning", summary=summary)

    def plan_ready(self, dsl):
        with self.lock:
            self.state["plan"] = str(dsl)
            self.state["steps"] = []
            self.emit("plan", phase="planned", summary="Plan received; compiling concrete flight steps.", dsl=dsl)

    def set_steps(self, steps):
        with self.lock:
            self.step_index = 0
            self.state["steps"] = [{"command": step.rendered, "status": "pending"} for step in steps]
            self.emit("execution", phase="executing", summary=f"Executing {len(steps)} concrete flight steps.")

    def start_step(self):
        with self.lock:
            if self.step_index >= len(self.state["steps"]):
                return
            step = self.state["steps"][self.step_index]
            step["status"] = "running"
            self.emit("step_start", phase="executing", summary=f"Step {self.step_index + 1}: {step['command']}",
                      step=self.step_index + 1, command=step["command"])

    def finish_step(self, step, outcome):
        with self.lock:
            if self.step_index < len(self.state["steps"]):
                self.state["steps"][self.step_index].update(
                    status="passed" if outcome.success else "failed", reason=outcome.reason,
                    verified=outcome.verified, recovered=outcome.recovery_success)
            self.emit("step_result", phase="executing" if outcome.success else "checking",
                      summary=outcome.reason, step=self.step_index + 1, command=step.rendered,
                      success=outcome.success, verified=outcome.verified,
                      recovered=outcome.recovery_success, metrics=outcome.metrics)
            self.step_index += 1


class TracedMission:
    def __init__(self, mission, trace):
        self.mission, self.trace = mission, trace

    def set_plan(self, dsl, steps, *, source="initial"):
        self.mission.set_plan(dsl, steps, source=source)
        self.trace.set_steps(steps)

    def record_step(self, step, outcome):
        self.mission.record_step(step, outcome)
        self.trace.finish_step(step, outcome)


class TracedMonitor:
    def __init__(self, monitor, trace):
        self.monitor, self.trace = monitor, trace
        self.before_step = True

    def capture_state(self, drone):
        if self.before_step:
            self.trace.start_step()
        self.before_step = not self.before_step
        return self.monitor.capture_state(drone)

    def evaluate(self, step, **kwargs):
        self.trace.emit("verification", phase="checking", summary=f"Checking the execution outcome of {step.rendered}",
                        command=step.rendered)
        return self.monitor.evaluate(step, **kwargs)

    def attempt_local_recovery(self, drone, step, outcome):
        self.trace.emit("recovery_check", phase="recovery", summary=f"Checking local recovery for {step.rendered}")
        recovered = self.monitor.attempt_local_recovery(drone, step, outcome)
        if recovered is not None:
            self.trace.emit("local_recovery", phase="recovery", summary=recovered.reason,
                            success=recovered.success, action=recovered.recovery_action)
        return recovered


def install_trace(runner, trace):
    original_plan = runner._plan_with_cache
    original_execute = runner.execute_dsl_stepwise
    original_review = runner.review_dsl

    def review(*args, **kwargs):
        trace.emit("review_start", phase="reviewing", summary="Reviewing the proposed flight plan before execution.",
                   draft_dsl=args[1] if len(args) > 1 else kwargs.get("dsl"))
        result = original_review(*args, **kwargs)
        trace.emit("review", phase="reviewing", summary=result.summary or "Plan review finished.", review=result.to_dict())
        return result

    def plan(**kwargs):
        trace.begin_plan(kwargs["plan_source"], kwargs["mission"], kwargs.get("conversation_history"),
                         runner._planner_context_enabled(kwargs["args"]))
        dsl, timing = original_plan(**kwargs)
        rejection = kwargs["mission"].last_plan_review.get("revision_rejected")
        if rejection:
            trace.emit("review_revision_rejected", phase="planned", summary=rejection)
        trace.plan_ready(dsl)
        return dsl, timing

    def execute(dsl_code, drone, mission=None, monitor=None, vars=None, *, dry_run=False, plan_source="initial", cancel_event=None):
        if mission is not None and monitor is not None and not dry_run:
            mission = TracedMission(mission, trace)
            monitor = TracedMonitor(monitor, trace)
        report = original_execute(dsl_code, drone, mission=mission, monitor=monitor, vars=vars,
                                  dry_run=dry_run, plan_source=plan_source, cancel_event=cancel_event)
        if report.success and not dry_run:
            trace.emit("steps_finished", phase="checking", summary="Flight steps finished. Waiting for the episode's independent checks.")
        return report

    runner._plan_with_cache = plan
    runner.execute_dsl_stepwise = execute
    runner.review_dsl = review
