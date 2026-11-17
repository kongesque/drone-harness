# Talk-to-Fly on this Mac

This folder runs the original Talk-to-Fly Python code with a native Apple Silicon
ArduCopter 4.6.3 software-in-the-loop (SITL) simulator.

## Folder layout

```text
talk-to-fly/
  View Flight.command       Open the live 3D flight viewer
  Run Baseline.command      Run the full 375-flight baseline with web progress
  Run Full Evaluation.command  Run the full agentic 375-test benchmark
  Run Simulation.command    Start the simulator
  Setup Simulation.command  Install dependencies and build SITL
  .env.example              DeepSeek configuration template
  docs/                     Reference paper
  scripts/                  Simulation runner and Python compatibility shim
  patches/                  Changes applied to the pinned upstream projects
  tests/                    DeepSeek integration tests
  viewer/                   Local 3D scene, controls, and vendored renderer
  vendor/                   Downloaded upstream source (local, ignored)
  runtime/                  Logs, flight data, and session output (local, ignored)
  .venv/                    Python environment (local, ignored)
```

## Install from a fresh clone

On an Apple Silicon Mac with Xcode Command Line Tools and
[uv](https://docs.astral.sh/uv/getting-started/installation/) installed, open
**Setup Simulation.command** or run it from this folder:

```sh
./'Setup Simulation.command'
```

This downloads pinned upstream source, applies the local compatibility and
DeepSeek patches, installs the locked Python dependencies, and builds SITL.
The source checkouts, environment, and runtime logs are local and ignored by Git.
This computer has already completed setup.

## Live 3D flight view

Open **View Flight.command** to start SITL and its browser viewer at
**http://127.0.0.1:8766**. Once GPS and the autopilot are ready, choose
**Take off & land**, **Forward & back**, or **Fly a square** in the browser.
These presets need no API key. Drag to orbit, scroll to zoom, or use the camera
buttons. The drone's position, attitude, and flight trail come from live MAVLink
telemetry on a dedicated local simulator link; the grid is a visual reference,
not an obstacle or collision environment.

To see DeepSeek-controlled flights in 3D, run:

```sh
./'View Flight.command' --agent
```

Enter tasks and confirm plans in Terminal. The browser follows the flight;
its preset controls are disabled while the terminal agent owns the vehicle.
Use **Stop simulator** when idle, or Ctrl+C in Terminal, to end the session.
The viewer runs entirely locally and uses the included Three.js 0.187.0 renderer.

For natural-language commands directly in the browser, open
**Interactive Flight.command**, or run:

```sh
./'Interactive Flight.command'
```

Enter a command in **Flight command** and choose **Fly in simulator**. The web
view shows the request, reviewed plan, verified steps, decision summaries, and
live 3D telemetry. Subsequent commands retain conversation history and read the
current simulated flight state. Clarification questions accept your answer in
the same page. This mode only accepts local SITL, and uses the configured
DeepSeek API. Its mission records are separate from benchmark scores under
`runtime/interactive-runs/`. Use **Stop simulator** when idle to land and exit.
Its drone visual uses the Tello GLB from
[RobotX-Workshops/tello-sim](https://github.com/RobotX-Workshops/tello-sim/tree/main/tello_sim/entities),
enlarged to the previous display size for visibility. Asset provenance and the
source license are in `viewer/models/`. This replaces only the displayed model;
ArduPilot's simulated vehicle, planning, telemetry, and scoring use the same settings.
Only one simulator session can run at a time.

## Full agentic evaluation and agent activity

Open **Run Full Evaluation.command** to start a fresh 375-episode evaluation in
the pinned upstream runner's `full` mode, with the same 75 scenarios repeated
five times. It uses current flight state and conversation history, verifies
individual flight steps, applies bounded local corrections, and allows up to
two recovery replans per episode. Scores still come from the independent
upstream telemetry oracle. Stop the current evaluation and simulator before
starting a different mode.

The web preview at **http://127.0.0.1:8766** shows the live 3D flight together
with an **Agent activity** panel: the exact test prompt, generated DSL plan, expanded flight steps,
the current action, verification outcomes, local recovery, and replanning
events. The decision log contains concise descriptions of observable events;
it does not expose private model reasoning or add LLM calls for narration.
Events are saved under the run folder's `agent-traces/`, and the current
snapshot is `agent-live.json`. The observer delegates to the original planner,
executor, and monitor without changing their decisions or scoring.

By default, the full evaluator retains the upstream behavior without a separate
plan review. To enable the application's `review_dsl` pass before each plan and
allow explicit operator answers in the web preview:

```sh
./'Run Full Evaluation.command' --plan-review
```

The reviewer uses a separate DeepSeek request and can revise a plan or ask a
question. A clarification appears beside the test prompt in the web preview.
The operator has 45 seconds to answer, with at most two answered questions per
episode. An unanswered question fails the episode; answers are never inferred
from the test oracle. Both requests and answers are recorded. This extended
mode uses DeepSeek and the local stock quad and adds review to the evaluator;
it is not an exact reproduction of every paper setting.

The local reliability patch waits for position and vertical velocity to settle,
rejects altitude overshoot, and grades issued actions across all replans while
preserving the independent oracle thresholds. The six-scenario regression
profile repeats the previously failing scenarios five times (30 flights):

```sh
./'Run Full Evaluation.command' --profile focused
```

The reviewed regression profile repeats three original scenarios five times:
the forward/right/back/left sequence, the rectangle from history, and the
remaining two sides of a partial square. It keeps their frozen grading rules:

```sh
./'Run Full Evaluation.command' --profile reviewed --plan-review
```

To repeat only the two scenarios interrupted by API hostname-resolution errors
in the completed 373/375 run, five times each in a separate ten-flight batch:

```sh
./'Run Full Evaluation.command' --profile connection --plan-review
```

The revised runtime validates commands outside quoted text, keeps planner drafts
and reviewed plans separately, gives the reviewer explicit prior-command context,
and holds heading during translation and hover. Requests that explicitly name a
number of remaining sides receive a compiled movement-count check before
execution; a review cannot silently expand two remaining sides into four.
Rejected revisions are retained in the decision log and result. This bounded
check does not establish correctness for every natural-language constraint.
Unexpected host sleep/clock gaps
stop the batch with a preserved interruption record; use `--resume` after restoring
the awake session. This does not change laptop sleep settings.

`scripts/validation_pipeline.py --focused-folder <absolute-run-folder>` waits for
all 30 flights to pass, checks the frozen workload and source hashes, stops the
landed simulator, then starts the reviewed 375-flight run. It records the gate
and resulting progress in `runtime/validation-pipeline.json`. A failing or
incomplete regression run keeps the gate closed.

The completed 30-flight check and its recorded metrics are in
[the reliability validation report](docs/reliability-validation-2026-11-16.md).
The subsequent review/history, yaw, and plan-count fixes are documented in
[the reviewed-run report](docs/reviewed-fixes-2026-11-17.md).

The full evaluation also runs as a detached process. To resume its checkpoint:

```sh
./'Run Full Evaluation.command' --resume
```

For a reviewed run, also pass `--plan-review` when resuming. Resume rejects an
architecture, review setting, workload profile, or model change. The earlier one-shot run and
its results remain in their original timestamped directory.

## Full baseline with a live web preview

With the DeepSeek key in `.env`, open **Run Baseline.command**. This starts
the simulator in a detached process, opens **http://127.0.0.1:8766**, and runs the 25 simple, 25 compound,
and 25 complex upstream scenarios five times: **375 episodes**. The selected
baseline is `one_shot`: one initial plan, no plan review, no runtime context in
the planner prompt, no replanning, and no local postcondition recovery. Each
episode still uses the upstream evaluator's independent telemetry oracle.

The web panel shows the current task, repetition, completed/pass/fail counts,
elapsed time, and an estimate of the time remaining. The 3D trail clears between
episodes and the camera follows the current vehicle. Ordinary preset controls
are disabled during the batch. Use **Stop baseline and land** to cancel the
current worker, land the simulated vehicle, and retain partial results.

Each episode runs in a separate Python process, so timed-out command threads
cannot survive into the next episode. The simulated battery counter is reset
between episodes. On macOS, `caffeinate` keeps the computer awake only while the
batch is running. Keep the computer on and connected to the Internet for API
requests; the simulation and web server are local.

Closing the launcher window does not stop the batch. The service writes its
output to `runtime/baseline-service.log` and errors to
`runtime/baseline-service-error.log`. Check it or resume after an interruption:

```sh
./'Run Baseline.command' --status
./'Run Baseline.command' --resume
```

The detached service automatically resumes after an unexpected native simulator
exit, with a limit of three restarts per launch. It preserves completed failures
and the original workload settings. Its process state is saved in
`runtime/service-state.json`; crash evidence is saved under the run's
`automatic-restarts/`. Task failures and provider errors do not trigger this
restart policy. The Apple Silicon guarded-division fix and its checks are
documented in [the SITL crash report](docs/sitl-crash-fix-2026-11-16.md).

Resume keeps the original workload, model, completed results, and history. It
continues with the first unfinished episode, retaining its interrupted attempt
under the run folder's `interrupted/` directory. Elapsed time excludes the gap
while the service was stopped. Starting without `--resume` creates a new run.
Use `--foreground` to run directly in Terminal for debugging.

Results are written continuously to `runtime/baseline-runs/<timestamp>/`:

- `config.json`, `suite.json`: the exact settings and flattened workload.
- `progress.json`, `summary.json`: live progress and the final or partial summary.
- `results.csv`, `results.jsonl`: per-episode scores and timing.
- `episodes/`: generated plans, detailed outcomes, and 10 Hz telemetry CSVs.
- `cache/llm_cache.jsonl`: recorded live planner responses for inspection.

The browser also provides downloads for results CSV and current run status.
`runtime/latest-baseline.json` identifies the latest run folder. The preview
stays available after completion until **Stop simulator** is selected.
This setup uses DeepSeek Flash and ArduPilot's stock quad; those differ from
the paper's model and custom vehicle configuration.

The 3D viewer was tested on November 16, 2026 with two flights started from the
browser: a 5 m forward/back mission and a 5 m square mission. Both completed
their postcondition checks and landed disarmed. Recorded telemetry reached
4.985 m in the first flight; the square flight covered both horizontal axes
and produced a continuous 3D trail. Camera reset, overhead view, drone following,
and the compact layout were checked in the browser. All 58 Python integration
tests pass, including regression grading, altitude settling, plan review,
clarification, cancellation, the 30-flight gate, native floating-point traps,
and bounded simulator recovery. The web clarification form
was also checked with a separate local fixture that executes no flight.
Test records and screenshots are local under `runtime/`.

## Start

Double-click **Run Simulation.command** in Finder, or run:

```sh
cd /Users/kong/Desktop/drone-harness/talk-to-fly
./'Run Simulation.command'
```

Wait for `Simulator ready` (roughly 40 seconds for GPS/EKF initialization), then enter:

- `demo`: take off to 5 m, move forward 5 m, move back 5 m, land.
- `square`: take off to 5 m, fly a square with 5 m sides, land.
- `status`: show live telemetry.
- `land`: land the simulated vehicle.
- `quit`: stop the simulator and close its connection.

The console executes these preset DSL plans using upstream Talk-to-Fly's skills,
DroneKit wrapper, executor, and postcondition monitor. It needs no API key and
makes no LLM requests. These presets are not natural-language planning.

For a single automated flight test:

```sh
./'Run Simulation.command' --demo
```

## Natural-language agent (optional)

Copy the provided example into `talk-to-fly/.env`:

```sh
cp .env.example .env
```

Edit `.env` and replace `your_deepseek_api_key_here` with your DeepSeek API key.
The example sets `DEEPSEEK_BASE_URL=https://api.deepseek.com` and
`TALK_TO_FLY_MODEL=deepseek-flash`. Then start:

```sh
./'Run Simulation.command' --agent
```

This starts the Talk-to-Fly application with the DeepSeek provider, simulation,
and plan confirmation enabled (`-s -k`). For example, type:

```text
Take off to 5 meters, move forward 5 meters, move back 5 meters, then land.
```

Planning and plan review use DeepSeek's non-thinking chat completions. Override
`TALK_TO_FLY_MODEL` in `.env` to select another supported DeepSeek model. This
mode sends prompts and simulated telemetry to the DeepSeek API and uses the
key's API account. It can also use `DEEPSEEK_API_KEY` exported in that Terminal.
The OpenAI-compatible Python SDK handles the transport; no OpenAI key is used.
See the [DeepSeek API documentation](https://api-docs.deepseek.com/) for the
endpoint and current model names.

## Local setup

- `vendor/talk-to-fly/`: upstream [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly),
  commit `302e72864f6037e89036f8551ba5049ed78d0118`.
- `patches/talk-to-fly-deepseek.patch`: changes the upstream provider, startup
  connectivity check, and plan review to DeepSeek. Removes provider-specific
  cache request fields and API token counting; local token estimates are
  approximate, while response usage comes directly from DeepSeek.
- `vendor/ardupilot/`: upstream ArduPilot tag `Copter-4.6.3`.
- `patches/ardupilot-macos-linker.patch`: local build compatibility change for
  current Xcode. It replaces the removed classic linker with
  `-no_fixup_chains`, allowing ArduPilot's packed version metadata to link.
- `.venv/`: isolated Python 3.11 environment.
- `scripts/compat/sitecustomize.py`: compatibility aliases for DroneKit 2.9.2's use of
  `collections.MutableMapping`, removed in modern Python.
- `requirements-simulation.lock`: installed Python package versions. The build
  uses `empy==3.3.4` and `setuptools<81` for compatibility with its code generators.
- `scripts/simulation.py`: local process supervisor and API-free preset console.
- `runtime/sitl.log`: simulator startup and diagnostic output.
- `runtime/logs/`: Talk-to-Fly execution logs and ArduPilot flight logs.
- `runtime/last-flight.json`: result and final telemetry of the latest preset.

The launcher creates its own simulator, uses UDP `127.0.0.1:14551`, and exposes
no remote or serial-device connection option. One session can run at a time.
Quitting or pressing Ctrl+C stops the simulator process it started.

The simulated vehicle uses ArduPilot's standard quadcopter defaults and a virtual
GPS location near Canberra. The paper's custom Holybro configuration and wind
profile are not included in the Talk-to-Fly repository.

The original paper is preserved in `docs/talk-to-fly.pdf`.

## Rebuild the native simulator

After changing ArduPilot source, run from this folder:

```sh
cd vendor/ardupilot
../../.venv/bin/python waf configure --board sitl --no-submodule-update --disable-tests
../../.venv/bin/python waf copter -j 6
```

Only the SITL target is built. The firmware toolchain for physical flight
controllers is not needed.

## Verified on this computer

On November 16, 2026, the native arm64 build completed and the `--demo` run
passed all four upstream postcondition checks: takeoff reached 4.97 m; forward
and backward movement had horizontal residuals of 0.25 m and 0.62 m; landing
finished with the simulated vehicle disarmed. No LLM requests were made.
The machine-readable result is in `runtime/last-flight.json`.

The DeepSeek integration is checked without real network calls, using HTTP mock
responses for streaming, non-streaming, plan review, and the startup check:

```sh
mkdir -p runtime
cd runtime
PYTHONPATH=../scripts/compat:../vendor/talk-to-fly/src ../.venv/bin/python -m unittest discover -s ../tests -v
```

The live DeepSeek integration was also verified on November 16, 2026: the API
connectivity check succeeded, DeepSeek generated and reviewed `tk(2);ld;` for
"Take off to 2 meters, then land. No horizontal movement.", and both simulated
steps completed successfully. The vehicle landed and disarmed with no replans
or local corrections. The test simulator was then stopped. A live planning run
requires your own key in `.env`.
