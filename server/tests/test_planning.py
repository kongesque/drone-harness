"""What the planner is asked, how its reply is read, and what one-shot and the harness do with the draft."""
import hashlib
from importlib.resources import files
import json

import pytest

from conftest import FakeLLM
from test_mission import wait_idle
from drone_harness.flight import Envelope
from drone_harness.flight.describe import home_offset, in_words, short_dsl
from drone_harness.flight.dsl import PlanError, PoseState, check_draft, compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner
from drone_harness.planner.llm import _examples, parse_worked
from drone_harness.planner.situation import earlier_commands, situation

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


# ---- what the model is asked ---------------------------------------------------
def digest(llm) -> str:
    return hashlib.sha256(json.dumps(llm.requests[-1], sort_keys=True).encode()).hexdigest()


def test_the_requests_are_byte_for_byte_the_measured_ones():
    """A changed prompt changes the results of the evaluation: measure it again before updating a digest."""
    llm = FakeLLM("tk(1);", "tk(1);", "tk(1);", "ld;", "ld;")
    planner, task, report = Planner(llm, model="m", thinking=False), "Fly 1 m forward", {"failed_step": "mf(1);"}
    planner.plan(task, STATE, HISTORY)
    assert digest(llm) == "743d6f70022d7e6abd811c4f4f08fa60ec6d7ab6ca27365336c4c097e0de9529"
    planner.plan(task, STATE, HISTORY, ("mf(9);", "too far"))
    assert digest(llm) == "4383878c606c322ea05299b9ca61a6cf7cedb0ef33cba6626b06c091577e90ad"
    planner.plan(task, STATE, HISTORY, None, ("mf(2);", "the request says 1 m"))
    assert digest(llm) == "90fd40a3defde9d7d91b0bb357e7f3a503add5e2d9b7fea1174702c9add9b285"
    planner.recover(task, STATE, HISTORY, report)
    assert digest(llm) == "f01f47404d9d4877d21dd5626d17481fdb0dc122f215a8a7b4f8e4fa4a036f40"
    planner.recover(task, STATE, HISTORY, report, "too far")
    assert digest(llm) == "cd6f4f5dcec10240bec72bea9152cf420c08c9ca8d507bd0fdca5f0df7308fdd"


def test_the_plain_llm_gets_the_basic_prompt_it_always_had():
    """The baseline of the evaluation: the request of the planner from before it was tuned, byte for byte."""
    llm = FakeLLM("tk(1);")
    tuned = Planner(llm, model="m", thinking=False)
    plain = tuned.as_plain()
    assert plain.plan("Fly 1 m forward", STATE, HISTORY).text == "tk(1);" and not tuned.plain
    assert digest(llm) == "09fa50b3ee4874472936e02911c6783b51e12ccfa34acfd77d19df6ce854ebc9"
    assert plain.with_effort("low").plain and plain.with_envelope(Envelope()).plain
    with pytest.raises(ValueError, match="one try"):
        plain.plan("Fly 1 m forward", STATE, HISTORY, ("mf(9);", "too far"))


def test_a_long_conversation_is_shown_from_its_last_commands():
    text = situation("Again", STATE, HISTORY * 20)
    assert text.count("ago") == 12 and text.count("mu(0.2);") == 12  # each with its result, none cut in half


def test_the_examples_are_solved_right_and_asked_like_a_real_request():
    examples = json.loads(files("drone_harness.planner").joinpath("prompts/examples.json").read_text(encoding="utf-8"))
    turns = _examples(Envelope(max_height_m=2.5, max_radius_m=5.0, can_find=True))
    assert len(turns) == 2 * len(examples)  # the check accepts every plan
    for example, asked, answer in zip(examples, turns[::2], turns[1::2]):
        assert asked["content"].startswith("State: ") and asked["content"].endswith(f"Request: {example['request']}")
        assert answer["content"].startswith("Parts: ")
        draft = parse_worked(answer["content"])
        assert (draft.kind == "question") == example["plan"].startswith("l(")
        if draft.kind == "plan":
            check_draft(compile_plan(draft.text), "height_m" in example)
            # The parts alone say the same plan, so a reply without its plan line can still be read.
            assert compile_plan(parse_worked(answer["content"].split("\n")[0]).text) == compile_plan(draft.text)
    assert 0 < len(_examples(Envelope(max_height_m=1.0))) < len(turns)  # none that the limits now refuse


@pytest.mark.parametrize("radius, answers", [(1.0, ["0.5 m", "1 m"]), (2.5, ["0.5 m", "1 m", "2 m"]),
                                             (5.0, ["2 m", "3 m", "5 m"]), (10.0, ["2 m", "3 m", "5 m"])])
def test_the_example_answers_fit_in_the_flight_area(radius, answers):
    drafts = [parse_worked(turn["content"]) for turn in _examples(Envelope(max_radius_m=radius))[1::2]]
    (too_far,) = [d for d in drafts if "beyond" in d.text]
    assert too_far.options == answers and f"beyond the {radius:g} m flight area" in too_far.text


@pytest.mark.parametrize("reply, kind, text", [
    ("Parts: take off: tk(1) | forward 1 m: mf(1)\nPlan: tk(1);mf(1)", "plan", "tk(1);mf(1)"),
    ("**Parts:** take off\n**Plan:** `tk(1);`", "plan", "tk(1);"),
    ("Parts: take off: tk(1) | forward 1 m: mf(1)", "plan", "tk(1);mf(1);"),
    ("Parts: up, but not how far\nPlan: l(\"How far?|1 m|2 m\")", "question", "How far?"),
    ("```\ntk(1);mf(1);\n```", "plan", "tk(1);mf(1);"),
    ("mf(1)", "plan", "mf(1)"),
    ("Plan:", "plan", ""),
    ("Parts: up 1 m: mu(1)\r\n**Plan**: mu(1);\r\n\r\nThis climbs.", "plan", "mu(1);"),
    ("Parts: back, but how far: l(\"How far?|1 m|2 m\")", "question", "How far?"),
])
def test_the_plan_is_read_from_the_worked_reply(reply, kind, text):
    draft = parse_worked(reply)
    assert (draft.kind, draft.text) == (kind, text)


# ---- one-shot and the harness ----------------------------------------------------
def test_one_shot_and_the_harness_ask_for_the_same_draft_and_fly_it(sim_drone):
    run, one_shot, _ = plan(sim_drone, "tk(1);mf(1);", one_shot=True)
    assert len(one_shot) == 1 and run.plan == "tk(1);mf(1);" and run.result == "completed"
    run, harness, _ = plan(sim_drone, "tk(1);mf(1);")
    assert harness == one_shot and run.plan == "tk(1);mf(1);" and run.result == "completed"


def test_a_refused_plan_goes_back_with_the_reason_but_not_in_one_shot(sim_drone):
    sim_drone.takeoff()
    run, requests, events = plan(sim_drone, "tk(1.2);mf(1);", "mf(1);")
    assert run.plan == "mf(1);" and run.result == "completed" and len(requests) == 2
    assert requests[1]["messages"][:-2] == requests[0]["messages"]
    assert [m["content"].split("\n")[0] for m in requests[1]["messages"][-2:]] == [
        "Plan: tk(1.2);mf(1);", "That plan is refused: Step 1 tk(1.2); takes off, but the drone is already flying; "
        "leave it out, or change the height with mu or md"]
    assert [e["dsl"] for e in events if e["type"] == "plan.rejected"] == ["tk(1.2);mf(1);"]
    run, requests, _ = plan(sim_drone, "tk(1.2);mb(1);", one_shot=True)  # flown as written
    assert run.plan == "tk(1.2);mb(1);" and len(requests) == 1
    run, requests, _ = plan(sim_drone, "mf(9);", one_shot=True)
    assert run.plan is None and run.result == "failed" and len(requests) == 1


def test_the_same_plan_refused_twice_ends_the_run(sim_drone):
    sim_drone.takeoff()
    run, requests, _ = plan(sim_drone, "mf(9);", "mf(9);", "mf(1);")
    assert run.result == "failed" and len(requests) == 2 and "would fly 9.00 m" in run.summary


def test_a_question_between_commands_is_not_flown(sim_drone):
    sim_drone.takeoff()
    run, requests, _ = plan(sim_drone, 'mr(1);l("How far back?|1 m|2 m");', "mr(1);mb(1);")
    assert run.plan == "mr(1);mb(1);" and "or one question" in requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("one_shot", [True, False])
def test_a_reply_that_was_cut_off_is_not_flown(sim_drone, one_shot):
    sim_drone.takeoff()
    llm = FakeLLM("Parts: forward: mf(1) | back: mb(1)", "Parts: forward: mf(1)\nPlan: mf(1);")
    create = llm.chat.completions.create

    def cut_first(**request):
        reply = create(**request)
        reply.choices[0].finish_reason = "length" if len(llm.requests) == 1 else "stop"
        return reply

    llm.chat.completions.create = cut_first
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"), interactive=False, one_shot=one_shot)
    session.submit("Fly forward 1 m and back, " + "and again, " * 40)
    wait_idle(session)
    session.close()
    assert session.run.plan == (None if one_shot else "mf(1);")
    assert llm.requests[0]["max_tokens"] > 700  # a long request gets a longer reply


# ---- the situation in words ---------------------------------------------------------
def test_the_situation_says_where_the_drone_is_and_what_each_command_was():
    text = situation("Go back", STATE, [
        {"role": "assistant", "content": "Previous successful plan: tk(1.2);mf(1);"},
        {"role": "assistant", "content": "Previous successful plan: 2{mf(1);tcw(90)};mb(1);"}])
    assert "flying at 1.2 m, so the plan must not use tk" in text
    assert "turned 90° right of the takeoff heading and the takeoff point is 1 m to its right." in text
    assert "- 2 commands ago: tk(1.2);mf(1); (took off to 1.2 m, moved forward 1 m)" in text
    assert "- 1 command ago (the previous command): 2{mf(1);tcw(90)};mb(1); (flew 2 of the 4 sides" in text
    assert text.endswith("Request: Go back")
    assert "on the ground, so the plan starts with tk" in situation("Take off", {"flying": False}, [])


@pytest.mark.parametrize("lines, expected", [
    (["User: Take off.", "Executed: tk(1);mf(2) Outcome: completed."], [("Take off", "tk(1);mf(2);", "")]),
    (["Previous command: Fly a square. Plan: sq(1);"], [("Fly a square", "sq(1);", "")]),
    (["User: Fly a square.", "User: Land."], [("Fly a square", None, ""), ("Land", None, "")]),
    (["Go up", "Executed: nothing. Outcome: failed. Stopped at step 1."], [("Go up", None, "nothing was flown: it failed")]),
    (["Take off & land (tk(1);hv(2);ld;)", "Executed: tk(1);. Outcome: cancelled. "],
     [("Take off & land", "tk(1);", "then it was cancelled")]),
])
def test_history_is_read_as_commands(lines, expected):
    commands = earlier_commands([{"role": "assistant", "content": line} for line in lines])
    assert [(c.words, c.steps and short_dsl(c.steps), c.note) for c in commands] == expected


def said(*lines):
    """A history as the live session writes it: the operator's words, and in turn what came of them."""
    return [{"role": role, "content": line} for line, role in zip(lines, ("user", "assistant") * len(lines))]


@pytest.mark.parametrize("words", ["Fly a square: 1 m sides", "Fly forward (1 m)", "Fly an o shape", "Go on; then land."])
def test_the_operators_own_words_are_kept_as_they_are(words):
    (command,) = earlier_commands(said(words, "Executed: mf(1);. Outcome: completed. The drone is hovering."))
    assert (command.words, short_dsl(command.steps), command.note) == (words, "mf(1);", "")


@pytest.mark.parametrize("result, short, note", [
    ("Executed: tk(1);. Outcome: failed. Stopped at step 2: no reply. No valid recovery plan after several attempts "
     "(last problem: Step 1 go(1,1,2.5); would climb to 3.50 m, above the 2.5 m limit).", "tk(1);", "then it failed"),
    ("Executed: nothing. Outcome: failed. The planner asked instead: fly mf(1); again?", None,
     "nothing was flown: it failed"),
    ("Executed: nothing. Outcome: rejected. Plan rejected: Step 1 mf(9); is too far", None,
     "nothing was flown: it was refused"),
    ("Executed: l('hi (you); there');mf(1);. Outcome: completed.", "l('hi (you); there');mf(1);", ""),
])
def test_only_what_was_executed_counts_as_flown(result, short, note):
    (command,) = earlier_commands(said("Go", result))
    assert (command.steps and short_dsl(command.steps), command.note) == (short, note)


def test_a_question_nobody_answered_does_not_take_the_next_request_for_its_answer():
    history = said("Go back", 'l("How far back?");') + [
        {"role": "assistant", "content": "Executed: nothing. Outcome: cancelled. The question was skipped."}]
    text = situation("Land now", STATE, history)
    assert text.endswith('"Go back" (nothing was flown: it was cancelled)\nRequest: Land now')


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
    check_draft(compile_plan("tk(1);ld;tk(1);"), flying=False)
    for dsl, flying in (("mf(1);tk(1);", True), ("tk(1);tk(2);", False)):
        with pytest.raises(PlanError, match="already flying"):
            check_draft(compile_plan(dsl), flying)
