# Drone Harness progress

**2026-12-21 · Working prototype, early hardware validation.** The harness
turns a natural-language request into a checked flight plan, executes it in
the simulator or on the RoboMaster TT, and reports telemetry feedback. The
proposal’s question of how much verification and LLM replanning improve
reliability under matched faults is still open.
[Project proposal](docs/proposal.md)

## Progress against the proposal

| Proposal objective | Where we are |
| --- | --- |
| **1. Natural language to flight** | **Implemented.** DeepSeek drafts a flight DSL plan or asks for clarification. Python compiles and checks the plan before running it through the shared simulator and TT driver. Real flight requires operator approval by default. [Flight session](server/src/drone_harness/mission.py) · [Flight limits](server/README.md#flight-limits) |
| **2. Verify execution with telemetry** | **Implemented for height and heading.** The executor checks fresh readings and reports deviations. Horizontal moves check height and use SDK acknowledgement for command completion. Horizontal distance remains unverified on the TT, and the driver estimates position from commanded motion. [Flight executor](server/src/drone_harness/flight/executor.py) |
| **3. Detect and recover from failures** | **Partially implemented.** The executor can apply one rule-based correction for eligible height or heading errors and stops when a step fails. The LLM can revise a rejected plan before flight. The proposed LLM recovery path for replanning remaining tasks from an execution failure is still pending. [Planning and execution](server/README.md#how-a-request-is-flown) |
| **4. Compare control strategies** | **Benchmark runner implemented.** The simulator runner records ground truth and scores flights against requirements and reference paths across a 75-scenario Talk-to-Fly suite. Each run records its model and thinking level and is started from the terminal. The comparison across LLM models and the matched open-loop, rule-based, and feedback-driven LLM comparison have yet to run. The model comparison also flies one planning try as written, from a plain LLM and with the harness's context, while retaining execution verification. [Scenario suite and grading](server/README.md#scenario-suite-and-grading) |

## Evidence so far

- **Automated tests.** 262 server tests and 263 web tests passed. Server tests
  exercise unsafe-plan rejection, stale telemetry, sensor discrepancies, and
  lost command replies with the simulator and test doubles. These tests check
  implementation behavior under individual failure conditions.
  [Flight tests](server/tests/test_flight.py) · [Server test setup](server/README.md#tests)
- **Simulator benchmark.** Four local DeepSeek Flash quick checks on December 21
  each ran the same three simple takeoff, hover, and landing scenarios from the
  TT suite. All 12 episodes passed the requirements and the strict path check.
  The runs are under `server/runtime/baselines/` with timestamp suffixes `013859`,
  `014333`, `014504`, and `020438`. The available scores cover those three
  scenarios, and the simulator uses estimated aircraft dynamics.
  [Simulator assumptions](docs/simulator.md#calibration-limits)
- **Physical TT.** Flights on December 20–21 demonstrated takeoff, hover,
  landing, turns, altitude changes, forward and backward moves, Hold, and
  natural-language plans. Wi-Fi dropouts are still an open reliability issue.
  Raw telemetry logging is in place, and repeatable physical results remain a
  follow-up to the initial flights. [Hardware flight notes](server/README.md#flying-the-real-drone)

## Proposal checklist

- [x] Demonstrate natural-language planning and verified execution in the simulator.
- [x] Exercise telemetry verification, lost replies, and stop behavior with automated fault tests.
- [x] Demonstrate basic flight and natural-language missions on the physical TT.
- [ ] Run the full 75-scenario simulator benchmark and archive its configuration and scores.
- [ ] Run the same benchmark across LLM models: DeepSeek Flash and DeepSeek Pro, each with thinking off (Instant) and on (High), with the same suite, repetitions, and flight area. Compare pass rate, reference-path rate, per-category scores, provider errors, LLM calls, and run time. Models from other providers need planner support first.
- [ ] Add a simulator-only open-loop comparator and bounded LLM replanning from structured execution feedback.
- [ ] Create labeled, repeatable simulator cases for command delay, command loss, partial completion, and delayed or noisy telemetry.
- [ ] Run all three strategies with matched initial states, safety envelopes, and fault cases.
- [ ] Report task success, verification accuracy, recovery rate, safety violation prevention, completion time, and replanning attempts.
- [ ] Repeat a small set of approved TT missions with timestamped telemetry and document link stability, sensor discrepancies, and which outcomes the TT can verify onboard.

The existing simulator logs capture ground truth, episode duration, and model
calls. Aggregate recovery and verification accuracy still need labeled fault
cases. [Experiment plan](docs/proposal.md#d-experimental-results-or-analysis-a-feasible-approach-supported-by-theory-or-published-journal-research)
