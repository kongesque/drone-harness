"""Read baseline runs back from runtime/baselines/, for the React UI's Evaluation page.

Each run is a folder named by its start time (YYYYMMDD_HHMMSS) holding config.json,
summary.json (rewritten after every episode) and results.jsonl (one line per episode).
A run still going is read from its runner instead, which is fresher than its files. Anything
missing, cut short or strange in a file reads as absent, and symlinks are not followed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re

from drone_harness.eval.stats import scenario_interval

RUN_ID = re.compile(r"[0-9]{8}_[0-9]{6}")

# What an episode row carries to the UI: enough to list it and say why it failed, not its
# events or ground-truth samples (those stay in episodes/ for analysis).
EPISODE_FIELDS = {"index": "index", "repetition": "repetition", "scenario": "scenario", "category": "category",
                  "command": "command", "passed": "passed", "strict_passed": "strictPassed",
                  "path_distance_m": "pathDistanceM", "run_result": "runResult", "provider_error": "providerError",
                  "plan": "plan", "summary": "summary", "llm_calls": "llmCalls", "wall_s": "wallS"}


def _parse(text: str):
    return json.loads(text, parse_constant=lambda _: None)  # the page's JSON has no NaN or Infinity


def read_object(path: Path) -> dict:
    """A JSON object from a file; empty when there is none to read."""
    try:
        data = None if path.is_symlink() else _parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        data = None
    return data if isinstance(data, dict) else {}


def read_records(path: Path) -> list[dict]:
    """The records of a .jsonl file, without lines that are still being written."""
    try:
        lines = [] if path.is_symlink() else path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    records = []
    for line in lines:
        try:
            records.append(_parse(line))
        except (ValueError, RecursionError):
            continue
    return [record for record in records if isinstance(record, dict)]


def folders(root: Path) -> list[Path]:
    """The folders in `root`, by name; none when it cannot be read."""
    try:
        return sorted(f for f in root.iterdir() if f.is_dir() and not f.is_symlink())
    except OSError:
        return []


def count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def number(value) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def scores(summary: dict) -> dict:
    """The scores in a run's summary: flights finished, those that met the request, and those that
    also followed a correct path, with its 95% interval (see eval/stats.py)."""
    completed, strict = count(summary.get("completed")), count(summary.get("strict_passed"))
    raw = summary.get("by_category")
    categories = raw if isinstance(raw, dict) else {}
    return {"completed": completed, "passed": count(summary.get("passed")), "strictPassed": strict,
            "interval": scenario_interval(min(strict, completed), completed,
                                          count(summary.get("scenario_count")) or completed),
            "byCategory": {name: {"total": count(c.get("total")), "passed": count(c.get("passed")),
                                  "strictPassed": count(c.get("strict_passed"))}
                           for name, c in categories.items() if isinstance(c, dict)}}


def run_summary(folder: Path, live: dict | None = None) -> dict | None:
    """One run's totals. `live` is the runner's snapshot when this run is the one going."""
    config = {} if folder.is_symlink() else read_object(folder / "config.json")
    if not config and (live is None or live.get("status") != "running"):
        return None
    summary = live if live is not None else read_object(folder / "summary.json")
    status = summary.get("status", "running")
    if live is None and status not in ("completed", "cancelled", "error"):
        status = "interrupted"  # the server stopped before the run finished
    scenarios = config.get("scenarios")
    scenario_count = len(scenarios) if isinstance(scenarios, list) else count(summary.get("scenario_count"))
    repetitions = count(config.get("repetitions") if "repetitions" in config else summary.get("repetitions"))
    return {
        "id": folder.name, "status": status, "suite": text(config.get("suite")) or text(summary.get("suite")) or "tt",
        "mode": text(config.get("mode")) or text(summary.get("mode")),
        "model": text(config.get("model")) or text(summary.get("model")),
        "thinking": text(config.get("thinking")) or text(summary.get("thinking")),
        "started": number(config.get("started") if "started" in config else summary.get("started")),
        "scenarioCount": scenario_count, "repetitions": repetitions,
        "total": count(summary.get("total")) or scenario_count * repetitions, **scores(summary),
        "providerErrors": count(summary.get("provider_errors")), "elapsedS": number(summary.get("elapsed_s")) or 0,
        "current": summary.get("current") if live else None,
        "loadingModel": bool(live and live.get("preparing")),
        "cancelRequested": bool(summary.get("cancel_requested")) if live else False,
        "error": text(summary.get("error")),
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
    for folder in reversed(folders(root)):
        if RUN_ID.fullmatch(folder.name):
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
    return {"run": summary, "episodes": [_episode(record) for record in read_records(folder / "results.jsonl")]}
