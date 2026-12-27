# Real drone tests

Seven stages, A to G. Do one stage at a time. Start the next stage only when the stage before it
passes. Write the recorded flights in [real-drone-flights.csv](real-drone-flights.csv).

| Stage | What | Server options | Mission pads |
|---|---|---|---|
| A | Ground check, no flying | `--drone` | off |
| B | Up to 1 m, hover 5 s, land | `--drone` | off |
| C | Turn right 90° | `--drone` | off |
| D | Forward 1 m | `--drone` | off |
| E | Square over four pads | `--drone` | **on** |
| F | Turn cut short, rules only | `--drone --strategy rule_based --test-short-turns` | off |
| G | Turn cut short, LLM recovery | `--drone --strategy llm_replan --test-short-turns` | off |

## 1. How to stop the drone

Learn these before the first flight. Click the message box first, then type.

| You want | Do this |
|---|---|
| Hover now | Press **Esc**, or type `/hover` and Enter. Then `/resume` or `/land` |
| Land now | Type `/land` and Enter |
| The page does not answer | Press **Ctrl+C** in the terminal. The drone lands, then the server stops. `/land` is faster, so try it first |
| Danger to a person | Type `/kill` and **hold Enter for 1 second**. The motors stop and the drone **falls**. Restart the server after it |

**Stop the test and land if:**

- a person or animal comes into the area;
- the drone moves the wrong way, or drifts more than 0.5 m;
- the page or the terminal shows something you do not understand;
- the battery is below 30%.

**If the drone's Wi-Fi drops,** the drone hovers and lands by itself after about 15 seconds. No
command can reach it in that time. Stay back and wait. Do not catch it.

## 2. Before you fly

- Clear area of 3 × 3 m, flat floor with a texture, good light, nobody inside.
- Propeller guards on. Battery 50% or more for a recorded flight. (The server refuses to take off
  below 30%, and lands at 20%.)
- On the page, **Settings, General**: **Show live camera** is **off**. Keep it off in every stage.
- **Settings, General**: **Measure moves with pads** is **off**, except in stage E.
- **Settings, Safety**: **Approve first plan** and **Approve replans** are **on**.

## 3. The two Wi-Fi adapters

| Adapter | Use it for |
|---|---|
| `wlp8s0` (inside the computer) | Internet. Leave it on your normal Wi-Fi. Do not touch it |
| `wlxbcec4343748b` (USB) | The drone |

1. Plug in the USB adapter. Switch the drone on. Wait about 30 seconds.
2. The USB adapter joins the drone by itself. If it does not, type this:

   ```bash
   nmcli connection up "TELLO-616446 1"
   ```

   **The name must end with a space and a 1.** The other saved name, `TELLO-616446`, uses the
   internet adapter and would cut your internet. Use this command, not the Wi-Fi menu: the menu
   may pick the wrong one.
3. Check both ways:

   ```bash
   ip -4 route get 192.168.10.1
   ip -4 route get 1.1.1.1
   curl -s -o /dev/null -w '%{http_code}\n' https://api.deepseek.com
   ```

   | Line | Good | Bad |
   |---|---|---|
   | 1 (drone) | `dev wlxbcec4343748b`, and no word `via` | `via ...` or `dev wlp8s0`: the USB adapter is not on the drone's Wi-Fi |
   | 2 (internet) | `dev wlp8s0` | Anything else: stop |
   | 3 (DeepSeek) | A number such as `401` | `000`: no internet |

## 4. Start and stop the server

First stop the simulator server. It uses the same port.

```bash
systemctl --user stop drone-harness-backend
cd ~/Projects/drone-harness-flight/server
```

Then type the command of the stage. Keep the terminal where you can see it. **Before every
flight, check these two lines in the terminal:**

```
Flying: RoboMaster TT (real drone). When a step fails (...): ...
Test fault: off.                         <- stages A to E
*** TEST FAULT IS ON: ... ***            <- stages F and G
```

Open <http://127.0.0.1:5173>, click **New mission**, and check that the switch shows **Drone**.

- Click **New mission** before each flight.
- Nothing flies until you click **Approve plan**. Read the plan first.
- **If the drone does not take off, stay back** until the page says the step failed (20 seconds).
  The server may send the takeoff once more after 5 seconds. To prevent that, press **Esc**. Write
  "takeoff sent twice" in `notes` when the page says so.
- After you change the battery: Ctrl+C, wait for the Wi-Fi, check section 3, start again.
- If the page says "Drone not connected", check the Wi-Fi. The switch stays on **Drone** and the page keeps trying.

**Practice first (drone switched OFF).** This runs stage G on the simulator, with the same page and
the same two approvals. Choose **Simulator** on the page first:

```bash
.venv/bin/python -m drone_harness --approve --strategy llm_replan --test-short-turns
```

## 5. The stages

### Stage A: ground check (nothing flies)

```bash
.venv/bin/python -m drone_harness --drone
```

| Check | Do | You should see |
|---|---|---|
| Connection | Click **Test connection** under the message box | "Aircraft replied and telemetry is arriving. Battery N%." |
| Battery | Same message | 50% or more |
| Height sensor | **Settings, Drone**. Lift the drone about 50 cm by hand | **Distance to floor** goes up |
| Turn sensor | Turn the drone to the right by hand | The last number of **Pitch, roll, yaw** goes up |
| Internet and LLM | Type `Take off to 1 m, hover 5 seconds, then land`. **Do not approve.** Click **Cancel** | A plan with 3 steps, then "The plan was cancelled; nothing was flown." |

- **Pass:** all five are right.
- **Stop:** one is wrong. Do not fly. Write down which one.

### Stage B: take off, hover, land

Same command as A.

- **Type:** `Take off to 1 m, hover 5 seconds, then land`
- **Check the plan:** Take off to 1 m, Hover 5 s, Land. Then **Approve plan**.
- **You see:** the drone goes up, waits, lands. The page says "The drone has landed."
- **Pass:** the height on the "Take off" line is 80 to 120 cm, and it lands. (This drone often stops
  at about 80 cm. That is still a pass.)
- **Stop:** it does not hold its place, or it goes above 1.5 m.

### Stage C: turn right 90°

Same command as A.

- **Type:** `Take off to 1 m, turn right 90 degrees, then land`
- **Check the plan:** Take off to 1 m, Rotate right 90°, Land.
- **Pass:** the "Rotate" line shows 82° to 98°, and it lands.
- **Stop:** it turns left, or it moves away while it turns.

### Stage D: forward 1 m

Same command as A. You need 2 m of free floor in front of the drone.

- **Floor marks:** mark 1 under the centre of the drone. Mark 2 exactly 1 m in front of its nose.
- **Type:** `Take off to 1 m, go forward 1 m, then land`
- **You see:** it lands near mark 2. The page says it could not verify 1 horizontal move. That is
  normal: without pads the drone cannot measure it.
- **Measure:** the distance from mark 2 to the centre of the drone, in cm. Write it in `tape_cm`.
- **Pass:** 30 cm or less.
- **Stop:** the page says "the drone sent no reply". The drone hovers. Type `/land`. This happened
  in some flights on 20 and 21 December. Write the flight down as failed. If it happens twice, stop
  the tests.

### Stage E: square over four mission pads

Same command as A. Then **Settings, General**: turn **Measure moves with pads on**, with a gap of
**50 cm**.

```
 pad 2   pad 3        All rockets point the same way (up in this picture).
 pad 1   pad 4        70 cm between centres = 50 cm of empty floor between pads.
```

- Put the drone on the centre of **pad 1**, with its nose the way of the rocket (to pad 2).
- **Type:** `Take off to 80 cm, go forward 70 cm, go right 70 cm, go back 70 cm, go left 70 cm, then land`
- **Check the plan:** Take off to 0.8 m, Forward, Right, Back, Left (0.7 m each), Land.
- **Pass:** all four sides show a measured distance of 50 to 90 cm, and it lands. A side with no
  number was not measured: the flight does not pass.
- **Stop:** it leaves the pads. Type `/land`.
- On 22 December this passed in 2 of 4 flights, so some may fail. Write down every flight.

After stage E, turn **Measure moves with pads off** again.

### Stage F: turn cut short, rules only

Press Ctrl+C. Start again:

```bash
.venv/bin/python -m drone_harness --drone --strategy rule_based --test-short-turns
```

The terminal must say **TEST FAULT IS ON** and `rule_based`.

- **Type:** `Take off to 1 m, turn right 90 degrees, then land`
- **You see:** the page says "Fault injected". The drone turns about 54°, then about 21° more. The
  terminal shows two lines such as `cw 90` was sent to the drone as `cw 54`. Then the page says
  "Failed", "Stopped at step 2" and "The drone was left hovering."
- **Now type `/land`.** It does not land by itself until the battery is low.
- **Pass:** it stops at about 75°, hovers, and lands when you say so.
- **Stop:** it turns more than 90°, or it lands or moves by itself.

### Stage G: turn cut short, LLM recovery

Press Ctrl+C. Start again:

```bash
.venv/bin/python -m drone_harness --drone --strategy llm_replan --test-short-turns
```

The terminal must say **TEST FAULT IS ON** and `llm_replan`.

- **Type:** `Take off to 1 m, turn right 90 degrees, then land`, and approve the first plan.
- **You see:** the same short turn as in F. Then "Replan the remaining steps, LLM, 1 of 2" and a new
  plan. The drone hovers and waits for you (with **Approve replans** on in Settings, Safety).
- **Check the new plan:** a small turn to the right (about 15°), then Land.
- **Good plan:** click **Approve plan** within 2 minutes. Be quick: the drone can drift while it waits.
- **Strange plan:** click **Cancel**, then type `/land`.
- **Pass:** the new turn has a check mark, it lands, and the page says "A failed step was replanned
  once."
- **Stop:** it drifts more than 0.5 m, or no plan comes. Type `/land`. You do not need to wait for the LLM.

In F and G the fault comes back by itself at every takeoff, so you can fly again without a restart.
To fly normally, press Ctrl+C and start without `--test-short-turns`. Do not use 360° turns: the
check cannot see them.

## 6. The 30 recorded flights

5 flights each of B, C, D, E, F and G. When a stage has passed once, you can fly its 5 recorded
flights at once, with the same server.

- Write down **every** flight, also a failed one. Do not repeat a flight to get a better result.
- You only fill in `date_time`, `run_file`, `tape_cm` (stage D), `passed`, `as_expected` (stage F) and
  `notes`. The terminal prints the run file after each flight ("Saved in ..."). The other columns come
  from that file.
- `passed` is the rule in the table. In stage F the answer should be **no**: the turn does not
  finish without the LLM. That is the result to compare with G. Write `yes` in
  `as_expected` if it stopped, hovered and landed on `/land`.

## 7. Back to the simulator

Press Ctrl+C, switch the drone off, then:

```bash
systemd-run --user --unit=drone-harness-backend --collect --setenv=PYTHONUNBUFFERED=1 \
  --working-directory="$HOME/Projects/drone-harness-flight/server" \
  "$HOME/Projects/drone-harness-flight/server/.venv/bin/python" -m drone_harness --port 8766
```

Then choose **Simulator** on the page. Switch the drone off first: with the drone's Wi-Fi joined, the page
moves to the real drone by itself. A plan still waits for your approval then.
