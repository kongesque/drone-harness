"""Local 3D viewer: a dedicated MAVLink telemetry link and loopback HTTP server."""
from collections import deque
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import queue
import threading
import time
from urllib.parse import urlparse

from pymavlink import mavutil

ASSETS = Path(__file__).resolve().parents[1] / "viewer"
PRESETS = {"tiny": "tk(2);ld;", "demo": "tk(5);mf(5);mb(5);ld;", "square": "tk(5);sq(5);ld;"}


class Telemetry:
    def __init__(self):
        self.lock = threading.RLock()
        self.origin = None
        self.last_heartbeat = 0
        self.last_position = 0
        self.trail = deque(maxlen=2400)
        self.state = {"position": None, "attitude": [0, 0, 0], "armed": False,
                      "mode": "CONNECTING", "speed": 0, "battery": None,
                      "ready": False, "busy": False, "agent": False,
                      "mission": "Starting simulator", "result": None}

    def update(self, message):
        kind = message.get_type()
        now = time.monotonic()
        with self.lock:
            if kind == "HEARTBEAT" and message.type != mavutil.mavlink.MAV_TYPE_GCS:
                self.last_heartbeat = now
                self.state["armed"] = bool(message.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
                self.state["mode"] = mavutil.mode_string_v10(message)
            elif kind == "GLOBAL_POSITION_INT" and (message.lat or message.lon):
                lat, lon = message.lat / 1e7, message.lon / 1e7
                if self.origin is None:
                    self.origin = (lat, lon)
                north = math.radians(lat - self.origin[0]) * 6378137
                east = math.radians(lon - self.origin[1]) * 6378137 * math.cos(math.radians(self.origin[0]))
                position = [east, message.relative_alt / 1000, -north]
                self.state["position"] = position
                self.state["speed"] = math.hypot(message.vx, message.vy) / 100
                self.last_position = now
                if not self.trail or math.dist(position, self.trail[-1]) > 0.07:
                    self.trail.append(position)
            elif kind == "ATTITUDE":
                self.state["attitude"] = [message.roll, message.pitch, message.yaw]
            elif kind == "SYS_STATUS" and message.battery_remaining >= 0:
                self.state["battery"] = message.battery_remaining

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            return {**self.state, "connected": now - self.last_heartbeat < 3,
                    "fresh": now - self.last_position < 2,
                    "trail": list(self.trail), "timestamp": time.time()}


class ViewerHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, viewer, **kwargs):
        self.viewer = viewer
        super().__init__(*args, **kwargs)

    def log_message(self, *_):
        pass

    def send_bytes(self, status, body, mime="application/json"):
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

    def reply(self, status, payload):
        self.send_bytes(status, json.dumps(payload, allow_nan=False).encode())

    def valid_host(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {"error": "Local viewer only"})
        path = urlparse(self.path).path
        if path == "/api/state":
            return self.reply(200, self.viewer.telemetry.snapshot())
        downloads = {"/api/baseline/results.csv": ("results.csv", "text/csv"),
                     "/api/baseline/progress.json": ("progress.json", "application/json")}
        if path in downloads:
            benchmark = self.viewer.telemetry.snapshot().get("benchmark")
            if benchmark is None:
                return self.reply(404, {"error": "No baseline run"})
            folder = Path(benchmark["results_path"]).resolve()
            if not folder.is_relative_to(ASSETS.parent / "runtime/baseline-runs"):
                return self.reply(403, {"error": "Invalid result path"})
            filename, mime = downloads[path]
            return self.send_bytes(200, (folder / filename).read_bytes(), mime)
        files = {"/": ("index.html", "text/html; charset=utf-8"),
                 "/viewer.js": ("viewer.js", "text/javascript"),
                 "/style.css": ("style.css", "text/css"),
                 "/lib/three.module.js": ("lib/three.module.js", "text/javascript"),
                 "/lib/three.core.js": ("lib/three.core.js", "text/javascript"),
                 "/lib/OrbitControls.js": ("lib/OrbitControls.js", "text/javascript"),
                 "/lib/GLTFLoader.js": ("lib/GLTFLoader.js", "text/javascript"),
                 "/lib/BufferGeometryUtils.js": ("lib/BufferGeometryUtils.js", "text/javascript"),
                 "/lib/SkeletonUtils.js": ("lib/SkeletonUtils.js", "text/javascript"),
                 "/models/tello.glb": ("models/tello.glb", "model/gltf-binary")}
        if path not in files:
            return self.reply(404, {"error": "Not found"})
        filename, mime = files[path]
        self.send_bytes(200, (ASSETS / filename).read_bytes(), mime)

    def do_POST(self):
        origins = {f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"}
        if not self.valid_host() or self.headers.get("Origin") not in origins:
            return self.reply(403, {"error": "Use the local viewer to start a flight"})
        if self.path == "/api/mission":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Expected JSON")
                payload = json.loads(self.rfile.read(length))
                text = payload.get("text")
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
                    raise ValueError("Invalid text")
            except (ValueError, TypeError, AttributeError):
                return self.reply(400, {"error": "Enter a command of 1–1000 characters"})
            with self.viewer.telemetry.lock:
                state = self.viewer.telemetry.snapshot()
                if not state.get("interactive"):
                    return self.reply(409, {"error": "Start interactive simulation first"})
                if not state["ready"] or not state["fresh"] or not state["connected"] or state["busy"]:
                    return self.reply(409, {"error": "Wait for live telemetry and an idle agent"})
                try:
                    self.viewer.commands.put_nowait({"text": text.strip()})
                except queue.Full:
                    return self.reply(409, {"error": "A command is already queued"})
                self.viewer.telemetry.state.update(busy=True, mission="Working on your command", result=None)
            return self.reply(202, {"accepted": text.strip()})
        if self.path == "/api/clarification":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Expected JSON")
                payload = json.loads(self.rfile.read(length))
                answer, request_id = payload.get("text"), payload.get("id")
                if not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 1000:
                    raise ValueError("Invalid answer")
            except (ValueError, TypeError, AttributeError):
                return self.reply(400, {"error": "Enter an answer of 1–1000 characters"})
            with self.viewer.telemetry.lock:
                question = self.viewer.telemetry.state.get("clarification")
                if (not question or question.get("id") != request_id or not question.get("pending")
                        or question.get("submitted") or question["deadline"] <= time.time()):
                    return self.reply(409, {"error": "This clarification is no longer pending"})
                try:
                    self.viewer.answers.put_nowait({"id": request_id, "text": answer.strip()})
                except queue.Full:
                    return self.reply(409, {"error": "A reply is already being processed"})
                self.viewer.telemetry.state["clarification"] = {**question, "submitted": True}
            return self.reply(202, {"accepted": request_id})
        if self.path != "/api/command":
            return self.reply(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a small JSON request")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
            command = payload.get("command")
            if command not in {*PRESETS, "stop", "cancel_baseline"}:
                raise ValueError("Unknown simulation preset")
        except (ValueError, TypeError):
            return self.reply(400, {"error": "Invalid simulation command"})
        with self.viewer.telemetry.lock:
            state = self.viewer.telemetry.state
            benchmark = state.get("benchmark")
            if command == "cancel_baseline":
                if not benchmark or benchmark["status"] != "running":
                    return self.reply(409, {"error": "No running baseline"})
                state["benchmark"] = {**benchmark, "cancel_requested": True}
                return self.reply(202, {"accepted": command})
            completed_baseline_stop = command == "stop" and benchmark and benchmark["status"] != "running"
            if state.get("interactive") and command != "stop":
                return self.reply(409, {"error": "Enter a flight command in interactive mode"})
            if (state["agent"] and not completed_baseline_stop and not state.get("interactive")) or not state["ready"] or state["busy"]:
                return self.reply(409, {"error": "Wait until the simulator is ready and idle"})
            if command != "stop" and (state["armed"] or not self.viewer.telemetry.snapshot()["fresh"]):
                return self.reply(409, {"error": "Wait for fresh telemetry and a landed vehicle"})
            state.update(busy=True, mission=f"Running {command}", result=None)
            self.viewer.commands.put_nowait(command)
        self.reply(202, {"accepted": command})


class FlightViewer:
    url = "http://127.0.0.1:8766"

    def __init__(self, *, agent=False):
        self.telemetry = Telemetry()
        self.telemetry.state["agent"] = agent
        self.commands = queue.Queue(maxsize=1)
        self.answers = queue.Queue(maxsize=1)
        self.stop_event = threading.Event()
        self.server = ThreadingHTTPServer(("127.0.0.1", 8766), partial(ViewerHandler, viewer=self))
        try:
            self.link = mavutil.mavlink_connection("udpin:127.0.0.1:14552", source_system=254)
        except Exception:
            self.server.server_close()
            raise
        self.http_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.reader_thread = threading.Thread(target=self.read_telemetry, daemon=True)
        self.http_thread.start()
        self.reader_thread.start()

    def read_telemetry(self):
        last_request = 0
        while not self.stop_event.is_set():
            message = self.link.recv_match(blocking=True, timeout=0.5)
            if message is None or message.get_srcComponent() != 1:
                continue
            self.telemetry.update(message)
            if message.get_type() == "HEARTBEAT" and time.monotonic() - last_request > 5:
                self.link.mav.request_data_stream_send(message.get_srcSystem(), message.get_srcComponent(),
                                                      mavutil.mavlink.MAV_DATA_STREAM_ALL, 10, 1)
                last_request = time.monotonic()

    def ready(self):
        with self.telemetry.lock:
            self.telemetry.state.update(ready=True, mission="Ready to fly")

    def finish(self, success):
        with self.telemetry.lock:
            self.telemetry.state.update(busy=False, mission="Flight complete" if success else "Flight failed",
                                        result=bool(success))

    def close(self):
        self.stop_event.set()
        self.server.shutdown()
        self.server.server_close()
        self.reader_thread.join(timeout=2)
        self.link.close()
        self.http_thread.join(timeout=2)
