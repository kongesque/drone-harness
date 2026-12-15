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
        jpeg = camera.frame()
        deadline = time.monotonic() + 2
        while jpeg is None and time.monotonic() < deadline:
            time.sleep(0.01)
            jpeg = camera.frame()
        assert jpeg is not None and camera.frame() == jpeg
        with Image.open(BytesIO(jpeg)) as preview:
            assert preview.format == "JPEG" and preview.size == (640, 480)
        open_video.assert_called_once()
        assert [call.args[0] for call in send.call_args_list] == ["streamon"]
    finally:
        stop_decoding.set()
        camera.close()
    assert [call.args[0] for call in send.call_args_list] == ["streamon", "streamoff"]
    with pytest.raises(CameraUnavailable):
        camera.frame()
