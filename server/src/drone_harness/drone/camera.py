"""Decode one Tello video feed for the local web UI.

The drone sends one camera at a time: `downvision 1` picks the bottom one, `downvision 0` the front.
The bottom one is offered while mission pads are on. Every viewer sees the same camera, the one
chosen last (`choose`), and the shape of a frame, not the drone's reply, tells which one it is from.
"""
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
# How long the camera asked for gets to send its first picture before the stream is started again. The
# bottom one's first keyframe came up to 66 frames (about 4 s) into its stream in most hand tests, and
# nothing decodes before it (December 22, 2026).
PICTURE_WAIT_S = 6
SWITCH_GAP_S = 1  # at most one switch in this time: of quick clicks only the last choice is sent
YIELD_S = 0.05    # between two camera commands in a row, so a waiting flight command goes first
NOT_SWITCHED = {True: "The drone did not switch to its bottom camera.",
                False: "The drone did not switch to its front camera."}
LOGGER = logging.getLogger(__name__)


class CameraUnavailable(RuntimeError):
    pass


def _is_bottom(frame) -> bool:
    """The bottom camera's frames come 320x720, taller than wide; the front camera's never do."""
    return frame.height > frame.width


def _frames(video):
    """The stream's decoded frames, and the error for each packet that could not be decoded."""
    from av.error import InvalidDataError

    for packet in video.demux(video=0):
        try:
            yield from packet.decode()
        except InvalidDataError as exc:
            yield exc


class TelloCamera:
    """`send(command, timeout=...)` returns the drone's reply. With `wait=False`, used to switch while
    streaming, it returns None instead of waiting while the flight uses the command link."""

    def __init__(self, send, video_address):
        self._send = send
        self._video_address = video_address
        self._offered = False                 # the bottom camera may be chosen
        self._bottom = False                  # it is chosen; the frame and failures below are the chosen one's
        self._on_bottom = False               # the drone may be on it (used by the worker only)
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

    @property
    def name(self) -> str:
        """The camera shown now: "front" or "bottom"."""
        return "bottom" if self._bottom else "front"

    def offer_bottom(self, offered: bool):
        """With mission pads on, show the bottom camera and let it be chosen; with them off, the front."""
        with self._lock:
            if offered != self._offered:
                self._offered = offered
                self._show(offered)

    def choose(self, name: str):
        """Show "front" or "bottom" to every viewer. Returns at once; the worker asks the drone."""
        if name not in ("front", "bottom"):
            raise CameraUnavailable("Choose the front or the bottom camera.")
        with self._lock:
            if name == "bottom" and not self._offered:
                raise CameraUnavailable("Turn on mission pads to see the bottom camera.")
            self._show(name == "bottom")

    def _show(self, bottom: bool):
        if bottom != self._bottom:  # nothing kept from the other camera counts any more
            self._bottom, self._frame, self._failures = bottom, None, 0

    def shot(self, viewer: str = "live") -> tuple[str, bytes | None]:
        """The latest JPEG (see `frame`) with the name of the camera it is from."""
        with self._lock:
            return self.name, self.frame(viewer)

    def frame(self, viewer: str = "live") -> bytes | None:
        """Request the latest JPEG and keep the shared decoder running while it is viewed."""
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
            self._lock.notify_all()
            return self._frame if now - self._frame_at < READ_TIMEOUT_S else None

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

    def _switch(self, bottom: bool, **options) -> bool:
        """Ask the drone for one camera. False if the flight was using the command link, so nothing was
        sent. A lost reply is not an error: the frames show whether the drone switched."""
        was, self._on_bottom = self._on_bottom, True  # maybe, until it says or shows otherwise
        reply = self._send(f"downvision {int(bottom)}", timeout=SDK_TIMEOUT_S, **options)
        if reply is None:
            self._on_bottom = was
            return False
        reply = reply.strip().lower()
        if reply == "ok":
            self._on_bottom = bottom
        elif reply.startswith(("error", "unknown command")):  # refused: it stays as it was
            self._on_bottom = was
            raise CameraUnavailable(NOT_SWITCHED[bottom])
        return True

    def _capture(self):
        requested = False
        bottom = self._bottom
        try:
            import av

            if not self._wanted():
                return
            if bottom or self._on_bottom:
                self._switch(bottom)
                time.sleep(YIELD_S)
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
                last_frame = switched_at = float("-inf")
                front_only = not bottom       # so far: then a packet that does not decode ends the stream
                waiting_since = time.monotonic()
                for frame in _frames(video):
                    if not self._wanted():
                        return
                    now = time.monotonic()
                    wanted = self._bottom
                    if wanted != bottom:  # another camera was chosen: one command, and the stream goes on
                        if now - switched_at >= SWITCH_GAP_S and self._switch(wanted, wait=False):
                            bottom, front_only = wanted, False
                            switched_at = time.monotonic()
                        waiting_since = time.monotonic()
                        continue
                    broken = isinstance(frame, Exception)
                    if broken and front_only:
                        raise frame
                    if broken or _is_bottom(frame) != bottom:  # the other camera's picture is never shown
                        if now - waiting_since >= PICTURE_WAIT_S:
                            self._on_bottom = True  # maybe: another program may have left it there
                            raise CameraUnavailable("The bottom camera sent no picture." if broken and bottom
                                                    else NOT_SWITCHED[bottom])
                        continue
                    waiting_since = now
                    self._on_bottom = bottom
                    if now - last_frame < FRAME_INTERVAL_S:
                        continue
                    image = frame.to_image()
                    if bottom:  # only the top 320x240 is the picture; the rest is garbage
                        image = image.crop((0, 0, image.width, image.width * 3 // 4))
                    image.thumbnail((640, 480))
                    with BytesIO() as output:
                        image.save(output, format="JPEG", quality=75)
                        jpeg = output.getvalue()
                    with self._lock:
                        if self._bottom != bottom:
                            continue
                        self._frame = jpeg
                        self._frame_at = last_frame = now
                        self._failures = 0
                if self._wanted():
                    raise CameraUnavailable("The aircraft video stream ended.")
        except Exception as exc:
            with self._lock:
                if self._wanted() and self._bottom == bottom:  # else the other camera is tried at once
                    LOGGER.warning("Tello camera unavailable: %s", exc)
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
                self._frame = None
            try:
                if requested and self._send("streamoff", timeout=SDK_TIMEOUT_S).strip().lower() != "ok":
                    LOGGER.warning("The aircraft did not acknowledge streamoff.")
            except Exception as exc:
                LOGGER.debug("Tello streamoff failed: %s", exc)
            try:
                if self._on_bottom:
                    time.sleep(YIELD_S)
                    self._switch(False)
                    time.sleep(YIELD_S)
            except Exception as exc:
                LOGGER.warning("Tello front camera not restored: %s", exc)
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
