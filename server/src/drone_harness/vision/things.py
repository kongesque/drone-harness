"""The things the camera can recognise: the 80 that YOLO was trained on (COCO), and other words for them.

No model is loaded here: a plan is checked, and a prompt written, without one.
"""
from __future__ import annotations

import difflib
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
    "backpack": "rucksack|knapsack|schoolbag|school bag|bookbag|book bag|bag pack|back pack|satchel",
    "bottle": "water bottle|plastic bottle|drink bottle|flask|thermos|thermos flask|canteen",
    "person": "human|man|woman|boy|girl|child|people|someone|men|women|children|kid|baby|toddler|guy|lady|adult",
    "cell phone": "phone|mobile|mobile phone|smartphone|cellphone|telephone|smart phone|handphone",
    "cup": "mug|coffee cup|coffee mug|teacup|tumbler|beaker|drinking glass", "wine glass": "wineglass|goblet|champagne glass",
    "couch": "sofa|settee|loveseat|futon", "tv": "television|monitor|screen|tv monitor|television set|tv set|telly",
    "potted plant": "plant|house plant|houseplant|pot plant|plant pot|flowerpot|flower pot|fern|cactus",
    "dining table": "table|desk|dinner table|kitchen table", "laptop": "computer|notebook computer|chromebook",
    "sports ball": "ball|football|basketball|soccer ball|tennis ball|volleyball|baseball", "chair": "armchair|stool|seat",
    "handbag": "purse|tote|tote bag|shoulder bag|clutch bag", "suitcase": "luggage|briefcase|travel case|trolley case",
    "bicycle": "bike|pushbike|cycle", "motorcycle": "motorbike|scooter|moped", "airplane": "plane|aeroplane|aircraft",
    "refrigerator": "fridge|freezer", "remote": "remote control|remote controller", "oven": "stove|cooker",
    "teddy bear": "teddy|stuffed bear|plush bear|toy bear", "hair drier": "hair dryer|hairdryer|blow dryer",
    "donut": "doughnut", "mouse": "computer mouse", "book": "textbook|paperback", "clock": "alarm clock|wall clock|timepiece",
    "sink": "washbasin|basin|wash basin", "knife": "knives", "umbrella": "parasol|brolly", "tie": "necktie", "car": "automobile",
    "truck": "lorry", "boat": "ship", "bus": "coach", "cat": "kitten|pussycat", "dog": "puppy|doggy", "tennis racket": "racquet",
    "vase": "flower vase", "bed": "mattress|bunk", "scissors": "shears", "keyboard": "computer keyboard",
    "toilet": "loo", "frisbee": "flying disc"}
_NAMES = {name: name for name in THINGS}
for _name, _words in _SAME.items():
    for _word in _words.split("|"):
        _NAMES[_word] = _name

ALMOST = 0.84   # of the letters: "coaster" is still near "toaster", so it is only asked about, never assumed

_PLURAL = ("skis", "scissors")


# What follows one of these describes the thing before it: "a chair with a laptop on it" is a chair.
AFTER = re.compile(r"\s(?:with|without|on|in|at|to|for|from|of|by|near|next|beside|behind|under|that|which|who|i|you)\s")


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
    named = AFTER.split(_tidy(words), maxsplit=1)[0].split()
    return next((name for i in range(len(named)) if (name := thing_named(" ".join(named[i:])))), None)


def thing_named(words: str) -> str | None:
    """The thing these words name, as the model calls it: "Water bottles" is "bottle". None if it knows none."""
    text = _tidy(words)
    for form in (text, text.removesuffix("s"), text.removesuffix("es"), f"{text}s"):
        if form in _NAMES:
            return _NAMES[form]
    return None


def all_named_in(text: str) -> list[str]:
    """The things that a text names, in order, as the model calls them."""
    words, names, i = re.findall(r"[\w'-]+", text), [], 0
    while i < len(words):
        end = next((end for end in range(min(len(words), i + 3), i, -1) if thing_named(" ".join(words[i:end]))), None)
        if end and not (end < len(words) and thing_named(words[end])):  # not the "orange" of "orange cup"
            names.append(thing_named(" ".join(words[i:end])))
        i = end or i + 1
    return names


def named_in(text: str) -> str | None:
    """The first thing that a request names, people aside: they are who speaks, mostly."""
    return next((name for name in all_named_in(text) if name != "person"), None)


def nearest_name(word: str) -> str | None:
    """A thing whose name is written almost like this word, which may be a slip: "botle" is near "bottle"."""
    near = difflib.get_close_matches(_tidy(word), [name for name in _NAMES if len(name) > 4], 1, ALMOST)
    return _NAMES[near[0]] if near else None


def names_for(name: str, wanted: tuple[str, ...]) -> tuple[str, ...]:
    """The names a sight of `name` may have, itself first: what it is mixed up with counts too, unless that is
    `wanted` for itself."""
    alike = next((group for group in ALIKE.values() if name in group), ())
    return (name, *(other for other in alike if other != name and other not in wanted))


def kind_of(name: str) -> str:
    """What to call something that may be `name` or a thing it is mixed up with: a backpack is "bag"."""
    return next((kind for kind, group in ALIKE.items() if name in group), name)


_TAKES_NO_ARTICLE = {"a", "an", "the", "one", "two", "three", "four", "some", "several", "many"}


def a_thing(name: str) -> str:
    """The name with its article: "a backpack", "an apple", "scissors"."""
    return name if name in _PLURAL else f"{'an' if name[0] in 'aeiou' else 'a'} {name}"


def in_a_sentence(what: str) -> str:
    """What a vision LLM saw, with an article if it takes one: "a red bottle on a desk", "two red bottles"."""
    first = what.split()[0].lower()
    return what if first in _TAKES_NO_ARTICLE or first in _PLURAL else a_thing(what)
