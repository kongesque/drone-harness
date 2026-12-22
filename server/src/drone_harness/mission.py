"""One flight session: plan, review, approve, fly, and report, with an event log.

The session owns all mission state and safety decisions. The API bridge
translates its internal event log into the React UI's event contract in
`docs/event-contract.md` at the repository root.
"""
from __future__ import annotations

from collections import deque
import csv
from dataclasses import dataclass, field, replace
from datetime import datetime
import itertools
import json
from pathlib import Path
import queue
import threading
import time

from drone_harness.drone.driver import DroneError, TelloDriver
from drone_harness.drone.pads import PAD_SIZE_M
from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, check_takeoffs, compile_plan
from drone_harness.flight.executor import ExecutionReport, execute
from drone_harness.planner.llm import Draft, LLMError
from drone_harness.planner.situation import made_up
from drone_harness.flight.limits import check_limits

PRESETS = {
    "hop": ("Take off & land", "tk(1);hv(2);ld;"),
    "forward_back": ("Forward & back", "tk(1);mf(1);mb(1);ld;"),
    "square": ("Fly a square", "tk(1);sq(1);ld;"),
}
PROMPT_TIMEOUT_S = 120
MAX_QUESTIONS = 2
SECOND_LOOKS = 2         # how often the second look may write a plan, the first time included
# What happens when a step fails: nothing is checked (simulator only); the executor's own rules
# correct or resend it, then the plan stops; or the rules once and then the LLM replans.
STRATEGIES = ("open_loop", "rule_based", "llm_replan")
MAX_RECOVERIES = 2       # recovery plans flown per run
# How often the rules may fix one step when rule_based is chosen in the simulator: as many tries as
# llm_replan gets (one by the rules, then the LLM's), so comparing them compares the methods. Everywhere
# else, the real drone included, the rules fix a step once.
SIM_RULE_FIXES = 1 + MAX_RECOVERIES
NOTHING_FLOWN = "Nothing was flown."
# Raw state packet fields written to state.csv during a TT flight, in the SDK's units: `h` and `tof` in
# cm, `baro` in m, velocities in dm/s, angles in degrees, temperatures in °C, `time` in s of flight. Then the
# mission pad: `mid` the pad in view (-1 none, -2 detection off), `x`, `y`, `z` in cm on it, `mpry` its
# "pitch,roll,yaw" in degrees.
STATE_LOG_FIELDS = ("h", "tof", "baro", "vgx", "vgy", "vgz", "pitch", "roll", "yaw", "bat", "templ", "temph",
                    "time", "mid", "x", "y", "z", "mpry")
STATE_LOG_HEADER = ("clock", "run", "step", "flying", "height_m", "h_offset_m", *STATE_LOG_FIELDS)
STATE_LOG_TAIL_S = 3.0  # recording goes on this long after a run or flight ends, to catch the landing


class Busy(RuntimeError):
    pass


class _Cancelled(Exception):
    """The operator stopped the run while a model call was still waiting for its reply."""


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
    recoveries: list[dict] = field(default_factory=list)  # each failed step the LLM was told about, and its plan
    model: str = ""                   # the model that plans it; empty when none does
    effort: str = "instant"           # how long the model thinks before it answers
    started: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "source": self.source, "phase": self.phase,
                "summary": self.summary, "plan": self.plan, "steps": self.steps, "result": self.result,
                "review": self.review, "recoveries": self.recoveries, "model": self.model, "effort": self.effort, "started": self.started}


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


class FlightSession:
    def __init__(self, drone: TelloDriver, *, planner=None, envelope: Envelope | None = None,
                 require_approval: bool | None = False, review: bool = True, runtime_dir: Path | None = None,
                 interactive: bool = True, one_shot: bool = False, strategy: str | None = None):
        """`interactive=False` fails a run instead of waiting for an operator's answer.
        `one_shot=True` flies the first plan as drafted: no review and no replanning.
        `strategy` is one of STRATEGIES. None replans in the simulator and not on the real drone,
        where it has to be asked for.
        `require_approval=None` follows Settings (see `require_approval`)."""
        self.rule_fixes = SIM_RULE_FIXES if strategy == "rule_based" and drone.kind == "sim" else 1
        if strategy is None:
            strategy = "llm_replan" if drone.kind == "sim" and not one_shot else "rule_based"
        if strategy not in STRATEGIES:
            raise ValueError(f"Unknown strategy {strategy!r}; choose from {', '.join(STRATEGIES)}")
        if strategy == "open_loop" and drone.kind != "sim":
            raise ValueError("Open loop is for the simulator only: the real drone always checks its steps.")
        self.strategy = strategy
        self.drone = drone
        self.planner = planner
        self.envelope = envelope or Envelope()
        self._limit_drone()
        self._approval = require_approval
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
        self._halting: threading.Thread | None = None  # a hold's or landing's `stop`, sent off the worker
        self._run_ids = itertools.count(1)
        self._prompt_ids = itertools.count(1)
        self._call_ids = itertools.count(1)
        self._holding = False
        self._landing_failed = False  # the hold after a landing that got no reply
        self._land_requested = False
        self._state_log_until = 0.0
        self.folder = None
        if runtime_dir is not None:
            self.folder = runtime_dir / "runs" / datetime.now().strftime("%Y%m%d_%H%M%S")
            self.folder.mkdir(parents=True, exist_ok=True)
        self.events.emit("session.started", mode=drone.kind, summary=f"Session started ({'simulator' if drone.kind == 'sim' else 'RoboMaster TT'})",
                         limits=dict(vars(self.envelope)), llm=planner is not None,
                         require_approval=self.require_approval)
        self._worker = threading.Thread(target=self._work, name="flight-session", daemon=True)
        self._sampler = threading.Thread(target=self._sample, name="telemetry", daemon=True)
        self._worker.start()
        self._sampler.start()

    @property
    def require_approval(self) -> bool:
        """Whether each plan waits for the operator's approval. Fixed when the session was made
        with True or False; with None, the drone asks unless Settings turned Approve plans off,
        and the simulator never asks."""
        if self._approval is None:
            return self.drone.kind == "tt" and self.envelope.approve_plans
        return self._approval

    # ---- requests from a UI --------------------------------------------------
    def set_limits(self, changes: dict):
        """Change flight limits (Envelope fields). The envelope is shared, so the planner and later
        sessions use them too. Never while something is running or flying."""
        with self._lock:
            if self._busy or self.drone.flying:
                raise Busy("Finish the mission and land before changing the limits.")
            check_limits(replace(self.envelope, **changes))
            speed = changes.get("speed_cm_s")
            if speed is not None and speed != self.drone.speed_cm_s:
                self.drone.set_speed(speed)  # first, so a drone that refuses leaves every limit as it was
            for name, value in changes.items():
                setattr(self.envelope, name, value)
            self._limit_drone()
            self.events.emit("safety.limits", summary="Flight limits changed", limits=dict(vars(self.envelope)))

    def _limit_drone(self):
        """Hand the drone the limits it enforces itself, in flight."""
        self.drone.min_takeoff_battery = self.envelope.min_battery_pct
        self.drone.land_battery = self.envelope.land_battery_pct
        self.drone.max_height_m = self.envelope.max_height_m
        self.drone.mission_pads = self.envelope.mission_pads
        self.drone.pad_spacing_m = self.envelope.pad_gap_m + PAD_SIZE_M  # from centre to centre
        lay_pads = getattr(self.drone.tello, "lay_pads", None)
        if lay_pads is not None:  # the simulator: pads on its floor as Settings describes them
            lay_pads(self.drone.pad_spacing_m if self.envelope.mission_pads else None)

    def submit(self, text: str, *, effort: str | None = None, model: str | None = None):
        """`effort` is the model's thinking level for this run and `model`
        the model that plans it; None keeps the server's setting."""
        text = text.strip()
        if text.startswith("/dsl "):
            return self._enqueue(text, "dsl", text[5:].strip())
        if self.planner is None:
            raise Busy("Planning needs DEEPSEEK_API_KEY in server/.env. Without it, type a plan: /dsl tk(1);ld;")
        if model is not None:
            self.planner.with_model(model)  # refuse an unknown one now, not once the run has started
        return self._enqueue(text, "operator", None, effort, model)

    def submit_plan(self, text: str, dsl: str):
        """Fly `dsl` as the plan for the request `text`, as if the planner had drafted it: a failed
        step still goes to the LLM. For experiments that need every flight to start from one plan."""
        return self._enqueue(text, "operator", dsl)

    def run_preset(self, name: str):
        if name not in PRESETS:
            raise KeyError(name)
        label, dsl = PRESETS[name]
        return self._enqueue(label, "preset", dsl)

    def reply(self, prompt_id: int, *, text: str | None = None, approve: bool | None = None, skip: bool = False):
        with self._lock:
            prompt = self.prompt
            if not prompt or prompt["id"] != prompt_id or prompt.get("answered"):
                raise Busy("That request is no longer waiting for an answer")
            if skip and prompt["kind"] != "question":
                raise ValueError("Only a question can be skipped")
            if prompt["kind"] == "question" and not skip and not (text and text.strip()):
                raise ValueError("Enter an answer")
            if prompt["kind"] == "approval" and approve is None:
                raise ValueError("Approve or reject the plan")
            prompt["answered"] = True
            self._reply.put({"text": (text or "").strip(), "approve": approve, "skip": skip})

    def land(self):
        """Cancel the current run and land. Safe to call at any time."""
        with self._lock:
            self._land_requested = True
            self._holding = False
            self._landing_failed = False
            self._cancel.set()
            busy = self._busy
            if busy:
                # Interrupt the move in flight (SDK `stop`) instead of waiting for it to finish.
                self._halt_in_flight()
        self._wake_prompt()
        self.events.emit("safety.state", state="landing", source="ui", summary="Landing requested")
        if not busy:
            try:
                self._enqueue_internal(("land",))
            except Busy:
                pass  # the worker lands after the queued job

    def hold(self):
        """Cancel the current run and hover in place. New runs wait for `release()`."""
        with self._lock:
            self._holding = True
            self._landing_failed = False  # this hold is the operator's: only release() ends it
            self._cancel.set()
            if self._busy:
                # Interrupt the move in flight (SDK `stop`): the drone hovers where it is.
                self._halt_in_flight()
        self._wake_prompt()
        self.events.emit("safety.state", state="holding", source="ui", summary="Holding position")

    def _halt_in_flight(self):
        """Send `stop` for the command in flight, off this thread (the caller holds the lock). The
        worker waits for it before its own next command: a `stop` sent late would cut that short
        (the `land` it sends at once when a wait ends on the cancel, for one)."""
        self._halting = threading.Thread(target=self.drone.halt, name="halt", daemon=True)
        self._halting.start()

    def release(self):
        """End a hold. The cancelled run does not resume; the next request flies."""
        if not self._holding:
            raise Busy("The drone is not holding")
        self._holding = False
        self._landing_failed = False
        self.events.emit("safety.state", state="normal", source="ui", summary="Hold released")

    @property
    def holding(self) -> bool:
        return self._holding

    def emergency(self):
        """Stop the motors now, without waiting for the current command."""
        with self._lock:
            self._holding = False
            self._landing_failed = False
            self._cancel.set()
            try:
                self.drone.emergency()
            finally:
                self._wake_prompt()
            self._land_requested = False
            self.events.emit("safety.state", state="killed", source="ui", summary="Emergency stop sent")

    def close(self):
        self._stop.set()
        self._cancel.set()
        self._wake_prompt()
        self._worker.join(timeout=30)
        self.drone.close()

    # ---- session state ------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy

    def events_after(self, seq: int) -> list[dict]:
        return self.events.after(seq)

    # ---- internals -----------------------------------------------------------
    def _enqueue(self, text: str, source: str, dsl: str | None, effort: str | None = None,
                 model: str | None = None):
        with self._lock:
            if self.drone.emergency_requested:
                raise Busy("Emergency stop was used. Restart the flight server to fly again.")
            if self._holding:
                raise Busy("The drone is holding. Type /resume before giving a new command.")
            if self._busy:
                raise Busy("The drone is busy with another request")
            self._cancel.clear()
            self._enqueue_internal(("run", text, source, dsl, effort, model))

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
                self.drone.telemetry()
            except Exception:
                continue
            try:
                self._log_state()
            except OSError:
                pass  # a full disk must not stop the notices below
            while self.drone.notices:
                self.events.emit("system.notice", level="warning", summary=self.drone.notices.popleft())
            if self._landing_failed and not self.drone.flying:
                self._end_failed_landing()

    def _log_state(self):
        """Append the TT's raw state packet to state.csv in the session folder while a run flies or
        the drone is in the air, so a flight's heights can be checked afterwards: `h`, ToF and
        barometer side by side, from the ground before the takeoff to the ground after the landing."""
        if self.folder is None or self.drone.kind != "tt":
            return
        now = time.monotonic()
        flying = self.drone.flying
        run, step = self._running_step()
        if flying or run != "":
            self._state_log_until = now + STATE_LOG_TAIL_S
        elif now > self._state_log_until:
            return
        reading = self.drone.reading(STATE_LOG_FIELDS)
        if not reading["fresh"]:
            return
        state = reading["state"]
        height = self.drone.heights(state).best  # from the same packet as the raw fields
        path = self.folder / "state.csv"
        with path.open("a", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            if file.tell() == 0:
                writer.writerow(STATE_LOG_HEADER)
            writer.writerow((datetime.now().strftime("%H:%M:%S.%f")[:-3], run, step, int(flying),
                             "" if height is None else f"{height:.2f}", f"{self.drone.h_offset:.2f}",
                             *(state.get(k, "") for k in STATE_LOG_FIELDS)))

    def _running_step(self) -> tuple[int | str, str]:
        """The run being flown and its running step's command, or blanks."""
        with self._lock:
            run = self.run
            if run is None or run.phase != "executing":
                return "", ""
            return run.id, next((s["command"] for s in run.steps if s.get("status") == "running"), "")

    def _end_failed_landing(self):
        """The drone turned out to be on the ground after a landing that got no reply (it landed
        itself, or was switched off and on): the hold that asked for another /land is over."""
        with self._lock:
            if not self._landing_failed or self.drone.flying:
                return
            self._landing_failed = False
            self._holding = False
            self.events.emit("safety.state", state="normal", source="supervisor", summary="Landed")

    def _work(self):
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            self._busy = True
            try:
                if job[0] == "run":
                    self._mission(*job[1:])
            except Exception as exc:  # keep the session alive; report the failure
                self.events.emit("system.notice", level="error", summary=f"Unexpected error: {exc}")
            finally:
                with self._lock:
                    self.prompt = None
                    halting, self._halting = self._halting, None
                if halting is not None:
                    halting.join(timeout=5)  # its `stop` goes before the `land` below, not into it
                if self._land_requested or job[0] == "land":
                    self._land_requested = False
                    self._land()
                self._busy = False

    def _land(self):
        if not self.drone.flying:
            if not self.drone.emergency_requested:
                self.events.emit("safety.state", state="normal", source="supervisor", summary="Already landed")
            return
        try:
            self.drone.land()
            self.events.emit("safety.state", state="normal", source="supervisor", summary="Landed")
        except DroneError as exc:
            self.events.emit("system.notice", level="error", summary=f"Landing failed: {exc}")
            if self.drone.emergency_requested:
                return  # the emergency stop interrupted it, and already says so
            # Still in the air as far as anything knows. Leaving the state at "landing" would refuse
            # another /land, so hold: nothing new flies, and /land can be typed again. Under the lock,
            # so the sampler cannot report it landed before this says it failed.
            with self._lock:
                self._holding = True
                self._landing_failed = True
                self.events.emit("safety.state", state="holding", source="supervisor", summary="Landing failed")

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

    def _ask(self, run: Run, kind: str, text: str, plan: str | None = None,
             options: list[str] | None = None) -> dict | None:
        """Show a question or approval request and wait for the operator."""
        with self._lock:
            if self._cancel.is_set():
                return None
            while not self._reply.empty():
                self._reply.get_nowait()
            self.prompt = {"id": next(self._prompt_ids), "kind": kind, "text": text, "plan": plan,
                           "options": options or [], "deadline": time.time() + PROMPT_TIMEOUT_S}
            prompt_id = self.prompt["id"]
        self._update(run, phase="awaiting_reply" if kind == "question" else "awaiting_approval", summary=text)
        if kind == "question":
            # After the prompt is set, so an answer sent the moment the UI shows it is accepted.
            self.events.emit("question.asked", runId=run.id, questionId=prompt_id, text=text,
                             options=options or [], timeoutS=PROMPT_TIMEOUT_S, summary=f"Question: {text}")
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
            (self.folder / f"run_{run.id:03d}.json").write_text(json.dumps(record, indent=2, default=str),
                                                                encoding="utf-8")

    def _llm_started(self, run: Run, purpose: str) -> int:
        call_id = next(self._call_ids)
        self.events.emit("llm.call_started", runId=run.id, callId=call_id, purpose=purpose,
                         summary=f"{purpose.capitalize()} request sent")
        return call_id

    def _llm_failed(self, run: Run, call_id: int, purpose: str, exc: Exception):
        self.events.emit("llm.call_finished", runId=run.id, callId=call_id, purpose=purpose, outcome="error",
                         error="empty" if isinstance(exc, LLMError) else "request",
                         summary=f"{purpose.capitalize()} request failed: {exc}")

    def _llm_event(self, run: Run, call, call_id: int | None = None, *, valid: bool = True):
        if call:
            self.events.emit("llm.call_finished", runId=run.id, callId=call_id, outcome="ok",
                             purpose=call.purpose, model=call.model,
                             latency_ms=call.latency_ms, prompt_tokens=call.prompt_tokens,
                             completion_tokens=call.completion_tokens, valid=valid,
                             summary=f"{call.purpose.capitalize()} answered in {call.latency_ms / 1000:.1f} s")

    def _await(self, call):
        """Run a model call, but stop waiting as soon as the operator cancels, so that Land and Hold
        never wait for a model that is still thinking. The abandoned request finishes on its own
        thread and its answer is thrown away."""
        done: queue.Queue = queue.Queue(maxsize=1)

        def work():
            try:
                done.put((call(), None))
            except Exception as exc:
                done.put((None, exc))

        threading.Thread(target=work, name="model-call", daemon=True).start()
        with self.drone.real_time():
            while not self._cancel.is_set():
                try:
                    value, error = done.get(timeout=0.05)
                except queue.Empty:
                    continue
                if error is not None:
                    raise error
                return value
        raise _Cancelled("stopped by the operator")

    def _ask_model(self, run: Run, purpose: str, call):
        """One model call with its events. Raises what the call raised, or _Cancelled."""
        call_id = self._llm_started(run, purpose)
        try:
            answer = self._await(call)
        except Exception as exc:
            self._llm_failed(run, call_id, purpose, exc)
            raise
        self._llm_event(run, answer.call, call_id, valid=getattr(answer, "valid", True))
        return answer

    def _reviewed(self, run: Run, planner, dsl: str, report: dict) -> tuple[str, str | None]:
        """Have the LLM review a checked recovery plan. The plan to fly (its revision, if that passes the
        check too) and the question to ask first, if any. A review that fails keeps the plan."""
        if not self.review_enabled:
            return dsl, None
        self._update(run, phase="reviewing", summary="Reviewing the plan…")
        state, history = self._state_for_planner(), list(self.history)
        try:
            review = self._ask_model(run, "review", lambda: planner.review(run.text, dsl, state, history, report))
        except _Cancelled:
            raise
        except Exception as exc:
            self.events.emit("system.notice", level="warning", summary=f"Plan review skipped: {exc}")
            return dsl, None
        if review.requires_clarification and review.clarification_question:
            return dsl, review.clarification_question
        if review.revised_dsl:
            try:
                check_plan(compile_plan(review.revised_dsl), self._pose(), self.envelope)
                self.events.emit("plan.revised", runId=run.id, before=dsl, dsl=review.revised_dsl,
                                 summary=f"Review revised the plan: {review.summary}")
                return review.revised_dsl, None
            except PlanError as exc:
                self.events.emit("system.notice", level="info",
                                 summary=f"Kept the original plan; the revision was invalid ({exc})")
        return dsl, None

    def _refused(self, dsl: str) -> str | None:
        """Why the flight-area check refuses a plan from here, or None."""
        try:
            check_plan(compile_plan(dsl), self._pose(), self.envelope)
        except PlanError as exc:
            return str(exc)
        return None

    def _reject(self, run: Run, dsl: str, reason: str):
        self.events.emit("plan.rejected", runId=run.id, dsl=dsl, reason=reason,
                         summary=f"Plan {dsl} rejected: {reason}")

    def _second_look(self, run: Run, planner, task: str, first: Draft, problem: str | None) -> tuple[Draft, str | None]:
        """Plan the request a second time, from the situation worked out in words, and choose. The second
        plan is flown if the check accepts it; without such a plan, the first one is. If the first look
        asked a question, it is asked unless the second look plans the request from what was said.
        Returns the plan or question, and why it cannot be flown (`problem` says so of the first)."""
        self._update(run, phase="reviewing", summary="Checking the plan…")
        state, history, start, feedback = self._state_for_planner(), list(self.history), self._pose(), None
        for _ in range(SECOND_LOOKS):
            try:
                second = self._ask_model(run, "review", lambda: planner.second_look(task, state, history, feedback))
            except _Cancelled:
                raise
            except Exception as exc:
                self.events.emit("system.notice", level="warning", summary=f"Plan review skipped: {exc}")
                break
            self._update(run, review={"first": first.text, "second": second.text})
            if second.kind == "question":
                return first if first.kind == "question" else second, None
            try:
                steps = compile_plan(second.text)
                check_takeoffs(steps, start.flying)
                end = check_plan(steps, start, self.envelope).final
            except PlanError as exc:
                if first.kind == "question":
                    break
                self._reject(run, second.text, str(exc))
                feedback = f"{second.text} ({exc})"
                continue
            if first.kind == "question" and made_up(task, history, steps, start, end):
                break
            if first.kind == "plan" and problem is None and compile_plan(first.text) != steps:
                self.events.emit("plan.revised", runId=run.id, before=first.text, dsl=second.text,
                                 summary=f"Planned it again and changed {first.text} to {second.text}")
            return second, None
        return first, problem

    def _plan(self, run: Run) -> str | None:
        """Draft, check, and review a plan. Returns DSL, or None after finishing the run."""
        planner = self.planner.with_model(run.model).with_effort(run.effort)
        task, feedback, questions = run.text, None, 0
        for _ in range(self.plan_attempts):
            if self._cancel.is_set():
                return None
            self._update(run, phase="planning", summary="Planning…")
            state, history = self._state_for_planner(), list(self.history)
            try:
                draft = self._ask_model(run, "plan", lambda: planner.plan(task, state, history, feedback))
            except _Cancelled:
                return None
            except Exception as exc:
                self._finish(run, "failed", f"Planner request failed: {exc}")
                return None
            problem = self._refused(draft.text) if draft.kind == "plan" else None
            if problem:
                self._reject(run, draft.text, problem)
            if self.review_enabled and feedback is None:  # after that, a refused plan is corrected as it is
                try:
                    draft, problem = self._second_look(run, planner, task, draft, problem)
                except _Cancelled:
                    return None
            if problem:
                feedback = problem
                continue
            if draft.kind == "plan":
                self._update(run, plan=draft.text)
                self.history.append({"role": "user", "content": task})
                return draft.text
            question, options = draft.text, draft.options
            if not self.interactive:
                self.events.emit("message.agent", runId=run.id, text=question, summary=f"Question: {question}")
                self._finish(run, "failed", f"Asked for clarification with no operator present: {question}")
                return None
            if questions >= MAX_QUESTIONS:
                self._finish(run, "failed", f"Still unclear after {MAX_QUESTIONS} questions: {question}")
                return None
            questions += 1
            answer = self._ask(run, "question", question, options=options)
            if answer is None:
                summary = (NOTHING_FLOWN if self._cancel.is_set()
                           else f"No answer in {PROMPT_TIMEOUT_S // 60} minutes; nothing was flown.")
                self._finish(run, "cancelled", summary)
                return None
            if answer.get("skip"):
                self._finish(run, "cancelled", "The question was skipped; nothing was flown.")
                return None
            self.events.emit("message.user", runId=run.id, text=answer["text"], summary=f"Answer: {answer['text']}")
            self.history += [{"role": "user", "content": task}, {"role": "assistant", "content": f'l("{question}");'}]
            task, feedback = answer["text"], None
        self._finish(run, "failed", f"No valid plan after several attempts. Last problem: {feedback}")
        return None

    # ---- recovery from a failed step ----------------------------------------
    def _may_recover(self, run: Run, failed) -> bool:
        """Whether the LLM may be asked to go on after `failed`. Not when anything else stopped the
        run, when the drone no longer answers or has to land, or for a plan no model made."""
        if self.strategy != "llm_replan" or self.planner is None or run.source != "operator":
            return False
        if failed.status not in ("failed", "deviated") or self._cancel.is_set() or self.drone.emergency_requested:
            return False
        if not self.drone.telemetry_fresh:
            return False
        battery = self.drone.battery()
        if self.drone.flying:
            return battery is None or battery > self.envelope.land_battery_pct
        # On the ground, only a takeoff that never happened can be tried again. Otherwise the drone
        # came down, and nobody asked for another takeoff.
        return failed.step.name == "tk" and (battery is None or battery >= self.envelope.min_battery_pct)

    @staticmethod
    def _failure_report(run: Run, done: list, failed, remaining: list) -> dict:
        """What the harness knows of the failure, from the drone's own sensors only."""
        earlier = [{"command": r["failed"]["command"], "reason": r["failed"]["reason"], "recovery_plan": r["plan"]}
                   for r in run.recoveries]
        return {"original_plan": run.plan, **({"earlier_failures": earlier} if earlier else {}),
                "steps_done": [r.step.rendered for r in done],
                "failed_step": {"command": failed.step.rendered, "status": failed.status, "reason": failed.reason,
                                "expected": failed.expected, "observed": failed.observed,
                                "already_corrected_once": failed.corrected, "already_sent_twice": failed.resent},
                "steps_not_flown_yet": [step.rendered for step in remaining],
                "recovery_attempt": len(run.recoveries) + 1, "recovery_attempts_allowed": MAX_RECOVERIES}

    def _recovery_plan(self, run: Run, report: dict) -> tuple[str | None, str]:
        """Ask the LLM for a plan that goes on from a failed step; it passes the same check and review
        as any plan. The DSL, or None and why there is none. Raises _Cancelled."""
        planner = self.planner.with_model(run.model or self.planner.model).with_effort(run.effort)
        feedback = None
        for _ in range(self.plan_attempts):
            self._update(run, phase="planning", summary="A step failed. Replanning…")
            state, history = self._state_for_planner(), list(self.history)
            try:
                draft = self._ask_model(run, "recover",
                                        lambda: planner.recover(run.text, state, history, report, feedback))
            except _Cancelled:
                raise
            except Exception as exc:
                return None, f"the recovery request failed ({exc})"
            if draft.kind == "question":
                return None, f"the planner asked instead: {draft.text}"
            try:
                check_plan(compile_plan(draft.text), self._pose(), self.envelope)
            except PlanError as exc:
                self.events.emit("plan.rejected", runId=run.id, dsl=draft.text, reason=str(exc),
                                 summary=f"Recovery plan {draft.text} rejected: {exc}")
                feedback = str(exc)
                continue
            dsl, question = self._reviewed(run, planner, draft.text, report)
            return (None, f"the reviewer asked: {question}") if question else (dsl, "")
        return None, f"no valid recovery plan after several attempts (last problem: {feedback})"

    def _recover(self, run: Run, done: list, failed, remaining: list, kept: int) -> tuple[list | None, str]:
        """Get a recovery plan and, on the real drone or wherever plans need approval, the operator's
        approval of it. The new steps replace the run's after the first `kept` (the last of those
        failed). Its steps, or None and why the run ends here."""
        attempt = len(run.recoveries) + 1
        report = self._failure_report(run, done, failed, remaining)
        entry = {"attempt": attempt, "after_step": kept, "failed": failed.to_dict(), "plan": None}
        self._update(run, recoveries=[*run.recoveries, entry])
        self.events.emit("recovery.started", runId=run.id, attempt=attempt, report=report,
                         summary=f"{failed.step.rendered} failed: {failed.reason}. Asking for a recovery plan")
        try:
            dsl, why = self._recovery_plan(run, report)
        except _Cancelled:
            return None, ""
        if dsl is None:
            return None, why
        steps = compile_plan(dsl)
        entry["plan"] = dsl
        ask = self.require_approval or self.drone.kind == "tt"  # a recovery never flies the real drone unseen
        self._update(run, steps=[*run.steps[:kept], *({"command": s.rendered, "status": "pending", "reason": ""}
                                                       for s in steps)])
        self.events.emit("recovery.planned", runId=run.id, attempt=attempt, dsl=dsl, kept=kept, requiresApproval=ask,
                         reason=failed.reason, summary=f"Recovery plan: {dsl}")
        if ask:
            answer = self._ask(run, "approval", "A step failed. The drone hovers until you approve this new plan.",
                               plan=dsl)
            if not answer or not answer.get("approve"):
                return None, "" if self._cancel.is_set() else "the recovery plan was not approved"
        self.events.emit("plan.approved", runId=run.id, by="operator" if ask else "auto", recovery=attempt,
                         summary="Recovery plan approved" if ask else "Recovery plan approved automatically")
        return steps, ""

    def _whereabouts(self) -> str:
        """How a run that did not finish left the drone. It is saved, so it must stay true later; the
        message box says what can be typed next."""
        if self.drone.emergency_requested:
            return "Emergency stop sent."
        if not self.drone.flying:
            return "The drone is on the ground."
        if self._land_requested:
            return "The drone was told to land."
        return "The drone was left hovering."

    def _mission(self, text: str, source: str, dsl: str | None, effort: str | None = None,
                 model: str | None = None):
        run = Run(next(self._run_ids), text, source)
        if source == "operator":
            run.model = model or self.planner.model
            run.effort = effort or self.planner.effort
        with self._lock:
            self.run = run
        self.events.emit("run.started", runId=run.id, instruction=text, source=source,
                         model=run.model, effort=run.effort, summary=f"New request: {text}")
        if self._cancel.is_set():
            self._finish(run, "cancelled", NOTHING_FLOWN)
            return
        if dsl is None:
            dsl = self._plan(run)
            if dsl is None:
                if run.result is None and self._cancel.is_set():
                    self._finish(run, "cancelled", NOTHING_FLOWN)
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
        if self.require_approval:
            answer = self._ask(run, "approval", "Nothing flies until you approve.", plan=dsl)
            if not answer or not answer.get("approve"):
                summary = NOTHING_FLOWN if self._cancel.is_set() else "The plan was cancelled; nothing was flown."
                self._finish(run, "cancelled", summary)
                return
        self.events.emit("plan.approved", runId=run.id, by="operator" if self.require_approval else "auto",
                         summary="Plan approved" if self.require_approval else "Plan approved automatically")
        done: list = []      # results of the steps flown so far that went well
        base, tries, why = 0, 0, ""
        while True:
            report = self._fly(run, steps, base)
            done += [r for r in report.results if r.ok]
            failed = report.failed
            if failed is None or not self._may_recover(run, failed):
                break
            if tries == MAX_RECOVERIES:
                why = f"no more than {MAX_RECOVERIES} recoveries are tried"
                break
            tries += 1
            flown = len(report.results)
            recovery, why = self._recover(run, done, failed, steps[flown:], base + flown)
            if recovery is None:
                break
            wanted = [failed.step, *steps[flown:]]
            base, steps = base + flown, recovery
            if self._gave_up(wanted, recovery):
                why = "the planner chose to land instead of finishing"
        self._close_run(run, report, base, tries, why)
        done = [r.step.rendered for r in done]
        self.history.append({"role": "assistant",
                             "content": f"Executed: {''.join(done) or 'nothing'}. Outcome: {run.result}. {run.summary}"})

    def _fly(self, run: Run, steps: list, base: int) -> ExecutionReport:
        """Fly `steps`, which are the run's steps from number `base` on."""
        self._update(run, phase="executing", summary="Flying…")

        def on_event(kind, **data):
            if data.get("index") is not None:
                index = data["index"] = data["index"] + base
                with self._lock:
                    if index < len(run.steps):
                        if kind == "task.started":
                            run.steps[index].update(status="running")
                        elif kind in ("verify.result", "task.cancelled"):
                            run.steps[index].update(status=data.get("status", "cancelled"),
                                                    reason=data.get("reason", ""),
                                                    corrected=data.get("corrected", False))
            self.events.emit(kind, runId=run.id, **data)

        return execute(self.drone, steps, cancel=self._cancel, emit=on_event, check=self.strategy != "open_loop",
                       fixes=self.rule_fixes)

    @staticmethod
    def _gave_up(wanted: list, recovery: list) -> bool:
        """Whether a recovery plan only lands although more than a landing was left to fly."""
        ending = ("ld", "rtl", "l")
        return all(s.name in ending for s in recovery) and any(s.name not in ending for s in wanted)

    def _close_run(self, run: Run, report: ExecutionReport, base: int, tries: int, why: str):
        """End a run whose steps were flown. `why` says why the LLM did not get it finished."""
        if report.success and not why:
            unverified = sum(s["status"] == "unverified" for s in run.steps)
            # The outcome is shown on its own, so the summary says only what it adds.
            moves = f"{unverified} horizontal move{'s' if unverified > 1 else ''}"
            missing = (f"no mission pad measured {'them' if unverified > 1 else 'it'}" if self.drone.mission_pads
                       else "the TT cannot measure horizontal distance")
            note = f" {moves} could not be verified: {missing}." if unverified else ""
            if self.strategy == "open_loop":
                note = " Open loop: no step was checked."
            recovered = f" A failed step was replanned {'once' if tries == 1 else f'{tries} times'}." if tries else ""
            summary = ("The drone is hovering, ready for your next command." if self.drone.flying
                       else "The drone has landed.") + recovered + note
            self._finish(run, "completed", summary)
            return
        failed = report.failed
        if self._cancel.is_set() or (failed is not None and failed.status == "cancelled"):
            summary, result = "", "cancelled"  # the outcome, "Stopped", is shown on its own
        elif failed is None:
            summary, result = f"Not finished: {why}. ", "failed"
        else:
            step = base + report.results.index(failed) + 1
            summary, result = f"Stopped at step {step}: {failed.reason}. ", "failed"
            if why:
                summary += f"{why[0].upper()}{why[1:]}. "
        self._finish(run, result, (summary + self._whereabouts()).strip())
