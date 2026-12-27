"""The simulated drone's camera: what `Eyes` and the web page ask of the TT's (`drone/camera.py`), drawn from the room.

A picture shows where the drone really is, not where the server thinks it is. Unlike the TT's video it is never late,
never lost, and has no blur or noise, so finding things here is easier than with the real drone.
"""
from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
import logging
import threading
import time

from drone_harness.drone.camera import IDLE_TIMEOUT_S, CameraUnavailable
from drone_harness.simroom import NAME

START_S = 20.0           # as long as drawing the first picture may take
LIVE_S = 1 / 15          # a new picture for the page this often
LOOK_S = 1 / 8           # and for the vision model, as often as from the TT
LOGGER = logging.getLogger(__name__)


def _renderer():
    from drone_harness.simroom.render import Renderer

    return Renderer()


class RoomCamera:
    """Draws only while someone looks. Raises when the room cannot be drawn on this computer."""

    room = NAME

    def __init__(self, truth: Callable[[], dict], renderer=_renderer):
        self._truth, self._make = truth, renderer
        self._cond = threading.Condition()
        self._closed = False
        self._problem: Exception | None = None
        self._ready = False
        self._asked = {False: float("-inf"), True: float("-inf")}  # when a picture was last wanted: the page's, the model's
        self._pictures: dict[bool, bytes | None] = {False: None, True: None}
        self._thread = threading.Thread(target=self._draw, name="room-camera", daemon=True)
        self._thread.start()
        with self._cond:
            done = self._cond.wait_for(lambda: self._ready or self._problem is not None, START_S)
        if self._problem is not None or not done:
            self.close()
            raise self._problem or RuntimeError("it took too long")

    def frame(self, viewer: str = "live", full: bool = False) -> bytes | None:
        """The newest picture (JPEG, 960 by 720), or None while the first is drawn. `full`: at the pace of the TT's."""
        with self._cond:
            if self._closed:
                raise CameraUnavailable("The simulated camera is closed.")
            if self._problem is not None:
                raise CameraUnavailable(f"The room could not be drawn ({self._problem}).")
            self._asked[full] = time.monotonic()
            self._cond.notify_all()
            return self._pictures[full]

    def stop(self, viewer: str) -> bool:
        return True  # it stops by itself, a moment after the last picture was asked for

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self._thread.join(timeout=5)

    def _wanted(self, full: bool) -> bool:
        return time.monotonic() - self._asked[full] < IDLE_TIMEOUT_S

    def _draw(self):
        renderer = None
        try:
            renderer = self._make()
            _jpeg(renderer.view(0, 0, 0, 0))
            with self._cond:
                self._ready = True
                self._cond.notify_all()
            due = {False: 0.0, True: 0.0}
            while True:
                with self._cond:
                    while not self._closed and not (self._wanted(False) or self._wanted(True)):
                        self._pictures = {False: None, True: None}  # never show an old one
                        self._cond.wait()
                    if self._closed:
                        return
                now = time.monotonic()
                wanted = [full for full in (False, True) if self._wanted(full) and now >= due[full]]
                if wanted:
                    at = self._truth()
                    jpeg = _jpeg(renderer.view(at["x"], at["y"], at["z"], at["yaw"]))
                    with self._cond:
                        for full in wanted:
                            self._pictures[full] = jpeg
                            due[full] = now + (LOOK_S if full else LIVE_S)
                time.sleep(0.005)
        except Exception as exc:
            LOGGER.debug("The room is not drawn: %s", exc)
            with self._cond:
                self._problem = exc
                self._cond.notify_all()
        finally:
            if renderer is not None:
                renderer.close()


def _jpeg(image) -> bytes:
    with BytesIO() as output:
        image.save(output, format="JPEG", quality=88)
        return output.getvalue()
