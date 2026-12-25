"""The model comparison: every model on the 75 Talk-to-Fly scenarios, in three plan settings.

For each model: check that it answers at all, fly the suite as a plain LLM, then with the harness's
planner (context), then with the whole harness, and pack the results in one zip to send. Everything can
be stopped and started again; finished episodes are kept.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import sys
import time
import zipfile

from drone_harness.eval.files import computer, code_version, read_json, read_lines, write_json
from drone_harness.eval.runner import BaselineRunner
from drone_harness.eval.scenarios import CATEGORIES, load_scenarios, quick_scenarios
from drone_harness.eval.stats import p_value, paired, rates, scenario_interval
from drone_harness.flight.dsl import Envelope
from drone_harness.planner import OllamaClient, OllamaError, create_planner, is_local, local_client
from drone_harness.planner.ollama import OPTIONS, PREFIX

# In the order they fly: the main local model first, so its result can be sent while the rest go on.
LOCAL_MODELS = ("qwen3.5:9b-q4_K_M", "gemma4:e4b-it-qat", "granite4.1:8b-q4_K_M", "qwen3.5:2b-q4_K_M",
                "gemma4:e2b-it-qat", "qwen3.5:0.8b")
# The folder of each setting and its name in the tables; every one adds a layer to the one before.
SETTINGS = {"plain": "Plain LLM", "context": "LLM + Context", "harness": "LLM + Context + Feedback"}
REPETITIONS = 3  # at temperature 0 a model nearly repeats itself, so more add little
ENVELOPE = dict(max_height_m=3.0, max_radius_m=5.0)  # fits the TT-scale suite's reference plans
MAX_FAILED_REQUESTS = 3


def folder_name(model: str) -> str:
    """The model's name without the characters Windows does not allow in one."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", model.removeprefix(PREFIX))


def say(text: str = ""):
    print(text, flush=True)


def _provider(model: str, client: OllamaClient | None, digests: dict[str, str]) -> dict:
    if client is None:
        return {"name": "deepseek"}
    return {"name": "ollama", "version": client.version(), "digest": digests.get(model.removeprefix(PREFIX), ""),
            "options": OPTIONS}


def _planner(model: str):
    planner = create_planner(Envelope(**ENVELOPE), model=model)
    if planner is None:
        raise ValueError(f"{model} needs a DeepSeek key. Add it in the web UI: Settings, Models.")
    return planner.with_effort("instant")


def _runner(model: str, scenarios, *, repetitions: int, plan: str, folder: Path, provider: dict,
            time_scale: float, on_episode=None, resume: bool = True) -> BaselineRunner:
    return BaselineRunner(_planner(model), scenarios, repetitions=repetitions, time_scale=time_scale,
                          plan=plan, envelope=Envelope(**ENVELOPE), runtime_dir=folder, folder=folder,
                          resume=resume, provider=provider, max_failed_requests=MAX_FAILED_REQUESTS,
                          on_episode=on_episode)


def prepare(models: list[str], client: OllamaClient) -> dict[str, str]:
    """Check Ollama and download what is missing. The digest of every installed model."""
    say(f"Ollama {client.version()} at {client.url}")
    installed = client.installed()
    for model in models:
        name = model.removeprefix(PREFIX)
        if name in installed:
            continue
        say(f"Downloading {name}…")
        shown = -1

        def progress(done: int, total: int):
            nonlocal shown
            percent = int(done * 100 / total)
            if percent // 10 != shown // 10:
                shown = percent
                say(f"  {percent}% of {total / 1e9:.1f} GB")
        client.pull(model, progress)
    return client.installed()


def quick_check(model: str, client: OllamaClient | None, provider: dict, folder: Path, time_scale: float) -> list[str]:
    """One scenario of each category in every setting. What is broken, if anything.
    Wrong plans are results, not faults of the setup, so they are only shown."""
    scenarios = quick_scenarios()
    problems, spent, calls, tokens = [], 0, 0, 0
    if client is not None:
        client.load(model)
    for setting in SETTINGS:
        lines = []
        runner = _runner(model, scenarios, repetitions=1, plan=setting, folder=folder / setting,
                         provider=provider, time_scale=time_scale, on_episode=lines.append, resume=False)
        result = runner.run()
        if result["error"]:
            problems.append(result["error"])
        for r in lines:
            spent, calls, tokens = spent + r["llm_ms"], calls + r["llm_calls"], tokens + r["completion_tokens"]
            say(f"  {setting:10} {r['scenario']:24.24} {'pass' if r['strict_passed'] else 'fail'}  "
                f"{r['llm_ms'] / 1000:5.1f} s  {r['plan'] or r['summary'][:90]}")
            if r["requests_failed"]:
                problems.append(f"{r['scenario']}: a request failed. {r['summary']}")
            if r["replies_empty"]:
                problems.append(f"{r['scenario']}: the model sent an empty reply.")
            if r["run_result"] == "timeout":
                problems.append(f"{r['scenario']}: the flight did not end in time.")
    if calls:
        say(f"  {calls} replies, {spent / calls / 1000:.1f} s and {tokens / calls:.0f} tokens each on average")
    if client is not None:
        share = client.gpu_share(model)
        if share is not None:
            say(f"  {share:.0%} on the GPU" + ("" if share > 0.95 else
                ": the rest runs on the processor, so this will be slow. Close other programs that use the GPU."))
    return problems


def _progress(label: str, total: int, already: int):
    started, count = time.time(), 0

    def show(record: dict):
        nonlocal count
        count += 1
        done = already + count
        if count == 1 or done % 25 == 0 or done == total:
            left = (time.time() - started) / count * (total - done) / 60
            say(f"  {label}: {done}/{total}  about {left:.0f} min left" if done < total else f"  {label}: {done}/{total}")
    return show


def pack(folder: Path, target: Path):
    """Everything of one model in a zip, written under another name first so a half zip is never sent."""
    part = target.with_suffix(".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix != ".tmp":
                archive.write(path, Path(folder.name) / path.relative_to(folder))
    part.replace(target)


def run_models(models: list[str], out: Path, *, repetitions: int = REPETITIONS, limit: int | None = None,
               quick_only: bool = False, time_scale: float = 0.1) -> int:
    """The whole comparison. 0 when every model finished, 1 when something needs attention."""
    out.mkdir(parents=True, exist_ok=True)
    models = [m if is_local(m) or m.startswith("deepseek") else PREFIX + m for m in models]
    local = [m for m in models if is_local(m)]
    client, digests = None, {}
    if local:
        client = local_client()
        try:
            digests = prepare(local, client)
        except (OllamaError, OSError) as exc:
            say(f"\n{exc}\nStart the Ollama app, then run this again.")
            return 1
    scenarios = load_scenarios()[:limit]
    ready, trouble = [], []
    checks = out / "quick-check" / datetime.now().strftime("%Y%m%d_%H%M%S")
    say("\nQuick check: does every model answer? (3 scenarios, in each of the 3 settings)")
    for model in models:
        done = [read_json(out / folder_name(model) / s / "summary.json") for s in SETTINGS]
        if not quick_only and all(d and d.get("status") == "completed" for d in done):
            say(f"\n{model}: already finished, not checked again")
            ready.append(model)
            continue
        say(f"\n{model}")
        try:
            problems = quick_check(model, client if is_local(model) else None,
                                   _provider(model, client if is_local(model) else None, digests),
                                   checks / folder_name(model), time_scale)
            if client is not None and is_local(model):
                client.unload(model)
        except (OllamaError, ValueError, OSError) as exc:
            problems = [str(exc)]
        for problem in problems:
            say(f"  PROBLEM: {problem}")
        (trouble if problems else ready).append(model)
    if trouble:
        say(f"\nNot ready: {', '.join(trouble)}. Send a photo of this text before going on.")
    if quick_only or not ready:
        return 1 if trouble else 0

    say(f"\nFull run: {len(scenarios)} scenarios × {repetitions}, in {len(SETTINGS)} settings for each model. "
        "You can stop with Ctrl+C and start again later; finished flights are kept.")
    for model in ready:
        say(f"\n{model}")
        folder = out / folder_name(model)
        try:
            provider = _provider(model, client if is_local(model) else None, digests)
            if client is not None and is_local(model):
                client.load(model)
            for setting in SETTINGS:
                total = len(scenarios) * repetitions
                runner = _runner(model, scenarios, repetitions=repetitions, plan=setting, folder=folder / setting,
                                 provider=provider, time_scale=time_scale)
                runner.on_episode = _progress(setting, total, runner.progress["completed"])
                result = _run(runner)
                if result["status"] != "completed":
                    raise RuntimeError(result["error"] or "it was stopped")
                say(f"  {setting}: {result['strict_passed']}/{result['completed']} on the correct path")
            if client is not None and is_local(model):
                client.unload(model)
        except (OllamaError, ValueError, OSError, RuntimeError) as exc:
            say(f"  PROBLEM: {exc}\n  Going on with the next model. Run this again to finish {model}.")
            trouble.append(model)
            continue
        write_summary(out)
        archive = out / f"results-{folder_name(model)}.zip"
        pack(folder, archive)
        say(f"  Send this file now: {archive}")
    write_summary(out)
    say("\n" + (out / "summary.md").read_text(encoding="utf-8"))
    return 1 if trouble else 0


def _run(runner: BaselineRunner) -> dict:
    """Run here, and on Ctrl+C end the flight under way before stopping."""
    import threading

    result: dict = {}
    thread = threading.Thread(target=lambda: result.update(runner.run()), name="models", daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            thread.join(0.5)  # in short waits, or Windows does not see Ctrl+C
    except KeyboardInterrupt:
        say("\nStopping after this flight…")
        runner.cancel()
        thread.join(30)
        raise
    return result


def not_alike(configs: list[dict]) -> list[str]:
    """What differs between runs that share a table, so that a difference in their scores may not be the
    model's or the setting's."""
    names = {"code": "code version", "repetitions": "repeats", "scenarios": "scenarios", "envelope": "flight limits",
             "time_scale": "simulator speed", "speed_cm_s": "flight speed", "thinking": "thinking", "suite": "suite"}
    value = lambda config, key: (config.get("code") or {}).get("commit") if key == "code" else config.get(key)
    return [name for key, name in names.items() if any(value(c, key) != value(configs[0], key) for c in configs[1:])]


def _layers(out: Path) -> list[dict]:
    """What each layer changed for each model, scenario by scenario."""
    rows, names = [], list(SETTINGS)
    order = {folder_name(m): i for i, m in enumerate(("deepseek-flash", *LOCAL_MODELS))}
    for folder in sorted(out.glob("*/"), key=lambda f: (order.get(f.name, 99), f.name)):
        flown = {s: rates([(r["scenario"], r["strict_passed"]) for r in read_lines(folder / s / "results.jsonl")])
                 for s in names if (folder / s / "results.jsonl").is_file()}
        for setting, before in zip(names[1:], names):
            if flown.get(setting) and flown.get(before):
                rows.append({"model": folder.name, "setting": setting, "than": before,
                             **paired(flown[setting], flown[before])})
    return rows


def summarise(out: Path) -> list[dict]:
    rows = []
    for config_path in sorted(out.glob("*/*/config.json")):
        config, summary = read_json(config_path) or {}, read_json(config_path.with_name("summary.json")) or {}
        if config_path.parent.name not in SETTINGS or not summary.get("completed"):
            continue
        rows.append(score_row(config_path.parent.name, config, summary))
    order = {folder_name(m): i for i, m in enumerate(("deepseek-flash", *LOCAL_MODELS))}
    rows.sort(key=lambda r: (order.get(folder_name(r["model"]), 99), list(SETTINGS).index(r["setting"])))
    return rows


def score_row(setting: str, config: dict, summary: dict) -> dict:
    """One model's scores in one setting, from the files of its run."""
    done, strict = summary["completed"], summary["strict_passed"]
    return {"model": config["model"].removeprefix(PREFIX), "setting": setting,
            "completed": done, "total": summary["total"], "passed": summary["passed"], "strict_passed": strict,
            "interval": scenario_interval(strict, done, summary.get("scenario_count") or done), "by_category": summary["by_category"],
            "commit": (config.get("code") or {}).get("commit")}


def write_summary(out: Path):
    rows, layers = summarise(out), _layers(out)
    differs = not_alike([read_json(path) or {} for path in sorted(out.glob("*/*/config.json"))
                         if path.parent.name in SETTINGS and (path.parent / "summary.json").is_file()])
    write_json(out / "summary.json", {"rows": rows, "layers": layers, "differs": differs,
                                      "code": code_version(), "computer": computer()})
    text = ("# Model comparison\n\nEpisodes on the correct path (the requirements oracle and a reference path, "
            "from the simulator's ground truth).\n\n" +
            (f"**Do not compare these rows: the runs differ in {', '.join(differs)}.**\n\n" if differs else "") +
            "| Model | Setting | Simple | Compound | Complex | All | 95% interval | Requirements only |\n"
            "|---|---|---|---|---|---|---|---|\n")
    for r in rows:
        cells = []
        for category in CATEGORIES:
            c = r["by_category"].get(category)
            cells.append(f"{c['strict_passed'] / c['total']:.0%}" if c and c["total"] else "–")
        part = "" if r["completed"] == r["total"] else f" (of {r['total']})"
        text += (f"| {r['model']} | {SETTINGS[r['setting']]} | {' | '.join(cells)} | "
                 f"{r['strict_passed']}/{r['completed']}{part}, {r['strict_passed'] / r['completed']:.0%} | "
                 f"{r['interval'][0]:.0%}–{r['interval'][1]:.0%} | {r['passed'] / r['completed']:.0%} |\n")
    text += ("\nThe interval counts scenarios, not flights: repeats of one nearly always end alike.\n\n"
             "## What each layer changed\n\nScenarios that pass more often, or less often, than without the layer "
             "(exact sign test).\n\n| Model | Setting | Than | Better | Worse | Of | p |\n|---|---|---|---|---|---|---|\n")
    for r in layers:
        text += (f"| {r['model']} | {SETTINGS[r['setting']]} | {SETTINGS[r['than']]} | {r['better']} | {r['worse']} | "
                 f"{r['pairs']} | {p_value(r['p'])} |\n")
    (out / "summary.md").write_text(text, encoding="utf-8")


def keep_awake():
    """Windows sleeps during a long run with nobody at the keyboard, so ask it not to."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # continuous, system required
