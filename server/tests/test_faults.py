"""Injected simulator faults, and what the executor does about each."""
import threading
import time

import pytest

from conftest import speed
from drone_harness.drone import DroneError, Fault, SimTello, TelloDriver
from drone_harness.drone.faults import CLIMBS, MOVES, TURNS
from drone_harness.flight import compile_plan, execute


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2, noise=False), kind="sim", keepalive_s=speed(0.025),
                         time_scale=speed(0.005))
    driver.connect()
    driver.takeoff()
    yield driver
    driver.close()


def fly(drone, plan, fault=None, **options):
    if fault is not None:
        drone.tello.inject(fault)
    return execute(drone, compile_plan(plan), **options)


@pytest.mark.parametrize("plan, commands", [("tcw(90);", TURNS), ("mu(1);", CLIMBS), ("md(0.4);", CLIMBS)])
def test_a_command_lost_once_is_sent_again(drone, plan, commands):
    before = drone.tello.truth()
    report = fly(drone, plan, Fault("lost_command", commands))
    result = report.results[0]
    assert result.status == "verified" and result.resent and "sent again" in result.reason, result
    after = drone.tello.truth()
    assert abs(after["yaw"] - before["yaw"]) + abs(after["z"] - before["z"]) > 0.3
    assert drone.tello.fault_log and "never reached the drone" in drone.tello.fault_log[0]


@pytest.mark.parametrize("kind", ["lost_command", "lost_reply"])
def test_the_climb_after_a_takeoff_may_be_lost_too(drone, kind):
    fly(drone, "ld;")
    result = fly(drone, "tk(1.5);", Fault(kind, CLIMBS)).results[0]
    assert result.status == "verified" and "Took off" in result.reason and bool(result.resent) == (kind == "lost_command")
    assert drone.tello.truth()["z"] == pytest.approx(1.5, abs=0.1)


@pytest.mark.parametrize("plan, commands", [("tcw(90);", TURNS), ("mu(1);", CLIMBS)])
def test_a_command_lost_twice_fails_the_step_and_the_drone_hovers(drone, plan, commands):
    report = fly(drone, plan + "ld;", Fault("lost_command", commands, times=2))
    assert report.failed is report.results[0] and "sent twice" in report.failed.reason
    assert len(report.results) == 1 and drone.tello.truth()["flying"]


@pytest.mark.parametrize("plan, commands, axis, end", [("tcw(90);", TURNS, "yaw", 90), ("mu(1);", CLIMBS, "z", 1.8)])
def test_a_lost_reply_is_settled_by_telemetry_and_nothing_is_sent_again(drone, plan, commands, axis, end):
    report = fly(drone, plan, Fault("lost_reply", commands))
    result = report.results[0]
    assert result.status == "verified" and not result.resent and "sent no reply" in result.reason
    assert drone.tello.truth()[axis] == pytest.approx(end, abs=0.05)


def test_a_short_turn_is_corrected_once_but_not_when_the_correction_falls_short_too(drone):
    once = fly(drone, "tcw(90);", Fault("short", TURNS)).results[0]
    assert once.status == "verified" and once.corrected
    twice = fly(drone, "tcw(90);", Fault("short", TURNS, times=2)).results[0]
    assert twice.status == "deviated" and twice.observed["residual_deg"] == pytest.approx(14.4, abs=1.5)


@pytest.mark.parametrize("plan, kind, commands, axis, end", [
    ("tcw(90);", "lost_command", TURNS, "yaw", 90), ("mu(1);", "lost_command", CLIMBS, "z", 1.8),
    ("tcw(90);", "short", TURNS, "yaw", 90), ("mu(1);", "short", CLIMBS, "z", 1.8)])
def test_with_more_fixes_a_step_is_tried_again_until_it_is_right(drone, plan, kind, commands, axis, end):
    fault = Fault(kind, commands, times=2, amount=0.4)
    result = fly(drone, plan, fault, fixes=3).results[0]
    assert result.status == "verified" and (result.resent if kind == "lost_command" else result.corrected), result
    assert drone.tello.truth()[axis] == pytest.approx(end, abs=2 if axis == "yaw" else 0.1)
    assert len(drone.tello.fault_log) == 2
    assert (result.resent, result.corrected) == ((2, 0) if kind == "lost_command" else (0, 2))  # each is counted


@pytest.mark.parametrize("kind, reason", [("lost_command", "sent 4 times"), ("short", "Heading")])
def test_the_fixes_run_out(drone, kind, reason):
    report = fly(drone, "tcw(90);ld;", Fault(kind, TURNS, times=20, amount=0), fixes=3)
    assert report.failed is report.results[0] and reason in report.failed.reason
    assert len(drone.tello.fault_log) == 4 and drone.tello.truth()["flying"]  # sent once, fixed three times


def test_a_short_sideways_move_cannot_be_noticed_without_pads(drone):
    result = fly(drone, "mf(1);", Fault("short", MOVES)).results[0]
    assert result.status == "unverified"  # it says so rather than claiming the move was right
    assert drone.tello.truth()["x"] == pytest.approx(0.6, abs=0.02)


@pytest.mark.parametrize("fixes, status", [(1, "deviated"), (3, "verified")])
def test_a_move_pushed_twice_needs_a_second_correction(fixes, status):
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=speed(0.025), time_scale=speed(0.005))
    driver.mission_pads = True
    driver.tello.lay_pads(1.0)
    driver.connect()
    assert execute(driver, compile_plan("tk(1);")).success
    driver.tello.inject(Fault("push", MOVES, times=2, amount=0.4))
    result = execute(driver, compile_plan("mf(1);"), fixes=fixes).results[0]
    assert result.status == status and result.corrected, result
    assert (abs(driver.tello.truth()["y"]) < 0.2) == (status == "verified")
    driver.close()


def test_a_push_during_a_move_is_made_up_with_mission_pads():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=speed(0.025), time_scale=speed(0.005))
    driver.mission_pads = True
    driver.tello.lay_pads(1.0)
    driver.connect()
    assert execute(driver, compile_plan("tk(1);")).success
    driver.tello.inject(Fault("push", MOVES, amount=0.3))
    result = execute(driver, compile_plan("mf(1);")).results[0]
    assert result.status == "verified" and result.corrected, result
    assert abs(driver.tello.truth()["y"]) < 0.2
    driver.close()


def test_noise_disturbs_the_readings_and_not_the_drone():
    readings = []
    for _ in range(2):  # the same seed gives the same errors, however often the state is read
        sim = SimTello(time_scale=0, seed=5, noise=False)
        sim.connect()
        sim.send_control_command("takeoff")
        sim.inject(Fault("noise", amount=2))
        row = []
        for command in ("cw 90", "up 50", "cw 90"):
            sim.send_control_command(command)
            row.append((sim.get_yaw(), sim.get_height()))
        assert sim.truth()["yaw"] == 180 and sim.truth()["z"] == pytest.approx(1.3)
        readings.append(row)
    assert readings[0] == readings[1] and readings[0][2] != (180, 130)


def test_faults_only_hit_the_commands_they_name(drone):
    report = fly(drone, "mf(1);tcw(90);tcw(90);", Fault("short", TURNS))
    assert [r.corrected for r in report.results] == [False, True, False]


def test_open_loop_flies_on_after_a_fault(drone):
    report = fly(drone, "tcw(90);mf(1);ld;", Fault("lost_command", TURNS), check=False)
    assert report.success and {r.status for r in report.results} == {"unverified"}
    truth = drone.tello.truth()
    assert truth["yaw"] == 0 and truth["x"] == pytest.approx(1, abs=0.02) and not truth["flying"]


def test_open_loop_flies_a_plan_like_the_checked_one_without_faults(drone):
    plan = "tk(1.5);mf(1);tccw(90);go(0.5,0.5,-0.5);o;mu(0.5);mb(0.5);rtl;"
    assert execute(drone, compile_plan(plan), check=False).success
    truth = drone.tello.truth()
    assert not truth["flying"] and truth["yaw"] == 0
    assert (truth["x"], truth["y"]) == (pytest.approx(0, abs=0.05), pytest.approx(0, abs=0.05))


def test_open_loop_is_refused_on_the_real_drone(drone):
    drone.kind = "tt"
    try:
        with pytest.raises(DroneError, match="simulator only"):
            execute(drone, compile_plan("ld;"), check=False)
    finally:
        drone.kind = "sim"


def test_hold_ends_the_wait_for_a_reply_that_is_not_coming():
    driver = TelloDriver(SimTello(time_scale=0.5, seed=2), kind="sim", keepalive_s=1, time_scale=0.5)
    driver.connect()
    driver.takeoff()
    driver.tello.inject(Fault("lost_command", TURNS))
    cancel, out = threading.Event(), []
    thread = threading.Thread(target=lambda: out.append(execute(driver, compile_plan("tcw(90);"), cancel=cancel)))
    thread.start()
    time.sleep(0.3)  # waiting out the 8 s (4 s here)
    started = time.monotonic()
    cancel.set()
    driver.halt()
    thread.join(timeout=5)
    assert time.monotonic() - started < 1 and out[0].results[0].status == "cancelled"
    assert driver.tello.log.count("cw 90") == 0  # and it is not sent again
    driver.close()


def test_a_real_time_wait_does_not_drain_an_accelerated_battery():
    sim = SimTello(time_scale=speed(0.01), seed=1)
    sim.connect()
    sim.send_control_command("takeoff")
    sim.get_battery()  # counts the takeoff
    before = sim._battery
    with sim.real_time():
        time.sleep(0.3)
    real = before - sim._battery
    time.sleep(30 * speed(0.01))
    sim.get_battery()
    assert real < 0.2 and before - real - sim._battery > 4  # 0.3 s of flight against 30 s


def test_unknown_faults_are_refused():
    with pytest.raises(ValueError):
        Fault("gremlins")
    with pytest.raises(ValueError):
        Fault("short", times=0)
