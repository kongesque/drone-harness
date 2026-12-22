"""Load the bundled evaluation scenarios.

Two suites hold the same 75 upstream Talk-to-Fly scenarios:

- `tt` (scenarios/*.json): lengths x0.5 to fit the TT's indoor flight area.
- `full` (scenarios/full/*.json): the upstream lengths unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
import json

CATEGORIES = ("simple", "compound", "complex")
SUITES = {"tt": "scenarios", "full": "scenarios/full"}


@dataclass(frozen=True)
class Scenario:
    id: str
    category: str
    command: str
    oracle: dict
    initial_state: dict | None = None
    visible_history: list[str] = field(default_factory=list)
    timeout_s: float = 90.0
    upstream_command: str = ""
    reference_plans: list[str] = field(default_factory=list)  # correct plans, for strict grading

    @property
    def airborne(self) -> bool:
        return bool(self.initial_state and self.initial_state.get("mode") == "airborne")


def load_scenarios(categories: tuple[str, ...] = CATEGORIES, suite: str = "tt") -> list[Scenario]:
    if suite not in SUITES:
        raise ValueError(f"Unknown suite {suite!r}; choose from {', '.join(SUITES)}")
    scenarios: list[Scenario] = []
    for category in categories:
        if category not in CATEGORIES:
            raise ValueError(f"Unknown category {category!r}; choose from {', '.join(CATEGORIES)}")
        data = json.loads(files("drone_harness.eval").joinpath(f"{SUITES[suite]}/{category}.json").read_text("utf-8"))
        for raw in data["episodes"]:
            scenarios.append(Scenario(
                id=raw["id"], category=raw.get("category", category), command=raw["command"],
                oracle=raw.get("oracle") or {}, initial_state=raw.get("initial_state"),
                visible_history=list(raw.get("visible_history") or []),
                timeout_s=float(raw.get("timeout_s", 90)), upstream_command=raw.get("upstream_command", ""),
                reference_plans=list(raw.get("reference_plans") or [])))
    return scenarios


def quick_scenarios(categories: tuple[str, ...] = CATEGORIES, suite: str = "tt") -> list[Scenario]:
    """The quick check: the first scenario of each category."""
    return [load_scenarios((category,), suite)[0] for category in categories]
