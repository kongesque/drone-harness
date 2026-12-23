# Running the final evaluation

Everything here flies in the simulator. Both experiments show their progress, write results as
they go, and continue where they stopped when the same command is run again.

## Local models, on the Windows computer

You need Windows 11, about 30 GB of free disk space, and an NVIDIA GPU with 8 GB.

1. Install [Ollama](https://ollama.com/download/windows) and start it. Do not update it until all
   runs are finished.
2. Install uv: open PowerShell and run `winget install --id=astral-sh.uv -e`.
3. Download the project's `eval-v1` version as a zip from GitHub (Tags, `eval-v1`, zip) and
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

With `DEEPSEEK_API_KEY` in `server/.env`, from `server/`:

```bash
.venv/bin/python -m drone_harness.eval models --models deepseek-flash   # the reference model
.venv/bin/python -m drone_harness.eval feedback                         # the feedback experiment
```

Results go to `server/runtime/models/` and `server/runtime/feedback/<time>/`; each has a
`summary.md` with the tables. To go on with a stopped feedback run, name its folder with `--out`.
To put the local results in the same table, extract their zips into `server/runtime/models/` and run
the first command again.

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

`new.txt` is for 30 commands that a person writes once the harness is finished, as a last check on requests nobody
tuned it for. The file says how to write them. Check the lines, then fly them in all three settings:

```bash
.venv/bin/python scripts/tune-planning.py --set new --check
.venv/bin/python scripts/tune-planning.py --set new --fly --model deepseek-flash
```

## See the results in the web UI

From `server/`, start the evaluation server and open the web UI's **Evaluation** page:

```bash
.venv/bin/python -m drone_harness --baseline
```

**Models** and **Feedback** read the results folders, also while an experiment is still running.
There is nothing to import: extract a `results-<model>.zip` from the other computer into
`server/runtime/models/` and its model shows up. A model that has only flown the quick check shows
counts, such as 3 / 3, and gets a percentage when all 225 flights of a setting are in.

**New run** on that page flies a single run to watch in 3D. Its result is listed on the page but is
not part of the comparison.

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
requirements and a flown path that follows a reference plan (see
[the baseline](../server/README.md#baseline-evaluation)). Empty and unreadable replies are counted
apart, so a setup fault does not look like a bad model.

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
[mission pads](../server/README.md#how-a-request-is-flown)).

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
