"""Command line entry point: `python -m drone_harness [--drone]` or `drone-harness`."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import signal
import sys
import threading

def _project_dir() -> Path:
    """server/ when run from a source checkout (holds .env and runtime/), else the current folder."""
    candidate = Path(__file__).resolve().parents[2]
    return candidate if (candidate / "pyproject.toml").is_file() else Path.cwd()


ROOT = _project_dir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="drone-harness", description=__doc__)
    parser.add_argument("--drone", action="store_true",
                        help="Start on the real RoboMaster TT (join its Wi-Fi first). Default: start on the "
                             "built-in simulator; the web UI can switch either way")
    parser.add_argument("--host", default="192.168.10.1", help="Drone IP address (default %(default)s)")
    parser.add_argument("--port", type=int, default=8766, help="HTTP API port (default %(default)s)")
    approval = parser.add_mutually_exclusive_group()
    approval.add_argument("--approve", dest="approve", action="store_true", default=None,
                          help="Ask before flying each plan, also in the simulator and whatever Settings say")
    approval.add_argument("--no-approve", dest="approve", action="store_false",
                          help="Fly checked plans without asking, whatever Settings say (the simulator never asks)")
    parser.add_argument("--strategy", choices=("open_loop", "rule_based", "llm_replan"),
                        help="What happens when a step fails: open_loop checks nothing (simulator only); rule_based "
                             "corrects or resends it (up to three times in the simulator when named here, else "
                             "once), then stops; llm_replan then also asks the LLM for a new "
                             "plan, up to twice. Default: llm_replan in the simulator, rule_based on the drone")
    parser.add_argument("--max-height", type=float, help="Height limit in metres (default 2.5)")
    parser.add_argument("--max-radius", type=float, help="Distance limit from takeoff in metres (default 5)")
    parser.add_argument("--speed", type=int,
                        help="Move speed in cm/s, 10–100 (default 50, or as set in Settings, Safety)")
    args = parser.parse_args(argv)
    if args.drone and args.strategy == "open_loop":
        parser.error("open_loop is for the simulator only")
    given = {name for name, value in (("max_height_m", args.max_height), ("max_radius_m", args.max_radius),
                                      ("speed_cm_s", args.speed)) if value is not None}
    args.max_height = 2.5 if args.max_height is None else args.max_height
    args.max_radius = 5.0 if args.max_radius is None else args.max_radius
    if args.speed is not None and not 10 <= args.speed <= 100:
        parser.error("--speed must be 10–100 cm/s")

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from drone_harness.planner import create_planner
    from drone_harness.drone import DroneError, TelloDriver
    from drone_harness.drone.connection import DRONE_IP, on_drone_wifi
    from drone_harness.flight import Envelope
    from drone_harness.flight.limits import load_limits, save_limits
    from drone_harness.api.server import WebApp
    from drone_harness.mission import FlightSession

    kind = "tt" if args.drone else "sim"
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
        if name not in given:  # a limit named on the command line wins
            setattr(envelope, name, value)
    print(f"Flight limits: {envelope.max_height_m:g} m high, {envelope.max_radius_m:g} m out, takeoff from "
          f"{envelope.min_battery_pct}% battery, landing at {envelope.land_battery_pct}%, "
          f"{envelope.speed_cm_s} cm/s, flips {'allowed' if envelope.allow_flips else 'off'}, "
          f"drone plans {'need approval' if envelope.approve_plans else 'fly without approval'}"
          f"{' (changed in Settings)' if saved else ''}.", flush=True)
    planner = create_planner(envelope)
    if planner is None:
        print("No DEEPSEEK_API_KEY in .env, nor a local model: presets and /dsl plans work; natural language is off.")

    def open_drone(drone_kind: str) -> TelloDriver:
        # The envelope's speed, which Settings may have changed since the server started.
        opened = TelloDriver.open(drone_kind, host=args.host, speed_cm_s=envelope.speed_cm_s)
        try:
            opened.connect()
        except (DroneError, OSError):
            opened.close()
            raise
        return opened

    def new_session(drone: TelloDriver) -> FlightSession:
        # --approve asks everywhere, and --no-approve skips asking on the drone this server started
        # with. Otherwise Settings decides: the drone asks unless Approve plans is off there.
        approve = (True if args.approve else
                   False if args.approve is False and drone.kind == kind else None)
        return FlightSession(drone, planner=planner, envelope=envelope, require_approval=approve,
                             # A strategy named for one drone does not follow a switch to the other.
                             strategy=args.strategy if drone.kind == kind else None, runtime_dir=ROOT / "runtime")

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
                     nearby=drone_nearby, save_limits=lambda limits: save_limits(limits_file, limits))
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
