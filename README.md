<p align="center">
  <img src="docs/images/banner.webp" alt="Drone Harness: a red RoboMaster TT seen from above on a blue grid (AI-edited photo)" width="100%">
</p>

# Drone Harness

English | [繁體中文](docs/README.zh-TW.md)

**Say what you want in plain words, and the drone flies it.** An LLM writes the flight plan. The code checks that it is
safe, then reads the drone's sensors after every step to see if it worked.

It flies a DJI RoboMaster TT. No drone? Try it in the simulator, a furnished 3D room.

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>"Take off to 1 m, turn right 90 degrees, then land"</b></p>
      <img src="docs/images/demo1-turn.webp" alt="The drone takes off, turns right and lands, while the web page checks each step" width="100%">
      <p>It checks each step before the next one: 96 cm high, turned 88°.</p>
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>"Find my coke bottle, get closer, and land"</b></p>
      <img src="docs/images/demo2-find-coke.webp" alt="The drone sees the green tea, keeps turning, finds the Coke and lands" width="100%">
      <p>It sees the green tea first, says no, and keeps turning until it finds the Coke.</p>
    </td>
  </tr>
</table>

Real flights, shown at 2x speed.

## What it can do

- **Understand plain words.** Type a request in the web page. You see the plan before the drone moves.
- **Refuse unsafe plans.** A plan that leaves the flight area never takes off. On the real drone, you approve each plan.
- **Notice mistakes.** If a turn is too short or a command gets lost, it corrects the step. If that fails, the LLM writes a
  new plan while the drone hovers.
- **Find things.** It looks around with its camera and can tell your bottle from another one.
- **Use the LLM you like.** DeepSeek, OpenAI, Google Gemini, OpenRouter, or a local model with Ollama or LM Studio.

## No drone? Use the simulator

The simulated drone flies in a 3D living room and has its own camera. The web page, the plans and the flight limits are the
same as for the real drone.

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>The room</b></p>
      <img src="docs/images/simulator-room.webp" alt="The simulator's living room: a couch, tables, chairs, two windows and a landing mat, with a red bottle on the left and a blue one at the back" width="100%">
      <p>The blue bottle is beside the couch, and a red one is on the desk. There are also a backpack, apples and a clock to
      find.</p>
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>"Find my blue bottle", "Get closer", "Land"</b></p>
      <img src="docs/images/simulator-find.webp" alt="The simulated drone sees the red bottle, keeps turning, finds the blue one, flies up to it and lands" width="100%">
      <p>It sees the red bottle first, says no, and finds the blue one. Then it flies from 2.2 m to 1.1 m away. Shown at 3x
      speed.</p>
    </td>
  </tr>
</table>

You can test new requests here before a real flight. But a real drone is less exact, and the simulated one flies through
walls and furniture. The room needs the camera search (see below); without it, the drone flies over an empty grid.

## Try it

You need macOS, Linux, or Windows with WSL, and also [uv](https://docs.astral.sh/uv/), [Node 24](https://nodejs.org) and
[pnpm 10](https://pnpm.io/installation).

```bash
git clone https://github.com/kongesque/drone-harness.git
cd drone-harness
./start.sh
```

The first start installs the packages. Then open <http://127.0.0.1:5173> and choose **Simulator** in the message box.

**Without an LLM,** type a plan yourself. This one takes off, flies a square and lands:

```text
/dsl tk(1);sq(1);ld;
```

**With plain words,** first add an LLM in **Settings, Models**. A cloud model needs an API key. A local model needs no key:
install [Ollama](https://ollama.com) and run `ollama pull gemma4:e4b-it-qat` (6 GB). Then type, for example:

```text
Take off, fly a square with 1 m sides, then land
```

**To find things,** install the camera search. It needs some gigabytes. Then start again:

```bash
uv pip install --python server/.venv/bin/python -e "server[vision]"
```

The simulator now shows the 3D room. Type "Find my blue bottle." and, when it is found, "Get closer."

## Fly a real drone

1. Clear the area around the drone.
2. Turn on the RoboMaster TT and join its Wi-Fi (`RMTT-xxxxxx` or `TELLO-xxxxxx`).
3. Choose **Drone** on the web page and wait until it is connected.
4. Type a request, read the plan, and press **Approve plan**.

A cloud LLM needs the internet while your computer is on the drone's Wi-Fi, so use a second network, or a local model. If the
page does not find the drone on macOS, allow the terminal under Privacy & Security, Local Network.

**Know how to stop it before you fly:**

| To stop | What happens |
|---|---|
| Esc | The drone stops and hovers |
| `/land` | The drone lands |
| `/kill`, then hold Enter for 1 second | The motors stop at once. A flying drone falls |

If the Wi-Fi drops, none of these can reach the drone. It then lands by itself after about 15 seconds. So fly low, over
clear space.

By default it flies at most 2.5 m high and 5 m from the start, and it does not take off below 20% battery. You can change this
in **Settings, Safety**.

## How it works

![The LLM writes the plan, the laptop checks it and flies step by step, the drone sends back readings](docs/images/architecture-en.png)

1. **Plan.** The LLM turns your request into a short plan. If the request is not clear, it asks you.
2. **Check.** The code checks every step against the flight limits, and compares the plan with your words. If something is
   missing, such as the landing, the LLM must write it again.
3. **Fly.** The drone flies one step. The code then reads its height and heading.
4. **Correct.** If a step is wrong, a fixed rule corrects it. If it is still wrong, the LLM gets the readings and writes a
   new plan.

**Finding things.** YOLO26 runs on your computer and finds every bottle. The LLM then looks at the picture and says which
one is yours.

**Why the LLM is safe to use here.** It never controls the drone directly. It can only write a plan with a few simple
commands, and the code reads each one:

| Command | What it does |
|---|---|
| `tk(1)` `ld` `rtl` | Take off to 1 m, land, return to the start and land |
| `mf(1)` `mb(1)` `ml(1)` `mr(1)` | Move forward, back, left, right, in metres |
| `mu(0.5)` `md(0.5)` | Go up, go down |
| `tcw(90)` `tccw(90)` | Turn right, turn left, in degrees |
| `hv(5)` | Hover for 5 seconds |
| `sq(1)` `crc(1)` | Fly a square or a circle |
| `4{mf(1);tcw(90)}` | Repeat 4 times |
| `find(coke bottle)` `near` | Turn until the camera sees it, then fly up to it |

More detail is in [docs/architecture.md](docs/architecture.md).

## How well it works

| Test | Where | Passed |
|---|---|:---:|
| Write a correct plan for a new request | Not flown | 58 / 60 |
| Recover from a lost command, or a turn or climb that was too short | Simulator | 78 / 80 |
| Find the right thing | Simulator | 46 / 48 |
| Hover, or turn 90° | Real drone | 9 / 10 |
| Fly forward 1 m and stop within 30 cm | Real drone | 1 / 5 |
| Find the right bottle | Real drone | 9 / 11 |

For the last row there were 17 flights. Six are not counted: 4 had a battery or connection problem, and 2 were stopped by
hand.

**Do you need an LLM to fly a drone?** To understand a request, it helps a lot: a program that only looks for keywords got 46
of the 60 plans right. To fix a mistake, not in these tests: simple rules recovered just as often as rules with the LLM.

**Which model?** The same 75 commands, three times each in the simulator:

| Model | Correct flights |
|---|:---:|
| DeepSeek Flash (cloud) | 99% |
| Qwen 3.5 9B | 97% |
| Gemma 4 E4B | 95% |
| Granite 4.1 8B | 93% |
| Qwen 3.5 2B | 84% |
| Gemma 4 E2B | 83% |
| Qwen 3.5 0.8B | 62% |

How the simulator tests were done, with more results and limits: [docs/evaluation.md](docs/evaluation.md). The first planned
test on the real drone was 30 flights, and 15 passed. Every one is in
[docs/real-drone-flights.csv](docs/real-drone-flights.csv).

## What it cannot do yet

- **Measure distance.** The TT cannot tell how far it flew sideways or forward. The code marks such a step as
  "unverified" and cannot correct it: in the simulator, 0 of 40 flights with this mistake recovered.
- **Avoid obstacles.** It stops for a person in its way when it flies up to something, but it does not see walls or furniture.
- **Find everything.** YOLO26 knows 80 kinds of things. In the tests it looked only for bottles and a backpack.

## Work on the code

The server is Python. The web page is React and TypeScript. The tests need no drone and no LLM. Run `./start.sh` once first:

```bash
(cd server && uv pip install --python .venv/bin/python -e ".[dev]" && .venv/bin/python -m pytest)
(cd web/app && pnpm test)
```

| Read this | For |
|---|---|
| [server/README.md](server/README.md) | Flight commands, limits, real drone and API |
| [web/app/README.md](web/app/README.md) | The web page |
| [docs/evaluation.md](docs/evaluation.md) | How to run the simulator tests |
| [docs/real-drone-tests.md](docs/real-drone-tests.md) | How to test on the real drone |
| [docs/simulator.md](docs/simulator.md) | The simulator and its 3D room |
| [docs/real-tt-simulator.md](docs/real-tt-simulator.md) | A second simulator, fitted to real flight logs |

Ideas and bug reports are welcome as issues. For a change, open a pull request to `main`, and test it in the simulator first.

## Credits

The flight commands, the planner design and the 75 test commands come from
[Talk-to-Fly](https://github.com/jackm-morgan/Talk-to-Fly). `find` and `near` are new here. The drone connection uses
[DJITelloPy](https://github.com/damiafuentes/DJITelloPy), and the camera search uses
[Ultralytics YOLO26](https://github.com/ultralytics/ultralytics).

This started as a master's project by two students. An AI coding assistant (Claude Code) helped write the code and documents.

## License

[MIT](LICENSE). Some files belong to other people and keep their own terms, and the optional camera search installs YOLO26,
which is AGPL-3.0. See [docs/third-party-notices.md](docs/third-party-notices.md).
