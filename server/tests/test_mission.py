import threading
import time

import pytest

from conftest import FakeLLM, ok_review
from drone_harness.planner import Planner, parse_draft
from drone_harness.planner.llm import clean_title
from drone_harness.mission import FlightSession


@pytest.mark.parametrize("raw, kind, text", [
    ("tk(1);mf(1);", "plan", "tk(1);mf(1);"),
    ("```\ntk(1);sq(1);\n```", "plan", "tk(1);sq(1);"),
    ('l("How far?");', "question", "How far?"),
    ("advice: Which way?", "question", "Which way?"),
    ('l("How high?|1 m|2 m");', "question", "How high?"),
])
def test_parse_draft(raw, kind, text):
    draft = parse_draft(raw)
    assert (draft.kind, draft.text) == (kind, text)


def test_question_carries_suggested_answers():
    draft = parse_draft('l("How high?| 1 m |2 m||3 m|4 m|5 m");')
    assert draft.options == ["1 m", "2 m", "3 m", "4 m"]  # at most four, blanks dropped
    assert parse_draft('l("How high?");').options == []


def test_prompt_lists_tt_skills_and_limits():
    llm = FakeLLM("tk(1);")
    Planner(llm, model="m").plan("take off", {"flying": False}, [])
    system = llm.requests[0]["messages"][0]["content"]
    assert "`sq(side (metres))`" in system and "2.5 m" in system and "{skills}" not in system


def wait_idle(session, timeout=10):
    deadline = time.monotonic() + timeout
    time.sleep(0.05)
    while session.busy and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not session.busy


def test_session_plans_reviews_and_flies(sim_drone):
    llm = FakeLLM("tk(1);mf(1);", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"))
    session.submit("Take off and go forward a metre")
    wait_idle(session)
    run = session.run.to_dict()
    assert run["result"] == "completed"
    assert [s["status"] for s in run["steps"]] == ["verified", "unverified"]
    assert sim_drone.flying
    types = [e["type"] for e in session.events_after(0)]
    assert types.index("plan.created") < types.index("plan.approved") < types.index("task.started")
    session.close()


def test_rejected_plan_is_replanned_with_feedback(sim_drone):
    llm = FakeLLM("tk(1);mf(9);", "tk(1);mf(4);", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"))
    session.submit("fly forward a lot")
    wait_idle(session)
    assert session.run.to_dict()["plan"] == "tk(1);mf(4);"
    assert "rejected" in llm.requests[1]["messages"][1]["content"]
    session.close()


def test_question_then_answer_then_approval(sim_drone):
    llm = FakeLLM('l("How high?");', "tk(1.5);", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"), require_approval=True)
    session.submit("take off")
    prompt = _wait_prompt(session, "question")
    session.reply(prompt["id"], text="1.5 metres")
    prompt = _wait_prompt(session, "approval")
    assert prompt["plan"] == "tk(1.5);"
    session.reply(prompt["id"], approve=True)
    wait_idle(session)
    assert session.run.to_dict()["result"] == "completed"
    assert sim_drone.height() == pytest.approx(1.5, abs=0.2)
    session.close()


def test_rejecting_approval_flies_nothing(sim_drone):
    session = FlightSession(sim_drone, require_approval=True)
    session.submit("/dsl tk(1);")
    session.reply(_wait_prompt(session, "approval")["id"], approve=False)
    wait_idle(session)
    assert session.run.to_dict()["result"] == "cancelled"
    assert not sim_drone.flying
    session.close()


def test_land_cancels_and_lands(sim_drone):
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);hv(30);")
    deadline = time.monotonic() + 5
    while not sim_drone.flying and time.monotonic() < deadline:
        time.sleep(0.01)
    session.land()
    wait_idle(session)
    assert session.run.to_dict()["result"] == "cancelled"
    assert not sim_drone.flying
    session.close()


def test_natural_language_needs_a_provider(sim_drone):
    session = FlightSession(sim_drone)
    with pytest.raises(Exception, match="Settings → Models"):
        session.submit("fly")
    session.close()


def test_replacing_provider_keeps_the_running_plan_and_review_on_the_original_model(sim_drone):
    started = threading.Event()
    finish = threading.Event()
    original = FakeLLM("tk(1);ld;", ok_review())
    replacement = FakeLLM("tk(1);ld;", ok_review())

    def blocked_plan(**request):
        started.set()
        assert finish.wait(5)
        return original.create(**request)

    original.chat.completions.create = blocked_plan
    session = FlightSession(sim_drone, planner=Planner(original, model="original"))
    try:
        session.submit("take off and land")
        assert started.wait(2)
        session.set_planner(Planner(replacement, model="replacement"))
        finish.set()
        wait_idle(session)
        assert session.run.result == "completed"
        assert [request["model"] for request in original.requests] == ["original", "original"]
        assert not replacement.requests

        session.submit("repeat the flight")
        wait_idle(session)
        assert [request["model"] for request in replacement.requests] == ["replacement", "replacement"]
    finally:
        finish.set()
        session.close()


def _wait_prompt(session, kind, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        prompt = dict(session.prompt) if session.prompt else None
        if prompt and prompt["kind"] == kind:
            return prompt
        time.sleep(0.01)
    raise AssertionError(f"No {kind} prompt")


def test_thinking_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("DRONE_HARNESS_THINKING", raising=False)
    llm = FakeLLM("tk(1);")
    Planner(llm, model="m").plan("take off", {"flying": False}, [])
    assert llm.requests[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert llm.requests[0]["max_tokens"] == 400


def test_thinking_mission_only_flies_the_final_answer(sim_drone, monkeypatch):
    reasoning = "tk(1);mf(2);ld;"
    llm = FakeLLM("tk(1);ld;", ok_review())

    def create(**request):
        response = llm.create(**request)
        response.choices[0].message.reasoning_content = reasoning
        assert all(reasoning not in message["content"] for message in request["messages"])
        return response

    monkeypatch.setattr(llm.chat.completions, "create", create)
    session = FlightSession(sim_drone, planner=Planner(llm, thinking=True))
    try:
        session.submit("take off and land")
        wait_idle(session)
        assert session.run.result == "completed" and not sim_drone.flying
        assert [step["command"] for step in session.run.steps] == ["tk(1);", "ld;"]
        assert reasoning not in str(session.events_after(0))
        assert all(request["extra_body"]["thinking"] == {"type": "enabled"} for request in llm.requests)
    finally:
        session.close()


def _thinking_requests(llm):
    return [request["extra_body"]["thinking"]["type"] for request in llm.requests]


def test_each_run_can_choose_its_response_mode(sim_drone):
    llm = FakeLLM("tk(1);", ok_review(), "ld;", ok_review(), "tk(1);", ok_review())
    planner = Planner(llm, model="deepseek-flash")
    session = FlightSession(sim_drone, planner=planner)
    try:
        session.submit("take off", thinking=True)
        wait_idle(session)
        assert _thinking_requests(llm) == ["enabled", "enabled"]
        assert session.planner is planner and planner.thinking is False  # the saved default is unchanged

        session.submit("land", thinking=False)
        wait_idle(session)
        session.submit("take off again")  # a caller that sends no mode keeps the configured default
        wait_idle(session)
        assert _thinking_requests(llm)[2:] == ["disabled"] * 4
        assert session.run.result == "completed"
    finally:
        session.close()


def test_a_question_keeps_the_mode_its_run_was_queued_with(sim_drone):
    llm = FakeLLM('l("How high?");', "tk(1);", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-v4-pro"))
    try:
        session.submit("take off", thinking="max")
        prompt = _wait_prompt(session, "question")
        session.reply(prompt["id"], text="1 m")
        wait_idle(session)
        assert session.run.result == "completed"
        assert _thinking_requests(llm) == ["enabled"] * 3
        assert [request["reasoning_effort"] for request in llm.requests] == ["max"] * 3
    finally:
        session.close()


def test_thinking_is_refused_for_a_model_without_it(sim_drone):
    session = FlightSession(sim_drone, planner=Planner(FakeLLM(), model="llama", provider="compatible"))
    try:
        with pytest.raises(ValueError, match="Thinking is unavailable"):
            session.submit("take off", thinking=True)
        assert not session.busy
        session.submit("/dsl tk(1);ld;", thinking=True)  # explicit plans never ask the model
        wait_idle(session)
        assert session.run.result == "completed"
    finally:
        session.close()


def test_per_run_model_override_validates_and_does_not_mutate_default(sim_drone):
    llm = FakeLLM("tk(1);ld;", ok_review())
    planner = Planner(llm, model="deepseek-flash", provider="deepseek")
    session = FlightSession(sim_drone, planner=planner)
    try:
        with pytest.raises(ValueError, match="not available"):
            session.submit("take off", model="gpt-5.4-mini", thinking="high")
        assert not session.busy and not llm.requests

        session.submit("take off and land", model="deepseek-v4-pro", thinking="high")
        wait_idle(session)
        assert session.run.result == "completed"
        assert session.planner is planner and planner.model == "deepseek-flash" and planner.thinking is False
        assert [r["model"] for r in llm.requests] == ["deepseek-v4-pro", "deepseek-v4-pro"]
        assert [r["reasoning_effort"] for r in llm.requests] == ["high", "high"]
    finally:
        session.close()


@pytest.mark.parametrize(("content", "finish_reason", "expected"), [
    ("<think>tk(1);mf(2);ld;</think>\ntk(1);ld;", "stop", "completed"),
    ("<think>tk(1);mf(2);ld;", "stop", "failed"),
    ("<think>tk(1);mf(2);ld;</think>", "stop", "failed"),
    ("tk(1);ld;", "length", "failed"),
    (None, "stop", "failed"),
])
def test_only_complete_final_assistant_content_can_fly(sim_drone, monkeypatch, content, finish_reason, expected):
    llm = FakeLLM(content)

    def create(**request):
        response = llm.create(**request)
        response.choices[0].finish_reason = finish_reason
        response.choices[0].message.reasoning_content = "tk(1);mf(2);ld;"
        return response

    monkeypatch.setattr(llm.chat.completions, "create", create)
    session = FlightSession(sim_drone, planner=Planner(llm, model="m", provider="compatible"), review=False)
    try:
        session.submit("take off and land")
        wait_idle(session)
        assert session.run.result == expected
        commands = [step["command"] for step in session.run.steps]
        assert commands == (["tk(1);", "ld;"] if expected == "completed" else [])
    finally:
        session.close()


def test_empty_reply_is_an_error_not_an_empty_plan(sim_drone):
    session = FlightSession(sim_drone, planner=Planner(FakeLLM(""), model="m", thinking=False))
    session.submit("fly")
    wait_idle(session)
    run = session.run.to_dict()
    assert run["result"] == "failed" and "reply was empty" in run["summary"]
    session.close()


def test_land_interrupts_a_long_move(sim_drone):
    sim_drone.time_scale = sim_drone.tello.time_scale = 0.05
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);mf(5);")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(
            s["status"] == "running" and s["command"] == "mf(5);" for s in (session.run.steps if session.run else [])):
        time.sleep(0.01)
    time.sleep(0.1)
    started = time.monotonic()
    session.land()
    wait_idle(session)
    assert time.monotonic() - started < 0.4  # the 10.6 s (0.53 s scaled) move was cut short
    run = session.run.to_dict()
    assert run["result"] == "cancelled" and run["steps"][1]["status"] == "cancelled"
    assert not sim_drone.flying and "stop" in sim_drone.tello.log
    session.close()


@pytest.mark.parametrize("raw, name", [
    ("Square flight", "Square flight"),
    ('"Square flight."', "Square flight"),
    ("Title: **Out and back**\n", "Out and back"),
    ("\n  Return   home  \nextra line", "Return home"),
])
def test_clean_title(raw, name):
    assert clean_title(raw) == name


def test_planner_names_a_mission():
    llm = FakeLLM("“Square flight.”")
    assert Planner(llm, model="m").title("Take off, fly a 1 metre square, then land.") == "Square flight"
    request = llm.requests[0]
    assert request["max_tokens"] == 24
    assert "Take off, fly a 1 metre square" in request["messages"][1]["content"]
