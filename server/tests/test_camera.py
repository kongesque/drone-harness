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

        def demux(self, *, video):
            assert video == 0
            yield Mock(decode=lambda: [frame])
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

        def demux(self, *, video):
            while True:
                yield Mock(decode=lambda: [frame])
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


class FakeDrone:
    """A drone that sends one camera at a time, as frames of that camera's size, while it streams.

    `replies` gives a command its next answers instead of "ok": a refusal, or LOST for a command that
    never reached the drone."""

    LOST = ""

    def __init__(self, monkeypatch, *, pads=False, bottom=False):
        self.bottom = bottom                  # the camera the drone is on
        self.undecodable = 3                  # packets of a bottom stream before its first keyframe
        self.stuck = False                    # it answers "ok" to `downvision` and changes nothing
        self.busy = False                     # the flight is using the command link
        self.commands, self.replies, self.streaming = [], {}, False
        monkeypatch.setattr(av, "open", lambda *_, **__: self)
        self.camera = TelloCamera(self.send, lambda: "stub")
        self.camera.offer_bottom(pads)

    def send(self, command, *, timeout, wait=True):
        if self.busy and not wait:
            return None
        self.commands.append(command)
        reply = self.replies[command].pop(0) if self.replies.get(command) else "ok"
        if reply == "ok":
            if not command.startswith("downvision"):
                self.streaming = command == "streamon"
            elif not self.stuck:
                self.bottom = command.endswith("1")
        return reply

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def demux(self, *, video):
        """A bottom stream's first packets come before a keyframe, and nothing decodes them."""
        broken, was = 0, None
        while self.streaming:
            if self.bottom != was:
                was, broken = self.bottom, self.undecodable if self.bottom else 0
            packet = Mock()
            packet.decode.return_value = [av.VideoFrame.from_image(
                bottom_picture() if was else Image.new("RGB", (960, 720), "blue"))]
            if broken:
                broken -= 1
                packet.decode.side_effect = av.error.InvalidDataError(1, "no keyframe yet")
            yield packet
            time.sleep(0.01)

    def watch(self, until, viewer="live", seconds=8):
        """Ask for frames as the UI does until one, or an error, passes `until`; all that came on the
        way. Every picture must be from the camera it is said to be from."""
        seen = []
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                name, frame = self.camera.shot(viewer)
                assert frame is None or (is_bottom if name == "bottom" else is_front)(frame)
                seen.append(frame)
            except CameraUnavailable as exc:
                seen.append(str(exc))
            if until(seen[-1]):
                return seen
            time.sleep(0.01)
        raise AssertionError(f"Not seen in time; commands: {self.commands}")

    def stop_watching(self):
        assert self.camera.stop("live")
        self.camera._retired.clear()          # the live panel asks again under the same name


def bottom_picture():
    """The bottom camera's 320x720 frame: a grey picture over green garbage."""
    image = Image.new("RGB", (320, 720), (0, 135, 0))
    image.paste((128, 128, 128), (0, 0, 320, 240))
    return image


def is_front(seen):
    return isinstance(seen, bytes) and Image.open(BytesIO(seen)).size == (640, 480)


def is_bottom(seen):
    return isinstance(seen, bytes) and Image.open(BytesIO(seen)).size == (320, 240)


def is_error(seen):
    return isinstance(seen, str)


@pytest.fixture
def quick(monkeypatch):
    from drone_harness.drone import camera as camera_module
    for name, seconds in (("PICTURE_WAIT_S", 0.3), ("RETRY_MIN_S", 0.2), ("SWITCH_GAP_S", 0.2)):
        monkeypatch.setattr(camera_module, name, seconds)


@pytest.fixture
def drone(monkeypatch, quick):
    fake = FakeDrone(monkeypatch)
    yield fake
    fake.busy = False
    fake.camera.close()


def test_pads_off_sends_only_the_stream_commands(drone):
    with pytest.raises(CameraUnavailable, match="Turn on mission pads"):
        drone.camera.choose("bottom")
    drone.camera.choose("front")
    drone.watch(is_front)
    drone.stop_watching()
    assert drone.commands == ["streamon", "streamoff"]


def test_pads_on_shows_the_bottom_camera_cropped_and_then_returns_to_the_front(drone):
    drone.camera.offer_bottom(True)
    jpeg = drone.watch(is_bottom)[-1]
    with Image.open(BytesIO(jpeg)) as picture:
        for spot in ((0, 0), (319, 0), (160, 120), (0, 239), (319, 239)):
            assert all(abs(level - 128) < 12 for level in picture.convert("RGB").getpixel(spot))
    drone.stop_watching()
    assert drone.commands == ["downvision 1", "streamon", "streamoff", "downvision 0"]
    assert not drone.bottom


@pytest.mark.parametrize("reply", ["error", "unknown command: downvision"])
def test_a_refused_bottom_camera_is_said_and_never_shows_the_front_one(drone, reply):
    drone.replies["downvision 1"] = [reply] * 100
    drone.camera.offer_bottom(True)
    seen = drone.watch(lambda s: is_error(s) and len(drone.commands) > 1)
    assert set(seen) == {None, "The drone did not switch to its bottom camera."}
    assert set(drone.commands) == {"downvision 1"}  # no stream, and nothing to undo
    # The front camera comes at once, without the wait or the message of the other one.
    drone.commands.clear()
    drone.camera.choose("front")
    assert not any(is_error(s) for s in drone.watch(is_front))
    assert drone.commands == ["streamon"]


def test_front_pictures_are_not_shown_as_the_bottom_camera(drone):
    """The drone says ok to `downvision 1` and stays on the front camera."""
    drone.stuck = True
    drone.camera.offer_bottom(True)
    seen = drone.watch(is_error)
    assert seen[-1] == "The drone did not switch to its bottom camera." and set(seen[:-1]) == {None}


def test_a_bottom_stream_without_a_keyframe_is_started_again(drone):
    drone.undecodable = 10_000
    drone.camera.offer_bottom(True)
    assert drone.watch(is_error)[-1] == "The bottom camera sent no picture."
    drone.undecodable = 3
    drone.watch(is_bottom)
    assert drone.commands == ["downvision 1", "streamon", "streamoff", "downvision 0", "downvision 1", "streamon"]


def test_switching_both_ways_takes_one_command_each_and_shows_nothing_old(drone):
    drone.camera.offer_bottom(True)
    drone.watch(is_bottom)
    for name, arrived in (("front", is_front), ("bottom", is_bottom)):
        time.sleep(0.25)
        drone.commands.clear()
        drone.camera.choose(name)
        assert set(drone.watch(arrived)[:-1]) == {None}
        assert drone.commands == [f"downvision {int(name == 'bottom')}"]


def test_quick_clicks_send_only_the_last_choice(drone):
    drone.camera.offer_bottom(True)
    drone.watch(is_bottom)
    drone.commands.clear()
    drone.busy = True  # a move is being flown: nothing is sent into it
    for name in ("front", "bottom") * 5 + ("front",):
        drone.camera.choose(name)
        drone.camera.frame()
        time.sleep(0.02)
    assert drone.commands == []
    drone.busy = False
    drone.watch(is_front)
    assert drone.commands == ["downvision 0"]
    for name in ("bottom", "front") * 5:
        drone.camera.choose(name)
    drone.watch(is_front)
    assert drone.commands == ["downvision 0"]  # back where it was: nothing to send


def test_two_viewers_share_the_latest_choice(drone):
    drone.camera.offer_bottom(True)
    drone.watch(is_bottom, "one")
    drone.watch(is_bottom, "two")
    drone.camera.choose("front")
    assert drone.camera.shot("one") == ("front", None) and drone.camera.shot("two") == ("front", None)
    drone.watch(is_front, "one")
    drone.watch(is_front, "two")
    assert drone.commands == ["downvision 1", "streamon", "downvision 0"]


def test_pads_turned_off_while_on_the_bottom_camera_return_to_the_front(drone):
    drone.camera.offer_bottom(True)
    drone.watch(is_bottom)
    drone.commands.clear()
    drone.camera.offer_bottom(False)
    assert drone.camera.name == "front"
    assert set(drone.watch(is_front)[:-1]) == {None}
    drone.stop_watching()
    assert drone.commands == ["downvision 0", "streamoff"]


def test_pads_turned_on_start_on_the_bottom_camera_every_time(drone):
    drone.watch(is_front)
    drone.camera.offer_bottom(True)
    assert set(drone.watch(is_bottom)[:-1]) == {None}
    drone.camera.choose("front")
    drone.camera.offer_bottom(True)  # another limit was changed
    assert drone.camera.name == "front"
    drone.camera.offer_bottom(False)
    drone.camera.offer_bottom(True)
    assert drone.camera.name == "bottom"


def test_a_lost_return_to_the_front_camera_is_made_up_before_the_next_front_stream(drone):
    drone.replies["downvision 0"] = [FakeDrone.LOST]
    drone.camera.offer_bottom(True)
    drone.watch(is_bottom)
    drone.stop_watching()
    assert drone.bottom and drone.commands[-1] == "downvision 0"
    drone.camera.offer_bottom(False)
    drone.commands.clear()
    assert set(drone.watch(is_front)[:-1]) == {None}
    drone.stop_watching()
    drone.watch(is_front)
    assert drone.commands == ["downvision 0", "streamon", "streamoff", "streamon"]


def test_a_drone_left_on_the_bottom_camera_by_an_earlier_session_is_put_back(drone):
    drone.bottom, drone.undecodable = True, 0
    drone.watch(is_front)
    assert drone.commands == ["streamon", "streamoff", "downvision 0", "streamon"]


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
    """A flying drone, held up by a camera switch whose reply never comes."""
    from drone_harness.drone import TelloDriver

    link = Link()
    link.silent.add("downvision 1")
    driver = TelloDriver(link, kind="tt")
    driver._flying = True
    replies = driver._camera_replies = []
    switch = threading.Thread(target=lambda: replies.append(driver.camera._send("downvision 1", timeout=2, wait=False)))
    switch.start()
    deadline = time.monotonic() + 2
    while not link.sent and time.monotonic() < deadline:
        time.sleep(0.005)
    yield driver, link
    switch.join(3)
    assert replies in ([""], ["error"])  # "error" only where a test sends a late reply


def test_a_landing_does_not_wait_for_a_lost_camera_reply(flying):
    driver, link = flying
    asked = time.monotonic()
    driver.land()
    assert link.commands() == ["downvision 1", "land"] and not driver.flying
    assert link.sent[-1][1] - asked < 0.65  # CAMERA_HOLD_S, no longer than a `land` after a `stop` waits


def test_a_move_waits_for_a_late_camera_reply_and_does_not_take_it_for_its_own(flying):
    driver, link = flying
    late = threading.Timer(0.8, link.responses.append, [b"error"])
    switched = driver._camera_replies  # filled by the fixture's switch
    late.start()
    driver._command("forward 100")
    assert switched == ["error"] and link.responses == []
    assert link.commands() == ["downvision 1", "forward 100"]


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
    assert link.commands() == ["downvision 1", "stop"]


def test_the_camera_never_queues_ahead_of_the_flight():
    from drone_harness.drone import TelloDriver

    link = Link()
    driver = TelloDriver(link, kind="tt")
    with driver._lock:  # a move is being flown
        assert driver.camera._send("downvision 1", timeout=2, wait=False) is None
    driver._flight_waiting.add(0)
    assert driver.camera._send("downvision 1", timeout=2, wait=False) is None
    driver._flight_waiting.clear()
    driver._halted_at = time.monotonic()  # a `stop` was just sent: `land` may follow
    assert driver.camera._send("downvision 1", timeout=2, wait=False) is None
    assert link.sent == []
    driver._halted_at = float("-inf")
    assert driver.camera._send("downvision 1", timeout=2, wait=False) == "ok"
