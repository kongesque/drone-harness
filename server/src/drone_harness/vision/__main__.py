"""`python -m drone_harness.vision`: download the model that `find` sees with, and check that it runs.

`python -m drone_harness.vision distance bottle --tall 0.25`: hold the real drone, switched on, in front of a bottle and
read how far away it says that is, to compare with a tape measure. Nothing flies: it only turns on the video. Stop the
flight server first, since it holds the same ports.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import threading

from .distance import USUAL_M, cut_off, distance_m
from .eyes import Eyes
from .things import CLOSE_ALIKE, names_for, thing_named
from .yolo import FOLDER, MODEL, Yolo, installed

PICTURES = 5     # in a reading, and the middle one counts


def readings(eyes: Eyes, thing: str, tall: float, stop: threading.Event):
    """A line for every few pictures: how far off the thing in the middle of the picture is."""
    near_by = (*names_for(thing, (thing,)), *CLOSE_ALIKE.get(thing, ()))
    eyes.open()
    if problem := eyes.wait_ready(stop):
        yield f"No picture: {problem}"
        return
    with eyes.hunting(close=near_by):
        while not stop.is_set():
            away, cut, pictures = [], False, 0
            for look in eyes.looks(stop):
                pictures += 1
                if sights := look.named(near_by, 0):
                    sight = min(sights, key=lambda s: abs(s.bearing))
                    cut = cut or cut_off(sight.box)
                    if distance := distance_m(sight.box, tall):
                        away.append(distance)
                if pictures == PICTURES:
                    break
            if stop.is_set():
                return
            if not pictures:
                yield f"No picture: {eyes.trouble()}"
                return
            yield (f"{thing}: {statistics.median(away):.2f} m  (seen in {len(away)} of {pictures} pictures)" if away else
                   f"{thing}: the picture cuts it off at the top or the bottom" if cut else f"{thing}: not seen")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m drone_harness.vision", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", nargs="?", choices=["distance"])
    parser.add_argument("thing", nargs="?", default="bottle", help="what to hold the drone in front of")
    parser.add_argument("--tall", type=float, help="how tall it is, in metres (default: as is usual for its kind)")
    args = parser.parse_args(argv)
    if not installed():
        print('Install it first: uv pip install --python .venv/bin/python -e ".[vision]"', file=sys.stderr)
        return 1
    model = Yolo()
    model.load()
    print(f"Ready: {MODEL} in {FOLDER}")
    if args.what is None:
        return 0
    thing = thing_named(args.thing)
    tall = args.tall or USUAL_M.get(thing)
    if thing is None or not tall:
        parser.error(f"cannot recognise {args.thing!r}" if thing is None else f"say how tall the {thing} is with --tall")

    from drone_harness.drone import DroneError, TelloDriver

    drone, stop = TelloDriver.open("tt"), threading.Event()
    try:
        drone.connect()
        eyes = Eyes(drone.camera, model)
        print(f"A {thing} {tall:g} m tall. Hold the drone level, facing it. Ctrl+C ends.")
        for line in readings(eyes, thing, tall, stop):
            print(line, flush=True)
    except KeyboardInterrupt:
        pass
    except (DroneError, OSError) as exc:
        print(f"The drone does not answer: {exc}", file=sys.stderr)
        return 1
    finally:
        stop.set()
        drone.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
