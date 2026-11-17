"""Telemetry coordinate contracts and real loopback HTTP control requests."""
from functools import partial
from contextlib import closing
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import queue
import struct
import sys
import threading
import time
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flight_viewer import Telemetry, ViewerHandler


def position(lat, lon, altitude=2500):
    return SimpleNamespace(get_type=lambda: "GLOBAL_POSITION_INT", lat=lat, lon=lon,
                           relative_alt=altitude, vx=300, vy=400)


class Coordinates(unittest.TestCase):
    def test_gps_north_east_up_is_converted_to_scene_axes_in_meters(self):
        telemetry = Telemetry()
        telemetry.update(position(-350000000, 1490000000, 0))
        telemetry.update(position(-349999000, 1490001000))
        state = telemetry.snapshot()
        east, up, south = state["position"]
        self.assertAlmostEqual(east, 9.119, places=2)
        self.assertAlmostEqual(up, 2.5)
        self.assertAlmostEqual(south, -11.132, places=2)
        self.assertAlmostEqual(state["speed"], 5)
        self.assertEqual(len(state["trail"]), 2)
        self.assertTrue(state["fresh"])

    def test_stale_data_and_invalid_gps_are_not_shown_as_live(self):
        telemetry = Telemetry()
        telemetry.update(position(0, 0))
        self.assertIsNone(telemetry.snapshot()["position"])
        telemetry.update(position(-350000000, 1490000000))
        telemetry.last_position = time.monotonic() - 5
        telemetry.last_heartbeat = time.monotonic() - 5
        self.assertFalse(telemetry.snapshot()["fresh"])
        self.assertFalse(telemetry.snapshot()["connected"])


class HTTPContracts(unittest.TestCase):
    def setUp(self):
        self.viewer = SimpleNamespace(telemetry=Telemetry(), commands=queue.Queue(maxsize=1), answers=queue.Queue(maxsize=1))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(ViewerHandler, viewer=self.viewer))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.port = self.server.server_port

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, payload=None, origin=True):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)) as connection:
            headers = {"Content-Type": "application/json"}
            if origin:
                headers["Origin"] = f"http://127.0.0.1:{self.port}"
            connection.request("GET" if payload is None else "POST", path,
                               None if payload is None else json.dumps(payload), headers)
            response = connection.getresponse()
            return response.status, response.read()

    def test_interactive_commands_require_mode_freshness_origin_and_idle_agent(self):
        self.assertEqual(self.request('/api/mission', {'text':'Hover'})[0], 409)
        self.viewer.telemetry.state.update(interactive=True, ready=True)
        self.assertEqual(self.request('/api/mission', {'text':'Hover'})[0], 409)
        self.viewer.telemetry.update(position(-350000000, 1490000000))
        self.viewer.telemetry.last_heartbeat = time.monotonic()
        self.assertEqual(self.request('/api/mission', {'text':'Hover'}, origin=False)[0], 403)
        self.assertEqual(self.request('/api/mission', {'text':' '})[0], 400)
        self.viewer.telemetry.state['armed'] = True
        self.assertEqual(self.request('/api/mission', {'text':' Land '})[0], 202)
        self.assertEqual(self.viewer.commands.get_nowait(), {'text':'Land'})
        self.assertEqual(self.request('/api/mission', {'text':'Hover'})[0], 409)

    def test_controls_require_readiness_and_reject_duplicate_flights(self):
        self.assertEqual(self.request("/api/command", {"command": "tiny"})[0], 409)
        self.viewer.telemetry.state["ready"] = True
        self.viewer.telemetry.update(position(-350000000, 1490000000))
        self.assertEqual(self.request("/api/command", {"command": "tiny"})[0], 202)
        self.assertEqual(self.viewer.commands.get_nowait(), "tiny")
        self.assertEqual(self.request("/api/command", {"command": "square"})[0], 409)

    def test_only_local_fixed_presets_are_accepted(self):
        self.assertEqual(self.request("/api/command", {"command": "tiny"}, origin=False)[0], 403)
        self.assertEqual(self.request("/api/command", {"command": "tcp:192.168.1.1"})[0], 400)
        self.viewer.telemetry.state.update(ready=True, agent=True)
        self.assertEqual(self.request("/api/command", {"command": "tiny"})[0], 409)
        self.assertEqual(self.request("/../.env")[0], 404)
        self.assertEqual(self.request("/api/state")[0], 200)

    def test_all_renderer_assets_are_served_locally(self):
        for path in ("/", "/viewer.js", "/style.css", "/lib/three.module.js", "/lib/three.core.js", "/lib/OrbitControls.js",
                     "/lib/GLTFLoader.js", "/lib/BufferGeometryUtils.js", "/lib/SkeletonUtils.js"):
            status, body = self.request(path)
            self.assertEqual(status, 200, path)
            self.assertGreater(len(body), 100, path)

    def test_tello_model_is_served_as_a_complete_offline_glb(self):
        status, body = self.request("/models/tello.glb")
        self.assertEqual(status, 200)
        self.assertEqual(body[:4], b"glTF")
        magic, version, size = struct.unpack_from("<III", body)
        self.assertEqual(version, 2)
        self.assertEqual(size, len(body))
        length, kind = struct.unpack_from("<II", body, 12)
        self.assertEqual(kind, 0x4E4F534A)
        model = json.loads(body[20:20 + length])
        self.assertTrue(model["meshes"])
        self.assertTrue(all("uri" not in buffer for buffer in model["buffers"]))
        self.assertTrue(all("bufferView" in image for image in model["images"]))

    def test_baseline_cancel_is_available_during_execution(self):
        self.viewer.telemetry.state.update(agent=True, busy=True, ready=True,
            benchmark={"status": "running", "cancel_requested": False})
        self.assertEqual(self.request("/api/command", {"command": "tiny"})[0], 409)
        self.assertEqual(self.request("/api/command", {"command": "cancel_baseline"})[0], 202)
        self.assertTrue(self.viewer.telemetry.state["benchmark"]["cancel_requested"])
        self.assertTrue(self.viewer.commands.empty())

    def test_clarification_requires_pending_id_origin_and_nonempty_answer(self):
        payload={"id":"question-one","text":"Use 3 meters."}
        self.assertEqual(self.request('/api/clarification',payload)[0],409)
        self.viewer.telemetry.state['clarification']={'id':'question-one','pending':True,'deadline':time.time()+30}
        self.assertEqual(self.request('/api/clarification',payload,origin=False)[0],403)
        self.assertEqual(self.request('/api/clarification',{'id':'question-one','text':' '})[0],400)
        self.assertEqual(self.request('/api/clarification',payload)[0],202)
        self.assertEqual(self.viewer.answers.get_nowait(),payload)
        self.assertEqual(self.request('/api/clarification',payload)[0],409)


if __name__ == "__main__":
    unittest.main()
