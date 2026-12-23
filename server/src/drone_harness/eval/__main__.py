"""The final evaluation: `python -m drone_harness.eval models` and `python -m drone_harness.eval feedback`.

Both fly in the simulator only, print what they do, and go on where they stopped when run again.
`python -m drone_harness.eval regrade FOLDER` grades a finished run again, without flying.
See docs/evaluation.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys

from drone_harness.cli import ROOT


def main(argv: list[str] | None = None) -> int:
    from drone_harness.eval import blocked, feedback, models

    parser = argparse.ArgumentParser(prog="python -m drone_harness.eval", description=__doc__)
    parser.add_argument("--time-scale", type=float, default=0.1, help="Real seconds per simulated second (default 0.1)")
    commands = parser.add_subparsers(dest="command", required=True)
    m = commands.add_parser("models", help="Compare models on the 75 scenarios, as plain LLMs and with the harness")
    m.add_argument("--models", default=",".join(models.LOCAL_MODELS),
                   help="Comma-separated Ollama names, or deepseek-flash (default: the local models)")
    m.add_argument("--repetitions", type=int, default=models.REPETITIONS)
    m.add_argument("--limit", type=int, help="Only the first N scenarios")
    m.add_argument("--quick", action="store_true", help="Only the quick check, no full run")
    m.add_argument("--out", type=Path, default=ROOT / "runtime" / "models")
    f = commands.add_parser("feedback", help="Compare the strategies on the same simulated faults")
    f.add_argument("--model", help="The model that replans (default: DRONE_HARNESS_MODEL, else deepseek-flash)")
    f.add_argument("--strategies", default="open_loop,rule_based,llm_replan")
    f.add_argument("--tests", help=f"Comma-separated, of {', '.join([*feedback.TESTS, *feedback.PAD_TESTS, *blocked.TESTS])} "
                   "(default: all)")
    f.add_argument("--missions", type=int, help="Only the first N missions of each test")
    f.add_argument("--jobs", type=int, default=6, help="Flights at the same time (default 6)")
    f.add_argument("--out", type=Path, help="Folder for the results; name an unfinished one to go on with it")
    r = commands.add_parser("regrade", help="Grade a finished run again from its stored ground truth")
    r.add_argument("folder", type=Path, metavar="FOLDER", help="The run's folder, with config.json and episodes/")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a Windows console may not be UTF-8
    if args.command == "regrade":
        return _regrade(args.folder)

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    models.keep_awake()
    names = lambda text: [part.strip() for part in text.split(",") if part.strip()]
    try:
        if args.command == "models":
            return models.run_models(names(args.models), args.out, repetitions=args.repetitions, limit=args.limit,
                                     quick_only=args.quick, time_scale=args.time_scale)
        return _feedback(args, names)
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to go on.", flush=True)
        return 130
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1


def _regrade(folder: Path) -> int:
    from drone_harness.eval import regrade

    result = regrade(folder)
    if not result["total"]:
        print(f"No episodes found in {folder}", file=sys.stderr)
        return 1
    print(f"Oracle: {result['passed']}/{result['total']}  Strict (oracle + path): "
          f"{result['strict_passed']}/{result['total']}")
    for name, c in result["by_category"].items():
        print(f"  {name:9} oracle {c['passed']}/{c['total']}  strict {c['strict_passed']}/{c['total']}")
    for row in result["oracle_failures"]:
        print(f"  oracle fail   #{row['index']} {row['scenario']}: {row['plan']} ({row['failed_checks']})")
    for row in result["strict_failures"]:
        print(f"  path mismatch #{row['index']} {row['scenario']}: {row['plan']} "
              f"({row['path_distance_m']} m from the closest reference)")
    print(f"Wrote {folder / 'regrade.csv'} and regrade.json")
    return 0


def _feedback(args, names) -> int:
    from drone_harness.eval import blocked
    from drone_harness.eval.feedback import PAD_TESTS, TESTS, FeedbackExperiment, as_markdown, flights
    from drone_harness.eval.models import _provider
    from drone_harness.mission import STRATEGIES
    from drone_harness.planner import OllamaClient, create_planner, is_local

    strategies = names(args.strategies)
    if unknown := [s for s in strategies if s not in STRATEGIES]:
        raise ValueError(f"Unknown strategy {unknown[0]!r}; choose from {', '.join(STRATEGIES)}")
    planner = create_planner(model=args.model)
    if planner is None:
        raise ValueError("Set DEEPSEEK_API_KEY in server/.env, or name a local model with --model ollama/<name>.")
    planner = planner.with_effort("instant")
    client = OllamaClient() if is_local(planner.model) else None
    tests = names(args.tests) if args.tests else [*TESTS, *PAD_TESTS, *blocked.TESTS]
    faults = [t for t in tests if t not in blocked.TESTS]
    chosen = [*(flights(strategies=strategies, tests=faults, missions=args.missions) if faults else []),
              *blocked.flights(strategies=strategies, tests=[t for t in tests if t in blocked.TESTS],
                               missions=args.missions)]
    folder = args.out or ROOT / "runtime" / "feedback" / datetime.now().strftime("%Y%m%d_%H%M%S")

    def show(record: dict, done: int, total: int):
        if done % 25 == 0 or done == total:
            print(f"  {done}/{total}", flush=True)

    experiment = FeedbackExperiment(planner, chosen, folder=folder, time_scale=args.time_scale, jobs=args.jobs,
                                    provider=_provider(planner.model, client, client.installed() if client else {}),
                                    on_flight=show)
    print(f"{len(chosen)} simulated flights with {planner.model}, {args.jobs} at a time. Results: {folder}\n"
          f"To go on after stopping, add: --out {folder}", flush=True)
    summary = experiment.run()
    print("\n" + as_markdown(summary) + f"\nResults: {folder}", flush=True)
    failed = sum(bool(r["requests_failed"]) for r in experiment.records.values())
    if failed:
        print(f"{failed} flights had a failed model request. Run again with --out {folder} to repeat them.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
