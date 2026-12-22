"""Read baseline runs back from runtime/baselines/, for the React UI's Benchmark page.

Each run is a folder named by its start time (YYYYMMDD_HHMMSS) holding config.json,
summary.json (rewritten after every episode) and results.jsonl (one line per episode).
A run still going is read from its runner instead, which is fresher than its files.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

RUN_ID = re.compile(r"[0-9]{8}_[0-9]{6}")

# What an episode row carries to the UI: enough to list it and say why it failed, not its
# events or ground-truth samples (those stay in episodes/ for analysis).
EPISODE_FIELDS = {"index": "index", "repetition": "repetition", "scenario": "scenario", "category": "category",
                  "command": "command", "passed": "passed", "strict_passed": "strictPassed",
                  "path_distance_m": "pathDistanceM", "run_result": "runResult", "provider_error": "providerError",
                  "plan": "plan", "summary": "summary", "llm_calls": "llmCalls", "wall_s": "wallS"}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_summary(folder: Path, live: dict | None = None) -> dict | None:
    """One run's totals. `live` is the runner's snapshot when this run is the one going."""
    config = None if folder.is_symlink() else _read_json(folder / "config.json")
    if not isinstance(config, dict):
        if live is None or live.get("status") != "running":
            return None
        config = {}
    raw_summary = live if live is not None else _read_json(folder / "summary.json")
    summary = raw_summary if isinstance(raw_summary, dict) else {}
    status = summary.get("status", "running")
    if live is None and status == "running":
        status = "interrupted"  # the server stopped before the run finished
    scenarios = config.get("scenarios")
    raw_count = summary.get("scenario_count")
    scenario_count = len(scenarios) if isinstance(scenarios, list) else (raw_count if isinstance(raw_count, int) else 0)
    raw_repetitions = config.get("repetitions") if "repetitions" in config else summary.get("repetitions")
    repetitions = raw_repetitions if isinstance(raw_repetitions, int) else 0
    raw_categories = summary.get("by_category")
    categories = raw_categories if isinstance(raw_categories, dict) else {}
    return {
        "id": folder.name, "status": status, "suite": config.get("suite") or summary.get("suite", "tt"),
        "mode": config.get("mode") or summary.get("mode"),
        "model": config.get("model") or summary.get("model"),
        "thinking": config.get("thinking") or summary.get("thinking"),
        "started": config.get("started") if "started" in config else summary.get("started"),
        "scenarioCount": scenario_count, "repetitions": repetitions,
        "total": summary.get("total") or scenario_count * repetitions,
        "completed": summary.get("completed", 0), "passed": summary.get("passed", 0),
        "strictPassed": summary.get("strict_passed", 0), "providerErrors": summary.get("provider_errors", 0),
        "byCategory": {name: {"total": c.get("total", 0), "passed": c.get("passed", 0),
                              "strictPassed": c.get("strict_passed", 0)}
                       for name, c in categories.items() if isinstance(c, dict)},
        "elapsedS": summary.get("elapsed_s", 0), "current": summary.get("current") if live else None,
        "cancelRequested": bool(summary.get("cancel_requested")) if live else False,
        "error": summary.get("error"),
    }


def _episode(record: dict) -> dict:
    row = {name: record.get(key) for key, name in EPISODE_FIELDS.items()}
    checks = record.get("checks")
    checks = checks if isinstance(checks, dict) else {}
    row["failedChecks"] = [{"name": name, "target": check.get("target"), "observed": check.get("observed")}
                           for name, check in checks.items() if isinstance(check, dict) and not check.get("ok")]
    return row


def list_runs(root: Path, live_id: str | None = None, live: dict | None = None) -> list[dict]:
    """Every run under `root`, newest first."""
    runs = []
    if root.is_dir():
        for folder in sorted(root.iterdir(), reverse=True):
            if not folder.is_symlink() and folder.is_dir() and RUN_ID.fullmatch(folder.name):
                summary = run_summary(folder, live if folder.name == live_id else None)
                if summary is not None:
                    runs.append(summary)
    if live_id and live and live.get("status") == "running" and not any(r["id"] == live_id for r in runs):
        active = run_summary(root / live_id, live)
        if active is not None:
            runs.append(active)
            runs.sort(key=lambda r: r["id"], reverse=True)
    return runs


def load_run(root: Path, run_id: str, live: dict | None = None) -> dict | None:
    """One run with its episodes, or None if there is no such run."""
    if not RUN_ID.fullmatch(run_id):
        return None
    folder = root / run_id
    if folder.is_symlink():
        return None
    summary = run_summary(folder, live)
    if summary is None:
        return None
    episodes = []
    try:
        lines = (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a line still being written
        if isinstance(record, dict):
            episodes.append(_episode(record))
    return {"run": summary, "episodes": episodes}
