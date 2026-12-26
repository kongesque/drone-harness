"""Flight limits changed from the web UI."""
import pytest

from conftest import speed
from drone_harness.api.server import WebApp
from drone_harness.drone import DroneError, SimTello, TelloDriver
from drone_harness.flight.dsl import Envelope
from drone_harness.flight.limits import load_limits, parse_limits, save_limits, ui_limits
from drone_harness.mission import FlightSession


@pytest.fixture
def app(sim_drone, tmp_path):
    path = tmp_path / "limits.json"
    web = WebApp(FlightSession(sim_drone), port=0, save_limits=lambda envelope: save_limits(path, envelope))
    web.limits_file = path
    yield web
    web.session.close()
    web.bridge.close()
    web.server.server_close()


def test_a_change_applies_is_announced_and_is_kept(app):
    assert app.set_limits({"maxAltitudeCm": 150, "minBatteryPct": 40}) == (True, None)
    envelope = app.session.envelope
    assert (envelope.max_height_m, envelope.max_radius_m, envelope.min_battery_pct) == (1.5, 5.0, 40)
    assert app.session.drone.min_takeoff_battery == 40
    events = app.bridge.events_after(0)
    changed = next(e for e in events if e["type"] == "limits.changed")
    assert changed["limits"] == {"maxAltitudeCm": 150, "maxRadiusCm": 500, "minBatteryPct": 40, "speedCmS": 50,
                                 "landBatteryPct": 10, "padGapCm": 80, "allowFlips": False,
                                 "approvePlans": True, "approveReplans": True, "missionPads": False}
    assert events[0]["limits"]["maxAltitudeCm"] == 250  # what was true then stays in the log
    assert load_limits(app.limits_file) == {"max_height_m": 1.5, "max_radius_m": 5.0, "min_battery_pct": 40,
                                            "speed_cm_s": 50, "land_battery_pct": 10, "pad_gap_m": 0.8,
                                            "allow_flips": False, "approve_plans": True, "approve_replans": True,
                                            "mission_pads": False}


def run_to_the_end(app, text) -> list[dict]:
    """Every UI event up to the run's end."""
    app.session.submit(text)
    seq, seen = 0, []
    while not any(e["type"] == "run.finished" for e in seen):
        events = app.bridge.wait(seq, timeout=5)
        assert events, "the run did not finish"
        seq = events[-1]["seq"]
        seen += events
    return seen


def test_the_new_limit_is_enforced_before_flight(app):
    app.set_limits({"maxAltitudeCm": 100})
    finished = next(e for e in run_to_the_end(app, "/dsl tk(2);ld;") if e["type"] == "run.finished")
    assert finished["outcome"] != "success" and "takeoff" not in app.session.drone.tello.log


def test_takeoff_needs_the_minimum_battery(app):
    app.set_limits({"minBatteryPct": 40})
    app.session.drone.tello._battery = 30
    with pytest.raises(DroneError, match="needs 40%"):
        app.session.drone.takeoff()


@pytest.mark.parametrize("message", [
    {}, {"maxAltitudeCm": 5000}, {"maxRadiusCm": 10}, {"minBatteryPct": 0}, {"maxAltitudeCm": "200"},
    {"maxAltitudeCm": True}, {"maxAltitudeCm": float("nan")},
])
def test_values_outside_the_ranges_are_refused(app, message):
    accepted, reason = app.set_limits(message)
    assert not accepted and reason
    assert app.session.envelope == Envelope()
    assert not app.limits_file.exists()


def test_no_change_during_a_run(app):
    app.session.submit("/dsl tk(1);hv(60);ld;")
    accepted, reason = app.set_limits({"maxAltitudeCm": 200})
    assert not accepted and "land" in reason
    app.session.land()


def test_a_damaged_file_is_reported(tmp_path):
    path = tmp_path / "limits.json"
    assert load_limits(path) == {}
    path.write_text('{"maxAltitudeCm": 99999}')
    with pytest.raises(ValueError):
        load_limits(path)


def test_a_spacing_saved_from_centre_to_centre_becomes_the_gap(tmp_path):
    path = tmp_path / "limits.json"
    path.write_text('{"missionPads": true, "padSpacingCm": 70}')
    assert load_limits(path) == {"mission_pads": True, "pad_gap_m": 0.5}
    path.write_text('{"padSpacingCm": "wide"}')
    with pytest.raises(ValueError):
        load_limits(path)


def test_units_round_trip():
    envelope = Envelope(max_height_m=1.5, max_radius_m=7, min_battery_pct=30, allow_flips=True, speed_cm_s=30,
                        land_battery_pct=15, approve_plans=False, approve_replans=False, mission_pads=True, pad_gap_m=0.75)
    assert parse_limits(ui_limits(envelope)) == {"max_height_m": 1.5, "max_radius_m": 7.0, "min_battery_pct": 30,
                                                 "speed_cm_s": 30, "land_battery_pct": 15, "pad_gap_m": 0.75,
                                                 "allow_flips": True, "approve_plans": False, "approve_replans": False,
                                                 "mission_pads": True}


def test_speed_landing_battery_and_flips_apply_to_the_drone(app):
    assert app.set_limits({"speedCmS": 30, "landBatteryPct": 15, "allowFlips": True}) == (True, None)
    drone = app.session.drone
    assert (drone.speed_cm_s, drone.land_battery) == (30, 15)
    assert drone.tello.log[-1] == "speed 30"  # sent to the drone, not only remembered
    assert app.session.envelope.allow_flips
    assert load_limits(app.limits_file)["speed_cm_s"] == 30


def test_mission_pads_reach_the_drone_and_the_simulator_floor(app):
    assert app.set_limits({"missionPads": True, "padGapCm": 50}) == (True, None)
    drone = app.session.drone
    # The gap is measured from edge to edge; the pads fly from centre to centre, one 19.5 cm pad more.
    assert drone.mission_pads and drone.pad_spacing_m == pytest.approx(0.695)
    assert drone.tello._pads[3] == pytest.approx((69.5, 69.5, 0.0))  # one side ahead, one to the right, not turned
    assert "mon" not in drone.tello.log  # turned on at the next takeoff, not now
    assert load_limits(app.limits_file)["mission_pads"] is True
    assert app.set_limits({"missionPads": False}) == (True, None)
    assert not drone.mission_pads and drone.tello._pads == {}


def test_the_altitude_limit_reaches_the_drone(app):
    app.set_limits({"maxAltitudeCm": 150})
    assert app.session.drone.max_height_m == 1.5


@pytest.mark.parametrize("message", [{"landBatteryPct": 20}, {"minBatteryPct": 10}])
def test_the_landing_battery_stays_below_the_takeoff_minimum(app, message):
    accepted, reason = app.set_limits(message)
    assert not accepted and "below the takeoff minimum" in reason
    assert app.session.envelope == Envelope()


@pytest.mark.parametrize("message", [{"speedCmS": 5}, {"speedCmS": 101}, {"landBatteryPct": 60},
                                     {"allowFlips": "yes"}, {"allowFlips": 1}, {"approvePlans": "no"},
                                     {"approvePlans": 0}, {"approveReplans": "no"}, {"missionPads": 1}, {"padGapCm": 9},
                                     {"padGapCm": 281}])
def test_new_settings_outside_their_ranges_are_refused(app, message):
    accepted, reason = app.set_limits(message)
    assert not accepted and reason
    assert app.session.envelope == Envelope()


def test_a_speed_the_drone_refuses_changes_nothing(app, monkeypatch):
    def refuse(_):
        raise DroneError("speed 30: timed out")
    monkeypatch.setattr(app.session.drone, "set_speed", refuse)
    accepted, reason = app.set_limits({"speedCmS": 30, "maxAltitudeCm": 150})
    assert not accepted and "speed" in reason
    assert app.session.envelope == Envelope()
    assert not app.limits_file.exists()


def test_contradicting_saved_limits_are_reported(tmp_path):
    path = tmp_path / "limits.json"
    path.write_text('{"minBatteryPct": 20, "landBatteryPct": 30}')
    with pytest.raises(ValueError, match="below the takeoff minimum"):
        load_limits(path)


def test_limits_saved_before_the_new_settings_still_load(tmp_path):
    path = tmp_path / "limits.json"
    path.write_text('{"maxAltitudeCm": 150, "maxRadiusCm": 300, "minBatteryPct": 30}')
    assert load_limits(path) == {"max_height_m": 1.5, "max_radius_m": 3.0, "min_battery_pct": 30}


def test_the_planner_is_told_whether_flips_are_allowed():
    from drone_harness.planner.llm import _prompt

    assert "Flips are turned off" in _prompt("planner.txt", Envelope())
    assert "Flips need more than 50% battery" in _prompt("planner.txt", Envelope(allow_flips=True))


def drone(**options) -> FlightSession:
    """A session on "the drone": the simulator under the drone's kind, so nothing touches hardware."""
    driver = TelloDriver(SimTello(time_scale=speed(0.005), seed=2), kind="sim", keepalive_s=0.05)
    driver.connect()
    driver.kind = "tt"
    return FlightSession(driver, **options)


def test_the_drone_asks_before_each_plan_by_default():
    session = drone(require_approval=None)
    assert session.require_approval
    session.close()


def test_plans_on_the_drone_fly_at_once_with_approval_off(tmp_path):
    path = tmp_path / "limits.json"
    app = WebApp(drone(require_approval=None), port=0, save_limits=lambda envelope: save_limits(path, envelope))
    try:
        assert app.set_limits({"approvePlans": False}) == (True, None)
        events = run_to_the_end(app, "/dsl tk(1);ld;")
        assert next(e for e in events if e["type"] == "plan.created")["plan"]["requiresApproval"] is False
        approved = next(e for e in app.session.events_after(0) if e["type"] == "plan.approved")
        assert approved["by"] == "auto"
        assert next(e for e in events if e["type"] == "run.finished")["outcome"] == "success"
        assert "takeoff" in app.session.drone.tello.log
        assert load_limits(path)["approve_plans"] is False
        assert app.session.approve_replans  # its own switch
        assert app.set_limits({"approvePlans": True, "approveReplans": False}) == (True, None)
        assert app.session.require_approval and not app.session.approve_replans
        assert load_limits(path)["approve_replans"] is False
    finally:
        app.session.close()
        app.bridge.close()
        app.server.server_close()


def test_plans_off_limits_are_still_refused_with_approval_off():
    session = drone(require_approval=None, envelope=Envelope(approve_plans=False, max_height_m=1.0))
    app = WebApp(session, port=0)
    try:
        finished = next(e for e in run_to_the_end(app, "/dsl tk(2);ld;") if e["type"] == "run.finished")
        assert finished["outcome"] != "success" and "takeoff" not in session.drone.tello.log
    finally:
        session.close()
        app.bridge.close()
        app.server.server_close()


@pytest.mark.parametrize("given, asks", [(True, True), (False, False)])
def test_the_command_line_wins_over_the_approval_setting(given, asks):
    for approve in (True, False):
        session = drone(require_approval=given, envelope=Envelope(approve_plans=approve, approve_replans=approve))
        assert session.require_approval is asks
        assert session.approve_replans is (asks or approve)  # --no-approve is about the plans the operator asked for
        session.close()


def test_the_simulator_never_asks(sim_drone):
    session = FlightSession(sim_drone, require_approval=None)
    assert not session.require_approval and not session.approve_replans
    session.close()
