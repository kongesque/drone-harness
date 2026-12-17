"""Flight limits changed from the web UI."""
import pytest

from drone_harness.api.server import WebApp
from drone_harness.drone import DroneError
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
    assert changed["limits"] == {"maxAltitudeCm": 150, "maxRadiusCm": 500, "minBatteryPct": 40}
    assert events[0]["limits"]["maxAltitudeCm"] == 250  # what was true then stays in the log
    assert load_limits(app.limits_file) == {"max_height_m": 1.5, "max_radius_m": 5.0, "min_battery_pct": 40}


def test_the_new_limit_is_enforced_before_flight(app):
    app.set_limits({"maxAltitudeCm": 100})
    app.session.submit("/dsl tk(2);ld;")
    seq, finished = 0, None
    while finished is None:
        events = app.bridge.wait(seq, timeout=5)
        assert events, "the run did not finish"
        seq = events[-1]["seq"]
        finished = next((e for e in events if e["type"] == "run.finished"), None)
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


def test_units_round_trip():
    envelope = Envelope(max_height_m=1.5, max_radius_m=7, min_battery_pct=30)
    assert parse_limits(ui_limits(envelope)) == {"max_height_m": 1.5, "max_radius_m": 7.0, "min_battery_pct": 30}
