"""`find(backpack,bottle)`: turn on the spot until the camera sees the thing, then face it.

One circle looks for everything named. The first thing named wins as soon as it is seen; the others are only
remembered, and the drone turns back to one of them if the circle ends without the first. Nothing is found on one
picture: the drone turns to face what it saw and has to see it again. Then an LLM that sees pictures is asked if it
is what the operator wants (vision/judge.py): a red bottle is not "blue bottle", and the circle goes on.

It only turns. Only `near` flies towards what was found (approach.py), and only when the operator asks for that.
"""
from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import TYPE_CHECKING, Callable

from drone_harness.drone.driver import DroneError
from drone_harness.vision.distance import USUAL_M, distance_m
from drone_harness.vision.eyes import SEEN, SURE, Look, Sight
from drone_harness.vision.judge import Verdict
from drone_harness.vision.things import a_thing, names_for, thing_in

if TYPE_CHECKING:
    from drone_harness.drone.driver import TelloDriver

LOOKS = 8                # pictures in a circle
STEP_DEG = 360 / LOOKS   # less than the camera's view (vision.eyes.VIEW_DEG), so neighbours overlap
CENTRE_DEG = 4.0         # a thing this near the middle needs no turn
FACING_DEG = 10.0        # as near the middle as "facing it" means
TURNS = 3                # tries at a turn: where it faces is known, so it can turn again from wherever one ended
CHECKS = 3               # pictures to see it again in
SAME_DEG = 8.0           # sights of a kind nearer to each other than this are one thing


class Stopped(Exception):
    """The operator stopped the search, or a turn ended it."""

    def __init__(self, result=None):
        super().__init__("stopped")
        self.result = result


@dataclass(frozen=True)
class Found:
    wanted: str              # as the plan names it: "blue bottle"
    sight: Sight
    verdict: Verdict | None  # None: there is nobody to ask
    heading: float           # to it, in degrees clockwise of the takeoff heading


@dataclass(frozen=True)
class Target:
    """What the last search of a flight faced, for a `near` that follows, in the same plan or a later one."""
    wanted: str
    heading: float           # to it, in degrees clockwise of the takeoff heading
    tall: float | None = None  # metres, if flying towards it has shown that it is smaller than usual


def _wrap(deg: float) -> float:
    return (deg + 180) % 360 - 180


def list_things(names) -> str:
    """"a backpack or a bottle"."""
    names = [a_thing(name) for name in names]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


class Search:
    """One search. `turn(degrees, last)` turns the drone; if that went wrong for good, or on the `last` try, it
    raises, and before that it answers False. `heading()` is where it faces, in degrees clockwise of the takeoff heading."""

    def __init__(self, drone: TelloDriver, wanted: tuple[str, ...], cancel: threading.Event, emit: Callable[..., None],
                 turn: Callable[[float, bool], bool], heading: Callable[[], float]):
        self.drone, self.wanted, self.cancel, self.emit = drone, wanted, cancel, emit
        self.turn, self.heading = turn, heading
        self.things = {each: thing_in(each) for each in wanted}  # as the model calls them: "blue bottle" is "bottle"
        self.known_as = {each: names_for(thing, tuple(self.things.values())) for each, thing in self.things.items()}
        self.looks = 0
        self.rejected: list[dict] = []  # what was seen, and is not what was wanted

    def run(self) -> Found | None:
        """What was found, with the drone facing it, or None after a whole circle."""
        self._open_eyes()
        with self.drone.eyes.hunting():
            return self._circle()

    def _open_eyes(self):
        eyes = self.drone.eyes
        if eyes is None:
            raise DroneError("There is no camera to look with")
        eyes.open()
        problem = eyes.wait_ready(self.cancel)
        if self.cancel.is_set():
            raise Stopped
        if problem:
            raise DroneError(f"The search could not start: {problem}")

    def _circle(self) -> Found | None:
        start, first = self.heading(), self.wanted[0]
        others: dict[str, list[tuple[float, Sight]]] = {each: [] for each in self.wanted[1:]}  # where they were seen
        for n in range(LOOKS):
            self._face(start + n * STEP_DEG)
            here, look, _ = self._look(n + 1)
            for sight in self._candidates(first, look, here):
                if not self._was_rejected(first, here + sight.bearing) and (
                        found := self._confirm(first, here + sight.bearing)):
                    return found
            for each, seen in others.items():
                seen += [(here + sight.bearing, sight) for sight in self._candidates(each, look, here)]
        for each, seen in others.items():
            for heading, _ in sorted(seen, key=lambda at: -at[1].confidence):
                if not self._was_rejected(each, heading) and (found := self._confirm(each, heading)):
                    return found
        return None

    def _was_rejected(self, wanted: str, heading: float) -> bool:
        return any(r["wanted"] == wanted and abs(_wrap(r["heading_deg"] - heading)) <= SAME_DEG for r in self.rejected)

    def _candidates(self, wanted: str, look: Look, here: float, least: float = SEEN) -> list[Sight]:
        """What may be `wanted` in a picture taken facing `here`, the likeliest first, and each thing once."""
        kept: list[Sight] = []
        for sight in look.named(self.known_as[wanted], least):
            if not self._was_rejected(wanted, here + sight.bearing) and all(
                    abs(sight.bearing - other.bearing) > SAME_DEG for other in kept):
                kept.append(sight)
        return kept

    def _face(self, heading: float):
        for left in reversed(range(TURNS)):
            turn = _wrap(heading - self.heading())
            if abs(turn) < CENTRE_DEG:
                break
            done = self.turn(turn, not left)
            if self.cancel.is_set():
                raise Stopped
            if done:  # as near as a turn gets
                break

    def _look(self, number: int | None, again: tuple[str, float] | None = None) -> tuple[float, Look, Sight | None]:
        """One picture, the heading it was taken at, and what it shows of the things wanted. `number` is its place in
        the circle, None for a second look `again` at a thing: its name in the plan and the heading it was seen at."""
        wanted = [again[0]] if again else list(self.wanted)
        here = self.heading()
        look = self.drone.eyes.look(self.cancel, lambda look: self._rank(look, wanted, here), 1 + SURE)
        if self.cancel.is_set():
            raise Stopped
        if look is None:
            raise DroneError(f"The search stopped: {self.drone.eyes.trouble()}")
        here = self.heading()
        self.looks += 1
        each, seen = None, None
        for each in wanted:
            if sights := self._candidates(each, look, here, SURE if again else SEEN):
                seen = min(sights, key=lambda s: abs(_wrap(here + s.bearing - again[1]))) if again else sights[0]
                break
        name = self.things[each] if seen else None
        names = list(dict.fromkeys(self.things[each] for each in wanted))
        self.emit("find.look", image=look.jpeg, look=number, of=LOOKS, heading=round(here), check=number is None,
                  things=names, seen=name, seen_as=seen.name if seen else None,
                  confidence=round(seen.confidence, 2) if seen else None,
                  box=[round(v, 4) for v in seen.box] if seen else None,
                  distance_m=round(away, 2) if (away := self.away(each, seen)) else None,
                  summary=(f"Saw {a_thing(name)} ({seen.confidence:.0%})" if seen else f"No {' or '.join(names)}") + f" at {round(here)}°")
        return here, look, seen

    def away(self, wanted: str, sight: Sight | None) -> float | None:
        """About how far off it is, in metres, if things of its kind have a usual height."""
        return distance_m(sight.box, USUAL_M.get(self.things[wanted])) if sight else None

    def _rank(self, look: Look, wanted: list[str], here: float) -> float:
        """How much a picture shows of what is wanted: the first of `wanted` counts for more than any other."""
        first, *others = [s[0].confidence if (s := self._candidates(each, look, here)) else 0.0 for each in wanted]
        return 1 + first if first else max(others, default=0.0)

    def _confirm(self, wanted: str, heading: float) -> Found | None:
        """Face what was seen, see it again, and ask if it is what is wanted. None if the last picture does not show
        it, or if it is something else."""
        for _ in range(CHECKS):
            self._face(heading)
            here, look, sight = self._look(None, (wanted, heading))
            if sight:
                heading = here + sight.bearing
                if abs(sight.bearing) <= FACING_DEG:
                    break
        if sight is None:
            return None
        verdict = self._ask(wanted, look, sight, heading)
        if verdict is not None and verdict.fits is False:
            self.rejected.append({"wanted": wanted, "heading_deg": round(_wrap(heading)), "what": verdict.what,
                                  "by": verdict.by})
            return None
        if abs(sight.bearing) > FACING_DEG:  # seen, but still to the side
            self._face(heading)
        return Found(wanted, sight, verdict, heading)

    def _ask(self, wanted: str, look: Look, sight: Sight, heading: float) -> Verdict | None:
        """The second opinion, with the drone hovering meanwhile."""
        judge = getattr(self.drone.eyes, "judge", None)
        if judge is None:
            return None
        verdict = judge(look.jpeg, sight.box, a_thing(self.things[wanted]), wanted, self.cancel)
        if self.cancel.is_set():
            raise Stopped
        said = {True: f"{verdict.by}: yes, {a_thing(wanted)}", False: f"{verdict.by}: not {a_thing(wanted)}",
                None: f"Nobody checked if it is {a_thing(wanted)} ({verdict.problem})"}[verdict.fits]
        self.emit("find.verdict", wanted=wanted, fits=verdict.fits, what=verdict.what, by=verdict.by, model=verdict.model,
                  latency_ms=verdict.ms, problem=verdict.problem, heading=round(_wrap(heading)),
                  summary=said + (f". It sees: {verdict.what}" if verdict.what else ""))
        return verdict
