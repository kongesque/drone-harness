import time

import pytest

from conftest import speed
from drone_harness.drone import DroneError, SimTello, TelloDriver


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.01), noise=False), kind="sim", keepalive_s=0.05)
    driver.connect()
    yield driver
    driver.close()


def test_moves_use_tello_sdk_commands_in_centimetres(drone):
    drone.takeoff()
    drone.move("forward", 1.5)
    drone.rotate(-90)
    drone.go(1, 0.5, 0)
    drone.land()
    motion = [c for c in drone.tello.log if not c.startswith(("EXT", "battery?"))]
    assert motion[-5:] == ["takeoff", "forward 150", "ccw 90", "go 100 -50 0 50", "land"]


def test_pose_estimate_matches_simulated_truth(drone):
    drone.takeoff()
    drone.move("forward", 2)
    drone.rotate(90)
    drone.move("forward", 1)
    x, y = drone.position()
    truth = drone.tello.truth()
    assert (x, y) == pytest.approx((truth["x"], truth["y"]), abs=0.01)
    assert drone.yaw() == pytest.approx(90, abs=1)
    assert drone.height() == pytest.approx(0.8, abs=0.01)


def test_rejects_moves_outside_tt_range(drone):
    drone.takeoff()
    with pytest.raises(DroneError):
        drone.move("forward", 0.1)
    with pytest.raises(DroneError):
        drone.move("forward", 6)
    with pytest.raises(DroneError):
        drone.rotate(0)


def test_motion_requires_flight(drone):
    with pytest.raises(DroneError, match="not flying"):
        drone.move("forward", 1)


def test_keepalive_prevents_auto_land():
    sim = SimTello(time_scale=speed(0.01), noise=False)
    driver = TelloDriver(sim, kind="sim", keepalive_s=0.05)
    driver.connect()
    driver.takeoff()
    time.sleep(40 * speed(0.01))  # 40 simulated seconds, beyond the drone's 15 s watchdog
    assert sim.truth()["flying"]
    assert "rc 0 0 0 0" in sim.log
    driver.close()


def test_simulator_auto_lands_without_commands():
    sim = SimTello(time_scale=speed(0.01), noise=False)
    sim.connect()
    sim.send_control_command("takeoff")
    time.sleep(20 * speed(0.01))  # 20 simulated seconds
    assert not sim.truth()["flying"]


def test_emergency_stops_motors(drone):
    drone.takeoff()
    drone.emergency()
    assert not drone.flying
    assert drone.tello.truth()["z"] == 0


def test_unsupported_expansion_does_not_enable_led_commands(monkeypatch):
    sim = SimTello(time_scale=speed(0.01))
    driver = TelloDriver(sim, kind="sim")
    send = sim.send_command_with_return

    def without_expansion(command, timeout=7):
        if command == "EXT version?":
            return "unknown command: EXT"
        return send(command, timeout)

    monkeypatch.setattr(sim, "send_command_with_return", without_expansion)
    try:
        driver.connect()
        assert not driver.expansion
    finally:
        driver.close()
    assert not any(command.startswith("EXT led") for command in sim.log)


def test_distinct_state_packets_with_the_same_readings_are_fresh(drone, monkeypatch):
    drone.kind = "tt"
    packet = drone.tello.get_current_state()
    monkeypatch.setattr(drone.tello, "get_current_state", lambda: packet)
    assert drone.telemetry()["fresh"]
    drone._last_state_change -= 3
    assert not drone.telemetry()["fresh"]
    packet = dict(packet)
    assert drone.telemetry()["fresh"]


def test_read_commands_do_not_reset_the_auto_land_timer():
    sim = SimTello(time_scale=speed(0.01), noise=False)
    sim.connect()
    sim.send_control_command("takeoff")
    for _ in range(20):  # 20 simulated seconds of battery? reads only
        sim.send_read_command("battery?")
        time.sleep(speed(0.01))
    assert not sim.truth()["flying"]


def test_halt_stops_a_move_part_way(drone):
    import threading
    drone.time_scale = drone.tello.time_scale = 0.05
    drone.takeoff()
    errors = []
    mover = threading.Thread(target=lambda: _capture(errors, drone.move, "forward", 5))
    mover.start()
    time.sleep(0.15)  # ~3 simulated seconds into a ~10.6 s move
    drone.halt()
    mover.join(timeout=2)
    assert errors and "stopped by the operator" in errors[0]
    truth = drone.tello.truth()
    assert 0.3 < truth["x"] < 4.5 and truth["flying"]
    assert drone.position()[0] == pytest.approx(truth["x"], abs=0.5)
    drone.land()  # the next command works after the stop
    assert not drone.tello.truth()["flying"]


def _capture(errors, fn, *args):
    try:
        fn(*args)
    except DroneError as exc:
        errors.append(str(exc))
