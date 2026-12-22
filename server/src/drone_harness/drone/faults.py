"""Repeatable faults for the simulator, so recovery can be tested and measured.

`SimTello.inject(Fault(...))` arms one fault. It hits the next `times` SDK commands named in
`commands`, then it is over; `noise` instead lasts until the simulator is thrown away. The drone's
own telemetry shows only what the real drone's would: the harness has to notice the fault from it.
Which commands were hit is kept in `SimTello.fault_log`, for grading and for the UI.

- `lost_command`: the drone never receives the command, so no reply comes.
- `lost_reply`: the drone carries the command out, but its reply never arrives.
- `short`: only `amount` of the move or turn is flown, and the drone still replies `ok`.
- `push`: a horizontal move ends `amount` metres to the drone's right of where it should.
- `noise`: height and heading readings are off by a random error, drawn again after every command
  (so a run is repeatable: it does not depend on how often the state is read). `amount` is its size,
  1 for a standard deviation of NOISE_HEIGHT_CM and NOISE_YAW_DEG.
"""
from __future__ import annotations

from dataclasses import dataclass

TURNS = ("cw", "ccw")
CLIMBS = ("up", "down")
MOVES = ("forward", "back", "left", "right", "go")
KINDS = ("lost_command", "lost_reply", "short", "push", "noise")
NOISE_HEIGHT_CM = 5.0
NOISE_YAW_DEG = 3.0


@dataclass(frozen=True)
class Fault:
    kind: str
    commands: tuple[str, ...] = ()
    times: int = 1
    amount: float = 0.6

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"Unknown fault {self.kind!r}; choose from {', '.join(KINDS)}")
        if self.times < 1:
            raise ValueError("A fault happens at least once")
        if self.kind == "short" and not 0 <= self.amount < 1:
            raise ValueError("A short move flies 0 to 1 of the distance")

    def describe(self, command: str) -> str:
        """What happened to `command`, for people."""
        return {
            "lost_command": f"`{command}` never reached the drone",
            "lost_reply": f"the reply to `{command}` was lost",
            "short": f"only {self.amount:.0%} of `{command}` was flown",
            "push": f"the drone was pushed {self.amount:g} m to its right during `{command}`",
            "noise": "height and heading readings are noisy",
        }[self.kind]
