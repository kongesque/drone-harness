# Full-mode benchmark results

Completed and checked on November 16, 2026.
Run directory: `runtime/baseline-runs/20261116_032656/`.

## Recorded result

All 375 trials completed: 75 frozen scenarios repeated five times. The JSONL
contains 375 unique, consecutive trial indices, and the CSV agrees with its
365 passes and 10 failures.

| Category | Passed | Failed | Success rate |
| --- | ---: | ---: | ---: |
| Simple | 124 / 125 | 1 | 99.2% |
| Compound | 125 / 125 | 0 | 100.0% |
| Complex | 116 / 125 | 9 | 92.8% |
| Overall | 365 / 375 | 10 | 97.3% |

Active evaluation time was 14,946.7 seconds (4 h 9 min 7 s), excluding the
checkpoint restart gap. Median time to first token was 1.039 s, median time to
first movement was 2.017 s, and median episode time was 25.117 s.

The configuration was `--ablation full`, DeepSeek Flash with thinking disabled,
runtime state/history enabled, monitored steps, bounded local recovery, and
up to two recovery replans. The benchmark did not invoke the interactive
application's separate plan-review pass. It used the local stock quad setup.

Seven episodes generated recovery replans. The original scorer passed one of
those seven; three more are the grading false failures described below. Eight
step outcomes recorded successful local recovery. All ten failed trials ended
with `terminal_ok: true`; the final live telemetry showed the vehicle disarmed.

## Failure breakdown

| Classification | Count | Trial indices |
| --- | ---: | --- |
| Executed path shorter than the frozen minimum | 4 | 10, 208, 209, 284 |
| Recovery attempts ended in an unanswered clarification request | 3 | 61, 136, 361 |
| Required earlier altitude action omitted by final-plan-only grading | 3 | 75, 294, 300 |

The four short-path results are genuine failures under the frozen requirements:

- Trial 10, right 2 m: path 1.363616 m; minimum 1.5 m.
- Trial 208, opposite circle from ground: path 4.917914 m; minimum 5.8 m.
- Trial 209, opposite circle while airborne: path 5.728305 m; minimum 5.8 m.
- Trial 284, the same airborne circle case: path 5.378832 m; minimum 5.8 m.

Trials 61, 136, and 361 repeat the same airborne reverse-hexagon scenario.
Movement postconditions repeatedly failed on altitude error despite local
correction and replanning. The final planner response requested confirmation
about continuing or landing. The batch evaluator does not answer clarification
questions, so the mission remained unsuccessful.

## Separate grading audit

`eval/runner.py` passes the final plan's `dsl` to
`evaluate_mission_objective`. For replanned missions, a required skill completed
in an earlier plan can therefore disappear from the scorer's skill counts.

This affected three recorded failures:

| Trial | Action actually completed before replanning | Incorrect final-plan check |
| --- | --- | --- |
| 75 | `mu(1);`, climb verified at 4.20 m | Missing `mu` |
| 294 | `md(1.893);`, descent verified at 2.79 m | Missing `md` |
| 300 | `mu(1);`, climb verified at 4.20 m | Missing `mu` |

Each of these trials already passed its other altitude, path, endpoint, and
forbidden-skill checks, and had `execution_success: true` and `terminal_ok: true`.

The audit re-evaluated every failed or replanned episode (11 distinct trials).
It used the recorded executed step commands across all plans, the original
telemetry CSV, and the original frozen oracle. It discarded trace events from
interrupted attempts by starting at the most recent setup event for each trial.
It retained the original execution-success requirement. Exactly the three
trials above changed from failure to pass; the original replanned pass remained
a pass. No threshold was relaxed and no new flight or LLM request was made.

With this execution-history correction, the audit result is **368 / 375
(98.1%)**, comprising 124/125 simple, 125/125 compound, and 119/125 complex.
This is a separate regrading audit, not a new benchmark run. The original CSV,
JSONL, summary, and web progress retain the recorded **365 / 375 (97.3%)**.

The audit does not establish exact geometric completion beyond the existing
oracle's requirements, and it does not make this adapted setup an exact
reproduction of the paper's reported 100% experiment.

## Local result files

- `results.csv`: original per-trial scores.
- `results.jsonl`: original task, plans, metrics, and objective outcomes.
- `summary.json`: completed-run status and recorded totals.
- `post-run-audit.json`: the separate execution-history grading audit.
- `agent-traces/` and `episodes/`: execution events and telemetry evidence.

The local web preview remains available at `http://127.0.0.1:8766/`.
