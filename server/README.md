# Drone Harness flight server

Natural-language flight for the DJI RoboMaster TT (Tello Talent), based on
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly). Type a request
such as *"take off and fly a 1 metre square"*; an LLM turns it into a small
flight-plan DSL, the plan is checked against an indoor flight area, and the drone
flies it one step at a time while live telemetry checks each step.

It runs on the Tello SDK 3.0 through [djitellopy](https://github.com/damiafuentes/DJITelloPy),
the same library as the [toolkit reference](../docs/references/robomaster-tt-toolkit/README.md).
A built-in simulator speaks the same SDK commands, so everything works without
the drone. The React web UI shows a live 3D view, the plan, each step's
result, and safety controls.

The React app in `../web/` drives the same server live through the [event contract](../docs/event-contract.md); see [For the React UI](#for-the-react-ui).

## Quick start

Requirements: macOS or Linux, Python 3.10+, and [uv](https://docs.astral.sh/uv/).

Double-click **scripts/start-sim.command** in Finder, or from this folder:

```bash
./scripts/start-sim.command
```

The first run creates `.venv/` and installs the package. The HTTP API listens at
**http://127.0.0.1:8766**; it does not serve a web page or open a browser.
Start the [React UI](../README.md#start-the-web-ui) separately and open
**http://127.0.0.1:5173**. Try a quick flight, or type a plan directly:

```text
/dsl tk(1);sq(1);ld;
```

For natural-language commands, open **Settings → Models** in the web app.
Choose DeepSeek, OpenAI, or an OpenAI-compatible provider. Enter an API key and
edit the model ID or base URL if needed. The DeepSeek Model menu offers V4.1
Flash and V4 Pro. For a compatible endpoint, enter its model ID and base URL.
A compatible endpoint on loopback can run without a key.
Remote URLs require HTTPS.

**Test connection** sends a short request to the selected model. **Save**
applies the settings to new missions immediately. A mission in progress keeps
the model and mode it started with.

The message box sets the model and response mode for each request without
rewriting saved settings. When the active provider offers multiple models (such
as DeepSeek V4.1 Flash and V4 Pro), you can switch between them directly from
the composer alongside the configured model. **Instant** is the default effort.
Move the slider to **Low**, **High**, or **Max** to give DeepSeek or a supported
OpenAI GPT-5.4 model time to reason before drafting and reviewing a plan. Both
choices apply from the next request, with no restart or new save. A run keeps
the model and mode it was sent with, including while it waits for an answer to
its question.
The flight server processes only the final reply and checks the plan against
the flight envelope before execution. An incomplete planning reply ends the run
before it sends flight commands. OpenAI-compatible endpoints control their own reasoning mode.

Credentials are stored by the backend in the system keychain when available.
For a virtual environment created before Models settings was added, run
`uv pip install --python .venv/bin/python -e .` from `server/` to install keychain support.
Hosts without a usable keychain save an unencrypted, owner-only file at
`$XDG_CONFIG_HOME/drone-harness/provider.json` (or
`~/.config/drone-harness/provider.json`). Leave the key field blank to reuse
the key for the same provider and base URL.

An existing DeepSeek `.env` remains a fallback until a connection is saved.
Save it from the Models page to move the active configuration into the app.
An existing `DRONE_HARNESS_THINKING=1` setting, or a saved Thinking mode,
remains the default for API callers that do not send a mode.

## Flying the real drone

1. Power on the TT and join its Wi-Fi (`TELLO-xxxxxx` or `RMTT-xxxxxx`).
   If the expansion module is attached, set its switch to direct connection.
2. On macOS, allow your terminal under **Privacy & Security → Local Network**.
3. Clear at least a 5 m radius and 2.5 m height around the takeoff point.
4. Run `./scripts/start-drone.command` (or `.venv/bin/python -m drone_harness --drone`).

By default, a real-drone plan waits for **Approve and fly**. Type `/land` to
interrupt the current move and land. Type `/kill` and hold Enter
for one second to send the SDK motor-cut command. The aircraft falls if it is
airborne. Restart the backend before starting another mission after an emergency
stop. Ctrl+C in Terminal lands before exiting.

Open the right-side live session panel to see the real camera, including
while the drone is grounded. The backend receives the camera stream on UDP
`11111`. See the [direct connection plan](../PLAN.md) for a grounded check.

## Options

```text
python -m drone_harness [--drone] [--host 192.168.10.1] [--port 8766]
                      [--approve | --no-approve] [--no-review]
                      [--max-height 2.5] [--max-radius 5] [--speed 50]
```

## How a request is flown

1. **Plan.** The planner prompt lists the TT skills and the flight area. The model
   replies with one DSL line, or a question (with a few suggested answers) that the UI
   shows over the message box. The run waits two minutes for the answer; nothing flies
   until it has one, and Skip ends the run.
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
The drone hovers between requests; a zero-stick `rc 0 0 0 0` every 5 s stops its
15-second auto-land (as the toolkit does), and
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

## Baseline evaluation

Runs the 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) evaluation
scenarios (25 simple, 25 compound, 25 complex) five times each in the simulator:
375 episodes, graded from simulator ground truth. Configure a model provider
before running the baseline.

```bash
.venv/bin/python -m drone_harness --baseline
```

- Two suites hold the same scenarios (see `src/drone_harness/eval/scenarios/README.md`):
  - `--suite tt` (default): all lengths × 0.5, to fit the TT's indoor flight area.
    The flight area becomes 3.0 m high (one scenario climbs to 3.0 m) and 5 m out.
  - `--suite full`: the upstream Talk-to-Fly lengths unchanged. The flight area
    becomes 6.5 m high and 10 m out, since the references reach 6.0 m and 7.8 m.
    This is beyond what the TT should fly indoors, so it is a simulator-only
    comparison with upstream.

  `--max-height` and `--max-radius` override either.
- Every episode uses a fresh simulated TT and flight session. Complex scenarios
  seed conversation history and can start airborne at a given position and heading.
- The full pipeline runs (plan, flight-area check, replan on rejection, review).
  `--one-shot` flies the first plan instead. A clarification question fails the
  episode, since no operator answers.
- Grading uses the upstream requirements oracle: max altitude, path length, end
  distance, total yaw, hover time, and required/forbidden skills.
- Hover time is stricter than upstream, which counted any time at low ground
  speed, so turning in place or climbing counted as hovering. Here it is time spent
  holding position (under 0.3 m/s sideways, 0.15 m/s vertically, 10°/s in yaw),
  airborne, while the plan executes, in stretches of at least 1 s. Shorter stops
  are command overhead. The upstream measure is still recorded as `hover_low_speed_s`.
- The oracle checks totals, not directions or order, so a plan that flies the
  right distances the wrong way still passes. A **strict** score also requires
  the flown path to follow a hand-written reference plan in order (discrete
  Fréchet distance within 0.3 m in position and height, 108° in heading; the same
  absolute tolerance in both suites). Each
  scenario lists its reference plans; ambiguous ones list every reasonable reading.
- Re-grade a finished run from its stored ground truth, with no flights or API
  calls: `.venv/bin/python -m drone_harness --regrade runtime/baselines/<timestamp>`.
  This writes `regrade.csv` and `regrade.json` next to the original results.
- The simulator runs 10× faster by default (`--time-scale 0.1`); LLM calls run in
  real time. `--repetitions`, `--categories`, and `--limit` shorten a run.
- The terminal reports progress and the React UI follows the current episode.
  Hold or Land in the UI cancels the baseline and lands; Ctrl+C lands and exits.
- Results go to `runtime/baselines/<timestamp>/`: `config.json`, `results.csv`,
  `results.jsonl`, `summary.json`, and `episodes/` (plan, steps, events, checks,
  and 10 Hz ground-truth samples per episode).

## HTTP API

The server listens on `127.0.0.1` only. POSTs require a matching local Host and
Origin; the React UI's Vite proxy forwards same-origin requests accordingly.
Only the `/api/ui/*` endpoints below are served. The former bundled console,
static-file routes, and `/api/state`, `/api/events`, `/api/mission`, `/api/preset`,
`/api/reply`, `/api/safety`, and `/api/shutdown` routes have been removed.
Use Ctrl+C in Terminal to land and stop the server.

### For the React UI

`api/bridge.py` translates the session's events, as they happen, into the
[event contract](../docs/event-contract.md) (shapes in `web/app/src/events/types.ts`).

| Request | Purpose |
|---|---|
| `GET /api/ui/stream` | Contract events as Server-Sent Events, id `<session>:<seq>`. Resumes from `Last-Event-ID`; an id from an earlier server session starts over at `session.started` |
| `GET /api/ui/events?after=N` | The same events as JSON, with the session id and the last seq |
| `POST /api/ui/command` | One `ClientMessage`: 202 if accepted, 409 with `reason` if not |
| `GET /api/ui/provider` | Active model settings, provider defaults, and whether a key is present |
| `POST /api/ui/provider/test` | Test the submitted connection with a short model request |
| `POST /api/ui/provider` | Save and activate the submitted connection for new missions |
| `POST /api/ui/camera/frame` | Latest real-drone JPEG, 204 while waiting for a frame, 404 in the simulator, or 503 if temporarily unavailable |
| `POST /api/ui/connection/test` | Grounded aircraft connection check with a result message, available in simulator and real modes |
| `POST /api/ui/connection/camera/frame` | Live aircraft camera for the connection test, including when the backend is running the simulator |
| `GET /api/ui/chats` | Saved missions, newest first, and the one new runs go into |
| `GET /api/ui/chats/<id>` | One saved mission with its events and planner history |

What the bridge adds:

- `session.started`, link states, and pre-flight checks when the server starts.
- `model.configured` when a provider is saved during the session.
- Task ids, actions, and expectations (target, tolerance, baseline) from the compiled plan
  and the drone state when each step starts. The strategy is `rule_based` with a retry cap
  of 1: the executor's one residual correction is reported as `correction.chosen`.
- `telemetry.sample` at 5 Hz while a run is active or the drone flies, and, in the
  simulator only, `truth.sample` (including world position, heading, and flight state for
  the 3D view) and a ground-truth verdict on each run: did the drone end
  where the plan says (within 0.3 m, 0.2 m in height, 10° in heading)?

How requests map: `run.start` submits the instruction (or a preset named by
`scenarioId`); `user.message` answers the planner's question (`question.skip` gives up on it), or starts a follow-up when
idle; `plan.approve` approves; `safety.stop` holds (cancel the run and hover; new runs
wait for `safety.release`), lands, or kills the motors.

### Saved missions

Each mission (a chat: the runs since the UI's last New mission, `chat.new`) is saved
in a local SQLite database, `runtime/chats.sqlite3`, as it happens. Its contract
events are renumbered from 1 and timed from the mission's start, so the UI can show a
saved mission from its log; the planner's conversation history is saved with
it. A new mission is listed under its first request until the planner's LLM names it (2 to 5
words, in the background); the server then sends `chat.titled`. A name the user chose is
never overwritten, and with no API key the request stays the name.
`chat.new` also clears that history, so a new mission starts fresh. `chat.resume` makes a saved
mission current again: its history comes back, its runs are re-sent on the live stream, and the
next instruction continues it. Run ids only go up within a server session, and a resumed
mission's new runs get ids above the ones it saved. `chat.rename`
and `chat.delete` rename and permanently delete one (not while it is flying).
Baseline episodes are not saved. To start over, stop the server and delete the file.

Record a simulator flight as a replay fixture for the UI with
`.venv/bin/python scripts/record_fixture.py square ../web/fixtures/sim-square.rule-based.jsonl`.

## Folder layout

```text
server/
  README.md
  pyproject.toml               Package, dependencies, `drone-harness` command
  .env.example                 Legacy DeepSeek environment settings
  scripts/
    start-sim.command          Start with the built-in simulator
    start-drone.command        Start with the real drone
    record_fixture.py          Record a simulator flight as a UI replay fixture
  src/drone_harness/
    cli.py                     Command line entry point
    mission.py                 Plan → review → approve → fly loop, events
    chats.py                   Saved missions (SQLite, runtime/chats.sqlite3)
    api/server.py              Local HTTP API
    api/bridge.py              Event-contract bridge for the React UI
    api/static/                Preserved third-party assets; model imported by the React UI
    drone/driver.py            RoboMaster TT driver on djitellopy
    drone/simulator.py         In-process TT emulator (same SDK commands)
    flight/dsl.py              DSL parser, skills, flight-area check
    flight/executor.py         Step execution and telemetry checks
    planner/llm.py             LLM planning and plan review
    planner/prompts/           Planner and reviewer prompts
    eval/                      Baseline runner, grading, and scenarios/
  tests/                       pytest suite (simulator and stub LLM, no network)
  runtime/                     Per-run JSON records (local, ignored)
```

## Tests

```bash
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest
```

The tests use the simulator and a scripted LLM stub; they make no network calls
and need no drone.

## Limits

- Verified in the simulator only. It has not yet flown a physical TT.
- The simulator uses speed- and acceleration-limited motion with estimated timing
  and banking; it is not calibrated to hardware. See [simulator assumptions](../docs/simulator.md).
  It does not model wind, obstacles, collisions, or full flight-controller dynamics.
- Horizontal position is an estimate; mission pads and the front ToF sensor are
  not used for navigation.
- Video, gestures, and other toolkit vision features are not included.

## Credits

The flight DSL, planner design, and paper ([docs/papers/talk-to-fly.pdf](../docs/papers/talk-to-fly.pdf)) come from
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) (MIT). The Tello 3D model
is from [RobotX-Workshops/tello-sim](https://github.com/RobotX-Workshops/tello-sim)
(Apache 2.0, see `src/drone_harness/api/static/models/`). The preserved Three.js r187 reference files are MIT
(`src/drone_harness/api/static/lib/`). These assets are not served or packaged by
the flight server; the React build imports the Tello model from this checkout.
