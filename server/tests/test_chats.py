"""Saved chats: the SQLite store and how the contract bridge fills it."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from drone_harness.api.bridge import ContractBridge
from drone_harness.api.server import WebApp
from drone_harness.chats import ChatStore
from drone_harness.mission import FlightSession


@pytest.fixture
def store(tmp_path):
    store = ChatStore(tmp_path / "chats.sqlite3")
    yield store
    store.close()


@pytest.fixture
def bridge(sim_drone, store):
    session = FlightSession(sim_drone)
    bridge = ContractBridge(session, store)
    yield bridge
    session.close()
    bridge.close()


def fly(bridge, instruction, count):
    assert bridge.handle({"type": "run.start", "instruction": instruction, "strategy": "rule_based"}) == (True, None)
    deadline = time.monotonic() + 10
    while sum(e["type"] == "run.finished" for e in bridge.events_after(0)) < count:
        assert time.monotonic() < deadline, "the run did not finish"
        time.sleep(0.02)
    while bridge.session.busy:
        time.sleep(0.02)


def test_store_creates_lists_renames_and_deletes(store):
    chat = store.create("  Take off\n and   land  ", "sim")
    assert store.list() == []  # a chat with no run yet is not listed
    store.append(chat, {"type": "run.started", "seq": 1, "t": 0, "runId": "r1"})
    store.append(chat, {"type": "run.finished", "seq": 2, "t": 5, "runId": "r1", "outcome": "success"})
    [listed] = store.list()
    assert listed["title"] == "Take off and land" and listed["runs"] == 1 and listed["outcome"] == "success"
    assert store.rename(chat, "Hop") and store.get(chat)["title"] == "Hop"
    with pytest.raises(ValueError):
        store.rename(chat, "   ")
    assert len(store.get(chat)["events"]) == 2
    assert store.delete(chat) and store.get(chat) is None and not store.delete(chat)
    assert store.create("x" * 200, "sim") and len(store.list(limit=5)) == 0


def test_store_survives_reopening(tmp_path):
    first = ChatStore(tmp_path / "chats.sqlite3")
    chat = first.create("Square", "sim")
    first.append(chat, {"type": "run.started", "seq": 1, "t": 0, "runId": "r1"})
    first.close()
    again = ChatStore(tmp_path / "chats.sqlite3")
    assert [c["id"] for c in again.list()] == [chat]
    again.close()


def test_runs_are_saved_as_a_replayable_chat(bridge, store):
    fly(bridge, "/dsl tk(1);", 1)
    fly(bridge, "/dsl ld;", 2)
    [chat] = store.list()
    assert chat["title"] == "/dsl tk(1);" and chat["runs"] == 2
    saved = store.get(chat["id"])
    events = saved["events"]
    assert events[0]["type"] == "session.started" and events[0]["t"] == 0
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert all(b["t"] >= a["t"] for a, b in zip(events, events[1:]))
    assert [e["runId"] for e in events if e["type"] == "run.started"] == ["r1", "r2"]
    assert all(e.get("chatId") == chat["id"] for e in events if e["type"] == "run.started")
    assert not any(e["type"] in ("link.status", "preflight.check") for e in events)
    assert saved["history"]  # the planner conversation, for later


def test_chat_new_starts_another_chat_and_clears_the_conversation(bridge, store):
    fly(bridge, "/dsl tk(1);", 1)
    first = bridge.chat_id
    assert bridge.handle({"type": "chat.new"}) == (True, None)
    assert bridge.chat_id is None and bridge.session.history == []
    fly(bridge, "/dsl ld;", 2)
    assert bridge.chat_id not in (None, first)
    assert {c["title"] for c in store.list()} == {"/dsl tk(1);", "/dsl ld;"}
    second = store.get(bridge.chat_id)["events"]
    assert [e["runId"] for e in second if e["type"] == "run.started"] == ["r2"]


def test_rename_and_delete_requests(bridge, store):
    fly(bridge, "/dsl tk(1);ld;", 1)
    chat = bridge.chat_id
    assert bridge.handle({"type": "chat.rename", "chatId": chat, "title": "First hop"}) == (True, None)
    assert store.list()[0]["title"] == "First hop"
    assert bridge.handle({"type": "chat.rename", "chatId": chat, "title": " "})[0] is False
    assert bridge.handle({"type": "chat.rename", "chatId": "nope", "title": "x"})[0] is False
    assert bridge.handle({"type": "chat.delete", "chatId": chat}) == (True, None)
    assert store.list() == [] and bridge.chat_id is None
    assert bridge.handle({"type": "chat.delete", "chatId": chat})[0] is False


def test_without_a_store_nothing_is_saved(sim_drone):
    session = FlightSession(sim_drone)
    bridge = ContractBridge(session)
    try:
        fly(bridge, "/dsl tk(1);", 1)
        started = next(e for e in bridge.events_after(0) if e["type"] == "run.started")
        assert "chatId" not in started and bridge.chat_id is None
        assert bridge.handle({"type": "chat.rename", "chatId": "x", "title": "y"})[0] is False
        assert bridge.handle({"type": "chat.new"}) == (True, None)
    finally:
        session.close()
        bridge.close()


def test_chat_endpoints(sim_drone, tmp_path):
    app = WebApp(FlightSession(sim_drone), port=0, store=ChatStore(tmp_path / "chats.sqlite3"))
    threading.Thread(target=app.serve_forever, daemon=True).start()
    host = {"Host": app.url.removeprefix("http://")}

    def get(path):
        try:
            with urlopen(Request(app.url + path, headers=host)) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    try:
        assert get("/api/ui/chats") == (200, {"saving": True, "current": None, "chats": []})
        fly(app.bridge, "/dsl tk(1);ld;", 1)
        status, body = get("/api/ui/chats")
        assert status == 200 and body["current"] == body["chats"][0]["id"]
        status, chat = get(f"/api/ui/chats/{body['current']}")
        assert status == 200 and chat["events"][0]["type"] == "session.started"
        assert get("/api/ui/chats/missing")[0] == 404
    finally:
        app.shutdown()
