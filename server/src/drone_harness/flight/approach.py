"""`near`: fly up to what the last `find` faced, and stop about a metre before it.

There is no sensor that looks ahead, so the pictures say how far it still is (vision/distance.py), and the TT does not
fly the distance it is told: moves of 1 m were taped at 0.19 to 0.89 m. So no move is trusted. Each is at most half of what
is left, and only a new picture says how far the next may go. A move of twice its length still ends before the thing.

The camera hardly looks up and does not see what is right below. A thing whose top leaves the picture is climbed to. One whose
foot leaves it is measured on by what is left of it, and the drone goes down only if it never saw all of it.

It sees only the thing. Something else in the way, below the picture or made of glass, it does not see.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
from statistics import median_low
import threading
from typing import Callable

from drone_harness.drone.driver import MIN_MOVE_M, DroneError, LowBattery, NoReply, TelloDriver
from drone_harness.flight.dsl import NEAR_REACH_M
from drone_harness.flight.search import FACING_DEG, TURNS, Search, Stopped, Target
from drone_harness.vision.distance import ALIVE, EDGE, HIGHEST, USUAL_M, Whole, cut_off, distance_m, top_seen_m
from drone_harness.vision.eyes import CLOSE_SEEN, SEEN, SURE, VIEW_DEG, Look, Sight
from drone_harness.vision.judge import Verdict
from drone_harness.vision.things import CLOSE_ALIKE, a_thing, in_a_sentence

STOP_M = 1.0             # as near as it goes
REACH_M = NEAR_REACH_M   # as far as it flies for one request
STEP_M = 0.5             # the longest move
AIM_DEG = 6.0            # it turns towards a thing further from the middle than this. The next picture shows what is left
LEVEL_M = 0.6            # as far up or down as it goes to see all of the thing
LEVELS = 3               # in as many moves
CUT_M = 0.3              # one of them, with no telling how much of the thing is cut off
SUNK_M = 0.3             # this near to STOP_M, a thing whose foot was out of the picture already has gone below it, and is not lost
SPARE_M = 0.05           # more than is needed to see its top from STOP_M
LOW_M = 0.6              # not down to less than this above what is under the drone
ASIDE_DEG = 15.0         # further than this from where it should be, it is another thing
FURTHER = 1.15           # as many times as far as it was, it is another thing: a box is not measured better than this
MEASURED = 3             # pictures that a distance is taken from: the middle one
PICTURES = 7             # to get them from
MOVED_PART = 0.2         # two moves in a row that brought it nearer by less than this part of them: something is wrong
LOST_MOVES = 3           # in a row that got no answer, or a no, and that no picture shows

BESIDE = 0.15            # of the picture's width: a person this near to the way there is in the way
SIZED_M = 0.35           # once it has flown this far,
TOO_FAST = 1.35          # and came nearer by this many times what it flew, the thing is smaller than it was taken for

# Why it ended before STOP_M. The first four are as near as it may go; after the others something is wrong.
VIEW, REACH, AREA, NEAR = "picture", "reach", "area", "near"
LOST, STUCK, PERSON, UNKNOWN, WRONG = "lost", "stuck", "person", "unknown", "wrong"
PERSON_SAID = "I stopped because a person is in the way."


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
    said: str = ""           # `why` as the drone tells the operator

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
        self.whole: Whole | None = None                 # as it was last seen in full
        self.clear: Place | None = None                 # and that picture, which the LLM is asked about
        self.last: Place | None = None                  # where it was at the last stop
        self.levelled, self.levels = 0.0, 0             # metres and moves up or down
        self.resized = False                            # it turned out smaller than it was taken for
        self.unsure = 0.0                               # metres of a move that got no reply, until the next picture
        self.toward = target.heading                    # where it was seen last

    def run(self) -> Arrival:
        if self.thing in ALIVE:
            return Arrival(UNKNOWN, f"the drone does not fly towards {a_thing(self.thing)}",
                           said=f"I don't fly towards {a_thing(self.thing)}, so I stayed where I was.")
        if not self.tall:
            return Arrival(UNKNOWN, f"nobody told it how tall {a_thing(self.target.wanted)} is, and without that "
                                    "it cannot tell the distance",
                           said="I don't know how tall it is, so I can't tell how far away it is. Tell me its height and "
                                "I'll try again.")
        self._open_eyes()
        with self.drone.eyes.hunting(close=(*self.names, *CLOSE_ALIKE.get(self.thing, ()))):
            self._face(self.toward)
            return self._fly_up()

    def _fly_up(self) -> Arrival:
        place, silent, turns = self._locate(), 0, 0
        while True:
            if isinstance(place, Arrival):
                if place.ended == LOST and not self.stops and not self.levels and self._raise(
                        CUT_M if self.target.down < 0.5 else -CUT_M):  # from another height it may stand out better
                    place = self._locate()
                    continue
                return place
            wanted = a_thing(self.target.wanted)
            if place.away is None and self._level(place):
                place = self._locate()
                continue
            if place.away is None:
                return self._end(VIEW, place) if self.stops else Arrival(
                    UNKNOWN, f"the picture cuts off {wanted}, so its distance cannot be told",
                    said="I can't see all of it, so I can't tell how far away it is.")
            if self.stops and self.stops[-1][0] == self.flown:  # looked at again from the same place
                self.stops.pop()
            self.stops.append((self.flown, place.away))
            left = place.away - STOP_M
            if left < MIN_MOVE_M:
                return self._end(NEAR, place)
            if self._stuck():
                return Arrival(STUCK, f"two moves did not bring it nearer to {wanted}, still about {place.away:.1f} m away", place.away,
                               said=f"I stopped about {place.away:.1f} m away because my last two moves didn't get me closer.")
            if self._level(place):
                place = self._locate()
                continue
            step, ended = self._step(place, left)
            if step is None:
                return self._end(ended, place)
            if abs(place.sight.bearing) > (FACING_DEG if turns else AIM_DEG):
                if turns == TURNS:
                    return Arrival(LOST, f"it could not keep {wanted} in the middle of the picture",
                                   said="I stopped because I couldn't keep it in the middle of my picture.")
                self._face(place.heading)
                turns, place = turns + 1, self._locate()  # no move but after a picture of where it leads
                continue
            start, turns = self.drone.position(), 0
            silent = 0 if self._move(step) else silent + 1
            if silent == LOST_MOVES:
                raise DroneError("The drone stopped on the way: it does not answer to its moves")
            place = self._locate(step)
            if self.unsure and isinstance(place, Place) and place.away is not None:
                silent = 0 if self._settle(start, self.stops[-1][1] - place.away) else silent
            self.unsure = 0.0

    def _step(self, place: Place, left: float) -> tuple[float | None, str]:
        """How far to fly next, in metres, or None and why no further."""
        room = {VIEW: place.away - top_seen_m(place.sight.box, place.away), REACH: REACH_M - self.drone.near_flown_m}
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

    def _level(self, place: Place) -> bool:
        """Climb if the picture cuts off the thing's top, or will before the drone is there, and go down if its foot was
        never seen. Whether it moved, or tried to: then only a new picture says more."""
        box = place.sight.box
        if place.away is not None:
            by = -Whole.of(box, place.away).drop - HIGHEST * STOP_M + SPARE_M
            if by <= SPARE_M:
                return False
        elif box[1] < EDGE and box[3] > 1 - EDGE:
            return False
        else:
            by = CUT_M if box[1] < EDGE else -CUT_M
        return self._raise(by)

    def _raise(self, by: float) -> bool:
        """Climb `by` metres, or go down, as far as the limits let it. False if they do not."""
        drone, left = self.drone, LEVEL_M - self.levelled
        if by > 0 and drone.max_height_m is not None:
            highest = drone.heights().highest
            left = min(left, drone.max_height_m - highest) if highest is not None else 0.0
        if by < 0:
            left = min(left, (drone.height() or 0.0) - LOW_M)
        if left < MIN_MOVE_M or self.levels == LEVELS:
            return False
        metres = math.floor(min(max(abs(by), MIN_MOVE_M), left) * 100) / 100
        self.levels += 1
        flew = self._send("up" if by > 0 else "down", metres)
        if flew is not False:
            self.levelled += metres
            self.whole = replace(self.whole, drop=self.whole.drop + math.copysign(metres, by)) if flew and self.whole else None
        return True

    def _move(self, step: float) -> bool:
        """Fly forward. False if the drone gave no answer or refused: the next picture shows whether it flew, so the
        move is never just sent again."""
        flew = self._send("forward", step)
        if flew is not False:
            self._count(step)
        if flew is None:
            self.unsure = step
        return bool(flew)

    def _send(self, direction: str, metres: float) -> bool | None:
        """Whether the drone flew it: False if it refused, None if it gave no answer."""
        if self.cancel.is_set():
            raise Stopped
        try:
            self.drone.move(direction, metres)
        except LowBattery:
            raise
        except DroneError as exc:
            if self.cancel.is_set():
                raise Stopped from exc
            if not self.drone.flying:
                raise
            self.drone.stay_awake()
            if isinstance(exc, NoReply):  # it may have flown
                return None
            self.cancel.wait(self.pause)
            return False
        if self.cancel.is_set():  # held: the driver came back from a move that was cut short
            raise Stopped
        return True

    def _count(self, step: float):
        self.flown, self.drone.near_flown_m = self.flown + step, self.drone.near_flown_m + step
        self.moves += 1 if step > 0 else -1

    def _settle(self, start: tuple[float, float], gained: float) -> bool:
        """Whether a move without a reply was flown. It was counted as flown, and by the driver as not: the picture
        knows better."""
        flew = gained >= self.unsure / 2
        if not flew:
            self._count(-self.unsure)
        gained, yaw = min(max(0.0, gained), self.unsure), math.radians(self.heading())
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
        here, places, looks = self.heading(), [], []
        for number, look in enumerate(self.drone.eyes.looks(self.cancel), start=1):
            looks.append(look)
            if place := self._place(look, here, step):
                places.append(place)
            if len(places) == MEASURED or number == PICTURES:
                break
        if self.cancel.is_set():
            raise Stopped
        if not looks:
            raise DroneError(f"The drone stopped on the way: {self.drone.eyes.trouble()}")
        self.looks += 1
        # One poor sight is none.
        if not places or max(p.sight.confidence for p in places) < (CLOSE_SEEN if len(places) > 1 else SEEN):
            self._show(looks[-1], None)
            if self._person_ahead(looks, self._across(self.toward - here)):  # who may stand before it
                return Arrival(PERSON, f"a person is in the way to {a_thing(self.target.wanted)}", said=PERSON_SAID)
            if (last := self.last) and last.away and last.sight.box[3] > 1 - EDGE and last.away - step <= STOP_M + SUNK_M:
                return self._end(VIEW, replace(last, away=last.away - step))
            return Arrival(LOST, f"it no longer sees {a_thing(self.target.wanted)}",
                           said="I stopped because I lost sight of it.")
        whole = [place for place in places if place.away is not None]
        if len(whole) * 2 >= len(places):
            middle = median_low([place.away for place in whole])
            place = next(place for place in whole if place.away == middle)
        else:
            place = next(place for place in places if place.away is None)
        place = self._resize(place)
        if place.away is not None and not cut_off(place.sight.box):
            self.whole, self.clear = Whole.of(place.sight.box, place.away), place
        self.first = place.away if self.first is None else self.first
        self.toward, self.last = place.heading, place
        self._show(place.look, place)
        if self._person_ahead(looks, (place.sight.box[0] + place.sight.box[2]) / 2):
            return Arrival(PERSON, f"a person is in the way to {a_thing(self.target.wanted)}", place.away, said=PERSON_SAID)
        return place

    def _place(self, look: Look, here: float, step: float) -> Place | None:
        """The thing in one picture: of what is about as far away as it should be, and never further than before, what has its
        own name rather than one it is taken for near by, and then what is nearest to where it should be."""
        expected = self.stops[-1][1] if self.stops else None
        names = self.names if expected is None else (*self.names, *CLOSE_ALIKE.get(self.thing, ()))
        found = []
        for sight in look.named(names, SEEN if expected is None else CLOSE_SEEN):
            aside = abs((here + sight.bearing - self.toward + 180) % 360 - 180)
            away = distance_m(sight.box, self.tall)
            if away is None and self.whole is not None:
                away = self.whole.distance_m(sight.box)
            fits = expected is None or away is None or 0.8 * (expected - 2 * step) <= away <= FURTHER * expected
            if aside <= ASIDE_DEG and fits:
                found.append((sight.name not in self.names, aside, Place(look, sight, here + sight.bearing, away)))
        return min(found, key=lambda each: each[:2])[2] if found else None

    def _resize(self, place: Place) -> Place:
        """With a height that is too large, the thing seems too far, and to come nearer faster than the drone flies.
        The TT flies short, not far, so then the height is wrong: put it right by what was flown."""
        if place.away is None or not self.stops:
            return place
        (began, was) = self.stops[0]
        flown, fell = self.flown - began, was - place.away
        if flown < SIZED_M or fell <= TOO_FAST * flown:
            return place
        by = flown / fell
        self.tall, self.resized = self.tall * by, True
        self.stops = [(at, away * by) for at, away in self.stops]
        self.first = self.first and self.first * by
        self.whole = self.whole and replace(self.whole, away=self.whole.away * by, drop=self.whole.drop * by)
        return replace(place, away=place.away * by)

    @staticmethod
    def _across(degrees: float) -> float:
        """Where in the picture a bearing is, from 0 at the left edge to 1 at the right."""
        degrees = min(max((degrees + 180) % 360 - 180, -60.0), 60.0)
        return 0.5 + math.tan(math.radians(degrees)) / math.tan(math.radians(VIEW_DEG / 2)) / 2

    @staticmethod
    def _person_ahead(looks: list[Look], at: float) -> bool:
        """Whether someone is on the way to what is `at` that place across the picture, before it, on it or behind it:
        the picture does not tell which, and the drone flies towards nobody. One clear sight is enough, or two poor ones."""
        low, high = min(at, 0.5) - BESIDE, max(at, 0.5) + BESIDE
        seen = [max((s.confidence for s in look.sights if s.name == "person" and s.confidence >= SEEN
                     and s.box[0] < high and s.box[2] > low), default=0.0) for look in looks]
        return max(seen) >= SURE or sum(sure > 0 for sure in seen) > 1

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
        wanted, (at, was) = a_thing(self.target.wanted), self.stops[-1]
        away = place.away if place.away is not None else max(0.0, was - (self.flown - at))
        if not self.moves and ended == REACH:
            return Arrival(UNKNOWN, f"it flies no more than {REACH_M:g} m for one request, and {wanted} is still about {away:.1f} m away", away,
                           said=f"I'm still about {away:.1f} m away from it. I fly no more than {REACH_M:g} m for one request.")
        if not self.moves and ended == AREA:
            return Arrival(UNKNOWN, f"the flight area ends here, and {wanted} is still about {away:.1f} m away", away,
                           said=f"I'm still about {away:.1f} m away from it, but my flight area ends here.")
        if abs(place.sight.bearing) > AIM_DEG and place.away is not None:
            self._face(place.heading)
        shown = self.clear if self.clear and cut_off(place.sight.box) else place  # of a part, the LLM may not see what it is
        verdict = self._ask(self.target.wanted, shown.look, shown.sight, shown.heading) if self.moves else None
        if verdict is not None and verdict.fits is False:
            seen = f": it sees {verdict.what}" if verdict.what else ""
            return Arrival(WRONG, f"from near by, {verdict.by} says this is not {wanted}{seen}", away, verdict,
                           said=f"From close up I see {in_a_sentence(verdict.what)}, not the {self.target.wanted}." if verdict.what else
                                f"From close up I see that this isn't the {self.target.wanted}.")
        return Arrival(ended, away=away, verdict=verdict)
