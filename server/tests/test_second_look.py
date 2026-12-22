"""The harness plans a request a second time, from the situation in words. One-shot flies the first draft."""
import hashlib
import json

import pytest

from conftest import FakeLLM, speed
from test_mission import _wait_prompt, wait_idle
from drone_harness.drone import SimTello, TelloDriver
from drone_harness.flight.describe import home_offset, in_words, short_dsl
from drone_harness.flight.dsl import PlanError, PoseState, check_takeoffs, compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner
from drone_harness.planner.situation import earlier_commands, made_up, situation

STATE = {"flying": True, "height_m": 1.2, "heading_deg_from_takeoff": 90,
         "position_m_from_takeoff": {"forward": 1.0, "right": 0.0}, "battery_percent": 80}
HISTORY = [{"role": "user", "content": "Go up 20 cm"},
           {"role": "assistant", "content": "Executed: mu(0.2);. Outcome: completed."}]


def plan(drone, *replies, request="Fly forward 1 m", history=(), **options):
    """The run of one request with scripted replies, and the requests the model got."""
    llm = FakeLLM(*replies)
    session = FlightSession(drone, planner=Planner(llm, model="m", thinking=False), interactive=False, **options)
    session.history = list(history)
    session.submit(request)
    wait_idle(session)
    events = session.events_after(0)
    session.close()
    return session.run, llm.requests, events


# ---- the first draft is the same with and without the harness ------------------
@pytest.mark.parametrize("feedback, digest", [
    (None, "09fa50b3ee4874472936e02911c6783b51e12ccfa34acfd77d19df6ce854ebc9"),
    ("too far", "e24a429ae4db1e3aea10ad5ec6f4db4381283cf388196566975f72cc40ca2007"),
])
def test_the_draft_request_is_byte_for_byte_the_one_before_the_second_look(feedback, digest):
    """The digests were taken at commit 7066de8, where the harness still reviewed its draft."""
    llm = FakeLLM("tk(1);")
    Planner(llm, model="m", thinking=False).plan("Fly 1 m forward", STATE, HISTORY, feedback)
    assert hashlib.sha256(json.dumps(llm.requests[0], sort_keys=True).encode()).hexdigest() == digest


def test_one_shot_sends_the_same_draft_request_and_flies_the_draft_as_written():
    def drone():
        driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=0.05)
        driver.connect()
        return driver
    run, one_shot, _ = plan(drone(), "tk(1);mb(1);ld;", one_shot=True)
    assert len(one_shot) == 1 and run.plan == "tk(1);mb(1);ld;"
    run, harness, _ = plan(drone(), "tk(1);mb(1);ld;", "tk(1);mf(1);ld;")
    assert harness[0] == one_shot[0] and len(harness) == 2 and run.plan == "tk(1);mf(1);ld;"


# ---- choosing between the two plans ---------------------------------------------
def test_the_second_plan_is_flown_and_the_model_does_not_see_the_first(sim_drone):
    run, requests, events = plan(sim_drone, "tk(1);mb(0.7);", "tk(1);mf(1);")
    assert run.result == "completed" and [s["command"] for s in run.steps] == ["tk(1);", "mf(1);"]
    assert "mb(0.7)" not in json.dumps(requests[1])
    revised = [e for e in events if e["type"] == "plan.revised"]
    assert [(e["before"], e["dsl"]) for e in revised] == [("tk(1);mb(0.7);", "tk(1);mf(1);")]
    _, _, events = plan(sim_drone, "sq(1);", "4{mf(1);tcw(90)}")  # the same flight in other words
    assert not [e for e in events if e["type"] == "plan.revised"]


def test_a_takeoff_in_the_air_goes_back_with_the_reason(sim_drone):
    sim_drone.takeoff()
    run, requests, _ = plan(sim_drone, "tk(1.2);mf(1);", "tk(1.2);mf(1);", "mf(1);")
    assert run.plan == "mf(1);" and run.result == "completed"
    assert "tk(1.2);mf(1); (Step 1 tk(1.2); takes off, but the drone is already flying" in requests[2]["messages"][1]["content"]


def test_the_first_plan_is_kept_when_there_is_no_usable_second_one(sim_drone):
    run, requests, _ = plan(sim_drone, "tk(1);", "tk(9);", "tk(9);")
    assert run.plan == "tk(1);" and run.result == "completed" and len(requests) == 3
    run, _, events = plan(sim_drone, "tk(1);")  # the stub has no second reply and raises
    assert run.plan == "tk(1);" and any("review skipped" in e.get("summary", "") for e in events)


def test_when_both_looks_are_refused_the_draft_is_corrected(sim_drone):
    run, requests, _ = plan(sim_drone, "tk(9);", "mf(1);", "mf(1);", "tk(2);")
    assert run.plan == "tk(2);" and len(requests) == 4
    assert "previous plan was rejected" in requests[3]["messages"][1]["content"]


@pytest.mark.parametrize("request_, second, plan_", [
    ("Take off and go forward 1 m", "tk(1);mf(1);", "tk(1);mf(1);"),  # needless question: the size is there
    ("Take off and go forward", "tk(1);mf(1);", None),                # the second look made the size up
    ("Take off and fly 1 m north", "tk(1);mf(1);", None),             # the TT has no compass
    ("Take off and go forward 30 m", "tk(1);mf(30);", None),          # what was asked cannot be flown
    ("Take off and go forward 1 m", 'l("How far then?");', None),
])
def test_a_question_is_asked_unless_the_second_look_can_answer_it(sim_drone, request_, second, plan_):
    run, requests, _ = plan(sim_drone, 'l("How far?");', second, request=request_)
    assert run.plan == plan_ and len(requests) == 2
    if plan_ is None:
        assert run.summary.endswith("How far?")  # the first question, with its suggested answers


def test_the_operator_approves_the_second_plan(sim_drone):
    llm = FakeLLM("tk(1);mb(1);", "tk(1);mf(1);")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"), require_approval=True)
    session.submit("Go forward 1 m")
    prompt = _wait_prompt(session, "approval")
    assert prompt["plan"] == "tk(1);mf(1);" and not sim_drone.flying
    session.reply(prompt["id"], approve=False)
    wait_idle(session)
    session.close()


# ---- the situation in words ---------------------------------------------------------
def test_the_situation_says_where_the_drone_is_and_what_each_command_was():
    text = situation("Go back", STATE, [
        {"role": "assistant", "content": "Previous successful plan: tk(1.2);mf(1);"},
        {"role": "assistant", "content": "Previous successful plan: 2{mf(1);tcw(90)};mb(1);"}])
    assert "flying at 1.2 m, so the plan must not use tk" in text
    assert "turned 90° right of the takeoff heading and the takeoff point is 1 m to its right: go(0,1,0)" in text
    assert "- 2 commands ago: tk(1.2);mf(1); (took off to 1.2 m, moved forward 1 m)" in text
    assert "- 1 command ago (the previous command): 2{mf(1);tcw(90)};mb(1); (flew 2 of the 4 sides" in text
    assert text.endswith("Request: Go back")
    assert "on the ground, so the plan starts with tk" in situation("Take off", {"flying": False}, [])


@pytest.mark.parametrize("lines, expected", [
    (["User: Take off.", "Executed: tk(1);mf(2) Outcome: completed."], [("Take off", "tk(1);mf(2);", "")]),
    (["Previous command: Fly a square. Plan: sq(1);"], [("Fly a square", "sq(1);", "")]),
    (["User: Fly a square.", "User: Land."], [("Fly a square", None, ""), ("Land", None, "")]),
    (["Go up", "Executed: nothing. Outcome: failed. Stopped at step 1."], [("Go up", None, "it failed")]),
    (["Take off & land (tk(1);hv(2);ld;)", "Executed: tk(1);. Outcome: cancelled. "],
     [("Take off & land", "tk(1);", "it was cancelled")]),
])
def test_history_is_read_as_commands(lines, expected):
    commands = earlier_commands([{"role": "assistant", "content": line} for line in lines])
    assert [(c.words, c.steps and short_dsl(c.steps), c.note) for c in commands] == expected


def test_an_answered_question_belongs_to_its_request():
    asked = [{"role": "user", "content": "Take off"}, {"role": "assistant", "content": 'l("How high?|1 m|2 m");'}]
    assert situation("1.5 metres", {"flying": False}, asked).endswith(
        'Request: Take off\nYou asked: "How high?" The operator answered: 1.5 metres')
    flown = [*asked, {"role": "user", "content": "1.5 metres"},
             {"role": "assistant", "content": "Executed: tk(1.5);. Outcome: completed. The drone is hovering."}]
    (command,) = earlier_commands(flown)
    assert command.words == 'Take off (you asked "How high?", the answer was "1.5 metres")'
    assert short_dsl(command.steps) == "tk(1.5);"


@pytest.mark.parametrize("dsl, short, words", [
    ("tk(1);sq(1);ld;", "tk(1);sq(1);ld;", "took off to 1 m, flew a square with 1 m sides, turning right, landed"),
    ("crcccw(0.5);", "crcccw(0.5);", "flew a circle of radius 0.5 m, turning left"),
    ("3{mf(1);tcw(90)};", "3{mf(1);tcw(90)};",
     "flew 3 of the 4 sides of a square with 1 m sides, turning right; the rest of it is mf(1);tcw(90);"),
    ("3{mf(1);hv(2);tccw(120)};", "3{mf(1);hv(2);tccw(120)};",
     "flew a triangle with 1 m sides, turning left, pausing 2 s at each corner"),
    ("2{mu(0.3);hv(1)};", "2{mu(0.3);hv(1)};", "2 times: moved up 0.3 m, hovered 1 s"),
    ("go(1,-0.5,0);", "go(1,-0.5,0);", "flew a straight line 1 m forward and 0.5 m left"),
    ('l("hi");rtl;', "l('hi');rtl;", "wrote a message, flew back to the takeoff point and landed"),
])
def test_steps_in_words(dsl, short, words):
    steps = compile_plan(dsl)
    assert (short_dsl(steps), in_words(steps)) == (short, words)


def test_the_way_home_and_takeoffs():
    assert home_offset(PoseState(True, 2, 1, 1, 90)) == (pytest.approx(-1), pytest.approx(2))
    check_takeoffs(compile_plan("tk(1);ld;tk(1);"), flying=False)
    for dsl, flying in (("mf(1);tk(1);", True), ("tk(1);tk(2);", False)):
        with pytest.raises(PlanError, match="already flying"):
            check_takeoffs(compile_plan(dsl), flying)


def test_a_way_home_is_not_made_up():
    away, home = PoseState(True, 2, 0, 1), PoseState(True, 0, 0, 1)
    assert not made_up("Come home", [], compile_plan("mb(2);"), away, home)
    assert not made_up("Turn around", [], compile_plan("tcw(180);"), home, home)
    assert made_up("Fly a circle", [], compile_plan("crc(1);"), home, home)
    assert not made_up("Again", HISTORY, compile_plan("mu(0.2);"), home, home)
