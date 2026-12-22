"""Loopback-only HTTP API for the React UI (web/app).

GET  /api/ui/events?after=N   Contract events after sequence N, and the last seq, as JSON
GET  /api/ui/stream           The same events as Server-Sent Events. Resumes from
                              Last-Event-ID ("<session>:<seq>"); a new session starts over
POST /api/ui/command          One ClientMessage; 202 if accepted, 409 with a reason if not
POST /api/ui/camera/frame     Latest live JPEG from the real drone; 204 while starting
POST /api/ui/connection/test  Check the physical drone's SDK reply and telemetry
POST /api/ui/connection/camera/frame  Camera preview for the grounded connection test
POST /api/ui/connection/camera/stop   Release one grounded camera preview
GET  /api/ui/drone            The connected drone's latest state packet
GET  /api/ui/drone/nearby     Whether the computer is on the drone's Wi-Fi (sends nothing)
GET  /api/ui/limits           The flight limits in force
GET  /api/ui/chats            Saved missions (chats), newest first, the open one, and whether this is an evaluation server
GET  /api/ui/chats/<id>       One saved mission with its events, to replay
GET  /api/ui/benchmarks       Evaluation runs, newest first, and the one going (evaluation server only, as below)
GET  /api/ui/benchmarks/<id>  One run with its episodes
GET  /api/ui/benchmarks/models      The models a run can use, and why one cannot be used now
GET  /api/ui/benchmarks/comparison  Every model's scores in the model comparison
GET  /api/ui/benchmarks/feedback    The runs of the feedback experiment, newest first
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
from drone_harness.drone.driver import DroneError, TelloDriver
from drone_harness.eval.experiments import comparison
from drone_harness.eval.results import list_runs, load_run
from drone_harness.flight.dsl import Envelope
from drone_harness.flight.limits import parse_limits, ui_limits
from drone_harness.mission import Busy, FlightSession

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
                                    "events": bridge.events_after(after), "thinking": bridge.thinking})
        if url.path == "/api/ui/stream":
            return self._stream(parse_qs(url.query))
        if url.path == "/api/ui/drone":
            return self._json(200, self.app.session.drone.reading())
        if url.path == "/api/ui/drone/nearby":
            return self._json(200, {"nearby": self.app.drone_nearby()})
        if url.path == "/api/ui/limits":
            return self._json(200, ui_limits(self.app.session.envelope))
        if url.path == "/api/ui/chats":
            store = self.app.store if self.app.benchmark is None else None
            return self._json(200, {"saving": store is not None, "current": self.app.bridge.chat_id,
                                    "chats": store.list() if store else [],
                                    "benchmark": self.app.benchmark is not None})
        if url.path.startswith("/api/ui/chats/"):
            store = self.app.store if self.app.benchmark is None else None
            chat = store.get(url.path.removeprefix("/api/ui/chats/")) if store else None
            if chat is None:
                return self._json(404, {"error": "No such mission"})
            return self._json(200, chat)
        if url.path == "/api/ui/benchmarks":
            runs = self.app.benchmarks()
            if runs is None:
                return self._json(404, {"error": "Not an evaluation server"})
            return self._json(200, runs)
        if self.app.benchmark is not None and url.path == "/api/ui/benchmarks/models":
            host = self.app.benchmark
            return self._json(200, {"models": host.catalog.models(host.planner)})
        if self.app.benchmark is not None and url.path == "/api/ui/benchmarks/comparison":
            return self._json(200, comparison(self.app.benchmark.runtime_dir / "models"))
        if self.app.benchmark is not None and url.path == "/api/ui/benchmarks/feedback":
            return self._json(200, self.app.benchmark.feedback.runs())
        if url.path.startswith("/api/ui/benchmarks/"):
            run = self.app.benchmark_run(url.path.removeprefix("/api/ui/benchmarks/"))
            if run is None:
                return self._json(404, {"error": "No such run"})
            return self._json(200, run)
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
        url = urlparse(self.path)
        if url.path == "/api/ui/camera/frame":
            return self._camera_frame(self.app.session.drone.camera)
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
        benchmark = self.app.benchmark
        if benchmark is not None and benchmark.running:
            if kind == "safety.stop" and message.get("action") in ("hold", "land", "kill"):
                if message.get("action") == "kill":
                    try:
                        self.app.session.emergency()
                    except DroneError:
                        pass
                benchmark.cancel()
                return self._json(202, {"accepted": True})
            if kind in ("run.start", "plan.approve", "plan.reject", "user.message", "question.skip",
                        "safety.release", "drone.switch", "drone.reset", "limits.set",
                        "chat.new", "chat.resume", "chat.delete_all"):
                return self._json(409, {"accepted": False, "reason": "An evaluation is running. Stop it first."})
        if kind in ("benchmark.start", "benchmark.delete"):
            accepted, reason = self.app.benchmark_command(message)
        elif kind == "drone.switch":
            accepted, reason = self.app.switch_drone(message.get("mode"))
        elif kind == "drone.reset":
            accepted, reason = self.app.reset_simulator()
        elif kind == "limits.set":
            accepted, reason = self.app.set_limits(message)
        else:
            accepted, reason = self.app.bridge.handle(message)
        if accepted:
            return self._json(202, {"accepted": True})
        return self._json(409, {"accepted": False, "reason": reason})


class WebApp:
    def __init__(self, session: FlightSession, *, port: int = 8766, store: ChatStore | None = None,
                 name_missions: bool = False, new_session: Callable[[str], FlightSession] | None = None,
                 save_limits: Callable[[Envelope], None] | None = None,
                 nearby: Callable[[], bool] | None = None):
        self._session = None
        self._benchmark = None          # a BenchmarkHost on an evaluation server (--baseline)
        tello_scale = getattr(session.drone.tello, "time_scale", None)
        sim_time_scale = (tello_scale if isinstance(tello_scale, (int, float)) and not isinstance(tello_scale, bool)
                          else session.drone.time_scale)
        self._sim_defaults = (sim_time_scale, session.drone.keepalive_s,
                              session._approval, session.review_enabled)
        self.nearby = nearby            # whether the drone's Wi-Fi is joined; None: cannot tell
        self.save_limits = save_limits  # keeps limits changed in the UI for the next start
        self.new_session = new_session  # connects "sim" or "tt" for the UI's switch; None: cannot switch
        self._switching = threading.Lock()
        self._emergency_used = False    # on the real drone: only a restart clears it
        self.store = store              # saved missions; None keeps nothing
        self.name_missions = name_missions  # the planner's LLM names each new saved mission
        self.bridge: ContractBridge | None = None
        self.stopped = threading.Event()
        self.session = session          # replaced per episode during a baseline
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
        # Baseline episodes are not missions anyone typed, so they are not saved as chats.
        saving = self.store if self._benchmark is None else None
        planner = session.planner
        titler = planner.title if self.name_missions and saving is not None and planner is not None else None
        self.bridge = ContractBridge(session, saving, titler=titler)
        if old_bridge is not None:
            old_bridge.close()
        if old_session is not None:
            old_session.close()
        if self.stopped.is_set():
            self.bridge.close()
            session.close()

    @property
    def benchmark(self):
        return self._benchmark

    @benchmark.setter
    def benchmark(self, host):
        self._benchmark = host
        if host is not None:
            host.on_finish = self._restore_idle_session
            if self.bridge is not None:
                self.bridge.store = None

    def _idle_sim_session(self) -> FlightSession:
        time_scale, keepalive_s, approval, review = self._sim_defaults
        host = self._benchmark
        envelope = host.envelope if host is not None else self._session.envelope
        planner = host.planner if host is not None else self._session.planner
        driver = TelloDriver.open("sim", time_scale=time_scale, speed_cm_s=envelope.speed_cm_s,
                                  keepalive_s=keepalive_s)
        driver.connect()
        return FlightSession(driver, planner=planner, envelope=envelope,
                             require_approval=approval, review=review)

    def _restore_idle_session(self):
        if not self.stopped.is_set():
            self.session = self._idle_sim_session()

    def benchmarks(self) -> dict | None:
        """Runs for the Evaluation page, newest first; `active` is the one still going. `model`,
        `thinking` and `plan` are the server's own settings, where a new run starts from.
        None unless this is an evaluation server (started with --baseline)."""
        host = self.benchmark
        if host is None:
            return None
        live_id, live = host.live()
        active = live_id if live is not None and live["status"] == "running" else None
        return {"active": active, "model": getattr(host.planner, "model", None),
                "thinking": getattr(host.planner, "effort", None),
                "plan": "first-plan" if host.one_shot else "harness",
                "runs": list_runs(host.root, live_id, live)}

    def benchmark_run(self, run_id: str) -> dict | None:
        host = self.benchmark
        if host is None:
            return None
        live_id, live = host.live()
        return load_run(host.root, run_id, live if run_id == live_id else None)

    def benchmark_command(self, message: dict) -> tuple[bool, str | None]:
        """benchmark.start (model, plan, thinking, size) and benchmark.delete (id), on an evaluation server."""
        host = self.benchmark
        if host is None:
            return False, "This flight server was started without --baseline."
        try:
            if message.get("type") == "benchmark.start":
                if not host.running and (self.session.busy or self.session.drone.flying):
                    return False, "Finish the mission and land before starting an evaluation."
                size = message.get("size", "quick")
                if not isinstance(size, str):
                    return False, f"Unknown run size {size!r}."
                model = message.get("model")
                if model is not None:
                    if not isinstance(model, dict) or not isinstance(model.get("id"), str) or not model["id"]:
                        return False, "Name the model by its id."
                    model = model["id"]
                effort = message.get("thinking")
                if effort is not None and (not isinstance(effort, str) or not effort):
                    return False, f"Unknown thinking level {effort!r}."
                host.start_size(size, model=model, effort=effort, plan=message.get("plan"))
            else:
                host.delete(message.get("id"))
        except ValueError as exc:
            return False, str(exc)
        except OSError as exc:
            return False, f"The run could not be changed: {exc}"
        return True, None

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
        if self.new_session is None and not (kind == "sim" and fresh):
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
            new = self.new_session(kind) if self.new_session is not None else self._idle_sim_session()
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
        if self.benchmark is not None:
            self.benchmark.stop()
        self.session.close()  # lands if flying
        self.connection_camera.close()
        self.bridge.close()
        if self.store is not None:
            self.store.close()
        self.server.shutdown()
