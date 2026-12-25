"""The final evaluation's own code: the feedback experiment, the model comparison and their statistics."""
import json
from pathlib import Path
import zipfile

import pytest

from conftest import FakeLLM, speed
from drone_harness.drone.faults import TURNS
from drone_harness.eval import models
from drone_harness.eval.feedback import (MISSIONS, PAD_MISSIONS, PAD_TESTS, REPEATS, TESTS, FeedbackExperiment, Flight,
                                         as_markdown, flights, fly, grade_flight, summarise)
from drone_harness.eval.files import read_lines, stable_seed, write_json
from drone_harness.eval.runner import BaselineRunner
from drone_harness.eval.scenarios import Scenario
from drone_harness.eval.stats import paired, rates, scenario_interval, wilson
from drone_harness.eval.strict import reference_path
from drone_harness.flight.dsl import Envelope, PoseState, check_plan, compile_plan
from drone_harness.planner import Planner

BY_ID = {m.id: m for m in (*MISSIONS, *PAD_MISSIONS)}


def planner(*replies):
    return Planner(FakeLLM(*replies), model="m")


# ---- statistics --------------------------------------------------------------

def test_wilson_and_the_sign_test_match_known_values():
    assert wilson(8, 10) == (pytest.approx(0.4902, abs=1e-3), pytest.approx(0.9433, abs=1e-3))
    assert wilson(0, 40)[0] == 0 and wilson(40, 40)[1] == 1 and wilson(0, 0) == (0, 1)
    first, second = {i: i != 9 for i in range(15)}, {i: i >= 9 for i in range(15)}
    result = paired(first, {**second, "only here": True})
    assert (result["better"], result["worse"], result["pairs"]) == (9, 1, 15) and result["p"] == pytest.approx(22 / 1024)
    assert paired({"a": 1}, {"a": 1})["p"] == 1


def test_repeats_do_not_count_as_new_scenarios():
    assert scenario_interval(150, 225, 75) == wilson(50, 75) and scenario_interval(2, 3, 75) == wilson(2, 3)
    assert scenario_interval(0, 0, 75) == (0, 1)
    flown = rates([("a", True), ("a", False), ("b", True), ("b", True)])
    assert flown == {"a": 0.5, "b": 1}


# ---- the feedback experiment's design ----------------------------------------

def test_every_mission_fits_the_flight_area_and_every_fault_has_a_step_to_hit():
    assert len(MISSIONS) == 10 and len({m.id for m in (*MISSIONS, *PAD_MISSIONS)}) == 14
    for mission in (*MISSIONS, *PAD_MISSIONS):
        assert not check_plan(compile_plan(mission.plan), PoseState(), Envelope()).final.flying
    chosen = flights()
    assert len(chosen) == 10 * len(TESTS) * REPEATS * 3 == 720 and len({f.key for f in chosen}) == 720
    for flight in [*chosen, *flights(tests=PAD_TESTS)]:
        assert (flight.target is None) == (not flight.variant.step)
    with pytest.raises(ValueError, match="Unknown test"):
        flights(tests=["wind"])


def test_a_fault_nobody_repairs_is_outside_the_tolerance():
    """Otherwise a strategy that does nothing would pass."""
    for flight in flights(strategies=["open_loop"], tests=["lost_command", "short", "short_move"]):
        steps = compile_plan(flight.mission.plan)
        share = 0 if flight.test == "lost_command" else flight.variant.amount
        hurt = "".join(f"{s.name}({s.args[0] * share});" if i == flight.target and share else
                       "" if i == flight.target else s.rendered for i, s in enumerate(steps))
        path = [{"x": x, "y": y, "z": z, "yaw": yaw, "flying": True}
                for x, y, z, yaw in reference_path(hurt, (0, 0, 0, 0), airborne=False)]
        path[-1]["flying"] = False
        assert not grade_flight(flight.mission.plan, path, Envelope())["passed"], (flight.key, hurt)


def test_the_strategies_meet_the_same_fault():
    seeds = {f.seed for f in (Flight(MISSIONS[0], "short", 2, s) for s in ("open_loop", "rule_based", "llm_replan"))}
    assert len(seeds) == 1 and stable_seed("a", 1) == stable_seed("a", 1) != stable_seed("a", 2)


# ---- flying it ---------------------------------------------------------------

def test_what_each_strategy_makes_of_a_turn_cut_short_twice():
    records = {}
    for strategy in ("open_loop", "rule_based", "llm_replan"):
        flight = Flight(BY_ID["corner"], "short", 2, strategy)
        assert flight.fault.commands == TURNS and flight.fault.times == 2
        records[strategy] = fly(flight, planner("tcw(14);mu(1);mf(1);ld;"), time_scale=speed(0.02))
    loop, rules, llm = records.values()
    assert not loop["passed"] and loop["silent_failure"] and loop["detected"] is None
    assert rules["passed"] and rules["detected"] and not rules["llm_calls"], rules["summary"]  # its second fix does it
    assert llm["passed"] and llm["recoveries"] == 1 and llm["llm_calls"] == 1, llm["summary"]
    # The fault hits one step only: open loop sends the turn once, the others twice.
    assert [len(r["faults"]) for r in records.values()] == [1, 2, 2]
    text = as_markdown(summarise([{**r} for r in records.values()]))
    assert "Incomplete turn or climb | 0/1 (0%) | 1/1 (100%) | 1/1 (100%)" in text


def test_drift_over_pads_is_judged_by_its_end():
    record = fly(Flight(BY_ID["pad_line"], "drift", 3, "rule_based"), planner(), time_scale=0.05)
    assert record["passed"] and "path" not in record["failed_checks"] and record["path_distance_m"] > 0.3
    assert record["detected"]


def test_an_experiment_goes_on_where_it_stopped(tmp_path):
    chosen = [Flight(BY_ID["corner"], "none", 1, s) for s in ("open_loop", "rule_based")]
    first = FeedbackExperiment(planner(), chosen[:1], folder=tmp_path, time_scale=speed(0.02), jobs=2)
    assert first.run()["strategies"]["open_loop"]["passed"] == 1
    flown = []
    again = FeedbackExperiment(planner(), chosen, folder=tmp_path, time_scale=speed(0.02), jobs=2,
                               on_flight=lambda record, done, total: flown.append((record["strategy"], done, total)))
    summary = again.run()
    assert flown == [("rule_based", 2, 2)] and len(read_lines(tmp_path / "results.jsonl")) == 2
    assert summary["comparisons"][0]["pairs"] == 1 and "| No fault | 1/1 (100%) | 1/1 (100%) |" in (tmp_path / "summary.md").read_text("utf-8")
    with pytest.raises(ValueError, match="time_scale changed"):
        FeedbackExperiment(planner(), chosen, folder=tmp_path, time_scale=0.5)


# ---- the model comparison ----------------------------------------------------

def scenario(name):
    return Scenario(id=name, category="simple", command="Take off", oracle={"min_alt_m": 0.5}, reference_plans=["tk(1);"])


def test_a_model_run_goes_on_and_repeats_only_what_the_server_spoilt(tmp_path):
    options = dict(repetitions=1, time_scale=speed(0.01), plan="context", runtime_dir=tmp_path, folder=tmp_path / "m", resume=True)
    scenarios = [scenario("a"), scenario("b"), scenario("c")]
    first = BaselineRunner(planner("tk(1);", ""), scenarios, **options)  # the third request fails: no reply is left
    result = first.run()
    counts = [(r["replies_empty"], r["requests_failed"]) for r in read_lines(tmp_path / "m" / "results.jsonl")]
    assert result["completed"] == 3 and counts == [(0, 0), (1, 0), (0, 1)]
    llm = planner("tk(1);")
    second = BaselineRunner(llm, scenarios, **options)
    assert second.progress["completed"] == 2
    result = second.run()
    assert result["completed"] == 3 and result["passed"] == 2 and len(llm.client.requests) == 1
    assert len((tmp_path / "m" / "results.csv").read_text("utf-8").splitlines()) == 4
    with pytest.raises(ValueError, match="repetitions changed"):
        BaselineRunner(planner(), scenarios, **{**options, "repetitions": 2})


def test_a_run_stops_when_the_model_server_is_gone(tmp_path):
    runner = BaselineRunner(planner(), [scenario(str(i)) for i in range(9)], repetitions=1, time_scale=speed(0.01), plan="context",
                            runtime_dir=tmp_path, max_failed_requests=2)
    result = runner.run()
    assert result["status"] == "error" and result["completed"] == 2 and "failed 2 episodes in a row" in result["error"]


def test_runs_that_are_not_alike_are_pointed_out(tmp_path):
    for model, repetitions, commit, done, strict in (("deepseek-flash", 3, "a", 225, 180),
                                                     ("ollama/other:1b", 5, "b", 40, 30)):
        folder = tmp_path / models.folder_name(model) / "harness"
        folder.mkdir(parents=True)
        write_json(folder / "config.json", {"model": model, "repetitions": repetitions, "code": {"commit": commit}})
        write_json(folder / "summary.json", {
            "completed": done, "total": 225, "passed": done, "strict_passed": strict, "scenario_count": 75,
            "by_category": {"simple": {"total": done, "passed": done, "strict_passed": strict}}})
    models.write_summary(tmp_path)
    text = (tmp_path / "summary.md").read_text("utf-8")
    assert "Do not compare these rows: the runs differ in code version, repeats." in text
    # The interval is that of 75 scenarios, not of 225 flights; an unfinished run says how much is left.
    assert "| deepseek-flash | LLM + Context + Feedback | 80% | – | – | 180/225, 80% | 70%–87% | 100% |" in text
    assert "| 30/40 (of 225), 75% |" in text


def test_the_whole_comparison_with_a_stub_model(tmp_path, monkeypatch, capsys):
    class Always(FakeLLM):
        def create(self, **request):
            self.replies = ["tk(1);"]
            return super().create(**request)

    monkeypatch.setattr(models, "_planner", lambda model: Planner(Always(), model=model))
    assert models.run_models(["deepseek-flash"], tmp_path, repetitions=1, limit=2, time_scale=speed(0.01)) == 0
    said = capsys.readouterr().out
    assert "harness: 2/2" in said and "Send this file now" in said and "PROBLEM" not in said
    names = zipfile.ZipFile(tmp_path / "results-deepseek-flash.zip").namelist()
    assert {"deepseek-flash/harness/results.csv", "deepseek-flash/context/config.json", "deepseek-flash/plain/config.json"} <= set(names)
    table = (tmp_path / "summary.md").read_text("utf-8")
    assert [table.index(f"| deepseek-flash | {name} |") for name in models.SETTINGS.values()] == sorted(
        table.index(f"| deepseek-flash | {name} |") for name in models.SETTINGS.values())
    modes = {s: json.loads((tmp_path / "deepseek-flash" / s / "config.json").read_text("utf-8")) for s in models.SETTINGS}
    assert [(c["mode"], c["strategy"]) for c in modes.values()] == [
        ("plain", "rule_based"), ("context", "rule_based"), ("agentic", "llm_replan")]
    config = json.loads((tmp_path / "deepseek-flash" / "harness" / "config.json").read_text("utf-8"))
    assert config["strategy"] == "llm_replan" and config["computer"]["python"]
    # Again: nothing left to fly, and it says so.
    assert models.run_models(["deepseek-flash"], tmp_path, repetitions=1, limit=2, time_scale=speed(0.01)) == 0
    assert "already finished" in capsys.readouterr().out


def test_a_local_model_is_loaded_flown_without_thinking_and_unloaded(ollama, tmp_path, capsys):
    name = "qwen3.5:2b-q4_K_M"
    ollama.models = [{"name": name, "digest": "a1"}]
    options = dict(repetitions=1, limit=1, time_scale=speed(0.01))
    assert models.run_models([name], tmp_path, **options) == 0
    calls = [(path, body.get("keep_alive")) for path, body in ollama.requests]
    assert calls[0] == ("/api/generate", "30m") and calls[-1] == ("/api/generate", 0)  # loaded, then unloaded
    chats = [body for path, body in ollama.requests if path == "/api/chat"]
    assert chats and not any(body["think"] for body in chats)
    config = json.loads((tmp_path / models.folder_name(name) / "harness" / "config.json").read_text("utf-8"))
    assert (config["model"], config["thinking"], config["provider"]["digest"]) == (f"ollama/{name}", "instant", "a1")
    capsys.readouterr()
    ollama.load_error = "not enough memory"
    assert models.run_models([name], tmp_path / "again", **options) == 1
    assert "not enough memory" in capsys.readouterr().out


def test_a_folder_is_not_gone_on_with_in_another_plan_setting(tmp_path):
    options = dict(repetitions=1, time_scale=speed(0.01), runtime_dir=tmp_path, folder=tmp_path / "m", resume=True)
    BaselineRunner(planner(), [scenario("a")], plan="context", **options)
    with pytest.raises(ValueError, match="mode changed"):
        BaselineRunner(planner(), [scenario("a")], plan="plain", **options)


def test_a_missing_ollama_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("drone_harness.planner.ollama.DEFAULT_URL", "http://127.0.0.1:9")
    assert models.run_models(["qwen3.5:2b-q4_K_M"], tmp_path) == 1
    assert "Start the Ollama app" in capsys.readouterr().out


def test_model_folders_are_valid_on_windows():
    for model in models.LOCAL_MODELS:
        assert not set(models.folder_name("ollama/" + model)) & set('<>:"/\\|?*')
    assert Path(models.folder_name("ollama/qwen3.5:9b-q4_K_M")).name == "qwen3.5-9b-q4_K_M"
