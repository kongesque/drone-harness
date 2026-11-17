"""In-process RoboMaster TT emulator.

`SimTello` speaks the same Tello SDK 3.0 text commands as the real drone and
exposes the subset of the djitellopy `Tello` API that `TelloDriver` uses, so the
whole flight stack runs unchanged without hardware. Commands block for roughly
the time the real aircraft needs (scaled by `time_scale`), and state getters
interpolate smoothly while a command is running so the 3D view animates.

It is a kinematic stand-in, not a physics model: no wind, drift, or collisions.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import random
import threading
import time


class SimTelloError(Exception):
    """Raised for a command the real drone would answer with `error`."""


@dataclass
class _Pose:
    x: float = 0.0    # cm, forward at power-on heading
    y: float = 0.0    # cm, right
    z: float = 0.0    # cm, up
    yaw: float = 0.0  # degrees clockwise, unwrapped


@dataclass
class _Segment:
    start: _Pose
    end: _Pose
    t0: float
    duration: float


def _wrap(deg: float) -> int:
    return int(round((deg + 180) % 360 - 180))


class SimTello:
    """Kinematic RoboMaster TT stand-in with the djitellopy call surface."""

    TAKEOFF_HEIGHT_CM = 80
    AUTO_LAND_S = 15.0
    ROTATE_DEG_S = 90.0
    VERTICAL_CM_S = 60.0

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
        self._last_tick = time.monotonic()
        self._last_command = time.monotonic()
        self.log: list[str] = []     # every command received, for tests and diagnostics
        self.is_flying = False
        self.stream_on = False

    # ---- djitellopy-compatible surface ---------------------------------------
    def connect(self, wait_for_state: bool = True):
        self.send_control_command("command")

    def end(self):
        with self._lock:
            if self._flying:
                self._land_now()

    def send_control_command(self, command: str, timeout: float = 7) -> bool:
        reply = self._handle(command)
        if "ok" not in reply.lower():
            raise SimTelloError(f"Command '{command}' was unsuccessful. Latest response: '{reply}'")
        return True

    def send_command_with_return(self, command: str, timeout: float = 7) -> str:
        return self._handle(command)

    def send_read_command(self, command: str) -> str:
        reply = self._handle(command)
        if "error" in reply.lower():
            raise SimTelloError(f"Command '{command}' was unsuccessful. Latest response: '{reply}'")
        return reply

    def send_command_without_return(self, command: str):
        self._handle(command)

    def emergency(self):
        self.send_command_without_return("emergency")

    def get_current_state(self) -> dict:
        pose = self._current()
        with self._lock:
            return {"pitch": 0, "roll": 0, "yaw": _wrap(pose.yaw), "vgx": 0, "vgy": 0, "vgz": 0,
                    "templ": 60, "temph": 63, "tof": max(10, int(pose.z)) if self._flying else 10,
                    "h": int(round(pose.z)), "bat": int(self._battery), "baro": 0.0,
                    "time": int(self._flight_s),
                    # Real state packets always differ slightly; the driver uses that for freshness.
                    "agx": float(int(time.monotonic() * 10) % 7), "agy": 0.0, "agz": -1000.0}

    def get_height(self) -> int:
        return self.get_current_state()["h"]

    def get_yaw(self) -> int:
        return self.get_current_state()["yaw"]

    def get_pitch(self) -> int:
        return 0

    def get_roll(self) -> int:
        return 0

    def get_battery(self) -> int:
        return self.get_current_state()["bat"]

    def get_distance_tof(self) -> int:
        return self.get_current_state()["tof"]

    def get_temperature(self) -> float:
        return 61.5

    def get_flight_time(self) -> int:
        return self.get_current_state()["time"]

    # ---- ground truth and scenario setup (simulator only) --------------------
    def teleport(self, *, x_m: float = 0.0, y_m: float = 0.0, z_m: float | None = None, yaw_deg: float | None = None):
        """Place the drone instantly (evaluation setup). Does not change flying state."""
        with self._lock:
            self._segment = None
            self._pose.x, self._pose.y = x_m * 100, y_m * 100
            if z_m is not None:
                self._pose.z = z_m * 100
            if yaw_deg is not None:
                self._pose.yaw = yaw_deg
            self._last_command = time.monotonic()

    def truth(self) -> dict:
        """Actual simulated pose in metres/degrees, independent of the driver's estimate."""
        pose = self._current()
        return {"x": pose.x / 100, "y": pose.y / 100, "z": pose.z / 100, "yaw": pose.yaw,
                "flying": self._flying}

    # ---- internals -----------------------------------------------------------
    def _tick(self):
        """Advance battery, flight time, and the 15-second auto-land watchdog."""
        now = time.monotonic()
        with self._lock:
            elapsed = (now - self._last_tick) / (self.time_scale or 1)
            self._last_tick = now
            if self._flying:
                self._flight_s += elapsed
                self._battery = max(0.0, self._battery - elapsed * 100 / 480)  # ~8 min with the kit
                idle = (now - self._last_command) / (self.time_scale or 1)
                if self._segment is None and idle > self.AUTO_LAND_S:
                    self.log.append("<auto-land: no command for 15 s>")
                    self._land_now()

    def _current(self) -> _Pose:
        self._tick()
        with self._lock:
            seg = self._segment
            if seg is None:
                return _Pose(**vars(self._pose))
            span = seg.duration * self.time_scale
            f = 1.0 if span <= 0 else min(1.0, (time.monotonic() - seg.t0) / span)
            f = f * f * (3 - 2 * f)  # smooth start and stop
            lerp = lambda a, b: a + (b - a) * f
            return _Pose(lerp(seg.start.x, seg.end.x), lerp(seg.start.y, seg.end.y),
                         lerp(seg.start.z, seg.end.z), lerp(seg.start.yaw, seg.end.yaw))

    def _move_to(self, end: _Pose, duration: float) -> bool:
        """Fly to `end`; returns False if `stop` or `emergency` interrupted the move."""
        with self._lock:
            self._interrupt.clear()
            segment = self._segment = _Segment(_Pose(**vars(self._pose)), end, time.monotonic(), duration)
        if self.time_scale:
            self._interrupt.wait(duration * self.time_scale)
        with self._lock:
            completed = self._segment is segment
            if completed:
                self._pose = end
                self._segment = None
            self._last_command = time.monotonic()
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
                self._last_command = time.monotonic()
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
                    self._interrupt.set()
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
            return "version=SIM" if words[1:2] == ["version?"] else f"{words[1] if len(words) > 1 else 'ext'} ok"
        if name == "speed":
            value = self._number(words, 1)
            if value is None or not 10 <= value <= 100:
                return "error Out of range"
            self._speed = value
            return "ok"
        if name == "stop":
            return "ok"
        if name == "takeoff":
            if self._flying:
                return "error Already flying"
            if self._battery < 10:
                return "error Low battery"
            with self._lock:
                self._flying = self.is_flying = True
                end = _Pose(self._pose.x, self._pose.y, self.TAKEOFF_HEIGHT_CM + self._jitter(5), self._pose.yaw)
            return "ok" if self._move_to(end, 3.0) else "error Motion stopped"
        if not self._flying:
            return "error Motor stop"
        if name == "land":
            with self._lock:
                end = _Pose(self._pose.x, self._pose.y, 0.0, self._pose.yaw)
            self._move_to(end, max(1.5, self._pose.z / self.VERTICAL_CM_S))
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
            speed = self.VERTICAL_CM_S if up else self._speed
            return "ok" if self._move_to(end, 0.6 + distance / speed) else "error Motion stopped"
        if name in ("cw", "ccw"):
            degrees = self._number(words, 1)
            if degrees is None or not 1 <= degrees <= 360:
                return "error Out of range"
            sign = 1 if name == "cw" else -1
            with self._lock:
                p = self._pose
                end = _Pose(p.x, p.y, p.z, p.yaw + sign * degrees + self._jitter(1))
            return "ok" if self._move_to(end, 0.4 + degrees / self.ROTATE_DEG_S) else "error Motion stopped"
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
            return "ok" if self._move_to(end, 0.6 + math.dist((0, 0, 0), (x, y, z)) / speed) else "error Motion stopped"
        if name == "flip":
            if words[1:2] not in (["f"], ["b"], ["l"], ["r"]):
                return "error Invalid parameters"
            if self._battery < 50:
                return "error Low battery"
            with self._lock:
                end = _Pose(**vars(self._pose))
            return "ok" if self._move_to(end, 1.5) else "error Motion stopped"
        return "unknown command: " + command

    @staticmethod
    def _number(words: list[str], index: int) -> float | None:
        try:
            return float(words[index])
        except (IndexError, ValueError):
            return None
