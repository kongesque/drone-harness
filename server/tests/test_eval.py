import json

import pytest

from conftest import FakeLLM, ok_review, speed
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
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=speed(0.01),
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
                            time_scale=speed(0.01), runtime_dir=tmp_path)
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
    runner = BaselineRunner(Planner(llm, model="m"), scenarios, repetitions=1, time_scale=speed(0.01), runtime_dir=tmp_path)
    result = runner.run()
    assert (result["passed"], result["strict_passed"]) == (2, 1)
    totals = regrade(runner.folder)  # uses the bundled scenario definitions by id
    assert (totals["passed"], totals["strict_passed"]) == (2, 1)
    assert totals["strict_failures"][0]["scenario"] == "simple_backward_2_land"


def test_regrade_uses_the_suite_the_run_was_flown_with(tmp_path):
    scenarios = [scenario(id="simple_forward_2_land", command="Take off to 2 m, fly forward 2 m, land.",
                          oracle={"min_alt_m": 1.5, "min_path_m": 1.5}, reference_plans=["tk(2);mf(2);ld;"])]
    runner = BaselineRunner(Planner(FakeLLM("tk(2);mf(2);ld;", ok_review()), model="m"), scenarios, repetitions=1,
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
    runner = BaselineRunner(planner, scenarios, repetitions=1, time_scale=speed(0.01), runtime_dir=tmp_path)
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
                         categories=("simple",), time_scale=speed(0.01),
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


def test_benchmark_list_carries_server_defaults_and_validates_inputs(sim_drone, tmp_path):
    from drone_harness.api.server import WebApp
    from drone_harness.chats import ChatStore
    from drone_harness.cli import main as cli_main
    from drone_harness.eval import BenchmarkHost
    from drone_harness.mission import FlightSession

    with pytest.raises(ValueError, match="Unknown category"):
        load_scenarios(categories=("bogus",))
    planner = Planner(FakeLLM("tk(1);ld;", ok_review()), model="deepseek-v4-pro", thinking=True)
    with pytest.raises(ValueError, match="positive"):
        BenchmarkHost(planner, runtime_dir=tmp_path, time_scale=0)
    with pytest.raises(ValueError, match="category"):
        BenchmarkHost(planner, runtime_dir=tmp_path, categories=())
    with pytest.raises(SystemExit):
        cli_main(["--baseline", "--time-scale", "0"])

    store = ChatStore(tmp_path / "chats.sqlite3")
    app = WebApp(FlightSession(sim_drone), port=0, store=store)
    host = BenchmarkHost(planner, runtime_dir=tmp_path, categories=("simple",), time_scale=speed(0.01),
                         on_session=lambda s: setattr(app, "session", s))
    app.benchmark = host
    get, post = serve(app)
    try:
        # Attaching BenchmarkHost turns off mission saving consistently across chats and bridge.
        assert get("/api/ui/chats")[1] == {"saving": False, "current": None, "chats": [], "benchmark": True}
        status, body = get("/api/ui/benchmarks")
        assert status == 200
        assert (body["model"], body["thinking"], body["active"]) == ("deepseek-v4-pro", "high", None)
        for bad in (
            {"type": "benchmark.start", "size": 3},
            {"type": "benchmark.start", "model": "deepseek-flash"},
            {"type": "benchmark.start", "model": {"id": ""}},
            {"type": "benchmark.start", "thinking": ""},
            {"type": "benchmark.start", "thinking": 1},
        ):
            assert post(bad)[0] == 409
        with pytest.raises(ValueError, match="Repetitions"):
            host.start(repetitions=0)
        with pytest.raises(ValueError, match="Limit"):
            host.start(limit=0)
    finally:
        app.shutdown()


def test_benchmark_refuses_to_interrupt_an_active_flight_and_restores_idle_session_afterwards(sim_drone, tmp_path):
    import time
    from drone_harness.api.server import WebApp
    from drone_harness.eval import BenchmarkHost
    from drone_harness.mission import FlightSession

    replies = ["tk(1);ld;", ok_review()] * 4
    app = WebApp(FlightSession(sim_drone), port=0)
    host = BenchmarkHost(Planner(FakeLLM(*replies), model="deepseek-flash"), runtime_dir=tmp_path,
                         categories=("simple",), time_scale=speed(0.01),
                         on_session=lambda s: setattr(app, "session", s))
    app.benchmark = host
    get, post = serve(app)
    try:
        # Starting a baseline while an interactive flight is in the air is refused.
        assert post({"type": "run.start", "instruction": "/dsl tk(1);hv(60);ld;"})[0] == 202
        deadline = time.monotonic() + 5
        while not app.session.busy and time.monotonic() < deadline:
            time.sleep(0.02)
        status, declined = post({"type": "benchmark.start", "size": "quick"})
        assert status == 409 and "Finish the mission" in declined["reason"]
        assert post({"type": "safety.stop", "action": "land"})[0] == 202
        while (app.session.busy or app.session.drone.flying) and time.monotonic() < deadline:
            time.sleep(0.02)

        # Now start a baseline run and verify the idle session returns once it finishes.
        runner = host.start(limit=1, repetitions=1)
        wait_until_done(host)
        assert runner.folder.is_dir()
        # After the baseline finishes, app.session is a live interactive simulator session again.
        assert app.session.interactive is True and not app.session._stop.is_set()
        assert app.session.drone.tello.time_scale == sim_drone.tello.time_scale
        events = get("/api/ui/events?after=0")[1]["events"]
        assert "benchmark" not in events[0]
        assert post({"type": "drone.reset"}) == (202, {"accepted": True})
        assert app.session.drone.tello.time_scale == sim_drone.tello.time_scale
        assert post({"type": "run.start", "instruction": "/dsl tk(1);ld;"}) == (202, {"accepted": True})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            events = get("/api/ui/events?after=0")[1]["events"]
            if any(e["type"] == "run.finished" and e["outcome"] == "success" for e in events):
                break
            time.sleep(0.05)
        else:
            pytest.fail("Interactive flight did not finish on the restored idle session")
    finally:
        app.shutdown()


def test_cancelling_or_shutting_down_a_running_baseline_marks_episodes_and_stops_cleanly(sim_drone, tmp_path):
    import threading
    import time
    from drone_harness.api.server import WebApp
    from drone_harness.eval import BenchmarkHost
    from drone_harness.mission import FlightSession

    entered = threading.Event()
    release = threading.Event()

    class SlowLLM:
        def __init__(self):
            from types import SimpleNamespace
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **request):
            from types import SimpleNamespace
            entered.set()
            release.wait(timeout=5)
            return SimpleNamespace(model=request["model"], usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
                                   choices=[SimpleNamespace(message=SimpleNamespace(content="tk(1);hv(10);ld;"))])

    app = WebApp(FlightSession(sim_drone), port=0)
    done_results = []
    host = BenchmarkHost(Planner(SlowLLM(), model="deepseek-flash"), runtime_dir=tmp_path,
                         categories=("simple",), time_scale=0.05,
                         on_session=lambda s: setattr(app, "session", s),
                         on_done=lambda _runner, result: done_results.append(result))
    app.benchmark = host
    get, post = serve(app)
    try:
        assert post({"type": "benchmark.start", "size": "quick"}) == (202, {"accepted": True})
        assert entered.wait(timeout=5)
        # During a baseline episode, session.started carries benchmark=True and commands are blocked.
        session_started = get("/api/ui/events?after=0")[1]["events"][0]
        assert session_started["type"] == "session.started" and session_started.get("benchmark") is True
        for blocked in (
            {"type": "run.start", "instruction": "/dsl tk(1);ld;"},
            {"type": "plan.reject", "runId": "r1", "planId": "p1"},
            {"type": "question.skip", "runId": "r1"},
            {"type": "chat.new"},
            {"type": "chat.resume", "chatId": "abc"},
            {"type": "chat.delete_all"},
            {"type": "drone.reset"},
        ):
            status, body = post(blocked)
            assert status == 409 and "baseline is running" in body["reason"]

        # Emergency kill stops the baseline without overwriting the episode's killed safety state,
        # and does not grade the cancelled episode.
        episode_session = app.session
        assert post({"type": "safety.stop", "action": "kill"}) == (202, {"accepted": True})
        wait_until_done(host)
        release.set()
        safety_events = [e for e in episode_session.events_after(0) if e["type"] == "safety.state"]
        assert safety_events and safety_events[-1]["state"] == "killed"
        assert done_results[-1]["status"] == "cancelled" and done_results[-1]["completed"] == 0
        run_id = get("/api/ui/benchmarks")[1]["runs"][0]["id"]
        assert get(f"/api/ui/benchmarks/{run_id}")[1]["run"]["status"] == "cancelled"
        assert app.session.interactive is True

        # Wait until the next wall-clock second to start a second run, then shut down mid-run.
        while host.runner and host.runner.folder.name == time.strftime("%Y%m%d_%H%M%S"):
            time.sleep(0.05)
        entered.clear()
        release.clear()
        second = host.start(limit=2, repetitions=1)
        assert entered.wait(timeout=5)
        app.shutdown()
        release.set()
        assert not host.running
        saved = json.loads((second.folder / "summary.json").read_text())
        assert saved["status"] == "cancelled"
    finally:
        release.set()
        app.shutdown()


def test_symlinks_unicode_ids_corrupt_files_and_deleted_folders_are_handled_safely(tmp_path):
    import shutil
    from drone_harness.eval import BenchmarkHost
    from drone_harness.eval.results import list_runs, load_run

    root = tmp_path / "baselines"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "config.json").write_text(json.dumps({"scenarios": [{}], "repetitions": 1}))

    # Symlink with a valid run-id name must never be read or deleted.
    link = root / "20260102_120000"
    link.symlink_to(outside, target_is_directory=True)
    # Non-ASCII digits must not match RUN_ID.
    unicode_dir = root / "٢٠٢٦٠١٠٢_١٢٠٠٠٠"
    unicode_dir.mkdir()
    (unicode_dir / "config.json").write_text(json.dumps({"scenarios": [{}], "repetitions": 1}))
    # Corrupt summary.json and null repetitions must not crash list_runs or load_run.
    corrupt = root / "20260103_120000"
    corrupt.mkdir()
    (corrupt / "config.json").write_text(json.dumps({"scenarios": [{}], "repetitions": None}))
    (corrupt / "summary.json").write_text("[]")
    (corrupt / "results.jsonl").write_text('{"index": 1, "checks": "bad"}\n')

    runs = list_runs(root)
    assert [r["id"] for r in runs] == ["20260103_120000"]
    assert runs[0]["repetitions"] == 0 and runs[0]["total"] == 0
    assert load_run(root, "20260102_120000") is None
    assert load_run(root, "٢٠٢٦٠١٠٢_١٢٠٠٠٠") is None
    assert load_run(root, "20260103_120000")["episodes"][0]["failedChecks"] == []

    host = BenchmarkHost(Planner(FakeLLM("tk(1);ld;", ok_review()), model="deepseek-flash"),
                         runtime_dir=tmp_path, categories=("simple",), time_scale=speed(0.01))
    with pytest.raises(ValueError, match="No such run"):
        host.delete("20260102_120000")
    assert outside.is_dir() and (outside / "config.json").is_file()
    with pytest.raises(ValueError, match="No such run"):
        host.delete("٢٠٢٦٠١٠٢_١٢٠٠٠٠")

    # Deleting the latest finished run clears host.runner so it is no longer reported by live().
    runner = host.start(limit=1, repetitions=1)
    wait_until_done(host)
    run_id = runner.folder.name
    host.delete(run_id)
    assert host.runner is None and host.live() == (None, None)
    assert load_run(root, run_id) is None

    # If a finished run's folder is removed externally on disk, live() drops the stale reference.
    import time
    while run_id == time.strftime("%Y%m%d_%H%M%S"):
        time.sleep(0.05)
    runner2 = host.start(limit=1, repetitions=1)
    wait_until_done(host)
    shutil.rmtree(runner2.folder)
    assert host.live() == (None, None) and host.runner is None
