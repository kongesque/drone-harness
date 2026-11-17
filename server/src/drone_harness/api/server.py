"""Loopback-only HTTP server for the bundled web UI.

GET  /api/state            UI snapshot (telemetry, run, prompt, recent log)
GET  /api/events?after=N   Ordered session events after sequence N
POST /api/mission          {"text": "..."}             natural language, or "/dsl <plan>"
POST /api/preset           {"name": "square"}
POST /api/reply            {"id": 1, "text": "..."} or {"id": 1, "approve": true}
POST /api/safety           {"action": "land" | "emergency"}
POST /api/shutdown         land if needed and stop the server

The React UI (web/app) uses the event contract in docs/event-contract.md instead:

GET  /api/ui/events?after=N   Contract events after sequence N, and the last seq, as JSON
GET  /api/ui/stream           The same events as Server-Sent Events. Resumes from
                              Last-Event-ID ("<session>:<seq>"); a new session starts over
POST /api/ui/command          One ClientMessage; 202 if accepted, 409 with a reason if not
GET  /api/ui/chats            Saved missions (chats), newest first, and the open one
GET  /api/ui/chats/<id>       One saved mission with its events, to replay

During a baseline run, /api/state adds a "benchmark" progress block and follows
the current episode; "land" stops the baseline after landing.
"""
from __future__ import annotations

from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import parse_qs, urlparse

from drone_harness.api.bridge import ContractBridge
from drone_harness.chats import ChatStore
from drone_harness.mission import Busy, FlightSession

WEB = Path(__file__).resolve().parent / "static"
STREAM_HEARTBEAT_S = 15.0
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
         ".glb": "model/gltf-binary"}
STATIC = {"/": "index.html", **{f"/{p.relative_to(WEB).as_posix()}": p.relative_to(WEB).as_posix()
                                for p in WEB.rglob("*") if p.suffix in TYPES}}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, app: "WebApp", **kwargs):
        self.app = app
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def _send(self, status: int, body: bytes, mime: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, payload):
        self._send(status, json.dumps(payload, allow_nan=False, default=str).encode())

    def _local_host(self) -> bool:
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self._local_host():
            return self._json(403, {"error": "Local UI only"})
        url = urlparse(self.path)
        session = self.app.session
        if url.path == "/api/state":
            state = session.snapshot()
            if self.app.benchmark is not None:
                state["benchmark"] = self.app.benchmark.snapshot()
            return self._json(200, state)
        if url.path == "/api/events":
            try:
                after = int(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                return self._json(400, {"error": "after must be an integer"})
            return self._json(200, {"events": session.events_after(after)})
        if url.path == "/api/ui/events":
            try:
                after = int(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                return self._json(400, {"error": "after must be an integer"})
            bridge = self.app.bridge
            return self._json(200, {"session": bridge.id, "lastSeq": bridge.last_seq,
                                    "events": bridge.events_after(after)})
        if url.path == "/api/ui/stream":
            return self._stream(parse_qs(url.query))
        if url.path == "/api/ui/chats":
            store = self.app.store
            return self._json(200, {"saving": store is not None, "current": self.app.bridge.chat_id,
                                    "chats": store.list() if store else []})
        if url.path.startswith("/api/ui/chats/"):
            chat = self.app.store.get(url.path.removeprefix("/api/ui/chats/")) if self.app.store else None
            if chat is None:
                return self._json(404, {"error": "No such mission"})
            return self._json(200, chat)
        name = STATIC.get(url.path)
        if name is None:
            return self._json(404, {"error": "Not found"})
        path = WEB / name
        self._send(200, path.read_bytes(), TYPES[path.suffix])

    def _stream(self, query: dict):
        """Server-Sent Events: one contract event per message, with id "<session>:<seq>"."""
        bridge = self.app.bridge
        after = 0
        last = self.headers.get("Last-Event-ID") or query.get("lastEventId", [""])[0]
        session_id, _, seq = last.partition(":")
        if session_id == bridge.id and seq.isdigit():
            after = int(seq)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        idle = 0.0
        try:
            self.wfile.write(b"retry: 1000\n\n")
            self.wfile.flush()
            while not self.app.stopped.is_set():
                if self.app.bridge is not bridge:  # a new session (baseline episode): start over
                    bridge, after = self.app.bridge, 0
                events = bridge.wait(after, timeout=1.0)
                if events:
                    idle = 0.0
                    chunk = "".join(f"id: {bridge.id}:{e['seq']}\ndata: {json.dumps(e, allow_nan=False)}\n\n"
                                    for e in events)
                    after = events[-1]["seq"]
                    self.wfile.write(chunk.encode())
                else:
                    idle += 1.0
                    if idle < STREAM_HEARTBEAT_S:
                        continue
                    idle = 0.0
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        self.close_connection = True

    def do_POST(self):
        port = self.server.server_port
        if not self._local_host() or self.headers.get("Origin") not in {f"http://127.0.0.1:{port}",
                                                                          f"http://localhost:{port}"}:
            return self._json(403, {"error": "Use the local UI"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Expected a small JSON object"})
        session = self.app.session
        benchmark = self.app.benchmark
        if benchmark is not None and benchmark.running and self.path in ("/api/mission", "/api/preset", "/api/reply"):
            return self._json(409, {"error": "A baseline is running. Stop it first."})
        if self.path == "/api/ui/command":
            return self._command(body)
        try:
            if self.path == "/api/mission":
                text = body.get("text")
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
                    return self._json(400, {"error": "Enter a command of 1–1000 characters"})
                session.submit(text)
            elif self.path == "/api/preset":
                session.run_preset(str(body.get("name")))
            elif self.path == "/api/reply":
                approve = body.get("approve")
                text = body.get("text")
                if not isinstance(body.get("id"), int) or (approve is not None and not isinstance(approve, bool)) \
                        or (text is not None and (not isinstance(text, str) or len(text) > 1000)):
                    return self._json(400, {"error": "Invalid reply"})
                session.reply(body["id"], text=text, approve=approve)
            elif self.path == "/api/safety":
                action = body.get("action")
                if action == "land":
                    if benchmark is not None and benchmark.running:
                        benchmark.cancel()
                    else:
                        session.land()
                elif action == "emergency":
                    session.emergency()
                else:
                    return self._json(400, {"error": "Unknown safety action"})
            elif self.path == "/api/shutdown":
                threading.Thread(target=self.app.shutdown, daemon=True).start()
            else:
                return self._json(404, {"error": "Not found"})
        except KeyError:
            return self._json(400, {"error": "Unknown preset"})
        except (Busy, ValueError) as exc:
            return self._json(409, {"error": str(exc)})
        return self._json(202, {"accepted": True})


    def _command(self, message: dict):
        kind = message.get("type")
        benchmark = self.app.benchmark
        if benchmark is not None and benchmark.running:
            if kind == "safety.stop" and message.get("action") in ("hold", "land"):
                benchmark.cancel()
                return self._json(202, {"accepted": True})
            if kind in ("run.start", "plan.approve", "user.message", "safety.release"):
                return self._json(409, {"accepted": False, "reason": "A baseline is running. Stop it first."})
        accepted, reason = self.app.bridge.handle(message)
        if accepted:
            return self._json(202, {"accepted": True})
        return self._json(409, {"accepted": False, "reason": reason})


class WebApp:
    def __init__(self, session: FlightSession, *, port: int = 8766, store: ChatStore | None = None):
        self._session = None
        self.store = store              # saved missions; None keeps nothing
        self.bridge: ContractBridge | None = None
        self.session = session          # replaced per episode during a baseline
        self.benchmark = None           # a BaselineRunner while one is attached
        self.server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, app=self))
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.stopped = threading.Event()

    @property
    def session(self) -> FlightSession:
        return self._session

    @session.setter
    def session(self, session: FlightSession):
        """Each session gets its own contract bridge; the React UI restarts on its session.started."""
        if session is self._session:
            return
        old = self.bridge
        self._session = session
        # Baseline episodes are not missions anyone typed, so they are not saved as chats.
        saving = self.store if getattr(self, "benchmark", None) is None else None
        self.bridge = ContractBridge(session, saving)
        if old is not None:
            old.close()

    def serve_forever(self):
        try:
            self.server.serve_forever(poll_interval=0.2)
        finally:
            self.server.server_close()

    def shutdown(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        if self.benchmark is not None and self.benchmark.running:
            self.benchmark.cancel()
        self.session.close()  # lands if flying
        self.bridge.close()
        if self.store is not None:
            self.store.close()
        self.server.shutdown()
