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
