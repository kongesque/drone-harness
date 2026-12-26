"""Thread-safe RoboMaster TT driver on the Tello SDK (djitellopy).

All flight commands go through `TelloDriver`, which:

- serialises SDK commands (the drone answers one command at a time),
- uses one attempt per motion command so a slow reply never repeats a move; what telemetry shows the
  drone never got may be sent once more (a takeoff and a landing here, the rest in the executor),
- keeps the drone alive while it hovers between missions (it lands itself after
  15 s without a command) by sending a zero-stick `rc 0 0 0 0`, as the toolkit does,
- notices when the drone landed itself anyway, so the next plan starts from the ground,
- can interrupt a move with the SDK `stop` command (hover immediately),
- sends nothing of a plan any more once it is cancelled, or once the battery is at the landing
  level (see `flying_plan`),
- refuses a climb past the altitude limit, a descent to the ground, and a move out of the flight
  area, judged from fresh telemetry only,
- tracks a pose estimate. The TT has no GPS: height (from the downward ToF
  sensor) and yaw come from its live state packets, while horizontal position
  is dead-reckoned from completed moves and is interpolated during a move for display,
- reads mission pads when Settings turns them on (see `pads`): detection is switched on
  before each takeoff, and the executor measures horizontal moves with them.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import math
import threading
import time  # perf_counter, not monotonic: on Windows before Python 3.13 monotonic ticks every 15.6 ms,
             # which is seconds of flight when the tests run the simulator 200 times faster

from .camera import TelloCamera
from .connection import battery_reply
from .faults import ShortTurns
from .pads import NO_PAD, PAD_IDS, PadFix, PadTracker, combine, pad_fields, parse_fix

DIRECTIONS = ("forward", "back", "left", "right", "up", "down")
FLIPS = ("f", "b", "l", "r")
MIN_MOVE_M, MAX_MOVE_M = 0.2, 5.0
FRONT_RANGE_M = 1.2      # the front sensor's, on the TT's expansion module
STALE_AFTER_S = 2.0      # state older than this is not used to fly
# Every takeoff the TT carried out (59 with telemetry, December 21-25, 2026) ran the motors' clock on and
# lifted the drone within 1.7 s. With neither after this long, it did not act on the command.
TAKEOFF_CHECK_S = 5.0
# A drone that landed itself (the TT does after 15 s without a command) counts as landed once its state
# packets have shown it on the ground with its motors' clock stopped for this long. The clock ticks every
# second in flight: it never stood still in the air in the 29 flight logs of December 21-25, 2026.
LANDED_CHECK_S = 3.0
AIRBORNE_M = 0.2         # a height above this after a failed takeoff means the drone took off anyway
CEILING_MARGIN_M = 0.2   # a climb may end this far above the altitude limit (the height tolerance)
FLOOR_MARGIN_M = 0.1     # a descent may end this far below the lowest height a plan may ask for
RADIUS_MARGIN_M = 0.5    # a move may end this far outside the flight area: the position is an estimate
# A pad `go` flies to the pad's z, so a z this far from the drone's height (a stale reading, as around
# the first takeoffs and landings over a pad) would climb or drop it: refused (the height tolerance).
PAD_HEIGHT_M = 0.2
# The downward ToF sensor, in cm: it reads 10 on the ground, and nothing above TOF_MAX_CM is a real
# distance (the TT sends 6553 when it has no reading).
TOF_GROUND_CM, TOF_MAX_CM = 10, 1000
TOF_POLL_S = 0.05        # state packets come about ten times a second
# The ToF misses a packet or two now and then, often over the edge of a table: a missing reading is
# waited for this long when the ToF read in the last TOF_RECENT_S (so a dead ToF costs no waits).
TOF_GAP_S, TOF_RECENT_S = 1.0, 2.0
MAX_H_OFFSET_M = 0.6     # `h` read 0.2-0.5 m below the ToF after the first takeoffs; more is not trusted
# A pad position is the median of up to PAD_SAMPLES readings in a row of one pad, gathered for up to
# PAD_WAIT_S. State packets come at about 10 Hz, but the TT's pad fields change only two or three
# times a second in flight and repeat in between (December 21, 2026), so three readings take 1-1.5 s.
PAD_SAMPLES, PAD_WAIT_S = 3, 1.5
# For display, a pad counts as in view this long after its last new reading. In the hand tests new
# readings of a pad in view came 0.4 s apart, with about one gap in a hundred over 2.5 s; after losing
# the pad the TT repeated its last reading for 4-5 s (December 22, 2026).
PAD_SHOWN_S = 2.5
# A camera command gives the command link up to a waiting `land` after this long without a reply. Any
# other flight command waits for the reply or its timeout: a late one could be misread as its own.
CAMERA_HOLD_S = 0.5
LAND_S_PER_M = 3.0       # the TT lands at about 0.4 m/s: 2.7-3.8 s from 0.8 m on the first flights
DESCENT_M = 0.15         # lower than this since `land` was sent: the drone got it and is coming down
# The SDK state packet fields the UI shows, in the SDK's own units.
STATE_FIELDS = ("pitch", "roll", "yaw", "vgx", "vgy", "vgz", "templ", "temph", "tof", "h", "bat",
                "baro", "time", "agx", "agy", "agz")


class DroneError(RuntimeError):
    """A command was rejected, timed out, or is not allowed in the current state."""


class NoReply(DroneError):
    """The drone sent no reply in time. The command may still have run: on a weak link the drone
    can carry it out and its "ok" be lost, or never receive it."""


class LowBattery(DroneError):
    """The battery is at the landing level, so the plan's next command was not sent: time to land."""


@dataclass(frozen=True)
class Heights:
    """The height readings of one state packet, in metres; None where the packet has none.

    The downward ToF measures to whatever is under the drone. The SDK's `h` counts from the takeoff
    point and furniture does not change it, but it settles 0.2-0.5 m low during the takeoff (it reads
    about -0.2 m back on the ground), so a climb judged from it overshoots."""
    tof: float | None    # the ToF; None without a reading, or at its ground reading in the air
    h: float | None      # `h` plus the offset to the ToF measured after takeoff: above the takeoff surface
    raw_h: float | None  # `h` as the drone sent it

    @property
    def best(self) -> float | None:
        """Height above the surface below: the ToF, or the corrected `h` without a ToF reading."""
        return self.tof if self.tof is not None else self.h

    @property
    def highest(self) -> float | None:
        """The higher of the two, for the altitude limit: the ToF reads low over a table."""
        return max((v for v in (self.tof, self.h) if v is not None), default=None)


def _tof_cm(state: dict) -> int | None:
    tof = state.get("tof")
    return tof if tof is not None and 0 < tof <= TOF_MAX_CM else None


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
        self.min_height_m: float | None = None  # likewise; descents below it are refused in flight
        self.max_radius_m: float | None = None  # likewise; moves out of it are refused in flight
        self.mission_pads = False             # likewise (Settings): measure horizontal moves with pads
        self.pad_spacing_m = 1.0              # likewise: the side of the pad square (see `pads`)
        self.time_scale = time_scale          # <1 only for an accelerated simulator
        self.expansion = False
        self._lock = threading.Lock()         # the command link: held while a command waits for its reply
        self._flight_waiting: set[int] = set()  # threads whose flight command waits for it
        self._land_waiting = False            # one of them is `land`
        self._state_lock = threading.RLock()
        self._x = self._y = 0.0               # metres; x forward at takeoff heading, y right
        self._motion: _Motion | None = None
        self._yaw_ref: float | None = None
        self._flying = False
        self._h_offset = 0.0                  # how far `h` read below the ToF after takeoff (Heights)
        self._takeoff_waits = False           # a takeoff was sent and its reply is awaited
        self._takeoff_resent = False          # it was sent a second time (see _resend_takeoff)
        self._down_since: tuple[int, float] | None = None  # see _landed_itself
        self._connected = False
        self._last_command = time.perf_counter()
        self._last_state: dict = {}
        self._last_state_packet: dict | None = None
        self._last_state_change = 0.0
        self._tof_read_at = -math.inf         # when a new state packet last had a ToF reading above the ground
        self._pads_on = False                 # detection was confirmed on for this flight
        self._pad_read_at = -math.inf         # when a new state packet last had a pad in view
        self._pad_miss = NO_PAD               # why the latest pad_fix found none
        self._pad_seen: tuple | None = None   # the latest pad fields, and when they last changed: a new reading
        self._pad_seen_at = -math.inf
        self._pads = PadTracker()             # this flight's pad heading anchor, and why pads stopped counting
        self._pads.problem = "mission pads are off in Settings"
        # Where the plan has the drone on the pads: (pad, x, y), metres in that pad's frame. The
        # executor keeps it, so a correction makes up a drift before the move as well as its miss.
        self.pad_spot: tuple[int, float, float] | None = None
        self.pad_seen: tuple[int, float, float] | None = None  # the last such spot where a pad was read
        # Look for the pads when none is in view where a move should have ended over one (see the
        # executor's _look_for_pads). Off for the TT: it has only been flown in the simulator.
        self.pad_search = kind == "sim"
        # Look ahead with the front sensor before each forward move and stop short of what it sees. Off,
        # and only the blocked-path experiment turns it on: it has not been flown on the TT.
        self.watch_front = False
        self._stop = threading.Event()
        self._halt = threading.Event()        # set by halt() while a command is in flight
        self._plan_cancel: threading.Event | None = None  # of the plan being flown (see flying_plan)
        self._emergency = threading.Event()
        self._halted_at = float("-inf")
        self._keepalive: threading.Thread | None = None
        # A test, off unless the server was started with `--test-short-turns`: turns cut short on purpose
        # (see faults.ShortTurns). `on_short_turn(asked, sent)` hears of each, for the run's log.
        self.short_turns: ShortTurns | None = None
        self.on_short_turn = lambda asked, sent: None
        self.trail: deque[tuple[float, float, float]] = deque(maxlen=2400)
        self.notices: deque[str] = deque(maxlen=20)
        self.camera = TelloCamera(self._send_camera, tello.get_udp_video_address) if kind == "tt" else None
        self.eyes = None                      # what `find` looks with (vision.Eyes); the server sets it
        self.found = None                     # what the last `find` faced (flight.search.Target), until it moves
        self.near_flown_m = 0.0               # how far `near` has flown for this request; the session sets it back

    # ---- construction --------------------------------------------------------
    @classmethod
    def open(cls, kind: str, *, host: str = "192.168.10.1", time_scale: float = 1.0, seed: int | None = None,
             **options):
        """`seed` makes a simulated drone's small random errors repeatable."""
        if kind == "sim":
            from .simulator import SimTello
            return cls(SimTello(time_scale=time_scale, seed=seed), kind="sim", time_scale=time_scale, **options)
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
                deadline = time.perf_counter() + 5
                while not {"bat", "h", "yaw"} <= self._state().keys():
                    if time.perf_counter() >= deadline:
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
        deadline = time.perf_counter() + 3
        while not self.reading()["fresh"]:
            if time.perf_counter() >= deadline:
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
        if self.eyes is not None:
            self.eyes.close()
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
                self._last_command = time.perf_counter()
        finally:
            self._lock.release()

    def _send_camera(self, command: str, timeout: float) -> str:
        """Send one camera command and return the reply, empty if none came. The flight goes first: this
        takes the command link only when it is free, with no flight command waiting for it and no `stop`
        just sent (a landing may follow), and gives it up early to a `land` that comes (CAMERA_HOLD_S).
        Hold and the emergency stop never wait for the link."""
        while (self._flight_waiting or time.perf_counter() - self._halted_at < 2 * CAMERA_HOLD_S
               or not self._lock.acquire(blocking=False)):
            time.sleep(0.02)
        try:
            self._flush()
            sent = time.perf_counter()
            self.tello.send_command_without_return(command)
            replies = self.tello.get_own_udp_object()["responses"]
            while not replies:
                waited = time.perf_counter() - sent
                if waited >= timeout or (self._land_waiting and waited >= CAMERA_HOLD_S):
                    return ""
                time.sleep(0.01)
            self.tello.last_received_command_timestamp = time.time()  # djitellopy spaces commands by it
            return replies.pop(0).decode("utf-8", errors="replace")
        finally:
            self._last_command = time.perf_counter()
            self._lock.release()

    @contextmanager
    def _flight_link(self, command: str):
        """The command link for a flight command. One that had to wait for it (behind a camera command)
        when Hold or Land came is not sent: `halt` could not stop a move that had not started."""
        halted_at, me = self._halted_at, threading.get_ident()
        self._flight_waiting.add(me)
        if command == "land":
            self._land_waiting = True
        try:
            self._lock.acquire()
        finally:
            self._flight_waiting.discard(me)
            if command == "land":
                self._land_waiting = False
        try:
            if self._halted_at != halted_at and command != "land" and not self.emergency_requested:
                raise DroneError(f"{command}: stopped by the operator")
            yield
        finally:
            self._lock.release()

    def _settle_after_halt(self):
        """After `stop`, give late replies time to arrive so they are flushed, not misread."""
        wait = self._halted_at + 0.5 * self.time_scale - time.perf_counter()
        if wait > 0:
            time.sleep(wait)

    @contextmanager
    def flying_plan(self, cancel: threading.Event):
        """While a plan is flown, every command of it is checked right before it is sent, so none slips
        out after Hold or Land (`cancel`) or with the battery at the landing level, whatever the step was
        doing meanwhile: a correction, a command sent again, a look for a pad."""
        self._plan_cancel = cancel
        try:
            yield
        finally:
            self._plan_cancel = None

    def _may_send(self, command: str, cancel: threading.Event | None):
        """Raise if the plan being flown must not send `command` any more. A landing is sent whatever
        happened, unless it is a step of the plan, which gives its own `cancel`."""
        if command != "land" and self._plan_cancel is not None:
            cancel = self._plan_cancel
            battery = self.battery()
            if self._flying and battery is not None and battery <= self.land_battery:
                raise LowBattery(f"Battery {battery}% reached the landing level ({self.land_battery}%)")
        if cancel is not None and cancel.is_set():
            raise DroneError(f"{command}: stopped by the operator before it was sent")

    def _command(self, command: str, timeout: float = 7, cancel: threading.Event | None = None,
                 waiting: threading.Timer | None = None):
        """Send a flight command and wait for its "ok". `waiting` starts as the command is sent."""
        with self._flight_link(command):
            self._settle_after_halt()
            self._flush()
            self._halt.clear()
            # After the clear: a hold that comes later finds the link taken and sends `stop`.
            self._may_send(command, cancel)
            if self.emergency_requested and command != "land":
                raise DroneError("Emergency stop was used. Restart the flight server to fly again.")
            sent = command if self.short_turns is None else self.short_turns.apply(command)
            if sent != command:
                self.on_short_turn(command, sent)
            if waiting is not None:
                waiting.start()
            try:
                self.tello.send_control_command(sent, timeout=_seconds(timeout))
            except Exception as exc:
                if self._halt.is_set():
                    raise DroneError(f"{command}: stopped by the operator") from exc
                if "Did not receive a response" in str(exc):  # djitellopy's timeout
                    raise NoReply(f"{command}: the drone sent no reply within {_seconds(timeout)} s") from exc
                # Its words name the command it sent. The checks and the LLM hear of the one asked for.
                raise DroneError(f"{command}: {str(exc).replace(sent, command)}") from exc
            finally:
                self._last_command = time.perf_counter()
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
        self._halted_at = time.perf_counter()
        try:
            self.tello.send_command_without_return("stop")
        except Exception as exc:
            self.notices.append(f"Stop command failed: {exc}")

    def stay_awake(self):
        """Reset the TT's 15 s auto-land timer with a zero-stick `rc` (no reply): the drone hovers on.
        For between two commands that each wait out a missing reply, which together pass 15 s."""
        with self._lock:
            self.tello.send_command_without_return("rc 0 0 0 0")
            self._last_command = time.perf_counter()

    def real_time(self):
        """A context for waits in real time (a language model's reply): an accelerated simulator runs
        its battery at the real rate meanwhile. Nothing on the real drone."""
        return getattr(self.tello, "real_time", nullcontext)()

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

    def takeoff(self, cancel: threading.Event | None = None) -> bool:
        """Take off. `cancel` (a hold or a landing) set while mission-pad detection is turned on
        stops it before the takeoff command. Whether the command had to be sent twice."""
        if self._flying:
            raise DroneError("Already flying")
        if self.short_turns is not None:
            self.short_turns.rearm()  # every flight meets the same fault
        battery = self.battery()
        if battery is not None and battery < self.min_takeoff_battery:
            raise DroneError(f"Battery {battery}% is too low to take off (needs {self.min_takeoff_battery}%)")
        with self._state_lock:
            self._x = self._y = 0.0
            self.trail.clear()
        self._yaw_ref = float(self.tello.get_yaw())
        self.found = None  # its heading was in the frame of the flight before
        self._start_pads()
        if cancel is not None and cancel.is_set():
            raise DroneError("Stopped by the operator before the takeoff")
        try:
            self._send_takeoff(cancel)
        except DroneError as exc:
            # The reply can be lost while the drone takes off. Believing it still landed would turn
            # off the keepalive and make /land do nothing, so unless fresh telemetry shows it on the
            # ground, it is treated as flying: then /land lands it.
            if self.emergency_requested or self._on_the_ground():
                raise
            offset = self._takeoff_offset()
            with self._state_lock:
                if self.emergency_requested:
                    raise DroneError("Takeoff was interrupted by an emergency stop.") from exc
                self._h_offset = offset
                self._flying = True
            height = self.height() if self.telemetry_fresh else None
            self.led(0, 255, 0)
            seen = f"it is at {height:.2f} m" if height is not None else "no fresh telemetry shows it landed"
            lost = DroneError(f"{exc}. The drone is treated as flying because {seen}. Type /land to land it.")
            lost.resent = int(self._takeoff_resent)
            raise lost from exc
        offset = self._takeoff_offset()
        with self._state_lock:
            if self.emergency_requested:
                raise DroneError("Takeoff was interrupted by an emergency stop.")
            self._h_offset = offset
            self._flying = True
        self.led(0, 255, 0)
        return self._takeoff_resent

    def _send_takeoff(self, cancel: threading.Event | None):
        """Send `takeoff` and wait up to 20 s for its "ok". The TT sometimes never gets it (two of 13
        takeoffs on December 25, 2026), so after TAKEOFF_CHECK_S _resend_takeoff may send it once more,
        within the same wait. Not in the simulator, which never loses a takeoff."""
        clock = self._state().get("time")
        again = None
        if self.kind == "tt" and clock is not None:
            again = threading.Timer(TAKEOFF_CHECK_S, self._resend_takeoff, (clock, cancel))
            again.daemon = True
        self._takeoff_waits, self._takeoff_resent = True, False
        try:
            self._command("takeoff", timeout=20, waiting=again)
        except DroneError as exc:
            exc.resent = int(self._takeoff_resent)  # for the step's record
            raise
        finally:
            if again is not None:
                again.cancel()
            with self._state_lock:  # a resend under way ends first, and none begins after this
                self._takeoff_waits = False

    def _resend_takeoff(self, clock: int, cancel: threading.Event | None):
        """Send a takeoff once more while its reply is awaited, only if the drone never began it: fresh
        telemetry has it on the ground, and its motors' clock still reads `clock`, as before the takeoff.
        Not after a reply, a hold, a landing or an emergency stop."""
        with self._state_lock:
            stopped = any(e is not None and e.is_set()
                          for e in (cancel, self._plan_cancel, self._emergency, self._stop))
            if (stopped or not self._takeoff_waits or self.tello.get_own_udp_object()["responses"]
                    or not self._on_the_ground() or self._state().get("time") != clock):
                return
            try:
                self.tello.send_command_without_return("takeoff")
            except Exception as exc:
                self.notices.append(f"The takeoff could not be sent again: {exc}")
                return
            self._takeoff_resent = True
            if self.emergency_requested:  # it came during the send: it must be the last thing the drone hears
                self.tello.send_command_without_return("emergency")
        self.notices.append("The drone did not get the takeoff command, so it was sent again.")

    def _start_pads(self):
        """Before a takeoff: a new pad heading anchor, and detection on with the downward camera
        if Settings asks for pads (`mon`, then `mdirection 0`: another program may have left the
        forward camera on). If the drone refuses, the flight goes on without pads and says so."""
        self._pads.reset()
        self._pads_on = False
        self.pad_spot = self.pad_seen = None
        if not self.mission_pads:
            self._pads.problem = "mission pads are off in Settings"
            return
        try:
            self._command("mon", timeout=3)
            self._command("mdirection 0", timeout=3)
        except DroneError as exc:
            if self.emergency_requested or self._plan_cancel is not None and self._plan_cancel.is_set():
                raise
            self._pads.problem = f"mission-pad detection could not be turned on ({exc})"
            self.notices.append(f"Flying without mission pads: {self._pads.problem}.")
            return
        self._pads_on = True

    def _takeoff_offset(self) -> float:
        """How far `h` reads below the ToF just after takeoff, while the drone is still over the
        surface it took off from; the ToF gets up to TOF_GAP_S to read. Without a fresh ToF
        reading, or after an emergency stop, 0: `h` as it is."""
        deadline = time.perf_counter() + TOF_GAP_S * self.time_scale
        while not self.emergency_requested and not self._stop.is_set():
            state = self._state()
            tof, h = _tof_cm(state), state.get("h")
            if self._fresh() and tof is not None and tof > TOF_GROUND_CM and h is not None:
                return min(MAX_H_OFFSET_M, max(0.0, (tof - h) / 100))
            left = deadline - time.perf_counter()
            if left <= 0:
                break
            self._emergency.wait(min(left, TOF_POLL_S * self.time_scale))
        return 0.0

    def land(self, cancel: threading.Event | None = None):
        """Land. On a weak link `land` or its reply can be lost; telemetry tells which, and a `land`
        the drone never got (it hovers where it was) is sent once more. A plan's own landing step gives
        its `cancel`: after a hold it is not sent."""
        if not self._flying:
            raise DroneError("Not flying")
        for attempt in (1, 2):
            start = self.height() if self.telemetry_fresh else None
            timeout = 15 if start is None else 5 + LAND_S_PER_M * start
            try:
                self._command("land", timeout=timeout, cancel=cancel)
            except NoReply:
                if self.emergency_requested:
                    raise
                if self._comes_down(start, timeout):
                    self._landed("The drone landed, but its reply was lost.")
                    return
                if attempt == 1 and self._still_at(start):
                    self.notices.append("The drone did not get the land command, so it was sent again.")
                    continue
                raise
            except DroneError:
                # A drone that came down while out of contact refuses `land`. Fresh telemetry showing
                # it on the ground settles it; otherwise it may still be up, so /land stays possible.
                if self.emergency_requested or not self._on_the_ground():
                    raise
                self._landed("The drone was already on the ground.")
                return
            self._flying = False
            self.led(0, 0, 255)
            return

    def _comes_down(self, start: float | None, wait_s: float) -> bool:
        """After a `land` with no reply: whether the drone is on the ground, or reaches it within
        `wait_s` because it is already lower than `start` (it got the command)."""
        if self._on_the_ground():
            return True
        height = self.height() if self.telemetry_fresh else None
        if start is None or height is None or start - height < DESCENT_M:
            return False
        deadline = time.perf_counter() + wait_s * self.time_scale
        while time.perf_counter() < deadline:
            if self._on_the_ground():
                return True
            time.sleep(0.1)
        return False

    def _still_at(self, start: float | None) -> bool:
        """Fresh telemetry shows the drone where it was when `land` was sent: it never got it."""
        height = self.height() if self.telemetry_fresh else None
        return start is not None and height is not None and abs(height - start) < DESCENT_M

    def _on_the_ground(self) -> bool:
        """Fresh telemetry shows the drone no higher than AIRBORNE_M, by the ToF and by `h` as sent:
        a ToF close above a shelf alone is not enough. Without fresh telemetry, nothing is known."""
        if not self.telemetry_fresh:
            return False
        heights = self.heights()
        readings = [v for v in (heights.tof, heights.raw_h) if v is not None]
        return bool(readings) and max(readings) <= AIRBORNE_M

    def _landed_itself(self) -> bool:
        """Whether a drone believed to fly stands on the ground with its motors off: every reading over
        LANDED_CHECK_S had it on the ground and the motors' clock at the same second. Timed from packet to
        packet, so telemetry that stopped proves nothing. For the keepalive loop, between commands."""
        with self._state_lock:
            down, clock = self._on_the_ground(), self._state().get("time")
            packet_at = self._last_state_change
        if not down or clock is None:
            self._down_since = None
            return False
        if self._down_since is None or self._down_since[0] != clock:
            self._down_since = (clock, packet_at)
        return packet_at - self._down_since[1] >= LANDED_CHECK_S

    def _landed(self, notice: str):
        with self._state_lock:
            self._flying = False
        self.notices.append(notice)
        self.led(0, 0, 255)

    def emergency(self):
        """Stop the motors immediately. The drone falls. Bypasses the command lock."""
        self._emergency.set()
        self._halted_at = time.perf_counter()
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
        self._check_height_limits({"up": meters, "down": -meters}.get(direction, 0.0))
        cm = int(round(meters * 100))
        forward = {"forward": 1, "back": -1}.get(direction, 0) * meters
        right = {"right": 1, "left": -1}.get(direction, 0) * meters
        self._check_radius(forward, right)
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
        self._check_height_limits(up)
        self._check_radius(forward, right)
        distance = math.dist((0, 0, 0), cm)
        # SDK frame: x forward, y left, z up.
        self._run_motion(f"go {cm[0]} {-cm[1]} {cm[2]} {self.speed_cm_s}", forward, right,
                         timeout=5 + 2 * distance / self.speed_cm_s, expected=0.6 + distance / self.speed_cm_s)

    def go_on_pad(self, pad: int, x: float, y: float, pad_z: float, forward: float, right: float,
                  up: float = 0.0):
        """Fly to (x, y) in metres on mission pad `pad` (x the way its rocket points, y to its left)
        with the TT's own pad positioning (SDK 3.0 `go x y z speed mN`; the pad must be in view), and
        `up` metres from the height `pad_z`, the pad's z reading now: the TT flies by its own. A plain
        `go` refuses a move with every axis within 0.2 m, which a drift off a pad or a move's miss
        usually is, and `up`/`down` one under 0.2 m; here the height is part of the target, so short
        moves are allowed. A `pad_z` further than PAD_HEIGHT_M from the drone's height is refused, as
        is a climb past the altitude limit. `forward` and `right` (metres) are the move the pads
        expect, for the position estimate."""
        cm = [int(round(v * 100)) for v in (x, y, pad_z + up)]
        if pad not in PAD_IDS or not all(-500 <= v <= 500 for v in cm[:2]) or not 30 <= cm[2] <= 500:
            raise DroneError(f"cannot fly to ({cm[0]}, {cm[1]}) cm on pad {pad} at {cm[2]} cm")
        if not self._pads_on:
            raise DroneError("mission-pad detection is off")
        self._require_flying()
        now = self.fresh_height()
        if abs(now - pad_z) > PAD_HEIGHT_M:
            raise DroneError(f"the pad's height {pad_z:.2f} m disagrees with the drone's height {now:.2f} m")
        self._check_height_limits(up)
        distance = math.hypot(forward, right, up) * 100
        self._run_motion(f"go {cm[0]} {cm[1]} {cm[2]} {self.speed_cm_s} m{pad}", forward, right,
                         timeout=5 + 2 * distance / self.speed_cm_s, expected=0.6 + distance / self.speed_cm_s)

    def flip(self, direction: str):
        if direction not in FLIPS:
            raise DroneError("Flip direction must be f, b, l, or r")
        self._require_flying()
        battery = self.battery()
        if battery is not None and battery < 50:
            raise DroneError(f"Flips need more than 50% battery (now {battery}%)")
        self.found = None
        self._command(f"flip {direction}", timeout=10)

    def hover(self, seconds: float, cancel: threading.Event | None = None):
        self._require_flying()
        deadline = time.perf_counter() + seconds * self.time_scale
        while time.perf_counter() < deadline:
            if cancel is not None and cancel.is_set():
                raise DroneError("Hover cancelled")
            time.sleep(min(0.1, max(0.0, deadline - time.perf_counter())))
        self._require_flying()

    def set_position_estimate(self, x: float, y: float):
        """Reset the dead-reckoned position (metres from takeoff); used for evaluation setup."""
        with self._state_lock:
            self._x, self._y = x, y
            self._motion = None

    def front_distance(self) -> float | None:
        """What the front sensor on the expansion module sees ahead, in metres; None for nothing within
        its range (FRONT_RANGE_M)."""
        reply = self._send("EXT tof?", timeout=2)
        words = reply.strip().lower().split()
        if len(words) != 2 or words[0] != "tof" or not words[1].isdigit():
            raise DroneError(f"The front sensor sent no distance ({reply.strip()!r})")
        seen = int(words[1]) / 1000
        return seen if seen <= FRONT_RANGE_M + 0.1 else None  # 8192 mm: nothing in range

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

    def _check_height_limits(self, up: float):
        """Refuse a climb that would end above the altitude limit, or a descent that would end near the
        ground, judged from fresh telemetry: the plan was checked before takeoff, but the real heights
        are only known in flight."""
        if up > 0 and self.max_height_m is not None:
            height = self.fresh_heights().highest
            if height + up > self.max_height_m + CEILING_MARGIN_M:
                raise DroneError(f"Climbing {up:.2f} m from {height:.2f} m would pass the "
                                 f"{self.max_height_m:g} m altitude limit")
        if up < 0 and self.min_height_m is not None:
            height = self.fresh_height()
            if round(height + up, 2) < round(self.min_height_m - FLOOR_MARGIN_M, 2):
                raise DroneError(f"Descending {-up:.2f} m from {height:.2f} m would end too near the ground "
                                 f"(the lowest height is {self.min_height_m:g} m)")

    def in_area(self, forward: float) -> bool:
        """Whether a move forward would end in the flight area itself, without the margin that a move may have."""
        try:
            self._check_radius(forward, 0.0, margin=0.0)
        except DroneError:
            return False
        return True

    def _check_radius(self, forward: float, right: float, margin: float = RADIUS_MARGIN_M):
        """Refuse a move that would end outside the flight area and further out than it began, by the
        position estimate and the heading now. The way back in is always open."""
        if self.max_radius_m is None or not (forward or right):
            return
        (x, y), yaw = self.position(), math.radians(self.yaw() or 0.0)
        far = math.hypot(x + forward * math.cos(yaw) - right * math.sin(yaw),
                         y + forward * math.sin(yaw) + right * math.cos(yaw))
        if far > self.max_radius_m + margin and far > math.hypot(x, y):
            raise DroneError(f"The move would end {far:.2f} m from takeoff, outside the {self.max_radius_m:g} m limit")

    def _run_motion(self, command: str, forward: float, right: float, *, timeout: float, expected: float):
        if forward or right:
            self.found = None  # it is in another direction from there
        yaw = math.radians(self.yaw() or 0.0)
        with self._state_lock:
            start = (self._x, self._y)
            end = (start[0] + forward * math.cos(yaw) - right * math.sin(yaw),
                   start[1] + forward * math.sin(yaw) + right * math.cos(yaw))
            self._motion = _Motion(start, end, time.perf_counter(), expected * self.time_scale)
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
                self._last_state_change = time.perf_counter()
                tof = _tof_cm(state)
                if tof is not None and tof > TOF_GROUND_CM:
                    self._tof_read_at = self._last_state_change
                if state.get("mid") in PAD_IDS:
                    self._pad_read_at = self._last_state_change
                if pad_fields(state) != self._pad_seen:
                    self._pad_seen, self._pad_seen_at = pad_fields(state), self._last_state_change
            return state

    def battery(self) -> int | None:
        value = self._state().get("bat")
        return int(value) if value is not None else None

    def heights(self, state: dict | None = None) -> Heights:
        """The height readings of the latest state packet, or of `state` (see Heights)."""
        state = self._state() if state is None else state
        flying = self._flying
        tof = _tof_cm(state)
        if tof is not None and tof <= TOF_GROUND_CM:
            # On the ground the ToF reads 10. In the air, that reading is a covered or failed sensor.
            tof_m = None if flying else 0.0
        else:
            tof_m = tof / 100 if tof is not None else None
        raw_h = state["h"] / 100 if state.get("h") is not None else None
        h = raw_h + (self._h_offset if flying else 0.0) if raw_h is not None else None
        return Heights(tof_m, h, raw_h)

    @property
    def h_offset(self) -> float:
        """How far `h` read below the ToF after the latest takeoff, in metres (see Heights)."""
        return self._h_offset

    def height(self) -> float | None:
        """Height above the surface under the drone, in metres (Heights.best)."""
        return self.heights().best

    @property
    def telemetry_fresh(self) -> bool:
        """Whether a state packet arrived recently. Older readings must not steer the drone."""
        self._state()
        return self._fresh()

    def _fresh(self) -> bool:
        """telemetry_fresh, for a caller that has just read the state."""
        return self._connected and time.perf_counter() - self._last_state_change < STALE_AFTER_S

    def require_fresh_telemetry(self, *, read: bool = True):
        """DroneError if the telemetry stopped, so nothing is flown from an old reading.
        `read=False` for a caller that has just read the state."""
        if not (self.telemetry_fresh if read else self._fresh()):
            raise DroneError(f"No telemetry from the drone in the last {STALE_AFTER_S:g} s, so it "
                             "does not move on old readings")

    @property
    def tof_recent(self) -> bool:
        """Whether a state packet in the last TOF_RECENT_S had a ToF reading: a missing reading now
        is likely a gap of a packet or two, worth waiting for."""
        return time.perf_counter() - self._tof_read_at < TOF_RECENT_S

    def fresh_heights(self, *, tof_wait_s: float = 0.0, cancel: threading.Event | None = None) -> Heights:
        """The height readings now, or DroneError if the telemetry stopped: never an old reading.

        With `tof_wait_s`, a packet without a ToF reading is followed by the next ones for up to that
        long (scaled like the simulator's time), until one has it (see TOF_GAP_S). `cancel` (a hold
        or a landing) ends the wait at once."""
        deadline = time.perf_counter() + tof_wait_s * self.time_scale
        while True:
            self.require_fresh_telemetry()
            heights = self.heights()
            left = deadline - time.perf_counter()
            if heights.tof is not None or left <= 0 or (cancel is not None and cancel.is_set()):
                break
            pause = min(left, TOF_POLL_S * self.time_scale)
            if cancel is not None:
                cancel.wait(pause)
            else:
                time.sleep(pause)
        if heights.best is None:
            raise DroneError("No height telemetry from the drone")
        return heights

    def fresh_height(self) -> float:
        """The height now, or DroneError if the telemetry stopped: never an old reading."""
        return self.fresh_heights().best

    @property
    def pad_recent(self) -> bool:
        """Whether a state packet in the last TOF_RECENT_S had a mission pad in view."""
        return time.perf_counter() - self._pad_read_at < TOF_RECENT_S

    def pad_in_view(self) -> int | None:
        """The mission pad under the drone now, for display: its number, 0 when none is seen, or None
        without a reading: no fresh telemetry, detection off, or the drone standing on the floor, where
        the TT is too low to see even the pad under it (every takeoff on December 21, 2026)."""
        state = self._state()
        pad = state.get("mid", -2)
        if pad == -2 or not self._fresh():
            return None
        if pad in PAD_IDS and (self.kind == "sim" or time.perf_counter() - self._pad_seen_at < PAD_SHOWN_S):
            return pad  # the simulator does not repeat old readings
        standing = not self._flying and (tof := _tof_cm(state)) is not None and tof <= TOF_GROUND_CM
        return None if standing else 0

    @property
    def pads_problem(self) -> str | None:
        """Why mission pads do not measure this flight's moves, or None while they do."""
        return self._pads.problem

    @property
    def pad_miss(self) -> str:
        """Why the latest pad_fix gave no fix (NO_PAD when simply none was in view)."""
        return self._pad_miss

    def pad_heading(self) -> float | None:
        """The heading on the pads now, from the drone's yaw (see PadTracker); None before the
        flight's first pad reading."""
        yaw = self.yaw()
        return None if yaw is None else self._pads.heading(yaw)

    @property
    def pads_doubtful(self) -> bool:
        """Whether this flight's heading on the pads is only approximate, so not for corrections."""
        return self._pads.doubtful

    def pad_fix(self, *, wait_s: float = 0.0, cancel: threading.Event | None = None) -> PadFix | None:
        """Where the drone is over a mission pad now: the median of up to PAD_SAMPLES readings in a
        row of one pad, from state packets that arrive after the call (one already in hand may be
        from before the last move ended), gathered for up to `wait_s` (scaled like the simulator's
        time); the readings so far when that runs out. A reading is a change in the pad fields: the
        TT repeats its last pad reading between detections, and for seconds after losing the pad,
        so a repeat is no new reading. A packet without a pad starts the count again. None without
        pads this flight, without a pad in view, when `cancel` is set (a hold or a landing), or for
        a reading PadTracker does not trust: `pad_miss` says why."""
        if not self._pads_on or self._pads.problem is not None:
            self._pad_miss = self._pads.problem or NO_PAD
            return None
        deadline = time.perf_counter() + wait_s * self.time_scale
        fixes: list[PadFix] = []
        with self._state_lock:
            last = pad_fields(self._state())
            seen = self._last_state_change
        while True:
            left = deadline - time.perf_counter()
            if len(fixes) >= PAD_SAMPLES or left <= 0 or (cancel is not None and cancel.is_set()):
                break
            pause = min(left, TOF_POLL_S * self.time_scale)
            if cancel is not None:
                cancel.wait(pause)
            else:
                time.sleep(pause)
            with self._state_lock:
                state, stamp = self._state(), self._last_state_change
            self.require_fresh_telemetry(read=False)
            if stamp != seen and pad_fields(state) != last:  # a new packet, with a new pad reading
                seen, last = stamp, pad_fields(state)
                fix = parse_fix(state, self._yaw_of(state))
                if fix is None or (fixes and fix.pad != fixes[-1].pad):
                    fixes = []  # out of view, or over another pad now: only readings in a row count
                if fix is not None:
                    fixes.append(fix)
        if cancel is not None and cancel.is_set():
            self._pad_miss = "stopped by the operator"
            return None
        if not fixes:
            self._pad_miss = NO_PAD
            return None
        known = self._pads.sign
        fix = self._pads.anchor(combine(fixes))
        if fix is None:
            self._pad_miss = self._pads.problem or self._pads.skipped or NO_PAD
            if self._pads.problem is not None:
                self.notices.append(f"Mission pads do not measure moves this flight: {self._pads.problem}.")
        elif known is None and self._pads.sign is not None:
            self.notices.append(f"Mission pads: {self._pads.learned}, as the first turn over a pad showed.")
        return fix

    @property
    def yaw_reference(self) -> float | None:
        """The raw yaw reading at takeoff: the takeoff heading in the drone's own frame."""
        return self._yaw_ref

    def yaw(self) -> float | None:
        """Heading in degrees clockwise from the takeoff heading, -180..180."""
        return self._yaw_of(self._state())

    def _yaw_of(self, state: dict) -> float | None:
        value = state.get("yaw")
        if value is None or self._yaw_ref is None:
            return None
        return (float(value) - self._yaw_ref + 180) % 360 - 180

    def _interpolated(self, motion: _Motion | None) -> tuple[float, float]:
        if motion is None:
            return self._x, self._y
        f = min(1.0, (time.perf_counter() - motion.t0) / max(motion.duration, 0.01))
        f = f * f * (3 - 2 * f)  # the drone accelerates and brakes
        return (motion.start[0] + (motion.end[0] - motion.start[0]) * f,
                motion.start[1] + (motion.end[1] - motion.start[1]) * f)

    def position(self) -> tuple[float, float]:
        with self._state_lock:
            return self._interpolated(self._motion)

    def reading(self, fields: tuple[str, ...] = STATE_FIELDS) -> dict:
        """The drone's latest state packet, for display: its `fields` (the ones the UI shows by
        default). It sends no command, so it is safe to call in flight. Without a recent packet
        the fields are left out rather than shown stale."""
        state = self._state()
        fresh = self._fresh()
        return {"source": self.kind, "fresh": fresh,
                "state": {key: state[key] for key in fields if key in state} if fresh else {}}

    def telemetry(self) -> dict:
        state = self._state()
        fresh = self._fresh()
        x, y = self.position()
        z = self.heights(state).best or 0.0
        if self._flying and (not self.trail or math.dist(self.trail[-1], (x, y, z)) > 0.03):
            self.trail.append((x, y, z))
        speed = math.sqrt(sum(float(state.get(k, 0)) ** 2 for k in ("vgx", "vgy", "vgz"))) / 10
        if self._motion is not None:
            speed = max(speed, self.speed_cm_s / 100)
        return {
            "connected": self._connected, "fresh": fresh, "flying": self._flying,
            "x": x, "y": y, "z": z, "yaw": self.yaw(),
            "roll": float(state.get("roll", 0)), "pitch": float(state.get("pitch", 0)),
            "battery": state.get("bat"), "tof_m": tof / 100 if (tof := _tof_cm(state)) is not None else None,
            "temperature_c": (state.get("templ", 0) + state.get("temph", 0)) / 2 if state else None,
            "flight_time_s": state.get("time"), "speed": speed, "expansion": self.expansion,
        }

    # ---- background ----------------------------------------------------------
    def _keepalive_loop(self):
        while not self._stop.wait(min(0.5, self.keepalive_s / 2)):
            if not self._flying or self._lock.locked():
                self._down_since = None
                continue
            if self.kind == "tt" and self._landed_itself():
                self._landed("The drone landed by itself. It is on the ground.")
                continue
            if time.perf_counter() - self._last_command < self.keepalive_s:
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
                    self._last_command = time.perf_counter()
            except Exception as exc:
                self.notices.append(f"Keepalive failed: {exc}")
