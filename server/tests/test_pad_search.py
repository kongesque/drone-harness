"""Looking for the mission pads when none is in view where a move should have ended (simulator only)."""
import math
import threading

import pytest

from conftest import speed
from drone_harness.drone import SimTello, TelloDriver
from drone_harness.drone.pads import PadFix, search_move, view_m
from drone_harness.flight import compile_plan, execute

SCALE = speed(0.005)


class Pushed(SimTello):
    """Ends the commands named in `after` off by (forward, right) metres, the first time each is sent."""

    def __init__(self, after: dict[str, tuple[float, float]]):
        super().__init__(time_scale=SCALE, seed=1)
        self.after, self.sent = dict(after), []

    def get_udp_video_address(self):  # a driver of the real drone asks for it
        return ""

    def _handle(self, command):
        reply = super()._handle(command)
        if command.split()[0] not in ("command", "keepalive", "battery?"):
            self.sent.append(command)
        forward, right = self.after.pop(command, (0, 0))
        yaw = math.radians(self._pose.yaw)
        with self._lock:
            self._pose.x += 100 * (forward * math.cos(yaw) - right * math.sin(yaw))
            self._pose.y += 100 * (forward * math.sin(yaw) + right * math.cos(yaw))
        return reply


@pytest.fixture
def fly():
    drivers = []

    def one(plan, after=None, *, missing=(), kind="sim", cancel=None, watch=None):
        sim = Pushed(after or {})
        sim.lay_pads(1.0)
        for pad in missing:
            del sim._pads[pad]
        driver = TelloDriver(sim, kind=kind, time_scale=SCALE)
        drivers.append(driver)
        driver.connect()
        driver.mission_pads, driver.pad_spacing_m = True, 1.0
        if watch is not None:
            watch(driver)
        return sim, execute(driver, compile_plan(plan), cancel=cancel).results

    yield one
    for driver in drivers:
        driver.close()


def off(sim, x, y):
    truth = sim.truth()
    return math.hypot(truth["x"] - x, truth["y"] - y)


def moves(sim):
    """The horizontal commands sent, without the trim of the takeoff."""
    return [c for c in sim.sent if c.split()[0] in ("forward", "back", "left", "right", "go") and not c.startswith("go 0 0 ")]


def test_the_view_grows_with_the_height_up_to_the_highest_reading():
    assert view_m(0.3) == pytest.approx(0.2) and view_m(1.2) == pytest.approx(0.5) and view_m(1.25) == 0


def test_the_search_goes_toward_the_middle_of_the_pads_at_the_drones_heading():
    over = lambda pad, x=0.0, y=0.0, heading=0.0: PadFix(pad, x, y, 0.0, 0.0, 0.0, heading)
    forward, right = search_move(over(1), 1.0, 1.0)
    assert forward == right == pytest.approx(0.333, abs=0.01)                                # pad 3 is ahead, right
    assert search_move(over(3), 1.0, 1.0) == (pytest.approx(-forward), pytest.approx(-forward))
    assert search_move(over(2, heading=90.0), 1.0, 1.0) == (pytest.approx(forward), pytest.approx(forward))
    assert search_move(over(2), 1.3, 1.0) is None                                                 # too high to read a pad
    assert search_move(over(2, x=0.5), 1.0, 1.0) is None                                          # not over a pad
    assert search_move(over(5), 1.0, 1.0) is None                                                 # not in the layout


@pytest.mark.parametrize("push", [(0.0, 0.47), (0.0, -0.47), (0.47, 0.0), (0.46, -0.46)])
def test_a_push_out_of_the_pads_view_is_found_and_made_up(fly, push):
    sim, results = fly("tk(1);mf(1);tcw(90);mf(1);", {"forward 100": push})
    assert [r.status for r in results] == ["verified"] * 4, results[1].reason
    assert results[1].corrected and "saw no pad there" in results[1].reason
    assert off(sim, 1, 1) < 0.2


def test_a_push_during_a_turn_is_made_up_by_the_next_move(fly):
    sim, results = fly("tk(1);mf(1);tcw(90);mf(1);", {"cw 90": (0.0, -0.47)})
    assert results[3].status == "verified" and results[3].corrected, results[3].reason
    assert off(sim, 1, 1) < 0.2


def test_a_push_too_large_to_trust_is_found_but_not_made_up(fly):
    sim, results = fly("tk(1);mf(1);ld;", {"forward 100": (0.0, -0.65)})
    assert [r.status for r in results] == ["verified", "deviated"]
    assert "more than 0.5 m off, so it was not corrected" in results[1].reason
    assert "0.6" in results[1].reason and len(moves(sim)) == 2  # the move, and one look


def test_a_drone_that_finds_no_pad_says_its_position_is_lost_and_stops(fly):
    sim, results = fly("tk(1);mf(1);mb(1);ld;", {"forward 100": (0.0, -1.3)})
    assert [r.status for r in results] == ["verified", "deviated"]
    assert results[1].reason.startswith("The position is lost: a mission pad should be in view")
    assert len(moves(sim)) == 3 and sim.truth()["flying"]  # the move and two looks, and it hovers


def test_a_missing_pad_is_told_from_a_push_by_the_pad_before_it(fly):
    sim, results = fly("tk(1);mf(1);mr(1);ld;", missing=[2])
    assert all(r.ok for r in results), [r.reason for r in results]
    assert results[1].status == "unverified" and results[2].status == "verified"
    assert off(sim, 1, 1) < 0.2


def test_with_only_the_first_pad_there_it_goes_back_to_that_one_and_flies_on(fly):
    sim, results = fly("tk(1);4{mf(1);tcw(90)};ld;", missing=[2, 3, 4])
    assert all(r.ok for r in results), [r.reason for r in results]
    assert off(sim, 0, 0) < 0.2


def test_a_look_too_short_for_the_drone_is_left_out(fly):
    """The pad it came from lies where the first look went, so the second would be a move of 5 cm."""
    sim, results = fly("tk(1);go(0.3,0.3,0);go(-0.3,-0.3,0);", {"go -30 30 0 50": (-1.0, 0.0)})
    assert results[2].status == "deviated" and results[2].reason.startswith("The position is lost")
    assert len(moves(sim)) == 3


def test_it_does_not_look_outside_the_flight_area(fly):
    def limit(driver):  # a takeoff 1 m behind pad 1: pad 4 is 1.41 m away, and the middle of the pads 1.58 m
        execute(driver, compile_plan("tk(1);mb(1);ld;"))
        driver.max_radius_m = 1.42

    sim, results = fly("tk(1);mf(1);mr(1);", {"right 100": (0.0, 0.6)}, watch=limit)
    assert results[2].status == "deviated"
    assert moves(sim)[3:] == ["go 0 100 0 50"]  # only back over pad 1, not on toward the middle


@pytest.mark.parametrize("plan", ["tk(1);mf(1.5);mb(0.5);", "tk(1.5);mf(1);", "tk(1);mf(1);mu(0.5);mr(1);"])
def test_a_move_not_meant_to_end_over_a_pad_in_view_is_followed_by_nothing(fly, plan):
    sim, results = fly(plan)
    assert all(r.ok for r in results)
    assert len(moves(sim)) == plan.count("(") - 1 - plan.count("mu(")


@pytest.mark.parametrize("push, missing", [((0.0, -0.47), []), ((0.0, 0.0), [2]), ((0.0, -1.3), [])])
def test_the_real_drone_is_sent_nothing_new(fly, push, missing):
    sim, results = fly("tk(1);mf(1);mb(1);ld;", {"forward 100": push}, missing=missing, kind="tt")
    assert moves(sim) == ["forward 100", "back 100"]
    assert results[1].status == "unverified" and "no mission pad was in view at the end" in results[1].reason
    assert results[2].status == "unverified" and "no mission pad was in view at the start" in results[2].reason


def test_a_hold_while_it_looks_flies_nothing_after_it(fly):
    cancel = threading.Event()

    def hold_at_the_look(driver):
        go = driver.go
        driver.go = lambda *a: (go(*a), cancel.set())

    sim, results = fly("tk(1);mf(1);ld;", {"forward 100": (0.0, -0.47)}, cancel=cancel, watch=hold_at_the_look)
    assert results[1].status == "cancelled" and len(moves(sim)) == 2 and sim.truth()["flying"]
