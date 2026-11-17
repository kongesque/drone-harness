"""Start the local baseline in a separate process session with persistent logs."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess
import json
import shutil
import signal
import sys
import time
import urllib.request

from baseline import save_json, terminate

ROOT = Path(__file__).resolve().parents[1]


def service_command(root, *, resume=False, no_browser=False, mode=None, profile=None, plan_review=False):
    command = ["/bin/zsh", str(root / "Run Simulation.command"), "--baseline"]
    if resume:
        command.append("--resume")
    if no_browser:
        command.append("--no-browser")
    if mode:
        command.extend(["--mode", mode])
    if profile:
        command.extend(["--profile", profile])
    if plan_review:
        command.append("--plan-review")
    return command


def restartable_checkpoint(root, started):
    """Only native simulator exits may restart; task/provider failures may not."""
    root = Path(root).resolve()
    try:
        event = json.loads((root / "runtime/simulator-exit.json").read_text())
        folder = Path(event["folder"]).resolve()
        if (event["time"] < started or not event["exit_code"]
                or not folder.is_relative_to(root / "runtime/baseline-runs")):
            return None
        report = json.loads((folder / "progress.json").read_text())
        config = json.loads((folder / "config.json").read_text())
        if (report["status"] in ("cancelled", "completed") or report.get("cancel_requested")
                or report["completed"] >= report["total"]):
            return None
        return folder, config, event
    except (OSError, ValueError, TypeError, KeyError):
        return None


def supervise(root, command, *, max_restarts=3):
    runtime = root / "runtime"
    with (runtime / "service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A baseline supervisor is already running.", flush=True)
            return 0
        child = None
        previous_handler = signal.getsignal(signal.SIGTERM)

        def stop(signum, frame):
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, stop)
        try:
            restarts = 0
            while True:
                started = time.time()
                child = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL)
                state = {"status": "running", "supervisor_pid": os.getpid(), "child_pid": child.pid,
                         "restarts": restarts, "started_at": started}
                save_json(runtime / "service-state.json", state)
                code = child.wait()
                checkpoint = restartable_checkpoint(root, started) if code else None
                if checkpoint is None or restarts >= max_restarts:
                    state.update(status="stopped" if code == 0 else "failed", exit_code=code,
                                 restart_limit_reached=checkpoint is not None and restarts >= max_restarts)
                    save_json(runtime / "service-state.json", state)
                    return code
                folder, config, event = checkpoint
                evidence = folder / "automatic-restarts" / str(time.time_ns())
                evidence.mkdir(parents=True)
                for source in (runtime / "sitl.log", runtime / "simulator-exit.json", folder / "progress.json"):
                    if source.exists():
                        shutil.copy2(source, evidence / source.name)
                restarts += 1
                print(f"[SUPERVISOR] Native SITL exited ({event['exit_code']}); preserving results and resuming checkpoint (restart {restarts}/{max_restarts}).", flush=True)
                command = service_command(root, resume=True, no_browser=True, mode=config["ablation"],
                    profile=config.get("profile"), plan_review=config.get("planner_review", False))
        finally:
            signal.signal(signal.SIGTERM, previous_handler)
            if child is not None:
                terminate(child)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Continue the last baseline without repeating completed trials")
    parser.add_argument("--mode", choices=("one_shot", "full"), help="Start a full agentic or one-shot benchmark")
    parser.add_argument("--profile", choices=("full", "focused", "reviewed", "connection"))
    parser.add_argument("--plan-review", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--foreground", action="store_true", help="Run directly for debugging instead of detaching")
    parser.add_argument("--status", action="store_true", help="Show the live service status")
    parser.add_argument("--supervise", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.supervise:
        return supervise(ROOT, service_command(ROOT, resume=args.resume, no_browser=args.no_browser,
            mode=args.mode, profile=args.profile, plan_review=args.plan_review))
    if args.foreground:
        command = service_command(ROOT, resume=args.resume, no_browser=args.no_browser, mode=args.mode, profile=args.profile, plan_review=args.plan_review)
        os.execv(command[0], command)
    if args.status:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8766/api/state", timeout=3) as response:
                state = json.load(response)
            print(json.dumps(state.get("benchmark") or {"status": "starting", "connected": state["connected"]}, indent=2))
            return 0
        except OSError:
            print("Baseline service is not reachable.")
            return 1
    runtime = ROOT / "runtime"
    runtime.mkdir(exist_ok=True)
    if args.resume and not (runtime / "latest-baseline.json").exists():
        parser.error("There is no saved baseline to resume")
    for name in ("session.lock", "service.lock"):
        with (runtime / name).open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("A simulator is already running: http://127.0.0.1:8766")
                return 0
    with (runtime / "baseline-service.log").open("a") as output, (runtime / "baseline-service-error.log").open("a") as errors:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--supervise", *sys.argv[1:]],
                                 cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                                 start_new_session=True, close_fds=True)
    (runtime / "baseline-service.pid").write_text(str(child.pid))
    print(f"Started detached baseline service (PID {child.pid}). Preview: http://127.0.0.1:8766", flush=True)
    print("Service log: " + str(runtime / "baseline-service.log"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
