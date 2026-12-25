"""The contract bridge: FlightSession events translated for the React UI (docs/event-contract.md)."""
import json
import socket
import threading
import time
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from conftest import FakeLLM
from drone_harness.api.bridge import ContractBridge, describe_step, expectation
from drone_harness.api.server import WebApp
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


def test_the_battery_is_live_between_runs_and_unknown_without_state_packets(sim_drone, monkeypatch):
    """As the driver does, `telemetry` keeps the last packet's battery after packets stop."""
    sim_drone.kind = "tt"
    telemetry = {"connected": True, "fresh": True, "battery": 73}
    monkeypatch.setattr(sim_drone, "telemetry", lambda: dict(telemetry))
    session = FlightSession(sim_drone)
    bridge = ContractBridge(session)

    def reported(events):
        return [e["batteryPct"] for e in events if e["type"] == "drone.battery"]

    def check(events):
        return [(e["state"], e["detail"]) for e in events
                if e["type"] == "preflight.check" and e["check"] == "battery"][-1]

    try:
        wait_for(bridge, lambda events: reported(events) == [73])
        telemetry["battery"] = 65  # no run is going
        events = wait_for(bridge, lambda events: reported(events) == [73, 65] and check(events)[1] == "65%")
        assert check(events) == ("pass", "65%")
        telemetry["fresh"] = False
        wait_for(bridge, lambda events: reported(events) == [73, 65, None] and check(events) == ("pending", "Unknown"))
        telemetry.update(fresh=True, battery=session.envelope.min_battery_pct)  # takeoff is allowed at the minimum
        wait_for(bridge, lambda events: reported(events)[3:] == [20] and check(events) == ("pass", "20%"))
        telemetry["battery"] = 19
        events = wait_for(bridge, lambda events: check(events) == ("fail", "19%"))
        assert not any(e["type"] == "telemetry.sample" for e in events)
    finally:
        session.close()
        bridge.close()


def test_a_sample_without_a_recent_battery_reading_leaves_it_out(bridge, sim_drone, monkeypatch):
    bridge.mode = "real"
    telemetry = {**sim_drone.telemetry(), "fresh": True, "battery": 0}
    monkeypatch.setattr(sim_drone, "telemetry", lambda: dict(telemetry))
    bridge.session.events.emit("run.started", runId=1, instruction="sample battery", source="dsl")

    def last_sample():
        bridge.sample()
        return [e for e in bridge.events_after(0) if e["type"] == "telemetry.sample"][-1]

    assert last_sample()["batteryPct"] == 0  # an empty battery is a reading
    telemetry["battery"] = None
    assert "batteryPct" not in last_sample()
    telemetry.update(battery=59, fresh=False)
    assert "batteryPct" not in last_sample()


def test_the_battery_check_follows_the_simulated_battery(bridge, sim_drone):
    sim_drone.tello._battery = 15.0
    events = wait_for(bridge, lambda events: events[-1]["type"] == "preflight.check"
                      and events[-1]["check"] == "battery")
    assert (events[-1]["state"], events[-1]["detail"]) == ("fail", "15%")
    assert [e["batteryPct"] for e in events if e["type"] == "drone.battery"] == [100, 15]


def test_a_height_judged_from_h_is_reported_against_the_h_target(bridge, sim_drone, monkeypatch):
    """Over a 40 cm box the ToF reads 0.4 m less than `h`. A climb that loses the ToF is judged from
    `h`: the UI must show that target, not the one 0.4 m lower guessed from the ToF at the start."""
    monkeypatch.setattr(sim_drone, "time_scale", sim_drone.tello.time_scale)  # the ToF wait at its pace
    lost = threading.Event()
    state = sim_drone.tello.get_current_state

    def packet():
        p = dict(state())
        truth = sim_drone.tello.truth()
        if truth["flying"] and truth["x"] > 0.5:
            p["tof"] -= 40
        if lost.is_set():
            p["tof"] = 6553
        return p

    monkeypatch.setattr(sim_drone.tello, "get_current_state", packet)
    assert bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);mf(1);"}) == (True, None)
    wait_for(bridge, finished)  # the plan stops over the box
    while bridge.session.busy:
        time.sleep(0.02)
    move = sim_drone.move

    def move_then_lose_the_tof(direction, distance):
        move(direction, distance)
        lost.set()

    monkeypatch.setattr(sim_drone, "move", move_then_lose_the_tof)
    assert bridge.handle({"type": "run.start", "instruction": "/dsl mu(0.5);"}) == (True, None)
    events = wait_for(bridge, lambda es: sum(e["type"] == "run.finished" for e in es) == 2)
    guessed = [e for e in events if e["type"] == "task.started"][-1]["expected"]["target"]
    result = [e for e in events if e["type"] == "verify.result"][-1]
    assert result["verdict"] == "verified", result
    assert result["expected"]["target"] == pytest.approx(guessed + 40, abs=5)  # in `h`: the box's 40 cm higher
    assert abs(result["residual"]) <= result["expected"]["tolerance"]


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


def test_a_move_measured_by_mission_pads_is_reported_as_a_distance(bridge, sim_drone, monkeypatch):
    monkeypatch.setattr(sim_drone, "time_scale", sim_drone.tello.time_scale)  # the pad waits at its pace
    bridge.session.set_limits({"mission_pads": True})
    assert bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);mf(1);mr(1.5);ld;"}) == (True, None)
    events = wait_for(bridge, finished)
    plan = next(e for e in events if e["type"] == "plan.created")["plan"]
    assert [t["verifiable"] for t in plan["tasks"]] == [True, True, True, True]
    verdicts = {e["taskId"]: e for e in events if e["type"] == "verify.result"}
    assert verdicts["t2"]["verdict"] == "verified", verdicts["t2"]
    assert verdicts["t2"]["expected"] == {"metric": "distance_cm", "target": 100, "tolerance": 20}
    assert verdicts["t2"]["observed"] == pytest.approx(100, abs=20)
    assert verdicts["t2"]["residual"] == 100 - verdicts["t2"]["observed"]
    assert verdicts["t3"]["verdict"] == "unverified" and verdicts["t3"]["expected"] is None  # no pad there


@pytest.mark.parametrize("pads", [True, False])
def test_telemetry_names_the_mission_pad_in_view_while_pads_are_on(bridge, sim_drone, pads):
    """From the simulator: pad 1 under the drone, none 1 m ahead of it, and nothing once it has landed."""
    bridge.session.set_limits({"mission_pads": pads, "pad_gap_m": 1.8})
    bridge.session.events.emit("run.started", runId=1, instruction="sample pads", source="dsl")

    def shown():
        time.sleep(0.15)  # a new state packet, and the simulator's keepalive reading it
        bridge.sample()
        return [e for e in bridge.events_after(0) if e["type"] == "telemetry.sample"][-1].get("missionPad", "—")

    sim_drone.takeoff()
    sim_drone.tello.teleport(x_m=0, y_m=0, z_m=0.8)
    over = shown()
    sim_drone.tello.teleport(x_m=1, y_m=0, z_m=0.8)
    beside = shown()
    sim_drone.land()
    bridge.session.events.emit("run.finished", runId=1, outcome="done", summary="")
    assert [over, beside, shown()] == ([1, None, "—"] if pads else ["—"] * 3)


def test_a_run_for_the_other_mode_is_declined(bridge):
    accepted, reason = bridge.handle({"type": "run.start", "instruction": "/dsl tk(1);", "mode": "real"})
    assert not accepted and "Choose Simulator" in reason and not bridge.session.busy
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
    llm = FakeLLM('l("How high?|1 m|1.5 m");', "tk(1.5);")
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
        assert types.count("llm.call_started") == types.count("llm.call_finished") == 2
        assert next(e for e in events if e["type"] == "plan.approved")["by"] == "user"
        assert next(e for e in events if e["type"] == "message.user")["text"] == "1.5 metres"
        assert next(e for e in events if e["type"] == "run.finished")["outcome"] == "success"
    finally:
        session.close()
        bridge.close()


def test_cancelling_a_plan_ends_the_run_without_flying_or_holding(sim_drone):
    session = FlightSession(sim_drone, require_approval=True)
    bridge = ContractBridge(session)
    try:
        bridge.handle({"type": "run.start", "scenarioId": "hop"})
        events = wait_for(bridge, lambda es: any(e["type"] == "plan.created" for e in es))
        plan = next(e for e in events if e["type"] == "plan.created")["plan"]["id"]
        for wrong in ({"runId": "r9", "planId": plan}, {"runId": "r1", "planId": "p9"}, {"runId": "r1"}):
            assert bridge.handle({"type": "plan.reject", **wrong})[0] is False
        assert bridge.handle({"type": "plan.reject", "runId": "r1", "planId": plan}) == (True, None)
        events = wait_for(bridge, finished)
        end = next(e for e in events if e["type"] == "run.finished")
        assert end["outcome"] == "stopped" and "nothing was flown" in end["report"]
        assert "takeoff" not in sim_drone.tello.log and not session.holding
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
    assert not accepted and "Settings, Models" in reason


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
        assert started["llm"] is True and started["model"] == {"id": "deepseek-flash"}
    finally:
        session.close()
        bridge.close()


@pytest.mark.parametrize("kind", ["run.start", "user.message"])
def test_a_request_can_set_the_thinking_level(sim_drone, kind):
    llm = FakeLLM("tk(1);ld;")
    session = FlightSession(sim_drone, planner=Planner(llm, model="m", thinking=False))
    bridge = ContractBridge(session)
    try:
        key = "instruction" if kind == "run.start" else "text"
        assert bridge.handle({"type": kind, key: "hop", "thinking": "huge"})[0] is False
        assert bridge.handle({"type": kind, key: "hop", "thinking": "low"}) == (True, None)
        deadline = time.monotonic() + 30
        while session.busy and time.monotonic() < deadline:
            time.sleep(0.02)
        assert "extra_body" not in llm.requests[0] and llm.requests[0]["reasoning_effort"] == "low"
        started = next(e for e in bridge.events_after(0) if e["type"] == "run.started")
        assert started["model"] == {"id": "m", "effort": "low"}
    finally:
        bridge.close()
        session.close()


def test_a_request_can_choose_the_model(sim_drone):
    llm = FakeLLM("tk(1);ld;")
    providers = SimpleNamespace(offered=lambda: ["deepseek-flash", "deepseek-v4-pro"], client=lambda model: llm,
                                levels=lambda model: ["instant"])
    session = FlightSession(sim_drone, planner=Planner(llm, model="deepseek-flash", thinking=False, providers=providers))
    bridge = ContractBridge(session)
    try:
        request = {"type": "run.start", "instruction": "hop"}
        assert bridge.handle({**request, "model": "deepseek-v4-pro"})[0] is False
        assert bridge.handle({**request, "model": {"id": "gpt-4"}})[0] is False
        assert bridge.handle({**request, "model": {"id": "deepseek-v4-pro"}}) == (True, None)
        deadline = time.monotonic() + 30
        while session.busy and time.monotonic() < deadline:
            time.sleep(0.02)
        assert llm.requests[0]["model"] == "deepseek-v4-pro"
        started = next(e for e in bridge.events_after(0) if e["type"] == "run.started")
        assert started["model"] == {"id": "deepseek-v4-pro"}
    finally:
        bridge.close()
        session.close()

