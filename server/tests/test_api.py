import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock

import pytest

from drone_harness.api.server import WebApp
from drone_harness.drone.camera import CameraUnavailable
from drone_harness.drone.connection import ConnectionCheckError, ConnectionReading
from drone_harness.mission import FlightSession


@pytest.fixture
def app(sim_drone):
    web = WebApp(FlightSession(sim_drone), port=0)
    thread = threading.Thread(target=web.serve_forever, daemon=True)
    thread.start()
    yield web
    web.shutdown()


def call(app, path, body=None, origin=True, host=None):
    headers = {"Host": host or app.url.removeprefix("http://")}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = app.url
    try:
        with urlopen(Request(app.url + path, data=data, headers=headers)) as response:
            return response.status, json.loads(response.read()) if "json" in response.headers.get("Content-Type", "") else None
    except HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.mark.parametrize("path", [
    "/", "/index.html", "/style.css", "/viewer.js", "/lib/three.module.js", "/models/tello.glb",
    "/api/state", "/api/events?after=0",
])
def test_legacy_ui_and_read_routes_are_removed(app, path):
    assert call(app, path) == (404, {"error": "Not found"})


@pytest.mark.parametrize("path, body", [
    ("/api/mission", {"text": "/dsl tk(1);ld;"}),
    ("/api/preset", {"name": "hop"}),
    ("/api/reply", {"id": 1, "approve": True}),
    ("/api/safety", {"action": "land"}),
    ("/api/shutdown", {}),
])
def test_legacy_command_routes_are_removed(app, path, body):
    assert call(app, path, body) == (404, {"error": "Not found"})
    assert not app.session.busy and not app.stopped.is_set()


def test_rejects_foreign_host_and_origin(app):
    assert call(app, "/api/ui/events", host="evil.example")[0] == 403
    assert call(app, "/api/ui/command", {"type": "run.start", "scenarioId": "hop"}, origin=False)[0] == 403


def test_dsl_mission_flies_and_events_stream(app):
    assert call(app, "/api/ui/command", {"type": "run.start", "instruction": "/dsl tk(1);ld;"})[0] == 202
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        events = call(app, "/api/ui/events?after=0")[1]["events"]
        finished = next((e for e in events if e["type"] == "run.finished"), None)
        if finished:
            break
        time.sleep(0.05)
    assert finished and finished["outcome"] == "success"
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
    assert {"session.started", "run.started", "plan.created", "verify.result", "run.finished"} <= {e["type"] for e in events}
    assert call(app, "/api/ui/events?after=not-a-number")[0] == 400
    # Stop sampling before checking that the cursor excludes all earlier events.
    app.bridge.close()
    last_seq = call(app, "/api/ui/events")[1]["lastSeq"]
    assert call(app, "/api/ui/events?after=" + str(last_seq))[1]["events"] == []


def test_natural_language_without_key_is_refused(app):
    status, body = call(app, "/api/ui/command", {"type": "run.start", "instruction": "fly a square"})
    assert status == 409 and "DEEPSEEK_API_KEY" in body["reason"]


def test_emergency_bypasses_the_command_lock_and_blocks_new_flight(app):
    drone = app.session.drone
    drone.takeoff()
    with drone._lock:
        status, body = call(app, "/api/ui/command", {"type": "safety.stop", "action": "kill"})
    assert (status, body) == (202, {"accepted": True})
    assert "emergency" in drone.tello.log and not drone.flying
    events = call(app, "/api/ui/events")[1]["events"]
    assert any(e["type"] == "safety.state" and e["state"] == "killed" for e in events)
    status, body = call(app, "/api/ui/command", {"type": "run.start", "scenarioId": "hop"})
    assert status == 409 and "Emergency stop was used" in body["reason"]


def test_failed_emergency_is_reported_and_can_be_retried(app, monkeypatch):
    drone = app.session.drone
    drone.takeoff()
    send = drone.tello.send_command_without_return

    def fail(command):
        if command == "emergency":
            raise OSError("link down")
        send(command)

    with monkeypatch.context() as patch:
        patch.setattr(drone.tello, "send_command_without_return", fail)
        status, body = call(app, "/api/ui/command", {"type": "safety.stop", "action": "kill"})
        assert status == 409 and "Could not send emergency stop" in body["reason"]
        assert drone.flying
        events = call(app, "/api/ui/events")[1]["events"]
        assert not any(e["type"] == "safety.state" and e["state"] == "killed" for e in events)

    assert call(app, "/api/ui/command", {"type": "safety.stop", "action": "kill"})[0] == 202
    assert not drone.flying


def test_camera_frames_require_a_local_origin_and_an_available_camera(app):
    url = app.url + "/api/ui/camera/frame"

    def frame(origin=app.url):
        return urlopen(Request(url, method="POST", headers={"Origin": origin}), timeout=2)

    with pytest.raises(HTTPError, match="404"):
        frame()
    camera = Mock()
    camera.name = "bottom"
    camera.shot.side_effect = [("front", None), ("bottom", b"jpeg bytes"), CameraUnavailable("No video packets")]
    app.session.drone.camera = camera
    with pytest.raises(HTTPError, match="403"):
        frame("http://example.com")
    camera.shot.assert_not_called()

    with frame() as response:
        assert response.status == 204 and response.headers["X-Drone-Camera"] == "front"
    with frame() as response:
        assert response.headers["X-Drone-Camera"] == "bottom"
        assert response.headers.get_content_type() == "image/jpeg"
        assert response.read() == b"jpeg bytes"
    with pytest.raises(HTTPError, match="503") as failed:
        frame()
    assert failed.value.headers["X-Drone-Camera"] == "bottom"


def test_the_camera_is_chosen_in_flight_and_starts_on_the_bottom_with_pads(app):
    from drone_harness.drone.camera import TelloCamera

    def show(camera):
        return call(app, "/api/ui/command", {"type": "camera.show", "camera": camera})

    assert show("bottom")[1]["reason"] == "No live drone camera"
    drone = app.session.drone
    drone.camera = TelloCamera(Mock(return_value="ok"), lambda: "stub")
    assert show("bottom")[0] == 409 and drone.camera.name == "front"
    app.session.set_limits({"mission_pads": True})
    assert drone.camera.name == "bottom"
    drone._flying = True  # in flight, with a command waiting for its reply
    try:
        with drone._lock:
            assert show("front")[0] == 202 and drone.camera.name == "front"
            assert show("sideways")[0] == 409
    finally:
        drone._flying = False
    app.session.set_limits({"pad_spacing_m": 0.5})
    assert drone.camera.name == "front"
    app.session.set_limits({"mission_pads": False})
    assert drone.camera.name == "front"


def test_connection_check_contacts_the_aircraft_from_sim_mode(app, monkeypatch):
    path = "/api/ui/connection/test"
    probe = Mock(return_value=ConnectionReading("wlan0", "192.168.10.2", 76, 0, 5))
    monkeypatch.setattr("drone_harness.api.server.check_drone", probe)

    assert call(app, path, {}, origin=False)[0] == 403
    probe.assert_not_called()
    status, result = call(app, path, {})
    assert status == 200 and result["ok"]
    assert "76%" in result["message"]
    assert app.session.drone.kind == "sim" and app.session.run is None
    probe.assert_called_once_with()

    probe.side_effect = ConnectionCheckError("Join the aircraft's Wi-Fi and test again.")
    assert call(app, path, {}) == (409, {"ok": False, "message": "Join the aircraft's Wi-Fi and test again."})


def test_connection_check_in_real_mode_uses_the_existing_sdk_session(app, monkeypatch):
    path = "/api/ui/connection/test"
    drone = app.session.drone
    drone.kind = "tt"
    probe = Mock()
    monkeypatch.setattr("drone_harness.api.server.check_drone", probe)
    status, result = call(app, path, {})
    assert status == 200 and result["ok"]
    assert drone.tello.log[-1] == "battery?"
    assert app.session.run is None
    probe.assert_not_called()

    with drone._lock:
        status, result = call(app, path, {})
    assert status == 409 and not result["ok"]
    assert "another command" in result["message"]


def test_camera_preview_during_connection_test_uses_a_separate_source_in_sim_mode(app, monkeypatch):
    camera = Mock()
    camera.name = "front"
    camera.shot.side_effect = [("front", None), ("front", b"preview jpeg"),
                               CameraUnavailable("No camera frames arrived.")]
    app.connection_camera = camera
    path = "/api/ui/connection/camera/frame?viewer=panel-1"

    def frame(origin=app.url):
        return urlopen(Request(app.url + path, method="POST", headers={"Origin": origin}), timeout=2)

    with pytest.raises(HTTPError, match="403"):
        frame("http://example.com")
    with pytest.raises(HTTPError, match="409"):
        frame()
    camera.shot.assert_not_called()
    monkeypatch.setattr("drone_harness.api.server.check_drone", Mock(return_value=ConnectionReading("wlan0", "192.168.10.2", 76, 0, 5)))
    assert call(app, "/api/ui/connection/test", {})[0] == 200
    with frame() as response:
        assert response.status == 204
    with frame() as response:
        assert response.read() == b"preview jpeg"
    assert app.session.drone.kind == "sim" and app.session.run is None

    with pytest.raises(HTTPError, match="503") as failed:
        frame()
    assert json.load(failed.value) == {"error": "No camera frames arrived."}
    assert call(app, "/api/ui/connection/camera/stop?viewer=panel-1", {})[0] == 204
    camera.stop.assert_called_once_with("preview:panel-1")


def test_connection_preview_reuses_the_real_backend_camera(app):
    app.session.drone.kind = "tt"
    app.session.drone.camera = Mock()
    app.session.drone.camera.shot.return_value = ("front", b"real jpeg")
    assert call(app, "/api/ui/connection/test", {})[0] == 200
    request = Request(app.url + "/api/ui/connection/camera/frame?viewer=panel-1", method="POST", headers={"Origin": app.url})
    with urlopen(request, timeout=2) as response:
        assert response.read() == b"real jpeg"
    assert app.session.run is None
