import threading
import time
from unittest.mock import Mock

import pytest

from conftest import FakeLLM
from drone_harness.planner import Planner, parse_draft
from drone_harness.planner.llm import THINKING_MAX_TOKENS, THINKING_TIMEOUT_S, clean_title
from drone_harness.drone.driver import DroneError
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


def test_session_plans_and_flies(sim_drone):
    llm = FakeLLM("tk(1);mf(1);")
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
    llm = FakeLLM("tk(1);mf(9);", "tk(1);mf(4);")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"))
    session.submit("take off and fly up to 4 m forward")
    wait_idle(session)
    assert session.run.to_dict()["plan"] == "tk(1);mf(4);"
    draft, reason = llm.requests[1]["messages"][-2:]
    assert draft["content"] == "Plan: tk(1);mf(9);" and "refused: Step 3 mf(4.5); would fly 9.00 m" in reason["content"]
    session.close()


def test_question_then_answer_then_approval(sim_drone):
    llm = FakeLLM('l("How high?");', "tk(1.5);")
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


def test_land_while_a_step_waits_for_the_tof_is_not_cut_short_by_its_own_stop(sim_drone, monkeypatch):
    """/land while a move's end waits for a ToF reading ends the wait at once, and the worker lands.
    The `stop` the landing sends for the move in flight must go before that `land`, not cut it
    short (it did in 4 of 5 simulator runs: "Landing failed", the drone left hovering)."""
    monkeypatch.setattr("drone_harness.flight.executor.TOF_GAP_S", 10.0)  # 10 s, unless cut short
    lost, waiting = threading.Event(), threading.Event()
    state = sim_drone.tello.get_current_state

    def packet():
        p = dict(state())
        if lost.is_set() and sim_drone.tello.truth()["flying"]:
            p["tof"] = 6553
        return p

    monkeypatch.setattr(sim_drone.tello, "get_current_state", packet)
    move = sim_drone.move

    def move_then_lose_the_tof(direction, distance):
        move(direction, distance)
        lost.set()
        waiting.set()

    monkeypatch.setattr(sim_drone, "move", move_then_lose_the_tof)
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);mf(1);hv(30);")
    assert waiting.wait(10)
    time.sleep(0.05)  # in the wait
    session.land()
    wait_idle(session)
    assert not sim_drone.flying
    assert not any("Landing failed" in str(event) for event in session.events_after(0))
    log = sim_drone.tello.log
    assert "stop" not in log[max(i for i, command in enumerate(log) if command == "land"):]
    session.close()


@pytest.mark.parametrize("stop, says", [("land", "told to land"), ("hold", "left hovering"),
                                        ("emergency", "Emergency stop sent.")])
def test_a_stopped_run_says_how_it_left_the_drone(sim_drone, stop, says):
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);hv(30);")
    deadline = time.monotonic() + 5
    while not sim_drone.flying and time.monotonic() < deadline:
        time.sleep(0.01)
    getattr(session, stop)()
    wait_idle(session)
    assert says in session.run.summary
    session.close()


def test_a_landing_asked_for_as_a_run_ends_is_not_forgotten(sim_drone):
    """/land comes in the moment between the worker's last look for one and the session being idle."""
    class Moment(FlightSession):
        def __setattr__(self, name, value):
            if name == "_busy" and value is False and self.__dict__.pop("land_now", False):
                asked = threading.Thread(target=self.land)  # the web page's request has its own thread
                asked.start()
                asked.join(0.2)  # it may have to wait for the lock the worker holds
            super().__setattr__(name, value)

    session = Moment(sim_drone)
    session.__dict__["land_now"] = True
    session.submit("/dsl tk(1);")
    deadline = time.monotonic() + 5
    while (session.run is None or session.run.result is None or sim_drone.flying) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert session.run.result == "completed" and not sim_drone.flying
    wait_idle(session)
    assert [e["state"] for e in session.events_after(0) if e["type"] == "safety.state"] == ["landing", "normal"]
    session.close()


def test_a_failed_landing_holds_and_can_be_tried_again(sim_drone, monkeypatch):
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);")
    wait_idle(session)
    events = []
    monkeypatch.setattr(session.events, "emit", lambda kind, **data: events.append((kind, data)))
    with monkeypatch.context() as broken:
        broken.setattr(sim_drone, "land", Mock(side_effect=DroneError("land: no reply")))
        session.land()
        wait_idle(session)
    assert sim_drone.flying and session.holding
    states = [data for kind, data in events if kind == "safety.state"]
    assert (states[-1]["state"], states[-1]["summary"]) == ("holding", "Landing failed")

    session.land()
    wait_idle(session)
    assert not sim_drone.flying and not session.holding
    session.close()


def test_a_failed_landing_ends_when_the_drone_turns_out_to_be_down(sim_drone, monkeypatch):
    """The landing got no reply; the drone landed itself and came back after a restart."""
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);")
    wait_idle(session)
    with monkeypatch.context() as broken:
        broken.setattr(sim_drone, "land", Mock(side_effect=DroneError("land: no reply")))
        session.land()
        wait_idle(session)
    assert session.holding
    sim_drone.tello.send_control_command("land")  # it comes down, out of contact
    sim_drone.reconnect()                          # and answers again, on the ground
    deadline = time.monotonic() + 5
    while session.holding and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not session.holding and not sim_drone.flying
    states = [e for e in session.events_after(0) if e["type"] == "safety.state"]
    assert (states[-1]["state"], states[-1]["source"], states[-1]["summary"]) == ("normal", "supervisor", "Landed")
    session.close()


def test_an_operator_hold_after_a_failed_landing_waits_for_release(sim_drone, monkeypatch):
    """Esc after a failed landing makes the hold the operator's: the drone coming down does not end it."""
    session = FlightSession(sim_drone)
    session.submit("/dsl tk(1);")
    wait_idle(session)
    with monkeypatch.context() as broken:
        broken.setattr(sim_drone, "land", Mock(side_effect=DroneError("land: no reply")))
        session.land()
        wait_idle(session)
    session.hold()
    sim_drone.tello.send_control_command("land")
    sim_drone.reconnect()
    time.sleep(0.3)  # several sampler ticks
    assert session.holding and not sim_drone.flying
    session.release()
    session.close()


@pytest.mark.parametrize("stop", ["land", "hold"])
@pytest.mark.parametrize("stuck", ["plan", "correction"])
def test_stopping_does_not_wait_for_a_thinking_model(sim_drone, stop, stuck):
    reply = threading.Event()

    class SlowLLM(FakeLLM):
        def create(self, **request):
            if len(self.requests) == (0 if stuck == "plan" else 1):
                self.requests.append(request)
                reply.wait(30)  # still thinking
                raise RuntimeError("never read")
            return super().create(**request)

    llm = SlowLLM("tk(9);")  # refused, so the model is asked again
    session = FlightSession(sim_drone, planner=Planner(llm, model="m", thinking=True))
    try:
        session.submit("hop")
        deadline = time.monotonic() + 5
        while len(llm.requests) < (1 if stuck == "plan" else 2) and time.monotonic() < deadline:
            time.sleep(0.01)
        started = time.monotonic()
        getattr(session, stop)()
        wait_idle(session)
        assert time.monotonic() - started < 2
        assert session.run.result == "cancelled" and not sim_drone.flying
        assert len(llm.requests) == (1 if stuck == "plan" else 2)  # nothing asked after the stop
    finally:
        reply.set()
        session.close()


def test_natural_language_needs_a_model(sim_drone):
    session = FlightSession(sim_drone)
    with pytest.raises(Exception, match="Settings, Models"):
        session.submit("fly")
    session.close()


def _wait_prompt(session, kind, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        prompt = dict(session.prompt) if session.prompt else None
        if prompt and prompt["kind"] == kind:
            return prompt
        time.sleep(0.01)
    raise AssertionError(f"No {kind} prompt")


def test_thinking_is_disabled_by_default():
    llm = FakeLLM("tk(1);")
    Planner(llm, model="m", thinking=False).plan("take off", {"flying": False}, [])
    assert llm.requests[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert llm.requests[0]["max_tokens"] == 400


def test_thinking_can_be_turned_on_for_one_run():
    llm = FakeLLM("ld;", "ld;")
    planner = Planner(llm, model="m", thinking=False)
    planner.with_effort("max").plan("land", {"flying": False}, [])
    planner.plan("land", {"flying": False}, [])
    first = llm.requests[0]
    assert "extra_body" not in first and first["reasoning_effort"] == "max"
    assert first["max_tokens"] == THINKING_MAX_TOKENS and first["timeout"] == THINKING_TIMEOUT_S["max"]
    assert llm.requests[1]["extra_body"] == {"thinking": {"type": "disabled"}}


def test_a_mission_name_needs_no_thinking():
    llm = FakeLLM("Land")
    Planner(llm, model="m", thinking=True).title("land")
    assert llm.requests[0]["extra_body"] == {"thinking": {"type": "disabled"}}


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


def test_a_tt_flight_records_its_raw_state(tmp_path):
    """h, ToF and barometer side by side in state.csv, from the ground before the takeoff to the
    ground after the landing, so a flight's heights can be checked later."""
    import csv

    from drone_harness.drone import SimTello, TelloDriver

    driver = TelloDriver(SimTello(time_scale=0.1, seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    driver.kind = "tt"  # the simulator under the drone's kind: nothing touches hardware
    session = FlightSession(driver, runtime_dir=tmp_path)
    session.submit("/dsl tk(1);hv(0.5);ld;")
    wait_idle(session)
    assert session.run.result == "completed"
    time.sleep(0.3)
    session.close()
    with (session.folder / "state.csv").open() as file:
        header = next(csv.reader(file))
        file.seek(0)
        rows = list(csv.DictReader(file))
    assert len(header) == len(set(header))  # no column hides another
    assert {"clock", "h", "tof", "baro", "vgx", "vgy", "height_m", "h_offset_m", "step"} <= set(header)
    assert {"mid", "x", "y", "z", "mpry"} <= set(header)  # the mission pad, here with detection off
    assert all(r["mid"] == "-2" and r["mpry"].count(",") == 2 for r in rows)
    assert rows[0]["step"] == "tk(1);" and rows[0]["flying"] == "0"  # the takeoff, from the ground
    assert rows[0]["clock"].count(":") == 2
    hovering = [r for r in rows if r["step"] == "hv(0.5);"]
    assert hovering and all(r["flying"] == "1" and float(r["height_m"]) > 0.5 for r in hovering)
    assert rows[-1]["flying"] == "0"  # and the landing


def test_a_simulated_flight_records_no_raw_state(sim_drone, tmp_path):
    session = FlightSession(sim_drone, runtime_dir=tmp_path)
    session.submit("/dsl tk(1);hv(0.5);ld;")
    wait_idle(session)
    session.close()
    assert not (session.folder / "state.csv").exists()


@pytest.mark.parametrize("pads, says", [(False, "1 horizontal move could not be verified: the TT cannot measure"),
                                        (True, "1 horizontal move could not be verified: no mission pad measured it")])
def test_the_summary_says_why_moves_were_not_measured(sim_drone, monkeypatch, pads, says):
    monkeypatch.setattr(sim_drone, "time_scale", sim_drone.tello.time_scale)  # the pad waits at its pace
    session = FlightSession(sim_drone)
    try:
        session.set_limits({"mission_pads": pads})
        session.submit("/dsl tk(1);mf(1.5);ld;")  # no pad 1.5 m out
        wait_idle(session)
        assert session.run.result == "completed" and says in session.run.summary, session.run.summary
    finally:
        session.close()


@pytest.mark.parametrize("plans", [["tk(9);", "tk(9);"], ["tk(9);", "mf(1);", "tk(8);", "tk(9);"]])
def test_what_no_plan_can_do_is_asked_about_and_the_answer_is_planned(sim_drone, plans):
    llm = FakeLLM(*plans, "tk(2);", "tk(2);")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"))
    session.submit("Take off to 9 metres")
    asked = _wait_prompt(session, "question")
    assert asked["text"] == "I cannot fly that: tk(9) needs a height between 0.3 and 2.5 m. What should I do instead?"
    session.reply(asked["id"], text="2 metres then")
    wait_idle(session)
    assert session.run.result == "completed" and session.run.plan == "tk(2);"
    session.close()


def test_a_plan_that_is_only_written_wrong_is_not_asked_about(sim_drone):
    session = FlightSession(sim_drone, planner=Planner(FakeLLM("mf(1);", "mf(1);"), model="m"))
    session.submit("Go forward a metre")
    wait_idle(session)
    assert session.prompt is None and session.run.summary.startswith("No valid plan after several attempts")
    session.close()


@pytest.mark.parametrize("ending", ["not approved", "skipped", "refused"])
def test_a_request_that_flew_nothing_is_remembered_as_such(sim_drone, ending):
    """The next request must not take it for a flown one, nor for a question that is still open."""
    replies = {"not approved": ["tk(1);"], "skipped": ['l("How high?");', 'l("How high is low?");'],
               "refused": ['l("How high?");', "mf(1);", "mb(1);", "ml(1);", "mr(1);"]}[ending]
    llm = FakeLLM(*replies, "tk(1.5);")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"), require_approval=True)
    session.submit("Take off")
    if ending == "not approved":
        session.reply(_wait_prompt(session, "approval")["id"], approve=False)
    else:
        first = _wait_prompt(session, "question")["id"]
        session.reply(first, text="low")
        if ending == "skipped":
            while (session.prompt or {"id": first})["id"] == first:
                time.sleep(0.005)
            session.reply(session.prompt["id"], skip=True)
    wait_idle(session)
    assert session.history[-1]["content"].startswith("Executed: nothing. Outcome: ")
    session.submit("Take off to 1.5 metres")
    session.reply(_wait_prompt(session, "approval")["id"], approve=False)
    wait_idle(session)
    session.close()
    asked = llm.requests[-1]["messages"][-1]["content"]
    assert "(nothing was flown: " in asked and asked.endswith("\nRequest: Take off to 1.5 metres")
