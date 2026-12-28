"""LLM replanning: a step fails in flight, the LLM hears what the sensors saw, and its plan goes on."""
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import FakeLLM, speed
from test_mission import wait_idle
from drone_harness.api.bridge import ContractBridge
from drone_harness.drone import DroneError, Fault, SimTello, TelloDriver
from drone_harness.drone.faults import CLIMBS, TURNS
from drone_harness.flight.executor import _still
from drone_harness.mission import MAX_RECOVERIES, FlightSession
from drone_harness.planner import Planner

PLAN = "tk(1);tcw(90);mf(1);ld;"
LOST_TURN = Fault("lost_command", TURNS, times=2)  # the harness resends once, so it takes two to fail


@pytest.fixture
def drone():
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2, noise=False), kind="sim", keepalive_s=speed(0.025),
                         time_scale=speed(0.005))
    driver.connect()
    yield driver
    driver.close()


def start(drone, *replies, **options):
    llm = FakeLLM(*replies)
    session = FlightSession(drone, planner=Planner(llm, model="m"), **options)
    return session, llm


def fly(drone, *replies, fault=LOST_TURN, plan=PLAN, **options):
    session, llm = start(drone, *replies, **options)
    drone.tello.inject(fault)
    session.submit_plan("Take off, turn right, go forward 1 m and land", plan)
    wait_idle(session)
    session.run.hovering = drone.flying  # closing the session lands
    session.close()
    return session.run, llm


def test_the_llm_finishes_the_request_after_a_failed_step(drone):
    session, llm = start(drone, "tcw(90);mf(1);ld;")
    bridge = ContractBridge(session)
    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    wait_idle(session)
    run = session.run
    assert run.result == "completed" and "replanned once" in run.summary, run.summary
    assert [s["command"] for s in run.steps] == ["tk(1);", "tcw(90);", "tcw(90);", "mf(1);", "ld;"]
    assert [s["status"] for s in run.steps] == ["verified", "failed", "verified", "unverified", "verified"]
    assert run.plan == PLAN and run.recoveries[0]["plan"] == "tcw(90);mf(1);ld;" and run.recoveries[0]["after_step"] == 2
    truth = drone.tello.truth()
    assert (truth["x"], truth["y"]) == (pytest.approx(0, abs=0.05), pytest.approx(1, abs=0.05))
    # What the LLM was told: only what the harness itself could know, never the injected fault.
    asked = llm.requests[0]["messages"][1]["content"]
    assert '"steps_done": [\n  "tk(1);"' in asked and '"command": "tcw(90);"' in asked and '"mf(1);"' in asked
    assert "sent twice" in asked and "never reached the drone" not in asked

    events = bridge.events_after(0)
    kinds = [e["type"] for e in events if e["type"] not in ("telemetry.sample", "truth.sample")]
    order = ["fault.injected", "correction.chosen", "diagnosis.created", "llm.call_started", "plan.revised"]
    assert [kinds.index(k) for k in order] == sorted(kinds.index(k) for k in order)
    one = {e["type"]: e for e in events}
    assert one["run.started"]["strategy"] == "llm_replan" and one["run.started"]["retryCap"] == MAX_RECOVERIES
    assert one["llm.call_started"]["purpose"] == "correct"
    chosen = [(e["source"], e["kind"]) for e in events if e["type"] == "correction.chosen"]
    assert chosen[0][0] == "rule" and chosen[1:] == [("llm", "replan")]  # sent again by the executor first
    revised = one["plan.revised"]["plan"]
    assert [t["id"] for t in revised["tasks"]] == ["t1", "t2", "t5", "t6", "t7"] and revised["version"] == 2
    assert [e["taskId"] for e in events if e["type"] == "task.started"] == ["t1", "t2", "t5", "t6", "t7"]
    assert one["run.finished"]["truth"] == "success", one["run.finished"]  # judged by the first plan's end
    session.close()
    bridge.close()


def test_a_short_turn_gets_a_plan_for_the_rest_of_it(drone):
    run, llm = fly(drone, "tcw(14);mf(1);ld;", fault=Fault("short", TURNS, times=2))
    assert run.result == "completed" and run.steps[1]["status"] == "deviated"
    asked = llm.requests[0]["messages"][1]["content"]
    assert '"residual_deg": 14' in asked and '"still_to_fly_of_it": "tcw(14' in asked


def test_a_recovery_that_fails_too_gets_one_more_try_and_then_the_run_ends(drone):
    run, llm = fly(drone, "tcw(90);mf(1);ld;", "tcw(90);mf(1);ld;", fault=Fault("lost_command", TURNS, times=9))
    assert run.result == "failed" and len(run.recoveries) == MAX_RECOVERIES == 2 and len(llm.requests) == 2
    assert run.summary.startswith("I stopped at step 4:") and "No more than 2 recoveries" in run.summary
    assert [s["status"] for s in run.steps] == ["verified", "failed", "failed", "failed", "pending", "pending"]
    assert [r["after_step"] for r in run.recoveries] == [2, 3]
    assert "earlier_failures" in llm.requests[1]["messages"][1]["content"]
    assert run.hovering  # it hovers and waits for the operator


def test_a_second_recovery_can_still_finish(drone):
    run, _ = fly(drone, "tcw(90);mf(1);ld;", "tcw(90);mf(1);ld;", fault=Fault("lost_command", TURNS, times=4))
    assert run.result == "completed" and "replanned 2 times" in run.summary
    assert [s["status"] for s in run.steps] == ["verified", "failed", "failed", "verified", "unverified", "verified"]


def test_a_recovery_plan_passes_the_same_safety_check(drone):
    run, llm = fly(drone, "mf(50);", "mu(9);", "tcw(90);mf(1);ld;")
    assert run.result == "completed" and len(llm.requests) == 3
    assert "was rejected" in llm.requests[1]["messages"][1]["content"]
    assert len(run.recoveries) == 1  # plans that never flew are not recoveries


def test_no_valid_recovery_plan_ends_the_run(drone):
    run, _ = fly(drone, "mf(50);", "what?", "mu(9);", "mf(50);")
    assert run.result == "failed" and "No valid recovery plan" in run.summary and run.hovering
    assert [s["status"] for s in run.steps] == ["verified", "failed", "pending", "pending"]


def test_landing_instead_of_finishing_is_not_a_success(drone):
    run, _ = fly(drone, "ld;")
    assert run.result == "failed" and "land instead of finishing" in run.summary and not run.hovering


def test_a_question_or_a_failed_request_ends_the_recovery(drone):
    run, _ = fly(drone, 'l("Which way?");')
    assert run.result == "failed" and "asked instead: Which way?" in run.summary
    run, _ = fly(drone)  # the stub has no reply left and raises
    assert run.result == "failed" and "recovery request failed" in run.summary


def test_a_recovery_that_does_not_finish_the_plan_goes_back_once(drone):
    short = Fault("short", TURNS, times=2)  # 14 of the 90 degrees are left
    for draft in ("tcw(90);mf(1);ld;", "mf(1);ld;", "tcw(14);mf(1);", "tcw(14);ld;", "tcw(14);mf(1);mf(1);ld;"):
        run, llm = fly(drone, draft, "tcw(14);mf(1);ld;", fault=short)
        assert run.result == "completed" and run.recoveries[0]["plan"] == "tcw(14);mf(1);ld;" and len(llm.requests) == 2
        assert "does not end where the rest of the request does" in llm.requests[1]["messages"][1]["content"]
    run, llm = fly(drone, "tcw(90);mf(1);ld;", "tcw(90);mf(1);ld;", fault=short)
    assert len(llm.requests) == 2 and run.recoveries[0]["plan"] == "tcw(90);mf(1);ld;"  # the model keeps it


@pytest.mark.parametrize("left, dsl", [
    ({"turn": 14.2}, "tcw(14.2);"), ({"turn": -20}, "tccw(20);"), ({"turn": 0.4}, ""),
    ({"up": 0.4}, "mu(0.4);"), ({"up": -0.24}, "md(0.24);"), ({"up": 0.1}, ""),
    ({"forward": 0.01, "right": -0.41}, "ml(0.41);"), ({"forward": -0.3, "right": 0.25}, "mb(0.3);mr(0.25);"),
])
def test_what_is_left_of_a_failed_step(left, dsl):
    assert _still(**left) == dsl


@pytest.mark.parametrize("stop", ["hold", "land"])
def test_the_operator_can_stop_a_recovery_that_is_being_planned(drone, stop):
    asked, release = threading.Event(), threading.Event()
    session, llm = start(drone)

    def slow(**request):
        asked.set()
        release.wait(5)
        raise RuntimeError("too late")
    llm.chat.completions.create = slow
    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    assert asked.wait(5)
    getattr(session, stop)()
    wait_idle(session)
    release.set()
    assert session.run.result == "cancelled"
    assert drone.flying == (stop == "hold")
    assert [s["status"] for s in session.run.steps] == ["verified", "failed", "pending", "pending"]
    session.close()


def test_no_recovery_when_the_battery_says_land(drone, monkeypatch):
    session, llm = start(drone, "tcw(90);mf(1);ld;")
    monkeypatch.setattr(session, "_may_recover", _low_battery(session, drone, monkeypatch))
    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    wait_idle(session)
    session.close()
    assert session.run.result == "failed" and not llm.requests


def _low_battery(session, drone, monkeypatch):
    real = session._may_recover

    def check(run, failed):
        monkeypatch.setattr(drone, "battery", lambda: session.envelope.land_battery_pct)
        return real(run, failed)
    return check


def test_only_the_replanning_strategy_and_the_operators_requests_go_to_the_llm(drone):
    run, llm = fly(drone, strategy="rule_based", fault=Fault("lost_command", TURNS, times=2 + MAX_RECOVERIES))
    assert run.result == "failed" and not llm.requests and not run.recoveries
    session, llm = start(drone, "tcw(90);")
    drone.tello.inject(LOST_TURN)
    session.submit("/dsl " + PLAN)  # nobody asked a model for this plan
    wait_idle(session)
    session.close()
    assert session.run.result == "failed" and not llm.requests


def test_open_loop_flies_on_without_noticing(drone):
    run, llm = fly(drone, strategy="open_loop")
    assert run.result == "completed" and "no step was checked" in run.summary and not llm.requests
    assert drone.tello.truth()["x"] > 0.9  # it went forward without having turned


def test_a_takeoff_that_never_happened_can_be_planned_again(drone, monkeypatch):
    real, calls = drone.takeoff, []

    def takeoff(cancel=None):
        calls.append(1)
        if len(calls) == 1:
            raise DroneError("No reply to takeoff")
        return real(cancel)
    monkeypatch.setattr(drone, "takeoff", takeoff)
    run, _ = fly(drone, "tk(1);ld;", plan="tk(1);ld;", fault=Fault("short", CLIMBS, amount=0.99))
    assert run.result == "completed", run.summary


def test_the_strategy_depends_on_the_drone(drone, monkeypatch):
    assert start(drone)[0].strategy == "llm_replan"
    assert start(drone, one_shot=True)[0].strategy == "rule_based"
    with pytest.raises(ValueError, match="Unknown strategy"):
        start(drone, strategy="hope")
    # The rules get as many tries as the LLM where the two are compared, and one everywhere else.
    fixes = lambda **options: start(drone, **options)[0].rule_fixes
    assert fixes(strategy="rule_based") == 1 + MAX_RECOVERIES
    assert fixes() == fixes(one_shot=True) == fixes(strategy="llm_replan") == 1
    monkeypatch.setattr(drone, "kind", "tt")
    assert start(drone)[0].strategy == "llm_replan"
    assert start(drone, one_shot=True)[0].strategy == "rule_based"
    assert fixes() == fixes(strategy="rule_based") == 1
    with pytest.raises(ValueError, match="simulator only"):
        start(drone, strategy="open_loop")


def test_a_recovery_never_starts_the_real_drones_motors(drone, monkeypatch):
    session, llm = start(drone, "ld;tk(1);mf(1);ld;", "tcw(90);mf(1);ld;", strategy="llm_replan")
    monkeypatch.setattr(drone, "kind", "tt")
    session.envelope.approve_replans = False
    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    wait_idle(session)
    assert session.run.recoveries[0]["plan"] == "tcw(90);mf(1);ld;" and drone.tello.log.count("takeoff") == 1
    assert "must not take off" in llm.requests[1]["messages"][1]["content"]

    failed = SimpleNamespace(step=SimpleNamespace(name="tk"), status="failed", blocked=None, not_approached=False)
    assert not drone.flying and not session._may_recover(session.run, failed)
    monkeypatch.setattr(drone, "kind", "sim")
    assert session._may_recover(session.run, failed)
    session.close()


def test_an_old_approval_does_not_fly_a_recovery_plan(drone):
    """The message that approved the first plan, sent again, names a plan that no longer waits."""
    session, _ = start(drone, "tcw(90);mf(1);ld;", strategy="llm_replan", require_approval=True)
    bridge = ContractBridge(session)

    def waiting():
        deadline = time.monotonic() + 5
        while not session.prompt and time.monotonic() < deadline:
            time.sleep(0.01)
        return [e["plan"]["id"] for e in bridge.events_after(0) if e["type"] in ("plan.created", "plan.revised")][-1]

    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    first = waiting()
    approve = {"type": "plan.approve", "runId": "r1", "planId": first}
    assert bridge.handle(approve) == (True, None)
    deadline = time.monotonic() + 5
    while not session.run.recoveries and time.monotonic() < deadline:
        time.sleep(0.01)
    second = waiting()
    assert second != first
    for kind in ("plan.approve", "plan.reject"):
        assert bridge.handle({**approve, "type": kind})[0] is False
    assert session.prompt and "cw 90" not in drone.tello.log
    assert bridge.handle({**approve, "planId": second}) == (True, None)
    wait_idle(session)
    assert session.run.result == "completed"
    session.close()


@pytest.mark.parametrize("reply, why", [
    ("tk(0.4);tcw(90);mf(1);ld;", "already flying"),
    ('l("Which way?|Left|Right");tcw(90);mf(1);ld;', "asks a question"),
    ('l("Which way?");tcw(90);mf(1);ld;', "asks a question"),
])
def test_a_recovery_plan_is_checked_like_any_plan(drone, reply, why):
    run, llm = fly(drone, reply, "tcw(90);mf(1);ld;")
    assert run.result == "completed" and run.recoveries[0]["plan"] == "tcw(90);mf(1);ld;"
    assert why in llm.requests[1]["messages"][1]["content"]


def test_a_recovery_plan_that_was_cut_off_is_not_flown(drone):
    session, llm = start(drone, *["tcw(90);mf(1);"] * 9)
    llm.finish = "length"
    drone.tello.inject(LOST_TURN)
    session.submit_plan("Take off, turn right, go forward 1 m and land", PLAN)
    wait_idle(session)
    assert session.run.result == "failed" and "its end is missing" in session.run.summary
    assert "forward 100" not in drone.tello.log
    session.close()


def test_a_drone_that_lost_its_position_is_not_flown_sideways(drone, monkeypatch):
    """Whatever the LLM says: no sensor knows from where."""
    from drone_harness.flight import executor

    run_step = executor.run_step

    def lost(drone, step, *args):
        result = run_step(drone, step, *args)
        if step.name == "mf":
            result.status, result.reason, result.left, result.lost = "deviated", "The position is lost", None, True
        return result

    monkeypatch.setattr(executor, "run_step", lost)
    drone.tello.clear_fault()
    session, llm = start(drone, "mb(1);ld;", "ld;")
    session.submit_plan("Go forward and back", "tk(1);mf(1);mb(1);ld;")
    wait_idle(session)
    told = [r["messages"][1]["content"] for r in llm.requests]
    assert '"still_to_fly_of_it": "not known"' in told[0] and '"position": "lost.' in told[0]
    assert len(told) == 2 and "must not fly sideways" in told[1]
    assert not drone.flying and not any(c.startswith("back") for c in drone.tello.log)
    assert session.run.result == "failed"
    session.close()
