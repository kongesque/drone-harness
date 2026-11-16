# Reliability validation

Validated on November 16, 2026. Focused run:
`runtime/baseline-runs/20261116_131425/`.

## Result

All **30 / 30 flights passed**: six previously failing scenarios repeated five
times. Every trial passed the independent telemetry oracle and landed disarmed.
No local recovery or recovery replanning was needed. Active run time was
2,492.5 seconds (41 min 32.5 s).

| Scenario | Passed | Recorded horizontal path range |
| --- | ---: | ---: |
| Right 2 m, then land | 5 / 5 | 2.080–2.351 m |
| Opposite circle from ground | 5 / 5 | 8.803–9.085 m |
| Opposite circle while airborne | 5 / 5 | 8.849–9.002 m |
| Climb, then opposite hexagon from history | 5 / 5 | 6.919–7.055 m |
| Descend to the previous square's altitude | 5 / 5 | 8.424–9.068 m |
| Climb, square, then reverse square | 5 / 5 | 16.754–18.321 m |

The five right-move target residuals ranged from 0.021 to 0.121 m. Their paths
exceeded the original 1.5 m minimum. Both circle cases exceeded their original
5.8 m minimum. These are results against the frozen oracle, not a separate
claim of exact geometric tracking.

## Changes and controls

The reliability patch now grades issued commands across all plans, including
earlier altitude actions and forbidden attempted skills. It preserves the final
plan and actual execution history separately. Original oracle thresholds and
the original 375-trial result files are unchanged.

Short moves finish with bounded velocity feedback, then wait for position,
altitude, and velocity to settle. Altitude verification checks both undershoot
and overshoot. This avoids accepting an unfinished 2 m move and avoids starting
the next shape while an ascent is still drifting.

The focused run used live DeepSeek Flash requests with thinking disabled,
full-mode state/history, the stock quad, real-time SITL, and the six original
scenario specifications. Separate LLM plan review was disabled for this gate
so that the execution fixes were tested on their own.

An earlier diagnostic attempt, `20261116_130639`, was cancelled after one pass
and one failed circle. It exposed heading changes caused by using near-target
waypoints for settling. That approach was replaced with velocity feedback
before the successful 30-flight run; the diagnostic files remain preserved.

## Integration checks

All 39 Python integration tests passed. They cover grading across replans,
altitude settling and overshoot, cancellation between skills, revised-plan
execution, explicit operator clarification, local HTTP contracts, and rejection
of incomplete or altered regression results. JavaScript syntax checks passed.
Both patches applied to a fresh copy of the pinned upstream source and matched
the working source.

The web reply form was verified with an isolated local fixture that executes
no flight. The worker accepts only an explicit answer matching the pending
question; unanswered questions remain failures. A reply deadline is 45 seconds,
with at most two answered questions per episode.

## Reviewed full run

The 30/30 gate passed its frozen-workload and runtime-source hash checks. The
pipeline stopped the landed focused simulator and launched a new 375-trial run
with `--plan-review`: `runtime/baseline-runs/20261116_135643/`. This adds a
separate DeepSeek review request before each plan and exposes clarification
questions in the web preview. The first live review approved
`tk(2);hv(5);ld;` with confidence 0.95; that flight passed. The browser showed
the review stage, matching test prompt and plan, verified steps, and live 3D
telemetry for the next flight.

The full run is a separate experiment. Its final score is not established by
the focused 30/30 result. Live progress and the new run folder are recorded in
`runtime/validation-pipeline.json`; the full run also receives
`validation-gate.json` with the passing run and source hashes.

Code changes were committed in `e426967` and `b9a250c`. The original completed
benchmark remains documented in `full-agentic-results-2026-11-16.md`.

## Full-run interruption and resume

The native ArduCopter process crashed at 16:07:43 on November 16 (Taipei time).
The macOS crash report records `EXC_BAD_INSTRUCTION` / `SIGILL` in
`AC_AttitudeControl_Multi::update_throttle_rpy_mix()`. The resulting heartbeat
loss interrupted trial 152 during landing and stopped the batch. The cause was
investigated after a second crash; see [the native SITL fix](sitl-crash-fix-2026-11-16.md).

There were 152 complete result records: 148 passes and four failures, including
the disconnect timeout. The progress snapshot still showed 151 records because
connection recovery failed before the counter update; resume reconstructed the
counts from the canonical JSONL.

The same reviewed benchmark was resumed at trial 153 with the runtime source
hashes unchanged. Trial 153 passed. All earlier records, including the timeout,
were retained. Pre-restart logs, progress snapshots, and the native crash report
are preserved under the run's `resume-evidence/`; `resume-events.jsonl` records
the restart. The earlier gate-monitor process had exited, so current progress
comes from the full run's `progress.json` and the web viewer.
