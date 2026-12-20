"""Read baseline runs back from runtime/baselines/, for the React UI's Benchmark page.

Each run is a folder named by its start time (YYYYMMDD_HHMMSS) holding config.json,
summary.json (rewritten after every episode) and results.jsonl (one line per episode).
A run still going is read from its runner instead, which is fresher than its files.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

RUN_ID = re.compile(r"\d{8}_\d{6}")

# What an episode row carries to the UI: enough to list it and say why it failed, not its
# events or ground-truth samples (those stay in episodes/ for analysis).
EPISODE_FIELDS = {"index": "index", "repetition": "repetition", "scenario": "scenario", "category": "category",
                  "command": "command", "passed": "passed", "strict_passed": "strictPassed",
                  "path_distance_m": "pathDistanceM", "run_result": "runResult", "provider_error": "providerError",
                  "plan": "plan", "summary": "summary", "llm_calls": "llmCalls", "wall_s": "wallS"}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def run_summary(folder: Path, live: dict | None = None) -> dict | None:
    """One run's totals. `live` is the runner's snapshot when this run is the one going."""
    config = _read_json(folder / "config.json")
    if not isinstance(config, dict):
        return None
    summary = live or _read_json(folder / "summary.json") or {}
    status = summary.get("status", "running")
    if live is None and status == "running":
        status = "interrupted"  # the server stopped before the run finished
    scenarios = config.get("scenarios") or []
    repetitions = config.get("repetitions") or 0
    return {
        "id": folder.name, "status": status, "suite": config.get("suite", "tt"), "mode": config.get("mode"),
        "model": config.get("model"), "thinking": config.get("thinking"), "started": config.get("started"),
        "scenarioCount": len(scenarios), "repetitions": repetitions,
        "total": summary.get("total") or len(scenarios) * repetitions,
        "completed": summary.get("completed", 0), "passed": summary.get("passed", 0),
        "strictPassed": summary.get("strict_passed", 0), "providerErrors": summary.get("provider_errors", 0),
        "byCategory": {name: {"total": c.get("total", 0), "passed": c.get("passed", 0),
                              "strictPassed": c.get("strict_passed", 0)}
                       for name, c in (summary.get("by_category") or {}).items()},
        "elapsedS": summary.get("elapsed_s", 0), "current": summary.get("current") if live else None,
        "error": summary.get("error"),
    }


def _episode(record: dict) -> dict:
    row = {name: record.get(key) for key, name in EPISODE_FIELDS.items()}
    row["failedChecks"] = [{"name": name, "target": check.get("target"), "observed": check.get("observed")}
                           for name, check in (record.get("checks") or {}).items() if not check.get("ok")]
    return row


def list_runs(root: Path, live_id: str | None = None, live: dict | None = None) -> list[dict]:
    """Every run under `root`, newest first."""
    if not root.is_dir():
        return []
    runs = []
    for folder in sorted(root.iterdir(), reverse=True):
        if folder.is_dir() and RUN_ID.fullmatch(folder.name):
            summary = run_summary(folder, live if folder.name == live_id else None)
            if summary is not None:
                runs.append(summary)
    return runs


def load_run(root: Path, run_id: str, live: dict | None = None) -> dict | None:
    """One run with its episodes, or None if there is no such run."""
    if not RUN_ID.fullmatch(run_id):
        return None
    folder = root / run_id
    summary = run_summary(folder, live)
    if summary is None:
        return None
    episodes = []
    try:
        lines = (folder / "results.jsonl").read_text().splitlines()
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
