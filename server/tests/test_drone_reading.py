"""The drone page's readings: the latest state packet, and nothing stale."""
import json
import threading
import time
from urllib.request import urlopen

from drone_harness.api.server import WebApp
from drone_harness.drone.driver import STATE_FIELDS, TelloDriver
from drone_harness.drone.simulator import SimTello
from drone_harness.mission import FlightSession


class Packet:
    """A real TT as the driver sees it: a state packet, and no commands allowed."""

    def __init__(self, state):
        self.state = state

    def get_current_state(self):
        return self.state

    def get_udp_video_address(self):
        return ""

    def __getattr__(self, name):
        raise AssertionError(f"reading() must not send anything, but used {name}")


def test_reading_passes_the_packet_on_without_sending_a_command():
    drone = TelloDriver(Packet({"bat": 76, "h": 80, "tof": 78, "baro": 12.5, "mid": -1}), kind="tt")
    drone._connected = True
    assert drone.reading() == {"source": "tt", "fresh": True,
                               "state": {"h": 80, "bat": 76, "tof": 78, "baro": 12.5}}


def test_reading_leaves_out_stale_values():
    drone = TelloDriver(Packet({"bat": 76}), kind="tt")
    drone._connected = True
    drone.reading()
    drone._last_state_change -= 3  # no new packet for three seconds
    assert drone.reading() == {"source": "tt", "fresh": False, "state": {}}


def test_drone_endpoint(sim_drone):
    app = WebApp(FlightSession(sim_drone), port=0)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    try:
        with urlopen(f"{app.url}/api/ui/drone", timeout=5) as response:
            reading = json.load(response)
        assert reading["source"] == "sim" and reading["fresh"]
        assert set(reading["state"]) == set(STATE_FIELDS)
    finally:
        app.shutdown()


def test_simulator_reports_speed_in_dm_per_second_like_the_drone():
    sim = SimTello(time_scale=0.1, noise=False)
    sim.connect()
    climbs, done = [], threading.Event()

    def watch():
        while not done.is_set():
            climbs.append(abs(sim.get_current_state()["vgz"]))
            time.sleep(0.01)

    watcher = threading.Thread(target=watch)
    watcher.start()
    sim.send_control_command("takeoff")
    done.set()
    watcher.join()
    assert 0 < max(climbs) <= 4  # the drone climbs at 40 cm/s at most
