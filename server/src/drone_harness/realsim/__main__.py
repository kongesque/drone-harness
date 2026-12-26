"""The real-TT simulator: `python -m drone_harness.realsim fit|fly|check|serve`.

  fit     measure the real flight logs and write the profile the simulator flies by
  fly     fly a plan (or a recorded test stage) on the simulator, many times, and say what happened
  check   fly the recorded test stages and compare with the real flights
  serve   run the flight server with the simulator in place of the real drone, for the web UI
  scenes  list the scene presets (--scene for fly, check and serve)

Nothing here talks to the real drone.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path
import sys

from drone_harness.paths import ROOT

RUNS = ROOT / "runtime" / "runs"
TAPE = ROOT.parent / "docs" / "real-drone-flights.csv"
OUT = ROOT / "runtime" / "realsim"


def _fit(args) -> int:
    from drone_harness.realsim import fit

    days = [d.strip() for d in args.days.split(",")] if args.days else None
    profile = fit.fit_profile(Path(args.runs), Path(args.tape), days=days)
    path = fit.save_profile(profile, Path(args.out) if args.out else fit.PROFILE_FILE)
    print(fit.summary(profile))
    print(f"Saved {path}")
    return 0


def _profile(path: str | None):
    from drone_harness.realsim import fit

    return fit.load_profile(Path(path)) if path else None


def _scene(name: str | None):
    from drone_harness.realsim.scenes import load_scene

    return load_scene(name) if name else None


def _fly(args) -> int:
    from drone_harness.realsim import flights

    scene = _scene(args.scene)
    if args.stage:
        mission = flights.STAGES[args.stage.upper()]
    else:
        plan = args.plan or (scene.plan if scene else None)
        if not plan:
            print("realsim: give --plan, --stage, or a --scene that has a plan", file=sys.stderr)
            return 2
        mission = flights.Mission("plan", plan, plan, pads=args.pads, pad_gap_m=args.pad_gap, speed_cm_s=args.speed)
    folder = Path(args.out) if args.out else OUT / f"fly_{datetime.now():%Y%m%d_%H%M%S}"
    print(f"Flying {mission.dsl!r} {args.times} times on the real-TT simulator "
          f"(link failures {args.failures:g}× the measured rates, {args.jobs} at once, in real time)…", flush=True)
    if scene:
        print(f"In {scene.describe()}.", flush=True)

    def say(flight):
        mark = {True: "pass", False: "FAIL", None: "    "}[flight.passed]
        print(f"  seed {flight.seed:3d}  {flight.result or flight.error:10s} {mark}  {flight.why}", flush=True)
        if args.verbose:
            for step in flight.steps:
                print(f"      {step['command']:12s} {step['status']:10s} {(step['reason'] or '')[:110]}")
            for line in flight.events:
                print(f"        {line}")

    results = flights.fly_many([mission], repeats=args.times, folder=folder, failures=args.failures, jobs=args.jobs,
                               seed0=args.seed, on_flight=say, profile=_profile(args.profile), scene=scene)
    outcomes = Counter(f.result or "error" for f in results)
    print(f"\nOutcomes: {', '.join(f'{k} {v}' for k, v in outcomes.most_common())}.")
    if mission.rule:
        print(f"Passed ({mission.rule}): {sum(1 for f in results if f.passed)}/{len(results)}.")
    trouble = Counter()
    for flight in results:
        for step in flight.steps:
            if step["status"] not in ("verified", "unverified", "pending"):
                reason = (step["reason"] or "").split(":")[0] if ":" in (step["reason"] or "") else step["status"]
                trouble[f"{step['command']} {step['status']}: {reason[:60]}"] += 1
        for notice in flight.notices:
            trouble[f"notice: {notice[:80]}"] += 1
    if trouble:
        print("What went wrong, most often first:")
        for text, count in trouble.most_common(12):
            print(f"  {count:3d}× {text}")
    trouble_events = Counter()
    for flight in results:
        for line in flight.events:
            text = line.split("s  ", 1)[-1]
            for key in ("pad stall", "lost command", "reply lost", "bad link spell", "lands itself"):
                if text.startswith(key):
                    trouble_events[key] += 1
    if trouble_events:
        print("What the simulated drone and link did: " + ", ".join(f"{k} {v}" for k, v in trouble_events.most_common())
              + f" (in {len(results)} flights).")
    print(f"Logs (state.csv and run records, as on the drone): {folder}")
    return 0


def _check(args) -> int:
    from drone_harness.realsim import check

    folder = Path(args.out) if args.out else OUT / f"check_{datetime.now():%Y%m%d_%H%M%S}"
    print(f"Flying stages {args.stages} {args.times} times each on the real-TT simulator, {args.jobs} at once, "
          f"in real time…", flush=True)
    done = [0]

    def tick(flight):
        done[0] += 1
        print(f"  {done[0]:3d}  stage {flight.mission} seed {flight.seed}: {flight.result or flight.error}, {flight.why}",
              flush=True)

    days = [d.strip() for d in args.real_days.split(",")] if args.real_days else None
    text = check.run_check(folder, runs_dir=Path(args.runs), tape_csv=Path(args.tape), repeats=args.times,
                           jobs=args.jobs, failures=args.failures, stages=args.stages.upper(), on_flight=tick,
                           baseline=args.baseline, profile=_profile(args.profile), real_days=days,
                           scene=_scene(args.scene))
    print()
    print(text)
    print(f"Saved {folder / 'report.md'}")
    return 0


def _scenes(args) -> int:
    from drone_harness.realsim.scenes import load_scene, scene_names

    for name in scene_names():
        scene = load_scene(name)
        print(f"{name:14s} {scene.about}")
        print(f"{'':14s} ({scene.describe()}{'; plan ' + scene.plan if scene.plan else ''})")
    return 0


def _serve(args) -> int:
    from drone_harness.realsim import serve

    return serve.main(args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m drone_harness.realsim", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fit", help="measure the real flight logs and write the simulator's profile")
    p.add_argument("--runs", default=str(RUNS), help="the runs folder with the real flights (default %(default)s)")
    p.add_argument("--tape", default=str(TAPE), help="the recorded flights table, for tape measurements")
    p.add_argument("--out", help="where to write the profile (default: the one the simulator uses)")
    p.add_argument("--days", help="fit on these days only, e.g. 20261221,20261222 (for a held-out check)")
    p.set_defaults(func=_fit)

    p = sub.add_parser("fly", help="fly a plan on the simulator many times")
    what = p.add_mutually_exclusive_group()
    what.add_argument("--plan", help="a DSL plan, e.g. 'tk(1);tcw(90);ld;'")
    what.add_argument("--stage", choices=list("BCDEFbcdef"), help="a recorded test stage, with its settings and rule")
    p.add_argument("--times", type=int, default=10, help="how many flights (default %(default)s)")
    p.add_argument("--jobs", type=int, default=6, help="flights at once (default %(default)s)")
    p.add_argument("--failures", type=float, default=1.0,
                   help="lost commands and replies, times the measured rates: 0 none, 2 twice (default 1)")
    p.add_argument("--seed", type=int, default=1, help="first seed; flight i uses seed+i (default 1)")
    p.add_argument("--pads", action="store_true", help="mission pads on (Settings, Safety)")
    p.add_argument("--pad-gap", type=float, default=0.5, help="gap between pads in metres (default 0.5)")
    p.add_argument("--speed", type=int, default=30, help="move speed cm/s (default 30, as on December 25)")
    p.add_argument("--profile", help="a profile file other than the fitted one")
    p.add_argument("--out", help="folder for the logs")
    p.add_argument("-v", "--verbose", action="store_true", help="show every step and what the drone's link did")
    p.add_argument("--scene", help="a scene preset or JSON file: pads, video, link, battery, floor (see `scenes`)")
    p.set_defaults(func=_fly)

    p = sub.add_parser("check", help="fly the recorded test stages and compare with the real flights")
    p.add_argument("--times", type=int, default=10, help="flights per stage (default %(default)s)")
    p.add_argument("--stages", default="BCDEF", help="which stages (default %(default)s)")
    p.add_argument("--jobs", type=int, default=8, help="flights at once (default %(default)s)")
    p.add_argument("--failures", type=float, default=1.0, help="link failure scale (default 1)")
    p.add_argument("--runs", default=str(RUNS), help="the runs folder with the real flights")
    p.add_argument("--tape", default=str(TAPE), help="the recorded flights table")
    p.add_argument("--baseline", action="store_true",
                   help="also fly the stages on the old kinematic simulator, for comparison")
    p.add_argument("--out", help="folder for the report and logs")
    p.add_argument("--profile", help="a profile file other than the fitted one (e.g. fitted with fit --days)")
    p.add_argument("--real-days", help="compare with these days' real flights only, e.g. 20261225")
    p.add_argument("--scene", help="fly the stages in a scene (the comparison then is with other conditions)")
    p.set_defaults(func=_check)

    p = sub.add_parser("scenes", help="list the scene presets")
    p.set_defaults(func=_scenes)

    p = sub.add_parser("serve", help="the flight server, with the simulator in place of the real drone")
    p.add_argument("--port", type=int, default=8767, help="HTTP API port (default %(default)s, not the real 8766)")
    p.add_argument("--failures", type=float, default=1.0, help="link failure scale (default 1)")
    p.add_argument("--seed", type=int, help="seed for repeatable flights")
    p.add_argument("--battery", type=float, default=90.0, help="battery at the start, percent (default 90)")
    p.add_argument("--profile", help="a profile file other than the fitted one")
    p.add_argument("--scene", help="a scene preset or JSON file for the simulated room (see `scenes`)")
    p.set_defaults(func=_serve)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as error:
        print(f"realsim: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
