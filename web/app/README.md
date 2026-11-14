# Drone Harness (web UI)

The browser UI for the LLM-agent UAV control demo. It is a **view plus safety control**: it renders an event stream, sends the typed instruction, and carries the Hold / Land / Kill controls. It holds no mission state and no safety authority. Design decisions live in [`../docs/design-decisions.md`](../../docs/design-decisions.md).

Status: **interactive replay demo**. The UI includes mission threads, telemetry, pre-flight checks, settings, and simulated safety controls. A live backend is not implemented yet.

## Stack

React 19, TypeScript, Vite, Tailwind v4, shadcn/ui (Radix) with lucide icons, Zustand, Vitest, Oxlint, pnpm. System fonts only and no runtime network fetches, so the UI works offline.

## Start the dev server

From the project root:

```bash
cd web/app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173>. Stop the server with **Ctrl+C**. Use Node 24 (pinned in `.node-version`) and pnpm 10.28.2. No API keys or backend are needed for fixture replay.

## Commands

Run these from `web/app/`:

```bash
pnpm install
pnpm dev          # dev server
pnpm build        # type-check + production build into dist/
pnpm typecheck
pnpm lint
pnpm test
pnpm fixtures     # regenerate ../fixtures/*.jsonl from scripts/make-fixtures.ts
```

Node: use a supported version (`^22.12 || ^24 || >=26`). `.node-version` pins 24.

## Layout

```
src/
  events/         event types, parser, reducer, selectors (no React)
  commands/       UI-to-backend request channel, and the replay stand-in for it
  sources/        EventSink interface, fixtures.ts (load logs), player.ts (replay: play, pause, speed, seek)
                  live socket                                     [planned]
  store/          mission.ts (MissionState in Zustand), player.ts (replay controls and ticker)
  components/
    ui/           shadcn components (generated; add with the CLI)
    dev/          temporary replay bar (a dev harness; also the future "replay a recorded flight" control)
    layout/       top bar, left rail (New mission, recent missions, Settings), right panel shell
    composer/     the message box: starts or steers a run, and the / drone commands menu
    mission/      the New mission page (instruction box and scenarios)
    run/          the Run view: thread, run card, task rows, callouts, status line, report
    state/        live session panel: camera placeholder, metric tiles, flight recorder (SVG)
    safety/       the quiet safety status in the top bar (the controls are slash commands and Esc)
    preflight/    the pre-flight checklist
    compare/                                                      [planned]
  lib/            small helpers (cn)
  index.css       design tokens and theme styles and Tailwind setup
```

Fixtures (JSONL event logs shared with the future backend) live in `../fixtures/`. The event contract is in [`../docs/event-contract.md`](../../docs/event-contract.md).

## Data flow

```
fixtures/*.jsonl ─► FixturePlayer ─► EventSink ─► mission store (reducer) ─► components
(later: live socket ───────────────┘)
```

Every event source writes to the same `EventSink`, so components cannot tell a replay from a live stream. Components subscribe to narrow slices (for example `s => s.mission.runs[id].tasks`). The reducer shares unchanged branches, so telemetry samples re-render only the components that read telemetry.

## Conventions

- Sizes are rem-based, so presentation mode only changes the root font size (`html[data-presentation="true"]`).
- Color means state only: `ok`, `warn`, `danger`, `safety`. There is no brand accent (the `agent` token is neutral on purpose). Pair every state with an icon or dot and a word.
- Use the `@/` alias for imports from `src/`.
- Add shadcn components with `pnpm dlx shadcn@latest add <component>`.
- Test viewports: 1440×900 (reference baseline) and 1280×720 (projector).
