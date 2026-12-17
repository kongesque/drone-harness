"""The flight limits the web UI may change (Settings, Safety), and the file that keeps them.

Values travel in the UI contract's units. The ranges bound only the web UI; the command line can
still set any flight area with --max-height and --max-radius.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .dsl import Envelope

# UI field: (Envelope field, UI units per Envelope unit, lowest, highest). The largest flight area
# here is the largest this project flies (the full baseline suite).
FIELDS = {
    "maxAltitudeCm": ("max_height_m", 100, 100, 650),
    "maxRadiusCm": ("max_radius_m", 100, 100, 1000),
    "minBatteryPct": ("min_battery_pct", 1, 10, 90),
}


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
    if not changes:
        raise ValueError("Name a limit to change.")
    return changes


def ui_limits(envelope: Envelope) -> dict:
    return {key: round(getattr(envelope, name) * scale) for key, (name, scale, _, _) in FIELDS.items()}


def save_limits(path: Path, envelope: Envelope):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ui_limits(envelope)) + "\n")


def load_limits(path: Path) -> dict:
    """The saved Envelope fields; none if nothing was saved. ValueError if the file cannot be used."""
    try:
        saved = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from exc
    if not isinstance(saved, dict):
        raise ValueError(f"{path} does not hold limits.")
    return parse_limits(saved)
