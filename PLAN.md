# Plan: a full automatic feedback mechanism

**Status:** proposed, not started. [Progress](PROGRESS.md) · [Proposal](docs/proposal.md) ·
[Connecting to the TT](docs/connect-drone.md)

## Where it stands

Drone Harness already has automatic feedback while it flies:

- **Every step is verified.** The [executor](server/src/drone_harness/flight/executor.py)
  reads fresh telemetry after each step and compares it with the target (height and
  heading on the TT). Each step ends `verified`, `unverified`, `deviated`, `failed`, or
  `cancelled`, with what was expected and what was observed (`StepResult`).
- **One rule-based correction.** An eligible height or heading error is corrected once
  automatically.
- **Replanning before flight.** A plan the flight-area check rejects goes back to the LLM
  with the reason, for up to 4 attempts.

The loop is still open in three places:

1. **A failure in flight ends the mission.** When a step fails,
   [the flight session](server/src/drone_harness/mission.py) (`_mission`) stops with
   "Stopped at step N: …". The failure never goes back to the planner, so the drone does not
   recover by itself. This is the proposal's main feedback-recovery idea.
2. **Horizontal moves get no feedback.** The TT cannot measure horizontal distance, so
   forward, back, left, and right moves rely on the SDK's `ok` and a height check.
3. **The benefit is unmeasured.** Open-loop, rule-based, and LLM feedback control have not
   been compared under the same faults.

Until these are closed, describe the harness as "closed-loop LLM control with automatic
telemetry verification; LLM replanning from execution feedback is in progress."

## 1. Replan from execution feedback

The core change, in `mission.py`, after `execute(...)` reports a failed step.

- **When to recover:** the step `failed` or `deviated` after its correction, and nothing
  else has stopped the run: not cancelled, not on Hold, no emergency stop, battery above the
  landing level, and the drone still answering. Otherwise stop as today.
- **Feedback to the planner** (structured, not just text): the original request, the steps
  already done, the failed step with `expected` and `observed`, the steps not yet flown, and
  the current state (height, heading, position estimate, battery, flying or landed).
- **Recovery plan:** a new planner call (a `recover` prompt next to the existing planning and
  review prompts in `planner/prompts/`) asks for a DSL plan that finishes the mission from
  where the drone is now, or for `ld;` if finishing is not safe.
- **Same safety path:** the recovery plan is compiled and checked with `check_plan` against
  the flight limits and the current pose, reviewed like any plan, and needs operator
  approval on the real drone. The flight limits are never relaxed for a recovery.
- **Bounded:** at most 2 recovery attempts per run (a setting). After that, hover or land and
  report why. Hold, Land, and `/kill` interrupt recovery like any flight.
- **Visible:** new events (for example `recovery.started` with the feedback and
  `recovery.planned` with the plan) in [the event contract](docs/event-contract.md), the
  bridge, and `web/app/src/events/types.ts`, shown in the run's thread. The planner history
  records what failed and what was tried, so a follow-up request knows.
- **Tests:** simulator plus the stub LLM (`FakeLLM`): a failed step leads to a recovery plan
  that completes; a second failure stops after the limit; a rejected recovery plan, a Hold,
  and low battery each stop without flying it.

## 2. Feedback for horizontal moves

- **Mission pads:** the TT reports x, y, z relative to a detected mission pad
  ([hardware notes](docs/hardware-context.md)). With pads on the floor, a horizontal move can
  be verified against its distance, within the pad's range and accuracy.
  **Built, simulator only (2026-12-21):** Settings, General turns pads on; pads 1–4 lie in a
  square ([server README](server/README.md)); a move with a pad in view at both ends is
  measured and corrected once. The simulator models the pads' range and noise. Flown over
  pad 1 (2026-12-21): detection works at 1 m; the pad yaw is `mpry`'s second value,
  counterclockwise; the pad fields change only 2-3 times a second; and the camera loses
  the pad 0.2-0.3 m off centre at 0.8 m, so only moves that end close over a pad are
  measured. So after the takeoff the drone flies back over the pad's centre, with the TT's
  own pad `go` (`go 0 0 z speed m1`), if it drifted more than 0.1 m: flown once, it brought
  the drone from 0.23 m to 0.09 m off the centre (chat 4a8a55bf0488). A move that misses by
  more than 0.1 m is made up with the pad `go` to where it should have ended (it passes
  within 0.2 m). In chat a6877d9cb018 each move was only 0.06 m off, but the drone slid
  0.27 m off the pad over the flight, so a move is now judged from where the plan had the
  drone, not where it began; and the takeoff's last 0.05-0.2 m of height, under the TT's
  smallest climb, is flown with the pad `go` too. Neither has been flown yet.
- **Alternatives:** the downward vision positioning, or an external camera as an independent
  reference (that one is for evaluation truth, not for control).
- **Simulator:** model the same sensors, with their noise and range, so the controller never
  gets ground truth the real drone would not have. Ground truth stays for grading only.
- Until then, a horizontal move stays `unverified`, and the run says so.

## 3. Repeatable faults

Labeled, seeded simulator faults, so recovery can be tested and measured:

- a lost or delayed command reply;
- partial completion (for example 0.6 m of a 1 m move, or 60° of a 90° turn);
- drift during a hover;
- stale, delayed, or noisy telemetry.

Each fault has a unit test, and the benchmark can attach a fault to a scenario.

## 4. Measure it

- **Strategy setting** for the benchmark: `open_loop` (no verification), `rule_based` (today's
  single correction), and `llm_feedback` (section 1). It is recorded per run like the model
  and thinking level, and chosen on the Benchmark page or with a CLI option.
- **Matched runs:** the same scenarios, faults, seeds, initial states, flight limits, model,
  and thinking level for each strategy.
- **Metrics:** task success, how many faults were detected (verification accuracy), recovery
  rate, safety violations prevented, completion time, replanning attempts, and LLM calls.
- **Across models:** repeat `llm_feedback` with DeepSeek Flash and Pro, thinking off and on
  (see [Progress](PROGRESS.md#proposal-checklist)).
- **Real TT:** a small set of approved missions with timestamped telemetry, to see which
  failures the TT can detect onboard.

## Equipment

Sections 1, 3, and 4 run in the simulator and need **no new equipment**: this computer, the
simulator, and a DeepSeek API key with credit. A full benchmark is 375 episodes per run, each
with several LLM calls, so the four-way model comparison and the three strategies multiply the
API cost; try each setup with a Quick check first.

Section 2 and the real-TT runs need hardware:

| Item | Why | Needed? |
| --- | --- | --- |
| **Mission pads** (the printed TT/Tello EDU pads) | Horizontal position feedback (section 2): the TT reports x, y, z relative to a detected pad. Lay several on the floor, a known distance apart, to cover the flight path. The TT should ship with 4 double-sided pads (8 IDs), so check the box first; otherwise use DJI's 3 × 3 m flight map or print a set at 1:1 on matte paper. | Yes, for section 2 |
| **Internet while on the drone's Wi-Fi** | Recovery replanning calls the LLM *during* a real flight, so the computer must reach DeepSeek while joined to the TT. Use a USB Wi-Fi adapter or Ethernet as a second uplink ([connection guide](docs/connect-drone.md#1-join-the-aircrafts-wi-fi)), or put the TT in router mode so both are on one network. | Yes, for real-TT recovery |
| **Spare batteries and a multi-charger** | About 8 minutes per battery with the expansion kit, and the plan calls for repeated trials of each mission. 3–4 batteries keep a session going. | Strongly recommended |
| **Indoor test space** | A clear area of about 3 × 3 m (the TT suite's flight area is 3 m high and 5 m out), a matte, textured floor and steady lighting (the downward vision positioning and the pads need both), and no people inside it. | Yes |
| **Propeller guards and spare propellers** | Recovery tests fly partial and failed moves on purpose. | Yes |
| **Floor markings and a tape measure** | A simple independent check of where the drone really ended up. | Recommended |
| **A fixed camera** (phone on a tripod, or an overhead webcam) | Video as an independent reference, to measure how accurate the onboard verification is. Evaluation truth only, never fed to the controller. | Optional |
| **Motion capture** (for example OptiTrack, if your lab has it) | Accurate ground truth for the real-TT results. | Optional |

Not needed: GPS (indoors, and the TT has none), extra sensors on the aircraft (about 20 g of
payload), or a different drone.

## Order

1 and 3 together first: the recovery loop needs faults to recover from, and its tests need
both. Then 4, which is what supports calling the harness an automatic feedback mechanism that
improves reliability. 2 depends on hardware (mission pads) and can run alongside.
