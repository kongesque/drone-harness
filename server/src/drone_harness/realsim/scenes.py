"""Scenes: the room and the conditions a simulated flight happens in, for rehearsing a demo.

A scene is a small JSON file (`realsim/scenes/<name>.json`, or any path) with the knobs below. Every knob is
optional; what a scene leaves out stays as the profile measured it (all real flights pooled). `fly`, `check`
and `serve` take `--scene NAME|PATH`.

Which knobs rest on data, and which are assumptions, is said for each one here and in
docs/real-tt-simulator.md. Day names ("20261221", "20261222", "20261225") pick that day's measured rate.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import json
from pathlib import Path

SCENES_DIR = Path(__file__).with_name("scenes")


@dataclass
class Scene:
    name: str = "measured"
    about: str = ""
    # The plan and settings, as an operator would fly them. `plan` is a DSL plan; `fly --scene` flies it when
    # no --plan or --stage is given.
    plan: str | None = None
    speed_cm_s: int | None = None          # Settings' move speed (30 on December 22 and 25)
    battery: float | None = None           # charge at power-on, percent
    # Mission pads on the floor. `pad_gap_m` is the gap between neighbouring pads' edges as laid (Settings
    # takes the same number; the server adds the pad's 19.5 cm). `settings_pad_gap_m` is what Settings says,
    # if it differs from the floor: a pad mat laid at another gap than Settings knows.
    pads: bool | None = None
    pad_gap_m: float | None = None
    settings_pad_gap_m: float | None = None
    pads_turned: dict = field(default_factory=dict)   # pad: degrees it lies turned from the others
    pads_missing: list = field(default_factory=list)  # pads not on the floor
    # How often the TT stops sending new pad readings over a pad (pad stalls): "measured" (all days), a day
    # name, or a number times the measured rate. `video` is a stand-in, not a measurement: the logs do not
    # record when live video was on. True uses the worst measured day (December 25), False the best
    # (December 21). My notes suspect video; that is not proven.
    pad_stalls: str | float = "measured"
    video: bool | None = None
    # Lost commands and replies, and gaps in the state packets: "measured", a day name, or a number times
    # the measured rates (the same as --failures).
    link: str | float = "measured"
    # Raised surfaces under the flight path: boxes {x, y, w, d, h} in metres, x forward and y right of the
    # takeoff point, (x, y) the box's centre. The ToF reads the distance to the box; the TT keeps its height
    # by its barometer, so `h` does not change (two flights over a 0.4 m step on December 21, 2026).
    floor: list = field(default_factory=list)
    # A tired battery: the TT refuses flight commands with "error Low voltage land" and lands below this
    # charge. One real case: December 21, 2026, at 58% after 2.5 minutes of flying (temph 72 °C). The SDK's
    # own limit for a fresh battery is about 10%.
    low_voltage_pct: float | None = None
    # What the front camera sees (room.py): {"panorama": a file, "things": [{"image", "x", "y", "tall"}]}, files in
    # `realsim/room/` or by path, x and y in metres as for `floor`. Without one the drone sends no video.
    room: dict | None = None

    def describe(self) -> str:
        parts = [f"scene {self.name!r}"]
        if self.pads is not None:
            parts.append("pads on" if self.pads else "pads off")
        if self.pad_gap_m is not None:
            parts.append(f"pad gap {self.pad_gap_m:g} m")
        if self.settings_pad_gap_m is not None:
            parts.append(f"Settings gap {self.settings_pad_gap_m:g} m")
        if self.video is not None:
            parts.append("video on" if self.video else "video off")
        if self.pad_stalls != "measured":
            parts.append(f"pad stalls {self.pad_stalls}")
        if self.link != "measured":
            parts.append(f"link {self.link}")
        if self.battery is not None:
            parts.append(f"battery {self.battery:g}%")
        if self.floor:
            parts.append(f"{len(self.floor)} raised surface(s)")
        if self.room is not None:
            parts.append(f"a camera view with {len(self.room.get('things', []))} things")
        if self.low_voltage_pct is not None:
            parts.append(f"low voltage below {self.low_voltage_pct:g}%")
        return ", ".join(parts)


def scene_names() -> list[str]:
    return sorted(p.stem for p in SCENES_DIR.glob("*.json"))


def load_scene(name_or_path: str | None) -> Scene:
    """A preset by name (realsim/scenes/), or a JSON file. None gives the measured defaults."""
    if not name_or_path:
        return Scene()
    path = Path(name_or_path)
    if not path.exists():
        path = SCENES_DIR / f"{name_or_path}.json"
    if not path.exists():
        raise ValueError(f"No scene {name_or_path!r}: give a file or one of {', '.join(scene_names())}")
    data = json.loads(path.read_text(encoding="utf-8"))
    known = {f.name for f in fields(Scene)}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"Scene {path.name}: unknown knob(s) {', '.join(sorted(unknown))}")
    data.setdefault("name", path.stem)
    data["pads_turned"] = {int(k): float(v) for k, v in (data.get("pads_turned") or {}).items()}
    return Scene(**data)


def rate_scale(choice: str | float, by_day: dict[str, float], pooled: float) -> float:
    """A multiplier on a pooled rate: 1 for "measured", the day's rate over the pooled one for a day name,
    or the number itself."""
    if isinstance(choice, (int, float)):
        return max(0.0, float(choice))
    if choice in ("", "measured", None):
        return 1.0
    if choice in by_day:
        return by_day[choice] / pooled if pooled else 1.0
    raise ValueError(f"Unknown rate choice {choice!r}: 'measured', a number, or one of {', '.join(sorted(by_day))}")
