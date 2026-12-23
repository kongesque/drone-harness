"""In-process RoboMaster TT emulator.

`SimTello` speaks the same Tello SDK 3.0 text commands as the real drone and
exposes the subset of the djitellopy `Tello` API that `TelloDriver` uses, so the
whole flight stack runs unchanged without hardware. Commands use bounded speed
and acceleration, with startup and settling time (scaled by `time_scale`).
These are conservative timing estimates, not a calibrated physical model.

`boxes` stand in the way when an experiment puts them there: the front sensor (`EXT tof?`) sees them up to
1.2 m ahead, as DJI gives its range. The drone flies through them; whether it did is for the experiment to judge.

It is a kinematic stand-in, not a physics model: no wind, drift, or collisions. `inject` adds one
labelled, repeatable fault on purpose (see `faults.py`).

Mission pads (`lay_pads`) lie on its floor as `drone/pads.py` describes them, pad 1 at the
power-on point with the rockets along the power-on heading. With detection on (`mon`), the
state reports the nearest pad within the downward camera's view, as DJI gives its range
(0.3-1.2 m high, about 0.4 m across at 0.3 m and 1 m at 1.2 m), with a little noise. Our TT's
camera saw less: at 0.8 m it lost the pad 0.2-0.3 m off its centre (docs/hardware-context.md).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
import random
import threading
import time

from drone_harness.drone.faults import NOISE_HEIGHT_CM, NOISE_YAW_DEG, Fault
from drone_harness.drone.motion import MotionProfile
from drone_harness.drone.pads import LAYOUT

PAD_YAW_SIGN = -1  # which way the simulated pad yaw counts: -1 counterclockwise, as our TT's (+1 clockwise)


class SimTelloError(Exception):
    """Raised for a command the real drone would answer with `error`."""


@dataclass
class _Pose:
    x: float = 0.0    # cm, forward at power-on heading
    y: float = 0.0    # cm, right
    z: float = 0.0    # cm, up
    yaw: float = 0.0  # degrees clockwise, unwrapped


@dataclass(frozen=True)
class Box:
    """Something that stands on the floor, in metres. It begins `front` ahead of the spot (`x`, `y`) as
    seen along the heading `yaw`, is `depth` deep and `height` high, and reaches from `left` to `right` of
    that line (right is positive)."""
    x: float
    y: float
    yaw: float
    front: float
    left: float
    right: float
    depth: float = 0.3
    height: float = 3.0

    def place(self, x: float, y: float) -> tuple[float, float]:
        """A point as (ahead, to the right) from the spot the box is given from."""
        a, dx, dy = math.radians(self.yaw), x - self.x, y - self.y
        return dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)

    def holds(self, x: float, y: float, z: float, margin: float = 0.0) -> bool:
        ahead, right = self.place(x, y)
        return (self.front - margin <= ahead <= self.front + self.depth + margin
                and self.left - margin <= right <= self.right + margin and z <= self.height + margin)

    def seen_from(self, x: float, y: float, z: float, yaw: float) -> float | None:
        """How far ahead a drone there, facing `yaw`, has the box; None when it does not face it."""
        if z > self.height:
            return None
        ahead, right = self.place(x, y)
        a = math.radians(yaw - self.yaw)
        near, far = 0.0, math.inf
        for at, way, low, high in ((ahead, math.cos(a), self.front, self.front + self.depth),
                                   (right, math.sin(a), self.left, self.right)):
            if abs(way) < 1e-9:
                if not low <= at <= high:
                    return None
                continue
            enter, leave = sorted(((low - at) / way, (high - at) / way))
            near, far = max(near, enter), min(far, leave)
        return near if near <= far else None


@dataclass
class _Segment:
    start: _Pose
    end: _Pose
    t0: float
    profile: MotionProfile
    flip: str | None = None


def _wrap(deg: float) -> int:
    return int(round((deg + 180) % 360 - 180))


def _check_types(command, timeout: int = 7):
    """Refuse what djitellopy refuses: its Tello checks argument types (`timeout: int`) before
    sending, so a fractional timeout fails on the drone without reaching it."""
    for name, value, kind in (("command", command, str), ("timeout", timeout, int)):
        if not isinstance(value, kind):
            raise TypeError(f"Unexpected type for '{name}' (expected {kind} but found {type(value)})")


class SimTello:
    """Kinematic RoboMaster TT stand-in with the djitellopy call surface."""

    TAKEOFF_HEIGHT_CM = 80
    AUTO_LAND_S = 15.0
    # SDK speed limits are documented. Acceleration, axis caps, and delays are
    # conservative assumptions; see docs/simulator.md for calibration limits.
    ROTATE_DEG_S = 60.0
    YAW_ACCEL_DEG_S2 = 120.0
    HORIZONTAL_ACCEL_CM_S2 = 60.0
    CLIMB_CM_S = 40.0
    DESCEND_CM_S = 30.0
    VERTICAL_ACCEL_CM_S2 = 60.0
    DRAG_PER_S = 0.4
    FRONT_RANGE_M = 1.2

    def __init__(self, *, time_scale: float = 1.0, noise: bool = True, seed: int | None = None,
                 battery: float = 100.0, expansion: bool = True):
        self.time_scale = max(0.0, time_scale)
        self.noise = noise
        self.expansion = expansion
        self._random = random.Random(seed)
        self._lock = threading.RLock()
        self._pose = _Pose()
        self._segment: _Segment | None = None
        self._interrupt = threading.Event()   # `stop` or `emergency` during a move
        self._flying = False
        self._in_sdk = False
        self._speed = 100.0          # cm/s, SDK default
        self._battery = float(battery)
        self._flight_s = 0.0
        self._last_tick = time.perf_counter()
        self._last_command = time.perf_counter()
        self.log: list[str] = []     # every command received, for tests and diagnostics
        self.boxes: list[Box] = []
        self._pads: dict[int, tuple[float, float, float]] = {}  # pad ID: centre (cm) and rocket heading (lay_pads)
        self._pad_detection = False  # `mon`
        self._pad_random = random.Random(seed)  # its own, so pads leave the moves' jitter as it was
        self.is_flying = False
        self.stream_on = False
        self._real_time = 0          # callers inside real_time()
        self._fault: Fault | None = None
        self._fault_left = 0         # commands it still hits
        self._hit: Fault | None = None  # the fault acting on the command being flown
        self._noise: Fault | None = None
        self._noise_error = (0.0, 0.0)  # height (cm) and heading (degrees) the readings are off by now
        self._fault_random = random.Random(seed)  # its own, so a fault leaves the moves' jitter as it was
        self.fault_log: list[str] = []  # what each fault did, in order
        self.on_fault = lambda description: None

    # ---- djitellopy-compatible surface ---------------------------------------
    def connect(self, wait_for_state: bool = True):
        self.send_control_command("command")

    def end(self):
        with self._lock:
            if self._flying:
                self._land_now()

    def send_control_command(self, command: str, timeout: int = 7) -> bool:
        _check_types(command, timeout)
        reply = self._transmit(command, timeout)
        if "ok" not in reply.lower():
            raise SimTelloError(f"Command '{command}' was unsuccessful. Latest response: '{reply}'")
        return True

    def send_command_with_return(self, command: str, timeout: int = 7) -> str:
        _check_types(command, timeout)
        return self._handle(command)

    def send_read_command(self, command: str) -> str:
        reply = self._handle(command)
        if "error" in reply.lower():
            raise SimTelloError(f"Command '{command}' was unsuccessful. Latest response: '{reply}'")
        return reply

    def send_command_without_return(self, command: str):
        _check_types(command)
        self._handle(command)

    def emergency(self):
        self.send_command_without_return("emergency")

    def get_current_state(self) -> dict:
        pose, velocity, attitude = self._kinematics()
        with self._lock:
            if self._flying:
                pose.z += self._noise_error[0]
                pose.yaw += self._noise_error[1]
            return {"pitch": _wrap(attitude[0]), "roll": _wrap(attitude[1]), "yaw": _wrap(pose.yaw),
                    # dm/s, as the real drone reports speed (velocity here is cm/s).
                    "vgx": round(velocity[0] / 10), "vgy": round(velocity[1] / 10), "vgz": round(velocity[2] / 10),
                    "templ": 60, "temph": 63, "tof": max(10, int(pose.z)) if self._flying else 10,
                    "h": int(round(pose.z)), "bat": int(self._battery), "baro": 0.0,
                    "time": int(self._flight_s),
                    # Real state packets always differ slightly; the driver uses that for freshness.
                    "agx": float(int(time.perf_counter() * 10) % 7), "agy": 0.0, "agz": -1000.0,
                    **self._pad_state(pose)}

    def get_height(self) -> int:
        return self.get_current_state()["h"]

    def get_yaw(self) -> int:
        return self.get_current_state()["yaw"]

    def get_pitch(self) -> int:
        return self.get_current_state()["pitch"]

    def get_roll(self) -> int:
        return self.get_current_state()["roll"]

    def get_battery(self) -> int:
        return self.get_current_state()["bat"]

    def get_distance_tof(self) -> int:
        return self.get_current_state()["tof"]

    def get_temperature(self) -> float:
        return 61.5

    def get_flight_time(self) -> int:
        return self.get_current_state()["time"]

    # ---- ground truth and scenario setup (simulator only) --------------------
    def lay_pads(self, spacing_m: float | None, *, turned: dict[int, float] | None = None):
        """Lay mission pads 1-4 as `drone/pads.py` describes, `spacing_m` apart, pad 1 at the
        power-on point and the rockets along the power-on heading; None takes them away. `turned`
        lays some pads turned clockwise by so many degrees, a mistake the driver should catch."""
        turned = turned or {}
        with self._lock:
            self._pads = {} if spacing_m is None else {
                pad: (mx * spacing_m * 100, -my * spacing_m * 100, turned.get(pad, 0.0))
                for pad, (mx, my) in LAYOUT.items()}

    def _front_mm(self) -> int:
        """What the front sensor reads, in millimetres: 8192 with nothing in its range."""
        p = self._current()
        seen = [d for box in self.boxes if (d := box.seen_from(p.x / 100, p.y / 100, p.z / 100, p.yaw)) is not None]
        if not seen or min(seen) > self.FRONT_RANGE_M:
            return 8192
        return max(0, round(min(seen) * 1000 + (self._fault_random.uniform(-20, 20) if self.noise else 0)))

    def _pad_state(self, pose: _Pose) -> dict:
        """The state packet's mission-pad fields, as the TT sends them (SDK 3.0)."""
        if not self._pad_detection:
            return {"mid": -2, "x": -200, "y": -200, "z": -200, "mpry": "0,0,0"}
        # DJI's recognition area: about 40 cm across at 30 cm high and 100 cm at 120 cm.
        half = max(10.0, (40 + (pose.z - 30) * 60 / 90) / 2)
        in_view = [(math.hypot(pose.x - px, pose.y - py), pad, px, py, rocket)
                   for pad, (px, py, rocket) in self._pads.items() if abs(pose.x - px) <= half and abs(pose.y - py) <= half]
        if not self._flying or not 20 <= pose.z <= 120 or not in_view:
            return {"mid": -1, "x": -100, "y": -100, "z": -100, "mpry": "0,0,0"}
        _, pad, px, py, rocket = min(in_view)
        noise = (lambda: self._pad_random.uniform(-2, 2)) if self.noise else (lambda: 0.0)
        # Pad frame: x toward the rocket, y to its left. The world has x forward, y right, and
        # headings clockwise, so the rocket points along (cos, sin) and its left is (sin, -cos).
        dx, dy, r = pose.x - px, pose.y - py, math.radians(rocket)
        x = dx * math.cos(r) + dy * math.sin(r)
        y = dx * math.sin(r) - dy * math.cos(r)
        return {"mid": pad, "x": int(round(x + noise())), "y": int(round(y + noise())), "z": int(round(pose.z)),
                # As our TT sends it: the yaw second, the third near 180 whatever the heading.
                "mpry": f"0,{_wrap(PAD_YAW_SIGN * (pose.yaw - rocket))},180"}

    def teleport(self, *, x_m: float = 0.0, y_m: float = 0.0, z_m: float | None = None, yaw_deg: float | None = None):
        """Place the drone instantly (evaluation setup). Does not change flying state."""
        with self._lock:
            self._segment = None
            self._pose.x, self._pose.y = x_m * 100, y_m * 100
            if z_m is not None:
                self._pose.z = z_m * 100
            if yaw_deg is not None:
                self._pose.yaw = yaw_deg
            self._last_command = time.perf_counter()

    def truth(self) -> dict:
        """Actual simulated pose in metres/degrees, independent of the driver's estimate."""
        pose, velocity, attitude = self._kinematics()
        return {"x": pose.x / 100, "y": pose.y / 100, "z": pose.z / 100, "yaw": pose.yaw,
                "vx": velocity[0] / 100, "vy": velocity[1] / 100, "vz": velocity[2] / 100,
                "pitch": attitude[0], "roll": attitude[1], "flying": self._flying}

    @contextmanager
    def real_time(self):
        """While inside, the battery and flight time run at the real rate, not the accelerated one:
        for waits that happen in real time, as for a language model. At 10x a model that thinks for
        15 s would otherwise cost the simulated drone 150 s of flight."""
        self._tick()
        with self._lock:
            self._real_time += 1
        try:
            yield
        finally:
            self._tick()
            with self._lock:
                self._real_time -= 1

    def inject(self, fault: Fault):
        """Arm `fault`; it replaces one that is still waiting for a command."""
        with self._lock:
            if fault.kind == "noise":
                self._noise = fault
                self._draw_noise()
            else:
                self._fault, self._fault_left = fault, fault.times
        if fault.kind == "noise":
            self._report_fault(fault, "")

    def clear_fault(self):
        """Disarm a fault still waiting for a command. Noise stays."""
        with self._lock:
            self._fault = None

    def _report_fault(self, fault: Fault, command: str):
        description = fault.describe(command)
        self.fault_log.append(description)
        self.on_fault(description)

    def _draw_noise(self):
        size = self._noise.amount
        self._noise_error = (self._fault_random.gauss(0, NOISE_HEIGHT_CM * size),
                             self._fault_random.gauss(0, NOISE_YAW_DEG * size))

    # ---- internals -----------------------------------------------------------
    def _transmit(self, command: str, timeout: float) -> str:
        """Carry out a control command as the link and the armed fault allow."""
        name = command.split()[0].lower() if command.strip() else ""
        with self._lock:
            hit = self._fault if self._fault is not None and self._flying and name in self._fault.commands else None
            if hit is not None:
                self._fault_left -= 1
                if self._fault_left <= 0:
                    self._fault = None
        started = time.perf_counter()
        try:
            if hit is not None:
                self._report_fault(hit, command)
            if hit is not None and hit.kind == "lost_command":
                self._interrupt.clear()
            else:
                self._hit = hit
                reply = self._handle(command)
                if hit is None or hit.kind != "lost_reply" or "ok" not in reply.lower():
                    return reply  # an interrupted move ends its wait at once too
                self._interrupt.clear()
            self._interrupt.wait(max(0.0, timeout * self.time_scale - (time.perf_counter() - started)))
            # djitellopy's words, which the driver reads as "no reply".
            raise SimTelloError(f"Aborting command '{command}'. Did not receive a response after {timeout} seconds")
        finally:
            self._hit = None
            if self._noise is not None and not name.endswith("?") and name not in ("ext", "command"):
                with self._lock:
                    self._draw_noise()

    def _tick(self):
        """Advance battery, flight time, and the 15-second auto-land watchdog."""
        now = time.perf_counter()
        with self._lock:
            elapsed = (now - self._last_tick) / (1 if self._real_time else self.time_scale or 1)
            if self._real_time and self.time_scale:  # the auto-land timer below runs at the real rate too
                self._last_command += (now - self._last_tick) * (1 - self.time_scale)
            self._last_tick = now
            if self._flying:
                self._flight_s += elapsed
                self._battery = max(0.0, self._battery - elapsed * 100 / 480)  # ~8 min with the kit
                idle = (now - self._last_command) / (self.time_scale or 1)
                if self._segment is None and idle > self.AUTO_LAND_S:
                    self.log.append("<auto-land: no command for 15 s>")
                    self._land_now()

    def _current(self) -> _Pose:
        return self._kinematics()[0]

    def _kinematics(self) -> tuple[_Pose, tuple[float, float, float], tuple[float, float]]:
        """Pose, world velocity (cm/s), and body pitch/roll (degrees) at one instant."""
        self._tick()
        with self._lock:
            seg = self._segment
            if seg is None:
                return _Pose(**vars(self._pose)), (0.0, 0.0, 0.0), (0.0, 0.0)
            elapsed = (time.perf_counter() - seg.t0) / self.time_scale if self.time_scale else seg.profile.duration
            sample = seg.profile.sample(elapsed)
            distance = seg.profile.distance
            fraction = sample.position / distance if distance else 1.0
            delta = (seg.end.x - seg.start.x, seg.end.y - seg.start.y, seg.end.z - seg.start.z)
            pose = _Pose(seg.start.x + delta[0] * fraction, seg.start.y + delta[1] * fraction,
                         seg.start.z + delta[2] * fraction,
                         seg.start.yaw + (seg.end.yaw - seg.start.yaw) * fraction)
            direction = tuple(axis / distance for axis in delta) if distance else (0.0, 0.0, 0.0)
            velocity = tuple(axis * sample.velocity for axis in direction)
            acceleration = tuple(axis * sample.acceleration for axis in direction)
            heading = math.radians(pose.yaw)
            forward_a = acceleration[0] * math.cos(heading) + acceleration[1] * math.sin(heading)
            right_a = -acceleration[0] * math.sin(heading) + acceleration[1] * math.cos(heading)
            forward_v = velocity[0] * math.cos(heading) + velocity[1] * math.sin(heading)
            right_v = -velocity[0] * math.sin(heading) + velocity[1] * math.cos(heading)
            # Approximate thrust tilt to accelerate, brake, and counter linear drag.
            pitch = -math.degrees(math.atan2(forward_a + self.DRAG_PER_S * forward_v, 981.0))
            roll = math.degrees(math.atan2(right_a + self.DRAG_PER_S * right_v, 981.0))
            if seg.flip:
                angle = fraction * 360
                pitch = -angle if seg.flip == "f" else angle if seg.flip == "b" else 0.0
                roll = -angle if seg.flip == "l" else angle if seg.flip == "r" else 0.0
            return pose, velocity, (pitch, roll)

    def _faulted(self, end: _Pose) -> _Pose:
        """Where the command being flown really ends, with the fault acting on it."""
        fault, p = self._hit, self._pose
        if fault is None:
            return end
        if fault.kind == "short":
            part = lambda a, b: a + (b - a) * fault.amount
            return _Pose(part(p.x, end.x), part(p.y, end.y), part(p.z, end.z), part(p.yaw, end.yaw))
        if fault.kind == "push":
            heading, push = math.radians(p.yaw), fault.amount * 100
            return _Pose(end.x - push * math.sin(heading), end.y + push * math.cos(heading), end.z, end.yaw)
        return end

    def _translation(self, end: _Pose, speed: float, *, startup_s: float = 0.15, settle_s: float = 0.35):
        end = self._faulted(end)
        delta = (end.x - self._pose.x, end.y - self._pose.y, end.z - self._pose.z)
        distance = math.sqrt(sum(axis * axis for axis in delta))
        vertical_fraction = abs(delta[2]) / distance if distance else 0.0
        vertical_cap = self.CLIMB_CM_S if delta[2] >= 0 else self.DESCEND_CM_S
        # Diagonal `go` commands respect both total speed and the vertical cap.
        if vertical_fraction:
            speed = min(speed, vertical_cap / vertical_fraction)
        acceleration = self.VERTICAL_ACCEL_CM_S2 if vertical_fraction else self.HORIZONTAL_ACCEL_CM_S2
        return self._move_to(end, MotionProfile(distance, speed, acceleration, startup_s, settle_s))

    def _move_to(self, end: _Pose, profile: MotionProfile, *, flip: str | None = None) -> bool:
        """Fly to `end`; returns False if `stop` or `emergency` interrupted the move."""
        with self._lock:
            self._interrupt.clear()
            segment = self._segment = _Segment(_Pose(**vars(self._pose)), end, time.perf_counter(), profile, flip)
        if self.time_scale:
            self._interrupt.wait(profile.duration * self.time_scale)
        with self._lock:
            completed = self._segment is segment
            if completed:
                self._pose = end
                self._segment = None
            self._last_command = time.perf_counter()
        return completed

    def _jitter(self, cm: float) -> float:
        return self._random.uniform(-cm, cm) if self.noise else 0.0

    def _land_now(self):
        self._pose.z = 0.0
        self._segment = None
        self._flying = self.is_flying = False

    def _handle(self, command: str) -> str:
        command = command.strip()
        self.log.append(command)
        self._tick()
        words = command.split()
        name = words[0].lower() if words else ""
        with self._lock:
            # Only commands reset the 15 s auto-land timer. Reads (`battery?`, ...) are
            # not documented to, so the simulator conservatively assumes they don't.
            if not name.endswith("?") and name != "ext":
                self._last_command = time.perf_counter()
            busy = self._segment is not None
        if name == "command":
            self._in_sdk = True
            return "ok"
        if not self._in_sdk:
            return "error Not in SDK mode"
        if name == "emergency":
            with self._lock:
                self._land_now()
                self._interrupt.set()
            return "ok"
        if name == "rc":
            return ""  # stick input; the real drone sends no reply
        if name == "stop":
            with self._lock:
                if self._segment is not None:
                    self._pose = self._current()  # freeze where it is
                    self._segment = None
                self._interrupt.set()  # also ends the wait for a reply that is not coming
            return "ok"
        if busy:
            return "error Not joystick"
        if name in ("battery?", "keepalive", "time?", "height?", "speed?", "wifi?", "sdk?", "sn?"):
            state = self.get_current_state()
            return {"battery?": str(state["bat"]), "keepalive": "ok", "time?": f"{state['time']}s",
                    "height?": f"{state['h'] // 10}dm", "speed?": str(int(self._speed)),
                    "wifi?": "90", "sdk?": "30", "sn?": "0TQZSIMULATOR"}[name]
        if name == "ext":
            if not self.expansion:
                return "error No expansion module"
            if words[1:2] == ["tof?"]:
                return f"tof {self._front_mm()}"
            return "version=SIM" if words[1:2] == ["version?"] else f"{words[1] if len(words) > 1 else 'ext'} ok"
        if name == "speed":
            value = self._number(words, 1)
            if value is None or not 10 <= value <= 100:
                return "error Out of range"
            self._speed = value
            return "ok"
        if name == "stop":
            return "ok"
        if name in ("mon", "moff"):
            self._pad_detection = name == "mon"
            return "ok"
        if name == "mdirection":
            value = self._number(words, 1)
            return "ok" if self._pad_detection and value in (0, 1, 2) else "error"
        if name == "takeoff":
            if self._flying:
                return "error Already flying"
            if self._battery < 10:
                return "error Low battery"
            with self._lock:
                self._flying = self.is_flying = True
                end = _Pose(self._pose.x, self._pose.y, self.TAKEOFF_HEIGHT_CM + self._jitter(5), self._pose.yaw)
            return "ok" if self._translation(end, self.CLIMB_CM_S, startup_s=0.6, settle_s=0.4) else "error Motion stopped"
        if not self._flying:
            return "error Motor stop"
        if name == "land":
            with self._lock:
                end = _Pose(self._pose.x, self._pose.y, 0.0, self._pose.yaw)
            if not self._translation(end, self.DESCEND_CM_S, settle_s=0.4):
                return "error Motion stopped"
            with self._lock:
                self._land_now()
            return "ok"
        if name in ("forward", "back", "left", "right", "up", "down"):
            distance = self._number(words, 1)
            if distance is None or not 20 <= distance <= 500:
                return "error Out of range"
            heading = math.radians(self._pose.yaw)
            forward = {"forward": 1, "back": -1}.get(name, 0) * distance
            right = {"right": 1, "left": -1}.get(name, 0) * distance
            up = {"up": 1, "down": -1}.get(name, 0) * distance
            with self._lock:
                p = self._pose
                if p.z + up < 10:
                    return "error Out of range"
                end = _Pose(p.x + forward * math.cos(heading) - right * math.sin(heading) + self._jitter(3),
                            p.y + forward * math.sin(heading) + right * math.cos(heading) + self._jitter(3),
                            p.z + up + self._jitter(2), p.yaw)
            return "ok" if self._translation(end, self._speed) else "error Motion stopped"
        if name in ("cw", "ccw"):
            degrees = self._number(words, 1)
            if degrees is None or not 1 <= degrees <= 360:
                return "error Out of range"
            sign = 1 if name == "cw" else -1
            with self._lock:
                p = self._pose
                end = self._faulted(_Pose(p.x, p.y, p.z, p.yaw + sign * degrees + self._jitter(1)))
            profile = MotionProfile(abs(end.yaw - p.yaw), self.ROTATE_DEG_S, self.YAW_ACCEL_DEG_S2)
            return "ok" if self._move_to(end, profile) else "error Motion stopped"
        if name == "go" and len(words) == 6:  # go x y z speed mN: to (x, y, z) on mission pad N
            values = [self._number(words, i) for i in range(1, 5)]
            pad = int(words[5][1:]) if words[5][:1] == "m" and words[5][1:].isdigit() else None
            if None in values or pad is None:
                return "error Invalid parameters"
            x, y, z, speed = values
            if not all(-500 <= v <= 500 for v in (x, y, z)) or not 10 <= speed <= 100 \
                    or all(-20 <= v <= 20 for v in (x, y, z)) or z < 10:
                return "error Out of range"
            with self._lock:
                if self._pad_state(self._pose)["mid"] != pad:
                    return "error Mission pad not found"
                px, py, rocket = self._pads[pad]
                r = math.radians(rocket)  # pad x along the rocket, y to its left (see _pad_state)
                end = _Pose(px + x * math.cos(r) + y * math.sin(r) + self._jitter(3),
                            py + x * math.sin(r) - y * math.cos(r) + self._jitter(3), z, self._pose.yaw)
            return "ok" if self._translation(end, speed) else "error Motion stopped"
        if name == "go":
            values = [self._number(words, i) for i in range(1, 5)]
            if None in values:
                return "error Invalid parameters"
            x, y, z, speed = values
            if not all(-500 <= v <= 500 for v in (x, y, z)) or not 10 <= speed <= 100 \
                    or all(-20 <= v <= 20 for v in (x, y, z)):
                return "error Out of range"
            heading = math.radians(self._pose.yaw)
            right = -y  # SDK: +y is left
            with self._lock:
                p = self._pose
                if p.z + z < 10:
                    return "error Out of range"
                end = _Pose(p.x + x * math.cos(heading) - right * math.sin(heading),
                            p.y + x * math.sin(heading) + right * math.cos(heading), p.z + z, p.yaw)
            return "ok" if self._translation(end, speed) else "error Motion stopped"
        if name == "flip":
            if words[1:2] not in (["f"], ["b"], ["l"], ["r"]):
                return "error Invalid parameters"
            if self._battery < 50:
                return "error Low battery"
            with self._lock:
                end = _Pose(**vars(self._pose))
            return "ok" if self._move_to(end, MotionProfile(360, 360, 1440), flip=words[1]) else "error Motion stopped"
        return "unknown command: " + command

    @staticmethod
    def _number(words: list[str], index: int) -> float | None:
        try:
            return float(words[index])
        except (IndexError, ValueError):
            return None
