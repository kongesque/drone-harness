"""What the simulated TT's front camera sees, sent as the TT sends it: H.264 over UDP.

A room is a 360° photo with cut-out photos of things standing in it. The view follows the simulated drone's true
heading, place and height, so a turn that stops 3° short shows a picture that is 3° off, and the vision model has
to recognise the thing: nothing tells it the answer. The server decodes the video as it does the drone's.

Assumptions, none of them measured on our TT: the camera's focal length and size (published Tello calibrations),
that it looks TILT_DEG down, and that a picture arrives DELAY_S late. That the video sometimes takes about 4 s to
start was seen in three of six recordings (docs/hardware-context.md). The room is a round one, PHOTO_M and WALL_M
guessed, so the floor lies right under the things but the furniture is painted on it. There is no blur, no noise and no lost video packet, so a real picture is
harder than these.
"""
from __future__ import annotations

from collections import deque
import logging
import math
from pathlib import Path
import random
import socket
import threading
import time

ROOM_DIR = Path(__file__).with_name("room")
WIDTH, HEIGHT = 960, 720
FOCAL = 920.0            # pixels
TILT_DEG = 10.0
PHOTO_M = 1.4            # how high the room photo was taken
WALL_M, CEILING_M = 3.5, 2.6
GRID = 4                 # where the picture meets the room is worked out for one pixel in GRID by GRID
FPS = 20
DELAY_S = 0.25
SLOW_START_S = 4.0       # in half of the starts
PACKET = 1460            # bytes of video in a datagram, as the TT sends them
LOGGER = logging.getLogger(__name__)


def _file(name: str) -> Path:
    path = Path(name)
    return path if path.is_absolute() else ROOM_DIR / name


class Room:
    """Draws the camera's view from a pose."""

    def __init__(self, room: dict):
        import numpy as np
        from PIL import Image

        with Image.open(_file(room["panorama"])) as photo:
            self._photo = np.asarray(photo.convert("RGB"))
        self._turned = float(room.get("turned", 0.0))  # degrees to the right of the photo's middle that is ahead
        self._things = []
        for thing in room.get("things", []):
            with Image.open(_file(thing["image"])) as cut:
                self._things.append((float(thing["x"]), float(thing["y"]), float(thing["tall"]),
                                     float(thing.get("up", 0.0)), cut.convert("RGBA")))
        # The rays through every GRID-th pixel, level with the drone's nose, of level length 1: forward, right, down.
        across, down = np.meshgrid(np.arange(WIDTH // GRID) * GRID + GRID / 2 - WIDTH / 2,
                                   np.arange(HEIGHT // GRID) * GRID + GRID / 2 - HEIGHT / 2)
        tilt = math.radians(TILT_DEG)
        ahead = FOCAL * math.cos(tilt) - down * math.sin(tilt)
        level = np.hypot(ahead, across)
        self._ray = ahead / level, across / level, (FOCAL * math.sin(tilt) + down * math.cos(tilt)) / level

    def _photo_at(self, x: float, y: float, z: float, yaw: float):
        """The column and row of the photo that each pixel shows: where its ray meets the floor, the ceiling or
        the wall, as seen from where the photo was taken."""
        import numpy as np
        from PIL import Image

        ahead, across, down = self._ray
        north, east = ahead * math.cos(yaw) - across * math.sin(yaw), ahead * math.sin(yaw) + across * math.cos(yaw)
        along = x * north + y * east
        far = np.sqrt(np.maximum(along ** 2 + WALL_M ** 2 - x * x - y * y, 0.01)) - along  # to the wall
        with np.errstate(divide="ignore"):
            far = np.minimum(far, np.where(down > 0, z / down, (z - CEILING_M) / down))    # or floor or ceiling
        px, py, below = x + far * north, y + far * east, PHOTO_M - z + far * down
        rows, columns = self._photo.shape[:2]
        # Angles from where the drone faces, so that no picture has the seam at 180° in it.
        turn = np.arctan2(py * math.cos(yaw) - px * math.sin(yaw), px * math.cos(yaw) + py * math.sin(yaw))
        column = turn / (2 * math.pi) * columns
        row = (np.arctan2(below, np.hypot(px, py)) / math.pi + 0.5) * rows
        return [np.asarray(Image.fromarray(a.astype(np.float32)).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR))
                for a in (column, row)]

    def view(self, x: float, y: float, z: float, yaw_deg: float):
        """The picture (PIL) from x forward and y right of the power-on point, z up, in metres."""
        from PIL import Image

        rows, columns = self._photo.shape[:2]
        yaw = math.radians(yaw_deg)
        column, row = self._photo_at(x, y, z, yaw)
        column = (column + (0.5 + (yaw_deg + self._turned) / 360) * columns).astype(int) % columns
        picture = Image.fromarray(self._photo[row.astype(int).clip(0, rows - 1), column])
        placed = []
        for tx, ty, tall, up, cut in self._things:
            ahead = (tx - x) * math.cos(yaw) + (ty - y) * math.sin(yaw)
            right = (ty - y) * math.cos(yaw) - (tx - x) * math.sin(yaw)
            if ahead > 0.3:
                placed.append((ahead, right, up, tall, cut))
        for ahead, right, up, tall, cut in sorted(placed, key=lambda t: -t[0]):
            foot, top = self._pixel(ahead, right, z - up), self._pixel(ahead, right, z - up - tall)
            high = round(foot[1] - top[1])
            wide = round(high * cut.width / cut.height)
            if 2 <= high <= 4 * HEIGHT:
                small = cut.resize((max(1, wide), high), Image.Resampling.BILINEAR)
                picture.paste(small, (round(foot[0] - wide / 2), round(top[1])), small)
        return picture

    @staticmethod
    def _pixel(ahead: float, right: float, below: float) -> tuple[float, float]:
        tilt = math.radians(TILT_DEG)
        depth = ahead * math.cos(tilt) + below * math.sin(tilt)
        down = below * math.cos(tilt) - ahead * math.sin(tilt)
        return WIDTH / 2 + FOCAL * right / depth, HEIGHT / 2 + FOCAL * down / depth


class RoomVideo:
    """The video stream, from `streamon` to `streamoff`. `truth()` is where the drone really is."""

    def __init__(self, room: dict, truth, *, seed: int | None = None):
        self._room, self._truth = room, truth
        self._drawn: Room | None = None
        self._rng = random.Random(None if seed is None else f"{seed}-video")
        self._running: threading.Event | None = None
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:  # a port of its own: 11111 is the TT's
            free.bind(("127.0.0.1", 0))
            self._port = free.getsockname()[1]

    @property
    def address(self) -> str:
        return f"udp://@127.0.0.1:{self._port}"

    def start(self):
        if self._running is None:
            self._running = threading.Event()
            threading.Thread(target=self._send, args=(self._running,), name="room-video", daemon=True).start()

    def stop(self):
        running, self._running = self._running, None
        if running is not None:
            running.set()

    def _send(self, stopped: threading.Event):
        import av

        try:
            if self._drawn is None:
                self._drawn = Room(self._room)
            encoder = av.CodecContext.create("libx264", "w")
            encoder.width, encoder.height, encoder.pix_fmt = WIDTH, HEIGHT, "yuv420p"
            encoder.framerate, encoder.bit_rate, encoder.gop_size = FPS, 3_000_000, 16
            encoder.options = {"preset": "ultrafast", "tune": "zerolatency", "x264-params": "repeat-headers=1"}
            quiet_until = time.monotonic() + self._rng.choice((0.0, SLOW_START_S))
            late: deque = deque()
            due = time.monotonic()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
                while not stopped.is_set():
                    now, pose = time.monotonic(), self._truth()
                    late.append((now + DELAY_S, pose))
                    while len(late) > 1 and late[1][0] <= now:
                        late.popleft()
                    if late[0][0] <= now and now >= quiet_until:
                        shown = late[0][1]
                        eye = max(0.1, shown["z"])  # on the ground the camera is a hand's width up
                        frame = av.VideoFrame.from_image(self._drawn.view(shown["x"], shown["y"], eye, shown["yaw"]))
                        for packet in encoder.encode(frame):
                            data = bytes(packet)
                            for at in range(0, len(data), PACKET):
                                link.sendto(data[at:at + PACKET], ("127.0.0.1", self._port))
                    due = max(due + 1 / FPS, now)
                    stopped.wait(max(0.0, due - time.monotonic()))
        except Exception as exc:  # no video, as from a drone whose camera fails
            LOGGER.warning("The simulated video stopped: %s", exc)
