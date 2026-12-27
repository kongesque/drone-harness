# Drone Harness (web UI)

The browser UI for the LLM-agent UAV control demo. It is a **view plus safety control**: it renders an event stream, sends the typed instruction, and carries the Hold / Land / Kill controls. It holds no mission state and no safety authority.

Status: **live with the flight server**. The UI includes mission threads, telemetry, settings, and safety controls. A pre-flight checklist is built but switched off (`PREFLIGHT_REQUIRED` in `src/lib/preflight.ts`). On start it looks for the flight server (`../../server/`) through the Vite proxy. If one answers, it follows the server's event stream and sends requests there; otherwise it stays on New mission, says the server is not running, and declines requests with that reason. Recorded runs (`../fixtures/`) are test data only and are not part of the app.

The address bar follows the open mission, like a chat app: `/` is New mission and `/c/<id>` is a saved mission (`src/lib/routes.ts`, `src/store/navigation.ts`, no router library). Choosing a mission or New mission changes the address, Back and Forward move between them, a new live mission takes its address once the server opens its chat, and loading `/c/<id>` opens that mission (an unknown id goes home and says so in the sidebar). While a mission loads, the chat area shows a centered loading circle.

The server saves each mission (see the server README). With one running, the sidebar's Recent lists the saved missions: the one still flying opens live, earlier ones open finished, and each has a ⋯ menu to rename or delete it (double-click or F2 renames too); Settings, General, deletes them all. Settings, Drone, switches between the drone and the simulator and shows the telemetry of the one that answers. Settings, Safety, changes the flight limits. Settings, General, turns mission pads on and sets the gap between them, and shows or hides the live camera.

## Stack

React 19, TypeScript, Vite, Tailwind v4, shadcn/ui (Radix) with lucide icons, Zustand, Vitest, Oxlint, pnpm. System fonts only and no runtime network fetches, so the UI works offline.

## Start the dev server

From the project root:

```bash
cd web/app
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173>. Stop the server with **Ctrl+C**. Use Node 24 (pinned in `.node-version`) and pnpm 10.28.2. Start the flight server too (see the server README); without it the UI only says the server is not running.

To go live, start the flight server first (`cd ../../server && ./scripts/start-sim.command`). Vite proxies `/api` to `http://127.0.0.1:8766`; set `FLIGHT_SERVER_URL` to use another address. The proxy presents same-origin requests with the server's own `Origin`, which the server requires; requests from other pages keep theirs and are refused.

## Real drone camera and emergency stop

**New mission** starts on **Drone**, or on the side you chose last. On **Drone**, the flight server switches to the aircraft
with no restart; until the computer joins its Wi-Fi, the line under the composer
says it is not connected, and the page keeps trying. Once connected, **Test
connection** checks the grounded aircraft's SDK replies and telemetry and reports
its battery, and **Preview camera** in the same popover shows live video. Closing
the popover or clicking **Stop preview** pauses the feed. Choose **Simulator** to
fly without the drone.

With **Show live camera** on (Settings, General; off by default), the live session panel
also shows the drone's front camera. Off, the panel starts with the readings and the page
never asks for a frame, so the drone sends no video. The setting is kept in the browser and
applies at once in all its open tabs. It does not affect the simulator's 3D view, its camera or
**Preview camera**. The panel itself always opens when a run starts, except on a narrow screen.

With mission pads on (Settings, General), a **Mission pad** row under Battery gives the
number of the pad in view, None, or — without a reading.

Type `/kill` in the composer and hold Enter for one second to send the
motor-cut command. Use `/land` for a controlled landing.

## Simulator 3D view

The view uses the simulator's actual position and attitude when available; older
saved missions fall back to telemetry. The camera follows the drone in all
three axes. Drag to orbit; double-click to reset or retry after a model/WebGL
failure. Scrolling over the view still scrolls the panel.

When the flight server's simulator has a room (its `vision` extra, see
[the room](../../docs/simulator.md#the-room-and-its-camera)), the drone is shown in it, at its real size, from behind and above. The small
picture is what the drone's camera sees, with a box around a thing it found; a click swaps the two. One button makes the
view larger. Walls and furniture between the view and the drone fade out, and past the walls the room fades to the grid.
Without a room, and for runs saved without one, the view is the empty grid. The room is drawn only when something in it moves.

Motion follows sample timestamps at 1× live time,
with a small interpolation delay. Banking follows acceleration and braking.
See [simulation assumptions](../../docs/simulator.md) for speed and timing limits.
The view snaps on session changes, holds its last known pose while
waiting for samples, and pauses drawing while hidden. A simple drone stays
visible while the detailed model loads or fails. Status remains available to
screen readers. With the real drone the panel shows its camera instead (see above).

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
  commands/       UI-to-backend request channel: live.ts (POST to the flight server); declined without one
  sources/        EventSink interface, fixtures.ts (test logs), player.ts (applies a saved log, with seek),
                  live.ts (the flight server's Server-Sent Events stream), chats.ts (saved missions)
  store/          mission.ts (MissionState in Zustand), player.ts (shows a saved mission's log, finished),
                  live.ts (live or a saved log, and which live runs the thread shows),
                  chats.ts (the saved missions listed in the sidebar)
  components/
    ui/           shadcn components (generated; add with the CLI), segmented.tsx, the two-way switch,
                  and picker.tsx, a menu that shows the current choice
    layout/       top bar, left rail (New mission, recent missions, Settings), right panel shell
    composer/     the message box: starts a run or follows one up, the model menu, and the / drone
                  commands menu
    mission/      the New mission page (instruction box, quick flights, the Drone | Simulator switch and
                  the connection test)
    run/          the Run view: thread, run card, task rows, callouts, status line, report
    state/        live session panel: the simulated drone in 3D (Three.js, loaded on demand) or the real
                  drone's camera, the readings, and the flight recorder charts (SVG)
    safety/       the quiet safety status in the top bar (the controls are slash commands and Esc)
    preflight/    the pre-flight checklist (switched off)
    search/       the search dialog for saved missions
    settings/     the settings dialog: General, Models, Drone, Safety
  hooks/          React hooks: Esc hold, connection, switch and layout behavior
  lib/            shared helpers: labels, slash commands, models, routes, simulator motion
  index.css       design tokens and theme styles and Tailwind setup
```

Fixtures (JSONL event logs, two recorded from the flight server's simulator) live in `../fixtures/`. The event contract is in [`docs/event-contract.md`](../../docs/event-contract.md).

## Data flow

```
saved mission log ─► FixturePlayer ────┐
flight server /api/ui/stream ─► LiveConnection ─► EventSink ─► mission store (reducer) ─► components
requests: components ─► sendCommand ─► live channel (POST /api/ui/command), or declined offline
```

Every event source writes to the same `EventSink`, so components cannot tell a saved log from a live stream. Components subscribe to narrow slices (for example `s => s.mission.runs[id].tasks`). The reducer shares unchanged branches, so telemetry samples re-render only the components that read telemetry.

## Conventions

- Sizes are rem-based, so browser zoom and a larger base font size scale the whole page.
- Color means state only: `ok`, `warn`, `danger`, `safety`. There is no brand accent. Pair every state with an icon or dot and a word.
- Use the `@/` alias for imports from `src/`.
- Add shadcn components with `pnpm dlx shadcn@latest add <component>`.
- Test viewports: 1440×900 (reference baseline) and 1280×720 (projector).
