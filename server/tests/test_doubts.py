"""The check of a plan against the words of its request: which plans it doubts, and what then happens."""
import importlib.util
from pathlib import Path

import pytest

from conftest import FakeLLM
from test_mission import _wait_prompt, wait_idle
from test_planning import plan
from drone_harness.flight import Envelope
from drone_harness.flight.dsl import PoseState, compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner
from drone_harness.planner.doubts import doubt, sizes

GROUND, AIR, AWAY = PoseState(), PoseState(True, 0, 0, 1, 0), PoseState(True, 1, 1, 1, 90)
SQUARE = [{"role": "user", "content": "Fly a 1 m square"},
          {"role": "assistant", "content": "Executed: 4{mf(1);tcw(90)};. Outcome: completed."}]
HOW_FAR = [{"role": "user", "content": "Fly forward and land"}, {"role": "assistant", "content": 'l("How far?|1 m|2 m");'}]


@pytest.mark.parametrize("request_, start, dsl, history", [
    # landing
    ("Come back down to earth", AIR, "ld", []), ("End the mission", AIR, "ld", []), ("Return home", AWAY, "rtl", []),
    ("Fly 1 m forward, but don't land yet", AIR, "mf(1)", []), ("Fly 1 m ahead without turning, and land", AIR, "mf(1);ld", []),
    # the way back
    ("Take off, go 2 m ahead, come back to where you started and land", GROUND, "tk(1);mf(2);mb(2);ld", []),
    ("Go back 1 m", AIR, "mb(1)", []),
    # directions
    ("Go left 1 m, then turn right around", AIR, "ml(1);tcw(180)", []), ("Go forward 1 m and right back", AIR, "mf(1);mb(1)", []),
    ("Undo that climb", AIR, "md(0.5)", [{"role": "assistant", "content": "Executed: mu(0.5);"}]),
    ("Turn left 90 degrees and go right 1 m", AIR, "tccw(90);mr(1)", []), ("Now to the left", AIR, "sqccw(1)", SQUARE),
    ("No, go 1 m to the left, not to the right", AIR, "ml(1)", []), ("Turn left 90 degrees instead of right", AIR, "tccw(90)", []),
    ("Do not climb, go down 20 cm", AIR, "md(0.2)", []), ("Turn 90 degrees clockwise, not counter-clockwise", AIR, "tcw(90)", []),
    ("Go 1 m ahead without returning home", AIR, "mf(1)", []), ("Go forward 1 m, not 2 m", AIR, "mf(1)", []),
    ("Fly the square again, but 1 m instead of 2 m", AIR, "sq(1)", SQUARE), ("Stay below 2 m and fly 1 m ahead", AIR, "mf(1)", []),
    ("Descend from 1 m to 50 cm", AIR, "md(0.5)", []),
    ("Go sideways to the left by 1 m", AIR, "ml(1)", []), ("Turn 180 degrees", AIR, "tcw(180)", []),
    # shapes
    ("Fly a circle with a diameter of 2 m", AIR, "crc(1)", []), ("Fly the first two sides of a 1 m square", AIR, "mf(1);tcw(90);mf(1)", []),
    ("Fly a 1 by 2 m rectangle", AIR, "mf(1);mr(2);mb(1);ml(2)", []), ("Fly the square again", AIR, "sq(1)", SQUARE),
    ("Fly a triangle with 1 m sides", AIR, "3{mf(1);tcw(120)}", []),
    # stops
    ("Fly a 1 m square and wait 2 seconds at each corner", AIR, "4{mf(1);hv(2);tcw(90)}", []),
    # sizes
    ("Go forward 1 m in steps of 50 cm", AIR, "2{mf(0.5)}", []), ("Climb to 2 m", AIR, "mu(1)", []), ("Lower to 80 cm", AIR, "md(0.2)", []),
    ("Go up half a metre", AIR, "mu(0.5)", []), ("Fly up to 2 m forward", AIR, "mf(2)", []), ("Fly 1 m at half a metre per second", AIR, "mf(1)", []), ("Do that again", AIR, "sq(1)", SQUARE),
    ("Take off, look around and land", GROUND, "tk(1);tcw(360);ld", []), ("Go to the spot 2 m ahead and 1 m to the left", AIR, "go(2,-1,0)", []),
    ("Fly the square a second time", AIR, "sq(1)", SQUARE), ("Do 3 x 1 m steps forward", AIR, "3{mf(1)}", []),
    ("2 m", AIR, "mf(2);ld", HOW_FAR), ("Never mind, just land", AIR, "ld", HOW_FAR),
    ("Go one metre without turning and land", AIR, "mf(1);ld", []), ("Go forward 1 m and don't turn until you land", AIR, "mf(1);ld", []),
    ("Go forward twenty-five centimetres", AIR, "mf(0.25)", []), ("Turn right by one hundred and eighty degrees", AIR, "tcw(180)", []),
    ("往前飛 2 公尺", AIR, "mf(1);ld", []),  # the check knows English only
])
def test_a_plan_that_does_what_was_asked_is_not_doubted(request_, start, dsl, history):
    assert doubt(request_, compile_plan(dsl), start, history, Envelope()) is None


@pytest.mark.parametrize("request_, start, dsl, history, why", [
    ("Fly 1 m forward and land", AIR, "mf(1)", [], "it does not land"),
    ("Fly 1 m forward", AIR, "mf(1);ld", [], "it lands"),
    ("Go back to the takeoff point without landing", AWAY, "rtl", [], "it lands (rtl always does), and the request does not ask for a landing; without it the plan is mb(1);mr(1);"),
    ("Go 1 m ahead and come back to the takeoff point", AWAY, "mf(1);mb(1)", [], "back to the takeoff point: after mf(1); the way is mb(2);mr(1);"),
    ("Go 1.5 m ahead, turn around and come back to where you are now", AWAY, "mf(1.5);tcw(180);mb(1.5)", [],
     "back to the point it starts from: after mf(1.5);tcw(180); the way is mf(1.5);"),
    ("Go right 1 m", AIR, "ml(1)", [], "it only goes left: mr flies right"),
    ("Go right 1 m, not left", AIR, "ml(1)", [], "it only goes left: mr flies right"),
    ("Do not stop, then go forward 1.5 m", AIR, "mf(1)", [], "the request says 1.5 m, and nothing in it is that"),
    ("Climb 50 cm", AIR, "md(0.5)", [], "the request says up"),
    ("Turn 90 degrees counter-clockwise", AIR, "tcw(90)", [], "which is tccw"),
    ("Fly a triangle with 1 m sides", AIR, "sq(1)", [], "a whole triangle"), ("Fly a circle, 1 m radius", AIR, "sq(1)", [], "a whole circle"),
    ("Fly a 1 m square and wait 2 seconds at each corner", AIR, "sq(1);hv(2)", [], "it stops once"),
    ("Fly 1.5 m forward", AIR, "mf(1)", [], "the request says 1.5 m"), ("Turn left 45°", AIR, "tccw(90)", [], "45 degrees"),
    ("Climb to 1.5 m", AIR, "mu(1.5)", [], "to a height of 1.5 m"),
    ("Shift sideways by 1 m", AIR, "mr(1)", [], "to which side"), ("Turn 90 degrees", AIR, "tcw(90)", [], "to which side"),
    ("Fly forward", AIR, "mf(1)", [], "says how far"), ("2 m", AIR, "mf(1);ld", HOW_FAR, "the request says 2 m"),
    ("Fly 1 m forward", GROUND, "tk(1)", [], "says forward"), ("Do not turn or land", GROUND, "tk(1);ld", [], "lands"),
])
def test_a_plan_that_plainly_does_something_else_is_doubted(request_, start, dsl, history, why):
    assert why in doubt(request_, compile_plan(dsl), start, history, Envelope())


def test_sizes_are_read_from_figures_and_words():
    text = "1,5 m, two metres, half a metre, 80 cm, 3 by 1 metre, forty-five degrees, a hundred and twenty degrees, twenty five cm, 2 seconds, a second time, one and a half metres, 5 m/s"
    assert [size[:2] for size in sizes(text)] == [
        (1.5, "m"), (2, "m"), (0.5, "m"), (0.8, "m"), (3, "m"), (1, "m"), (45, "deg"), (120, "deg"), (0.25, "m"), (2, "s"), (1.5, "m")]


def test_no_reference_plan_of_the_tuning_commands_is_doubted():
    path = Path(__file__).parents[1] / "scripts/tune-planning.py"
    spec = importlib.util.spec_from_file_location("tune_planning", path)
    tuning = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tuning)
    for scenario in tuning.load("development"):
        pose, flying = tuning.start_pose(scenario.initial_state)
        history = [{"role": "assistant", "content": line} for line in scenario.visible_history]
        for reference in scenario.reference_plans:
            assert doubt(scenario.command, compile_plan(reference), PoseState(flying, *pose), history,
                         Envelope(**tuning.ENVELOPE)) is None, scenario.id


# ---- in the harness ------------------------------------------------------------
def test_a_doubted_plan_goes_back_once_with_the_reason_but_not_in_one_shot(sim_drone):
    sim_drone.takeoff()
    run, requests, events = plan(sim_drone, "mf(0.5);", "mf(1);")
    assert run.plan == "mf(1);" and run.result == "completed" and len(requests) == 2
    assert requests[1]["messages"][:-2] == requests[0]["messages"]
    draft, remark = (m["content"] for m in requests[1]["messages"][-2:])
    assert draft == "Plan: mf(0.5);" and "the request says 1 m, and nothing in it is that" in remark
    assert [e["dsl"] for e in events if e["type"] == "plan.doubted"] == ["mf(0.5);"]
    sim_drone.takeoff()  # the end of a session lands the drone
    run, requests, _ = plan(sim_drone, "mb(0.5);", one_shot=True)
    assert run.plan == "mb(0.5);" and len(requests) == 1


def test_a_plan_the_model_keeps_is_flown(sim_drone):
    sim_drone.takeoff()
    run, requests, _ = plan(sim_drone, "mf(0.5);", "mf(0.5);")
    assert run.plan == "mf(0.5);" and run.result == "completed" and len(requests) == 2


def test_a_doubted_plan_may_become_a_question(sim_drone):
    sim_drone.takeoff()
    run, requests, _ = plan(sim_drone, "mf(1);", 'l("How far?|1 m|2 m");', request="Fly forward")
    assert run.plan is None and "How far?" in run.summary and len(requests) == 2


def test_the_plan_of_an_answer_is_compared_with_the_request_it_belongs_to(sim_drone):
    sim_drone.takeoff()
    llm = FakeLLM('l("How far?|1 m|2 m");', "mf(2);", "mf(2);ld;")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m", thinking=False))
    session.submit("Fly forward and land")
    session.reply(_wait_prompt(session, "question")["id"], text="2 m")
    wait_idle(session)
    assert session.run.plan == "mf(2);ld;" and "it does not land" in llm.requests[2]["messages"][-1]["content"]
    session.close()
