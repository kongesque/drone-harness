![Drone Harness: a red RoboMaster TT seen from above on a blue grid (AI-edited photo)](docs/images/banner.webp)

English | [繁體中文](README.zh-TW.md)

**Say what you want in plain words. An LLM writes the flight plan, code checks that it is safe,
and every step is checked against the drone's own sensors.**

A natural-language flight harness for the DJI RoboMaster TT and its simulator, built as a
master's final project.

- **Plans are checked before they fly.** A plan outside the flight limits is refused, and on the
  real drone you approve the plan before takeoff.
- **Every step is checked.** Height, heading and mission pads are read back and compared with
  what the step should have done.
- **Failures are handled.** Fixed rules correct or resend a step. If that is not enough, the LLM
  writes a new plan, which passes the same check and, on the real drone, your approval
  (Settings can turn that off).
- **It finds things with its camera.** "Find my blue bottle" turns the drone until it sees one, and
  "Get closer" flies up to it. Tried only in the simulator so far.
- **Everything is visible.** A React web UI shows planning, approval, each step and telemetry live.
- **No drone needed to try it.** The same driver interface runs a simulator.

## Results

### Real drone: 30 recorded flights (2026-12-25)

| Test | Passed | What happened |
|---|---|---|
| Take off, hover, land | 5 / 5 | Height 80–97 cm |
| Turn right 90° | 4 / 5 | 86–90°; one takeoff got no reply |
| Forward 1 m, without mission pads | 1 / 5 | 30–64 cm from the mark in the three flights measured |
| Square over four mission pads | 0 / 5 | The 6 sides that could be measured were 64–74 cm |
| Turn cut short on purpose, rules only | 0 / 5 | The 4 tests that ran through stopped safely at 71–72° |
| The same, with LLM replanning | 5 / 5 | Ended at 87–89° |

On the real drone the rules correct a step once, so the LLM flights had more tries: this shows
that replanning works on hardware, not that it beats the rules. The short turn was caused on
purpose, and the code was fixed three times during the session. Every flight is in
[docs/real-drone-flights.csv](docs/real-drone-flights.csv), and what counts as a pass is in the
[test guide](docs/real-drone-tests.md). The TT first flew with this harness on 2026-12-20.

### Simulator

240 flights for each method, with the same faults, replanning with DeepSeek:

| | No checking | Rules | Rules + LLM replanning |
|---|---|---|---|
| Flown correctly, with faults | 120 / 240 | 193 / 240 | 193 / 240 |
| Found a way around a box it did not know of | 0 / 48 | 48 / 48 | 46 / 48 |
| Did what the request said to do if blocked | 0 / 40 | 8 / 40 | 38 / 40 |

The fixed rules cannot read a request. In a later test the LLM read it **once** and the rules then
flew: 40 / 40, and 39 / 40 with new wordings ([details](docs/fair-baseline.md)).

**In short: fixed rules were enough for errors the drone can measure. The LLM was needed to
understand the request; in these tests it did not need to be asked again in flight.**

Checking has limits. With noisy readings it did worse than not checking (35 against 40 of 40),
and no method can correct a sideways move that nothing measures.

For writing the plan itself (75 scenarios, three times each), DeepSeek with the harness's context
was right in 99% of flights, and the six local models in 62% to 97%.

### Finding things with the camera (simulator)

"Find my blue bottle" becomes `find(blue bottle)`. The drone turns on the spot, YOLO looks for a bottle,
and DeepSeek checks the picture, so a red one is passed by. "Get closer" flies up to it and stops
about 1.1 to 1.35 m away.

This was scored on a blind test: 24 simulated rooms, two flights each, written by one AI, reviewed by
another, and never shown to the one that improved the harness.

| Flights done right, planned by DeepSeek | Before the improvement | After |
|---|---|---|
| YOLO, with DeepSeek checking the picture | 32 / 48 | 46 / 48 |
| YOLO alone | 24 / 48 | 42 / 48 |

It is a small test, with one room photo and three things to place in it, and `find` has not flown on
the real drone. Method, all scores and limits: [docs/evaluation.md](docs/evaluation.md#object-search).

## What the real drone taught us

| Problem | State |
|---|---|
| It landed by itself while the software still thought it was flying | Fixed: on the ground with its motors off for 3 s now counts as landed |
| A takeoff sometimes got no reply (2 of 30 flights) | It is sent once more after 5 s if the drone never began. The cause is not proven |
| Mission pad readings got lost | Not solved. A move that could not be measured is marked, not guessed |
| Without pads the TT cannot measure distance | Not solved. The step is marked unverified |

## Run it

Needs [uv](https://docs.astral.sh/uv/), Node 24, pnpm 10.28.2 and zsh (macOS/Linux, or WSL on Windows).

```bash
# terminal 1: flight server (simulator)
cd server && ./scripts/start-sim.command
```

### Start the web UI

```bash
# terminal 2: web UI
cd web/app && pnpm install && pnpm dev
```

Open <http://localhost:5173> and type `/dsl tk(1);sq(1);ld;` (take off, fly a square, land).

For plain-English commands, open **Settings, Models** and add a provider with its API key. A local
model needs no key: see
[server/README.md](server/README.md#quick-start).

### Try the camera search

It needs PyTorch (some gigabytes), and a DeepSeek key saved in **Settings, Models**. It flies a simulated drone with a
camera in a simulated room:

```bash
# terminal 1: flight server with a simulated camera
cd server
uv pip install --python .venv/bin/python -e ".[vision]"
.venv/bin/python -m drone_harness.vision                                  # downloads YOLO, once
.venv/bin/python -m drone_harness.realsim serve --scene find-blue-bottle  # port 8767

# terminal 2: web UI
cd web/app && FLIGHT_SERVER_URL=http://127.0.0.1:8767 pnpm dev
```

Type "Find my blue bottle." and, once it has found it, "Get closer." More in
[server/README.md](server/README.md#finding-things-with-the-camera).

## How it works

```
your words → LLM plan → limit check → your approval → fly a step → check the sensors
                ↑                                                        │
                └──── new plan, if the rules cannot put it right ────────┘
```

The planning loop, the execution loop and the feedback between runs are in
[ARCHITECTURE.md](ARCHITECTURE.md).

## Test

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

## Evaluation

Flies 75 [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly) scenarios
(simple, compound, complex) in the simulator and grades each flight, and compares how strategies
cope with simulated faults. It runs from the terminal, with no server or web UI. DeepSeek models
need the key saved in **Settings, Models**; local models need [Ollama](https://ollama.com) running.

```bash
cd server
.venv/bin/python -m drone_harness.eval models --quick                  # local models: check 3 scenarios
.venv/bin/python -m drone_harness.eval models                          # local models: 75 × 3, in three settings
.venv/bin/python -m drone_harness.eval models --models deepseek-flash  # the same with DeepSeek
.venv/bin/python -m drone_harness.eval feedback                        # the fault experiment
```

Results are in `server/runtime/models/` and `server/runtime/feedback/<time>/`; the tables are in
their `summary.md`. A stopped `models` run goes on when the command is run again; for `feedback`,
add `--out <its folder>`. See [docs/evaluation.md](docs/evaluation.md).

## Rules

- Use the simulator. Fly the real drone only when you've both agreed to.
- Don't commit `providers.json` or API keys.
- Work on a branch and open a PR to `main`.

## Team

A team of two. I did the web UI, the backend and the real-drone flights. My teammate did the model
tests, benchmarks and evaluation.

The flight language, the planner design and the 75 evaluation scenarios are based on
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly)
([notices](THIRD-PARTY-NOTICES.md)).

## More

- [ARCHITECTURE.md](ARCHITECTURE.md): planning, execution and feedback loops
- [server/README.md](server/README.md): flight DSL, safety limits, real drone, API
- [web/app/README.md](web/app/README.md): UI code structure
- [docs/real-drone-tests.md](docs/real-drone-tests.md): test guide for the real drone
- [docs/real-tt-simulator.md](docs/real-tt-simulator.md): a simulator fitted to the real TT's flight logs
- [docs/real-drone-flights.csv](docs/real-drone-flights.csv): the 30 recorded flights
- [docs/fair-baseline.md](docs/fair-baseline.md): the LLM reading a request once, against replanning
- [docs/proposal.md](docs/proposal.md): what the project is trying to prove
- [PROGRESS.md](PROGRESS.md): what is done and what is still open

## License

[MIT](LICENSE). Some files belong to other people and keep their own terms: see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
