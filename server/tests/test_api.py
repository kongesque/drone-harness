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


def test_serves_ui_and_state(app):
    assert call(app, "/")[0] == 200
    status, state = call(app, "/api/state")
    assert status == 200 and state["mode"] == "sim" and state["llm"] is False


def test_rejects_foreign_host_and_origin(app):
    assert call(app, "/api/state", host="evil.example")[0] == 403
    assert call(app, "/api/preset", {"name": "hop"}, origin=False)[0] == 403


def test_dsl_mission_flies_and_events_stream(app):
    assert call(app, "/api/mission", {"text": "/dsl tk(1);ld;"})[0] == 202
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        run = call(app, "/api/state")[1]["run"]
        if run and run["result"]:
            break
        time.sleep(0.05)
    assert run["result"] == "completed"
    events = call(app, "/api/events?after=0")[1]["events"]
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
    assert {"run.started", "plan.created", "verify.result", "run.finished"} <= {e["type"] for e in events}
    assert call(app, "/api/events?after=" + str(events[-1]["seq"]))[1]["events"] == []


def test_natural_language_without_key_is_refused(app):
    status, body = call(app, "/api/mission", {"text": "fly a square"})
    assert status == 409 and "DEEPSEEK_API_KEY" in body["error"]
