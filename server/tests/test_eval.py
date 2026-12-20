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


# ---- strict path check -------------------------------------------------------
from drone_harness.eval import regrade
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


def test_runner_records_strict_result_and_regrade_matches(tmp_path):
    scenarios = [scenario(id="simple_forward_2_land", command="Take off to 1 m, fly forward 1 m, land.",
                          oracle={"min_alt_m": 0.75, "min_path_m": 0.75}, reference_plans=["tk(1);mf(1);ld;"]),
                 scenario(id="simple_backward_2_land", command="Take off to 1 m, fly backward 1 m, land.",
                          oracle={"min_alt_m": 0.75, "min_path_m": 0.75}, reference_plans=["tk(1);mb(1);ld;"])]
    llm = FakeLLM("tk(1);mf(1);ld;", ok_review(), "tk(1);mf(1);ld;", ok_review())  # second goes the wrong way
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=0.01, runtime_dir=tmp_path)
    result = runner.run()
    assert (result["passed"], result["strict_passed"]) == (2, 1)
    totals = regrade(runner.folder)  # uses the bundled scenario definitions by id
    assert (totals["passed"], totals["strict_passed"]) == (2, 1)
    assert totals["strict_failures"][0]["scenario"] == "simple_backward_2_land"


def test_regrade_uses_the_suite_the_run_was_flown_with(tmp_path):
    scenarios = [scenario(id="simple_forward_2_land", command="Take off to 2 m, fly forward 2 m, land.",
                          oracle={"min_alt_m": 1.5, "min_path_m": 1.5}, reference_plans=["tk(2);mf(2);ld;"])]
    runner = BaselineRunner(Planner(FakeLLM("tk(2);mf(2);ld;", ok_review()), model="m"), scenarios, repetitions=1,
                            time_scale=0.01, runtime_dir=tmp_path, suite="full",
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


def serve(app):
    """Serves `app` on a free port; returns get and post helpers for its HTTP API."""
    import threading
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    threading.Thread(target=app.serve_forever, daemon=True).start()
    host = app.url.removeprefix("http://")

    def call(path, body=None):
        headers = {"Host": host}
        data = None
        if body is not None:
            headers.update({"Origin": app.url, "Content-Type": "application/json"})
            data = json.dumps(body).encode()
        try:
            with urlopen(Request(app.url + path, data=data, headers=headers)) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    return (lambda path: call(path)), (lambda body: call("/api/ui/command", body))


def wait_until_done(host, timeout=30.0):
    import time

    deadline = time.monotonic() + timeout
    while host.running and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not host.running


def test_benchmark_endpoints_list_runs_and_episodes(sim_drone, tmp_path):
    from drone_harness.api.server import WebApp
    from drone_harness.eval import BenchmarkHost
    from drone_harness.mission import FlightSession

    scenarios = [scenario(id="up", command="Take off to 1 m, land.", oracle={"min_alt_m": 0.75}),
                 scenario(id="high", category="compound", command="Take off to 2 m, land.", oracle={"min_alt_m": 1.75})]
    planner = Planner(FakeLLM("tk(1);ld;", ok_review(), "tk(1);ld;", ok_review()), model="m")
    runner = BaselineRunner(planner, scenarios, repetitions=1, time_scale=0.01, runtime_dir=tmp_path)
    runner.run()
    (tmp_path / "baselines" / "20260101_000000").mkdir()  # no config: not a run
    (tmp_path / "baselines" / "notes").mkdir()
    app = WebApp(FlightSession(sim_drone), port=0)
    get, post = serve(app)
    try:
        # A flight server started without --baseline is not a benchmark server.
        assert get("/api/ui/chats")[1]["benchmark"] is False
        assert get("/api/ui/benchmarks")[0] == 404
        assert get(f"/api/ui/benchmarks/{runner.folder.name}")[0] == 404
        assert post({"type": "benchmark.delete", "id": runner.folder.name})[0] == 409
        app.benchmark = BenchmarkHost(planner, runtime_dir=tmp_path)
        assert get("/api/ui/chats")[1]["benchmark"] is True
        status, body = get("/api/ui/benchmarks")
        assert status == 200 and body["active"] is None
        [run] = body["runs"]
        assert run["id"] == runner.folder.name and run["status"] == "completed"
        assert (run["completed"], run["passed"], run["total"]) == (2, 1, 2)
        assert run["byCategory"]["compound"] == {"total": 1, "passed": 0, "strictPassed": 0}
        status, detail = get(f"/api/ui/benchmarks/{run['id']}")
        assert status == 200 and [e["scenario"] for e in detail["episodes"]] == ["up", "high"]
        assert detail["episodes"][1]["failedChecks"][0]["name"] == "min_alt_m"
        assert "events" not in detail["episodes"][0]
        assert get("/api/ui/benchmarks/..%2F..")[0] == 404
        assert get("/api/ui/benchmarks/20260101_000000")[0] == 404
        # Deleting: only a run, and only once.
        assert post({"type": "benchmark.delete", "id": "../notes"}) == (409, {"accepted": False, "reason": "No such run."})
        assert post({"type": "benchmark.delete", "id": "20260101_000000"})[0] == 409
        assert post({"type": "benchmark.delete", "id": run["id"]}) == (202, {"accepted": True})
        assert not runner.folder.exists() and get("/api/ui/benchmarks")[1]["runs"] == []
        assert post({"type": "benchmark.delete", "id": run["id"]})[0] == 409
    finally:
        app.shutdown()


def test_the_benchmark_page_starts_a_run_with_its_model_and_thinking(sim_drone, tmp_path):
    from drone_harness.api.server import WebApp
    from drone_harness.eval import BenchmarkHost
    from drone_harness.mission import FlightSession

    replies = ["tk(1);ld;", ok_review()] * 8
    app = WebApp(FlightSession(sim_drone), port=0)
    sessions = []
    host = BenchmarkHost(Planner(FakeLLM(*replies), model="deepseek-flash"), runtime_dir=tmp_path,
                         categories=("simple",), time_scale=0.01,
                         on_session=lambda s: (sessions.append(s), setattr(app, "session", s)))
    app.benchmark = host
    get, post = serve(app)
    try:
        assert post({"type": "benchmark.start", "size": "huge"}) == (409, {"accepted": False, "reason": "Unknown run size 'huge'."})
        assert post({"type": "benchmark.start", "model": {"id": "gpt"}})[0] == 409
        assert post({"type": "benchmark.start", "size": "quick", "model": {"id": "deepseek-v4-pro"},
                     "thinking": "high"}) == (202, {"accepted": True})
        assert get("/api/ui/benchmarks")[1]["active"] == host.runner.folder.name
        # One run at a time.
        assert post({"type": "benchmark.start", "size": "quick"})[0] == 409
        assert post({"type": "benchmark.delete", "id": host.runner.folder.name}) == (
            409, {"accepted": False, "reason": "Stop the run before deleting it."})
        wait_until_done(host)
        [run] = get("/api/ui/benchmarks")[1]["runs"]
        assert (run["model"], run["thinking"], run["total"], run["completed"]) == ("deepseek-v4-pro", "high", 3, 3)
        assert len(sessions) == 3
    finally:
        app.shutdown()


def test_an_unfinished_run_without_a_runner_reads_as_interrupted(tmp_path):
    from drone_harness.eval.results import list_runs

    folder = tmp_path / "20260101_120000"
    folder.mkdir()
    (folder / "config.json").write_text(json.dumps({"mode": "agentic", "repetitions": 5, "scenarios": [{}] * 3}))
    (folder / "summary.json").write_text(json.dumps({"status": "running", "completed": 4, "passed": 3}))
    [run] = list_runs(tmp_path)
    assert (run["status"], run["total"], run["completed"]) == ("interrupted", 15, 4)
    # The same run while its runner is attached is going, not interrupted.
    assert list_runs(tmp_path, folder.name, {"status": "running"})[0]["status"] == "running"
