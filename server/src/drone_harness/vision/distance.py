"""How far away a thing is, from how tall it looks: the TT has one camera and no sensor for it.

The camera gives two angles, to the thing's top and to its foot. With its real height, they give the level distance:
tall / (tan(top) - tan(foot)). Near by, the camera no longer sees the foot of a thing on the floor: then its width and its top
tell, compared with when it was seen in full (Whole). So the distance is as right as the height it is given: a bottle of half the height
counted on is half as far away. That height is a usual one for its kind, or the one the operator tells.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .eyes import VIEW_DEG

# Assumed as VIEW_DEG is, from published calibrations and pictures, not measured on ours.
TILT_DEG = 10.0          # the camera looks this far down
HIGH_PER_WIDE = 0.75
AGREE = 1.4              # two measures of a distance, one no more than this many times the other
EDGE = 0.012             # a box this near the top or the bottom of the picture is cut off there
_STEEP = math.tan(math.radians(VIEW_DEG / 2)) * HIGH_PER_WIDE  # from the middle of the picture to its top edge

# How tall things usually are, in metres, standing as they usually do. Only those that have a usual height. When in doubt a
# lower one: then the drone counts a taller thing nearer than it is, and stops early.
USUAL_M = {
    "backpack": 0.45, "handbag": 0.3, "suitcase": 0.6, "bottle": 0.22, "wine glass": 0.2, "cup": 0.1, "bowl": 0.08,
    "chair": 0.85, "couch": 0.8, "potted plant": 0.4, "bed": 0.55, "dining table": 0.73, "toilet": 0.7, "tv": 0.4,
    "laptop": 0.22, "microwave": 0.28, "oven": 0.8, "toaster": 0.19, "refrigerator": 1.5, "clock": 0.25, "vase": 0.25,
    "teddy bear": 0.25, "sports ball": 0.22, "bench": 0.8,
}
# The drone never flies towards these.
ALIVE = ("person", "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe")


def _slope(v: float) -> float:
    """How far down a ray goes for each metre along the floor, at the height `v` of the picture (0 top, 1 bottom)."""
    return math.tan(math.atan((2 * v - 1) * _STEEP) + math.radians(TILT_DEG))


HIGHEST = -_slope(2 * EDGE)  # how far up the camera sees, for each metre along the floor


def cut_off(box: tuple[float, float, float, float]) -> bool:
    """Whether the thing goes on beyond the top or the bottom of the picture, so that its height is not seen."""
    return box[1] < EDGE or box[3] > 1 - EDGE


def distance_m(box: tuple[float, float, float, float], tall: float | None) -> float | None:
    """The level distance to what is in `box` and is `tall` metres high. None if that cannot be told."""
    if not tall or cut_off(box):
        return None
    apart = _slope(box[3]) - _slope(box[1])
    return tall / apart if apart > 1e-3 else None


def top_seen_m(box: tuple[float, float, float, float], away: float) -> float:
    """How near the drone may come, at this height, to a thing in `box` that is `away` metres off, before the
    picture cuts off its top."""
    return max(0.0, -_slope(box[1]) * away / HIGHEST)


@dataclass(frozen=True)
class Whole:
    """A thing as it was seen in full: how wide in the picture, how far off, and how far below the camera its top is."""
    wide: float
    away: float
    drop: float

    @classmethod
    def of(cls, box: tuple[float, float, float, float], away: float) -> Whole:
        return cls(box[2] - box[0], away, _slope(box[1]) * away)

    def distance_m(self, box: tuple[float, float, float, float]) -> float | None:
        """The level distance to the thing now that the picture cuts off its foot: the nearer it is, the wider it looks, and
        the steeper down its top. The lower of the two; None if the top or a side is cut off as well, and endless if they do not
        agree: then this is only a part of it, or something else."""
        if box[1] < EDGE or box[0] < EDGE or box[2] > 1 - EDGE:
            return None
        by_width, down = self.away * self.wide / max(box[2] - box[0], 1e-6), _slope(box[1])
        if min(down, self.drop) < 0.1:  # its top is about as high as the camera, and stays there
            return by_width
        by_top = self.drop / down
        return min(by_width, by_top) if 1 / AGREE < by_width / by_top < AGREE else math.inf
