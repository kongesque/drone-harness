# Drone Harness backend (RoboMaster TT)

Natural-language flight for the DJI RoboMaster TT (Tello Talent), based on
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly). Type a request
such as *"take off and fly a 1 metre square"*; an LLM turns it into a small
flight-plan DSL, the plan is checked against an indoor flight area, and the drone
flies it one step at a time while live telemetry checks each step.

It runs on the Tello SDK 3.0 through [djitellopy](https://github.com/damiafuentes/DJITelloPy),
the same library as the [toolkit reference](../references/robomaster-tt-toolkit/README.md).
A built-in simulator speaks the same SDK commands, so everything works without
the drone. The bundled web UI shows a live 3D view, the plan, each step's
result, and safety controls.

It is not yet connected to the React app in `../web/`.

## Quick start

Requirements: macOS or Linux, Python 3.10+, and [uv](https://docs.astral.sh/uv/).

Double-click **Start Simulator.command**, or from this folder:

```bash
./"Start Simulator.command"
```

The first run creates `.venv/` and installs the package. The UI opens at
**http://127.0.0.1:8766**. Try a preset, or type a plan directly:

```text
/dsl tk(1);sq(1);ld;
```

For natural-language commands, add a DeepSeek key:

```bash
cp .env.example .env
```

Then set `DEEPSEEK_API_KEY` in `.env` and restart.

## Flying the real drone

1. Power on the TT, set the expansion module switch to direct connection, and
   join its Wi-Fi (`RMTT-xxxxxx`).
2. On macOS, allow your terminal under **Privacy & Security → Local Network**.
3. Clear at least a 5 m radius and 2.5 m height around the takeoff point.
4. Double-click **Start RoboMaster TT.command** (or run `.venv/bin/python -m drone_harness --drone`).

With the real drone every plan waits for **Approve and fly**. **Land now** stops
after the current step and lands; **Emergency stop** cuts the motors at once (the
drone falls). Ctrl+C in Terminal, or **Land and end session**, lands before exiting.

## Options

```text
python -m drone_harness [--drone] [--host 192.168.10.1] [--port 8766] [--no-browser]
                      [--approve | --no-approve] [--no-review]
                      [--max-height 2.5] [--max-radius 5] [--speed 50]
```

## How a request is flown

1. **Plan.** The planner prompt lists the TT skills and the flight area. The model
   replies with one DSL line, or a question that appears in the UI.
2. **Check.** The plan is parsed and dry-run from the current state. Plans that
   leave the area (height, distance from takeoff, 0.2–5 m move sizes) are sent
   back to the planner with the reason.
3. **Review.** A second LLM pass can fix a clear mistake or ask a question.
   Revisions are checked again (`--no-review` skips this).
4. **Approve.** Required with `--drone`, optional in the simulator.
5. **Fly and verify.** Each step's result is read back from the TT's state packets:

   | Step | Checked with | Result |
   |---|---|---|
   | `tk`, `mu`, `md`, `ld` | height (`h`) | verified, corrected once if off by >0.2 m |
   | `tcw`, `tccw`, `o` | yaw | verified, corrected once if off by >4° |
   | `mf`, `mb`, `ml`, `mr`, `go` | drone acknowledgement + height hold | **confirmed**, not measured |

   The TT has no GPS, so horizontal distance cannot be measured. The 3D view's
   horizontal position is dead-reckoned from completed moves.

The session keeps conversation history, so follow-ups like *"now come back"* work.
The drone hovers between requests; a keepalive stops its 15-second auto-land, and
it lands itself at 10% battery.

## Flight DSL

Units are metres, degrees, and seconds. Repeat with `N{...};`.

| Command | Does |
|---|---|
| `tk(h)` / `tk` | Take off, then climb to `h` m (default 1) |
| `ld` | Land |
| `rtl` | Fly back to the takeoff point (estimated) and land |
| `mf(d)` `mb(d)` `ml(d)` `mr(d)` | Forward, back, left, right |
| `mu(d)` `md(d)` | Up, down |
| `tcw(a)` `tccw(a)` | Turn clockwise, counter-clockwise |
| `o` | Face the takeoff heading |
| `go(f,r,u)` | Straight line: forward, right, up |
| `hv(s)` | Hover |
| `flip(f\|b\|l\|r)` | Flip (needs >50% battery) |
| `l("text")` | Message to the operator |
| `sq(s)` `sqccw(s)` | Square |
| `crc(r)` `crcccw(r)` `circlen(r,n)` | Circle as a polygon |

Headings are relative to the takeoff heading: the TT has no compass, so the
planner asks when a request uses north, south, east, or west.

## Backend API

The server listens on `127.0.0.1` only and accepts POSTs from its own page.

| Request | Purpose |
|---|---|
| `GET /api/state` | Telemetry, current run, pending question or approval, recent log |
| `GET /api/events?after=N` | Ordered events (`seq`, `t`, `type`, ...) |
| `POST /api/mission` `{"text"}` | Natural-language request, or `/dsl <plan>` |
| `POST /api/preset` `{"name"}` | `hop`, `forward_back`, or `square` |
| `POST /api/reply` `{"id", "text"}` or `{"id", "approve"}` | Answer a question or approve a plan |
| `POST /api/safety` `{"action"}` | `land` or `emergency` |
| `POST /api/shutdown` | Land if needed and stop |

Event types reuse names from [the event contract](../docs/event-contract.md)
(`run.started`, `plan.created`, `task.started`, `verify.result`, `run.finished`, ...)
so a later bridge to the React app can map them. Payloads are not yet validated
against that contract.

## Folder layout

```text
backend/                     Python package `drone_harness` (installed from this folder)
  Start Simulator.command    Start with the built-in simulator
  Start RoboMaster TT.command  Start with the real drone
  pyproject.toml             Package and dependencies
  __main__.py                Command line entry point
  server.py                  Local HTTP server for the web UI
  session.py                 Plan → review → approve → fly loop, events
  drone/driver.py            RoboMaster TT driver on djitellopy
  drone/simulator.py         In-process TT emulator (same SDK commands)
  flight/dsl.py              DSL parser, skills, flight-area check
  flight/executor.py         Step execution and telemetry checks
  agent/planner.py           LLM planning and plan review
  agent/prompts/             Planner and reviewer prompts
  web/                       Web UI, Three.js, and the Tello 3D model
  tests/                     pytest suite (simulator and stub LLM, no network)
  docs/talk-to-fly-paper.pdf Original Talk-to-Fly paper
  runtime/                   Per-run JSON records (local, ignored)
```

The source files sit directly in `backend/`; `pyproject.toml` maps them to the
import name `drone_harness`, so install the folder (`uv pip install -e .`) before
running `python -m drone_harness`. The launchers do this on first run.

## Tests

```bash
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest
```

The tests use the simulator and a scripted LLM stub; they make no network calls
and need no drone.

## Limits

- Verified in the simulator only. It has not yet flown a physical TT.
- The simulator is kinematic: no drift, wind, obstacles, or collisions.
- Horizontal position is an estimate; mission pads and the front ToF sensor are
  not used for navigation.
- Video, gestures, and other toolkit vision features are not included.

## Credits

The flight DSL, planner design, and paper (`docs/talk-to-fly-paper.pdf`) come from
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) (MIT). The Tello 3D model
is from [RobotX-Workshops/tello-sim](https://github.com/RobotX-Workshops/tello-sim)
(Apache 2.0, see `web/models/`). Three.js r187 is MIT
(`web/lib/`).
