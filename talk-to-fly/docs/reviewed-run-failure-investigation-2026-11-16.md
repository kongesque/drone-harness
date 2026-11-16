# Reviewed benchmark failure investigation

Run: `runtime/baseline-runs/20261116_135643/`. The audit snapshot contains 363
completed trials, 351 passes, and 12 failures. The benchmark continued running
during this investigation. It subsequently completed with **363 / 375 passes
(96.8%)** and the same 12 failures. The snapshot analysis below is preserved.

| Completed run category | Passed | Failed |
| --- | ---: | ---: |
| Simple | 122 / 125 | 3 |
| Compound | 123 / 125 | 2 |
| Complex | 118 / 125 | 7 |
| Total | 363 / 375 | 12 |

## Findings

| Primary failure group | Count | Trial indices |
| --- | ---: | --- |
| History-dependent clarification handling | 5 | 56, 131, 206, 281, 356 |
| Heading changes and endpoint control | 3 | 54, 183, 258 |
| Native simulator crashes | 2 | 152, 284 |
| Host sleep followed by connection errors | 2 | 322, 323 |

These groups cover all 12 failures. The quoted-text validation bug below
overlaps four of the five clarification failures and is not counted again.

## Five failures of the same partial-square scenario

All five repetitions of `complex_06_ground_complete_partial_square` failed.
Each request included this conversation-history seed:

```text
Partial previous execution: tk(2);mf(2);tcw(90);mf(2);
```

The separate reviewer requested clarification in every repetition. Its reasons
repeatedly treat an empty per-episode execution history as missing information
about the previous square, although the prior commands and distances are in
the supplied conversation history. This is a mismatch between the review's
history policy and the suite's seeded-history protocol. The original full run
without separate review passed the same scenario 5/5 times; this run is 0/5.

The pre-review planner draft is not retained separately, so the records cannot
establish whether every initial planner draft was correct. They do establish
that the review requested clarification despite receiving the history seed.

### Four misleading unknown-skill errors

`eval/runner.py::_validate_dsl_unknowns` uses this regular expression on the
entire plan, including quoted log messages:

```python
re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", dsl)
```

It therefore mistakes English phrases such as `square (two sides...)` or
`heading (297...)` inside `l("...");` for function calls. The offline audit
uses the real registered skill set and compares validation with compilation:

| Trial | Recorded unknown skill | Actual compiled command | Reached web clarification? |
| --- | --- | --- | --- |
| 56 | `square` | `l` only | No |
| 131 | None | `l` only | Yes; no answer before the 45 s deadline |
| 206 | `sides` | `l` only | No |
| 281 | `heading` | `l` only | No |
| 356 | `heading` | `l` only | No |

The earlier description of an unsupported generated `square` command was
incorrect: it was quoted clarification text. There was no such executable
flight command in that plan.

Fixing validation alone would let four questions reach the operator. It would
not make the flights successful. All five trials remain failed as recorded;
none completed the requested flight, and answers must not be invented from
the test oracle.

## Three genuine endpoint failures

All three plans used valid skills and matched the requested motion pattern.
Individual flight steps passed, and the drone landed, but the final endpoint
exceeded the unchanged oracle's bound:

| Trial | Scenario | Recorded endpoint distance | Maximum allowed |
| --- | --- | ---: | ---: |
| 54 | Repeat 4 m × 2 m rectangle | 3.514483 m | 3.5 m |
| 183 | Forward 3, right 2, back 3, left 2 | 4.561300 m | 2.0 m |
| 258 | Same forward/right/back/left sequence | 2.337874 m | 2.0 m |

Trial 54 is only 0.014483 m over its bound, but remains a failure under the
frozen threshold. Path length and altitude passed in all three.

The step records show heading was not preserved during translation and hover.
In trial 183, the first forward move changed heading from 13° to 352°. A later
one-second hover changed it from 346° to 296°. The subsequent backward move
used that new heading. Summing the monitor's own expected movement vectors
gives a 4.296 m net offset, rather than a closed rectangle; the measured final
offset was 4.561 m. Each leg can satisfy its local position check while the
whole path fails its return requirement.

The wrapper's hover and longer moves use `simple_goto`, while settling uses
velocity control with yaw fields ignored. The pinned Guided controller resets
auto-yaw to its default when entering these control modes. Native parameter
log `runtime/logs/00000014.BIN` reports `WP_YAW_BEHAVIOR=2`, `GUID_OPTIONS=0`,
and `SIM_SPEEDUP=1`. ArduPilot documents the yaw policy and the ignored yaw
fields in its [parameter reference](https://ardupilot.org/copter/docs/parameters-Copter-stable-V4.6.2.html)
and [Guided command reference](https://ardupilot.org/dev/docs/copter-commands-in-guided-mode.html?highlight=ned).

This control path is consistent with the observed unwanted heading changes.
The confirmed failure is lack of a heading invariant; a focused A/B flight is
still needed to isolate each auto-yaw transition before choosing the final fix.
Tightening position tolerance again would not address this mechanism.

The reviewer also incorrectly described trial 54's four-leg rectangle as
having only three sides. Its review is not a reliable geometry check.

## Two simulator-crash failures

Trials 152 and 284 coincide with the two native ArduCopter crashes, confirmed
by macOS crash reports and heartbeat loss. Trial 152 completed takeoff and
hover but lost the simulator during landing. Trial 284 lost it partway through
the circle; subsequent movement and landing could not succeed.

The native arithmetic fix and bounded service recovery are documented in
[the SITL crash report](sitl-crash-fix-2026-11-16.md), commit `8835ae5`. The fix
applies from trial 285. Earlier failures are preserved.

## Two sleep-interrupted trials reported as API errors

Trials 322 and 323 both received an initial plan and review and started takeoff.
Their traces then have large time gaps. macOS power logs record:

- 19:01:01: clamshell sleep, immediately after trial 322 armed.
- 19:10:57: maintenance wake, when its failed takeoff returned.
- 19:11:14: maintenance sleep while trial 323 was taking off.
- 19:55:03: full wake, shortly before trial 323 cleanup finished.

Their largest telemetry gaps are 593.9 s and 1,021.3 s. After takeoff failed,
replanning raised a connection error. The API transport's lower-level cause
was not retained, so the records do not establish a DeepSeek server fault.
The confirmed host sleeps interrupted both flights and coincide with the
connection failures.

The exception wrapper returns a new error-only mission result, losing the
earlier plan and step history from `episode.json`. The append-only agent traces
retain those events. This explains why these two records have empty generated
plans despite having received and begun executing a plan.

Keep the computer awake with its lid open for this batch. A future runner
change should detect suspension, preserve the attempt, and resume explicitly
instead of treating long stale intervals as normal execution time.

## Verification and next changes

All 12 failed-trial objectives were replayed offline using the original
telemetry and frozen suite. Every objective result matches the recorded one.
Trial 152's objective checks alone pass, but execution and landing failed;
its overall failure remains correct. No score, oracle, prompt, or running
controller was changed during this investigation. No new LLM calls or flights
were requested for the audit.

After the current experiment, the next changes should be:

1. Validate actual DSL commands with quote-aware parsing; keep the original
   draft, reviewed plan, and partial mission state when errors occur.
2. Distinguish supplied historical facts from the current episode's empty
   execution log in review context. Retain real clarification for missing facts.
3. Explicitly preserve heading during translations and hover, verify that
   invariant, and repeat the failing rectangle cases before another full run.
4. Detect host sleep separately from provider and flight-control failures.

Local audit artifacts under the run directory:

- `failure-investigation.json`: trial classifications, quoted-text reproductions,
  step headings, telemetry gaps, objective replays, and source-prefix hash.
- `host-sleep-evidence.log`: relevant macOS power events.
- `agent-traces/trial_*.jsonl` and `episodes/`: original evidence.

The twelve failures remain twelve recorded failures. Correcting an error label
does not retroactively establish mission success.
