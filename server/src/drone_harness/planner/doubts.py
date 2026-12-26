"""What an English request plainly says and its plan does not do.

The check of the flight limits asks whether a plan can be flown. This one asks whether it is the plan the
operator wanted, as far as code can tell without a model: it flies the plan on paper and compares that with
the landing, the way back, the direction, the shape and the sizes that the request names. It speaks up only
where both sides are plain, since a doubt costs one more model call. A doubt is a question to the planner,
not a verdict: the same plan again is flown.
"""
from __future__ import annotations

from dataclasses import replace
import math
import re

from drone_harness.flight.describe import CIRCLE_SIDES, SHAPES, home_offset, number, polygons, short_dsl
from drone_harness.flight.dsl import Envelope, PlanError, PoseState, Step, check_plan
from drone_harness.planner.situation import Command, earlier_commands
from drone_harness.vision.things import a_thing, thing_in, thing_named

NEAR_M = 0.3                 # as near to a spot counts as over it, the tolerance flights are judged by
MOVES = ("mf", "mb", "ml", "mr", "go")
_flags = re.I | re.X

# ---- sizes: "1.5 m", "two metres", "half a metre", "3 by 1 metre", "90 degrees", "for 5 seconds" ------------
_WORDS = {"a": 1, "an": 1, "another": 1, "half a": 0.5, "half an": 0.5, "one and a half": 1.5, "two and a half": 2.5}
_UNITS = {word: n for n, word in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen "
                                           "fourteen fifteen sixteen seventeen eighteen nineteen".split(), start=1)}
_TENS = {word: 10 * n for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_or = lambda words: "(?:" + "|".join(w.replace(" ", r"\s") for w in sorted(words, key=len, reverse=True)) + ")"
_SMALL = rf"(?:{_or(_TENS)}(?:[\s-]{_or(_UNITS)})?|{_or(_UNITS)})"
_NUMBER = (rf"(?:\d+(?:[.,]\d+)?|(?:a|one|two|three)\shundred(?:\s(?:and\s)?{_SMALL})?"
           rf"|(?:one|two)\sand\sa\shalf|{_SMALL}|{_or(_WORDS)})")
_SIZE = re.compile(rf"""(?<![\w.]) (?P<first>{_NUMBER}) (?:\sby\s(?P<second>{_NUMBER}))? [\s-]*
    (?: (?P<cm>cm|centimet(?:er|re)s?) | (?P<m>m|met(?:er|re)s?) | (?P<deg>deg|degrees?) | (?P<s>s|sec|seconds?) )
    (?!\w|\s?/|\sper\b|\sa\ssecond) (?P<half>\sand\sa\shalf)?""", _flags)  # a speed is not a size

# ---- words ---------------------------------------------------------------------------------------------------
_LAND = r"(?:land(?:s|ed|ing)?|touch(?:es|ing)?\sdown|set(?:ting)?\s(?:it|yourself|the\sdrone)\sdown)"
_LANDS = re.compile(rf"\b{_LAND}\b", _flags)
# "without turning and land" rules out the turning only.
_NO_LANDING = re.compile(rf"""\b(?:without|not|don't|no|never|instead\sof|skip|leave\sout)\s
    (?:(?!(?:and|but|then|until|till|before)\b)\w+\s){{0,3}}{_LAND}\b""", _flags)
# Words that may mean a landing too.
_ENDS_LOW = re.compile(r"\b(?:home|base|ground|floor|down|flight|mission|everything|all|end|done|finish(?:ed)?)\b", re.I)
_BACK = re.compile(r"""\b(?:return|back|go|come|fly|get)\b (?:(?!\baway\b)[^.;])*?
    \b(?: (?P<home>home|take-?\s?off\s(?:point|spot|place|position)) |
          (?:launch|start(?:ing)?)\s(?:point|spot|place|position) | where\syou\s(?:are\snow|started|began) )\b""", _flags)
_TURNS = {"tcw": re.compile(r"(?<!counter)(?<!counter[- ])(?<!anti)(?<!anti[- ])\bclockwise\b", re.I),
          "tccw": re.compile(r"\b(?:counter|anti)[- ]?clockwise\b", re.I)}
_WAYS = {"right": re.compile(r"\bright(?:wards?)?\b(?!\s(?:now|away|after|there|here|angles?|before|above|back))", _flags),
         "left": re.compile(r"\bleft(?:wards?)?\b(?!\s(?:over|to\s(?:do|fly)))", _flags),
         "up": re.compile(r"\b(?:climb|ascend|rise|go\sup|higher)\b", _flags),
         "down": re.compile(r"\b(?:descend|lower|drop|go\sdown|come\sdown)\b", _flags)}
# What a request rules out or only sets as a limit, to the end of the clause: "not to the right", "below 2 m".
_RULED_OUT = re.compile(r"""\b(?:not|don't|never|without|instead\sof|rather\sthan|at\smost|below|under|within|
    (?:more|less|higher|lower|longer|further|farther)\sthan)\b .*? (?=[,;:]|\.(?!\d)|\b(?:and|but|then)\b|$)""", _flags)
_ALONG = re.compile(r"\b(?:forwards?|ahead|backwards?)\b", re.I)
_CLOSER = re.compile(r"\b(?:closer|nearer|approach(?:es|ing)?)\b", re.I)
# "Go to the bottle", not "take off to 1 m", "go to the left" or "my bottle near the sofa".
_GO_TO = re.compile(r"""\b(?: closer | nearer | approach(?:es|ing)? | reach(?:es|ing)? | visit | towards? |
    (?:go|fly|move|come|get|head|travel|continue|hover|stop|stay|land|wait)(?:\s(?:right|straight|back|over|up|out|down|then|it|the\sdrone)){0,3}
        \s(?: there\b | (?:near|close\sto|by|beside|next\sto|in\sfront\sof)\b | up\sto\b | to\b(?!\s(?:an?\s|the\s|its\s|my\s)?
        (?:height|altitude|heading|left|right|ground|floor|start|takeoff|take-off|home|side|front|back|land|find|look|see|check|search|
           \d+|half|one|two|three)\b)) |
    (?:take|bring|guide|lead)\s(?:it|me|us|the\sdrone|yourself)(?:\s(?:right|straight|back|over|up|out|down)){0,3}\sto\b )""", _flags)
_FLY_TO = re.compile(r"""\b(?: go|fly|move|come|get|head|travel | (?:take|bring|guide|lead)\s(?:it|me|us|the\sdrone|yourself) )
    (?:\s(?:right|straight|back|over|up|out|down)){0,3} \s(?:to|towards?)\s (?P<where>[^,.;:?!]+)""", _flags)
_CLEAR_OF = re.compile(r"\s?(?:away|off|from|before|short|in\sfront|of\s(?:it|the|my))\b", _flags)  # "40 cm from it"
NEAR_STOPS_M = 1.0           # as flight/approach.py does
_EITHER_WAY = re.compile(r"""\bside(?:ways|step)\b | \bto\s(?:the|one)\sside\b |
    \b(?:turn|rotate|yaw|spin)\s(?:by\s)?(?!180|360)\d+\s?deg""", _flags)
_HOW = {"right": "mr flies right; tcw, sq and crc turn right", "left": "ml flies left; tccw, sqccw and crcccw turn left",
        "up": "mu climbs", "down": "md descends"}
_OPPOSITE = {"right": "left", "left": "right", "up": "down", "down": "up"}
_TO_HEIGHT = re.compile(r"""\b(?:up|down|climb|rise|ascend|descend|lower|drop|take\s?off|height|altitude)\b
    [^,.;]{0,12}\sto\s(?=[\w.])""", _flags)
_LEVEL = re.compile(r"\s(?:further\s)?(?:forwards?|ahead|back(?:wards)?|away|to\sthe|left|right)\b", re.I)  # "up to 2 m ahead"
_REVERSED = re.compile(r"\b(?:never\smind|forget|undo|cancel|mirror|opposite|reverse|went|flew|did|came|was|were|had)\b", re.I)  # another move's way
_SHAPE = re.compile(r"\b(square|rectangle|circle|triangle|pentagon|hexagon|octagon)s?\b", re.I)
_PART = re.compile(r"\b(?:sides?\sof|half|rest|remaining|missing|last|finish|complete|continue|other|part|first)\b", re.I)
_EACH = re.compile(r"\b(?:each|every)\b", re.I)
# What stands before a thing's name: "the digital clock", "my old red backpack"; and after it: "the cup on the shelf".
_OWNER = ("the", "a", "an", "my", "your", "our", "his", "her", "their", "some", "any", "this", "that")
_NO_LOOK = ("of", "other", "same", "nearest", "closest", "first", "next", "own", "favourite", "favorite", "missing", "lost", "one", "to",
            "and", "or", "for", "in", "on", "at", "with", "there", "is", "are", "pair")
_PLACE = re.compile(r"""\s(?:on|under|behind|beside|near|by|with|next\sto|in\sfront\sof)\s(?:the|an?|my|some)\s
    (?!(?:camera|drone|room|way|left|right|ground|other|same)\b)([\w-]+)""", _flags)
_UNKNOWN = re.compile(r"""\b(?:can't|cannot|can\snot|don't|do\snot|unable\sto|not\sable\sto)\s(?:\w+\s)?
    (?:recogni[sz]e|detect|identify|see|find|look\sfor|spot)\s(?P<what>[^.?!,;]+)""", _flags)
_SEEKS = re.compile(r"^\W*(?:where|have\syou\sseen|did\syou\ssee|(?:is|are|do|can)\s\w+)\b", _flags)
_ASKING = (*_OWNER, "where", "is", "are", "was", "did", "do", "does", "have", "has", "you", "me", "i", "it", "find", "see", "seen", "s", "there")
_WAIT = re.compile(r"\b(?:wait|hover|pause|stop|stay|hold)(?:s|ing)?\b", re.I)


def _value(words: str) -> float:
    """The number that `_NUMBER` matched: "2.5", "half a", "one hundred and eighty"."""
    if words in _WORDS:
        return _WORDS[words]
    if words[0].isdigit():
        return float(words.replace(",", "."))
    total = 0
    for word in re.split(r"[\s-]", words):
        total = (total or 1) * 100 if word == "hundred" else total + {**_UNITS, **_TENS}.get(word, 0)
    return total


def sizes(text: str) -> list[tuple[float, str, str]]:
    """The sizes in a text, as (value in metres, degrees or seconds, "m", "deg" or "s", the words)."""
    out = []
    for match in _SIZE.finditer(text):
        unit = "deg" if match["deg"] else "s" if match["s"] else "m"
        for amount in filter(None, (match["first"], match["second"])):
            words = " ".join(amount.lower().split())
            if unit == "s" and words in ("a", "another"):  # "a second time"
                continue
            value = _value(words) + (0.5 if match["half"] else 0)
            out.append((value / 100 if match["cm"] else value, unit, match.group().strip()))
    return out


def _poses(steps: list[Step], start: PoseState, envelope: Envelope) -> list[PoseState]:
    """Where the drone is after each step, flown exactly."""
    poses = [start]
    for step in steps:
        poses.append(check_plan([step], poses[-1], envelope).final)
    return poses[1:]


def _way(forward: float, right: float) -> str:
    ways = ((forward, "mf", "mb"), (right, "mr", "ml"))
    return "".join(f"{there if v > 0 else back}({number(abs(v))});" for v, there, back in ways if abs(v) >= 0.2)


def _landing(request: str, steps: list[Step], start: PoseState, poses: list[PoseState],
             earlier: list[Command]) -> str | None:
    last = next((i for i, step in enumerate(steps) if step.name in ("ld", "rtl")), None)
    refused = _NO_LANDING.search(request)
    if last is None:
        return "it does not land, and the request asks for a landing" if _LANDS.search(request) and not refused else None
    landed = any(s.name in ("ld", "rtl") for command in earlier for s in command.steps or ())
    if not refused and (landed or _LANDS.search(request) or _ENDS_LOW.search(request)):
        return None
    way = _way(*home_offset(poses[last - 1] if last else start)) if steps[last].name == "rtl" else ""
    rest = short_dsl(steps[:last]) + way
    return (f"it lands{' (rtl always does)' if way else ''}, and the request does not ask for a landing" +
            (f"; without it the plan is {rest}" if rest else ""))


def _return(request: str, steps: list[Step], start: PoseState, poses: list[PoseState]) -> str | None:
    back = _BACK.search(_RULED_OUT.sub("", request))
    first = next((i for i, step in enumerate(steps) if step.name in MOVES), None)
    if not back or first is None or any(step.name == "rtl" for step in steps):
        return None
    spots = {"the takeoff point": (0.0, 0.0)}
    if not back["home"]:
        spots["the point it starts from"] = (start.x, start.y)
    if min(math.dist((pose.x, pose.y), spot) for pose in poses[first:] for spot in spots.values()) <= NEAR_M:
        return None
    where, (x, y) = list(spots.items())[-1]
    last = max(i for i, step in enumerate(steps) if step.name in MOVES)  # the leg that should have got there
    before = poses[last - 1] if last else start
    way = _way(*home_offset(replace(before, x=before.x - x, y=before.y - y)))
    return f"it never gets back to {where}" + (f": after {short_dsl(steps[:last])} the way" if last else ": the way") + f" is {way or 'none'}"


def _direction(request: str, steps: list[Step], start: PoseState, poses: list[PoseState]) -> str | None:
    if _REVERSED.search(request):
        return None
    request = _RULED_OUT.sub("", request)
    turns = {step.name for step in steps if step.name in _TURNS}
    asked = {name for name, words in _TURNS.items() if words.search(request)}
    if len(asked) == 1 and turns and not turns & asked:
        return ("the request says clockwise, which is tcw, sq and crc" if "tcw" in asked else
                "the request says counter-clockwise, which is tccw, sqccw and crcccw")
    heights = [start.z if start.flying else None, *(pose.z for pose in poses)]
    flown = {"right": any(s.name in ("mr", "tcw") or s.name == "go" and s.args[1] > 0 for s in steps),
             "left": any(s.name in ("ml", "tccw") or s.name == "go" and s.args[1] < 0 for s in steps),
             "up": any(b > (a or 0) for a, b in zip(heights, heights[1:])),
             "down": any(a is not None and b < a for a, b in zip(heights, heights[1:]))}
    if _ALONG.search(request) and not any(s.name in (*MOVES, "rtl", "find", "near") for s in steps):
        return f"the request says {_ALONG.search(request).group().lower()}, and nothing in it flies there: use mf or mb"
    for way, opposite in _OPPOSITE.items():
        if _WAYS[way].search(request) and not flown[way] and flown[opposite]:
            return f"the request says {way}, and it only goes {opposite}: {_HOW[way]}"
    return None


def asks_to_go(request: str) -> bool:
    """Whether the operator asks the drone to fly to something, and not only to find it."""
    return not request.isascii() or bool(_GO_TO.search(_RULED_OUT.sub("", request.replace("\u2019", "'"))))


def _towards(request: str, steps: list[Step]) -> str | None:
    """A drone that only had to find something must not fly at it, and one that had to go there must."""
    if any(step.name == "near" for step in steps):
        for size in _SIZE.finditer(request):
            if size["m"] or size["cm"]:
                (metres, _, words), *_ = sizes(size.group())
                if abs(metres - NEAR_STOPS_M) > 0.2 and _CLEAR_OF.match(request, size.end()):
                    return f"near always stops about 1 m before the thing, and the request says {words}: ask what to do instead"
        return None if asks_to_go(request) else (
            "near flies towards the thing, and the request does not ask for that: leave near out")
    request = _RULED_OUT.sub("", request)
    if any(step.name in MOVES for step in steps):
        return None
    found = {thing_in(each) for step in steps if step.name == "find" for each in step.args}
    if _CLOSER.search(request):
        return "the request asks to get closer, and nothing in it does: near flies up to what a find has faced"
    for there in _FLY_TO.finditer(request):
        if (thing := thing_in(re.split(r"\s(?:and|then|but|or|if)\b", there["where"])[0])) in found - {None}:
            return f"the request asks to fly to {a_thing(thing)}, and nothing in it does: put near after the find"
    return None


def _looks(request: str, steps: list[Step]) -> str | None:
    """What the request says of a thing's looks, kind or place has to be in its name: the picture is checked for it."""
    said: dict[str, str] = {}
    for step in steps:
        for each in step.args if step.name == "find" else ():
            said[thing_in(each)] = f"{said.get(thing_in(each), '')} {each}"
    request = _RULED_OUT.sub("", request.lower())
    for clause in re.split(r"[,.;:?!]", request) if said else ():
        words = clause.replace("-", " ").split()
        for i in (i for i, word in enumerate(words) if word in _OWNER):
            for end in range(i + 2, min(i + 6, len(words)) + 1):
                kind = next(((k, thing) for k in range(i + 1, end)
                             if words[k] not in _OWNER and (thing := thing_named(" ".join(words[k:end])))), None)
                if kind is None or thing_named(" ".join(words[i + 1:end + 1])) and end < len(words):
                    continue
                before, thing = words[i + 1:kind[0]], kind[1]
                if thing not in said or any(word in _NO_LOOK or word in _OWNER for word in before):
                    break
                place = _PLACE.match(" " + " ".join(words[end:]))
                missing = [word for word in (*before, *([place[1]] if place else ())) if word[:4] not in said[thing]]
                if missing:
                    whole = " ".join(words[i + 1:end]) + (place[0] if place else "")
                    return (f'the request says "{whole}", and the find leaves out "{" ".join(missing)}": put what it says of '
                            "the looks, kind or place with the name")
                break
    return None


def doubt_question(question: str, request: str = "") -> str | None:
    """Why a question may not be needed: it says that the camera does not know a thing that it does know, or it only asks the
    operator's own question back."""
    ours, theirs = ({word for word in re.findall(r"[\w-]+", text.lower()) if word not in _ASKING} for text in (question, request))
    if ours and ours <= theirs and _SEEKS.search(request):
        return "that only asks the operator's own question back: they want the drone to look for it, with a find"
    unknown = _UNKNOWN.search(question.replace("\u2019", "'"))
    thing = unknown and thing_in(re.sub("['\"]", "", unknown["what"]))
    return f"the camera does recognise {a_thing(thing)}, as find({thing})" if thing else None


def _side(request: str, steps: list[Step], earlier: list[Command]) -> str | None:
    says = lambda text: any(words.search(text) for words in (_WAYS["right"], _WAYS["left"], *_TURNS.values()))
    if not _EITHER_WAY.search(request) or says(request) or any(says(c.words) or c.steps for c in earlier):
        return None
    if any(step.name in ("ml", "mr", *_TURNS) for step in steps):
        return "the request does not say to which side, left or right: ask for that instead"
    return None


def _polygon(corners: int) -> str:
    return f"{corners}{{mf(side);tcw({number(360 / corners)})}}"


def _shape(request: str, steps: list[Step]) -> str | None:
    named = {word.lower() for word in _SHAPE.findall(request)}
    if len(named) != 1 or _PART.search(request):
        return None
    (name,), flown = named, polygons(steps)
    if name == "circle":
        whole = any(sides >= CIRCLE_SIDES and times >= sides - 1 for times, sides, _ in flown)
    else:
        corners = 4 if name == "rectangle" else next(n for n, shape in SHAPES.items() if shape == name)
        moves = [s for s in steps if s.name in MOVES]
        turns = sum(s.name in _TURNS and abs(s.args[0] - 360 / corners) < 2 for s in steps)
        whole = len(moves) >= corners and (corners == 4 or turns >= corners - 1)
    if whole:
        return None
    how = {"circle": "crc(radius) or crcccw(radius)", "square": "sq(side) or sqccw(side)",
           "rectangle": "2{mf(length);tcw(90);mf(width);tcw(90)}"}
    return f"it does not fly a whole {name}, which is {how.get(name) or _polygon(corners)}"


def _size(request: str, steps: list[Step], start: PoseState, poses: list[PoseState],
          earlier: list[Command]) -> str | None:
    if not sizes(request):
        known = any(sizes(c.words) or any(s.args for s in c.steps or ()) for c in earlier)
        if not known and not _BACK.search(request) and not re.search(r"\d", request) and \
                any(s.name in (*MOVES, "mu", "md") for s in steps):
            return "neither the request nor an earlier command says how far or how big: ask for that instead"
        return None
    request = _RULED_OUT.sub("", request)
    flown = {"deg": _amounts(steps, _TURNS), "s": _amounts(steps, ("hv",)),
             "m": _amounts(steps, ("mf", "mb", "ml", "mr", "mu", "md"))}
    flown["m"] |= {size for s in steps if s.name == "near" for size in (*s.args, NEAR_STOPS_M)}
    flown["m"] |= {abs(v) for s in steps if s.name == "go" for v in (*s.args, math.hypot(*s.args))}
    flown["m"] |= {start.z} | {pose.z for pose in poses} | {abs(pose.z - start.z) for pose in poses}
    flown["m"] |= {math.dist((pose.x, pose.y), spot) for pose in poses for spot in ((0.0, 0.0), (start.x, start.y))}
    around = {sides * length / math.pi for _, sides, length in polygons(steps)}
    flown["m"] |= around | {width / 2 for width in around}
    for match in _TO_HEIGHT.finditer(request):
        height = _SIZE.match(request, match.end())
        if height is None or _LEVEL.match(request, height.end()):
            continue
        for value, unit, words in sizes(height.group()):
            if unit == "m" and all(abs(pose.z - value) > 0.05 for pose in poses):
                return (f"the request says to a height of {words}, and it is never at that height: "
                        "mu and md take the change of height")
    for value, unit, words in sizes(request):
        if not any(abs(value - v) <= (0.03 if unit == "m" else 1.5) for v in flown[unit]):
            return f"the request says {words}, and nothing in it is that"
    return None


def _amounts(steps: list[Step], names) -> set[float]:
    """Each amount of the steps called one of `names`, and what those of one kind in a row and in all add up to."""
    out = set()
    for name in names:
        row = total = 0.0
        for step in steps:
            amount = abs(step.args[0]) if step.name == name else 0.0
            row, total = (row + amount if amount else 0.0), total + amount
            out |= {amount, row, total}
    return out


def _each(request: str, steps: list[Step]) -> str | None:
    if _EACH.search(request) and _WAIT.search(request) and sum(step.name == "hv" for step in steps) == 1:
        return ("it stops once, and the request asks for a stop each time: put hv inside the loop, as in "
                "4{mf(1);hv(2);tcw(90)}")
    return None


def doubt(task: str, steps: list[Step], start: PoseState, history: list[dict], envelope: Envelope) -> str | None:
    """Why a plan that can be flown may not be the one asked for, or None."""
    earlier, request = earlier_commands(history), task
    if earlier and earlier[-1].asked:  # the task answers a question about the request before it
        request = f"{earlier.pop().words}. {task}"
    request = request.replace("\u2019", "'").replace("\u00b0", " degrees")
    if not request.isascii():  # the words above are English
        return None
    poses = _poses(steps, start, envelope)
    found = (_landing(request, steps, start, poses, earlier), _return(request, steps, start, poses),
             _direction(request, steps, start, poses), _towards(request, steps), _looks(request, steps),
             _side(request, steps, earlier), _shape(request, steps),
             _each(request, steps), _size(request, steps, start, poses, earlier))
    return "; ".join(filter(None, found)) or None


def strays(recovery: list[Step], rest: list[Step], start: PoseState, envelope: Envelope) -> str | None:
    """Why a plan that recovers from a failed step does not finish the plan: `rest` is what was left of it.
    None if it does, if it only lands, or if the rest itself cannot be flown from here."""
    if all(step.name in ("ld", "rtl", "l") for step in recovery):
        return None
    try:
        want, got = check_plan(rest, start, envelope).final, check_plan(recovery, start, envelope).final
    except PlanError:
        return None
    flown = lambda steps: sum(math.hypot(*step.args) for step in steps if step.name in (*MOVES, "mu", "md"))
    turned = abs((want.yaw - got.yaw + 180) % 360 - 180)
    if math.dist((want.x, want.y, want.z), (got.x, got.y, got.z)) <= NEAR_M and turned <= 10 \
            and want.flying == got.flying and abs(flown(rest) - flown(recovery)) <= NEAR_M:
        return None
    return ("it does not end where the rest of the request does: fly `still_to_fly_of_it`, then all of "
            "`steps_not_flown_yet`, and nothing that is done already")
