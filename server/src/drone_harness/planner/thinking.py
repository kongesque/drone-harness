"""How much a model thinks before it answers: one scale for every provider.

"instant" turns thinking off, "auto" leaves it to the model, and "on" is for a model with no finer choice.
The others are the usual reasoning_effort levels. Each model has only some of them.
"""
from __future__ import annotations

import re

LEVELS = ("instant", "auto", "minimal", "low", "medium", "high", "on", "xhigh", "max")
# What a model is taken to have while its provider does not say.
UNKNOWN = ["instant", "auto", "low", "medium", "high"]

_WORDS = {False: "instant", True: "on", "none": "instant", "off": "instant"}
_STRENGTH = {"minimal": 1, "low": 2, "medium": 3, "high": 4, "on": 4, "xhigh": 5, "max": 6}
_NO_SETTING = re.compile(r"unrecogni[sz]ed|unknown|unsupported parameter|not permitted", re.I)
_LISTED = re.compile(r"(?:\bsupported values are|\ballowed values are|should be|must be|\bone of|expected)([^.]*)", re.I)


def known(values) -> list[str]:
    """A provider's own words for its levels in ours, the least first. Words that mean nothing here are left out."""
    named = {_WORDS.get(value, value) for value in values}
    return [level for level in LEVELS if level in named]


def nearest_level(wanted: str, levels: list[str]) -> str:
    """The level of `levels` closest to `wanted`: a model set only on or off thinks when asked to think "high"."""
    if wanted in levels or not levels:
        return wanted if wanted in levels else "instant"
    strengths = {level: _STRENGTH[level] for level in levels if level in _STRENGTH}
    if wanted not in _STRENGTH or not strengths:
        return next((level for level in levels if level != "auto"), "auto")  # the least it can think
    return min(strengths, key=lambda level: abs(strengths[level] - _STRENGTH[wanted]))


def after_refusal(refused: set[str], levels: list[str], complaint: str) -> list[str]:
    """The levels a model turns out to have, once its provider refused some: those the complaint lists,
    else the rest. Only "instant" is left of a model that takes no level at all."""
    if _NO_SETTING.search(complaint):
        return ["instant"]
    text = " ".join(_LISTED.findall(complaint)).lower()
    listed = known(re.findall(r"['\"`](\w+)['\"`]", text)) or known(set(re.findall(r"\w+", text)) - {"on", "off"})
    left = [each for each in listed or levels if each not in refused]
    return left if set(left) & set(_STRENGTH) else ["instant"]
