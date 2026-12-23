import threading
import time

import pytest

from conftest import speed
from drone_harness.drone import DroneError, Fault, SimTello, TelloDriver
from drone_harness.drone.faults import TURNS
from drone_harness.flight import Envelope, PlanError, PoseState, check_plan, compile_plan, execute


def rendered(code):
    return "".join(step.rendered for step in compile_plan(code))


def test_compiles_loops_and_high_level_skills():
    assert rendered("tk(1);sq(1);ld;") == "tk(1);" + "mf(1);tcw(90);" * 4 + "ld;"
    assert rendered("tk;2{mf(0.5);hv(1)};") == "tk(1);mf(0.5);hv(1);mf(0.5);hv(1);"
    assert len(compile_plan("tk(1);crc(1);")) == 21


def test_splits_long_moves_for_the_tt():
    assert rendered("tk(1);mf(8);") == "tk(1);mf(4);mf(4);"


def test_log_text_is_not_parsed_as_commands():
    steps = compile_plan('l("Which way; left or right?");')
    assert [s.name for s in steps] == ["l"]
    assert steps[0].args == ("Which way; left or right?",)


@pytest.mark.parametrize("code", ["fly(2);", "_1=3;", "?1>0{mf(1)};", "mf(abc);", "tk(1", "60{hv(1)};" * 5,
                                  "50{" * 8 + "}" * 8 + "ld;", "tk(1);2{;};ld;", "tk(1);circlen(1,1e999);"])
def test_rejects_invalid_plans(code):
    with pytest.raises(PlanError):
        compile_plan(code)


@pytest.mark.parametrize("code, message", [
    ("mf(1);", "take off first"),
    ("tk(1);mu(3);", "above"),
    ("tk(1);md(0.9);", "use ld"),
    ("tk(1);mf(4);tcw(90);mf(4);", "beyond"),
    ("tk(1);mf(0.1);", "0.2"),
    ("tk(1);mf(4);ld;tk(1);mb(8);", "beyond"),           # 8 m from the second takeoff
    ("tk(1);mf(4);ld;tk(1);mf(4);", "beyond"),           # 8 m from the first
    ("tk(1);tcw(90);ld;tk(1);mf(1);o;mf(4.9);", "beyond"),  # `o` faces the second takeoff's heading
])
def test_envelope_rejects_unsafe_plans(code, message):
    with pytest.raises(PlanError, match=message):
        check_plan(compile_plan(code), PoseState(), Envelope())


def test_envelope_tracks_heading():
    check = check_plan(compile_plan("tk(1);tcw(90);mf(2);"), PoseState(), Envelope())
    assert (round(check.final.x, 6), round(check.final.y, 6)) == (0, 2)


def test_a_second_takeoff_starts_a_new_frame():
    check = check_plan(compile_plan("tk(1);mf(2);tcw(90);ld;tk(1);mf(1);"), PoseState(), Envelope())
    assert (round(check.final.x, 6), round(check.final.y, 6), check.final.yaw) == (1, 0, 0)  # as the drone counts
    assert [round(v, 6) for v in check.path[-1]] == [2, 1, 1]  # from where the plan began


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=1), kind="sim", time_scale=speed(0.005))
    driver.connect()
    yield driver
    driver.close()


def test_executes_and_verifies_steps(drone):
    events = []
    report = execute(drone, compile_plan("tk(1.2);mf(1);tcw(90);mu(0.5);ld;"),
                     emit=lambda kind, **data: events.append((kind, data)))
    assert report.success
    assert [r.status for r in report.results] == ["verified", "unverified", "verified", "verified", "verified"]
    assert [k for k, _ in events].count("task.started") == 5
    assert not drone.flying


def test_return_to_launch_flies_home(drone):
    report = execute(drone, compile_plan("tk(1);mf(2);tcw(90);mf(1);rtl;"))
    assert report.success
    truth = drone.tello.truth()
    assert (truth["x"], truth["y"]) == pytest.approx((0, 0), abs=0.15)


def test_stops_at_failed_step(drone):
    drone.tello._battery = 30
    report = execute(drone, compile_plan("tk(1);flip(f);mf(1);"))
    assert not report.success
    assert report.failed.step.name == "flip"
    assert len(report.results) == 2


def test_cancel_before_next_step(drone):
    cancel = threading.Event()
    cancel.set()
    report = execute(drone, compile_plan("tk(1);ld;"), cancel=cancel)
    assert report.results[0].status == "cancelled"


@pytest.mark.parametrize("why", ["hold", "battery"])
def test_nothing_of_a_plan_is_sent_after_a_hold_or_at_the_landing_battery(drone, why):
    """The turn ends short as the hold or the low battery comes: neither its correction nor the next step is sent."""
    cancel = threading.Event()
    drone.tello.inject(Fault("short", TURNS))
    handle = drone.tello._handle

    def interrupted(command):
        reply = handle(command)
        if command == "cw 90":
            cancel.set() if why == "hold" else setattr(drone.tello, "_battery", 9)
        return reply

    drone.tello._handle = interrupted
    report = execute(drone, compile_plan("tk(1);tcw(90);mf(1);ld;"), cancel=cancel)
    after = [c for c in drone.tello.log[drone.tello.log.index("cw 90") + 1:] if not c.startswith(("EXT", "rc"))]
    if why == "hold":
        assert report.failed.status == "cancelled" and not after and drone.flying
    else:
        assert "landing level" in report.failed.reason and after == ["land"] and not drone.flying


def test_a_hold_as_a_command_is_about_to_be_sent_stops_it(drone):
    """Whatever the step waited for meanwhile: here the battery is read before each step."""
    drone.takeoff()
    cancel, battery = threading.Event(), drone.battery

    def held():
        cancel.set()
        return battery()

    drone.battery = held
    for plan in ("tcw(90);", "mf(1);", "mu(0.5);", "go(1,0,0);", "rtl;"):
        cancel.clear()
        assert execute(drone, compile_plan(plan), cancel=cancel).failed.status == "cancelled", plan
    assert drone.tello.truth()["z"] > 0.5 and not any(c.split()[0] in ("cw", "forward", "up", "go", "land")
                                                    for c in drone.tello.log)


def test_a_landing_step_is_not_sent_after_a_hold(drone):
    drone.takeoff()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(DroneError, match="stopped by the operator"):
        drone.land(cancel)
    assert drone.flying and "land" not in drone.tello.log
    drone.land()  # the operator's own
    assert not drone.flying


def test_descents_near_the_ground_are_refused_in_flight(drone):
    """tk(0.95) ends at the TT's own 0.8 m, as it climbs no less than 0.2 m, so 0.65 m down is too far."""
    drone.min_height_m = 0.3
    steps = compile_plan("tk(0.95);md(0.65);")
    check_plan(steps, PoseState(), Envelope())
    report = execute(drone, steps)
    assert report.failed.step.name == "md" and "too near the ground" in report.failed.reason
    assert drone.height() == pytest.approx(0.8, abs=0.1)
    with pytest.raises(DroneError, match="too near the ground"):
        drone.go(1, 0, -0.65)
    drone.move("down", 0.5)


def test_moves_out_of_the_flight_area_are_refused_in_flight(drone):
    """The plan was checked, but the drone may not be where or face the way the plan has it."""
    drone.max_radius_m = 2.0
    drone.takeoff()
    drone.move("forward", 2.0)
    for move in (lambda: drone.move("forward", 1.0), lambda: drone.go(1.0, 0.5, 0)):
        with pytest.raises(DroneError, match="outside the 2 m limit"):
            move()
    drone.move("back", 1.0)
    drone.set_position_estimate(4.0, 0.0)
    drone.move("back", 1.0)  # still outside, but on the way in


def test_flips_are_refused_unless_allowed():
    with pytest.raises(PlanError, match="flips are turned off"):
        check_plan(compile_plan("tk(1);flip(f);ld;"), PoseState(), Envelope())
    check_plan(compile_plan("tk(1);flip(f);ld;"), PoseState(), Envelope(allow_flips=True))


def _freeze_telemetry(drone, monkeypatch):
    """The state packets stop: the driver keeps the last one, and it grows old."""
    packet = drone.tello.get_current_state()
    monkeypatch.setattr(drone.tello, "get_current_state", lambda: packet)
    drone._state()
    drone._last_state_change -= 5


def test_old_telemetry_does_not_steer_the_climb_after_takeoff(drone, monkeypatch):
    # The last packet says 0 m. Flying from it would climb 1 m, then "correct" another 1 m.
    _freeze_telemetry(drone, monkeypatch)
    report = execute(drone, compile_plan("tk(1);mf(1);"))
    assert report.results[0].status == "failed" and "old readings" in report.results[0].reason
    assert len(report.results) == 1
    assert not any(command.startswith("up") for command in drone.tello.log)
    assert drone.tello.truth()["z"] < 1.2  # where the TT's own takeoff left it


def test_old_telemetry_stops_a_turn(drone, monkeypatch):
    assert execute(drone, compile_plan("tk(1);")).success
    _freeze_telemetry(drone, monkeypatch)
    report = execute(drone, compile_plan("tcw(90);"))
    assert report.results[0].status == "failed" and "old readings" in report.results[0].reason
    assert not any(command.startswith("cw") for command in drone.tello.log)


def test_climbs_past_the_altitude_limit_are_refused_in_flight(drone):
    drone.max_height_m = 1.5
    drone.takeoff()
    start = drone.height()
    with pytest.raises(DroneError, match="altitude limit"):
        drone.move("up", 1.5 - start + 0.3)
    with pytest.raises(DroneError, match="altitude limit"):
        drone.go(0.5, 0, 1.5 - start + 0.3)
    assert drone.height() == pytest.approx(start, abs=0.05)
    drone.move("up", 0.3)  # inside the limit
    assert drone.height() == pytest.approx(start + 0.3, abs=0.1)


def test_a_lost_takeoff_reply_leaves_the_drone_landable(drone, monkeypatch):
    sim = drone.tello
    send = sim.send_control_command

    def lose_the_takeoff_reply(command, timeout=7):
        send(command, timeout)
        if command == "takeoff":
            raise Exception("Aborting command 'takeoff'. Did not receive a response after 20 seconds")
        return True

    monkeypatch.setattr(sim, "send_control_command", lose_the_takeoff_reply)
    with pytest.raises(DroneError, match="treated as flying"):
        drone.takeoff()
    assert drone.flying and sim.truth()["flying"]
    drone.land()  # /land works, so does the keepalive
    assert not sim.truth()["flying"]


def test_a_refused_takeoff_still_counts_as_landed(drone, monkeypatch):
    def refuse(command, timeout=7):
        raise Exception("Command 'takeoff' was unsuccessful. Latest response: 'error No valid imu'")

    monkeypatch.setattr(drone.tello, "send_control_command", refuse)
    with pytest.raises(DroneError, match="No valid imu") as error:
        drone.takeoff()
    assert "treated as flying" not in str(error.value)
    assert not drone.flying


def test_the_drone_lands_when_the_battery_reaches_the_landing_level(drone):
    assert execute(drone, compile_plan("tk(1);")).success
    drone.land_battery = 15
    drone.tello._battery = 14
    report = execute(drone, compile_plan("mf(1);tcw(90);"))
    assert report.results[0].status == "failed" and "landing level (15%)" in report.results[0].reason
    assert len(report.results) == 1
    assert not drone.flying and not drone.tello.truth()["flying"]
    assert not any(command.startswith("forward") for command in drone.tello.log)


def test_a_landing_step_still_runs_at_low_battery(drone):
    assert execute(drone, compile_plan("tk(1);")).success
    drone.land_battery = 15
    drone.tello._battery = 14
    report = execute(drone, compile_plan("ld;"))
    assert report.success and not drone.flying


def test_timeouts_reach_the_sdk_as_whole_seconds(drone, monkeypatch):
    """djitellopy refuses a float timeout before sending anything: the first climb on the real
    drone (`up 40` after takeoff, a 6.3 s timeout) failed that way, as would every move and turn."""
    with pytest.raises(TypeError, match="timeout"):
        drone.tello.send_control_command("command", timeout=7.5)
    drone.set_speed(30)
    timeouts = []
    send = drone.tello.send_control_command

    def record(command, timeout=7):
        timeouts.append((command, timeout))
        return send(command, timeout=timeout)

    monkeypatch.setattr(drone.tello, "send_control_command", record)
    drone.takeoff()
    drone.move("up", 0.4)       # 5 + 2 * 40 / 60 = 6.3 s
    drone.move("forward", 0.5)  # 5 + 2 * 50 / 30 = 8.3 s
    drone.rotate(45)            # 5 + 45 / 30 = 6.5 s
    assert all(type(timeout) is int for _, timeout in timeouts)
    assert {("up 40", 7), ("forward 50", 9), ("cw 45", 7)} <= set(timeouts)


def _comes_down_out_of_contact(drone):
    """The drone lands (or is switched off and on) without the driver hearing of it."""
    drone.tello.send_control_command("land")  # straight to the simulator, past the driver


def test_a_drone_that_came_down_out_of_contact_is_landed_on_reconnect(drone):
    drone.takeoff()
    _comes_down_out_of_contact(drone)
    assert drone.flying
    drone.reconnect()
    assert not drone.flying
    assert "out of contact" in drone.notices[-1]
    drone.takeoff()  # and it can fly again
    assert drone.flying


def test_land_on_a_drone_already_down_counts_as_landed(drone):
    drone.takeoff()
    _comes_down_out_of_contact(drone)
    drone.land()  # the drone itself refuses: "error Motor stop"
    assert not drone.flying
    assert "already on the ground" in drone.notices[-1]


def test_a_drone_still_in_the_air_stays_flying_on_reconnect(drone):
    drone.takeoff()
    drone.reconnect()
    assert drone.flying


def test_an_old_reading_of_the_ground_is_not_trusted(drone, monkeypatch):
    drone.takeoff()
    _comes_down_out_of_contact(drone)
    _freeze_telemetry(drone, monkeypatch)  # the last packet says 0 m, but it is old
    with pytest.raises(DroneError):
        drone.land()
    assert drone.flying  # unknown, so /land can still be tried


def test_a_hold_during_takeoff_skips_the_climb(drone, monkeypatch):
    """Esc while the TT takes off: it cannot abort the takeoff, but must not climb afterwards."""
    from drone_harness.flight.executor import run_step

    cancel = threading.Event()
    takeoff = drone.takeoff

    def takeoff_then_hold(cancel_=None):
        takeoff(cancel_)
        cancel.set()  # pressed while the takeoff was under way

    monkeypatch.setattr(drone, "takeoff", takeoff_then_hold)
    drone.tello.log.clear()
    result = run_step(drone, compile_plan("tk(1.5);")[0], cancel, lambda *args, **data: None)
    assert result.status == "cancelled" and "hovering" in result.reason
    assert drone.flying
    assert not any(command.startswith("up") for command in drone.tello.log)


def _surfaces(drone, monkeypatch, *, h_low_cm=40, table_cm=0, table_from_m=0.5, tof=None):
    """State packets as the TT sends them: in the air `h` reads `h_low_cm` low (it settles low during
    the takeoff), and a table `table_cm` high stands from `table_from_m` ahead of the takeoff point,
    under the ToF. `tof(packet)`, if given, replaces the ToF reading in the air."""
    state = drone.tello.get_current_state

    def packet():
        p = dict(state())
        truth = drone.tello.truth()
        if truth["flying"]:
            p["h"] -= h_low_cm
            if truth["x"] > table_from_m:
                p["tof"] -= table_cm
            if tof is not None:
                p["tof"] = tof(p)
        return p

    monkeypatch.setattr(drone.tello, "get_current_state", packet)


def test_takeoff_climbs_from_the_tof_height_not_the_low_h(drone, monkeypatch):
    """`h` reads 0.4 m low after the takeoff: a climb judged from it would end near 1.4 m."""
    _surfaces(drone, monkeypatch)
    report = execute(drone, compile_plan("tk(1);"))
    assert report.success
    assert drone.tello.truth()["z"] == pytest.approx(1.0, abs=0.15)
    heights = drone.heights()
    assert heights.best == heights.tof == pytest.approx(1.0, abs=0.15)
    assert heights.raw_h == pytest.approx(0.6, abs=0.15)
    assert drone.h_offset == pytest.approx(0.4, abs=0.05)
    assert heights.h == pytest.approx(heights.tof, abs=0.05)  # `h` corrected by the offset


def test_on_the_ground_the_tof_height_is_zero(drone):
    assert drone.height() == 0.0  # the ToF reads 10 cm with the drone on the floor


def test_a_tof_dropout_falls_back_to_the_corrected_h(drone, monkeypatch):
    """The ToF loses the floor mid-flight (6553): the low `h`, uncorrected, would read 0.4 m low and
    climb that much more."""
    dropped = threading.Event()
    _surfaces(drone, monkeypatch, tof=lambda p: 6553 if dropped.is_set() else p["tof"])
    assert execute(drone, compile_plan("tk(1);")).success
    dropped.set()
    assert drone.height() == pytest.approx(1.0, abs=0.15)
    report = execute(drone, compile_plan("mu(0.6);md(0.6);"))
    assert report.success
    assert drone.tello.truth()["z"] == pytest.approx(1.0, abs=0.2)
    assert [c for c in drone.tello.log if c.startswith(("up", "down"))][-2:] == ["up 60", "down 60"]


def test_a_tof_stuck_at_its_ground_reading_in_the_air_is_no_reading(drone, monkeypatch):
    """A covered ToF reads 10 cm in the air too. Taken as 0 m, tk(1) would climb 1 m, then 1 m more."""
    _surfaces(drone, monkeypatch, h_low_cm=0, tof=lambda p: 10)
    report = execute(drone, compile_plan("tk(1);"))
    assert report.success
    assert drone.tello.truth()["z"] < 1.2


def test_a_tof_that_stops_changing_is_not_corrected_after(drone, monkeypatch):
    """The ToF sticks at 0.8 m while the drone climbs: `h` and the ToF disagree, so no second climb."""
    _surfaces(drone, monkeypatch, tof=lambda p: 80)
    report = execute(drone, compile_plan("tk(1.5);mf(1);"))
    result = report.results[0]
    assert result.status == "deviated" and "a sensor is wrong" in result.reason and not result.corrected
    assert len(report.results) == 1  # it stops there and hovers
    assert drone.tello.truth()["z"] == pytest.approx(1.5, abs=0.15)


def test_a_table_under_the_drone_is_not_climbed_over(drone, monkeypatch):
    """Over a table the ToF height drops by the table's height: correcting it would climb that much."""
    _surfaces(drone, monkeypatch, table_cm=75)
    assert execute(drone, compile_plan("tk(1);")).success
    drone.tello.log.clear()
    report = execute(drone, compile_plan("mf(1);mb(1);"))
    result = report.results[0]
    assert result.status == "deviated" and "the surface under the drone rose" in result.reason
    assert not result.corrected and len(report.results) == 1  # it stops there and hovers
    assert not any(command.startswith("up") for command in drone.tello.log)
    assert drone.tello.truth()["z"] == pytest.approx(1.0, abs=0.15)


def _after_each_move(drone, monkeypatch, then):
    """Call `then` as each move ends."""
    move = drone.move

    def move_then(direction, distance):
        move(direction, distance)
        then()

    monkeypatch.setattr(drone, "move", move_then)


def _gappy_tof(drone, monkeypatch, **surfaces):
    """`_surfaces`, and `gap(n)`: the next n state reads in this thread have no ToF reading. The
    waits for the ToF get 1 s here: a few reads take far less, even on a slow machine."""
    main, left = threading.current_thread(), [0]

    def tof(packet):
        if left[0] and threading.current_thread() is main:
            left[0] -= 1
            return 6553
        return packet["tof"]

    _surfaces(drone, monkeypatch, tof=tof, **surfaces)
    monkeypatch.setattr("drone_harness.drone.driver.TOF_GAP_S", 200.0)
    monkeypatch.setattr("drone_harness.flight.executor.TOF_GAP_S", 200.0)
    return lambda n: left.__setitem__(0, n)


def test_a_tof_gap_as_a_move_ends_over_a_table_still_stops_the_plan(drone, monkeypatch):
    """Over an edge the ToF misses a packet or two. Judged from the first packet after the move,
    the step looked level and the plan flew on over the table (a real TT, 2026-12-21)."""
    gap = _gappy_tof(drone, monkeypatch, table_cm=40)
    assert execute(drone, compile_plan("tk(1);")).success
    _after_each_move(drone, monkeypatch, lambda: gap(4))
    report = execute(drone, compile_plan("mf(1);hv(1);"))
    result = report.results[0]
    assert result.status == "deviated" and "the surface under the drone rose" in result.reason
    assert len(report.results) == 1  # it stops there and hovers


def test_a_tof_gap_as_a_move_begins_still_finds_the_table(drone, monkeypatch):
    """Without a ToF reading as the move begins the surface check cannot run, and the plan would
    fly on over the table."""
    gap = _gappy_tof(drone, monkeypatch, table_cm=40)
    assert execute(drone, compile_plan("tk(1);")).success
    gap(6)  # the battery check, then the first readings of the move
    report = execute(drone, compile_plan("mf(1);hv(1);"))
    result = report.results[0]
    assert result.status == "deviated" and "the surface under the drone rose" in result.reason
    assert len(report.results) == 1


def test_a_tof_gap_just_after_takeoff_still_measures_the_h_offset(drone, monkeypatch):
    """Without it the offset was 0, so whenever the ToF missed later `h` stood in 0.4 m low, and a
    climb judged from it would end 0.4 m high."""
    gap = _gappy_tof(drone, monkeypatch)
    send = drone.tello.send_control_command

    def takeoff_then_gap(command, timeout=7):
        reply = send(command, timeout)
        if command == "takeoff":
            gap(3)
        return reply

    monkeypatch.setattr(drone.tello, "send_control_command", takeoff_then_gap)
    drone.takeoff()
    assert drone.h_offset == pytest.approx(0.4, abs=0.05)


def test_a_hold_while_waiting_for_the_tof_stops_without_a_correction(drone, monkeypatch):
    """Esc or /land while a step's end waits for the ToF: the step stops there, rather than finish
    the wait and then fly the correction `h` calls for (0.3 m up here)."""
    lost, cancel = threading.Event(), threading.Event()
    _surfaces(drone, monkeypatch, tof=lambda p: 6553 if lost.is_set() else p["tof"])
    state = drone.tello.get_current_state

    def sagging():
        packet = state()
        if lost.is_set():
            packet["h"] -= 30
        return packet

    monkeypatch.setattr(drone.tello, "get_current_state", sagging)
    assert execute(drone, compile_plan("tk(1);")).success
    _after_each_move(drone, monkeypatch, lambda: (lost.set(), cancel.set()))
    monkeypatch.setattr("drone_harness.flight.executor.TOF_GAP_S", 2000.0)  # 10 s here, unless cut short
    drone.tello.log.clear()
    started = time.monotonic()
    result = execute(drone, compile_plan("mf(1);"), cancel=cancel).results[0]
    assert result.status == "cancelled" and "Stopped by the operator" in result.reason
    assert time.monotonic() - started < 2
    assert not any(command.startswith(("up", "down")) for command in drone.tello.log)


def test_a_hold_while_a_step_waits_to_begin_flies_nothing(drone, monkeypatch):
    """Esc or /land while a step's start waits for the ToF: the wait ends, and the move is not sent
    (the `stop` the hold sends finds no command in flight to interrupt)."""
    lost, cancel = threading.Event(), threading.Event()

    def tof(packet):
        if lost.is_set():
            cancel.set()  # pressed during the wait
            return 6553
        return packet["tof"]

    _surfaces(drone, monkeypatch, tof=tof)
    assert execute(drone, compile_plan("tk(1);")).success
    monkeypatch.setattr("drone_harness.flight.executor.TOF_GAP_S", 2000.0)  # 10 s here, unless cut short
    lost.set()
    drone.tello.log.clear()
    started = time.monotonic()
    result = execute(drone, compile_plan("mf(1);"), cancel=cancel).results[0]
    assert result.status == "cancelled" and "Stopped before the move" in result.reason
    assert time.monotonic() - started < 2
    assert not any(command.startswith("forward") for command in drone.tello.log)


def test_a_hold_while_a_correction_is_checked_is_a_stop(drone, monkeypatch):
    """Esc or /land while the end of a correction waits for the ToF: the step is reported stopped,
    not finished (which would let the run count as completed)."""
    phase, cancel = ["level"], threading.Event()
    _surfaces(drone, monkeypatch, tof=lambda p: {"level": p["tof"], "low": p["tof"] - 25, "lost": 6553}[phase[0]])
    assert execute(drone, compile_plan("tk(1);")).success

    def after_move():
        phase[0] = "low" if phase[0] == "level" else "lost"
        if phase[0] == "lost":  # the correction's climb is done: pressed during its check
            cancel.set()

    _after_each_move(drone, monkeypatch, after_move)
    result = execute(drone, compile_plan("mf(1);"), cancel=cancel).results[0]
    assert result.corrected and result.status == "cancelled", result.reason


def test_an_emergency_stop_after_a_lost_takeoff_reply_is_not_undone(drone, monkeypatch):
    """The takeoff reply is lost and the ToF has no reading, so the takeoff waits for one. An
    emergency stop meanwhile must leave the drone not flying: as flying, it would get keepalives,
    and a `land` at shutdown."""
    lost = threading.Event()

    def tof(packet):
        if lost.is_set() and not drone.emergency_requested:
            drone.emergency()
        return 6553 if lost.is_set() else packet["tof"]

    _surfaces(drone, monkeypatch, tof=tof)
    send = drone.tello.send_control_command

    def lose_the_takeoff_reply(command, timeout=7):
        reply = send(command, timeout)
        if command == "takeoff":
            lost.set()
            raise Exception("Aborting command 'takeoff'. Did not receive a response after 20 seconds")
        return reply

    monkeypatch.setattr(drone.tello, "send_control_command", lose_the_takeoff_reply)
    monkeypatch.setattr(drone, "_on_the_ground", lambda: False)  # in the air: the emergency comes in the wait
    with pytest.raises(DroneError, match="emergency stop"):
        drone.takeoff()
    assert not drone.flying


def test_old_state_packets_do_not_count_as_recent_tof_readings(drone, monkeypatch):
    """When the packets stop, the last one (with a ToF reading) is read again and again: that must
    not keep the ToF counted as reading, or steps would wait for it."""
    assert execute(drone, compile_plan("tk(1);")).success
    monkeypatch.setattr("drone_harness.drone.driver.TOF_RECENT_S", 0.05)
    frozen = drone.tello.get_current_state()
    monkeypatch.setattr(drone.tello, "get_current_state", lambda: frozen)
    deadline = time.monotonic() + 0.2
    while time.monotonic() < deadline:
        drone.heights()
        time.sleep(0.01)
    assert not drone.tof_recent


def test_a_correction_is_judged_from_the_readings_just_before_it(drone, monkeypatch):
    """After a move the ToF reads 0.27 m low (something under the 0.3 m surface step) and the climb
    that corrects it loses the ToF. Judged from `h` at the start of the move instead of just before
    the climb, the climb that went right would read 0.27 m off."""
    phase = ["level"]
    _surfaces(drone, monkeypatch, tof=lambda p: {"level": p["tof"], "low": p["tof"] - 27, "lost": 6553}[phase[0]])
    assert execute(drone, compile_plan("tk(1);")).success
    phases = iter(["low", "lost"])
    _after_each_move(drone, monkeypatch, lambda: phase.__setitem__(0, next(phases)))
    drone.tello.log.clear()
    result = execute(drone, compile_plan("mf(1);")).results[0]
    assert result.corrected and result.status == "unverified" and "by `h`" in result.reason, result.reason
    assert len([command for command in drone.tello.log if command.startswith(("up", "down"))]) == 1


def test_the_surface_is_checked_again_after_a_correction(drone, monkeypatch):
    """The ToF reads 0.25 m low after a move, and only 0.15 m higher after the 0.25 m climb that
    corrects it (`h` rose 0.25 m): within the height tolerance, but the two disagree by 0.35 m."""
    phase = ["level"]
    _surfaces(drone, monkeypatch, tof=lambda p: p["tof"] - {"level": 0, "low": 25, "lagging": 35}[phase[0]])
    assert execute(drone, compile_plan("tk(1);")).success
    phases = iter(["low", "lagging"])
    _after_each_move(drone, monkeypatch, lambda: phase.__setitem__(0, next(phases)))
    report = execute(drone, compile_plan("mf(1);hv(1);"))
    result = report.results[0]
    assert result.corrected and result.status == "deviated", result.reason
    assert "by the end of the correction" in result.reason and len(report.results) == 1


def test_a_lasting_tof_gap_is_judged_from_h_at_both_ends(drone, monkeypatch):
    """A move that begins over a table (ToF 0.6 m) and ends with no ToF reading: the end's `h`
    (1.0 m) against the ToF target would descend by the table's height."""
    lost = threading.Event()
    _surfaces(drone, monkeypatch, table_cm=40, tof=lambda p: 6553 if lost.is_set() else p["tof"])
    assert execute(drone, compile_plan("tk(1);")).success
    execute(drone, compile_plan("mf(1);"))  # stops over the table
    _after_each_move(drone, monkeypatch, lost.set)
    drone.tello.log.clear()
    result = execute(drone, compile_plan("mb(1);")).results[0]
    assert result.status == "unverified" and "by `h`" in result.reason and not result.corrected
    assert not any(command.startswith(("up", "down")) for command in drone.tello.log)
    assert drone.tello.truth()["z"] == pytest.approx(1.0, abs=0.15)


def test_a_lasting_tof_gap_as_a_move_begins_does_not_climb_over_a_table(drone, monkeypatch):
    """No ToF reading at the start, even after the wait (so the target is `h`, 1.0 m), and the ToF
    over a table at the end (0.6 m): compared, they would climb by the table's height."""
    lost = threading.Event()
    _surfaces(drone, monkeypatch, table_cm=40, tof=lambda p: 6553 if lost.is_set() else p["tof"])
    assert execute(drone, compile_plan("tk(1);")).success
    lost.set()
    _after_each_move(drone, monkeypatch, lost.clear)
    drone.tello.log.clear()
    result = execute(drone, compile_plan("mf(1);")).results[0]
    assert result.status == "unverified" and "by `h`" in result.reason and not result.corrected
    assert not any(command.startswith(("up", "down")) for command in drone.tello.log)
    assert drone.tello.truth()["z"] == pytest.approx(1.0, abs=0.15)


def test_the_altitude_limit_is_judged_from_the_higher_reading(drone, monkeypatch):
    """Over a table the ToF reads low, but `h` (corrected at takeoff) still counts from the floor."""
    drone.max_height_m = 2.0
    _surfaces(drone, monkeypatch, table_cm=75)
    assert execute(drone, compile_plan("tk(1);")).success
    execute(drone, compile_plan("mf(1);"))  # stops over the table
    assert drone.height() < 0.4
    with pytest.raises(DroneError, match="altitude limit"):
        drone.move("up", 1.4)  # 1.65 m by the ToF, 2.4 m by the corrected `h` (2.0 m by `h` as sent)


def test_a_drone_just_above_a_shelf_is_not_taken_for_landed(drone, monkeypatch):
    """15 cm above a shelf the ToF alone looks like the ground: a lost `land` reply must not end the flight."""
    _surfaces(drone, monkeypatch, tof=lambda p: 15)
    drone.takeoff()
    send = drone.tello.send_control_command

    def lose_the_land_reply(command, timeout=7):
        if command == "land":
            raise Exception("Aborting command 'land'. Did not receive a response after 15 seconds")
        return send(command, timeout)

    monkeypatch.setattr(drone.tello, "send_control_command", lose_the_land_reply)
    with pytest.raises(DroneError):
        drone.land()
    assert drone.flying  # so /land can be tried again


def _lose(drone, monkeypatch, lost: str, *, runs: bool, times: int = 1000):
    """The reply to `lost` never arrives, as on a weak link, the first `times` times it is sent.
    With `runs`, the drone carries the command out anyway; without, the command never reaches it."""
    sim = drone.tello
    send = sim.send_control_command
    left = [times]

    def weak_link(command, timeout=7):
        if command == lost and left[0] > 0:
            left[0] -= 1
            if runs:
                send(command, timeout)
            raise Exception(f"Command '{command}' was unsuccessful for 2 tries. Latest response:\t"
                            f"'Aborting command '{command}'. Did not receive a response after {timeout} seconds'")
        return send(command, timeout)

    monkeypatch.setattr(sim, "send_control_command", weak_link)


def test_a_turn_whose_reply_is_lost_counts_when_the_heading_shows_it(drone, monkeypatch):
    """The real TT turned back from 89° to 0°, but its "ok" never came (2026-12-21)."""
    _lose(drone, monkeypatch, "ccw 90", runs=True)
    report = execute(drone, compile_plan("tk(1);tcw(90);tccw(90);ld;"))
    assert report.success
    turn = report.results[2]
    assert turn.status == "verified" and "sent no reply" in turn.reason
    assert not turn.corrected and not drone.flying


def test_a_turn_the_drone_never_got_twice_stops_the_plan(drone, monkeypatch):
    """The heading did not change: the command was lost, was sent once more and lost again."""
    _lose(drone, monkeypatch, "ccw 90", runs=False)
    report = execute(drone, compile_plan("tk(1);tcw(90);tccw(90);ld;"))
    turn = report.results[2]
    assert turn.status == "failed" and "did not get the command" in turn.reason
    assert "no reply within 8 s" in turn.reason
    assert len(report.results) == 3 and drone.flying
    assert drone.tello.log.count("ccw 90") == 0  # never resent


def test_a_lost_reply_is_told_apart_from_a_refusal(drone, monkeypatch):
    from drone_harness.drone import NoReply

    drone.takeoff()
    _lose(drone, monkeypatch, "up 50", runs=True)
    with pytest.raises(NoReply):
        drone.move("up", 0.5)


def test_a_land_the_drone_never_got_is_sent_again(drone, monkeypatch):
    """The real TT hovered 15 s after a lost `land` (2026-12-21): it is still where it was, so resend."""
    drone.takeoff()
    _lose(drone, monkeypatch, "land", runs=False, times=1)
    drone.land()
    assert not drone.flying and not drone.tello.truth()["flying"]
    assert "sent again" in drone.notices[-1]


def test_a_landing_whose_reply_is_lost_is_not_sent_again(drone, monkeypatch):
    drone.takeoff()
    drone.tello.log.clear()
    _lose(drone, monkeypatch, "land", runs=True, times=1)
    drone.land()
    assert not drone.flying and drone.tello.log.count("land") == 1
    assert "reply was lost" in drone.notices[-1]


def test_a_land_lost_twice_leaves_the_drone_flying_for_another_try(drone, monkeypatch):
    from drone_harness.drone import NoReply

    drone.takeoff()
    _lose(drone, monkeypatch, "land", runs=False)
    with pytest.raises(NoReply):
        drone.land()
    assert drone.flying and drone.tello.truth()["flying"]  # so /land can be typed again


def test_the_land_timeout_follows_the_height(drone, monkeypatch):
    timeouts = []
    send = drone.tello.send_control_command

    def record(command, timeout=7):
        timeouts.append((command, timeout))
        return send(command, timeout)

    drone.takeoff()  # to about 0.8 m: 5 + 3 * 0.8 = 7.4 s, sent as 8
    monkeypatch.setattr(drone.tello, "send_control_command", record)
    drone.land()
    assert timeouts == [("land", 8)]
