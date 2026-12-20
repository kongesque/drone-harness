# Drone Harness

English | [繁體中文](README.zh-TW.md)

Fly a DJI RoboMaster TT by typing plain English. Ask it to *"take off and fly a
1 metre square"* and the agent drafts a flight plan. The Python server checks
the plan against a configured flight area, executes it step by step, and reports
the results to the React UI. Start with the built-in simulator to try the same
flight loop without hardware.

**Status:** works in the simulator. First flown on a real TT on 2026-12-20: takeoff,
hover, turns, climbs, forward and back moves, the Esc hold and natural-language plans.

## Run it

Needs [uv](https://docs.astral.sh/uv/), Node 24, pnpm 10.28.2 and zsh (macOS/Linux, or WSL on Windows).

### Start the flight server

From the project root, start the simulator. The launcher creates a Python 3.12
environment on the first run. The flight API listens at `127.0.0.1:8766`.

```bash
cd server && ./scripts/start-sim.command
```

### Start the web UI

Run this from the project root in a second terminal.

```bash
cd web/app && pnpm install --frozen-lockfile && pnpm dev
```

Open <http://localhost:5173> and choose the **Simulator**. Type
`/dsl tk(1);sq(1);ld;` to take off, fly a square, and land. Direct DSL and the
built-in presets work without an API key.

For plain-English commands, copy `server/.env.example` to `server/.env`, set
`DEEPSEEK_API_KEY`, and restart the flight server.

## Agent harness architecture

```mermaid
flowchart LR
    UI[React UI] <-->|Commands and event stream via Vite| API[Local flight API]
    API <--> Bridge[Contract bridge]
    Bridge <-->|Mission commands and events| Session[FlightSession]
    Bridge -->|Mission log and history| SQLite[(SQLite)]
    Session <-->|Draft and review DSL| Planner[DeepSeek planner]
    Session -->|Checked steps| Executor[Flight executor]
    Executor <-->|SDK commands and telemetry| Driver[Tello driver]
    Driver --> Sim[SimTello]
    Driver --> TT[DJI RoboMaster TT]
```

1. **Plan.** [`FlightSession`](server/src/drone_harness/mission.py) owns the run
   and conversation history. The [planner](server/src/drone_harness/planner/llm.py)
   gets the instruction, current aircraft state, recent history, and allowed
   flight skills. It returns a plan in the flight domain-specific language
   (DSL) or a clarification question. Presets and `/dsl` supply a plan directly.
2. **Check and review.** The [DSL compiler](server/src/drone_harness/flight/dsl.py)
   expands composite skills and repeats into steps, then the flight-area check
   dry-runs them from the current pose against limits such as altitude and
   distance from takeoff. A failed model draft can be retried with the reason.
   The optional review pass can ask a question or propose a revision, which
   has to pass the same checks. Direct DSL and presets go through the same
   preflight check.
3. **Approve and execute.** Real flights wait for operator approval by default.
   The [executor](server/src/drone_harness/flight/executor.py) runs each approved
   step through the same [Tello driver](server/src/drone_harness/drone/driver.py)
   in both modes. Height and heading use telemetry and can get one rule-based
   correction when a step misses its target. The driver estimates horizontal
   position from commanded moves. The executor stops at the first failed step,
   and the operator can interrupt a run with Hold or Land.

The UI sends commands to `POST /api/ui/command` and follows
`GET /api/ui/stream` through Vite's `/api` proxy. The
[bridge](server/src/drone_harness/api/bridge.py) translates session activity into
the [event contract](docs/event-contract.md), including plan, task, telemetry, and
simulator ground-truth events for the 3D view. The React UI applies live events
and saved mission replays through the same [reducer](web/app/src/events/reducer.ts).
The server saves the event log and planner history in `server/runtime/chats.sqlite3`
so a mission can be replayed or resumed.

## Test

After setup, run the two suites from the project root.

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## Benchmark

The [benchmark runner](server/src/drone_harness/eval/runner.py) evaluates the
flight pipeline on 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly)
scenarios (simple, compound, complex). Each episode starts with a fresh simulator
and flight session. Grading uses simulator ground truth to check scenario
requirements, and the strict score also checks the flown path against reference
plans. Needs `DEEPSEEK_API_KEY`.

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
- [web/fixtures/README.md](web/fixtures/README.md): shared event logs for replay tests
- [docs/simulator.md](docs/simulator.md): simulator motion and assumptions
- [docs/proposal.md](docs/proposal.md): what the project is trying to prove
