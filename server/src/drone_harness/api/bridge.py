"""Bridge from a FlightSession to the React UI's event contract.

The flight session keeps an internal event log. This module
translates that log, as it happens, into the events and requests defined in
`docs/event-contract.md` (field shapes in `web/app/src/events/types.ts`), so the
React app can drive the simulator or the TT live.

- Events: `ContractBridge.events_after(seq)` / `wait(seq)`, served by the HTTP
  server as JSON and as a Server-Sent Events stream.
- Requests: `ContractBridge.handle(message)` takes one `ClientMessage` and returns
  whether it was accepted, and why not.

What the bridge adds on top of the session log:

- `session.started`, `link.status`, and `preflight.check` when it is created, and
  `drone.battery` then and whenever it changes, also between runs;
- per-task ids, actions, and expectations (target, tolerance, baseline) derived from
  the compiled plan and the drone state at the moment each task starts;
- `telemetry.sample` at 5 Hz while a run is active or the drone is flying, and
  `truth.sample` from the simulator's ground truth (never for the real drone);
- a ground-truth judgment of each simulator run: did the drone end where the plan
  says it should (position, height, heading, flying or landed)?

With a `ChatStore`, the bridge also saves each chat (a mission: the runs since the
last `chat.new`) with its events, so the UI can list and reopen past missions.
"""
from __future__ import annotations

from collections.abc import Callable

from dataclasses import dataclass, field, replace
import itertools
import math
import threading
import time
import uuid

from drone_harness.chats import ChatStore
from drone_harness.drone.driver import DroneError
from drone_harness.flight.dsl import PlanError, PoseState, Step, check_plan, compile_plan
from drone_harness.flight.executor import HEIGHT_TOLERANCE_M, YAW_TOLERANCE_DEG
from drone_harness.flight.limits import ui_limits
from drone_harness.vision.things import a_thing
from drone_harness.mission import MAX_RECOVERIES, PRESETS, Busy, FlightSession
from drone_harness.planner.thinking import LEVELS

SCHEMA_VERSION = 1
SAMPLE_PERIOD_S = 0.2
MAX_SAMPLES = 6000                 # telemetry and truth samples kept for late joiners (~10 min at 5 Hz)
TRUTH_TOLERANCE = {"xy_m": 0.3, "z_m": 0.2, "yaw_deg": 10.0}

_SAMPLE_TYPES = ("telemetry.sample", "truth.sample")
_DIRECTIONS = {"mf": "forward", "mb": "back", "ml": "left", "mr": "right"}
_FLIPS = {"f": "forward", "b": "back", "l": "left", "r": "right"}
_OUTCOMES = {"completed": "success", "failed": "failed", "rejected": "failed", "cancelled": "stopped"}


def _wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def _num(value: float) -> str:
    return f"{value:g}"


def describe_step(step: Step) -> tuple[dict, str]:
    """The contract's ActionSpec and a short label for one compiled DSL step."""
    n, a = step.name, step.args
    if n == "tk":
        return {"kind": "takeoff", "heightCm": round(a[0] * 100)}, f"Take off to {_num(a[0])} m"
    if n == "ld":
        return {"kind": "land"}, "Land"
    if n == "rtl":
        return {"kind": "return_home"}, "Return to takeoff and land"
    if n in ("mu", "md"):
        kind = "ascend" if n == "mu" else "descend"
        return {"kind": kind, "cm": round(a[0] * 100)}, f"{'Up' if n == 'mu' else 'Down'} {_num(a[0])} m"
    if n in _DIRECTIONS:
        direction = _DIRECTIONS[n]
        return {"kind": "move", "direction": direction, "cm": round(a[0] * 100)}, \
            f"{direction.capitalize()} {_num(a[0])} m"
    if n in ("tcw", "tccw"):
        cw = n == "tcw"
        return {"kind": "rotate", "direction": "cw" if cw else "ccw", "degrees": a[0]}, \
            f"Rotate {'right' if cw else 'left'} {_num(a[0])}°"
    if n == "o":
        return {"kind": "face_takeoff"}, "Face the takeoff heading"
    if n == "go":
        parts = [f"{label} {_num(v)} m" for label, v in zip(("forward", "right", "up"), a) if v]
        return {"kind": "go", "forwardCm": round(a[0] * 100), "rightCm": round(a[1] * 100),
                "upCm": round(a[2] * 100)}, "Fly " + ", ".join(parts)
    if n == "find":
        return {"kind": "find", "things": list(a)}, "Find " + ", or else ".join(map(a_thing, a))
    if n == "near":
        return {"kind": "near", **({"tallCm": round(a[0] * 100)} if a else {})}, "Fly up to it"
    if n == "hv":
        return {"kind": "hover", "seconds": a[0]}, f"Hover {_num(a[0])} s"
    if n == "flip":
        return {"kind": "flip", "direction": _FLIPS.get(a[0], a[0])}, f"Flip {_FLIPS.get(a[0], a[0])}"
    if n == "l":
        return {"kind": "say", "text": a[0]}, f"Say “{a[0]}”"
    return {"kind": "abort"}, step.rendered


def expectation(step: Step, height_m: float | None, yaw_deg: float | None) -> dict | None:
    """What the verifier expects after `step`, from the drone state when it starts.

    Mirrors `flight/executor.py`: height for takeoff, climbs, and landing; yaw for
    turns. Horizontal moves have none here: only mission pads measure them, and only
    once the move is over (see `_task_finished`).
    """
    n, a = step.name, step.args
    height_tol = round(HEIGHT_TOLERANCE_M * 100)
    if n == "tk":
        return {"metric": "altitude_cm", "target": round(a[0] * 100), "tolerance": height_tol}
    if n in ("ld", "rtl"):
        return {"metric": "altitude_cm", "target": 0, "tolerance": height_tol}
    if n in ("mu", "md") and height_m is not None:
        target = height_m + (a[0] if n == "mu" else -a[0])
        return {"metric": "altitude_cm", "target": round(target * 100), "tolerance": height_tol}
    if n in ("tcw", "tccw", "o") and yaw_deg is not None:
        if n == "o":
            target = _wrap(-yaw_deg)
        else:
            target = _wrap(a[0] if n == "tcw" else -a[0])
            target = 180.0 if target == -180 else target
        return {"metric": "yaw_delta_deg", "target": round(target, 1), "tolerance": YAW_TOLERANCE_DEG,
                "baseline": round(yaw_deg, 1)}
    return None


def _failure(status: str, reason: str, expected: dict | None, observed: float | None) -> str:
    """The contract's failure type for a deviated or failed step."""
    if status == "failed":
        return "rejected" if "error" in reason.lower() else "unknown"
    if expected is None or observed is None:
        return "unknown"
    if expected["metric"] == "yaw_delta_deg":
        target = expected["target"]
        if abs(observed) > expected["tolerance"] and target * observed < 0:
            return "wrong_direction"
        if abs(observed) <= expected["tolerance"]:
            return "no_change"
        return "partial" if abs(observed) < abs(target) else "overshoot"
    if expected["metric"] == "distance_cm":
        target, tolerance = expected["target"], expected["tolerance"]
        if observed < -tolerance:
            return "wrong_direction"
        if abs(target - observed) <= tolerance:
            return "unknown"  # the right distance, off to one side of the move
        return "partial" if observed < target else "overshoot"
    return "partial"


@dataclass
class _Task:
    id: str
    step: Step
    attempt: int = 0          # 0 in the plan first approved; else the recovery that added it
    command_id: str | None = None
    expected: dict | None = None
    started: bool = False


@dataclass
class _Run:
    id: str
    source: str
    started_t: int
    tasks: list[_Task] = field(default_factory=list)
    plan_id: str | None = None
    version: int = 1
    task_ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    current: int | None = None
    llm_ms: int = 0
    rejections: int = 0
    corrections: int = 0
    recovering: bool = False  # a step failed and the LLM is being asked how to go on
    approved_t: int | None = None
    finished: bool = False
    expected_final: PoseState | None = None
    start_pose: PoseState | None = None
    start_truth: dict | None = None
    start_ref: float = 0.0   # the simulator's heading that counts as forward where the plan starts


@dataclass
class _Chat:
    id: str
    t0: int
    runs: set[str] = field(default_factory=set)
    seq: int = 0


# Session-scoped events that belong in a saved chat while it is open.
_CHAT_SESSION_EVENTS = ("safety.state", "system.notice", "limits.changed")


class ContractBridge:
    def __init__(self, session: FlightSession, store: ChatStore | None = None, *,
                 titler: Callable[[str], str] | None = None):
        self.session = session
        self.store = store
        # Names a new saved mission from its first request (the planner's LLM), in the background.
        self.titler = titler
        self._chat: _Chat | None = None
        self._session_event: dict | None = None
        self.drone = session.drone
        self.id = uuid.uuid4().hex[:12]
        self.mode = "sim" if self.drone.kind == "sim" else "real"
        self._log: list[dict] = []
        self._cond = threading.Condition()
        self._seq = itertools.count(1)
        self._t0 = time.monotonic()
        self._runs: dict[int, _Run] = {}  # by the session's run number
        # Contract run ids ("r1", "r2", ...) only ever go up, so they are unique in this live log,
        # and a resumed mission's new runs can start above the ids it already saved.
        self._next_run = 1
        self._latest: _Run | None = None
        self._last_flight_state: str | None = None
        self._drone_checks: dict[str, tuple[str, str]] = {}
        self._battery: int | None = None  # as last sent in `drone.battery`
        self._stop = threading.Event()
        self._start_session()
        if self.mode == "sim":
            self.drone.tello.on_fault = self._fault_injected
        session.events.subscribe(self._on_session_event)
        self._sampler = threading.Thread(target=self._sample_loop, name="contract-telemetry", daemon=True)
        self._sampler.start()

    # ---- reading -------------------------------------------------------------
    @property
    def last_seq(self) -> int:
        with self._cond:
            return self._log[-1]["seq"] if self._log else 0

    def planner_changed(self):
        """The models were changed in Settings: there may be one now, or none any more."""
        self._emit("link.status", link="pi_llm", state="ok" if self.session.planner else "down")

    def events_after(self, seq: int) -> list[dict]:
        with self._cond:
            return self._after(seq)

    def wait(self, seq: int, timeout: float) -> list[dict]:
        """Events after `seq`, waiting up to `timeout` seconds for the first one."""
        with self._cond:
            self._cond.wait_for(lambda: self._stop.is_set() or (self._log and self._log[-1]["seq"] > seq),
                                timeout=timeout)
            return self._after(seq)

    def _after(self, seq: int) -> list[dict]:
        if not self._log or self._log[-1]["seq"] <= seq:
            return []
        low, high = 0, len(self._log)
        while low < high:  # the log is sorted by seq
            mid = (low + high) // 2
            if self._log[mid]["seq"] <= seq:
                low = mid + 1
            else:
                high = mid
        return self._log[low:]

    def close(self):
        self._stop.set()
        self.session.events.unsubscribe(self._on_session_event)
        self._save_history()
        with self._cond:
            self._cond.notify_all()
        self._sampler.join(timeout=2)

    # ---- writing -------------------------------------------------------------
    def _now(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)

    def _new_run_id(self) -> str:
        with self._cond:
            number, self._next_run = self._next_run, self._next_run + 1
        return f"r{number}"

    def _emit(self, type_: str, *, at_: int | None = None, record_: bool = True, **data) -> dict:
        """Append an event. `at_` backdates it (re-sent history); `record_=False` keeps it out of
        the saved chat (it is already there)."""
        with self._cond:
            event = {"type": type_, "seq": next(self._seq), "t": self._now() if at_ is None else at_, **data}
            self._log.append(event)
            if type_ in _SAMPLE_TYPES:
                self._trim_samples()
            if record_:
                self._record(event)
            self._cond.notify_all()
            return event

    # ---- saved chats ---------------------------------------------------------
    def _record(self, event: dict):
        """Save an event to the open chat if it belongs there, renumbered and timed from the chat's start."""
        chat = self._chat
        if chat is None or self.store is None:
            return
        run_id = event.get("runId")
        if run_id is None and event["type"] not in _CHAT_SESSION_EVENTS:
            return
        if run_id is not None and run_id not in chat.runs:
            return
        chat.seq += 1
        try:
            self.store.append(chat.id, {**event, "seq": chat.seq, "t": event["t"] - chat.t0})
        except Exception:  # a full disk must not stop a flight; the chat just misses events
            pass

    def _open_chat(self, title: str, *, name_it: bool = False) -> _Chat | None:
        if self.store is None:
            return None
        try:
            chat = _Chat(self.store.create(title, self.mode), self._now())
            # A saved chat replays on its own, so it starts with its own session.started.
            chat.seq = 1
            self.store.append(chat.id, {**self._session_event, "seq": 1, "t": 0})
        except Exception:
            return None
        self._chat = chat
        if name_it and self.titler is not None:
            threading.Thread(target=self._name_chat, args=(chat.id, title), name="chat-title", daemon=True).start()
        return chat

    def _name_chat(self, chat_id: str, request: str):
        """Ask for a short name and use it, unless the mission was renamed or deleted meanwhile.
        Until then the mission is listed under its request. Any failure keeps that name."""
        try:
            title = self.titler(request)
            if self._stop.is_set() or not self.store.retitle(chat_id, title, replacing=request):
                return
            title = self.store.get(chat_id)["title"]
        except Exception:
            return
        self._emit("chat.titled", chatId=chat_id, title=title)

    def _save_history(self):
        if self._chat is not None and self.store is not None:
            try:
                self.store.save_history(self._chat.id, list(self.session.history))
            except Exception:
                pass

    @property
    def chat_id(self) -> str | None:
        """The chat new runs go into, or None until the next run opens one."""
        return self._chat.id if self._chat else None

    def _trim_samples(self):
        samples = sum(1 for e in self._log if e["type"] in _SAMPLE_TYPES) if len(self._log) > MAX_SAMPLES else 0
        if samples > MAX_SAMPLES:
            drop = samples - MAX_SAMPLES * 3 // 4
            kept = []
            for event in self._log:
                if drop and event["type"] in _SAMPLE_TYPES:
                    drop -= 1
                    continue
                kept.append(event)
            self._log = kept

    def _start_session(self):
        s = self.session
        # The one model that plans every run (set on the server), so the UI can show it.
        model = ({"model": {"id": s.planner.model}, "thinking": s.planner.effort}
                 if s.planner is not None else {})
        self._session_event = self._emit("session.started", schemaVersion=SCHEMA_VERSION, mode=self.mode,
                                         limits=ui_limits(s.envelope), requiresApproval=s.require_approval,
                                         llm=s.planner is not None, **self._room(), **model)
        telemetry = self.drone.telemetry()
        self._emit("link.status", link="ui_pi", state="ok", latencyMs=0)
        self._emit("link.status", link="pi_llm", state="ok" if s.planner else "down")
        self._update_drone_status(telemetry)
        checks = [
            ("ui_pi_link", "pass", "Local server"),
            # Without an API key the planner is off, but /dsl plans still fly.
            ("llm_reachable", "pass", "Planner configured" if s.planner else "Off: /dsl plans only"),
            ("geofence", "pass", self._geofence()),
            ("stop_button", "pass", "Simulated in SIM mode" if self.mode == "sim" else "Use /land or /kill"),
        ]
        for check, state, detail in checks:
            self._emit("preflight.check", check=check, state=state, detail=detail)
        self._emit("preflight.check", check="area_clear", state="pending", detail="Waiting for you")

    def _battery_now(self, telemetry: dict) -> int | None:
        """The battery in percent, or None without a recent state packet: the driver keeps the last
        packet's number, which says nothing about the drone once packets stop."""
        return telemetry.get("battery") if telemetry.get("fresh") or self.mode == "sim" else None

    def _update_drone_status(self, telemetry: dict):
        fresh = bool(telemetry.get("fresh")) or self.mode == "sim"
        connected = bool(telemetry.get("connected")) and fresh
        drone = "Simulated TT" if self.mode == "sim" else "RoboMaster TT"
        battery = self._battery_now(telemetry)
        if not self._drone_checks or battery != self._battery:
            self._battery = battery
            self._emit("drone.battery", batteryPct=battery)
        checks = {
            "pi_drone_link": ("pass", drone) if connected else ("fail", "No recent state packets"),
            "telemetry_fresh": ("pass", "State packets arriving") if fresh else ("fail", "No recent state packets"),
            "battery": (("pending", "Unknown") if battery is None else
                        ("pass" if battery >= self.session.envelope.min_battery_pct else "fail", f"{battery}%")),
        }
        if self._drone_checks.get("pi_drone_link") != checks["pi_drone_link"]:
            self._emit("link.status", link="pi_drone", state="ok" if connected else "down")
        for check, (state, detail) in checks.items():
            if self._drone_checks.get(check) != (state, detail):
                self._emit("preflight.check", check=check, state=state, detail=detail)
        self._drone_checks = checks

    def _geofence(self) -> str:
        envelope = self.session.envelope
        return f"Max {envelope.max_height_m:g} m high, {envelope.max_radius_m:g} m out"

    # ---- translation ---------------------------------------------------------
    def _on_session_event(self, e: dict):
        """Runs in the session's emitting thread, before the next flight command."""
        kind = e["type"]
        if kind == "safety.limits":
            limits = ui_limits(self.session.envelope)
            # A new mission's log starts with the session event, so that carries the limits of now.
            self._session_event = {**self._session_event, "limits": limits,
                                   "requiresApproval": self.session.require_approval}
            self._emit("limits.changed", limits=limits)
            self._emit("preflight.check", check="geofence", state="pass", detail=self._geofence())
            return
        if kind == "safety.state":
            self._emit("safety.state", state=e["state"], source=e.get("source", "supervisor"),
                       reason=e.get("summary"))
            return
        if kind == "system.notice":
            level = {"warning": "warn"}.get(e.get("level"), e.get("level", "info"))
            run = self._runs.get(e.get("runId"))
            data = {"runId": run.id} if run is not None else {}
            self._emit("system.notice", level=level, text=e.get("summary") or e.get("text", ""), **data)
            return
        if kind == "run.started":
            run = _Run(self._new_run_id(), e.get("source", "operator"), self._now())
            self._runs[e["runId"]] = run
            self._latest = run
            planner = self.session.planner
            model = {}
            if planner is not None and run.source == "operator":
                effort = {} if e.get("effort") == "instant" else {"effort": e.get("effort")}
                model = {"model": {"id": e.get("model"), **effort}}
            self._save_history()  # what the previous run added
            chat = self._chat or self._open_chat(e["instruction"], name_it=run.source != "preset")
            if chat is not None:
                chat.runs.add(run.id)
            # Turns cut short on purpose (`--test-short-turns`): the page labels the run.
            fault = {"fault": {"id": "short_turns", "label": e["test_fault"]}} if e.get("test_fault") else {}
            self._emit("run.started", runId=run.id, instruction=e["instruction"], 
                       strategy=self.session.strategy, retryCap=self._retry_cap(run), **model, **fault, **self._room(),
                       **({"chatId": chat.id} if chat else {}))
            return
        run = self._runs.get(e.get("runId"))
        if run is None:
            return
        rid = run.id
        if kind == "llm.call_started":
            self._emit("llm.call_started", runId=rid, callId=f"c{e['callId']}",
                       purpose="correct" if run.recovering else "plan")
        elif kind == "llm.call_finished":
            latency = int(e.get("latency_ms") or 0)
            run.llm_ms += latency
            data = {k: v for k, v in (("model", e.get("model")), ("inputTokens", e.get("prompt_tokens")),
                                      ("outputTokens", e.get("completion_tokens"))) if v is not None}
            self._emit("llm.call_finished", runId=rid, callId=f"c{e.get('callId')}", latencyMs=latency,
                       outcome="ok" if e.get("outcome", "ok") == "ok" else "error", **data)
        elif kind == "plan.rejected":
            run.rejections += 1
            self._emit("system.notice", level="warn", code="plan_rejected", runId=rid,
                       text=f"The flight-area check rejected {e['dsl']}: {e['reason']}. Replanning.")
        elif kind == "plan.doubted":
            self._emit("system.notice", level="info", code="plan_doubted", runId=rid,
                       text=f"Asked the planner to look at {e['dsl']} again: {e['reason']}.")
        elif kind in ("message.agent", "message.user"):
            self._emit(kind, runId=rid, text=e["text"])
        elif kind == "question.asked":
            self._emit("question.asked", runId=rid, questionId=f"q{e['questionId']}", text=e["text"],
                       options=e.get("options", []), timeoutS=e.get("timeoutS"))
        elif kind == "plan.created":
            self._plan_created(run, e)
        elif kind == "fault.injected":
            self._fault_injected(e["summary"], "short_turns")
        elif kind == "recovery.started":
            run.recovering = True
        elif kind == "recovery.planned":
            self._plan_recovered(run, e)
        elif kind == "plan.approved":
            if run.plan_id:
                if run.approved_t is None:  # a recovery goes on with the flight already under way
                    run.approved_t = self._now()
                    run.start_truth = self._truth()
                    if run.start_truth:  # a takeoff counts from the heading it starts at
                        run.start_ref = ((self.drone.yaw_reference or 0.0) if run.start_truth["flying"]
                                         else run.start_truth["yaw"])
                self._emit("plan.approved", runId=rid, planId=run.plan_id,
                           by="user" if e.get("by") == "operator" else "auto")
        elif kind == "task.started":
            self._task_started(run, e)
        elif kind == "find.look":
            self._looked(run, e)
        elif kind == "find.verdict" and run.current is not None:
            self._emit("find.verdict", runId=run.id, taskId=run.tasks[run.current].id, wanted=e["wanted"], fits=e["fits"],
                       what=e["what"], by=e["by"], latencyMs=e["latency_ms"], headingDeg=e["heading"])
        elif kind == "verify.result":
            self._task_finished(run, e)
        elif kind == "run.finished":
            self._run_finished(run, e)

    def _plan_created(self, run: _Run, e: dict):
        try:
            steps = compile_plan(e["dsl"])
        except PlanError:
            return
        run.plan_id = f"p{run.id[1:]}.{run.version}"
        run.tasks = [_Task(f"t{next(run.task_ids)}", step) for step in steps]
        # Takeoff resets the driver's position estimate and heading reference, so a plan
        # flown from the ground starts at the origin of a new takeoff frame.
        flying = self.drone.flying
        if flying:
            x, y = self.drone.position()
            start = PoseState(True, x, y, self.drone.height() or 0.0, self.drone.yaw() or 0.0,
                              found=(self.drone.found.wanted,) if self.drone.found else ())
        else:
            start = PoseState()
        run.start_pose = start
        try:
            check = check_plan(steps, start, self.session.envelope)
            # Where a search ends depends on where the thing is, so such a plan has no end to compare with.
            searches = any(step.name in ("find", "near") for step in steps)
            run.expected_final = None if searches else replace(check.final, x=check.path[-1][0], y=check.path[-1][1])
        except PlanError:
            run.expected_final = None
        self._emit("plan.created", runId=run.id,
                   plan=self._plan(run, e["dsl"], self.session.require_approval))

    def _plan_recovered(self, run: _Run, e: dict):
        """The LLM replanned after a failed step: the steps flown stay, and its plan follows them.
        The run is still judged by where the first plan should have ended."""
        run.recovering = False
        if not run.tasks:
            return
        kept, dsl = e["kept"], e["dsl"]
        run.corrections += 1
        run.version += 1
        run.plan_id = f"p{run.id[1:]}.{run.version}"  # an approval of the plan before is not one of this
        self._emit("correction.chosen", runId=run.id, taskId=run.tasks[kept - 1].id, attempt=e["attempt"],
                   source=e.get("by", "llm"), kind="replan", rationale=f"New plan for the rest: {dsl}")
        run.tasks = run.tasks[:kept] + [_Task(f"t{next(run.task_ids)}", step, e["attempt"])
                                        for step in compile_plan(dsl)]
        self._emit("plan.revised", runId=run.id, reason=e.get("reason", ""),
                   plan=self._plan(run, dsl, e["requiresApproval"]))

    def _plan(self, run: _Run, dsl: str, requires_approval: bool) -> dict:
        tasks = []
        for task in run.tasks:
            action, label = describe_step(task.step)
            step = task.step
            sideways = step.name in ("mf", "mb", "ml", "mr") or (step.name == "go" and step.args[:2] != (0, 0))
            verifiable = step.name in ("tk", "ld", "rtl", "mu", "md", "tcw", "tccw", "o", "find", "near") or (
                self.session.envelope.mission_pads and sideways)
            tasks.append({"id": task.id, "action": action, "label": label, "verifiable": verifiable})
        return {"id": run.plan_id, "version": run.version, "tasks": tasks, "requiresApproval": requires_approval,
                "dsl": dsl}  # no rationale: the DSL would only repeat the steps

    def _retry_cap(self, run: _Run) -> int:
        """How often a step may be corrected, and as often sent again, by the rules; or how many plans the
        LLM may make for the run on top."""
        strategy = self.session.strategy
        if strategy == "open_loop":
            return 0
        return MAX_RECOVERIES if strategy == "llm_replan" and run.source == "operator" else self.session.rule_fixes

    def _fault_injected(self, description: str, fault_id: str = "simulated"):
        """A command was hit by a fault armed on purpose, by the simulator or by the driver's test of
        turns cut short (see drone/faults.py)."""
        run = self._latest
        if run is None or run.finished:
            return
        task = {} if run.current is None else {"taskId": run.tasks[run.current].id}
        self._emit("fault.injected", runId=run.id, faultId=fault_id, description=description, **task)

    def _task_started(self, run: _Run, e: dict):
        index = e.get("index")
        if index is None or not 0 <= index < len(run.tasks):
            return
        task = run.tasks[index]
        run.current = index
        task.started = True
        task.expected = (None if self.session.strategy == "open_loop" else
                         expectation(task.step, self.drone.height(), self.drone.yaw()))
        task.command_id = f"{task.id}.{run.id}"
        self._emit("task.started", runId=run.id, taskId=task.id, attempt=task.attempt, expected=task.expected)
        self._emit("command.sent", runId=run.id, taskId=task.id, commandId=task.command_id, raw=task.step.rendered)

    def _looked(self, run: _Run, e: dict):
        """One picture of a search, with what it showed."""
        if run.current is None:
            return
        sight = {} if e.get("seen") is None else {"seen": e["seen"], "confidence": e["confidence"], "box": e["box"]}
        if sight and e["seen_as"] != e["seen"]:
            sight["seenAs"] = e["seen_as"]
        self._emit("find.look", runId=run.id, taskId=run.tasks[run.current].id, look=e["look"], of=e["of"],
                   headingDeg=e["heading"], check=e["check"], image=e.get("image"), **sight,
                   **({"distanceCm": round(e["distance_m"] * 100)} if e.get("distance_m") else {}))

    def _task_finished(self, run: _Run, e: dict):
        index = e.get("index")
        if index is None or not 0 <= index < len(run.tasks):
            return
        task = run.tasks[index]
        status = e.get("status")
        reason = e.get("reason", "")
        if status == "cancelled":
            self._emit("command.result", runId=run.id, commandId=task.command_id, outcome="error",
                       response=reason)
            return
        self._emit("command.result", runId=run.id, commandId=task.command_id,
                   outcome="error" if status == "failed" else "ok", response=reason)
        expected = task.expected
        observed_raw = e.get("observed") or {}
        if expected and expected["metric"] == "altitude_cm" and "height_m" in (e.get("expected") or {}):
            # The executor's target, from the same sensor as the observed height (the ToF, or `h`
            # when the ToF had no reading), rather than the one guessed at the step's start.
            expected = {**expected, "target": round(e["expected"]["height_m"] * 100)}
        if expected is None and "forward_m" in observed_raw and "forward_m" in (e.get("expected") or {}):
            # Measured by mission pads: how far the move went along its own direction.
            want = (e["expected"]["forward_m"], e["expected"]["right_m"])
            distance = math.hypot(*want)
            along = (observed_raw["forward_m"] * want[0] + observed_raw["right_m"] * want[1]) / distance \
                if distance else 0.0
            target = round(distance * 100)
            expected = {"metric": "distance_cm", "target": target,
                        "tolerance": round(e["expected"]["position_tolerance_m"] * 100)}
            observed_raw = {"distance_m": along}
        if expected is None and status == "deviated" and "height_m" in (e.get("expected") or {}) \
                and "forward_m" not in e["expected"]:
            # A horizontal move that lost height: report the height it should have held.
            expected = {"metric": "altitude_cm", "target": round(e["expected"]["height_m"] * 100),
                        "tolerance": round(HEIGHT_TOLERANCE_M * 100)}
        observed = residual = None
        if expected and expected["metric"] == "altitude_cm" and "height_m" in observed_raw:
            observed = round(observed_raw["height_m"] * 100)
            residual = expected["target"] - observed
        elif expected and expected["metric"] == "distance_cm" and "distance_m" in observed_raw:
            observed = round(observed_raw["distance_m"] * 100)
            residual = expected["target"] - observed
        elif expected and expected["metric"] == "yaw_delta_deg" and "yaw_deg" in observed_raw:
            observed = round(_wrap(observed_raw["yaw_deg"] - expected["baseline"]), 1)
            residual = round(_wrap(expected["target"] - observed), 1)
        for _ in range(e.get("resends", 0)):
            run.corrections += 1
            self._emit("correction.chosen", runId=run.id, taskId=task.id, attempt=run.corrections,
                       source="rule", kind="resend", ruleId="resend_once",
                       rationale="No reply came and the drone had not moved, so the command was sent again.")
        for _ in range(e.get("corrections", 0)):
            run.corrections += 1
            self._emit("correction.chosen", runId=run.id, taskId=task.id, attempt=run.corrections,
                       source="rule", kind="residual", ruleId="residual_once",
                       rationale="The reading was off, so a correction for the remainder was sent.")
        verdict = {"verified": "verified", "unverified": "unverified"}.get(status, "deviated")
        self._emit("verify.result", runId=run.id, taskId=task.id, verdict=verdict,
                   expected=expected, observed=observed, residual=residual)
        if verdict == "deviated":
            self._emit("diagnosis.created", runId=run.id, taskId=task.id,
                       failure=("not_found" if observed_raw.get("found", "") is None or observed_raw.get("ended") == "lost" else
                                _failure(status, reason, expected, observed)),
                       summary=f"{(e.get('said') or reason).rstrip('.')}. " + ("I'm holding my position." if self.drone.flying else
                                                                               "I'm on the ground."))

    def _run_finished(self, run: _Run, e: dict):
        run.finished = True
        run.current = None
        now = self._now()
        truth, detail = self._judge(run)
        self._emit("run.finished", runId=run.id, outcome=_OUTCOMES.get(e.get("outcome"), "failed"),
                   report=e.get("summary", ""), truth=truth, **({"truthDetail": detail} if detail else {}),
                   stats={"totalMs": now - run.started_t, "llmMs": run.llm_ms,
                          "flightMs": now - run.approved_t if run.approved_t is not None else 0,
                          "corrections": run.corrections, "safetyRejections": run.rejections})

    # ---- simulator ground truth ---------------------------------------------
    def _truth(self) -> dict | None:
        if self.mode != "sim":
            return None
        truth = getattr(self.drone.tello, "truth", None)
        return truth() if truth else None

    def _judge(self, run: _Run) -> tuple[str | None, str | None]:
        """Compare the simulator's actual pose with where the plan should have left the drone."""
        if self.mode != "sim":
            return None, None
        end, start_truth, plan_end, plan_start = self._truth(), run.start_truth, run.expected_final, run.start_pose
        if not (end and start_truth and plan_end and plan_start):
            return None, None
        # The takeoff frame: forward along the heading at takeoff, angle `ref` in the simulator frame.
        ref = math.radians(run.start_ref)
        df, dr = plan_end.x - plan_start.x, plan_end.y - plan_start.y
        want_x = start_truth["x"] + df * math.cos(ref) - dr * math.sin(ref)
        want_y = start_truth["y"] + df * math.sin(ref) + dr * math.cos(ref)
        xy_off = math.hypot(end["x"] - want_x, end["y"] - want_y)
        problems = []
        if end["flying"] != plan_end.flying:
            problems.append("flying" if end["flying"] else "landed")
        if xy_off > TRUTH_TOLERANCE["xy_m"]:
            problems.append(f"{xy_off:.2f} m from the planned position")
        if plan_end.flying:
            z_off = end["z"] - plan_end.z
            if abs(z_off) > TRUTH_TOLERANCE["z_m"]:
                problems.append(f"height {end['z']:.2f} m (planned {plan_end.z:.2f} m)")
            yaw = _wrap(end["yaw"] - (self.drone.yaw_reference or 0.0))
            yaw_off = _wrap(yaw - plan_end.yaw)
            if abs(yaw_off) > TRUTH_TOLERANCE["yaw_deg"]:
                problems.append(f"heading {round(yaw)}° (planned {round(plan_end.yaw)}°)")
        # One sentence each; the UI says it is the simulator's ground truth.
        if problems:
            detail = "; ".join(problems)
            return "failed", detail[0].upper() + detail[1:] + "."
        where = "landed" if not plan_end.flying else f"at {end['z']:.2f} m"
        return "success", f"Within {xy_off:.2f} m of the planned position, {where}."

    def _room(self) -> dict:
        """The room the simulated drone flies in, if its camera shows one: the page then draws the same."""
        room = getattr(self.drone.camera, "room", None) if self.mode == "sim" else None
        return {"room": room} if room else {}

    # ---- telemetry -----------------------------------------------------------
    def _flight_state(self, t: dict) -> str:
        run = self._latest
        current = run.tasks[run.current].step.name if run and run.current is not None and run.tasks else None
        if current == "tk" and (not t.get("flying") or (t.get("z") or 0) < 0.6):
            return "taking_off"
        if current in ("ld", "rtl"):
            return "landing"
        if not t.get("flying"):
            return "landed"
        return "moving" if (t.get("speed") or 0) > 0.05 or current in _DIRECTIONS or current == "go" \
            else "hovering"

    def sample(self):
        """Emit one telemetry (and, in the simulator, truth) sample for the latest run."""
        run = self._latest
        t = self.drone.telemetry()
        self._update_drone_status(t)
        if run is None:
            return
        state = self._flight_state(t)
        active = not run.finished or t.get("flying") or state != self._last_flight_state
        if not active:
            return
        self._last_flight_state = state
        # The pad under the drone, null when none is seen; left out without a reading. A run's last
        # sample stays on screen, and nothing would take a pad back there, so it names none.
        pad = self.drone.pad_in_view() if self.drone.mission_pads and (not run.finished or t.get("flying")) else None
        battery = self._battery_now(t)
        # Position is the driver's dead-reckoned estimate from completed moves (the TT has no GPS).
        self._emit("telemetry.sample", runId=run.id, altitudeCm=round((t.get("z") or 0) * 100),
                   yawDeg=round(t.get("yaw") or 0.0, 1), flightState=state,
                   forwardCm=round((t.get("x") or 0.0) * 100), rightCm=round((t.get("y") or 0.0) * 100),
                   rollDeg=round(t.get("roll") or 0.0, 1), pitchDeg=round(t.get("pitch") or 0.0, 1),
                   **({} if battery is None else {"batteryPct": battery}),
                   **({} if pad is None else {"missionPad": pad or None}))
        truth = self._truth()
        if truth is not None:
            ref = self.drone.yaw_reference or 0.0
            self._emit("truth.sample", runId=run.id, altitudeCm=round(truth["z"] * 100),
                       yawDeg=round(_wrap(truth["yaw"] - ref), 1),
                       xCm=round(truth["x"] * 100, 1), yCm=round(truth["y"] * 100, 1),
                       headingDeg=round(truth["yaw"], 1), flying=truth["flying"],
                       pitchDeg=round(truth.get("pitch", 0.0), 2), rollDeg=round(truth.get("roll", 0.0), 2))

    def _sample_loop(self):
        while not self._stop.wait(SAMPLE_PERIOD_S):
            try:
                self.sample()
            except Exception:
                continue

    # ---- requests (UI to server) ---------------------------------------------
    def handle(self, message: dict) -> tuple[bool, str | None]:
        """Apply one ClientMessage. Returns (accepted, reason)."""
        s = self.session
        kind = message.get("type")
        thinking = message.get("thinking")
        if thinking is not None and thinking not in LEVELS:
            return False, "Unknown thinking level."
        model = message.get("model")
        if model is not None:
            if not isinstance(model, dict) or not isinstance(model.get("id"), str):
                return False, "Name the model by its id."
            model = model["id"]
        try:
            if kind == "run.start":
                wanted = message.get("mode")
                if wanted in ("sim", "real") and wanted != self.mode:
                    return False, ("Not sent. Choose Simulator to fly without the drone."
                                   if self.mode == "sim" else
                                   "Still on the real drone. Choose Simulator again once it has landed.")
                scenario = message.get("scenarioId")
                if isinstance(scenario, str) and scenario in PRESETS:
                    s.run_preset(scenario)
                    return True, None
                text = message.get("instruction")
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
                    return False, "Enter an instruction of 1–1000 characters."
                s.submit(text, effort=thinking, model=model)
            elif kind in ("plan.approve", "plan.reject"):
                prompt = s.prompt
                run = self._latest
                if not prompt or prompt["kind"] != "approval" or self._run_of(message.get("runId")) is not s.run \
                        or run is None or message.get("planId") != run.plan_id:
                    return False, "This plan is no longer waiting for approval."
                s.reply(prompt["id"], approve=kind == "plan.approve")
            elif kind == "question.skip":
                prompt = s.prompt
                if not prompt or prompt["kind"] != "question" or self._run_of(message.get("runId")) is not s.run:
                    return False, "Nothing is waiting for an answer."
                s.reply(prompt["id"], skip=True)
            elif kind == "user.message":
                text = message.get("text")
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
                    return False, "Enter a message of 1–1000 characters."
                prompt = s.prompt
                if prompt and prompt["kind"] == "question":
                    s.reply(prompt["id"], text=text)
                elif prompt and prompt["kind"] == "approval":
                    return False, "Approve or cancel the plan first."
                elif s.busy:
                    return False, "The drone is flying a plan. Type /hover to stop it first."
                else:
                    s.submit(text, effort=thinking, model=model)  # a follow-up in the same conversation
            elif kind == "safety.stop":
                action = message.get("action")
                if action == "hold":
                    s.hold()
                elif action == "land":
                    s.land()
                elif action == "kill":
                    s.emergency()
                else:
                    return False, "Unknown stop action."
            elif kind == "safety.release":
                s.release()
            elif kind == "preflight.confirm":
                self._emit("preflight.check", check="area_clear", state="pass", detail="Confirmed by the operator")
            elif kind == "stream.resume":
                pass  # the stream itself resumes from Last-Event-ID
            elif kind == "chat.new":
                if s.busy:
                    return False, "Finish or stop the current run first."
                self._save_history()
                self._chat = None
                s.history.clear()  # the planner starts the new mission without the old conversation
                if self._room() and not self.drone.flying:
                    self.drone.tello.teleport(yaw_deg=0.0)  # a new mission starts from the landing mat, facing ahead
            elif kind == "chat.resume":
                chat_id = message.get("chatId")
                if self.store is None:
                    return False, "Missions are not being saved on this server."
                if not isinstance(chat_id, str):
                    return False, "Name the mission."
                if self._chat is not None and self._chat.id == chat_id:
                    return True, None  # already the current mission
                if s.busy:
                    return False, "Finish or stop the current run first."
                saved = self.store.get(chat_id)
                if saved is None:
                    return False, "That mission no longer exists."
                self._resume_chat(saved)
            elif kind == "chat.delete_all":
                if self.store is None:
                    return False, "Missions are not being saved on this server."
                if s.busy:
                    return False, "A mission is flying. Stop or land first."
                self.store.delete_all()
                self._chat = None
                s.history.clear()
            elif kind in ("chat.rename", "chat.delete"):
                chat_id = message.get("chatId")
                if self.store is None:
                    return False, "Missions are not being saved on this server."
                if not isinstance(chat_id, str):
                    return False, "Name the mission."
                if kind == "chat.rename":
                    title = message.get("title")
                    if not isinstance(title, str):
                        return False, "Enter a name."
                    if not self.store.rename(chat_id, title):
                        return False, "That mission no longer exists."
                else:
                    current = self._chat is not None and self._chat.id == chat_id
                    if current and s.busy:
                        return False, "This mission is flying. Stop or land first."
                    if not self.store.delete(chat_id):
                        return False, "That mission no longer exists."
                    if current:
                        self._chat = None
                        s.history.clear()
            else:
                return False, f"Unknown request type {kind!r}."
        except (Busy, DroneError, ValueError) as exc:
            return False, str(exc)
        return True, None

    def _run_of(self, run_id):
        """The session's current run, if `run_id` (a contract id) names it."""
        current = self.session.run
        run = self._runs.get(current.id) if current else None
        return current if run is not None and run.id == run_id else None

    # ---- resuming a saved chat -----------------------------------------------
    def _resume_chat(self, saved: dict):
        """Make a saved chat the current one again: its planner conversation comes back, and its
        runs are re-sent on the live stream (after a `chat.resumed` marker) so the UI shows the
        whole mission, then new runs follow. Re-sent events are backdated, keep their spacing, get
        fresh run ids, and are not saved again. New runs get ids above every id the chat saved."""
        self._save_history()  # the chat being left
        self.session.history[:] = list(saved.get("history") or [])
        events = saved["events"]
        last_seq = events[-1]["seq"] if events else 0
        last_t = events[-1]["t"] if events else 0
        saved_numbers = [int(rid[1:]) for rid in (e.get("runId") for e in events)
                         if isinstance(rid, str) and rid.startswith("r") and rid[1:].isdigit()]
        with self._cond:
            self._next_run = max(self._next_run, max(saved_numbers, default=0) + 1)
        now = self._now()
        self._chat = None  # nothing below belongs to the chat being left
        self._emit("chat.resumed", chatId=saved["id"])
        fresh: dict[str, str] = {}
        for e in events:
            rid = e.get("runId")
            if not isinstance(rid, str):
                continue  # session-scope events (session.started, notices) are not runs
            if rid not in fresh:
                fresh[rid] = self._new_run_id()
            data = {k: v for k, v in e.items() if k not in ("type", "seq", "t")}
            data["runId"] = fresh[rid]
            self._emit(e["type"], at_=max(0, now - (last_t - e["t"])), record_=False, **data)
        # New events continue the saved log: seq after its last, time after its last.
        self._chat = _Chat(saved["id"], now - last_t - 1, set(), last_seq)
