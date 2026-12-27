"""Loopback-only HTTP API for the React UI (web/app).

GET  /api/ui/events?after=N   Contract events after sequence N, and the last seq, as JSON
GET  /api/ui/stream           The same events as Server-Sent Events. Resumes from
                              Last-Event-ID ("<session>:<seq>"); a new session starts over
POST /api/ui/command          One ClientMessage; 202 if accepted, 409 with a reason if not
POST /api/ui/camera/frame     Latest live JPEG from the drone's camera; 204 while starting
POST /api/ui/connection/test  Check the physical drone's SDK reply and telemetry
POST /api/ui/connection/camera/frame  Camera preview for the grounded connection test
POST /api/ui/connection/camera/stop   Release one grounded camera preview
GET  /api/ui/drone            The connected drone's latest state packet
GET  /api/ui/drone/nearby     Whether the computer is on the drone's Wi-Fi (sends nothing)
GET  /api/ui/limits           The flight limits in force
GET  /api/ui/models           The model providers, their models, and which are on. Never a key
GET  /api/ui/chats            Saved missions (chats), newest first, and the open one
GET  /api/ui/chats/<id>       One saved mission with its events, to replay
"""
from __future__ import annotations

from collections.abc import Callable
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
from urllib.parse import parse_qs, urlparse

from drone_harness.api.bridge import ContractBridge
from drone_harness.chats import ChatStore
from drone_harness.drone.camera import CameraUnavailable, TelloCamera
from drone_harness.drone.connection import ConnectionCheckError, check_drone, direct_camera
from drone_harness.drone.driver import DroneError
from drone_harness.flight.dsl import Envelope
from drone_harness.flight.limits import parse_limits, ui_limits
from drone_harness.mission import Busy, FlightSession
from drone_harness.planner.providers import ProviderError, Providers

STREAM_HEARTBEAT_S = 15.0
NOT_CONNECTED = "Drone not connected. Turn it on and join its Wi-Fi."
NOT_IDLE = "Finish the mission and land before switching."
NOT_IDLE_TO_RESET = "Finish the mission and land before resetting."


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, app: "WebApp", **kwargs):
        self.app = app
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def _send(self, status: int, body: bytes, mime: str = "application/json", headers: dict[str, str] | None = None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, payload):
        self._send(status, json.dumps(payload, allow_nan=False, default=str).encode())

    def _no_content(self):
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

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
        if url.path == "/api/ui/drone":
            return self._json(200, self.app.session.drone.reading())
        if url.path == "/api/ui/drone/nearby":
            return self._json(200, {"nearby": self.app.drone_nearby()})
        if url.path == "/api/ui/limits":
            return self._json(200, ui_limits(self.app.session.envelope))
        if url.path == "/api/ui/models":
            providers = self.app.providers
            return self._json(200, providers.view() if providers else
                              {"default": None, "providers": [], "presets": []})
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
                if self.app.bridge is not bridge:  # a new session (a switch or a reset): start over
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
        url = urlparse(self.path)
        if url.path == "/api/ui/camera/frame":
            return self._live_frame(self.app.session.drone)
        if url.path in ("/api/ui/connection/camera/frame", "/api/ui/connection/camera/stop"):
            viewer = parse_qs(url.query).get("viewer", [""])[0]
            if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", viewer):
                return self._json(400, {"error": "The camera preview needs a viewer ID."})
            return self._connection_preview(f"preview:{viewer}", stop=url.path.endswith("/stop"))
        if url.path == "/api/ui/connection/test":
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
        if url.path == "/api/ui/command":
            return self._command(body)
        return self._json(404, {"error": "Not found"})

    def _live_frame(self, drone):
        """The live view. While the drone looks for something, each picture comes with what is seen in it."""
        look = drone.eyes.showing() if drone.eyes is not None else None
        if look is None:
            return self._camera_frame(drone.camera)
        try:  # still a viewer, so the video goes on when the search ends
            drone.camera.frame()
        except CameraUnavailable:
            pass
        sights = [{"name": s.name, "confidence": round(s.confidence, 2), "box": [round(v, 4) for v in s.box]}
                  for s in look.sights]
        self._send(200, look.jpeg, "image/jpeg", {"X-Sights": json.dumps(sights)})

    def _camera_frame(self, camera: TelloCamera | None, viewer: str = "live"):
        if camera is None:
            return self._json(404, {"error": "No live drone camera"})
        if self.app.stopped.is_set():
            return self._json(503, {"error": "The server is shutting down"})
        try:
            frame = camera.frame(viewer)
        except CameraUnavailable as exc:
            return self._json(503, {"error": str(exc)})
        if frame is None:
            return self._no_content()
        self._send(200, frame, "image/jpeg")

    def _connection_preview(self, viewer: str, *, stop: bool):
        session = self.app.session
        drone = session.drone
        camera = self.app.connection_camera if drone.kind == "sim" else drone.camera
        if stop:
            if camera is None or camera.stop(viewer):
                return self._no_content()
            return self._json(503, {"error": "The camera is still stopping. Try again in a moment."})
        if self.app.checked_session is not session:
            return self._json(409, {"error": "Test the aircraft connection before previewing its camera."})
        if drone.kind != "sim" and (session.busy or drone.flying):
            return self._json(409, {"error": "Finish the mission and land before testing the camera."})
        return self._camera_frame(camera, viewer)

    def _test_connection(self):
        if not self.app.connection_test_lock.acquire(blocking=False):
            return self._json(409, {"ok": False, "message": "The aircraft SDK is busy. Test again in a moment."})
        try:
            status, body = self._check_connection()
        finally:
            # Released before the reply goes out, so a test started on reading it is not told "busy".
            self.app.connection_test_lock.release()
        return self._json(status, body)

    def _check_connection(self) -> tuple[int, dict]:
        if self.app.stopped.is_set():
            return 503, {"ok": False, "message": "The flight server is shutting down."}
        session = self.app.session
        try:
            if session.drone.kind == "sim":
                reading = check_drone()
                self.app.checked_route = (reading.interface, reading.address)
                battery = reading.battery
            else:
                if session.busy:
                    return 409, {"ok": False, "message": "Finish the current mission before testing."}
                battery = session.drone.check_connection()
        except (ConnectionCheckError, DroneError, OSError) as exc:
            self.app.checked_session = None
            self.app.checked_route = None
            return 409, {"ok": False, "message": str(exc)}
        self.app.checked_session = session
        return 200, {"ok": True, "message": f"Aircraft replied and telemetry is arriving. Battery {battery}%."}

    def _command(self, message: dict):
        kind = message.get("type")
        if kind == "drone.switch":
            accepted, reason = self.app.switch_drone(message.get("mode"))
        elif kind == "drone.reset":
            accepted, reason = self.app.reset_simulator()
        elif kind == "limits.set":
            accepted, reason = self.app.set_limits(message)
        elif isinstance(kind, str) and kind.startswith(("provider.", "model.")):
            accepted, reason = self.app.change_models(message)
        else:
            accepted, reason = self.app.bridge.handle(message)
        if accepted:
            return self._json(202, {"accepted": True})
        return self._json(409, {"accepted": False, "reason": reason})


class WebApp:
    def __init__(self, session: FlightSession, *, port: int = 8766, store: ChatStore | None = None,
                 name_missions: bool = False, new_session: Callable[[str], FlightSession] | None = None,
                 save_limits: Callable[[Envelope], None] | None = None,
                 nearby: Callable[[], bool] | None = None, providers: Providers | None = None):
        self._session = None
        self.providers = providers      # where the models come from; None: they cannot be changed
        self.nearby = nearby            # whether the drone's Wi-Fi is joined; None: cannot tell
        self.save_limits = save_limits  # keeps limits changed in the UI for the next start
        self.new_session = new_session  # connects "sim" or "tt" for the UI's switch; None: cannot switch
        self._switching = threading.Lock()
        self._emergency_used = False    # on the real drone: only a restart clears it
        self.store = store              # saved missions; None keeps nothing
        self.name_missions = name_missions  # the planner's LLM names each new saved mission
        self.bridge: ContractBridge | None = None
        self.stopped = threading.Event()
        self.session = session          # replaced by the UI's switch and reset
        self.connection_test_lock = threading.Lock()
        self.checked_session: FlightSession | None = None
        self.checked_route: tuple[str, str] | None = None
        self.connection_camera = direct_camera(self.connection_test_lock, lambda: self.checked_route)
        self.server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, app=self))
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    @property
    def session(self) -> FlightSession:
        return self._session

    @session.setter
    def session(self, session: FlightSession):
        """Each session gets its own contract bridge; the React UI restarts on its session.started."""
        if session is self._session:
            return
        old_session, old_bridge = self._session, self.bridge
        self._session = session
        # The planner of the moment, which Settings may change.
        titler = (lambda request: session.planner.title(request)) if self.name_missions and self.store else None
        self.bridge = ContractBridge(session, self.store, titler=titler)
        if old_bridge is not None:
            old_bridge.close()
        if old_session is not None:
            old_session.close()
        if self.stopped.is_set():
            self.bridge.close()
            session.close()

    def set_limits(self, message: dict) -> tuple[bool, str | None]:
        """Change the flight limits from the UI, within their ranges, and keep them."""
        session = self.session
        try:
            session.set_limits(parse_limits(message))
        except (Busy, ValueError) as exc:
            return False, str(exc)
        except DroneError as exc:
            return False, f"The drone did not take the new speed: {exc}"
        if self.save_limits is not None:
            try:
                self.save_limits(session.envelope)
            except OSError:
                return False, "Changed until the server restarts: the limits could not be saved."
        return True, None

    def change_models(self, message: dict) -> tuple[bool, str | None]:
        """Set up a provider, or choose among its models (Settings, Models)."""
        providers, kind = self.providers, message.get("type")
        if providers is None:
            return False, "This server cannot change its models."
        texts = {name: message.get(name) or "" for name in ("id", "preset", "name", "url", "key")}
        if not all(isinstance(text, str) for text in texts.values()):
            return False, "Expected text."
        try:
            if kind == "provider.connect":
                change = providers.reach(**texts)  # may take seconds, and changes nothing yet
            elif kind == "provider.refresh":
                change = providers.reach(id=texts["id"])
            elif kind == "provider.remove":
                change = partial(providers.remove, texts["id"])
            elif kind == "model.turn" and isinstance(message.get("on"), bool):
                change = partial(providers.turn, texts["id"], message["on"])
            elif kind == "model.default":
                change = partial(providers.choose_default, texts["id"])
            else:
                return False, "Unknown request."

            def make():
                change()
                return providers.planner(self.session.envelope)

            self.session.change_planner(make)
        except (Busy, ProviderError) as exc:
            return False, str(exc)
        self.bridge.planner_changed()
        return True, None

    def drone_nearby(self) -> bool:
        """Whether the computer is on the drone's Wi-Fi, for the UI to move its switch. Sends nothing."""
        return bool(self.nearby is not None and self.nearby())

    def switch_drone(self, mode) -> tuple[bool, str | None]:
        """Fly the simulator ("sim") or the drone ("real") from now on. Switching starts a new
        session, as a restart would; a drone that went quiet is only asked to talk again."""
        if mode not in ("sim", "real"):
            return False, "Choose Drone or Simulator."
        if not self._switching.acquire(blocking=False):
            return False, "Still connecting."
        try:
            return self._switch("sim" if mode == "sim" else "tt")
        except DroneError:
            return False, NOT_CONNECTED
        finally:
            self._switching.release()

    def reset_simulator(self) -> tuple[bool, str | None]:
        """Start the simulator over: a new session, full battery, on the ground, as a restart would.
        Only while it is the simulator that flies, and nothing is going on."""
        if self.session.drone.kind != "sim":
            return False, "Only the simulator can be reset."
        if not self._switching.acquire(blocking=False):
            return False, "Still connecting."
        try:
            return self._switch("sim", fresh=True)
        except DroneError:
            return False, NOT_CONNECTED
        finally:
            self._switching.release()

    def _switch(self, kind: str, fresh: bool = False) -> tuple[bool, str | None]:
        session = self.session
        drone = session.drone
        if drone.kind == kind and not fresh:
            if kind == "tt" and not drone.reading()["fresh"]:
                drone.reconnect()
            return True, None
        if self.new_session is None:
            return False, "This server cannot switch. Restart it to change."
        if session.busy or drone.flying:
            return False, NOT_IDLE_TO_RESET if fresh else NOT_IDLE
        if drone.kind == "tt" and drone.emergency_requested:
            self._emergency_used = True
        if kind == "tt" and self._emergency_used:
            return False, "Emergency stop was used. Restart the server to fly the drone again."
        # The connection test uses the same UDP ports, so the two take turns.
        if not self.connection_test_lock.acquire(blocking=False):
            return False, "The aircraft is busy. Try again in a moment."
        try:
            new = self.new_session(kind)
        except OSError:
            return False, NOT_CONNECTED
        finally:
            self.connection_test_lock.release()
        if session.busy or self.stopped.is_set():  # something started while we were connecting
            new.close()
            return False, NOT_IDLE_TO_RESET if fresh else NOT_IDLE
        self.session = new  # closes the old session
        return True, None

    def serve_forever(self):
        try:
            self.server.serve_forever(poll_interval=0.2)
        finally:
            self.server.server_close()

    def shutdown(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        self.session.close()  # lands if flying
        self.connection_camera.close()
        self.bridge.close()
        if self.store is not None:
            self.store.close()
        self.server.shutdown()
