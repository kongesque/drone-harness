"""The second opinion on what YOLO found: a model that understands pictures is asked if it is what the operator wants.

YOLO knows 80 names. It sees "a bottle" fast and knows where it is, but not that it is the blue one, or one to drink
from, and it calls a backpack a handbag. So once the drone faces what it found, the part of the picture around it goes to a
vision LLM with the operator's words. The answer never moves the drone: it only says whether this is the thing.

YOLO also misses things that are plain to see, a bottle before a mirror, say. So while the drone turns on, the same LLM is shown
each whole picture of the search (`glance`). Where it sees the thing, the drone turns back to look again.
"""
from __future__ import annotations

import base64
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from io import BytesIO
import logging
import math
import queue
import re
import threading
import time

from .colour import colours_differ
from .things import AFTER, all_named_in, thing_in

BACKUP_S = 2.5      # no answer by now (0.7 s is usual): the next model is asked too, and the first answer counts
LIMIT_S = 8.0       # and without any by now, what YOLO saw stands, unchecked
AROUND = 2.5        # the side of the part shown, in sizes of the thing: with what it stands on and next to
LEAST = 0.4         # but at least this much of the picture's height
SIDE = 768          # pixels
MAX_TOKENS = 60
WHAT_LENGTH = 100
LOGGER = logging.getLogger(__name__)

# "In the middle" and a crop, not the whole picture: with that, both models also judged a red pillow or the wrong one
# of two things. A frame drawn round the thing would add a colour to what is asked about. Shades do not count, and are left out of
# the question: DeepSeek called the same blue bottle dark when a light blue one was asked for, and bright when it was a dark one. It says first what it
# sees: the other way round it called a backpack "yes, a suitcase: a grey backpack" in 5 of 56 answers, and in none like this.
QUESTION = """A small drone took this picture in a room. In the middle of it is what may be {thing}.
The operator asked the drone to find: {wanted}
Answer with two lines:
1: what the thing in the middle is, with its colour and what it stands on or next to, in at most 12 words
2: yes or no: is that what the operator asked for? Say no if its kind, colour or place is plainly another one. \
Ignore whether it is light, dark or bright, and what it is made of: the picture does not tell."""


# Of 137 simulated views, DeepSeek pointed at the thing in all 14 that had it, and at nothing in the others.
GLANCE = """A small drone took this picture in a room. The operator asked it to find: {wanted}
Is it in this picture? Say yes only if you clearly see it, with the colour, kind and place asked for.
Answer with one line: `no`, or `yes` and where its middle is, from 0 at the left edge to 100 at the right, and from 0 at \
the top to 100 at the bottom, as in `yes 35 60`"""


@dataclass(frozen=True)
class Viewer:
    """A model that takes pictures. `client` has the OpenAI client's `chat.completions.create(...)`."""
    name: str    # as the operator knows it: "DeepSeek"
    model: str
    client: object
    scans: bool = True  # whether it is to be shown whole pictures


@dataclass(frozen=True)
class Verdict:
    """`fits` is whether it is the thing wanted, None if no model answered. `what` is what the model saw, in its words."""
    fits: bool | None
    what: str = ""
    by: str = ""
    model: str = ""
    ms: int = 0
    problem: str = ""


class Glance:
    """What a model says of a whole picture, once it has: `at` is where in it the thing is, from 0 to 1, None if it is not there."""

    def __init__(self, by: str, model: str):
        self.by, self.model, self.at, self.problem, self.ms = by, model, None, "", 0
        self.done = threading.Event()


def part_around(jpeg: bytes, box: tuple[float, float, float, float]) -> bytes:
    """The square of a picture with the thing in `box` in its middle. What is beyond the picture's edges is grey."""
    from PIL import Image

    with Image.open(BytesIO(jpeg)) as opened:
        picture = opened.convert("RGB")
    wide, high = picture.size
    left, top, right, bottom = box[0] * wide, box[1] * high, box[2] * wide, box[3] * high
    side = min(max(AROUND * max(right - left, bottom - top), LEAST * high), wide, high)
    x, y = (left + right - side) / 2, (top + bottom - side) / 2
    part = Image.new("RGB", (round(side), round(side)), (128, 128, 128))
    part.paste(picture, (-round(x), -round(y)))
    part.thumbnail((SIDE, SIDE))
    with BytesIO() as out:
        part.save(out, format="JPEG", quality=88)
        return out.getvalue()


def read_answer(text: str) -> tuple[bool, str]:
    """(whether it fits, what it is) from the two lines. ValueError if neither says yes or no."""
    lines = [re.sub(r"^[12]\s*[:.)]\s*", "", line) for line in map(lambda line: line.strip(" \t*`"), text.splitlines()) if line]
    said = next((match for line in reversed(lines) if (match := re.match(r"\W*(yes|no)\b\W*(.*)", line, re.I))), None)
    if said is None:
        raise ValueError(f"the answer was not yes or no: {text[:60]!r}")
    what = next((line for line in lines if line != said.string), said.group(2))
    what = " ".join(what.split()).strip(" .\"'")
    what = re.sub(r"^(?:it is |it's |this is )?(?:an? |the )?", "", what, flags=re.I)
    return said.group(1).lower() == "yes", (what if what[1:2].isupper() else what[:1].lower() + what[1:])[:WHAT_LENGTH]


_SHADE = re.compile(r"\b(?:light|dark|bright|pale|deep)(?:er)?[\s-]+(?=(?:red|orange|yellow|green|blue|purple|violet|pink|brown|gr[ea]y)\b)", re.I)


def without_shade(wanted: str) -> str:
    """ "dark blue bottle" is a "blue bottle": what a room's light makes of a colour is not what the operator knows it as."""
    return _SHADE.sub("", wanted)


def contradicts(wanted: str, what: str) -> bool:
    """Whether what a model says it sees is plainly not what is wanted, whatever else it says: small models say "yes, a red
    bottle" when a yellow one was asked for."""
    kind, itself = thing_in(wanted), all_named_in(AFTER.split(what, maxsplit=1)[0])  # not what it stands on
    return bool(kind and itself) and kind not in all_named_in(what) or colours_differ(wanted, what)


def read_glance(text: str) -> tuple[float, float] | None:
    """Where the thing is, or None for "no". ValueError if it is neither."""
    said = re.match(r"\W*yes\W+(\d{1,3})\D+(\d{1,3})\b", text, re.I)
    if said and max(int(said[1]), int(said[2])) <= 100:
        return int(said[1]) / 100, int(said[2]) / 100
    if re.match(r"\W*no\b", text, re.I):
        return None
    raise ValueError(f"the answer was not yes or no: {text[:60]!r}")


class Judge:
    """Asks the first of `viewers`, and each next one if the ones before fail or are slow. `heard` is told of every
    request's end: (viewer, milliseconds, the response or the error)."""

    def __init__(self, viewers: Iterable[Viewer], heard: Callable[[Viewer, int, object], None] = lambda *a: None):
        self.viewers, self.heard = list(viewers), heard

    def __call__(self, jpeg: bytes, box: tuple[float, float, float, float], thing: str, wanted: str,
                 cancel: threading.Event) -> Verdict:
        """Whether what is in `box`, which YOLO takes for `thing` ("a bottle"), is what the operator wants
        ("blue bottle"). Returns at once when `cancel` is set."""
        if not self.viewers:
            return Verdict(None, problem="no model that sees pictures is set up")
        started = time.monotonic()
        messages = self._message(QUESTION.format(thing=thing, wanted=without_shade(wanted)), part_around(jpeg, box))
        answers: queue.SimpleQueue = queue.SimpleQueue()
        waiting, asked, problem = 0, 0, ""
        next_at = started
        while not cancel.is_set():
            now = time.monotonic()
            if now >= started + LIMIT_S:
                problem = problem or "no answer in time"
                break
            if asked < len(self.viewers) and (now >= next_at or not waiting):
                viewer = self.viewers[asked]
                threading.Thread(target=self._ask, args=(viewer, messages, answers), name="second-opinion",
                                 daemon=True).start()
                asked, waiting, next_at = asked + 1, waiting + 1, now + BACKUP_S
            try:
                viewer, answer, error = answers.get(timeout=0.05)
            except queue.Empty:
                continue
            if error is None:
                fits, what = answer
                return Verdict(fits and not contradicts(wanted, what), what, viewer.name, viewer.model, int((time.monotonic() - started) * 1000))
            waiting, problem = waiting - 1, f"{viewer.name}: {error}"
            LOGGER.warning("No second opinion from %s: %s", viewer.name, error)
            if not waiting and asked == len(self.viewers):
                break
        return Verdict(None, problem=problem, ms=int((time.monotonic() - started) * 1000))

    def glance(self, jpeg: bytes, wanted: str) -> Glance | None:
        """Ask the first model that `scans` if what the operator wants is in a whole picture, without waiting for it."""
        viewer = next((each for each in self.viewers if each.scans), None)
        if viewer is None:
            return None
        glance = Glance(viewer.name, viewer.model)

        def ask():
            started = time.monotonic()
            answer, error = self._complete(viewer, self._message(GLANCE.format(wanted=without_shade(wanted)), jpeg), read_glance)
            glance.at, glance.problem = answer, str(error or "")
            glance.ms = int((time.monotonic() - started) * 1000)
            glance.done.set()
        threading.Thread(target=ask, name="glance", daemon=True).start()
        return glance

    @staticmethod
    def _message(question: str, jpeg: bytes) -> list[dict]:
        return [{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode()}"}}]}]

    def _ask(self, viewer: Viewer, messages: list[dict], answers: queue.SimpleQueue):
        answers.put((viewer, *self._complete(viewer, messages, read_answer)))

    def _complete(self, viewer: Viewer, messages: list[dict], read: Callable) -> tuple:
        """(what `read` makes of the answer, None), or (None, the error)."""
        started, response = time.monotonic(), None
        try:
            response = viewer.client.chat.completions.create(
                model=viewer.model, messages=messages, temperature=0, max_tokens=MAX_TOKENS, timeout=LIMIT_S,
                extra_body={"thinking": {"type": "disabled"}})
            answer, error = read(response.choices[0].message.content or ""), None
        except Exception as exc:  # whatever is wrong with a service, the search goes on
            answer, error = None, exc
        self.heard(viewer, math.ceil((time.monotonic() - started) * 1000), error or response)
        return answer, error
