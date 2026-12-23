"""What the Evaluation page asks of the server: which models can fly, starting them, and both experiments' results."""
import json
import sys
import time

import pytest

from conftest import FakeLLM, serve, speed, wait_until_done
from drone_harness.api.server import WebApp
from drone_harness.eval import BenchmarkHost
from drone_harness.eval.catalog import ModelCatalog
from drone_harness.eval.experiments import FeedbackResults, comparison
from drone_harness.eval.models import LOCAL_MODELS, folder_name, write_summary
from drone_harness.mission import FlightSession
from drone_harness.planner import Planner

SMALL = "ollama/qwen3.5:2b-q4_K_M"


@pytest.fixture(autouse=True)
def nothing_set_up(monkeypatch):
    """No API key, and an Ollama address where nobody answers; the `ollama` fixture puts a stub there."""
    for name in ("DEEPSEEK_API_KEY", "DRONE_HARNESS_MODEL", "DRONE_HARNESS_THINKING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DRONE_HARNESS_OLLAMA_URL", "http://127.0.0.1:9")


def deepseek(replies=8):
    return Planner(FakeLLM(*["tk(1);ld;"] * replies), model="deepseek-flash")


def new_host(planner, folder, **options):
    return BenchmarkHost(planner, runtime_dir=folder, time_scale=speed(0.01), **options)


# ---- which models can fly ----------------------------------------------------

def test_every_model_is_listed_with_why_it_cannot_be_used(monkeypatch):
    rows = {m["id"]: m for m in ModelCatalog().models()}
    assert list(rows) == ["deepseek-flash", "deepseek-v4-pro", *(f"ollama/{m}" for m in LOCAL_MODELS)]
    assert rows["deepseek-flash"] == {"id": "deepseek-flash", "local": False, "available": False, "reason": "No API key"}
    assert rows[SMALL] == {"id": SMALL, "local": True, "available": False, "reason": "Ollama is not running"}
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-secret")
    listed = ModelCatalog().models()
    assert listed[0]["available"] and "sk-secret" not in json.dumps(listed)


def test_installed_models_that_can_chat_are_offered(ollama):
    ollama.models = [{"name": "qwen3.5:2b-q4_K_M", "digest": "a"}, {"name": "tiny:1b", "digest": "b"},
                     {"name": "nomic-embed-text:latest", "digest": "c"},
                     {"name": "big:cloud", "digest": "d", "remote_host": "https://ollama.com"}]
    ollama.abilities = {"nomic-embed-text:latest": ["embedding"]}
    catalog = ModelCatalog()
    rows = {m["id"]: m for m in catalog.models()}
    assert rows[SMALL]["available"] and rows["ollama/tiny:1b"]["available"]
    assert rows["ollama/gemma4:e2b-it-qat"]["reason"] == "Not downloaded"
    assert "ollama/nomic-embed-text:latest" not in rows and "ollama/big:cloud" not in rows
    # Opening the page twice asks Ollama once.
    asked = len(ollama.requests)
    ollama.models = []
    assert {m["id"]: m for m in catalog.models()} == rows and len(ollama.requests) == asked


def test_an_ollama_that_answers_nonsense_counts_as_not_running(ollama):
    for models in ("oops", [3], [{"digest": "a"}]):
        ollama.models = models
        assert all(m["reason"] == "Ollama is not running" for m in ModelCatalog().models() if m["local"])


def test_a_slow_ollama_does_not_hold_up_the_list_of_runs(sim_drone, tmp_path):
    class Slow(ModelCatalog):
        def installed(self, *, fresh=False):
            raise AssertionError("the runs are read every two seconds, and must not ask Ollama")

    app = WebApp(FlightSession(sim_drone), port=0)
    app.benchmark = new_host(deepseek(), tmp_path, catalog=Slow())
    get, _ = serve(app)
    try:
        assert get("/api/ui/benchmarks")[0] == get("/api/ui/benchmarks/comparison")[0] == 200
        assert get("/api/ui/benchmarks/feedback")[1]["runs"] == []
    finally:
        app.shutdown()


# ---- starting a run ----------------------------------------------------------

def test_a_local_model_is_loaded_flown_and_unloaded(ollama, sim_drone, tmp_path):
    ollama.models = [{"name": "qwen3.5:2b-q4_K_M", "digest": "a1"}]
    app = WebApp(FlightSession(sim_drone), port=0)
    host = new_host(deepseek(), tmp_path, on_session=lambda s: setattr(app, "session", s))
    app.benchmark = host
    get, post = serve(app)
    start = {"type": "benchmark.start", "size": "quick", "model": {"id": SMALL}}
    try:
        [row] = [m for m in get("/api/ui/benchmarks/models")[1]["models"] if m["id"] == SMALL]
        assert row["available"]
        assert post({**start, "thinking": "high"}) == (409, {"accepted": False, "reason": "Local models run with thinking off."})
        missing = post({**start, "model": {"id": "ollama/gemma4:e2b-it-qat"}})
        assert missing[0] == 409 and "ollama pull gemma4:e2b-it-qat" in missing[1]["reason"]
        assert post({**start, "plan": "plain", "thinking": "instant"}) == (202, {"accepted": True})
        wait_until_done(host)
        [run] = get("/api/ui/benchmarks")[1]["runs"]
        assert (run["status"], run["mode"], run["model"], run["completed"]) == ("completed", "plain", SMALL, 3)
        assert run["loadingModel"] is False
        calls = [(path, body.get("keep_alive")) for path, body in ollama.requests if path != "/api/show"]
        assert calls[0] == ("/api/generate", "30m") and calls[-1] == ("/api/generate", 0)  # loaded, then unloaded
        chats = [body for path, body in ollama.requests if path == "/api/chat"]
        assert len(chats) == 3 and not any(body["think"] for body in chats)  # one try each
        config = json.loads((host.runner.folder / "config.json").read_text("utf-8"))
        assert config["provider"]["digest"] == "a1"
    finally:
        app.shutdown()
    # Ordinary missions still know only DeepSeek's models.
    with pytest.raises(ValueError, match="not available"):
        deepseek().with_model(SMALL)


def test_a_model_that_does_not_load_ends_the_run_with_the_reason(ollama, tmp_path):
    ollama.models = [{"name": "qwen3.5:2b-q4_K_M", "digest": "a"}]
    ollama.load_error = "not enough memory"
    done = []
    host = new_host(None, tmp_path, on_done=lambda runner, result: done.append(result))
    host.start_size("quick", model=SMALL)
    wait_until_done(host)
    assert done[0]["status"] == "error" and "not enough memory" in done[0]["error"] and done[0]["completed"] == 0
    # The host is free again.
    ollama.load_error = None
    while host.runner.folder.name == time.strftime("%Y%m%d_%H%M%S"):
        time.sleep(0.05)
    host.start_size("quick", model=SMALL, plan="harness")
    wait_until_done(host)
    assert done[1]["status"] == "completed" and done[1]["mode"] == "agentic"


def test_a_model_that_cannot_be_used_is_refused_and_nothing_is_left(tmp_path):
    host = new_host(None, tmp_path)
    for model, reason in ((None, "Choose a model"), (SMALL, "Ollama is not running"), ("gpt", "not available"),
                          ("deepseek-flash", "DEEPSEEK_API_KEY")):
        with pytest.raises(ValueError, match=reason):
            host.start_size("quick", model=model)
    assert not host.running and host.live() == (None, None) and not (tmp_path / "baselines").exists()


def test_a_request_without_a_plan_setting_keeps_the_servers_own(tmp_path):
    host = new_host(deepseek(), tmp_path, plan="context", categories=("simple",))
    assert host.start_size("quick").progress["mode"] == "context"
    wait_until_done(host)
    while host.runner.folder.name == time.strftime("%Y%m%d_%H%M%S"):
        time.sleep(0.05)
    assert host.start_size("quick", plan="harness").progress["mode"] == "agentic"
    wait_until_done(host)


# ---- the model comparison's results ------------------------------------------

def write_run(folder, model, completed, strict, total=225, **summary):
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"model": model}))
    (folder / "summary.json").write_text(json.dumps({
        "status": "completed", "completed": completed, "total": total, "passed": completed, "strict_passed": strict,
        "scenario_count": min(75, total),
        "by_category": {"simple": {"total": completed, "passed": completed, "strict_passed": strict}}, **summary}))


def test_the_comparison_prefers_full_runs_and_marks_quick_checks(tmp_path):
    write_run(tmp_path / "deepseek-flash" / "harness", "deepseek-flash", 225, 180)
    write_run(tmp_path / "deepseek-flash" / "plain", "deepseek-flash", 40, 30, status="running")
    for day, strict in (("20260101_100000", 0), ("20260102_100000", 2)):
        for model in ("deepseek-flash", SMALL):
            write_run(tmp_path / "quick-check" / day / folder_name(model) / "harness", model, 3, strict, total=3)
    write_run(tmp_path / "results-other-1b" / "other-1b" / "harness", "ollama/other:1b", 225, 1)  # an unpacked zip
    data = comparison(tmp_path)
    rows = {row["id"]: row for row in data["models"]}
    assert data["flights"] == 225 and len(rows) == 3 + len(LOCAL_MODELS) and list(rows)[-1] == "ollama/other:1b"
    flash = rows["deepseek-flash"]
    assert not flash["quickCheck"] and flash["harness"]["strictPassed"] == 180 and flash["plain"]["completed"] == 40
    assert flash["harness"]["interval"] == (0.6959, 0.8749)  # of 75 scenarios, not of 225 flights
    assert data["differs"] == []
    assert rows[SMALL]["quickCheck"] and rows[SMALL]["harness"]["strictPassed"] == 2 and rows[SMALL]["plain"] is None
    assert rows["deepseek-v4-pro"] == {"id": "deepseek-v4-pro", "local": False, "quickCheck": False,
                                       "plain": None, "context": None, "harness": None}


def test_runs_that_are_not_alike_are_pointed_out(tmp_path):
    write_run(tmp_path / "deepseek-flash" / "harness", "deepseek-flash", 225, 180)
    write_run(tmp_path / "other-1b" / "harness", "ollama/other:1b", 375, 1, total=375)
    for name, extra in (("deepseek-flash", {"repetitions": 3, "code": {"commit": "a"}}),
                        ("other-1b", {"repetitions": 5, "code": {"commit": "b"}})):
        config = tmp_path / name / "harness" / "config.json"
        config.write_text(json.dumps({**json.loads(config.read_text()), **extra}))
    assert comparison(tmp_path)["differs"] == ["code version", "repeats"]
    write_summary(tmp_path)
    assert "Do not compare these rows: the runs differ in code version, repeats." in (tmp_path / "summary.md").read_text("utf-8")


def test_strange_model_folders_are_left_out(tmp_path):
    assert all(row["harness"] is None for row in comparison(tmp_path / "nothing")["models"])
    root, outside = tmp_path / "models", tmp_path / "outside"
    write_run(outside / "harness", "ollama/outside:1b", 3, 3)
    write_run(root / "half" / "harness", "ollama/half", 3, 3)
    (root / "half" / "harness" / "summary.json").write_text('{"completed": 3, "str')
    write_run(root / "list" / "harness", "ollama/list", 3, 3)
    (root / "list" / "harness" / "config.json").write_text("[]")
    write_run(root / "odd" / "harness", "ollama/odd", 3, 3, by_category="?", strict_passed=float("nan"))
    write_run(root / "copy-of-odd" / "harness", "ollama/odd", 9, 9)
    (root / "notes.txt").write_text("hello")
    if sys.platform != "win32":  # making a link there needs extra rights
        (root / "outside-1b").symlink_to(outside, target_is_directory=True)
        (root / "quick-check").symlink_to(outside, target_is_directory=True)
    rows = {row["id"]: row for row in comparison(root)["models"]}
    assert set(rows) - {"deepseek-flash", "deepseek-v4-pro", *(f"ollama/{m}" for m in LOCAL_MODELS)} == {"ollama/odd"}
    assert rows["ollama/odd"]["harness"]["byCategory"] == {} and rows["ollama/odd"]["harness"]["strictPassed"] == 0
    json.dumps(rows, allow_nan=False)


# ---- the feedback experiment's results ---------------------------------------

def flight(strategy, test="lost_command", passed=True, mission="corner", **extra):
    return {"mission": mission, "test": test, "repeat": 1, "strategy": strategy, "variant": "first turn, once", "passed": passed,
            "silent_failure": not passed, "fault_happened": True, "detected": None if strategy == "open_loop" else True,
            "false_alarms": 0, "failed_checks": [], "recoveries": 0, "flight_s": 20.0, "llm_calls": 0, "llm_ms": 0, **extra}


def write_feedback(folder, records, **config):
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"model": "deepseek-flash", "started": 100, **config}))
    (folder / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))


def test_feedback_runs_are_read_while_they_are_written(tmp_path):
    folder = tmp_path / "20260101_100000"
    write_feedback(folder, [flight("open_loop", passed=False), flight("llm_replan", recoveries=1),
                            flight("llm_replan", test="drift", mission="pad_line")])
    write_feedback(tmp_path / "20260102_100000", [flight("rule_based")], started=200)
    results = FeedbackResults(tmp_path)
    data = results.runs()
    assert (data["flights"], data["padFlights"], len(data["tests"])) == (240, 16, 6)
    assert [run["id"] for run in data["runs"]] == ["20260102_100000", "20260101_100000"]
    loop, llm = data["runs"][1]["strategies"]
    assert (loop["label"], loop["passed"], loop["total"], loop["saidDone"], loop["pads"]) == ("No feedback", 0, 1, 1, None)
    assert loop["before"] is None and llm["before"] == {"better": 1, "worse": 0, "missions": 1}
    assert (llm["replanned"], llm["replannedPassed"], llm["noticed"], llm["faults"]) == (1, 1, 1, 1)
    assert llm["tests"]["lost_command"]["passed"] == 1 and llm["pads"]["once"]["total"] == 1
    # One more flight, and a line cut short.
    with (folder / "results.jsonl").open("a") as lines:
        lines.write(json.dumps(flight("open_loop", mission="square")) + '\n{"mission": "tri')
    assert results.runs()["runs"][1]["strategies"][0]["total"] == 2


def test_the_blocked_path_test_is_counted_apart(tmp_path):
    write_feedback(tmp_path / "20260101_100000", [
        flight("rule_based", test="blocked", variant="both sides free"),
        flight("rule_based", test="blocked_wish", variant="over", passed=False, failed_checks=["no_collision", "as_asked"]),
        flight("llm_replan")])
    data = FeedbackResults(tmp_path).runs()
    assert [(t["id"], t["flights"]) for t in data["blockedTests"]] == [("blocked", 48), ("blocked_wish", 40)]
    rules, llm = data["runs"][0]["strategies"]
    assert rules["total"] == 0 and llm["blocked"] is None
    assert (rules["blocked"]["collisions"], rules["blocked"]["total"]) == (1, 2)
    free, *_ = rules["blocked"]["parts"]["blocked"]["variants"]
    assert free == {"label": "both sides free", "passed": 1, "total": 1}
    assert [v["total"] for v in rules["blocked"]["parts"]["blocked_wish"]["variants"]] == [0, 0, 1, 0, 0]


def test_strange_feedback_files_are_left_out(tmp_path):
    assert FeedbackResults(tmp_path / "nothing").runs()["runs"] == []
    root = tmp_path / "feedback"
    write_feedback(root / "empty", [])
    write_feedback(root / "odd", [3, {}, flight("magic"), flight("open_loop", passed="yes"), flight("open_loop", llm_ms=None)])
    write_feedback(root / "good", [flight("open_loop"), flight("open_loop", flight_s=float("nan"))], started="soon")
    write_feedback(tmp_path / "outside", [flight("open_loop")])
    (root / "none").mkdir()
    if sys.platform != "win32":
        (root / "linked").symlink_to(tmp_path / "outside", target_is_directory=True)
    [run] = FeedbackResults(root).runs()["runs"]
    assert run["id"] == "good" and run["started"] is None and run["strategies"][0]["total"] == 1
    json.dumps(run, allow_nan=False)


def test_the_results_are_served_only_by_an_evaluation_server(sim_drone, tmp_path):
    app = WebApp(FlightSession(sim_drone), port=0)
    get, _ = serve(app)
    try:
        names = ("models", "comparison", "feedback")
        assert [get(f"/api/ui/benchmarks/{name}")[0] for name in names] == [404] * 3
        app.benchmark = new_host(None, tmp_path)
        assert [get(f"/api/ui/benchmarks/{name}")[0] for name in names] == [200] * 3
        for path in ("feedback/..%2F..", "comparison/../../x", "..%2Fmodels", "feedback/20260101_100000"):
            assert get(f"/api/ui/benchmarks/{path}")[0] == 404
        assert get("/api/ui/benchmarks")[1] == {"active": None, "model": None, "thinking": None, "plan": "harness", "runs": []}
    finally:
        app.shutdown()


def test_the_command_says_where_to_see_its_results(tmp_path, capsys):
    from drone_harness.eval.__main__ import _say_where_to_look

    write_run(tmp_path / "models" / "deepseek-flash" / "harness", "deepseek-flash", 3, 3)
    _say_where_to_look(tmp_path / "models", tmp_path / "elsewhere", "/evaluation")
    _say_where_to_look(tmp_path / "empty", tmp_path / "empty", "/evaluation")
    assert capsys.readouterr().out == ""
    _say_where_to_look(tmp_path / "models", tmp_path / "models", "/evaluation")
    said = capsys.readouterr().out
    assert "--baseline" in said and "open /evaluation there" in said
