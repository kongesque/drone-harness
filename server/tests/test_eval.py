import json
import threading

import pytest

from conftest import FakeLLM, speed
from drone_harness.eval import CATEGORIES, BaselineRunner, Scenario, grade, load_scenarios, plan_skills
from drone_harness.eval.scenarios import quick_scenarios
from drone_harness.flight import Envelope
from drone_harness.planner import Planner


def test_bundled_suite_has_75_tt_scale_scenarios():
    scenarios = load_scenarios()
    assert len(scenarios) == 75
    assert {s.category for s in scenarios} == {"simple", "compound", "complex"}
    assert max(s.oracle.get("min_alt_m", 0) for s in scenarios) <= 3.0


def test_full_suite_keeps_upstream_lengths():
    tt = {s.id: s for s in load_scenarios()}
    full = load_scenarios(suite="full")
    assert [s.id for s in full] == list(tt)
    for s in full:
        assert s.command == tt[s.id].upstream_command
        for key in ("min_alt_m", "min_path_m", "min_end_dist_m", "max_end_dist_m"):
            if key in s.oracle:
                assert s.oracle[key] == pytest.approx(2 * tt[s.id].oracle[key], abs=1e-6), (s.id, key)
    with pytest.raises(ValueError):
        load_scenarios(suite="huge")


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
    llm = FakeLLM("tk(1);mf(1);ld;", "sq(1);ld;")
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=speed(0.01),
                            envelope=Envelope(max_height_m=3.0), runtime_dir=tmp_path)
    result = runner.run()
    assert result["status"] == "completed" and result["passed"] == 2, result
    rows = [json.loads(line) for line in (runner.folder / "results.jsonl").read_text().splitlines()]
    assert [r["scenario"] for r in rows] == ["forward", "air_square"]
    assert rows[1]["metrics"]["path_length_m"] == pytest.approx(4, abs=0.3)
    assert "1 command ago (the previous command): tk(1.5);sq(1);ld;" in llm.requests[1]["messages"][-1]["content"]
    assert (runner.folder / "results.csv").read_text().count("\n") == 3


def test_question_fails_episode_without_operator(tmp_path):
    llm = FakeLLM('l("How far?");')
    runner = BaselineRunner(Planner(llm, model="m"), [scenario(oracle={"min_alt_m": 0.5})], repetitions=1,
                            time_scale=speed(0.01), runtime_dir=tmp_path)
    result = runner.run()
    assert result["failed"] == 1
    row = json.loads((runner.folder / "results.jsonl").read_text())
    assert row["run_result"] == "failed" and "clarification" in row["summary"]


# ---- strict path check -------------------------------------------------------
from drone_harness.eval import regrade
from drone_harness.eval.__main__ import main as command
from drone_harness.eval.strict import path_check, reference_path, start_pose


def flown(dsl, initial_state=None):
    """Ground-truth-shaped samples for a plan flown exactly."""
    start, airborne = start_pose(initial_state)
    return [{"x": x, "y": y, "z": z, "yaw": yaw} for x, y, z, yaw in reference_path(dsl, start, airborne=airborne)]


@pytest.mark.parametrize("reference, actual, ok", [
    ("tk(1);tccw(90);ld;", "tk(1);tccw(90);ld;", True),
    ("tk(1);tccw(90);ld;", "tk(1);tcw(90);ld;", False),          # turned the wrong way
    ("tk(1);ml(1);ld;", "tk(1);mr(1);ld;", False),               # wrong side
    ("tk(1);mf(1);mr(1);ld;", "tk(1);mr(1);mf(1);ld;", False),   # right moves, wrong order
    ("tk(1);sq(1);ld;", "tk(1);sqccw(1);ld;", False),            # mirrored square
    ("tk(1);sq(1);ld;", "tk(1);mf(1);tcw(90);mf(1);tcw(90);mf(1);tcw(90);mf(1);ld;", True),  # no trailing turn
    ("tk(1);sq(1);ld;", "tk(1);o;sq(1);ld;", True),              # o at the takeoff heading is a no-op
    ("tk(1);mf(1);ld;", "tk(1);mf(1);", False),                  # did not land
])
def test_path_check(reference, actual, ok):
    assert path_check(flown(actual), [reference], None)["ok"] is ok


def test_path_check_uses_the_scenario_start_pose():
    start = {"mode": "airborne", "altitude_m": 1.5, "heading_deg": 90, "position_ne_m": [-1.0, 1.0]}
    assert path_check(flown("mu(1);sq(1);ld;", start), ["mu(1);4{mf(1);hv(1);tcw(90)};ld;"], start)["ok"]
    # Facing the takeoff heading first rotates the whole square: wrong.
    assert not path_check(flown("mu(1);o;sq(1);ld;", start), ["mu(1);sq(1);ld;"], start)["ok"]


@pytest.mark.parametrize("suite", ["tt", "full"])
def test_every_bundled_scenario_has_valid_references(suite):
    for s in load_scenarios(suite=suite):
        assert s.reference_plans, s.id
        for ref in s.reference_plans:
            assert path_check(flown(ref, s.initial_state), [ref], s.initial_state)["distance"] == 0


def test_runner_records_strict_result_and_regrade_matches(tmp_path, capsys):
    scenarios = [scenario(id="simple_forward_2_land", command="Take off to 1 m, fly forward 1 m, land.",
                          oracle={"min_alt_m": 0.75, "min_path_m": 0.75}, reference_plans=["tk(1);mf(1);ld;"]),
                 scenario(id="simple_backward_2_land", command="Take off to 1 m, fly backward 1 m, land.",
                          oracle={"min_alt_m": 0.75, "min_path_m": 0.75}, reference_plans=["tk(1);mb(1);ld;"])]
    llm = FakeLLM("tk(1);mf(1);ld;", "tk(1);mf(1);ld;")  # second goes the wrong way
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=speed(0.01), runtime_dir=tmp_path)
    result = runner.run()
    assert (result["passed"], result["strict_passed"]) == (2, 1)
    totals = regrade(runner.folder)  # uses the bundled scenario definitions by id
    assert (totals["passed"], totals["strict_passed"]) == (2, 1)
    assert totals["strict_failures"][0]["scenario"] == "simple_backward_2_land"
    # The same from the command line.
    (runner.folder / "regrade.csv").unlink()
    capsys.readouterr()
    assert command(["regrade", str(runner.folder)]) == 0
    said = capsys.readouterr().out
    assert "Oracle: 2/2  Strict (oracle + path): 1/2" in said and "  simple    oracle 2/2  strict 1/2" in said
    assert "path mismatch #2 simple_backward_2_land: tk(1);mf(1);ld;" in said and "oracle fail" not in said
    assert f"Wrote {runner.folder / 'regrade.csv'} and regrade.json" in said
    assert (runner.folder / "regrade.csv").is_file()
    assert json.loads((runner.folder / "regrade.json").read_text())["strict_passed"] == 1


def test_regrading_a_folder_without_episodes_says_so(tmp_path, capsys):
    assert command(["regrade", str(tmp_path)]) == 1
    assert f"No episodes found in {tmp_path}" in capsys.readouterr().err


def test_regrade_uses_the_suite_the_run_was_flown_with(tmp_path):
    scenarios = [scenario(id="simple_forward_2_land", command="Take off to 2 m, fly forward 2 m, land.",
                          oracle={"min_alt_m": 1.5, "min_path_m": 1.5}, reference_plans=["tk(2);mf(2);ld;"])]
    runner = BaselineRunner(Planner(FakeLLM("tk(2);mf(2);ld;"), model="m"), scenarios, repetitions=1,
                            time_scale=speed(0.01), runtime_dir=tmp_path, suite="full",
                            envelope=Envelope(max_height_m=6.5, max_radius_m=10))
    assert runner.run()["strict_passed"] == 1
    assert json.loads((runner.folder / "config.json").read_text())["suite"] == "full"
    assert regrade(runner.folder)["strict_passed"] == 1  # the tt references (1 m) would not match


# ---- hover measure -------------------------------------------------------------
from drone_harness.eval.grading import compute_metrics


def timeline(*phases, z=1.0):
    """Samples at 10 Hz. Each phase: (seconds, dx m/s, dz m/s, dyaw deg/s)."""
    t = x = yaw = 0.0
    samples = [{"t": 0.0, "x": 0.0, "y": 0.0, "z": z, "yaw": 0.0, "flying": True, "active": True}]
    for seconds, vx, vz, vyaw in phases:
        for _ in range(round(seconds * 10)):
            t, x, z, yaw = t + 0.1, x + vx / 10, z + vz / 10, yaw + vyaw / 10
            samples.append({"t": round(t, 2), "x": x, "y": 0.0, "z": z, "yaw": yaw, "flying": True, "active": True})
    return samples


def test_hover_counts_holding_still():
    assert compute_metrics(timeline((3, 0, 0, 0)))["hover_s"] == pytest.approx(3, abs=0.15)


def test_turning_or_climbing_in_place_is_not_hover():
    m = compute_metrics(timeline((4, 0, 0, 90), (4, 0, 0.5, 0)))
    assert m["hover_s"] == 0
    assert m["hover_low_speed_s"] > 7  # the upstream measure counted both


def test_short_stops_between_commands_are_not_hover():
    stops = [(0.5, 0, 0, 0), (2, 0.5, 0, 0)] * 4
    assert compute_metrics(timeline(*stops))["hover_s"] == 0
    assert compute_metrics(timeline(*stops, (1.5, 0, 0, 0)))["hover_s"] == pytest.approx(1.5, abs=0.15)


# ---- the runner, without a command around it -------------------------------------

def test_a_runs_summary_counts_by_category_and_names_the_failed_checks(tmp_path):
    scenarios = [scenario(id="up", command="Take off to 1 m, land.", oracle={"min_alt_m": 0.75}),
                 scenario(id="high", category="compound", command="Take off to 2 m, land.", oracle={"min_alt_m": 1.75})]
    runner = BaselineRunner(Planner(FakeLLM("tk(1);ld;", "tk(1);ld;"), model="m"), scenarios, repetitions=1,
                            time_scale=speed(0.01), runtime_dir=tmp_path)
    runner.run()
    summary = json.loads((runner.folder / "summary.json").read_text())
    assert (summary["status"], summary["completed"], summary["passed"], summary["total"]) == ("completed", 2, 1, 2)
    assert summary["by_category"]["compound"] == {"total": 1, "passed": 0, "strict_passed": 0}
    rows = [json.loads(line) for line in (runner.folder / "results.jsonl").read_text().splitlines()]
    assert [r["scenario"] for r in rows] == ["up", "high"] and not rows[1]["checks"]["min_alt_m"]["ok"]


def test_the_quick_check_flies_one_scenario_of_each_category():
    assert [s.category for s in quick_scenarios()] == list(CATEGORIES)
    with pytest.raises(ValueError, match="Unknown category"):
        load_scenarios(categories=("bogus",))


@pytest.mark.parametrize("killed", [False, True])
def test_cancelling_a_run_stops_it_and_does_not_grade_the_flight_under_way(tmp_path, killed):
    entered, release = threading.Event(), threading.Event()

    class SlowLLM(FakeLLM):
        def create(self, **request):
            entered.set()
            release.wait(timeout=5)
            return super().create(**request)

    runner = BaselineRunner(Planner(SlowLLM("tk(1);hv(10);ld;"), model="m"), [scenario(), scenario(id="t")],
                            repetitions=1, time_scale=speed(0.01), runtime_dir=tmp_path)
    result = {}
    thread = threading.Thread(target=lambda: result.update(runner.run()), daemon=True)
    thread.start()
    try:
        assert entered.wait(timeout=5)
        session = runner.session
        if killed:
            session.emergency()
        runner.cancel()
    finally:
        release.set()
        thread.join(timeout=30)
    assert not thread.is_alive()
    assert (result["status"], result["completed"], result["cancel_requested"]) == ("cancelled", 0, True)
    assert json.loads((runner.folder / "summary.json").read_text())["status"] == "cancelled"
    assert (runner.folder / "results.jsonl").read_text() == ""
    # An emergency stop stays one: the runner does not ask a killed drone to land.
    states = [e["state"] for e in session.events_after(0) if e["type"] == "safety.state"]
    assert states[-1] == "killed" if killed else "landing" in states
