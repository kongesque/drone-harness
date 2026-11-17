"""Launch a private native ArduPilot SITL and Talk-to-Fly on loopback only."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import queue
from pathlib import Path
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
CONNECTION = "udp:127.0.0.1:14551"
DEMO = "tk(5);mf(5);mb(5);ld;"
SQUARE = "tk(5);sq(5);ld;"


def execute_plan(drone, plan):
    from talk_to_fly.dsl.dsl import execute_dsl_stepwise

    print(f"\nSIMULATION plan: {plan}", flush=True)
    report = execute_dsl_stepwise(plan, drone)
    result = {
        "success": report.success,
        "plan": plan,
        "steps": [
            {"step": item["step"].rendered,
             "success": item["outcome"].success,
             "reason": item["outcome"].reason}
            for item in report.outcomes
        ],
        "final_state": drone.get_status_dict(),
    }
    (RUNTIME / "last-flight.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2), flush=True)
    return report.success


def wait_ready(drone, simulator):
    print("Waiting for simulated GPS and autopilot initialization...", flush=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if simulator.poll() is not None:
            raise RuntimeError("Simulator exited; inspect runtime/sitl.log.")
        if drone.vehicle.is_armable:
            # A SIM_* parameter proves this is the SITL firmware we started.
            if drone.vehicle.parameters.get("SIM_SPEEDUP") is None:
                raise RuntimeError("Expected a SITL simulation parameter.")
            print("Simulator ready. All flight commands stay on this computer.", flush=True)
            return
        time.sleep(1)
    raise TimeoutError("SITL did not become armable; inspect runtime/sitl.log.")


def console(drone):
    print("\nTalk-to-Fly: local simulation console (no API key needed)")
    print("  demo    Take off to 5 m, forward 5 m, back 5 m, land")
    print("  square  Take off to 5 m, fly a 5 m square, land")
    print("  status  Show live simulator telemetry")
    print("  land    Land the simulated vehicle")
    print("  quit    Stop this simulator")
    print("\nFor the original natural-language agent, restart with --agent.")
    while True:
        try:
            command = input("\nsimulation> ").strip().lower()
        except EOFError:
            return
        if command in ("quit", "exit"):
            return
        if command == "demo":
            execute_plan(drone, DEMO)
        elif command == "square":
            execute_plan(drone, SQUARE)
        elif command == "status":
            print(json.dumps(drone.get_status_dict(), indent=2))
        elif command == "land":
            drone.land()
        elif command:
            print("Choose demo, square, status, land, or quit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Run one verified DSL demo, then exit")
    parser.add_argument("--agent", action="store_true", help="Run the DeepSeek natural-language agent (requires API key)")
    parser.add_argument("--interactive", action="store_true", help="Enter reviewed natural-language missions in the local 3D viewer")
    parser.add_argument("--baseline", action="store_true", help="Run all 375 evaluation episodes with a web preview")
    parser.add_argument("--mode", choices=("one_shot", "full"), help="Evaluation architecture; full enables state, history, and recovery replans")
    parser.add_argument("--profile", choices=("full", "focused", "reviewed", "connection"), help="Full suite or a frozen regression workload")
    parser.add_argument("--plan-review", action="store_true", help="Enable full-mode plan review and web clarification")
    parser.add_argument("--resume", action="store_true", help="Resume the most recent baseline from completed result records")
    parser.add_argument("--view", action="store_true", help="Show live flight telemetry in a local 3D viewer")
    parser.add_argument("--no-browser", action="store_true", help="Start the viewer without opening a browser")
    args = parser.parse_args()
    if sum((args.demo, args.agent, args.baseline, args.interactive)) > 1:
        parser.error("Choose one of --demo, --agent, --baseline, or --interactive.")
    if args.interactive:
        args.view = True
    if args.baseline:
        args.view = True
    if args.resume and not args.baseline:
        parser.error("--resume requires --baseline (or Run Baseline.command)")
    if (args.mode or args.profile or args.plan_review) and not args.baseline:
        parser.error("--mode, --profile, and --plan-review require --baseline")
    if args.plan_review:
        if args.mode == "one_shot":
            parser.error("--plan-review requires --mode full")
        args.mode = "full"

    if args.agent or args.baseline or args.interactive:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        from talk_to_fly.llm.provider import create_client
        try:
            # Validate configuration without making an API request.
            create_client().close()
        except ValueError as exc:
            raise SystemExit(str(exc))

    RUNTIME.mkdir(exist_ok=True)
    os.chdir(RUNTIME)
    binary = ROOT / "vendor/ardupilot/build/sitl/bin/arducopter"
    if not binary.is_file():
        raise SystemExit("Build ArduPilot first; see README.md.")

    lock = (RUNTIME / "session.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("A simulation is already running. Use its console or quit it first.")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind(("127.0.0.1", 14551))
        except OSError:
            raise SystemExit("Local UDP port 14551 is already in use. Stop its owner first.")

    defaults = ROOT / "vendor/ardupilot/Tools/autotest/default_params"
    command = [
        str(binary), "--model", "+", "--speedup", "1",
        "--home=-35.363261,149.165230,584,353",
        "--defaults", str(defaults / "copter.parm"),
        "--serial0=udpclient:127.0.0.1:14551", "--serial1=none",
        "--serial2=" + ("udpclient:127.0.0.1:14552" if args.view else "none"),
        "--serial5=none", "--serial6=none", "--serial7=none", "--serial8=none",
    ]
    drone = None
    agent = None
    viewer = None
    with (RUNTIME / "sitl.log").open("w") as log:
        simulator = subprocess.Popen(command, cwd=RUNTIME, stdout=log, stderr=subprocess.STDOUT)
        try:
            print("Starting ArduCopter 4.6.3 SITL on localhost...", flush=True)
            (RUNTIME / "sitl.pid").write_text(str(simulator.pid))
            if args.view:
                from flight_viewer import FlightViewer, PRESETS
                viewer = FlightViewer(agent=args.agent or args.baseline or args.interactive)
                print(f"3D viewer: {viewer.url}", flush=True)
                if not args.no_browser:
                    webbrowser.open(viewer.url)
            time.sleep(2)
            if simulator.poll() is not None:
                raise RuntimeError("Simulator exited; inspect runtime/sitl.log.")
            if args.agent:
                if viewer:
                    viewer.ready()
                agent = subprocess.Popen([sys.executable, "-m", "talk_to_fly", "-s", "-k"], cwd=RUNTIME)
                return agent.wait()

            # This mode imports neither the LLM controller nor its API client.
            from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper
            drone = MavlinkWrapper(CONNECTION, simulation=True)
            wait_ready(drone, simulator)
            if viewer:
                viewer.ready()
            if args.interactive:
                from interactive import run_interactive
                run_interactive(viewer, drone)
                return 0
            if args.baseline:
                from baseline import run_baseline
                location = drone.vehicle.location.global_relative_frame
                origin = [location.lat, location.lon]
                drone.close()
                drone = None
                try:
                    run_baseline(viewer, origin, resume=args.resume, mode=args.mode, profile=args.profile,
                                 plan_review=args.plan_review, simulator=simulator)
                except Exception as exc:
                    print(f"Baseline stopped: {exc}. Results remain available in the web preview.", flush=True)
            if args.demo:
                if viewer:
                    with viewer.telemetry.lock:
                        viewer.telemetry.state.update(busy=True, mission="Running demo")
                success = execute_plan(drone, DEMO)
                if not viewer:
                    return 0 if success else 1
                viewer.finish(success)
            if viewer:
                print("Choose a test flight in the browser. Ctrl+C stops the simulator.", flush=True)
                while simulator.poll() is None:
                    try:
                        task = viewer.commands.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    if task == "stop":
                        return 0
                    if args.baseline:
                        continue
                    try:
                        viewer.finish(execute_plan(drone, PRESETS[task]))
                    except Exception as exc:
                        print(f"Flight failed: {exc}", flush=True)
                        viewer.finish(False)
                raise RuntimeError("Simulator exited; inspect runtime/sitl.log.")
            console(drone)
            return 0
        except KeyboardInterrupt:
            print("\nStopping local simulation...", flush=True)
            return 130
        finally:
            if args.baseline and simulator.poll() not in (None, 0):
                from baseline import save_json
                benchmark = viewer.telemetry.snapshot().get("benchmark", {}) if viewer else {}
                save_json(RUNTIME / "simulator-exit.json", {"time": time.time(),
                    "exit_code": simulator.returncode, "folder": benchmark.get("results_path")})
            if viewer is not None:
                viewer.close()
            if agent is not None and agent.poll() is None:
                agent.terminate()
                try:
                    agent.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    agent.kill()
                    agent.wait()
            if drone is not None:
                drone.close()
            if simulator.poll() is None:
                simulator.terminate()
                try:
                    simulator.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    simulator.kill()
                    simulator.wait()
            (RUNTIME / "sitl.pid").unlink(missing_ok=True)
            print("Local simulator stopped.", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
