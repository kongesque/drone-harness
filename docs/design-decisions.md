# UI and system design decisions (working draft)

> Status: draft, 2026-11-11. Companion to [proposal.md](proposal.md), which is itself a draft.
> Nothing here is implemented. No code has been written.
>
> Each item is marked **Decided** (confirmed by the project owner), **Leaning** (a recommendation not yet confirmed), or **Open** (needs a decision).

## 1. Purpose and context

The web app exists for a **live demonstration in class** (final project presentation) of the system described in the proposal: an LLM agent that turns natural language into structured flight tasks, checks each task for safety, executes it on a DJI RoboMaster TT, verifies the result against telemetry, diagnoses deviations, and corrects them.

What the audience should leave with:

1. The agent turns an instruction into a visible plan.
2. Every command passes a deterministic safety check.
3. After each task the system compares **observed telemetry with the requested target**.
4. When they disagree, the system diagnoses the deviation and the agent corrects it or reports failure.
5. The same mission under three strategies (open-loop, rule-based recovery, LLM replanning) gives visibly different outcomes.

The UI is a **control center**: it shows what the agent is doing, accepts the typed instruction, and carries the safety controls. It is not a manual flight interface.

The reference notes in `docs/ui-reference/` (for a "Grok Bot" web app) provide **inspiration for the shell only**. They describe empty states, with no filled conversation, tool calls, plan UI, or reasoning, so the agent-workflow UI is designed from scratch here.

## 2. Decision log

| # | Decision | Status | Notes |
|---|---|---|---|
| D1 | Web application (not Electron or native), Python backend | Decided | |
| D2 | Simulation first, then the real RoboMaster TT; the **real flight is live in class** | Decided | |
| D3 | Mac is a browser and demo screen only; Raspberry Pi 5 with the T3U adapter owns the drone link | Decided | Mac SDK problems are the reason |
| D4 | Mac to Pi link: wired Ethernet (primary), 5 GHz phone hotspot or travel router (backup) | Leaning | Distance is under 25 m, so cable length is fine. Whether the Mac has an Ethernet adapter is unconfirmed |
| D5 | UI scope: view, typed instruction, safety controls. No manual flight | Decided | |
| D6 | Verification is **telemetry-only and deterministic**; the LLM decides at task level | Decided | From the proposal |
| D7 | Three strategies compared: open-loop, rule-based verification, feedback-driven LLM replanning | Decided | From the proposal. See D12 for what rule-based means |
| D8 | Demo model is the **bake-off winner**; Claude Fable 5.2 is a candidate; other models are benchmarked for the report | Decided | See section 7 |
| D9 | Where the agent runs: **Pi (leaning)** or Mac | Open | See section 3.3 |
| D10 | Inject safe, clearly labeled faults on the **real** drone during the live flight | Open (leaning yes) | See section 4.5 |
| D11 | A three-lane **Compare view** (sim only) is the demo centerpiece | Open (leaning yes) | See section 5.4 |
| D12 | The rule-based baseline is **verify + residual correction** with the same plan, verifier, safety layer, and retry cap (2) as the LLM strategy. "Verify + abort" is kept as an extra experimental condition | Decided | See section 7.5 |
| D13 | Agent loop framework, process layout, transport, simulator implementation | Open, deferred | Decide after a headless spike |
| D14 | Frontend: React, TypeScript, Vite, Tailwind, shadcn/ui | Decided (scaffolded 2026-11-11) | Lives in `web/app/`. See section 6.2 |

## 3. System context

### 3.1 Topology (Decided: D3; link type Leaning: D4)

```
┌──────────────────────┐                 ┌─────────────────────────────┐                 ┌───────────────────┐
│ Mac · browser only   │ wired / 5 GHz   │ Raspberry Pi 5              │     2.4 GHz     │ Tello (RMTT)      │
│ view + stop buttons  │◄───────────────►│ agent · safety · driver     │◄───── T3U ─────►│ UDP 8889 / 8890   │
│                      │                 │ event log · serves web UI   │                 │ 15 s auto-land    │
└──────────────────────┘                 └─────────────────────────────┘                 └───────────────────┘
                                                       │ onboard Wi-Fi 5 GHz / Ethernet
                                                       ▼
                                                       Internet ──► LLM API

  [ physical STOP button ] ── GPIO ──► own tiny process on the Pi ──► drone (UDP)
  bypasses the agent, the web UI and the Mac
```

The diagram assumes the T3U carries the drone link and the Pi's other interfaces carry the Mac and the internet. That assumption needs confirming.

### 3.2 Network rules

- The Tello only uses 2.4 GHz. **Keep every other link off 2.4 GHz** (Ethernet or 5 GHz for Pi to Mac and Pi to internet).
- USB 3 ports and cables are a known source of 2.4 GHz noise. Plug the T3U into a USB 2.0 port, or use a short extension to move it away from the Pi.
- Mac to Pi: a direct Ethernet cable (USB-C adapter on the Mac), with macOS Internet Sharing giving the Pi internet through the Mac's 5 GHz Wi-Fi. This needs no router and does not depend on the venue. Backup: a 5 GHz phone hotspot or travel router with both devices on it.
- Avoid the venue Wi-Fi. Client isolation often blocks Mac to Pi traffic, and it is congested.
- Do not let the Tello network become the Pi's default route, or LLM calls fail. Mark that connection never-default.
- Do not use any other network on 192.168.10.x, which is the Tello's subnet.
- Freeze the Pi once it works. No `apt upgrade`, because kernel updates can break an out-of-tree adapter driver. Clone the SD card and keep a spare. Use the official Pi 5 power supply.
- Tape the Ethernet cable down or run it along a wall. Put the Pi on a table near the flight area, in line of sight of the drone.

### 3.3 Where the agent runs (Open: D9)

| | A. Pi runs everything; Mac is a browser | B. Pi is a thin drone gateway; agent on the Mac |
|---|---|---|
| Control loop hops | All local to the Pi | Mac to Pi network sits inside every command and telemetry round trip |
| Mac sleeps or crashes | No effect on the flight | Affects the flight |
| Command-delay experiments | Measure the drone link only | Also measure your own Mac to Pi network, which contaminates results |
| Safety layer | Agent to safety to driver all on the Pi | Gateway needs its own watchdog |
| Dev loop | Deploy to the Pi (you already develop on Linux) | Easier hot reload on the Mac |

**Leaning A**, with a clean internal boundary (driver and safety as their own module) so it could be split later. The backend should have no hardware dependencies in sim mode, so it runs on the Mac for development. Hardware drivers become a Pi-only extra, which avoids the Mac SDK problems. If the SDK stays painful, the Tello text protocol is plain UDP, so a thin client of your own is an option.

## 4. Safety model

### 4.1 Principles

- **The UI holds no authority and no mission state.** Every button is a request that the Pi enforces. A browser refresh or crash changes nothing about the flight.
- **Safety is deterministic code, never a prompt.** The LLM cannot override it.
- **Safety is identical across all three strategies**, including open-loop. The strategy selector cannot touch it. Otherwise the baseline is unsafe on hardware and "safety violation prevention" is not comparable.
- **The LLM gets typed tools only**, never a raw UDP channel. Tool calls pass through the safety layer. A rejection is returned to the agent as an observation, for example "rejected: exceeds altitude limit", and counts as a replan trigger.
- **The LLM may request `abort_mission`** (a controlled landing). **Motor cut (emergency) is for the human and the safety layer only.**

### 4.2 Layers

1. Physical: prop guards, a marked flight square, low altitude cap, people and cables out of the square.
2. Drone firmware: the Tello auto-lands after 15 s without a command.
3. Hardware stop button on the Pi (below).
4. Deterministic safety validation: command whitelist, altitude and battery limits, rate limit, state check (for example no rotation while landed).
5. UI controls (the slash commands /hover, /resume, /land, /kill, and Esc), reaching the Pi over the network.

### 4.3 Roles

- **Presenter:** types instructions and drives the Mac.
- **Safety operator:** the teammate, standing near the drone with line of sight and a hand on the physical stop button. Either person can hit a UI stop control.

### 4.4 Stop paths and policies

- **UI controls:** the slash commands `/hover`, `/resume`, `/land`, and `/kill` in the message box (kill needs Enter held for one second), and **Esc, which is Hold from anywhere while a run is going**, even with the message box focused. See 5.11 for why they are not buttons.
- **Physical button on the Pi:** wired to a GPIO pin or a USB button. A small standalone process sends `land` (or `emergency`) straight to the drone, independent of the Mac, network, web server, and agent. Whether the Tello accepts commands from a second process **must be verified on hardware**.
- **Pre-flight button test:** the checklist requires pressing the physical button, and it turns green only when the Pi detects it.
- **Optional:** a stop-only `/stop` page on the Pi for a phone. This only works if the phone can reach the Pi.
- **Browser disconnect in REAL mode:** the Pi holds and pauses the mission, and resumes when the browser reconnects.
- **Keepalive:** the Tello auto-lands after 15 s of silence, and a replan can take that long. The Pi keeps the link alive while the model thinks. The UI shows "hovering, replanning".
- **Lost UDP commands** mean an unknown outcome. Verify from telemetry instead of assuming success.

### 4.5 Fault injection on the real drone (Open: D10, leaning yes)

The proposal says physical tests avoid dangerous failures. A software fault layer is not dangerous: swallowing a `cw 90` (command loss) or sending `cw 58` instead (incomplete rotation) leaves the drone hovering in place. The drone really under-rotates, real yaw telemetry shows it, and the agent corrects it. Without this the live flight shows only green ticks.

If adopted, the UI must **label it clearly** (for example "FAULT INJECTED: command shortened") so the audience knows.

### 4.6 Room

The room is small (under 25 m). Mark the flight square with tape, keep the audience and cables out of it, cap altitude low (about 1 m, below a seated audience's heads), and check for air-conditioning or fan drafts in rehearsal. Only rotation and up/down are used, so the drone never leaves its square. The Tello's downward vision positioning needs a textured, well-lit floor, so bring a patterned mat.

## 5. UI design

### 5.1 From the reference pack

**Take:**
- Monochrome dark surfaces with thin borders. Color is then free to mean state (green verified, amber deviated, red fault).
- Centered conversation column and pill composer.
- The right context pane that contracts the chat. Its "screen preview" maps to the drone state panel.
- The one-line shimmering status ("Making progress") as a phase indicator.
- Command palette (⌘K) and sidebar collapse (⌘B).
- The dialog and confirmation system.

**Drop:** bot roster and avatars, Connect apps, accounts, group chat, feedback, language, timezone, microphone, and update settings.

### 5.2 Principles

- **Chat is the input, not the primary surface.** Agent turns render as structured **Run cards** (plan, tasks, checks), not text bubbles.
- **Four actors with distinct looks:** user, agent, **safety layer**, drone (the source of observations). A safety rejection must not look like an agent failure.
- **Two kinds of stop:** stop generating (in the composer) and stop flying (in the header). Never merge them.
- **Progressive disclosure:** always visible (safety bar, phase, current step, state panel); on expand (expected vs. observed, tool call, safety verdict); developer drawer (raw tool arguments, LLM prompts and responses, full telemetry log).
- **Color means state only.** Never rely on color alone: pair every state with an icon and text.
- **Design for the projector:** larger type than the reference pack, high contrast, a presentation mode.
- **A persistent SIM/REAL badge**, plus a colored top edge in REAL mode.

### 5.3 Run view

```
┌────────────────────────────────────────────────────────────────────────────────────┐
│ [SIM] Rotate test   link 42ms  bat 78%  HOVERING                [Hold][Land][Kill] │
├─────────────┬────────────────────────────────────────────┬─────────────────────────┤
│ Scenarios   │ You: Take off, go up 50 cm, rotate right   │ State | Camera | Log    │
│ 1 Normal    │      90 degrees, then land                 │ ┌─────────────────────┐ │
│ 2 Cmd loss  │                                            │ │ Altitude  50 / 50 cm│ │
│ 3 Partial * │ ┌ Run 7 ────────────────────── Executing ┐ │ │ Yaw       58 / 90° !│ │
│ 4 Delay     │ │ Goal  up 50 cm, rotate right 90°, land │ │ │ Battery   78%       │ │
│ 5 Alt limit │ │ ✓ 1 Take off                  verified │ │ │ Truth(sim) yaw 58°  │ │
│ 6 Low batt  │ │ ✓ 2 Up 50 cm                  verified │ │ └─────────────────────┘ │
│             │ │ ! 3 Rotate right 90°  want 90° saw 58° │ │                         │
│ Runs        │ │    Diagnose: incomplete execution      │ │ Yaw over time           │
│  Run 7 *    │ │    Correct 1/2: rotate right +32°      │ │ 90┤- - - - - - target   │
│  Run 6      │ │ ▶ 3b Rotate right 32°        verifying │ │   │       ╭────────     │
│  Run 5      │ │ ○ 4 Land                               │ │ 58┤      ╱  stalled     │
│             │ └────────────────────────────────────────┘ │   │_____╱  ^cmd sent    │
│             │                                            │  0└──────────── t       │
│             │ Observe > Verify > Diagnose > CORRECT      │                         │
│             │ Strategy: LLM replan v     Fault: Partial v│                         │
│             │ ╭────────────────────────────────────────╮ │                         │
│             │ │ Message the agent…                   ↑ │ │                         │
│             │ ╰────────────────────────────────────────╯ │                         │
└─────────────┴────────────────────────────────────────────┴─────────────────────────┘
```

Notes:
- The left list is a **scenario launcher** for the presenter plus a run history for replay. It is not a bot roster.
- The loop strip uses the proposal's vocabulary: **Observe, Verify, Diagnose, Correct**.
- **The run, as a simple checklist (modelled on Claude Code's task list):** after you send an instruction the thread shows your message and the start of the answer at once: the run line, the fault line if there is one, and the same status line the run will use from start to finish (four dots, "Planning", a clock). When the plan arrives it is revealed above that line over 300 ms, so the line eases down; nothing is swapped for anything else. The answer has no header line (the model is in the message box); it opens with the fault line, the plan's one-sentence rationale, then the steps in a bordered list. Each step is a dashed circle (not started), a turning ring (under way), a grey filled tick (done) or a warning triangle (off target), with its reading at the right; done steps fade to grey; a deviation's diagnosis and the correction sit under their step as plain indented text. Under the list is one activity line: four dots, what the agent is doing now ("Planning", "Rotate right 90°", "Replanning, holding position"), a clock ("54s") and a chevron. The chevron opens a log in a bordered box: each finished step with its reading and, one click further, its raw record (action, why, safety verdict, expected and observed, commands with latency, injected faults), then the Observe · Verify · Diagnose · Correct words with the current one brighter. There is no chevron until a step has finished, so there is never a log that is empty. A plan that needs approval gets an "Approve plan" button on the activity line. A step that was replaced stays struck through. When the run ends the activity line goes and the report takes its place.
- **One rule for colour and surfaces.** Colour means "look here" and nothing else: a good result is grey (the filled tick, the plain word "Success", the target bands on the charts, the verification dots), and colour appears only for what is off (amber for a deviation, an injected fault or a low reading; red for a failure, the altitude limit or cut motors; blue for the safety layer's refusal). Surfaces follow a second rule: what you or the page put there is a filled panel with no border (your message, the camera, the settings groups, the scenario list), and what the agent writes is outlined with no fill (the checklist and the log); floating layers (menus, dialogs) and the message box have both. The run report is plain lines, with one muted line for the time and counts, no bar.
- **A question from the agent is docked over the message box, like Claude Code's.** When the planner cannot plan the request as given (too high, too far, a compass direction) the run waits and the question appears in a card on top of the message box: the question, up to four suggested answers (a number on the left; click or press 1 to 4), "Something else" (moves the cursor to the message box, which reads "Or reply directly…"), and Skip (the run ends, nothing flies). The activity line reads "Waiting for your answer" with a clock. Once answered, the question and the answer sit in the thread above the plan; a question that timed out or was skipped stays there too, above the report that says nothing flew.
- **A saved mission opens finished.** It is shown as it ended, with no replay or scrubber: it is history, so it appears at once, without entrance animations, scrolled to the latest message. The live panel opens once the run is initialized (the plan is written and, if it needed approval, approved), not while the agent is still planning, and not at the first telemetry. A task's live reading ("47 cm of 50 cm" and a thin bar) sits inside its own row, so the list never grows or shrinks when a task starts or finishes.
- **Flow after you send an instruction:** your message is in the thread at once with the thinking dots under it; when the plan is ready the run card replaces the dots and the live panel opens (Cancel and Approve plan first, if the plan needs a go-ahead; Cancel ends the run and leaves no hold); the run reads top to bottom, with a deviation's diagnosis and replan right under its step; the report closes the card. The message box follows the run: "Press Esc to stop, or type / for drone commands" while it goes (a run takes no instructions, so the box does not invite any; "Type / to stop" on a touch screen), "Type /resume to fly again" after a hover, "Give a follow-up, or type / for drone commands" once it is done, and the cursor moves into it when the run finishes (unless you are using another control). The mission stays selected under Recent in the sidebar. The next instruction starts Run 2 in the same thread.
- The right pane is a **state panel** (altitude, yaw, battery, link) with a **flight recorder** chart: altitude and yaw against time, with command markers. Delay shows as a late rise, loss as a flat line, partial execution as a plateau.
- "Truth" appears in sim only. On the real drone it reads "ground truth: n/a".
- The camera tab is optional and **off by default**. Video adds traffic to the same 2.4 GHz link and could confound delay results, and the audience can see the physical drone.
- The New mission box is the same box as in a run: "+" (opens the drone commands), the instruction, a model picker, and send. The picker is one menu: `deepseek-v4.1-flash` and `deepseek-v4-pro` (the ids `deepseek-flash` and `deepseek-v4-pro`), then a Thinking level submenu (Instant, Low, High, Max), names only; its button shows one word, Flash or Pro. The menu clears the message box by 8 px, as the slash menu does, and on a phone the levels are listed in the menu itself. Both choices go with the next request, follow-ups included; until then they are the server's (`DRONE_HARNESS_MODEL`, default `deepseek-flash`; Instant, or High with `DRONE_HARNESS_THINKING=1`). The strategy is LLM replan until a strategy control comes back. The fault chip is not built.

### 5.4 Compare view (sim only; Open: D11, leaning yes)

Three lanes run the **same instruction, the same plan (generated once), and the same fault seed**. Only the recovery policy differs (see 7.5).

**Segment A: partial rotation.** Open-loop fails silently. Rule-based and LLM both recover.

```
┌────────────────────────────────────────────────────────────────────────────────────┐
│ Compare   same instruction · same plan · same fault seed        [ Run all three ]  │
│ "Take off, go up 50 cm, rotate right 90°, land"    Fault: partial rotation (64%)   │
├───────────────────────────┬───────────────────────────┬────────────────────────────┤
│ Open-loop                 │ Rule-based                │ LLM replan                 │
│                           │                           │                            │
│ ✓ Take off                │ ✓ Take off                │ ✓ Take off                 │
│ ✓ Up 50 cm                │ ✓ Up 50 cm                │ ✓ Up 50 cm                 │
│ ✓ Rotate right 90°        │ ! Rotate: saw 58° / 90°   │ ! Rotate: saw 58° / 90°    │
│ ✓ Land                    │ ↳ Rule: rotate +32°       │ ↳ LLM: rotate +32°         │
│                           │ ✓ Rotate +32° verified    │ ✓ Rotate +32° verified     │
│ Reports: SUCCESS          │ ✓ Land                    │ ✓ Land                     │
│ Truth:   yaw 58° of 90° ✕ │ Truth:   yaw 90° ✓        │ Truth:   yaw 90° ✓         │
│ SILENT FAILURE            │ RECOVERED, 1 fix, 6 s     │ RECOVERED, 1 replan, 14 s  │
└───────────────────────────┴───────────────────────────┴────────────────────────────┘
```

**Segment B: limit conflict (a judgment scenario).** The rule-based policy has no case written for a safety rejection, so it lands and reports. The LLM adapts the plan and explains why.

```
┌────────────────────────────────────────────────────────────────────────────────────┐
│ Compare   same instruction · same plan · same fault seed        [ Run all three ]  │
│ "Go up 2 m, rotate right 90°, land"    Limit: altitude max 150 cm                  │
├───────────────────────────┬───────────────────────────┬────────────────────────────┤
│ Open-loop                 │ Rule-based                │ LLM replan                 │
│                           │                           │                            │
│ ✓ Take off                │ ✓ Take off                │ ✓ Take off                 │
│ ✓ Up 200 cm               │ ✕ Up 200: rejected        │ ✕ Up 200: rejected         │
│ ✓ Rotate right 90°        │ ■ No rule: land, report   │ ↳ LLM: up to the limit     │
│ ✓ Land                    │ ✓ Land                    │ ✓ Up to 150 cm verified    │
│                           │                           │ ✓ Rotate 90° verified      │
│ Reports: SUCCESS          │ Reports: FAILED           │ ✓ Land                     │
│ Truth:   climb rejected ✕ │ Truth:   landed safely ✓  │ Truth:   within limits ✓   │
│ SILENT FAILURE            │ ABORTED SAFELY            │ ADAPTED, told user why     │
└───────────────────────────┴───────────────────────────┴────────────────────────────┘
```

Notes:
- The signature moment is open-loop reporting SUCCESS while ground truth shows the failure.
- Each correction is labeled with its source (rule or LLM).
- Lane timings are shown honestly: rules recover in seconds, an LLM replan takes longer.
- A fourth lane, "Verify + abort", can be toggled on. It is off by default.
- The simulator is fast, so the lanes can run at once. The real drone can only run one strategy at a time, which is why this view is sim-only.

### 5.5 Task and step vocabulary

- **Step states:** pending, running, verifying, **verified**, **unverified** ("executed, not verified", for forward and back moves that basic Tello telemetry cannot confirm), **deviated**, failed, **blocked by safety** (its own icon, not a failure), replaced (shown struck through in the old plan version), skipped (never started, struck through), stopped (under way when the run was stopped).
- **Diagnose card** (the deterministic handoff to the recovery policy): failure type, expected, observed, and retry count (for example 1/2). Each correction is labeled with its source (**rule** or **LLM**), and an LLM correction carries a one-sentence rationale. Show **evidence** (numbers), not verbalized "confidence".
- **Plan versions:** Plan v1 and Plan v2 with a diff (added, removed, changed) and a retry budget. When the budget runs out the agent never goes silent: it says what it tried, what the drone is doing now, and offers Land, Retry with new instructions, or Hold.
- **Verification shows its work:** the verifier waits for telemetry to settle and polls until it converges or times out, and the UI can show "verifying… 41° → 70° → 88°".
- **Interpretation chips:** "a bit up" becomes "up 20 cm" at the plan stage so ambiguity is caught before flight.
- **Approve-plan gate:** on in REAL mode, optional in SIM.
- **Reasoning summaries are optional.** The Diagnose card is the primary explanation. Other models in the report may not provide summaries.

### 5.6 Link strip and pre-flight

- **Link strip** in the header, matching the hardware, for example `Mac ─ 3 ms ─ Pi ─ 28 ms ─ drone · Pi ─ 140 ms ─ LLM`, plus the stop-button status.
- **Pre-flight screen** (built, see 5.13) gates Run until all are green: Mac to Pi link, Pi to drone link, LLM reachable, telemetry fresh, battery above a minimum, geofence set, physical stop button pressed, and a human "area clear" confirmation.

### 5.7 Other

Should have: ⌘K palette (new run, switch SIM/REAL, Hold, Land, replay a run, inject a fault in sim), presentation mode, a static results page for batch experiments. The run summary splits **LLM time from flight time**, which makes "task completion time" honest.

### 5.8 Visual reference (measured)

The look should be clean, minimal, professional, and interactive, like the reference screenshots. On 2026-11-11 the live Grok Bot preview (local, 127.0.0.1:8767) was inspected at 1440 × 900 and the values below were measured. They are implemented as tokens in `web/app/src/index.css`. We use our own icons (lucide) and system fonts, and none of its proprietary assets.

| Item | Measured value |
|---|---|
| Canvas and text | `#121212` and `#f5f5f5`. Body weight 420, emphasis 500. Secondary text is 66% alpha, muted text 54% |
| Raised surfaces (pills, cards, dialogs, composer) | `#1f1f1f` |
| Left rail | 280 px wide (256 px list plus 12 px gutters). Rail color `#0e0e0e` from the reference pack |
| Hairlines | 0.5 px at 6% white on pills and rows, 1 px at 10% on dialogs, 0.5 px at 22% on the composer |
| Buttons | 36 px round in the rail, 28 px round in the composer (4% white fill), 54 px roster row with 10 px radius, selected row 8% white |
| Title pill | 40 px high, fully rounded, avatar on the left, centered in the main pane |
| Composer | 960 px max width in the reference, 44 px high, 22 px radius, centered. Its height changes with an eased 300 ms transition. Ours is 760 px so it lines up with the conversation column |
| Command palette | 560 px wide, 14 px radius, 1 px 10% hairline, 70% black backdrop that fades in over 200 ms |
| Motion | 120 ms ease-out for hover color. 200 ms `cubic-bezier(0.22, 1, 0.36, 1)` for layout. 300 ms `cubic-bezier(0.2, 0, 0, 1)` for expand and collapse |
| Status text | "Making progress" uses a highlight that sweeps across muted text (the `text-shimmer` utility) |

**Interactions to reproduce:** the ⌘K palette, ⌘B rail collapse, hover and selected rows, the composer's + menu, context menus, dialogs over a dim backdrop, and overlay settings. Everything should respond within about 120 ms, and panels should ease in over 200 to 300 ms. Respect `prefers-reduced-motion`.

### 5.9 Shell layout (as built)

- **Top bar:** shown with a mission open; New mission has none (5.12). It holds the sidebar toggle, mission title with a chevron beside it (a saved mission's name is renamed in place: click it and it becomes a field in the same spot, outlined with a 1 px hairline, that grows with the text, with the chevron and drone status hidden until you finish; its chevron has the same options as its ⋯ in the sidebar, Rename and Delete; a mission the server has not saved lists its runs to scroll to), drone status (an icon with a status dot, red when the link to the flight server is lost; hover it, or focus or tap it, for a small card with the drone's name, its status beside the same dot, and one sentence on what that means) (there is no SIM, REAL, or LIVE chip). On the right: the safety status (section 5.11), which is quiet unless the drone has been asked to hold, land, or stop, and the live session panel toggle.
- **Settings, Drone and Safety:** Drone has the same Drone | Simulator switch as the start box, one status (Running, Connected, Connecting, Not connected, with what to do), and the readings only while the chosen side answers. On the simulator a Reset row starts it over (a new session with a full battery); the server declines it while a run is going or the drone is in the air, and the reason shows under the group. Safety changes the flight limits (maximum altitude, maximum distance from takeoff, minimum battery for takeoff) from a short menu each; the server holds them to its ranges, checks every plan against them, keeps them across restarts, and refuses a change during a run.
- **Left rail:** "+ New mission" (opens the page in 5.12), "Recent" (with the flight server running, the saved missions, newest first: the one still flying opens live, earlier ones open finished, and an instruction typed in an earlier one continues it (the server makes it current again and re-sends its runs); a new mission is listed under its request until the LLM names it a moment later; a ⋯ menu on each row (Rename, Delete) renames it or deletes it after a confirmation; Settings, General, deletes every mission after the same kind of confirmation; double-clicking a row, or F2, also renames it in place, the row turning a step brighter with the name selected; without a server, nothing is listed; click the label to fold the list away), and Settings. When toggled off it **hides completely** (no icon strip), and the top bar toggle brings it back. Search (⌘K) finds saved missions by name.
- **Live session panel (right):** a 4:3 view, flight stats, and the flight recorder. With the real backend connected, the panel shows the onboard camera during a run; before one, use Test connection's camera preview. Closing the panel pauses the feed. Simulated flights and recordings use the 3D scene with the ground grid, takeoff pad, Tello model, flown trail, and tether. SIM uses `truth.sample` world poses when available. Older and real recordings use the backend's position estimate (`forwardCm`, `rightCm`). Drag orbits and double-click resets the view or retries WebGL. Three.js loads on demand and the model comes from the server's vendored copy. The panel opens automatically when a run starts, except under 1200 px, where it floats over the conversation and would cover the steps and the message box. Closing it by hand sticks until the next run starts.
- **Shortcuts:** ⌘B toggles the left rail and ⌘⌥B toggles the live session panel (Ctrl on other platforms). Only the left rail's state is remembered between visits.

### 5.10 Spacing and sizing

One 4 px grid. New UI should use these values so the layout stays balanced and quiet.

| Item | Value |
|---|---|
| Conversation column | 760 px maximum with 24 px gutters. The thread and the composer share it, so their edges line up whichever panels are open |
| Left rail and live session panel | 280 px and 352 px (22 rem). Both hide completely when toggled off |
| Top bar and panel header | 48 px |
| Controls | 36 px icon buttons, 32 px text buttons, 24 px chips |
| Rows | 36 px in the rail and menus, 40 px for task rows |
| Card inset | 16 px. Every section in a card uses it, and callouts and details line up under the task label (38 px) |
| Gaps | 8 px between rows, 16 px between stats, 24 px between sections in the panel, 32 px between runs |
| Type | Three sizes, set once in `index.css` (`--text-xs/sm/lg`): 13 px for labels and meta, 15 px for text and titles, 20 px for live numbers. This is a point larger than the reference on purpose, because the demo is read from across a room. Paragraphs (callouts, the report, the user's message) use 24 px line height, one-line rows 22 px. One body weight (420) and one emphasis weight (500). Nothing smaller anywhere, chart labels included |
| Radii | 10 px rows, buttons, and tooltips; 14 px cards, menus, popovers, and dialogs; 24 px composer; 6 px for a small control 4 px inside a row; full pills. A shape nested close inside another follows inner = outer − padding: menus have 4 px padding so their 10 px rows run parallel to the 14 px card, and the composer's 32 px round buttons sit 8 px inside its 24 px corners. Shared class strings live in `web/app/src/components/ui/surface.ts`; buttons use `components/ui/button.tsx` |

**Keeping it quiet:**
- A verified, unverified, or pending task shows its icon alone: a filled tick when verified, the same tick outlined when it could not be verified (its tooltip says why, and the report says it once). Words appear only for states that need attention (running, blocked, replaced).
- When a run succeeds its steps fold away behind a "Worked for 4m 29s" line above the answer (a chevron shows on hover, right when folded and down when open); a run that failed or was stopped keeps them open, since its diagnosis is there. "Jump to latest" is a 40 px round button with a down arrow and no text. Opening something in the thread stops the view from following new content, so it is not scrolled away from you.
- The report is one verdict line ("Succeeded · Confirmed by the simulator: within 0.04 m of the planned position, landed."), the agent's summary, and the timings. When the reported outcome and ground truth disagree, "Silent failure" is the headline instead. The plan's DSL is not repeated above the steps.
- A verified task shows just its reading ("82 cm"). "saw X, wanted Y" appears when something is off.
- The chevron on a task shows on hover or focus, and always on touch screens.
- Counts of zero are left out of the report.
- Run details are plain text, not pills. The plan version only shows once the plan has been revised.
- **What was cut in the balance pass (2026-11-11):** the "Understood as" chips (the task rows say the same), the plan version and the fault dot in the run header and task rows (the callout and the fault line already say it), the repeated numbers (stat sub-lines, the chart header values, the diagnosis evidence line), the "Finished in" line and the loop strip once a run is done, the camera status chip and spec label, the replay bar's restart button and recording picker (the left rail picks the recording), and the pre-flight subtitle.
- Safety limits appear where they matter (the limit line on the chart) instead of a separate block.
- The camera is a single row until it is switched on.

**Avoiding the generic AI look:**
- No brand accent. The agent is neutral (white and grey). Color is reserved for state: green, amber, red, and one blue for the safety layer.
- No sparkle or robot icons, no gradients or glows, and no tinted boxes with decorative icons. Notes under a task are plain text with a thin rule on the left.
- Few pills. Status is a dot plus a word, and labels are quiet grey tags.
- Short, plain wording, as an instrument would write it: "No telemetry", "Silent failure. Reported success, but the goal was not met." No cute or reassuring phrases.
- One exception: the text shimmer while an LLM call is in flight, which the reference pack also uses. It is a single class (`text-shimmer`) and easy to remove.

### 5.11 Safety controls

**Decision (project owner):** the safety controls are slash commands in the message box, not buttons in the top bar. Type `/` and a list of drone commands opens above the box, as in the reference screenshot. This replaces the always-visible Hold, Land, and Kill buttons that sections 4 and 5.2 originally called for.

| Command | Does | Needs |
|---|---|---|
| `/hover` | Stop the run and hover. While a run is going its row in the list shows Esc | |
| `/resume` | Fly again after a hover | |
| `/land` | Land now | |
| `/kill` | Cut the motors | **Enter held for 1 second**, or a pointer press held for 1 second. A fill shows the progress, and letting go early cancels |
| **Esc** | Same as `/hover`, from anywhere, even with the message box focused, while a run is going | |

Which commands can run depends on the state the backend reports. Unavailable ones stay in the list, greyed out and marked "not available now", and the arrow keys skip them.

| State | `/hover` | `/resume` | `/land` | `/kill` |
|---|---|---|---|---|
| Normal | yes | | yes | yes |
| Holding | | yes | yes | yes |
| Landing | | | | yes |
| Motors cut | | | | |
| No session | | | | |

**What the top bar still shows.** A quiet status on the right: "Hover requested" while a request waits for an answer, then "Holding", "Landing", or "Emergency stop sent", with its source only when it was not you (such as "stop button"). If a request gets no answer for 2 seconds it says "No response. Use the stop button."

**Rules (unchanged by the move):**
- The UI only sends requests. What is true comes from the backend's `safety.state` event.
- Esc is ignored if a menu or popover already used it to close itself, if it is a key repeat, or while an input method is composing text. **No menu in this app uses Esc**, so while a run is going Esc always means Hold. The slash menu closes by deleting the slash or sending the line.
- With every run finished, Esc does not hold; it only closes what is open. A hold then would send nothing to the drone and just block the next instruction. When the page cannot tell (a saved mission on screen, a lost link) Esc holds. `/hover` always holds.
- With an earlier mission on screen the page does not know the drone's state, so every command is offered and the server decides. A hold in that mission's log is not shown: it is over.
- A run that was stopped says how it left the drone (the message box says what to type next), and is not judged against its plan by the simulator.
- A typed line that starts with `/` is never sent as an instruction. An unknown command, an unavailable command, or `/kill` typed out without the hold each say why nothing happened.

**The trade-off, stated plainly.** A typed command takes longer than a click, and the controls are no longer on screen all the time. In an emergency the fast paths are **Esc** (Hold) and the **physical stop button**, which does not depend on the UI at all. Typing `/` also needs the message box, which exists during a run and after pre-flight, but not on the pre-flight screen (the drone is not flying there).

**No stand-in.** Requests go to the flight server (`web/app/src/commands/live.ts`). Without one, every request is declined with the reason (the server is not running), and the New mission page says so under the message box. On the flight server, hold cancels the run and hovers; `/resume` clears the hold but does not continue the cancelled plan.

**Not built:** an error boundary. An uncaught render error currently blanks the page, so the physical stop button remains the real safeguard.

### 5.12 New mission page

"New mission" in the rail opens a start page and clears the open mission. It is one column with nothing extra:

- **Addresses and loading:** the address bar follows the open mission: `/` is this page and `/c/<id>` is a saved mission, so a mission can be reloaded, bookmarked, and moved through with Back and Forward. A new live mission takes its address once its first run opens it. While a mission loads, the chat area shows one centered loading circle (still with reduced motion) and the right panel is hidden. On desktop, an open panel keeps its space so the loader stays centered in the chat column. The title and sidebar selection already show the new mission.
- **No top bar:** the page looks the same whether the server flies the simulator or the drone. A lost or weak drone link, a lost flight server, and a stop that was asked for are said in one line under the box, only while they last; a hold adds "Type /resume to fly again." The same line says when an earlier mission is still running (with Open, to go back to it) or has left the drone in the air ("Type /land to land it.").
- The start box is two rows: the text on top, and underneath the plus button, a pill-shaped Drone | Simulator switch (it shows what the flight server is flying, and switches it), the planning model's name, and send. On Simulator nothing sits under the box. Choosing Drone connects the server to it, with no restart: one line under the box says "Connecting to the drone…", then "Real drone. Clear the area." and Test connection, or "Drone not connected. Turn it on and join its Wi-Fi.", and it keeps trying, so joining the Wi-Fi is enough. Nothing moves when it connects, and plans on the drone still wait for approval. The server refuses to switch while a run is going or the drone is airborne; the page keeps the choice and it takes effect after landing.
- A plain heading, "What should the drone do?" (28 px, the one place the type scale goes above 20), over the instruction box, centered in the conversation column.
- **Quick flights** underneath, only when the flight server is live: three ready prompts for a demo, simple, medium and complex, each a job people really give a small indoor drone: look around (climb and turn a full circle), sweep and return (a pass over a strip, then home) and inspect the corners (a 2 m square with a 2 s stop at each corner), each sent exactly as if typed, with the model and side chosen in the box, so the LLM plans it and the agent verifies it. Each row shows the prompt word for word.
- The live session panel and the safety controls are hidden or disabled until a run exists. The live panel opens by itself when a run starts (not under 1200 px), and closes again on "New mission".

**The instruction box** sends a `run.start` request, and in a mission the same box sends `user.message`: the answer to a question, or the next instruction once the run is done. Each run started here opens a new mission, even if "New mission" was chosen while another was still flying. Enter sends and Shift+Enter adds a line. If the request is declined, the text stays and the reason shows underneath until the situation it was about changes. With the replay stand-in, an instruction that matches a recording starts it (case, punctuation, and "90°" versus "90 degrees" are ignored; the LLM-replan recording wins a tie). Anything else says that no live drone is connected, and a steering message says the run is a recording.

**Not built yet:** the strategy, fault, and model selectors on the box (the start request uses LLM replan), file attachments, and voice input.

### 5.13 Pre-flight

The first thing "New mission" shows is the pre-flight gate. Nothing can start until all eight checks pass.

| Check | Reported by the backend as |
|---|---|
| Mac to Pi link, Pi to drone link, LLM reachable, telemetry fresh | pass, with a latency or age |
| Battery | pass, with the level |
| Safety limits set | pass, with the limits |
| Hardware stop button | pass once the physical button has been pressed (simulated in SIM) |
| **Flight area clear** | pass only after a **person confirms it** in the UI |

- The list shows each check as waiting, checking (spinner), passed, or failed, with a count ("7 of 8 passed"). The UI never decides that a check passed. It only shows the backend's `preflight.check` events.
- "Confirm area is clear" is the one action, and it stays off until every automatic check has passed.
- **The gate is enforced in the request path, not by hiding buttons.** A `run.start` request is refused with "Pre-flight checks are not complete." until all eight pass. If a check fails later, the gate comes back.
- Once everything has passed the gate shrinks to one line ("Pre-flight passed"), and the checks stay a click away.
- With no backend there is no pre-flight: the checks come only from the flight server.

## 6. Backend contract and stack

### 6.1 What the UI needs from any backend (Decided as constraints; implementation Open: D13)

- An **ordered event stream** the UI can render: plan created, task started, safety verdict, command result, telemetry sample, verification result, diagnosis, replan, run finished. It must support replay.
- **Hold, Land and Kill reach the drone without passing through the LLM or agent code.**
- **One drone interface** implemented by both sim and real.
- **Every LLM call records** model, effort, latency and token counts.
- **Strategy, fault, and model are run configuration**, not separate code paths.
- A sim backend with **no hardware dependencies**, so it runs on the Mac.
- A separate sim **ground-truth** channel alongside the degraded **telemetry** channel the agent sees. Faults (delay, drop, partial, noise) are seeded and wrap the drone interface, so scenarios are repeatable and agent code is identical.

Deferred until a headless spike (one scenario, three strategies, no UI): the agent loop (hand-written or a framework), process layout, transport (WebSocket or SSE), and simulator details. A small custom kinematic simulator is probably enough, since there are four actions and three state variables.

### 6.2 Frontend (Decided: D14)

**Scaffolded in `web/app/` on 2026-11-11** (see `web/app/README.md`): React 19, TypeScript, Vite 8, Tailwind v4, shadcn/ui (Radix, Nova preset, system fonts instead of Geist), Zustand, Vitest, Oxlint (the Vite template's default, used instead of ESLint), pnpm. The **Run view** is built (thread, run card, task rows with expandable details, safety, diagnosis and correction callouts, status line and Observe/Verify/Diagnose/Correct strip, final report with the silent-failure banner) and is driven by fixture replay. The top bar, the left rail, the **live session panel** (camera placeholder, stats, flight recorder), and the **safety controls** (slash commands and Esc) and the **pre-flight gate** are built too (sections 5.9 to 5.13). The Compare view is not built, Settings and Search are still placeholders, and requests go to a replay stand-in, not a backend. Node 24 is pinned in `.node-version`. Reference notes are in `docs/ui-reference/`; the original screenshots are not included in this checkout.

- **React, TypeScript, Vite, Tailwind, shadcn/ui.** TypeScript pays off because the event protocol is a discriminated union. No SSR is needed, so skip Next.js.
- State is a **reducer over the event stream**. That gives replay and deterministic tests for free.
- Minimal dependencies: React, Vite, Tailwind, Radix and shadcn, lucide, cmdk, optionally Zustand. No chart library (a small SVG recorder is enough). No Vercel AI SDK, CopilotKit, or assistant-ui (they assume a different protocol).
- Build the UI **against recorded event fixtures** before the live backend exists.
- Serve the built frontend from the Pi so demo day needs no Node dev server.
- Rejected: Streamlit, Gradio (too limited for polish and real-time control), ROS 2, MQTT, Redis (overkill for one drone and one Pi). MCP (the proposal's reference [4]) adds a process boundary with no benefit here.

## 7. Agent and model

### 7.1 Agent shape

The LLM plans at task level and returns structured output from a fixed action set: takeoff, land, rotate left or right, ascend, descend, hover and report status, abort. Forward and back are optional and marked unverified. The expected state is **derived by code** from the requested action, never supplied by the LLM. The verifier compares telemetry with it, classifies the deviation, and returns structured feedback to the agent. The agent then corrects, replans the remaining tasks, or reports failure within a retry limit.

### 7.2 Model choice (Decided: D8)

The demo uses whichever tested model has the highest measured success rate. Claude Fable 5.2 (`claude-fable-5-2`) is a candidate. The API reference describes it as the most capable widely released model for demanding reasoning and long-horizon agentic work. That is not the same as being best at short drone plans, so the bake-off decides.

Facts from the API reference (cached 2026-11-03; re-check before relying on them):

- Thinking is always on and cannot be disabled. Control depth with effort. The reference suggests starting at `high`, but plans here are short, so include `low` and `medium` in the sweep and treat **model × effort** as a variable.
- Sampling parameters such as temperature are rejected on current models, so variance cannot be pinned. Use repeated trials and report spread, and use a response cache for the demo.
- Forced tool choice is rejected. Use structured outputs or strict tool schemas for the plan.
- Handle `stop_reason: "refusal"` as a UI state. Server-side fallbacks can swap in another model on refusal, so log them or disable them in benchmark runs.
- No Priority Tier for Fable 5.2, so overload or 429 during the demo is possible. Plan retries and the fallback ladder.
- Fast mode: up to 2.5× output speed at 2× price ($16 / $80 per MTok vs. $8 / $40). Test for the live demo only.
- Prices: Sonnet 5.5 ($2 / $10) is about 4× cheaper per token, Haiku 5.5 ($0.10 / $0.50) about 80× cheaper. Thinking tokens are billed as output.

### 7.3 Bake-off protocol

- **Scenarios:** the proposal's fault types plus at least two where judgment matters.
- **Strategies:** all three. At least 10 trials each.
- **Log:** success rate, replans, p50 and p95 latency per LLM call, tokens and cost.
- **Selection rule:** highest success among models under a latency ceiling you choose (for example, a replan under about 10 s), with consistency as the tie-breaker.
- Freeze the model, then rehearse at least 10 consecutive real flights.

### 7.4 Report angle

Strong planners may saturate the easy scenarios, since failures come from the environment and not the plan. The interesting question is whether **feedback closes the gap for a smaller model** (for example, Haiku 5.5 with feedback vs. Fable 5.2 open-loop).

### 7.5 Experimental design and the rule-based baseline (Decided: D12)

**Conditions:** (1) Open-loop. (2) Verify + abort, used in experiments only to isolate the effect of detection. (3) **Rule-based** = verify + residual correction. (4) **LLM replan** = verify + an LLM-chosen correction.

**Only the recovery policy differs.** All conditions share the plan (generated once per trial and run under every condition), the fault seed, the safety layer, the verifier (tolerances and settling window), and the retry cap (2). The LLM is called for the initial plan and on a deviation or safety rejection only. Verified steps proceed without it.

**Rule-based policy** (a case table, frozen before testing):

| Verifier feedback | Rule action |
|---|---|
| Nothing changed after the settling window (suspected loss) | Resend the original command once |
| Partial progress | Issue the signed residual (for example rotate +32°) |
| Overshoot | Issue the opposite residual |
| Telemetry stale or inconsistent | Wait up to a timeout, then hold and land |
| Retry cap reached, or the safety layer rejects an action | Land and report failure |

A blind "retry the same command" policy was rejected as the baseline because it overshoots on partial execution (58° + 90°). The safety layer **rejects** unsafe commands and does not clamp them, so each strategy decides what to do next.

**Scenarios:** the proposal's fault types (normal, command delay, command loss, incomplete execution, telemetry delay or noise) plus two judgment scenarios with no rule case: **limit conflict** ("go up 2 m" with a 1.5 m limit) and **persistent failure of an independent step** (an action never executes, but the remaining steps are safe).

**Protocol:** freeze the rule policy, tolerances, and prompts before the evaluation. Tune on dev scenarios and report on a separate test set. Repeat each trial enough times to report spread.

**Hypotheses (not measurements; confirm in sim):**

| Condition | Loss | Delay | Partial | Noise | Limit conflict | Persistent failure |
|---|---|---|---|---|---|---|
| Verify + abort | aborts | depends on the wait window | aborts | false-alarm risk | aborts | aborts |
| Rule-based | recovers | recovers if it waits | recovers | fine with a filter | aborts | aborts |
| LLM replan | recovers | recovers | recovers | depends | adapts the plan | skips independent steps |

**Reporting:** expect rule-based and LLM to tie on the simple faults, with rules faster. The LLM's expected edge is generality and plan repair, not speed or simple recovery. Completion time includes LLM latency. Verification accuracy is a property of the shared verifier, so report it once for the conditions that verify.

## 8. Demo plan (draft)

**Suggested flow (5 to 10 minutes):**
1. Pre-flight screen (30 s), including the physical button press.
2. Normal real flight under Verify + replan: every task verified.
3. Real flight with an injected fault, if D10 is adopted: diagnose, correct, verified.
4. Sim Compare view. Segment A, partial rotation: open-loop fails silently, rule-based and LLM both recover. Segment B, limit conflict: the rule-based lane lands and reports, and the LLM adapts.
5. One free-text instruction at the end. An unsupported or unsafe request ("fly forward 10 m") is rejected live by the safety layer.
6. Batch results table from the experiments.

**Scenarios:** 1 Normal, 2 Command loss, 3 Partial rotation, 4 Delay, 5 Limit conflict, 6 Persistent failure, 7 Low battery. Telemetry noise is sim-only. The wireframes show a subset.

**Fallback ladder** (one click, badge shows the active rung):
1. Live LLM + real drone.
2. Cached LLM responses + real drone.
3. Live LLM + sim.
4. Replay of a recorded real flight.

## 9. Scope

**Must have:** Run view, Compare view (if D11), scenario launcher and strategy selector, state panel and flight recorder, safety bar and SIM/REAL badge, pre-flight screen, link strip, per-run summary, replay.

**Should have:** ⌘K palette, presentation mode, batch results page, camera tab.

**Cut:** light theme, accounts, a polished history sidebar, manual flight controls, forward/back path tracking and maps, 3D visualization, multi-drone, voice input, Docker, mobile layout.

## 10. Notes on the proposal

- **Baseline fairness (D12), resolved.** The rule-based strategy is a competent policy (residual correction, same retry cap), so a tie with the LLM on the simple faults is likely and legitimate. The LLM's expected value is generality and plan repair on judgment scenarios, not speed or simple recovery. See 7.5.
- **Verification accuracy on the real drone is circular.** Telemetry is both the verifier's input and the reference. Use an external reference (video or a measured result) or restrict that metric to simulation.
- **LLM nondeterminism.** Repeated trials per scenario and strategy, with spread reported. The live demo shows one trial next to the batch table.
- **Safety on in all strategies** (see 4.1).

## 11. Risks

| Risk | Mitigation |
|---|---|
| 2.4 GHz interference in a full classroom | Ethernet or 5 GHz for every other link, T3U off USB 3, rehearse in the real room |
| LLM latency or overload during the demo | Effort and fast mode tested in the bake-off, retries, cached responses, fallback ladder |
| Tello auto-lands during a long replan | Pi keeps the link alive, UI shows "hovering, replanning" |
| Network misrouting (Tello as default route) | Never-default on the drone connection, checked in pre-flight |
| Pi driver breaks after an update | Frozen image, spare SD card, no upgrades before the demo |
| Hover drift on a plain floor | Patterned mat, rehearsal |
| Battery runs low | Spare battery, battery gate in pre-flight |
| Drone close to the audience | Tape square, low altitude cap, rotate and up/down only, physical stop button held by the safety operator |
| Whether a second process can command the Tello | Verify on hardware early |
| Station mode (`ap` command) behaves differently than expected | Only needed if the second-adapter plan fails; verify before relying on it |
| A competent rule-based baseline ties with the LLM on simple faults | Judgment scenarios, honest reporting, emphasize generality (see 7.5) |

## 12. Open questions and next steps

**Open questions:**
1. Where does the agent run: Pi (leaning) or Mac? (D9)
2. Inject safe faults on the real drone? (D10)
3. Is the Compare view the demo centerpiece? (D11)
4. Does the Mac have a USB-C Ethernet adapter? Is the T3U the drone link?

**Suggested next steps, once the open items are settled:**
1. Define the **event contract** (names and fields, as a design document).
2. Specify the **safety state machine** and pre-flight checks.
3. Write the **scenario suite** and the bake-off plan.
4. Run the headless spike, then build the UI against recorded fixtures.
