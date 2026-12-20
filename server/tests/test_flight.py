import threading
import time

import pytest

from drone_harness.drone import DroneError, SimTello, TelloDriver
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


@pytest.mark.parametrize("code", ["fly(2);", "_1=3;", "?1>0{mf(1)};", "mf(abc);", "tk(1", "60{hv(1)};" * 5])
def test_rejects_invalid_plans(code):
    with pytest.raises(PlanError):
        compile_plan(code)


@pytest.mark.parametrize("code, message", [
    ("mf(1);", "take off first"),
    ("tk(1);mu(3);", "above"),
    ("tk(1);md(0.9);", "use ld"),
    ("tk(1);mf(4);tcw(90);mf(4);", "beyond"),
    ("tk(1);mf(0.1);", "0.2"),
])
def test_envelope_rejects_unsafe_plans(code, message):
    with pytest.raises(PlanError, match=message):
        check_plan(compile_plan(code), PoseState(), Envelope())


def test_envelope_tracks_heading():
    check = check_plan(compile_plan("tk(1);tcw(90);mf(2);"), PoseState(), Envelope())
    assert (round(check.final.x, 6), round(check.final.y, 6)) == (0, 2)


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=0.005, seed=1), kind="sim")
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

    def takeoff_then_hold():
        takeoff()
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


def test_a_turn_the_drone_never_got_stops_the_plan(drone, monkeypatch):
    """The heading did not change: the command was lost, so the drone hovers and nothing is resent."""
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
