# Drone Harness

English | [繁體中文](README.zh-TW.md)

A natural-language flight harness for the DJI RoboMaster TT and its simulator.

## Harness architecture

`FlightSession` owns one active run and its conversation history. It runs a
planning loop to produce a checked plan, then hands that plan to the executor's
step loop. A new operator request starts the next run.
[Session code](server/src/drone_harness/mission.py)

### Planning loop

```mermaid
flowchart TD
    Request([Operator request]) -->|Natural language| Budget{Planning attempt remaining?}
    Request -->|Preset or direct DSL| Gate[Check final plan and apply approval policy]
    Budget -->|Yes| Draft[Ask DeepSeek for a draft]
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

On each attempt, the planner gets the allowed flight skills, a few solved examples, and
the aircraft state and earlier commands, put into words by code. It writes the parts of
the request first, then the plan. The compiler expands the DSL into steps. The
envelope check dry-runs those steps from the current estimated pose. Code then compares
the plan with the words of the request, and asks the planner to look again when, for
example, a landing or a size is missing. Interactive
planning allows four planner calls in total, including calls that lead to a
clarification question. At most two questions are shown to the operator. The
final check and approval policy also apply to presets and direct DSL. Real flights
require approval by default.
[Planning and approval code](server/src/drone_harness/mission.py) ·
[DSL compiler and envelope](server/src/drone_harness/flight/dsl.py)

### Execution loop

```mermaid
flowchart TD
    Start([Approved plan]) --> Ready{Pre-step checks}
    Ready -->|Clear| Step[Run next step through TelloDriver]
    Ready -->|Cancellation or low-battery landing| Report([Report run outcome])
    Step --> Check[Evaluate SDK response and applicable telemetry]
    Check -->|Correctable height or heading error| Correct[Apply one correction and read telemetry again]
    Check -->|Correction unnecessary or unavailable| Result{Step result}
    Correct --> Result
    Result -->|Accepted and more steps remain| Ready
    Result -->|Last step finished or cancellation| Report
    Result -->|Step failed| Replan{LLM replanning on and a try left}
    Replan -->|Yes: expected and observed state go to the LLM| Recovery[Recovery plan: check, compare, approval]
    Replan -->|No| Report
    Recovery -->|Accepted| Ready
    Recovery -->|None| Report
```

When a step fails, the drone hovers and the planner is told what was expected, what the
sensors observed, what is still to fly of the step, and which steps are left. Its recovery
plan passes the same envelope check as any plan. Code also compares it on paper with the
rest of the original plan, and sends it back once if it ends somewhere else. A run gets at
most two recoveries, then stops and reports why. This is on by default in the simulator
(`--strategy llm_replan`). On the real drone it must be asked for, and the operator
approves every recovery plan.

The same driver interface serves the simulator and the physical TT. For a
horizontal move, the executor still verifies height using fresh telemetry. It marks
horizontal distance as unverified and the driver estimates position from commanded
motion. Hold, Land, and Emergency can interrupt execution or a wait for model or
operator input. Hold blocks new runs until released. Land requests a landing,
and Emergency blocks new runs until restart. [Executor](server/src/drone_harness/flight/executor.py) ·
[Tello driver](server/src/drone_harness/drone/driver.py)

### Feedback between runs

The bridge streams planning, step results, and telemetry to the React UI. After
execution, the session adds the accepted steps and the run outcome to its
conversation history. On a follow-up request, the planner receives the latest
12 commands and the current aircraft state. SQLite stores the event log for
replay and the conversation history for resuming a saved mission.
[Event contract](docs/event-contract.md)

**Status:** works in the simulator. First flown on a real TT on 2026-12-20: takeoff,
hover, turns, climbs, forward and back moves, the Esc hold and natural-language plans.

## Run it

Needs [uv](https://docs.astral.sh/uv/), Node 24, pnpm 10.28.2 and zsh (macOS/Linux, or WSL on Windows).

```bash
# terminal 1: flight server (simulator)
cd server && ./scripts/start-sim.command
```

### Start the web UI

```bash
# terminal 2: web UI
cd web/app && pnpm install && pnpm dev
```

Open <http://localhost:5173> and type `/dsl tk(1);sq(1);ld;` (take off, fly a square, land).

For plain-English commands, run `cp server/.env.example server/.env`, add your
`DEEPSEEK_API_KEY` to it, and restart the server.

## Test

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## Evaluation

Runs 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) scenarios
(simple, compound, complex) in the simulator and grades each flight. DeepSeek models need
`DEEPSEEK_API_KEY`; local models need [Ollama](https://ollama.com) running.

It runs as an evaluation server, in place of the normal one (stop that first: both use port 8766).

**From the web UI**

```bash
cd server
.venv/bin/python -m drone_harness --baseline
```

**Evaluation** appears in the web UI's sidebar.

- **Models** shows the simulator in 3D and compares the models, with the harness and with their first
  plan only. Press **New run**, pick a model, plan, thinking level and size (Quick check: 3 flights,
  or Full: 75 scenarios × 5), and press **Start** to watch the flights. Open a run to see its scores
  and why each flight failed, or to delete it.
- **Feedback** shows the experiment with simulated faults.

The full comparison and the feedback experiment are flown from the terminal: see
[docs/evaluation.md](docs/evaluation.md).

**From the terminal**

```bash
cd server
.venv/bin/python -m drone_harness --baseline --start                            # full: 75 scenarios × 5
.venv/bin/python -m drone_harness --baseline --start --limit 3 --repetitions 1  # quick check
DRONE_HARNESS_MODEL=deepseek-v4-pro .venv/bin/python -m drone_harness --baseline --start  # another model
DRONE_HARNESS_THINKING=1 .venv/bin/python -m drone_harness --baseline --start             # with thinking
```

The terminal prints the score when the run ends; Ctrl+C stops it. The run also shows on the
Evaluation page if the web UI is open.

Results are saved in `server/runtime/baselines/<timestamp>/`. More options (`--suite full`,
`--categories`, `--one-shot`, `--regrade`) are in the
[server README](server/README.md#baseline-evaluation).

## Rules

- Use the simulator. Fly the real drone only when you've both agreed to.
- Don't commit `.env` or API keys.
- Work on a branch and open a PR to `main`.

## More

- [server/README.md](server/README.md): flight DSL, safety limits, real drone, API
- [web/app/README.md](web/app/README.md): UI code structure
- [docs/proposal.md](docs/proposal.md): what the project is trying to prove
