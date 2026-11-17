"""Load the bundled evaluation scenarios (scenarios/*.json)."""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
import json

CATEGORIES = ("simple", "compound", "complex")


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


def load_scenarios(categories: tuple[str, ...] = CATEGORIES) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for category in categories:
        data = json.loads(files("drone_harness.eval").joinpath(f"scenarios/{category}.json").read_text("utf-8"))
        for raw in data["episodes"]:
            scenarios.append(Scenario(
                id=raw["id"], category=raw.get("category", category), command=raw["command"],
                oracle=raw.get("oracle") or {}, initial_state=raw.get("initial_state"),
                visible_history=list(raw.get("visible_history") or []),
                timeout_s=float(raw.get("timeout_s", 90)), upstream_command=raw.get("upstream_command", ""),
                reference_plans=list(raw.get("reference_plans") or [])))
    return scenarios
