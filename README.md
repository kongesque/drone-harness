# Drone Harness

English | [繁體中文](README.zh-TW.md)

A natural-language flight harness for the DJI RoboMaster TT and its simulator.

## Harness architecture

`FlightSession` coordinates one active run at a time, owns the conversation
history, and decides when a plan can fly. DeepSeek proposes the plan. The
server validates it and controls the aircraft. [Session code](server/src/drone_harness/mission.py)

```mermaid
flowchart TD
    UI[React UI] <-->|Commands and events| Bridge[HTTP API and event bridge]
    Bridge <--> Session[FlightSession]
    Session <-->|Draft, review, clarify| Planner[DeepSeek planner]
    Session <-->|Compile and dry-run| DSL[Flight DSL and envelope]
    Session <-->|Approved steps and results| Executor[Flight executor]
    Executor <-->|SDK commands and telemetry| Driver[Tello driver]
    Driver --- Sim[Simulator]
    Driver --- TT[RoboMaster TT]
```

1. **Draft.** The planner gets the instruction, the current aircraft state, the
   mission history, and the allowed flight skills. It returns a plan in the
   flight domain-specific language (DSL) or asks a clarification question. The
   session waits for the operator's answer. [Planner](server/src/drone_harness/planner/llm.py)
2. **Validate.** The compiler expands composite skills and repeats into
   individual steps. The envelope check dry-runs those steps from the current
   pose. The session can send a rejection reason back to the planner for
   another draft. The optional LLM review can propose a revision or ask a
   question. Revisions, presets, and hand-written DSL all go through the same
   checks. [Compiler and envelope](server/src/drone_harness/flight/dsl.py)
3. **Approve and fly.** The session checks the final plan and applies the
   approval policy. The server requires approval for real flights by default.
   The executor runs the checked steps in order through the same driver
   interface for simulated and physical flights. [Executor](server/src/drone_harness/flight/executor.py)
4. **Verify and respond.** The executor uses fresh telemetry to check height and
   heading and can try one rule-based correction. Horizontal position is
   dead-reckoned from commanded moves. A failed step ends the run, and Hold or
   Land can interrupt the wait for a model reply or cancel execution. The session
   records what ran and the outcome as context for the next instruction.
   [Driver](server/src/drone_harness/drone/driver.py)

The browser posts commands and renders the server's event stream. The bridge
publishes planning, task, and telemetry events. SQLite stores the event log for
replay and the conversation history for follow-up instructions.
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

## Benchmark

Runs 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) scenarios
(simple, compound, complex) in the simulator and grades each flight. Needs `DEEPSEEK_API_KEY`.

It runs as a benchmark server, in place of the normal one (stop that first: both use port 8766).

**From the web UI**

```bash
cd server
.venv/bin/python -m drone_harness --baseline
```

**Benchmark** appears in the web UI's sidebar. Pick a model, thinking level and size (Quick
check: 3 episodes, or Full: 75 scenarios × 5), press **Start**, and watch the flight in 3D, the
score by category, and why each episode failed. Delete old runs from their page.

**From the terminal**

```bash
cd server
.venv/bin/python -m drone_harness --baseline --start                            # full: 75 scenarios × 5
.venv/bin/python -m drone_harness --baseline --start --limit 3 --repetitions 1  # quick check
DRONE_HARNESS_MODEL=deepseek-v4-pro .venv/bin/python -m drone_harness --baseline --start  # another model
DRONE_HARNESS_THINKING=1 .venv/bin/python -m drone_harness --baseline --start             # with thinking
```

The terminal prints the score when the run ends; Ctrl+C stops it. The run also shows on the
Benchmark page if the web UI is open.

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
