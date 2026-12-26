"""The things the camera can recognise: the 80 that YOLO was trained on (COCO), and other words for them.

No model is loaded here: a plan is checked, and a prompt written, without one.
"""
from __future__ import annotations

import re

THINGS = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow", "elephant",
    "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard",
    "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange", "broccoli",
    "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant", "bed", "dining table", "toilet",
    "tv", "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush")

# Things the model mixes up, under a name for all of them. YOLO26m called a backpack a backpack in only 35 of 108
# pictures of the simulated room, but one of these in 102; it saw no bag in the 27 pictures without one.
ALIKE = {"bag": ("backpack", "handbag", "suitcase")}

# What a thing is taken for as well when it fills more of the picture. Only for one that is known to be there.
CLOSE_ALIKE = {"bottle": ("vase", "cup", "wine glass"), "cup": ("bowl", "vase", "wine glass"), "vase": ("bottle", "cup"),
               "couch": ("chair", "bed"), "chair": ("couch",), "tv": ("laptop",), "laptop": ("tv",)}

_SAME = {
    "backpack": "rucksack|knapsack|schoolbag|school bag|bookbag|book bag|bag pack",
    "bottle": "water bottle|plastic bottle|drink bottle|flask", "person": "human|man|woman|boy|girl|child|people|someone",
    "cell phone": "phone|mobile|mobile phone|smartphone|cellphone|telephone", "cup": "mug|coffee cup|coffee mug|teacup",
    "couch": "sofa|settee", "tv": "television|monitor|screen|tv monitor", "potted plant": "plant|house plant|houseplant",
    "dining table": "table|desk", "laptop": "computer|notebook computer", "sports ball": "ball|football|basketball",
    "handbag": "purse", "suitcase": "luggage", "bicycle": "bike", "motorcycle": "motorbike", "airplane": "plane",
    "refrigerator": "fridge", "remote": "remote control", "teddy bear": "teddy", "hair drier": "hair dryer|hairdryer",
    "donut": "doughnut", "mouse": "computer mouse", "book": "textbook"}
_NAMES = {name: name for name in THINGS}
for _name, _words in _SAME.items():
    for _word in _words.split("|"):
        _NAMES[_word] = _name

_PLURAL = ("skis", "scissors")


# What follows one of these describes the thing before it: "a chair with a laptop on it" is a chair.
_AFTER = re.compile(r"\s(?:with|without|on|in|at|to|for|from|of|by|near|next|beside|behind|under|that|which|who|i|you)\s")


def _tidy(words: str) -> str:
    text = " ".join(words.lower().replace("_", " ").replace("-", " ").split())
    while (shorter := re.sub(r"^(?:an?|the|my|your|our|his|her|their|some)\s", "", text)) != text:
        text = shorter
    return text


def wanted_thing(words: str) -> str | None:
    """What to look for, tidied: the model's own name if the words say no more than that ("my water bottle" is
    "bottle"), else the words ("the blue bottle" is "blue bottle"). None if it is nothing the model knows."""
    return thing_named(words) or (_tidy(words) if thing_in(words) else None)


def thing_in(words: str) -> str | None:
    """The thing a description is about, as the model calls it: "blue water bottle" is "bottle"."""
    named = _AFTER.split(_tidy(words), maxsplit=1)[0].split()
    return next((name for i in range(len(named)) if (name := thing_named(" ".join(named[i:])))), None)


def thing_named(words: str) -> str | None:
    """The thing these words name, as the model calls it: "Water bottles" is "bottle". None if it knows none."""
    text = _tidy(words)
    for form in (text, text.removesuffix("s"), text.removesuffix("es")):
        if form in _NAMES:
            return _NAMES[form]
    return None


def names_for(name: str, wanted: tuple[str, ...]) -> tuple[str, ...]:
    """The names a sight of `name` may have, itself first: what it is mixed up with counts too, unless that is
    `wanted` for itself."""
    alike = next((group for group in ALIKE.values() if name in group), ())
    return (name, *(other for other in alike if other != name and other not in wanted))


def kind_of(name: str) -> str:
    """What to call something that may be `name` or a thing it is mixed up with: a backpack is "bag"."""
    return next((kind for kind, group in ALIKE.items() if name in group), name)


def a_thing(name: str) -> str:
    """The name with its article: "a backpack", "an apple", "scissors"."""
    return name if name in _PLURAL else f"{'an' if name[0] in 'aeiou' else 'a'} {name}"
