"""The contract bridge: FlightSession events translated for the React UI (docs/event-contract.md)."""
import json
import socket
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from conftest import FakeLLM, ok_review
from drone_harness.api.bridge import ContractBridge, describe_step, expectation
from drone_harness.api.server import WebApp
from drone_harness.chats import ChatStore
from drone_harness.drone import SimTello, TelloDriver
from drone_harness.flight.dsl import compile_plan
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner

RUN_EVENTS = {"run.started", "plan.created", "plan.approved", "task.started", "command.sent", "command.result",
              "verify.result", "telemetry.sample", "truth.sample", "run.finished"}


def wait_for(bridge, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = bridge.events_after(0)
        if predicate(events):
            return events
        time.sleep(0.02)
    raise AssertionError(f"Timed out; last events: {[e['type'] for e in bridge.events_after(0)][-15:]}")


def finished(events):
    return any(e["type"] == "run.finished" for e in events)


@pytest.fixture
def bridge(sim_drone):
    session = FlightSession(sim_drone)
    bridge = ContractBridge(session)
    yield bridge
    session.close()
    bridge.close()


def test_opens_with_session_links_and_preflight(bridge):
    events = bridge.events_after(0)
    assert events[0]["type"] == "session.started" and events[0]["seq"] == 1
    assert events[0]["mode"] == "sim" and events[0]["schemaVersion"] == 1
    assert events[0]["limits"]["maxAltitudeCm"] == 250
    assert events[0]["llm"] is False and "model" not in events[0]  # no planner, no model to show
    checks = {e["check"]: e["state"] for e in events if e["type"] == "preflight.check"}
    assert checks.pop("area_clear") == "pending" and set(checks.values()) == {"pass"} and len(checks) == 7
    assert bridge.handle({"type": "preflight.confirm", "check": "area_clear"}) == (True, None)
    assert bridge.events_after(0)[-1]["state"] == "pass"


def test_real_drone_link_updates_while_grounded(sim_drone, monkeypatch):
    sim_drone.kind = "tt"
    telemetry = {"connected": True, "fresh": True, "battery": 80}
    monkeypatch.setattr(sim_drone, "telemetry", lambda: dict(telemetry))
    session = FlightSession(sim_drone)
    bridge = ContractBridge(session)

    def link_states(events):
        return [e["state"] for e in events if e["type"] == "link.status" and e["link"] == "pi_drone"]

    try:
        assert link_states(bridge.events_after(0)) == ["ok"]
        telemetry["fresh"] = False
        wait_for(bridge, lambda events: link_states(events) == ["ok", "down"])
        telemetry["fresh"] = True
        events = wait_for(bridge, lambda events: link_states(events) == ["ok", "down", "ok"])
        assert not any(e["type"] == "run.started" for e in events)
    finally:
        session.close()
        bridge.close()


def test_dsl_run_maps_to_contract_events(bridge):
    assert bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);mu(0.5);tcw(90);mf(1);ld;",
                          "strategy": "llm_replan"}) == (True, None)
    events = wait_for(bridge, lambda es: finished(es) and any(e["type"] == "truth.sample" for e in es))
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert all(isinstance(e["t"], int) for e in events)
    assert RUN_EVENTS <= {e["type"] for e in events}

    plan = next(e for e in events if e["type"] == "plan.created")["plan"]
    assert [t["id"] for t in plan["tasks"]] == ["t1", "t2", "t3", "t4", "t5"]
    assert [t["action"]["kind"] for t in plan["tasks"]] == ["takeoff", "ascend", "rotate", "move", "land"]
    assert [t["verifiable"] for t in plan["tasks"]] == [True, True, True, False, True]
    assert plan["requiresApproval"] is False

    started = {e["taskId"]: e["expected"] for e in events if e["type"] == "task.started"}
    assert started["t2"]["metric"] == "altitude_cm" and started["t2"]["target"] == pytest.approx(150, abs=20)
    assert started["t3"] == {"metric": "yaw_delta_deg", "target": 90, "tolerance": 8.0,
                             "baseline": pytest.approx(0, abs=5)}
    assert started["t4"] is None
    sample = [e for e in events if e["type"] == "telemetry.sample"][-1]
    assert {"forwardCm", "rightCm", "rollDeg", "pitchDeg"} <= sample.keys()

    verdicts = {e["taskId"]: e for e in events if e["type"] == "verify.result"}
    assert [verdicts[t]["verdict"] for t in ("t1", "t2", "t3", "t4", "t5")] == \
        ["verified", "verified", "verified", "unverified", "verified"]
    assert verdicts["t3"]["observed"] == pytest.approx(90, abs=8)

    done = events[[e["type"] for e in events].index("run.finished")]
    assert done["outcome"] == "success" and done["truth"] == "success", done
    assert done["stats"]["flightMs"] > 0 and done["stats"]["corrections"] >= 0

    # Every run-scoped event names the run.
    run_id = next(e for e in events if e["type"] == "run.started")["runId"]
    assert all(e["runId"] == run_id for e in events if e["type"] in RUN_EVENTS)


def test_a_run_for_the_other_mode_is_declined(bridge):
    accepted, reason = bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);", "mode": "real"})
    assert not accepted and "simulator" in reason and not bridge.session.busy
    assert bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);ld;", "mode": "sim"}) == (True, None)
    wait_for(bridge, finished)


def test_simulator_world_pose_is_independent_of_takeoff_reference(bridge, sim_drone):
    # Scenario setup only: no network, hardware, or planner calls.
    sim_drone.tello.teleport(x_m=1.25, y_m=-0.5, z_m=0.8, yaw_deg=90)
    sim_drone.set_position_estimate(0, 0)
    bridge.session.events.emit("run.started", runId=1, instruction="sample pose", source="dsl")
    bridge.sample()
    sample = [e for e in bridge.events_after(0) if e["type"] == "truth.sample"][-1]
    assert sample["xCm"] == 125 and sample["yCm"] == -50
    assert sample["headingDeg"] == 90 and sample["altitudeCm"] == 80
    assert sample["flying"] is False
    assert sample["pitchDeg"] == 0 and sample["rollDeg"] == 0
    # New takeoff references and position estimates do not move the simulated world.
    sim_drone._yaw_ref = 90
    bridge.sample()
    sample = [e for e in bridge.events_after(0) if e["type"] == "truth.sample"][-1]
    assert sample["yawDeg"] == 0 and sample["headingDeg"] == 90
    assert sample["xCm"] == 125 and sample["yCm"] == -50


def test_real_mode_never_emits_simulator_pose(bridge):
    # Exercise the REAL branch against the simulator stub, never physical hardware.
    bridge.mode = "real"
    bridge.session.events.emit("run.started", runId=1, instruction="sample pose", source="dsl")
    bridge.sample()
    events = bridge.events_after(0)
    assert any(e["type"] == "telemetry.sample" for e in events)
    assert not any(e["type"] == "truth.sample" for e in events)
    assert not any("xCm" in e or "headingDeg" in e for e in events)


def test_preset_by_scenario_id(bridge):
    assert bridge.handle({"type": "run.start", "instruction": "Fly a square", "scenarioId": "square",
                          "strategy": "rule_based"}) == (True, None)
    events = wait_for(bridge, finished)
    assert next(e for e in events if e["type"] == "run.started")["instruction"] == "Fly a square"
    assert next(e for e in events if e["type"] == "run.finished")["outcome"] == "success"


def test_follow_up_message_starts_a_new_run(bridge):
    bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);", "strategy": "rule_based"})
    wait_for(bridge, finished)
    time.sleep(0.1)
    assert bridge.handle({"type": "user.message", "text": "/dsl ld;"}) == (True, None)
    events = wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 2)
    assert [e["runId"] for e in events if e["type"] == "run.started"] == ["r1", "r2"]


def test_question_and_approval_round_trip(sim_drone):
    llm = FakeLLM('l("How high?|1 m|1.5 m");', "tk(1.5);", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"), require_approval=True)
    bridge = ContractBridge(session)
    try:
        bridge.handle({"type": "run.start", "instruction": "take off", "strategy": "llm_replan"})
        events = wait_for(bridge, lambda es: any(e["type"] == "question.asked" for e in es))
        asked = next(e for e in events if e["type"] == "question.asked")
        assert (asked["runId"], asked["text"], asked["options"]) == ("r1", "How high?", ["1 m", "1.5 m"])
        assert bridge.handle({"type": "user.message", "runId": "r1", "text": "1.5 metres"}) == (True, None)
        events = wait_for(bridge, lambda es: any(e["type"] == "plan.created" for e in es))
        plan = next(e for e in events if e["type"] == "plan.created")["plan"]
        assert plan["requiresApproval"] is True
        accepted, reason = bridge.handle({"type": "user.message", "runId": "r1", "text": "go"})
        assert not accepted and "Approve" in reason
        assert bridge.handle({"type": "plan.approve", "runId": "r1", "planId": plan["id"]}) == (True, None)
        events = wait_for(bridge, finished)
        types = [e["type"] for e in events]
        assert types.count("llm.call_started") == types.count("llm.call_finished") == 3
        assert next(e for e in events if e["type"] == "plan.approved")["by"] == "user"
        assert next(e for e in events if e["type"] == "message.user")["text"] == "1.5 metres"
        assert next(e for e in events if e["type"] == "run.finished")["outcome"] == "success"
    finally:
        session.close()
        bridge.close()


def test_skipping_a_question_ends_the_run_without_flying(sim_drone):
    llm = FakeLLM('l("How high?");')
    session = FlightSession(sim_drone, planner=Planner(llm, model="m"))
    bridge = ContractBridge(session)
    try:
        bridge.handle({"type": "run.start", "instruction": "take off", "strategy": "llm_replan"})
        wait_for(bridge, lambda es: any(e["type"] == "question.asked" for e in es))
        assert bridge.handle({"type": "question.skip", "runId": "r1"}) == (True, None)
        events = wait_for(bridge, finished)
        done = next(e for e in events if e["type"] == "run.finished")
        assert done["outcome"] == "stopped" and "skipped" in done["report"]
        assert not sim_drone.flying
        accepted, reason = bridge.handle({"type": "question.skip", "runId": "r1"})
        assert not accepted and "Nothing is waiting" in reason
    finally:
        session.close()
        bridge.close()


def test_hold_stops_the_run_until_released():
    drone = TelloDriver(SimTello(time_scale=0.05, seed=3), kind="sim", keepalive_s=0.05)
    drone.connect()
    session = FlightSession(drone)
    bridge = ContractBridge(session)
    try:
        bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);hv(30);ld;", "strategy": "rule_based"})
        wait_for(bridge, lambda es: any(e["type"] == "task.started" and e["taskId"] == "t2" for e in es))
        assert bridge.handle({"type": "safety.stop", "action": "hold"}) == (True, None)
        events = wait_for(bridge, finished)
        assert next(e for e in events if e["type"] == "safety.state")["state"] == "holding"
        assert next(e for e in events if e["type"] == "run.finished")["outcome"] == "stopped"
        assert drone.flying
        accepted, reason = bridge.handle({"type": "run.start", "instruction": "/dsl ld;", "strategy": "rule_based"})
        assert not accepted and "holding" in reason
        assert bridge.handle({"type": "safety.release"}) == (True, None)
        assert bridge.events_after(0)[-1]["type"] == "safety.state"
        assert bridge.handle({"type": "safety.stop", "action": "land"}) == (True, None)
        wait_for(bridge, lambda es: es[-1]["type"] != "safety.state" or es[-1]["state"] == "normal")
        deadline = time.monotonic() + 10
        while drone.flying and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not drone.flying
    finally:
        session.close()
        bridge.close()


def test_preset_waits_for_approval_and_emergency_cancels_it(sim_drone):
    session = FlightSession(sim_drone, require_approval=True)
    bridge = ContractBridge(session)
    try:
        assert bridge.handle({"type": "run.start", "scenarioId": "hop"}) == (True, None)
        events = wait_for(bridge, lambda es: any(e["type"] == "plan.created" for e in es))
        plan = next(e["plan"] for e in events if e["type"] == "plan.created")
        assert plan["requiresApproval"] and not sim_drone.flying
        assert bridge.handle({"type": "safety.stop", "action": "kill"}) == (True, None)
        events = wait_for(bridge, finished)
        assert any(e["type"] == "safety.state" and e["state"] == "killed" for e in events)
        assert not any(e["type"] == "plan.approved" for e in events)
        assert "takeoff" not in sim_drone.tello.log
    finally:
        session.close()
        bridge.close()


def test_rejected_plan_is_a_notice_and_a_failed_run(bridge):
    bridge.handle({"type": "run.start", "instruction": "/dsl tk(3);", "strategy": "rule_based"})
    events = wait_for(bridge, finished)
    done = next(e for e in events if e["type"] == "run.finished")
    assert done["outcome"] == "failed" and "rejected" in done["report"] and done["truth"] is None


def test_unknown_and_invalid_requests_are_declined(bridge):
    assert bridge.handle({"type": "nope"})[0] is False
    assert bridge.handle({"type": "run.start", "instruction": "  "})[0] is False
    assert bridge.handle({"type": "plan.approve", "runId": "r9", "planId": "p9"})[0] is False
    assert bridge.handle({"type": "safety.release"})[0] is False
    accepted, reason = bridge.handle({"type": "run.start", "instruction": "take off", "strategy": "llm_replan"})
    assert not accepted and "Settings → Models" in reason


@pytest.mark.parametrize("dsl, kind, label", [
    ("tk(1);", "takeoff", "Take off to 1 m"),
    ("tk;ml(0.5);", "move", "Left 0.5 m"),
    ("tk;go(1,0.5,0);", "go", "Fly forward 1 m, right 0.5 m"),
    ("tk;tccw(45);", "rotate", "Rotate left 45°"),
    ('tk;l("hi");', "say", "Say “hi”"),
    ("tk;rtl;", "return_home", "Return to takeoff and land"),
])
def test_describe_step(dsl, kind, label):
    action, text = describe_step(compile_plan(dsl)[-1])
    assert action["kind"] == kind and text == label


def test_expectations_follow_the_executor():
    tccw, o, mu = (compile_plan(c)[-1] for c in ("tk;tccw(270);", "tk;o;", "tk;mu(0.5);"))
    assert expectation(tccw, 1.0, 10.0)["target"] == 90       # 270° left ends 90° right of the start
    assert expectation(o, 1.0, -30.0) == {"metric": "yaw_delta_deg", "target": 30.0, "tolerance": 8.0,
                                          "baseline": -30.0}
    assert expectation(mu, 1.2, 0.0)["target"] == 170


# ---- HTTP ------------------------------------------------------------------------

@pytest.fixture
def app(sim_drone):
    web = WebApp(FlightSession(sim_drone), port=0)
    thread = threading.Thread(target=web.serve_forever, daemon=True)
    thread.start()
    yield web
    web.shutdown()


def post(app, path, body, origin=None):
    headers = {"Content-Type": "application/json", "Origin": origin or app.url,
               "Host": app.url.removeprefix("http://")}
    try:
        with urlopen(Request(app.url + path, data=json.dumps(body).encode(), headers=headers)) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def read_stream(app, count, last_event_id=None):
    """Read `count` events from /api/ui/stream with a raw socket (urllib buffers)."""
    port = app.server.server_port
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        extra = f"Last-Event-ID: {last_event_id}\r\n" if last_event_id else ""
        sock.sendall(f"GET /api/ui/stream HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{extra}\r\n".encode())
        buffer, events = b"", []
        while len(events) < count:
            buffer += sock.recv(65536)
            while b"\n\n" in buffer:
                block, buffer = buffer.split(b"\n\n", 1)
                fields = dict(line.split(": ", 1) for line in block.decode().splitlines()
                              if ": " in line and not line.startswith(":"))
                if "data" in fields:
                    events.append((fields["id"], json.loads(fields["data"])))
        return events


def test_stream_sends_events_and_resumes(app):
    first = read_stream(app, 3)
    assert [e["type"] for _, e in first][0] == "session.started"
    assert first[0][0] == f"{app.bridge.id}:1"
    resumed = read_stream(app, 1, last_event_id=first[1][0])
    assert resumed[0][1]["seq"] == 3
    # An id from another session starts over, so the UI resets on session.started.
    assert read_stream(app, 1, last_event_id="other:5")[0][1]["type"] == "session.started"


def test_command_endpoint(app):
    assert post(app, "/api/ui/command", {"type": "run.start", "instruction": "/dsl tk(1);ld;",
                                         "strategy": "rule_based"}) == (202, {"accepted": True})
    status, body = post(app, "/api/ui/command", {"type": "safety.release"})
    assert status == 409 and body["accepted"] is False and body["reason"]
    assert post(app, "/api/ui/command", {"type": "run.start"}, origin="http://evil.example")[0] == 403
    wait_for(app.bridge, finished)
    with urlopen(Request(app.url + "/api/ui/events?after=0",
                         headers={"Host": app.url.removeprefix("http://")})) as response:
        body = json.loads(response.read())
    assert body["session"] == app.bridge.id and body["events"][0]["type"] == "session.started"
    assert body["lastSeq"] == body["events"][-1]["seq"]


def test_session_names_the_model_that_plans(sim_drone):
    session = FlightSession(sim_drone, planner=Planner(FakeLLM(), model="deepseek-flash"))
    bridge = ContractBridge(session)
    try:
        started = bridge.events_after(0)[0]
        assert started["llm"] is True
        assert started["model"] == {
            "id": "deepseek-flash",
            "supportsThinking": True,
            "choices": [
                {"id": "deepseek-flash", "label": "DeepSeek V4.1 Flash", "supportsThinking": True},
                {"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro", "supportsThinking": True},
            ],
        }
        session.set_planner(Planner(FakeLLM(), model="llama", provider="compatible"))
        configured = wait_for(bridge, lambda es: any(e["type"] == "model.configured" for e in es))
        assert next(e for e in configured if e["type"] == "model.configured")["model"] == {"id": "llama"}
    finally:
        session.close()
        bridge.close()


def test_per_run_model_override_applies_to_start_and_follow_up(sim_drone):
    llm = FakeLLM("tk(1);", ok_review(), "hv(1);", ok_review(), "ld;", ok_review())
    planner = Planner(llm, model="deepseek-flash", provider="deepseek")
    session = FlightSession(sim_drone, planner=planner)
    bridge = ContractBridge(session)
    try:
        assert bridge.handle({
            "type": "run.start", "instruction": "take off", "strategy": "llm_replan",
            "model": {"id": "deepseek-v4-pro"}, "thinking": "high",
        }) == (True, None)
        wait_for(bridge, finished)
        time.sleep(0.1)
        assert session.planner is planner and planner.model == "deepseek-flash"

        assert bridge.handle({
            "type": "user.message", "text": "hover",
            "model": {"id": "deepseek-flash"}, "thinking": False,
        }) == (True, None)
        wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 2)
        time.sleep(0.1)

        # Omitting model keeps the configured default (backwards compatible with older callers).
        assert bridge.handle({"type": "user.message", "text": "land"}) == (True, None)
        events = wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 3)
        models = [e["model"] for e in events if e["type"] == "run.started"]
        assert models == [
            {"id": "deepseek-v4-pro", "thinking": True, "effort": "high"},
            {"id": "deepseek-flash"},
            {"id": "deepseek-flash"},
        ]
        assert [r["model"] for r in llm.requests] == [
            "deepseek-v4-pro", "deepseek-v4-pro",
            "deepseek-flash", "deepseek-flash",
            "deepseek-flash", "deepseek-flash",
        ]

        # Unsupported or cross-provider model overrides are declined without queueing a run.
        accepted, reason = bridge.handle({
            "type": "user.message", "text": "take off", "model": {"id": "gpt-5.4-mini"},
        })
        assert not accepted and "not available" in reason
        assert bridge.handle({"type": "user.message", "text": "take off", "model": "bad"}) == (False, "Choose a valid model.")
        assert len(llm.requests) == 6
    finally:
        session.close()
        bridge.close()


def test_clarification_reply_keeps_original_run_model_and_effort(sim_drone):
    llm = FakeLLM('l("How high?");', "tk(1);", ok_review())
    other = FakeLLM("ld;", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-flash"))
    bridge = ContractBridge(session)
    try:
        assert bridge.handle({
            "type": "run.start", "instruction": "take off", "strategy": "llm_replan",
            "model": {"id": "deepseek-v4-pro"}, "thinking": "max",
        }) == (True, None)
        wait_for(bridge, lambda es: any(e["type"] == "question.asked" for e in es))
        # Even if the provider changes or the composer sends a different model, the open run keeps its planner.
        session.set_planner(Planner(other, model="gpt-5.4-mini", provider="openai"))
        assert bridge.handle({
            "type": "user.message", "runId": "r1", "text": "1 m",
            "model": {"id": "deepseek-flash"}, "thinking": False,
        }) == (True, None)
        wait_for(bridge, finished)
        assert [r["model"] for r in llm.requests] == ["deepseek-v4-pro"] * 3
        assert [r.get("reasoning_effort") for r in llm.requests] == ["max"] * 3
        assert not other.requests
    finally:
        session.close()
        bridge.close()


def test_custom_configured_model_remains_available_alongside_catalog(sim_drone):
    llm = FakeLLM("tk(1);", ok_review(), "ld;", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-custom", provider="deepseek"))
    bridge = ContractBridge(session)
    try:
        started = bridge.events_after(0)[0]
        assert [c["id"] for c in started["model"]["choices"]] == [
            "deepseek-flash", "deepseek-v4-pro", "deepseek-custom",
        ]
        assert bridge.handle({
            "type": "run.start", "instruction": "take off", "strategy": "llm_replan",
            "model": {"id": "deepseek-v4-pro"}, "thinking": False,
        }) == (True, None)
        wait_for(bridge, finished)
        time.sleep(0.1)
        assert bridge.handle({
            "type": "user.message", "text": "land",
            "model": {"id": "deepseek-custom"}, "thinking": "low",
        }) == (True, None)
        wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 2)
        assert [r["model"] for r in llm.requests] == [
            "deepseek-v4-pro", "deepseek-v4-pro", "deepseek-custom", "deepseek-custom",
        ]
    finally:
        session.close()
        bridge.close()


def test_resumed_chat_follow_up_uses_selected_model_and_effort(sim_drone, tmp_path):
    llm = FakeLLM("tk(1);", ok_review(), "ld;", ok_review())
    store = ChatStore(tmp_path / "chats.sqlite3")
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-flash", provider="deepseek"))
    bridge = ContractBridge(session, store)
    try:
        assert bridge.handle({
            "type": "run.start", "instruction": "take off", "strategy": "llm_replan",
            "model": {"id": "deepseek-flash"}, "thinking": False,
        }) == (True, None)
        wait_for(bridge, finished)
        first_chat = bridge.chat_id
        assert first_chat is not None
        time.sleep(0.1)
        assert bridge.handle({"type": "chat.new"}) == (True, None)
        assert bridge.handle({"type": "chat.resume", "chatId": first_chat}) == (True, None)
        assert bridge.handle({
            "type": "user.message", "text": "land now",
            "model": {"id": "deepseek-v4-pro"}, "thinking": "high",
        }) == (True, None)
        events = wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 3)
        last_started = [e for e in events if e["type"] == "run.started"][-1]
        assert last_started["model"] == {"id": "deepseek-v4-pro", "thinking": True, "effort": "high"}
        assert [r["model"] for r in llm.requests] == [
            "deepseek-flash", "deepseek-flash", "deepseek-v4-pro", "deepseek-v4-pro",
        ]
        assert [r.get("reasoning_effort") for r in llm.requests] == [None, None, "high", "high"]
    finally:
        session.close()
        bridge.close()
        store.close()


def test_the_composer_mode_applies_to_the_next_run(sim_drone):
    llm = FakeLLM("tk(1);", ok_review(), "ld;", ok_review())
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-flash"))
    bridge = ContractBridge(session)
    try:
        assert bridge.handle({"type": "run.start", "instruction": "take off", "strategy": "llm_replan",
                              "thinking": "high"}) == (True, None)
        wait_for(bridge, finished)
        time.sleep(0.1)
        assert bridge.handle({"type": "user.message", "text": "land", "thinking": False}) == (True, None)
        events = wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 2)
        models = [e["model"] for e in events if e["type"] == "run.started"]
        assert models == [{"id": "deepseek-flash", "thinking": True, "effort": "high"}, {"id": "deepseek-flash"}]
        assert [r["extra_body"]["thinking"]["type"] for r in llm.requests] == ["enabled"] * 2 + ["disabled"] * 2
        declined = bridge.handle({"type": "user.message", "text": "land", "thinking": "yes"})
        assert [request.get("reasoning_effort") for request in llm.requests] == ["high", "high", None, None]
        assert declined == (False, "Choose Instant, Low, High, or Max.")
    finally:
        session.close()
        bridge.close()


def test_thinking_is_declined_for_a_model_without_it(sim_drone):
    session = FlightSession(sim_drone, planner=Planner(FakeLLM(), model="llama", provider="compatible"))
    bridge = ContractBridge(session)
    try:
        accepted, reason = bridge.handle({"type": "run.start", "instruction": "take off", "strategy": "llm_replan",
                                          "thinking": True})
        assert not accepted and "Thinking is unavailable" in reason
        assert "supportsThinking" not in bridge.events_after(0)[0]["model"]
    finally:
        session.close()
        bridge.close()
