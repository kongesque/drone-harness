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

Requirements: macOS or Linux, Python 3.10+, [uv](https://docs.astral.sh/uv/), and zsh for the `.command` scripts.

Double-click **scripts/start-sim.command** in Finder, or from this folder:

```bash
./scripts/start-sim.command
```

The first run creates `.venv/` and installs the package. The HTTP API listens at
**http://127.0.0.1:8766**; it does not serve a web page or open a browser.
Start the [React UI](../README.md#start-the-web-ui) separately and open
**http://127.0.0.1:5173**. Type a plan directly, which needs no LLM:

```text
/dsl tk(1);sq(1);ld;
```

Natural-language commands and the quick flights on the New mission page need a model. Add one in the web
UI, in **Settings, Models**. No restart is needed.

| Provider | What it needs |
|---|---|
| DeepSeek, OpenAI, Google Gemini, OpenRouter | An API key |
| Ollama, LM Studio | The program running on this computer; no key |
| Other | The address of any service with an OpenAI-compatible API, and its key if it has one |

The server asks the provider for its models, and refuses a wrong key or address at once. Each model has a
switch: only those turned on are in the message box's menu. A provider with more than 10 models starts
with all of them off. The providers and keys are kept in `providers.json` in this folder, which git
ignores and only its owner can read. No key is ever sent to the web UI.

**Thinking** in that menu shows only the levels the model has: DeepSeek has Instant, Low, High and Max,
and Gemma has Off and On. DeepSeek, OpenRouter, Ollama and LM Studio list them. OpenAI, Gemini and other
services do not, so their models start with the usual ones. When such a service refuses a level, the
server uses the nearest one the model takes, and from then on the menu shows only what is left.

The evaluation uses the DeepSeek key and the Ollama address saved there too.

To plan without the internet, use [Ollama](https://ollama.com). Gemma 4 E4B is on from the start:

```bash
ollama pull gemma4:e4b-it-qat   # once, 6 GB
```

The server starts Ollama on this computer by itself, when a mission or Settings, Models needs it. (If
`ollama pull` finds no Ollama running, open that page first.) The first answer takes longer, while the
model loads. Other models installed in Ollama are in Settings, Models too, turned off. Add Ollama as
itself, not under Other: only then does the server set the context size, and a prompt that does not fit
is cut short without a word.

## Flying the real drone

1. Power on the TT and join its Wi-Fi (`TELLO-xxxxxx` or `RMTT-xxxxxx`).
   If the expansion module is attached, set its switch to direct connection.
2. On macOS, allow your terminal under **Privacy & Security → Local Network**.
3. Clear at least a 5 m radius and 2.5 m height around the takeoff point.
4. Start the server and choose **Drone** in the web UI. To start on the drone
   instead, run `./scripts/start-drone.command` (or `.venv/bin/python -m drone_harness --drone`).

The UI's **Drone | Simulator** switch changes what the running server flies
(`drone.switch`). It refuses while a run is going or the drone is airborne, and
switching connects without moving the aircraft. The switch also follows the
drone by itself: it sits on Simulator with no drone, moves to Drone when the
computer joins the drone's Wi-Fi (`GET /api/ui/drone/nearby`), and falls back to
Simulator when the drone has been quiet for 8 s. It never does so while a mission
is on screen, and choosing Simulator by hand holds until the drone has gone away
and come back. A moved switch only connects: plans still wait for **Approve plan**.

By default, a real-drone plan waits for **Approve plan**. Type `/land` to
interrupt the current move and land. Type `/kill` and hold Enter
for one second to send the SDK motor-cut command. The aircraft falls if it is
airborne. Restart the backend before starting another mission after an emergency
stop. Ctrl+C in Terminal lands before exiting.

To see the drone's front camera, turn on **Show live camera** in Settings, General (off by
default) and open the right-side live session panel, also while the drone is grounded. The
drone sends video only while a page asks for it, there or in the connection test's preview:
with the setting off, or the panel closed, in every open tab, the server never sends
`streamon`, or sends `streamoff` about 3 s after the last request. Mission-pad readings
sometimes slowed or stopped in flight while the video streamed; whether the video causes it
is suspected, not proven.

The camera shares the command link with the flight, which goes first: a camera command is
sent only when the link is free. A `/land` waits at most 0.5 s for the camera, any other
flight command until the camera's reply or 2 s, and Hold and `/kill` do not wait. A move that
was waiting for the link when Hold came is not flown. The backend receives the camera stream on
UDP `11111`. See the [direct connection guide](../docs/connect-drone.md) for a grounded check.

**Recovery on the drone.** By default a failed step is corrected once and then the plan stops,
with the drone hovering. `--strategy llm_replan` lets the LLM plan the rest; that plan always
waits for approval. While the LLM thinks or a plan waits, the drone hovers and the server's
keepalive stops its 15-second auto-land. Esc, `/land` and `/kill` work the whole time, an answer
that comes after them is thrown away, and at the landing battery the drone lands by itself, which
ends the run. An LLM that has not answered after 10 s is reported once under the step; if it
cannot be reached, the run ends, says so, and the drone hovers.

**A turn cut short on purpose.** `--test-short-turns` is a test, so that a recovery can be shown on
the real drone. The first 2 turns after each takeoff (the turn and its automatic correction) are
sent as 60% of what was asked; later turns are normal. It arms itself again at the next takeoff.
It can only make a turn smaller and touches no other command. Only this option turns it on, for the
drone the server was started on, until the server stops: nothing in the web page or in a request
can. The checks and the LLM are not told; they see the drone's heading. The terminal, the web page
and the saved run name every turn it changed. `--short-turn-percent` (10-90) and
`--short-turn-times` (1-5) change it. Use turns of 60-180°: after two cuts a turn under about 50°
is within the tolerance, and a full turn is not measured by the check (its end heading equals its
start). The step-by-step guide is in [docs/real-drone-tests.md](../docs/real-drone-tests.md).

**Wi-Fi drops.** In the first real flights (2026-12-20), the drone's Wi-Fi stopped
answering three times a few seconds into a takeoff, and once on the ground after a
landing. Its network stayed visible but carried nothing until the drone was
switched off and on; in the air it kept hovering and landed itself about 15 s
later, as a TT does without commands. The server notices that landing once the state packets
have shown the drone on the ground with its motors off for 3 s, says so on the page, and plans the
next request from the ground. While the link is down, Esc, `/land` and
`/kill` cannot reach it, so fly low over clear space. The cause is on the drone and
not settled: one drop came at 83% battery, so it is not a low battery. Power saving
is off on the computer's Wi-Fi profile for the drone (`802-11-wireless.powersave 2`).
On 2026-12-21 the link first got lossy: a turn ran but its reply never came, then a
turn never reached the drone, while the state packets kept arriving; a minute later
the drone's Wi-Fi went silent. A turn whose reply is lost now counts if the heading
shows it finished, and fails if the heading did not change. A horizontal move with no
reply counts the same way if the mission pads show the drone at its end (two of six
`forward 70` lost it on 2026-12-22, and at least one of them had arrived).
A `takeoff` can go unanswered too: on 2026-12-25 two of 13 never ran the motors, while the state packets kept arriving. On
the real drone, if it is still on the ground with its motor clock unchanged 5 s after
`takeoff`, the command is sent once more within the same 20 s wait, unless you pressed
Esc or typed `/land` or `/kill`. A `land` with no reply
is judged the same way: a drone coming down is left to land, and one still hovering
where it was gets `land` once more. The camera retries a failed stream after 2 s,
then 4, 8, 16 and 30 s, to spare the command link. Every drop so far began within
seconds of the camera starting the video stream (`streamon`), with the live panel open.
One flight with no video (2026-12-22, a square over four pads) kept every reply and
every pad; more are needed to tell.

## Flight limits

Settings, Safety in the web UI changes these (mission pads are in Settings, General),
within the ranges in
`flight/limits.py`. They apply to the simulator and the drone, change only while
it is on the ground, and are kept in `runtime/limits.json`.

| Setting | Default | Range | Enforced |
|---|---|---|---|
| Maximum altitude | 2.5 m | 1–6.5 m | Before flight, and in flight: a climb that would end more than 0.2 m above it is refused |
| Maximum distance from takeoff | 5 m | 1–10 m | Before flight, and for the look for a lost pad (simulator) |
| Minimum battery for takeoff | 20% | 10–90% | At takeoff |
| Allow flips | off | on or off | Before flight: plans with a flip are refused when off |
| Speed | 50 cm/s | 10–100 cm/s | Sent to the drone (SDK `speed`) |
| Land at battery | 10% | 10–50% | In flight: the drone lands instead of starting another step, or while hovering. Must stay below the takeoff minimum |
| Approve each plan | on | on or off | On the drone: each plan waits for Approve plan. Off, plans that pass the checks fly at once, but a recovery plan still waits. The simulator never asks |

A `--max-height`, `--max-radius` or `--speed` on the command line wins over the
saved value, and so do `--approve` (always ask, simulator included) and
`--no-approve` (never ask on the drone the server started with). The server
prints the limits in force when it starts.

In flight, every step reads fresh telemetry only. If no state packet has arrived
for 2 s, the step fails and the drone hovers, rather than climb or turn from an
old reading. If the takeoff reply is lost, the server treats the drone as flying
unless fresh telemetry shows it on the ground, so `/land` and the keepalive still
work. The same holds when contact is lost in flight: the drone counts as flying
until it answers again and fresh telemetry shows it on the ground, on reconnect
or when it refuses `/land`.

## Options

```text
python -m drone_harness [--drone] [--host 192.168.10.1] [--port 8766]
                      [--approve | --no-approve]
                      [--strategy open_loop | rule_based | llm_replan]
                      [--test-short-turns [--short-turn-percent 60] [--short-turn-times 2]]
                      [--max-height 2.5] [--max-radius 5] [--speed 50]
```

## How a request is flown

1. **Plan.** The planner prompt lists the TT skills and the flight area. Solved requests
   follow as earlier turns of the chat (`planner/prompts/examples.json`). Then comes the
   request, with the situation that code has worked out in words (`planner/situation.py`):
   whether the drone flies, where the takeoff point is, how many commands ago each earlier
   command was, what its plan flew ("3 of the 4 sides of a square, …") and what is missing.
   The model first writes the parts of the request, each with its command, and then the plan
   as one DSL line, or a question (with a few suggested answers) that the UI
   shows over the message box. The run waits two minutes for the answer; nothing flies
   until it has one, and Skip ends the run.
2. **Check.** The plan is parsed and dry-run from the current state. Plans that
   leave the area (height, distance from takeoff, 0.2–5 m move sizes), take off in the
   air, or have a question between the commands are sent back to the planner with the
   reason, up to three times. The same plan twice ends the request.

   A plan that can be flown is then compared with the words of the request
   (`planner/doubts.py`). Code flies it on paper and looks for plain differences: a landing
   asked for and left out, or added; a way back that does not get back; the wrong direction;
   a shape that is not whole; a height or size that is nowhere in the plan, or that nobody
   gave. Only then does it go back to the planner, with the difference and how the DSL says it.
   This is a question, not a refusal: a plan the model writes again is flown. A plan without a
   difference costs no extra time. The words are English; other requests skip this.
3. **Approve.** Required on the real drone unless Settings, Safety turns Approve
   each plan off; the simulator does not ask.
4. **Fly and verify.** Each step's result is read back from the TT's state packets:

   | Step | Checked with | Result |
   |---|---|---|
   | `tk`, `mu`, `md`, `ld` | height (downward ToF) | verified, corrected once if off by >0.2 m |
   | `tcw`, `tccw`, `o` | yaw | verified, corrected once if off by >4°; with no reply, judged by the heading |
   | `mf`, `mb`, `ml`, `mr`, `go` | drone acknowledgement + height hold; mission pads when on | **confirmed**, not measured; with a pad in view at both ends, verified within 0.2 m, corrected once if off by >0.1 m; with no reply, judged by the pads |

   The TT has no GPS, so without mission pads horizontal distance cannot be
   measured. The 3D view's horizontal position is dead-reckoned from completed
   moves, and set from the pads when they measure one.

   **Mission pads** (Settings, General, off by default). Print pads 1–4 from the TT's set
   and lay them in a square, every rocket pointing the same way: pad 2 one side ahead of
   pad 1 the way the rocket tips point, 3 to the right of 2, 4 to the right of 1
   (`drone/pads.py`); the gap between the pads' edges is set in Settings, and
   their centres are 19.5 cm (one pad) further apart than that. Before every takeoff the
   server sends `mon` and `mdirection 0`; if the drone refuses, the flight goes on
   without pads. After the takeoff the pad's reading sets the 3D view's position (its
   centre is the takeoff point), and a drone more than 0.1 m off the centre, or 0.05 m
   or more from the height asked (the TT takes off to about 0.8 m, and its smallest `up`
   is 0.2 m), is flown over the centre at that height with the TT's own pad `go` (`go 0
   0 <height> <speed> m<pad>`; a plain `go` refuses a move under 0.2 m on every axis),
   so moves begin where the pad is in view; if the drone refuses it, the flight goes on
   from where it is. A pad `go` flies by the pad's own height reading, so it is not sent
   when that is more than 0.2 m from the drone's height (a stale reading, as around a
   takeoff or landing). A move with a pad in view at both ends (one pad, or two in the
   layout) is measured along and across its direction and sets the 3D view's position.
   It is judged from where the plan had the drone as it began (the pad's centre after
   the takeoff, then each move's end as asked), not where the drone was, so a drift
   between moves is made up too instead of adding up; each plan starts from where the
   drone is. A miss over 0.1 m on either is made up once with the pad `go` to where the
   move should have ended, on the pad in view (`go <x> <y> <height> <speed> m<pad>`, so
   a miss under 0.2 m can be flown too; a plain `go` if the drone refuses that and the
   miss is over 0.2 m), and measured again: the step deviates if it is then still more
   than 0.2 m off, since the drone drifts about 4 cm a second in a hover while the pad
   is read. Not corrected: a miss over 0.5 m (a misread pad or pads laid out differently
   are likelier: the step deviates and the plan stops with the drone hovering), and a
   move during which the drone turned more than 8°.

   **Looking for a lost pad** (simulator only; `pad_search` in `drone/driver.py` is off
   for the real drone). The camera sees a pad up to about 0.4 m away at 1 m up, so a push
   of that size takes it out of view. When a move should have ended over a pad and none is
   in view, the drone flies one short diagonal move toward the middle of the four pads,
   where it sees one whichever way it was pushed, and is corrected from there by the rules
   above. If there is still none, it looks back over the pad it last saw: seeing that one
   means the other pad is missing, so it flies there again and goes on. If it finds
   neither, the step says the position is lost and fails, because every later move would
   start from a guess. A look that would leave the flight area is not flown.

   The drone's heading on the pads comes from the flight's first reading (the pad
   yaw, `mpry`'s second value: 0 with the nose the way the rocket's tip points,
   counting counterclockwise) and then follows its own yaw; a reading that
   disagrees with that by more than 20° (a pad laid turned, a misread, or one that
   lags a turn) is not used. The TT changes its pad fields only two or three times
   a second and repeats them in between, and for seconds after losing the pad, so
   only a change counts as a reading. Its camera lost the pad 0.2–0.3 m off centre
   at 0.8 m up, so a move is measured only if it starts and ends close over a pad
   ([hardware notes](../docs/hardware-context.md#mission-pad-detection), flown
   December 21, 2026). `scripts/check-pad.py` checks a grounded drone over a pad;
   `--guided` walks through holding it in six ways and works out the pad's frame.
   While pads are on, the live panel names the pad in view: its number, None, or — without
   a reading. That includes a drone standing on the floor, which is too close to see its pad.

   Height is the downward ToF sensor's distance to the surface below. The SDK's
   `h` counts from the takeoff point but settles 0.2–0.5 m low during the takeoff,
   so a climb to 1 m judged from it ended near 1.5 m. Right after each takeoff the
   driver measures how far `h` reads below the ToF (up to 0.6 m) and adds that to
   `h` for the rest of the flight. This corrected `h` stands in when the ToF has no
   reading (6553, or its 10 cm ground reading while in the air), and the altitude
   limit takes the higher of the two. A step whose ToF and `h` changed more than
   0.3 m apart (a table under the drone, or a sensor fault) is not corrected: it
   deviates, and the plan stops with the drone hovering. A step compares its start
   and end heights from one sensor: the ToF when both ends have a reading, else
   `h`. The ToF misses a packet or two over an edge (on 2026-12-21 one missing
   packet let a plan fly on over a box), so a missing reading is waited for, up to
   1 s, after the takeoff and at both ends of a step if the ToF read just before;
   Esc or `/land` ends the wait. The drone counts as on the ground only when both
   readings say so. During a TT run the raw state packets (`h`, `tof`, `baro`, …,
   and the mission pad: `mid`, `x`, `y`, `z`, `mpry`) are written to
   `runtime/runs/<session>/state.csv`, about ten rows a second, from the ground
   before the takeoff to the ground after the landing.

5. **Recover.** When a step still fails after the executor's own correction, the drone hovers
   and `--strategy` decides:

   | Strategy | When a step fails |
   |---|---|
   | `llm_replan` (simulator default) | The planner gets the request, the steps done, the failed step (expected and observed, and what is still to fly of it where the sensors can tell) and the steps left. Its plan for the rest goes through the flight-area check. Code also flies it on paper: if it does not end where the rest of the request does, it goes back once with that remark. Then it flies. At most two recoveries per run |
   | `rule_based` (real drone default) | The plan stops. Named with `--strategy` in the simulator, the executor may first fix a step up to three times, as many tries as `llm_replan` gets |
   | `open_loop` (simulator only) | Nothing is checked, so nothing is noticed |

   On the real drone a recovery plan always waits for approval. There is no recovery after
   Hold, Land or an emergency stop, at the landing battery, without fresh telemetry, or for
   presets and `/dsl` plans. A recovery that only lands is reported as not finished.

Each run is saved as `runtime/runs/<session>/run_NNN.json` when it ends: the request, the plan, each
step with what was expected and measured and how often it was corrected, the recoveries with their
plans, each LLM call with its time, the battery at the start and end, the strategy, the test fault
(if on) and the turns it changed, the result, and every event of the run in order.

The session keeps conversation history, so follow-ups like *"now come back"* work.
The drone hovers between requests; a zero-stick `rc 0 0 0 0` every 5 s stops its
15-second auto-land (as the toolkit does), and
it lands itself at the landing battery (10% unless changed in Settings, Safety).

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
| `flip(f\|b\|l\|r)` | Flip (needs >50% battery, and flips allowed in Settings, Safety) |
| `l("text")` | Message to the operator |
| `sq(s)` `sqccw(s)` | Square |
| `crc(r)` `crcccw(r)` `circlen(r,n)` | Circle as a polygon |

Headings are relative to the takeoff heading: the TT has no compass, so the
planner asks when a request uses north, south, east, or west.

## Scenario suite and grading

The experiments run from the terminal with `python -m drone_harness.eval`: see
[docs/evaluation.md](../docs/evaluation.md). This section is the scenario suite that its `models`
command flies, and how a flight is graded.

The suite is the 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) evaluation
scenarios (25 simple, 25 compound, 25 complex). `models` flies them three times each in the
simulator, 225 episodes in each of its three settings, graded from simulator ground truth.

- The flown suite has all upstream lengths × 0.5, to fit the TT's indoor flight area, which is
  set to 3.0 m high (one scenario climbs to 3.0 m) and 5 m out. The upstream lengths are bundled
  too (see `src/drone_harness/eval/scenarios/README.md`), but no command flies them.
- Every episode uses a fresh simulated TT and flight session. Complex scenarios
  seed conversation history and can start airborne at a given position and heading.
- The full pipeline runs (plan, flight-area check, replan on rejection) in the harness setting. The
  other two fly the first plan as written: LLM + Context with the harness's planner, Plain LLM with
  a basic prompt. A clarification question fails the episode, since no operator answers.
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
- `scripts/check-grading.py` flies every reference plan and must report 80/80: it shows that a
  computer's timing is good enough to grade on.
- Re-grade a finished run from its stored ground truth, with no flights or API
  calls: `.venv/bin/python -m drone_harness.eval regrade runtime/models/<model>/harness`. Any run
  folder with `config.json` and `episodes/` works, older ones in `runtime/baselines/` included.
  This writes `regrade.csv` and `regrade.json` next to the original results.
- The simulator runs 10× faster by default (`--time-scale`, given before the command name); LLM
  calls run in real time.
- Each setting's results go to `runtime/models/<model>/<setting>/`: `config.json`, `results.csv`,
  `results.jsonl`, `summary.json`, and `episodes/` (plan, steps, events, checks, and 10 Hz
  ground-truth samples per episode). The tables across models are in `runtime/models/summary.md`.
  Ctrl+C stops a run; the same command goes on with it.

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
| `GET /api/ui/drone` | The connected drone's latest state packet (battery, height, attitude, speed and so on), for the Drone settings page |
| `GET /api/ui/drone/nearby` | `{"nearby": bool}`: whether this computer is on the drone's Wi-Fi. Sends nothing; always false on a custom `--host` |
| `POST /api/ui/camera/frame` | Latest real-drone JPEG, 204 while waiting for a frame, 404 in the simulator, or 503 if temporarily unavailable |
| `POST /api/ui/connection/test` | Grounded aircraft connection check with a result message, available in simulator and real modes |
| `POST /api/ui/connection/camera/frame` | Live aircraft camera for the connection test |
| `POST /api/ui/connection/camera/stop` | Ends that camera preview |
| `GET /api/ui/limits` | The flight limits in force |
| `GET /api/ui/chats` | Saved missions, newest first, and the one new runs go into |
| `GET /api/ui/chats/<id>` | One saved mission with its events and planner history |

What the bridge adds:

- `session.started`, link states, and pre-flight checks when the server starts.
- Task ids, actions, and expectations (target, tolerance, baseline) from the compiled plan
  and the drone state when each step starts. The executor's
  own corrections (`residual`, `resend`) and the LLM's (`replan`, followed by `plan.revised`)
  are reported as `correction.chosen`.
- `telemetry.sample` at 5 Hz while a run is active or the drone flies, and, in the
  simulator only, `truth.sample` (including world position, heading, and flight state for
  the 3D view) and a ground-truth verdict on each run: did the drone end
  where the plan says (within 0.3 m, 0.2 m in height, 10° in heading)?

How requests map: `run.start` submits the instruction (or a preset named by
`scenarioId`); `user.message` answers the planner's question (`question.skip` gives up on it), or starts a follow-up when
idle; `plan.approve` approves a plan and `plan.reject` turns it down; `safety.stop` holds (cancel the run and hover; new runs
wait for `safety.release`), lands, or kills the motors.

### Saved missions

Each mission (a chat: the runs since the UI's last New mission, `chat.new`) is saved
in a local SQLite database, `runtime/chats.sqlite3`, as it happens. Its contract
events are renumbered from 1 and timed from the mission's start, so the UI can show a
saved mission from its log; the planner's conversation history is saved with
it. A new mission is listed under its first request until the planner's LLM names it (2 to 5
words, in the background); the server then sends `chat.titled`. A name the user chose is
never overwritten, and with no model the request stays the name.
`chat.new` also clears that history, so a new mission starts fresh. `chat.resume` makes a saved
mission current again: its history comes back, its runs are re-sent on the live stream, and the
next instruction continues it. Run ids only go up within a server session, and a resumed
mission's new runs get ids above the ones it saved. `chat.rename`
and `chat.delete` rename and permanently delete one (not while it is flying), and
`chat.delete_all` deletes them all (not while a run is flying).
To start over, stop the server and delete the file.

Record a simulator flight as a replay fixture for the UI with
`.venv/bin/python scripts/record_fixture.py square ../web/fixtures/sim-square.rule-based.jsonl`.

## Folder layout

```text
server/
  README.md
  pyproject.toml               Package, dependencies, `drone-harness` command
  providers.json               Model providers and API keys from the web UI (never in git)
  scripts/
    start-sim.command          Start with the built-in simulator
    start-drone.command        Start with the real drone
    record_fixture.py          Record a simulator flight as a UI replay fixture
    tune-planning.py           Planning accuracy on the commands in tuning/
    check-drone.py             Check the Wi-Fi link to a grounded drone (Linux)
    check-pad.py               Check mission pads with a grounded drone
    check-grading.py           Fly every reference plan through the grading
    run-models.bat             Local-model evaluation on Windows
  src/drone_harness/
    paths.py                   Where the server keeps its files
    cli.py                     Command line entry point
    mission.py                 Plan → check → approve → fly loop, events
    chats.py                   Saved missions (SQLite, runtime/chats.sqlite3)
    api/server.py              Local HTTP API
    api/bridge.py              Event-contract bridge for the React UI
    api/static/                The Tello 3D model, imported by the React UI
    drone/driver.py            RoboMaster TT driver on djitellopy
    drone/simulator.py         In-process TT emulator (same SDK commands)
    drone/motion.py            The simulator's speed and acceleration model
    drone/faults.py            Repeatable faults: simulator tests, and short turns on the drone
    drone/pads.py              Mission pads: position and heading from a printed pad
    drone/camera.py            Decodes the drone's video for the UI
    drone/connection.py        Connection check for a grounded drone
    flight/dsl.py              DSL parser, skills, flight-area check
    flight/limits.py           Flight limits the web UI may change, and their ranges
    flight/describe.py         Flown steps in plain words
    flight/executor.py         Step execution and telemetry checks
    flight/detour.py           A way around something ahead, by fixed rules (blocked-path test)
    planner/llm.py             LLM planning and recovery
    planner/providers.py       The model providers set up in the web UI, and the file that keeps them
    planner/openai_api.py      Models of any OpenAI-compatible service
    planner/ollama.py          Local models through Ollama
    planner/situation.py       State and earlier commands in words
    planner/doubts.py          Compares a plan with its request, and a recovery with the rest of the plan
    planner/prompts/           The prompts and the planner's solved examples
    eval/                      The experiments (models, feedback), grading, and scenarios/
  tests/                       pytest suite (simulator and stub LLM, no network)
  runtime/                     Per-run JSON records and TT state logs (local, ignored)
```

## Tests

```bash
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest
```

The tests use the simulator and a scripted LLM stub; they make no network calls
and need no drone.

## Limits

- On a physical TT, takeoff, hover, landing, turns, climbs and descents, forward
  and back moves, the Esc hold and natural-language plans have flown (2026-12-20
  and 21, height from the ToF sensor since the 21st), and so have sideways moves
  (2026-12-21) and a square over four mission pads (2026-12-22). The table rule, `go`
  plans, the turning square `sq` as a whole and the LLM's recovery have been verified
  in the simulator only.
- After a plan stops over a table, the ToF height there may be under the 0.3 m
  minimum, and plans that stay that low are refused: climb first (`mu`), or land.
- The simulator uses speed- and acceleration-limited motion with estimated timing
  and banking; it is not calibrated to hardware. See [simulator assumptions](../docs/simulator.md).
  It does not model wind, obstacles, collisions, or full flight-controller dynamics.
- Horizontal position is an estimate, except where a mission pad measures it. The front
  ToF sensor is not used for navigation.
- The drone's video is only shown in the UI; the planner does not see it. Gestures and the
  toolkit's other vision features are not included.

## Credits

The flight DSL, planner design, and [paper](https://doi.org/10.1109/ICAC70325.2026.11712334) come from
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) (MIT). The Tello 3D model
is from [RobotX-Workshops/tello-sim](https://github.com/RobotX-Workshops/tello-sim)
(Apache 2.0, see `src/drone_harness/api/static/models/`). The flight server does not serve or
package it; the React build imports it from this checkout.
