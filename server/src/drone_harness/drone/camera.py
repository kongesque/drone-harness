"""Decode one Tello video feed for the local web UI."""
from __future__ import annotations

from io import BytesIO
import logging
import threading
import time


IDLE_TIMEOUT_S = 3
OPEN_TIMEOUT_S = 5
READ_TIMEOUT_S = 2
SDK_TIMEOUT_S = 2
FRAME_INTERVAL_S = 1 / 8
LOGGER = logging.getLogger(__name__)


class CameraUnavailable(RuntimeError):
    pass


class TelloCamera:
    def __init__(self, send, video_address):
        self._send = send
        self._video_address = video_address
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._closed = False
        self._last_request = float("-inf")
        self._failed_at = float("-inf")
        self._failure = "Drone camera unavailable."
        self._frame_at = float("-inf")
        self._frame: bytes | None = None

    def frame(self) -> bytes | None:
        """Request the latest JPEG and keep the shared decoder running while it is viewed."""
        with self._lock:
            now = time.monotonic()
            if self._closed:
                raise CameraUnavailable("The drone camera is closed.")
            if now - self._failed_at < READ_TIMEOUT_S:
                raise CameraUnavailable(self._failure)
            self._last_request = now
            if self._worker is None:
                self._worker = threading.Thread(target=self._capture, name="tello-camera", daemon=True)
                self._worker.start()
            return self._frame if now - self._frame_at < READ_TIMEOUT_S else None

    def _wanted(self) -> bool:
        with self._lock:
            return not self._closed and time.monotonic() - self._last_request < IDLE_TIMEOUT_S

    def _capture(self):
        requested = False
        try:
            import av

            if not self._wanted():
                return
            requested = True
            if self._send("streamon", timeout=SDK_TIMEOUT_S).strip().lower() != "ok":
                raise CameraUnavailable("The aircraft did not acknowledge streamon.")
            if not self._wanted():
                return
            with av.open(
                self._video_address(), format="h264", timeout=(OPEN_TIMEOUT_S, READ_TIMEOUT_S),
                options={"probesize": "32768", "analyzeduration": "1000000", "overrun_nonfatal": "1"},
            ) as video:
                last_frame = float("-inf")
                for frame in video.decode(video=0):
                    if not self._wanted():
                        return
                    now = time.monotonic()
                    if now - last_frame < FRAME_INTERVAL_S:
                        continue
                    image = frame.to_image()
                    image.thumbnail((640, 480))
                    with BytesIO() as output:
                        image.save(output, format="JPEG", quality=75)
                        jpeg = output.getvalue()
                    with self._lock:
                        self._frame = jpeg
                        self._frame_at = last_frame = now
                if self._wanted():
                    raise CameraUnavailable("The aircraft video stream ended.")
        except Exception as exc:
            if self._wanted():
                LOGGER.warning("Tello camera unavailable: %s", exc)
                with self._lock:
                    self._failure = (str(exc) if isinstance(exc, CameraUnavailable)
                                     else "No camera frames arrived. Check the aircraft's Wi-Fi and UDP 11111.")
                    self._failed_at = time.monotonic()
        finally:
            with self._lock:
                self._frame = None
            try:
                if requested:
                    self._send("streamoff", timeout=SDK_TIMEOUT_S)
            except Exception as exc:
                LOGGER.debug("Tello streamoff failed: %s", exc)
            finally:
                with self._lock:
                    self._worker = None

    def close(self):
        with self._lock:
            self._closed = True
            worker = self._worker
        if worker:
            worker.join(timeout=OPEN_TIMEOUT_S + READ_TIMEOUT_S + 2 * SDK_TIMEOUT_S)
