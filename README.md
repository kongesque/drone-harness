# Drone Harness

A browser UI for an LLM-agent drone control demo. The current app replays local event fixtures, including mission plans, telemetry, corrections, pre-flight checks, and simulated safety controls. A RoboMaster TT backend lives in [talk-to-fly/](talk-to-fly/README.md) with its own web UI; it is not wired to this app yet.

## Start the dev server

Requirements: **Node.js 24** (pinned in `web/app/.node-version`) and **pnpm 10.28.2**.

From this project's root folder:

```bash
cd web/app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open **http://127.0.0.1:5173**. Vite reloads the app when you edit source files. Stop the server with **Ctrl+C**.

No environment variables, API keys, or backend server are needed for the replay demo. Dependencies must be installed once before running offline. If port 5173 is already in use, stop the existing process or change `--port` and open the corresponding URL.

## Folder layout

```text
docs/
  proposal.md           Project proposal
  design-decisions.md   Architecture and UI decisions
  event-contract.md     Shared event and command contract
  ui-reference/         Original UI reference notes and manifest
references/
  robomaster-tt-toolkit/ DJI RoboMaster TT toolkit reference code and docs
talk-to-fly/            Python backend: natural-language flight for the RoboMaster TT,
                        with a simulator and its own web UI (not yet wired to web/app)
web/
  app/                  React + TypeScript + Vite application
    src/                UI, event handling, stores, and tests
    public/             Static assets
    scripts/            Fixture generator
  fixtures/             Shared JSONL replay scenarios
```

The reference notes describe an original screenshot pack; its JPEGs and gallery are not included in this checkout.

## Hardware reference

The [RoboMaster TT Toolkit](https://github.com/kongesque/robomaster-tt-toolkit) is kept as a trimmed [local reference](references/robomaster-tt-toolkit/README.md), from commit `623bdc1`. It includes the core toolkit, numbered examples, requirements, and hardware docs. Setup scripts, nested Git metadata, and older standalone samples are omitted. See the upstream repository for environment setup instructions.

## Development commands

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
