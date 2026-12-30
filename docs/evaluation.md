# Running the final evaluation

Everything here flies in the simulator. Both experiments show their progress, write results as
they go, and can continue after a stop: `models` when the same command is run again, `feedback`
with `--out <its folder>`.

## Local models, on the Windows computer

You need Windows 11, about 30 GB of free disk space, and an NVIDIA GPU with 8 GB.

1. Install [Ollama](https://ollama.com/download/windows) and start it. Do not update it until all
   runs are finished.
2. Install uv: open PowerShell and run `winget install --id=astral-sh.uv -e`.
3. Download the project's `eval-v2` version as a zip from GitHub (Tags, `eval-v2`, zip) and
   extract it to a short path such as `C:\drone-harness`.
4. Close games, browsers and other programs that use the GPU.
5. Double-click `server\scripts\run-models.bat`.

It downloads six models (26 GB), checks each one on three scenarios, and then flies the full
suite: 75 scenarios × 3, in three plan settings. That is 675 flights per model. Leave the computer on and plugged in. The window shows the time left.

| You see | Do this |
|---|---|
| `95% on the GPU` or more | Good |
| Less than 95% | It works but is slow. Close other programs and start again |
| `PROBLEM:` | Send a photo of the window. Models without a problem still run |
| `fail` in the quick check | Nothing: a wrong plan is a result |
| `Send this file now:` | Send that zip. The rest keeps running |

To stop, press Ctrl+C once and wait. Double-click the file again to go on. Do not change or move
the files in `server\runtime\models` in between.

Options go after the file name in a terminal, for example `run-models.bat --quick` for only the
check, or `run-models.bat --models qwen3.5:9b-q4_K_M` for one model.

On macOS and Linux, from `server/` with the [setup](../server/README.md) done:
`.venv/bin/python -m drone_harness.eval models`.

## DeepSeek

Add DeepSeek with its API key in the web UI (**Settings, Models**) once. Then, from `server/`:

```bash
.venv/bin/python -m drone_harness.eval models --models deepseek-flash   # the reference model
.venv/bin/python -m drone_harness.eval feedback                         # the feedback experiment
```

Results go to `server/runtime/models/` and `server/runtime/feedback/<time>/`; each has a
`summary.md` with the tables. To go on with a stopped feedback run, name its folder with `--out`.
To put the local results in the same table, extract their zips into `server/runtime/models/` and run
the first command again.

To grade a finished model run again from its stored ground truth, without flying:

```bash
.venv/bin/python -m drone_harness.eval regrade runtime/models/<model>/harness
```

## Tuning commands

The harness is never tuned on the 75 scenarios. `server/scripts/tuning/` has three other sets of
commands with their own reference plans: `development.json` (100) to choose between variants,
`validation.json` (93), written before any tuning and used only for totals, and `check.json` (42),
written later as a fresh set for the changes after that. From `server/`:

```bash
.venv/bin/python scripts/tune-planning.py --model ollama/qwen3.5:2b-q4_K_M --set validation
```

It plans each command with the harness and with its planner alone, and grades the plan without flying it, which
takes minutes; `--fly` flies it. Both gave the same grade for 279 of 280 plans.

`new.txt` holds 30 commands written once the harness was finished, as a last check on requests nobody tuned it for.
Another AI (GPT-6.3 Astra) wrote them without seeing the project, and a second one reviewed them. The
project's author approved the list before seeing a result, and it was saved before any model flew it. Check the lines, then fly them in all three settings:

```bash
.venv/bin/python scripts/tune-planning.py --set new --check
.venv/bin/python scripts/tune-planning.py --set new --fly --model deepseek-flash
```

## Object search

`find` and `near` have a test of their own, `server/scripts/eval-find.py`, with two sets. Each has
commands, graded on the plan, and simulated rooms, which are flown.

| Set | In `server/scripts/tuning/` | Used for |
|---|---|---|
| Development | `find-development/` (120 commands, 24 rooms) | Improving the harness: look at what fails, change, run again |
| Blind | `find-blind/` (60 commands, 24 rooms) | The score. Run on the harness before the changes and after them |

An AI (Gemini Neon) wrote both without seeing the project; about 20 items of the development set were then replaced. Another (GPT-6.3 Astra) reviewed the blind set, also without
seeing the project, and corrected 21 commands and 10 rooms. The project's author approved it before any model planned or
flew it. The one who improved the harness (Claude Opus 5.6) worked with the development set and was told neither what is
in the blind set nor how the harness did on it. The harness was not changed between the blind test and this table.

From `server/`, with the `vision` extra installed:

```bash
.venv/bin/python scripts/eval-find.py check   tuning/find-development
.venv/bin/python scripts/eval-find.py plans   tuning/find-development --model deepseek-flash
.venv/bin/python scripts/eval-find.py flights tuning/find-development --model deepseek-flash --seeds 2
```

**How it is graded.** The limits were set before the first result.

| | Right when |
|---|---|
| A plan | It has the steps of a reference plan, and `find` names the right kinds in the right order and keeps what the request says of their looks. A request that cannot be done needs a question |
| A search | The simulator shows the drone facing the thing, within 10° |
| Flying up to it | It stops 0.8 to 1.4 m from the thing |
| Nothing to find | It does not say it found it, and stays within 0.5 m |
| All flights | It is on the floor, or in the air, as the request and the harness's own rules want |

### Results on the blind set

Before is commit `26e0eb8`, after is `347271d`.

Flights with DeepSeek, 24 rooms × 2. Each is flown twice: YOLO alone, and with DeepSeek checking the picture.

| | YOLO alone, before | after | With the picture check, before | after |
|---|---|---|---|---|
| Find it | 6/10 | 9/10 | 8/10 | 10/10 |
| Fly up to it | 4/12 | 10/12 | 3/12 | 12/12 |
| Something like it is also there | 6/10 | 7/10 | 7/10 | 10/10 |
| It is not there | 4/8 | 8/8 | 8/8 | 7/8 |
| Else look for another thing | 4/8 | 8/8 | 6/8 | 7/8 |
| **All** | **24/48** | **42/48** | **32/48** | **46/48** |

With the check, 9 rooms went better than before, 2 worse and 13 the same (exact sign test over rooms, p = 0.07); with YOLO
alone 11 better, 2 worse (p = 0.02). The median time to find the thing, in flights right both times, went from 27.4 to
24.7 s with the check, and from 24.5 to 26.2 s without. The two failures left: the drone said rightly that there was no
red bottle, but then asked a question and hovered instead of landing; and a turn was refused twice by the simulated drone
on the way to the thing, after which the LLM asked whether to land.

Plans for the 60 commands. DeepSeek planned them three times, the local models once.

| Model | One try, before | after | With feedback, before | after |
|---|---|---|---|---|
| DeepSeek | 56, 54, 54 | 54, 55, 56 | 57, 57, 57 | 58, 59, 58 |
| Gemma 4 E4B | 48 | 48 | 55 | 58 |
| Qwen 3.5 9B | 40 | 40 | 48 | 52 |
| Granite 4.1 8B | 33 | 33 | 44 | 45 |
| Qwen 3.5 2B | 28 | 29 | 33 | 42 |
| Gemma 4 E2B | 36 | 36 | 42 | 41 |
| Qwen 3.5 0.8B | 30 | 28 | 32 | 33 |

One try stayed about the same, so the gain comes from the feedback: the harness now also sends back plans that leave out
what the thing looks like, and asks when a request cannot be done.

The 75 Talk-to-Fly scenarios, planned but not flown with the camera on, did not change for DeepSeek (146/150 both times)
and Gemma 4 E2B (59/75), and Qwen 3.5 2B went from 64 to 62 of 75 in one run. The full model comparison above is of
version `eval-v2`, which has no object search, and was not repeated.

On the development set, flights with the check went from 34 to 46 of 48. That is no score: the harness was improved on it.

**Know when reading these**

- It is all in the simulator: one photo of a hotel room, and three things that can be put in it (a backpack, a blue and a
  red bottle). Both sets use them, so the rooms of the blind set are new layouts and requests and not new things. How well
  it does in another room, and on the real drone, is not measured.
- No radio command is lost on purpose here; the feedback experiment does that.
- 24 rooms are a small sample. The two flights of one room are alike and do not count as two rooms.
- The harness refuses one right plan of the blind set (`looks-05`, "between the windows"). This was known before the
  improvement, was left as it was because it came from the blind set, and counts as wrong.
- The grader is strict: a plan that flies back by hand where the reference has `rtl` counts as wrong (`followup-05`).
- The blind set is used now. The next change to the harness needs a new one for its score.

## What is measured

**Models.** The 75 Talk-to-Fly scenarios at TT scale, three times each, without faults, thinking off, in
three settings. Drone Harness adds two layers to a plain LLM, context and feedback, and each setting
adds one of them, so the table shows what each layer brings.

| Setting | Folder | What the model gets | What happens to its plan |
|---|---|---|---|
| Plain LLM | `plain` | A basic prompt, with the drone's state and the earlier commands as raw data | One try, flown as written |
| LLM + Context | `context` | The same facts worked out in words by code, solved examples, and the task to write the parts of the request before the plan | One try, flown as written |
| LLM + Context + Feedback | `harness` | The same as LLM + Context | Compared with the request and sent back with the reason when something is wrong; replanning when a step fails |

Feedback here is feedback to the LLM. In all three, a plan outside the flight limits is never flown, and the executor checks each step.
The plain prompt is the project's planner from before it was tuned, and stays as it is.
Three repeats are enough because the models run at temperature 0 and nearly repeat themselves: they
show how steady a model is, and do not count as new commands: the 95% interval is that of 75 scenarios, not of
225 flights. `summary.md` also says in how many scenarios each layer did better or worse than without it, with an
exact sign test. Runs that differ in code version, repeats or limits are marked as not to be compared. The main score needs both the Talk-to-Fly
requirements (totals such as height, path length and turn) and a flown path that follows a reference plan in order, within
0.3 m and 108° of heading. All lengths are half of Talk-to-Fly's, to fit indoors. Empty and unreadable replies are counted
apart, so a setup fault does not look like a bad model.

| Model | Correct flights |
|---|:---:|
| DeepSeek Flash (cloud) | 99% |
| Qwen 3.5 9B | 97% |
| Gemma 4 E4B | 95% |
| Granite 4.1 8B | 93% |
| Qwen 3.5 2B | 84% |
| Gemma 4 E2B | 83% |
| Qwen 3.5 0.8B | 62% |

**Feedback.** Ten missions × six tests × four repeats = 240 flights for each of three strategies,
which start from the same correct plan and meet the same faults with the same random seed.

| Test | What the simulator does |
|---|---|
| No fault | Flies normally |
| Lost command | The first turn or climb command never arrives, once or twice in a row |
| Lost reply | That command is flown, but its reply never arrives |
| Incomplete turn or climb | Only 60% of it is flown, once or twice in a row |
| Incomplete sideways move | Only 60% of the first or last horizontal move is flown, without pads |
| Noisy telemetry | Height and heading readings are off by a random error: a standard deviation of 5 cm and 3°, or twice that |

| Strategy | When a step fails |
|---|---|
| `open_loop` | Nothing is checked; it flies on |
| `rule_based` | The executor corrects it or sends it again, measuring after each, up to three times each; then the plan stops |
| `llm_replan` | The executor does so once, and then the LLM plans the rest, at most twice |

Both get three tries, so the comparison is about who uses them better. On the real drone, and in the
model comparison, the executor fixes a step once.

A flight passes when the simulator's true position shows the path flown in order within 0.3 m, the
end within 0.3 m and 10°, landed, inside the flight limits. What the harness reports does not
count, and a flight it calls completed that did not pass is counted as "said done, but was not".
The harness and the LLM never see the true position or that a fault was injected.

An extra test, outside those counts, pushes the drone 0.4 m sideways with mission pads on. It is
judged by where the drone ends: the push alone takes it further off the path than the tolerance.
It can also take the pad out of the camera's view; in the simulator the drone then looks for it (see
[mission pads](../server/README.md#mission-pads)).

**Blocked path.** Part of the feedback command, and counted apart from the faults above. Something the plan does
not know of stands on one of its forward moves, somewhere different in each flight and the same for every
strategy. The TT's front sensor sees 1.2 m ahead, so the drone finds it in flight, stops before it and needs
another way. How large it is, and which side is free, nobody is told.

| Part | Flights for each strategy | What has to happen |
|---|---|---|
| Find a way around | 8 missions × 3 layouts (both sides free, right or left closed) × 2 = 48 | Finish the mission |
| Do what the request says | 4 missions × 5 wishes (left, right, over it, back home, land there) × 2 wordings = 40 | What the request asks for if the way is blocked |

`open_loop` does not look. `rule_based` flies around by fixed rules: 1 m to the right, past it, back, and to the left
if it is blocked there too. `llm_replan` asks the LLM. Both may try twice. A flight passes when the simulator shows
that the drone touched nothing, reached the plan's points in order within 0.35 m, or did as asked, and landed inside
the limits. The way it takes is free.

The two parts are never added up. Fixed rules cannot read a request, and these pass only "on the right" because that is
their first try, so the second part shows what understanding the request is worth. The first part is the fair race between
them. The LLM's instructions for this case (`planner/prompts/blocked.txt`) were corrected once after a look at the first
part's results: it did not try the other side. They then did as well on four other missions with other wordings.

Results, replanning with DeepSeek:

| Part | `open_loop` | `rule_based` | `llm_replan` |
|---|---|---|---|
| Find a way around | 0 / 48 | 48 / 48 | 46 / 48 |
| Do what the request says | 0 / 40 | 8 / 40 | 38 / 40 |

In a later test the LLM read the request once and the rules then flew: see [fair-baseline.md](fair-baseline.md).

**Know when reading the results**

- Strategies are compared mission by mission, not flight by flight, as the flights of one mission are alike. Ten
  missions chosen for this test are a small sample.
- In these faults the sensors show what is missing and the rest of the plan still holds. A good recovery is
  then the missing part and the steps left, which rules can also write. So this test shows that feedback helps, and
  not that only an LLM can recover.
- Faults were chosen so that a fault nobody repairs fails the flight. Success rates here say how
  strategies compare on these faults, not how often a real drone fails.
- Without pads the TT cannot measure horizontal distance, so no strategy can notice an incomplete
  sideways move.
- The checks allow 0.2 m in height and 8° in heading, and two small errors can add up to more than
  0.3 m.
- What stands in the way is a box in the simulator, and its sensor reads within 2 cm. The real sensor, and flying with it,
  has not been tried on the TT; looking ahead is off outside this test.
- The simulator is a simple motion model ([its limits](simulator.md)).
