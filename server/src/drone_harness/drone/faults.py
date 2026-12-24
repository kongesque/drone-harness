"""Repeatable faults, so recovery can be tested and measured: in the simulator, and one for the drone.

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

`ShortTurns` is the only fault that can reach the real drone. It is off unless the server was started with
`--test-short-turns`, and it can do one thing: ask the drone for a smaller turn than the plan did.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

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


class ShortTurns:
    """Turns cut short on purpose in front of the drone, so a recovery can be shown on the real one.

    The driver passes every flight command through `apply` right before it is sent. The first `fault.times`
    turns (`cw`, `ccw`) after each takeoff go out as `fault.amount` of what was asked; every later turn, and
    every other command always, goes out as it is. A turn only ever gets smaller. It arms itself again at the
    next takeoff, so each flight meets the same fault. The checks and the LLM are not told: they have the
    drone's own heading, as for a turn that really fell short."""

    def __init__(self, fault: Fault = Fault("short", TURNS, times=2)):
        if fault.kind != "short" or not fault.commands or not set(fault.commands) <= set(TURNS) or not fault.amount:
            raise ValueError("On the drone only a turn can be cut short, to more than nothing")
        self.fault = fault
        self.left = 0  # turns still to cut in this flight; none before a takeoff

    def rearm(self):
        self.left = self.fault.times

    def apply(self, command: str) -> str:
        """The command to send for `command`: a smaller turn, or `command` itself."""
        name, *numbers = command.split()
        if self.left <= 0 or name not in self.fault.commands:
            return command
        asked = int(numbers[0])
        sent = math.floor(asked * self.fault.amount + 1e-9)  # down, so never more than its part of the turn
        if not 1 <= sent < asked:  # a turn of 1 degree cannot be made smaller
            return command
        self.left -= 1
        return f"{name} {sent}"

    def __str__(self) -> str:
        times = self.fault.times
        return (f"the first {f'{times} turns' if times > 1 else 'turn'} after each takeoff "
                f"{'are' if times > 1 else 'is'} cut to {self.fault.amount:.0%}")
