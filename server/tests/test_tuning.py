"""The commands the planner is tuned on: right references, and none of the evaluation's scenarios."""
import importlib.util
from importlib.resources import files
import json
from pathlib import Path
import re

from drone_harness.eval import load_scenarios


def test_the_tuning_commands_have_right_references_and_are_not_the_evaluation_scenarios():
    spec = importlib.util.spec_from_file_location("tune", Path(__file__).parents[1] / "scripts/tune-planning.py")
    tune = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tune)
    sets = {name: tune.load(name) for name in ("development", "validation", "check")}
    for scenarios in sets.values():
        assert not [(s.id, ref) for s in scenarios for ref in s.reference_plans if not tune.grade_plan(ref, s)]
    words = lambda command: re.sub(r"\W+", " ", command.lower()).strip()
    development, validation, check, held_out = ({words(s.command) for s in x} for x in (*sets.values(), load_scenarios()))
    examples = json.loads(files("drone_harness.planner").joinpath("prompts/examples.json").read_text(encoding="utf-8"))
    prompt = {words(example["request"]) for example in examples}
    tuning = [development, validation, check, prompt]
    assert len(set.union(*tuning)) == sum(map(len, tuning))  # no command is in two of them
    assert len(set.union(*tuning) & held_out) == 0  # only the count: the scenarios stay unseen
