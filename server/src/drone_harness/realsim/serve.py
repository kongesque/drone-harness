"""The flight server with the real-TT simulator in place of the real drone, to rehearse with the web UI.

It is the normal server (`python -m drone_harness --drone`) with one change: opening "the drone" opens a
`RealTello`, so the UI's Drone mode, its approvals, recoveries and every real-drone check run as they do
with the TT, against a drone that answers as late, drifts as far and loses replies as often as ours did.

It keeps apart from the real setup: its own port (8767 by default, so the real server can keep 8766) and
its own runtime folder (`runtime/realsim-ui/runtime`: chats, limits and logs), which starts from a copy of
the real Settings. Its session folders are marked SIMULATED, so they are never fitted as real flights.
"""
from __future__ import annotations

import shutil

from drone_harness.paths import ROOT

SERVE_ROOT = ROOT / "runtime" / "realsim-ui"


def main(args) -> int:
    from drone_harness import cli, mission
    from drone_harness.drone import driver
    from drone_harness.realsim.logs import SIMULATED_MARK
    from drone_harness.realsim.tello import RealTello

    profile = None
    if args.profile:
        from pathlib import Path

        from drone_harness.realsim.fit import load_profile
        profile = load_profile(Path(args.profile))
    from drone_harness.realsim.scenes import load_scene

    scene = load_scene(getattr(args, "scene", None))
    battery = scene.battery if scene.battery is not None and args.battery == 90.0 else args.battery
    tello = RealTello(profile, seed=args.seed, failures=args.failures, battery=battery, scene=scene)
    original_open = driver.TelloDriver.open.__func__

    def open_drone(cls, kind: str, **options):
        if kind == "tt":
            for name in ("host", "time_scale", "seed"):
                options.pop(name, None)
            return cls(tello, kind="tt", **options)
        return original_open(cls, kind, **options)

    driver.TelloDriver.open = classmethod(open_drone)

    class MarkedSession(mission.FlightSession):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            if self.folder is not None:
                (self.folder / SIMULATED_MARK).write_text("Flown by the real-TT simulator, not the drone.\n")

    mission.FlightSession = MarkedSession

    runtime = SERVE_ROOT / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    limits = ROOT / "runtime" / "limits.json"
    if limits.exists() and not (runtime / "limits.json").exists():
        shutil.copy(limits, runtime / "limits.json")
    cli.ROOT = SERVE_ROOT
    print("*** REAL-TT SIMULATOR: no drone is connected. The UI's Drone mode flies a simulated TT that behaves "
          f"as the real one did (link failures {args.failures:g}× the measured rates). ***", flush=True)
    print(f"Its chats, Settings and logs: {runtime}", flush=True)
    if scene.name != "measured":
        print(f"In {scene.describe()}. Settings (pads, gap, speed) still come from the UI; the scene sets the "
              "room: how the pads lie, video, link, battery, floor.", flush=True)
    return cli.main(["--drone", "--host", "realsim", "--port", str(args.port)])
