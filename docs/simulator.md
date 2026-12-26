# Simulator motion

The simulator runs at **1× wall time** during normal development. Evaluation runs
explicitly accelerate simulation time. A saved mission opens finished and is not played back.
Real-time pacing alone does not imply hardware accuracy. For a drone that behaves like our TT (late
replies, lost commands, short moves), fitted to its flight logs, see the [real-TT simulator](real-tt-simulator.md).

## Documented limits

DJI's [RoboMaster TT SDK 3.0 guide](https://dl.djicdn.com/downloads/RoboMaster%20TT/Tello_SDK_3.0_User_Guide_en.pdf)
specifies `speed` and `go` speeds of **10–100 cm/s**, movement distances of
20–500 cm, and yaw angles of 1–360°. The app's default speed is **50 cm/s**.
These are SDK command limits, rather than the aircraft's maximum manual flight speed.

## Estimated dynamics

The SDK guide does not specify acceleration, yaw rate, or takeoff/landing timing.
The following conservative values are simulator assumptions, not DJI specifications
or measurements of this aircraft:

| Parameter | Default |
|---|---|
| Translation acceleration | 60 cm/s² |
| Maximum climb / descent | 40 / 30 cm/s |
| Yaw speed / acceleration | 60°/s / 120°/s² |
| Command startup / settling | 0.15 / 0.35 s |
| Takeoff startup / settling | 0.6 / 0.4 s |
| Landing settling | 0.4 s |
| Approximate linear drag for visual banking | 0.4 /s |

Motion uses smooth acceleration ramps, a cruise phase where distance permits,
and symmetric braking. Short moves reach a lower peak speed. The model never
exceeds the commanded translation speed; diagonal moves also respect the vertical
cap. Startup and settling are stationary, rather than being hidden in an easing
curve that can exceed the speed cap midway through a move.

With noise disabled, representative timings are about **3.8 s for 1 m forward**
at 50 cm/s, **2.8 s for a 90° turn**, **4.0 s to take off to 0.8 m**, and
**4.7 s to land from 1 m**. A requested hover holds for the specified number of
seconds. A DSL takeoff to 1 m may add a climb after the SDK takeoff.

Pitch and roll approximate the thrust direction needed for acceleration, braking,
and drag compensation. Flips animate a full rotation but do not model their
aerodynamics. The SIM view interpolates between timestamped samples at the live
clock rate, with roughly one sample of visual delay. It never predicts
motion beyond the received samples. The displayed model remains enlarged for
visibility; the 1 m grid and flight coordinates retain their real units.

## Injected faults

`SimTello.inject(Fault(...))` makes the next matching command fail in a labelled, repeatable
way (`drone/faults.py`): the command is lost, its reply is lost, only part of the move or turn
is flown, the drone is pushed sideways, or height and heading readings are noisy. The harness
is not told; it has to notice from telemetry, as on the real drone. While the planner thinks,
the simulated battery runs in real time even when flight is accelerated. Faults are for tests
and the feedback experiment; normal simulator flights have none.

## Things in the way

`SimTello.boxes` puts boxes on the floor. The front sensor of the TT's expansion module (`EXT tof?`) sees them up to
1.2 m straight ahead, and answers 8192 for nothing in range. The drone flies through them: the blocked-path test
([evaluation](evaluation.md)) judges afterwards whether it did. Only that test uses boxes and looks ahead
(`TelloDriver.watch_front`).

## Calibration limits

This is an acceleration-limited kinematic model, not a six-degree-of-freedom
flight simulation. It has small endpoint noise, but no wind, collisions, optical
flow loss, prop wash, or detailed motor/controller response. `stop` freezes the
pose immediately; emergency motor cut is also simplified. Safety limits and the
real-drone control path are unchanged.

To calibrate it, record timestamped state packets and external position tracking
from the actual TT for takeoff, landing, turns, and 0.2–5 m moves at multiple SDK
speeds. Compare speed curves, stopping distances, response delays, and attitude
against this model before treating simulator results as predictions of hardware.
