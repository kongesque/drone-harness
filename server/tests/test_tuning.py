"""The commands the planner is tuned on: right references, and none of the evaluation's scenarios."""
import importlib.util
from importlib.resources import files
import json
from pathlib import Path
import re

from drone_harness.eval import load_scenarios


def script():
    spec = importlib.util.spec_from_file_location("tune", Path(__file__).parents[1] / "scripts/tune-planning.py")
    tune = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tune)
    return tune


def test_new_commands_are_read_from_plain_text_and_wrong_lines_are_named():
    tune = script()
    episodes, problems = tune.read_new("""# a note
[Simple]
Take off to 1 metre, wait 3 s and land. => tk(1);hv(3);ld;
Fly a loop of 1 m sides => tk(1);sq(1); or tk(1);4{mf(1);tcw(90)};
""")
    assert problems == [] and [e["category"] for e in episodes] == ["simple"] * 2
    assert episodes[1]["reference_plans"] == ["tk(1);sq(1);", "tk(1);4{mf(1);tcw(90)};"]
    _, problems = tune.read_new("""Go up => tk(1);
[hard]
[complex]
Go up
Fly far => tk(1);mf(9);
Hop, please! => tk(1);ld;
hop please => tk(1);ld;
Used => tk(1);
""", {"used"})
    assert [p.split(":")[0] for p in problems] == [f"Line {n}" for n in (1, 2, 4, 5, 7, 8)], problems
    text = (tune.SERVER / "scripts/tuning/new.txt").read_text("utf-8")
    assert tune.read_new(text, tune.used_before())[1] == []


def test_the_tuning_commands_have_right_references_and_are_not_the_evaluation_scenarios():
    tune = script()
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
