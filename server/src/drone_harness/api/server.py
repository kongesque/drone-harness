"""Loopback-only HTTP API for the React UI (web/app).

GET  /api/ui/events?after=N   Contract events after sequence N, and the last seq, as JSON
GET  /api/ui/stream           The same events as Server-Sent Events. Resumes from
                              Last-Event-ID ("<session>:<seq>"); a new session starts over
POST /api/ui/command          One ClientMessage; 202 if accepted, 409 with a reason if not
POST /api/ui/camera/frame     Latest live JPEG from the real drone; 204 while starting
POST /api/ui/connection/test  Check the physical drone's SDK reply and telemetry
POST /api/ui/connection/camera/frame  Camera preview for the grounded connection test
GET  /api/ui/chats            Saved missions (chats), newest first, and the open one
GET  /api/ui/chats/<id>       One saved mission with its events, to replay
"""
from __future__ import annotations

from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import parse_qs, urlparse

from drone_harness.api.bridge import ContractBridge
from drone_harness.chats import ChatStore
from drone_harness.drone.camera import CameraUnavailable, TelloCamera
from drone_harness.drone.connection import ConnectionCheckError, check_drone, direct_camera
from drone_harness.drone.driver import DroneError
from drone_harness.mission import FlightSession

STREAM_HEARTBEAT_S = 15.0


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
        return self._json(404, {"error": "Not found"})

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
        if self.path == "/api/ui/camera/frame":
            return self._camera_frame(self.app.session.drone.camera)
        if self.path == "/api/ui/connection/camera/frame":
            drone = self.app.session.drone
            camera = self.app.connection_camera if drone.kind == "sim" else drone.camera
            return self._camera_frame(camera)
        if self.path == "/api/ui/connection/test":
            return self._test_connection()
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Expected a small JSON object"})
        if self.path == "/api/ui/command":
            return self._command(body)
        return self._json(404, {"error": "Not found"})

    def _camera_frame(self, camera: TelloCamera | None):
        if camera is None:
            return self._json(404, {"error": "No live drone camera"})
        if self.app.stopped.is_set():
            return self._json(503, {"error": "The server is shutting down"})
        try:
            frame = camera.frame()
        except CameraUnavailable as exc:
            return self._json(503, {"error": str(exc)})
        if frame is None:
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self._send(200, frame, "image/jpeg")

    def _test_connection(self):
        if not self.app.connection_test_lock.acquire(blocking=False):
            return self._json(409, {"ok": False, "message": "The aircraft SDK is busy. Test again in a moment."})
        try:
            if self.app.stopped.is_set():
                return self._json(503, {"ok": False, "message": "The flight server is shutting down."})
            session = self.app.session
            if session.drone.kind == "sim":
                battery = check_drone().battery
            else:
                if session.busy:
                    return self._json(409, {"ok": False, "message": "Finish the current mission before testing."})
                battery = session.drone.check_connection()
            return self._json(200, {
                "ok": True, "message": f"Aircraft replied and telemetry is arriving. Battery {battery}%.",
            })
        except (ConnectionCheckError, DroneError, OSError) as exc:
            return self._json(409, {"ok": False, "message": str(exc)})
        finally:
            self.app.connection_test_lock.release()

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
    def __init__(self, session: FlightSession, *, port: int = 8766, store: ChatStore | None = None,
                 name_missions: bool = False):
        self._session = None
        self.store = store              # saved missions; None keeps nothing
        self.name_missions = name_missions  # the planner's LLM names each new saved mission
        self.bridge: ContractBridge | None = None
        self.session = session          # replaced per episode during a baseline
        self.benchmark = None           # a BaselineRunner while one is attached
        self.connection_test_lock = threading.Lock()
        self.connection_camera = direct_camera(self.connection_test_lock)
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
        planner = session.planner
        titler = planner.title if self.name_missions and saving is not None and planner is not None else None
        self.bridge = ContractBridge(session, saving, titler=titler)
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
        self.connection_camera.close()
        self.bridge.close()
        if self.store is not None:
            self.store.close()
        self.server.shutdown()
