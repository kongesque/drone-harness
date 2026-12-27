"""Command line entry point: `python -m drone_harness [--drone]` or `drone-harness`."""
from __future__ import annotations

import argparse
import queue
import shutil
import signal
import sys
import threading
from typing import TYPE_CHECKING

from drone_harness.paths import ROOT

if TYPE_CHECKING:
    from drone_harness.drone.faults import ShortTurns


RECOVERY = {"open_loop": "nothing is checked", "rule_based": "the rules correct it, then the plan stops",
            "llm_replan": "the rules correct it once, then the LLM plans the rest"}


class Terminal:
    """Prints what the operator must see of the runs: the test fault, and where each run is saved. From its
    own thread, so a terminal that is stopped (Ctrl+S) never holds up a flight."""

    def __init__(self):
        self._lines: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._write, name="terminal", daemon=True).start()

    def _write(self):
        while True:
            print(self._lines.get(), flush=True)

    def follow(self, session):
        """Say what `session` flies and how, then report its runs."""
        name = "RoboMaster TT (real drone)" if session.drone.kind == "tt" else "Simulator"
        cut = session.drone.short_turns
        self._lines.put(f"Flying: {name}. When a step fails ({session.strategy}): {RECOVERY[session.strategy]}.\n"
                        + (f"*** TEST FAULT IS ON: {cut}. This is not a normal flight. ***" if cut else
                           "Test fault: off."))
        session.events.subscribe(self._on_event)

    def _on_event(self, event: dict):
        if event["type"] == "run.started" and event.get("test_fault"):
            self._lines.put(f"*** Run {event['runId']}: TEST FAULT IS ON: {event['test_fault']}. ***")
        elif event["type"] == "fault.injected":
            self._lines.put(f"*** Run {event['runId']}: {event['summary']}. ***")
        elif event["type"] == "run.finished":
            saved = f" Saved in {event['record']}" if event.get("record") else ""
            self._lines.put(f"Run {event['runId']} {event['outcome']}: {event['summary']}{saved}")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="drone-harness", description=__doc__,
                                     allow_abbrev=False)  # `--test` must not turn the test fault on
    parser.add_argument("--drone", action="store_true",
                        help="Start on the real RoboMaster TT (join its Wi-Fi first). Default: start on the "
                             "built-in simulator; the web UI can switch either way")
    parser.add_argument("--host", default="192.168.10.1", help="Drone IP address (default %(default)s)")
    parser.add_argument("--port", type=int, default=8766, help="HTTP API port (default %(default)s)")
    approval = parser.add_mutually_exclusive_group()
    approval.add_argument("--approve", dest="approve", action="store_true", default=None,
                          help="Ask before flying each plan, also in the simulator and whatever Settings say")
    approval.add_argument("--no-approve", dest="approve", action="store_false",
                          help="Fly the plan of each request without asking, whatever Settings say (the simulator never asks). "
                               "A new plan after a failed step still follows Settings, Safety, Approve replans")
    parser.add_argument("--strategy", choices=("open_loop", "rule_based", "llm_replan"),
                        help="What happens when a step fails: open_loop checks nothing (simulator only); rule_based "
                             "corrects or resends it (up to three times in the simulator when named here, else "
                             "once), then stops; llm_replan then also asks the LLM for a new "
                             "plan, up to twice. Default: llm_replan")
    parser.add_argument("--test-short-turns", action="store_true",
                        help="Test only: cut the first turns after each takeoff short on purpose, so a recovery can "
                             "be shown. Holds for the drone this server starts on, until the server stops")
    parser.add_argument("--short-turn-percent", type=int, metavar="N",
                        help="With --test-short-turns: how much of the turn is flown, 10-90 (default 60)")
    parser.add_argument("--short-turn-times", type=int, metavar="N",
                        help="With --test-short-turns: how many turns in a row are cut, 1-5 (default 2: the turn "
                             "and its automatic correction)")
    parser.add_argument("--max-height", type=float, help="Height limit in metres (default 2.5)")
    parser.add_argument("--max-radius", type=float, help="Distance limit from takeoff in metres (default 5)")
    parser.add_argument("--speed", type=int,
                        help="Move speed in cm/s, 10–100 (default 50, or as set in Settings, Safety)")
    args = parser.parse_args(argv)
    if args.drone and args.strategy == "open_loop":
        parser.error("open_loop is for the simulator only")
    percent, times = args.short_turn_percent, args.short_turn_times
    if not args.test_short_turns and (percent is not None or times is not None):
        parser.error("--short-turn-percent and --short-turn-times need --test-short-turns")
    args.short_turn_percent = percent = 60 if percent is None else percent
    args.short_turn_times = times = 2 if times is None else times
    if not 10 <= percent <= 90 or not 1 <= times <= 5:
        parser.error("--short-turn-percent must be 10-90 and --short-turn-times 1-5")
    args.given = {name for name, value in (("max_height_m", args.max_height), ("max_radius_m", args.max_radius),
                                      ("speed_cm_s", args.speed)) if value is not None}
    args.max_height = 2.5 if args.max_height is None else args.max_height
    args.max_radius = 5.0 if args.max_radius is None else args.max_radius
    if args.speed is not None and not 10 <= args.speed <= 100:
        parser.error("--speed must be 10–100 cm/s")
    args.kind = "tt" if args.drone else "sim"
    return args


def eyes_for(camera, device: str | None = None):
    """What `find` looks with, or None without the vision extra: then no plan may use `find`. `device`: see `Yolo`."""
    from drone_harness.vision import Eyes, yolo

    if not yolo.installed():
        print('The drone cannot look for things: uv pip install --python .venv/bin/python -e ".[vision]"', flush=True)
        return None
    eyes = Eyes(camera, yolo.Yolo(device=device))
    eyes.prepare()  # now, not at the first search: it takes seconds
    return eyes


def _named_for(args: argparse.Namespace, kind: str) -> tuple[bool | None, str | None, ShortTurns | None]:
    """The approval, the strategy and the test fault for a session on the drone `kind`. What was named on the
    command line is for the drone the server started on: it does not follow a switch to the other, except
    --approve, which asks everywhere. Without --approve or --no-approve, Settings decides."""
    from drone_harness.drone.faults import TURNS, Fault, ShortTurns

    if kind != args.kind:
        return True if args.approve else None, None, None
    cut = ShortTurns(Fault("short", TURNS, times=args.short_turn_times, amount=args.short_turn_percent / 100))
    return args.approve, args.strategy, cut if args.test_short_turns else None


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)

    from drone_harness.planner import providers as setup
    from drone_harness.drone import DroneError, TelloDriver
    from drone_harness.drone.connection import DRONE_IP, on_drone_wifi
    from drone_harness.flight import Envelope
    from drone_harness.flight.limits import load_limits, save_limits
    from drone_harness.api.server import WebApp
    from drone_harness.mission import FlightSession

    kind = args.kind
    envelope = Envelope(max_height_m=args.max_height, max_radius_m=args.max_radius)
    if args.speed is not None:
        envelope.speed_cm_s = args.speed
    limits_file = ROOT / "runtime" / "limits.json"
    try:
        saved = load_limits(limits_file)
    except ValueError as exc:
        print(f"Ignoring the saved flight limits, using the defaults. {exc}", file=sys.stderr)
        saved = {}
    for name, value in saved.items():
        if name not in args.given:  # a limit named on the command line wins
            setattr(envelope, name, value)
    print(f"Flight limits: {envelope.max_height_m:g} m high, {envelope.max_radius_m:g} m out, takeoff from "
          f"{envelope.min_battery_pct}% battery, landing at {envelope.land_battery_pct}%, "
          f"{envelope.speed_cm_s} cm/s, flips {'allowed' if envelope.allow_flips else 'off'}, "
          f"drone plans {'need approval' if envelope.approve_plans else 'fly without approval'}, "
          f"new plans after a failed step {'need approval' if envelope.approve_replans else 'fly without approval'}"
          f"{' (changed in Settings)' if saved else ''}.", flush=True)
    terminal = Terminal()
    try:
        providers = setup.Providers(setup.FILE)
    except ValueError as exc:
        print(f"{exc}. Fix it, or delete it to set the models up again.", file=sys.stderr)
        return 1
    if providers.default_model() is None:
        print("No model is set up: presets and /dsl plans work; for plain language, add one in Settings, Models.")

    def open_drone(drone_kind: str) -> TelloDriver:
        # The envelope's speed, which Settings may have changed since the server started.
        opened = TelloDriver.open(drone_kind, host=args.host, speed_cm_s=envelope.speed_cm_s)
        try:
            opened.connect()
        except (DroneError, OSError):
            opened.close()
            raise
        if drone_kind == "sim":
            from drone_harness import simroom

            opened.camera = simroom.open_camera(opened.tello)
        if opened.camera is not None:
            # The simulator leaves the graphics card to a local language model: the processor sees as fast as pictures come.
            opened.eyes = eyes_for(opened.camera, device="cpu" if drone_kind == "sim" else None)
        return opened

    def new_session(drone: TelloDriver) -> FlightSession:
        approve, strategy, drone.short_turns = _named_for(args, drone.kind)
        session = FlightSession(drone, planner=providers.planner(envelope), envelope=envelope, require_approval=approve,
                                strategy=strategy, runtime_dir=ROOT / "runtime")
        terminal.follow(session)
        return session

    def drone_nearby() -> bool:
        # Only the drone's own Wi-Fi can be told apart; on a custom host or without `ip`, say no.
        return args.host == DRONE_IP and shutil.which("ip") is not None and on_drone_wifi()

    def switch_to(drone_kind: str) -> FlightSession:
        """A session for the web UI's Drone | Simulator switch."""
        if drone_kind == "tt" and args.host == DRONE_IP and not on_drone_wifi():
            raise DroneError("Not on the aircraft's Wi-Fi.")
        try:
            return new_session(open_drone(drone_kind))
        except (DroneError, OSError) as exc:
            print(f"Could not switch: {exc}", flush=True)
            raise

    print("Connecting to the RoboMaster TT…" if kind == "tt" else "Starting the built-in TT simulator…", flush=True)
    try:
        drone = open_drone(kind)
    except (DroneError, OSError) as exc:
        print(exc, file=sys.stderr)
        if kind == "tt":
            print("Join the aircraft's Wi-Fi (TELLO-xxxxxx or RMTT-xxxxxx) and verify the direct route. "
                  "Check that UDP ports 8889 and 8890 are available for the SDK.", file=sys.stderr)
        return 1
    print(f"Connected. Battery {drone.battery()}%.", flush=True)

    session = new_session(drone)
    from drone_harness.chats import ChatStore

    try:
        store = ChatStore(ROOT / "runtime" / "chats.sqlite3")
        app = WebApp(session, port=args.port, store=store, name_missions=True, new_session=switch_to,
                     nearby=drone_nearby, save_limits=lambda limits: save_limits(limits_file, limits),
                     providers=providers)
    except OSError as exc:
        session.close()
        print(f"Port {args.port} is unavailable ({exc}). Stop the other session or pass --port.", file=sys.stderr)
        return 1
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=app.shutdown, daemon=True).start())
    print(f"HTTP API: {app.url}  (Ctrl+C lands and quits)", flush=True)
    print("Start the React UI separately; see web/README.md.", flush=True)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        print("\nLanding and shutting down…", flush=True)
        app.shutdown()
    print("Stopped.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
