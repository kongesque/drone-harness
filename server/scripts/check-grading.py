"""Fly every reference plan of the 75 scenarios in the simulator: each must pass its own grading.

    .venv/bin/python scripts/check-grading.py

A failure means this computer's timing or the grading is at fault, not a model. No network, no
model and no drone. Takes about a minute.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import tempfile
from types import SimpleNamespace

from drone_harness.eval import BaselineRunner, load_scenarios
from drone_harness.eval.files import read_lines
from drone_harness.flight import Envelope
from drone_harness.planner import Planner

PARTS = 8


def reference_client(plans: list[str]):
    """Answers each request with the next reference plan."""
    replies = iter(plans)

    def create(**request):
        message = SimpleNamespace(content=next(replies))
        return SimpleNamespace(model="reference", usage=None, choices=[SimpleNamespace(message=message)])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def references() -> list[tuple]:
    """Each scenario with one of its reference plans; some have more than one."""
    return [(s, plan) for s in load_scenarios() for plan in s.reference_plans]


def fly(part: int) -> list[dict]:
    scenarios, plans = zip(*references()[part::PARTS])
    planner = Planner(reference_client(plans), model="reference")
    with tempfile.TemporaryDirectory() as folder:
        runner = BaselineRunner(planner, list(scenarios), repetitions=1, plan="context", runtime_dir=Path(folder),
                                envelope=Envelope(max_height_m=3.0))
        runner.run()
        return read_lines(runner.folder / "results.jsonl")


if __name__ == "__main__":
    with ProcessPoolExecutor(PARTS) as pool:
        records = [record for part in pool.map(fly, range(PARTS)) for record in part]
    failed = [r for r in records if not r["strict_passed"]]
    for r in failed:
        checks = {name: check for name, check in r["checks"].items() if not check["ok"]}
        print(f"FAIL {r['scenario']}: {r['plan']} ({r['run_result']}, {r['path_distance_m']} m off the path, {checks})")
    print(f"{len(records) - len(failed)}/{len(records)} reference plans pass; "
          f"furthest from its path: {max(r['path_distance_m'] for r in records)} m")
    raise SystemExit(bool(failed) or len(records) != len(references()))
