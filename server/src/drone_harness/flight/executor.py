"""Fly compiled steps one at a time and check each against live TT telemetry.

What can be verified on a TT without external tracking:

- height (the downward ToF sensor; see `Heights` in the driver) for takeoff,
  climbs, descents, and landing,
- yaw for turns,
- flight state for everything else.

Horizontal moves are acknowledged by the drone but their distance is not
measured (there is no GPS), so they are reported as `unverified` rather than
`verified`, unless Settings turns mission pads on and a pad is in view at both
ends of the move (see `drone/pads.py`): then the move is measured, and corrected
once if it ended more than PAD_CORRECT_M off along or across the move, with the
TT's own pad `go` to where it should have ended on the pad in view (a plain `go`
if the TT refuses that and the miss is over 0.2 m). Still more than PAD_TOLERANCE_M
off after that, the step deviates and the plan stops. A move is judged from where
the plan had the drone as it began, not where the drone was (drone.pad_spot: the
pad's centre after a takeoff over one, then each move's end as asked), so a drift
between moves is made up too rather than adding up; a plan starts its path from
where the drone is. A miss over
MAX_PAD_CORRECTION_M is not corrected (a misread pad, or pads laid out differently
from Settings, is likelier): the step deviates. Nor is one corrected while the
heading on the pads is only approximate (the pad yaw's direction is not known yet;
see `drone/pads.py`), or when the drone turned during the move. After a takeoff
over a pad, its reading sets the position estimate (the pad's centre is the takeoff
point), and a drone over PAD_CORRECT_M off the centre, or HEIGHT_TRIM_M or more from
the height asked (the TT takes off to about 0.8 m and climbs no less than 0.2 m), is
flown over it at that height with the pad `go`, so moves begin where the pad is in view.
In the simulator (`drone.pad_search`; the TT sends nothing for it) a move that should end over a
pad with none in view there is not left unmeasured: the drone looks for the pads in one or two
moves inside the flight area (_look_for_pads), and the move is judged and corrected from what it finds. A move
that began with no pad in view is judged the same way if it ends with one. If it finds none, the
position is lost: the step deviates and the plan stops, as flying on would only guess where to.
A horizontal move whose reply is lost counts when the pads show the drone at its end
(as a turn's does when the heading shows it, and a climb's when the height does), and is
then corrected like any other; it is never sent again, and without a pad to show it the
step fails. A turn or a climb that telemetry shows never began is sent once more.
One small correction is attempted when a height or yaw residual
is out of tolerance. A height is not corrected when the ToF and `h` changed
differently during the step (a table under the drone, or a sensor fault): the
step deviates and the plan stops with the drone hovering. A step judges its
start and end heights from one sensor: the ToF when both ends have a reading
(a missing one is waited for up to TOF_GAP_S), else `h`.

Steps read only fresh telemetry: if the state packets stop, the step fails and
the drone hovers rather than fly from an old height. A flying step that starts
with the battery at the landing level lands instead.

A step that is still wrong is corrected, or a lost command sent again, once; `fixes` allows more,
measuring again after each.

`execute(..., check=False)` flies open loop, for comparison in the simulator: every step is
sent once and nothing is checked or corrected.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
from typing import Callable

from drone_harness.drone.driver import (FRONT_RANGE_M, MAX_MOVE_M, MIN_MOVE_M, PAD_WAIT_S, TOF_GAP_S, DroneError, Heights,
                                        LowBattery, NoReply, TelloDriver)
from drone_harness.drone.pads import NO_PAD, PadFix, moved, pad_target, search_move
from drone_harness.flight.describe import number
from drone_harness.flight.dsl import Step
from drone_harness.flight.approach import REACH_M, STOP_M, WRONG, Approach
from drone_harness.flight.search import Search, Stopped, Target, list_things
from drone_harness.vision.things import a_thing, kind_of, thing_in

HEIGHT_TOLERANCE_M = 0.2
REFUSED_S = 1.0       # before a turn of a search that the drone refused is tried again
SURFACE_STEP_M = 0.3  # the ToF and `h` changing this differently during a step: the surface did, or a sensor
YAW_TOLERANCE_DEG = 8.0
PAD_TOLERANCE_M = 0.2       # along and across a move: still further off after its correction, it deviates
MAX_PAD_CORRECTION_M = 0.5  # pads showing a larger miss are not trusted to correct it
# A drone further than this off where it should be over the pads (along or across a move's end;
# from the pad's centre after a takeoff) is flown there with the TT's pad `go`, which has no 0.2 m
# minimum. The takeoff drifted it 0.1-0.2 m, and at 0.8 m the camera lost a pad 0.2-0.3 m off its
# centre (December 21, 2026), so a move begun off centre soon left the pad's view. The drone drifts
# about 0.04 m/s in a hover, so a correction cannot be held to much less, and it is judged against
# PAD_TOLERANCE_M.
PAD_CORRECT_M = 0.1
# A takeoff ending short of (or over) its height by this much, but less than the TT's smallest climb
# (0.2 m), is trimmed with the pad `go` when a pad is in view: the first flights stopped at 0.82 m of 1 m.
HEIGHT_TRIM_M = 0.05
STILL_M = 0.1  # a height that changed less than this did not follow a climb: the TT's smallest is 0.2 m
TAKEOFF_HEIGHT_M = 0.8  # where the TT's own takeoff ends, for open loop, which does not measure it
RESENT = "The drone did not get the command, so it was sent again. "

FRONT_STOP_M = 0.4      # a forward move ends at least this far before what the front sensor sees
FRONT_PIECE_M = 0.8     # as far as it flies on one look with nothing in sight

Emit = Callable[..., None]


@dataclass
class StepResult:
    step: Step
    status: str            # verified | unverified | deviated | failed | cancelled
    reason: str
    expected: dict = field(default_factory=dict)
    observed: dict = field(default_factory=dict)
    corrected: int = 0     # how often the difference was flown
    resent: int = 0        # how often the drone never got the command, so it was sent again
    left: str | None = None  # what the sensors show is still to fly of it, as DSL; None if they cannot tell
    blocked: float | None = None  # how far ahead something stands in the way, in metres
    lost: bool = False     # the drone no longer knows where it is, so nothing may fly it sideways
    # What came of a `find` or a `near` as the drone tells the operator, with "{it}" for the thing. `reason` has the facts, for
    # the logs and for the LLM that replans.
    said: str = ""

    def say(self, by_name: bool = False) -> str:
        """`said`, with the thing called "it" unless that could be more than one."""
        thing = self.observed.get("found") or next(iter(self.step.args), "") if self.step.name == "find" else ""
        by_name = by_name or len(self.step.args) > 1 or a_thing(thing or "it") == thing  # "scissors" are not an "it"
        return self.said.replace("{it}", f"the {thing}" if thing and by_name else "it")

    @property
    def ok(self) -> bool:
        return self.status in ("verified", "unverified")

    @property
    def found_nothing(self) -> bool:
        """A search that went well and did not see what it looked for."""
        return self.status == "failed" and self.observed.get("found", "") is None

    @property
    def not_approached(self) -> bool:
        """A `near` that stopped because something about the thing was not right, with the drone well."""
        return self.status == "failed" and "ended" in self.observed

    @property
    def lost_sight(self) -> bool:
        return self.not_approached and self.observed["ended"] == "lost"

    def to_dict(self) -> dict:
        return {"command": self.step.rendered, "status": self.status, "reason": self.reason,
                "expected": self.expected, "observed": self.observed, "corrected": bool(self.corrected),
                "resent": bool(self.resent), "corrections": self.corrected, "resends": self.resent,
                **({"said": self.say()} if self.said else {})}


@dataclass
class ExecutionReport:
    results: list[StepResult]

    @property
    def success(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failed(self) -> StepResult | None:
        return next((r for r in self.results if not r.ok), None)


class Unfinished(DroneError):
    """A climb or a turn that did not end as asked, and what is still `left` of it, as DSL."""

    def __init__(self, message: str, left: str, resent: int):
        super().__init__(message)
        self.left, self.resent = left, resent


def _still(*, forward: float = 0.0, right: float = 0.0, up: float = 0.0, turn: float = 0.0) -> str:
    """The DSL that flies this, without the parts the TT cannot: a move under 0.2 m or a turn under 1°."""
    parts = ((forward, "mf", "mb", MIN_MOVE_M), (right, "mr", "ml", MIN_MOVE_M), (up, "mu", "md", MIN_MOVE_M),
             (turn, "tcw", "tccw", 1))
    return "".join(f"{more if value > 0 else less}({number(abs(value))});"
                   for value, more, less, least in parts if abs(value) >= least)


def _wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def _deg(value: float) -> int:
    """Whole degrees in (-180, 180] for messages, so -180 and 180 read the same."""
    whole = round(value) % 360
    return whole - 360 if whole > 180 else whole


def _start_heights(drone: TelloDriver, cancel: threading.Event) -> Heights:
    """The readings as a step begins. The surface check needs a ToF reading at both ends, so a
    missing one is waited for briefly if the ToF read just before (see TOF_GAP_S)."""
    return drone.fresh_heights(tof_wait_s=TOF_GAP_S if drone.tof_recent else 0.0, cancel=cancel)


def _end_heights(drone: TelloDriver, since: Heights, cancel: threading.Event) -> Heights:
    """The readings as a step ends; never old ones, since corrections fly the difference from them.
    If the ToF had a reading `since`, a missing one now is waited for briefly (see TOF_GAP_S)."""
    return drone.fresh_heights(tof_wait_s=TOF_GAP_S if since.tof is not None else 0.0, cancel=cancel)


def _in_one_frame(since: Heights, now: Heights, target: float) -> tuple[float, float, bool]:
    """`target` (set from `since.best`) and the height now, both from the ToF when both ends have a
    reading, else both from `h`; and whether `h` was used. The ToF at one end against `h` at the
    other would differ by the height of whatever is under the drone, and correct by that much."""
    if since.tof is not None and now.tof is not None:
        return target, now.tof, False
    if since.h is None or now.h is None:
        raise DroneError("No height reading from the same sensor at both ends of the step")
    return target - since.best + since.h, now.h, True


def _surface_change(before: Heights, after: Heights) -> float | None:
    """How far the surface under the drone seems to have risen (+) or fallen (-) since `before`: the
    ToF and `h` (which furniture does not change) disagree by more than SURFACE_STEP_M. None when
    they agree, or when either has no reading at both ends."""
    if None in (before.tof, after.tof, before.h, after.h):
        return None
    change = (after.h - before.h) - (after.tof - before.tof)
    return change if abs(change) > SURFACE_STEP_M else None


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def _yaw(drone: TelloDriver) -> float:
    drone.require_fresh_telemetry()
    value = drone.yaw()
    if value is None:
        raise DroneError("No yaw telemetry from the drone")
    return value


def _climb(drone: TelloDriver, delta: float):
    """Change height by delta metres, skipping changes below the TT minimum."""
    while abs(delta) >= MIN_MOVE_M:
        piece = max(-MAX_MOVE_M, min(MAX_MOVE_M, delta))
        drone.move("up" if piece > 0 else "down", abs(piece))
        delta -= piece


def _climb_once(drone: TelloDriver, delta: float, since: Heights, cancel: threading.Event,
                fixes: int = 1) -> tuple[str, int]:
    """Fly one climb or descent of `delta` metres. When no reply comes, the height settles it, as by
    the time the reply is overdue a climb that ran is over: one that finished counts, and one that
    never began is sent again, up to `fixes` times. The words for the step's reason, and how often it was sent again."""
    said, resent = "", 0
    while True:
        try:
            drone.move("up" if delta > 0 else "down", abs(delta))
            return said, resent
        except NoReply as exc:
            target, now, _ = _in_one_frame(since, _end_heights(drone, since, cancel), since.best + delta)
            climbed = now - (target - delta)
            if cancel.is_set():
                raise
            if abs(climbed) >= STILL_M:
                if abs(target - now) > HEIGHT_TOLERANCE_M:
                    raise Unfinished(f"{exc}, and it climbed {climbed:.2f} m of {delta:.2f} m",
                                     _still(up=target - now), resent) from exc
                return said + "The drone sent no reply, but its height shows the move finished. ", resent
            if resent >= fixes:
                raise Unfinished(f"{exc}, and its height did not change, so it did not get the command, "
                                 f"sent {_times(resent + 1)}", _still(up=delta), resent) from exc
            drone.stay_awake()
            said, resent = RESENT, resent + 1


def _check_height(drone: TelloDriver, step: Step, target: float, since: Heights,
                  cancel: threading.Event, fixes: int = 1) -> StepResult:
    """Compare the height with `target`, set from the readings `since` the step began, and correct
    it up to `fixes` times. If the ToF and `h` disagree about the change, neither is trusted: no correction, and
    the step deviates so the plan stops. A hold or landing asked for meanwhile skips the correction."""
    now = _end_heights(drone, since, cancel)
    goal, observed, by_h = _in_one_frame(since, now, target)
    residual = goal - observed
    surface = _surface_change(since, now)
    corrected, ref = 0, since
    for _ in range(fixes):
        if cancel.is_set() or surface is not None or abs(residual) <= HEIGHT_TOLERANCE_M \
                or abs(residual) < MIN_MOVE_M:
            break
        _climb(drone, residual)
        corrected += 1
        # Judged from the latest readings that had the step's frame, so drift between the two
        # sensors before the climb does not count against it; then the surface check again.
        ref = ref if by_h else now
        now = _end_heights(drone, ref, cancel)
        goal, observed, by_h = _in_one_frame(ref, now, target)
        residual = goal - observed
        surface = _surface_change(since, now)
    expected = {"height_m": round(goal, 2), "tolerance_m": HEIGHT_TOLERANCE_M}
    seen = {"height_m": round(observed, 2), "residual_m": round(residual, 2)}
    if cancel.is_set():  # a hold or landing cut a wait short: judged from what it had, and not corrected
        return StepResult(step, "cancelled", f"Stopped by the operator at {observed:.2f} m (target {goal:.2f} m)",
                          expected, seen, corrected)
    status = "verified" if abs(residual) <= HEIGHT_TOLERANCE_M and surface is None else "deviated"
    reason = f"Height {observed:.2f} m (target {goal:.2f} m)"
    if by_h:
        reason += " by `h`: the ToF had no reading"
    if surface is not None:
        so = "by the end of the correction" if corrected else "so it was not corrected"
        reason = (f"The ToF and `h` heights changed {abs(surface):.2f} m apart: the surface under the drone "
                  f"{'rose' if surface > 0 else 'fell'}, or a sensor is wrong, {so}. {reason}")
    # Not what a moved surface or an untrusted sensor says is left.
    return StepResult(step, status, reason, expected, seen, corrected,
                      left=_still(up=residual) if surface is None else None)


def _turn(drone: TelloDriver, step: Step, signed: float, cancel: threading.Event, fixes: int = 1,
          trim_deg: float = YAW_TOLERANCE_DEG / 2) -> StepResult:
    """`trim_deg`: a first miss up to this much is left as it is."""
    start = _yaw(drone)
    lost, resent, sending = "", 0, abs(signed) >= 1
    while sending:
        try:
            drone.rotate(signed)
            sending = False
        except NoReply as exc:
            # The heading settles it: by the time the reply is overdue, a turn that ran is over.
            turned = _wrap(_yaw(drone) - start)
            if abs(_wrap(turned - signed)) <= YAW_TOLERANCE_DEG:
                lost += "The drone sent no reply, but its heading shows the turn finished. "
                sending = False
            elif abs(turned) > YAW_TOLERANCE_DEG:
                raise Unfinished(f"{exc}, and it turned {_deg(turned)}° of {_deg(signed)}°",
                                 _still(turn=_wrap(signed - turned)), resent) from exc
            elif resent >= fixes or cancel.is_set():
                raise Unfinished(f"{exc}, and it did not turn, so it did not get the command"
                                 f"{f', sent {_times(resent + 1)}' if resent else ''}", _still(turn=signed),
                                 resent) from exc
            else:
                drone.stay_awake()
                lost, resent = RESENT, resent + 1
    target = _wrap(start + signed)
    observed = _yaw(drone)
    residual = _wrap(target - observed)
    corrected = 0
    for _ in range(fixes):
        # The first correction makes a small miss smaller; more are only for a turn still out of tolerance.
        if cancel.is_set() or abs(residual) <= (YAW_TOLERANCE_DEG if corrected else trim_deg):
            break
        drone.rotate(residual)
        corrected += 1
        observed = _yaw(drone)
        residual = _wrap(target - observed)
    reason = f"{lost}Heading {_deg(observed)}° (target {_deg(target)}°)"
    if cancel.is_set():  # a hold or landing: the turn may have been cut short, and was not corrected
        status, reason = "cancelled", f"Stopped by the operator. {reason}"
    else:
        status = "verified" if abs(residual) <= YAW_TOLERANCE_DEG else "deviated"
    return StepResult(step, status, reason,
                      {"yaw_deg": round(target, 1), "tolerance_deg": YAW_TOLERANCE_DEG},
                      {"yaw_deg": round(observed, 1), "residual_deg": round(residual, 1)}, corrected, resent,
                      _still(turn=residual))


def _turning(drone: TelloDriver, step: Step, cancel: threading.Event, fixes: int, stopped: str):
    """How a search or an approach turns. Each turn is checked and sent again as any other, but a miss within the
    tolerance is not trimmed: the picture is wide enough for it. `stopped` begins the error if it cannot go on."""
    def turn(degrees: float, last: bool) -> bool:
        try:
            result = _turn(drone, step, degrees, cancel, fixes, trim_deg=YAW_TOLERANCE_DEG)
        except LowBattery:
            raise
        except DroneError as exc:  # no reply, or refused: "error Not joystick" while it still does the last command
            if cancel.is_set():
                return False
            if last or not drone.flying:  # what is left of the turn is not what is left of the search
                raise DroneError(f"{stopped}: {exc}") from exc
            drone.stay_awake()
            if not isinstance(exc, (NoReply, Unfinished)):  # those have waited already
                cancel.wait(REFUSED_S)
            return False
        if not result.ok and last:
            raise Stopped(result)
        return result.ok

    return turn


def _find(drone: TelloDriver, step: Step, cancel: threading.Event, emit: Emit, fixes: int) -> StepResult:
    """Look round for the things named and face the one found (see search.py)."""
    expected = {"find": list(step.args)}
    drone.found = None
    search = Search(drone, step.args, cancel, emit, _turning(drone, step, cancel, fixes, "The search stopped"),
                    lambda: _yaw(drone))
    try:
        found = search.run()
    except Stopped as stop:
        if cancel.is_set() or stop.result is None:
            return _held(drone, step, "Search stopped by the operator")
        return StepResult(step, "deviated", f"The search stopped: a turn went wrong. {stop.result.reason}", expected)
    others = [r["what"] or f"{a_thing(thing_in(r['wanted']))} that is not {a_thing(r['wanted'])}" for r in search.rejected]
    if found is None:
        reason = f"Looked all the way round and did not see {list_things(step.args)}"
        if others:
            reason += f". Not what was asked for: {'; '.join(dict.fromkeys(others))}"
        return StepResult(step, "failed", reason, expected, {
            "found": None, "looks": search.looks, **({"rejected": search.rejected} if others else {})},
            said="I looked all the way around and couldn't find "
                 + ("{it}." if len(step.args) == 1 else f"{' or '.join(f'the {name}' for name in step.args)}."))
    sight, verdict, name = found.sight, found.verdict, search.things[found.wanted]
    drone.found = Target(found.wanted, found.heading, down=found.down)
    if sight is None:
        return StepResult(step, "verified", f"Found {a_thing(found.wanted)}, facing it. {verdict.by} sees it there, YOLO does not", expected,
                          {"found": found.wanted, "heading_deg": round(_yaw(drone), 1), "looks": search.looks, "checked_by": verdict.model},
                          said="I found {it}, right in front of me, but I can't tell how far away it is.")
    away = search.away(found.wanted, sight)
    facing = "facing it" + (f", about {away:.1f} m away" if away else "")
    ahead = f", about {away:.1f} m in front of me" if away else ", right in front of me"
    observed = {"found": found.wanted, "seen_as": sight.name, "confidence": round(sight.confidence, 2),
                "heading_deg": round(_yaw(drone), 1), "looks": search.looks,
                **({"distance_m": round(away, 1)} if away else {}), **({"rejected": search.rejected} if others else {})}
    if verdict is not None and verdict.fits:
        seen = f". {verdict.by} sees: {verdict.what}" if verdict.what else ""
        return StepResult(step, "verified", f"Found {a_thing(found.wanted)} ({sight.confidence:.0%}), {facing}{seen}", expected,
                          {**observed, "checked_by": verdict.model, "what": verdict.what}, said=f"I found {{it}}{ahead}.")
    what = a_thing(name) if sight.name == name else f"{a_thing(kind_of(name))}, most likely the {name}"
    unsure = f". No LLM could check that it is {a_thing(found.wanted)}" if found.wanted != name else ""
    return StepResult(step, "verified", f"Found {what} ({sight.confidence:.0%}), {facing}{unsure}", expected, observed,
                      said=f"I found {what if unsure or sight.name != name else '{it}'}{ahead}"
                           + (f", but I couldn't check that it is the {found.wanted}." if unsure else "."))


def _fly_up(drone: TelloDriver, step: Step, cancel: threading.Event, emit: Emit, fixes: int) -> StepResult:
    """Fly up to what the last search faced (see approach.py)."""
    if drone.found is None:
        raise DroneError("Nothing was found in this flight to fly up to")
    wanted = drone.found.wanted
    target = drone.found
    approach = Approach(drone, target, step.args[0] if step.args else target.tall, cancel, emit,
                        _turning(drone, step, cancel, fixes, "The drone stopped on the way"), lambda: _yaw(drone), REFUSED_S)
    expected = {"near": wanted, "distance_m": STOP_M}
    try:
        end = approach.run()
    except Stopped as stop:
        if cancel.is_set() or stop.result is None:
            return _held(drone, step, "Stopped on the way by the operator")
        return StepResult(step, "deviated", f"Stopped on the way: a turn went wrong. {stop.result.reason}", expected)
    finally:
        drone.found = Target(wanted, approach.toward, approach.tall if approach.resized else target.tall)
        if approach.moves:  # where the plan had the drone on the pads is not where it is now
            drone.pad_spot = drone.pad_seen = None
    if end.ended == WRONG:
        drone.found = None
    observed = {"near": wanted, "ended": end.ended, "moves": approach.moves, "flown_m": round(approach.flown, 2),
                "tall_m": round(approach.tall, 2) if approach.tall else None, **({"from_m": round(approach.first, 2)} if approach.first else {}),
                **({"distance_m": round(end.away, 2)} if end.away else {})}
    if not end.ok:
        went = f" It had flown {approach.moves} move{'s' if approach.moves > 1 else ''} towards it" if approach.moves else ""
        return StepResult(step, "failed", f"Stopped: {end.why}.{went}".rstrip("."), expected, observed, said=end.said)
    away = f"about {end.away:.1f} m"
    if not approach.moves:
        reason = f"Already {away} from {a_thing(wanted)}"
        reason += {"near": "", "picture": ". Any nearer, the camera would not see all of it",
                   "area": ". The flight area ends here"}[end.ended]
        said = f"I'm already {away} from it." + {"near": "", "picture": " Any closer and I couldn't see all of it.",
                                                 "area": " My flight area ends here."}[end.ended]
    else:
        reason = f"Flew up to {a_thing(wanted)}: from about {approach.first:.1f} m to {away} away"
        reason += {"near": "", "picture": ", as near as the camera sees it",
                   "reach": f". It flies no more than {REACH_M:g} m for one request", "area": ". The flight area ends here"}[end.ended]
        said = f"I moved closer, from about {approach.first:.1f} m to {end.away:.1f} m." + {
            "near": "", "picture": " Any closer and I couldn't see all of it.",
            "reach": f" I fly no more than {REACH_M:g} m for one request.", "area": " My flight area ends here."}[end.ended]
    if approach.resized:
        reason += f". It is smaller than expected, about {approach.tall * 100:.0f} cm tall"
        said += f" It is smaller than I expected, about {approach.tall * 100:.0f} cm tall."
    if end.verdict is not None and end.verdict.what:
        reason += f". {end.verdict.by} sees: {end.verdict.what}"
        observed["what"] = end.verdict.what
    return StepResult(step, "verified", reason, expected, observed, said=said)


def _offset(forward: float, right: float) -> str:
    return (f"{abs(forward):.2f} m {'forward' if forward >= 0 else 'back'}, "
            f"{abs(right):.2f} m {'right' if right >= 0 else 'left'}")


def _off(residual: tuple[float, float], limit: float = PAD_TOLERANCE_M) -> bool:
    """Further than `limit` off along or across, in whole centimetres as the SDK moves. Beyond the
    tolerance a plain `go` can fly it."""
    return any(abs(round(v * 100)) > round(limit * 100) for v in residual)


def _unmeasured(result: StepResult, why: str) -> StepResult:
    result.status = "unverified"
    result.reason = f"Drone confirmed the move; horizontal distance was not measured: {why}. {result.reason}"
    return result


def _pad_miss(drone: TelloDriver, where: str) -> str:
    return f"{NO_PAD} {where}" if drone.pad_miss == NO_PAD else drone.pad_miss


def _set_position(drone: TelloDriver, origin: tuple[float, float], yaw: float, moved_by: tuple[float, float]):
    """The position estimate: `moved_by` (forward, right) from `origin`, at heading `yaw`."""
    heading = math.radians(yaw)
    drone.set_position_estimate(origin[0] + moved_by[0] * math.cos(heading) - moved_by[1] * math.sin(heading),
                                origin[1] + moved_by[0] * math.sin(heading) + moved_by[1] * math.cos(heading))


def _arrived(drone: TelloDriver, wanted: tuple[float, float], start: PadFix | None, lost: NoReply,
             cancel: threading.Event) -> PadFix:
    """Where the pads show the drone after a move, `wanted` as (forward, right) in metres from `start`,
    whose reply was `lost`: at the move's end, within the tolerance. By the time the reply is overdue a
    move that ran is over. Raises if they show it anywhere else, or cannot tell."""
    end = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel) if start is not None else None
    if cancel.is_set():
        raise lost
    if end is None:
        why = _pad_miss(drone, "at the start" if start is None else "after it")
        raise DroneError(f"{lost}, and the pads cannot show whether it moved: {why}") from lost
    went = moved(start, end, drone.pad_spacing_m)
    if isinstance(went, str):
        raise DroneError(f"{lost}, and the pads cannot show whether it moved: {went}") from lost
    left = (wanted[0] - went[0], wanted[1] - went[1])
    # Nearer the end than the start too: a 0.2 m move not flown at all is within the tolerance.
    if _off(left) or math.hypot(*left) >= math.hypot(*went):
        raise DroneError(f"{lost}, and the pads show it moved {_offset(*went)} "
                         f"(wanted {_offset(*wanted)})") from lost
    return end


def _look_for_pads(drone: TelloDriver, ref: PadFix, wanted: tuple[float, float],
                   cancel: threading.Event) -> tuple[PadFix | None, tuple[float, float] | None]:
    """After a move, `wanted` as (forward, right) in metres from `ref`, with no pad in view at its end:
    if the plan has it end over one, look from a little further inside the pads' square (search_move).
    If there is none in view either, look back over the spot of the plan where a pad was last read
    (drone.pad_seen): a drone that sees it again is on its path, and the pad it flew to is missing. A look
    that would leave the flight area, or is too short for the TT to fly, is left out. The fix, if any, and
    how far (forward, right) from the move's end it was read; (None, None) without a look."""
    end = PadFix(ref.pad, *pad_target(ref, ref, wanted), 0.0, 0.0, 0.0, ref.heading)
    inward = None if drone.pads_doubtful else search_move(end, drone.fresh_height(), drone.pad_spacing_m)
    if inward is None:
        return None, None
    looks, at = [inward], None
    if drone.pad_seen is not None:
        pad, x, y = drone.pad_seen
        back = moved(end, PadFix(pad, x, y, 0.0, 0.0, 0.0, ref.heading), drone.pad_spacing_m)
        looks += [] if isinstance(back, str) else [back]
    for look in looks:
        leg = (look[0], look[1]) if at is None else (look[0] - at[0], look[1] - at[1])
        if not _off(leg, MIN_MOVE_M) or not _inside(drone, leg):
            continue
        drone.go(*leg, 0)
        at = look
        fix = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel)
        if fix is not None or cancel.is_set():
            return fix, at
    return None, at


def _inside(drone: TelloDriver, leg: tuple[float, float]) -> bool:
    """Whether a move of `leg` (forward, right) from the estimated position stays in the flight area. The
    plan was checked before it flew; a move the executor adds is not in it."""
    (x, y), yaw = drone.position(), math.radians(_yaw(drone))
    x, y = x + leg[0] * math.cos(yaw) - leg[1] * math.sin(yaw), y + leg[0] * math.sin(yaw) + leg[1] * math.cos(yaw)
    return drone.max_radius_m is None or math.hypot(x, y) <= drone.max_radius_m


def _check_position(drone: TelloDriver, step: Step, wanted: tuple[float, float], start: PadFix | None,
                    ref: PadFix | None, origin: tuple[float, float], yaw: float, result: StepResult,
                    cancel: threading.Event, end: PadFix | None = None, fixes: int = 1) -> StepResult:
    """Measure a horizontal move, `wanted` as (forward, right) in metres, with the mission pads, and
    correct it up to `fixes` times. It is judged from `ref`, where the plan had the drone as it began (see
    _plan_ref), so a drift before the move is made up with its miss; `start` is the fix then. The
    position estimate becomes the measured one, from `origin` at heading `yaw`. `result` is its
    height check, verified. `end` is the fix after the move, if it was read already. With no pad in
    view where the plan says one should be, the drone looks for them (see _look_for_pads)."""
    if ref is None or (start is None and not drone.pad_search):
        return _unmeasured(result, _pad_miss(drone, "at the start"))
    if end is None:
        end = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel)
    looked = None
    if end is None and drone.pad_search and not cancel.is_set() and drone.pad_miss == NO_PAD:
        end, looked = _look_for_pads(drone, ref, wanted, cancel)
    start = start or ref
    if cancel.is_set():
        return StepResult(step, "cancelled", f"Stopped by the operator. {result.reason}", result.expected,
                          result.observed, result.corrected)
    if end is None and looked is not None:
        result.status, result.left, result.lost = "deviated", None, True
        result.reason = ("The position is lost: a mission pad should be in view where this move ends, and none was, "
                         f"nor where the drone looked for one, last {_offset(*looked)} from there. {result.reason}")
        return result
    if end is None:
        return _unmeasured(result, _pad_miss(drone, "at the end"))
    got, went = moved(ref, end, drone.pad_spacing_m), moved(start, end, drone.pad_spacing_m)
    for measured in (got, went):
        if isinstance(measured, str):
            return _unmeasured(result, measured)

    def place(fix: PadFix):
        """The position estimate, from the move as measured to `fix`."""
        moved_by = moved(start, fix, drone.pad_spacing_m)
        if not isinstance(moved_by, str):
            _set_position(drone, origin, yaw, moved_by)

    pads = f"Mission pad {start.pad}" if start.pad == end.pad else f"Mission pads {start.pad}→{end.pad}"
    residual = miss = (wanted[0] - got[0], wanted[1] - got[1])
    if looked is not None:  # what the move itself did, without the look for the pads after it
        went = (went[0] - looked[0], went[1] - looked[1])
        miss = (residual[0] + looked[0], residual[1] + looked[1])
    reason = f"{pads}: moved {_offset(*went)} (wanted {_offset(*wanted)})"
    if looked is not None:
        reason += f", saw no pad there and flew {_offset(*looked)} to find one"
    if ref is not start:
        drift = moved(ref, start, drone.pad_spacing_m)
        if not isinstance(drift, str):
            reason += f" from {math.hypot(*drift):.2f} m off the plan's path"
    status, corrected, measured, still = "verified", 0, True, None
    turned = abs(_wrap(end.heading - start.heading))
    if turned > YAW_TOLERANCE_DEG:
        # Measured along a heading that changed: neither it nor a correction at the new heading holds.
        status, measured = "deviated", False
        reason += f": the drone turned {turned:.0f}° during the move, so it was not corrected"
    elif not _off(residual, PAD_TOLERANCE_M if drone.pads_doubtful else PAD_CORRECT_M):
        place(end)
    elif max(abs(v) for v in miss) > MAX_PAD_CORRECTION_M:
        status = "deviated"
        reason += (f": more than {MAX_PAD_CORRECTION_M:g} m off, so it was not corrected. A pad misread, pads "
                   "laid out differently from Settings, or a move that really went this far wrong")
    elif drone.pads_doubtful:
        status = "deviated"
        place(end)
        reason += (": not corrected, since which way the pad yaw counts is not known yet, so the heading on "
                   "the pads is only approximate (a turn over a pad shows it)")
    elif cancel.is_set():
        return StepResult(step, "cancelled", f"Stopped by the operator. {reason}. {result.reason}",
                          result.expected, result.observed, result.corrected)
    else:
        place(end)  # so a correction cut short leaves the estimate right
        refused = _make_up(drone, ref, end, residual, cancel)
        if refused is not None and not _off(residual):  # nothing flown, and within the tolerance
            reason += f": within {PAD_TOLERANCE_M:g} m; pad {end.pad}'s go to make it up was refused ({refused})"
        else:
            corrected = 1
            reason += f", so {_offset(*residual)} was flown to make it up"
            if refused is not None:
                reason += f" with a plain go, since pad {end.pad}'s was refused ({refused})"
            for left in reversed(range(fixes)):
                after = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel)
                again = moved(ref, after, drone.pad_spacing_m) if after is not None else _pad_miss(drone, "")
                if cancel.is_set():
                    status, measured = "cancelled", False
                    reason = f"Stopped by the operator. {reason}"
                    break
                if isinstance(again, str):
                    status, measured = "unverified", False
                    reason += f"; not measured after that: {again.strip()}"
                    break
                got = again
                place(after)
                residual = (wanted[0] - got[0], wanted[1] - got[1])
                reason += f"; now {_offset(*got)}"
                if not _off(residual):
                    break
                believed = max(abs(v) for v in residual) <= MAX_PAD_CORRECTION_M
                if not left or not believed:
                    status = "deviated"
                    reason += f", still {_offset(*residual)} from the target"
                    still = _still(forward=residual[0], right=residual[1]) if believed else None
                    break
                _make_up(drone, ref, after, residual, cancel)
                corrected += 1
                reason += f", so {_offset(*residual)} was flown too"
    expected = {**result.expected, "forward_m": round(wanted[0], 2), "right_m": round(wanted[1], 2),
                "position_tolerance_m": PAD_TOLERANCE_M}
    observed = dict(result.observed)
    if measured:  # what the pads say now; not a reading from before a correction, or along another heading
        observed.update(forward_m=round(got[0], 2), right_m=round(got[1], 2), pad=end.pad)
    return StepResult(step, status, f"{reason}. {result.reason}", expected, observed, corrected + result.corrected,
                      left=still)


def _plan_ref(drone: TelloDriver, start: PadFix | None) -> PadFix | None:
    """Where the plan has the drone as a move begins, as a fix at the heading on the pads now: its
    spot (drone.pad_spot) or, with none yet, the drone's own reading `start`; None if neither is known."""
    if drone.pad_spot is None:
        return start
    heading = start.heading if start is not None else drone.pad_heading()
    if heading is None:
        return None
    pad, x, y = drone.pad_spot
    return PadFix(pad, x, y, 0.0, 0.0, 0.0, heading)


def _make_up(drone: TelloDriver, start: PadFix, end: PadFix, residual: tuple[float, float],
             cancel: threading.Event) -> str | None:
    """Fly the `residual` (forward, right) a move missed by, measured from `start` to `end`, with the
    TT's pad `go` to where it should have ended on the pad in view. If the TT refuses that, a plain
    `go` flies it when it can (beyond the tolerance). None when the pad `go` flew it, else the refusal."""
    try:
        drone.go_on_pad(end.pad, *pad_target(start, end, residual), end.z, *residual)
        return None
    except (NoReply, LowBattery):
        raise
    except DroneError as exc:
        if cancel.is_set():  # a hold or landing stopped it part-way (`stop`): not a refusal, so no plain go
            raise
        refused = str(exc)  # refused: it did not move
    if _off(residual):
        drone.go(residual[0], residual[1], 0)
    return refused


def _centre(drone: TelloDriver, fix: PadFix, height: float, cancel: threading.Event) -> str:
    """After a takeoff over a pad: the reading `fix` sets the position estimate, taking the pad's
    centre as the takeoff point (the drone is set down on it), and the plan's spot. A drone more than
    PAD_CORRECT_M off the centre (but no further than a correction goes), or short of (or over)
    `height` by HEIGHT_TRIM_M or more, is flown over the centre at `height` with the pad `go`. The
    words for the takeoff's reason."""
    centre = PadFix(fix.pad, 0.0, 0.0, fix.z, fix.pad_yaw, fix.yaw, fix.heading)
    here = moved(centre, fix, drone.pad_spacing_m)  # (forward, right) of the drone from the centre
    _set_position(drone, (0.0, 0.0), fix.yaw, here)
    off = math.hypot(*here)
    said = f". Over mission pad {fix.pad}, {off:.2f} m off its centre"
    if off > MAX_PAD_CORRECTION_M:  # further than a correction goes: the plan starts where it is
        drone.pad_spot = (fix.pad, fix.x, fix.y)
        return said
    drone.pad_spot = (fix.pad, 0.0, 0.0)
    now = drone.height()
    up = height - now if now is not None else 0.0
    if not HEIGHT_TRIM_M <= abs(up) < MIN_MOVE_M:  # close enough, or for the height check to climb
        up = 0.0
    what = " and ".join(([] if off <= PAD_CORRECT_M else ["back over it"]) +
                        ([f"{'up' if up > 0 else 'down'} {abs(up):.2f} m"] if up else []))
    if not what or cancel.is_set():
        return said
    try:
        drone.go_on_pad(fix.pad, 0.0, 0.0, fix.z, -here[0], -here[1], up)
    except (NoReply, LowBattery):
        raise
    except DroneError as exc:  # refused: it did not move
        return f"{said}; it could not fly {what}: {exc}"
    after = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel)
    if after is None:
        return f"{said}; flown {what}, then not read: {_pad_miss(drone, '').strip()}"
    return f"{said}; flown {what}, now {math.hypot(after.x, after.y):.2f} m off"


def _look_and_fly(drone: TelloDriver, step: Step, cancel: threading.Event, fixes: int) -> StepResult:
    """A forward move with the front sensor watching (drone.watch_front). It flies only as far as the sensor
    has seen to be free, and ends where something stands in the way of the rest."""
    before, left, seen = _start_heights(drone, cancel), step.args[0], None
    while left > 0 and not cancel.is_set():
        seen = drone.front_distance()
        if left <= (FRONT_RANGE_M if seen is None else seen) - FRONT_STOP_M:
            drone.move("forward", left)
            left = 0
        elif seen is not None:
            break
        else:  # what is left stays long enough for the TT to fly
            piece = min(FRONT_PIECE_M, left - MIN_MOVE_M)
            drone.move("forward", piece)
            left = round(left - piece, 3)
    result = _check_height(drone, step, before.best, before, cancel, fixes)
    if result.status != "verified":
        return result
    if left:
        result.status, result.blocked, result.left = "deviated", round(seen, 2), _still(forward=left)
        result.reason = (f"Something is in the way {seen:.2f} m ahead, so the drone stopped after "
                         f"{step.args[0] - left:.2f} m of {step.args[0]:.2f} m. {result.reason}")
        return result
    result.status = "unverified"
    result.reason = ("The way ahead was free. Drone confirmed the move; horizontal distance is not measured on the "
                     f"TT. {result.reason}")
    return result


def _held(drone: TelloDriver, step: Step, what: str) -> StepResult:
    height = drone.height()
    where = f" at {height:.2f} m" if height is not None else ""
    return StepResult(step, "cancelled", f"{what}: hovering{where}")


def run_step(drone: TelloDriver, step: Step, cancel: threading.Event, emit: Emit, fixes: int = 1) -> StepResult:
    n, a = step.name, step.args
    if n == "l":
        emit("message.agent", text=a[0])
        return StepResult(step, "verified", f"Logged: {a[0]}")
    if n == "tk":
        took_off = not drone.flying
        resent = took_off and bool(drone.takeoff(cancel))
        before = None if cancel.is_set() else _start_heights(drone, cancel)
        if cancel.is_set():
            # Held while taking off (the TT cannot abort a takeoff) or while waiting for the ToF:
            # nothing more is flown, not even the climb to the asked height.
            return _held(drone, step, "Took off, then stopped" if took_off else "Stopped before the climb")
        climb, said, again = a[0] - before.best, "", 0  # the TT takes off to about 0.8 m; it climbs 0.2 m or more
        if abs(climb) >= MIN_MOVE_M:
            said, again = _climb_once(drone, climb, before, cancel, fixes)
        # With mission pads, the first reading anchors the heading on them for the flight (PadTracker),
        # and the drone is centred over the pad, at the height asked, before the height is judged.
        fix = drone.pad_fix(wait_s=PAD_WAIT_S, cancel=cancel) if took_off else None
        centred = _centre(drone, fix, a[0], cancel) if fix is not None and not cancel.is_set() else ""
        result = _check_height(drone, step, a[0], before, cancel, fixes)
        result.reason = ((RESENT if resent else "") + ("Took off. " if took_off else "Already flying. ")
                         + said + result.reason + centred)
        result.resent = int(resent) + again
        if cancel.is_set() and result.status != "cancelled":
            return StepResult(step, "cancelled", f"Stopped by the operator. {result.reason}", result.expected,
                              result.observed, result.corrected, result.resent)
        return result
    if n in ("ld", "rtl"):
        if n == "rtl":
            x, y = drone.position()
            yaw = math.radians(_yaw(drone))
            forward = -x * math.cos(yaw) - y * math.sin(yaw)
            right = x * math.sin(yaw) - y * math.cos(yaw)
            distance = math.hypot(forward, right)
            pieces = math.ceil(distance / MAX_MOVE_M) if distance > MIN_MOVE_M else 0
            for _ in range(pieces):
                if cancel.is_set():
                    return StepResult(step, "cancelled", "Stopped before reaching the takeoff point")
                drone.go(forward / pieces, right / pieces, 0)
        drone.land(cancel)  # not sent after a hold, however late it comes
        height = drone.height() or 0.0
        status = "verified" if not drone.flying and height <= HEIGHT_TOLERANCE_M else "deviated"
        return StepResult(step, status, f"Landed. Height {height:.2f} m",
                          {"flying": False}, {"flying": drone.flying, "height_m": round(height, 2)})
    if n in ("mu", "md"):
        before = _start_heights(drone, cancel)
        if cancel.is_set():
            return _held(drone, step, "Stopped before the move")
        delta = a[0] if n == "mu" else -a[0]
        said, resent = _climb_once(drone, delta, before, cancel, fixes)
        result = _check_height(drone, step, before.best + delta, before, cancel, fixes)
        result.reason, result.resent = said + result.reason, resent
        return result
    if n == "mf" and drone.watch_front:
        return _look_and_fly(drone, step, cancel, fixes)
    if n in ("mf", "mb", "ml", "mr", "go"):
        # Over a table the ToF height drops: climbing back up would put the drone that much higher.
        before = _start_heights(drone, cancel)
        wanted = (a[0], a[1]) if n == "go" else \
            {"mf": (a[0], 0.0), "mb": (-a[0], 0.0), "ml": (0.0, -a[0]), "mr": (0.0, a[0])}[n]
        pads = drone.mission_pads and wanted != (0, 0)  # a `go` straight up or down moves nothing sideways
        start = drone.pad_fix(wait_s=PAD_WAIT_S if drone.pad_recent else 0.0, cancel=cancel) if pads else None
        if cancel.is_set():
            return _held(drone, step, "Stopped before the move")
        origin, yaw = (drone.position(), _yaw(drone)) if pads else ((0.0, 0.0), 0.0)
        ref = _plan_ref(drone, start) if pads else None
        if start is not None:
            drone.pad_seen = (ref.pad, ref.x, ref.y)
        target = before.best + (a[2] if n == "go" else 0.0)
        end, lost = None, ""
        try:
            if n == "go":
                drone.go(*a)
            else:
                drone.move({"mf": "forward", "mb": "back", "ml": "left", "mr": "right"}[n], a[0])
        except NoReply as exc:
            if not pads:
                raise
            end = _arrived(drone, wanted, start, exc, cancel)
            _set_position(drone, origin, yaw, moved(start, end, drone.pad_spacing_m))
            lost = "The drone sent no reply, but the pads show the move finished. "
        if pads:  # the plan goes on from where this move should end; lost with nowhere to start it from
            drone.pad_spot = None if ref is None else (ref.pad, *pad_target(ref, ref, wanted))
        result = _check_height(drone, step, target, before, cancel, fixes)
        if result.status != "verified":
            result.reason = lost + result.reason
            return result
        if not pads:
            result.status = "unverified"
            result.reason = "Drone confirmed the move; horizontal distance is not measured on the TT. " + result.reason
            return result
        result = _check_position(drone, step, wanted, start, ref, origin, yaw, result, cancel, end, fixes)
        result.reason = lost + result.reason
        return result
    if n in ("tcw", "tccw"):
        degrees = a[0] % 360 or (360.0 if a[0] else 0.0)
        if degrees == 360:
            drone.rotate(360 if n == "tcw" else -360)
            return _turn(drone, step, 0, cancel, fixes)
        return _turn(drone, step, degrees if n == "tcw" else -degrees, cancel, fixes)
    if n == "o":
        return _turn(drone, step, -_yaw(drone), cancel, fixes)
    if n == "find":
        return _find(drone, step, cancel, emit, fixes)
    if n == "near":
        return _fly_up(drone, step, cancel, emit, fixes)
    if n == "hv":
        drone.hover(a[0], cancel)
        return StepResult(step, "verified", f"Hovered {a[0]:.1f} s", {"flying": True}, {"flying": drone.flying})
    if n == "flip":
        drone.flip(a[0])
        status = "verified" if drone.flying else "deviated"
        return StepResult(step, status, "Flip completed" if drone.flying else "Drone stopped flying after the flip")
    raise DroneError(f"No executor for {n}")


def _land_on_low_battery(drone: TelloDriver, step: Step, battery: int) -> StepResult:
    """The battery reached the landing level in the middle of a plan: land here instead of flying on."""
    reason = f"Battery {battery}% reached the landing level ({drone.land_battery}%)"
    try:
        drone.land()
    except DroneError as exc:
        return StepResult(step, "failed", f"{reason}. Landing failed: {exc}")
    return StepResult(step, "failed", f"{reason}, so the drone landed")


class _OpenLoop:
    """Send each step once and believe it: no reading is compared with anything and nothing is
    corrected or sent again. The heading and height it plans with are the ones it asked for, from
    where the plan began. The driver's own safety limits (ceiling, battery) still hold."""

    def __init__(self, drone: TelloDriver):
        self.drone = drone
        self.yaw = drone.yaw() or 0.0 if drone.flying else 0.0
        self.height = drone.height() or 0.0 if drone.flying else 0.0
        self.x, self.y = drone.position() if drone.flying else (0.0, 0.0)

    def run(self, step: Step, cancel: threading.Event, emit: Emit) -> StepResult:
        try:
            self._send(step, cancel, emit)
        except LowBattery:
            raise
        except DroneError as exc:
            if cancel.is_set():
                raise
            return StepResult(step, "unverified", f"Open loop: sent, not checked ({exc})")
        return StepResult(step, "unverified", "Open loop: sent, not checked")

    def _send(self, step: Step, cancel: threading.Event, emit: Emit):
        drone, n, a = self.drone, step.name, step.args
        if n == "l":
            emit("message.agent", text=a[0])
        elif n == "tk":
            if not drone.flying:
                self.x = self.y = self.yaw = 0.0
                self.height = TAKEOFF_HEIGHT_M
                drone.takeoff(cancel)
            up, self.height = a[0] - self.height, a[0]
            _climb(drone, up)
        elif n == "ld":
            drone.land(cancel)
        elif n == "rtl":
            heading = math.radians(self.yaw)
            forward = -self.x * math.cos(heading) - self.y * math.sin(heading)
            right = self.x * math.sin(heading) - self.y * math.cos(heading)
            distance = math.hypot(forward, right)
            pieces = math.ceil(distance / MAX_MOVE_M) if distance > MIN_MOVE_M else 0
            try:
                for _ in range(pieces):
                    drone.go(forward / pieces, right / pieces, 0)
            finally:
                if not cancel.is_set():
                    drone.land(cancel)
        elif n in ("mu", "md"):
            self.height += a[0] if n == "mu" else -a[0]
            drone.move("up" if n == "mu" else "down", a[0])
        elif n in ("mf", "mb", "ml", "mr", "go"):
            forward, right = (a[0], a[1]) if n == "go" else \
                {"mf": (a[0], 0.0), "mb": (-a[0], 0.0), "ml": (0.0, -a[0]), "mr": (0.0, a[0])}[n]
            heading = math.radians(self.yaw)
            self.x += forward * math.cos(heading) - right * math.sin(heading)
            self.y += forward * math.sin(heading) + right * math.cos(heading)
            if n == "go":
                self.height += a[2]
                drone.go(*a)
            else:
                drone.move({"mf": "forward", "mb": "back", "ml": "left", "mr": "right"}[n], a[0])
        elif n in ("tcw", "tccw", "o"):
            turn = _wrap(-self.yaw) if n == "o" else (a[0] % 360 or (360.0 if a[0] else 0.0))
            turn = -turn if n == "tccw" else turn
            self.yaw = _wrap(self.yaw + turn)
            if abs(turn) >= 1:
                drone.rotate(turn)
        elif n == "hv":
            drone.hover(a[0], cancel)
        elif n == "flip":
            drone.flip(a[0])
        else:
            raise DroneError(f"No executor for {n}")


def execute(drone: TelloDriver, steps: list[Step], *, cancel: threading.Event | None = None,
            emit: Emit = lambda *a, **k: None, check: bool = True, fixes: int = 1) -> ExecutionReport:
    """Fly steps in order, stopping at the first failure or cancellation. A step may be corrected or
    sent again up to `fixes` times. `check=False` flies them open loop, which only the simulator does."""
    if not check and drone.kind != "sim":
        raise DroneError("Open loop is for the simulator only: the real drone always checks its steps.")
    cancel = cancel or threading.Event()
    open_loop = None if check else _OpenLoop(drone)
    drone.pad_spot = drone.pad_seen = None  # a plan starts from where the drone is, not where one left it
    results: list[StepResult] = []
    with drone.flying_plan(cancel):
        _fly_steps(drone, steps, cancel, emit, fixes, open_loop, results)
    return ExecutionReport(results)


def _fly_steps(drone: TelloDriver, steps: list[Step], cancel: threading.Event, emit: Emit, fixes: int,
               open_loop: _OpenLoop | None, results: list[StepResult]):
    for index, step in enumerate(steps):
        if cancel.is_set():
            results.append(StepResult(step, "cancelled", "Stopped by the operator before this step"))
            emit("task.cancelled", index=index, command=step.rendered)
            break
        emit("task.started", index=index, command=step.rendered)
        try:
            battery = drone.battery() if drone.flying and step.name != "ld" else None
            if battery is not None and battery <= drone.land_battery:
                result = _land_on_low_battery(drone, step, battery)
            elif open_loop is not None:
                result = open_loop.run(step, cancel, emit)
            else:
                result = run_step(drone, step, cancel, emit, fixes)
        except LowBattery:  # it reached the landing level during the step
            result = _land_on_low_battery(drone, step, drone.battery() or 0)
        except DroneError as exc:
            result = StepResult(step, "cancelled" if cancel.is_set() else "failed", str(exc),
                                resent=getattr(exc, "resent", 0), left=getattr(exc, "left", None))
            if drone.flying and not drone.emergency_requested:
                # The step may have waited out a lost command, which the drone's 15 s auto-land timer
                # never saw. The drone hovers while the operator or the planner decides what is next.
                try:
                    drone.stay_awake()
                except Exception:  # the link may be what failed; the keepalive goes on trying
                    pass
        results.append(result)
        emit("verify.result", index=index, **result.to_dict())
        if not result.ok:
            break
