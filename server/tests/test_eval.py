import json

import pytest

from conftest import FakeLLM, ok_review
from drone_harness.eval import BaselineRunner, Scenario, grade, load_scenarios, plan_skills
from drone_harness.flight import Envelope
from drone_harness.planner import Planner


def test_bundled_suite_has_75_tt_scale_scenarios():
    scenarios = load_scenarios()
    assert len(scenarios) == 75
    assert {s.category for s in scenarios} == {"simple", "compound", "complex"}
    assert max(s.oracle.get("min_alt_m", 0) for s in scenarios) <= 3.0


def test_plan_skills_ignores_log_text():
    assert plan_skills('tk(1);4{mf(1);tcw(90)};l("tk then ld");ld;') == {"tk", "mf", "tcw", "l", "ld"}


def test_grade_applies_requirements_and_skill_rules():
    oracle = {"min_alt_m": 1.0, "min_path_m": 2.0, "max_end_dist_m": 0.5, "forbid_skills": ["tk"]}
    metrics = {"max_alt_m": 1.1, "path_length_m": 2.4, "end_distance_m": 0.2}
    assert grade(oracle, metrics, "mf(1);mb(1);")[0]
    passed, checks = grade(oracle, metrics, "tk(1);mf(1);mb(1);")
    assert not passed and not checks["forbids_tk"]["ok"]


def scenario(**kw):
    return Scenario(**{"id": "s", "category": "simple", "command": "go", "oracle": {}, **kw})


def test_runner_grades_ground_and_airborne_episodes(tmp_path):
    scenarios = [
        scenario(id="forward", command="Take off to 1 m, fly forward 1 m, land.",
                 oracle={"min_alt_m": 0.75, "min_path_m": 0.75, "min_end_dist_m": 0.5}),
        scenario(id="air_square", category="complex", command="Fly the previous square, then land.",
                 oracle={"forbid_skills": ["tk"], "min_alt_m": 1.2, "min_path_m": 3.5, "max_end_dist_m": 0.5},
                 initial_state={"mode": "airborne", "altitude_m": 1.5, "heading_deg": 90, "position_ne_m": [1.0, 0.5]},
                 visible_history=["Previous successful plan: tk(1.5);sq(1);ld;"]),
    ]
    llm = FakeLLM("tk(1);mf(1);ld;", ok_review(), "sq(1);ld;", ok_review())
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=0.01,
                            envelope=Envelope(max_height_m=3.0), runtime_dir=tmp_path)
    result = runner.run()
    assert result["status"] == "completed" and result["passed"] == 2, result
    rows = [json.loads(line) for line in (runner.folder / "results.jsonl").read_text().splitlines()]
    assert [r["scenario"] for r in rows] == ["forward", "air_square"]
    assert rows[1]["metrics"]["path_length_m"] == pytest.approx(4, abs=0.3)
    assert "Previous successful plan" in llm.requests[2]["messages"][1]["content"]
    assert (runner.folder / "results.csv").read_text().count("\n") == 3


def test_question_fails_episode_without_operator(tmp_path):
    llm = FakeLLM('l("How far?");')
    runner = BaselineRunner(Planner(llm, model="m"), [scenario(oracle={"min_alt_m": 0.5})], repetitions=1,
                            time_scale=0.01, runtime_dir=tmp_path)
    result = runner.run()
    assert result["failed"] == 1
    row = json.loads((runner.folder / "results.jsonl").read_text())
    assert row["run_result"] == "failed" and "clarification" in row["summary"]
