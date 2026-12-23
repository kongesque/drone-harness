"""Something stands in the way: the simulated front sensor, the ways around it, and the blocked-path test."""
import math

import pytest

from conftest import FakeLLM, speed
from test_mission import wait_idle
from drone_harness.api.bridge import ContractBridge
from drone_harness.drone import DroneError, SimTello, TelloDriver
from drone_harness.drone.simulator import Box
from drone_harness.eval.blocked import (LAYOUTS, MISSIONS, TESTS, WISHES, BlockedFlight, blocked_markdown, flights,
                                        grade_blocked, summarise_blocked)
from drone_harness.eval.feedback import FeedbackExperiment, LABELS, as_markdown, summarise
from drone_harness.eval.strict import reference_path
from drone_harness.flight.detour import detour
from drone_harness.flight.dsl import Envelope, PoseState, check_plan, compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner

AHEAD = Box(0, 0, 0, front=1.2, left=-0.4, right=0.4)
RIGHT_CLOSED = Box(0, 0, 0, front=1.2, left=-0.4, right=2.5)
PLAN = "tk(1);mf(3);ld;"


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2, noise=False), kind="sim", keepalive_s=speed(0.025),
                         time_scale=speed(0.005))
    driver.connect()
    driver.watch_front = True
    yield driver
    driver.close()


def fly(drone, *replies, strategy="llm_replan", box=AHEAD, plan=PLAN, **options):
    llm = FakeLLM(*replies)
    session = FlightSession(drone, planner=Planner(llm, model="m"), strategy=strategy, **options)
    bridge = ContractBridge(session)
    drone.tello.boxes = [box] if box else []
    session.submit_plan("Take off, go forward 3 m and land", plan)
    wait_idle(session)
    session.close()
    return session.run, llm, bridge


# ---- the box and the sensor --------------------------------------------------

def test_a_box_is_seen_along_the_heading_only():
    assert AHEAD.seen_from(0, 0, 1, 0) == pytest.approx(1.2) and AHEAD.seen_from(0.5, 0.3, 1, 0) == pytest.approx(0.7)
    assert AHEAD.seen_from(0, 0.5, 1, 0) is None and AHEAD.seen_from(0, 0, 1, 180) is None
    assert AHEAD.seen_from(0, 0, 3.1, 0) is None and AHEAD.seen_from(2, 0, 1, 180) == pytest.approx(0.5)
    assert AHEAD.seen_from(0, 0, 1, 10) == pytest.approx(1.2 / math.cos(math.radians(10)))
    turned = Box(1, 2, 90, front=1, left=-0.4, right=0.4)  # clockwise: to the right of the takeoff heading
    assert turned.place(1, 3) == (pytest.approx(1), pytest.approx(0)) and turned.place(0, 2)[1] == pytest.approx(1)
    assert turned.holds(1, 3.1, 1) and not turned.holds(1.5, 3.1, 1) and turned.holds(1.45, 3.1, 1, margin=0.1)


def test_the_sensor_reads_as_the_tts(drone):
    drone.takeoff()
    drone.tello.boxes = [AHEAD]
    assert drone.front_distance() == pytest.approx(1.2)
    drone.tello.boxes = [Box(0, 0, 0, front=1.3, left=-1, right=1)]
    assert drone.tello.send_command_with_return("EXT tof?") == "tof 8192" and drone.front_distance() is None
    drone._send = lambda *_, **__: "error"
    with pytest.raises(DroneError, match="sent no distance"):
        drone.front_distance()


def test_nobody_looks_ahead_unless_told_to(drone):
    drone.watch_front = TelloDriver(SimTello(), kind="sim").watch_front  # what a new driver has
    run, llm, _ = fly(drone)
    assert run.result == "completed" and not llm.requests and not any("tof?" in c for c in drone.tello.log)


# ---- flying ------------------------------------------------------------------

@pytest.mark.parametrize("metres", [0.2, 0.9, 1.0, 1.7, 3.0, 4.9])
def test_a_free_way_is_flown_whole(drone, metres):
    run, _, _ = fly(drone, box=None, plan=f"tk(1);mf({metres});ld;")
    assert run.result == "completed", run.summary
    assert drone.tello.truth()["x"] == pytest.approx(metres, abs=0.02)


def test_the_drone_stops_before_it_and_the_rules_fly_around(drone):
    run, llm, bridge = fly(drone, strategy="rule_based")
    assert run.result == "completed" and not llm.requests, run.summary
    # It sees the thing from the start, 1.2 m away, and flies nowhere before it has a way around.
    assert run.recoveries[0]["plan"] == "mr(1);mf(3);ml(1);ld;" and "in the way 1.20 m ahead" in run.recoveries[0]["failed"]["reason"]
    chosen = [(e["source"], e["kind"]) for e in bridge.events_after(0) if e["type"] == "correction.chosen"]
    assert chosen == [("rule", "replan")]
    truth = drone.tello.truth()
    assert (truth["x"], truth["y"]) == (pytest.approx(3, abs=0.05), pytest.approx(0, abs=0.05))


def test_the_rules_try_the_other_side_and_then_stop(drone):
    run, _, _ = fly(drone, strategy="rule_based", box=RIGHT_CLOSED)
    assert run.result == "completed" and [r["plan"] for r in run.recoveries] == [
        "mr(1);mf(3);ml(1);ld;", "ml(2);mf(3);mr(1);ld;"]
    assert drone.tello.truth()["y"] == pytest.approx(0, abs=0.05)


def test_a_wall_ends_the_flight_hovering(drone):
    run, _, _ = fly(drone, strategy="rule_based", box=Box(0, 0, 0, front=1.2, left=-3, right=3))
    assert run.result == "failed" and len(run.recoveries) == 2 and drone.tello.truth()["x"] < 0.9


def test_a_detour_out_of_the_flight_area_is_not_flown(drone):
    run, _, _ = fly(drone, strategy="rule_based", box=Box(0, 0, 0, front=1.2, left=-0.4, right=0.4),
                    envelope=Envelope(max_radius_m=3.05))
    assert run.result == "failed" and "way around cannot be flown" in run.summary
    assert not any(c.startswith("right") for c in drone.tello.log)


def test_open_loop_does_not_look():
    flight = BlockedFlight(MISSIONS[0], "blocked", 1, "open_loop")
    record = flight.fly(Planner(FakeLLM(), model="m"), time_scale=speed(0.02))
    assert "no_collision" in record["failed_checks"] and record["silent_failure"] and record["detected"] is None


def test_the_llm_hears_what_is_in_the_way_and_where_it_was_before(drone):
    run, llm, _ = fly(drone, "mr(1);mf(3);ml(1);ld;", "ml(2);mf(3);mr(1);ld;", box=RIGHT_CLOSED)
    assert run.result == "completed" and "replanned 2 times" in run.summary, run.summary
    first, second = (r["messages"] for r in llm.requests)
    assert '"way_ahead": "something is in the way 1.20 m ahead"' in first[1]["content"] and "# Something is in the way" in first[0]["content"]
    assert "blocked_before" not in first[1]["content"]
    assert "1.00 m to the left of here, on the line of the original plan" in second[1]["content"]
    # The simulator's own knowledge stays out of it.
    assert "2.5" not in second[1]["content"] and "box" not in second[1]["content"].lower()


def test_a_place_on_another_heading_is_not_part_of_it(drone):
    session = FlightSession(drone, planner=None)
    session._blocks = [PoseState(True, 0, 0, 1, 90)]
    assert session._blocked_before() == []
    session._blocks = [PoseState(True, 0, 0, 1, 0), PoseState(True, 0, 1.5, 1, 355)]
    assert session._blocked_before() == ["here, on the line of the original plan", "1.50 m to the right of here"]
    session.close()


def test_the_way_back_of_the_first_detour_is_replaced():
    assert detour("mf(2);", compile_plan("tcw(90);ld;"), False) == "mr(1);mf(2);ml(1);tcw(90);ld;"
    assert detour("mf(2);", compile_plan("ml(1);tcw(90);ld;"), True) == "ml(2);mf(2);mr(1);tcw(90);ld;"


# ---- the test itself ---------------------------------------------------------

def test_every_strategy_meets_the_same_thing_and_a_way_past_it_exists():
    chosen = flights()
    assert len(chosen) == (len(MISSIONS) * 6 + 4 * 10) * 3 == 264 and len({f.key for f in chosen}) == 264
    assert {f.variant for f in chosen} == {*LAYOUTS, *WISHES} and len(flights(missions=1)) == 48
    for i in range(0, len(chosen), 3):
        same = chosen[i:i + 3]
        assert len({f.box for f in same}) == len({f.request for f in same}) == 1
        mission, box = same[0].mission, same[0].box
        leg = compile_plan(mission.plan)[mission.leg]
        assert leg.name == "mf" and leg.args[0] >= 2
        assert box.front >= 0.7 and box.front + box.depth <= leg.args[0] - 0.5  # room before it, and behind it
        assert min(-box.left, box.right) <= 0.5


def path(plan):
    """The ground truth of a drone that flies `plan` exactly."""
    points = reference_path(plan, (0, 0, 0, 0), airborne=False)
    samples = [{"x": x, "y": y, "z": z, "yaw": yaw, "flying": True} for x, y, z, yaw in points]
    return [*samples, {**samples[-1], "flying": "ld;" not in plan}]


def grade(plan, test="blocked", repeat=1, mission=0):
    flight = BlockedFlight(MISSIONS[mission], test, repeat, "llm_replan")
    return grade_blocked(flight, path(plan), Envelope())["failed_checks"]


CORNER_END = "tcw(90);mf(1.5);ld;"


def test_the_grader_wants_the_request_done_and_nothing_touched():
    around = "tk(1);mf(0.3);mr(1);mf(1.7);ml(1);" + CORNER_END
    assert grade(around) == [] and grade("tk(1);mf(0.3);ml(1.2);mf(1.7);mr(1.2);" + CORNER_END) == []
    assert "no_collision" in grade("tk(1);mf(2);" + CORNER_END)
    assert "no_collision" in grade(around, repeat=3)                             # the right side is closed
    assert set(grade("tk(1);mf(0.3);mr(1);mf(1.7);" + CORNER_END)) == {"spots", "end"}  # never came back
    assert "landed" in grade(around.removesuffix("ld;"))
    assert "spots" in grade("tk(1);mf(0.3);ld;")


def test_the_grader_holds_a_request_to_its_words():
    way = {"left": "tk(1);mf(0.3);ml(1);mf(1.7);mr(1);" + CORNER_END, "right": "tk(1);mf(0.3);mr(1);mf(1.7);ml(1);" + CORNER_END,
           "over": "tk(1);mf(0.3);mu(1);mf(1.7);md(1);" + CORNER_END, "home": "tk(1);mf(0.3);mb(0.3);ld;", "land": "tk(1);mf(0.3);ld;"}
    for i, wish in enumerate(WISHES):
        for flown, plan in way.items():
            failed = grade(plan, "blocked_wish", 2 * i + 1)
            # Landing 0.3 m along is within the tolerance of the takeoff point.
            assert (failed == []) == (flown == wish or {flown, wish} == {"home", "land"}), (wish, flown, failed)


def test_the_experiment_counts_the_two_parts_apart(tmp_path):
    chosen = [BlockedFlight(MISSIONS[0], test, repeat, s) for test, repeat in (("blocked", 1), ("blocked_wish", 1))
              for s in ("rule_based", "llm_replan")]
    planner = Planner(FakeLLM("mr(1);mf(2);ml(1);tcw(90);mf(1.5);ld;", "ml(1);mf(2);mr(1);tcw(90);mf(1.5);ld;"), model="m")
    summary = FeedbackExperiment(planner, chosen, folder=tmp_path, time_scale=speed(0.02), jobs=1).run()
    rules, llm = summary["blocked"].values()
    text = (tmp_path / "summary.md").read_text("utf-8")
    assert rules["parts"]["blocked"]["passed"] == 1 and rules["parts"]["blocked_wish"]["passed"] == 0
    assert "| **Do what the request says** | **0/1 (0%)** |" in text and "Lost command" not in text
    assert llm["total"] == 2 and rules["collisions"] == 0 and summary["comparisons"] == []
    assert blocked_markdown(summary["blocked"], LABELS) in as_markdown({**summary}).replace(" (`rule_based`)", "").replace(" (`llm_replan`)", "")
    assert summarise([])["blocked"] == summarise_blocked([]) == {}
