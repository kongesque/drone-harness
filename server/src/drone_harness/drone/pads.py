"""Mission pads: the TT's downward camera measures where the drone is over a printed pad.

With detection on (`mon`, then `mdirection 0` for the downward camera alone), each state packet
carries the pad in view (`mid`: 1-8, or -1 with none in view and -2 with detection off), the drone's
position from the pad's centre (`x`, `y`, `z`, in cm) and its attitude on the pad (`mpry`: pitch, roll
and yaw in degrees).

Pad frame, from DJI's mission pad guide: x toward the small rocket, y to its left, z up. Our TT read
`mpry` yaw 0 with its nose toward the rocket and about ±180 facing away (December 21, 2026). Which
way that yaw counts is not documented, and nothing here guesses it (PAD_YAW_SIGN is None): a flight's
first reading must face the rockets, or directly away, within FACING_DEG, and from there the drone's
own yaw carries the heading through turns. Until the sign is known that heading is only good to
FACING_DEG, so the pads measure moves but no correction is flown. A reading LEARN_MIN_DEG or more
off the rockets, over a pad already seen lying the right way, shows which way the pad yaw counts;
it is kept for the session, and once known any heading will do (PadTracker).
`server/scripts/check-pad.py` shows it too, with the drone turned by hand over a pad.

The layout: pads 1-4 at the corners of a square whose side is the pad spacing (Settings), every
rocket pointing the same way. Pad 2 is one side from pad 1 toward the rockets, pad 3 to the right of
pad 2, and pad 4 to the right of pad 1, so a clockwise square from pad 1, nose toward the rockets,
passes over 2, 3 and 4 in turn:

    2 ── 3      ↑ the rockets point this way
    │    │
    1 ── 4

Readings of one pad need no layout; between two pads, both must be in it.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import statistics

PAD_YAW_SIGN: int | None = None  # +1: `mpry` yaw counts clockwise from the rocket, -1: the other way; unknown
PAD_IDS = range(1, 9)            # the TT's eight pad IDs
# Mat position of each pad's centre in units of the spacing: x toward the rockets, y to their left.
LAYOUT = {1: (0.0, 0.0), 2: (1.0, 0.0), 3: (1.0, -1.0), 4: (0.0, -1.0)}
PAD_HEADING_TOLERANCE_DEG = 20.0  # a pad heading this far from the one the drone's yaw predicts is not trusted
# With the sign unknown, the first reading's heading is taken as 0 (or 180), so it must be this close:
# 8° off turns a 1 m move's measure by 0.14 m, under the 0.2 m tolerance.
FACING_DEG = 8.0
LEARN_MIN_DEG = 30.0             # this far from 0 and 180, the pad yaw's sign is plain to see
NO_PAD = "no mission pad was in view"


def _wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def _mean_angle(values: list[float]) -> float:
    return math.degrees(math.atan2(sum(math.sin(math.radians(v)) for v in values),
                                   sum(math.cos(math.radians(v)) for v in values)))


@dataclass(frozen=True)
class PadFix:
    """Where the drone is over a mission pad, from one state packet or the median of several."""
    pad: int
    x: float               # metres from the pad's centre toward its rocket
    y: float               # metres to the rocket's left
    z: float               # metres above the pad
    pad_yaw: float         # `mpry` yaw as sent: 0 facing the rocket, counting one way or the other
    yaw: float             # the drone's own heading, degrees clockwise from the takeoff heading
    heading: float | None = None  # the heading the executor uses: anchored by PadTracker


def parse_fix(state: dict, yaw: float | None) -> PadFix | None:
    """The pad reading in one state packet, or None without a pad in view (or a readable one)."""
    pad = state.get("mid")
    if yaw is None or not isinstance(pad, int) or pad not in PAD_IDS:
        return None
    try:
        x, y, z = (int(state[key]) for key in ("x", "y", "z"))
        mpry = state["mpry"]
        angles = [float(v) for v in (mpry.split(",") if isinstance(mpry, str) else mpry)]
    except (KeyError, TypeError, ValueError):
        return None
    if z <= 0 or len(angles) != 3 or not all(math.isfinite(v) for v in angles):
        return None  # a pad is always below the downward camera; -100 and -200 mean none
    return PadFix(pad, x / 100, y / 100, z / 100, _wrap(angles[2]), yaw)


def combine(fixes: list[PadFix]) -> PadFix:
    """One fix from several readings of the same pad: the median position, the mean headings."""
    return PadFix(fixes[-1].pad, statistics.median(f.x for f in fixes), statistics.median(f.y for f in fixes),
                  statistics.median(f.z for f in fixes), _mean_angle([f.pad_yaw for f in fixes]),
                  _mean_angle([f.yaw for f in fixes]))


def _on_axis(heading: float) -> bool:
    """Facing the rockets, or directly away, within FACING_DEG."""
    return abs(heading) <= FACING_DEG or abs(heading) >= 180 - FACING_DEG


class PadTracker:
    """Anchors the drone's heading on the pads for one flight and checks every reading against it.

    The first reading of a flight gives the heading; after that, the drone's own yaw carries it
    through turns. While the pad yaw's sign is unknown, that first reading must face the rockets or
    directly away (FACING_DEG) and is taken as exactly that, so the heading is `doubtful`: good for
    measuring, not for corrections. A pad seen near that axis with the right pad yaw is known to lie
    the right way; a reading LEARN_MIN_DEG or more off the axis over such a pad shows the sign, which
    is kept (it is the firmware's) and makes the anchor exact. Off the axis, a pad not yet seen lying
    the right way cannot be told from a turned one while the sign is unknown: that reading is
    `skipped`. A reading whose pad yaw disagrees with the heading the yaw gives by more than
    PAD_HEADING_TOLERANCE_DEG (a pad turned from the others, or a misread) stops the pads counting
    for the rest of the flight: `problem` says why."""

    def __init__(self, sign: int | None = PAD_YAW_SIGN):
        self.sign = sign
        self.learned: str | None = None  # set once, when a flight shows the sign
        self.reset()

    def reset(self):
        """A new flight: the drone's yaw starts from a new reference."""
        self._anchor: tuple[float, float, float] | None = None  # (yaw, heading, pad yaw) at the first fix
        self._snapped = False             # the anchor heading was taken as 0 or 180: the sign was unknown
        self._aligned: set[int] = set()   # pads seen lying the right way this flight
        self.problem: str | None = None
        self.skipped: str | None = None   # why the latest reading alone was not used

    @property
    def doubtful(self) -> bool:
        """Whether this flight's headings are only good to FACING_DEG (the sign was unknown at takeoff)."""
        return self._snapped

    def anchor(self, fix: PadFix) -> PadFix | None:
        """`fix` with its heading on the pads; None if it cannot be trusted (`problem` or `skipped`)."""
        self.skipped = None
        if self.problem is not None:
            return None
        if self._anchor is None:
            if self.sign is not None:
                self._anchor = (fix.yaw, self.sign * fix.pad_yaw, fix.pad_yaw)
            elif _on_axis(fix.pad_yaw):
                self._anchor = (fix.yaw, 0.0 if abs(fix.pad_yaw) <= 90 else 180.0, fix.pad_yaw)
                self._snapped = True
            else:
                self.problem = (f"the drone faced {min(abs(fix.pad_yaw), 180 - abs(fix.pad_yaw)):.0f}° off the "
                                "line of the pads' rockets at its first pad reading; until a turn over a pad "
                                "shows which way the pad yaw counts, take off facing the rockets")
                return None
        yaw0, start, pad_yaw0 = self._anchor
        heading = _wrap(start + fix.yaw - yaw0)
        if self.sign is None and not _on_axis(heading):
            if fix.pad not in self._aligned:
                self.skipped = (f"pad {fix.pad} was read {abs(heading):.0f}° off its rocket before it was seen "
                                "lying the right way, and which way the pad yaw counts is not known yet")
                return None
            if LEARN_MIN_DEG <= abs(heading) <= 180 - LEARN_MIN_DEG:
                plus, minus = abs(_wrap(fix.pad_yaw - heading)), abs(_wrap(fix.pad_yaw + heading))
                if (plus <= PAD_HEADING_TOLERANCE_DEG) != (minus <= PAD_HEADING_TOLERANCE_DEG):
                    self.sign = 1 if plus <= PAD_HEADING_TOLERANCE_DEG else -1
                    self.learned = f"the pad yaw counts {'clockwise' if self.sign > 0 else 'counterclockwise'}"
                    if self._snapped:  # now the first reading gives the heading exactly
                        start = self.sign * pad_yaw0
                        self._anchor, self._snapped = (yaw0, start, pad_yaw0), False
                        heading = _wrap(start + fix.yaw - yaw0)
        signs = (self.sign,) if self.sign is not None else (1, -1)
        off = min(abs(_wrap(s * fix.pad_yaw - heading)) for s in signs)
        if off > PAD_HEADING_TOLERANCE_DEG:
            self.problem = (f"pad {fix.pad} read a heading {off:.0f}° from the one the drone's yaw gives: "
                            "a pad turned from the others, or a misread")
            return None
        if _on_axis(heading):
            self._aligned.add(fix.pad)
        return replace(fix, heading=heading)


def mat_position(fix: PadFix, spacing_m: float) -> tuple[float, float] | None:
    """The drone's position on the mat (pad 1's frame), or None for a pad outside the layout."""
    corner = LAYOUT.get(fix.pad)
    if corner is None:
        return None
    return corner[0] * spacing_m + fix.x, corner[1] * spacing_m + fix.y


def moved(start: PadFix, end: PadFix, spacing_m: float) -> tuple[float, float] | str:
    """How far the drone moved between two anchored fixes, as (forward, right) in metres at its
    heading; or why that is not known."""
    if start.pad == end.pad:
        dx, dy = end.x - start.x, end.y - start.y
    else:
        a, b = mat_position(start, spacing_m), mat_position(end, spacing_m)
        if a is None or b is None:
            outside = start.pad if a is None else end.pad
            return f"pad {outside} is not in the layout (pads 1-4)"
        dx, dy = b[0] - a[0], b[1] - a[1]
    heading = math.radians(_mean_angle([start.heading, end.heading]))
    # Nose at `heading` clockwise from the rockets (+x); y is to the rockets' left.
    forward = dx * math.cos(heading) - dy * math.sin(heading)
    right = -dx * math.sin(heading) - dy * math.cos(heading)
    return forward, right
