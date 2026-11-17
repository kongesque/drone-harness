"""Deterministic, speed- and acceleration-limited motion in simulation time.

Units are chosen by the caller: centimetres for translation, degrees for yaw.
Cosine velocity ramps make acceleration continuous at the ramp/cruise boundaries.
The timing constants in simulator.py are estimates, not measured Tello dynamics.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math


@dataclass(frozen=True)
class MotionSample:
    position: float
    velocity: float
    acceleration: float


@dataclass(frozen=True)
class MotionProfile:
    distance: float
    max_speed: float
    max_acceleration: float
    startup_s: float = 0.15
    settle_s: float = 0.35
    ramp_s: float = field(init=False)
    cruise_s: float = field(init=False)
    peak_speed: float = field(init=False)

    def __post_init__(self):
        values = (self.distance, self.max_speed, self.max_acceleration, self.startup_s, self.settle_s)
        if not all(math.isfinite(value) for value in values) or self.distance < 0 \
                or min(self.max_speed, self.max_acceleration) <= 0 or min(self.startup_s, self.settle_s) < 0:
            raise ValueError("Motion requires finite distance, positive limits, and nonnegative delays")
        # Both ramps together travel peak_speed * ramp_s. Short moves never reach the speed cap.
        peak = min(self.max_speed, math.sqrt(2 * self.max_acceleration * self.distance / math.pi))
        ramp = peak * math.pi / (2 * self.max_acceleration)
        cruise = max(0.0, self.distance / peak - ramp) if peak else 0.0
        object.__setattr__(self, "peak_speed", peak)
        object.__setattr__(self, "ramp_s", ramp)
        object.__setattr__(self, "cruise_s", cruise)

    @property
    def movement_s(self) -> float:
        return 2 * self.ramp_s + self.cruise_s

    @property
    def duration(self) -> float:
        return self.startup_s + self.movement_s + self.settle_s

    def sample(self, elapsed_s: float) -> MotionSample:
        t = elapsed_s - self.startup_s
        if t <= 0:
            return MotionSample(0.0, 0.0, 0.0)
        if t >= self.movement_s:
            return MotionSample(self.distance, 0.0, 0.0)
        ramp, peak = self.ramp_s, self.peak_speed
        if t < ramp:
            angle = math.pi * t / ramp
            return MotionSample(peak / 2 * (t - ramp / math.pi * math.sin(angle)),
                                peak / 2 * (1 - math.cos(angle)),
                                peak * math.pi / (2 * ramp) * math.sin(angle))
        if t <= ramp + self.cruise_s:
            return MotionSample(peak * (t - ramp / 2), peak, 0.0)
        remaining = self.movement_s - t
        angle = math.pi * remaining / ramp
        return MotionSample(self.distance - peak / 2 * (remaining - ramp / math.pi * math.sin(angle)),
                            peak / 2 * (1 - math.cos(angle)),
                            -peak * math.pi / (2 * ramp) * math.sin(angle))
