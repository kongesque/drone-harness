from io import BytesIO
import threading
import time
from unittest.mock import Mock

import av
from PIL import Image
import pytest

from drone_harness.drone.camera import CameraUnavailable, TelloCamera


def test_camera_shares_one_decoder_and_closes_the_aircraft_stream(monkeypatch):
    stop_decoding = threading.Event()
    frame = av.VideoFrame.from_image(Image.new("RGB", (960, 720), "green"))

    class Video:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def decode(self, *, video):
            assert video == 0
            yield frame
            stop_decoding.wait(3)

    open_video = Mock(return_value=Video())
    monkeypatch.setattr(av, "open", open_video)
    send = Mock(return_value="ok")
    camera = TelloCamera(send, lambda: "stub")
    try:
        send.assert_not_called()
        jpeg = camera.frame("preview")
        deadline = time.monotonic() + 2
        while jpeg is None and time.monotonic() < deadline:
            time.sleep(0.01)
            jpeg = camera.frame("preview")
        assert jpeg is not None and camera.frame() == jpeg
        with Image.open(BytesIO(jpeg)) as preview:
            assert preview.format == "JPEG" and preview.size == (640, 480)
        open_video.assert_called_once()
        assert camera.stop("preview")
        with pytest.raises(CameraUnavailable, match="preview has ended"):
            camera.frame("preview")
        assert [call.args[0] for call in send.call_args_list] == ["streamon"]
    finally:
        stop_decoding.set()
        assert camera.stop("live")
        camera.close()
    assert [call.args[0] for call in send.call_args_list] == ["streamon", "streamoff"]
    with pytest.raises(CameraUnavailable):
        camera.frame()


def test_new_viewer_restarts_capture_when_an_older_preview_is_stopping(monkeypatch):
    stopping = threading.Event()
    finish_stop = threading.Event()
    restarted = threading.Event()
    frame = av.VideoFrame.from_image(Image.new("RGB", (32, 32), "green"))
    commands = []

    class Video:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def decode(self, *, video):
            while True:
                yield frame
                time.sleep(0.01)

    def send(command, *, timeout):
        commands.append(command)
        if commands == ["streamon", "streamoff"]:
            stopping.set()
            finish_stop.wait(2)
        if commands == ["streamon", "streamoff", "streamon"]:
            restarted.set()
        return "ok"

    monkeypatch.setattr(av, "open", Mock(return_value=Video()))
    camera = TelloCamera(send, lambda: "stub")
    stopped = []
    stopper = threading.Thread(target=lambda: stopped.append(camera.stop("preview")))
    try:
        camera.frame("preview")
        deadline = time.monotonic() + 2
        while camera.frame("preview") is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert camera.frame("preview") is not None
        stopper.start()
        assert stopping.wait(2)
        assert camera.frame("live") is None
        finish_stop.set()
        assert restarted.wait(2)
    finally:
        finish_stop.set()
        camera.close()
        if stopper.ident is not None:
            stopper.join(timeout=2)
    assert stopped == [True]


def test_a_failing_camera_waits_longer_before_each_try(monkeypatch):
    """Each try costs a streamon and a streamoff on the command link, so failures back off."""
    from drone_harness.drone import camera as camera_module

    now = [1000.0]
    monkeypatch.setattr(camera_module.time, "monotonic", lambda: now[0])
    send = Mock(return_value="error")  # the aircraft refuses streamon every time
    camera = TelloCamera(send, lambda: "stub")

    def attempt() -> bool:
        """Ask for a frame, as the UI does; True if that started a try."""
        try:
            camera.frame("live")
        except CameraUnavailable:
            return False
        worker = camera._worker
        if worker:
            worker.join(2)
        return True

    try:
        assert attempt()
        waits = []
        for _ in range(5):
            waited = 0
            while True:
                now[0] += 1
                waited += 1
                if attempt():
                    break
            waits.append(waited)
        assert waits == [2, 4, 8, 16, 30]
        assert [call.args[0] for call in send.call_args_list].count("streamon") == 6
    finally:
        camera.close()


# ---- the command link the camera shares with the flight ------------------------------------------
class Link:
    """The driver's side of djitellopy: what was sent and when. Commands in `silent` get no reply."""

    def __init__(self):
        self.sent, self.silent, self.responses = [], set(), []

    def send_command_without_return(self, command):
        self.sent.append((command, time.monotonic()))
        if command not in self.silent and not command.startswith("rc"):
            self.responses.append(b"ok")

    def send_control_command(self, command, timeout):
        self.sent.append((command, time.monotonic()))

    def get_own_udp_object(self):
        return {"responses": self.responses}

    def get_udp_video_address(self):
        return "stub"

    def get_current_state(self):
        return {}

    def commands(self):
        return [command for command, _ in self.sent]


@pytest.fixture
def flying():
    """A flying drone, held up by a camera command whose reply never comes."""
    from drone_harness.drone import TelloDriver

    link = Link()
    link.silent.add("streamon")
    driver = TelloDriver(link, kind="tt")
    driver._flying = True
    replies = driver._camera_replies = []
    camera = threading.Thread(target=lambda: replies.append(driver.camera._send("streamon", timeout=2)))
    camera.start()
    deadline = time.monotonic() + 2
    while not link.sent and time.monotonic() < deadline:
        time.sleep(0.005)
    yield driver, link
    camera.join(3)
    assert replies in ([""], ["error"])  # "error" only where a test sends a late reply


def test_a_landing_does_not_wait_for_a_lost_camera_reply(flying):
    driver, link = flying
    asked = time.monotonic()
    driver.land()
    assert link.commands() == ["streamon", "land"] and not driver.flying
    assert link.sent[-1][1] - asked < 0.65  # CAMERA_HOLD_S, no longer than a `land` after a `stop` waits


def test_a_move_waits_for_a_late_camera_reply_and_does_not_take_it_for_its_own(flying):
    driver, link = flying
    late = threading.Timer(0.8, link.responses.append, [b"error"])
    replies = driver._camera_replies  # filled by the fixture's command
    late.start()
    driver._command("forward 100")
    assert replies == ["error"] and link.responses == []
    assert link.commands() == ["streamon", "forward 100"]


def test_hold_and_emergency_go_past_a_camera_command(flying):
    driver, link = flying
    for ask, command in ((driver.halt, "stop"), (driver.emergency, "emergency")):
        asked = time.monotonic()
        link.silent.add(command)
        ask()
        assert link.commands()[-1] == command and time.monotonic() - asked < 0.05


def test_a_move_waiting_behind_the_camera_is_not_flown_after_hold(flying):
    from drone_harness.drone import DroneError

    driver, link = flying
    link.silent.add("stop")
    errors = []

    def move():
        try:
            driver._command("forward 100")
        except DroneError as exc:
            errors.append(str(exc))

    waiting = threading.Thread(target=move)
    waiting.start()
    while not driver._flight_waiting:
        time.sleep(0.005)
    driver.halt()
    waiting.join(3)
    assert errors == ["forward 100: stopped by the operator"]
    assert link.commands() == ["streamon", "stop"]


def test_the_camera_never_queues_ahead_of_the_flight():
    from drone_harness.drone import TelloDriver

    link = Link()
    driver = TelloDriver(link, kind="tt")
    driver._halted_at = time.perf_counter()  # a `stop` was just sent: `land` may follow
    driver._flight_waiting.add(0)
    driver._lock.acquire()  # a move is being flown
    replies = []
    camera = threading.Thread(target=lambda: replies.append(driver.camera._send("streamoff", timeout=2)))
    camera.start()
    for over in (driver._lock.release, driver._flight_waiting.clear,
                 lambda: setattr(driver, "_halted_at", float("-inf"))):
        time.sleep(0.1)
        assert link.sent == []
        over()
    camera.join(2)
    assert replies == ["ok"] and link.commands() == ["streamoff"]


# ---- what a flight with the camera and mission pads sends ------------------------------------------
class Pads(Link):
    """A TT that also sends state packets, a new one on every read."""

    def __init__(self):
        super().__init__()
        self.fields = {"bat": 80, "h": 0, "yaw": 0, "tof": 10, "mid": -2}

    def get_current_state(self):
        return dict(self.fields)

    def get_yaw(self):
        return self.fields["yaw"]

    def send_command_with_return(self, command, timeout):
        self.sent.append((command, time.monotonic()))
        return "ok"


def test_the_drone_is_never_asked_for_its_bottom_camera(monkeypatch):
    """Only the front camera is used, whatever mission pads do: a whole flight with the camera watched."""
    from drone_harness.drone import TelloDriver
    from drone_harness.mission import FlightSession

    picture = av.VideoFrame.from_image(Image.new("RGB", (960, 720), "blue"))

    class Video:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def decode(self, *, video):
            while True:
                yield picture
                time.sleep(0.01)

    monkeypatch.setattr(av, "open", lambda *_, **__: Video())
    tt = Pads()
    driver = TelloDriver(tt, kind="tt")
    driver._connected = True
    session = FlightSession(driver)

    def watch():
        deadline = time.monotonic() + 3
        while driver.camera.frame() is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)

    try:
        for pads in (True, False, True):
            session.set_limits({"mission_pads": pads})
            watch()
        tt.fields.update(h=80, tof=80, mid=1)
        driver.takeoff()
        watch()
        driver.land()
        assert driver.camera.stop("live")
    finally:
        driver.camera.close()
        session.close()
    assert [c for c in tt.commands() if c.startswith("stream")] == ["streamon", "streamoff"]
    assert {"mon", "mdirection 0", "takeoff", "land"} <= set(tt.commands())
    assert not any("downvision" in command for command in tt.commands())


# ---- the mission pad in view -----------------------------------------------------------------------
def test_the_pad_in_view_is_a_fresh_reading_none_or_no_reading(monkeypatch):
    from drone_harness.drone import TelloDriver, driver as driver_module

    now = [1000.0]
    monkeypatch.setattr(driver_module.time, "perf_counter", lambda: now[0])
    tt = Pads()
    driver = TelloDriver(tt, kind="tt")
    driver._connected = True
    see = driver.pad_in_view
    assert see() is None                      # detection is off
    tt.fields["mid"] = -1
    assert see() is None                      # on the floor it is too low to see a pad, even under it
    tt.fields.update({"mid": 2, "x": 3, "y": -4, "z": 60, "mpry": "0,1,178", "tof": 62})
    assert see() == 2                         # held up over pad 2
    now[0] += driver_module.PAD_SHOWN_S - 0.1
    assert see() == 2
    now[0] += 0.2
    assert see() == 0                         # the TT repeats the reading after losing the pad: stale
    tt.fields["x"] = 5
    assert see() == 2                         # a new reading
    tt.fields.update(mid=-1, x=-100, y=-100, z=-100)
    assert see() == 0
    monkeypatch.setattr(tt, "get_current_state", lambda packet=dict(tt.fields): packet)
    see()                                     # the last packet
    now[0] += driver_module.STALE_AFTER_S
    assert see() is None                      # no telemetry
