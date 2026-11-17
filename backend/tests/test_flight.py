import threading

import pytest

from drone_harness.drone import SimTello, TelloDriver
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
