"""Start the local baseline in a separate process session with persistent logs."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess
import json
import urllib.request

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Continue the last baseline without repeating completed trials")
    parser.add_argument("--mode", choices=("one_shot", "full"), help="Start a full agentic or one-shot benchmark")
    parser.add_argument("--profile", choices=("full", "focused"))
    parser.add_argument("--plan-review", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--foreground", action="store_true", help="Run directly for debugging instead of detaching")
    parser.add_argument("--status", action="store_true", help="Show the live service status")
    args = parser.parse_args()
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
    with (runtime / "session.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A simulator is already running: http://127.0.0.1:8766")
            return 0
    with (runtime / "baseline-service.log").open("a") as output, (runtime / "baseline-service-error.log").open("a") as errors:
        child = subprocess.Popen(service_command(ROOT, resume=args.resume, no_browser=args.no_browser, mode=args.mode, profile=args.profile, plan_review=args.plan_review),
                                 cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                                 start_new_session=True, close_fds=True)
    (runtime / "baseline-service.pid").write_text(str(child.pid))
    print(f"Started detached baseline service (PID {child.pid}). Preview: http://127.0.0.1:8766", flush=True)
    print("Service log: " + str(runtime / "baseline-service.log"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
