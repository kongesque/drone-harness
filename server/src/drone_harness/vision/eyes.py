"""The watch `find` keeps on the drone's video.

While it is open, a thread asks the camera for pictures, so the video keeps coming (it can take seconds to start),
and while something is looked for, each new picture goes through the model. A look is judged on a picture taken
once the drone has stopped turning: the video arrives late, so one from before the turn's end shows another way.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from io import BytesIO
import logging
import math
import threading
import time

from drone_harness.drone.camera import CameraUnavailable

SEEN = 0.4               # a sight at least this sure is worth a second look
SURE = 0.5               # and that look has to be this sure
CLOSE_SEEN = 0.15        # on the way to a thing found, for that thing only: it is known what is there, and about where
# How wide the TT's video sees, in degrees. From published calibrations of the Tello's camera (a focal length of
# about 920 pixels at 960 wide), not measured on ours. An error only makes the turn towards a thing a little off,
# and the next look corrects that.
VIEW_DEG = 55.0
SETTLE_S = 0.5           # pictures sooner than this after the drone stopped may still show the turn
STILL = 6.0              # two pictures in a row that differ less than this (of 255, on average) show no turn
LOOK_S = 2.0             # without two such pictures by now, the newest is taken
PICTURES = 3             # in a look, unless the first is clear: a small thing is missed in some of them
FRESH_S = 2.0            # a newest picture older than this: no video now
LOST_S = 10.0            # no new picture for this long in a look: the video is gone. The camera had time to restart it
READY_S = 15.0           # as long as the video and the model may take to start
POLL_S = 0.02
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sight:
    """Something in a picture. `box` is left, top, right, bottom, each from 0 to 1."""
    name: str
    confidence: float
    box: tuple[float, float, float, float]

    @property
    def bearing(self) -> float:
        """How far its middle is to the right of where the drone faces, in degrees."""
        across = self.box[0] + self.box[2] - 1  # -1 at the left edge, 1 at the right
        return math.degrees(math.atan(across * math.tan(math.radians(VIEW_DEG / 2))))


@dataclass(frozen=True)
class Look:
    """One picture and what is in it."""
    jpeg: bytes
    sights: list[Sight] = field(default_factory=list)
    at: float = 0.0

    def named(self, names: tuple[str, ...], least: float = SEEN) -> list[Sight]:
        """The sights with one of `names`: those with the first name before the others, and the surest first."""
        return sorted((s for s in self.sights if s.name in names and s.confidence >= least),
                      key=lambda s: (names.index(s.name), -s.confidence))


class Eyes:
    """`camera` gives the newest JPEG by `frame(viewer)`; `model` finds the Sights in a picture, and with
    `close=True` those near by, down to CLOSE_SEEN."""

    def __init__(self, camera, model):
        self._camera, self._model = camera, model
        self.judge = None                 # asked if what was found is what is wanted (judge.py); the session sets it
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None  # watches the video
        self._loader: threading.Thread | None = None
        self._open = False
        self._loaded = False
        self._hunting = False
        self._close: tuple[str, ...] = ()  # the names of what the drone flies up to, meanwhile
        self._problem = ""                # why no picture comes; the next picture clears it
        self._broken = ""                 # what waiting does not mend: the model, or the watch itself
        self._frame_at = -math.inf        # when the newest picture came
        self._look: Look | None = None    # the newest picture that went through the model
        self._still = False               # it shows the same view as the one before it

    # ---- the watch ---------------------------------------------------------------------------------
    def prepare(self):
        """Load the model, without waiting for it, if it is not there yet."""
        with self._cond:
            if not self._loaded and self._loader is None:
                self._broken = ""
                self._loader = threading.Thread(target=self._load, name="vision-model", daemon=True)
                self._loader.start()

    def open(self):
        """Start the video and load the model, without waiting for either."""
        self.prepare()
        with self._cond:
            self._open = True
            if self._thread is None:
                self._problem = ""
                if self._loaded:
                    self._broken = ""
                self._thread = threading.Thread(target=self._watch, name="drone-eyes", daemon=True)
                self._thread.start()

    def close(self):
        """Stop watching. The camera ends its video a few seconds after its last viewer is gone."""
        with self._cond:
            self._open = False
            self._cond.notify_all()

    def wait_ready(self, cancel: threading.Event, timeout: float = READY_S) -> str | None:
        """Wait for the model and a first picture. None once both are there, or why they are not."""
        end = time.monotonic() + timeout
        with self._cond:
            while not (self._loaded and self._fresh()):
                if cancel.is_set():
                    return "stopped by the operator"
                if self._broken or time.monotonic() >= end:
                    return (self._broken or self._problem or "no picture came").rstrip(".")
                self._cond.wait(0.05)
        return None

    def _fresh(self) -> bool:
        return time.monotonic() - self._frame_at < FRESH_S

    def _watch(self):
        broke = False
        try:
            last = small = None
            while True:
                with self._cond:
                    if not self._open:
                        return
                try:
                    jpeg = self._camera.frame("find", full=True)
                except CameraUnavailable as exc:
                    jpeg, self._problem = None, str(exc)
                if jpeg is None or jpeg is last:
                    time.sleep(POLL_S)
                    continue
                last, at = jpeg, time.monotonic()
                with self._cond:
                    self._frame_at, self._problem = at, ""
                    hunting = self._hunting and self._loaded
                    self._cond.notify_all()
                if hunting:
                    small = self._see(jpeg, at, small)
        except Exception as exc:  # a broken picture or model ends the search, not the flight server
            LOGGER.warning("The camera watch stopped: %s", exc)
            broke, self._broken = True, f"the pictures could not be read ({exc})"
        finally:
            with self._cond:
                self._thread = None
                self._look = None
                self._frame_at = -math.inf
                again = self._open and not broke
                self._cond.notify_all()
            if again:  # opened again while this one was ending
                self.open()

    def _load(self):
        try:
            load = getattr(self._model, "load", None)
            if load is not None:
                load()
        except Exception as exc:
            LOGGER.warning("The vision model did not load: %s", exc)
            with self._cond:
                self._loader, self._broken = None, f"the vision model did not load ({exc})"
                self._cond.notify_all()
            return
        with self._cond:
            self._loader, self._loaded = None, True
            self._cond.notify_all()

    def _see(self, jpeg: bytes, at: float, before):
        """Put one picture through the model. Returns it small and grey, to compare the next one with."""
        import numpy as np
        from PIL import Image

        with Image.open(BytesIO(jpeg)) as opened:
            picture = opened.convert("RGB")
        small = np.asarray(picture.convert("L").resize((64, 48)), dtype=np.float32)
        still = before is not None and float(np.abs(small - before).mean()) < STILL
        close = self._close
        look = Look(jpeg, [s for s in self._model(picture, close=True) if s.name in close or s.confidence >= SEEN]
                    if close else self._model(picture), at)
        with self._cond:
            self._look, self._still = look, still
            self._cond.notify_all()
        return small

    # ---- looking -----------------------------------------------------------------------------------
    @contextmanager
    def hunting(self, close: tuple[str, ...] = ()):
        """Put every picture through the model meanwhile. `close`: the names of a thing that is known to be ahead,
        which is then seen near by and in poor pictures too."""
        with self._cond:
            self._hunting, self._look, self._close = True, None, close
        try:
            yield self
        finally:
            with self._cond:
                self._hunting, self._look, self._close = False, None, ()

    def looks(self, cancel: threading.Event) -> Iterator[Look]:
        """The pictures from here on, for a drone that has just stopped. Ends if the video is gone or the operator
        stopped the flight."""
        asked, last = time.monotonic(), None
        while (last := self._next(cancel, asked, last)) is not None:
            yield last

    def _next(self, cancel: threading.Event, asked: float, last: Look | None) -> Look | None:
        with self._cond:
            while not cancel.is_set():
                now, look = time.monotonic(), self._look
                if look is not None and look is not last and (last is not None or look.at >= asked + SETTLE_S and (
                        self._still or now >= asked + LOOK_S)):
                    return look
                if now >= asked + LOST_S or self._thread is None:
                    return None
                self._cond.wait(0.05)
        return None

    def look(self, cancel: threading.Event, rank: Callable[[Look], float], enough: float) -> Look | None:
        """What the camera sees from here, for a drone that has just stopped: of a few pictures the one `rank`
        puts highest, or the first that ranks `enough`. None if the video is gone or the operator stopped the
        flight."""
        best = None
        for taken, look in enumerate(self.looks(cancel), start=1):
            best = look if best is None else max(best, look, key=rank)
            if taken == PICTURES or rank(best) >= enough:
                break
        return None if cancel.is_set() else best

    def trouble(self) -> str:
        """Why a look got no picture."""
        with self._cond:
            return self._broken or "the camera sends no new pictures"

    def showing(self) -> Look | None:
        """The newest picture with its boxes while something is looked for, for the live view."""
        with self._cond:
            look = self._look
            return look if self._hunting and look is not None and time.monotonic() - look.at < 1 else None
