# Reviewed-run fixes

The completed reviewed experiment `20261116_135643` remains **363 / 375
(96.8%)**, with all recorded failures preserved. The revised runtime is a new
experiment and does not alter that result or any frozen oracle.

## Implemented changes

- Command validation masks quoted text and recognizes bare commands. The DSL
  compiler handles escaped quotes and delimiters inside log messages, including
  messages embedded in loops. Quoted log arguments are decoded as text.
- Review prompts separate supplied prior-command facts from actions executed in
  the current episode. An empty current log no longer implies missing history.
  The reviewer is told to preserve a correct plan and avoid unnecessary actions.
- The original planner draft and final reviewed plan are recorded separately.
  If a later provider request fails, prior plans and actual executed steps remain
  available. Transport exception causes are retained with key redaction.
- Translation sends explicit yaw targets and uses position feedback throughout.
  Sideways and backward movements use body-relative translation without turning
  the drone. Hover uses the same position/yaw hold instead of waypoint commands
  that change Guided submodes. Runtime checks reject unwanted heading changes.
- Host sleep/clock gaps stop the batch, retain an interrupted attempt as a
  separate infrastructure failure, and require checkpoint resume. Native-crash
  recovery retains its existing bounded policy. No system sleep settings change.

## Controlled yaw comparison

Both tests used the same native SITL binary, default stock quad parameters,
real-time speed, initial home heading 13°, and this fixed DSL without API calls:

```text
tk(2);hv(1);mf(3);hv(1);mr(2);hv(1);mb(3);hv(1);ml(2);hv(1);ld;
```

The original wrapper was loaded from the preserved source snapshot and its hash
checked against the reviewed benchmark's validation gate. Both flights used a
direct execution monitor so the new heading checks did not interrupt either
side of the comparison. Recorded telemetry was evaluated afterward.

| Observed measure | Original wrapper | Revised heading hold |
| --- | ---: | ---: |
| Maximum heading change during translation or hover | 25° | 1° |
| Final horizontal distance from start | 0.9495 m | 0.1621 m |
| Executed and landed disarmed | Yes | Yes |
| Original position/altitude/path oracle | Pass | Pass |

This one comparison demonstrates heading preservation; it is not a full
benchmark score. Evidence is local under `runtime/yaw-ab-check/`, including
both telemetry CSVs, executed steps, result JSONs, and `comparison.json`.

## Integration and scenario validation

All 58 integration checks pass, including captured clarification text, nested
log delimiters, bare unknown commands, retained partial missions, review prompt
context, MAVLink yaw fields, body-relative direction, and host-pause detection.
The provider and reliability patches apply cleanly to the pinned source and
remain idempotent.

The `reviewed` regression profile selects the three original affected scenarios,
unchanged, and repeats them five times with separate DeepSeek review enabled.
Its 15 flights are a separate validation run. Results will be recorded here after
that run completes; no new full-suite success rate is claimed yet.
