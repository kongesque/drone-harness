# Drone Harness progress

**2026-12-25 · Working prototype, simulator evaluation done, hardware tests under way.** The harness
turns a natural-language request into a checked flight plan, executes it in
the simulator or on the RoboMaster TT, and reports telemetry feedback. The
three strategies have been compared under matched faults in the simulator. The
recorded flights on the real drone, LLM recovery included, are still to do.
[Project proposal](docs/proposal.md)

## Progress against the proposal

| Proposal objective | Where we are |
| --- | --- |
| **1. Natural language to flight** | **Implemented.** The LLM (DeepSeek, or a local model through Ollama) drafts a flight DSL plan or asks for clarification. Python compiles and checks the plan before running it through the shared simulator and TT driver. Real flight requires operator approval by default. [Flight session](server/src/drone_harness/mission.py) · [Flight limits](server/README.md#flight-limits) |
| **2. Verify execution with telemetry** | **Implemented for height and heading, and for horizontal moves over mission pads.** The executor checks fresh readings and reports deviations. Horizontal moves check height and use SDK acknowledgement for command completion. Without mission pads, horizontal distance remains unverified on the TT, and the driver estimates position from commanded motion. With pads on and one in view at both ends, a move is measured and corrected once. [Flight executor](server/src/drone_harness/flight/executor.py) |
| **3. Detect and recover from failures** | **Implemented; LLM recovery is not yet tested on the real drone.** The executor corrects a step once by rule, and sends a lost turn or climb once more. When a step still fails, the LLM can replan the remaining tasks, at most twice per run. This is on by default in the simulator. On the real drone it is an option (`--strategy llm_replan`), and each recovery plan needs approval. [Planning and execution](server/README.md#how-a-request-is-flown) |
| **4. Compare control strategies** | **Done in the simulator.** The runner records ground truth and scores flights against requirements and reference paths. Seven models flew the 75-scenario Talk-to-Fly suite in three settings: plain LLM, with the harness's context, and with feedback too. Open-loop, rule-based and LLM replanning flew the same missions with the same faults. Results are below. [Evaluation guide](docs/evaluation.md) · [Scenario suite and grading](server/README.md#scenario-suite-and-grading) |

## Evidence so far

- **Automated tests.** 678 server tests and 266 web tests passed on December 25. Server tests
  exercise unsafe-plan rejection, stale telemetry, sensor discrepancies,
  lost command replies, and recovery, with the simulator and test doubles. These tests check
  implementation behavior under individual failure conditions.
  [Flight tests](server/tests/test_flight.py) · [Server test setup](server/README.md#tests)
- **Model comparison (simulator).** 75 scenarios × 3 for each model and setting, version
  `eval-v2`, thinking off. Flights on the correct path, of 225:

  | Model | Plain LLM | + Context | + Context + Feedback |
  | --- | --- | --- | --- |
  | `deepseek-flash` | 95% | 99% | 99% |
  | `gemma4:e4b-it-qat` | 89% | 95% | 96% |
  | `qwen3.5:9b-q4_K_M` | 70% | 95% | 93% |
  | `granite4.1:8b-q4_K_M` | 85% | 93% | 93% |
  | `qwen3.5:2b-q4_K_M` | 61% | 83% | 83% |
  | `gemma4:e2b-it-qat` | 75% | 83% | 83% |
  | `qwen3.5:0.8b` | 49% | 61% | 63% |

  Most of the gain comes from the context. Feedback changed at most one scenario of 75 per
  model. Source: `server/runtime/models-second-computer/summary.md`.
- **Feedback experiment (simulator, `deepseek-flash`).** Missions completed on the correct path:

  | | `open_loop` | `rule_based` | `llm_replan` |
  | --- | --- | --- | --- |
  | Six tests, five of them with a fault | 120/240 (50%) | 193/240 (80%) | 193/240 (80%) |
  | Blocked path: find a way around | 0/48 | 48/48 | 46/48 |
  | Blocked path: do what the request says | 0/40 | 8/40 (20%) | 38/40 (95%) |

  The LLM did no better than the rules on these tests, and much better where the request
  says what to do. Source: `server/runtime/feedback/eval-v2-deepseek/summary.md`.
- **About these results.** The result files are not in git; they are in the `server/runtime/` of
  the checkout that ran the evaluation. The simulator uses estimated aircraft dynamics.
  [Simulator assumptions](docs/simulator.md#calibration-limits)
- **Physical TT.** Flights on December 20–21 demonstrated takeoff, hover,
  landing, turns, altitude changes, forward and backward moves, Hold, and
  natural-language plans, and sideways moves on December 21. On December 22 a square over
  four mission pads was flown four times: twice with all four sides measured by the pads,
  once with one side measured, and once it stopped at the first side. Wi-Fi dropouts are still
  an open reliability issue. The 30 recorded flights of the
  [real-drone test guide](docs/real-drone-tests.md) are still to do, and LLM recovery has not
  flown on the real drone. [Hardware flight notes](server/README.md#flying-the-real-drone)

## Proposal checklist

- [x] Demonstrate natural-language planning and verified execution in the simulator.
- [x] Exercise telemetry verification, lost replies, and stop behavior with automated fault tests.
- [x] Demonstrate basic flight and natural-language missions on the physical TT.
- [x] Run the full 75-scenario simulator benchmark and save its configuration and scores.
- [x] Run the same benchmark across LLM models: DeepSeek Flash and six local models, with thinking off.
- [ ] Run it with DeepSeek Pro, and with thinking on (High).
- [x] Add a simulator-only open-loop comparator and bounded LLM replanning from structured execution feedback.
- [x] Create labeled, repeatable simulator cases for command loss, lost replies, partial completion, and noisy telemetry.
- [ ] Create such cases for command delay and delayed telemetry.
- [x] Run all three strategies with matched initial states, safety envelopes, and fault cases.
- [ ] Report task success, verification accuracy, recovery rate, safety violation prevention, completion time, and replanning attempts.
- [ ] Repeat a small set of approved TT missions with timestamped telemetry and document link stability, sensor discrepancies, and which outcomes the TT can verify onboard.

The feedback `summary.md` already counts task success, faults noticed, false alarms,
replanned flights and flight time per strategy. [Experiment plan](docs/proposal.md#d-experimental-results-or-analysis-a-feasible-approach-supported-by-theory-or-published-journal-research)
