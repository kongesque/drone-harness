# Event contract (UI and backend)

Status: draft, schema version 1. The exact field shapes live in [app/src/events/types.ts](../web/app/src/events/types.ts), which is the source of truth. This page explains the model and lists the events. Sample streams are in [fixtures/](../web/fixtures/README.md).

## Model

- The UI is a **pure function of an ordered event stream**. The backend (the flight server, on the same computer) owns all mission state and all safety decisions. The UI renders events and sends requests.
- Every event is one JSON object with `type`, `seq` (strictly increasing, 1-based), and `t` (milliseconds since the session started). `seq` supports resume and de-duplication. `t` supports replay pacing.
- **Session-scoped** events have no `runId`. **Run-scoped** events carry `runId`. Telemetry is run-scoped because the UI shows it with the run it belongs to.
- A `session.started` event resets the UI's state. It is always the first event.
- Fixtures and live streams use the same format, so a recorded run replays identically.
- The flight server (`server/src/drone_harness/api/bridge.py`) serves the stream as Server-Sent Events at `/api/ui/stream`, with ids `<session>:<seq>` so a reconnect resumes, and takes requests at `POST /api/ui/command`. See the [server README](../server/README.md#for-the-react-ui).

## Server to UI events

| Scope | Event | Purpose |
|---|---|---|
| Session | `session.started` | Mode (`sim` or `real`), safety limits, schema version, whether an LLM plans, which model plans by default (`model.id`), and how much it thinks by default (`thinking`). `room` names the simulator's 3D room the drone is in; without it the page draws the empty grid |
| Session | `link.status` | Health of the links UI to server (`ui_pi`), server to drone (`pi_drone`) and server to LLM (`pi_llm`), with latency. The ids are from an older design with a Raspberry Pi |
| Session | `drone.battery` | The drone's battery now (`batteryPct`), sent when it changes, also between runs; null without a state packet in the last 2 seconds. Not part of saved logs: those show their runs' own samples |
| Session | `preflight.check` | One pre-flight check passing, failing, or pending. `battery` is pending ("Unknown") while there is no recent reading |
| Session | `safety.state` | `normal`, `holding`, `landing`, `killed`, with the source (UI, hardware button, agent, supervisor). `killed` records that an emergency stop was sent. `holding` from the supervisor means a landing failed: nothing new flies and `/land` can be sent again. |
| Session | `system.notice` | Info, warning, or error text, for example a refusal, a plan the planner is asked to look at again, or model fallback |
| Session | `chat.resumed` | A saved mission (`chatId`) is current again. Its runs follow, re-sent with fresh run ids and backdated times; the UI shows that chat's runs from here on, so earlier copies do not show twice. Not part of saved logs |
| Session | `limits.changed` | The flight limits were changed in Settings (`limits`, as in `session.started`); they apply from here on |
| Session | `chat.titled` | The server named a saved mission (`chatId`, `title`) with the planner's LLM, shortly after its first run started. A live notice for the mission list; never part of a saved mission's log, and never replaces a name the user chose |
| Run | `run.started` | Instruction, strategy, scenario, injected fault label, model, retry cap, and the `room` it was flown in, if any, so that a run saved without one keeps the grid. `strategy` is `open_loop` (nothing is checked, simulator only), `rule_based` (the executor corrects a step at most `retryCap` times and sends a lost command again as often, then the run stops) or `llm_replan` (the executor does each once, then the LLM plans the rest again, at most `retryCap` times) |
| Run | `llm.call_started`, `llm.call_finished` | LLM call lifecycle, for a plan (`purpose: plan`) or for a recovery from a failed step (`correct`), with latency, tokens, outcome, and the model that answered |
| Run | `plan.created`, `plan.revised` | Full task list per plan version, interpretations, rationale. Every version has its own `plan.id`. Task ids are stable across versions. `plan.revised` follows a failed step: its tasks are those already flown, the failed one included, then the new ones. With `requiresApproval` the drone hovers until `plan.approve`; a second `plan.approved` follows either way |
| Run | `plan.approved` | The approval gate was passed (by the user or automatically) |
| Run | `message.user`, `message.agent` | Your answers and short agent notes |
| Run | `question.asked` | The planner needs an answer before it can plan (`questionId`, `text`, up to four suggested `options`, `timeoutS`). The run waits; nothing flies. The answer is a `user.message`, which comes back as `message.user`. With no answer in time, or on `question.skip`, the run ends without flying |
| Run | `task.started` | A task began, with the **expectation** the verifier derived in code (target, tolerance, baseline), or null if unverifiable |
| Run | `safety.verdict` | The safety layer allowed or rejected the command, with the rule. It rejects and never silently clamps. The flight server does not send it: it checks the whole plan before flight |
| Run | `command.sent`, `command.result` | The command and its outcome. From the flight server, `raw` is the plan's DSL step, for example `tcw(90);` |
| Run | `fault.injected` | A fault was injected on purpose: `faultId` is `simulated` (the simulator's) or `short_turns` (the server was started with `--test-short-turns`, also on the real drone; `run.started` then carries `fault`). The UI must label it |
| Run | `telemetry.sample` | What the agent sees: altitude, yaw, battery (left out without a recent reading), flight state, and optionally the estimated position from takeoff (forward, right) and roll and pitch. While mission pads are on, `missionPad` is the number of the pad in view, or null when none is; it is left out without a reading (pads off, old telemetry, or a real drone on the ground that sees none: it is too close to its pad) |
| Run | `truth.sample` | Simulator ground truth: altitude and relative yaw; optionally `xCm`, `yCm`, `headingDeg`, `flying`, `pitchDeg`, and `rollDeg` for the 3D view. Never sent in REAL mode |
| Run | `find.look` | One picture of a `find` task: its place in the circle (`look` of `of`, null for a second look, `check`), the heading, a small JPEG as a `data:` address, and if one of the things was in it, `seen`, `confidence` and `box` (left, top, right, bottom, from 0 to 1). `seenAs` is there when the model called it something it is mixed up with, a "handbag" for a backpack. `distanceCm` is about how far off it is, worked out from how tall it looks, and left out if that cannot be told. For a `near` task, `look` counts the stops on the way and `of` is 0 |
| Run | `find.verdict` | What a vision LLM says of the thing in the newest `find.look`: `wanted` as the plan names it ("blue bottle"), `fits` (true, false, or null when no model answered), `what` it sees, `by` which model, `latencyMs`, and `headingDeg`, where the thing is. With false the search goes on; with null what was seen counts, unchecked. With true after a look without `seen`, only the LLM saw the thing |
| Run | `verify.started`, `verify.result` | Verification of a task: verified, deviated, unverified, or stale, with expected, observed, and residual. The flight server sends only `verify.result`, and never `stale` |
| Run | `diagnosis.created` | Failure type (no change, partial, overshoot, wrong direction, delayed, stale, rejected, persistent, not found, unknown) and a summary. The flight server does not send delayed, stale or persistent |
| Run | `correction.chosen` | The decision record: source (`rule` or `llm`), kind (resend, residual, replan, skip step, land and report, abort), rationale. The flight server sends resend, residual and replan. `attempt` counts the run's corrections by rule, and separately those by the LLM |
| Run | `run.finished` | System-reported outcome, the report text, ground-truth judgment (sim only; none for a plan with `find` or `near`, which ends where the thing is), and run statistics |

The simulator's optional `truth.sample` position uses its fixed world frame: `xCm`
is forward along the initial heading, `yCm` is right, and `headingDeg` is clockwise
from that initial heading. Unlike telemetry, these do not reset on another takeoff.
`yawDeg` remains relative to the latest takeoff for comparison with telemetry.
Optional `pitchDeg` and `rollDeg` describe simulated body attitude, including
acceleration, braking, and flips. Missing attitude fields mean level flight.
The SIM 3D view uses complete world poses when available; older recordings fall
back to telemetry. No fields are added to
REAL telemetry, and no truth events are emitted for the real drone.

## UI to server requests

The UI asks and the backend decides. The shapes are `ClientMessage` in `types.ts`.

| Request | Purpose |
|---|---|
| `run.start` | Start a run with an instruction, strategy, and optional scenario, fault, model, and mode (`sim` or `real`: the backend declines a mode it is not flying; `drone.switch` changes it). The flight server ignores `strategy` and `faultId`: its own `--strategy` option decides; `scenarioId` may name a preset. `run.start` and `user.message` take an optional `model` (`{ id }`: one that is turned on) and `thinking` (`instant`, `auto`, `minimal`, `low`, `medium`, `high`, `on`, `xhigh` or `max`) for that run. A model that does not have that level gets the nearest one it has. |
| `plan.approve` | Approve the plan `planId` that requires approval. Declined when that is not the plan waiting now, for example the one before a recovery |
| `plan.reject` | Turn down the plan `planId` that waits for approval: the run ends and nothing flies, with no hold |
| `user.message` | The answer while a question is open; otherwise the next instruction in the same mission. Declined while a run is going |
| `question.skip` | Give up on the open question: the run ends and nothing flies |
| `safety.stop` | `hold`, `land`, or `kill`. The `/kill` command sends `kill` directly, without passing through the LLM or agent. |
| `safety.release` | Release a hold. The run that was held does not resume; the next request flies |
| `limits.set` | Change one or more flight limits: `maxAltitudeCm` (100–650), `maxRadiusCm` (100–1000), `minBatteryPct` (10–90), `allowFlips` (true or false), `speedCmS` (10–100), `landBatteryPct` (10–50, below `minBatteryPct`), `approvePlans` (true or false: whether a request's first plan on the drone waits for `plan.approve`), `approveReplans` (the same for a new plan after a failed step), `missionPads` (true or false: whether mission pads measure horizontal moves), `padGapCm` (10–280: the gap between neighbouring pads, edge to edge). Declined outside those ranges, when the drone refuses the speed, and while a run is going or the drone is airborne. `GET /api/ui/limits` returns the ones in force |
| `provider.connect` | Set up a model provider: a new one by `preset` (one that `GET /api/ui/models` lists, or `other` with a `name` and `url`), or one already there by `id`, with an optional `key`. The backend asks it for its models first, so the answer can take seconds; declined, with the reason, when it cannot be reached or refuses the key. An empty `url` or `key` keeps what is there, but a new address needs its key again |
| `provider.refresh`, `provider.remove` | Ask the provider `id` for its models again, or forget it and its key |
| `model.turn`, `model.default` | Offer the model `id` for missions or stop (`on`), or make it the one a request gets when it names none. Like the provider requests, declined while a run is going |
| `drone.switch` | Fly the simulator or the real drone from now on (`mode`: `sim` or `real`). An accepted switch starts a new session, so a new `session.started`; asking for the real drone when it is already flown and has gone quiet reconnects it. Declined, with the reason, when the drone cannot be reached, a run is going or the drone is airborne, or an emergency stop was used on it (restart the server) |
| `drone.reset` | Start the simulator over: a new session, full battery, on the ground. Declined, with the reason, while the real drone is flown, a run is going or the drone is airborne |
| `preflight.confirm` | Human confirmation of "area clear" |
| `stream.resume` | Ask for events after a given `seq` |
| `chat.new` | Start a new mission: later runs go into a new saved chat, and the planner forgets the old conversation. Declined while a run is going |
| `chat.resume` | Make a saved mission the current one again (not while a run is flying): its planner conversation comes back, its runs are re-sent after a `chat.resumed` marker, and the next instruction continues it |
| `chat.rename`, `chat.delete` | Rename or permanently delete a saved mission |
| `chat.delete_all` | Permanently delete every saved mission (not while a run is flying) |

`GET /api/ui/models` is what the Models settings page and the message box's menu show: the default
model, the providers with their models (each with its thinking levels and whether it is on), and the
providers that can be added by name. It says whether a provider has an API key, never the key itself.
The shape is `ModelSetup` in `types.ts`.

`GET /api/ui/drone` is what the Drone settings page shows: the connected drone's
latest SDK state packet (`DroneReading` in `events/types.ts`), with `source`
(`sim` or `tt`) and `fresh`. It sends nothing to the drone. With no
packet in the last 2 seconds, `fresh` is false and `state` is empty. It is not
an event and is not logged.

`GET /api/ui/drone/nearby` returns `{ "nearby": boolean }`: whether the computer is on
the drone's Wi-Fi. It sends nothing to the drone and is not an event. The UI polls it to
move the Drone | Simulator switch to Drone by itself (`hooks/useAutoFlightMode.ts`).

The live camera uses a same-origin `POST /api/ui/camera/frame`. It returns a
JPEG when the real aircraft, or the simulator in its room, has a recent frame, 204 while
waiting, 404 for a simulator without a room, or 503 when temporarily unavailable. The drone sends video while any page
asks for frames, and stops about 3 s after the last request. For the real drone the UI asks
only while **Show live camera** is on (Settings, General; off by default). Camera frames are transient
and do not enter mission logs.

`POST /api/ui/connection/test` verifies the grounded aircraft's SDK reply
and telemetry. It uses the active SDK session in real mode or a direct
Wi-Fi probe in simulator mode. The result is `{ok, message}` with status 200
on success, 409 if the check cannot pass, or 503 while shutting down.

`POST /api/ui/connection/camera/frame?viewer=<id>` has the same frame format
as the live camera route and requires a successful connection test. In
simulator mode it previews the aircraft over direct Wi-Fi. In real mode it
shares the active session's decoder. `POST /api/ui/connection/camera/stop?viewer=<id>`
releases that preview and waits for cleanup if it was the last viewer.
Inactive viewers also expire.

## Derived in the UI (not sent)

- **Phase** (`planning`, `awaiting_reply`, `awaiting_approval`, `executing`, `verifying`, `diagnosing`, `correcting`, `finished`). It drives the Observe, Verify, Diagnose, Correct strip. See `reducer.ts`.
- **Task status** (`pending`, `running`, `verifying`, `verified`, `unverified`, `deviated`, `blocked`, `replaced`, `skipped`), from the task and verification events.
- **Replaced tasks:** a task missing from a revised plan keeps its place and becomes `replaced`, so the UI can show it struck through.
- **LLM time vs. flight time:** accumulated from `llm.call_finished`.
- **Live observation:** the current reading against the expectation, computed from the latest telemetry. Yaw is the signed change since the task's baseline.

## Rules for changes

- Prefer **additive** changes (new optional fields, new event types). Bump `SCHEMA_VERSION` for breaking ones.
- Adding an event type means updating `UiEvent`, the exhaustive list in `parse.ts`, and the reducer. The compiler enforces the second and third.
- Keep `types.ts` import-free: scripts run it directly in Node.

## Open items

- The verification of `move` actions is `unverified` unless mission pads measure them (`missionPads`): then `verify.result` carries `expected` with the metric `distance_cm` (the distance asked) and `observed` as how far the move went that way; `task.started` has no expectation for them. A deviation across the move, at the right distance, has the failure type `unknown`.
- `limits` carries altitude and takeoff battery, and optionally the flight radius, whether flips are allowed (`allowFlips`), the move speed (`speedCmS`), the landing battery (`landBatteryPct`), whether a request's first plan on the drone waits for approval (`approvePlans`), whether a new plan after a failed step does (`approveReplans`), and whether mission pads measure moves (`missionPads`, with `padGapCm`). Logs saved before a field existed lack it. Add fields as the safety layer grows.
- `ActionSpec` includes the flight server's whole DSL (`go`, `return_home`, `face_takeoff`, `flip`, `say`, `find`, `near`, and left and right moves), added without a schema bump. `session.started` may say whether plans need approval (`requiresApproval`) and whether natural-language planning is on (`llm`). `session.started` and `run.started` may name a `room`, also added without a bump.
- The flight server samples telemetry at 5 Hz, like the fixtures. The TT's own state rate may differ.
