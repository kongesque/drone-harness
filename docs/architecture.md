# Architecture

[README](../README.md)

`FlightSession` owns one active run and its conversation history. It runs a
planning loop to produce a checked plan, then hands that plan to the executor's
step loop. A new operator request starts the next run.
[Session code](../server/src/drone_harness/mission.py)

## Planning loop

```mermaid
flowchart TD
    Request([Operator request]) -->|Natural language| Budget{Planning attempt remaining?}
    Request -->|Preset or direct DSL| Gate[Check final plan and apply approval policy]
    Budget -->|Yes| Draft[Ask the LLM for a draft]
    Budget -->|Exhausted| Stop([End run])
    Draft -->|DSL plan| Check{Compile and dry-run draft}
    Draft -->|Question| Reply[Resolve clarification]
    Draft -->|Model error or cancellation| Stop
    Check -->|Refused, or not what was asked — carry reason forward| Budget
    Reply -->|Answer — update context| Budget
    Reply -->|Skipped, timed out, or unavailable| Stop
    Check -->|Valid| Gate
    Gate -->|Valid and approved when required| Execute([Start executor])
    Gate -->|Invalid or approval withheld| Stop
```

The LLM is DeepSeek by default, or a local model through Ollama. On each attempt, the
planner gets the allowed flight skills, a few solved examples, and the aircraft state and
earlier commands, put into words by code. It writes the parts of the request first, then
the plan. The compiler expands the DSL into steps. The
envelope check dry-runs those steps from the current estimated pose. Code then compares
the plan with the words of the request, and asks the planner to look again when, for
example, a landing or a size is missing. Interactive
planning allows four planner calls in total, including calls that lead to a
clarification question. At most two questions are shown to the operator. The
final check and approval policy also apply to presets and direct DSL. Real flights
require approval by default.
[Planning and approval code](../server/src/drone_harness/mission.py) ·
[DSL compiler and envelope](../server/src/drone_harness/flight/dsl.py)

## Execution loop

```mermaid
flowchart TD
    Start([Approved plan]) --> Ready{Pre-step checks}
    Ready -->|Clear| Step[Run next step through TelloDriver]
    Ready -->|Cancellation or low-battery landing| Report([Report run outcome])
    Step --> Check[Evaluate SDK response and applicable telemetry]
    Check -->|Correctable height, heading or pad-measured error, or a lost command| Correct[Correct or resend it once and read telemetry again]
    Check -->|Correction unnecessary or unavailable| Result{Step result}
    Correct --> Result
    Result -->|Accepted and more steps remain| Ready
    Result -->|Last step finished or cancellation| Report
    Result -->|Step failed| Replan{LLM-planned run, LLM replanning on and a try left}
    Replan -->|Yes: expected and observed state go to the LLM| Recovery[Recovery plan: check, compare, approval]
    Replan -->|No| Report
    Recovery -->|Accepted| Ready
    Recovery -->|None| Report
```

The executor corrects a step once by itself, and sends a turn or climb that never arrived once
more. With `--strategy rule_based` in the simulator it may do each up to three times.

When a step still fails, the drone hovers and the planner is told what was expected, what the
sensors observed, what is still to fly of the step, and which steps are left. Its recovery
plan passes the same envelope check as any plan. Code also compares it on paper with the
rest of the original plan, and sends it back once if it ends somewhere else. A run gets at
most two recoveries, then stops and reports why. This is the default
(`--strategy llm_replan`). On the real drone the operator approves every recovery plan,
unless **Approve replans** is off in Settings, Safety. Presets and direct DSL get no recovery.

The same driver interface serves the simulator and the physical TT. For a
horizontal move, the executor still verifies height using fresh telemetry. It marks
horizontal distance as unverified and the driver estimates position from commanded
motion, unless mission pads are on and measure the move. Hold, Land, and Emergency can
interrupt execution or a wait for model or operator input. Hold blocks new runs until released. Land requests a landing,
and Emergency blocks new runs until restart. [Executor](../server/src/drone_harness/flight/executor.py) ·
[Tello driver](../server/src/drone_harness/drone/driver.py)

## Feedback between runs

The bridge streams planning, step results, and telemetry to the React UI. After
execution, the session adds the accepted steps and the run outcome to its
conversation history. On a follow-up request, the planner receives the latest
12 commands and the current aircraft state. SQLite stores the event log for
replay and the conversation history for resuming a saved mission.
[Event contract](event-contract.md)
