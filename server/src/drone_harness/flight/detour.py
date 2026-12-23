"""A way around something the front sensor saw, by fixed rules: what the LLM's detours are compared with.

It knows what the LLM is told: how much of the forward move is left and the steps after it. The size of the
thing is not known, so it tries one side and, if the way is blocked there too, the other.
"""
from __future__ import annotations

from drone_harness.flight.describe import number
from drone_harness.flight.dsl import Step

ASIDE_M = 1.0


def detour(left: str, remaining: list[Step], again: bool) -> str:
    """The plan that flies around it and on, as DSL. `left` is the rest of the blocked move, `remaining` the
    steps after it. `again`: the blocked move is that of the detour on the right, so this one takes the left."""
    out, back, aside = ("ml", "mr", 2 * ASIDE_M) if again else ("mr", "ml", ASIDE_M)
    rest = remaining[1:] if again else remaining  # without the first detour's way back
    return (f"{out}({number(aside)});{left}{back}({number(ASIDE_M)});" + "".join(step.rendered for step in rest))
