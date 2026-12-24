# RoboMaster TT hardware context and limitations

Research date: November 16, 2026. Scope: the DJI/Ryze **RoboMaster TT (Tello Talent)** used by Drone Harness, including its expansion kit. This is a documentation and source-code review; no physical drone was connected or tested. Section 8 was added later, from tests with the project's TT in December 2026.

The TT fits this project's short indoor experiments in rotation and vertical movement. Its main research limitation is **what can be observed**: onboard telemetry can support checks of relative yaw and height, but cannot independently establish accurate horizontal travel, absolute heading, or ground truth. The ArduPilot simulator considered at that time exposes capabilities the TT does not share; the project now uses its own [TT simulator](simulator.md).

## 1. Hardware baseline

| Part | Documented capability | Project implication |
| --- | --- | --- |
| Aircraft | TLW004; 87 g with propeller guards, before expansion accessories | Identify whether a test includes the expansion kit when reporting mass and endurance. |
| Battery | 1,100 mAh, 3.8 V LiPo | Plan short trials with landing reserve; percentage is not a guaranteed remaining flight time. |
| Endurance | Approximately 13 minutes without the expansion kit; 8 minutes with it, under ideal test conditions | Use the equipped figure for the planned TT configuration and measure usable endurance on the actual battery. |
| Published flight envelope | Up to 8 m/s, 30 m height and 100 m distance | These are maximum specifications, not suitable classroom settings or SDK move-speed limits. |
| Camera | 5 MP stills; 1280 × 720 video at 30 fps | Suitable for a monitoring view and offboard vision experiments; streamed frames do not provide position ground truth. |
| Positioning | IMU, barometer, downward vision/infrared; no GPS or compass | Use relative measurements; do not assume geographic waypoints or north-referenced heading. |
| Expansion controller | ESP32-D2WD, dual-core 160 MHz; Arduino, MicroPython and SDK support | Run the project's LLM and heavier perception on the Mac/Pi; the ESP32 can handle small embedded programs. |
| Expansion peripherals | RGB LED, 8 × 8 red/blue matrix; 14-pin I²C/UART/SPI/GPIO/PWM interface | Useful for visible status and lightweight sensors. |
| Expansion range sensor | ToF up to 1.2 m against an indoor white target; DJI quotes 2 cm accuracy | A short-range measurement in one direction, not a room map or all-direction obstacle system. |

Sources: [DJI user manual, printed pp. 4, 24–25](https://dl.djicdn.com/downloads/RoboMaster%20TT/RoboMaster_TT_Tello_Talent_User_Manual_en.pdf), [DJI support FAQ](https://www.dji.com/support/product/robomaster-tt), and [official expansion-kit specifications](https://store.dji.com/product/robomaster-tt-expansion-kit). DJI's support-page specification footnote is inconsistent with its FAQ; the manual and FAQ agree on approximately **8 minutes equipped / 13 minutes bare**. The existing local [drone specification](references/robomaster-tt-toolkit/docs/drone-spec.md) also records that distinction.

## 2. What the project can verify

The SDK state includes attitude, velocity, height, battery, temperature, barometer and downward ToF readings. Mission-pad coordinates are conditional on detection. Ordinary state packets do not contain an authoritative motor-armed flag. Source: [SDK 3.0 guide, printed pp. 8–9](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf).

The following are engineering conclusions from those interfaces, not manufacturer accuracy guarantees:

| Task | Available evidence | Limitation / verifier design |
| --- | --- | --- |
| Takeoff | Height rises and settles after the takeoff command | Check a time window of fresh readings; one positive sample or a wrapper boolean is weak evidence. |
| Turn 90° | Yaw change from a fresh pre-action baseline | Handle angle wrap and calibrate sign. Check settling and tolerance. No compass means this is not an absolute north heading. |
| Turn 360° | A continuous sequence of yaw samples | The final heading alone cannot distinguish one complete revolution from no movement. Track unwrapped angular progress. |
| Ascend/descend | Change in `h`, reported in cm relative to takeoff | Distinguish this from downward `tof`, also cm, and `baro`, in meters. Calibrate noise and tolerances. |
| Move forward 1 m | Command response; reported velocities | Basic telemetry has no general-purpose position reference. Integrating velocity accumulates error. Keep distance verification `unverified` without another reference. |
| Move relative to a pad | Detected pad ID and pad-relative coordinates | Only valid while the reference is detected. Reject sentinel values and discontinuities when pad IDs change. |
| Hover | Stable yaw/height and low reported velocities | Supports a limited stability check; cannot prove the drone stayed inside a taped horizontal boundary. |
| Land | Land response plus sustained near-ground readings | No direct armed bit. Report the evidence and uncertainty; a software `is_flying=False` is not independent proof that motors stopped. |

Keep physical **telemetry-based verification** separate from **independent evaluation truth**. Agreement with yaw telemetry measures consistency with the aircraft's estimate. To measure true verification accuracy, add an external reference such as a calibrated camera or motion capture; mission pads supply another onboard visual reference with their own limitations.

This supports the existing scope in [the proposal](proposal.md) and the [event contract](event-contract.md): prioritize takeoff, landing, relative turns and vertical changes; leave ordinary forward/back distance unverified.

## 3. SDK and command limits

The SDK uses text over Wi-Fi UDP: normally `192.168.10.1`, commands/replies on 8889, state on 8890 and video on 11111. Enter SDK mode with `command`.

| Interface | SDK range / behavior |
| --- | --- |
| `up/down/left/right/forward/back x` | Integer distance 20–500 cm |
| `cw/ccw x` | Integer rotation 1–360° |
| `speed x` | 10–100 cm/s |
| `rc a b c d` | Four channel values −100 to 100; no response; these are control inputs, not calibrated physical velocities |
| `stop` | Stop motion and hover |
| `land` | Controlled landing |
| `emergency` | Immediate motor cut; an airborne drone falls |

Source: [SDK 3.0 guide, printed pp. 2–5](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf).

Implementation consequences:

- A 7 cm vertical residual cannot be sent as `up 7`. Accept a calibrated tolerance, mark correction unsupported, or use a separately validated RC controller. Do not silently enlarge it to 20 cm.
- `takeoff` has no target-height parameter. A high-level “take off to H” needs an observed takeoff followed by a validated adjustment. Confirm the automatic takeoff transient fits the height envelope before executing it.
- An `ok` is protocol evidence of reported command success, not independent geometric proof. A timeout means an unknown outcome; the action may have executed while its reply was lost.
- Use one command owner and serialize ordinary commands. Record request, reply, timing and subsequent observations; handle late replies explicitly.

**Retries need special attention.** The toolkit pins DJITelloPy 2.5.0. Its control-command method can send a command up to three times by default, with a normal response timeout of seven seconds. A lost acknowledgement can therefore trigger another relative move. Configure one transmission for non-idempotent motion and let the project verifier decide whether a bounded residual correction is warranted. Audit library retries separately from the agent's retry cap. Source: [DJITelloPy 2.5.0 source](https://raw.githubusercontent.com/damiafuentes/DJITelloPy/2.5.0/djitellopy/tello.py), constants and `send_control_command`.

## 4. Sensing and environment

Downward vision works best around 0.3–6 m. Dark, reflective, transparent, textureless or repetitive surfaces can degrade positioning. The manual identifies very dark conditions below 300 lux; loss of positioning can put the aircraft into attitude mode and allow horizontal drift. Use a well-lit, distinctively patterned floor and test with the actual room's drafts and lighting. Source: [user manual, printed pp. 5–7](https://dl.djicdn.com/downloads/RoboMaster%20TT/RoboMaster_TT_Tello_Talent_User_Manual_en.pdf).

The two distance readings must stay separate:

- **Aircraft downward `tof`: centimeters.** A surface-distance reading, not guaranteed to equal height above the takeoff point.
- **Expansion `EXT tof?`: millimeters.** The local toolkit mounts/uses it as a front sensor. The SDK returns **8192 for out of range**, not a valid 8.192 m obstacle distance. Source: [SDK guide, printed pp. 8–9](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf).

Inference for this project: a missing or out-of-range reading means the path beyond sensing capability is unknown. It does not establish a clear corridor. Rear, side and overhead obstacles are not covered by the front measurement. Rehearse detection and stopping at the intended speed rather than treating a 500 mm threshold as a guaranteed stopping distance.

Payload is also restrictive: DJI quotes a theoretical approximately 20 g **excluding the expansion kit**, with less available in practice, and discourages heavy accessories. Keep the Raspberry Pi on the ground. Source: [DJI payload FAQ](https://www.dji.com/support/product/robomaster-tt).

## 5. Networking, autonomy and failsafes

An earlier network design said “The Tello only uses 2.4 GHz.” That describes the aircraft radio but needs qualification for a TT: the expansion controller supports **2.4 and 5.8 GHz**, direct and router modes. Select and measure the actual band/topology rather than assuming every TT connection is 2.4 GHz. Source: [manual, printed pp. 24–25](https://dl.djicdn.com/downloads/RoboMaster%20TT/RoboMaster_TT_Tello_Talent_User_Manual_en.pdf).

For the proposed ground-station architecture, preserve an independent internet route for LLM calls and an unambiguous route to the drone subnet. Validate the Pi adapter's Linux driver, channel support and actual packet latency/loss on the deployed OS; none were tested in this review.

The SDK documents automatic landing after **15 seconds without qualifying command input after the current command finishes**; the expansion controller's internal battery query is excluded. The manual separately describes a mobile-app signal-loss failsafe of 50 seconds. These are different documented contexts. Source: [SDK guide, printed p. 2](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf) and [manual, printed p. 5](https://dl.djicdn.com/downloads/RoboMaster%20TT/RoboMaster_TT_Tello_Talent_User_Manual_en.pdf).

Engineering requirements for the backend:

- Keep control supervision independent of blocking LLM calls. Maintain a bounded hold while replanning only when observations and the mission deadline remain valid.
- A heartbeat must not keep the aircraft airborne indefinitely after the supervisor fails. Apply stale-telemetry, battery and total-time deadlines independently of model output.
- A Pi stop button bypasses the model/browser but still depends on the Pi, radio and drone accepting its command. It is not a separate radio failsafe. Prefer one priority-aware command owner over competing processes sharing SDK replies.
- Preserve separate UI actions for hold, controlled landing and motor cut.

The ESP32 is an expansion controller, not an open replacement flight controller. SDK control is distinct from the ArduPilot/DroneKit interface used by the simulator of that time. Expose common high-level tasks through adapters with explicit capabilities; do not assume GPS navigation, an armed bit, identical failsafes, identical dynamics or arbitrary firmware changes transfer to TT.

## 6. Local toolkit findings

These observations are from the checked-in [kit.py](references/robomaster-tt-toolkit/kit.py), not results of hardware tests:

| Finding | Consequence for reuse |
| --- | --- |
| `8_map.py` integrates commanded RC values and time | It draws an estimated commanded path; it is not measured position or evaluation truth. |
| `tof()` starts with 8192 and also leaves that value on failed replies; `wall()` only tests `0 < value < threshold` | Out-of-range and communication failure collapse into the same value; `6_avoid.py` can continue forward on an unknown sensor result. Return value, validity, age and error separately. |
| Expansion commands may wait for replies, and the range helper may try several times | Sensing and display work can block the example loop. Isolate them from time-critical supervision. |
| The RC watchdog sends one zero-RC packet after 0.5 s without updates; the `t` property disables it for blocking moves | This is limited protection, not a complete command/telemetry watchdog. |
| Low-battery landing is checked in `rc()` | Blocking-move workloads need an independent battery monitor. The 20% takeoff / 15% landing defaults are sample policies, not validated reserves. |
| `land()` clears its software flying flag before acknowledgement and has only two attempts | Cleanup can fail while local state says landed. Track requested, acknowledged, observed and unknown states separately. |
| Extension responses share the underlying response queue, which `_flush()` clears | Preserve a single command owner; do not let concurrent display, sensing and flight requests discard or misassociate replies. |

The toolkit is useful reference/demo code. Its `FakeTello` is a stub, and at that time the web app only replayed recordings. Neither establishes physical performance.

## 7. Research scope and outstanding measurements

Use the TT for short demonstrations of **plan → execute → observe → verify → correct** on relative yaw and height. Use simulation for repeatable fault injection. For transfer experiments, restrict the simulated agent to TT-observable fields and TT command ranges; reserve simulator ground truth for evaluation. Report simulator performance and physical results separately.

Before claiming physical reliability, measure:

1. Exact aircraft/controller firmware, SDK version, expansion configuration and Wi-Fi band; confirm activation and update tooling works on the available computer/phone. **Partly measured** (section 8): SDK 3.0, activated, expansion controller not attached, 2.4 GHz channel 7, mission-pad detection working with a printed pad. The firmware build number and update tooling are still unchecked.
2. State packet intervals, gaps, command response latency and observation freshness under the intended network load, both with and without video.
3. Yaw sign/wrap/drift, height noise and settling, and the smallest useful correction. Derive verifier tolerances from these measurements.
4. Usable equipped flight time and battery reserve across repeated trials; include planning latency and setup time in the budget.
5. Hold/land priority during blocking commands and replanning, actual command-silence behavior, and range failure handling. Exercise software/network failures on the bench or in simulation before flight.

Current tooling caveat: DJI's indexed [TT download page](https://www.dji.com/downloads/products/robomaster-tt) labels the Tello app as having discontinued updates, although the fetched page does not consistently expose its app section. Treat current OS/app compatibility as an item to verify directly. This review does not establish a TT-specific end-of-service date.

No application code, reference files or prior design decisions were changed by this research.

## 8. Measured on the project's TT

December 21, 2026: a grounded, read-only check, with the motors off and nothing flown. The computer was joined to `TELLO-616446` on a second (USB) Wi-Fi adapter, without a default route.

| Query | Reply | Meaning |
|---|---|---|
| `command` | `ok` | SDK mode entered. The aircraft is activated; an unactivated one replies `unactive`. |
| `sdk?` | `30` | SDK 3.0 (RoboMaster TT firmware). |
| `sn?` | a serial number (not written here) | RoboMaster TT serial number. |
| `battery?`, `wifi?` | `93`, `90` | Battery and Wi-Fi signal-to-noise at the time. |
| `EXT version?` | `unknown command: EXT` | No expansion controller answering. The SSID is `TELLO-…`, not `RMTT-…`, so the TT runs without the expansion module (no LED matrix or ToF range sensor). Its access point is on 2.4 GHz channel 7. |
| `mon`, `mdirection 0` | `ok`, `ok` | Mission-pad detection is supported and was enabled with the downward camera; `moff` turned it off again afterwards. |
| State packet | `mid:-1;x:-100;y:-100;z:-100;mpry:0,0,0;…` | The pad fields are present. `mid:-1` and `-100` mean no pad in view; no pad was under the aircraft. |

There is no SDK query for the firmware build number, so it still needs the Tello app or DJI tooling.

### Mission-pad detection

December 21, 2026, same setup: pad 1 printed from our own PDF on A4 at 100% scale, laid flat on the floor. The aircraft was held by hand over it with the motors off, for 100 s, using [check-pad.py](../server/scripts/check-pad.py). The battery read 81% at the start.

| Measured | Result |
|---|---|
| Detection | Pad 1 in 188 of 198 state packets. The 10 misses were the first 4.5 s, while the aircraft still lay on the table; once lifted it never lost the pad. |
| Motors off | Detection works on the ground with the motors off, so pads can be checked without flying. |
| Position (`x`, `y`) | Followed the hand, from −19 to 12 cm and −17 to 11 cm about the pad's centre. |
| Height (`z`) | 18–77 cm, within about 1 cm of `tof` on average. A wrong print scale would have broken that agreement, so the print is the right size. Detected at 18 cm, below the 30 cm DJI states. |
| Yaw (`mpry`) | Read wrongly at first: the third value stays near 180° whatever the heading (see below). |

Later that day, three flights taking off from pad 1 and a guided hand test gave:

| Measured | Result |
|---|---|
| Detection in flight | Pad 1 seen at 0.8–1.0 m after every take-off; in the logged flight, in every packet from 0.5 m up on the climb to the landing. |
| Yaw | The second `mpry` value, not the third. It reads 0 with the nose the way the rocket's tip points and counts counterclockwise, against the drone's own yaw: −42 at a drone yaw of +39, −178 at +176, within about 5° at six held headings and through `tcw(45)` in flight. The third value read 169–178 throughout. The hand test's yaw direction came from the third value, so it was noise. |
| Frame | With the nose the way of the rocket's tip, moving the drone forward moved the reading along +x and moving it right along −y, as DJI's guide has it (x toward the rocket's tip, y to its left). |
| Update rate | The pad fields change two or three times a second in flight; the state packets in between repeat them. They stayed the same for 2.1 s while the drone flew `mb(0.2)`, and for 5 s after it landed 38 cm off the pad's centre, still with `mid` 1. |
| Lag | During a turn the pad yaw lagged the drone's yaw by about half a second. |
| View | Held 70–80 cm up, the camera lost the pad 20–30 cm off its centre to the front and to the side, less than DJI's stated range. |
| Position | After a flight the pad read 38 cm off its centre; the drone stood 33 cm from the pad's edge. Readings jumped up to about 10 cm between updates in a hover at 1 m. |

Hand tests on December 21 and 22, 2026, with the motors off, recorded the bottom camera:

| Measured | Result |
|---|---|
| Choosing it | `downvision 1` sends the bottom camera, `downvision 0` the front one, one at a time. It is not in the SDK 3.0 guide, but this drone answers `ok`. |
| Picture | Frames decode as 320 × 720; the top 320 × 240 is the picture, in greyscale, and the rest is green garbage. |
| Start | In three of six recordings nothing decoded at first: the first keyframe came after 60 to 66 frames (about 4 s), once after 362. After that there is one about every 16 frames. Sometimes `streamon` gets `ok` but no video comes until the aircraft is power-cycled. |
| Pads | Detection works while it streams. Not yet tested in flight, nor with `downvision` sent during a stream or with the front camera chosen. |

The data are in `server/runtime/runs/20261221_203943/state.csv` (pad fields from that flight on) and the chats `c53046419f09` and `3eebef0ef4c8`. `check-pad.py --guided` repeats the hand test.

The TT answers only the UDP port that first sent it `command`. A second program, or the same one on a new port, gets no replies until the aircraft is restarted, although state packets keep coming. The script therefore always uses port 8889. The flight server holds ports 8889 and 8890, so stop it before running the script.
