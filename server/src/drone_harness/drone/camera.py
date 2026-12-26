"""Decode one Tello video feed for the local web UI."""
from __future__ import annotations

import errno
from io import BytesIO
import logging
import threading
import time


IDLE_TIMEOUT_S = 3
OPEN_TIMEOUT_S = 5
READ_TIMEOUT_S = 2
SDK_TIMEOUT_S = 2
STOP_TIMEOUT_S = OPEN_TIMEOUT_S + READ_TIMEOUT_S + 3 * SDK_TIMEOUT_S
RETIRED_TIMEOUT_S = 15
# After a failure the next try waits RETRY_MIN_S, doubling with each failure in a row up to RETRY_MAX_S:
# every retry costs a `streamon` and a `streamoff` on the command link the flight depends on.
RETRY_MIN_S, RETRY_MAX_S = READ_TIMEOUT_S, 30
FRAME_INTERVAL_S = 1 / 8
LOGGER = logging.getLogger(__name__)


class CameraUnavailable(RuntimeError):
    pass


def _jpeg(image) -> bytes:
    with BytesIO() as output:
        image.save(output, format="JPEG", quality=75)
        return output.getvalue()


class TelloCamera:
    def __init__(self, send, video_address):
        self._send = send
        self._video_address = video_address
        self._lock = threading.Condition()
        self._worker: threading.Thread | None = None
        self._closed = False
        self._viewers: dict[str, float] = {}
        self._retired: dict[str, float] = {}
        self._failed_at = float("-inf")
        self._failures = 0                    # in a row; a decoded frame resets it
        self._failure = "Drone camera unavailable."
        self._frame_at = float("-inf")
        self._frame: bytes | None = None
        self._full: bytes | None = None       # the same picture in the video's own size
        self._full_wanted = float("-inf")     # when that was last asked for

    def frame(self, viewer: str = "live", full: bool = False) -> bytes | None:
        """Request the latest JPEG and keep the shared decoder running while it is viewed. `full`: in the
        video's own size, 960 by 720, for the vision model."""
        with self._lock:
            now = time.monotonic()
            if self._closed:
                raise CameraUnavailable("The drone camera is closed.")
            self._expire_viewers(now)
            if viewer in self._retired:
                raise CameraUnavailable("This camera preview has ended.")
            if now - self._failed_at < self._retry_after_s():
                raise CameraUnavailable(self._failure)
            self._viewers[viewer] = now
            if self._worker is None:
                self._start_worker()
            if full:
                self._full_wanted = now
            self._lock.notify_all()
            return (self._full if full else self._frame) if now - self._frame_at < READ_TIMEOUT_S else None

    def _retry_after_s(self) -> float:
        """How long after the latest failure the next try waits (see RETRY_MIN_S)."""
        if not self._failures:
            return 0.0
        return min(RETRY_MAX_S, RETRY_MIN_S * 2 ** (self._failures - 1))

    def _expire_viewers(self, now: float):
        self._viewers = {viewer: seen for viewer, seen in self._viewers.items() if now - seen < IDLE_TIMEOUT_S}
        self._retired = {viewer: ended for viewer, ended in self._retired.items() if now - ended < RETIRED_TIMEOUT_S}

    def _start_worker(self):
        self._worker = threading.Thread(target=self._capture, name="tello-camera", daemon=True)
        self._worker.start()

    def _wanted(self) -> bool:
        with self._lock:
            self._expire_viewers(time.monotonic())
            return not self._closed and bool(self._viewers)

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
                    full = _jpeg(image) if now - self._full_wanted < IDLE_TIMEOUT_S else None
                    image.thumbnail((640, 480))
                    jpeg = _jpeg(image)
                    with self._lock:
                        self._frame, self._full = jpeg, full
                        self._frame_at = last_frame = now
                        self._failures = 0
                if self._wanted():
                    raise CameraUnavailable("The aircraft video stream ended.")
        except Exception as exc:
            if self._wanted():
                LOGGER.warning("Tello camera unavailable: %s", exc)
                with self._lock:
                    if isinstance(exc, CameraUnavailable):
                        self._failure = str(exc)
                    elif getattr(exc, "errno", None) == errno.EADDRINUSE:
                        self._failure = "UDP 11111 is already in use by another video receiver."
                    else:
                        self._failure = "Could not read the camera stream. Check the aircraft's Wi-Fi and UDP 11111."
                    self._failed_at = time.monotonic()
                    self._failures += 1
        finally:
            with self._lock:
                self._frame = self._full = None
            try:
                if requested and self._send("streamoff", timeout=SDK_TIMEOUT_S).strip().lower() != "ok":
                    LOGGER.warning("The aircraft did not acknowledge streamoff.")
            except Exception as exc:
                LOGGER.debug("Tello streamoff failed: %s", exc)
            finally:
                with self._lock:
                    self._worker = None
                    now = time.monotonic()
                    self._expire_viewers(now)
                    if not self._closed and self._viewers and now - self._failed_at >= self._retry_after_s():
                        self._start_worker()
                    self._lock.notify_all()

    def stop(self, viewer: str) -> bool:
        """Remove one preview and wait for video and SDK cleanup if it was the last viewer."""
        with self._lock:
            now = time.monotonic()
            self._expire_viewers(now)
            self._viewers.pop(viewer, None)
            self._retired[viewer] = now
            return self._lock.wait_for(lambda: self._worker is None or bool(self._viewers), timeout=STOP_TIMEOUT_S)

    def close(self):
        with self._lock:
            self._closed = True
            worker = self._worker
        if worker:
            worker.join(timeout=STOP_TIMEOUT_S)
