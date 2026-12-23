"""The web UI's Drone | Simulator switch. The "real" drone here is the simulator under another
kind, so nothing touches hardware."""
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from conftest import speed
from drone_harness.api.server import NOT_CONNECTED, NOT_IDLE, NOT_IDLE_TO_RESET, WebApp
from drone_harness.drone import DroneError, SimTello, TelloDriver
from drone_harness.mission import FlightSession


def open_session(kind):
    drone = TelloDriver(SimTello(time_scale=speed(0.005), seed=3), kind="sim", keepalive_s=0.05)
    drone.connect()
    drone.kind = kind
    return FlightSession(drone, require_approval=kind == "tt")


@pytest.fixture
def app():
    web = WebApp(open_session("sim"), port=0, new_session=open_session)
    thread = threading.Thread(target=web.serve_forever, daemon=True)
    thread.start()
    yield web
    web.shutdown()


def post(app, message):
    headers = {"Content-Type": "application/json", "Origin": app.url, "Host": app.url.removeprefix("http://")}
    try:
        with urlopen(Request(app.url + "/api/ui/command", data=json.dumps(message).encode(),
                             headers=headers)) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def test_switches_both_ways_with_a_new_session_each_time(app):
    first = app.bridge
    assert post(app, {"type": "drone.switch", "mode": "real"}) == (202, {"accepted": True})
    assert app.bridge.mode == "real" and app.bridge.id != first.id
    assert app.bridge.events_after(0)[0]["requiresApproval"] is True
    assert app.switch_drone("sim") == (True, None)
    assert app.bridge.mode == "sim" and app.session.drone.kind == "sim"


def test_choosing_what_already_flies_keeps_the_session(app):
    session = app.session
    assert app.switch_drone("sim") == (True, None)
    assert app.session is session


def test_a_missing_drone_is_reported_and_nothing_changes(app):
    def unreachable(kind):
        raise DroneError("Could not reach the drone")

    app.new_session = unreachable
    session, bridge = app.session, app.bridge
    assert post(app, {"type": "drone.switch", "mode": "real"}) == (409, {"accepted": False, "reason": NOT_CONNECTED})
    assert app.session is session and app.bridge is bridge
    assert app.connection_test_lock.acquire(blocking=False)
    app.connection_test_lock.release()


def test_reset_starts_the_simulator_over_with_a_full_battery(app):
    old, first = app.session, app.bridge
    old.drone.tello._battery = 30.0
    assert post(app, {"type": "drone.reset"}) == (202, {"accepted": True})
    assert app.session is not old and app.bridge.id != first.id
    assert old._stop.is_set() and not app.session._stop.is_set()  # the replaced session is closed
    assert app.session.drone.kind == "sim" and app.session.drone.battery() == 100
    assert app.bridge.mode == "sim"


def test_reset_is_refused_during_a_run_and_keeps_the_session(app):
    app.session.submit("/dsl tk(1);hv(600);ld;")
    session = app.session
    assert app.reset_simulator() == (False, NOT_IDLE_TO_RESET)
    assert app.session is session
    app.session.land()


def test_only_the_simulator_can_be_reset(app):
    assert app.switch_drone("real") == (True, None)
    session = app.session
    assert post(app, {"type": "drone.reset"}) == (
        409, {"accepted": False, "reason": "Only the simulator can be reset."})
    assert app.session is session


def test_an_unknown_mode_is_refused(app):
    assert app.switch_drone("moon") == (False, "Choose Drone or Simulator.")


def test_no_switch_during_a_run(app):
    app.session.submit("/dsl tk(1);hv(600);ld;")
    assert app.switch_drone("real") == (False, NOT_IDLE)
    assert app.session.drone.kind == "sim"
    app.session.land()


def test_emergency_stop_on_the_drone_still_needs_a_restart(app):
    assert app.switch_drone("real") == (True, None)
    app.session.emergency()
    assert app.switch_drone("sim") == (True, None)
    accepted, reason = app.switch_drone("real")
    assert not accepted and reason.startswith("Emergency stop was used.")


def test_a_quiet_drone_is_asked_to_talk_again(app, monkeypatch):
    assert app.switch_drone("real") == (True, None)
    session, drone = app.session, app.session.drone
    monkeypatch.setattr(drone, "reading", lambda: {"fresh": False})

    def silent():
        raise DroneError("no reply")

    monkeypatch.setattr(drone, "reconnect", silent)
    assert app.switch_drone("real") == (False, NOT_CONNECTED)
    monkeypatch.setattr(drone, "reconnect", lambda: None)
    assert app.switch_drone("real") == (True, None)
    assert app.session is session


def test_a_drone_off_the_network_is_not_connected(app, monkeypatch):
    assert app.switch_drone("real") == (True, None)
    drone = app.session.drone
    monkeypatch.setattr(drone, "reading", lambda: {"fresh": False})

    def unreachable(command, timeout=7):
        raise OSError(101, "Network is unreachable")

    monkeypatch.setattr(drone.tello, "send_command_with_return", unreachable)
    assert app.switch_drone("real") == (False, NOT_CONNECTED)
    assert post(app, {"type": "drone.switch", "mode": "real"})[0] < 500


def test_reconnect_re_enters_sdk_mode(sim_drone):
    sim_drone.tello.log.clear()
    sim_drone.reconnect()
    assert sim_drone.tello.log == ["command", "speed 50"]


def get(app, path):
    headers = {"Host": app.url.removeprefix("http://")}
    with urlopen(Request(app.url + path, headers=headers)) as response:
        return json.loads(response.read())


def test_the_drone_is_nearby_only_when_its_wifi_is_joined(app):
    assert get(app, "/api/ui/drone/nearby") == {"nearby": False}  # this server cannot tell
    app.nearby = lambda: True
    assert get(app, "/api/ui/drone/nearby") == {"nearby": True}
    app.nearby = lambda: False
    assert get(app, "/api/ui/drone/nearby") == {"nearby": False}
