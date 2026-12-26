"""Whether a thing has the colour asked for, without a model. It answers only for plain colours, and only to say no.

For when no LLM can look (vision/judge.py): YOLO alone takes a red bottle for the blue one.
"""
from __future__ import annotations

from io import BytesIO

from .things import AFTER

# Where each colour is on the wheel, in degrees. They overlap: one lamp makes a red orange, another one makes it pink.
HUES = {"red": (330, 25), "orange": (5, 55), "yellow": (35, 75), "green": (65, 175), "blue": (170, 265), "purple": (245, 325),
        "violet": (245, 325), "pink": (290, 10)}
SATURATED, BRIGHT = 0.3, 0.15  # less than this has no colour to speak of
LEAST = 0.08                   # of the thing in the colour asked for is enough,
PLAIN = 0.3                    # and without that, this much of it in other colours is a no. A grey thing may be in the shade
MIDDLE = 0.2                   # what is left out on each side of its box, where the background shows


def _colours(words: str) -> list[str]:
    """The plain colours of what the words are about: of "red bottle on a blue chair", red."""
    return [word for word in AFTER.split(words.lower(), maxsplit=1)[0].replace("-", " ").split() if word in HUES]


def colours_differ(wanted: str, seen: str) -> bool:
    """Whether both descriptions name plain colours, and none of one is near one of the other."""
    ours, theirs = _colours(wanted), _colours(seen)
    near = lambda a, b: any((x - HUES[b][0]) % 360 <= (HUES[b][1] - HUES[b][0]) % 360 for x in HUES[a])  # noqa: E731
    return bool(ours and theirs) and not any(near(a, b) or near(b, a) for a in ours for b in theirs)


def other_colour(jpeg: bytes, box: tuple[float, float, float, float], wanted: str) -> str:
    """The colour that `wanted` names ("blue bottle") and that the thing in `box` plainly does not have, or ""."""
    asked = _colours(wanted)
    if not asked:
        return ""
    import numpy as np
    from PIL import Image

    with Image.open(BytesIO(jpeg)) as opened:
        wide, high = opened.size
        x, y = MIDDLE * (box[2] - box[0]), MIDDLE * (box[3] - box[1])
        part = opened.convert("HSV").crop((int((box[0] + x) * wide), int((box[1] + y) * high),
                                           int((box[2] - x) * wide) + 1, int((box[3] - y) * high) + 1))
    hue, saturation, value = (np.asarray(part, dtype=float) / 255).reshape(-1, 3).T
    clear = (saturation > SATURATED) & (value > BRIGHT)
    for word in asked:
        low, high = HUES[word]
        has = (hue * 360 - low) % 360 <= (high - low) % 360
        if (clear & has).mean() >= LEAST:
            return ""
    return asked[0] if clear.mean() >= PLAIN else ""
