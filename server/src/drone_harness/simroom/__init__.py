"""The simulator's room: one furnished 3D room (`room.glb`), seen by the simulated drone's camera and by the web page.

`scene.py` reads the file and has the camera's geometry, `render.py` draws it, `camera.py` serves the pictures as the
TT's camera does. `shade.glsl` is the arithmetic of the light; the web page uses the same file. The room is built by
`scripts/demo-room/build.py`.

Only the server's own simulator has the room. The evaluation's simulators have none, and no camera.
"""
from __future__ import annotations

NAME = "living-room"  # what a session's event calls it, so that the page knows which room the flight was in


def open_camera(tello):
    """The camera of the simulated drone `tello` in the room, or None when it cannot be drawn: then the simulator
    has no camera and no `find`, and the page shows its empty grid."""
    from drone_harness.simroom.camera import RoomCamera
    from drone_harness.vision import yolo

    try:
        if not yolo.installed():
            raise ModuleNotFoundError(name="ultralytics")
        return RoomCamera(tello.truth)
    except ImportError as exc:
        print(f'The simulator has no camera ({exc.name} is missing): uv pip install --python .venv/bin/python -e ".[vision]"', flush=True)
    except Exception as exc:  # no graphics driver, or an old one: whatever it says, the simulator flies without
        print(f"The simulator has no camera: its room could not be drawn here ({exc}).", flush=True)
    return None
