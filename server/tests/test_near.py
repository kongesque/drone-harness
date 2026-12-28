"""`near`: flying up to what was found. The stand-in camera draws the thing from where the drone truly is, which is
not where it was told to fly: moves here fall short, go too far, or never happen."""
from contextlib import contextmanager
import math
import threading
import time

import pytest

from conftest import FakeLLM
from drone_harness.api.bridge import ContractBridge, describe_step
from drone_harness.drone.driver import DroneError, Heights, LowBattery, NoReply
from drone_harness.flight import Envelope
from drone_harness.flight.approach import REACH_M, STEP_M
from drone_harness.flight.dsl import NEAR_REACH_M, PlanError, PoseState, check_plan, compile_plan
from drone_harness.flight.executor import run_step
from drone_harness.flight.search import Target
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner
from drone_harness.planner.doubts import doubt
from drone_harness.planner.llm import _prompt
from drone_harness.planner.situation import situation
from drone_harness.realsim.room import HEIGHT, WIDTH, Room
from drone_harness.vision.distance import USUAL_M, Whole, cut_off, distance_m, top_seen_m
from drone_harness.vision.eyes import CLOSE_SEEN, SEEN, Look, Sight
from drone_harness.vision.judge import Verdict
from test_find import JPEG, fly

FOUND = Envelope(can_find=True)


def box_of(ahead, right, z, up, tall, wide=0.08):
    """Where a thing is in the picture, by the simulated camera's own projection."""
    foot, top = Room._pixel(ahead, right, z - up), Room._pixel(ahead, right, z - up - tall)
    half = wide / 2 / ahead * 920
    clip = lambda v: min(max(v, 0.0), 1.0)  # noqa: E731
    return tuple(map(clip, ((foot[0] - half) / WIDTH, top[1] / HEIGHT, (foot[0] + half) / WIDTH, foot[1] / HEIGHT)))


class World:
    """A thing in a room, and a drone whose moves forward fly `moved` times what it is told (one for each move, the
    last for the rest)."""

    def __init__(self, drone, *, away=2.0, right=0.0, up=0.75, tall=0.22, z=1.0, moved=(1.0,), name="bottle", sure=0.8):
        self.drone, self.away, self.right, self.up, self.tall, self.z = drone, away, right, up, tall, z
        self.moved, self.name, self.sure = moved, name, sure
        self.x = self.y = 0.0
        self.moves, self.stops, self.others, self.calls, self.levels = [], [], [], [], []
        self.on_level = lambda: None
        self.on_move = lambda number: None
        self.at_stop = lambda number: None
        self.blind_after, self.judge = None, None
        self.move = drone.move
        drone.move, drone.eyes = self.fly, self

    @property
    def left(self):
        return math.hypot(self.away - self.x, self.right - self.y)

    def fly(self, direction, metres):
        if direction != "forward":
            self.levels.append((direction, metres))
            self.on_level()
            self.z += metres if direction == "up" else -metres
            return self.move(direction, metres)
        number = len(self.moves)
        self.moves.append(metres)
        flown = metres * self.moved[min(number, len(self.moved) - 1)]
        yaw = math.radians(self.drone.yaw())
        try:
            self.on_move(number + 1)
            self.move(direction, metres)
        finally:
            self.x, self.y = self.x + flown * math.cos(yaw), self.y + flown * math.sin(yaw)

    def open(self): self.calls.append("open")
    def close(self): self.calls.append("close")
    def wait_ready(self, cancel, timeout=15): return None
    def trouble(self): return "the camera sends no new pictures"
    def showing(self): return None

    @contextmanager
    def hunting(self, close=()):
        self.close_names = close
        yield self

    def sights(self, picture):
        yaw = math.radians(self.drone.yaw())
        dx, dy = self.away - self.x, self.right - self.y
        ahead, right = dx * math.cos(yaw) + dy * math.sin(yaw), dy * math.cos(yaw) - dx * math.sin(yaw)
        if ahead < 0.2 or self.blind_after is not None and len(self.stops) > self.blind_after:
            return list(self.others)
        sure = self.sure[picture % len(self.sure)] if isinstance(self.sure, tuple) else self.sure
        box = box_of(ahead, right, self.z, self.up, self.tall)
        return [Sight(self.name, sure, box), *self.others] if sure and box[2] > box[0] and box[3] > box[1] else list(self.others)

    def looks(self, cancel):
        self.stops.append(self.left)
        self.at_stop(len(self.stops))
        picture = 0
        while not cancel.is_set():
            yield Look(JPEG, self.sights(picture), time.monotonic())
            picture += 1

    def look(self, cancel, rank, enough, pictures=0):
        return Look(JPEG, self.sights(0), time.monotonic())


@pytest.fixture
def world(sim_drone):
    def put(wanted="blue bottle", **kw):
        assert run_step(sim_drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None).ok
        world = World(sim_drone, **kw)
        sim_drone.found = Target(wanted, 0.0)
        return world
    return put


def near(world, dsl="near;", cancel=None):
    events = []
    result = run_step(world.drone, compile_plan(dsl)[0], cancel or threading.Event(),
                      lambda kind, **data: events.append({"type": kind, **data}))
    return result, events


# ---- the distance -------------------------------------------------------------------------------
@pytest.mark.parametrize("away", [0.8, 1.0, 1.5, 2.0, 3.0])
@pytest.mark.parametrize("up, tall", [(0.75, 0.22), (0.4, 0.45), (0.95, 0.1)])
def test_the_distance_comes_from_the_height_in_the_picture(away, up, tall):
    box = box_of(away, 0.0, 1.0, up, tall)
    if cut_off(box):
        assert distance_m(box, tall) is None
    else:
        assert distance_m(box, tall) == pytest.approx(away, rel=0.01)
        assert distance_m(box, tall / 2) == pytest.approx(away / 2, rel=0.01)  # a wrong height is a wrong distance


def test_a_thing_that_the_picture_cuts_off_has_no_distance():
    assert distance_m((0.4, 0.5, 0.6, 1.0), 0.45) is None and distance_m((0.4, 0.0, 0.6, 0.5), 0.45) is None
    assert distance_m((0.4, 0.4, 0.6, 0.6), None) is None


def test_how_near_it_may_come_before_the_picture_cuts_off_its_top():
    box = box_of(3.0, 0.0, 1.0, 1.1, 0.25)  # its top is 35 cm above the camera
    least = top_seen_m(box, 3.0)
    assert 1.6 < least < 2.0
    assert not cut_off(box_of(least, 0.0, 1.0, 1.1, 0.25)) and cut_off(box_of(least - 0.15, 0.0, 1.0, 1.1, 0.25))
    assert top_seen_m(box_of(3.0, 0.0, 1.0, 0.0, 0.45), 3.0) == 0


@pytest.mark.parametrize("away", [0.9, 1.1, 1.4, 1.6])
def test_without_its_foot_the_distance_comes_from_when_it_was_seen_in_full(away):
    whole = Whole.of(box_of(2.0, 0.0, 1.0, 0.0, 0.45, wide=0.3), 2.0)
    box = box_of(away, 0.0, 1.0, 0.0, 0.45, wide=0.3)
    assert distance_m(box, 0.45) is None and whole.distance_m(box) == pytest.approx(away, rel=0.03)
    assert whole.distance_m((0.4, 0.0, 0.6, 1.0)) is None and whole.distance_m((0.0, 0.5, 0.3, 1.0)) is None


# ---- the plan and its check -----------------------------------------------------------------------
@pytest.mark.parametrize("dsl, refused", [
    ("tk(1);find(cup);near;ld;", None), ("tk(1);find(cup);near(0.1);rtl;", None), ("tk(1);find(cup);near;o;mb(1);ld;", None),
    ("tk(1);find(cup);near;near;ld;", None), ("tk(1);near;", "none in this flight"), ("near;", "flying"),
    ("tk(1);find(cup);near;mb(1);", "which way"), ("tk(1);find(cup);near;o;mf(4);", "could fly 6.00 m"),
    ("tk(1);find(person);near;", "people or animals"), ("tk(1);find(cup,my dog);near;", "people or animals"),
    ("tk(1);find(cup);near(25);", "height of the thing"), ("tk(1);find(cup);near;ld;tk(1);", "after a find"),
])
def test_near_needs_something_found(dsl, refused):
    check = lambda: check_plan(compile_plan(dsl), PoseState(), FOUND)  # noqa: E731
    if refused is None:
        check()
        return
    with pytest.raises(PlanError, match=refused):
        check()


def test_near_follows_a_find_of_an_earlier_request():
    here = PoseState(True, 0, 0, 1.0, 90, found=("blue bottle",))
    assert check_plan(compile_plan("near;"), here, FOUND).final.adrift == NEAR_REACH_M
    small = Envelope(can_find=True, max_radius_m=1.0)
    assert check_plan(compile_plan("near;"), here, small).final.adrift == 1.0  # it stays in the flight area
    with pytest.raises(PlanError, match="camera"):
        check_plan(compile_plan("near;"), here, Envelope())
    with pytest.raises(PlanError, match="people"):
        check_plan(compile_plan("near;"), PoseState(True, 0, 0, 1.0, found=("person",)), FOUND)


def test_the_step_is_described():
    assert describe_step(compile_plan("near;")[0]) == ({"kind": "near"}, "Fly up to it")
    assert describe_step(compile_plan("near(0.25);")[0])[0] == {"kind": "near", "tallCm": 25}
    assert compile_plan("near()")[0].rendered == "near;" and compile_plan("near(0.25)")[0].rendered == "near(0.25);"


# ---- the way there ---------------------------------------------------------------------------------
@pytest.mark.parametrize("away", [1.5, 2.0, 2.9])
def test_it_stops_a_metre_away(world, away):
    room = world(away=away)
    result, events = near(room)
    assert result.status == "verified" and result.observed["ended"] == "near", result.reason
    assert 1.0 <= room.left < 1.25
    assert max(room.moves) <= STEP_M and sum(room.moves) <= REACH_M
    assert result.reason == f"Flew up to a blue bottle: from about {away:.1f} m to about {room.left:.1f} m away"
    looks = [e for e in events if e["type"] == "find.look"]
    assert [e["look"] for e in looks] == list(range(1, len(room.moves) + 2)) and all(e["of"] == 0 for e in looks)
    assert looks[-1]["distance_m"] == pytest.approx(room.left, abs=0.05)


@pytest.mark.parametrize("moved", [(0.2,), (0.5,), (1.3,), (1.6,), (2.0,), (0.2, 2.0), (2.0, 0.2, 2.0)])
@pytest.mark.parametrize("away", [1.4, 2.0, 2.8])
def test_it_never_comes_too_near_however_wrong_the_moves_fly(world, away, moved):
    room = world(away=away, moved=moved)
    result, _ = near(room)
    assert result.ok, result.reason
    assert min(room.stops) >= 0.79  # twice the shortest move, from just 1.2 m
    assert sum(room.moves) <= REACH_M + 1e-6


@pytest.mark.parametrize("real, told, least", [(0.18, None, 0.8), (0.3, None, 1.3), (0.3, 0.3, 1.0), (0.12, 0.12, 1.0)])
def test_a_height_that_is_wrong_only_moves_the_place_it_stops(world, real, told, least):
    room = world(away=2.5, tall=real)
    result, _ = near(room, f"near({told});" if told else "near;")
    assert result.ok and least <= room.left < least + 0.35 and result.observed["tall_m"] == (told or USUAL_M["bottle"])


@pytest.mark.parametrize("real", [0.08, 0.1, 0.12, 0.14])
def test_a_thing_much_smaller_than_usual_shows_on_the_way(world, real):
    """It seems to come nearer faster than the drone flies."""
    room = world(away=1.6, tall=real)
    result, _ = near(room)
    assert result.ok and room.left > 0.75 and "smaller than expected" in result.reason
    assert result.observed["distance_m"] == pytest.approx(room.left, abs=0.1)
    room.drone.near_flown_m, before = 0.0, len(room.moves)
    again, _ = near(room)  # and it is still known
    assert again.ok and len(room.moves) == before and again.observed["tall_m"] == pytest.approx(real, abs=0.02)


def test_it_turns_back_to_the_middle_on_the_way(world):
    room = world(away=2.5, right=0.35)
    room.drone.found = Target("blue bottle", 8.0)
    result, _ = near(room)
    assert result.ok and abs(room.drone.yaw() - math.degrees(math.atan2(room.right - room.y, room.away - room.x))) < 8
    assert room.drone.found.heading == pytest.approx(room.drone.yaw(), abs=8)


def test_no_move_without_a_picture_after_a_turn(world):
    room = world(away=2.5, right=0.35)
    did = []
    rotate, room.drone.rotate = room.drone.rotate, lambda deg: (did.append("turn"), rotate(deg))
    room.at_stop, room.on_move = lambda n: did.append("look"), lambda n: did.append("move")
    assert near(room)[0].ok and "turn" in did
    assert all(was == "look" for was, now in zip(did, did[1:]) if now == "move")


def test_a_drift_to_the_side_is_not_out_of_sight(world):
    room = world(away=2.6)

    def drifts(number):
        if number == 1:
            room.y -= 0.35
    room.on_move = drifts
    result, _ = near(room)
    assert result.ok and 1.0 <= room.left < 1.25


def test_cut_off_after_a_move_it_does_not_give_the_distance_before_it(world):
    room = world(away=2.0)
    room.drone.max_height_m = 1.0  # it cannot climb to see more of it
    room.at_stop = lambda n: n == 2 and (setattr(room, "up", 1.2))
    result, _ = near(room)
    assert result.observed["ended"] == "picture" and result.observed["distance_m"] == pytest.approx(room.left, abs=0.1)


def test_it_turns_to_it_first_if_it_faces_away(world):
    room = world(away=2.0)
    room.drone.rotate(120)
    assert near(room)[0].ok and 1.0 <= room.left < 1.25


def test_near_enough_already_flies_nowhere(world):
    room = world(away=1.1)
    result, events = near(room)
    assert result.reason == "Already about 1.1 m from a blue bottle" and not room.moves
    assert not [e for e in events if e["type"] == "find.verdict"]


def test_no_more_than_the_reach_and_the_next_request_goes_on(world):
    room = world(away=4.0)
    first, _ = near(room)
    assert first.ok and first.observed["ended"] == "reach" and "no more than 2 m for one request" in first.reason
    assert 1.9 <= room.left <= 2.2
    spent, _ = near(room)
    assert spent.status == "failed" and "no more than 2 m for one request" in spent.reason and sum(room.moves) <= REACH_M
    room.drone.near_flown_m = 0.0  # as the session does for each request
    assert near(room)[0].observed["ended"] == "near" and 1.0 <= room.left < 1.25


@pytest.mark.parametrize("moved", [(1.0,), (0.6,), (1.2, 0.3)])
def test_a_thing_on_the_floor_is_flown_up_to_without_seeing_its_foot(world, moved):
    room = world("backpack", away=2.1, up=0.0, tall=0.45, name="backpack", moved=moved)
    result, events = near(room)
    assert result.ok and result.observed["ended"] == "near" and 0.95 <= room.left < 1.3
    assert result.observed["distance_m"] == pytest.approx(room.left, abs=0.1) and not room.levels


def test_a_part_of_it_is_not_taken_for_all_of_it(world):
    room = world("backpack", away=2.0, up=0.0, tall=0.45, name="backpack")
    whole = Whole.of(box_of(2.0, 0.0, 1.0, 0.0, 0.45, wide=0.3), 2.0)
    assert whole.distance_m((0.4, 0.9, 0.44, 1.0)) == math.inf
    room.others = [Sight("backpack", 0.3, (0.44, 0.93, 0.47, 1.0))]
    result, _ = near(room)
    assert result.ok and result.observed["distance_m"] == pytest.approx(room.left, abs=0.1)


def test_a_thing_that_went_below_the_picture_right_before_it_is_not_lost(world):
    room = world("backpack", away=1.7, up=0.0, tall=0.45, name="backpack")
    room.at_stop = lambda n: setattr(room, "sure", 0 if room.left < 1.3 else 0.8)
    result, _ = near(room)
    assert result.ok and result.observed["ended"] == "picture" and 1.0 <= room.left < 1.3
    assert result.observed["distance_m"] == pytest.approx(room.left, abs=0.1) and "as near as the camera sees it" in result.reason


def test_the_model_is_asked_about_a_picture_that_shows_all_of_it(world):
    room = world("backpack", away=2.6, up=0.0, tall=0.45, name="backpack")
    boxes = []
    room.judge = lambda jpeg, box, *about: boxes.append(box) or Verdict(True, "a backpack", "Stub")
    assert near(room)[0].ok and not any(map(cut_off, boxes)) and len(boxes) == 1


@pytest.mark.parametrize("up, away", [(1.05, 2.2), (1.2, 1.8), (1.4, 2.6)])  # the last two are cut off from the start
def test_it_climbs_to_a_thing_above_the_picture(world, up, away):
    room = world(up=up, away=away)
    result, _ = near(room)
    assert result.ok and result.observed["ended"] == "near" and 0.95 <= room.left < 1.3
    assert room.levels and all(way == "up" for way, _ in room.levels) and sum(m for _, m in room.levels) <= 0.6


def test_it_climbs_no_higher_than_the_limits_let_it(world):
    room = world(up=1.05, away=2.2)
    room.drone.max_height_m = room.drone.heights().highest + 0.1
    result, _ = near(room)
    assert result.ok and result.observed["ended"] == "picture" and not room.levels
    room = world(up=0.9, tall=1.2, away=2.2)  # nor for ever
    result, _ = near(room)
    assert not result.ok and "cuts off" in result.reason and sum(m for _, m in room.levels) <= 0.6 and not room.moves


def test_it_does_not_climb_without_a_height_to_hold_against_the_limit(world):
    room = world(up=1.05, away=2.2)
    room.drone.max_height_m, room.drone.heights = 3.0, lambda: Heights(None, None, None)
    near(room)
    assert not [way for way, _ in room.levels if way == "up"]


def test_it_goes_down_to_see_the_foot_of_a_thing_it_never_saw_in_full(world):
    room = world("backpack", away=2.0, up=0.0, tall=0.45, name="backpack", z=1.3)
    result, _ = near(room)
    assert result.ok and result.observed["ended"] == "near" and 0.95 <= room.left < 1.3
    assert [way for way, _ in room.levels] == ["down"]
    room = world("backpack", away=1.0, up=0.0, tall=0.45, name="backpack", z=0.7)  # but not down to the floor
    room.drone.height = lambda: 0.7
    assert not near(room)[0].ok and not room.levels


def test_a_climb_that_is_refused_or_not_answered_is_looked_at_again(world):
    room = world(up=1.05, away=2.2)
    answers = [DroneError("error Motor stop"), NoReply("no reply")]
    room.on_level = lambda: (_ for _ in ()).throw(answers.pop()) if answers else None
    result, _ = near(room)
    assert not answers and result.status in ("verified", "failed") and room.left > 0.95


def test_it_stays_in_the_flight_area(world):
    room = world(away=4.0)
    room.drone.max_radius_m = 0.6
    result, _ = near(room)
    assert result.observed["ended"] == "area" and sum(room.moves) <= 0.6 and result.ok
    here = PoseState(True, *room.drone.position(), 1.0, 0.0)
    check_plan(compile_plan("tcw(90);hv(1);"), here, Envelope(max_radius_m=0.6))  # what follows can still be flown
    result, _ = near(room)
    assert result.status == "failed" and "the flight area ends here" in result.reason  # it went nowhere


# ---- when something is strange -----------------------------------------------------------------------
def test_out_of_sight_it_stops_and_hovers(world):
    room = world(away=3.0)
    room.blind_after = 1
    result, events = near(room)
    assert result.lost_sight and result.not_approached and len(room.moves) == 1 and room.drone.flying
    assert result.reason == "Stopped: it no longer sees a blue bottle. It had flown 1 move towards it"
    assert events[-1]["seen"] is None


@pytest.mark.parametrize("shows", [True, False])
@pytest.mark.parametrize("down, way", [(0.3, "up"), (0.7, "down")])
def test_what_it_does_not_see_from_the_start_it_tries_from_another_height_once(world, down, way, shows):
    room = world(away=2.0)
    room.blind_after, room.drone.found = 0, Target("blue bottle", 0.0, down=down)
    room.on_level = lambda: setattr(room, "blind_after", None if shows else 0)
    result, _ = near(room)
    assert room.levels[0][0] == way and bool(room.moves) == result.ok == shows
    assert shows or result.lost_sight and len(room.levels) == 1


def test_another_thing_of_its_kind_is_not_flown_to(world):
    """The bottle is gone, and one stands to the side, and another far behind."""
    room = world(away=2.0)
    room.blind_after = 1
    other = [Sight("bottle", 0.9, box_of(1.5, 0.6, 1.0, 0.75, 0.22)), Sight("bottle", 0.9, box_of(3.4, 0.0, 1.0, 0.75, 0.22))]
    room.at_stop = lambda n: n == 2 and room.others.extend(other)
    assert near(room)[0].lost_sight and len(room.moves) == 1


def test_a_thing_behind_it_that_is_taken_for_it_is_not_flown_to(world):
    room = world(away=1.8)
    room.others = [Sight("vase", 0.4, box_of(2.1, 0.05, 1.0, 0.75, 0.22))]
    result, _ = near(room)
    assert result.ok and result.observed["distance_m"] == pytest.approx(room.left, abs=0.1)
    room = world(away=1.8)
    room.blind_after = 1  # and without it, what is further off than it was is not it
    room.at_stop = lambda n: n == 2 and room.others.append(Sight("vase", 0.4, box_of(2.1, 0.0, 1.0, 0.75, 0.22)))
    assert near(room)[0].observed["ended"] == "lost"


def test_a_poor_picture_near_by_is_still_it(world):
    room = world(away=2.0, sure=(0.7, 0.0, 0.2, 0.0, CLOSE_SEEN))
    assert near(room)[0].ok
    assert room.close_names == ("bottle", "vase", "cup", "wine glass")


def test_a_poor_first_picture_is_not_enough(world):
    room = world(away=2.0, sure=SEEN - 0.05)
    result, _ = near(room)
    assert result.lost_sight and not room.moves


def test_no_nearer_after_two_moves_stops_it(world):
    room = world(away=3.0, moved=(0.0,))
    result, _ = near(room)
    assert result.observed["ended"] == "stuck" and len(room.moves) == 2 and "did not bring it nearer" in result.reason


@pytest.mark.parametrize("person, stops", [((0.3, 0.1, 0.7, 1.0), True), ((0.3, 0.1, 0.7, 0.3), True), ((0.0, 0.1, 0.3, 1.0), False)])
def test_a_person_in_the_way_stops_it(world, person, stops):
    room = world(away=2.0)
    room.others = [Sight("person", 0.8, person)]
    result, _ = near(room)
    assert (result.status == "failed" and result.observed["ended"] == "person" and not room.moves) == stops


def test_a_person_in_line_with_a_thing_to_the_side_stops_it(world):
    """Not in the middle of the picture, but where the drone would fly after it turned."""
    room = world(away=2.5, right=0.4)
    x = 0.5 + 0.4 / 2.5 * 920 / WIDTH
    room.others = [Sight("person", 0.8, (x + 0.05, 0.1, x + 0.3, 0.6))]
    assert near(room)[0].observed["ended"] == "person" and not room.moves


@pytest.mark.parametrize("sure, shown, stops", [(0.8, 5, True), (0.45, 1, True), (0.45, 5, False)])
def test_a_person_seen_in_only_some_pictures_stops_it(world, sure, shown, stops):
    """One clear sight in the first picture is enough, or two poor ones."""
    room, sights = world(away=2.0), None
    sights = room.sights
    person = Sight("person", sure, (0.4, 0.1, 0.6, 0.9))
    room.sights = lambda picture: sights(picture) + ([person] if picture % shown == 0 else [])
    assert (near(room)[0].status == "failed") == stops


def test_a_person_who_hides_it_is_not_out_of_sight(world):
    room = world(away=3.0)
    room.blind_after = 1
    room.at_stop = lambda n: n == 2 and room.others.append(Sight("person", 0.9, (0.1, 0.0, 0.9, 1.0)))
    result, _ = near(room)
    assert result.observed["ended"] == "person" and not result.lost_sight and len(room.moves) == 1


def test_it_does_not_fly_to_the_living(world):
    room = world("dog", name="dog")
    assert "does not fly towards a dog" in near(room)[0].reason and not room.moves


def test_a_thing_without_a_usual_height_needs_to_be_told_it(world):
    room = world("book", name="book", tall=0.3)
    result, _ = near(room)
    assert "how tall a book is" in result.reason and not room.moves
    assert near(room, "near(0.3);")[0].ok and 1.0 <= room.left < 1.25


# ---- a link that loses commands ------------------------------------------------------------------------
@pytest.mark.parametrize("flew", [True, False])
def test_a_move_without_a_reply_is_looked_at_and_not_just_sent_again(world, flew):
    room = world(away=2.6, moved=(1.0 if flew else 0.0, 1.0))

    def silent(number):
        if number == 1:
            raise NoReply("The drone did not answer")
    room.on_move = silent
    result, _ = near(room)
    assert result.ok and 1.0 <= room.left < 1.25
    assert room.drone.position()[0] == pytest.approx(room.x, abs=0.1)  # the pictures told it


def test_a_move_the_drone_never_got_is_not_held_against_it(world):
    """Found in the simulator: a lost move and a short one after it looked like two that brought it no nearer."""
    room = world(away=1.75, moved=(0.0, 0.3, 1.0))

    def silent(number):
        if number == 1:
            raise NoReply("The drone did not answer")
    room.on_move = silent
    result, _ = near(room)
    assert result.ok and result.observed["moves"] == len(room.moves) - 1 and 1.0 <= room.left < 1.25


def test_a_drone_that_no_longer_moves_ends_it(world):
    def silent(number):
        raise NoReply("The drone did not answer")
    room = world(away=3.0, moved=(0.0,))
    room.on_move = silent
    with pytest.raises(DroneError, match="does not answer"):
        near(room)
    assert len(room.moves) == 3


def test_replies_that_are_lost_one_after_another_do_not_stop_a_drone_that_flies(world):
    def silent(number):
        raise NoReply("The drone did not answer")
    room = world(away=2.6)
    room.on_move = silent
    result, _ = near(room)
    assert result.ok and len(room.moves) > 3 and 1.0 <= room.left < 1.25


def test_a_refused_move_is_tried_again_after_a_look(world, monkeypatch):
    monkeypatch.setattr("drone_harness.flight.executor.REFUSED_S", 0.01)
    room = world(away=2.0, moved=(0.0, 1.0))

    def refuses(number):
        if number == 1:
            raise DroneError("forward 50: error Not joystick")
    room.on_move = refuses
    result, _ = near(room)
    assert result.ok and result.observed["moves"] == len(room.moves) - 1


def test_two_refused_moves_are_not_two_that_bring_it_no_nearer(world, monkeypatch):
    monkeypatch.setattr("drone_harness.flight.executor.REFUSED_S", 0.01)
    room = world(away=2.0, moved=(0.0, 0.0, 1.0))

    def refuses(number):
        if number < 3:
            raise DroneError("forward 50: error Not joystick")
    room.on_move = refuses
    assert near(room)[0].ok


def test_the_landing_battery_ends_it(world):
    room = world(away=3.0)

    def low(number):
        raise LowBattery("time to land")
    room.on_move = low
    with pytest.raises(LowBattery):
        near(room)


@pytest.mark.parametrize("when", ["look", "move"])
def test_the_operator_can_stop_it(world, when):
    room, cancel = world(away=3.0), threading.Event()
    if when == "look":
        room.at_stop = lambda n: n == 2 and cancel.set()
    else:
        room.on_move = lambda n: cancel.set()
    result, _ = near(room, cancel=cancel)
    assert result.status == "cancelled" and len(room.moves) == 1


def test_video_that_stops_ends_it(world):
    room = world(away=3.0)
    looks = room.looks
    room.looks = lambda cancel: looks(cancel) if not room.moves else iter(())
    with pytest.raises(DroneError, match="no new pictures"):
        near(room)
    assert len(room.moves) == 1


# ---- the vision LLM, from near by ---------------------------------------------------------------------------
@pytest.mark.parametrize("fits, status, said", [
    (True, "verified", ". DeepSeek sees: blue bottle on a desk"),
    (False, "failed", "DeepSeek says this is not a blue bottle: it sees blue bottle on a desk")])
def test_it_is_looked_at_again_from_near_by(world, fits, status, said):
    room = world(away=2.0)
    room.judge = lambda *a: Verdict(fits, "blue bottle on a desk", "DeepSeek", "deepseek-flash", 700)
    result, events = near(room)
    assert result.status == status and said in result.reason
    assert result.said == ("I moved closer, from about 2.0 m to 1.1 m." if fits else
                           "From close up I see a blue bottle on a desk, not the blue bottle.")
    assert [e["fits"] for e in events if e["type"] == "find.verdict"] == [fits]


def test_what_turned_out_to_be_something_else_is_no_longer_the_target(world):
    room = world(away=2.0)
    room.judge = lambda *a: Verdict(False, "red bottle", "DeepSeek", "deepseek-flash", 700)
    near(room)
    assert room.drone.found is None
    with pytest.raises(DroneError, match="Nothing was found"):
        near(room)


# ---- after it ----------------------------------------------------------------------------------------------
def test_a_move_to_the_side_forgets_it_and_a_climb_does_not(world):
    room = world(away=2.0)
    for dsl, kept in (("mu(0.3)", True), ("tcw(90)", True), ("mr(0.5)", False)):
        assert run_step(room.drone, compile_plan(dsl)[0], threading.Event(), lambda *a, **k: None).ok
        assert (room.drone.found is not None) == kept, dsl
    with pytest.raises(PlanError, match="has moved since"):
        check_plan(compile_plan("tk(1);find(cup);o;mr(2);near;"), PoseState(), FOUND)


def test_the_pads_do_not_take_it_back(world):
    room = world(away=2.0)
    room.drone.pad_spot = room.drone.pad_seen = (1, 0.0, 0.0)
    assert near(room)[0].ok and room.drone.pad_spot is None and room.drone.pad_seen is None


# ---- whole requests -------------------------------------------------------------------------------------------
def session_with(room, *replies, **kw):
    limits = Envelope()
    llm = FakeLLM(*replies)
    return FlightSession(room.drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits,
                         strategy="llm_replan", **kw), llm


def test_find_and_then_get_closer(world):
    room = world(away=2.0)
    room.drone.found = None
    session, llm = session_with(room, "Parts: x\nPlan: find(blue bottle);", "Parts: x\nPlan: near;")
    bridge = ContractBridge(session)
    assert fly(session, "Find my blue bottle")["result"] == "completed" and not room.moves
    run = fly(session, "Get closer")
    assert run["result"] == "completed" and 1.0 <= room.left < 1.25
    assert run["summary"].startswith("I moved closer, from about 2.0 m") and "couldn't verify" not in run["summary"]
    assert "The last find found: blue bottle. near; flies up to it." in llm.requests[-1]["messages"][-1]["content"]
    looks = [e for e in bridge.events_after(0) if e["type"] == "find.look" and e["of"] == 0]
    assert [e["distanceCm"] for e in looks][0] == pytest.approx(200, abs=5) and len(looks) == len(room.moves) + 1
    session.close()


def test_landing_forgets_what_was_found(world):
    room = world(away=2.0)
    session, _ = session_with(room, "Parts: x\nPlan: ld;", "Parts: x\nPlan: tk(1);near;", "Parts: x\nPlan: tk(1);near;",
                              "Parts: x\nPlan: tk(1);near;")
    fly(session, "Land")
    run = fly(session, "Take off and get closer")
    assert run["result"] == "failed" and "none in this flight" in run["summary"] and not room.drone.flying
    session.close()


def test_out_of_sight_the_model_looks_for_it_again(world):
    room = world(away=2.5)
    room.blind_after, look = 1, room.look

    def back_in_sight(*about):
        room.blind_after = None
        return look(*about)
    room.look = back_in_sight
    session, llm = session_with(room, "Parts: x\nPlan: near;", "find(blue bottle);near;")
    run = fly(session, "Get closer to it")
    asked = llm.requests[-1]["messages"]
    assert "# The thing went out of sight" in asked[0]["content"] and '"lost_sight_of": "blue bottle"' in asked[1]["content"]
    assert run["result"] == "completed" and 1.0 <= room.left < 1.25
    session.close()


@pytest.mark.parametrize("rest, flying", [("ld;", False), ("mu(0.3);", True)])
def test_a_person_in_the_way_is_not_for_the_model_to_solve(world, rest, flying):
    room = world(away=2.0)
    room.others = [Sight("person", 0.8, (0.3, 0.1, 0.7, 1.0))]
    session, llm = session_with(room, f"Parts: x\nPlan: near;{rest}")
    run = fly(session, "Get closer, then land" if rest == "ld;" else "Get closer, then climb 30 cm")
    assert run["result"] == "failed" and "a person is in the way" in run["summary"] and len(llm.requests) == 1
    assert room.drone.flying == flying
    session.close()


def replanned(room, request, *replies, approve=None, **kw):
    session, llm = session_with(room, *replies, **kw)
    return session, fly(session, request)


@pytest.mark.parametrize("rest", ["hv(1);", "ld;"])
def test_giving_up_after_it_was_lost_is_not_a_success(world, rest):
    room = world(away=3.0)
    room.blind_after = 1
    session, run = replanned(room, "Get closer to it", "Parts: x\nPlan: near;", rest)
    assert run["result"] == "failed" and "I lost sight of it" in run["summary"]
    session.close()


def test_a_recovery_does_not_fly_to_what_only_had_to_be_found(world):
    room = world(away=2.0)
    session, run = replanned(room, "Find my backpack", "Parts: x\nPlan: find(backpack);", "find(bottle);near;", "find(bottle);")
    assert run["result"] == "completed" and not room.moves
    session.close()


def test_lost_too_often_it_still_lands(world):
    room = world(away=3.0)
    room.blind_after = 0
    session, run = replanned(room, "Get closer, then land", "Parts: x\nPlan: near;ld;", "near;ld;", "near;ld;")
    assert run["result"] == "failed" and not room.drone.flying
    session.close()


# ---- what the planner is told -------------------------------------------------------------------------------------
def test_the_prompt_offers_it_only_with_a_camera():
    assert "`near(" in _prompt("planner.txt", FOUND, short=True) and "near(" not in _prompt("planner.txt", Envelope(), short=True)


def test_a_history_with_it_is_read_back():
    state = {"flying": True, "height_m": 1.0, "heading_deg_from_takeoff": 0, "position_m_from_takeoff": {}}
    told = situation("Land", state, [{"role": "user", "content": "Get closer"},
                                     {"role": "assistant", "content": "Executed: near;. Outcome: completed. x"}])
    assert "flew up to what it had found" in told


@pytest.mark.parametrize("request_, dsl, doubted", [
    ("Find my bottle", "tk(1);find(bottle);near;", True), ("Is my bottle here?", "tk(1);find(bottle);near;", True),
    ("Find my bottle, but do not go closer", "tk(1);find(bottle);near;", True),
    ("Find my bottle", "tk(1);find(bottle);", False), ("Go to my bottle", "tk(1);find(bottle);near;", False),
    ("Find my bottle and get closer", "tk(1);find(bottle);near;", False), ("Fly up to the bottle", "tk(1);find(bottle);near;", False),
    ("Find my bottle and get closer", "tk(1);find(bottle);", True),
    ("Approach the bottle, it is 25 cm tall", "tk(1);find(bottle);near(0.25);", False),
    ("Approach the bottle, it is 25 cm tall", "tk(1);find(bottle);near;", True),
    ("Take off to 1 m, find my bottle, then land", "tk(1);find(bottle);near;ld;", True),
    ("Find my bottle near the sofa", "tk(1);find(bottle near the sofa);near;", True),
    ("Go to 1 m and find my bottle", "tk(1);find(bottle);near;", True),
    ("Take off, find my bottle and tell me about it", "tk(1);find(bottle);near;", True),
    ("Go to the backpack", "tk(1);find(backpack);near;", False), ("Find the clock and fly over to it", "tk(1);find(clock);near;", False),
    ("Take me to my bottle", "tk(1);find(bottle);near;", False), ("Find my bottle and hover near it", "tk(1);find(bottle);near;", False),
    ("Fly to something I can drink", "tk(1);find(bottle to drink from);near;", False),
    ("Bring me back over to the bench", "tk(1);find(bench);", True), ("Bring me back over to the bench", "tk(1);find(bench);near;", False),
    ("Go to the bench or, without one, a chair", "tk(1);find(bench,chair);", True), ("Look over to the bench", "tk(1);find(bench);", False),
    ("Fly to 2 m and find the bench", "tk(2);find(bench);", False), ("Go to the left by 1 m and find the bench", "tk(1);ml(1);find(bench);", False),
    ("Go to the bench and stop 30 cm before it", "tk(1);find(bench);near;", True), ("Stop 1 m away from the bench", "tk(1);find(bench);near;", True),
    ("Go to the bench and stop 1 m from it", "tk(1);find(bench);near;", False),
])
def test_it_flies_there_only_when_asked(request_, dsl, doubted):
    assert bool(doubt(request_, compile_plan(dsl), PoseState(), [], FOUND)) == doubted


# ---- the check with the motors off ------------------------------------------------------------------------------------
def test_the_distance_can_be_read_with_the_drone_in_the_hand(world):
    from drone_harness.vision.__main__ import readings

    room, stop = world(away=1.6, up=0.8, tall=0.3), threading.Event()
    lines = readings(room, "bottle", 0.3, stop)
    assert next(lines) == "bottle: 1.60 m  (seen in 5 of 5 pictures)"
    room.up, room.tall = 0.2, 1.4
    assert "cuts it off" in next(lines)
    room.sure = 0
    assert next(lines) == "bottle: not seen"
    stop.set()
    assert list(lines) == [] and not room.moves
