"""Thread-safe RoboMaster TT driver on the Tello SDK (djitellopy).

All flight commands go through `TelloDriver`, which:

- serialises SDK commands (the drone answers one command at a time),
- uses one attempt per motion command so a slow reply never repeats a move,
- keeps the drone alive while it hovers between missions (it lands itself after
  15 s without a command) by sending a zero-stick `rc 0 0 0 0`, as the toolkit does,
- can interrupt a move with the SDK `stop` command (hover immediately),
- refuses a climb past the altitude limit, judged from fresh telemetry only,
- tracks a pose estimate. The TT has no GPS: height and yaw come from its live
  state packets, while horizontal position is dead-reckoned from completed
  moves and is interpolated during a move for display.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import threading
import time

from .camera import TelloCamera
from .connection import battery_reply

DIRECTIONS = ("forward", "back", "left", "right", "up", "down")
FLIPS = ("f", "b", "l", "r")
MIN_MOVE_M, MAX_MOVE_M = 0.2, 5.0
STALE_AFTER_S = 2.0      # state older than this is not used to fly
AIRBORNE_M = 0.2         # a height above this after a failed takeoff means the drone took off anyway
CEILING_MARGIN_M = 0.2   # a climb may end this far above the altitude limit (the height tolerance)
# The SDK state packet fields the UI shows, in the SDK's own units.
STATE_FIELDS = ("pitch", "roll", "yaw", "vgx", "vgy", "vgz", "templ", "temph", "tof", "h", "bat",
                "baro", "time", "agx", "agy", "agz")


class DroneError(RuntimeError):
    """A command was rejected, timed out, or is not allowed in the current state."""


def _seconds(timeout: float) -> int:
    """A reply timeout as djitellopy takes it: whole seconds (it refuses a float before sending
    anything), rounded up so a move is never given less time than it needs."""
    return math.ceil(timeout)


@dataclass
class _Motion:
    start: tuple[float, float]
    end: tuple[float, float]
    t0: float
    duration: float


class TelloDriver:
    def __init__(self, tello, *, kind: str, speed_cm_s: int = 50, keepalive_s: float = 5.0,
                 land_battery: int = 10, time_scale: float = 1.0):
        self.tello = tello
        self.kind = kind                      # "sim" or "tt"
        self.speed_cm_s = speed_cm_s
        self.keepalive_s = keepalive_s
        self.land_battery = land_battery
        self.min_takeoff_battery = 20         # the session sets it from its flight limits
        self.max_height_m: float | None = None  # likewise; climbs past it are refused in flight
        self.time_scale = time_scale          # <1 only for an accelerated simulator
        self.expansion = False
        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._x = self._y = 0.0               # metres; x forward at takeoff heading, y right
        self._motion: _Motion | None = None
        self._yaw_ref: float | None = None
        self._flying = False
        self._connected = False
        self._last_command = time.monotonic()
        self._last_state: dict = {}
        self._last_state_packet: dict | None = None
        self._last_state_change = 0.0
        self._stop = threading.Event()
        self._halt = threading.Event()        # set by halt() while a command is in flight
        self._emergency = threading.Event()
        self._halted_at = float("-inf")
        self._keepalive: threading.Thread | None = None
        self.trail: deque[tuple[float, float, float]] = deque(maxlen=2400)
        self.notices: deque[str] = deque(maxlen=20)
        self.camera = TelloCamera(self._send, tello.get_udp_video_address) if kind == "tt" else None

    # ---- construction --------------------------------------------------------
    @classmethod
    def open(cls, kind: str, *, host: str = "192.168.10.1", time_scale: float = 1.0, **options):
        if kind == "sim":
            from .simulator import SimTello
            return cls(SimTello(time_scale=time_scale), kind="sim", time_scale=time_scale, **options)
        if kind == "tt":
            from djitellopy import Tello  # imported lazily: it pulls in PyAV and NumPy

            class OwnedTello(Tello):
                # djitellopy's finalizer drops the reply queue for this IP address. After switching
                # back to the drone that queue is the newer object's, so only close() may end one.
                def __del__(self):
                    pass

            return cls(OwnedTello(host=host, retry_count=1), kind="tt", **options)
        raise ValueError(f"Unknown drone kind: {kind}")

    def connect(self):
        try:
            self.tello.connect(wait_for_state=self.kind == "sim")
            if self.kind == "tt":
                deadline = time.monotonic() + 5
                while not {"bat", "h", "yaw"} <= self._state().keys():
                    if time.monotonic() >= deadline:
                        raise DroneError("SDK mode acknowledged, but no complete state packet arrived on UDP 8890.")
                    time.sleep(0.05)
            self._yaw_ref = float(self.tello.get_yaw())
        except Exception as exc:
            raise DroneError(f"Could not reach the drone: {exc}") from exc
        self._command(f"speed {self.speed_cm_s}")
        self._connected = True
        try:
            reply = self._send("EXT version?", timeout=2)
            self.expansion = reply.strip().lower().startswith(("esp32v", "version=sim"))
        except Exception:
            self.expansion = False
        self.led(0, 0, 255)
        self._keepalive = threading.Thread(target=self._keepalive_loop, name="tello-keepalive", daemon=True)
        self._keepalive.start()

    def reconnect(self):
        """Put a drone that went quiet (power-cycled, Wi-Fi dropped) back into SDK mode, so its
        state packets return. Moves nothing."""
        try:
            reply = self._send("command", timeout=3, wait=False).strip()
        except OSError as exc:  # e.g. the aircraft's Wi-Fi dropped: Network is unreachable
            raise DroneError(f"Could not reach the drone: {exc}") from exc
        if reply.lower() != "ok":
            raise DroneError(f"Could not reach the drone: {reply}")
        deadline = time.monotonic() + 3
        while not self.reading()["fresh"]:
            if time.monotonic() >= deadline:
                raise DroneError("The drone replied, but sends no state packets.")
            time.sleep(0.05)
        if self._flying and self._on_the_ground():
            # It landed itself, or was switched off and on, while out of contact. Believing it
            # still flies would keep the keepalive going and refuse every new plan.
            self._landed("The drone is on the ground: it came down while out of contact.")
        self._command(f"speed {self.speed_cm_s}")

    def close(self):
        self._stop.set()
        try:
            if self.flying:
                self.land()
        except DroneError as exc:
            self.notices.append(f"Landing on shutdown failed: {exc}")
        if self.camera is not None:
            self.camera.close()
        self.led(0, 0, 0)
        try:
            self.tello.end()
        except Exception:
            pass
        if self._keepalive:
            self._keepalive.join(timeout=2)

    # ---- low-level SDK access -----------------------------------------------
    def _flush(self):
        # A late reply left in djitellopy's queue would be read as the next answer.
        own = getattr(self.tello, "get_own_udp_object", None)
        if own:
            own()["responses"].clear()

    def _send(self, command: str, timeout: float = 7, *, wait: bool = True) -> str:
        """Send one command and return the raw reply (caller holds no lock)."""
        if not self._lock.acquire(blocking=wait):
            raise DroneError("The aircraft is handling another command. Test again when it is idle.")
        try:
            self._settle_after_halt()
            self._flush()
            try:
                return str(self.tello.send_command_with_return(command, timeout=_seconds(timeout)))
            finally:
                self._last_command = time.monotonic()
        finally:
            self._lock.release()

    def _settle_after_halt(self):
        """After `stop`, give late replies time to arrive so they are flushed, not misread."""
        wait = self._halted_at + 0.5 * self.time_scale - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _command(self, command: str, timeout: float = 7):
        with self._lock:
            self._settle_after_halt()
            self._flush()
            self._halt.clear()
            if self.emergency_requested and command != "land":
                raise DroneError("Emergency stop was used. Restart the flight server to fly again.")
            try:
                self.tello.send_control_command(command, timeout=_seconds(timeout))
            except Exception as exc:
                if self._halt.is_set():
                    raise DroneError(f"{command}: stopped by the operator") from exc
                raise DroneError(f"{command}: {exc}") from exc
            finally:
                self._last_command = time.monotonic()
            if self._halt.is_set():
                raise DroneError(f"{command}: stopped by the operator")

    def halt(self):
        """Interrupt the command in flight with SDK `stop`: the drone hovers immediately.

        Sent without taking the command lock (the interrupted command holds it). The
        interrupted command then fails with "stopped by the operator". The next command
        waits briefly and clears late replies (to the move or to `stop`) before sending.
        """
        if not self._flying or not self._lock.locked():
            return
        self._halt.set()
        self._halted_at = time.monotonic()
        try:
            self.tello.send_command_without_return("stop")
        except Exception as exc:
            self.notices.append(f"Stop command failed: {exc}")

    def raw(self, command: str, timeout: float = 7) -> str:
        """Send a raw SDK command (diagnostics). Motion commands bypass pose tracking."""
        return self._send(command, timeout=timeout)

    def check_connection(self) -> int:
        """Check a command reply and recent telemetry without waiting for flight commands."""
        if self.flying:
            raise DroneError("Land before testing the connection.")
        if not self._connected or self._stop.is_set():
            raise DroneError("The backend is disconnected from the aircraft.")
        battery = battery_reply(self._send("battery?", timeout=2, wait=False).strip())
        if not self.telemetry()["fresh"]:
            raise DroneError("The aircraft replied, but its telemetry has stopped arriving.")
        return battery

    # ---- flight commands -----------------------------------------------------
    @property
    def flying(self) -> bool:
        return self._flying

    @property
    def emergency_requested(self) -> bool:
        return self._emergency.is_set()

    def takeoff(self):
        if self._flying:
            raise DroneError("Already flying")
        battery = self.battery()
        if battery is not None and battery < self.min_takeoff_battery:
            raise DroneError(f"Battery {battery}% is too low to take off (needs {self.min_takeoff_battery}%)")
        with self._state_lock:
            self._x = self._y = 0.0
            self.trail.clear()
        self._yaw_ref = float(self.tello.get_yaw())
        try:
            self._command("takeoff", timeout=20)
        except DroneError as exc:
            # The reply can be lost while the drone takes off. Believing it still landed would turn
            # off the keepalive and make /land do nothing, so unless fresh telemetry shows it on the
            # ground, it is treated as flying: then /land lands it.
            if self.emergency_requested:
                raise
            height = self.height() if self.telemetry_fresh else None
            if height is not None and height <= AIRBORNE_M:
                raise
            with self._state_lock:
                self._flying = True
            self.led(0, 255, 0)
            seen = f"it is at {height:.2f} m" if height is not None else "no fresh telemetry shows it landed"
            raise DroneError(f"{exc}. The drone is treated as flying because {seen}. Type /land to land it.") from exc
        with self._state_lock:
            if self.emergency_requested:
                raise DroneError("Takeoff was interrupted by an emergency stop.")
            self._flying = True
        self.led(0, 255, 0)

    def land(self):
        if not self._flying:
            raise DroneError("Not flying")
        try:
            self._command("land", timeout=15)
        except DroneError:
            # A drone that came down while out of contact refuses `land`. Fresh telemetry showing
            # it on the ground settles it; otherwise it may still be up, so /land stays possible.
            if self.emergency_requested or not self._on_the_ground():
                raise
            self._landed("The drone was already on the ground.")
            return
        self._flying = False
        self.led(0, 0, 255)

    def _on_the_ground(self) -> bool:
        """Fresh telemetry shows the drone no higher than AIRBORNE_M. Without it, nothing is known."""
        if not self.telemetry_fresh:
            return False
        height = self.height()
        return height is not None and height <= AIRBORNE_M

    def _landed(self, notice: str):
        with self._state_lock:
            self._flying = False
        self.notices.append(notice)
        self.led(0, 0, 255)

    def emergency(self):
        """Stop the motors immediately. The drone falls. Bypasses the command lock."""
        self._emergency.set()
        self._halted_at = time.monotonic()
        self._halt.set()
        try:
            self.tello.send_command_without_return("emergency")
        except Exception as exc:
            raise DroneError(f"Could not send emergency stop: {exc}") from exc
        with self._state_lock:
            self._flying = False
            self._x, self._y = self._interpolated(self._motion)
            self._motion = None

    def move(self, direction: str, meters: float):
        if direction not in DIRECTIONS:
            raise DroneError(f"Unknown direction {direction}")
        if not MIN_MOVE_M <= meters <= MAX_MOVE_M:
            raise DroneError(f"Move distance {meters:.2f} m is outside the TT range 0.2–5 m")
        self._require_flying()
        if direction == "up":
            self._check_ceiling(meters)
        cm = int(round(meters * 100))
        forward = {"forward": 1, "back": -1}.get(direction, 0) * meters
        right = {"right": 1, "left": -1}.get(direction, 0) * meters
        speed = self.speed_cm_s if direction not in ("up", "down") else 60
        self._run_motion(f"{direction} {cm}", forward, right, timeout=5 + 2 * cm / speed,
                         expected=0.6 + cm / speed)

    def rotate(self, degrees: float):
        """Rotate in place; positive is clockwise."""
        magnitude = int(round(abs(degrees)))
        if not 1 <= magnitude <= 360:
            raise DroneError(f"Rotation {degrees:.0f}° is outside the TT range 1–360°")
        self._require_flying()
        self._command(f"{'cw' if degrees > 0 else 'ccw'} {magnitude}", timeout=5 + magnitude / 30)

    def go(self, forward: float, right: float, up: float):
        """Fly in a straight line relative to the current position and heading (metres)."""
        cm = [int(round(v * 100)) for v in (forward, right, up)]
        if not all(-500 <= v <= 500 for v in cm) or all(-20 <= v <= 20 for v in cm):
            raise DroneError("go needs each axis within ±5 m and at least one axis beyond ±0.2 m")
        self._require_flying()
        self._check_ceiling(up)
        distance = math.dist((0, 0, 0), cm)
        # SDK frame: x forward, y left, z up.
        self._run_motion(f"go {cm[0]} {-cm[1]} {cm[2]} {self.speed_cm_s}", forward, right,
                         timeout=5 + 2 * distance / self.speed_cm_s, expected=0.6 + distance / self.speed_cm_s)

    def flip(self, direction: str):
        if direction not in FLIPS:
            raise DroneError("Flip direction must be f, b, l, or r")
        self._require_flying()
        battery = self.battery()
        if battery is not None and battery < 50:
            raise DroneError(f"Flips need more than 50% battery (now {battery}%)")
        self._command(f"flip {direction}", timeout=10)

    def hover(self, seconds: float, cancel: threading.Event | None = None):
        self._require_flying()
        deadline = time.monotonic() + seconds * self.time_scale
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                raise DroneError("Hover cancelled")
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        self._require_flying()

    def set_position_estimate(self, x: float, y: float):
        """Reset the dead-reckoned position (metres from takeoff); used for evaluation setup."""
        with self._state_lock:
            self._x, self._y = x, y
            self._motion = None

    def led(self, r: int, g: int, b: int):
        """Set the TT expansion module's top LED (ignored without the module)."""
        if not self.expansion:
            return
        try:
            self._send(f"EXT led {r} {g} {b}", timeout=2)
        except Exception:
            pass

    def set_speed(self, cm_s: int):
        """Change the SDK speed for moves. Only on the ground, so no move is under way."""
        if self._flying:
            raise DroneError("Land before changing the speed.")
        self._command(f"speed {cm_s}")
        self.speed_cm_s = cm_s

    def _require_flying(self):
        if not self._flying:
            raise DroneError("The drone is not flying. Take off first.")

    def _check_ceiling(self, up: float):
        """Refuse a climb that would end above the altitude limit, judged from fresh telemetry: the
        plan was checked before takeoff, but the real heights are only known in flight."""
        if up <= 0 or self.max_height_m is None:
            return
        height = self.fresh_height()
        if height + up > self.max_height_m + CEILING_MARGIN_M:
            raise DroneError(f"Climbing {up:.2f} m from {height:.2f} m would pass the "
                             f"{self.max_height_m:g} m altitude limit")

    def _run_motion(self, command: str, forward: float, right: float, *, timeout: float, expected: float):
        yaw = math.radians(self.yaw() or 0.0)
        with self._state_lock:
            start = (self._x, self._y)
            end = (start[0] + forward * math.cos(yaw) - right * math.sin(yaw),
                   start[1] + forward * math.sin(yaw) + right * math.cos(yaw))
            self._motion = _Motion(start, end, time.monotonic(), expected * self.time_scale)
        try:
            self._command(command, timeout=timeout)
        except DroneError:
            with self._state_lock:
                if self._halt.is_set():
                    # Stopped part-way: best estimate is the interpolated position now.
                    self._x, self._y = self._interpolated(self._motion)
                self._motion = None  # otherwise unknown along the path; keep the start estimate
            raise
        with self._state_lock:
            self._x, self._y = end
            self._motion = None

    # ---- state ---------------------------------------------------------------
    def _state(self) -> dict:
        with self._state_lock:
            try:
                packet = self.tello.get_current_state()
                state = dict(packet)
            except Exception:
                return {}
            # DJITelloPy replaces the dict on each packet, even when the values are identical.
            new_packet = self.kind == "tt" and packet is not self._last_state_packet
            if state and (new_packet or state != self._last_state):
                self._last_state_packet = packet
                self._last_state = state
                self._last_state_change = time.monotonic()
            return state

    def battery(self) -> int | None:
        value = self._state().get("bat")
        return int(value) if value is not None else None

    def height(self) -> float | None:
        value = self._state().get("h")
        return value / 100 if value is not None else None

    @property
    def telemetry_fresh(self) -> bool:
        """Whether a state packet arrived recently. Older readings must not steer the drone."""
        self._state()
        return self._fresh()

    def _fresh(self) -> bool:
        """telemetry_fresh, for a caller that has just read the state."""
        return self._connected and time.monotonic() - self._last_state_change < STALE_AFTER_S

    def require_fresh_telemetry(self):
        """DroneError if the telemetry stopped, so nothing is flown from an old reading."""
        if not self.telemetry_fresh:
            raise DroneError(f"No telemetry from the drone in the last {STALE_AFTER_S:g} s, so it "
                             "does not move on old readings")

    def fresh_height(self) -> float:
        """The height now, or DroneError if the telemetry stopped: never an old reading."""
        self.require_fresh_telemetry()
        value = self.height()
        if value is None:
            raise DroneError("No height telemetry from the drone")
        return value

    @property
    def yaw_reference(self) -> float | None:
        """The raw yaw reading at takeoff: the takeoff heading in the drone's own frame."""
        return self._yaw_ref

    def yaw(self) -> float | None:
        """Heading in degrees clockwise from the takeoff heading, -180..180."""
        value = self._state().get("yaw")
        if value is None or self._yaw_ref is None:
            return None
        return (float(value) - self._yaw_ref + 180) % 360 - 180

    def _interpolated(self, motion: _Motion | None) -> tuple[float, float]:
        if motion is None:
            return self._x, self._y
        f = min(1.0, (time.monotonic() - motion.t0) / max(motion.duration, 0.01))
        f = f * f * (3 - 2 * f)  # the drone accelerates and brakes
        return (motion.start[0] + (motion.end[0] - motion.start[0]) * f,
                motion.start[1] + (motion.end[1] - motion.start[1]) * f)

    def position(self) -> tuple[float, float]:
        with self._state_lock:
            return self._interpolated(self._motion)

    def reading(self) -> dict:
        """The drone's latest state packet, for display. It sends no command, so it is safe to
        call in flight. Without a recent packet the fields are left out rather than shown stale."""
        state = self._state()
        fresh = self._fresh()
        return {"source": self.kind, "fresh": fresh,
                "state": {key: state[key] for key in STATE_FIELDS if key in state} if fresh else {}}

    def telemetry(self) -> dict:
        state = self._state()
        fresh = self._fresh()
        x, y = self.position()
        z = state.get("h", 0) / 100 if state else 0.0
        if self._flying and (not self.trail or math.dist(self.trail[-1], (x, y, z)) > 0.03):
            self.trail.append((x, y, z))
        speed = math.sqrt(sum(float(state.get(k, 0)) ** 2 for k in ("vgx", "vgy", "vgz"))) / 10
        if self._motion is not None:
            speed = max(speed, self.speed_cm_s / 100)
        return {
            "connected": self._connected, "fresh": fresh, "flying": self._flying,
            "x": x, "y": y, "z": z, "yaw": self.yaw(),
            "roll": float(state.get("roll", 0)), "pitch": float(state.get("pitch", 0)),
            "battery": state.get("bat"), "tof_m": state.get("tof", 0) / 100 if state else None,
            "temperature_c": (state.get("templ", 0) + state.get("temph", 0)) / 2 if state else None,
            "flight_time_s": state.get("time"), "speed": speed, "expansion": self.expansion,
        }

    # ---- background ----------------------------------------------------------
    def _keepalive_loop(self):
        while not self._stop.wait(min(0.5, self.keepalive_s / 2)):
            if not self._flying or self._lock.locked():
                continue
            if time.monotonic() - self._last_command < self.keepalive_s:
                continue
            try:
                battery = self.battery()
                if battery is not None and battery <= self.land_battery:
                    self.notices.append(f"Battery {battery}%: landing automatically")
                    self.land()
                    continue
                # The guide only says any *command* resets the 15 s timer; a read such as
                # `battery?` is not guaranteed to. A zero-stick rc command is (no reply).
                with self._lock:
                    self.tello.send_command_without_return("rc 0 0 0 0")
                    self._last_command = time.monotonic()
            except Exception as exc:
                self.notices.append(f"Keepalive failed: {exc}")
