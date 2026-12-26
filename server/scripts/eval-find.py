"""Measure how well the harness finds things, on requests written by somebody who has not seen it.

    .venv/bin/python scripts/eval-find.py check   tuning/find-development   # only checks the two files
    .venv/bin/python scripts/eval-find.py plans   tuning/find-development --model deepseek-flash
    .venv/bin/python scripts/eval-find.py flights tuning/find-development --model deepseek-flash --seeds 2

`commands.json` is graded on the plan alone, which takes no flight: its steps have to be those of a right plan, a `find`
has to name the right kinds in the right order, and to keep what the request says of their looks. It is planned with
one try, and with the harness's feedback.

`rooms.json` is flown in the simulated room, and graded on where the simulated drone really is: what it faces, how far off, and
whether it is on the floor. Each is flown twice from the same seed: with the second look at what YOLO found
(vision/judge.py), and with YOLO alone. The harness never sees the true position, nor what is in the room.
No command is lost on the way: what the harness does then is measured by `python -m drone_harness.eval feedback`.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, compile_plan
from drone_harness.planner import providers
from drone_harness.vision.things import THINGS, thing_named

HERE = Path(__file__).resolve().parent
REQUESTS = {"direct": 6, "synonym": 8, "looks": 8, "purpose": 7, "approach": 8, "fallback": 6, "mixed": 7, "followup": 5,
            "ask": 5}
ROOMS = {"find": 5, "approach": 6, "decoy": 5, "absent": 4, "fallback": 4}
CUT_OUTS = {"backpack": ("backpack.png", 0.5), "blue bottle": ("bottle.png", 0.25), "red bottle": ("bottle-red.png", 0.25)}
# What the room photo shows: degrees to the right of ahead, and how wide it is from the middle of the room.
IN_PHOTO = {"potted plant": (-157, 10), "couch": (-80, 83), "clock": (-71, 19), "wooden chair": (-15, 25), "tv": (3, 20),
            "microwave": (7, 12), "refrigerator": (9, 14), "bed": (98, 85)}
FACING_DEG = 10.0                # past the edge of a thing in the photo, or from the middle of a cut-out
NEAR_M = (0.8, 1.4)
STAYED_M = 0.5                   # a drone that found nothing has not gone further than it drifts
FLIGHT_S = 170
WENT_WELL = ("verified", "unverified")
MOVES = ("mf", "mb", "ml", "mr")


def wrap(degrees: float) -> float:
    return (degrees + 180) % 360 - 180


# ---- the plan alone ---------------------------------------------------------------------------------
def kind_in(words: str) -> str | None:
    """The kind a description is about: the first one it names, of two that start there the longer."""
    named = words.lower().split()
    return next((kind for i in range(len(named)) for j in range(len(named), i, -1)
                 if (kind := thing_named(" ".join(named[i:j])))), None)


def read(dsl: str) -> list[tuple[str, tuple[str, ...]]]:
    """The steps of a plan, read without the harness: it may not know what a right plan says."""
    steps = re.findall(r"([a-z]+)(?:\(([^()]*)\))?;", dsl.replace(" ;", ";").strip())
    return [(name, tuple(a.strip(" '\"") for a in args.split(",")) if args else ()) for name, args in steps]


def number(text: str) -> float | str:
    try:
        return round(float(text), 2)
    except ValueError:  # a question in the middle of a plan
        return text


def shape(dsl: str) -> list[tuple]:
    """The steps, with the kinds a `find` looks for in place of its words. An `o` that no move follows changes nothing
    that was asked for, so it is left out."""
    steps = read(dsl)
    kept = [s for i, s in enumerate(steps) if s[0] != "o" or any(later[0] in MOVES for later in steps[i + 1:])]
    return [(name, *(map(kind_in, args) if name == "find" else map(number, args))) for name, args in kept]


def pose_of(item: dict) -> PoseState:
    state = item.get("state")
    if not state:
        return PoseState()
    return PoseState(True, 0.0, 0.0, state["height_m"], state["heading_deg"], found=(state["found"],) if state.get("found") else ())


def right_plan(item: dict, dsl: str) -> str:
    """Why a plan is wrong, or "" if it is right."""
    got = shape(dsl)
    any_of = item.get("any_of")
    if any_of:
        for step in got:
            if step[0] == "find" and not set(step[1:]) <= set(any_of):
                return "looks for something that does not serve"
        same = lambda ref: [s[:1] if s[0] == "find" else s for s in ref]
    else:
        same = list
    if not any(same(got) == same(shape(ref)) for ref in item["plans"]):
        return "other steps or things"
    said = " ".join(a.lower() for name, args in read(dsl) if name == "find" for a in args)
    missing = [words for words in item.get("must_say", []) if not any(w.lower() in said for w in words)]
    return f"left out {missing}" if missing else ""


def plan_one(planner, item: dict, tries: int) -> dict:
    from drone_harness.drone.driver import TelloDriver
    from drone_harness.mission import FlightSession, Run

    drone = TelloDriver.open("sim", time_scale=0.005, seed=1)
    drone.connect()
    limits = Envelope()
    session = FlightSession(drone, planner=planner, envelope=limits, interactive=False, one_shot=tries == 1)
    limits.can_find = True
    pose = pose_of(item)
    session._pose = lambda: pose
    drone.found = SimpleNamespace(wanted=pose.found[0]) if pose.found else None
    for turn in item.get("history", []):
        session.history += [{"role": "user", "content": turn["operator"]},
                            {"role": "assistant", "content": f"Executed: {turn['flown']} Outcome: completed."}]
    run = Run(1, item["command"], "operator", model=planner.model, effort=planner.effort)
    started = time.monotonic()
    dsl = session._plan(run)
    seconds = time.monotonic() - started
    session.close()
    asked = dsl is None and "Asked for clarification" in (run.summary or "")
    if item["expect"] == "question":
        why = "" if asked else "did not ask"
    elif dsl is None:
        why = "asked" if asked else "no plan"
    else:
        why = right_plan(item, dsl)
    return {"id": item["id"], "category": item["category"], "command": item["command"], "tries": tries, "ok": not why, "why": why,
            "plan": dsl or run.summary, "wanted": item["plans"] or ["a question"], "seconds": round(seconds, 2)}


# ---- the flight -------------------------------------------------------------------------------------
def fly_one(item: dict, seed: int, second_look: bool, model: str | None) -> dict:
    """One flight. It runs in a process of its own (see `flights`)."""
    from drone_harness.realsim import flights as F
    from drone_harness.realsim.scenes import Scene
    from drone_harness.realsim.tello import RealTello
    from drone_harness.drone.driver import TelloDriver
    from drone_harness.mission import FlightSession
    from drone_harness.vision import Eyes

    things = [{"image": CUT_OUTS[t["thing"]][0], "tall": CUT_OUTS[t["thing"]][1], "up": t["up_m"],
               "x": t["distance_m"] * math.cos(math.radians(t["bearing_deg"])),
               "y": t["distance_m"] * math.sin(math.radians(t["bearing_deg"]))} for t in item["things"]]
    scene = Scene(name=item["id"], pads=False, link=0.0, room={"panorama": "hotel-room.jpg", "things": things})
    tello = RealTello(None, seed=seed, battery=90, time_scale=1.0, scene=scene)
    limits = Envelope(speed_cm_s=30, approve_replans=False)
    drone = TelloDriver(tello, kind="tt", speed_cm_s=30)
    drone.connect()
    drone.eyes = Eyes(drone.camera, F.MODEL)
    planner = providers.Providers(providers.FILE).planner(limits)
    if model:
        planner = planner.with_model(model)
    if not second_look:
        FlightSession._judge = lambda self, run: None
    session = FlightSession(drone, planner=planner, envelope=limits, require_approval=False, interactive=False,
                            runtime_dir=Path(tempfile.mkdtemp()), strategy="llm_replan")
    started, seen, at_end, nearest, found, log = time.monotonic(), 0, None, 9.0, None, []
    session.submit(item["command"])
    done = False
    while not done and time.monotonic() - started < FLIGHT_S:
        true = tello.truth()
        nearest = min([nearest, *(math.hypot(t["x"] - true["x"], t["y"] - true["y"]) for t in things)])
        for event in session.events_after(seen):
            seen = event["seq"]
            if event["type"] in ("plan.drafted", "plan.created", "verify.result", "find.verdict", "run.finished"):
                log.append(f"{time.monotonic() - started:.0f}s {event.get('summary')}")
            if event["type"] == "verify.result" and str(event.get("command", "")).startswith(("find", "near")):
                at_end = {**tello.truth(), "command": event["command"], "status": event["status"]}
                if event["status"] in WENT_WELL and found is None:
                    found = time.monotonic() - started
            done = done or event["type"] == "run.finished"
        time.sleep(0.05)
    true, run = tello.truth(), session.run
    out = {"id": item["id"], "category": item["category"], "command": item["command"], "seed": seed, "second_look": second_look,
           "plan": run.plan, "planned": bool(run.plan) and not right_plan({"plans": [item["plan"]]}, run.plan),
           "result": run.result, "summary": run.summary, "seconds": round(time.monotonic() - started, 1),
           "found_s": round(found, 1) if found else None, "nearest_m": round(nearest, 2), "log": log}
    return {**out, **grade_flight(item, things, at_end, true, done)}


def grade_flight(item: dict, things: list[dict], at_end: dict | None, true: dict, done: bool) -> dict:
    """What the drone faced when its search or approach ended, by its true position, and if that is what was asked for."""
    if not done:
        return {"ok": False, "why": "not finished in time", "faced": None}
    said_found = at_end is not None and at_end["status"] in WENT_WELL
    off, away, faced = {}, None, None
    if at_end:
        for spec, thing in zip(item["things"], things):
            north, east = thing["x"] - at_end["x"], thing["y"] - at_end["y"]
            off[spec["thing"]] = abs(wrap(math.degrees(math.atan2(east, north)) - at_end["yaw"]))
            if spec["thing"] == item["target"]:
                away = math.hypot(north, east)
        for name, (bearing, wide) in IN_PHOTO.items():
            off.setdefault(name, max(0.0, abs(wrap(bearing - at_end["yaw"])) - wide / 2))
        # A cut-out stands in front of the photo.
        faced = next((s["thing"] for s in sorted(item["things"], key=lambda s: off[s["thing"]]) if off[s["thing"]] <= FACING_DEG), None)
    out = {"faced": faced, "off_deg": round(off[item["target"]], 1) if at_end and item["target"] else None,
           "away_m": round(away, 2) if away is not None else None, "said_found": said_found}
    why = []
    if item["end"] == "not_found":
        if said_found:
            why.append("said it found something that is not there")
        if math.hypot(true["x"], true["y"]) > STAYED_M:
            why.append("flew off")
    elif not said_found:
        why.append("did not find it" if at_end is None or at_end["command"].startswith("find") else "did not get there")
    elif off[item["target"]] > FACING_DEG:
        why.append(f"faced something else ({faced or 'in the photo'})")
    elif item["end"] == "near" and not (at_end["command"].startswith("near") and NEAR_M[0] <= away <= NEAR_M[1]):
        why.append(f"stopped {away:.2f} m away")
    elif item["end"] == "facing" and math.hypot(at_end["x"], at_end["y"]) > STAYED_M:
        why.append("flew up to it, which was not asked")
    if true["flying"] == item["landed"]:
        why.append("still in the air" if true["flying"] else "landed, which was not asked")
    return {**out, "ok": not why, "why": "; ".join(why)}


# ---- the files --------------------------------------------------------------------------------------
def problems(requests: list[dict], rooms: list[dict]) -> list[str]:
    bad = []
    say = lambda item, text: bad.append(f"{item.get('id')}: {text}")
    for name, items, counts in (("commands", requests, REQUESTS), ("rooms", rooms, ROOMS)):
        got = Counter(i.get("category") for i in items)
        size = max(1, len(items) // sum(counts.values()))  # the development set is twice as large
        if dict(got) != {category: size * count for category, count in counts.items()}:
            bad.append(f"{name}: the counts are {dict(got)}, not {size} x {counts}")
        for what in ("id", "command"):
            bad += [f"{name}: {what} twice: {v}" for v, n in Counter(str(i.get(what)).lower() for i in items).items() if n > 1]
    limits = Envelope(can_find=True)
    kinds = Counter()
    for item in requests:
        if (item.get("expect") == "question") != (not item["plans"]) or item.get("expect") not in ("plan", "question"):
            say(item, "`expect` and `plans` do not fit together")
        if (item["category"] == "ask") and item["expect"] != "question":
            say(item, "category ask, but a plan is expected")
        for ref in item["plans"]:
            try:
                wrong = right_plan(item, ref)
                if wrong:
                    say(item, f"its own plan {ref} does not pass: {wrong}")
                check_plan(compile_plan(ref), pose_of(item), limits)
            except PlanError as exc:
                print(f"note, {item['id']}: the harness refuses the right plan {ref} ({exc})")
        kinds.update({k for ref in item["plans"][:1] for s in shape(ref) if s[0] == "find" for k in s[1:]})
        if unknown := set(item.get("any_of") or ()) - set(THINGS):
            say(item, f"unknown kinds {unknown}")
        if item["category"] == "purpose" and not item.get("any_of"):
            say(item, "a purpose without any_of")
    bad += [f"commands: {k} is wanted {n} times" for k, n in kinds.items() if n > 5 * max(1, len(requests) // sum(REQUESTS.values()))]
    for item in rooms:
        try:
            check_plan(compile_plan(item["plan"]), PoseState(), limits)
        except PlanError as exc:
            print(f"note, {item['id']}: the harness refuses the right plan {item['plan']} ({exc})")
        names = [t["thing"] for t in item["things"]]
        steps = [name for name, _ in read(item["plan"])]
        if len(set(names)) != len(names) or set(names) - set(CUT_OUTS):
            say(item, f"things {names}")
        if item["target"] is None and item["end"] != "not_found" or item["target"] is not None and item["end"] == "not_found":
            say(item, "`target` and `end` do not fit together")
        if item["target"] and item["target"] not in names and item["target"] not in IN_PHOTO:
            say(item, f"the target {item['target']} is not in the room")
        if item["end"] == "near" and (item["target"] not in names or "near" not in steps):
            say(item, "near needs a cut-out and a plan with near")
        if item["end"] == "facing" and "near" in steps:
            say(item, "facing, but the plan has near")
        if item["end"] != "not_found" and item["landed"] != (steps[-1] in ("ld", "rtl")):
            say(item, "`landed` does not fit the plan")
        for t in item["things"]:
            low, high = (0, 0) if t["thing"] == "backpack" else (0.5, 0.9)
            if not (1.7 <= t["distance_m"] <= 2.7 and low <= t["up_m"] <= high and -180 <= t["bearing_deg"] <= 180):
                say(item, f"place of the {t['thing']}")
        for i, a in enumerate(item["things"]):
            for b in item["things"][i + 1:]:
                if abs(wrap(a["bearing_deg"] - b["bearing_deg"])) < 60:
                    say(item, f"{a['thing']} and {b['thing']} are too close together")
    return bad


def load(folder: str) -> tuple[list[dict], list[dict]]:
    path = Path(folder) if Path(folder).exists() else HERE / folder
    return (json.loads((path / "commands.json").read_text("utf-8"))["requests"],
            json.loads((path / "rooms.json").read_text("utf-8"))["rooms"])


def table(rows: list[dict], key: str, names: dict) -> str:
    out = ["| | " + " | ".join(names.values()) + " |", "|---" * (len(names) + 1) + "|"]
    for category in [*dict.fromkeys(r["category"] for r in rows), None]:
        cells = []
        for value in names:
            of = [r for r in rows if r[key] == value and category in (None, r["category"])]
            cells.append(f"{sum(r['ok'] for r in of)}/{len(of)}")
        out.append(f"| {category or '**all**'} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("check", "plans", "flights", "_one"))
    parser.add_argument("folder")
    parser.add_argument("--model")
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--only", help="ids that contain this")
    parser.add_argument("--out", help="a .jsonl file for the results")
    parser.add_argument("--one", nargs=3, help=argparse.SUPPRESS)
    a = parser.parse_args()
    requests, rooms = load(a.folder)
    if a.what == "_one":
        item = next(r for r in rooms if r["id"] == a.one[0])
        print("RESULT " + json.dumps(fly_one(item, int(a.one[1]), a.one[2] == "1", a.model)), flush=True)
        os._exit(0)
    bad = problems(requests, rooms)
    print("\n".join(bad) or f"{len(requests)} requests and {len(rooms)} rooms: nothing wrong with the files")
    if a.what == "check":
        sys.exit(bool(bad))
    if bad:
        sys.exit("Fix the files first.")
    keep = lambda items: [i for i in items if not a.only or a.only in i["id"]]
    if a.what == "plans":
        planner = providers.create_planner(Envelope(can_find=True), model=a.model)
        with ThreadPoolExecutor(a.jobs or (2 if providers.is_local(a.model or '') else 8)) as pool:
            rows = list(pool.map(lambda job: plan_one(planner, *job), [(i, t) for i in keep(requests) for t in (1, 4)]))
        print(f"\n{planner.model}\n\n" + table(rows, "tries", {1: "one try", 4: "with feedback"}))
    else:
        def fly(job):
            item, seed, second = job
            command = [sys.executable, __file__, "_one", a.folder, "--one", item["id"], str(seed), str(int(second))]
            done = subprocess.run(command + (["--model", a.model] if a.model else []), capture_output=True, text=True)
            line = next((x for x in done.stdout.splitlines() if x.startswith("RESULT ")), None)
            row = json.loads(line[7:]) if line else {
                "id": item["id"], "category": item["category"], "command": item["command"], "seed": seed, "second_look": second, "ok": False,
                "why": "the test broke: " + done.stderr[-300:], "broke": True}
            print(("ok  " if row["ok"] else "NO  ") + f"{row['id']} seed {seed} {'YOLO + LLM' if second else 'YOLO only'} "
                  f"{row.get('seconds')} s {row['why']}", flush=True)
            return row
        with ThreadPoolExecutor(a.jobs or 3) as pool:
            rows = list(pool.map(fly, [(i, s, j) for s in range(1, a.seeds + 1) for i in keep(rooms) for j in (True, False)]))
        print("\n" + table(rows, "second_look", {False: "YOLO only", True: "YOLO + second look"}))
    for r in rows:
        if not r["ok"] and a.what == "plans":
            print(f"{r['id']} ({'one try' if r['tries'] == 1 else 'with feedback'}): {r['command']}\n    got {r['plan']}\n    "
                  f"wanted {' or '.join(r['wanted'])}: {r['why']}")
    if a.out:
        Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


if __name__ == "__main__":
    main()
