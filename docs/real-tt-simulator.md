# Real-TT simulator

A second simulator, fitted to our own RoboMaster TT's flight logs. The [first simulator](simulator.md)
is a clean motion model: every command arrives, every reply comes back, and a 1 m move flies 1 m. The
real TT does none of that reliably. This one answers late, overshoots its takeoff, stops turns a few
degrees short, flies moves short and to one side, stops sending pad readings for seconds over a pad in
plain view, loses state packets in bursts, and drops commands and replies as often as ours did. The
flight server drives it through the real-drone path (`TelloDriver` with `kind="tt"`, djitellopy's calls
and error messages), so every real-drone check, resend and recovery runs as it does on the hardware.

It can't make the TT steadier. What it does is show which failures the *software* could survive, on
your desk, without a battery or a flight area. Scenes (below) set up the room and the conditions, so a
demo can be rehearsed in the setup it will be flown in.

To show the project, or to try a camera search on the web page, use the first simulator: it has a
[3D room](simulator.md#the-room-and-its-camera), and it is the Simulator in the page's switch. Use this one, from the
command line, to test how the software copes with a drone that misbehaves.

Code: `server/src/drone_harness/realsim/`. Profile: `realsim/tt_profile.json`. Scenes: `realsim/scenes/`.

## What it rests on

The flight server writes `state.csv` (every state packet, about 10 a second, labelled with the run and
step) only for the real drone. The fit reads all of them:

| | |
|---|---|
| Sessions / runs | 33 / 83, on December 21, 22 and 25, 2026 |
| State packets | 22,594 (27.3 minutes airborne) |
| Takeoffs / turns / moves / landings sent | 77 / 47 / 79 / 53 (74 takeoffs measured) |
| Tape measurements | 3 (stage D, `docs/real-drone-flights.csv`) |
| Pad-measured moves | 27 |
| New pad readings over a pad | 835 (355 s in view) |

Folders the simulator writes carry a `SIMULATED` file and are never read as real flights.

## What it models

Measured from the logs (median, unless said otherwise):

| Behaviour | Real TT |
|---|---|
| Takeoff | lifts off after 1.1 s, climbs 72 cm/s, peaks 88 cm (80–117), settles at 78 cm, "ok" after 7.0 s (3.7–9.1); command lost 2 of 77 |
| Turn | 60 °/s, full rate within 1–2 packets (260 °/s²), stops ~3° short; reply lost 5 of 47, command lost 1 of 47 |
| Move | each move's time drawn from real moves of the same length and speed setting (0.7 m at 30 cm/s: 2.2–3.3 s; 1 m: 4.1–5.8 s); flies 0.94× the distance asked (pads and tape); forward/back moves end ~6 cm to the right; 1 m moves on the tape flew 0.19–0.89 m; reply lost 3 of 79, command lost 3 of 79 |
| Move speed setting | two groups: 30 cm/s (December 22 and 25) and the old default of 50 (December 21 before about 22:00, 3 dm/s readings) |
| Land | starts after 0.9 s, 45 cm/s; command lost 1 of 53 |
| Hover | wobbles 2.6 cm (τ 0.5 s) from steady hovers over a pad; height wander drawn per flight (sd 0.0–2.7 cm, median 1.0); the ToF reads whole cm and moves smoothly (72% of packets read the same as the one before); no yaw drift |
| `h` | 10 cm steps, 4–63 cm below the ToF (median 21); negative after landing |
| `vgx`/`vgy` | in the frame of the heading reported as 0, both signs reversed, cut down to whole dm/s; a move reads the speed the TT believes it flies, not the distance it really covers |
| Pads | a new reading every 0.4 s, within ~25 cm of the centre at 80 cm; the last reading held ~5.2 s after the pad is lost |
| Pad stalls | after 2.0% of new readings the next one doesn't come for 1.2 s or more, the pad in plain view; about half last over 2.2 s (a survival curve; 9 of 15 were cut short by the drone flying off). Per day: 1.2% (Dec 21), 2.1% (Dec 22), 2.5% (Dec 25) |
| Packets | sent every 0.1 s, up to 0.07 s late, 6% never arrive; the ground station shows the newest that has arrived |
| Bad link spells | 2.6 a minute airborne: the packets stop for 0.4–2 s (median 0.5), and a flight command in a spell is lost 3.3× as often (13 of 127 near a gap, 4 of 129 not) |
| Battery | ~0.47 % a second in flight; Settings' limits and the TT's own low-voltage landing |
| Link | 15 s without a command and it lands itself; ToF missing 0.5% of readings |

A rate seen fewer than 20 times (climbs: 5) uses all flight commands pooled. Random draws come from the
measured samples, not from fitted normal curves, so the odd cases (a 117 cm takeoff peak, a 0.19 m "1 m"
move, a move reply 6.6 s after it stopped) come up as often as they did.

### What changed on 2026-12-26

A review of the first version against the raw logs found these, all fixed:

- **The check compared unlike things.** The 1 m move times mixed moves at 50 cm/s (December 21) with
  those at 30; the turn rate included 18° turns that never reach full speed; the distance ratio and the
  side drift mixed 0.2 m moves with 0.7 m ones; pad checks included single-pad moves. Each measurement now
  compares like with like.
- **16 of 74 takeoffs were not read**: when the run's next segment began already flying, the reply was
  missed. The takeoff numbers now rest on 74, not 58.
- **Packets every 0.115 s** made a 60 °/s turn read 7° a row. Now 0.1 s, with the measured lateness.
- **ToF noise.** White noise on the ToF made it rough, which made the land delay read early and the hover
  spread narrow. The real ToF is smooth; the noise is gone and the height wander is drawn per flight.
- **Yaw flicker.** Real yaw almost never changes in a hover (6 of 744 packets); the yaw noise is gone.
- **Hover wobble of 6 cm** came from the 2–3 s after a move, when the TT still drifts (about 20 cm²/s).
  Steady hovers wobble 2.6 cm; the drift after a move is in the move errors.
- **Pad-measured move errors counted the pad's own noise** (about 4 cm) a second time. They are pulled
  toward their mean by that much now.
- **Turn acceleration** was fitted with 100 °/s², traded against the stop short. The real turn reaches full
  rate in 1–2 packets: 260 °/s² from the start of real turns.
- **A short move read slow.** A 1 m move that really flew 0.4 m read 1 dm/s or less. The TT reports what
  it believes: the four real 1 m moves at 30 cm/s all read 1–3 dm/s for 4.1–5.8 s while the tape measured
  0.19–0.89 m.
- **Drift showed as speed** (a profile with hover drift, such as one fitted to fewer days, had about 9 cm/s
  of noise in `vgx`). The drift is kept apart from the commanded motion now.

New behaviours, each found in the logs first: pad stalls, bursty packets and bad link spells, the two speed
groups, raised surfaces under the path (two December 21 flights crossed a ~40 cm step: the ToF dropped,
`h` did not), and a tired battery (one "error Low voltage land" at 58%, December 21).

## Scenes

A scene sets the room and the conditions: pads, pad layout, pad stalls, the link, the battery, boxes on
the floor, and the plan. List them with `scenes`:

| Scene | What it sets | Rests on |
|---|---|---|
| `demo-square` | pads 1–4, 50 cm gap, `tk(0.8)` and a 0.7 m square, video off | measured; video off = the best day's stall rate (assumption) |
| `demo-square-video` | the same with the live camera open | video on = the worst day's stall rate (assumption) |
| `dec25` | that day's lost commands (lowest) and pad stalls (highest) | measured |
| `bad-link` | December 21's link: ~9% of flight commands lost | measured |
| `perfect-link` | no lost commands, replies or packet gaps | the software alone |
| `pad-turned` | pad 3 turned 30°, past the 20° tolerance | as pad 1 at 40° on December 21 |
| `wrong-pad-gap` | pads at 60 cm while Settings says 50 | mechanics only, not flown for real |
| `box-on-path` | a 40 cm box 0.5–1.0 m ahead | two December 21 flights |
| `low-battery` | starts at 33% | measured drain |
| `tired-battery` | refuses with "Low voltage land" below 58% | one real case: how often is unknown |
| `find-backpack` | a furnished room seen by a simulated camera, a backpack behind the drone, a bottle on the desk ahead | a photo, and assumptions: see below |
| `find-bottle` | the same without the backpack | as above |
| `find-nothing` | the same with neither | as above |
| `find-blue-bottle` | the same room with a red bottle on the desk ahead and a blue one on the bedside table behind | as above; the red one is the blue one's photo in another colour |

A scene is a JSON file; every knob is optional, and anything left out stays as measured (all days pooled).
The knobs are documented in `realsim/scenes.py`. Pass a preset name or a path:

```json
{
  "about": "Our classroom: pads at 50 cm, a 30 cm step 1.5 m ahead, December 25's link.",
  "plan": "tk(0.8);mf(0.7);mr(0.7);mb(0.7);ml(0.7);ld;",
  "pads": true, "pad_gap_m": 0.5, "video": false, "link": "20261225", "battery": 90,
  "floor": [{"x": 1.5, "y": 0.0, "w": 0.6, "d": 0.4, "h": 0.3}]
}
```

`pad_stalls` and `link` take `"measured"`, a day (`"20261222"`), or a number times the measured rate.

## The simulated camera

A scene with a `room` has a front camera (`realsim/room.py`): a 360° photo of a room with cut-out photos of things
in it, drawn from the drone's true place, height and heading and sent as H.264 over UDP, as the TT sends it. The
server decodes it and YOLO has to recognise the things: nothing tells it the answer. So `find` can be flown whole, with
late pictures, a slow video start, turns that stop short and lost replies:

```bash
.venv/bin/python -m drone_harness.realsim fly --scene find-backpack --times 4 --jobs 4
.venv/bin/python -m drone_harness.realsim serve --scene find-backpack   # with the web UI
```

Eight flights on December 26, 2026 with the measured link failures (`find-backpack` and `find-bottle`, 4 each): all found
the right thing and faced it within 4° of its true direction. The backpack took 23–42 s in the air, the bottle, which
needs the whole circle, 41–55 s. In 19 earlier ones, 2 stopped at the takeoff, whose climb is not sent again when the
reply is lost.

`fly` has no LLM, so it takes the first bottle for "blue bottle". `serve` asks DeepSeek, as with the drone. Six flights that
way on December 27, 2026 (`find-blue-bottle` 4, `find-backpack` and `find-bottle` 1 each) all ended right: the red bottle was
passed by for the blue one, the blue one for a red or green one, and each of the 10 yes-or-no answers was correct.

`near` was flown there too on December 27, 2026. With the bottle's true height, the distance it told was within 8 cm of the
true one at every stop, and it ended 1.0 to 1.2 m away. With the usual height, 22 cm for a bottle of 25, it says about 0.15 m
less than it is, and so stops a little earlier. The simulated camera has just the view and tilt that the distance is worked out with, so on the drone it
will be less exact: measure it with the motors off first ([server/README.md](../server/README.md)).

These say that the software works, not how well YOLO sees in your room. The pictures are cleaner than the TT's: no
blur, no noise, no lost packets. The 55° view and the 10° downward tilt are assumed from published figures for the Tello, and
the 0.25 s delay is a guess.

## Does it behave like the real TT?

`python -m drone_harness.realsim check` flies the December 25 test stages (B–F, with their settings) 10
times each, measures the simulated logs with the same code as the real ones, and compares. Before: the
first version, as the check measured it then. After: this version, run on 2026-12-26 (`report.md`):

| Measurement | Real | After | KS before | KS after |
|---|---|---|---|---|
| Takeoff: lift-off (s) | 1.1 [1.0–1.4] | 1.2 [1.0–1.4] | 0.32 | 0.15 |
| Takeoff: climb speed (cm/s) | 72 [58–80] | 73 [58–86] | 0.23 | 0.18 |
| Takeoff: highest point (cm) | 88 [84–104] | 87 [82–104] | 0.09 | 0.11 |
| Takeoff: height at "ok" (cm) | 78 [75–83] | 80 [75–84] | 0.09 | 0.24 |
| Takeoff: time to "ok" (s) | 7.0 [5.2–8.9] | 7.1 [5.9–9.0] | 0.21 | 0.17 |
| `h` below the ToF (cm) | 21 [11–51] | 23 [13–49] | 0.14 | 0.10 |
| Turn ≥ 45°: yaw rate (°/s) | 60 [51–60] | 60 [60–60] | 0.45 * | 0.33 |
| Turn: stops short by (°) | 3.0 [0.1–4.9] | 3.0 [0.8–5.2] | 0.16 | 0.16 |
| Turn: first degree to 50 °/s (s) | 0.0 [0.0–0.2] | 0.1 [0.0–0.2] | – | 0.39 |
| Move 0.7 m at 30 cm/s: time (s) | 2.7 [2.3–3.3] | 2.5 [2.3–3.1] | 0.37 | 0.34 |
| Move 1 m at 30 cm/s: time (s) | 4.7 [4.0–6.2] | 4.9 [3.9–5.8] | 0.49 * | 0.25 |
| Move: top reported speed (dm/s) | 2 [1–3] | 2 [1–2] | 0.14 | 0.11 |
| Move 0.7 m: flown / asked (pads) | 1.00 [0.87–1.11] | 1.01 [0.78–1.15] | 0.34 * | 0.30 |
| Forward/back 0.7 m: ends right by (m) | 0.05 [-0.07–0.12] | 0.04 [-0.07–0.11] | 0.18 * | 0.26 |
| Move 1 m: flown (tape / truth) (m) | 0.70 [0.19–0.89] | 0.71 [0.40–0.88] | – | 0.33 |
| Land: delay (s) | 0.9 [0.8–1.1] | 0.9 [0.8–1.1] | 0.42 | 0.38 |
| Land: descent speed (cm/s) | 45 [40–50] | 44 [37–52] | 0.27 | 0.18 |
| Hover: height wander (sd) (cm) | 1.0 [0.5–2.3] | 0.7 [0.4–1.7] | 0.48 | 0.47 |
| Hover: ToF change per packet (cm) | 0 [0–1] | 0 [0–1] | – | 0.17 |
| Pads: stall length (s) | 1.8 [1.2–8.0] | 2.2 [1.2–6.6] | – | 0.20 |
| Battery: drain (%/s) | 0.47 [0.09–0.52] | 0.48 [0.15–0.59] | 0.19 | 0.21 |

Median [10th–90th percentile]. KS is the Kolmogorov-Smirnov distance (0 the same, 1 no overlap). *: the
first version measured this on a mix (all turns; 1 m moves at both speeds; 0.2–1 m moves), so its KS is
not like for like. What KS chance allows depends on the counts: about 0.25 for the takeoff rows (50–75 a
side), 0.3–0.4 for turns, 0.7 m moves and landings, over 0.5 where a side has under 15. KS moves by about
0.1 between two runs of the same code. Three rows are past the 5% level in this run: the land delay (0.38
against 0.31; 0.22 and 0.27 in two earlier runs, and the times come in 0.1 s steps), the turn start (0.39
against 0.38: the simulator's turns often show their first degree a packet later), and the ToF change per
packet (0.17 against 0.09, though its 600 packets come from 20 hovers, not 600 independent draws). The
hover spread (0.47, 9 simulated hovers) is within chance but still the weakest match.

| Rate | Real | After | p |
|---|---|---|---|
| Pad stall after a new reading | 1.8% (15/835) | 1.3% (6/464) | 0.65 |
| 0.7 m moves measured by the pads | 65% (17/26) | 56% (14/25) | 0.57 |
| Turn log rows with two late packets | 19% (63/336) | 7% (12/170) | <0.01 |
| Packet gaps of 0.4 s+ a minute airborne | 3.5 | 3.0 | – |

p: Fisher's exact test, under 0.05 a real difference. The late packets are the one: a single drone on a
clean logger gives 16% with the same settings, so the gap is most likely the check flying 16 drones in one
Python process, which delays the loggers. It doesn't change what the flight server sees much.

| Stage | Real (Dec 25) | Before | After | Old simulator |
|---|---|---|---|---|
| B: hover 0.8–1.2 m and land | 5/5 | 8/10 | 7/10 | 10/10 |
| C: turn ends at 82–98° | 4/5 | 9/10 | 10/10 | 10/10 |
| D: land within 0.3 m of the mark 1 m ahead | 1/4 | 3/10 | 5/10 | 10/10 |
| E: all four sides measured by the pads | 0/5 | 5/10 | 1/10 | 10/10 |
| F: turn cut short by the test fault (expected to fail) | 0/5 | 0/10 | 0/10 | 10/10 |

E was the big gap: the first version passed half the E flights, the real drone none. With pad stalls and
bursty packets, it passes 1–2 of 10. No stage's difference from the real flights is significant (p ≥ 0.33),
but 5 real flights a stage can only show large differences.

### Held out: fitted on December 21–22, checked on December 25

`fit --days 20261221,20261222` then `check --profile … --real-days 20261225`: can the first two days
predict the third? Mostly:

- Takeoff, landing, `h`, the hover spread, reported speed, 0.7 m move times, pad stalls (1.3% against
  2.3%, p 0.30) and late packets (p 0.23) all within chance. Stages B, C, E and F: p ≥ 0.51.
- **Stage D is not predicted** (9/10 against 1/4, p 0.04). December 21–22 have no tape measurements, and
  the pads only measured 0.2–0.7 m moves (0.94×), so the 1 m under-flight the tape found on December 25
  (0.70 m) can't be learned from them. The 1 m move time at 30 cm/s isn't either (3.9 s against 4.7, KS
  0.78): no 1 m move was flown at that speed before December 25.
- The December 25 turns sometimes overshot (to -5°); the earlier turns never did (KS 0.48, past the 0.45
  chance level). The ToF also moved less per packet on December 25 than on the earlier days (KS 0.31).

So the parts the earlier days measured carry over; what they never measured doesn't.

## What it found for the demo

The `demo-square` scene, 20 flights each (`fly --scene … --times 20`):

| Setup | Completed | All 4 sides measured by the pads |
|---|---|---|
| `tk(0.8)`, video off | 15/20 | 10/20 |
| `tk(0.8)`, video on (assumed worst-day stalls) | 15/20 | 8/20 |
| `tk(1)`, video off | 16/20 | – |
| `tk(0.8)`, no lost commands or replies | 19/20 | – |

Every failure, video off, was one command that got no reply: a pad centring `go 0 0 h 30 mN` (2) or a
0.7 m move (3; in one the pads show it never moved). One landing reply was lost too, but the server
noticed the drone had landed. With video on it was the same mix (1 `go`, 4 moves); with `tk(1)`, the
extra `up` once and a `go` three times. With the link perfect, one
flight in 20 still failed: a move reply 6.6 s after the move stopped (seen once in 38 real moves), past
the driver's 10 s wait.

So for Tuesday:

1. **The link is most of the risk.** Every failure was one command without a reply. The flight server doesn't resend
   a move or a centring `go` that got no reply; climbs and turns are resent once when telemetry shows they
   never began. A resend when the pads show the drone never moved (under ~0.2 m) would cover most of these.
   Try it here first: change the flight code, rerun `fly --scene demo-square --times 20`, compare.
2. **Video on or off makes little difference here**, but that is because the simulator only knows video
   through the day-to-day spread of pad stalls (1.2–2.5%). If video really makes the TT lose the pad, as I
   suspected on December 22, it is worse than this. Fly with the camera off.
3. **`tk(1)` or `tk(0.8)`**: no difference in 20 flights (16 against 15). `tk(1)` sends an extra `up`
   after takeoff, one more command to lose.
4. **Expect about 3 in 4 flights to complete and half to show all four pads**, on December 25's link.

## Use

From `server/`, with the real logs in the main checkout's `server/runtime/runs`:

```bash
# Fit the profile again after new real flights (it ships fitted).
.venv/bin/python -m drone_harness.realsim fit --runs runtime/runs --tape ../docs/real-drone-flights.csv

# Fly a plan 20 times and see what went wrong (-v: every step and every lost packet).
.venv/bin/python -m drone_harness.realsim fly --plan 'tk(0.8);tcw(90);ld;' --times 20 -v
.venv/bin/python -m drone_harness.realsim fly --stage E --times 10 --jobs 10

# Rehearse the demo in its scene (the scene's plan, unless --plan or --stage is given).
.venv/bin/python -m drone_harness.realsim scenes
.venv/bin/python -m drone_harness.realsim fly --scene demo-square --times 20 --jobs 10
.venv/bin/python -m drone_harness.realsim fly --scene path/to/classroom.json --plan 'tk(0.8);mf(1);ld;'

# Harsher link: lost commands and replies at twice the measured rates (0 turns them off).
.venv/bin/python -m drone_harness.realsim fly --stage E --failures 2

# Compare with the real flights (add --baseline for the old simulator's column).
.venv/bin/python -m drone_harness.realsim check --runs runtime/runs --times 10 --jobs 16

# Held out: fit on two days, compare with the third.
.venv/bin/python -m drone_harness.realsim fit --runs runtime/runs --days 20261221,20261222 --out /tmp/p.json
.venv/bin/python -m drone_harness.realsim check --runs runtime/runs --profile /tmp/p.json --real-days 20261225

# Rehearse in the web UI: the normal server in Drone mode, with this simulator as the drone.
.venv/bin/python -m drone_harness.realsim serve --scene demo-square   # port 8767
# then, from web/app/:
FLIGHT_SERVER_URL=http://127.0.0.1:8767 pnpm dev
```

Flights run in real time (each one is one simulated drone on its own thread), so `--jobs` sets how many
fly at once. Results and logs go to `server/runtime/realsim/`. `serve` keeps its chats, limits and logs in
`server/runtime/realsim-ui/`, starting from a copy of the real Settings, and leaves port 8766 to the real
server. A scene's battery is used unless `--battery` is given. `check --scene` flies the stages in a
scene; the comparison is then with other conditions, and the report says so.

## Limits

- **Video is not measured.** The logs don't record when live video was on. The `video` knob uses the
  worst or best day's pad-stall rate as a stand-in.
- **Long pad stalls are partly assumed.** 9 of 15 stalls were cut short by the drone flying off, so past
  2.2 s the length comes from an assumed tail (10 s on average). Two stalls ran on until the landing.
- **Horizontal drift is only partly known.** The TT can't measure where it is without a pad, so drift
  comes from pad readings (windows of up to ~6 s) and 3 tape measurements. The drift in the seconds after
  a move is folded into the move errors. A long flight off the pads may drift more than this shows.
- **Most link losses are from December 21** (11 of 17), before later driver fixes. Use `--scene dec25`
  or `--failures` to try lower rates. The bad-spell timing is from all days pooled.
- **Gaps over 2 s are invisible.** The flight server's logger skips rows when telemetry is more than 2 s
  stale, so the longest packet gaps are not in the data.
- **1 m moves at 30 cm/s rest on 4 flights**, and 1 m distances on 3 tape measurements.
- **Battery sag under load is not modelled**, and the tired battery is one case.
- **The late-packet share** reads low in `check` (16 drones in one process); see above.
- **One drone, one room, one floor.** The fit is for our TT on our pads, under our lights.
