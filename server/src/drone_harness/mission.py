"""One flight session: plan, check, approve, fly, and report, with an event log.

The session owns all mission state and safety decisions. The API bridge
translates its internal event log into the React UI's event contract in
`docs/event-contract.md` at the repository root.
"""
from __future__ import annotations

import base64
from collections import deque
from collections.abc import Callable
import csv
from dataclasses import dataclass, field, replace
from datetime import datetime
from io import BytesIO
import itertools
import json
import math
from pathlib import Path
import queue
import re
import threading
import time

from drone_harness.drone.driver import DroneError, TelloDriver
from drone_harness.drone.pads import PAD_SIZE_M
from drone_harness.flight.dsl import Envelope, Impossible, PlanError, PoseState, check_draft, check_plan, compile_plan
from drone_harness.flight.detour import detour
from drone_harness.flight.executor import ExecutionReport, execute
from drone_harness.planner.doubts import MOVES, asks_to_go, doubt, doubt_question, strays
from drone_harness.planner.llm import Draft, LLMError
from drone_harness.flight.limits import check_limits
from drone_harness.vision.judge import Judge
from drone_harness.vision.things import named_in

PRESETS = {
    "hop": ("Take off & land", "tk(1);hv(2);ld;"),
    "forward_back": ("Forward & back", "tk(1);mf(1);mb(1);ld;"),
    "square": ("Fly a square", "tk(1);sq(1);ld;"),
}
PROMPT_TIMEOUT_S = 120
MAX_QUESTIONS = 2
# What happens when a step fails: nothing is checked (simulator only); the executor's own rules
# correct or resend it, then the plan stops; or the rules once and then the LLM replans.
STRATEGIES = ("open_loop", "rule_based", "llm_replan")
MAX_RECOVERIES = 2       # recovery plans flown per run
_OTHERWISE = re.compile(r"\b(?:if|otherwise|or\s+else|unless|in\s+case)\b", re.I)  # the request says what to do then
ENDINGS = ("ld", "rtl", "l")  # steps that only end a flight
SAME_HEADING_DEG = 20    # places seen blocked on headings this close are parts of one thing
# How often the rules may fix one step when rule_based is chosen in the simulator: as many tries as
# llm_replan gets (one by the rules, then the LLM's), so comparing them compares the methods. Everywhere
# else, the real drone included, the rules fix a step once.
SIM_RULE_FIXES = 1 + MAX_RECOVERIES
# A drone in the air whose model has not answered for this long says so, once: the operator decides.
SLOW_LLM_S = 10
NOTHING_FLOWN = "Nothing was flown."
LANDED_MEANWHILE = "the drone landed while the run waited, so the new plan was not flown"
LOST = "The drone does not know where it is, so it must not fly sideways: hover, or land with ld"
# Raw state packet fields written to state.csv during a TT flight, in the SDK's units: `h` and `tof` in
# cm, `baro` in m, velocities in dm/s, angles in degrees, temperatures in °C, `time` in s of flight. Then the
# mission pad: `mid` the pad in view (-1 none, -2 detection off), `x`, `y`, `z` in cm on it, `mpry` its
# "pitch,roll,yaw" in degrees.
STATE_LOG_FIELDS = ("h", "tof", "baro", "vgx", "vgy", "vgz", "pitch", "roll", "yaw", "bat", "templ", "temph",
                    "time", "mid", "x", "y", "z", "mpry")
STATE_LOG_HEADER = ("clock", "run", "step", "flying", "height_m", "h_offset_m", *STATE_LOG_FIELDS)
LOOK_SIZE = (400, 300)  # of the pictures a search shows; the full ones are saved in the session folder
STATE_LOG_TAIL_S = 3.0  # recording goes on this long after a run or flight ends, to catch the landing


def _small_picture(jpeg: bytes) -> str | None:
    """A picture as a small `data:` address, so it stays with the events that show it. None if it cannot be read."""
    from PIL import Image

    try:
        with Image.open(BytesIO(jpeg)) as opened, BytesIO() as out:
            picture = opened.convert("RGB")
            picture.thumbnail(LOOK_SIZE)
            picture.save(out, format="JPEG", quality=72)
            return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
    except OSError:
        return None


class Busy(RuntimeError):
    pass


class _Cancelled(Exception):
    """The operator stopped the run while a model call was still waiting for its reply."""


def _llm_trouble(exc: Exception) -> str:
    """Why a model call failed, in words the operator can act on. The OpenAI client's own are short."""
    return {"APIConnectionError": "the LLM could not be reached; check the internet connection",
            "AuthenticationError": "the provider refused the API key; check it in Settings, Models",
            "NotFoundError": "the provider does not have this model any more; choose another one",
            "RateLimitError": "the provider's limit is reached, or its credit is used up",
            "APITimeoutError": "the LLM did not answer in time"}.get(type(exc).__name__, str(exc))


@dataclass
class Run:
    id: int
    text: str
    source: str                       # "operator", "preset", or "dsl"
    phase: str = "planning"           # planning | awaiting_reply | awaiting_approval | executing | finished
    summary: str = "Planning…"
    plan: str | None = None
    steps: list[dict] = field(default_factory=list)
    result: str | None = None         # completed | failed | cancelled | rejected
    recoveries: list[dict] = field(default_factory=list)  # each failed step the LLM was told about, and its plan
    model: str = ""                   # the model that plans it; empty when none does
    effort: str = "instant"           # how long the model thinks before it answers
    started: float = field(default_factory=time.time)
    first_event: int = 1              # the seq of its run.started
    # For the saved record only. Nothing here goes to the planner, which must not hear of a test fault.
    drone: str = "sim"                # "sim" or "tt", the real one
    strategy: str = ""
    finished: float | None = None
    battery_start: int | None = None  # percent
    battery_end: int | None = None
    llm_calls: list[dict] = field(default_factory=list)  # each with its time, and how it ended
    looks: int = 0                    # pictures its searches took
    test_fault: dict | None = None    # turns cut short on purpose: what is on, and each command it changed

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "source": self.source, "phase": self.phase,
                "summary": self.summary, "plan": self.plan, "steps": self.steps, "result": self.result,
                "recoveries": self.recoveries, "model": self.model, "effort": self.effort, "started": self.started,
                "finished": self.finished, "drone": self.drone, "strategy": self.strategy,
                "battery_start": self.battery_start, "battery_end": self.battery_end,
                "llm_ms": sum(call["latency_ms"] for call in self.llm_calls), "llm_calls": self.llm_calls,
                "test_fault": self.test_fault}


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


def _several(run: Run) -> bool:
    """Whether a run looked for more than one thing, new plans and all, so that "it" would not say which."""
    plans = [run.plan, *(r["plan"] for r in run.recoveries)]
    return len({thing for dsl in plans if dsl for step in compile_plan(dsl) if step.name == "find" for thing in step.args}) > 1


def _clause(result, by_name: bool) -> str:
    """What a step came to, to go on with after a colon."""
    text = (result.say(by_name) or result.reason).rstrip(".")
    return text if re.match(r"I\b", text) else text[0].lower() + text[1:]


_FOUND = re.compile(r"I found (.+?), about [\d.]+ m in front of me\.")


def _found_words(done: list, by_name: bool) -> list[str]:
    """What the searches of a run and the flights up to things came to, in the drone's words. How far a thing was when it was
    found is left out if the drone then moved closer: that says it again."""
    results = [r for r in done if r.step.name in ("find", "near")]
    told: list[str] = []
    for result in results:
        text = result.say(by_name) or f"{result.reason}."
        if told and text.startswith("I moved closer") and (before := _FOUND.fullmatch(told[-1])):
            told[-1] = f"I found {before[1]} and {text[2:]}"
        else:
            told.append(text)
    return told


class FlightSession:
    def __init__(self, drone: TelloDriver, *, planner=None, envelope: Envelope | None = None,
                 require_approval: bool | None = False, runtime_dir: Path | None = None,
                 interactive: bool = True, one_shot: bool = False, strategy: str | None = None):
        """`interactive=False` fails a run instead of waiting for an operator's answer.
        `one_shot=True` flies the first plan as drafted: no correction and no replanning.
        `strategy` is one of STRATEGIES. None replans, in the simulator and on the real drone.
        `require_approval=None` follows Settings (see `require_approval` and `approve_replans`)."""
        self.rule_fixes = SIM_RULE_FIXES if strategy == "rule_based" and drone.kind == "sim" else 1
        if strategy is None:
            strategy = "rule_based" if one_shot else "llm_replan"
        if strategy not in STRATEGIES:
            raise ValueError(f"Unknown strategy {strategy!r}; choose from {', '.join(STRATEGIES)}")
        if strategy == "open_loop" and drone.kind != "sim":
            raise ValueError("Open loop is for the simulator only: the real drone always checks its steps.")
        self.strategy = strategy
        self.drone = drone
        drone.on_short_turn = self._turn_cut_short
        self.planner = planner
        self.envelope = envelope or Envelope()
        self.envelope.can_find = drone.eyes is not None  # shared with the planner, which then offers `find`
        self._limit_drone()
        self._approval = require_approval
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
        self._blocks: list[PoseState] = []  # where the run found its way blocked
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
        """Whether a request's first plan waits for the operator's approval. Fixed when the session was
        made with True or False; with None, the drone asks unless Settings turned it off, and the
        simulator never asks."""
        if self._approval is None:
            return self.drone.kind == "tt" and self.envelope.approve_plans
        return self._approval

    @property
    def approve_replans(self) -> bool:
        """The same for a new plan after a failed step. Its own switch in Settings decides, also with False, which is
        about plans the operator asked for and not those the drone comes up with on the way."""
        return bool(self._approval) or self.drone.kind == "tt" and self.envelope.approve_replans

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
        self.drone.min_height_m = self.envelope.min_height_m
        self.drone.max_radius_m = self.envelope.max_radius_m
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
            raise Busy("Planning needs a model. Add one in Settings, Models, or type a plan: /dsl tk(1);ld;")
        if model is not None:
            self.planner.with_model(model)  # refuse an unknown one now, not once the run has started
        with self._lock:  # and the models may not change between this and the start (change_planner)
            if self.planner is None or model is not None and not self.planner.offers(model):
                raise Busy("The models were just changed. Send the request again.")
            return self._enqueue(text, "operator", None, effort, model)

    def change_planner(self, make: Callable[[], object]):
        """Plan later runs with what `make` returns. Never while something is running: a run keeps its model."""
        with self._lock:
            if self._busy:
                raise Busy("Finish the mission before changing the models.")
            self.planner = make()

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
                self._end_job(job[0] == "land")

    def _end_job(self, land: bool):
        """Land if the job was a landing (`land`) or one was asked for meanwhile; then the session is idle.
        Whether a landing is asked for and that the session is idle are settled in one step, under the lock
        land() takes: one that comes as a job ends is either seen here or finds the session idle and queues
        itself. Between the two it would be forgotten, with the drone left hovering."""
        while True:
            with self._lock:
                halting, self._halting = self._halting, None
                land, self._land_requested = land or self._land_requested, False
                if halting is None and not land:
                    self._busy = False
                    return
            if halting is not None:
                halting.join(timeout=5)  # its `stop` goes before the `land` below, not into it
            if land:
                land = False
                self._land()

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
        return PoseState(self.drone.flying, x, y, self.drone.height() or 0.0, self.drone.yaw() or 0.0,
                         found=(self.drone.found.wanted,) if self.drone.found else ())

    def _state_for_planner(self) -> dict:
        p = self._pose()
        return {"flying": p.flying, "height_m": round(p.z, 2), "heading_deg_from_takeoff": round(p.yaw),
                "position_m_from_takeoff": {"forward": round(p.x, 2), "right": round(p.y, 2)},
                "battery_percent": self.drone.battery(),
                **({"found": self.drone.found.wanted} if p.flying and p.found else {})}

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
        self._update(run, phase="finished", result=result, summary=summary, finished=time.time(),
                     battery_end=self.drone.battery())
        path = self.folder / f"run_{run.id:03d}.json" if self.folder else None
        self.events.emit("run.finished", runId=run.id, outcome=result, summary=summary,
                         record=str(path) if path else None)
        if path:
            # `events` is all that happened from the request on, in order: each plan, also the ones sent
            # back, the model calls, the steps, the recoveries, and Hold, Land and automatic landings.
            events = self.events.after(run.first_event - 1)
            events = [{k: v for k, v in e.items() if k != "image"} for e in events]  # saved next to it, in looks/
            record = {**run.to_dict(), "history": self.history[-20:], "events": events}
            path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")

    def _turn_cut_short(self, asked: str, sent: str):
        """The driver cut a turn short on purpose (faults.ShortTurns): for the log, the terminal and the page."""
        run = self.run
        if run is None or run.test_fault is None:
            return
        run.test_fault["changed"].append({"asked": asked, "sent": sent})
        self.events.emit("fault.injected", runId=run.id, asked=asked, sent=sent,
                         summary=f"Test fault: `{asked}` was sent to the drone as `{sent}`")

    def _llm_started(self, run: Run, purpose: str) -> int:
        call_id = next(self._call_ids)
        self.events.emit("llm.call_started", runId=run.id, callId=call_id, purpose=purpose,
                         summary=f"{purpose.capitalize()} request sent")
        return call_id

    def _llm_failed(self, run: Run, call_id: int, purpose: str, exc: Exception, waited_ms: int):
        run.llm_calls.append({"purpose": purpose, "latency_ms": waited_ms,
                              "outcome": "stopped" if isinstance(exc, _Cancelled) else "error", "error": str(exc)})
        self.events.emit("llm.call_finished", runId=run.id, callId=call_id, purpose=purpose, outcome="error",
                         error="empty" if isinstance(exc, LLMError) else "request",
                         summary=f"{purpose.capitalize()} request failed: {exc}")

    def _llm_event(self, run: Run, call, call_id: int | None = None):
        if call:
            run.llm_calls.append({"purpose": call.purpose, "model": call.model, "latency_ms": call.latency_ms,
                                  "outcome": "ok", "prompt_tokens": call.prompt_tokens,
                                  "completion_tokens": call.completion_tokens})
            self.events.emit("llm.call_finished", runId=run.id, callId=call_id, outcome="ok",
                             purpose=call.purpose, model=call.model,
                             latency_ms=call.latency_ms, prompt_tokens=call.prompt_tokens,
                             completion_tokens=call.completion_tokens,
                             summary=f"{call.purpose.capitalize()} answered in {call.latency_ms / 1000:.1f} s")

    def _await(self, run: Run, call):
        """Run a model call, but stop waiting as soon as the operator cancels, so that Land and Hold
        never wait for a model that is still thinking. The abandoned request finishes on its own
        thread and its answer is thrown away. A drone in the air hovers meanwhile (the driver's keepalive),
        and a slow model is reported once (SLOW_LLM_S)."""
        done: queue.Queue = queue.Queue(maxsize=1)

        def work():
            try:
                done.put((call(), None))
            except Exception as exc:
                done.put((None, exc))

        threading.Thread(target=work, name="model-call", daemon=True).start()
        slow_at = time.monotonic() + SLOW_LLM_S if self.drone.kind == "tt" and self.drone.flying else math.inf
        with self.drone.real_time():
            while not self._cancel.is_set():
                try:
                    value, error = done.get(timeout=0.05)
                except queue.Empty:
                    if time.monotonic() >= slow_at:
                        slow_at = math.inf
                        text = (f"The LLM has not answered for {SLOW_LLM_S:g} s. The drone hovers. "
                                "You can wait, or type /land.")
                        self.events.emit("message.agent", runId=run.id, text=text, summary=text)
                    continue
                if error is not None:
                    raise error
                return value
        raise _Cancelled("stopped by the operator")

    def _ask_model(self, run: Run, purpose: str, call):
        """One model call with its events. Raises what the call raised, or _Cancelled."""
        call_id, asked_at = self._llm_started(run, purpose), time.monotonic()
        try:
            answer = self._await(run, call)
        except Exception as exc:
            self._llm_failed(run, call_id, purpose, exc, int((time.monotonic() - asked_at) * 1000))
            raise
        self._llm_event(run, answer.call, call_id)
        return answer

    def _plan(self, run: Run) -> str | None:
        """Draft and check a plan; a refused one goes back to the model with the reason. Returns DSL, or
        None after finishing the run."""
        planner = self.planner.with_model(run.model).with_effort(run.effort)
        task, refused, doubted, questions, left = run.text, None, None, 0, self.plan_attempts
        while left:
            left -= 1
            if self._cancel.is_set():
                return None
            self._update(run, phase="planning", summary="Planning…")
            state, history = self._state_for_planner(), list(self.history)
            try:
                draft = self._ask_model(run, "plan", lambda: planner.plan(task, state, history, refused, doubted))
            except _Cancelled:
                return None
            except Exception as exc:
                self._finish(run, "failed", f"Planner request failed: {_llm_trouble(exc)}")
                return None
            if draft.kind == "plan":
                try:
                    start, why = self._pose(), None
                    checked = self.plan_attempts > 1  # with one try, the draft is flown as it is written
                    steps = self._check_reply(draft, start, task if checked else None)
                    if checked:
                        why = doubt(task, steps, start, history, self.envelope)
                except PlanError as exc:
                    self.events.emit("plan.rejected", runId=run.id, dsl=draft.text, reason=str(exc),
                                     summary=f"Plan {draft.text} rejected: {exc}")
                    again, refused = refused, (draft.text, str(exc))
                    if left and refused != again:  # told why, a model that writes the same plan would do so again
                        continue
                    if not checked or not isinstance(exc, Impossible):
                        break
                    draft = Draft("question", f"I cannot fly that: {exc.why}. What should I do instead?")
            if draft.kind == "plan":
                if why and not doubted and left:  # asked once: it may well be the plan the operator wants
                    self.events.emit("plan.doubted", runId=run.id, dsl=draft.text, reason=why,
                                     summary=f"Plan {draft.text} sent back: {why}")
                    refused, doubted = None, (draft.text, why)
                    continue
                self._update(run, plan=draft.text)
                self.history.append({"role": "user", "content": task})
                return draft.text
            question, options = draft.text, draft.options
            why = doubt_question(question, task) if self.envelope.can_find and self.plan_attempts > 1 else None
            if why and not doubted and left:
                self.events.emit("plan.doubted", runId=run.id, dsl=question, reason=why,
                                 summary=f"Question sent back: {why}")
                refused, doubted = None, (f'l("{question}");', why)
                continue
            if not self.interactive:
                self.events.emit("message.agent", runId=run.id, text=question, summary=f"Question: {question}")
                self._finish(run, "failed", f"Asked for clarification with no operator present: {question}")
                return None
            if questions >= MAX_QUESTIONS:
                self._finish(run, "failed", f"Still unclear after {MAX_QUESTIONS} questions: {question}")
                return None
            questions += 1
            answer = self._ask(run, "question", question, options=options)
            if not answer or answer.get("skip"):  # what was asked, for the next request
                self.history += [{"role": "user", "content": task}, {"role": "assistant", "content": f'l("{question}");'}]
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
            task, refused, doubted, left = answer["text"], None, None, self.plan_attempts
        self.history.append({"role": "user", "content": task})
        self._finish(run, "failed", f"No valid plan after several attempts. Last problem: {refused and refused[1]}")
        return None

    def _check_reply(self, draft, start: PoseState, request: str | None) -> list:
        """The steps of a model's plan, or PlanError if it must not fly. Without a `request` only the
        reply's end and the flight limits are checked, not what no operator can have meant."""
        if draft.call and draft.call.cut_off:
            raise PlanError("the reply was too long and its end is missing; write each part once, "
                            "and repeats as a loop")
        steps = compile_plan(draft.text)
        try:
            check_plan(steps, start, self.envelope)
        except PlanError as exc:  # "put find(thing); before it"
            if "find(thing)" in str(exc) and (thing := named_in(request or "")):
                raise PlanError(str(exc).replace("find(thing)", f"find({thing})")) from None
            raise
        if request is not None:
            check_draft(steps, start.flying, request)
        return steps

    # ---- recovery from a failed step ----------------------------------------
    def _may_recover(self, run: Run, failed) -> bool:
        """Whether the LLM may be asked to go on after `failed`. Not when anything else stopped the
        run, when the drone no longer answers or has to land, or for a plan no model made."""
        if run.source != "operator":
            return False
        by_llm = self.strategy == "llm_replan" and self.planner is not None
        by_rule = self.strategy == "rule_based" and failed.blocked is not None  # only a way around something
        if not by_llm and not by_rule:
            return False
        if failed.status not in ("failed", "deviated") or self._cancel.is_set() or self.drone.emergency_requested:
            return False
        if not self.drone.telemetry_fresh:
            return False
        if failed.not_approached and not failed.lost_sight:  # a person in the way, say: that is for the operator
            return False
        battery = self.drone.battery()
        if self.drone.flying:
            return battery is None or battery > self.envelope.land_battery_pct
        # On the ground, only a takeoff that never happened can be tried again. Otherwise the drone
        # came down, and nobody asked for another takeoff. Nor does the real one start its motors again
        # for a recovery: someone may be reaching for it, and the plan may not need approval.
        return self.drone.kind != "tt" and failed.step.name == "tk" and (battery is None or battery >= self.envelope.min_battery_pct)

    def _blocked_before(self) -> list[str]:
        """Where the way was blocked earlier on this heading, seen from the drone. The first is on the plan's line."""
        here, places = self._pose(), []
        for i, was in enumerate(self._blocks):
            if abs((was.yaw - here.yaw + 180) % 360 - 180) > SAME_HEADING_DEG:
                continue
            yaw = math.radians(here.yaw)
            right = (was.y - here.y) * math.cos(yaw) - (was.x - here.x) * math.sin(yaw)
            side = f"{abs(right):.2f} m to the {'right' if right > 0 else 'left'} of here" if abs(right) >= 0.1 else "here"
            places.append(side + (", on the line of the original plan" if i == 0 else ""))
        return places

    def _failure_report(self, run: Run, done: list, failed, remaining: list) -> dict:
        """What the harness knows of the failure, from the drone's own sensors only."""
        earlier = [{"command": r["failed"]["command"], "reason": r["failed"]["reason"], "recovery_plan": r["plan"]}
                   for r in run.recoveries]
        return {"original_plan": run.plan, **({"earlier_failures": earlier} if earlier else {}),
                "steps_done": [r.step.rendered for r in done],
                "failed_step": {"command": failed.step.rendered, "status": failed.status, "reason": failed.reason,
                                "expected": failed.expected, "observed": failed.observed,
                                "already_corrected_once": bool(failed.corrected), "already_sent_twice": bool(failed.resent),
                                "still_to_fly_of_it": {None: "not known", "": "nothing"}.get(failed.left, failed.left)},
                **({"position": f"lost. {LOST}"} if failed.lost else {}),
                **({"not_seen": list(failed.step.args)} if failed.found_nothing else {}),
                **({"lost_sight_of": self.drone.found.wanted} if failed.lost_sight and self.drone.found else {}),
                **({"way_ahead": f"something is in the way {failed.blocked:.2f} m ahead"}
                   if failed.blocked is not None else {}),
                **({"blocked_before": before} if failed.blocked is not None and (before := self._blocked_before())
                   else {}),
                "steps_not_flown_yet": [step.rendered for step in remaining],
                "recovery_attempt": len(run.recoveries) + 1, "recovery_attempts_allowed": MAX_RECOVERIES}

    def _recovery_plan(self, run: Run, report: dict, rest: list | None, lost: bool) -> tuple[str | None, str]:
        """Ask the LLM for a plan that goes on from a failed step. It passes the same check as any plan, and
        goes back once if it does not end where `rest` does, the steps still to fly if known. A drone that is
        `lost` is flown nowhere but up, down or to the ground. The DSL, or None and why there is none.
        Raises _Cancelled."""
        planner = self.planner.with_model(run.model or self.planner.model).with_effort(run.effort)
        feedback = doubted = None
        flying = self.drone.flying
        for left in reversed(range(self.plan_attempts)):
            self._update(run, phase="planning", summary="A step failed. Replanning…")
            state, history = self._state_for_planner(), list(self.history)
            try:
                draft = self._ask_model(run, "recover",
                                        lambda: planner.recover(run.text, state, history, report, feedback))
            except _Cancelled:
                raise
            except Exception as exc:
                return None, f"the recovery request failed ({_llm_trouble(exc)})"
            if flying and not self.drone.flying:  # nobody asked for another takeoff (see _may_recover)
                return None, LANDED_MEANWHILE
            if draft.kind == "question":
                if left and "not_seen" in report:  # the request already says how it goes on from here
                    feedback = "it was a question. Fly the steps not flown yet, without `near;`"
                    continue
                return None, f"the planner asked instead: {draft.text}"
            try:
                pose = self._pose()
                steps = self._check_reply(draft, pose, run.text)
                if lost and any(step.name in (*MOVES, "rtl", "flip") for step in steps):
                    raise PlanError(f"The position is lost. {LOST}")
                if any(s.name == "near" for s in steps) and not asks_to_go(run.text) and not any(
                        s.name == "near" for s in compile_plan(run.plan)):
                    raise PlanError("near flies towards the thing, and the request does not ask for that: leave it out")
                if self.drone.kind == "tt" and any(step.name == "tk" for step in steps):  # see _may_recover
                    raise PlanError("a recovery plan must not take off: finish in the air, or land")
            except PlanError as exc:
                self.events.emit("plan.rejected", runId=run.id, dsl=draft.text, reason=str(exc),
                                 summary=f"Recovery plan {draft.text} rejected: {exc}")
                feedback = str(exc)
                continue
            why = strays(steps, rest, pose, self.envelope) if rest else None
            if why and left and draft.text != doubted:  # a plan the model keeps is flown
                self.events.emit("plan.doubted", runId=run.id, dsl=draft.text, reason=why,
                                 summary=f"Recovery plan {draft.text} sent back: {why}")
                feedback, doubted = why, draft.text
                continue
            return draft.text, ""
        return None, f"no valid recovery plan after several attempts (last problem: {feedback})"

    def _detour(self, run: Run, failed, remaining: list, flown: int) -> tuple[str | None, str]:
        """The way around what blocks the drone, by the rules (flight/detour.py). The DSL, or None and why."""
        again = bool(run.recoveries[:-1]) and flown == 2  # the first detour's own move past it
        dsl = detour(failed.left, remaining, again)
        try:
            check_plan(compile_plan(dsl), self._pose(), self.envelope)
        except PlanError as exc:
            return None, f"the way around cannot be flown: {exc}"
        return dsl, ""

    def _recover(self, run: Run, done: list, failed, remaining: list, kept: int) -> tuple[list | None, str]:
        """Get a recovery plan, from the LLM or for a blocked way by the rules, and the operator's approval of it
        if replans need that. The new steps replace the run's after the first `kept` (the last of those
        failed). Its steps, or None and why the run ends here."""
        attempt, by_rule = len(run.recoveries) + 1, self.strategy == "rule_based"
        flown = kept - (run.recoveries[-1]["after_step"] if run.recoveries else 0)
        report = self._failure_report(run, done, failed, remaining)
        if failed.blocked is not None:
            self._blocks.append(self._pose())
        entry = {"attempt": attempt, "after_step": kept, "failed": failed.to_dict(), "plan": None}
        self._update(run, recoveries=[*run.recoveries, entry])
        self.events.emit("recovery.started", runId=run.id, attempt=attempt, report=report,
                         summary=f"{failed.step.rendered} failed: {failed.reason}. "
                                 + ("Looking for a way around" if by_rule else "Asking for a recovery plan"))
        try:
            # Around something, or as the request says, the plan may end anywhere.
            rest = None if failed.left is None or failed.blocked is not None else [
                *(compile_plan(failed.left) if failed.left else []), *remaining]
            dsl, why = (self._detour(run, failed, remaining, flown) if by_rule else
                        self._recovery_plan(run, report, rest, failed.lost))
        except _Cancelled:
            return None, ""
        if dsl is None:
            return None, why
        steps = compile_plan(dsl)
        entry["plan"], ask = dsl, self.approve_replans
        self._update(run, steps=[*run.steps[:kept], *({"command": s.rendered, "status": "pending", "reason": ""}
                                                       for s in steps)])
        self.events.emit("recovery.planned", runId=run.id, attempt=attempt, dsl=dsl, kept=kept, requiresApproval=ask,
                         by="rule" if by_rule else "llm",
                         reason=failed.reason, summary=f"Recovery plan: {dsl}")
        if ask:
            flying = self.drone.flying
            answer = self._ask(run, "approval", "A step failed. The drone hovers until you approve this new plan.",
                               plan=dsl)
            if flying and not self.drone.flying and not self._cancel.is_set():
                return None, LANDED_MEANWHILE
            if not answer or not answer.get("approve"):
                return None, "" if self._cancel.is_set() else "the recovery plan was not approved"
        entry["approved_by"] = "operator" if ask else "auto"
        self.events.emit("plan.approved", runId=run.id, by=entry["approved_by"], recovery=attempt,
                         summary="Recovery plan approved" if ask else "Recovery plan approved automatically")
        return steps, ""

    def _whereabouts(self) -> str:
        """How a run that did not finish left the drone. It is saved, so it must stay true later; the
        message box says what can be typed next. The drone tells it itself, like all that the operator reads of a run."""
        if self.drone.emergency_requested:
            return "Emergency stop sent."
        if not self.drone.flying:
            return "I'm on the ground."
        if self._land_requested:
            return "I was told to land."
        return "I'm still hovering."

    def _mission(self, text: str, source: str, dsl: str | None, effort: str | None = None,
                 model: str | None = None):
        run = Run(next(self._run_ids), text, source, drone=self.drone.kind, strategy=self.strategy,
                  battery_start=self.drone.battery())
        if source == "operator":
            planner = self.planner.with_model(model or self.planner.model)
            planner = planner.with_effort(effort or planner.effort)
            run.model, run.effort = planner.model, planner.effort  # the nearest level this model has
        self.drone.near_flown_m = 0.0
        cut = self.drone.short_turns
        if cut is not None:
            run.test_fault = {"what": str(cut), "cut_to": cut.fault.amount, "turns_per_flight": cut.fault.times,
                              "changed": []}
        with self._lock:
            self.run = run
        run.first_event = self.events.emit(
            "run.started", runId=run.id, instruction=text, source=source, model=run.model, effort=run.effort,
            test_fault=str(cut) if cut is not None else None, summary=f"New request: {text}")["seq"]
        known = len(self.history)
        if self.drone.eyes is not None:
            self.drone.eyes.judge = self._judge(run)
        try:
            done = self._carry_out(run, text, source, dsl)
        finally:
            if self.drone.eyes is not None:
                self.drone.eyes.close()
        # The request is in the history from its first question or its plan on, so how it ended has to be
        # too: the planner would take a plan that was not approved for a flown one.
        if len(self.history) > known:
            flown = "".join(r.step.rendered for r in done) or "nothing"
            self.history.append({"role": "assistant",
                                 "content": f"Executed: {flown}. Outcome: {run.result}. {run.summary}"})

    def _judge(self, run: Run):
        """What a search asks if it found the right thing (vision/judge.py), or None without a model to ask."""
        viewers = self.planner.viewers() if self.planner is not None else []
        if not viewers:
            return None

        def heard(viewer, ms: int, answer):
            if isinstance(answer, Exception):
                run.llm_calls.append({"purpose": "look", "model": viewer.model, "latency_ms": ms, "outcome": "error",
                                      "error": str(answer)})
                return
            usage = getattr(answer, "usage", None)
            run.llm_calls.append({"purpose": "look", "model": viewer.model, "latency_ms": ms, "outcome": "ok",
                                  "prompt_tokens": getattr(usage, "prompt_tokens", None),
                                  "completion_tokens": getattr(usage, "completion_tokens", None)})
        judge = Judge(viewers, heard)

        def ask(*about):
            with self.drone.real_time():
                return judge(*about)
        if any(viewer.scans for viewer in viewers):
            ask.glance = judge.glance
        return ask

    def _carry_out(self, run: Run, text: str, source: str, dsl: str | None) -> list:
        """Plan, check, approve and fly a request, and finish its run. The results of the steps that went well."""
        if self._cancel.is_set():
            self._finish(run, "cancelled", NOTHING_FLOWN)
            return []
        if dsl is None:
            dsl = self._plan(run)
            if dsl is None:
                if run.result is None and self._cancel.is_set():
                    self._finish(run, "cancelled", NOTHING_FLOWN)
                return []
        else:
            self.history.append({"role": "user", "content": text if source == "dsl" else f"{text} ({dsl})"})
        try:
            steps = compile_plan(dsl)
            check_plan(steps, self._pose(), self.envelope)
        except PlanError as exc:
            self._update(run, plan=dsl)
            self._finish(run, "rejected", f"Plan rejected: {exc}")
            return []
        self._update(run, plan=dsl, steps=[{"command": s.rendered, "status": "pending", "reason": ""} for s in steps])
        self.events.emit("plan.created", runId=run.id, dsl=dsl, tasks=[s.rendered for s in steps],
                         summary=f"Plan: {dsl}")
        searches = any(s.name in ("find", "near") for s in steps)
        if searches:
            self.drone.eyes.open()  # the video and the model take seconds to start: while the plan is read
        if self.require_approval:
            answer = self._ask(run, "approval", "Nothing flies until you approve.", plan=dsl)
            if not answer or not answer.get("approve"):
                summary = NOTHING_FLOWN if self._cancel.is_set() else "The plan was cancelled; nothing was flown."
                self._finish(run, "cancelled", summary)
                return []
        self.events.emit("plan.approved", runId=run.id, by="operator" if self.require_approval else "auto",
                         summary="Plan approved" if self.require_approval else "Plan approved automatically")
        if searches:
            problem = self.drone.eyes.wait_ready(self._cancel)
            if problem:  # a search that cannot see is not worth a takeoff
                stopped = self._cancel.is_set()
                self._finish(run, "cancelled" if stopped else "failed", (
                    "" if stopped else f"The camera is not ready: {problem}. ") + (
                    self._whereabouts() if self.drone.flying else NOTHING_FLOWN))
                return []
        self._blocks = []
        done: list = []      # results of the steps flown so far that went well
        missed = None        # the search or the flight up to something that failed, until a later one goes well
        base, tries, why = 0, 0, ""
        while True:
            report = self._fly(run, steps, base)
            done += [r for r in report.results if r.ok]
            failed = report.failed
            if missed is not None and any(r.ok and r.step.name == missed.step.name for r in report.results):
                missed = None
            if failed is None:
                break
            if failed.found_nothing or failed.not_approached:
                missed = failed
            if not self._may_recover(run, failed):
                self._just_end(run, failed, steps[len(report.results):], base + len(report.results))
                break
            if tries == MAX_RECOVERIES:
                why = f"no more than {MAX_RECOVERIES} recoveries are tried"
                self._just_end(run, failed, steps[len(report.results):], base + len(report.results))
                break
            tries += 1
            flown = len(report.results)
            recovery, why = self._recover(run, done, failed, steps[flown:], base + flown)
            if recovery is None:
                if run.recoveries[-1]["plan"] is None:  # else the operator said no to it, and says what is next
                    self._just_end(run, failed, steps[flown:], base + flown)
                break
            wanted = [failed.step, *steps[flown:]]
            base, steps = base + flown, recovery
            if self._gave_up(wanted, recovery, failed):
                why = (_clause(failed, _several(run)) if failed.found_nothing or failed.not_approached else
                       "I chose to land instead of finishing")
        if missed is not None and report.success and not why and (missed.not_approached or not _OTHERWISE.search(run.text)):
            why = _clause(missed, _several(run))
        self._close_run(run, report, done, base, tries, why)
        return done

    def _just_end(self, run: Run, failed, rest: list, base: int):
        """Finding nothing is an answer, not a fault: a plan that only had to land after it still does. So it does
        when the drone may not fly up to what it found."""
        landing = next((i for i, s in enumerate(rest) if s.name in ("ld", "rtl")), None)
        if ((failed.found_nothing or failed.not_approached) and landing is not None
                and all(s.name in ENDINGS for s in rest) and self.drone.flying and not self._cancel.is_set()):
            self._fly(run, [rest[landing]], base + landing)  # a message before it was for when all went well

    def _fly(self, run: Run, steps: list, base: int) -> ExecutionReport:
        """Fly `steps`, which are the run's steps from number `base` on."""
        self._update(run, phase="executing", summary="Flying…")

        def on_event(kind, **data):
            if kind == "find.look":
                data = self._keep_look(run, data)
            if data.get("index") is not None:
                index = data["index"] = data["index"] + base
                with self._lock:
                    if index < len(run.steps):
                        if kind == "task.started":
                            run.steps[index].update(status="running")
                        elif kind in ("verify.result", "task.cancelled"):
                            run.steps[index].update(status=data.get("status", "cancelled"),
                                                    reason=data.get("reason", ""),
                                                    corrected=data.get("corrected", False),
                                                    corrections=data.get("corrections", 0),
                                                    resends=data.get("resends", 0),
                                                    expected=data.get("expected", {}),
                                                    observed=data.get("observed", {}))
            self.events.emit(kind, runId=run.id, **data)

        return execute(self.drone, steps, cancel=self._cancel, emit=on_event, check=self.strategy != "open_loop",
                       fixes=self.rule_fixes)

    def _keep_look(self, run: Run, data: dict) -> dict:
        """Save a search's picture in the session folder, and give its event a small one to show."""
        jpeg = data.pop("image")
        run.looks += 1
        if self.folder is not None:
            path = self.folder / "looks" / f"run_{run.id:03d}_{run.looks:02d}.jpg"
            try:
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(jpeg)
                data["file"] = f"looks/{path.name}"
            except OSError:  # a full disk must not stop a flight
                pass
        return {**data, "image": _small_picture(jpeg)}

    @staticmethod
    def _gave_up(wanted: list, recovery: list, failed) -> bool:
        """Whether a recovery plan only lands although more than a landing was left to fly. After a search, or a
        flight up to something, one that only waits gives up as well."""
        idle = (*ENDINGS, "hv", "o") if failed.found_nothing or failed.not_approached else ENDINGS
        return all(s.name in idle for s in recovery) and any(s.name not in idle for s in wanted)

    def _close_run(self, run: Run, report: ExecutionReport, done: list, base: int, tries: int, why: str):
        """End a run whose steps were flown. `done` are the results that went well. `why` says why the LLM did not get it finished."""
        if report.success and not why:
            unverified = sum(s["status"] == "unverified" for s in run.steps)
            # The outcome is shown on its own, so the summary says only what it adds.
            moves = f"{unverified} horizontal move{'s' if unverified > 1 else ''}"
            missing = (f"no mission pad measured {'them' if unverified > 1 else 'it'}" if self.drone.mission_pads
                       else "the TT cannot measure horizontal distance")
            notes = [f"I couldn't verify {moves}: {missing}."] if unverified else []
            if self.strategy == "open_loop":
                notes = ["Open loop: no step was checked."]
            if tries:
                notes.insert(0, f"I replanned {'once' if tries == 1 else f'{tries} times'} on the way.")
            found = _found_words(done, _several(run))
            told = ([*found, *notes, "I'm hovering here. What should I do next?"] if self.drone.flying else
                    [*found, "Then I landed." if found else "I've landed.", *notes])
            self._finish(run, "completed", " ".join(told))
            return
        failed = report.failed
        if self._cancel.is_set() or (failed is not None and failed.status == "cancelled"):
            summary, result = "", "cancelled"  # the outcome, "Stopped", is shown on its own
        elif failed is not None and (failed.found_nothing or failed.not_approached):
            summary, result = f"{failed.say(_several(run)) or f'{failed.reason}.'} " + (f"{why[0].upper()}{why[1:]}. " if why else ""), "failed"
        elif failed is None:
            summary, result = f"I didn't finish: {why}. ", "failed"
        else:
            step = base + report.results.index(failed) + 1
            summary, result = f"I stopped at step {step}: {failed.reason}. ", "failed"
            if why:
                summary += f"{why[0].upper()}{why[1:]}. "
        self._finish(run, result, (summary + self._whereabouts()).strip())
