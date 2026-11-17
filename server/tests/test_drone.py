import time

import pytest

from drone_harness.drone import DroneError, SimTello, TelloDriver


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=0.01, noise=False), kind="sim", keepalive_s=0.05)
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
    sim = SimTello(time_scale=0.01, noise=False)
    driver = TelloDriver(sim, kind="sim", keepalive_s=0.05)
    driver.connect()
    driver.takeoff()
    time.sleep(0.4)  # 40 simulated seconds, beyond the drone's 15 s watchdog
    assert sim.truth()["flying"]
    assert "battery?" in sim.log
    driver.close()


def test_simulator_auto_lands_without_commands():
    sim = SimTello(time_scale=0.01, noise=False)
    sim.connect()
    sim.send_control_command("takeoff")
    time.sleep(0.2)  # 20 simulated seconds
    assert not sim.truth()["flying"]


def test_emergency_stops_motors(drone):
    drone.takeoff()
    drone.emergency()
    assert not drone.flying
    assert drone.tello.truth()["z"] == 0
