# Flight server

The Python server that plans, checks and flies. To install and start it with the web page, see the
[project README](../README.md#try-it).

## Start

`./start.sh` in the project folder starts the server and the web page. To run the server alone, from this folder:

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m drone_harness
```

It listens on <http://127.0.0.1:8766> and starts in the simulator. Both commands take these options (`--help` lists the rest):

| Option | What it does |
|---|---|
| `--drone` | Start on the real drone |
| `--approve`, `--no-approve` | Always, or never, ask before flying the plan of a request |
| `--strategy` | What to do when a step fails (see [below](#how-a-request-is-flown)) |
| `--max-height`, `--max-radius`, `--speed` | Flight limits in m, m and cm/s, instead of the saved ones |

Model keys from **Settings, Models** are kept in `providers.json`, which git ignores. Add Ollama as itself, not under Other,
or long prompts are cut short without a warning.

## Flying the real drone

Read [how to stop it](../README.md#fly-a-real-drone) first. For a planned test, follow
[real-drone-tests.md](../docs/real-drone-tests.md).

- After `/kill`, restart the server. Ctrl+C in the terminal tries to land the drone first.
- If the drone does not answer after a Wi-Fi drop, switch it off and on.
- If a takeoff gets no reply and the drone is still on the ground after 5 seconds, the command may be sent once
  more. Stay back until the page says that the step failed.
- A new plan after a failed step waits up to 2 minutes for your approval, unless **Approve replans** is off.
- Keep **Show live camera** off when you fly with mission pads. Pad readings sometimes stopped while the video was on.

## Flight limits

Change these in **Settings, Safety** while the drone is on the ground. The simulator asks for approval only
with `--approve`.

| Setting | Default | Range |
|---|---|---|
| Maximum altitude | 2.5 m | 1–6.5 m |
| Maximum distance from takeoff | 5 m | 1–10 m |
| Minimum battery for takeoff | 20% | 10–90% |
| Land at battery | 10% | 10–50%, below the takeoff minimum |
| Speed | 50 cm/s | 10–100 cm/s |
| Allow flips | off | |
| Approve first plan, Approve replans | on | |

## Flight commands

Units are metres, degrees and seconds. `/dsl` in the message box flies a plan without an LLM.

| Command | Does |
|---|---|
| `tk(h)` | Take off and go to `h` m (default 1) |
| `ld` | Land |
| `rtl` | Fly back to the estimated takeoff point and land |
| `mf(d)` `mb(d)` `ml(d)` `mr(d)` | Forward, back, left, right |
| `mu(d)` `md(d)` | Up, down |
| `go(f,r,u)` | Straight line: forward, right, up |
| `tcw(a)` `tccw(a)` | Turn right, turn left |
| `o` | Face the takeoff heading |
| `hv(s)` | Hover |
| `sq(s)` `sqccw(s)` | Square, clockwise or counter-clockwise |
| `crc(r)` `crcccw(r)` `circlen(r,n)` | Circle, or a circle with `n` sides |
| `find(a)` `find(a,b,c)` | Turn until the camera sees `a`, or else `b` or `c` |
| `near` `near(h)` | Fly up to what `find` found; `h` is how tall it is |
| `flip(f\|b\|l\|r)` | Flip, if allowed, from 50% battery |
| `l("text")` | Message to you |
| `4{mf(1);tcw(90);};` | Repeat 4 times |

## How a request is flown

1. The LLM writes a plan, or asks you a question.
2. Code flies the plan on paper. If it breaks a limit or does not match your words, it goes back to the LLM.
3. On the real drone, you approve the plan.
4. After each step, code checks the height (within 0.2 m) or the heading (within 8°), and corrects the step once.
5. If the step still fails, `--strategy` decides:

| Strategy | What happens |
|---|---|
| `llm_replan` (default) | The LLM plans the rest from the sensor readings, at most twice |
| `rule_based` | The plan stops and the drone hovers. In the simulator, a step is first corrected up to three times |
| `open_loop` | Nothing is checked in flight (simulator only) |

Each run is saved in `runtime/runs/<session>/`.

### Mission pads

Without mission pads, the TT cannot measure how far it flew forward or sideways. To use them, print pads 1 to 4 and lay them in
a square with every rocket pointing the same way: 2 ahead of 1, 3 to the right of 2, 4 to the right of 1. Turn them on and set
the gap between their edges in **Settings, General**. A move is measured only if it starts and ends close over a pad. In the
simulator, the drone also looks for a pad that it has lost.

## Finding things with the camera

Install it from this folder while you have internet. The second line downloads the YOLO model:

```bash
uv pip install --python .venv/bin/python -e ".[vision]"
.venv/bin/python -m drone_harness.vision
```

`find` turns the drone 45° at a time. YOLO26 finds the right kind of thing, and an LLM says which one is yours: DeepSeek, or
Qwen 3.5 2B in Ollama if DeepSeek does not answer. For Qwen, run `ollama pull qwen3.5:2b-q4_K_M`, then open
**Settings, Models** once. Without either, a search may stop at the wrong one. The 80 kinds of things are in `vision/things.py`.

`near` flies at most 2 m, in short moves, and stops about 1 m from the thing. It judges the distance by how tall the thing
looks, so say its height if you know it: "Get closer, it is 25 cm tall". It stops if it sees a person in the way, but
**it does not see walls or furniture**. Keep the way clear and a finger on Esc.

Check the distance before the first flight, with the motors off and the server stopped. Hold the drone 1 m and then 2 m from
the thing, and compare with a tape measure:

```bash
.venv/bin/python -m drone_harness.vision distance bottle --tall 0.25
```

## Tests

```bash
.venv/bin/python -m pytest
```

The tests need no network and no drone. How to run the evaluation, and how flights are graded, is in
[evaluation.md](../docs/evaluation.md).

The HTTP endpoints are listed at the top of `api/server.py`, and the events in
[event-contract.md](../docs/event-contract.md).
