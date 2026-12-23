"""Read the two experiments' results for the React UI's Evaluation page.

`python -m drone_harness.eval models` writes runtime/models/, and `... feedback` writes
runtime/feedback/; both may still be writing while they are read. The numbers come from the same
code that writes the experiments' own tables.
"""
from __future__ import annotations

from pathlib import Path

from drone_harness.eval import blocked
from drone_harness.eval.feedback import LABELS, MISSIONS, PAD_MISSIONS, PAD_TESTS, REPEATS, TESTS, summarise
from drone_harness.eval.models import LOCAL_MODELS, REPETITIONS, SETTINGS, folder_name, not_alike
from drone_harness.eval.results import RUN_ID, folders, number, read_object, read_records, scores, text
from drone_harness.eval.scenarios import load_scenarios
from drone_harness.mission import STRATEGIES
from drone_harness.planner import is_local
from drone_harness.planner.llm import MODELS
from drone_harness.planner.ollama import PREFIX

MAX_FEEDBACK_RUNS = 50


# ---- models ---------------------------------------------------------------------

def _settings(folder: Path) -> tuple[str, dict, list[dict]] | None:
    """A model's id and its scores in each setting, from its folder, and how those runs were set up."""
    model, found, configs = None, {}, []
    for setting in SETTINGS:
        inside = folder / setting
        config = {} if inside.is_symlink() else read_object(inside / "config.json")
        named = text(config.get("model"))
        if named is None or folder_name(named) != folder.name:
            continue
        score = scores(read_object(inside / "summary.json"))
        if score["completed"]:
            model, found[setting] = named, score
            configs.append(config)
    return (model, found, configs) if model is not None else None


def comparison(root: Path) -> dict:
    """The model comparison: each model's scores in every setting. A model without a run of its own
    has the newest quick check it was in, which is only a few flights. `differs` names what is not the
    same in all the whole runs, which then cannot be compared."""
    full: dict[str, dict] = {}
    configs: list[dict] = []
    # A zip opened in the file manager can end up in a folder of the zip's name.
    unpacked = [inside for f in folders(root) if f.name.startswith("results-") for inside in folders(f)]
    for folder in (*folders(root), *unpacked):
        read = _settings(folder)
        if read is not None and read[0] not in full:
            full[read[0]] = read[1]
            configs += read[2]
    quick: dict[str, dict] = {}
    for check in reversed([] if (root / "quick-check").is_symlink() else folders(root / "quick-check")):
        for folder in folders(check) if RUN_ID.fullmatch(check.name) else ():
            read = _settings(folder)
            if read is not None:
                quick.setdefault(*read[:2])
    known = [*MODELS, *(PREFIX + name for name in LOCAL_MODELS)]
    rows = []
    for model in [*known, *sorted((set(full) | set(quick)) - set(known))]:
        found = full.get(model) or quick.get(model) or {}
        rows.append({"id": model, "local": is_local(model), "quickCheck": bool(found) and model not in full,
                     **{setting: found.get(setting) for setting in SETTINGS}})
    return {"flights": len(load_scenarios()) * REPETITIONS, "models": rows, "differs": not_alike(configs)}


# ---- feedback -------------------------------------------------------------------

def _usable(record: dict) -> bool:
    """Whether a flight's record has what the tables count."""
    return (record.get("strategy") in STRATEGIES and record.get("test") in (*TESTS, *PAD_TESTS, *blocked.TESTS)
            and isinstance(record.get("mission"), str) and isinstance(record.get("variant"), str)
            and all(isinstance(record.get(k), bool) for k in ("passed", "silent_failure", "fault_happened"))
            and all(number(record.get(k)) is not None for k in ("repeat", "recoveries", "flight_s", "llm_calls", "llm_ms"))
            and isinstance(record.get("failed_checks"), list)
            and "detected" in record and "false_alarms" in record)


def _score(score: dict) -> dict:
    return {"passed": score["passed"], "total": score["total"]}


def _blocked(found: dict) -> dict:
    return {"collisions": found["collisions"], "total": found["total"], "parts": {
        test: {**_score(part), "variants": [{"label": variant, **_score(score)}
                                            for variant, score in part["variants"].items()]}
        for test, part in found["parts"].items()}}


class FeedbackResults:
    """The feedback runs in a folder. A run's records are read again only after its file changed."""

    def __init__(self, root: Path):
        self.root = root
        self._read: dict[str, tuple[tuple, dict | None]] = {}

    def runs(self) -> dict:
        """Every run with results, newest first, and what a full run flies."""
        found = [run for folder in folders(self.root) if (run := self._run(folder)) is not None]
        found.sort(key=lambda run: (run["started"] or 0, run["id"]), reverse=True)
        return {"tests": [{"id": test, "label": label} for test, (_, _, label) in TESTS.items()],
                "flights": len(TESTS) * len(MISSIONS) * REPEATS,           # for each strategy
                "padFlights": len(PAD_TESTS) * len(PAD_MISSIONS) * REPEATS,
                "blockedTests": [{"id": test, "label": label, "flights": len(suite) * repeats}
                                 for test, (label, repeats, suite) in blocked.TESTS.items()],
                "runs": found[:MAX_FEEDBACK_RUNS]}

    def _run(self, folder: Path) -> dict | None:
        path = folder / "results.jsonl"
        try:
            seen = path.lstat()
        except OSError:
            return None
        signature = (seen.st_mtime_ns, seen.st_size)
        kept = self._read.get(folder.name)
        if kept is None or kept[0] != signature:
            kept = (signature, self._load(folder, path))
            self._read[folder.name] = kept
        return kept[1]

    @staticmethod
    def _load(folder: Path, path: Path) -> dict | None:
        config = read_object(folder / "config.json")
        # summary.json is written only when a run ends or stops; the records are there from the first flight.
        records = {(r["mission"], r["test"], r["repeat"], r["strategy"]): r for r in read_records(path) if _usable(r)}
        if not config or not records:
            return None
        summary = summarise(list(records.values()))
        against = {c["strategy"]: {"better": c["better"], "worse": c["worse"], "missions": c["pairs"]}
                   for c in summary["comparisons"]}
        return {
            "id": folder.name, "model": text(config.get("model")), "started": number(config.get("started")),
            "strategies": [{
                "id": name, "label": LABELS[name], **_score(s),
                "tests": {test: _score(score) for test, score in s["tests"].items()},
                "saidDone": s["silent_failures"], "faults": s["faults"], "noticed": s["detected"],
                "clean": s["flights_without_a_fault"], "falseAlarms": s["false_alarms"],
                "replanned": s["replanned"], "replannedPassed": s["replanned_and_passed"],
                "pads": {k: _score(summary["extra"][name][k]) for k in ("once", "twice")}
                if name in summary["extra"] else None,
                "blocked": _blocked(summary["blocked"][name]) if name in summary["blocked"] else None,
                "before": against.get(name),
            } for name, s in summary["strategies"].items()]}
