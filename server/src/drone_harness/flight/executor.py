"""Fly compiled steps one at a time and check each against live TT telemetry.

What can be verified on a TT without external tracking:

- height (state `h`) for takeoff, climbs, descents, and landing,
- yaw for turns,
- flight state for everything else.

Horizontal moves are acknowledged by the drone but their distance is not
measured (there is no GPS), so they are reported as `unverified` rather than
`verified`. One small correction is attempted when a height or yaw residual
is out of tolerance.

Steps read only fresh telemetry: if the state packets stop, the step fails and
the drone hovers rather than fly from an old height. A flying step that starts
with the battery at the landing level lands instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
from typing import Callable

from drone_harness.drone.driver import MAX_MOVE_M, MIN_MOVE_M, DroneError, TelloDriver
from drone_harness.flight.dsl import Step

HEIGHT_TOLERANCE_M = 0.2
YAW_TOLERANCE_DEG = 8.0

Emit = Callable[..., None]


@dataclass
class StepResult:
    step: Step
    status: str            # verified | unverified | deviated | failed | cancelled
    reason: str
    expected: dict = field(default_factory=dict)
    observed: dict = field(default_factory=dict)
    corrected: bool = False

    @property
    def ok(self) -> bool:
        return self.status in ("verified", "unverified")

    def to_dict(self) -> dict:
        return {"command": self.step.rendered, "status": self.status, "reason": self.reason,
                "expected": self.expected, "observed": self.observed, "corrected": self.corrected}


@dataclass
class ExecutionReport:
    results: list[StepResult]

    @property
    def success(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failed(self) -> StepResult | None:
        return next((r for r in self.results if not r.ok), None)


def _wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def _deg(value: float) -> int:
    """Whole degrees in (-180, 180] for messages, so -180 and 180 read the same."""
    whole = round(value) % 360
    return whole - 360 if whole > 180 else whole


def _height(drone: TelloDriver) -> float:
    # Corrections fly the difference from this reading, so an old one could climb into the ceiling.
    return drone.fresh_height()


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


def _check_height(drone: TelloDriver, step: Step, target: float, *, correct: bool = True) -> StepResult:
    observed = _height(drone)
    residual = target - observed
    corrected = False
    if correct and abs(residual) > HEIGHT_TOLERANCE_M and abs(residual) >= MIN_MOVE_M:
        _climb(drone, residual)
        corrected = True
        observed = _height(drone)
        residual = target - observed
    status = "verified" if abs(residual) <= HEIGHT_TOLERANCE_M else "deviated"
    return StepResult(step, status, f"Height {observed:.2f} m (target {target:.2f} m)",
                      {"height_m": round(target, 2), "tolerance_m": HEIGHT_TOLERANCE_M},
                      {"height_m": round(observed, 2), "residual_m": round(residual, 2)}, corrected)


def _turn(drone: TelloDriver, step: Step, signed: float) -> StepResult:
    start = _yaw(drone)
    if abs(signed) >= 1:
        drone.rotate(signed)
    target = _wrap(start + signed)
    observed = _yaw(drone)
    residual = _wrap(target - observed)
    corrected = False
    if abs(residual) > YAW_TOLERANCE_DEG / 2 and abs(residual) >= 1:
        drone.rotate(residual)
        corrected = True
        observed = _yaw(drone)
        residual = _wrap(target - observed)
    status = "verified" if abs(residual) <= YAW_TOLERANCE_DEG else "deviated"
    return StepResult(step, status, f"Heading {_deg(observed)}° (target {_deg(target)}°)",
                      {"yaw_deg": round(target, 1), "tolerance_deg": YAW_TOLERANCE_DEG},
                      {"yaw_deg": round(observed, 1), "residual_deg": round(residual, 1)}, corrected)


def run_step(drone: TelloDriver, step: Step, cancel: threading.Event, emit: Emit) -> StepResult:
    n, a = step.name, step.args
    if n == "l":
        emit("message.agent", text=a[0])
        return StepResult(step, "verified", f"Logged: {a[0]}")
    if n == "tk":
        took_off = not drone.flying
        if took_off:
            drone.takeoff()
        _climb(drone, a[0] - _height(drone))  # the TT takes off to about 0.8 m
        result = _check_height(drone, step, a[0])
        result.reason = ("Took off. " if took_off else "Already flying. ") + result.reason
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
        drone.land()
        height = drone.height() or 0.0
        status = "verified" if not drone.flying and height < 0.2 else "deviated"
        return StepResult(step, status, f"Landed. Height {height:.2f} m",
                          {"flying": False}, {"flying": drone.flying, "height_m": round(height, 2)})
    if n in ("mu", "md"):
        start = _height(drone)
        drone.move("up" if n == "mu" else "down", a[0])
        return _check_height(drone, step, start + (a[0] if n == "mu" else -a[0]))
    if n in ("mf", "mb", "ml", "mr", "go"):
        start = _height(drone)
        if n == "go":
            drone.go(*a)
            target = start + a[2]
        else:
            drone.move({"mf": "forward", "mb": "back", "ml": "left", "mr": "right"}[n], a[0])
            target = start
        result = _check_height(drone, step, target)
        if result.status == "verified":
            result.status = "unverified"
            result.reason = "Drone confirmed the move; horizontal distance is not measured on the TT. " + result.reason
        return result
    if n in ("tcw", "tccw"):
        degrees = a[0] % 360 or (360.0 if a[0] else 0.0)
        if degrees == 360:
            drone.rotate(360 if n == "tcw" else -360)
            return _turn(drone, step, 0)
        return _turn(drone, step, degrees if n == "tcw" else -degrees)
    if n == "o":
        return _turn(drone, step, -_yaw(drone))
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


def execute(drone: TelloDriver, steps: list[Step], *, cancel: threading.Event | None = None,
            emit: Emit = lambda *a, **k: None) -> ExecutionReport:
    """Fly steps in order, stopping at the first failure or cancellation."""
    cancel = cancel or threading.Event()
    results: list[StepResult] = []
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
            else:
                result = run_step(drone, step, cancel, emit)
        except DroneError as exc:
            result = StepResult(step, "cancelled" if cancel.is_set() else "failed", str(exc))
        results.append(result)
        emit("verify.result", index=index, **result.to_dict())
        if not result.ok:
            break
    return ExecutionReport(results)
