# Drone Harness

English | [繁體中文](README.zh-TW.md)

Fly a DJI RoboMaster TT by typing plain English.

You type *"take off and fly a 1 metre square"*. An LLM writes a short flight plan,
the server checks that it's safe, and the drone flies it step by step, checking
telemetry after each step. A built-in simulator means you don't need the drone.

**Status:** works in the simulator. First flown on a real TT on 2026-12-20: takeoff,
hover, turns, climbs, forward and back moves, the Esc hold and natural-language plans.

## Repo

- `server/`: Python flight server (planner, safety checks, simulator, drone driver, API)
- `web/app/`: React UI
- `docs/`: proposal, event contract, hardware and simulator notes

## Run it

Needs [uv](https://docs.astral.sh/uv/), Node 24, pnpm 10.28.2 and zsh (macOS/Linux, or WSL on Windows).

```bash
# terminal 1: flight server (simulator)
cd server && ./scripts/start-sim.command

# terminal 2: web UI
cd web/app && pnpm install && pnpm dev
```

Open <http://localhost:5173> and type `/dsl tk(1);sq(1);ld;` (take off, fly a square, land).

For plain-English commands, run `cp server/.env.example server/.env`, add your
`DEEPSEEK_API_KEY` to it, and restart the server.

## Test

```bash
cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest
cd web/app && pnpm test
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
