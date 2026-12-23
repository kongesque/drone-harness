"""The final evaluation: `python -m drone_harness.eval models` and `python -m drone_harness.eval feedback`.

Both fly in the simulator only, print what they do, and go on where they stopped when run again.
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
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a Windows console may not be UTF-8

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    models.keep_awake()
    names = lambda text: [part.strip() for part in text.split(",") if part.strip()]
    try:
        if args.command == "models":
            code = models.run_models(names(args.models), args.out, repetitions=args.repetitions, limit=args.limit,
                                     quick_only=args.quick, time_scale=args.time_scale)
            _say_where_to_look(args.out, ROOT / "runtime" / "models", "/evaluation")
            return code
        return _feedback(args, names)
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to go on.", flush=True)
        return 130
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1


def _say_where_to_look(folder: Path, shown: Path, address: str):
    """The Evaluation page reads the usual folders only, so say nothing of results kept elsewhere."""
    if folder.resolve() == shown.resolve() and any(folder.glob("**/summary.json")):
        print("\nTo see the results on a page: start `python -m drone_harness --baseline` and the web UI,\n"
              f"then open {address} there.", flush=True)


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
    _say_where_to_look(folder.resolve().parent, ROOT / "runtime" / "feedback", "/evaluation/feedback")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
