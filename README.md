# Drone Harness

English | [繁體中文](docs/README.zh-TW.md)

Fly a DJI RoboMaster TT by typing what you want. An LLM writes the flight plan, and code checks it before takeoff and after
every step. There is also a simulator, so you do not need a drone.

| "Take off to 1 m, turn right 90 degrees, then land" | "Find my coke bottle, get closer, and land" |
|---|---|
| ![The drone takes off, turns right and lands](docs/images/demo1-turn.webp) | ![The drone passes the green tea, finds the Coke and lands](docs/images/demo2-find-coke.webp) |

Real flights, at 2x speed.

## Try it

You need macOS, Linux or WSL, with [uv](https://docs.astral.sh/uv/), [Node 24](https://nodejs.org) and
[pnpm 10](https://pnpm.io/installation).

```bash
git clone https://github.com/kongesque/drone-harness.git
cd drone-harness
./start.sh
```

Open <http://127.0.0.1:5173> and choose **Simulator**. This plan needs no LLM:

```text
/dsl tk(1);sq(1);ld;
```

To type plain words, add a model in **Settings, Models**: a cloud model with an API key, or a local one with
[Ollama](https://ollama.com) (`ollama pull gemma4:e4b-it-qat`, 6 GB).

To find things with the camera, install the vision extra (some gigabytes) and start again. The simulator then shows a 3D room
where you can try "Find my blue bottle".

```bash
uv pip install --python server/.venv/bin/python -e "server[vision]"
```

## Fly a real drone

1. Clear the area around the drone.
2. Turn it on and join its Wi-Fi (`RMTT-xxxxxx` or `TELLO-xxxxxx`).
3. Choose **Drone** on the web page.
4. Type a request, read the plan, and press **Approve plan**.

A cloud model needs a second internet connection, because the drone's Wi-Fi has none.

Know how to stop it before you fly:

| To stop | What happens |
|---|---|
| Esc | The drone hovers |
| `/land` | The drone lands |
| `/kill`, then hold Enter for 1 second | The motors stop, and a flying drone falls |

If the Wi-Fi drops, none of these work. The drone lands by itself after about 15 seconds. Fly low, over clear space.

## How it works

1. The LLM turns your request into a short plan, such as `tk(1);tcw(90);ld;`. It never controls the drone directly.
2. Code checks the plan against the flight limits and your words. On the real drone, you approve it.
3. The drone flies one step, and code reads its height and heading.
4. If a step went wrong, a fixed rule corrects it. If that fails, the LLM writes a new plan while the drone hovers.

To find things, YOLO26 looks for the right kind of object, and an LLM says which one is yours.

## Results

| Test | Where | Passed |
|---|---|:---:|
| Write a correct plan for a new request | Not flown | 58 / 60 |
| Recover from a lost command, or a turn or climb that was too short | Simulator | 78 / 80 |
| Find the right thing | Simulator | 46 / 48 |
| Hover, or turn 90° | Real drone | 9 / 10 |
| Fly forward 1 m and stop within 30 cm | Real drone | 1 / 5 |
| Find the right bottle | Real drone | 9 / 11 |

The last row leaves out 6 of 17 flights: 4 had a battery or connection problem, and 2 were stopped by hand. The first planned
test on the real drone was [30 flights](docs/real-drone-flights.csv), and 15 passed.

The LLM helps to understand requests: a keyword program got 46 of the 60 plans right. In these tests it did not help to
fix mistakes: simple rules alone recovered just as often. More results, and a comparison of seven models, are in
[docs/evaluation.md](docs/evaluation.md).

## Limits

- Without printed mission pads, the TT cannot measure how far it flew forward or sideways, so the code cannot correct it.
- It does not see walls or furniture.
- It can find 80 kinds of things. Only bottles and a backpack were tested.

## Documents

- [Server](server/README.md): flight commands, settings and tests
- [Web page](web/app/README.md)
- [Architecture](docs/architecture.md)
- [Simulator](docs/simulator.md)
- [Real drone tests](docs/real-drone-tests.md)

## Credits

The flight commands, planner design and 75 test commands come from [Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly).
The drone connection uses [DJITelloPy](https://github.com/damiafuentes/DJITelloPy), and the camera search uses
[Ultralytics YOLO26](https://github.com/ultralytics/ultralytics).

This started as a master's project by two students. Claude Code helped write the code and documents.

[MIT](LICENSE). YOLO26 is AGPL-3.0, and some files keep [their own terms](docs/third-party-notices.md).
