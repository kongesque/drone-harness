"""Run the reviewed full benchmark only after an intact 30/30 regression gate."""
import argparse
from collections import Counter
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import time
import urllib.request

from baseline import ROOT, build_suite, save_json

BASE = "http://127.0.0.1:8766"


def validate_focused(folder):
    config = json.loads((folder / "config.json").read_text())
    report = json.loads((folder / "progress.json").read_text())
    suite = json.loads((folder / "suite.json").read_text())
    expected = build_suite("full", "focused")["episodes"]
    if (config.get("profile") != "focused" or config.get("planner_review") or config.get("ablation") != "full"
            or config.get("repetitions") != 5 or config.get("scenario_count") != 6
            or config.get("sim_speedup") != 1 or suite["episodes"] != expected):
        raise ValueError("Regression configuration or frozen scenarios changed")
    if report["status"] != "completed" or report["total"] != 30 or report["completed"] != 30 or report["passed"] != 30 or report["failed"]:
        raise ValueError("The full benchmark requires 30/30 regression passes")
    records = [json.loads(line) for line in (folder / "results.jsonl").read_text().splitlines()]
    if len(records) != 30 or any(not row["success"] or row["overall_idx"] != i + 1
                                or row["episode_id"] != expected[i % 6]["id"] for i, row in enumerate(records)):
        raise ValueError("Regression result records do not match the passing workload")
    return config


def get_state():
    with urllib.request.urlopen(BASE + "/api/state", timeout=4) as response:
        return json.load(response)


def run(folder):
    state_path = ROOT / "runtime/validation-pipeline.json"
    critical = [ROOT / "scripts" / name for name in ("baseline.py", "agent_trace.py", "clarification.py")]
    critical += [ROOT / "vendor/talk-to-fly/src/talk_to_fly" / name for name in
                 ("uav/mavlink_wrapper.py", "core/monitor.py", "eval/runner.py", "eval/cli.py", "dsl/dsl.py", "llm/controller.py")]
    hashes = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in critical}
    state = {"stage": "focused", "status": "running", "focused_folder": str(folder), "sources": hashes}

    def publish(**values):
        state.update(values)
        save_json(state_path, state)
        print(json.dumps({k:v for k,v in state.items() if k != "sources"}), flush=True)

    awake = subprocess.Popen(["caffeinate", "-i"]) if __import__('sys').platform == 'darwin' else None
    try:
        publish()
        while True:
            progress = json.loads((folder / "progress.json").read_text())
            if progress["status"] != "running":
                break
            time.sleep(2)
        config = validate_focused(folder)
        for name, digest in hashes.items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
                raise ValueError("Runtime source changed during validation: " + name)
        live = get_state()
        if live["benchmark"]["results_path"] != str(folder) or live["armed"]:
            raise ValueError("Expected the completed, landed focused simulator")
        publish(stage="starting_reviewed_full", regression_passed=30)
        request = urllib.request.Request(BASE + "/api/command", data=b'{"command":"stop"}',
            headers={"Content-Type":"application/json", "Origin":BASE}, method="POST")
        urllib.request.urlopen(request, timeout=4).close()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with (ROOT / "runtime/session.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    pass
            time.sleep(.5)
        else:
            raise RuntimeError("The previous simulator did not shut down")
        subprocess.run(["/bin/zsh", str(ROOT / "Run Full Evaluation.command"), "--plan-review", "--no-browser"],
                       cwd=ROOT, check=True)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                live = get_state()
                report = live.get("benchmark")
                if report and report["results_path"] != str(folder):
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("The reviewed full benchmark did not initialize")
        full = Path(report["results_path"])
        full_config = json.loads((full / "config.json").read_text())
        if not full_config["planner_review"] or report["total"] != 375 or full_config["model"] != config["model"]:
            raise ValueError("The full benchmark settings do not match the validated plan")
        save_json(full / "validation-gate.json", {"focused_folder":str(folder), "passes":30, "sources":hashes})
        publish(stage="reviewed_full", full_folder=str(full))
        previous = None
        while True:
            report = json.loads((full / "progress.json").read_text())
            key = (report["completed"] // 25, report["failed"], report["status"])
            if key != previous:
                publish(completed=report["completed"], passed=report["passed"], failed=report["failed"])
                previous = key
            if report["status"] != "running":
                break
            time.sleep(2)
        records = [json.loads(line) for line in (full / "results.jsonl").read_text().splitlines()]
        categories = {category:dict(Counter("passed" if row["success"] else "failed" for row in records if row["category"] == category))
                      for category in ("simple", "compound", "complex")}
        publish(status=report["status"], stage="finished", categories=categories)
    except Exception as exc:
        publish(status="failed", error=str(exc))
        raise
    finally:
        if awake:
            awake.terminate()
            awake.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--focused-folder", type=Path, required=True)
    run(parser.parse_args().focused_folder.resolve())
