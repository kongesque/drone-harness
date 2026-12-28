"""`find`: the camera search, from the plan to the picture in the UI. A stub sees in place of YOLO and the video."""
from contextlib import contextmanager
from io import BytesIO
import json
import threading
import time
from urllib.request import Request, urlopen

import pytest

from conftest import FakeLLM
from drone_harness.api.bridge import ContractBridge, describe_step
from drone_harness.drone.camera import CameraUnavailable
from drone_harness.flight import Envelope
from drone_harness.flight.dsl import PlanError, PoseState, check_plan, compile_plan
from drone_harness.flight.executor import StepResult, run_step
from drone_harness.mission import FlightSession, Run, _found_words, _several
from drone_harness.planner import Planner
from drone_harness.planner.doubts import doubt, doubt_question
from drone_harness.planner.llm import _prompt, parse_draft
from drone_harness.vision import eyes as eyes_module
from drone_harness.vision.colour import other_colour
from drone_harness.vision.eyes import VIEW_DEG, Eyes, Look, Sight
from drone_harness.vision.judge import Glance, Judge, Verdict, Viewer, part_around, read_answer, read_glance
from drone_harness.vision.things import THINGS, named_in, names_for, nearest_name, thing_in, thing_named, wanted_thing
from drone_harness.vision.yolo import Yolo


def picture(shade: int | tuple = 90) -> bytes:
    from PIL import Image

    with BytesIO() as out:
        Image.new("RGB", (640, 480), shade if isinstance(shade, tuple) else (shade,) * 3).save(out, format="JPEG")
        return out.getvalue()


JPEG = picture()


class RoomEyes:
    """Sees things standing round the drone: {name: (bearing, confidence, or one for each look at it)}."""

    def __init__(self, drone, things=None, problem=None, lost_after=None):
        self.drone, self.things, self.problem, self.lost_after = drone, things or {}, problem, lost_after
        self.calls, self.facing, self.seen = [], [], {}
        self.at_look = lambda number: None

    def open(self):
        self.calls.append("open")

    def close(self):
        self.calls.append("close")

    def wait_ready(self, cancel, timeout=15):
        self.calls.append("ready")
        return self.problem

    @contextmanager
    def hunting(self):
        yield self

    def trouble(self):
        return "the camera sends no new pictures"

    def showing(self):
        return None

    def look(self, cancel, rank, enough, pictures=0):
        yaw = self.drone.yaw()
        self.facing.append(yaw)
        self.at_look(len(self.facing))
        if self.lost_after is not None and len(self.facing) > self.lost_after:
            return None
        sights = []
        for name, (bearing, sure) in self.things.items():
            off = (bearing - yaw + 180) % 360 - 180
            if abs(off) < VIEW_DEG / 2:
                n = self.seen[name] = self.seen.get(name, 0) + 1
                confidence = sure[min(n, len(sure)) - 1] if isinstance(sure, tuple) else sure
                middle = 0.5 + off / VIEW_DEG  # near enough to the true projection
                if confidence >= eyes_module.FAINT:
                    sights.append(Sight(name, confidence, (middle - 0.05, 0.4, middle + 0.05, 0.6)))
        return Look(JPEG, sights, time.monotonic())


@pytest.fixture
def looking(sim_drone):
    """The simulated drone, with eyes on the things a test puts round it."""
    def put(**kw):
        sim_drone.eyes = RoomEyes(sim_drone, **kw)
        return sim_drone
    return put


def search(drone, dsl="find(backpack,bottle);", cancel=None):
    if not drone.flying:
        assert run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None).ok
    events = []
    result = run_step(drone, compile_plan(dsl)[0], cancel or threading.Event(),
                      lambda kind, **data: events.append({"type": kind, **data}))
    return result, [e for e in events if e["type"] == "find.look"]


def off(drone, bearing):
    return abs((drone.yaw() - bearing + 180) % 360 - 180)


# ---- the words ---------------------------------------------------------------------------------
def test_other_words_for_a_thing_name_it_as_the_model_does():
    assert [thing_named(w) for w in ("Backpack", "my rucksack", "Water Bottles", "a mug", "cell_phone", "scissors")] == \
        ["backpack", "backpack", "bottle", "cup", "cell phone", "scissors"]
    assert thing_named("stapler") is None and thing_named("") is None
    assert all(thing_named(name) == name for name in THINGS)


def test_a_slip_is_asked_about_and_not_corrected():
    assert nearest_name("umbrela") == "umbrella" and nearest_name("stapler") is None
    with pytest.raises(PlanError, match=r"recognise an umbrela\. .*\(is it an umbrella\?\)"):
        compile_plan("find(umbrela)")


def test_the_thing_that_a_request_names_is_told_to_a_plan_without_a_find(looking):
    assert [named_in(text) for text in ("Go up to the orange cup", "I want to sit on the kitchen table", "Take me up a metre")] == \
        ["cup", "dining table", None]
    drone, limits, llm = looking(things={"cup": (0, 0.9)}), Envelope(), FakeLLM("tk(1);near;", "tk(1);find(cup);near;")
    limits.can_find = True
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits)
    fly(session, "Go up to my cup")
    session.close()
    assert "put find(cup); before it, as in tk(1);find(cup);near;" in llm.requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("dsl, corrected", [
    ("find(cup);o;mr(1);", "take off first with tk(height), as in tk(1);find(cup);o;mr(1);"),
    ("tk(1);find(cup);rtl;ld;", "land once, at the very end, as in tk(1);find(cup);rtl;"),
    ("tk(1);find(cup);mr(1);ld;", "or leave it out, as in tk(1);find(cup);o;mr(1);ld;")])
def test_a_refused_plan_is_shown_corrected(dsl, corrected):
    limits = Envelope()
    limits.can_find = True
    with pytest.raises(PlanError) as refused:
        check_plan(compile_plan(dsl), PoseState(), limits)
    assert str(refused.value).endswith(corrected)


@pytest.mark.parametrize("question, request_, sent_back", [
    ("Where is your cup?", "Where is my cup?", True), ("Is the cup in the room?", "Is my cup in the room?", True),
    ("Which cup is yours, the red one?", "Where is my cup?", False), ("How far?", "Go forward", False),
    ("The camera cannot recognise a stapler. What else?", "Where is my stapler?", False)])
def test_a_question_that_only_repeats_the_request_is_sent_back(question, request_, sent_back):
    assert bool(doubt_question(question, request_)) == sent_back


def test_a_mixed_up_name_counts_unless_it_is_wanted_for_itself():
    assert names_for("backpack", ("backpack", "bottle")) == ("backpack", "handbag", "suitcase")
    assert names_for("backpack", ("backpack", "handbag")) == ("backpack", "suitcase")
    assert names_for("bottle", ("bottle",)) == ("bottle",)


@pytest.mark.parametrize("words, thing, wanted", [
    ("my blue bottle", "bottle", "blue bottle"), ("the orange cup", "cup", "orange cup"),
    ("My Water Bottle", "bottle", "bottle"), ("red wine glass", "wine glass", "red wine glass"),
    ("a chair with a laptop on it", "chair", "chair with a laptop on it"), ("hot dog", "hot dog", "hot dog"),
    ("bottle to drink from", "bottle", "bottle to drink from"), ("grey rucksack", "backpack", "grey rucksack"),
    ("bottle opener", None, None), ("red stapler", None, None), ("", None, None),
])
def test_a_description_is_kept_with_the_thing_it_is_about(words, thing, wanted):
    assert (thing_in(words), wanted_thing(words)) == (thing, wanted)


# ---- the plan and its check --------------------------------------------------------------------
@pytest.mark.parametrize("dsl, args", [
    ("find(backpack)", ("backpack",)), ("find(my rucksack, 'water bottle')", ("backpack", "bottle")),
    ("find(bag pack,backpack)", ("backpack",)), ("find(my blue bottle,a bottle)", ("blue bottle", "bottle")),
])
def test_find_takes_the_things_to_look_for(dsl, args):
    (step,) = compile_plan(dsl)
    assert (step.name, step.args) == ("find", args)
    assert compile_plan(step.rendered)[0].args == args


@pytest.mark.parametrize("dsl, said", [("find()", "1 to 3"), ("find", "1 to 3"), ("find(cup,,dog)", "1 to 3"),
                                       ("find(cup,dog,cat,bed)", "1 to 3"), ("find(stapler)", "a stapler")])
def test_find_refuses_what_it_cannot_look_for(dsl, said):
    with pytest.raises(PlanError, match=said):
        compile_plan(dsl)


@pytest.mark.parametrize("dsl, refused", [
    ("tk(1);find(cup);ld;", None), ("tk(1);find(cup);find(dog);mu(0.2);tcw(90);hv(1);rtl;", None),
    ("tk(1);find(cup);o;mf(1);ld;", None), ("find(cup);", "flying"), ("tk(1);find(cup);mf(1);", "which way"),
    ("tk(1);find(cup);tcw(90);ml(0.5);", "which way"), ("tk(1);find(cup);go(1,0,0);", "which way"),
    ("tk(1);find(cup);ld;tk(1);", "after a find"),
])
def test_nothing_flies_sideways_on_a_heading_nobody_knows(dsl, refused):
    check = lambda: check_plan(compile_plan(dsl), PoseState(), Envelope(can_find=True))  # noqa: E731
    if refused is None:
        check()
        return
    with pytest.raises(PlanError, match=refused):
        check()


def test_without_a_camera_find_is_refused_and_not_offered():
    with pytest.raises(PlanError, match="camera"):
        check_plan(compile_plan("tk(1);find(cup);"), PoseState(), Envelope())
    assert "find(" not in _prompt("planner.txt", Envelope(), short=True)
    assert "`find(" in _prompt("planner.txt", Envelope(can_find=True), short=True)


# ---- the search --------------------------------------------------------------------------------
def test_it_stops_at_the_first_thing_wanted_and_faces_it(looking):
    drone = looking(things={"backpack": (115, 0.8), "bottle": (20, 0.9)})
    result, looks = search(drone)
    assert result.status == "verified" and result.observed["found"] == "backpack"
    assert result.reason == "Found a backpack (80%), facing it, about 2.8 m away"
    assert off(drone, 115) <= 10
    assert [e["look"] for e in looks][:3] == [1, 2, 3] and looks[-1]["check"] and looks[-1]["look"] is None
    assert looks[0]["seen"] == "bottle"  # passed on the way, and not taken


def test_it_turns_back_to_the_second_choice_after_the_whole_circle(looking):
    drone = looking(things={"bottle": (80, 0.9)})
    result, looks = search(drone)
    assert result.observed["found"] == "bottle" and off(drone, 80) <= 10
    assert [e["look"] for e in looks if e["look"]] == list(range(1, 9))


def test_a_bag_by_another_name_is_found_and_said_to_be_one(looking):
    result, looks = search(looking(things={"handbag": (0, 0.8)}))
    assert result.observed["found"] == "backpack" and result.observed["seen_as"] == "handbag"
    assert result.reason == "Found a bag, most likely the backpack (80%), facing it, about 2.8 m away"
    assert (looks[-1]["seen"], looks[-1]["seen_as"]) == ("backpack", "handbag")


@pytest.mark.parametrize("sure", [(0.9, 0.0), (0.45, 0.45)])
def test_one_picture_is_not_enough(looking, sure):
    result, looks = search(looking(things={"backpack": (45, sure)}), "find(backpack);")
    assert result.found_nothing and not result.ok and result.observed == {"found": None, "looks": len(looks)}
    assert sum(e["check"] for e in looks) >= 3
    assert result.reason == "Looked all the way round and did not see a backpack"


def test_a_check_that_no_longer_sees_it_finds_nothing(looking, monkeypatch):
    """Seen to the side once more, then gone when the drone turned to it."""
    drone, shown = looking(), iter([True, True])
    beside = Sight("backpack", 0.7, (0.8, 0.4, 0.9, 0.6))
    monkeypatch.setattr(drone.eyes, "look", lambda *a: Look(JPEG, [beside] if next(shown, False) else [], 0))
    result, looks = search(drone, "find(backpack);")
    assert [bool(e["seen"]) for e in looks[:4]] == [True, True, False, False]
    assert result.found_nothing


def test_the_circle_goes_all_the_way_round_once(looking):
    drone = looking()
    result, looks = search(drone)
    assert result.found_nothing and "a backpack or a bottle" in result.reason
    turned = [(b - a) % 360 for a, b in zip(drone.eyes.facing, drone.eyes.facing[1:])]
    assert len(looks) == 8 and all(35 < t < 55 for t in turned)


def test_lost_video_ends_the_search_as_a_fault(looking):
    from drone_harness.drone.driver import DroneError

    with pytest.raises(DroneError, match="no new pictures"):
        search(looking(lost_after=2))
    with pytest.raises(DroneError, match="could not start: no picture came"):
        search(looking(problem="no picture came"))


def test_the_operator_can_stop_it_at_any_look(looking):
    drone, cancel = looking(), threading.Event()
    drone.eyes.at_look = lambda n: n == 3 and cancel.set()
    result, _ = search(drone, cancel=cancel)
    assert result.status == "cancelled" and len(drone.eyes.facing) == 3


def test_a_turn_that_went_wrong_is_turned_again_from_where_it_ended(looking, monkeypatch):
    from drone_harness.drone.driver import NoReply

    drone = looking(things={"backpack": (90, 0.9)})
    run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None)
    rotate, sent = drone.rotate, []

    def half_then_silent(degrees):
        sent.append(degrees)
        if len(sent) == 1:
            rotate(degrees / 2)
            raise NoReply("The drone did not answer")
        rotate(degrees)

    monkeypatch.setattr(drone, "rotate", half_then_silent)
    result, _ = search(drone)
    assert result.observed["found"] == "backpack" and off(drone, 90) <= 10


def test_a_refused_turn_is_tried_again_but_not_at_the_landing_battery(looking, monkeypatch):
    from drone_harness.drone.driver import DroneError, LowBattery

    monkeypatch.setattr("drone_harness.flight.executor.REFUSED_S", 0.01)
    drone = looking(things={"backpack": (90, 0.9)})
    run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None)
    rotate, errors = drone.rotate, [DroneError("cw 45: error Not joystick")]

    def refuses(degrees):
        if errors:
            raise errors.pop()
        rotate(degrees)

    monkeypatch.setattr(drone, "rotate", refuses)
    result, _ = search(drone)
    assert result.observed["found"] == "backpack" and off(drone, 90) <= 10
    errors.append(LowBattery("time to land"))
    with pytest.raises(LowBattery):
        search(drone, "find(cup);")  # nothing to see, so it has to turn


def test_a_drone_that_no_longer_turns_ends_the_search(looking, monkeypatch):
    from drone_harness.drone.driver import DroneError, NoReply

    drone = looking()
    run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None)
    tries = []

    def silent(degrees):
        tries.append(degrees)
        raise NoReply("The drone did not answer")

    monkeypatch.setattr(drone, "rotate", silent)
    with pytest.raises(DroneError, match="The search stopped"):
        search(drone)
    assert len(tries) == 6 and len(drone.eyes.facing) == 1  # three turns, each sent twice


# ---- the second opinion -------------------------------------------------------------------------
class Opinion:
    """Judges by where the drone faces: {bearing: (fits, what)}, and None for a model that never answers."""

    def __init__(self, drone, says):
        self.drone, self.says, self.asked = drone, says, []

    def __call__(self, jpeg, box, thing, wanted, cancel):
        self.asked.append((thing, wanted, round(self.drone.yaw())))
        near = min(self.says, key=lambda bearing: off(self.drone, bearing))
        fits, what = self.says[near]
        return Verdict(fits, what, "DeepSeek", "deepseek-flash", 700) if fits is not None else Verdict(None, problem="no answer in time")


def judged(drone, dsl, says):
    drone.eyes.judge = Opinion(drone, says)
    events = []
    assert run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None).ok
    result = run_step(drone, compile_plan(dsl)[0], threading.Event(), lambda kind, **data: events.append({"type": kind, **data}))
    return result, [e for e in events if e["type"] == "find.verdict"]


class TwoBottles(RoomEyes):
    """Two things of one name, which RoomEyes' dictionary cannot hold."""

    def look(self, cancel, rank, enough, pictures=0):
        first = super().look(cancel, rank, enough)
        kept, self.things = self.things, {"bottle": self.other}
        second = super().look(cancel, rank, enough)
        self.things = kept
        self.facing.pop()
        return Look(JPEG, [*first.sights, *second.sights], time.monotonic())


@pytest.mark.parametrize("red, blue", [(20, 140), (20, 38), (330, 352)])
def test_the_wrong_one_is_passed_by_and_the_circle_goes_on(sim_drone, red, blue):
    sim_drone.eyes = TwoBottles(sim_drone, things={"bottle": (red, 0.9)})
    sim_drone.eyes.other = (blue, 0.8)
    result, verdicts = judged(sim_drone, "find(blue bottle)", {red: (False, "red bottle on a desk"), blue: (True, "blue bottle by a lamp")})
    assert result.ok and off(sim_drone, blue) < 6, result.reason
    assert result.reason == "Found a blue bottle (80%), facing it, about 1.4 m away. DeepSeek sees: blue bottle by a lamp"
    asked = sim_drone.eyes.judge.asked
    assert asked[0][:2] == ("a bottle", "blue bottle") and len(asked) == len(verdicts) <= 2  # none is asked about twice
    assert verdicts[-1]["fits"] is True and result.observed["checked_by"] == "deepseek-flash"


def test_only_the_wrong_one_is_nothing_found_and_says_what_it_was(looking):
    drone = looking(things={"bottle": (100, 0.9)})
    result, verdicts = judged(drone, "find(blue bottle)", {100: (False, "red bottle on a desk")})
    assert result.found_nothing and len(verdicts) == 1
    assert result.reason == ("Looked all the way round and did not see a blue bottle. "
                             "Not what was asked for: red bottle on a desk")
    assert result.observed["rejected"][0]["wanted"] == "blue bottle"


def test_a_rejected_thing_can_still_be_the_second_choice(looking):
    drone = looking(things={"bottle": (100, 0.9)})
    result, _ = judged(drone, "find(blue bottle,cup,bottle)", {100: (False, "red bottle")})
    assert result.found_nothing  # the plain bottle was turned back to, and asked about for itself
    assert [w for _, w, _ in drone.eyes.judge.asked] == ["blue bottle", "bottle"]


@pytest.mark.parametrize("dsl, reason", [
    ("find(blue bottle)", "Found a bottle (90%), facing it, about 1.4 m away. No LLM could check that it is a blue bottle"),
    ("find(bottle)", "Found a bottle (90%), facing it, about 1.4 m away")])
def test_without_an_answer_what_yolo_saw_stands_and_says_it_was_not_checked(looking, dsl, reason):
    result, verdicts = judged(looking(things={"bottle": (100, 0.9)}), dsl, {100: (None, "")})
    assert result.ok and result.reason == reason and verdicts[0]["fits"] is None


def test_a_checked_bag_is_the_backpack_and_not_most_likely(looking):
    result, _ = judged(looking(things={"handbag": (100, 0.7)}), "find(backpack)", {100: (True, "grey backpack")})
    assert result.reason == "Found a backpack (70%), facing it, about 2.8 m away. DeepSeek sees: grey backpack"


# ---- what is seen only faintly ---------------------------------------------------------------------
@pytest.mark.parametrize("says, found", [(True, True), (False, False), (None, False)])
def test_a_faint_sight_counts_only_by_the_word_of_an_llm(looking, says, found):
    drone = looking(things={"tv": (100, 0.3)})
    result, verdicts = judged(drone, "find(tv)", {100: (says, "black tv on the wall")})
    assert result.ok == found and [v["fits"] for v in verdicts] == [says]
    assert drone.eyes.facing[8:] and not found or off(drone, 100) < 6  # after the whole circle


@pytest.mark.parametrize("again, found", [(0.6, True), (0.45, False)])
def test_without_an_llm_a_faint_sight_has_to_be_seen_well_the_second_time(looking, again, found):
    drone = looking(things={"tv": (90, (0.3, again))})
    assert search(drone, "find(tv)")[0].ok == found


def test_the_first_choice_seen_faintly_comes_before_the_second_seen_well(looking):
    drone = looking(things={"backpack": (200, 0.3), "bottle": (45, 0.9)})
    result, _ = judged(drone, "find(backpack,bottle)", {200: (True, "grey backpack"), 45: (True, "bottle")})
    assert result.observed["found"] == "backpack" and off(drone, 200) < 6


def test_only_a_few_faint_sights_are_looked_at_again(sim_drone):
    sim_drone.eyes = RoomEyes(sim_drone, things={name: (at, 0.3) for name, at in (("backpack", 0), ("handbag", 90), ("suitcase", 180))})
    sim_drone.eyes.things |= {"tv": (270, 0.3)}
    result, verdicts = judged(sim_drone, "find(backpack,tv)", {0: (False, "a")})
    assert result.found_nothing and len(verdicts) == 3


# ---- the LLM looks at the whole pictures too ---------------------------------------------------
class Watcher(Opinion):
    """Sees things in whole pictures as well: {wanted: (bearing, how often)}. Its answers come at once, or with the next look."""

    def __init__(self, drone, sees, says=None, late=False):
        super().__init__(drone, says or {0: (True, "")})
        self.sees, self.late, self.open = dict(sees), late, []

    def glance(self, jpeg, wanted):
        glance = Glance("DeepSeek", "deepseek-flash")
        bearing, times = self.sees.get(wanted, (0, 0))
        ahead = (bearing - self.drone.yaw() + 180) % 360 - 180
        if times and abs(ahead) < VIEW_DEG / 2:
            self.sees[wanted] = (bearing, times - 1)
            glance.at = (0.5 + ahead / VIEW_DEG, 0.6)
        for one in self.open:
            one.done.set()
        self.open = [glance]
        if not self.late or abs(ahead) < 6:
            glance.done.set()
        return glance


def watched(drone, dsl, sees, **kw):
    drone.eyes.judge = Watcher(drone, sees, **kw)
    events = []
    assert run_step(drone, compile_plan("tk(1)")[0], threading.Event(), lambda *a, **k: None).ok
    result = run_step(drone, compile_plan(dsl)[0], threading.Event(), lambda kind, **data: events.append({"type": kind, **data}))
    return result, [e for e in events if e["type"] == "find.verdict"]


@pytest.mark.parametrize("late", [False, True])
def test_what_only_the_llm_sees_is_found_if_it_sees_it_twice(looking, late):
    drone = looking()
    result, (verdict,) = watched(drone, "find(blue bottle)", {"blue bottle": (100, 9)}, late=late)
    assert result.ok and off(drone, 100) < 6 and len(drone.eyes.facing) < 8, result.reason  # no whole circle
    assert result.reason == "Found a blue bottle, facing it. DeepSeek sees it there, YOLO does not"
    assert result.observed["checked_by"] == "deepseek-flash" and drone.found.wanted == "blue bottle"
    assert (verdict["fits"], verdict["wanted"], verdict["heading"]) == (True, "blue bottle", round(drone.found.heading))


def test_what_the_llm_does_not_see_again_is_not_found(looking):
    drone = looking()
    result, verdicts = watched(drone, "find(blue bottle)", {"blue bottle": (100, 1)})
    assert result.found_nothing and not verdicts and len(drone.eyes.facing) == 9


def test_an_llm_that_does_not_answer_is_waited_for_once(looking, monkeypatch):
    monkeypatch.setattr("drone_harness.flight.search.LIMIT_S", 0.2)
    drone = looking()
    watcher = drone.eyes.judge = Watcher(drone, {"bottle": (100, 1)})
    answer = watcher.glance

    def glance(jpeg, wanted):
        glance = answer(jpeg, wanted)
        if off(drone, 100) < 6:
            glance.done.clear()
        return glance

    watcher.glance = glance
    result = search(drone, "find(bottle)")[0]
    assert result.found_nothing and len(drone.eyes.facing) == 11  # two more looks, without it


def test_yolo_finds_what_the_llm_pointed_at_and_the_part_of_the_picture_is_judged(looking):
    drone = looking(things={"bottle": (100, (0.0, 0.9))})
    result, (verdict,) = watched(drone, "find(blue bottle)", {"blue bottle": (100, 9)}, says={100: (False, "red bottle")})
    assert result.found_nothing and verdict["what"] == "red bottle"


def test_a_second_choice_that_the_llm_sees_waits_for_the_end_of_the_circle(looking):
    drone = looking(things={"backpack": (300, 0.9)})
    assert watched(drone, "find(backpack,bottle)", {"bottle": (45, 9)})[0].observed["found"] == "backpack"
    drone = looking()
    assert watched(drone, "find(backpack,bottle)", {"bottle": (45, 9)})[0].observed["found"] == "bottle"


def test_a_picture_that_the_llm_sees_too_needs_fewer_from_yolo(looking):
    drone, asked = looking(), []
    plain, drone.eyes.look = drone.eyes.look, lambda *a: asked.append(a[-1]) or drone.eyes.plain(*a)
    drone.eyes.plain = plain
    assert search(drone, "find(bottle)")[0].found_nothing
    drone.eyes.judge = Watcher(drone, {})
    assert search(drone, "find(bottle)")[0].found_nothing
    assert asked == [eyes_module.PICTURES] * 8 + [eyes_module.QUICK] * 8


def test_the_first_model_alone_looks_at_whole_pictures_and_may_fail():
    seers = [Seer("yes 25 60"), Seer("yes 1 1")]
    judge = Judge([Viewer(f"V{n}", f"m{n}", seer) for n, seer in enumerate(seers)])
    glance = judge.glance(JPEG, "blue bottle")
    assert glance.done.wait(2) and (glance.at, glance.by, glance.model, glance.problem) == ((0.25, 0.6), "V0", "m0", "")
    text, image = seers[0].requests[0]["messages"][0]["content"]
    assert "to find: blue bottle" in text["text"] and image["image_url"]["url"].startswith("data:image/jpeg") and not seers[1].requests
    failing = Judge([Viewer("V", "m", Seer(RuntimeError("offline")))]).glance(JPEG, "blue bottle")
    assert failing.done.wait(2) and failing.at is None and "offline" in failing.problem
    assert Judge([]).glance(JPEG, "blue bottle") is None
    assert Judge([Viewer("Local", "m", Seer("yes 1 1"), scans=False)]).glance(JPEG, "blue bottle") is None


def test_where_the_llm_points_is_read_and_anything_else_is_no_answer():
    assert read_glance("yes 35 60") == (0.35, 0.6) and read_glance("`Yes, 0, 100`") == (0.0, 1.0)
    assert read_glance("no") is None and read_glance("No.") is None
    for text in ("yes", "yes 350 60", "maybe", ""):
        with pytest.raises(ValueError):
            read_glance(text)


def test_a_thing_seen_under_two_names_is_seen_more_surely():
    box, near_it = (0.4, 0.4, 0.5, 0.6), (0.41, 0.4, 0.5, 0.61)
    look = Look(JPEG, [Sight("handbag", 0.4, box), Sight("backpack", 0.3, near_it), Sight("suitcase", 0.45, (0.8, 0.4, 0.9, 0.6))])
    bag, other = sorted(look.named(("backpack", "handbag", "suitcase")), key=lambda s: s.box)
    assert (bag.name, round(bag.confidence, 2)) == ("handbag", 0.58) and other.confidence == 0.45
    assert look.named(("backpack",)) == []  # alone, neither is sure enough


# ---- the colour, without an LLM ----------------------------------------------------------------------
RED, BLUE, GREY = (200, 30, 30), (20, 60, 200), (90, 90, 90)


@pytest.mark.parametrize("shade, wanted, other", [
    (RED, "blue bottle", "blue"), (BLUE, "red bottle", "red"), (BLUE, "blue bottle", ""), (RED, "dark red bottle", ""),
    (GREY, "blue bottle", ""), (RED, "bottle", ""), (RED, "old bottle", ""), (RED, "bottle next to the blue chair", "")])
def test_a_plain_colour_tells_what_is_not_the_thing(shade, wanted, other):
    assert other_colour(picture(shade), (0.4, 0.4, 0.5, 0.6), wanted) == other


def test_without_an_llm_the_wrong_colour_is_passed_by(looking, monkeypatch):
    drone = looking(things={"bottle": (100, 0.9)})
    monkeypatch.setitem(globals(), "JPEG", picture(RED))
    result, _ = search(drone, "find(blue bottle)")
    assert result.found_nothing and result.reason.endswith("Not what was asked for: a bottle that is not blue")
    assert search(drone, "find(red bottle)")[0].ok
    result, verdicts = judged(drone, "find(blue bottle)", {100: (None, "")})  # nor with one that does not answer
    assert result.found_nothing and verdicts[0]["by"] == "Its colour"


class Seer:
    """A model that takes pictures: answers with `says` (an exception is raised) after `after` seconds."""

    def __init__(self, says, after=0.0):
        self.says, self.after, self.requests = says, after, []
        self.chat = self.completions = self

    def create(self, **request):
        self.requests.append(request)
        time.sleep(self.after)
        if isinstance(self.says, Exception):
            raise self.says
        from types import SimpleNamespace as N
        return N(choices=[N(message=N(content=self.says))], usage=N(prompt_tokens=9, completion_tokens=8))


BOX = (0.4, 0.4, 0.5, 0.6)


def ask(*seers, cancel=None, heard=lambda *a: None):
    judge = Judge([Viewer(f"V{n}", f"m{n}", seer) for n, seer in enumerate(seers)], heard)
    return judge(JPEG, BOX, "a bottle", "blue bottle", cancel or threading.Event())


@pytest.mark.parametrize("text, answer", [
    ("1: Blue bottle on a desk.\n2: yes", (True, "blue bottle on a desk")), ("1: No bottle, only a wall\n2: No.", (False, "no bottle, only a wall")),
    ("1: yes\n2: Blue bottle on a desk.", (True, "blue bottle on a desk")), ("No\nIt is a red bottle.", (False, "red bottle")),
    ("1. **no**, a TV", (False, "TV")), ("**1: Yes**\n\n**2: TV on a wall**", (True, "TV on a wall"))])
def test_the_two_lines_are_read_however_they_are_written(text, answer):
    assert read_answer(text) == answer


def test_the_question_has_the_operators_words_and_the_part_of_the_picture():
    from PIL import Image

    seer, heard = Seer("1: blue bottle\n2: yes"), []
    verdict = ask(seer, heard=lambda *a: heard.append(a))
    assert (verdict.fits, verdict.what, verdict.by, verdict.model) == (True, "blue bottle", "V0", "m0")
    text, image = seer.requests[0]["messages"][0]["content"]
    assert "may be a bottle" in text["text"] and "to find: blue bottle" in text["text"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,") and len(heard) == 1
    with Image.open(BytesIO(part_around(JPEG, BOX))) as part:
        assert part.size == (240, 240)  # 2.5 times its height of 96 pixels
    with Image.open(BytesIO(part_around(JPEG, (0.98, 0.0, 1.0, 0.9)))) as part:
        assert part.size == (480, 480)  # no larger than the picture
        assert part.getpixel((235, 240))[0] < 100 and part.getpixel((400, 240))[0] > 120  # the thing stays in the middle


def test_the_llm_is_not_asked_about_a_shade():
    seer = Seer("1: blue bottle\n2: yes")
    Judge([Viewer("V", "m", seer)])(JPEG, BOX, "a bottle", "dark-blue bottle on the light table", threading.Event())
    assert "to find: blue bottle on the light table\n" in seer.requests[0]["messages"][0]["content"][0]["text"]


@pytest.mark.parametrize("wanted, what, fits", [
    ("blue bottle", "blue bottle with a red cap on a yellow stand", True), ("yellow bottle", "red bottle on a yellow stand", False),
    ("cup", "white mug next to a bottle", True), ("cup", "blue bottle on a shelf", False), ("suitcase", "grey backpack on a desk", False),
    ("red bottle", "orange plastic bottle", True), ("blue backpack", "black bag on a chair", True), ("blue bottle", "a bottle", True)])
def test_a_yes_that_its_own_words_contradict_is_a_no(wanted, what, fits):
    judge = Judge([Viewer("V", "m", Seer(f"1: {what}\n2: yes"))])
    assert judge(JPEG, BOX, "a thing", wanted, threading.Event()).fits is fits


def test_a_failing_a_silent_and_a_slow_model_give_way_to_the_next(monkeypatch):
    from drone_harness.vision import judge as module

    monkeypatch.setattr(module, "BACKUP_S", 0.1)
    monkeypatch.setattr(module, "LIMIT_S", 0.5)
    good = "1: no\n2: red bottle"
    for first in (Seer(RuntimeError("offline")), Seer("maybe"), Seer(good, after=2)):
        assert (v := ask(first, Seer(good))).by == "V1" and v.fits is False
    started = time.monotonic()
    nobody = ask(Seer(good, after=2), Seer(RuntimeError("no such model")))
    assert nobody.fits is None and "no such model" in nobody.problem and time.monotonic() - started < 1
    assert ask(Seer(RuntimeError("offline"))).fits is None and ask().fits is None


def test_the_operator_does_not_wait_for_a_second_opinion():
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    started = time.monotonic()
    assert ask(Seer("1: yes", after=2), cancel=cancel).fits is None and time.monotonic() - started < 0.5


def test_a_mission_asks_the_viewers_and_the_page_hears_the_verdict(looking, tmp_path):
    drone, limits = looking(things={"bottle": (80, 0.9)}), Envelope()
    planner = Planner(FakeLLM("Parts: x\nPlan: tk(1);find(blue bottle);ld;"), model="m", envelope=limits)
    seer = Seer("1: yes\n2: Blue bottle on a desk")
    planner.providers = type("P", (), {"viewers": lambda self: [Viewer("DeepSeek", "deepseek-flash", seer)],
                                       "levels": lambda self, model: ["instant"], "offered": lambda self: ["m"]})()
    session = FlightSession(drone, planner=planner, envelope=limits, runtime_dir=tmp_path)
    bridge = ContractBridge(session)
    run = fly(session, "Find my blue bottle, then land")
    assert run["summary"] == "I found it, about 1.4 m in front of me. Then I landed."
    (verdict,) = [e for e in bridge.events_after(0) if e["type"] == "find.verdict"]
    assert (verdict["wanted"], verdict["fits"], verdict["what"], verdict["by"]) == ("blue bottle", True, "blue bottle on a desk", "DeepSeek")
    (saved,) = session.folder.glob("run_*.json")
    calls = json.loads(saved.read_text())["llm_calls"]
    assert {c["purpose"] for c in calls} == {"plan", "look"} and "ok" in [c["outcome"] for c in calls[1:]]
    session.close()


def test_the_viewers_need_not_be_turned_on(tmp_path):
    from drone_harness.planner.providers import Model, Provider, Providers

    providers = Providers()
    assert providers.viewers() == []
    qwen, flash = Model("qwen3.5:2b-q4_K_M", "Qwen", ["instant"], ""), Model("deepseek-flash", "Flash", ["instant"], "")
    providers.providers = [Provider("ollama", "Ollama", "http://127.0.0.1:1", models=[qwen], on=[]),
                           Provider("deepseek", "DeepSeek", "http://127.0.0.1:1", key="k", models=[flash], on=[])]
    assert [(v.name, v.model, v.scans) for v in providers.viewers()] == [("DeepSeek", "deepseek-flash", True), ("Qwen", "qwen3.5:2b-q4_K_M", False)]


def test_ollama_gets_a_picture_its_own_way():
    from drone_harness.planner.ollama import OllamaClient

    message = {"role": "user", "content": [{"type": "text", "text": "What?"},
                                           {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}]}
    assert OllamaClient._with_pictures(message) == {"role": "user", "content": "What?", "images": ["QUJD"]}
    assert OllamaClient._with_pictures({"role": "user", "content": "hi"}) == {"role": "user", "content": "hi"}


# ---- the watch on the video --------------------------------------------------------------------
class Video:
    """A camera whose picture a test changes."""

    def __init__(self, fps=100):
        self.shade, self.problem, self.on, self.fps, self.viewers = 90, None, True, fps, 0
        self._at, self._jpeg = 0.0, None

    def frame(self, viewer="live", full=False):
        self.viewers += viewer == "find"
        if self.problem:
            raise CameraUnavailable(self.problem)
        now = time.monotonic()
        if self.on and now - self._at > 1 / self.fps:
            self._at, self._jpeg = now, picture(self.shade)
        return self._jpeg


def look(eyes, rank=lambda look: 0, enough=0):
    """One picture, unless a test wants the best of a few."""
    return eyes.look(threading.Event(), rank, enough)


@pytest.fixture
def watch(monkeypatch):
    for name, value in (("SETTLE_S", 0.05), ("LOOK_S", 0.3), ("LOST_S", 0.5), ("POLL_S", 0.002)):
        monkeypatch.setattr(eyes_module, name, value)
    opened = []

    def start(model=lambda picture: [], video=None):
        eyes = Eyes(video or Video(), model)
        opened.append(eyes)
        eyes.open()
        return eyes
    yield start
    for eyes in opened:
        eyes.close()


def test_a_look_is_judged_on_a_picture_from_after_the_drone_stopped(watch):
    eyes = watch(lambda image: [Sight("cup", 0.9, (0.4, 0.4, 0.6, 0.6))])
    assert eyes.wait_ready(threading.Event(), 2) is None
    assert eyes.showing() is None  # nothing is looked for yet, so the model has no work
    with eyes.hunting():
        asked = time.monotonic()
        seen = look(eyes)
        assert seen.at >= asked + 0.05 and seen.named(("cup",))[0].bearing == pytest.approx(0, abs=0.1)
        assert eyes.showing().sights
    assert eyes.showing() is None


def test_a_look_is_the_best_of_a_few_pictures(watch):
    from itertools import cycle

    sure = cycle([0.1, 0.5, 0.9])  # any few in a row have the best one
    eyes = watch(lambda image: [Sight("cup", next(sure), (0.4, 0.4, 0.6, 0.6))])
    rank = lambda look: look.sights[0].confidence  # noqa: E731
    assert eyes.wait_ready(threading.Event(), 2) is None
    with eyes.hunting():
        assert [rank(look(eyes, rank, enough=2)) for _ in range(3)] == [0.9] * 3
        assert rank(look(eyes, rank, enough=0.4)) >= 0.4


def test_a_view_that_still_moves_is_waited_out_but_not_for_ever(watch):
    video = Video()
    eyes = watch(video=video)
    assert eyes.wait_ready(threading.Event(), 2) is None
    stop = threading.Event()

    def turn():
        while not stop.is_set():
            video.shade = 220 - video.shade
            time.sleep(0.003)

    threading.Thread(target=turn, daemon=True).start()
    video.fps = 1000
    with eyes.hunting():
        asked = time.monotonic()
        moving = look(eyes)
        waited = time.monotonic() - asked
    stop.set()
    assert moving is not None and waited < 0.5


def test_a_turn_that_the_video_showed_to_the_end_is_not_waited_for(watch, monkeypatch):
    monkeypatch.setattr(eyes_module, "SETTLE_S", 5.0)
    monkeypatch.setattr(eyes_module, "LOOK_S", 5.0)
    monkeypatch.setattr(eyes_module, "QUIET_S", 0.05)
    video = Video()
    eyes = watch(video=video)
    assert eyes.wait_ready(threading.Event(), 2) is None
    with eyes.hunting():
        for shade in (200, 90):
            time.sleep(0.05)
            video.shade = shade  # as if it turned
            time.sleep(0.05)
            asked = time.monotonic()
            assert look(eyes) is not None and time.monotonic() - asked < 0.4
        video.fps = 30
        assert look(eyes) is None  # nothing moved since, so only the clock can tell


def test_video_that_stops_is_no_picture_and_comes_back(watch):
    video = Video()
    eyes = watch(video=video)
    assert eyes.wait_ready(threading.Event(), 2) is None
    video.on = False
    with eyes.hunting():
        assert look(eyes) is None
        video.on = True
        assert look(eyes) is not None


def test_a_camera_that_fails_at_first_is_not_held_against_it(watch):
    video = Video()
    video.problem = "Could not read the camera stream."
    eyes = watch(video=video)
    assert eyes.wait_ready(threading.Event(), 0.1) == "Could not read the camera stream"
    video.problem = None
    assert eyes.wait_ready(threading.Event(), 2) is None


def test_a_model_that_cannot_load_is_said_at_once_and_tried_again_next_time(watch):
    class Model:
        fails = True

        def load(self):
            if self.fails:
                raise RuntimeError("no such file")

        def __call__(self, image):
            return []

    model = Model()
    eyes = watch(model)
    started = time.monotonic()
    assert "did not load (no such file)" in eyes.wait_ready(threading.Event(), 5)
    assert time.monotonic() - started < 2
    model.fails = False
    eyes.open()
    assert eyes.wait_ready(threading.Event(), 2) is None


def test_a_model_that_breaks_ends_the_look_not_the_server(watch):
    def broken(image):
        raise RuntimeError("out of memory")

    eyes = watch(broken)
    assert eyes.wait_ready(threading.Event(), 2) is None
    with eyes.hunting():
        assert look(eyes) is None
    assert "out of memory" in eyes.trouble() and "out of memory" in eyes.wait_ready(threading.Event(), 0.1)


def test_yolo_takes_two_sizes_in_turn_and_keeps_to_the_one_that_shows_what_is_flown_to():
    sizes, shows = [], {960: ["bottle"], 640: ["chair"]}

    class Model:
        def predict(self, picture, imgsz, **kw):
            sizes.append(imgsz)
            box = lambda n: type("Box", (), {"cls": n, "conf": 0.5, "xyxyn": [(0.4, 0.4, 0.5, 0.6)]})()  # noqa: E731
            return [type("Result", (), {"names": shows[imgsz], "boxes": [box(n) for n in range(len(shows[imgsz]))]})()]

    model = Yolo()
    model._model = Model()
    for _ in range(4):
        model(None)
    assert sizes == [640, 960, 640, 960]
    for _ in range(4):
        model(None, close=("bottle", "vase"))
    assert sizes[4:] == [640, 960, 960, 960]
    shows[960] = []
    for _ in range(3):
        model(None, close=("bottle",))
    assert sizes[8:] == [960, 640, 960]


def test_closed_eyes_let_the_camera_rest(watch):
    video = Video()
    eyes = watch(video=video)
    assert eyes.wait_ready(threading.Event(), 2) is None
    eyes.close()
    time.sleep(0.1)
    asked = video.viewers
    time.sleep(0.1)
    assert video.viewers == asked


# ---- a whole mission ---------------------------------------------------------------------------
def fly(session, request):
    session.submit(request)
    deadline = time.monotonic() + 20
    time.sleep(0.05)
    while session.busy and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not session.busy
    return session.run.to_dict()


def test_a_mission_finds_shows_and_lands(looking, tmp_path):
    drone = looking(things={"bottle": (80, 0.9)})
    llm = FakeLLM("Parts: take off: tk(1)\nPlan: tk(1);find(backpack,bottle);ld;")
    limits = Envelope()  # one for both, as the server has it
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits, runtime_dir=tmp_path)
    bridge = ContractBridge(session)
    run = fly(session, "Find my backpack, or else my bottle, then land")
    assert run["result"] == "completed" and not drone.flying
    assert run["summary"].startswith("I found the bottle, about 1.4 m in front of me. Then I landed.")
    assert "# Looking for things" in llm.requests[0]["messages"][0]["content"]
    assert drone.eyes.calls[0] == "open" and drone.eyes.calls[-1] == "close"

    looks = [e for e in session.events_after(0) if e["type"] == "find.look"]
    saved = sorted((session.folder / "looks").glob("*.jpg"))
    assert len(saved) == len(looks) and saved[0].read_bytes() == JPEG
    (record,) = session.folder.glob("run_*.json")
    assert "data:image" not in record.read_text() and "looks/run_001_01.jpg" in record.read_text()

    shown = [e for e in bridge.events_after(0) if e["type"] == "find.look"]
    assert len(shown) == len(looks) and shown[0]["image"].startswith("data:image/jpeg;base64,")
    assert (shown[-1]["seen"], shown[-1]["check"]) == ("bottle", True) and "seenAs" not in shown[-1]
    assert "seen" not in shown[0] and shown[0]["look"] == 1 and shown[0]["of"] == 8
    session.close()


def test_the_operator_reads_what_it_did_in_its_own_words_and_no_model_names(looking):
    def told(*results, plan="tk(1);find(blue bottle);"):
        return _found_words(list(results), _several(Run(1, "", "ui", plan=plan)))

    def look(dsl, eyes, **judged):
        drone = looking(**eyes)
        if judged:
            drone.eyes.judge = lambda *a: Verdict(judged["fits"], judged.get("what", ""), "DeepSeek", "deepseek-flash", 700)
        return search(drone, dsl + ";")[0]
    bottle = {"things": {"bottle": (0, 0.9)}}
    seen = look("find(blue bottle)", bottle, fits=True, what="blue bottle by a lamp")
    assert told(seen) == ["I found it, about 1.4 m in front of me."] and "DeepSeek sees" in seen.reason
    near = StepResult(compile_plan("near;")[0], "verified", "", {}, {"near": "blue bottle"}, said="I moved closer, from about 1.4 m to 1.1 m.")
    assert told(seen, near) == ["I found it and moved closer, from about 1.4 m to 1.1 m."]
    assert told(near) == [near.said]
    assert told(seen, near, plan="tk(1);find(cup);find(blue bottle);near;") == [
        "I found the blue bottle and moved closer, from about 1.4 m to 1.1 m."]
    assert told(look("find(blue bottle)", bottle, fits=None)) == [
        "I found a bottle, about 1.4 m in front of me, but I couldn't check that it is the blue bottle."]
    assert look("find(cup,dog)", {}).say() == "I looked all the way around and couldn't find the cup or the dog."
    assert look("find(cup)", {}).say() == "I looked all the way around and couldn't find it."
    assert look("find(scissors)", {}).say().endswith("couldn't find the scissors.")


def test_nothing_found_still_lands_and_says_so(looking):
    drone = looking()
    session = FlightSession(drone, strategy="rule_based")
    bridge = ContractBridge(session)
    run = fly(session, "/dsl tk(1);find(cup);ld;")
    assert run["result"] == "failed" and not drone.flying
    assert [s["status"] for s in run["steps"]] == ["verified", "failed", "verified"]
    assert "I looked all the way around and couldn't find it." in run["summary"]
    (why,) = [e for e in bridge.events_after(0) if e["type"] == "diagnosis.created"]
    assert why["failure"] == "not_found"
    session.close()


def test_a_message_for_when_it_was_found_is_not_sent_without_it(looking):
    session = FlightSession(looking(), strategy="rule_based")
    run = fly(session, '/dsl tk(1);find(cup);l("I found your cup!");ld;')
    assert [s["status"] for s in run["steps"]] == ["verified", "failed", "pending", "verified"]
    session.close()


@pytest.mark.parametrize("request_, plans, result", [
    ("Find a cup", ["tk(1);find(cup);", "hv(1);"], "failed"),
    ("Find a cup, then climb 30 cm", ["tk(1);find(cup);mu(0.3);", "mu(0.3);"], "failed"),
    ("Find a cup. If there is none, climb 30 cm", ["tk(1);find(cup);", "tk(1);find(cup);", "mu(0.3);"], "completed")])
def test_a_replan_does_not_hide_that_nothing_was_found(looking, request_, plans, result):
    limits = Envelope()
    llm = FakeLLM(*plans)
    session = FlightSession(looking(), planner=Planner(llm, model="m", envelope=limits), envelope=limits, strategy="llm_replan")
    run = fly(session, request_)
    assert run["result"] == result and (result == "completed" or "I looked all the way around and couldn't find it." in run["summary"])
    session.close()


def test_nothing_found_flies_nothing_else(looking):
    drone = looking()
    session = FlightSession(drone, strategy="rule_based")
    run = fly(session, "/dsl tk(1);find(cup);mu(0.3);ld;")
    assert drone.flying and [s["status"] for s in run["steps"]][2:] == ["pending", "pending"]
    session.close()


def test_the_model_replans_a_search_that_found_nothing(looking):
    drone = looking(things={"dog": (0, 0.9)})
    llm = FakeLLM("tk(1);find(cup);", "find(dog);")
    limits = Envelope()
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits, strategy="llm_replan")
    run = fly(session, "Find a cup. If there is none, do something clever")
    asked = llm.requests[-1]["messages"]
    assert "# Nothing was found" in asked[0]["content"] and '"not_seen": [\n  "cup"' in asked[1]["content"]
    assert run["result"] == "completed" and "I found the dog, " in run["summary"] and "replanned once" in run["summary"]
    session.close()


def test_a_question_after_a_search_that_found_nothing_goes_back_for_a_plan(looking):
    drone, limits = looking(), Envelope()
    llm = FakeLLM("tk(1);find(cup);near;mu(0.3);ld;", 'l("I could not find your cup. What should I do?");', "mu(0.3);ld;")
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits, strategy="llm_replan")
    run = fly(session, "Fly to a cup, then go up 30 cm and land")
    assert "it was a question" in llm.requests[-1]["messages"][1]["content"]
    assert not drone.flying and "mu(0.3);" in [s["command"] for s in run["steps"]]
    session.close()


def test_nothing_found_lands_even_if_the_model_cannot_be_asked(looking):
    drone, limits = looking(), Envelope()
    llm = FakeLLM("tk(1);find(cup);ld;")  # and no answer after that
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits, strategy="llm_replan")
    run = fly(session, "Find a cup, then land")
    assert run["result"] == "failed" and not drone.flying
    assert "I looked all the way around and couldn't find it." in run["summary"] and "on the ground" in run["summary"]
    session.close()


def test_a_replan_that_only_lands_says_what_was_not_seen(looking):
    drone, limits = looking(), Envelope()
    llm = FakeLLM("tk(1);find(cup);ld;", "ld;")
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits, strategy="llm_replan")
    run = fly(session, "Find a cup, then land")
    assert run["result"] == "failed" and not drone.flying
    assert run["summary"].startswith("I didn't finish: I looked all the way around and couldn't find it.")
    session.close()


def test_a_camera_that_is_not_ready_keeps_the_drone_on_the_ground(looking):
    drone = looking(problem="the vision model did not load")
    session = FlightSession(drone, strategy="rule_based")
    run = fly(session, "/dsl tk(1);find(cup);ld;")
    assert run["result"] == "failed" and not drone.flying
    assert "camera is not ready: the vision model did not load" in run["summary"]
    assert not [e for e in session.events_after(0) if e["type"] == "task.started"]
    assert drone.eyes.calls[-1] == "close"
    session.close()


def test_a_plan_without_a_search_leaves_the_camera_alone(looking):
    drone = looking()
    session = FlightSession(drone, strategy="rule_based")
    fly(session, "/dsl tk(1);ld;")
    assert "open" not in drone.eyes.calls
    session.close()


def test_the_step_is_described_for_the_ui():
    action, label = describe_step(compile_plan("find(backpack,umbrella)")[0])
    assert action == {"kind": "find", "things": ["backpack", "umbrella"]}
    assert label == "Find a backpack, or else an umbrella"


# ---- the simulated camera -----------------------------------------------------------------------
def test_the_simulated_room_shows_a_thing_where_it_stands():
    from PIL import ImageChops

    from drone_harness.realsim.room import Room
    from drone_harness.realsim.scenes import load_scene

    scene = load_scene("find-backpack").room
    full, empty = Room({**scene, "things": scene["things"][:1]}), Room({**scene, "things": []})

    def bag(z, yaw):
        """Where the backpack is in the picture: left, top, right, bottom, or None."""
        change = ImageChops.difference(full.view(0, 0, z, yaw), empty.view(0, 0, z, yaw)).convert("L")
        return change.point(lambda v: 255 * (v > 25)).getbbox()

    ahead, turned = bag(1.0, 178), bag(1.0, 168)
    assert abs((ahead[0] + ahead[2]) / 2 - 480) < 40      # it stands at 178.7 degrees
    assert 130 < (turned[0] + turned[2]) / 2 - 480 < 230  # turning left moves it to the right, 16 px a degree
    assert bag(1.0, 0) is None
    assert bag(0.5, 178)[3] < ahead[3]                    # and flying lower moves it up


def test_the_simulated_video_arrives_as_the_drones_does():
    from drone_harness.drone.camera import TelloCamera
    from drone_harness.realsim.room import HEIGHT, WIDTH, RoomVideo
    from drone_harness.realsim.scenes import load_scene
    from PIL import Image

    video = RoomVideo(load_scene("find-nothing").room, lambda: {"x": 0, "y": 0, "z": 1, "yaw": 90}, seed=1)

    def send(command, timeout):
        video.start() if command == "streamon" else video.stop()
        return "ok"

    camera = TelloCamera(send, lambda: video.address)
    try:
        deadline, jpeg = time.monotonic() + 12, None
        while jpeg is None and time.monotonic() < deadline:
            time.sleep(0.05)
            try:
                jpeg = camera.frame("find", full=True)
            except CameraUnavailable:
                pass
        with Image.open(BytesIO(jpeg)) as full, Image.open(BytesIO(camera.frame())) as small:
            assert full.size == (WIDTH, HEIGHT) and small.size == (640, 480)
    finally:
        camera.close()
        video.stop()


@pytest.mark.parametrize("request_, dsl, left_out", [
    ("Find the striped umbrella", "find(umbrella);", "striped"), ("Find the striped umbrella", "find(striped umbrella);", None),
    ("Is there a cup on the shelf?", "find(cup);", "shelf"), ("Is there a cup on the shelf?", "find(cup on the shelf);", None),
    ("Find my old leather suitcase", "find(leather suitcase);", "old"), ("Find a wooden chair", "find(wood chair);", None),
    ("Find my water bottle", "find(bottle);", None), ("Point the camera at the tv", "find(tv);", None), ("Find a cup in the room", "find(cup);", None),
    ("Find the red cup, or else a blue cup", "find(red cup,blue cup);", None), ("Find a cup, not the red cup", "find(cup);", None),
    ("Find the other cup", "find(cup);", None), ("Find my phone and take a look at the clock", "find(cell phone);find(clock);", None)])
def test_what_the_request_says_of_its_looks_has_to_be_looked_for(request_, dsl, left_out):
    why = doubt(request_, compile_plan(dsl), PoseState(True, 0, 0, 1.0), [], Envelope(can_find=True))
    assert (f'leaves out "{left_out}"' in why) if left_out else why is None


@pytest.mark.parametrize("question, known", [
    ("I can't recognise a skateboard. What else should I look for?", True), ("I cannot detect the 'wine glass'. What now?", True),
    ("I can't recognise a stapler. What else should I look for?", False), ("I don't fly towards a person. What should I do?", False),
    ("Which bottle do you mean?", False)])
def test_a_question_about_a_thing_it_does_know_is_sent_back(looking, question, known):
    limits = Envelope()
    llm = FakeLLM(f'l("{question}|Book|Chair");', "tk(1);find(skateboard);")
    session = FlightSession(looking(), planner=Planner(llm, model="m", envelope=limits), envelope=limits, interactive=False)
    fly(session, "Find my skatebord")
    assert (len(llm.requests) > 1) == known
    assert not known or "does recognise" in llm.requests[1]["messages"][-1]["content"]
    session.close()


def test_a_question_after_a_takeoff_is_a_question():
    assert parse_draft('tk(1);l("What should I look for?|A book|A cup");').options == ["A book", "A cup"]
    assert parse_draft('tk(1);l("Hello");').kind == "plan"


# ---- the live view -----------------------------------------------------------------------------
def test_the_live_view_comes_with_what_is_seen(looking):
    from drone_harness.api.server import WebApp

    class Camera:
        def __init__(self):
            self.asked = 0

        def frame(self, viewer="live", full=False):
            self.asked += 1
            return JPEG

        def stop(self, viewer):
            return True

        def close(self):
            pass

    drone = looking()
    drone.camera = Camera()
    session = FlightSession(drone, strategy="rule_based")
    app = WebApp(session, port=0)
    threading.Thread(target=app.server.serve_forever, daemon=True).start()
    url = app.url

    def frame():
        request = Request(url + "/api/ui/camera/frame", data=b"", method="POST",
                          headers={"Origin": url, "Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            return response.read(), response.headers.get("X-Sights")

    try:
        assert frame() == (JPEG, None)
        drone.eyes.showing = lambda: Look(b"seen", [Sight("cup", 0.876, (0.1, 0.2, 0.3, 0.41234))], 0)
        body, sights = frame()
        assert body == b"seen" and json.loads(sights) == [{"name": "cup", "confidence": 0.88, "box": [0.1, 0.2, 0.3, 0.4123]}]
        assert drone.camera.asked == 2  # it stays a viewer, so the video goes on after the search
    finally:
        app.server.shutdown()
        app.server.server_close()
        session.close()


def test_a_new_plan_that_is_not_approved_lands_nothing(looking):
    """No to a new plan: the drone hovers, and no step of it is said to be done."""
    limits = Envelope()
    llm = FakeLLM("tk(1);find(cup);ld;", "tcw(90);find(cup);ld;")
    drone = looking()
    session = FlightSession(drone, planner=Planner(llm, model="m", envelope=limits), envelope=limits,
                            strategy="llm_replan", require_approval=True)
    session.submit("Find a cup, then land")
    for answer in (True, False):
        deadline = time.monotonic() + 10
        while session.prompt is None and time.monotonic() < deadline:
            time.sleep(0.02)
        session.reply(session.prompt["id"], approve=answer)
        time.sleep(0.1)
    while session.busy:
        time.sleep(0.02)
    run = session.run.to_dict()
    assert drone.flying and run["result"] == "failed" and "not approved" in run["summary"]
    assert [s["status"] for s in run["steps"]] == ["verified", "failed", "pending", "pending", "pending"]
    session.close()
