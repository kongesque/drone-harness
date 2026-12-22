"""Speed, acceleration, timing, and attitude checks with a deterministic clock."""
import math
from types import SimpleNamespace

import pytest

from drone_harness.drone.motion import MotionProfile
from drone_harness.drone import simulator


@pytest.mark.parametrize("distance,speed", [(20, 10), (20, 100), (100, 50), (500, 100), (1000, 10)])
def test_motion_never_exceeds_speed_or_acceleration(distance, speed):
    profile = MotionProfile(distance, speed, 60)
    samples = [profile.sample(profile.duration * i / 2000) for i in range(2001)]
    assert max(s.velocity for s in samples) <= speed + 1e-9
    assert max(abs(s.acceleration) for s in samples) <= 60 + 1e-9
    assert samples[0].position == 0 and samples[-1].position == distance
    assert all(a.position <= b.position for a, b in zip(samples, samples[1:]))
    # Actual distance per timestep also respects the cap, independent of reported velocity.
    dt = profile.duration / 2000
    assert max((b.position - a.position) / dt for a, b in zip(samples, samples[1:])) <= speed + 1e-9


def test_motion_has_stationary_startup_settling_and_symmetric_braking():
    profile = MotionProfile(100, 50, 60)
    assert profile.sample(profile.startup_s / 2).velocity == 0
    assert profile.sample(profile.duration - profile.settle_s / 2).velocity == 0
    halfway = profile.startup_s + profile.movement_s / 2
    assert profile.sample(halfway).position == pytest.approx(50)
    for t in (0.1, 0.5, 1):
        a = profile.sample(profile.startup_s + t)
        b = profile.sample(profile.startup_s + profile.movement_s - t)
        assert a.position + b.position == pytest.approx(100)
        assert a.velocity == pytest.approx(b.velocity)
        assert a.acceleration == pytest.approx(-b.acceleration)


def test_short_move_does_not_reach_cruise_speed():
    profile = MotionProfile(20, 100, 60)
    assert profile.peak_speed < 100
    assert profile.cruise_s == pytest.approx(0)
    assert MotionProfile(0, 50, 60).sample(10).position == 0


@pytest.mark.parametrize("distance,speed,acceleration", [(math.nan, 50, 60), (100, math.inf, 60), (-1, 50, 60), (100, 0, 60), (100, 50, -1)])
def test_invalid_motion_is_rejected(distance, speed, acceleration):
    with pytest.raises(ValueError):
        MotionProfile(distance, speed, acceleration)


@pytest.fixture
def flight(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(simulator, "time", SimpleNamespace(perf_counter=lambda: clock.now))
    sim = simulator.SimTello(time_scale=0, noise=False)
    sim.connect()
    sim.send_control_command("takeoff")
    sim.send_control_command("speed 50")
    sim.time_scale = 1.0
    samples = []
    durations = []

    def wait(duration):
        durations.append(duration)
        start = clock.now
        for i in range(501):
            clock.now = start + duration * i / 500
            samples.append(sim.truth())
        return False

    monkeypatch.setattr(sim._interrupt, "wait", wait)
    return sim, samples, durations


def test_one_metre_flight_at_default_speed_has_bounded_motion_and_tilt(flight):
    sim, samples, durations = flight
    sim.send_control_command("forward 100")
    assert durations[0] == pytest.approx(MotionProfile(100, 50, 60).duration)
    assert 3.5 < durations[0] < 4.5
    assert max(s["vx"] for s in samples) <= 0.5
    assert min(s["pitch"] for s in samples) < -1  # nose down to accelerate
    assert max(s["pitch"] for s in samples) > 1   # nose up to brake
    assert sim.truth()["pitch"] == 0
    assert sim.truth()["x"] == 1


def test_turning_changes_body_frame_for_banking(flight):
    sim, samples, _ = flight
    sim.send_control_command("cw 90")
    samples.clear()
    sim.send_control_command("right 100")
    assert max(s["roll"] for s in samples) > 1
    assert min(s["roll"] for s in samples) < -1
    assert max(abs(s["pitch"]) for s in samples) < 1e-6
    assert sim.truth()["x"] == pytest.approx(-1)


def test_diagonal_go_respects_vertical_and_total_speed_caps(flight):
    sim, samples, _ = flight
    sim.send_control_command("go 100 0 100 100")
    assert max(math.hypot(s["vx"], s["vy"], s["vz"]) for s in samples) <= 1.0
    assert max(s["vz"] for s in samples) <= sim.CLIMB_CM_S / 100 + 1e-9
    assert sim.truth()["z"] == pytest.approx(1.8)


def test_landing_interruption_does_not_teleport_to_the_floor(flight, monkeypatch):
    sim, _, _ = flight
    monkeypatch.setattr(sim._interrupt, "wait", lambda _: sim.send_command_without_return("stop"))
    assert sim.send_command_with_return("land") == "error Motion stopped"
    assert sim.truth()["z"] == pytest.approx(0.8)
    assert sim.truth()["flying"]


def test_flip_has_visible_rotation_and_finishes_level(flight):
    sim, samples, _ = flight
    sim.send_control_command("flip f")
    assert min(s["pitch"] for s in samples) < -300
    assert sim.truth()["pitch"] == 0 and sim.truth()["roll"] == 0
    assert sim.truth()["z"] == pytest.approx(0.8)
