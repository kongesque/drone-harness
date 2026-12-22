"""Mission pads: the TT's downward camera measures where the drone is over a printed pad.

With detection on (`mon`, then `mdirection 0` for the downward camera alone), each state packet
carries the pad in view (`mid`: 1-8, or -1 with none in view and -2 with detection off), the drone's
position from the pad's centre (`x`, `y`, `z`, in cm) and its attitude on the pad (`mpry`, three angles
in degrees, "pitch, roll, yaw" by DJI's guide).

Pad frame, from DJI's mission pad guide: x the way the small rocket's tip points, y to its left, z up.
Our TT's yaw on the pad is `mpry`'s second value, not the third (December 21, 2026: held by hand and
flown over pad 1, see docs/hardware-context.md). It reads 0 with the nose the way the rocket's tip
points and counts counterclockwise, against the drone's own yaw (PAD_YAW_SIGN -1); the third value
stays near 180 whatever the heading. The pad fields lag a turn by about half a second. The TT updates
them two or three times a second and repeats the last ones in between, and for seconds after it
loses the pad, so only a change is a new reading (TelloDriver.pad_fix).

The flight's first reading anchors the heading on the pads, and from there the drone's own yaw
carries it through turns (PadTracker). A reading whose pad yaw disagrees with that heading by more
than PAD_HEADING_TOLERANCE_DEG (a pad laid turned, a misread, or a reading that lags a turn) is not
used. With the sign unknown (PadTracker(sign=None), for a firmware not yet checked), the first reading
must face the rockets or directly away within FACING_DEG, the pads measure moves but no correction is
flown, and a reading LEARN_MIN_DEG or more off the rockets, over a pad already seen lying the right
way, shows the sign. `server/scripts/check-pad.py --guided` checks it with the drone held by hand.

The layout: pads 1-4 at the corners of a square whose side, from centre to centre, is the pad spacing
(the gap between their edges, in Settings, and one PAD_SIZE_M), every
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

PAD_YAW_SIGN: int | None = -1  # the pad yaw counts counterclockwise (+1 would be clockwise; None unknown)
MPRY_YAW = 1                     # which of `mpry`'s three values is the yaw on our TT (the second)
PAD_SIZE_M = 0.195               # a printed pad's side
PAD_IDS = range(1, 9)            # the TT's eight pad IDs
# Mat position of each pad's centre in units of the spacing: x toward the rockets, y to their left.
LAYOUT = {1: (0.0, 0.0), 2: (1.0, 0.0), 3: (1.0, -1.0), 4: (0.0, -1.0)}
PAD_HEADING_TOLERANCE_DEG = 20.0  # a pad heading this far from the one the drone's yaw predicts is not trusted
# With the sign unknown, the first reading's heading is taken as 0 (or 180), so it must be this close:
# 8° off turns a 1 m move's measure by 0.14 m, under the 0.2 m tolerance.
FACING_DEG = 8.0
LEARN_MIN_DEG = 30.0             # this far from 0 and 180, the pad yaw's sign is plain to see
NO_PAD = "no mission pad was in view"
READ_MAX_M = 1.2                 # the highest a pad is read from
OVER_PAD_M = 0.2                 # a move that should end this near a pad's centre was meant to end over it
VIEW_MARGIN_M = 0.1              # kept from the view's edge when looking for the pads
MIN_LOOK_M = 0.21                # the TT refuses a `go` with every axis within 0.2 m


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
    pad_yaw: float         # the pad yaw as sent (`mpry`'s second value): 0 with the nose the rocket's way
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
    return PadFix(pad, x / 100, y / 100, z / 100, _wrap(angles[MPRY_YAW]), yaw)


def pad_fields(state: dict) -> tuple:
    """A state packet's pad fields: the same as the last packet's means no new pad reading."""
    return tuple(state.get(key) for key in ("mid", "x", "y", "z", "mpry"))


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
    `skipped`. So is a reading whose pad yaw disagrees with the heading the yaw gives by more than
    PAD_HEADING_TOLERANCE_DEG (a pad turned from the others, a misread, or a reading that lags a
    turn): the next one may agree. `problem` says why the pads do not count for the rest of the
    flight, which only a first reading too far off the rockets with the sign unknown does here."""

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

    def heading(self, yaw: float) -> float | None:
        """The heading on the pads at the drone's yaw `yaw`, carried from the first reading; None
        before it (and so while the pads do not count: only a first reading sets `problem`)."""
        if self._anchor is None:
            return None
        yaw0, start, _ = self._anchor
        return _wrap(start + yaw - yaw0)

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
        heading = self.heading(fix.yaw)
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
            self.skipped = (f"pad {fix.pad} read a heading {off:.0f}° from the one the drone's yaw gives "
                            f"(pad yaw {fix.pad_yaw:.0f}°, {pad_yaw0:.0f}° at the first reading, with the drone "
                            f"turned {_wrap(fix.yaw - yaw0):.0f}° since): a pad turned from the others, a "
                            "misread, or a reading that lags a turn")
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
    return _turned(dx, dy, _mean_angle([start.heading, end.heading]))


def view_m(height_m: float) -> float:
    """How far from the point under the drone the camera reads a pad, ahead and to the side, by DJI's
    guide: a square 0.4 m across from 0.3 m high, 1 m across from 1.2 m. 0 above that."""
    return 0.0 if height_m > READ_MAX_M else (0.4 + (height_m - 0.3) * 2 / 3) / 2


def search_move(end: PadFix, height_m: float, spacing_m: float) -> tuple[float, float] | None:
    """The move (forward, right) in metres that looks for the pads when none is in view where a move
    should have ended, `end`. None if that is not over a pad, or too high to read one.

    Every pad is a corner of the square, and inside the square the next pads come into view. So a
    drone that sees none was most likely pushed out of it, and does not know to which side: a diagonal
    move toward the middle brings it back whichever it was. It is short enough to keep a pad in view
    that was only just out of it."""
    at, view = mat_position(end, spacing_m), view_m(height_m)
    if at is None or not view:
        return None
    if min(math.dist(at, (x * spacing_m, y * spacing_m)) for x, y in LAYOUT.values()) > OVER_PAD_M:
        return None
    far = max(MIN_LOOK_M, min(spacing_m / 2, view - VIEW_MARGIN_M))
    middle = (spacing_m / 2, -spacing_m / 2)
    return _turned(*(math.copysign(far, m - a) for m, a in zip(middle, at)), end.heading)


def pad_target(start: PadFix, end: PadFix, more: tuple[float, float]) -> tuple[float, float]:
    """Where `more` (forward, right) in metres from the fix `end` is, as (x, y) in metres on pad
    end.pad: the TT's pad `go` flies there. At the heading `moved` measured from `start` to `end`, so
    the miss it reports is flown exactly."""
    dx, dy = _turned(*more, _mean_angle([start.heading, end.heading]))
    return end.x + dx, end.y + dy


def _turned(a: float, b: float, heading: float) -> tuple[float, float]:
    """(x, y) on the pads as (forward, right) with the nose at `heading`, clockwise from the rockets
    (+x; y is to their left); and back, since the conversion is its own inverse."""
    heading = math.radians(heading)
    return a * math.cos(heading) - b * math.sin(heading), -a * math.sin(heading) - b * math.cos(heading)
