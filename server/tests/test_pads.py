"""Mission pads: horizontal moves measured and corrected once (drone/pads.py, flight/executor.py)."""
import math
import re
import threading

import pytest

from conftest import speed
from drone_harness.api.bridge import _failure
from drone_harness.drone import DroneError, SimTello, TelloDriver, simulator
from drone_harness.drone.driver import PAD_WAIT_S
from drone_harness.drone.pads import LAYOUT, PadFix, PadTracker, moved, parse_fix
from drone_harness.flight import compile_plan, execute, executor

SCALE = speed(0.005)


class Sim(SimTello):
    """A simulator with faults: horizontal moves cover `reach` of the distance asked, `go` covers
    `go_reach` of its horizontal part, a forward move also turns the drone `spin` degrees, `after_go`
    runs after each `go`, the takeoff drifts the drone `drift` cm (forward, right), and every
    forward or back move slides it `slide` cm (forward, right) as it ends."""

    def __init__(self, *, reach=1.0, go_reach=1.0, spin=0.0, after_go=None, drift=(0, 0), slide=(0, 0),
                 **options):
        super().__init__(time_scale=SCALE, seed=1, **options)
        self.reach, self.go_reach, self.spin, self.after_go, self.drift = reach, go_reach, spin, after_go, drift
        self.slide = slide

    def _handle(self, command: str) -> str:
        words = command.split()
        pad_go = words[:1] == ["go"] and len(words) == 6  # to a point on a pad: scaled once flown
        if self.reach != 1 and words[:1] in (["forward"], ["back"], ["left"], ["right"]):
            command = f"{words[0]} {max(20, round(int(words[1]) * self.reach))}"
        if self.go_reach != 1 and words[:1] == ["go"] and not pad_go:
            x, y = (round(int(v) * self.go_reach) for v in words[1:3])
            command = f"go {x} {y} {words[3]} {words[4]}"
        before = (self._pose.x, self._pose.y)
        reply = super()._handle(command)
        if pad_go and self.go_reach != 1:
            with self._lock:
                self._pose.x = before[0] + (self._pose.x - before[0]) * self.go_reach
                self._pose.y = before[1] + (self._pose.y - before[1]) * self.go_reach
        if words[:1] == ["forward"] and self.spin:
            with self._lock:
                self._pose.yaw += self.spin  # knocked round during the move
        if words[:1] == ["go"] and self.after_go:
            self.after_go(self)
        if words[:1] == ["takeoff"] and any(self.drift):
            with self._lock:
                self._pose.x += self.drift[0]
                self._pose.y += self.drift[1]
        if words[:1] in (["forward"], ["back"]) and any(self.slide):
            with self._lock:
                self._pose.x += self.slide[0]
                self._pose.y += self.slide[1]
        return reply


def pad_drone(sim: SimTello | None = None, *, spacing=1.0, sim_spacing=None, sign=None, turned=None):
    sim = sim or Sim()
    sim.lay_pads(spacing if sim_spacing is None else sim_spacing, turned=turned)
    driver = TelloDriver(sim, kind="sim", time_scale=SCALE)
    driver.connect()
    driver.mission_pads, driver.pad_spacing_m = True, spacing
    driver._pads.sign = sign  # which way the pad yaw counts, as if a turn over a pad had shown it
    return driver


@pytest.fixture
def drone():
    driver = pad_drone()
    yield driver
    driver.close()


def fly(drone, code, **options):
    return execute(drone, compile_plan(code), **options).results


def by_command(results):
    return {r.step.rendered: r for r in results}


def corrections(drone, plan_gos=0):
    return sum(c.startswith("go ") for c in drone.tello.log) - plan_gos


def hold_at_pad_fix(drone, monkeypatch, call: int) -> threading.Event:
    """A hold that starts during the `call`th pad reading: 1 after takeoff, 2 as the first move
    begins, 3 as it ends, 4 after its correction."""
    cancel = threading.Event()
    fix = drone.pad_fix
    calls = []

    def hold_now(**options):
        calls.append(options)
        if len(calls) == call:
            cancel.set()
        return fix(**options)

    monkeypatch.setattr(drone, "pad_fix", hold_now)
    return cancel


# ---- pads.py --------------------------------------------------------------------------------------
def test_a_state_packet_with_a_pad_is_read_in_metres_and_degrees():
    state = {"mid": 2, "x": 12, "y": -5, "z": 80, "mpry": "1,-30,178"}  # the yaw is the second value
    assert parse_fix(state, 10.0) == PadFix(2, 0.12, -0.05, 0.8, -30.0, 10.0)
    assert parse_fix({**state, "mid": -1}, 10.0) is None    # no pad in view
    assert parse_fix({**state, "mid": -2}, 10.0) is None    # detection off
    assert parse_fix({**state, "mpry": "1,2"}, 10.0) is None
    assert parse_fix({**state, "x": -100, "y": -100, "z": -100}, 10.0) is None  # "none" with a stale ID
    assert parse_fix(state, None) is None                   # no yaw, no heading to anchor


@pytest.mark.parametrize("heading", [0.0, 37.0, 90.0, 180.0, -90.0])
def test_a_move_is_measured_at_the_drone_heading(heading):
    """A move 1 m forward and 0.3 m right of the nose, seen on one pad, at any heading on it."""
    h = math.radians(heading)
    nose, right = (math.cos(h), -math.sin(h)), (-math.sin(h), -math.cos(h))  # y is to the rocket's left
    end = (nose[0] + 0.3 * right[0], nose[1] + 0.3 * right[1])
    start_fix = PadFix(5, 0.0, 0.0, 1.0, heading, 0.0, heading)
    end_fix = PadFix(5, end[0], end[1], 1.0, heading, 0.0, heading)
    assert moved(start_fix, end_fix, 1.0) == (pytest.approx(1.0), pytest.approx(0.3))


def test_a_move_between_two_pads_uses_the_layout():
    start = PadFix(1, 0.02, 0.0, 1.0, 0.0, 0.0, 0.0)
    assert moved(start, PadFix(2, 0.0, 0.03, 1.0, 0.0, 0.0, 0.0), 1.0) == (pytest.approx(0.98), pytest.approx(-0.03))
    assert moved(start, PadFix(4, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0), 0.5) == (pytest.approx(-0.02), pytest.approx(0.5))
    assert "pad 6" in moved(start, PadFix(6, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0), 1.0)
    assert set(LAYOUT) == {1, 2, 3, 4}


def test_our_tts_pad_readings_give_the_heading_its_yaw_gives():
    """Packets from the flight of 2026-12-21 (chat 3eebef0ef4c8): nose the rocket's way at takeoff, then
    tcw(45). The third value stayed near 180; the second followed the turn, counterclockwise."""
    tracker = PadTracker()
    assert tracker.sign == -1
    takeoff = parse_fix({"mid": 1, "x": 8, "y": -16, "z": 93, "mpry": "-1,1,-178"}, 0.0)
    assert tracker.anchor(takeoff).heading == -1.0
    turned = tracker.anchor(parse_fix({"mid": 1, "x": 15, "y": -23, "z": 100, "mpry": "-1,-40,178"}, 42.0))
    assert turned.heading == 41.0 and tracker.problem is None and tracker.skipped is None


def test_a_turn_over_a_pad_seen_lying_right_shows_the_pad_yaw_sign():
    tracker = PadTracker(sign=None)  # a firmware not yet checked
    assert tracker.sign is None
    assert tracker.anchor(PadFix(1, 0, 0, 1, 5.0, 0.0)).heading == 0.0   # facing the rockets, near enough
    assert tracker.doubtful
    # Pad 2 was never read near the rockets' line: lying turned, it would read the same.
    assert tracker.anchor(PadFix(2, 0, 0, 1, -88.0, 90.0)) is None and "pad 2" in tracker.skipped
    assert tracker.sign is None and tracker.problem is None
    fix = tracker.anchor(PadFix(1, 0, 0, 1, -85.0, 90.0))               # pad 1 was: it shows the sign
    assert tracker.sign == -1 and "counterclockwise" in tracker.learned
    assert fix.heading == 85.0 and not tracker.doubtful                 # and the first reading is exact now
    assert tracker.anchor(PadFix(2, 0, 0, 1, -85.0, 90.0)).heading == 85.0
    assert tracker.anchor(PadFix(3, 0, 0, 1, 95.0, 90.0)) is None        # a pad the wrong way round
    assert "heading" in tracker.skipped and tracker.problem is None
    assert tracker.anchor(PadFix(1, 0, 0, 1, -85.0, 90.0)).heading == 85.0  # the others still count
    tracker.reset()
    assert tracker.problem is None and tracker.sign == -1                 # the sign is the firmware's
    assert tracker.anchor(PadFix(1, 0, 0, 1, 30.0, 0.0)).heading == -30.0  # known: any heading will do


def test_a_pad_yaw_lagging_a_turn_is_skipped_and_says_what_it_read():
    """From the same flight: during tccw(45) the drone's yaw read 8° while the pad still read the
    turn's start. That reading is not used; the next, settled one is."""
    tracker = PadTracker()
    assert tracker.anchor(PadFix(1, 0, 0, 1, 1.0, 0.0)).heading == -1.0
    assert tracker.anchor(PadFix(1, 0, 0, 1, -40.0, 8.0)) is None and tracker.problem is None
    assert tracker.skipped.startswith("pad 1 read a heading 33° from the one the drone's yaw gives (pad yaw -40°, "
                                      "1° at the first reading, with the drone turned 8° since)")
    assert tracker.anchor(PadFix(1, 0, 0, 1, -6.0, 5.0)).heading == 4.0


def test_with_the_sign_unknown_the_first_reading_must_face_the_rockets():
    tracker = PadTracker(sign=None)
    assert tracker.anchor(PadFix(1, 0, 0, 1, 30.0, 0.0)) is None
    assert "30° off" in tracker.problem
    tracker.reset()
    assert abs(tracker.anchor(PadFix(1, 0, 0, 1, -175.0, 0.0)).heading) == 180.0  # facing away is as good


def test_a_distance_miss_is_classified_for_the_ui():
    expected = {"metric": "distance_cm", "target": 100, "tolerance": 20}
    assert _failure("deviated", "", expected, -30) == "wrong_direction"
    assert _failure("deviated", "", expected, 60) == "partial"
    assert _failure("deviated", "", expected, 140) == "overshoot"
    assert _failure("deviated", "", expected, 95) == "unknown"  # the right distance, off to one side


# ---- flights --------------------------------------------------------------------------------------
def test_a_square_over_the_pads_is_measured(drone):
    results = fly(drone, "tk(1);sq(1);ld;")
    assert all(r.ok for r in results), [r.reason for r in results]
    moves = [r for r in results if r.step.name == "mf"]
    assert [r.status for r in moves] == ["verified"] * 4
    assert [r.reason.split(":")[0] for r in moves] == \
        ["Mission pads 1→2", "Mission pads 2→3", "Mission pads 3→4", "Mission pads 4→1"]
    assert all(abs(r.observed["forward_m"] - 1) <= 0.2 and abs(r.observed["right_m"]) <= 0.2 for r in moves)
    assert "Over mission pad 1" in results[0].reason
    log = drone.tello.log
    assert log.index("mon") < log.index("mdirection 0") < log.index("takeoff")


def test_side_and_diagonal_moves_are_measured(drone):
    results = by_command(fly(drone, "tk(1);mr(1);ml(1);go(1,1,0);ld;"))
    assert [results[c].status for c in ("mr(1);", "ml(1);", "go(1,1,0);")] == ["verified"] * 3
    assert results["go(1,1,0);"].reason.startswith("Mission pads 1→3")


def test_a_go_straight_up_is_not_a_horizontal_move(drone):
    results = by_command(fly(drone, "tk(0.6);go(0,0,0.4);ld;"))
    assert "forward_m" not in results["go(0,0,0.4);"].expected
    assert results["go(0,0,0.4);"].reason.startswith("Drone confirmed the move; horizontal distance is not measured")


def test_a_takeoff_that_drifts_off_the_pad_is_flown_back_over_its_centre():
    """As on 2026-12-21 (chat e27066baac43): 0.13 m off after the takeoff, and a short move then
    left the pad's view. The TT's own pad `go` brings it back, under the plain `go`'s 0.2 m minimum."""
    drone = pad_drone(Sim(drift=(9, 10)), sign=-1)
    try:
        results = by_command(fly(drone, "tk(1);mf(0.3);ld;"))
        takeoff = results["tk(1);"]
        assert takeoff.status == "verified" and "m off its centre; flown back over it, now 0.0" in takeoff.reason
        go = [c for c in drone.tello.log if c.startswith("go ")]
        assert go == [f"go 0 0 {go[0].split()[3]} {drone.speed_cm_s} m1"] and 90 <= int(go[0].split()[3]) <= 110
        assert results["mf(0.3);"].status == "verified", results["mf(0.3);"].reason  # from the centre
        assert drone.position() == (pytest.approx(0.3, abs=0.07), pytest.approx(0.0, abs=0.07))
    finally:
        drone.close()


def test_a_takeoff_short_of_its_height_is_trimmed_with_the_pad_go(drone):
    """As on 2026-12-21 (chat a6877d9cb018): 0.82 m of 1 m, 0.18 m short, under the TT's smallest
    climb (`up 20`). The TT takes off to about 0.8 m, so 0.9 m here: the pad go climbs the 0.1 m."""
    results = by_command(fly(drone, "tk(0.9);ld;"))
    takeoff = results["tk(0.9);"]
    assert takeoff.status == "verified" and "flown up 0.1" in takeoff.reason, takeoff.reason
    assert takeoff.observed["height_m"] == pytest.approx(0.9, abs=0.04)
    go = [c.split() for c in drone.tello.log if c.startswith("go ")]
    assert len(go) == 1 and go[0][5] == "m1" and 85 <= int(go[0][3]) <= 95
    assert not any(c.startswith("up ") for c in drone.tello.log)


def test_without_pads_a_takeoff_short_of_its_height_stays_there(drone):
    drone.mission_pads = False
    takeoff = by_command(fly(drone, "tk(0.9);ld;"))["tk(0.9);"]
    assert takeoff.status == "verified" and takeoff.observed["height_m"] == pytest.approx(0.8, abs=0.06)
    assert not any(c.startswith(("go ", "up ")) for c in drone.tello.log)


def test_a_takeoff_near_the_centre_is_left_there(drone):
    results = by_command(fly(drone, "tk(1);ld;"))
    assert "Over mission pad 1, 0.0" in results["tk(1);"].reason and "flown back" not in results["tk(1);"].reason
    assert not any(c.startswith("go ") for c in drone.tello.log)


def test_a_centring_the_drone_refuses_leaves_the_flight_going():
    sim = Sim(drift=(12, 0))
    handle = sim._handle
    sim._handle = lambda command: "error" if command.endswith(" m1") else handle(command)
    drone = pad_drone(sim, sign=-1)
    try:
        results = by_command(fly(drone, "tk(1);hv(0.5);ld;"))
        assert results["tk(1);"].status == "verified"
        assert "m off its centre; it could not fly back over it" in results["tk(1);"].reason
        assert results["ld;"].status == "verified"
    finally:
        drone.close()


def test_pads_off_send_nothing_and_moves_stay_unconfirmed(drone):
    drone.mission_pads = False
    results = by_command(fly(drone, "tk(1);mf(1);ld;"))
    assert results["mf(1);"].status == "unverified"
    assert results["mf(1);"].reason.startswith("Drone confirmed the move; horizontal distance is not measured on the TT")
    assert "mon" not in drone.tello.log and "forward_m" not in results["mf(1);"].observed


@pytest.mark.parametrize("sign, way", [(1, "clockwise"), (-1, "counterclockwise")])
def test_the_first_turn_over_a_pad_shows_which_way_the_pad_yaw_counts(drone, monkeypatch, sign, way):
    monkeypatch.setattr(simulator, "PAD_YAW_SIGN", sign)
    results = fly(drone, "tk(1);sq(1);ld;")
    assert [r.status for r in results if r.step.name == "mf"] == ["verified"] * 4, [r.reason for r in results]
    assert any(n == f"Mission pads: the pad yaw counts {way}, as the first turn over a pad showed." for n in drone.notices)
    assert drone._pads.sign == sign


def test_a_short_move_is_made_up_once():
    drone = pad_drone(Sim(reach=0.6), sign=-1)
    try:
        results = by_command(fly(drone, "tk(1);mf(1);ld;"))
        move = results["mf(1);"]
        assert move.status == "verified" and move.corrected, move.reason
        assert "was flown to make it up" in move.reason
        # The 0.4 m it fell short ends over pad 2's centre: flown there with the TT's pad go.
        go = [c.split() for c in drone.tello.log if c.startswith("go ")]
        assert len(go) == 1 and go[0][5] == "m2" and go[0][4] == str(drone.speed_cm_s)
        assert all(abs(int(v)) <= 5 for v in go[0][1:3]) and 90 <= int(go[0][3]) <= 110
        assert move.observed["forward_m"] == pytest.approx(1.0, abs=0.07)
    finally:
        drone.close()


def test_a_miss_under_the_plain_gos_minimum_is_made_up_with_the_pad_go():
    drone = pad_drone(Sim(reach=0.85), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and move.corrected, move.reason
        assert "moved 0.8" in move.reason and "was flown to make it up; now 1.0" in move.reason
        assert [c.split()[5] for c in drone.tello.log if c.startswith("go ")] == ["m2"]
        assert move.observed["forward_m"] == pytest.approx(1.0, abs=0.07)
    finally:
        drone.close()


def test_a_correction_at_a_heading_flies_to_the_point_on_the_pad():
    """Turned 90° clockwise, forward is the pads' -y: 0.35 m forward from pad 1's centre is (0, -0.35)."""
    drone = pad_drone(Sim(reach=0.5), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);tcw(90);mf(0.35);ld;"))["mf(0.35);"]
        assert move.status == "verified" and move.corrected, move.reason
        go = [c.split() for c in drone.tello.log if c.startswith("go ")]
        assert len(go) == 1 and go[0][5] == "m1", go
        assert abs(int(go[0][1])) <= 5 and -40 <= int(go[0][2]) <= -30
        assert move.observed["forward_m"] == pytest.approx(0.35, abs=0.07)
        truth = drone.tello.truth()
        assert (truth["x"], truth["y"]) == (pytest.approx(0.0, abs=0.07), pytest.approx(0.35, abs=0.07))
    finally:
        drone.close()


def refusing_pad_go(**options) -> Sim:
    """A simulator that refuses every pad `go`, keeping them in `refused`."""
    sim = Sim(**options)
    sim.refused = []
    handle = sim._handle

    def refuse(command):
        if command.startswith("go ") and len(command.split()) == 6:
            sim.refused.append(command)
            return "error"
        return handle(command)

    sim._handle = refuse
    return sim


def test_a_pad_go_the_drone_refuses_leaves_a_miss_within_the_tolerance():
    drone = pad_drone(refusing_pad_go(reach=0.85), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and not move.corrected, move.reason
        assert "within 0.2 m; pad 2's go to make it up was refused" in move.reason
        assert move.observed["forward_m"] == pytest.approx(0.85, abs=0.07)
        assert [c.split()[5] for c in drone.tello.refused] == ["m2"]
        assert not any(c.startswith("go ") for c in drone.tello.log)  # and no plain go
    finally:
        drone.close()


def test_a_pad_go_the_drone_refuses_is_flown_as_a_plain_go_when_it_can_be():
    drone = pad_drone(refusing_pad_go(reach=0.6), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and move.corrected, move.reason
        assert "was flown to make it up with a plain go, since pad 2's was refused" in move.reason
        assert [c.split()[5] for c in drone.tello.refused] == ["m2"]
        go = [c.split() for c in drone.tello.log if c.startswith("go ")]
        assert len(go) == 1 and len(go[0]) == 5 and 35 <= int(go[0][1]) <= 45  # the 0.4 m it fell short
    finally:
        drone.close()


def test_a_hold_during_a_pad_go_correction_flies_nothing_after_it():
    """A hold sets the cancel, then `stop` interrupts the pad go: that is no refusal, to be flown
    round with a plain go."""
    cancel = threading.Event()
    sim = Sim(reach=0.6)
    drone = pad_drone(sim, sign=-1)
    handle = sim._handle

    def hold_in_pad_go(command):
        if command.startswith("go ") and len(command.split()) == 6:
            cancel.set()
            drone.halt()
        return handle(command)

    sim._handle = hold_in_pad_go
    try:
        results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
        assert [r.status for r in results] == ["verified", "cancelled"]
        assert "stopped by the operator" in results[1].reason
        assert [c.split()[5] for c in drone.tello.log if c.startswith("go ")] == ["m2"]  # and no plain go
    finally:
        drone.land()
        drone.close()


def test_a_correction_that_ends_within_the_tolerance_passes():
    """Corrected because 0.4 m short, then 0.12 m over: more than a correction is flown for, but a
    hover drifts that much while the pad is read, so the move passes."""
    drone = pad_drone(Sim(reach=0.6, go_reach=1.3), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and move.corrected, move.reason
        assert move.observed["forward_m"] == pytest.approx(1.12, abs=0.06)
    finally:
        drone.close()


def test_a_pad_height_that_disagrees_with_the_drones_is_not_flown_to():
    """A stale pad z, as around a takeoff or landing: a pad go to it would climb or drop the drone."""
    class HighPad(Sim):
        def _pad_state(self, pose):
            state = super()._pad_state(pose)
            return {**state, "z": state["z"] + 40} if state["mid"] > 0 else state

    drone = pad_drone(HighPad(reach=0.85), sign=-1)
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and not move.corrected, move.reason
        assert "refused (the pad's height 1.4" in move.reason and "disagrees with the drone's height" in move.reason
        assert not any(c.startswith("go ") for c in drone.tello.log)
    finally:
        drone.close()


def test_a_pad_go_out_of_range_is_refused_before_it_is_sent(drone):
    fly(drone, "tk(1);")
    sent = len(drone.tello.log)
    with pytest.raises(DroneError, match=r"cannot fly to \(600, 0\) cm on pad 1"):
        drone.go_on_pad(1, 6.0, 0.0, 1.0, 0.0, 0.0)
    assert len(drone.tello.log) == sent
    drone.land()


def test_a_drift_over_several_moves_is_made_up_to_the_plans_path():
    """As on 2026-12-21 (chat a6877d9cb018): each move 0.06 m off to the right, under what is
    corrected, while the drone slid 0.27 m off the pad. Judged from the plan's path, the second move
    ends 0.16 m off it, and is flown back over the pad's centre."""
    drone = pad_drone(Sim(slide=(0, 8)), sign=-1)
    try:
        results = by_command(fly(drone, "tk(1);mf(0.3);mb(0.3);"))
        out, back = results["mf(0.3);"], results["mb(0.3);"]
        assert out.status == "verified" and not out.corrected, out.reason
        assert back.status == "verified" and back.corrected, back.reason
        assert re.search(r"from 0\.(0\d|1[0-2]) m off the plan's path", back.reason), back.reason
        go = [c.split() for c in drone.tello.log if c.startswith("go ")]
        assert len(go) == 1 and go[0][5] == "m1" and all(abs(int(v)) <= 5 for v in go[0][1:3]), go
        assert back.observed["forward_m"] == pytest.approx(-0.3, abs=0.06)
        assert back.observed["right_m"] == pytest.approx(0.0, abs=0.06)
        truth = drone.tello.truth()
        assert (truth["x"], truth["y"]) == (pytest.approx(0.0, abs=0.06), pytest.approx(0.0, abs=0.06))
        x, y = drone.position()  # from what the drone moved, not where the plan had it
        assert (x, y) == (pytest.approx(truth["x"], abs=0.04), pytest.approx(truth["y"], abs=0.04))
    finally:
        drone.land()
        drone.close()


def test_a_takeoff_forgets_the_last_flights_path(drone):
    drone.pad_spot = (1, 0.5, 0.0)
    drone.tello.lay_pads(None)  # and no pad under this one to start a path from
    drone.takeoff()  # the driver's own: a plan would start without a path anyway
    assert drone.pad_spot is None
    drone.land()


def test_a_pad_go_climb_past_the_altitude_limit_is_refused(drone):
    fly(drone, "tk(1);")
    drone.max_height_m = 0.9
    fix = drone.pad_fix(wait_s=PAD_WAIT_S)
    with pytest.raises(DroneError, match="altitude limit"):
        drone.go_on_pad(1, 0.0, 0.0, fix.z, 0.0, 0.0, up=0.15)
    assert not any(c.startswith("go ") for c in drone.tello.log)
    drone.land()


def test_a_new_plan_starts_from_where_the_drone_is(drone):
    fly(drone, "tk(1);")
    truth = drone.tello.truth()
    drone.tello.teleport(x_m=truth["x"], y_m=truth["y"] + 0.15)  # 0.15 m right of the first plan's spot
    move = by_command(fly(drone, "mf(0.3);"))["mf(0.3);"]
    assert move.status == "verified" and not move.corrected, move.reason
    assert "plan's path" not in move.reason and not any(c.startswith("go ") for c in drone.tello.log)
    drone.land()


def test_moves_with_no_pad_in_view_carry_the_plans_path_on_from_the_yaw(drone):
    """0.5 m forward ends between pads 1 and 2, out of view of both: the next move begins with no
    reading, and the plan's path goes on along the heading the yaw gives."""
    fly(drone, "tk(1);mf(0.5);mf(0.5);")
    assert drone.pad_spot is not None
    pad, x, y = drone.pad_spot
    assert (pad, x, y) == (1, pytest.approx(1.0, abs=0.01), pytest.approx(0.0, abs=0.01))
    drone.land()


def test_the_plans_path_turns_with_the_drone(drone):
    fly(drone, "tk(1);tcw(90);")
    ref = executor._plan_ref(drone, None)  # no reading: the heading comes from the yaw
    assert (ref.pad, ref.x, ref.y) == (1, 0.0, 0.0)
    assert ref.heading == pytest.approx(90, abs=4)
    fly(drone, "mf(0.3);")  # a new plan: from the drone's own reading, at the heading on the pads
    pad, x, y = drone.pad_spot
    assert pad == 1 and x == pytest.approx(0.0, abs=0.06) and y == pytest.approx(-0.3, abs=0.06)
    drone.land()


def test_with_the_pad_yaw_sign_unknown_a_short_move_is_measured_but_not_corrected():
    drone = pad_drone(Sim(reach=0.6))
    try:
        results = fly(drone, "tk(1);mf(1);ld;")
        assert [r.status for r in results] == ["verified", "deviated"]
        assert "not known yet" in results[1].reason and corrections(drone) == 0
        assert drone.flying
    finally:
        drone.land()
        drone.close()


def test_with_the_pad_yaw_sign_unknown_a_miss_within_the_tolerance_passes():
    drone = pad_drone(Sim(reach=0.85))
    try:
        move = by_command(fly(drone, "tk(1);mf(1);ld;"))["mf(1);"]
        assert move.status == "verified" and not move.corrected, move.reason
        assert move.observed["forward_m"] == pytest.approx(0.85, abs=0.07) and corrections(drone) == 0
    finally:
        drone.close()


def test_the_position_estimate_follows_the_pads():
    drone = pad_drone(Sim(reach=0.6), sign=-1)
    try:
        fly(drone, "tk(1);mf(1);")
        truth = drone.tello.truth()
        x, y = drone.position()
        assert (x, y) == (pytest.approx(truth["x"], abs=0.05), pytest.approx(truth["y"], abs=0.05))
    finally:
        drone.close()


def test_a_correction_that_overshoots_still_deviates():
    drone = pad_drone(Sim(reach=0.6, go_reach=1.8), sign=-1)
    try:
        results = fly(drone, "tk(1);mf(1);ld;")
        assert [r.status for r in results] == ["verified", "deviated"]
        assert results[1].corrected and "from the target" in results[1].reason
        assert results[1].observed["forward_m"] == pytest.approx(1.32, abs=0.08)  # after the correction
        assert re.fullmatch(r"mb\(0\.[23]\d?\);", results[1].left)  # for the planner, if it is asked to go on
    finally:
        drone.land()
        drone.close()


def test_a_correction_with_no_pad_in_view_after_it_reports_no_stale_reading():
    drone = pad_drone(Sim(reach=0.6, after_go=lambda sim: sim.lay_pads(None)), sign=-1)
    try:
        results = by_command(fly(drone, "tk(1);mf(1);ld;"))
        move = results["mf(1);"]
        assert move.status == "unverified" and move.corrected
        assert "not measured after that: no mission pad was in view" in move.reason
        assert "forward_m" not in move.observed  # the reading from before the correction is not shown
    finally:
        drone.close()


def test_a_miss_too_large_to_trust_is_not_corrected_and_stops_the_plan():
    # Settings say the pads are 1.5 m apart; on the floor they are 0.5 m apart.
    drone = pad_drone(spacing=1.5, sim_spacing=0.5, sign=-1)
    try:
        results = fly(drone, "tk(1);mf(0.5);mf(0.5);ld;")
        assert [r.status for r in results] == ["verified", "deviated"]
        assert "not corrected" in results[1].reason and results[1].left is None
        assert corrections(drone) == 0
        assert drone.flying  # it hovers where it is
    finally:
        drone.land()
        drone.close()


def test_a_drone_knocked_round_during_a_move_is_not_corrected():
    drone = pad_drone(Sim(reach=0.6, spin=40), sign=-1)
    try:
        results = fly(drone, "tk(1);mf(1);ld;")
        assert [r.status for r in results] == ["verified", "deviated"]
        assert "turned 40° during the move" in results[1].reason and corrections(drone) == 0
        assert "forward_m" not in results[1].observed
    finally:
        drone.land()
        drone.close()


def lose_reply(drone, monkeypatch, lost: str, *, runs: bool):
    """The reply to `lost` never arrives. With `runs` the drone flies it anyway."""
    send = drone.tello.send_control_command

    def weak_link(command, timeout=7):
        if command != lost:
            return send(command, timeout)
        if runs:
            send(command, timeout)
        raise Exception(f"Aborting command '{command}'. Did not receive a response after {timeout} seconds")

    monkeypatch.setattr(drone.tello, "send_control_command", weak_link)


def test_a_move_whose_reply_is_lost_counts_when_the_pads_show_it(monkeypatch):
    """The real TT flew forward 70 from pad 1 to pad 2, but its "ok" never came (2026-12-22)."""
    drone = pad_drone(Sim(slide=(0, 15)), sign=-1)  # and drifted right on the way, as it did
    try:
        lose_reply(drone, monkeypatch, "forward 100", runs=True)
        results = fly(drone, "tk(1);mf(1);mb(1);ld;")
        assert [r.status for r in results] == ["verified"] * 4, [r.reason for r in results]
        move = results[1]
        assert move.reason.startswith("The drone sent no reply, but the pads show the move finished. "
                                      "Mission pads 1→2: moved")
        assert move.corrected and move.observed["right_m"] == pytest.approx(0, abs=0.07)
        assert drone.tello.log.count("forward 100") == 1  # never resent
    finally:
        drone.close()


def test_the_position_estimate_follows_a_move_whose_reply_is_lost(drone, monkeypatch):
    lose_reply(drone, monkeypatch, "forward 100", runs=True)
    fly(drone, "tk(1);mf(1);")
    assert drone.position() == (pytest.approx(1.0, abs=0.1), pytest.approx(0.0, abs=0.1))
    drone.land()


@pytest.mark.parametrize("code, command", [("mf(1);", "forward 100"), ("mf(0.2);", "forward 20"),
                                           ("go(1,1,0);", "go 100 -100 0 50")])
def test_a_move_the_drone_never_got_stops_the_plan(drone, monkeypatch, code, command):
    lose_reply(drone, monkeypatch, command, runs=False)
    results = fly(drone, f"tk(1);{code}ld;")
    assert [r.status for r in results] == ["verified", "failed"]
    assert "sent no reply within" in results[1].reason and "the pads show it moved 0.0" in results[1].reason
    assert command not in drone.tello.log and corrections(drone) == 0 and drone.flying
    drone.land()


def test_a_move_cut_short_with_no_reply_stops_the_plan(monkeypatch):
    drone = pad_drone(Sim(reach=0.75), sign=-1)
    try:
        lose_reply(drone, monkeypatch, "forward 100", runs=True)
        results = fly(drone, "tk(1);mf(1);ld;")
        assert results[-1].status == "failed" and "the pads show it moved 0.7" in results[-1].reason
        assert corrections(drone) == 0 and drone.flying
    finally:
        drone.land()
        drone.close()


@pytest.mark.parametrize("code, command, where", [("mf(1.5);", "forward 150", "after it"),
                                                  ("mf(1.5);mb(1.5);", "back 150", "at the start")])
def test_a_lost_reply_with_no_pad_to_show_the_move_stops_the_plan(drone, monkeypatch, code, command, where):
    lose_reply(drone, monkeypatch, command, runs=True)
    move = fly(drone, f"tk(1);{code}ld;")[-1]
    assert move.status == "failed" and move.reason.endswith(f"no mission pad was in view {where}")
    assert drone.flying
    drone.land()


def test_a_lost_reply_without_pads_stops_the_plan(drone, monkeypatch):
    drone.mission_pads = False
    lose_reply(drone, monkeypatch, "forward 100", runs=True)
    move = fly(drone, "tk(1);mf(1);ld;")[-1]
    assert move.status == "failed" and move.reason.startswith("forward 100: the drone sent no reply")
    drone.land()


def test_a_hold_while_a_lost_reply_is_judged_flies_nothing(monkeypatch):
    drone = pad_drone(Sim(slide=(0, 15)), sign=-1)
    try:
        lose_reply(drone, monkeypatch, "forward 100", runs=True)
        cancel = hold_at_pad_fix(drone, monkeypatch, 3)
        results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
        assert results[-1].status == "cancelled" and corrections(drone) == 0
    finally:
        drone.land()
        drone.close()


def test_no_pad_at_the_end_leaves_the_move_unverified(drone):
    drone.pad_search = False  # as on the TT; see test_pad_search.py for the simulator
    results = by_command(fly(drone, "tk(1);mf(1.5);mb(1.5);ld;"))
    assert results["mf(1.5);"].status == "unverified"
    assert "no mission pad was in view at the end" in results["mf(1.5);"].reason
    assert results["mb(1.5);"].status == "unverified"
    assert "no mission pad was in view at the start" in results["mb(1.5);"].reason
    assert results["ld;"].status == "verified"


@pytest.mark.parametrize("packets", ["cached", "one"])
def test_a_pad_packet_that_is_not_a_reading_now_is_not_used(monkeypatch, packets):
    """Pad 1 in a packet 0.35 m behind the drone, which is 0.6 m on and over no pad. "cached": the
    packet was in hand before the end of the move was read, and no newer one comes (the TT's latest
    can be from the move, over the pad it is leaving). "one": it comes after, but the packets after
    it show no pad, so it is no reading in a row. Either way it must not count, or a correction
    flies that is not needed."""
    drone = pad_drone(spacing=2.0, sign=-1)  # nothing in view 0.6 m out
    state = drone.tello.get_current_state
    script = []  # the packets the end-of-move reading gets, then the simulator's own

    def packet():
        return script.pop(0) if script else state()

    fix = drone.pad_fix
    calls = []

    def end_fix_gets_the_script(**options):
        calls.append(options)
        if len(calls) != 3:  # takeoff, start, end of the move
            return fix(**options)
        now = state()
        leaving = {**now, "mid": 1, "x": 35, "y": 0, "z": 100, "mpry": "0,0,0"}
        script[:] = [leaving] * 10_000 if packets == "cached" else [now, leaving]
        try:
            return fix(**options)
        finally:
            script.clear()

    monkeypatch.setattr(drone.tello, "get_current_state", packet)
    monkeypatch.setattr(drone, "pad_fix", end_fix_gets_the_script)
    try:
        results = by_command(fly(drone, "tk(1);mf(0.6);ld;"))
        assert results["mf(0.6);"].status == "unverified", results["mf(0.6);"].reason
        assert "no mission pad was in view at the end" in results["mf(0.6);"].reason
        assert corrections(drone) == 0
    finally:
        drone.close()


def test_a_pad_reading_the_tt_repeats_is_no_new_reading(monkeypatch):
    """In flight the TT's pad fields stayed the same for 2 s while the drone moved, and for 5 s after
    it landed off the pad, in packets whose other fields changed. Here, after mf(0.3) from pad 1, the
    pad fields still say where the move began: counted, they would show a 0.3 m miss and fly a `go`."""
    drone = pad_drone(sign=-1)
    state = drone.tello.get_current_state
    frozen, ticks = {}, iter(range(10**9))

    def packet():
        now = state()
        return {**now, **frozen, "time": next(ticks)} if frozen else now  # new packets, old pad fields

    fix = drone.pad_fix
    calls = []

    def frozen_at_the_end(**options):
        calls.append(options)
        if len(calls) == 2:  # the start of the move: keep its pad fields
            result = fix(**options)
            frozen.update({k: v for k, v in state().items() if k in ("mid", "x", "y", "z", "mpry")})
            return result
        return fix(**options)

    monkeypatch.setattr(drone.tello, "get_current_state", packet)
    monkeypatch.setattr(drone, "pad_fix", frozen_at_the_end)
    try:
        results = by_command(fly(drone, "tk(1);mf(0.3);ld;"))
        assert results["mf(0.3);"].status == "unverified", results["mf(0.3);"].reason
        assert "no mission pad was in view at the end" in results["mf(0.3);"].reason
        assert corrections(drone) == 0
    finally:
        drone.close()


def test_a_pad_heading_that_disagrees_with_the_yaw_is_not_used(drone):
    """Pads whose yaw counts the other way from the one the driver takes: facing right, every pad
    reads 180° off. Those readings are not used, and the pads measure again once it faces ahead."""
    drone._pads.sign = 1
    results = by_command(fly(drone, "tk(1);mf(1);tcw(90);mf(1);tccw(90);mb(1);ld;"))
    assert results["mf(1);"].status == "unverified" and "read a heading 1" in results["mf(1);"].reason
    assert results["mb(1);"].status == "verified", results["mb(1);"].reason  # pad 3 to pad 4
    assert not any("do not measure moves this flight" in n for n in drone.notices)
    assert corrections(drone) == 0


def test_a_pad_laid_turned_is_caught_after_the_sign_is_learned_from_one_lying_right():
    drone = pad_drone(Sim(), turned={3: 180})
    try:
        # Facing right from pad 1, the move ends over pad 3, which lies the wrong way round.
        results = by_command(fly(drone, "tk(1);tcw(90);go(1,-1,0);ld;"))
        assert drone._pads.sign == -1  # learned over pad 1, which lay right
        assert results["go(1,-1,0);"].status == "unverified" and "pad 3" in results["go(1,-1,0);"].reason
        assert corrections(drone, plan_gos=1) == 0
    finally:
        drone.close()


def test_a_takeoff_off_the_rockets_waits_for_the_sign(drone):
    """With the pad yaw's sign unknown, a heading 30° off the rockets cannot be told from -30°."""
    drone.tello.teleport(yaw_deg=30)
    results = by_command(fly(drone, "tk(1);mf(0.3);ld;"))
    assert results["mf(0.3);"].status == "unverified" and "30° off" in results["mf(0.3);"].reason
    assert corrections(drone) == 0
    drone._pads.sign = -1  # once known, any heading will do
    drone.tello.teleport(yaw_deg=30)  # back over pad 1
    results = by_command(fly(drone, "tk(1);mf(0.3);ld;"))
    assert results["mf(0.3);"].status == "verified", results["mf(0.3);"].reason


def test_detection_the_drone_refuses_flies_without_pads(drone, monkeypatch):
    handle = drone.tello._handle
    monkeypatch.setattr(drone.tello, "_handle", lambda c: "error" if c == "mon" else handle(c))
    results = by_command(fly(drone, "tk(1);mf(1);ld;"))
    assert all(r.ok for r in results.values())
    assert "could not be turned on" in results["mf(1);"].reason
    assert any(n.startswith("Flying without mission pads") for n in drone.notices)


def test_detection_is_set_to_the_downward_camera_before_every_takeoff(drone):
    fly(drone, "tk(1);ld;")
    fly(drone, "tk(1);ld;")
    log = drone.tello.log
    assert log.count("mon") == log.count("mdirection 0") == log.count("takeoff") == 2


def test_a_hold_while_detection_is_turned_on_keeps_the_drone_on_the_ground(drone, monkeypatch):
    cancel = threading.Event()
    handle = drone.tello._handle

    def hold_during_mon(command):
        if command == "mon":
            cancel.set()
        return handle(command)

    monkeypatch.setattr(drone.tello, "_handle", hold_during_mon)
    results = fly(drone, "tk(1);ld;", cancel=cancel)
    assert [r.status for r in results] == ["cancelled"]
    assert "takeoff" not in drone.tello.log and not drone.flying


def test_a_hold_while_the_takeoff_pad_is_awaited_is_a_stop(drone, monkeypatch):
    cancel = hold_at_pad_fix(drone, monkeypatch, 1)
    results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
    assert [r.status for r in results] == ["cancelled"]
    assert results[0].reason.startswith("Took off. Stopped by the operator")
    assert drone._pads._anchor is None  # nothing anchored on a reading cut short
    assert not any(c.startswith("go ") for c in drone.tello.log)  # nor centred
    drone.land()


def test_a_hold_while_a_move_waits_to_begin_flies_nothing(drone, monkeypatch):
    cancel = hold_at_pad_fix(drone, monkeypatch, 2)
    results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
    assert [r.status for r in results] == ["verified", "cancelled"]
    assert not any(c.startswith("forward") for c in drone.tello.log)
    drone.land()


def test_a_hold_while_the_end_pad_is_awaited_corrects_nothing(monkeypatch):
    drone = pad_drone(Sim(reach=0.6), sign=-1)
    cancel = hold_at_pad_fix(drone, monkeypatch, 3)
    try:
        results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
        assert [r.status for r in results] == ["verified", "cancelled"]
        assert results[1].reason.startswith("Stopped by the operator")
        assert corrections(drone) == 0
    finally:
        drone.land()
        drone.close()


def test_a_hold_while_a_correction_is_checked_is_a_stop(monkeypatch):
    drone = pad_drone(Sim(reach=0.6), sign=-1)
    cancel = hold_at_pad_fix(drone, monkeypatch, 4)
    try:
        results = fly(drone, "tk(1);mf(1);ld;", cancel=cancel)
        assert [r.status for r in results] == ["verified", "cancelled"]
        assert results[1].corrected and results[1].reason.startswith("Stopped by the operator")
        assert "forward_m" not in results[1].observed
        truth = drone.tello.truth()
        assert drone.position() == (pytest.approx(truth["x"], abs=0.08), pytest.approx(truth["y"], abs=0.08))
    finally:
        drone.land()
        drone.close()
