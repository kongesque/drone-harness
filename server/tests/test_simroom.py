"""The simulator's room: one file and one set of coordinates for the drone's camera and the web page, and the simulator as
it was wherever the room cannot be drawn. Nothing here needs a graphics card or the vision extra."""
import ast
import json
from io import BytesIO
import math
from pathlib import Path
import threading
import time

import pytest

from conftest import speed
from drone_harness import simroom
from drone_harness.api.bridge import ContractBridge, _Run
from drone_harness.drone import SimTello, TelloDriver
from drone_harness.drone.camera import CameraUnavailable
from drone_harness.mission import FlightSession
from drone_harness.simroom import camera, scene
from drone_harness.vision import yolo

SOURCE = Path(simroom.__file__).parents[1]


@pytest.fixture(scope="module")
def room():
    return scene.Scene()


def bearing(thing):
    return math.degrees(math.atan2(thing["y"], thing["x"])) % 360


def thing(room, name):
    return next(t for t in room.things if t["name"] == name)


# ---- the file ----------------------------------------------------------------------------------------------
def test_the_room_holds_what_there_is_to_find(room):
    names = {t["name"] for t in room.things}
    assert {"blue bottle", "red bottle", "backpack", "apple", "couch", "chair", "potted plant", "tv", "clock"} <= names
    assert "umbrella" not in names
    for name in ("blue bottle", "red bottle", "backpack", "apple"):
        assert 1.5 <= math.hypot(thing(room, name)["x"], thing(room, name)["y"]) <= 3, name
    blue, red = bearing(thing(room, "blue bottle")), bearing(thing(room, "red bottle"))
    assert 60 < blue < 300 and red < blue - 60  # not ahead at the start, and a search that turns clockwise meets the red one first


def test_things_stand_inside_the_walls_and_where_the_file_says(room):
    walls = room.room
    for each in room.things:
        assert walls["south"] < each["x"] < walls["north"] and walls["west"] < each["y"] < walls["east"], each
    for name, part in (("blue bottle", "blue-bottle"), ("red bottle", "red-bottle"), ("apple", "food_apple_01")):
        each, points = thing(room, name), next(p.points for p in room.parts if p.name == part)
        middle = (points.min(0) + points.max(0)) / 2
        assert middle[0] == pytest.approx(each["y"], abs=0.01) and -middle[2] == pytest.approx(each["x"], abs=0.01)
        assert points[:, 1].min() == pytest.approx(each["z"], abs=0.01)


def test_the_air_around_the_takeoff_point_is_free(room):
    """Nothing but the floor and the landing mat within a metre."""
    import numpy as np

    for part in room.parts:
        near = np.hypot(part.points[:, 0], part.points[:, 2]) < 1.0
        assert not (near & (part.points[:, 1] > 0.05)).any(), part.name


def test_every_part_can_be_drawn(room):
    pytest.importorskip("PIL")
    for part in room.parts:
        assert part.corners.max() < len(part.points) and len(part.corners) % 3 == 0
        assert part.mode in ("baked", "lit", "leaf")
        assert (part.light_uv is not None) == (part.light_picture is not None) == (part.mode == "lit")
        assert (part.light is not None) == (part.mode == "leaf")
    pictures = {i for p in room.parts for i in (p.picture, p.light_picture) if i is not None}
    assert all(room.image(i).size[0] >= 256 for i in pictures)
    assert scene.FILE.stat().st_size < 15_000_000  # it is in git


# ---- one set of coordinates --------------------------------------------------------------------------------
def test_the_camera_sees_places_where_the_fitted_simulators_would():
    """The web page's tests check the same poses and pixels (web/app/src/lib/droneCamera.test.ts)."""
    views = json.loads((SOURCE / "simroom/views.json").read_text(encoding="utf-8"))["views"]
    assert len(views) > 10
    for view in views:
        assert scene.pixel(tuple(view["pose"]), tuple(view["place"])) == pytest.approx(view["pixel"], abs=0.02), view


def test_a_turn_that_stops_short_moves_the_picture_by_as_much(room):
    blue = thing(room, "blue bottle")
    place = blue["x"], blue["y"], blue["z"] + blue["tall"] / 2
    exact, short = (scene.pixel((0, 0, 1.0, bearing(blue) - off), place) for off in (0, 3))
    assert exact[0] == pytest.approx(scene.WIDTH / 2, abs=0.5)
    assert short[0] - exact[0] == pytest.approx(scene.FOCAL * math.tan(math.radians(3)), rel=0.02)


def test_the_camera_never_goes_under_the_floor():
    assert (scene.clip_matrix(0, 0, 0, 0) == scene.clip_matrix(0, 0, scene.EYE_M, 0)).all()


# ---- the camera --------------------------------------------------------------------------------------------
class Painter:
    """Stands in for the renderer: a picture whose colour tells the pose it was drawn from."""

    def __init__(self):
        self.poses, self.closed, self.thread = [], False, threading.get_ident()

    def view(self, x, y, z, yaw):
        from PIL import Image

        assert threading.get_ident() == self.thread  # OpenGL allows no other
        self.poses.append((x, y, z, yaw))
        return Image.new("RGB", (96, 72), (round(yaw) % 256, 0, 0))

    def close(self):
        self.closed = True


@pytest.fixture
def painted():
    pytest.importorskip("PIL")
    made = []

    def renderer():
        made.append(Painter())
        return made[-1]

    tello = SimTello(time_scale=speed(0.005), seed=1)
    seen = camera.RoomCamera(tello.truth, renderer)
    yield tello, seen, made[0]
    seen.close()


def picture(seen, full=True, after=None):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        jpeg = seen.frame("find", full=full)
        if jpeg is not None and jpeg is not after:
            return jpeg
        time.sleep(0.01)
    raise AssertionError("no picture came")


def test_pictures_show_where_the_drone_truly_is(painted):
    from PIL import Image

    tello, seen, painter = painted
    first = picture(seen)
    tello.teleport(x_m=1, y_m=-0.5, yaw_deg=120)
    second = picture(seen, after=picture(seen, after=first))
    assert painter.poses[-1][:2] == (1, -0.5) and painter.poses[-1][3] == 120
    with Image.open(BytesIO(second)) as opened:
        assert abs(opened.getpixel((10, 10))[0] - 120) < 6


def test_it_draws_only_while_someone_looks(painted, monkeypatch):
    _, seen, painter = painted
    picture(seen)
    monkeypatch.setattr(camera, "IDLE_TIMEOUT_S", 0.05)
    time.sleep(0.3)
    drawn = len(painter.poses)
    time.sleep(0.3)
    assert len(painter.poses) == drawn
    assert seen.frame() is None  # and never shows an old picture first
    assert picture(seen, full=False)


def test_a_closed_camera_says_so(painted):
    _, seen, painter = painted
    seen.close()
    assert painter.closed
    with pytest.raises(CameraUnavailable):
        seen.frame()


# ---- without the renderer ----------------------------------------------------------------------------------
def test_without_the_vision_extra_the_simulator_flies_as_before(monkeypatch, capsys):
    monkeypatch.setattr(yolo, "installed", lambda: False)
    assert simroom.open_camera(SimTello()) is None
    assert "no camera (ultralytics is missing)" in capsys.readouterr().out


def test_a_room_that_cannot_be_drawn_is_said_and_left_out(monkeypatch, capsys):
    def broken():
        raise RuntimeError("cannot create an OpenGL context")

    monkeypatch.setattr(yolo, "installed", lambda: True)
    monkeypatch.setattr(camera.RoomCamera.__init__, "__defaults__", (broken,))
    assert simroom.open_camera(SimTello()) is None
    out = capsys.readouterr().out
    assert "no camera" in out and "cannot create an OpenGL context" in out


def session_of(drone):
    drone.connect()
    return FlightSession(drone, require_approval=False)


def test_the_page_and_the_planner_hear_of_the_room_only_when_there_is_one(painted):
    tello, seen, _ = painted
    plain = session_of(TelloDriver(SimTello(time_scale=speed(0.005), seed=1), kind="sim", keepalive_s=0.05))
    drone = TelloDriver(tello, kind="sim", keepalive_s=0.05)
    drone.camera, drone.eyes = seen, None
    roomy = session_of(drone)
    try:
        assert "room" not in ContractBridge(plain).events_after(0)[0]
        assert plain.envelope.can_find is False
        bridge = ContractBridge(roomy)
        assert bridge.events_after(0)[0]["room"] == simroom.NAME
        tello.teleport(x_m=1, y_m=1, yaw_deg=90)
        assert bridge.handle({"type": "chat.new"}) == (True, None)
        at = tello.truth()
        assert (at["x"], at["y"], at["yaw"]) == (0, 0, 0)  # a new mission starts from the landing mat
    finally:
        plain.close()
        roomy.close()


def test_a_search_is_not_judged_by_a_planned_end():
    """It ends facing the thing, wherever that is: the page must not call that a missed goal."""
    session = session_of(TelloDriver(SimTello(time_scale=speed(0.005), seed=1), kind="sim", keepalive_s=0.05))
    try:
        bridge = ContractBridge(session)
        for plan, judged in (("tk(1);mf(1);", True), ("tk(1);find(bottle);", False), ("tk(1);find(bottle);near;ld;", False)):
            run = _Run("r1", "llm", 0)
            bridge._plan_created(run, {"dsl": plan})
            assert run.tasks and (run.expected_final is not None) is judged, plan
    finally:
        session.close()


# ---- the evaluation ----------------------------------------------------------------------------------------
def test_only_the_server_gives_the_simulator_a_camera():
    """`TelloDriver.open` and every other way to a simulator make none, so the evaluation's planner is never told of `find`."""
    drone = TelloDriver.open("sim")
    assert drone.camera is None and drone.eyes is None
    drone.close()
    users = {path.relative_to(SOURCE).as_posix() for path in SOURCE.rglob("*.py") if "simroom" not in path.parts
             for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, (ast.Import, ast.ImportFrom)) and "simroom" in ast.unparse(node)}
    assert users == {"cli.py"}
