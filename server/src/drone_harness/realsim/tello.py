"""A simulated RoboMaster TT that behaves as our real one did.

`RealTello` speaks djitellopy's surface the way the driver uses it on the real drone (`kind="tt"`): replies
arrive in the shared `responses` list (so a late or stray reply is popped by whoever waits next, and `stop`'s
"ok" ends the wait of the command it interrupts), state packets come ten times a second as a new dict each,
and failures read in djitellopy's words. So the driver's real-drone code runs on it unchanged: the takeoff
resend, the lost-reply checks, the landed-itself check, the pad readings it repeats.

How it moves comes from `tt_profile.json`, fitted to the real flight logs (fit.py): the 1.1 s before a
takeoff lifts off and the 4-9 s before its "ok", the climb overshoot, turns at 60 °/s that stop about 3°
short, moves at about 28 cm/s that fly 0.94× the distance and end a few centimetres to the right, a hover
that wobbles about 6 cm, `h` reading 0.1-0.6 m under the ToF, the battery losing about 0.5 % a second, and
how often each kind of command lost its reply or never arrived. Each draw comes from the measured samples,
so the spread is the real one, not just the average. `failures` scales the link losses (0 for none,
2 for twice the measured rates).

Positions are centimetres, x forward at the power-on heading, y right, z up; headings clockwise.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import math
import random
import threading
import time

from drone_harness.drone.pads import LAYOUT, PAD_SIZE_M
from drone_harness.drone.simulator import PAD_YAW_SIGN
from drone_harness.realsim.fit import PROFILE_FILE, _threshold_time, load_profile
from drone_harness.realsim.scenes import Scene, rate_scale

POOL_BELOW = 20          # a command kind seen fewer times than this uses the rate of all flight commands
MOTION = {"takeoff": "takeoff", "land": "land", "forward": "move", "back": "move", "left": "move",
          "right": "move", "go": "move", "up": "climb", "down": "climb", "cw": "turn", "ccw": "turn",
          "flip": "move"}
INSTANT_OK = {"command", "mon", "moff", "streamon", "streamoff", "downvision", "setfps", "setresolution",
              "setbitrate", "keepalive", "motoron", "motoroff"}


class TelloException(Exception):
    """djitellopy's exception, with its words."""


def _wrap(deg: float) -> int:
    return int(round((deg + 180) % 360 - 180))


class Draw:
    """Draws from a measured distribution: one of its samples, plus a little jitter (a kernel density
    estimate), kept within the measured range widened by a tenth."""

    def __init__(self, rng: random.Random):
        self.rng = rng

    def __call__(self, d: dict, default: float) -> float:
        samples = d.get("samples") or []
        if not samples:
            return default
        value = self.rng.choice(samples)
        if len(samples) > 1:
            width = 0.5 * d.get("sd", 0.0) * len(samples) ** -0.2
            value += self.rng.gauss(0, width)
            span = (d["max"] - d["min"]) * 0.1
            value = min(d["max"] + span, max(d["min"] - span, value))
        return value


@dataclass
class _Task:
    """A command the drone is carrying out: nominal motion from (start) by `delta`, along a speed profile."""
    kind: str                          # takeoff, land, move, climb, turn, flip, autoland
    command: str
    t0: float                          # sim time it was received
    reply: bool                        # whether its reply reaches the ground station
    start_s: float = 0.0               # delay before it moves
    duration_s: float = 0.0            # motion time after the delay
    reply_s: float = 0.0               # when (after t0) the reply is sent
    start: tuple = (0.0, 0.0, 0.0, 0.0)  # nominal x, y, z, yaw at the start
    delta: tuple = (0.0, 0.0, 0.0, 0.0)  # nominal change when done
    cruise: float = 1.0
    accel: float = 1.0
    length: float = 0.0                # profile length (cm or degrees)
    extra: dict = field(default_factory=dict)
    done: bool = False


def _progress(t: float, length: float, cruise: float, accel: float) -> float:
    """Fraction of a trapezoid speed profile covered after t seconds (0..1)."""
    if length <= 0:
        return 1.0
    peak = min(cruise, math.sqrt(accel * length))
    ramp_t = peak / accel
    ramp_d = peak * ramp_t / 2
    cruise_t = max(0.0, (length - 2 * ramp_d) / peak)
    if t <= 0:
        return 0.0
    if t < ramp_t:
        d = accel * t * t / 2
    elif t < ramp_t + cruise_t:
        d = ramp_d + peak * (t - ramp_t)
    elif t < 2 * ramp_t + cruise_t:
        left = 2 * ramp_t + cruise_t - t
        d = length - accel * left * left / 2
    else:
        d = length
    return min(1.0, d / length)


def _sd(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def _profile_time(length: float, cruise: float, accel: float) -> float:
    if length <= 0:
        return 0.0
    peak = min(cruise, math.sqrt(accel * length))
    return length / peak + peak / accel


class RealTello:
    """The real TT as the logs show it, with the djitellopy calls TelloDriver makes."""

    DT = 0.02                 # physics step, simulated seconds
    # State packets leave the TT every 0.1 s and arrive up to PACKET_JITTER_S late; PACKET_DROP of them never
    # do. In the steady part of real turns, 21% of 0.1 s log rows saw no new packet and 19% of the others saw
    # two (a heading step of 12° at 60 °/s): this jitter and loss give about that.
    PACKET_S = 0.1
    PACKET_JITTER_S = 0.07
    PACKET_DROP = 0.06
    AUTO_LAND_S = 15.0        # the SDK lands after 15 s without a command
    LOW_BATTERY = 10          # below this a takeoff is refused and a flying TT lands itself
    PAD_GO_MISS_CM = 4.0      # a pad `go` ends this close (one sd per axis); the logs show 1-9 cm after one
    TIME_BTW_COMMANDS = 0.1   # djitellopy's
    TAKEOFF_ACCEL = 600.0     # cm/s²: the ToF goes 10, 18, 27 cm in three packets as it lifts off
    LAND_ACCEL = 150.0        # cm/s²: vgz goes -1, -1, -2, -3, -5 dm/s as a landing starts

    def __init__(self, profile: dict | None = None, *, seed: int | None = None, time_scale: float = 1.0,
                 failures: float = 1.0, battery: float | None = None, host: str = "realsim",
                 scene: Scene | None = None):
        self.profile = profile if profile is not None else load_profile(PROFILE_FILE)
        self.scene = scene or Scene()
        self.time_scale = max(1e-3, time_scale)
        self.failures = max(0.0, failures)
        link = self.profile.get("link") or {}
        days = {day: d["p"] for day, d in (link.get("lost_by_day") or {}).items()}
        # `failures` and the scene's link choice scale the lost commands and replies and the bad spells.
        self._link_scale = self.failures * rate_scale(self.scene.link, days, link.get("lost_p", 0.0))
        self.address = (host, 8889)
        self.retry_count = 1
        self.last_received_command_timestamp = time.time()
        self.is_flying = False
        self.stream_on = False
        self.log: list[tuple[float, str]] = []     # (sim time, what happened), for reports and tests
        self._lock = threading.RLock()
        self._rng = random.Random(seed)                                    # motion
        # Streams of their own (not seed + 1: that is the next flight's motion stream).
        self._link_rng = random.Random(None if seed is None else f"{seed}-link")  # lost commands and replies
        self._pad_rng = random.Random(None if seed is None else f"{seed}-pads")   # pad readings
        self._net_rng = random.Random(None if seed is None else f"{seed}-net")    # packet timing, bad spells
        self._draw = Draw(self._rng)
        self._responses: list[bytes] = []
        self._own = {"responses": self._responses, "state": {}}
        self._wall0 = time.perf_counter()
        self._t = 0.0
        # Nominal pose (where the TT means to be) and the wobble around it; true pose = nominal + wobble.
        self._nom = [0.0, 0.0, 0.0, 0.0]
        self._wob = [0.0, 0.0, 0.0, 0.0]
        self._drift = [0.0, 0.0]                  # slow wander the TT can't sense (hover drift_cm2_s)
        self._vel = (0.0, 0.0, 0.0)               # nominal world velocity, cm/s
        self._acc = (0.0, 0.0)                    # nominal body acceleration (forward, right), cm/s²
        self._task: _Task | None = None
        self._motors = False
        self._airborne = False
        self._took_off = False                    # since power-on: `h` reads 0 before the first takeoff
        self._motor_s = 0.0
        self._last_command_t = 0.0
        self._in_sdk = False
        self._speed = 100.0
        self._pad_detection = False
        self._pads: dict[int, tuple[float, float, float]] = {}
        self._pad_reading: dict | None = None
        self._pad_new_t = -math.inf
        self._pad_next_t = 0.0
        self._pad_hold = 5.0
        self._pad_stall_until = -math.inf
        self._packet: dict = {}
        self._next_packet = 0.0
        self._in_flight: list[tuple[float, float, dict]] = []   # (arrival, sent, packet) on their way
        self._packet_sent = -math.inf                           # when the packet shown now was sent
        self._spell_until = -math.inf                           # a bad spell of the link lasts until then
        self._blackout_until = -math.inf                        # no state packets get through until then
        p = self.profile
        pads = p["pads"]
        stall_days = pads.get("stall_by_day") or {}
        stall_choice = self.scene.pad_stalls
        if self.scene.video is not None and stall_days and stall_choice == "measured":
            # A stand-in: the worst measured day for video on, the best for off (see scenes.py).
            pick = max if self.scene.video else min
            stall_choice = pick(stall_days, key=stall_days.get)
        self._stall_p = pads.get("stall_p", 0.0) * rate_scale(stall_choice, stall_days, pads.get("stall_p", 0.0))
        self._floor = [(b["x"] * 100, b["y"] * 100, b.get("w", 0.5) * 100, b.get("d", 0.5) * 100, b["h"] * 100)
                       for b in self.scene.floor]
        self._low_voltage = self.scene.low_voltage_pct if self.scene.low_voltage_pct is not None else self.LOW_BATTERY
        if self.scene.battery is not None and battery is None:
            battery = self.scene.battery
        self._yaw0 = self._rng.uniform(-180, 180)        # the heading it reports at power-on is arbitrary
        self._baro0 = round(self._rng.uniform(-100, 60), 2)
        self._charge = battery if battery is not None else self._draw(p["battery"]["start_pct"], 90.0)
        self._drain = max(0.05, self._draw(p["battery"]["drain_pct_s"], 0.45))
        self._temp0 = self._draw(p["sensors"]["temph_start"], 60.0)
        self._temp_rise = max(0.0, self._draw(p["sensors"]["temph_rise_per_s"], 0.15))
        self._h_offset = 0.0
        # This flight's height wander: its own spread and memory, drawn from the measured hovers (they range
        # 0.5-2.7 cm). A 5 s hover shows about 0.87 of the full spread, so the full one is a little wider.
        hover = p["hover"]
        self._height_sd = max(0.2, self._draw(hover["height_sd_cm"], 1.0)) * 1.15
        self._height_tau = max(0.2, self._draw(hover["height_tau_s"], 0.6))
        self._emit_packet()
        self._deliver(force=True)
        self.video = None
        if self.scene.room is not None:
            from drone_harness.realsim.room import RoomVideo
            self.video = RoomVideo(self.scene.room, self.truth, seed=seed)

    # ---- djitellopy surface -----------------------------------------------------------------------
    def connect(self, wait_for_state: bool = True):
        self.send_control_command("command")
        if wait_for_state:
            deadline = time.perf_counter() + 1.0
            while not self.get_current_state() and time.perf_counter() < deadline:
                time.sleep(0.05)

    def end(self):
        if self.video is not None:  # the driver lands before it ends; there are no other sockets to close
            self.video.stop()

    def get_own_udp_object(self) -> dict:
        return self._own

    def get_udp_video_address(self) -> str:
        if self.video is not None:
            return self.video.address
        return "udp://@0.0.0.0:11111"   # no video comes: this scene has no room to see

    def send_command_with_return(self, command: str, timeout: int = 7) -> str:
        if not isinstance(command, str) or not isinstance(timeout, int):
            raise TypeError("Unexpected argument types (djitellopy wants a str command and an int timeout)")
        sent = time.perf_counter()
        self._receive(command)
        while True:
            with self._lock:
                self._advance()
                if self._responses:
                    self.last_received_command_timestamp = time.time()
                    return self._responses.pop(0).decode("utf-8", errors="replace").rstrip("\r\n")
            if time.perf_counter() - sent > timeout * self.time_scale:
                return f"Aborting command '{command}'. Did not receive a response after {timeout} seconds"
            time.sleep(min(0.01, self.time_scale * 0.1))

    def send_control_command(self, command: str, timeout: int = 7) -> bool:
        response = "max retries exceeded"
        for _ in range(self.retry_count):
            response = self.send_command_with_return(command, timeout=timeout)
            if "ok" in response.lower():
                return True
        raise TelloException(f"Command '{command}' was unsuccessful for {1 + self.retry_count} tries. "
                             f"Latest response:\t'{response}'")

    def send_read_command(self, command: str) -> str:
        response = self.send_command_with_return(command)
        if "error" in response.lower() or "Aborting" in response:
            raise TelloException(f"Command '{command}' was unsuccessful. Latest response:\t'{response}'")
        return response

    def send_command_without_return(self, command: str):
        self._receive(command)

    def emergency(self):
        self.send_command_without_return("emergency")

    def get_current_state(self) -> dict:
        with self._lock:
            self._advance()
            return self._packet

    def get_yaw(self) -> int:
        return self.get_current_state()["yaw"]

    def get_height(self) -> int:
        return self.get_current_state()["h"]

    def get_battery(self) -> int:
        return self.get_current_state()["bat"]

    def get_distance_tof(self) -> int:
        return self.get_current_state()["tof"]

    def get_flight_time(self) -> int:
        return self.get_current_state()["time"]

    @contextmanager
    def real_time(self):
        yield  # the simulated clock always runs with the wall clock (scaled)

    # ---- scenario and ground truth -----------------------------------------------------------------
    def lay_pads(self, spacing_m: float | None, *, turned: dict[int, float] | None = None):
        """Mission pads 1-4 as drone/pads.py lays them, `spacing_m` between centres, pad 1 at the power-on
        point with its rocket along the power-on heading (as SimTello.lay_pads)."""
        turned = {**self.scene.pads_turned, **(turned or {})}
        # The scene says how the pads really lie, whatever Settings was told.
        if self.scene.pad_gap_m is not None and (spacing_m is not None or self.scene.pads):
            spacing_m = self.scene.pad_gap_m + PAD_SIZE_M
        elif spacing_m is None and self.scene.pads:
            spacing_m = 0.5 + PAD_SIZE_M
        if self.scene.pads is False:
            spacing_m = None
        with self._lock:
            self._pads = {} if spacing_m is None else {
                pad: (mx * spacing_m * 100, -my * spacing_m * 100, turned.get(pad, 0.0))
                for pad, (mx, my) in LAYOUT.items() if pad not in self.scene.pads_missing}

    def truth(self) -> dict:
        """Where the drone really is, metres and degrees, whatever it reports."""
        with self._lock:
            self._advance()
            x, y, z, yaw = self._true_pose()
            return {"x": x / 100, "y": y / 100, "z": z / 100, "yaw": yaw, "flying": self._airborne,
                    "motors": self._motors, "battery": self._charge, "t": self._t}

    @property
    def sim_time(self) -> float:
        return self._t

    # ---- the link ---------------------------------------------------------------------------------
    def _rate(self, kind: str, what: str) -> float:
        p = self.profile
        section = {"takeoff": "takeoff", "land": "land", "move": "move", "climb": "climb", "turn": "turn",
                   "pad_go": "pad_go"}.get(kind)
        if section is None:
            return 0.0
        own = p[section].get(what, {"n": 0})
        if own.get("n", 0) >= POOL_BELOW:
            base = own["p"]
        else:
            # Too few of this kind: all flight commands together.
            k = sum(p[s][what]["k"] for s in ("move", "climb", "turn", "pad_go"))
            n = sum(p[s][what]["n"] for s in ("move", "climb", "turn", "pad_go"))
            base = (k + 0.5) / (n + 1) if n else 0.0
        return base * self._link_scale * self._spell_factor()

    def _spell_factor(self) -> float:
        """How much likelier a loss is now than on average: `loss_ratio_bad` times likelier in a bad spell than
        outside one, scaled so the average over a flight stays the measured rate."""
        link = self.profile.get("link") or {}
        ratio = link.get("loss_ratio_bad", 1.0)
        share = min(0.5, link.get("spell_per_s", 0.0) * (link.get("spells_s", {}).get("mean", 0.0) + 1.0))
        good = 1.0 / (1.0 + share * (ratio - 1.0))
        return good * ratio if self._t < self._spell_until else good

    def _note(self, text: str):
        self.log.append((round(self._t, 2), text))

    def _reply(self, text: str):
        self._responses.append(text.encode())

    def _receive(self, command: str):
        """A command datagram arrives at the drone (or does not)."""
        with self._lock:
            self._advance()
            command = command.strip()
            words = command.split()
            name = words[0].lower() if words else ""
            kind = MOTION.get(name)
            if name == "go" and len(words) == 6:
                kind = "pad_go"
            if kind and self._motors and kind != "takeoff" or kind == "takeoff":
                if self._link_rng.random() < self._rate(kind, "lost_command"):
                    self._note(f"lost command: {command}")
                    return
            self._note(f"got: {command}")
            if name not in ("battery?", "time?", "height?", "speed?", "wifi?", "sdk?", "sn?", "ext", "rc") \
                    and not name.endswith("?"):
                self._last_command_t = self._t
            if name == "rc":
                self._last_command_t = self._t
                return  # stick input, no reply; only zero sticks are flown (hover on)
            reply = self._handle(name, words, command, kind)
            if reply is not None:
                self._reply(reply)

    def _handle(self, name: str, words: list[str], command: str, kind: str | None) -> str | None:
        """Carry out one command. Returns the reply sent at once, or None when it comes later (or never)."""
        if name == "command":
            self._in_sdk = True
            return "ok"
        if not self._in_sdk:
            return None   # a TT outside SDK mode ignores SDK commands
        if name == "emergency":
            self._task = None
            self._motors = self._airborne = self.is_flying = False
            self._nom[2] = 0.0
            self._wob = [0.0, 0.0, 0.0, 0.0]
            self._vel = (0.0, 0.0, 0.0)
            self._note("emergency: motors off")
            return "ok"
        if name == "stop":
            if self._task is not None and self._task.kind not in ("takeoff", "land", "autoland"):
                self._freeze()
                self._note(f"stopped: {self._task.command}")
                self._task = None
            return "ok"   # the stopped command never replies: this "ok" ends its wait
        if name in INSTANT_OK:
            if name == "mon":
                self._pad_detection = True
            elif name == "moff":
                self._pad_detection = False
            elif name in ("streamon", "streamoff") and self.video is not None:
                self.video.start() if name == "streamon" else self.video.stop()
            return "ok"
        if name.endswith("?") and name != "ext":
            state = self._packet
            return {"battery?": str(state["bat"]), "time?": f"{state['time']}s", "height?": f"{state['h'] // 10}dm",
                    "speed?": f"{self._speed:.1f}", "wifi?": "90", "sdk?": "30", "sn?": "0TQZREALSIM"}.get(name, "ok")
        if name == "ext":
            what = words[1].lower() if len(words) > 1 else ""
            if what == "version?":
                return "ESP32V0.0.1-realsim"
            if what == "tof?":
                return "tof 8192"
            return f"{what} ok"
        if name == "speed":
            value = self._number(words, 1)
            if value is None or not 10 <= value <= 100:
                return "error"
            self._speed = value
            return "ok"
        if name == "mdirection":
            return "ok" if self._pad_detection else "error"
        if kind is None:
            return "error"
        if self._task is not None:
            return "error" if self._task.kind == "autoland" else "error Not joystick"
        reply_ok = self._link_rng.random() >= self._rate(kind, "lost_reply")
        if name == "takeoff":
            if self._motors:
                return "error"
            if self._charge < self._low_voltage:
                return "error Low voltage"
            return self._start_takeoff(command, reply_ok)
        if not self._motors:
            return "error Motor stop"
        if self._charge < self._low_voltage:
            self._start_land(command, reply=False, auto=True)
            return "error Low voltage land"
        if name == "land":
            return self._start_land(command, reply_ok)
        if name in ("cw", "ccw"):
            return self._start_turn(command, words, reply_ok)
        if name in ("up", "down"):
            return self._start_climb(command, words, reply_ok)
        if name in ("forward", "back", "left", "right"):
            return self._start_move(command, words, reply_ok)
        if name == "go":
            return self._start_pad_go(command, words, reply_ok) if len(words) == 6 \
                else self._start_go(command, words, reply_ok)
        if name == "flip":
            if self._charge < 50:
                return "error Low battery"
            return self._begin(_Task("flip", command, self._t, reply_ok, duration_s=1.2, reply_s=1.6))
        return "error"

    # ---- starting commands ------------------------------------------------------------------------
    def _begin(self, task: _Task) -> None:
        task.start = tuple(self._nom)
        self._task = task
        return None

    def _start_takeoff(self, command: str, reply_ok: bool):
        t = self.profile["takeoff"]
        spinup = max(0.5, self._draw(t["spinup_s"], 1.1))
        climb = max(30.0, self._draw(t["climb_cm_s"], 70.0))
        peak = max(60.0, self._draw(t["peak_cm"], 88.0))
        hover = max(50.0, min(peak, self._draw(t["hover_cm"], 78.0)))
        rise = _profile_time(peak, climb, self.TAKEOFF_ACCEL)
        reply = max(spinup + rise + 1.0, self._draw(t["reply_s"], 7.2))
        off = self._draw(t["offcentre_m"], 0.06) * 100
        angle = self._rng.uniform(0, 2 * math.pi)
        self._motors = True
        self._took_off = True
        self._h_offset = self._draw(self.profile["sensors"]["h_offset_cm"], 24.0)
        # The logs time a liftoff when the ToF passes 20 cm: the climb starts that much earlier.
        spinup = max(0.3, spinup - _profile_time(20.0, climb, self.TAKEOFF_ACCEL))
        task = _Task("takeoff", command, self._t, reply_ok, start_s=spinup, duration_s=rise, reply_s=reply,
                     extra={"peak": peak, "hover": hover, "climb": climb,
                            "drift": (off * math.cos(angle), off * math.sin(angle))})
        self._note(f"takeoff: lifts off in {spinup:.1f} s, peaks {peak:.0f} cm, hovers {hover:.0f} cm, "
                   f"{'replies' if reply_ok else 'reply lost'} at {reply:.1f} s")
        return self._begin(task)

    def _start_land(self, command: str, reply: bool, auto: bool = False):
        l = self.profile["land"]
        rate = max(20.0, self._draw(l["descent_cm_s"], 45.0))
        # The logs time a landing's start when the ToF has dropped 4 cm: it starts moving that much earlier.
        start = max(0.2, self._draw(l["start_s"], 0.9) - _profile_time(4.0, rate, self.LAND_ACCEL))
        x, y, _, _ = self._true_pose()
        height = max(0.0, self._nom[2] - self._floor_cm(x, y))
        after = max(0.1, self._draw(l["reply_after_s"], 1.3))
        motion = _profile_time(height, rate, self.LAND_ACCEL)
        task = _Task("autoland" if auto else "land", command, self._t, reply, start_s=start,
                     duration_s=motion, reply_s=start + motion + after,
                     delta=(0.0, 0.0, -height, 0.0), length=height, cruise=rate, accel=self.LAND_ACCEL)
        if auto:
            self._note(f"lands itself ({command})")
        return self._begin(task)

    def _start_turn(self, command: str, words: list[str], reply_ok: bool):
        degrees = self._number(words, 1)
        if degrees is None or not 1 <= degrees <= 360:
            return "error"
        tu = self.profile["turn"]
        short = self._draw(tu["undershoot_deg"], 3.0) if degrees >= 10 else 0.0
        actual = max(0.0, degrees - short) * (1 if words[0].lower() == "cw" else -1)
        length = abs(actual)
        cruise, accel = tu["cruise_deg_s"], tu["accel_deg_s2"]
        start = max(0.0, self._draw(tu["start_s"], 0.2))
        motion = _profile_time(length, cruise, accel)
        reply = start + motion + tu.get("creep_s", 0.3) + max(0.0, self._draw(tu["reply_after_s"], 0.05))
        return self._begin(_Task("turn", command, self._t, reply_ok, start_s=start, duration_s=motion,
                                 reply_s=reply, delta=(0.0, 0.0, 0.0, actual), length=length,
                                 cruise=cruise, accel=accel))

    def _move_error(self, length_m: float, axis: str) -> tuple[float, float, float]:
        """(along-track ratio, forward error cm, right error cm) from the measured moves along the same axis
        (forward/back "x", sideways "y") nearest in length: forward moves drift right, sideways ones do not."""
        errors = self.profile["move"]["errors"]
        if not errors:
            return 1.0, 0.0, 0.0
        errors = [e for e in errors if len(e) < 5 or e[4] == axis] or errors
        near = sorted(errors, key=lambda e: abs(e[0] - length_m))
        pool = [e for e in near if abs(e[0] - length_m) <= 0.25] or near[:5]
        pads = [e for e in pool if e[2] is not None]
        # A pad-measured error already holds the pad fixes' own scatter (the hover wobble at both ends and
        # the reading noise); the simulator adds its own on top. So pad-measured draws are pulled toward
        # their mean just enough that the spread measured again comes out as the real one. Tape measurements
        # (stage D) are judged here by the ground truth, so they are drawn as they are.
        noise = self.profile["move"].get("pad_fix_noise_cm", 0.0)
        pick = self._rng.choice(pool)
        ratio = pick[1]
        if pick[2] is not None:
            ratio = self._shrunk(ratio, [e[1] for e in pads], noise / max(1.0, length_m * 100))
        ratio += self._rng.gauss(0, 0.01)
        sideways = pads or [e for e in near if e[2] is not None]
        fwd, right = (sideways and self._rng.choice(sideways)[2:4]) or (0.0, 0.0)
        if sideways:
            fwd = self._shrunk(fwd, [e[2] for e in sideways], noise / 100)
            right = self._shrunk(right, [e[3] for e in sideways], noise / 100)
        return ratio, fwd * 100 + self._rng.gauss(0, 0.5), right * 100 + self._rng.gauss(0, 0.5)

    @staticmethod
    def _shrunk(value: float, pool: list[float], noise: float) -> float:
        """`value` pulled toward the pool's mean so the pool's spread less `noise` (both sd) is what is left."""
        if len(pool) < 3:
            return value
        mean, sd = sum(pool) / len(pool), _sd(pool)
        keep = math.sqrt(max(0.0, 1 - (noise / sd) ** 2)) if sd > 0 else 0.0
        return mean + (value - mean) * keep

    def _start_travel(self, command: str, body: tuple[float, float, float], speed: float, reply_ok: bool):
        """Fly `body` cm (forward, right, up) at `speed`: as the TT believes, with the real error applied."""
        mv = self.profile["move"]
        horizontal = math.hypot(body[0], body[1])
        if horizontal:
            ratio, err_f, err_r = self._move_error(horizontal / 100, "x" if abs(body[0]) >= abs(body[1]) else "y")
            ux, uy = body[0] / horizontal, body[1] / horizontal
            f = ratio * body[0] + err_f
            r = ratio * body[1] + err_r
        else:
            f = r = 0.0
            ux = uy = 0.0
        up = body[2]
        heading = math.radians(self._nom[3])
        dx = f * math.cos(heading) - r * math.sin(heading)
        dy = f * math.sin(heading) + r * math.cos(heading)
        seen = (body[0] * math.cos(heading) - body[1] * math.sin(heading),
                body[0] * math.sin(heading) + body[1] * math.cos(heading))
        length = math.hypot(horizontal, up)
        cruise = min(speed, self._cruise(horizontal, speed)) if horizontal else self._climb_speed(up)
        if horizontal and up:
            cruise = min(cruise, self._climb_speed(up) * length / abs(up))
        accel = self._group(speed)["accel_cm_s2"] if horizontal else mv["accel_cm_s2"]
        start = max(0.1, self._draw(mv["start_s"], 0.6))
        motion = _profile_time(length, cruise, accel)
        reply = start + motion + max(0.1, self._draw(mv["reply_after_s"], 0.35))
        return self._begin(_Task("move", command, self._t, reply_ok, start_s=start, duration_s=motion,
                                 reply_s=reply, delta=(dx, dy, up, 0.0), length=length, cruise=cruise,
                                 accel=accel, extra={"body": (ux, uy), "seen": seen}))

    def _group(self, speed: float) -> dict:
        """The move timing of the speed group `speed` belongs to: "30" (Settings on December 22 and 25) or
        "fast" (40 cm/s and up: the default of 50 until December 21). Without groups, the pooled fit."""
        groups = self.profile["move"].get("groups") or {}
        group = groups.get("fast" if speed >= 40 else "30") or groups.get("30") or groups.get("fast")
        return group or self.profile["move"]

    def _cruise(self, length: float = 0.0, speed: float = 100.0) -> float:
        """This move's cruise speed. Where moves of about this length were flown at this speed setting, one of
        their measured times in motion is drawn and the cruise speed that flies it worked out, so the spread is
        the real one (1 m at 30 cm/s took 4.1-5.8 s on December 25, 0.7 m 2.2-3.3 s). Elsewhere, the group's
        fitted cruise speed, varied by about ±15% between moves."""
        group = self._group(speed)
        times = group.get("motion_s") or {}
        near = [(abs(float(k) * 100 - length), k) for k in times if length > 0]
        near = [k for gap, k in sorted(near) if gap <= max(10.0, 0.2 * length)]
        if near and len(times[near[0]]) >= 3:
            samples = times[near[0]]
            spread = {"samples": samples, "sd": _sd(samples), "min": min(samples), "max": max(samples)}
            target = max(0.2, self._draw(spread, 0.0))
            accel = group["accel_cm_s2"]
            low, high = 5.0, 120.0
            for _ in range(30):   # the cruise whose time above 10 cm/s (what the logs time) is `target`
                mid = (low + high) / 2
                if _threshold_time(length, mid, accel, 10.0) > target:
                    low = mid
                else:
                    high = mid
            return (low + high) / 2
        return group["cruise_cm_s"] * max(0.6, self._rng.gauss(1.0, group.get("cruise_cv", 0.1)))

    def _climb_speed(self, up: float) -> float:
        c = self.profile["climb"]
        return max(8.0, self._draw(c["up_cm_s"] if up > 0 else c["down_cm_s"], 15.0 if up > 0 else 38.0))

    def _start_move(self, command: str, words: list[str], reply_ok: bool):
        distance = self._number(words, 1)
        if distance is None or not 20 <= distance <= 500:
            return "error"
        name = words[0].lower()
        body = {"forward": (distance, 0, 0), "back": (-distance, 0, 0),
                "right": (0, distance, 0), "left": (0, -distance, 0)}[name]
        return self._start_travel(command, body, self._speed, reply_ok)

    def _start_climb(self, command: str, words: list[str], reply_ok: bool):
        distance = self._number(words, 1)
        if distance is None or not 20 <= distance <= 500:
            return "error"
        up = distance if words[0].lower() == "up" else -distance
        if self._nom[2] + up < 10:
            return "error"
        return self._start_travel(command, (0.0, 0.0, up + self._rng.gauss(0, 2.0)), 100.0, reply_ok)

    def _start_go(self, command: str, words: list[str], reply_ok: bool):
        values = [self._number(words, i) for i in range(1, 5)]
        if None in values:
            return "error"
        x, y, z, speed = values
        if not all(-500 <= v <= 500 for v in (x, y, z)) or not 10 <= speed <= 100 or all(-20 <= v <= 20 for v in (x, y, z)):
            return "error"
        return self._start_travel(command, (x, -y, z), speed, reply_ok)   # SDK: +y is left

    def _start_pad_go(self, command: str, words: list[str], reply_ok: bool):
        values = [self._number(words, i) for i in range(1, 5)]
        pad = int(words[5][1:]) if words[5][:1] == "m" and words[5][1:].isdigit() else None
        if None in values or pad is None:
            return "error"
        x, y, z, speed = values
        if not all(-500 <= v <= 500 for v in (x, y, z)) or not 10 <= speed <= 100 or z < 10:
            return "error"
        if (not self._pad_detection or pad not in self._pads or not self._pad_visible(pad)
                or self._t < self._pad_stall_until):
            # In a pad stall the TT has no fresh reading to fly by (an assumption: no real `go … mN` was
            # sent during one).
            return "error Mission pad not found"
        px, py, rocket = self._pads[pad]
        r = math.radians(rocket)   # pad frame: x along the rocket, y to its left (as SimTello)
        miss = self.PAD_GO_MISS_CM
        tx = px + x * math.cos(r) + y * math.sin(r) + self._rng.gauss(0, miss)
        ty = py + x * math.sin(r) - y * math.cos(r) + self._rng.gauss(0, miss)
        # It flies by the pad, so to where it really is: the target less its wobble and drift now.
        x0, y0, _, _ = self._true_pose()
        dx, dy = tx - x0, ty - y0
        dz = z - self._nom[2]
        length = math.hypot(dx, dy, dz)
        mv = self.profile["move"]
        cruise = min(speed, self._cruise(0.0, speed))
        accel = self._group(speed)["accel_cm_s2"]
        start = max(0.1, self._draw(mv["start_s"], 0.6))
        motion = _profile_time(length, cruise, accel)
        reply = start + motion + max(0.1, self._draw(mv["reply_after_s"], 0.35))
        return self._begin(_Task("move", command, self._t, reply_ok, start_s=start, duration_s=motion,
                                 reply_s=reply, delta=(dx, dy, dz, 0.0), length=length, cruise=cruise,
                                 accel=accel))

    # ---- physics ----------------------------------------------------------------------------------
    def _freeze(self):
        """`stop`: the nominal pose stays where the drone is now."""
        self._vel = (0.0, 0.0, 0.0)
        self._acc = (0.0, 0.0)

    def _advance(self):
        now = (time.perf_counter() - self._wall0) / self.time_scale
        while self._t + self.DT <= now:
            self._step(self.DT)

    def _step(self, dt: float):
        self._t += dt
        before = list(self._nom)
        task = self._task
        done_before = task.extra.get("fraction", 0.0) if task is not None else 0.0
        if task is not None:
            self._run_task(task)
        # Nominal velocity (for vgx/vgy/vgz) and body acceleration (for pitch/roll).
        velocity = tuple((self._nom[i] - before[i]) / dt for i in range(3))
        if task is not None and "seen" in task.extra:
            # A move reports the speed the TT believes it flies: the distance asked over its time, not the
            # distance it really covers. On December 25 the four 1 m moves at 30 cm/s all read 1-3 dm/s for
            # 4.1-5.8 s, while the tape measured 0.19-0.89 m.
            step = (task.extra.get("fraction", 0.0) - done_before) / dt
            velocity = (task.extra["seen"][0] * step, task.extra["seen"][1] * step, velocity[2])
        heading = math.radians(self._nom[3])
        ax, ay = (velocity[0] - self._vel[0]) / dt, (velocity[1] - self._vel[1]) / dt
        self._acc = (0.9 * self._acc[0] + 0.1 * (ax * math.cos(heading) + ay * math.sin(heading)),
                     0.9 * self._acc[1] + 0.1 * (-ax * math.sin(heading) + ay * math.cos(heading)))
        self._vel = velocity
        if self._airborne:
            self._wobble(dt)
        if self._motors:
            self._motor_s += dt
            self._charge = max(0.0, self._charge - self._drain * dt)
            if (self._task is None and self._t - self._last_command_t > self.AUTO_LAND_S):
                self._start_land("<15 s without a command>", reply=False, auto=True)
            elif self._task is None and self._charge < self._low_voltage - 2:
                self._start_land("<low voltage>", reply=False, auto=True)
        self._link_spells(dt)
        if self._t >= self._next_packet:
            self._emit_packet()
            self._next_packet += self.PACKET_S
        self._deliver()

    def _link_spells(self, dt: float):
        """Bad spells of the link, at the measured rate: the state packets stop for one measured gap (0.4-2 s)
        and lost commands and replies get likelier for the spell and a second after it."""
        link = self.profile.get("link") or {}
        rate = link.get("spell_per_s", 0.0) * self._link_scale
        if self._t < self._spell_until or not rate or not self._motors:
            return
        if self._net_rng.random() < rate * dt:
            draw = Draw(self._net_rng)
            spell = max(0.4, draw(link["spells_s"], 0.5))
            gap = min(spell, max(0.4, draw(link["gaps_s"], 0.5)))
            self._spell_until = self._t + spell + 1.0
            self._blackout_until = self._t + gap
            self._note(f"bad link spell: {spell:.1f} s, state packets stop for {gap:.1f} s")

    def _deliver(self, force: bool = False):
        """State packets that have arrived by now: the newest one sent is what the ground station shows."""
        arrived = [item for item in self._in_flight if item[0] <= self._t or force]
        if not arrived:
            return
        self._in_flight = [item for item in self._in_flight if not (item[0] <= self._t or force)]
        newest = max(arrived, key=lambda item: item[1])
        if newest[1] > self._packet_sent:
            self._packet_sent = newest[1]
            self._packet = newest[2]
            self._own["state"] = newest[2]

    def _wobble(self, dt: float):
        """The hover wobble: an Ornstein-Uhlenbeck offset per axis, as fitted to the pad readings, plus the
        small height wander the ToF shows."""
        h = self.profile["hover"]
        sigma, tau = h["wobble_cm"], max(0.2, h["wobble_tau_s"])
        k = math.exp(-dt / tau)
        noise = sigma * math.sqrt(1 - k * k)
        self._wob[0] = self._wob[0] * k + self._rng.gauss(0, noise)
        self._wob[1] = self._wob[1] * k + self._rng.gauss(0, noise)
        kz = math.exp(-dt / self._height_tau)
        self._wob[2] = self._wob[2] * kz + self._rng.gauss(0, self._height_sd * math.sqrt(1 - kz * kz))
        drift = h.get("drift_cm2_s", 0.0)
        if drift:
            # Kept apart from the nominal pose: a command sets the nominal pose from its start each step, which
            # would undo the drift and show it as speed (about 9 cm/s of noise at 0.8 cm²/s).
            self._drift[0] += self._rng.gauss(0, math.sqrt(2 * drift * dt))
            self._drift[1] += self._rng.gauss(0, math.sqrt(2 * drift * dt))

    def _run_task(self, task: _Task):
        elapsed = self._t - task.t0
        if task.kind == "takeoff":
            self._fly_takeoff(task, elapsed)
        elif task.kind in ("land", "autoland"):
            moving = elapsed - task.start_s
            if moving > 0:
                fraction = _progress(moving, task.length, task.cruise, task.accel)
                self._nom[2] = task.start[2] + task.delta[2] * fraction
                if fraction >= 1 and self._airborne:
                    self._airborne = self.is_flying = False
                    self._nom[2] = task.start[2] + task.delta[2]
                    self._wob = [0.0, 0.0, 0.0, 0.0]
                    self._note("touched down")
                if not self._airborne and moving > task.duration_s + 0.4:
                    self._motors = False
        elif task.kind == "flip":
            pass   # a flip ends where it began; its rotation is not shown
        else:
            moving = elapsed - task.start_s
            if moving > 0:
                fraction = _progress(moving, task.length, task.cruise, task.accel)
                task.extra["fraction"] = fraction
                for i in range(4):
                    self._nom[i] = task.start[i] + task.delta[i] * fraction
        if elapsed >= task.reply_s and not task.done:
            task.done = True
            self._last_command_t = self._t   # the 15 s auto-land timer runs from when a command finishes
            if task.kind in ("land", "autoland"):
                self._motors = self._airborne = self.is_flying = False
                self._nom[2] = task.start[2] + task.delta[2]
            if task.reply:
                self._reply("ok")
            elif task.kind not in ("autoland",):
                self._note(f"reply lost: {task.command}")
            self._task = None

    def _fly_takeoff(self, task: _Task, elapsed: float):
        e = task.extra
        moving = elapsed - task.start_s
        if moving <= 0:
            return
        if not self._airborne:
            self._airborne = self.is_flying = True
        if moving < task.duration_s:
            self._nom[2] = e["peak"] * _progress(moving, e["peak"], e["climb"], self.TAKEOFF_ACCEL)
        else:
            # Settle from the overshoot to the hover height, as the logs show (about 1.5 s to come down).
            settle = moving - task.duration_s
            self._nom[2] = e["hover"] + (e["peak"] - e["hover"]) * math.exp(-settle / 1.2)
        share = min(1.0, moving / (task.duration_s + 1.0))
        self._nom[0] = task.start[0] + e["drift"][0] * share
        self._nom[1] = task.start[1] + e["drift"][1] * share

    def _true_pose(self) -> tuple[float, float, float, float]:
        x, y = self._nom[0] + self._drift[0], self._nom[1] + self._drift[1]
        if not self._airborne:
            return x, y, 0.0, self._nom[3]
        return (x + self._wob[0], y + self._wob[1],
                max(0.0, self._nom[2] + self._wob[2]), self._nom[3])

    # ---- what it reports --------------------------------------------------------------------------
    def _floor_cm(self, x: float, y: float) -> float:
        """The height of the surface under (x, y): 0, or a raised box's (Scene.floor)."""
        top = 0.0
        for bx, by, w, d, h in self._floor:
            if abs(x - bx) <= d / 2 and abs(y - by) <= w / 2:
                top = max(top, h)
        return top

    def _emit_packet(self):
        x, y, z, yaw = self._true_pose()
        rng = self._rng
        # The ToF reads in whole cm and changes smoothly: in real hovers 72% of packets read the same as the
        # one before and 26% one cm off, so no reading noise is added to the height's own wander.
        clearance = z - self._floor_cm(x, y)
        tof = 10 if clearance < 10 else int(round(clearance))
        if self._airborne and rng.random() < self.profile["sensors"].get("tof_missing_rate", 0.0):
            tof = 6553
        h = 0 if not self._took_off else int(10 * round((z - self._h_offset) / 10))
        speed = math.hypot(self._vel[0], self._vel[1])
        # The TT's vgx/vgy are in the frame of the heading it reports as 0, with both signs reversed
        # (logs of December 25, 2026: a move forward at yaw -4 read vgx -2, at yaw -98 vgy +2). Speeds are
        # cut to whole dm/s, not rounded: a 28 cm/s move reads 2, a landing at 45 cm/s reads -4.
        angle = math.atan2(self._vel[1], self._vel[0]) + math.radians(self._yaw0)
        reported = yaw + self._yaw0
        pitch = -self._acc[0] / 981 * 57.3 + rng.gauss(0, 0.4)
        roll = self._acc[1] / 981 * 57.3 + rng.gauss(0, 0.4)
        temph = self._temp0 + self._temp_rise * self._motor_s
        packet = {
            "mid": -2, "x": -200, "y": -200, "z": -200, "mpry": "0,0,0",
            **self._pads_state(x, y, z, yaw),
            "pitch": int(round(pitch)), "roll": int(round(roll)), "yaw": _wrap(reported),
            "vgx": int(-speed * math.cos(angle) / 10), "vgy": int(-speed * math.sin(angle) / 10),
            "vgz": int(self._vel[2] / 10),
            "templ": int(temph - 2), "temph": int(temph), "tof": tof, "h": h, "bat": int(self._charge),
            "baro": round(self._baro0 + z / 100 + rng.gauss(0, 0.03), 2), "time": int(self._motor_s),
            "agx": round(rng.gauss(0, 8), 2), "agy": round(rng.gauss(0, 8), 2), "agz": round(-1000 + rng.gauss(0, 6), 2),
        }
        # On its way to the ground station: late, lost, or not sent at all in a bad spell's gap.
        first = self._packet_sent == -math.inf
        if not first and (self._t < self._blackout_until or self._net_rng.random() < self.PACKET_DROP):
            return
        self._in_flight.append((self._t + (0.0 if first else self._net_rng.uniform(0, self.PACKET_JITTER_S)),
                                self._t, packet))

    def _pad_radius(self, z: float) -> float:
        return self.profile["pads"]["radius_cm"] * max(0.4, z / 80)

    def _pad_visible(self, pad: int) -> bool:
        x, y, z, _ = self._true_pose()
        px, py, _ = self._pads[pad]
        return self._airborne and 30 <= z <= 120 and math.hypot(x - px, y - py) <= self._pad_radius(z)

    def _pads_state(self, x: float, y: float, z: float, yaw: float) -> dict:
        """Mission-pad fields: a new reading every 0.4 s or so while a pad is in view (within about 25 cm of
        its centre at 0.8 m, more higher up), the last one repeated for about 5 s after the pad is lost.
        After a new reading the TT sometimes sends no new one for seconds though the pad is in plain view (a
        pad stall, `stall_p` of readings on the real TT); the last reading is then held as for a lost pad."""
        if not self._pad_detection:
            return {}
        pads = self.profile["pads"]
        none = {"mid": -1, "x": -100, "y": -100, "z": -100, "mpry": "0,0,0"}
        if self._t >= self._pad_next_t:
            self._pad_next_t = self._t + pads["update_s"] * self._pad_rng.uniform(0.75, 1.25)
            if self._t >= self._pad_stall_until:
                radius = self._pad_radius(z)
                seen = [(math.hypot(x - px, y - py), pad, px, py, rocket)
                        for pad, (px, py, rocket) in self._pads.items()
                        if self._airborne and 30 <= z <= 120 and math.hypot(x - px, y - py) <= radius]
                if seen:
                    _, pad, px, py, rocket = min(seen)
                    noise = pads["noise_cm"]
                    dx, dy, r = x - px, y - py, math.radians(rocket)
                    self._pad_reading = {
                        "mid": pad,
                        "x": int(round(dx * math.cos(r) + dy * math.sin(r) + self._pad_rng.gauss(0, noise))),
                        "y": int(round(dx * math.sin(r) - dy * math.cos(r) + self._pad_rng.gauss(0, noise))),
                        "z": int(round(z)), "mpry": f"0,{_wrap(PAD_YAW_SIGN * (yaw - rocket))},180"}
                    self._pad_new_t = self._t
                    self._pad_hold = max(2.0, Draw(self._pad_rng)(pads["hold_s"], 5.2))
                    if self._pad_rng.random() < self._stall_p:
                        stall = self._stall_seconds()
                        self._pad_stall_until = self._pad_next_t = self._t + stall
                        self._note(f"pad stall: no new pad reading for {stall:.1f} s")
                    return self._pad_reading
        if self._pad_reading is not None and self._t - self._pad_new_t <= self._pad_hold:
            return self._pad_reading    # the TT repeats its last reading for a while
        self._pad_reading = None
        return none

    def _stall_seconds(self) -> float:
        """How long a pad stall lasts: from the measured survival curve, and past its end (half the stalls
        outlasted every stall seen to end) the assumed tail."""
        pads = self.profile["pads"]
        curve = pads.get("stall_s") or {}
        u = self._pad_rng.random()
        for t, left in zip(curve.get("times", []), curve.get("survival", [])):
            if left <= u:
                return t
        last = (curve.get("times") or [2.0])[-1]
        return last + self._pad_rng.expovariate(1 / pads.get("stall_tail_mean_s", 10.0))

    @staticmethod
    def _number(words: list[str], index: int) -> float | None:
        try:
            return float(words[index])
        except (IndexError, ValueError):
            return None
