"""The flight limits the web UI may change (Settings, Safety; mission pads in General), and the file that keeps them.

Values travel in the UI contract's units. The ranges bound only the web UI; the command line can
still set any flight area with --max-height and --max-radius, and any speed with --speed.
"""
from __future__ import annotations

from dataclasses import replace
import json
import math
from pathlib import Path

from drone_harness.drone.pads import PAD_SIZE_M

from .dsl import Envelope

# UI field: (Envelope field, UI units per Envelope unit, lowest, highest). The largest flight area
# here is the largest this project flies (the full-length scenarios).
FIELDS = {
    "maxAltitudeCm": ("max_height_m", 100, 100, 650),
    "maxRadiusCm": ("max_radius_m", 100, 100, 1000),
    "minBatteryPct": ("min_battery_pct", 1, 10, 90),
    "speedCmS": ("speed_cm_s", 1, 10, 100),          # the SDK `speed` range
    "landBatteryPct": ("land_battery_pct", 1, 10, 50),
    "padGapCm": ("pad_gap_m", 100, 10, 280),         # from edge to edge, as a tape measures it
}
# UI field: Envelope field, for limits that are on or off.
SWITCHES = {"allowFlips": "allow_flips", "approvePlans": "approve_plans", "approveReplans": "approve_replans",
            "missionPads": "mission_pads"}


def check_limits(envelope: Envelope):
    """ValueError if the limits contradict each other."""
    if envelope.land_battery_pct >= envelope.min_battery_pct:
        raise ValueError(f"The landing battery ({envelope.land_battery_pct}%) must be below the takeoff "
                         f"minimum ({envelope.min_battery_pct}%).")


def parse_limits(values: dict) -> dict:
    """The Envelope fields for whichever UI fields `values` names. ValueError outside the ranges."""
    changes = {}
    for key, (name, scale, low, high) in FIELDS.items():
        value = values.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
        changes[name] = value / scale if scale != 1 else round(value)
    for key, name in SWITCHES.items():
        value = values.get(key)
        if value is None:
            continue
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false.")
        changes[name] = value
    if not changes:
        raise ValueError("Name a limit to change.")
    return changes


def ui_limits(envelope: Envelope) -> dict:
    limits = {key: round(getattr(envelope, name) * scale) for key, (name, scale, _, _) in FIELDS.items()}
    return {**limits, **{key: bool(getattr(envelope, name)) for key, name in SWITCHES.items()}}


def save_limits(path: Path, envelope: Envelope):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ui_limits(envelope)) + "\n", encoding="utf-8")


def load_limits(path: Path) -> dict:
    """The saved Envelope fields; none if nothing was saved. ValueError if the file cannot be used."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    if not isinstance(saved, dict):
        raise ValueError(f"{path} does not hold limits.")
    if "padSpacingCm" in saved and "padGapCm" not in saved:  # saved when this was from centre to centre
        side = saved["padSpacingCm"]
        saved["padGapCm"] = round(side - PAD_SIZE_M * 100) if isinstance(side, (int, float)) else side
    changes = parse_limits(saved)
    check_limits(replace(Envelope(), **changes))
    return changes
