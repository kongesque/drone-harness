"""One flight session: plan, review, approve, fly, and report, with an event log.

The session owns all mission state and safety decisions; a UI only reads
`snapshot()` / `events_after()` and sends requests. Event type names follow
`docs/event-contract.md` at the repository root so a future UI bridge can map
them, but the payloads are not yet validated against that contract.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import itertools
import json
import math
from pathlib import Path
import queue
import threading
import time

from drone_harness.drone.driver import DroneError, TelloDriver
from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, compile_plan
from drone_harness.flight.executor import execute

PRESETS = {
    "hop": ("Take off & land", "tk(1);hv(2);ld;"),
    "forward_back": ("Forward & back", "tk(1);mf(1);mb(1);ld;"),
    "square": ("Fly a square", "tk(1);sq(1);ld;"),
}
PROMPT_TIMEOUT_S = 120
MAX_QUESTIONS = 2


class Busy(RuntimeError):
    pass


@dataclass
class Run:
    id: int
    text: str
    source: str                       # "operator", "preset", or "dsl"
    phase: str = "planning"           # planning | reviewing | awaiting_reply | awaiting_approval | executing | finished
    summary: str = "Planning…"
    plan: str | None = None
    steps: list[dict] = field(default_factory=list)
    result: str | None = None         # completed | failed | cancelled | rejected
    review: dict | None = None
    started: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "source": self.source, "phase": self.phase,
                "summary": self.summary, "plan": self.plan, "steps": self.steps, "result": self.result,
                "review": self.review, "started": self.started}


class EventLog:
    def __init__(self, limit: int = 2000):
        self._lock = threading.Lock()
        self._events: deque[dict] = deque(maxlen=limit)
        self._seq = itertools.count(1)
        self._t0 = time.monotonic()
        self._listeners: list = []

    def subscribe(self, listener) -> None:
        """Call `listener(event)` for every later event, in the emitting thread and in seq order."""
        with self._lock:
            self._listeners.append(listener)

    def unsubscribe(self, listener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def emit(self, type_: str, **data) -> dict:
        with self._lock:
            event = {"type": type_, "seq": next(self._seq), "t": int((time.monotonic() - self._t0) * 1000),
                     "time": time.time(), **data}
            self._events.append(event)
            # Listeners run under the lock so they see events in order. They must not emit.
            for listener in self._listeners:
                try:
                    listener(event)
                except Exception:  # a broken listener must never stop a flight
                    pass
            return event

    def after(self, seq: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._events if e["seq"] > seq]

    def recent(self, count: int) -> list[dict]:
        with self._lock:
            return list(self._events)[-count:]


def _describe(event: dict) -> str:
    kind = event["type"]
    if kind == "task.started":
        return f"Step {event['index'] + 1}: {event['command']}"
    if kind == "verify.result":
        return f"{event['command']} {event['status']}: {event['reason']}"
    return event.get("summary") or event.get("text") or kind


class FlightSession:
    def __init__(self, drone: TelloDriver, *, planner=None, envelope: Envelope | None = None,
                 require_approval: bool = False, review: bool = True, runtime_dir: Path | None = None,
                 interactive: bool = True, one_shot: bool = False):
        """`interactive=False` fails a run instead of waiting for an operator's answer.
        `one_shot=True` flies the first plan as drafted: no review and no replanning."""
        self.drone = drone
        self.planner = planner
        self.envelope = envelope or Envelope()
        self.require_approval = require_approval
        self.review_enabled = review and not one_shot
        self.interactive = interactive
        self.plan_attempts = 1 if one_shot else 4
        self.events = EventLog()
        self.history: list[dict] = []
        self.run: Run | None = None
        self.prompt: dict | None = None
        self._lock = threading.RLock()
        self._jobs: queue.Queue = queue.Queue(maxsize=1)
        self._reply: queue.Queue = queue.Queue(maxsize=1)
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self._busy = False
        self._run_ids = itertools.count(1)
        self._prompt_ids = itertools.count(1)
        self._call_ids = itertools.count(1)
        self._holding = False
        self._telemetry: dict = {}
        self._land_requested = False
        self.folder = None
        if runtime_dir is not None:
            self.folder = runtime_dir / "runs" / datetime.now().strftime("%Y%m%d_%H%M%S")
            self.folder.mkdir(parents=True, exist_ok=True)
        self.events.emit("session.started", mode=drone.kind, summary=f"Session started ({'simulator' if drone.kind == 'sim' else 'RoboMaster TT'})",
                         limits=vars(self.envelope), llm=planner is not None, require_approval=require_approval)
        self._worker = threading.Thread(target=self._work, name="flight-session", daemon=True)
        self._sampler = threading.Thread(target=self._sample, name="telemetry", daemon=True)
        self._worker.start()
        self._sampler.start()

    # ---- requests from a UI --------------------------------------------------
    def submit(self, text: str):
        text = text.strip()
        if text.startswith("/dsl "):
            return self._enqueue(text, "dsl", text[5:].strip())
        if self.planner is None:
            raise Busy("Natural-language planning needs DEEPSEEK_API_KEY in .env. Use a preset or /dsl <plan>.")
        return self._enqueue(text, "operator", None)

    def run_preset(self, name: str):
        if name not in PRESETS:
            raise KeyError(name)
        label, dsl = PRESETS[name]
        return self._enqueue(label, "preset", dsl)

    def reply(self, prompt_id: int, *, text: str | None = None, approve: bool | None = None):
        with self._lock:
            prompt = self.prompt
            if not prompt or prompt["id"] != prompt_id or prompt.get("answered"):
                raise Busy("That request is no longer waiting for an answer")
            if prompt["kind"] == "question" and not (text and text.strip()):
                raise ValueError("Enter an answer")
            if prompt["kind"] == "approval" and approve is None:
                raise ValueError("Approve or reject the plan")
            prompt["answered"] = True
            self._reply.put({"text": (text or "").strip(), "approve": approve})

    def land(self):
        """Cancel the current run and land. Safe to call at any time."""
        self._land_requested = True
        self._holding = False
        self._cancel.set()
        self._wake_prompt()
        self.events.emit("safety.state", state="landing", source="ui", summary="Landing requested")
        if self._busy:
            # Interrupt the move in flight (SDK `stop`) instead of waiting for it to finish.
            threading.Thread(target=self.drone.halt, name="halt", daemon=True).start()
        else:
            try:
                self._enqueue_internal(("land",))
            except Busy:
                pass  # the worker lands after the queued job

    def hold(self):
        """Cancel the current run and hover in place. New runs wait for `release()`."""
        self._holding = True
        self._cancel.set()
        self._wake_prompt()
        self.events.emit("safety.state", state="holding", source="ui", summary="Holding position")
        if self._busy:
            # Interrupt the move in flight (SDK `stop`): the drone hovers where it is.
            threading.Thread(target=self.drone.halt, name="halt", daemon=True).start()

    def release(self):
        """End a hold. The cancelled run does not resume; the next request flies."""
        if not self._holding:
            raise Busy("The drone is not holding")
        self._holding = False
        self.events.emit("safety.state", state="normal", source="ui", summary="Hold released")

    @property
    def holding(self) -> bool:
        return self._holding

    def emergency(self):
        """Stop the motors now, without waiting for the current command."""
        self._holding = False
        self._cancel.set()
        self._wake_prompt()
        self.drone.emergency()
        self.events.emit("safety.state", state="killed", source="ui", summary="Emergency stop: motors off")

    def close(self):
        self._stop.set()
        self._cancel.set()
        self._wake_prompt()
        self._worker.join(timeout=30)
        self.drone.close()

    # ---- state for a UI ------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy

    def events_after(self, seq: int) -> list[dict]:
        return self.events.after(seq)

    def snapshot(self) -> dict:
        t = dict(self._telemetry) or self.drone.telemetry()
        yaw = t.get("yaw") or 0.0
        with self._lock:
            prompt = dict(self.prompt) if self.prompt else None
            run = self.run.to_dict() if self.run else None
        return {
            "mode": self.drone.kind, "connected": t.get("connected", False), "fresh": t.get("fresh", False),
            "flying": t.get("flying", False), "battery": t.get("battery"), "height": t.get("z"),
            "yaw": t.get("yaw"), "speed": t.get("speed"), "tof": t.get("tof_m"),
            "temperature": t.get("temperature_c"), "flight_time": t.get("flight_time_s"),
            "expansion": t.get("expansion"),
            # Viewer frame: x = right of takeoff heading, y = up, z = backward.
            "position": [t.get("y", 0.0), t.get("z", 0.0), -t.get("x", 0.0)],
            "attitude": [math.radians(t.get("roll", 0)), math.radians(t.get("pitch", 0)), math.radians(yaw)],
            "trail": [[y, z, -x] for x, y, z in list(self.drone.trail)],
            "busy": self._busy, "llm": self.planner is not None, "require_approval": self.require_approval,
            "limits": vars(self.envelope), "presets": {k: v[0] for k, v in PRESETS.items()},
            "run": run, "prompt": prompt,
            "log": [{"seq": e["seq"], "time": e["time"], "type": e["type"], "summary": _describe(e)}
                    for e in self.events.recent(40) if e["type"] != "telemetry.sample"],
            "last_seq": (self.events.recent(1) or [{"seq": 0}])[0]["seq"],
        }

    # ---- internals -----------------------------------------------------------
    def _enqueue(self, text: str, source: str, dsl: str | None):
        if self._holding:
            raise Busy("The drone is holding. Resume before giving a new command.")
        if self._busy:
            raise Busy("The drone is busy with another request")
        self._enqueue_internal(("run", text, source, dsl))

    def _enqueue_internal(self, job):
        try:
            self._jobs.put_nowait(job)
        except queue.Full:
            raise Busy("A request is already queued") from None
        self._busy = True

    def _wake_prompt(self):
        with self._lock:
            if self.prompt and not self.prompt.get("answered"):
                self.prompt["answered"] = True
                try:
                    self._reply.put_nowait(None)
                except queue.Full:
                    pass

    def _sample(self):
        while not self._stop.wait(0.1):
            try:
                self._telemetry = self.drone.telemetry()
            except Exception:
                continue
            while self.drone.notices:
                self.events.emit("system.notice", level="warning", summary=self.drone.notices.popleft())

    def _work(self):
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            self._busy = True
            if job[0] != "land":
                self._cancel.clear()
            try:
                if job[0] == "run":
                    self._mission(*job[1:])
            except Exception as exc:  # keep the session alive; report the failure
                self.events.emit("system.notice", level="error", summary=f"Unexpected error: {exc}")
            finally:
                with self._lock:
                    self.prompt = None
                if self._land_requested or job[0] == "land":
                    self._land_requested = False
                    self._land()
                self._busy = False

    def _land(self):
        if not self.drone.flying:
            self.events.emit("safety.state", state="normal", source="supervisor", summary="Already landed")
            return
        try:
            self.drone.land()
            self.events.emit("safety.state", state="normal", source="supervisor", summary="Landed")
        except DroneError as exc:
            self.events.emit("system.notice", level="error", summary=f"Landing failed: {exc}")

    def _pose(self) -> PoseState:
        x, y = self.drone.position()
        return PoseState(self.drone.flying, x, y, self.drone.height() or 0.0, self.drone.yaw() or 0.0)

    def _state_for_planner(self) -> dict:
        p = self._pose()
        return {"flying": p.flying, "height_m": round(p.z, 2), "heading_deg_from_takeoff": round(p.yaw),
                "position_m_from_takeoff": {"forward": round(p.x, 2), "right": round(p.y, 2)},
                "battery_percent": self.drone.battery()}

    def _update(self, run: Run, **fields):
        with self._lock:
            for key, value in fields.items():
                setattr(run, key, value)

    def _ask(self, run: Run, kind: str, text: str, plan: str | None = None) -> dict | None:
        """Show a question or approval request and wait for the operator."""
        with self._lock:
            while not self._reply.empty():
                self._reply.get_nowait()
            self.prompt = {"id": next(self._prompt_ids), "kind": kind, "text": text, "plan": plan,
                           "deadline": time.time() + PROMPT_TIMEOUT_S}
        self._update(run, phase="awaiting_reply" if kind == "question" else "awaiting_approval", summary=text)
        try:
            answer = self._reply.get(timeout=PROMPT_TIMEOUT_S)
        except queue.Empty:
            answer = None
        with self._lock:
            self.prompt = None
        if answer is None or self._cancel.is_set():
            return None
        return answer

    def _finish(self, run: Run, result: str, summary: str):
        self._update(run, phase="finished", result=result, summary=summary)
        self.events.emit("run.finished", runId=run.id, outcome=result, summary=summary)
        if self.folder:
            record = {**run.to_dict(), "history": self.history[-20:]}
            (self.folder / f"run_{run.id:03d}.json").write_text(json.dumps(record, indent=2, default=str))

    def _llm_started(self, run: Run, purpose: str) -> int:
        call_id = next(self._call_ids)
        self.events.emit("llm.call_started", runId=run.id, callId=call_id, purpose=purpose,
                         summary=f"{purpose.capitalize()} request sent")
        return call_id

    def _llm_failed(self, run: Run, call_id: int, purpose: str, exc: Exception):
        self.events.emit("llm.call_finished", runId=run.id, callId=call_id, purpose=purpose, outcome="error",
                         summary=f"{purpose.capitalize()} request failed: {exc}")

    def _llm_event(self, run: Run, call, call_id: int | None = None):
        if call:
            self.events.emit("llm.call_finished", runId=run.id, callId=call_id, outcome="ok",
                             purpose=call.purpose, model=call.model,
                             latency_ms=call.latency_ms, prompt_tokens=call.prompt_tokens,
                             completion_tokens=call.completion_tokens,
                             summary=f"{call.purpose.capitalize()} answered in {call.latency_ms / 1000:.1f} s")

    def _plan(self, run: Run) -> str | None:
        """Draft, check, and review a plan. Returns DSL, or None after finishing the run."""
        task, feedback, questions = run.text, None, 0
        for _ in range(self.plan_attempts):
            if self._cancel.is_set():
                return None
            self._update(run, phase="planning", summary="Planning…")
            call_id = self._llm_started(run, "plan")
            try:
                draft = self.planner.plan(task, self._state_for_planner(), self.history, feedback)
            except Exception as exc:
                self._llm_failed(run, call_id, "plan", exc)
                self._finish(run, "failed", f"Planner request failed: {exc}")
                return None
            self._llm_event(run, draft.call, call_id)
            if draft.kind == "question":
                question = draft.text
            else:
                try:
                    check_plan(compile_plan(draft.text), self._pose(), self.envelope)
                except PlanError as exc:
                    self.events.emit("plan.rejected", runId=run.id, dsl=draft.text, reason=str(exc),
                                     summary=f"Plan {draft.text} rejected: {exc}")
                    feedback = str(exc)
                    continue
                dsl, question = draft.text, None
                if self.review_enabled:
                    self._update(run, phase="reviewing", plan=dsl, summary="Reviewing the plan…")
                    call_id = self._llm_started(run, "review")
                    try:
                        review = self.planner.review(task, dsl, self._state_for_planner(), self.history)
                    except Exception as exc:
                        review = None
                        self._llm_failed(run, call_id, "review", exc)
                        self.events.emit("system.notice", level="warning", summary=f"Plan review skipped: {exc}")
                    if review:
                        self._llm_event(run, review.call, call_id)
                        self._update(run, review=review.to_dict())
                        if review.requires_clarification and review.clarification_question:
                            question = review.clarification_question
                        elif review.revised_dsl:
                            try:
                                check_plan(compile_plan(review.revised_dsl), self._pose(), self.envelope)
                                self.events.emit("plan.revised", runId=run.id, before=dsl, dsl=review.revised_dsl,
                                                 summary=f"Review revised the plan: {review.summary}")
                                dsl = review.revised_dsl
                            except PlanError as exc:
                                self.events.emit("system.notice", level="info",
                                                 summary=f"Kept the original plan; the revision was invalid ({exc})")
                if question is None:
                    self.history.append({"role": "user", "content": task})
                    return dsl
            if not self.interactive:
                self.events.emit("message.agent", runId=run.id, text=question, summary=f"Question: {question}")
                self._finish(run, "failed", f"Asked for clarification with no operator present: {question}")
                return None
            if questions >= MAX_QUESTIONS:
                self._finish(run, "failed", f"Still unclear after {MAX_QUESTIONS} questions: {question}")
                return None
            questions += 1
            self.events.emit("message.agent", runId=run.id, text=question, summary=f"Question: {question}")
            answer = self._ask(run, "question", question)
            if answer is None:
                self._finish(run, "cancelled", "No answer was given; nothing was flown.")
                return None
            self.events.emit("message.user", runId=run.id, text=answer["text"], summary=f"Answer: {answer['text']}")
            self.history += [{"role": "user", "content": task}, {"role": "assistant", "content": f'l("{question}");'}]
            task, feedback = answer["text"], None
        self._finish(run, "failed", f"No valid plan after several attempts. Last problem: {feedback}")
        return None

    def _mission(self, text: str, source: str, dsl: str | None):
        run = Run(next(self._run_ids), text, source)
        with self._lock:
            self.run = run
        self.events.emit("run.started", runId=run.id, instruction=text, source=source, summary=f"New request: {text}")
        if dsl is None:
            dsl = self._plan(run)
            if dsl is None:
                return
        else:
            self.history.append({"role": "user", "content": text if source == "dsl" else f"{text} ({dsl})"})
        try:
            steps = compile_plan(dsl)
            check_plan(steps, self._pose(), self.envelope)
        except PlanError as exc:
            self._update(run, plan=dsl)
            self._finish(run, "rejected", f"Plan rejected: {exc}")
            return
        self._update(run, plan=dsl, steps=[{"command": s.rendered, "status": "pending", "reason": ""} for s in steps])
        self.events.emit("plan.created", runId=run.id, dsl=dsl, tasks=[s.rendered for s in steps],
                         summary=f"Plan: {dsl}")
        if self.require_approval and source != "preset":
            answer = self._ask(run, "approval", "Nothing flies until you approve.", plan=dsl)
            if not answer or not answer.get("approve"):
                self._finish(run, "cancelled", "Plan not approved; nothing was flown.")
                return
        self.events.emit("plan.approved", runId=run.id, by="operator" if self.require_approval else "auto",
                         summary="Plan approved" if self.require_approval else "Plan approved automatically")
        self._update(run, phase="executing", summary="Flying…")

        def on_event(kind, **data):
            index = data.get("index")
            with self._lock:
                if index is not None and index < len(run.steps):
                    if kind == "task.started":
                        run.steps[index].update(status="running")
                    elif kind in ("verify.result", "task.cancelled"):
                        run.steps[index].update(status=data.get("status", "cancelled"), reason=data.get("reason", ""),
                                                corrected=data.get("corrected", False))
            self.events.emit(kind, runId=run.id, **data)

        report = execute(self.drone, steps, cancel=self._cancel, emit=on_event)
        done = [r.step.rendered for r in report.results if r.ok]
        if report.success:
            unverified = sum(r.status == "unverified" for r in report.results)
            note = (f" The drone confirmed {unverified} horizontal move{'s' if unverified > 1 else ''}; "
                    "the TT cannot measure horizontal distance." if unverified else "")
            summary = ("Done. The drone is hovering and ready for your next command." if self.drone.flying
                       else "Done. The drone has landed.") + note
            self._finish(run, "completed", summary)
        else:
            failed = report.failed
            if failed.status == "cancelled" or self._cancel.is_set():
                summary = "Stopped by the operator."
                result = "cancelled"
            else:
                summary = f"Stopped at {failed.step.rendered} {failed.reason}."
                result = "failed"
            if self.drone.flying:
                summary += " Landing now." if self._land_requested else \
                    " The drone is hovering. Give a new command or press Land."
            self._finish(run, result, summary)
        self.history.append({"role": "assistant",
                             "content": f"Executed: {''.join(done) or 'nothing'}. Outcome: {run.result}. {run.summary}"})
