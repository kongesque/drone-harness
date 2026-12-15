# Event contract (UI and backend)

Status: draft, schema version 1. The exact field shapes live in [app/src/events/types.ts](../web/app/src/events/types.ts), which is the source of truth. This page explains the model and lists the events. Sample streams are in [fixtures/](../web/fixtures/README.md).

## Model

- The UI is a **pure function of an ordered event stream**. The backend (on the Pi) owns all mission state and all safety decisions. The UI renders events and sends requests.
- Every event is one JSON object with `type`, `seq` (strictly increasing, 1-based), and `t` (milliseconds since the session started). `seq` supports resume and de-duplication. `t` supports replay pacing.
- **Session-scoped** events have no `runId`. **Run-scoped** events carry `runId`. Telemetry is run-scoped because each run has its own drone (three in the sim Compare view).
- A `session.started` event resets the UI's state. It is always the first event.
- Fixtures and live streams use the same format, so a recorded run replays identically.
- The flight server (`server/src/drone_harness/api/bridge.py`) serves the stream as Server-Sent Events at `/api/ui/stream`, with ids `<session>:<seq>` so a reconnect resumes, and takes requests at `POST /api/ui/command`. See the [server README](../server/README.md#for-the-react-ui).

## Server to UI events

| Scope | Event | Purpose |
|---|---|---|
| Session | `session.started` | Mode (`sim` or `real`), safety limits, schema version, whether an LLM plans, and which model (`model.id`, set on the server; `model.supportsThinking` when a run may use Thinking mode; `model.choices` when the active provider offers multiple models) |
| Session | `model.configured` | The updated `model` for subsequent runs. Marks natural-language planning available |
| Session | `link.status` | Health of Mac to Pi, Pi to drone, Pi to LLM, with latency |
| Session | `preflight.check` | One pre-flight check passing, failing, or pending |
| Session | `safety.state` | `normal`, `holding`, `landing`, `killed`, with the source (UI, hardware button, agent, supervisor). `killed` records that an emergency stop was sent. |
| Session | `system.notice` | Info, warning, or error text, for example a refusal or model fallback |
| Session | `chat.resumed` | A saved mission (`chatId`) is current again. Its runs follow, re-sent with fresh run ids and backdated times; the UI shows that chat's runs from here on, so earlier copies do not show twice. Not part of saved logs |
| Session | `chat.titled` | The server named a saved mission (`chatId`, `title`) with the planner's LLM, shortly after its first run started. A live notice for the mission list; never part of a saved mission's log, and never replaces a name the user chose |
| Run | `run.started` | Instruction, strategy, scenario, injected fault label, model (`model.thinking` and `model.effort` when reasoning is enabled), retry cap |
| Run | `llm.call_started`, `llm.call_finished` | LLM call lifecycle with latency, tokens, outcome, and the model that answered |
| Run | `plan.created`, `plan.revised` | Full task list per plan version, interpretations, rationale. Task ids are stable across versions |
| Run | `plan.approved` | The approval gate was passed (by the user or automatically) |
| Run | `message.user`, `message.agent` | Steering messages and short agent notes |
| Run | `question.asked` | The planner needs an answer before it can plan (`questionId`, `text`, up to four suggested `options`, `timeoutS`). The run waits; nothing flies. The answer is a `user.message`, which comes back as `message.user`. With no answer in time, or on `question.skip`, the run ends without flying |
| Run | `task.started` | A task began, with the **expectation** the verifier derived in code (target, tolerance, baseline), or null if unverifiable |
| Run | `safety.verdict` | The safety layer allowed or rejected the command, with the rule. It rejects and never silently clamps |
| Run | `command.sent`, `command.result` | The raw drone command and its outcome |
| Run | `fault.injected` | A fault was injected on purpose. The UI must label it |
| Run | `telemetry.sample` | What the agent sees: altitude, yaw, battery, flight state, and optionally the estimated position from takeoff (forward, right) and roll and pitch |
| Run | `truth.sample` | Simulator ground truth: altitude and relative yaw; optionally `xCm`, `yCm`, `headingDeg`, `flying`, `pitchDeg`, and `rollDeg` for the 3D view. Never sent in REAL mode |
| Run | `verify.started`, `verify.result` | Verification of a task: verified, deviated, unverified, or stale, with expected, observed, and residual |
| Run | `diagnosis.created` | Failure type (no change, partial, overshoot, wrong direction, delayed, stale, rejected, persistent) and a summary |
| Run | `correction.chosen` | The decision record: source (`rule` or `llm`), kind (resend, residual, replan, skip step, land and report, abort), rationale |
| Run | `run.finished` | System-reported outcome, the report text, ground-truth judgment (sim only), and run statistics |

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
| `run.start` | Start a run with an instruction, strategy, and optional scenario, fault, `model` (`{id}` from the active provider's catalog or configured default), mode (`sim` or `real`: the backend declines a mode it is not running), and `thinking` (`false`, `true`, or effort `"low" \| "high" \| "max"`) |
| `plan.approve` | Approve a plan that requires approval |
| `user.message` | A steering message, optionally tied to a run. While a question is open it is the answer (the run keeps its original model and mode). Otherwise it starts the next run, with the optional `model` and `thinking` |
| `question.skip` | Give up on the open question: the run ends and nothing flies |
| `safety.stop` | `hold`, `land`, or `kill`. The `/kill` command sends `kill` directly, without passing through the LLM or agent. |
| `safety.release` | Release a hold (assumed; semantics to confirm) |
| `preflight.confirm` | Human confirmation of "area clear" |
| `stream.resume` | Ask for events after a given `seq` |
| `chat.new` | Start a new mission: later runs go into a new saved chat, and the planner forgets the old conversation |
| `chat.resume` | Make a saved mission the current one again (not while a run is flying): its planner conversation comes back, its runs are re-sent after a `chat.resumed` marker, and the next instruction continues it |
| `chat.rename`, `chat.delete` | Rename or permanently delete a saved mission |

The live camera uses a same-origin `POST /api/ui/camera/frame`. It returns a
JPEG when the real aircraft has a recent frame, 204 while waiting, 404 for the
simulator, or 503 when temporarily unavailable. Camera frames are transient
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

## Model settings API

`GET /api/ui/provider` returns provider defaults, the current provider and model,
its Thinking capability (`supportsThinking`), the default reasoning mode (`thinking`),
base URL override, key presence, and storage status.
Each provider's `thinkingModels` lists the models that support Thinking mode.
It is `null` when all the provider's models support it. Responses omit credentials.
`modelChoices` lists suggested IDs and labels for the Model menu.
`POST /api/ui/provider/test` and `POST /api/ui/provider` accept `provider`,
`model`, `baseUrl`, `apiKey`, and the optional Boolean `thinking`. An empty key reuses the stored key only for the
same provider and base URL. The test issues a model request with the submitted
settings. Saving persists them and emits `model.configured`. Existing runs keep
their starting model and mode. The `run.started` event identifies the model.

The saved `thinking` value is the default for requests that omit a mode.
For `run.start` and follow-up `user.message`, `model` (`{id}`) may override the
model for that run within the active provider's catalog or configured model
without modifying saved credentials or settings, and `thinking` accepts `false`
for Instant or an effort of `"low"`, `"high"`, or `"max"`. The existing `true`
value selects Low. The server validates and snapshots both choices when it queues
the run, so planning and review keep the same model and level. Models without
Thinking accept Instant.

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

- `safety.release` semantics (what resumes after a hold) are assumed.
- `move` actions (forward and back) are in the vocabulary but their verification is always `unverified`.
- `limits` carries altitude, battery, and (optionally) the flight radius. Add fields as the safety layer grows.
- `ActionSpec` includes the flight server's whole DSL (`go`, `return_home`, `face_takeoff`, `flip`, `say`, and left and right moves), added without a schema bump. `session.started` may say whether plans need approval (`requiresApproval`) and whether natural-language planning is on (`llm`).
- The flight server samples telemetry at 5 Hz, like the fixtures. The TT's own state rate may differ.
- Whether the backend sends one stream or one per run in the Compare view is undecided. The contract works with either, since events carry `runId`.
