"""Fly missions on the real-TT simulator through the whole flight stack, as on the real drone.

Each flight is a `FlightSession` on a `TelloDriver` of kind "tt" (the real-drone code path: rule-based
recovery, approvals, the takeoff resend, the landed-itself check, state.csv) whose drone is a `RealTello`.
Plans are approved as an operator would, and a drone left hovering after a failed run is landed (/land),
as the tester did. The ground truth is sampled alongside, so a flight can be judged as the tape and the
pads judged the real ones.

`STAGES` are the recorded real-drone tests (docs/real-drone-tests.md, stages B-F), with their settings and
pass rules, so the simulator can be scored against the 25 real flights of December 25, 2026. Stage G needs
the language model and is not flown here.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import math
import statistics
from pathlib import Path
import threading
import time

from drone_harness.drone import TelloDriver
from drone_harness.drone.faults import TURNS, Fault, ShortTurns
from drone_harness.flight import Envelope
from drone_harness.mission import FlightSession
from drone_harness.realsim.logs import SIMULATED_MARK
from drone_harness.realsim.scenes import Scene
from drone_harness.realsim.tello import RealTello
from drone_harness.vision import Eyes, yolo


MODEL = yolo.Yolo()  # one for all the flights at once; it loads at the first search


@dataclass
class Mission:
    name: str
    request: str
    dsl: str
    pads: bool = False
    pad_gap_m: float = 0.5
    speed_cm_s: int = 30
    short_turns: bool = False
    rule: str = ""                   # the pass rule, for people
    real_passed: tuple[int, int] | None = None   # passed, flown: the real result on December 25, 2026


STAGES = {
    "B": Mission("B", "Take off to 1 m, hover 5 seconds, then land", "tk(1);hv(5);ld;",
                 rule="hovers 0.8-1.2 m high and lands", real_passed=(5, 5)),
    "C": Mission("C", "Take off to 1 m, turn right 90 degrees, then land", "tk(1);tcw(90);ld;",
                 rule="the turn ends at 82-98 degrees", real_passed=(4, 5)),
    "D": Mission("D", "Take off to 1 m, go forward 1 m, then land", "tk(1);mf(1);ld;",
                 rule="lands within 0.3 m of the mark 1 m ahead", real_passed=(1, 4)),
    "E": Mission("E", "Take off to 80 cm, go forward 70 cm, go right 70 cm, go back 70 cm, go left 70 cm, then land",
                 "tk(0.8);mf(0.7);mr(0.7);mb(0.7);ml(0.7);ld;", pads=True, pad_gap_m=0.5,
                 rule="all four sides measured by the pads, each 0.5-0.9 m", real_passed=(0, 5)),
    "F": Mission("F", "Take off to 1 m, turn right 90 degrees, then land", "tk(1);tcw(90);ld;", short_turns=True,
                 rule="the turn ends at 82-98 degrees (expected: no, the test fault cuts it short)", real_passed=(0, 5)),
}


@dataclass
class Flight:
    mission: str
    seed: int
    result: str = ""
    passed: bool | None = None
    why: str = ""
    steps: list[dict] = field(default_factory=list)
    events: list[str] = field(default_factory=list)      # what the simulated drone's link did
    notices: list[str] = field(default_factory=list)
    seconds: float = 0.0
    folder: str = ""
    error: str = ""
    moved_m: float | None = None       # stage D: how far it landed from where it took off (the tape's measure)


class _Truth:
    """Samples where the simulated drone really is, ten times a second, with the step being flown."""

    def __init__(self, session: FlightSession, tello: RealTello):
        self.session, self.tello = session, tello
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.wait(0.1):
            run, step = self.session._running_step()
            self.samples.append({**self.tello.truth(), "run": run, "step": step})

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=2)


def with_scene(mission: Mission, scene: Scene | None) -> Mission:
    """The mission as the scene's Settings fly it: pads on or off, the gap Settings is told, the speed."""
    if scene is None:
        return mission
    gap = scene.settings_pad_gap_m if scene.settings_pad_gap_m is not None else scene.pad_gap_m
    return Mission(mission.name, mission.request, mission.dsl,
                   pads=mission.pads if scene.pads is None else scene.pads,
                   pad_gap_m=mission.pad_gap_m if gap is None else gap,
                   speed_cm_s=scene.speed_cm_s or mission.speed_cm_s, short_turns=mission.short_turns,
                   rule=mission.rule, real_passed=mission.real_passed)


def _session(mission: Mission, tello, folder: Path, kind: str = "tt") -> FlightSession:
    envelope = Envelope(max_height_m=1.5, max_radius_m=2.0, speed_cm_s=mission.speed_cm_s, min_battery_pct=30,
                        land_battery_pct=20, mission_pads=mission.pads, pad_gap_m=mission.pad_gap_m)
    drone = TelloDriver(tello, kind=kind, speed_cm_s=mission.speed_cm_s)
    drone.connect()
    if getattr(tello, "video", None) is not None:
        drone.eyes = Eyes(drone.camera, MODEL)
    if mission.short_turns:
        drone.short_turns = ShortTurns(Fault("short", TURNS, times=2, amount=0.6))
    return FlightSession(drone, planner=None, envelope=envelope, require_approval=True, runtime_dir=folder,
                         strategy="rule_based")


def fly(mission: Mission, *, seed: int, folder: Path, failures: float = 1.0, battery: float | None = None,
        profile: dict | None = None, time_scale: float = 1.0, old_sim: bool = False,
        scene: Scene | None = None) -> Flight:
    """Fly `mission` once on a fresh simulated TT; the logs go to `folder` (runs/<time>/, marked SIMULATED).
    `old_sim` flies it on the project's kinematic simulator instead (SimTello, the driver's "sim" path), for
    comparison: it is what the simulator results so far were flown on. `scene` sets the room and conditions
    (scenes.py)."""
    mission = with_scene(mission, scene)
    if battery is None and scene is not None and scene.battery is not None:
        battery = scene.battery
    flight = Flight(mission.name, seed)
    started = time.monotonic()
    if old_sim:
        from drone_harness.drone import SimTello

        tello = SimTello(seed=seed, battery=battery if battery is not None else 85.0)
    else:
        tello = RealTello(profile, seed=seed, failures=failures, battery=battery if battery is not None else 85.0,
                          time_scale=time_scale, scene=scene)
    try:
        session = _session(mission, tello, folder, kind="sim" if old_sim else "tt")
    except Exception as exc:   # the simulated drone may refuse to connect only through a bug
        flight.error = f"could not start: {exc}"
        return flight
    if session.folder is not None:
        (session.folder / SIMULATED_MARK).write_text("Flown by the real-TT simulator, not the drone.\n")
        flight.folder = str(session.folder)
    truth = _Truth(session, tello)
    finished = threading.Event()
    outcome: dict = {}

    def on_event(event: dict):
        if event["type"] == "run.finished":
            outcome.update(event)
            finished.set()
        elif event["type"] == "system.notice":
            flight.notices.append(event.get("summary", ""))

    session.events.subscribe(on_event)
    try:
        session.submit("/dsl " + mission.dsl)   # as an operator types a plan: no model needed
        deadline = time.monotonic() + 240 * time_scale
        while not finished.wait(0.05):
            prompt = session.prompt
            if prompt and not prompt.get("answered"):
                try:
                    if prompt["kind"] == "approval":
                        session.reply(prompt["id"], approve=True)
                    else:
                        session.reply(prompt["id"], skip=True)
                except Exception:
                    pass
            if time.monotonic() > deadline:
                flight.error = "the run did not finish within 4 minutes"
                break
        # A drone left hovering is landed, as the tester did with /land.
        if session.drone.flying:
            try:
                session.land()
            except Exception:
                pass
            end = time.monotonic() + 30 * time_scale
            while session.drone.flying and time.monotonic() < end:
                time.sleep(0.1)
        time.sleep(0.5 * time_scale)
    finally:
        truth.stop()
        session.close()
    record = session.run.to_dict() if session.run else {}
    flight.result = outcome.get("outcome", record.get("result") or "")
    flight.steps = [{k: s.get(k) for k in ("command", "status", "reason")} for s in record.get("steps", [])]
    flight.events = [] if old_sim else [f"{t:6.2f} s  {text}" for t, text in tello.log
                                        if not text.startswith("got: EXT") and not text.startswith("got: battery")]
    flight.seconds = round(time.monotonic() - started, 1)
    flight.passed, flight.why = judge(mission, flight, truth.samples)
    return flight


def _steps(samples: list[dict], prefix: str) -> list[dict]:
    return [s for s in samples if s["step"].startswith(prefix)]


def judge(mission: Mission, flight: Flight, samples: list[dict]) -> tuple[bool | None, str]:
    """Pass or fail by the stage's rule, from the ground truth (as the tape measured the real flights)."""
    if not samples:
        return False, "no flight"
    takeoff = next((s for s in samples if s["flying"]), None)
    if takeoff is None:
        return False, "never took off"
    landed = samples[-1]
    if mission.name == "B":
        hover = [s["z"] for s in _steps(samples, "hv(")]
        if not hover:
            return False, "never hovered"
        # The real flights were judged by one height reading during the hover: the median here.
        height = statistics.median(hover)
        ok = flight.result == "completed" and 0.8 <= height <= 1.2 and not landed["flying"]
        return ok, f"hovered at {height:.2f} m"
    if mission.name in ("C", "F"):
        start = next((s for s in samples if s["step"].startswith("tcw(")), None)
        if start is None:
            return False, "never turned"
        turned = [s["yaw"] - start["yaw"] for s in samples if s["step"].startswith("tcw(") or s["step"] == ""]
        last = [s["yaw"] for s in samples if s["flying"]]
        change = (last[-1] if last else start["yaw"]) - start["yaw"]
        return 82 <= change <= 98, f"turned {change:.0f}°"
    if mission.name == "D":
        start = samples[0]
        target = (start["x"] + math.cos(math.radians(start["yaw"])), start["y"] + math.sin(math.radians(start["yaw"])))
        miss = math.dist((landed["x"], landed["y"]), target)
        moved = math.dist((landed["x"], landed["y"]), (start["x"], start["y"]))
        ok = flight.result == "completed" and miss <= 0.3
        if flight.result == "completed":
            flight.moved_m = moved
        return ok, f"landed {moved:.2f} m from the start, {miss:.2f} m from the mark"
    if mission.name == "E":
        measured = [s for s in flight.steps if s["command"][:2] in ("mf", "mr", "mb", "ml")
                    and (s.get("reason") or "").startswith("Mission pads")]
        return len(measured) == 4, f"{len(measured)} of 4 sides measured by the pads"
    return None, ""


def fly_many(missions: list[Mission], *, repeats: int, folder: Path, failures: float = 1.0, jobs: int = 6,
             seed0: int = 1, on_flight=None, profile: dict | None = None, time_scale: float = 1.0,
             old_sim: bool = False, scene: Scene | None = None) -> list[Flight]:
    """Fly each mission `repeats` times, `jobs` at once (each on its own simulated drone, in real time)."""
    # Each mission its own seeds: the same seed would give every stage the same takeoff and the same losses.
    plan = [(mission, seed0 + i + 1000 * k) for k, mission in enumerate(missions) for i in range(repeats)]
    results: list[Flight] = []

    def one(item):
        mission, seed = item
        flight = fly(mission, seed=seed, folder=folder / f"{mission.name}_{seed:03d}", failures=failures,
                     profile=profile, time_scale=time_scale, old_sim=old_sim, scene=None if old_sim else scene)
        if on_flight:
            on_flight(flight)
        return flight

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        results.extend(pool.map(one, plan))
    return results
