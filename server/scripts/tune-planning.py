"""Measure planning accuracy and LLM time on the tuning commands, which are not the 75 scenarios.

    .venv/bin/python scripts/tune-planning.py --model deepseek-flash --set validation
    .venv/bin/python scripts/tune-planning.py --model ollama/qwen3.5:2b-q4_K_M --fly
    .venv/bin/python scripts/tune-planning.py --set new --check

`tuning/development.json` was used to choose the harness's planning steps, `tuning/validation.json` to
check them, and `tuning/check.json` to check the later ones. Each command is planned by the real
session, with the harness and with its planner alone (context: one try, no correction). `--setting plain`
is the evaluation's plain LLM. Only the plan is graded, which takes no flight: its path must follow a reference plan as in `eval/strict.py`,
turn and hover as long, and not take off in the air. Commands of the category "unclear" lack a detail or
cannot be flown, so there the planner has to ask; they are counted apart. `--fly` flies every plan in the
simulator with the evaluation's own runner and grading instead.

`tuning/new.txt` holds commands written after the harness was finished; the file says by whom and how. `--check`
only checks its lines. It is measured in all three settings.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

from dotenv import load_dotenv

from drone_harness.drone.driver import TelloDriver
from drone_harness.eval.files import read_lines, stable_seed
from drone_harness.eval.models import ENVELOPE, SETTINGS
from drone_harness.eval.runner import BaselineRunner, llm_counts
from drone_harness.eval.scenarios import CATEGORIES, Scenario, load_scenarios
from drone_harness.eval.strict import POSITION_TOL_M, frechet, reference_path, start_pose
from drone_harness.flight.describe import home_offset
from drone_harness.flight.dsl import Envelope, PlanError, PoseState, check_plan, compile_plan
from drone_harness.mission import FlightSession, Run
from drone_harness.planner import OllamaClient, create_planner, is_local

SERVER = Path(__file__).resolve().parents[1]
TIME_SCALE = 0.1  # the evaluation's simulator speed
ASKED = "Asked for clarification"


def totals(dsl: str) -> tuple[float, float]:
    """Degrees turned and seconds hovered in a plan."""
    steps = compile_plan(dsl)
    return (sum(abs(s.args[0]) for s in steps if s.name in ("tcw", "tccw")),
            sum(s.args[0] for s in steps if s.name == "hv"))


def read_new(text: str, known: set[str] = frozenset()) -> tuple[list[dict], list[str]]:
    """The commands of `tuning/new.txt`, and what is wrong with its lines. `known`: commands used before."""
    episodes, problems, category, seen = [], [], None, set()
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            category = line.strip("[] ").lower()
            if category not in CATEGORIES:
                problems.append(f"Line {number}: the parts are {', '.join(f'[{c}]' for c in CATEGORIES)}")
            continue
        command, arrow, plans = (part.strip() for part in line.partition("=>"))
        references = [plan.strip() for plan in re.split(r"\s+or\s+", plans) if plan.strip()]
        if not arrow or not command or not references:
            problems.append(f"Line {number}: write the command, then =>, then the right plan")
            continue
        if category not in CATEGORIES:
            problems.append(f"Line {number}: put it under [simple], [compound] or [complex]")
            continue
        for plan in references:
            try:
                check_plan(compile_plan(plan), PoseState(), Envelope(**ENVELOPE))
            except PlanError as exc:
                problems.append(f"Line {number}: {plan} cannot be flown: {exc}")
        if plain(command) in seen:
            problems.append(f"Line {number}: this command is there twice")
        if plain(command) in known:
            problems.append(f"Line {number}: this command was used before, so it is not new")
        seen.add(plain(command))
        episodes.append({"id": f"new-{number:03}", "category": category, "command": command, "reference_plans": references})
    return episodes, problems


def plain(command: str) -> str:
    return " ".join(re.findall(r"[a-z0-9.]+", command.lower())).rstrip(".")


def used_before() -> set[str]:
    """Every command of the tuning sets and the 75 scenarios."""
    sets = [json.loads(path.read_text("utf-8"))["episodes"] for path in (SERVER / "scripts/tuning").glob("*.json")]
    return {plain(e["command"]) for episodes in sets for e in episodes} | {plain(s.command) for s in load_scenarios()}


def load(name: str) -> list[Scenario]:
    if name == "new":
        episodes, problems = read_new((SERVER / "scripts/tuning/new.txt").read_text("utf-8"), used_before())
        if problems or not episodes:
            sys.exit("\n".join(problems) or "scripts/tuning/new.txt has no commands yet. It says how to write them.")
    else:
        episodes = json.loads((SERVER / f"scripts/tuning/{name}.json").read_text("utf-8"))["episodes"]
    for episode in episodes:
        turned, hovered = zip(*map(totals, episode["reference_plans"] or ["hv(0)"]))
        # The least any reference does, as the evaluation's requirements state it.
        episode["oracle"] = {"max_alt_m": 3.2, "min_yaw_abs_deg": max(0, min(turned) - 10),
                             "min_hover_s": 0.9 * min(hovered)}
        if (episode.get("initial_state") or {}).get("mode") == "airborne":
            episode["oracle"]["forbid_skills"] = ["tk"]
    return [Scenario(**episode) for episode in episodes]


def as_flown(dsl: str, s: Scenario) -> str:
    """The plan in steps `reference_path` follows as the drone does: `rtl` as the way to the takeoff point
    (an airborne scenario starts away from it), and a negative turn as the long way round."""
    (x, y, z, yaw), airborne = start_pose(s.initial_state)
    pose, text = PoseState(airborne, x, y, z, yaw), ""
    for step in compile_plan(dsl):
        if step.name == "rtl":
            forward, right = home_offset(pose)
            text += (f"go({forward:.3f},{right:.3f},0);" if abs(forward) + abs(right) > 0.2 else "") + "ld;"
        elif step.name in ("tcw", "tccw") and step.args[0] < 0:
            text += f"{step.name}({step.args[0] % 360});"
        else:
            text += step.rendered
        pose = check_plan([step], pose, Envelope(**ENVELOPE)).final
    return text


def grade_plan(dsl: str | None, s: Scenario) -> bool:
    """Whether a plan, flown exactly, is one of the right ones."""
    if not dsl:
        return False
    if s.airborne and any(step.name == "tk" for step in compile_plan(dsl)):
        return False  # no takeoff in the air, as the evaluation's scenarios require
    start, airborne = start_pose(s.initial_state)
    dsl = as_flown(dsl, s)
    turned, hovered = totals(dsl)
    path = reference_path(dsl, start, airborne=airborne)
    return (any(frechet(path, reference_path(ref, start, airborne=airborne)) <= POSITION_TOL_M
                for ref in s.reference_plans)
            and (turned >= s.oracle["min_yaw_abs_deg"] or any(step.name == "o" for step in compile_plan(dsl)))
            and hovered >= s.oracle["min_hover_s"])


def plan_only(planner, s: Scenario, setting: str) -> dict:
    """The plan the session would fly for a command, from the state the evaluation starts it in."""
    drone = TelloDriver.open("sim", time_scale=TIME_SCALE / 20, seed=stable_seed(s.id, 1))
    drone.connect()
    init = s.initial_state or {}
    x, y = init.get("position_ne_m") or (0.0, 0.0)
    if s.airborne:
        drone.takeoff()
        drone.tello.teleport(x_m=x, y_m=y, z_m=init["altitude_m"], yaw_deg=init["heading_deg"])
        drone.set_position_estimate(x, y)
    session = FlightSession(drone, planner=planner, envelope=Envelope(**ENVELOPE), interactive=False,
                            one_shot=setting != "harness")
    session.history = [{"role": "assistant", "kind": "history_seed", "content": line} for line in s.visible_history]
    run = Run(1, s.command, "operator", model=planner.model, effort=planner.effort)
    dsl = session._plan(run)
    events = session.events_after(0)
    session.close()
    try:
        # A command without a reference plan is unclear or cannot be flown: the planner has to ask.
        ok = grade_plan(dsl, s) if s.reference_plans else dsl is None and ASKED in run.summary
    except PlanError:
        ok = False
    return {"scenario": s.id, "ok": ok, "plan": dsl, "summary": run.summary if dsl is None else "", **llm_counts(events),
            "events": [e for e in events if e["type"].startswith(("llm.", "plan.", "system."))]}


def fly(planner, scenarios: list[Scenario], setting: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as folder:
        runner = BaselineRunner(planner, scenarios, repetitions=1, time_scale=TIME_SCALE, plan=setting,
                                envelope=Envelope(**ENVELOPE), runtime_dir=Path(folder))
        result = runner.run()
        if result["error"]:
            raise SystemExit(result["error"])
        return [{**r, "ok": r["strict_passed"]} for r in read_lines(runner.folder / "results.jsonl")]


def report(label: str, records: list[dict], scenarios: list[Scenario]):
    clear = [(r, s) for r, s in zip(records, scenarios) if s.reference_plans]
    unclear = [r["ok"] for r, s in zip(records, scenarios) if not s.reference_plans]
    parts = [f"{c} {sum(r['ok'] for r, s in clear if s.category == c)}/{sum(s.category == c for _, s in clear)}"
             for c in ("simple", "compound", "complex")]
    ms = sorted(r["llm_ms"] for r, _ in clear)
    asks = f", asks when unclear {sum(unclear)}/{len(unclear)}" if unclear else ""
    print(f"{label:9} {sum(r['ok'] for r, _ in clear)}/{len(clear)} ({', '.join(parts)}){asks}; LLM {sum(ms) / len(ms) / 1000:.2f} s, 95th percentile "
          f"{ms[int(0.95 * (len(ms) - 1))] / 1000:.2f} s, {sum(r['llm_calls'] for r, _ in clear) / len(clear):.2f} calls",
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="deepseek-flash", help="deepseek-flash (the default), or ollama/<name>")
    parser.add_argument("--set", default="development", choices=("development", "validation", "check", "new"))
    parser.add_argument("--check", action="store_true", help="only check that the commands of the set can be used")
    parser.add_argument("--setting", choices=("plain", "context", "harness"), help="only this one")
    parser.add_argument("--fly", action="store_true", help="fly the plans in the simulator")
    parser.add_argument("--out", type=Path, help="write every plan and its grade to this file")
    args = parser.parse_args()
    scenarios, results = load(args.set), {}
    if args.check:
        counts = ", ".join(f"{c} {sum(s.category == c for s in scenarios)}" for c in CATEGORIES)
        return print(f"{len(scenarios)} commands, all fine ({counts})")
    load_dotenv(SERVER / ".env")
    planner = create_planner(Envelope(**ENVELOPE), model=args.model)
    if planner is None:
        sys.exit("Set DEEPSEEK_API_KEY in server/.env.")
    planner = planner.with_effort("instant")
    if is_local(args.model):
        OllamaClient().load(args.model)  # so that loading is not timed
    for setting in [args.setting] if args.setting else list(SETTINGS) if args.set == "new" else ["context", "harness"]:
        results[setting] = (fly(planner, scenarios, setting) if args.fly else
                            [plan_only(planner.as_plain() if setting == "plain" else planner, s, setting) for s in scenarios])
        report(setting, results[setting], scenarios)
    if len(results) > 1:
        pairs = [(a["ok"], b["ok"]) for a, b, s in zip(results["context"], results["harness"], scenarios)
                 if s.reference_plans]
        print(f"harness against context: {pairs.count((False, True))} fixed, {pairs.count((True, False))} broken")
    if args.out:
        args.out.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
