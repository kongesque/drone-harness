"""Run the pinned one-shot evaluation, isolating each episode in a child process."""
from datetime import datetime
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SUITES = ROOT / "vendor/talk-to-fly/src/talk_to_fly/eval/suites"
CSV_COLUMNS = "overall_idx overall_total run_idx run_total episode_idx episode_total episode_id category success execution_success objective_checked objective_met failure_stage ttft_ms cached_ttft_ms ttfm_ms plan_total_ms cached_plan_total_ms episode_time_s plan_valid unknown_skills cleanup_mode history_len setup_applied".split()


def save_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def build_suite():
    import yaml
    episodes = []
    for category in ("simple", "compound", "complex"):
        source = yaml.safe_load((SUITES / f"{category}_full.yaml").read_text())
        for episode in source["episodes"]:
            episodes.append({**source.get("defaults", {}), **episode})
    if len(episodes) != 75 or len({e["id"] for e in episodes}) != 75:
        raise ValueError("Expected 75 unique episodes from the pinned upstream suites")
    return {"name": "deepseek_one_shot_full", "episodes": episodes}


def reset_simulated_battery(drone):
    from pymavlink import mavutil
    if drone.vehicle.parameters.get("SIM_SPEEDUP") is None:
        raise RuntimeError("Baseline execution requires SITL firmware")
    message = drone.vehicle.message_factory.command_long_encode(
        drone.vehicle._master.target_system, drone.vehicle._master.target_component,
        mavutil.mavlink.MAV_CMD_BATTERY_RESET, 0, 1, 100, 0, 0, 0, 0, 0)
    drone.vehicle.send_mavlink(message)
    drone.vehicle.flush()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if (drone.vehicle.battery.level or 0) >= 95:
            return
        time.sleep(0.2)
    raise RuntimeError("Could not replenish simulated battery before the episode")


def worker(job_path):
    from talk_to_fly.eval import runner
    from talk_to_fly.eval.cli import build_parser
    from talk_to_fly.eval.llm_cache import LLMCache
    from talk_to_fly.eval.suite import load_suite
    from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper
    from openai import OpenAIError, APIStatusError

    job = json.loads(Path(job_path).read_text())
    folder = Path(job["folder"])
    args = build_parser().parse_args([
        "run", "--suite", str(folder / "suite.json"), "--connect", "udp:127.0.0.1:14551",
        "--simulation", "--runs", "5", "--ablation", "one_shot", "--max-replans", "0",
        "--llm", "record", "--out-dir", str(folder)])
    suite = load_suite(args.suite)
    episode = suite.episodes[job["episode_index"]]
    history = job["history"]
    original_execute = runner._execute_agentic_episode

    def checked_execute(**kwargs):
        # The upstream thread would otherwise swallow provider exceptions.
        try:
            return original_execute(**kwargs)
        except Exception as exc:
            message = str(exc).replace(os.getenv("DEEPSEEK_API_KEY", "\0"), "[redacted]")
            error = {"type": type(exc).__name__, "message": message,
                     "api": isinstance(exc, OpenAIError),
                     "fatal": isinstance(exc, APIStatusError) and exc.status_code in (401, 402, 403)}
            save_json(folder / "worker-error.json", error)
            return {"dsl": "", "failure_stage": "api" if error["api"] else "execution",
                    "error": message, "plan_valid": False}

    runner._execute_agentic_episode = checked_execute
    drone = MavlinkWrapper("udp:127.0.0.1:14551", simulation=True)
    try:
        reset_simulated_battery(drone)
        runner._run_episode(
            args=args, drone=drone, suite_name=suite.name, ep=episode, run_dir=folder,
            overall_idx=job["overall_index"], overall_total=375,
            run_idx=job["repetition"], run_total=5,
            episode_idx=job["episode_index"] + 1, episode_total=75,
            llm_cache=LLMCache(folder / "cache/llm_cache.jsonl"),
            results_csv=folder / "results.csv", results_jsonl=folder / "results.jsonl",
            history_state=history)
        save_json(folder / "history.json", history)
    finally:
        drone.close()


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def recover_landed():
    from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper
    drone = MavlinkWrapper("udp:127.0.0.1:14551", simulation=True)
    try:
        if drone.vehicle.armed and not drone.land():
            raise RuntimeError("Could not land after terminating the episode worker")
    finally:
        drone.close()


def run_baseline(viewer, origin):
    folder = ROOT / "runtime/baseline-runs" / datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y%m%d_%H%M%S")
    folder.mkdir(parents=True)
    (folder / "episodes").mkdir()
    suite = build_suite()
    save_json(folder / "suite.json", suite)
    with (folder / "results.csv").open("w", newline="") as stream:
        csv.writer(stream).writerow(CSV_COLUMNS)
    history = {"visible_history": [], "conversation_history": [], "run_origin_latlon": origin}
    report = {"status": "running", "mode": "one_shot", "model": os.getenv("TALK_TO_FLY_MODEL", "deepseek-flash"),
              "total": 375, "completed": 0, "passed": 0, "failed": 0, "started_at": time.time(),
              "current": None, "last_result": None, "cancel_requested": False,
              "results_path": str(folder), "elapsed_s": 0}
    save_json(folder / "config.json", {"repetitions": 5, "scenario_count": 75,
              "ablation": "one_shot", "simulation": True, "sim_speedup": 1,
              "planner_review": False, "max_replans": 0, "episode_process_isolation": True,
              "battery_reset_per_episode": True, "model": report["model"],
              "upstream_commit": "302e72864f6037e89036f8551ba5049ed78d0118"})
    save_json(ROOT / "runtime/latest-baseline.json", {"folder": str(folder)})
    keep_awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())]) if sys.platform == "darwin" else None
    current_process = None

    def publish():
        report["elapsed_s"] = round(time.time() - report["started_at"], 1)
        with viewer.telemetry.lock:
            if viewer.telemetry.state.get("benchmark", {}).get("cancel_requested"):
                report["cancel_requested"] = True
            viewer.telemetry.state["benchmark"] = dict(report)
            viewer.telemetry.state.update(busy=report["status"] == "running",
                                          mission=f"Baseline {report['completed']}/{report['total']}")
        save_json(folder / "progress.json", report)

    try:
        publish()
        consecutive_api_errors = 0
        for repetition in range(1, 6):
            for index, episode in enumerate(suite["episodes"]):
                report["current"] = {"id": episode["id"], "category": episode["category"],
                                     "command": episode["command"], "repetition": repetition,
                                     "index": report["completed"] + 1}
                with viewer.telemetry.lock:
                    viewer.telemetry.trail.clear()
                publish()
                if report["cancel_requested"]:
                    recover_landed()
                    report["status"] = "cancelled"
                    return
                job = {"folder": str(folder), "episode_index": index, "repetition": repetition,
                       "overall_index": report["completed"] + 1, "history": history}
                save_json(folder / "worker-job.json", job)
                (folder / "worker-error.json").unlink(missing_ok=True)
                before = len((folder / "results.jsonl").read_text().splitlines()) if (folder / "results.jsonl").exists() else 0
                began = time.monotonic()
                with (folder / "workers.log").open("a") as log:
                    current_process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(folder / "worker-job.json")], stdout=log, stderr=subprocess.STDOUT)
                    timed_out = False
                    while current_process.poll() is None:
                        publish()
                        if report["cancel_requested"] or time.monotonic() - began > float(episode.get("timeout_s", 90)) + 180:
                            timed_out = not report["cancel_requested"]
                            terminate(current_process)
                            break
                        time.sleep(0.5)
                current_process.wait()
                if report["cancel_requested"]:
                    recover_landed()
                    report["status"] = "cancelled"
                    return
                lines = (folder / "results.jsonl").read_text().splitlines() if (folder / "results.jsonl").exists() else []
                if len(lines) != before + 1:
                    recover_landed()
                    result = {"overall_idx": job["overall_index"], "episode_id": episode["id"],
                              "category": episode["category"], "success": False,
                              "failure_stage": "worker_timeout" if timed_out else "worker_error"}
                    # Preserve the record if the worker already wrote one.
                    if len(lines) == before:
                        with (folder / "results.jsonl").open("a") as stream:
                            stream.write(json.dumps(result) + "\n")
                        with (folder / "results.csv").open("a", newline="") as stream:
                            csv.writer(stream).writerow([result.get(key, "") for key in CSV_COLUMNS])
                else:
                    result = json.loads(lines[-1])
                    if (folder / "history.json").exists():
                        history = json.loads((folder / "history.json").read_text())
                    if timed_out or result.get("failure_stage") == "timeout":
                        recover_landed()
                report["completed"] += 1
                report["passed" if result["success"] else "failed"] += 1
                report["last_result"] = {"id": episode["id"], "success": result["success"], "stage": result.get("failure_stage")}
                print(f"[BASELINE] {report['completed']}/375: {episode['id']} -> {'PASS' if result['success'] else 'FAIL'}", flush=True)
                publish()
                if (folder / "worker-error.json").exists():
                    error = json.loads((folder / "worker-error.json").read_text())
                    consecutive_api_errors = consecutive_api_errors + 1 if error["api"] else 0
                    if error["fatal"] or consecutive_api_errors >= 3:
                        raise RuntimeError("Baseline stopped after provider errors. Inspect workers.log and the API account.")
                else:
                    consecutive_api_errors = 0
        recover_landed()
        report.update(status="completed", current=None)
    except BaseException as exc:
        if current_process is not None:
            terminate(current_process)
        report.update(status="cancelled" if isinstance(exc, KeyboardInterrupt) else "failed", error=str(exc))
        try:
            recover_landed()
        except Exception as landing_error:
            report["landing_error"] = str(landing_error)
        raise
    finally:
        if keep_awake:
            keep_awake.terminate()
            keep_awake.wait()
        publish()
        save_json(folder / "summary.json", report)
        print(f"Baseline results: {folder}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit("Start with Run Baseline.command")
    worker(sys.argv[2])
