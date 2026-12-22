"""Re-grade a finished baseline from its stored ground truth (no flights, no API calls)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from drone_harness.eval.grading import compute_metrics, grade
from drone_harness.eval.scenarios import load_scenarios
from drone_harness.eval.strict import path_check


def regrade(folder: Path) -> dict:
    """Apply the current oracle and strict path check to every episode in `folder`.

    Writes `regrade.csv` and `regrade.json` next to the original results, which are
    left unchanged. Scenario definitions (oracle and references) come from this
    package (the suite named in the run's config.json), so a re-grade reflects the
    current grading rules.
    """
    config = folder / "config.json"
    suite = json.loads(config.read_text(encoding="utf-8")).get("suite", "tt") if config.exists() else "tt"
    scenarios = {s.id: s for s in load_scenarios(suite=suite)}
    rows, totals = [], {"total": 0, "passed": 0, "strict_passed": 0, "by_category": {}}
    for path in sorted((folder / "episodes").glob("*.json")):
        episode = json.loads(path.read_text(encoding="utf-8"))
        scenario = scenarios[episode["scenario"]]
        metrics = compute_metrics(episode.get("truth") or []) or episode.get("metrics") or {}
        passed, checks = grade(scenario.oracle, metrics, episode.get("plan"))
        strict = path_check(episode.get("truth") or [], scenario.reference_plans, scenario.initial_state)
        strict_passed = bool(passed and strict["ok"])
        rows.append({"index": episode["index"], "repetition": episode["repetition"], "scenario": scenario.id,
                     "category": scenario.category, "plan": episode.get("plan"), "passed": passed,
                     "strict_passed": strict_passed, "path_distance_m": strict.get("distance"),
                     "hover_s": metrics.get("hover_s"), "failed_checks": ";".join(k for k, c in checks.items() if not c["ok"]),
                     "closest_reference": strict.get("reference")})
        totals["total"] += 1
        totals["passed"] += int(passed)
        totals["strict_passed"] += int(strict_passed)
        cat = totals["by_category"].setdefault(scenario.category, {"passed": 0, "strict_passed": 0, "total": 0})
        cat["total"] += 1
        cat["passed"] += int(passed)
        cat["strict_passed"] += int(strict_passed)
    if rows:
        with (folder / "regrade.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    totals["strict_failures"] = [r for r in rows if r["passed"] and not r["strict_passed"]]
    totals["oracle_failures"] = [r for r in rows if not r["passed"]]
    (folder / "regrade.json").write_text(json.dumps(totals, indent=2), encoding="utf-8")
    return totals
