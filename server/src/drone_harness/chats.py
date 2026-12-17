"""Saved chats: each mission's runs and contract events, in a local SQLite database.

A chat is what the React UI calls a mission: it starts with "New mission" and holds
every run until the next one. The contract bridge (`api/bridge.py`) writes the events
of each chat as they happen, renumbered from 1 and timed from the chat's start, so a
saved chat replays in the UI exactly like a recording. The planner's conversation
history is saved with it.

The database lives in `runtime/chats.sqlite3` (ignored by git). It uses only the
standard library.
"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id       TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    mode     TEXT NOT NULL,
    created  REAL NOT NULL,
    updated  REAL NOT NULL,
    runs     INTEGER NOT NULL DEFAULT 0,
    outcome  TEXT,
    history  TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS events (
    chat_id  TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    seq      INTEGER NOT NULL,
    type     TEXT NOT NULL,
    body     TEXT NOT NULL,
    PRIMARY KEY (chat_id, seq)
);
"""
TITLE_LENGTH = 80


def _clean_title(title: str) -> str:
    """One line, at most TITLE_LENGTH characters."""
    title = " ".join(str(title).split())
    return title[: TITLE_LENGTH - 1].rstrip() + "…" if len(title) > TITLE_LENGTH else title


class ChatStore:
    """Thread-safe: the bridge writes from flight threads while HTTP threads read."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(SCHEMA)

    def close(self):
        with self._lock:
            self._db.close()

    # ---- writing -------------------------------------------------------------
    def create(self, title: str, mode: str) -> str:
        chat_id = uuid.uuid4().hex[:12]
        now = time.time()
        title = _clean_title(title)
        with self._lock:
            self._db.execute("INSERT INTO chats (id, title, mode, created, updated) VALUES (?, ?, ?, ?, ?)",
                             (chat_id, title or "Untitled mission", mode, now, now))
        return chat_id

    def append(self, chat_id: str, event: dict):
        """Save one event. `event["seq"]` must be the chat's next sequence number."""
        with self._lock:
            self._db.execute("INSERT INTO events (chat_id, seq, type, body) VALUES (?, ?, ?, ?)",
                             (chat_id, event["seq"], event["type"], json.dumps(event, allow_nan=False)))
            if event["type"] == "run.started":
                self._db.execute("UPDATE chats SET runs = runs + 1, updated = ? WHERE id = ?",
                                 (time.time(), chat_id))
            elif event["type"] == "run.finished":
                self._db.execute("UPDATE chats SET outcome = ?, updated = ? WHERE id = ?",
                                 (event.get("outcome"), time.time(), chat_id))

    def save_history(self, chat_id: str, history: list[dict]):
        with self._lock:
            self._db.execute("UPDATE chats SET history = ? WHERE id = ?", (json.dumps(history), chat_id))

    def rename(self, chat_id: str, title: str) -> bool:
        title = _clean_title(title)
        if not title:
            raise ValueError("Enter a name")
        with self._lock:
            return self._db.execute("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id)).rowcount > 0

    def retitle(self, chat_id: str, title: str, *, replacing: str) -> bool:
        """Rename a chat only if it still has the name it was created with (`replacing`), so a
        name someone chose in the meantime is never overwritten. Returns whether it changed."""
        title = _clean_title(title)
        old = _clean_title(replacing) or "Untitled mission"
        if not title:
            return False
        with self._lock:
            return self._db.execute("UPDATE chats SET title = ? WHERE id = ? AND title = ?",
                                    (title, chat_id, old)).rowcount > 0

    def delete(self, chat_id: str) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,)).rowcount > 0

    def delete_all(self):
        """Every chat and, by cascade, its events."""
        with self._lock:
            self._db.execute("DELETE FROM chats")

    # ---- reading -------------------------------------------------------------
    def list(self, limit: int = 100) -> list[dict]:
        with self._lock, closing(self._db.execute(
                "SELECT id, title, mode, created, updated, runs, outcome FROM chats "
                "WHERE runs > 0 ORDER BY updated DESC LIMIT ?", (limit,))) as rows:
            return [dict(row) for row in rows]

    def get(self, chat_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT id, title, mode, created, updated, runs, outcome, history "
                                   "FROM chats WHERE id = ?", (chat_id,)).fetchone()
            if row is None:
                return None
            events = [json.loads(body) for (body,) in self._db.execute(
                "SELECT body FROM events WHERE chat_id = ? ORDER BY seq", (chat_id,))]
        chat = dict(row)
        chat["history"] = json.loads(chat["history"])
        return {**chat, "events": events}
