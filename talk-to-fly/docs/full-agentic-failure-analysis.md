# First full-mode failure investigation

Investigated on November 16, 2026. Run: `20261116_032656`.

## Finding

Trial 10, `simple_right_2_land`, failed the independent task objective after
the runtime accepted all three flight steps. The planner produced the expected
plan. The execution monitor's movement tolerance allowed an undershoot that
did not satisfy the task's minimum path requirement.

Task: "Take off to 2 meters, move right 2 meters, then land."

```text
tk(2);mr(2);ld;
```

| Recorded check | Value | Outcome |
| --- | --- | --- |
| Peak altitude | 2.028 m, minimum 1.5 m | Passed |
| Movement horizontal target error | 0.771411 m, runtime tolerance 1.2 m | Accepted |
| Total horizontal path | 1.363616 m, minimum 1.5 m | Failed |
| Final displacement | 1.246332 m, minimum 1.0 m | Passed |
| Landing | Disarmed | Passed |

Only the initial plan was generated. Local recovery and replanning did not
trigger because the step monitor classified the movement as successful.

## Control and evaluation path

The pinned upstream wrapper uses `POSITION_TOLERANCE_M = 0.8`. Its waypoint
controller can stop when the remaining target distance is within that value.
For a requested 2 m movement, that can leave substantial undershoot.

`MissionMonitor._verify_position_step` separately accepts horizontal error up
to `max(1.2, 0.2 * commanded_distance)` meters. The recorded error of 0.771411 m
therefore passed the runtime check. This acceptance is sufficient to explain
why the agent did not request recovery, regardless of which arrival condition
the inner controller used.

The evaluation runner evaluates the independent task oracle after execution
and cleanup. Its objective failure is recorded in the result; it is not fed
back into the episode's replanning loop. Thus a successful step-level result
can coexist with a failed final objective.

At the time of this original run, the movement wrapper, monitor, evaluator, and
objective modules had no local source edits relative to pinned upstream commit
`302e72864f6037e89036f8551ba5049ed78d0118`. Subsequent reliability changes are
maintained separately in `patches/talk-to-fly-reliability.patch`; the original
run's results are preserved.

## Verification and evidence

An offline check called the original `MissionMonitor.evaluate` using the
recorded displacement and called `evaluate_mission_objective` again on the
original telemetry CSV. It reproduced both the accepted movement and failed
path-length objective. No new flight or LLM request was needed.

Local evidence under `runtime/`:

- `baseline-runs/20261116_032656/agent-traces/trial_0010.jsonl`
- `baseline-runs/20261116_032656/episodes/run_001_ep_0010_simple_right_2_land/episode.json`
- The same episode folder's `telemetry.csv` and `dsl.txt`
- `failure-10-reproduction.json`: recomputed monitor and oracle outcomes

## Comparison with the paper

The paper's Table II reports 100% for Full Talk-to-Fly on its 375-task
simulation experiment. Section III identifies GPT 5.4, ArduCopter 4.6.3, the
Holybro X500V2 vehicle configuration, and nominal 4 m/s wind with moderate
gusts. Section II includes a separate LLM plan-review stage and describes
replanning after command or task-objective failure.

That original local experiment used DeepSeek Flash with thinking disabled and the
stock ArduPilot quad configuration. The repository's `--ablation full`
evaluation path enabled state/history, monitored steps, bounded local recovery,
and two recovery replans. It did not call the interactive application's
separate plan-review pass, and its final test oracle is evaluated after flight.
This is an adapted upstream full-mode evaluation rather than a verified
reproduction of every paper setting.

The observed failure provides no evidence that DeepSeek misunderstood the task
or generated a weaker plan. A model change alone would not correct the runtime
accepting an undershoot as a successful movement.

For a separate revised experiment, the execution-side remedy is to tighten
short-movement arrival and verification checks so that local correction or
replanning can trigger before landing. The independent scoring thresholds
should remain fixed.

## Screenshot clarification

For "Take off to 2 meters, climb to 5 meters, then land," the plan
`tk(2);mu(3);ld;` is consistent: `mu(3)` ascends by 3 m relative to the current
altitude. The wrapper computes the ascent target from current measured altitude
plus that delta, subject to its altitude bounds and tolerances.
