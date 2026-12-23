# Agent guide: Drone Harness

LLM-agent drone control for the DJI RoboMaster TT: a Python flight server and a
React web UI. Read [README.md](README.md) first.

## Layout

| Path | What it is | Guide |
|---|---|---|
| `server/` | Python flight server: TT driver and simulator, flight DSL, LLM planner, HTTP API for the React UI | [server/README.md](server/README.md) |
| `web/` | React + TypeScript UI (`app/`) and shared JSONL replay fixtures (`fixtures/`) | [web/AGENTS.md](web/AGENTS.md) |
| `docs/` | Proposal, design decisions, event contract, hardware context, papers, UI reference notes, TT toolkit reference | |
| `docs/references/robomaster-tt-toolkit/` | Trimmed third-party TT toolkit, for reference only. Do not edit or import it | |

The React app drives the server live through `server/src/drone_harness/api/bridge.py`,
which translates the flight session's events into [docs/event-contract.md](docs/event-contract.md)
and serves them at `/api/ui/*` (Vite proxies `/api` in development). Field shapes live in
`web/app/src/events/types.ts`; change the contract there, in the bridge, and in the doc together.

## Server (`server/`)

- Standard src layout: code in `src/drone_harness/`, tests in `tests/`, launchers in `scripts/`.
- Packages: `drone/` (TT driver, simulator), `flight/` (DSL, flight-area check,
  executor), `planner/` (LLM planning, prompts), `mission.py` (plan →
  check → approve → fly loop and events), `api/` (HTTP server and React event bridge),
  `cli.py` (entry point), `eval/` (the evaluation, run from the terminal:
  `python -m drone_harness.eval models|feedback|regrade`; results in `server/runtime/`,
  tables in `summary.md`; see [docs/evaluation.md](docs/evaluation.md)).
- Setup and tests, from `server/`:

  ```bash
  uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"
  .venv/bin/python -m pytest
  ```

- Tests use the simulator and a stub LLM: no network and no drone. Keep it that way.
- Never fly the real drone (`--drone`, or `drone.switch` to `real`) unless the user asks. Safety limits live in
  `flight/dsl.py` (`Envelope`) and are enforced before flight; do not weaken them silently.
  Settings, Safety (mission pads: Settings, General) changes them within the ranges in `flight/limits.py`, saved in
  `server/runtime/limits.json`.
- Secrets live in `server/.env` (ignored). Never print or commit the API key.
- `server/src/drone_harness/api/static/lib/` (Three.js) and `static/models/` (Tello model)
  are vendored third-party files; keep them unchanged.

## Web (`web/`)

See [web/AGENTS.md](web/AGENTS.md). Use Node 24 and pnpm 10.28.2 from `web/app/`.

## UI reference notes (`docs/ui-reference/`)

These notes describe an original Grok Bot web UI screenshot pack (36 states at
1440 × 900). The JPEGs and gallery are not in this checkout.

1. Start with `docs/ui-reference/README.md`, then `STATE-MAP.md` to choose a screen group.
2. `DESIGN-NOTES.md` has layout and component guidance; `manifest.json` has state IDs,
   image paths, dimensions, entry actions, and offline limitations.
3. Compare visuals at a 1440 × 900 viewport.
4. The pack uses dummy data. Loading indicators and unavailable-setting messages are not
   evidence of intended behavior; do not infer backend behavior or unseen screens from them.

## Conventions

- Commit messages: plain imperative summary and body. Do not add Co-Authored-By or other
  AI attribution lines.
