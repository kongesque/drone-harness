import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from drone_harness.api.server import WebApp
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
            return response.status, json.loads(response.read()) if "json" in response.headers["Content-Type"] else None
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
