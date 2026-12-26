"""`near`: fly up to what the last `find` faced, and stop about a metre before it.

There is no sensor that looks ahead, so the pictures say how far it still is (vision/distance.py), and the TT does not
fly the distance it is told: moves of 1 m were taped at 0.19 to 0.89 m. So no move is trusted. Each is at most half of what
is left, and only a new picture says how far the next may go. A move of twice its length still ends before the thing.

It sees only the thing. Something else in the way, below the picture or made of glass, it does not see.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median_low
import threading
from typing import Callable

from drone_harness.drone.driver import MIN_MOVE_M, DroneError, LowBattery, NoReply, TelloDriver
from drone_harness.flight.dsl import NEAR_REACH_M
from drone_harness.flight.search import CENTRE_DEG, FACING_DEG, Search, Stopped, Target
from drone_harness.vision.distance import ALIVE, USUAL_M, cut_off, distance_m, nearest_seen_m
from drone_harness.vision.eyes import CLOSE_SEEN, SEEN, SURE, Look, Sight
from drone_harness.vision.judge import Verdict
from drone_harness.vision.things import CLOSE_ALIKE, a_thing

STOP_M = 1.0             # as near as it goes
REACH_M = NEAR_REACH_M   # as far as one `near` flies in all
STEP_M = 0.5             # the longest move
ASIDE_DEG = 15.0         # further than this from where it should be, it is another thing
MEASURED = 3             # pictures that a distance is taken from: the middle one
PICTURES = 7             # to get them from
MOVED_PART = 0.2         # two moves in a row that brought it nearer by less than this part of them: something is wrong
LOST_MOVES = 3           # in a row that got no answer, or a no, and that no picture shows

# Why it ended before STOP_M. The first four are as near as it may go; after the others something is wrong.
VIEW, REACH, AREA, NEAR = "picture", "reach", "area", "near"
LOST, STUCK, PERSON, UNKNOWN, WRONG = "lost", "stuck", "person", "unknown", "wrong"


@dataclass(frozen=True)
class Place:
    """The thing as seen from one stop."""
    look: Look
    sight: Sight
    heading: float           # to it, in degrees clockwise of the takeoff heading
    away: float | None       # metres; None if the picture cuts it off


@dataclass(frozen=True)
class Arrival:
    ended: str               # NEAR when it is as near as wanted, or why it stopped before
    why: str = ""            # the same in words, for one that went wrong
    away: float | None = None
    verdict: Verdict | None = None

    @property
    def ok(self) -> bool:
        return self.ended in (NEAR, VIEW, REACH, AREA)


class Approach(Search):
    """One approach. `turn` and `heading` are as for a Search; `pause` is how long to wait after a refused move."""

    def __init__(self, drone: TelloDriver, target: Target, tall: float | None, cancel: threading.Event,
                 emit: Callable[..., None], turn: Callable[[float, bool], bool], heading: Callable[[], float],
                 pause: float = 1.0):
        super().__init__(drone, (target.wanted,), cancel, emit, turn, heading)
        self.target, self.thing, self.pause = target, self.things[target.wanted], pause
        self.tall = tall or USUAL_M.get(self.thing)
        self.names = self.known_as[target.wanted]
        self.first: float | None = None                 # how far it was at first
        self.stops: list[tuple[float, float]] = []      # at each stop: metres flown so far as asked, and how far it is
        self.flown, self.moves = 0.0, 0
        self.unsure = 0.0                               # metres of a move that got no reply, until the next picture
        self.toward = target.heading                    # where it was seen last

    def run(self) -> Arrival:
        if self.thing in ALIVE:
            return Arrival(UNKNOWN, f"the drone does not fly towards {a_thing(self.thing)}")
        if not self.tall:
            return Arrival(UNKNOWN, f"nobody told it how tall {a_thing(self.target.wanted)} is, and without that "
                                    "it cannot tell the distance")
        self._open_eyes()
        with self.drone.eyes.hunting(close=(*self.names, *CLOSE_ALIKE.get(self.thing, ()))):
            self._face(self.toward)
            return self._fly_up()

    def _fly_up(self) -> Arrival:
        place, silent = self._locate(), 0
        while True:
            if isinstance(place, Arrival):
                return place
            if place.away is None:
                return self._end(VIEW, place) if self.stops else Arrival(
                    UNKNOWN, f"the picture cuts off {a_thing(self.target.wanted)}, so its distance cannot be told")
            self.stops.append((self.flown, place.away))
            left = place.away - STOP_M
            if left < MIN_MOVE_M:
                return self._end(NEAR, place)
            if self._stuck():
                return Arrival(STUCK, f"two moves did not bring it nearer to {a_thing(self.target.wanted)}, still "
                                      f"about {place.away:.1f} m away", place.away)
            step, ended = self._step(place, left)
            if step is None:
                return self._end(ended, place)
            if abs(place.sight.bearing) > CENTRE_DEG:
                self._face(place.heading)
                if abs(place.sight.bearing) > FACING_DEG:  # a turn that large deserves another look before a move
                    self.stops.pop()
                    place = self._locate()
                    continue
            start = self.drone.position()
            silent = 0 if self._move(step) else silent + 1
            if silent == LOST_MOVES:
                raise DroneError("The drone stopped on the way: it does not answer to its moves")
            was, place = place, self._locate(step)
            if self.unsure and isinstance(place, Place) and place.away is not None:
                silent = 0 if self._settle(start, was.away - place.away) else silent
            self.unsure = 0.0

    def _step(self, place: Place, left: float) -> tuple[float | None, str]:
        """How far to fly next, in metres, or None and why no further."""
        room = {VIEW: place.away - nearest_seen_m(place.sight.box, place.away), REACH: REACH_M - self.flown}
        for ended, most in room.items():
            if most < MIN_MOVE_M - 1e-6:
                return None, ended
        step = min(max(left / 2, MIN_MOVE_M), STEP_M, *room.values())
        step = max(MIN_MOVE_M, math.floor(step * 100 + 1e-6) / 100)
        if not self.drone.in_area(step):
            if not self.drone.in_area(MIN_MOVE_M):
                return None, AREA
            step = MIN_MOVE_M
        return step, ""

    def _move(self, step: float) -> bool:
        """Fly forward. False if the drone gave no answer or refused: the next picture shows whether it flew, so the
        move is never just sent again."""
        if self.cancel.is_set():
            raise Stopped
        try:
            self.drone.move("forward", step)
        except LowBattery:
            raise
        except DroneError as exc:
            if self.cancel.is_set():
                raise Stopped from exc
            if not self.drone.flying:
                raise
            self.drone.stay_awake()
            if isinstance(exc, NoReply):  # it may have flown
                self.flown, self.moves, self.unsure = self.flown + step, self.moves + 1, step
            else:
                self.cancel.wait(self.pause)
            return False
        if self.cancel.is_set():  # held: the driver came back from a move that was cut short
            raise Stopped
        self.flown, self.moves = self.flown + step, self.moves + 1
        return True

    def _settle(self, start: tuple[float, float], gained: float) -> bool:
        """Whether a move without a reply was flown. It was counted as flown, and by the driver as not: the picture
        knows better."""
        flew = gained >= self.unsure / 2
        if not flew:
            self.flown, self.moves = self.flown - self.unsure, self.moves - 1
        gained, yaw = max(0.0, gained), math.radians(self.heading())
        self.drone.set_position_estimate(start[0] + gained * math.cos(yaw), start[1] + gained * math.sin(yaw))
        return flew

    def _stuck(self) -> bool:
        if len(self.stops) < 3:
            return False
        (before, was), (now, away) = self.stops[-3], self.stops[-1]
        return was - away < MOVED_PART * (now - before)

    # ---- where it is ------------------------------------------------------------------------------------
    def _locate(self, step: float = 0.0) -> Place | Arrival:
        """The thing as seen from here, after a move of `step`, or why the drone goes no further."""
        here, places, look = self.heading(), [], None
        for number, look in enumerate(self.drone.eyes.looks(self.cancel), start=1):
            if place := self._place(look, here, step):
                places.append(place)
            if len(places) == MEASURED or number == PICTURES:
                break
        if self.cancel.is_set():
            raise Stopped
        if look is None:
            raise DroneError(f"The drone stopped on the way: {self.drone.eyes.trouble()}")
        self.looks += 1
        # One poor sight is none.
        if not places or max(p.sight.confidence for p in places) < (CLOSE_SEEN if len(places) > 1 else SEEN):
            self._show(look, None)
            return Arrival(LOST, f"it no longer sees {a_thing(self.target.wanted)}")
        whole = [place for place in places if place.away is not None]
        if len(whole) * 2 >= len(places):
            middle = median_low([place.away for place in whole])
            place = next(place for place in whole if place.away == middle)
        else:
            place = next(place for place in places if place.away is None)
        self.first = place.away if self.first is None else self.first
        self.toward = place.heading
        self._show(place.look, place)
        if self._person_before(place):
            return Arrival(PERSON, f"a person is in the way to {a_thing(self.target.wanted)}", place.away)
        return place

    def _place(self, look: Look, here: float, step: float) -> Place | None:
        """The thing in one picture: of what has a name it may have, what is nearest to where it should be, and is
        about as far away as it should be."""
        expected = self.stops[-1][1] if self.stops else None
        names = self.names if expected is None else (*self.names, *CLOSE_ALIKE.get(self.thing, ()))
        found = []
        for sight in look.named(names, SEEN if expected is None else CLOSE_SEEN):
            aside = abs((here + sight.bearing - self.toward + 180) % 360 - 180)
            away = distance_m(sight.box, self.tall)
            fits = expected is None or away is None or 0.8 * (expected - 2 * step) <= away <= 1.25 * expected
            if aside <= ASIDE_DEG and fits:
                found.append((aside, Place(look, sight, here + sight.bearing, away)))
        return min(found, key=lambda each: each[0])[1] if found else None

    @staticmethod
    def _person_before(place: Place) -> bool:
        """Whether someone stands in the way: across the middle of the picture, and reaching lower in it than the
        thing does, so not behind it."""
        return any(s.name == "person" and s.confidence >= SURE and s.box[0] < 0.6 and s.box[2] > 0.4
                   and s.box[3] > place.sight.box[3] for s in place.look.sights)

    def _show(self, look: Look, place: Place | None):
        sight = place and place.sight
        away = place and place.away
        if sight:
            said = f"{a_thing(self.target.wanted)[:1].upper()}{a_thing(self.target.wanted)[1:]} " + (
                f"about {away:.1f} m away" if away else "too near to measure")
        else:
            said = f"No {self.target.wanted}"
        self.emit("find.look", image=look.jpeg, look=self.looks, of=0, heading=round(self.heading()), check=False,
                  things=[self.thing], seen=self.thing if sight else None, seen_as=sight.name if sight else None,
                  confidence=round(sight.confidence, 2) if sight else None,
                  box=[round(v, 4) for v in sight.box] if sight else None,
                  distance_m=round(away, 2) if away else None, summary=said)

    def _end(self, ended: str, place: Place) -> Arrival:
        """Stopped where it should. From near by, the vision LLM sees more of it than when it was found."""
        away = place.away if place.away is not None else self.stops[-1][1]
        if abs(place.sight.bearing) > FACING_DEG and place.away is not None:
            self._face(place.heading)
        verdict = self._ask(self.target.wanted, place.look, place.sight, place.heading) if self.moves else None
        if verdict is not None and verdict.fits is False:
            seen = f": it sees {verdict.what}" if verdict.what else ""
            return Arrival(WRONG, f"from near by, {verdict.by} says this is not {a_thing(self.target.wanted)}{seen}", away, verdict)
        return Arrival(ended, away=away, verdict=verdict)
