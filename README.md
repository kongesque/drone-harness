# Drone Harness

LLM-agent drone control for the DJI RoboMaster TT. Two parts:

- **[server/](server/README.md)**: the Python flight server. It plans flights from natural language, checks them against a flight area, and flies the TT (or a built-in simulator) step by step. It has its own flight console at http://127.0.0.1:8766.
- **[web/](web/README.md)**: the React UI. It drives the flight server live when one is running, and replays recorded event fixtures otherwise.

To try the server, run `server/scripts/start-sim.command`; see the [server README](server/README.md).

## Fly the simulator from the web UI

Start the flight server with the simulator, without its own console opening:

```bash
cd server
./scripts/start-sim.command --no-browser
```

Then, in a second terminal, start the web UI (below) and open **http://127.0.0.1:5173**. The Vite dev server proxies `/api` to the flight server on port 8766, so the UI finds it and goes live: the top bar says **SIM** and **LIVE**. Type an instruction (needs `DEEPSEEK_API_KEY` in `server/.env`), send a plan such as `/dsl tk(1);sq(1);ld;`, or pick a quick flight. `/hover`, `/resume`, `/land`, `/kill`, and Esc go to the server.

To point the UI at a server on another port, set `FLIGHT_SERVER_URL=http://127.0.0.1:8777` before `pnpm dev`. Add `?replay` to the address to stay on recorded runs with a server running.

## Start the web UI

Requirements: **Node.js 24** (pinned in `web/app/.node-version`) and **pnpm 10.28.2**.

From this project's root folder:

```bash
cd web/app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open **http://127.0.0.1:5173**. Vite reloads the app when you edit source files. Stop the server with **Ctrl+C**.

Without a flight server the UI replays recorded runs and needs no environment variables, API keys, or backend. Dependencies must be installed once before running offline. If port 5173 is already in use, stop the existing process or change `--port` and open the corresponding URL.

## Folder layout

```text
AGENTS.md               Guide for coding agents (CLAUDE.md imports it)
docs/
  proposal.md           Project proposal
  design-decisions.md   Architecture and UI decisions
  event-contract.md     Shared event and command contract
  hardware-context.md   RoboMaster TT capabilities and limits
  papers/               Reference papers (Talk-to-Fly)
  references/
    robomaster-tt-toolkit/ DJI RoboMaster TT toolkit reference code and docs
  ui-reference/         Original UI reference notes and manifest
server/                 Python flight server (src/drone_harness), tests, launch scripts
web/
  app/                  React + TypeScript + Vite application
    src/                UI, event handling, stores, and tests
    public/             Static assets
    scripts/            Fixture generator
  fixtures/             Shared JSONL replay scenarios
```

The reference notes describe an original screenshot pack; its JPEGs and gallery are not included in this checkout.

## Hardware reference

The [RoboMaster TT Toolkit](https://github.com/kongesque/robomaster-tt-toolkit) is kept as a trimmed [local reference](docs/references/robomaster-tt-toolkit/README.md), from commit `623bdc1`. It includes the core toolkit, numbered examples, requirements, and hardware docs. Setup scripts, nested Git metadata, and older standalone samples are omitted. See the upstream repository for environment setup instructions.

## Web development commands

Run from `web/app/`:

```bash
pnpm dev          # Start Vite with its default port selection
pnpm build        # Type-check and build into dist/
pnpm preview      # Serve the production build locally after pnpm build
pnpm typecheck    # Check TypeScript
pnpm lint         # Run Oxlint
pnpm test         # Run Vitest once
pnpm fixtures     # Regenerate ../fixtures/*.jsonl
```

See the [app README](web/app/README.md) for code structure, the [event contract](docs/event-contract.md) for event shapes, and the [design decisions](docs/design-decisions.md) for architecture and UI behavior.
