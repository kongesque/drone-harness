"""Reads `room.glb`, and turns a pose of the simulated drone into its camera's view.

The file is an ordinary glTF 2.0 file: metres, x to the right of the drone at takeoff, y up, z back, and the takeoff
point as its origin. The simulator counts x forward, y right, z up, and headings clockwise. `to_room` and `clip_matrix`
are the one place where the two meet on the server; the page's is `web/app/src/components/state/simPose.ts`, and
`views.json` holds poses and pixels that the tests of both must agree with.

What each material's `extras.mode` means is written in `scripts/demo-room/export.py`; `shade.glsl` draws it.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import json
import math
from pathlib import Path
import struct
from typing import TYPE_CHECKING

from drone_harness.realsim.room import FOCAL, HEIGHT, TILT_DEG, WIDTH  # the same camera as the fitted simulator's

if TYPE_CHECKING:
    import numpy as np

FILE = Path(__file__).with_name("room.glb")
SHADE = Path(__file__).with_name("shade.glsl")
EYE_M = 0.1             # on the ground the camera is a hand's width up
NEAR_M, FAR_M = 0.03, 30.0
_TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


@dataclass
class Part:
    """One mesh with one material. Images are indices into the scene's."""
    name: str
    mode: str                     # baked, lit or leaf
    points: np.ndarray            # metres, in the file's axes
    corners: np.ndarray           # three to a triangle
    uv: np.ndarray
    light_uv: np.ndarray | None   # lit
    light: np.ndarray | None      # leaf: the light in each point, 0 to 1
    most: float                   # what light 1 stands for
    paint: tuple[float, float, float]
    picture: int | None
    light_picture: int | None
    both_sides: bool
    holes: bool


class Scene:
    """The room as arrays. Needs numpy; the pictures need Pillow, when they are asked for."""

    def __init__(self, path: Path = FILE):
        import numpy as np

        data = path.read_bytes()
        magic, version, _ = struct.unpack_from("<4sII", data)
        if magic != b"glTF" or version != 2:
            raise ValueError(f"{path.name} is not a glTF 2.0 file")
        length = struct.unpack_from("<I", data, 12)[0]
        self._file = json.loads(data[20:20 + length])
        self._blob = memoryview(data)[28 + length:]
        about = self._file["scenes"][0]["extras"]
        self.room: dict = about["room"]          # its walls: west, east, south, north and how tall, in metres
        self.things: list[dict] = about["things"]  # what there is to find, in the simulator's axes
        self.shoulder: float = about["shoulder"]
        self.parts: list[Part] = []
        for node in self._file["nodes"]:
            scale, offset = np.float32(node["scale"]), np.float32(node["translation"])
            for primitive in self._file["meshes"][node["mesh"]]["primitives"]:
                self.parts.append(self._part(node["name"], primitive, scale, offset))

    def _part(self, name: str, primitive: dict, scale, offset) -> Part:
        at, material = primitive["attributes"], self._file["materials"][primitive["material"]]
        extras, surface = material["extras"], material["pbrMetallicRoughness"]
        return Part(
            name, extras["mode"], self._array(at["POSITION"]) * scale + offset, self._array(primitive["indices"]).astype("<u4").ravel(),
            self._array(at["TEXCOORD_0"]), self._array(at["TEXCOORD_1"]) if "TEXCOORD_1" in at else None,
            self._array(at["COLOR_0"])[:, :3] if "COLOR_0" in at else None, extras.get("light", 1.0),
            tuple(surface.get("baseColorFactor", (1, 1, 1))[:3]), self._image(surface.get("baseColorTexture")),
            self._image(material.get("occlusionTexture")), material.get("doubleSided", False), material.get("alphaMode") == "MASK")

    def _array(self, index: int):
        """An accessor's numbers; those the file keeps as whole numbers for -1 to 1 or 0 to 1 as fractions."""
        import numpy as np

        accessor = self._file["accessors"][index]
        view = self._file["bufferViews"][accessor["bufferView"]]
        kind, wide = np.dtype(_TYPES[accessor["componentType"]]), _WIDTHS[accessor["type"]]
        stride = view.get("byteStride", kind.itemsize * wide)
        raw = np.frombuffer(self._blob, np.uint8, accessor["count"] * stride, view.get("byteOffset", 0)).reshape(-1, stride)
        numbers = np.ascontiguousarray(raw[:, :kind.itemsize * wide]).view(kind)
        return (numbers / np.iinfo(kind).max).astype(np.float32) if accessor.get("normalized") else numbers

    def _image(self, texture: dict | None) -> int | None:
        return None if texture is None else self._file["textures"][texture["index"]]["extensions"]["EXT_texture_webp"]["source"]

    def image(self, index: int):
        """One of the pictures (PIL)."""
        from PIL import Image

        view = self._file["bufferViews"][self._file["images"][index]["bufferView"]]
        start = view.get("byteOffset", 0)
        return Image.open(BytesIO(self._blob[start:start + view["byteLength"]]))


def to_room(x: float, y: float, z: float) -> tuple[float, float, float]:
    """A place of the simulator (forward, right, up) in the file's axes."""
    return y, z, -x


def clip_matrix(x: float, y: float, z: float, yaw_deg: float):
    """From the file's axes to the picture of a drone at `x`, `y`, `z` with the heading `yaw_deg`."""
    import numpy as np

    yaw, tilt = math.radians(yaw_deg), math.radians(TILT_DEG)
    eye = np.array(to_room(x, y, max(EYE_M, z)))
    right = np.array(to_room(-math.sin(yaw), math.cos(yaw), 0))
    ahead = np.array(to_room(math.cos(yaw) * math.cos(tilt), math.sin(yaw) * math.cos(tilt), -math.sin(tilt)))
    turn = np.eye(4)
    turn[:3, :3] = right, np.cross(right, ahead), -ahead
    turn[:3, 3] = -turn[:3, :3] @ eye
    lens = np.array([[2 * FOCAL / WIDTH, 0, 0, 0], [0, 2 * FOCAL / HEIGHT, 0, 0],
                     [0, 0, (FAR_M + NEAR_M) / (NEAR_M - FAR_M), 2 * FAR_M * NEAR_M / (NEAR_M - FAR_M)], [0, 0, -1, 0]])
    return lens @ turn


def pixel(pose: tuple[float, float, float, float], place: tuple[float, float, float]) -> tuple[float, float] | None:
    """Where in the picture from `pose` (x, y, z, heading) a `place` of the simulator lies; None behind the camera."""
    cx, cy, _, w = clip_matrix(*pose) @ (*to_room(*place), 1)
    return None if w <= 0 else (WIDTH * (cx / w + 1) / 2, HEIGHT * (1 - cy / w) / 2)
