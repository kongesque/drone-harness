"""The second opinion on what YOLO found: a model that understands pictures is asked if it is what the operator wants.

YOLO knows 80 names. It sees "a bottle" fast and knows where it is, but not that it is the blue one, or one to drink
from, and it calls a backpack a handbag. So once the drone faces what it found, the part of the picture around it goes to a
vision LLM with the operator's words. The answer never moves the drone: it only says whether this is the thing.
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

BACKUP_S = 2.5      # no answer by now (0.7 s is usual): the next model is asked too, and the first answer counts
LIMIT_S = 8.0       # and without any by now, what YOLO saw stands, unchecked
AROUND = 2.5        # the side of the part shown, in sizes of the thing: with what it stands on and next to
LEAST = 0.4         # but at least this much of the picture's height
SIDE = 768          # pixels
MAX_TOKENS = 60
WHAT_LENGTH = 100
LOGGER = logging.getLogger(__name__)

# "In the middle" and a crop, not the whole picture: with that, both models also judged a red pillow or the wrong one
# of two things. A frame drawn round the thing would add a colour to what is asked about. Shades do not count: DeepSeek called
# the same blue bottle dark when a light blue one was asked for, and bright when it was a dark one.
QUESTION = """A small drone took this picture in a room. In the middle of it is what may be {thing}.
The operator asked the drone to find: {wanted}
Is the thing in the middle what the operator asked for? Say no if its kind, colour or place is plainly another one. \
Ignore whether it is light, dark or bright, and what it is made of: the picture does not tell.
Answer with two lines:
1: yes or no
2: what the thing in the middle is, with its colour and what it stands on or next to, in at most 12 words"""


@dataclass(frozen=True)
class Viewer:
    """A model that takes pictures. `client` has the OpenAI client's `chat.completions.create(...)`."""
    name: str    # as the operator knows it: "DeepSeek"
    model: str
    client: object


@dataclass(frozen=True)
class Verdict:
    """`fits` is whether it is the thing wanted, None if no model answered. `what` is what the model saw, in its words."""
    fits: bool | None
    what: str = ""
    by: str = ""
    model: str = ""
    ms: int = 0
    problem: str = ""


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
    """(whether it fits, what it is) from the two lines. ValueError if the first says neither yes nor no."""
    lines = [line.strip(" \t*`") for line in text.strip().splitlines() if line.strip(" \t*`")]
    said = re.match(r"(?:1\s*[:.)]\s*)?\W*(yes|no)\b\W*(.*)", lines[0] if lines else "", re.I)
    if said is None:
        raise ValueError(f"the answer was not yes or no: {text[:60]!r}")
    what = lines[1] if len(lines) > 1 else said.group(2)
    what = " ".join(re.sub(r"^2\s*[:.)]\s*", "", what).split()).strip(" .\"'")
    what = re.sub(r"^(?:it is |it's |this is )?(?:an? |the )?", "", what, flags=re.I)
    return said.group(1).lower() == "yes", (what if what[1:2].isupper() else what[:1].lower() + what[1:])[:WHAT_LENGTH]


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
        picture = base64.b64encode(part_around(jpeg, box)).decode()
        messages = [{"role": "user", "content": [
            {"type": "text", "text": QUESTION.format(thing=thing, wanted=wanted)},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{picture}"}}]}]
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
                return Verdict(*answer, viewer.name, viewer.model, int((time.monotonic() - started) * 1000))
            waiting, problem = waiting - 1, f"{viewer.name}: {error}"
            LOGGER.warning("No second opinion from %s: %s", viewer.name, error)
            if not waiting and asked == len(self.viewers):
                break
        return Verdict(None, problem=problem, ms=int((time.monotonic() - started) * 1000))

    def _ask(self, viewer: Viewer, messages: list[dict], answers: queue.SimpleQueue):
        started, response = time.monotonic(), None
        try:
            response = viewer.client.chat.completions.create(
                model=viewer.model, messages=messages, temperature=0, max_tokens=MAX_TOKENS, timeout=LIMIT_S,
                extra_body={"thinking": {"type": "disabled"}})
            answer, error = read_answer(response.choices[0].message.content or ""), None
        except Exception as exc:  # whatever is wrong with a service, the search goes on
            answer, error = None, exc
        self.heard(viewer, math.ceil((time.monotonic() - started) * 1000), error or response)
        answers.put((viewer, answer, error))
