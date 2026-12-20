import threading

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
