"""YOLO26, the model that sees. It needs the `vision` extra (Ultralytics, which brings PyTorch)."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import threading

from drone_harness.paths import ROOT

from .eyes import CLOSE_SEEN, FAINT, Sight

# Medium: the largest that is still far faster than the drone's 8 pictures a second on a small graphics card.
MODEL = os.getenv("DRONE_HARNESS_YOLO", "yolo26m.pt")
# In the video's own width. Of 40 simulated views of a small bottle and a backpack, it saw the thing in 100% this
# way (best of 3 pictures) and in 95% at half the size, and twice the time (44 ms) still keeps up with the video.
WIDTH = 960
# Near by, a smaller picture is better: of 24 simulated views of a bottle 1 m away it saw 20 this way and 10 at 960.
# Further off, each size misses some things that the other sees, so a search takes them in turn.
CLOSE_WIDTH = 640
FOLDER = ROOT / "runtime" / "vision"


def installed() -> bool:
    return importlib.util.find_spec("ultralytics") is not None


class Yolo:
    """Finds things in a picture. The first use loads the model (downloading it once, about 45 MB).
    It runs on the graphics card if there is one, unless a `device` is named ("cpu")."""

    def __init__(self, model: str = MODEL, device: str | None = None):
        self._name, self._device = model, device
        self._model = None
        self._lock = threading.Lock()
        self._wide = True     # the size of the last picture
        self._saw = False     # what is flown to, in the last picture

    def load(self):
        with self._lock:
            if self._model is None:
                from PIL import Image
                from ultralytics import YOLO

                path = Path(self._name)
                if not path.is_absolute():
                    FOLDER.mkdir(parents=True, exist_ok=True)
                    path = FOLDER / path
                model = YOLO(str(path))
                # The first picture takes seconds on a graphics card: not one that a flight waits for.
                for width in (CLOSE_WIDTH, WIDTH):
                    model.predict(Image.new("RGB", (960, 720)), imgsz=width, verbose=False, device=self._device)
                self._model = model

    def __call__(self, picture, close: tuple[str, ...] = ()) -> list[Sight]:
        """`close`: the names of the thing that is flown to. The size that shows it is kept until it does not."""
        self.load()
        with self._lock:
            self._wide = self._wide if close and self._saw else not self._wide
            result = self._model.predict(picture, conf=CLOSE_SEEN if close else FAINT,
                                         imgsz=WIDTH if self._wide else CLOSE_WIDTH, verbose=False,
                                         device=self._device)[0]
            self._saw = any(result.names[int(box.cls)] in close for box in result.boxes)
        return [Sight(result.names[int(box.cls)], float(box.conf), tuple(float(v) for v in box.xyxyn[0]))
                for box in result.boxes]
