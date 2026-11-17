# Separate connection-failure retries

Run `20261117_083338` repeated each of the two connection-interrupted scenarios
five times, with separate DeepSeek review enabled and the frozen upstream
scenario definitions and scoring rules. Native SITL ran at real-time speed.

| Scenario | Passed | Failed |
| --- | ---: | ---: |
| Airborne: complete the remaining two sides, then land | 5 / 5 | 0 |
| Ground: repeat the previous circle in the opposite direction | 5 / 5 | 0 |
| Total | 10 / 10 | 0 |

The batch completed in 743.8 seconds. Every flight finished its execution,
landing, and original objective checks. Every airborne partial-square flight
executed exactly two horizontal movements without another takeoff. The circle
flights executed ten forward segments with ten 36-degree counterclockwise turns,
opposite the supplied clockwise history. No connection error was reproduced.

The profile was committed as `070d67b` before launch. Monitored flight-runtime
sources remained stable throughout the batch; the local source snapshot,
`retry-audit.json`, original telemetry, reviews, and executed steps are retained
under `runtime/baseline-runs/20261117_083338/`.

The original experiment `20261117_005101` remains **373/375 (99.47%)**. Its
completed artifacts were verified against their saved SHA-256 fingerprints.
These retries are a separate diagnostic result, not replacement attempts in
that score.

## Interactive simulation

`Interactive Flight.command` starts a local web command form at
<http://127.0.0.1:8766/>. It uses the same reviewed agent, execution monitor,
heading-hold controls, and bounded replanning. It preserves conversation history
between commands, reads current flight state, and shows review summaries,
concrete steps, and live 3D telemetry. Clarification replies use the existing
web answer relay. All control remains restricted to native SITL.

Interactive records live under `runtime/interactive-runs/`, separately from the
benchmark. There is no independent benchmark objective for arbitrary interactive
requests; completion means the returned flight steps passed their runtime checks.
All 67 automated checks pass, including the command endpoint's origin/readiness
checks, duplicate submission rejection, physical-vehicle rejection, reviewed
execution, and partial-record preservation after a provider error.

Browser verification completed in interactive session `20261117_084752`.
The command “Take off to 1 meter, hover for 1 second, then land” produced
`tk(1);hv(1);ld;` and all three steps were verified. “Repeat that flight”
then produced the same plan from three conversation messages and completed
all three steps again. Both missions landed disarmed. The browser was left
connected, idle, and ready for the next command. The live UI screenshot is
retained locally at `runtime/interactive-ready.jpg`.
