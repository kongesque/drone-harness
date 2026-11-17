"""Run pinned full or one-shot evaluations with isolated episode processes."""
from datetime import datetime
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SUITES = ROOT / "vendor/talk-to-fly/src/talk_to_fly/eval/suites"
CSV_COLUMNS = "overall_idx overall_total run_idx run_total episode_idx episode_total episode_id category success execution_success objective_checked objective_met failure_stage ttft_ms cached_ttft_ms ttfm_ms plan_total_ms cached_plan_total_ms episode_time_s plan_valid unknown_skills cleanup_mode history_len setup_applied".split()
FOCUSED_IDS = {
    "simple_right_2_land", "complex_08_ground_prev_circle_opposite",
    "complex_09_air_prev_circle_opposite_keep_alt", "complex_11_air_two_ago_hexagon_higher_opposite",
    "complex_19_air_descend_to_previous_square_altitude", "complex_25_air_prev_square_then_reverse_one_meter_higher",
}
REVIEWED_IDS = {"compound_forward3_right2_back3_left2_land",
                "complex_04_ground_two_ago_rectangle_repeat", "complex_06_ground_complete_partial_square"}

CONNECTION_IDS = {"complex_07_air_complete_partial_square", "complex_08_ground_prev_circle_opposite"}


class HostSuspended(RuntimeError):
    pass


class HostPauseGuard:
    def __init__(self):
        self.wall, self.monotonic = time.time(), time.monotonic()

    def check(self):
        wall, monotonic = time.time(), time.monotonic()
        pause = (wall - self.wall) - (monotonic - self.monotonic)
        self.wall, self.monotonic = wall, monotonic
        if pause > 5:
            raise HostSuspended(f"Host sleep/clock interruption detected ({pause:.1f} s). Keep the computer awake with its lid open, then resume the checkpoint.")


def save_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def build_suite(mode="one_shot", profile="full"):
    import yaml
    episodes = []
    for category in ("simple", "compound", "complex"):
        source = yaml.safe_load((SUITES / f"{category}_full.yaml").read_text())
        for episode in source["episodes"]:
            episodes.append({**source.get("defaults", {}), **episode})
    if len(episodes) != 75 or len({e["id"] for e in episodes}) != 75:
        raise ValueError("Expected 75 unique episodes from the pinned upstream suites")
    if profile in ("focused", "reviewed", "connection"):
        selected = {"focused": FOCUSED_IDS, "reviewed": REVIEWED_IDS, "connection": CONNECTION_IDS}[profile]
        episodes = [episode for episode in episodes if episode["id"] in selected]
        if len(episodes) != len(selected):
            raise ValueError("Missing frozen regression scenarios")
    elif profile != "full":
        raise ValueError("Choose full, focused, reviewed, or connection workload")
    return {"name": "deepseek_full_agentic" if mode == "full" else "deepseek_one_shot_full", "episodes": episodes}


def evaluation_args(folder, mode, *, plan_review=False):
    from talk_to_fly.eval.cli import build_parser
    if mode not in ("one_shot", "full"):
        raise ValueError("Choose full or one_shot evaluation")
    if plan_review and mode != "full":
        raise ValueError("Plan review requires full evaluation")
    command = [
        "run", "--suite", str(folder / "suite.json"), "--connect", "udp:127.0.0.1:14551",
        "--simulation", "--runs", "5", "--ablation", mode, "--max-replans", "2" if mode == "full" else "0",
        "--llm", "record", "--out-dir", str(folder)]
    if plan_review:
        command.append("--plan-review")
    return build_parser().parse_args(command)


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
    from talk_to_fly.eval.llm_cache import LLMCache
    from talk_to_fly.eval.suite import load_suite
    from talk_to_fly.uav.mavlink_wrapper import MavlinkWrapper
    from openai import OpenAIError, APIStatusError

    job = json.loads(Path(job_path).read_text())
    folder = Path(job["folder"])
    config = json.loads((folder / "config.json").read_text())
    mode = config["ablation"]
    args = evaluation_args(folder, mode, plan_review=config.get("planner_review", False))
    from agent_trace import AgentTrace, install_trace
    trace = AgentTrace(folder, job["overall_index"])
    install_trace(runner, trace)
    if config.get("planner_review"):
        from clarification import request_clarification
        args.clarification_handler = lambda question: request_clarification(folder, trace, question, cancel_event=getattr(args, "cancel_event", None))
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
            if exc.__cause__ is not None:
                error["cause_type"] = type(exc.__cause__).__name__
                error["cause_message"] = str(exc.__cause__).replace(os.getenv("DEEPSEEK_API_KEY", "\0"), "[redacted]")
            save_json(folder / "worker-error.json", error)
            trace.emit("error", phase="error", summary=message, error_type=error["type"],
                       cause_type=error.get("cause_type"), cause_message=error.get("cause_message"))
            return {**getattr(args, "partial_mission_run", {}),
                    "failure_stage": "api" if error["api"] else ("planning" if isinstance(exc, runner.PlanConstraintError) else "execution"),
                    "error": message, "plan_valid": False}

    runner._execute_agentic_episode = checked_execute
    drone = MavlinkWrapper("udp:127.0.0.1:14551", simulation=True)
    try:
        reset_simulated_battery(drone)
        runner._run_episode(
            args=args, drone=drone, suite_name=suite.name, ep=episode, run_dir=folder,
            overall_idx=job["overall_index"], overall_total=len(suite.episodes) * 5,
            run_idx=job["repetition"], run_total=5,
            episode_idx=job["episode_index"] + 1, episode_total=len(suite.episodes),
            llm_cache=LLMCache(folder / "cache/llm_cache.jsonl"),
            results_csv=folder / "results.csv", results_jsonl=folder / "results.jsonl",
            history_state=history)
        save_json(folder / "history.json", history)
        result = json.loads((folder / "results.jsonl").read_text().splitlines()[-1])
        trace.emit("result", phase="completed" if result["success"] else "failed",
                   summary="Episode passed its independent telemetry checks." if result["success"] else
                   f"Episode failed at {result.get('failure_stage')}: {result.get('error') or 'Independent objective or execution check did not pass.'}",
                   success=result["success"], objective=result.get("objective"))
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


def record_interruption(folder, report, stage, message):
    """Keep an interrupted flight as a failure without overwriting a worker record."""
    results = folder / "results.jsonl"
    rows = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    current = report.get("current")
    if current and len(rows) == current["index"] - 1:
        result = {"overall_idx": current["index"], "episode_id": current["id"],
                  "category": current["category"], "success": False, "execution_success": False,
                  "failure_stage": stage, "infrastructure_failure": True,
                  "error": message, "terminal_ok": False}
        with results.open("a") as stream:
            stream.write(json.dumps(result) + "\n")
        with (folder / "results.csv").open("a", newline="") as stream:
            csv.writer(stream).writerow(csv_row(result))
        rows.append(result)
    report.update(completed=len(rows), passed=sum(bool(row["success"]) for row in rows),
                  failed=sum(not row["success"] for row in rows))
    if rows:
        last = rows[-1]
        report["last_result"] = {"id": last["episode_id"], "success": last["success"],
                                 "stage": last.get("failure_stage")}


def record_simulator_exit(folder, report, exit_code):
    record_interruption(folder, report, "simulator_crash", f"Native SITL exited with code {exit_code}")
    report["simulator_exit_code"] = exit_code


def csv_row(result):
    metrics = result.get("metrics") or {}
    objective = result.get("objective") or {}
    values = {**result, **metrics, **objective,
              "history_len": len(result.get("visible_history_after_execution", [])),
              "setup_applied": (result.get("setup") or {}).get("applied", False),
              "unknown_skills": ";".join(result.get("unknown_skills", []))}
    return [values.get(key, "") for key in CSV_COLUMNS]


def load_checkpoint(folder, model, origin=None, *, mode=None):
    """Use committed result records as the source of truth after interruption."""
    folder = Path(folder)
    config = json.loads((folder / "config.json").read_text())
    if config.get("ablation") not in ("one_shot", "full") or config.get("model") != model or (
            mode is not None and mode != config["ablation"]):
        raise ValueError("Resume requires the original architecture and model")
    suite = json.loads((folder / "suite.json").read_text())
    scenario_count = {"focused": 6, "reviewed": 3, "connection": 2}.get(config.get("profile"), 75)
    if len(suite["episodes"]) != scenario_count or config.get("repetitions") != 5:
        raise ValueError("Resume requires the saved five-repetition workload")
    records = []
    results = folder / "results.jsonl"
    lines = results.read_text().splitlines() if results.exists() else []
    for index, line in enumerate(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if index != len(lines) - 1:
                raise ValueError("Corrupt result record before the end of the checkpoint")
            backup = folder / f"incomplete-result-{time.time_ns()}.txt"
            backup.write_text(line)
            temporary = results.with_suffix(".jsonl.tmp")
            temporary.write_text("".join(json.dumps(record) + "\n" for record in records))
            temporary.replace(results)
            break
        expected = suite["episodes"][index % scenario_count]["id"]
        if row.get("overall_idx") != index + 1 or row.get("episode_id") != expected:
            raise ValueError("Checkpoint contains duplicate or out-of-order completed trials")
        records.append(row)
    total = scenario_count * 5
    if len(records) > total:
        raise ValueError("Checkpoint has too many completed trials")
    history = json.loads((folder / "history.json").read_text()) if (folder / "history.json").exists() else {
        "visible_history": [], "conversation_history": [], "run_origin_latlon": origin}
    if records:
        last = records[-1]
        for key, field in (("visible_history", "visible_history_after_execution"),
                           ("conversation_history", "conversation_history_after_execution")):
            if field in last:
                history[key] = last[field]
    previous = json.loads((folder / "progress.json").read_text())
    previous.update(mode=config["ablation"], completed=len(records), passed=sum(bool(r["success"]) for r in records),
                    failed=sum(not r["success"] for r in records), cancel_requested=False,
                    status="running" if len(records) < total else "completed", current=None,
                    resumed_at=time.time(), resume_count=previous.get("resume_count", 0) + 1)
    previous.pop("error", None)
    previous.pop("landing_error", None)
    previous.pop("simulator_exit_code", None)
    if records:
        previous["last_result"] = {"id": records[-1]["episode_id"], "success": records[-1]["success"],
                                   "stage": records[-1].get("failure_stage")}
    temporary = folder / "results.csv.tmp"
    with temporary.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(CSV_COLUMNS)
        writer.writerows(csv_row(row) for row in records)
    temporary.replace(folder / "results.csv")
    return suite, history, previous


def run_baseline(viewer, origin, *, resume=False, mode=None, profile=None, plan_review=False, simulator=None):
    model = os.getenv("TALK_TO_FLY_MODEL", "deepseek-flash")
    if resume:
        latest = json.loads((ROOT / "runtime/latest-baseline.json").read_text())
        folder = Path(latest["folder"]).resolve()
        if not folder.is_relative_to(ROOT / "runtime/baseline-runs"):
            raise ValueError("Invalid baseline checkpoint path")
        suite, history, report = load_checkpoint(folder, model, origin, mode=mode)
        mode = report["mode"]
        if plan_review != json.loads((folder / "config.json").read_text()).get("planner_review", False):
            raise ValueError("Resume requires the original plan-review setting")
        if profile and profile != json.loads((folder / "config.json").read_text()).get("profile", "full"):
            raise ValueError("Resume requires the original workload profile")
        print(f"Resuming baseline at {report['completed'] + 1}/{report['total']}: {folder}", flush=True)
    else:
        mode = mode or "one_shot"
        folder = ROOT / "runtime/baseline-runs" / datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y%m%d_%H%M%S")
        folder.mkdir(parents=True)
        (folder / "episodes").mkdir()
        profile = profile or "full"
        suite = build_suite(mode, profile)
        save_json(folder / "suite.json", suite)
        with (folder / "results.csv").open("w", newline="") as stream:
            csv.writer(stream).writerow(CSV_COLUMNS)
        history = {"visible_history": [], "conversation_history": [], "run_origin_latlon": origin}
        report = {"status": "running", "mode": mode, "model": model,
                  "total": len(suite["episodes"]) * 5, "scenario_count": len(suite["episodes"]),
                  "repetitions": 5, "planner_review": plan_review, "completed": 0, "passed": 0, "failed": 0, "started_at": time.time(),
                  "current": None, "last_result": None, "cancel_requested": False,
                  "results_path": str(folder), "elapsed_s": 0}
        save_json(folder / "config.json", {"repetitions": 5, "scenario_count": len(suite["episodes"]),
              "profile": profile, "runtime_revision": "reviewed-fixes-v3",
              "ablation": mode, "simulation": True, "sim_speedup": 1,
              "planner_review": plan_review, "clarification": "human_web_45s" if plan_review else "disabled",
              "max_replans": 2 if mode == "full" else 0,
              "runtime_context": mode == "full", "local_recovery": mode == "full", "episode_process_isolation": True,
              "battery_reset_per_episode": True, "model": report["model"],
              "upstream_commit": "302e72864f6037e89036f8551ba5049ed78d0118"})
    save_json(ROOT / "runtime/latest-baseline.json", {"folder": str(folder)})
    completed_at_start = report["completed"]
    prior_elapsed = report["elapsed_s"]
    segment_started = time.monotonic()
    keep_awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())]) if sys.platform == "darwin" else None
    current_process = None

    def publish():
        report["elapsed_s"] = round(prior_elapsed + time.monotonic() - segment_started, 1)
        trace_path = folder / "agent-live.json"
        activity = None
        if trace_path.exists():
            try:
                candidate = json.loads(trace_path.read_text())
                if report["current"] and candidate.get("episode_index") == report["current"]["index"]:
                    activity = candidate
            except (OSError, ValueError):
                pass
        with viewer.telemetry.lock:
            if viewer.telemetry.state.get("benchmark", {}).get("cancel_requested"):
                report["cancel_requested"] = True
            viewer.telemetry.state["benchmark"] = dict(report)
            viewer.telemetry.state["activity"] = activity
            from clarification import relay_clarification
            relay_clarification(folder, viewer, report)
            viewer.telemetry.state.update(busy=report["status"] == "running",
                                          mission=f"Baseline {report['completed']}/{report['total']}")
        save_json(folder / "progress.json", report)

    try:
        publish()
        consecutive_api_errors = 0
        for repetition in range(1, 6):
            for index, episode in enumerate(suite["episodes"]):
                overall_index = (repetition - 1) * len(suite["episodes"]) + index + 1
                if overall_index <= completed_at_start:
                    continue
                existing = folder / "episodes" / f"run_{repetition:03d}_ep_{index + 1:04d}_{episode['id']}"
                if existing.exists():
                    interrupted = folder / "interrupted" / f"{time.time_ns()}_{existing.name}"
                    interrupted.parent.mkdir(exist_ok=True)
                    shutil.move(existing, interrupted)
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
                pause_guard = HostPauseGuard()
                with (folder / "workers.log").open("a") as log:
                    current_process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(folder / "worker-job.json")], stdout=log, stderr=subprocess.STDOUT)
                    timed_out = False
                    while current_process.poll() is None:
                        pause_guard.check()
                        if simulator is not None and simulator.poll() is not None:
                            raise RuntimeError(f"Native SITL exited with code {simulator.returncode}")
                        publish()
                        if report["cancel_requested"] or time.monotonic() - began > float(episode.get("timeout_s", 90)) + 180:
                            timed_out = not report["cancel_requested"]
                            terminate(current_process)
                            break
                        time.sleep(0.5)
                current_process.wait()
                pause_guard.check()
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
                print(f"[BASELINE] {report['completed']}/{report['total']}: {episode['id']} -> {'PASS' if result['success'] else 'FAIL'}", flush=True)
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
        if isinstance(exc, HostSuspended):
            record_interruption(folder, report, "host_suspension", str(exc))
        if simulator is not None and simulator.poll() is not None:
            record_simulator_exit(folder, report, simulator.returncode)
        else:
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
