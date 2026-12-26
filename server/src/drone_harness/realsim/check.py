"""Check the real-TT simulator against the real drone: fly the recorded test stages on it, measure its logs
with the same functions as the real ones (measure.py), and compare.

Two comparisons:
- behaviour: each measured distribution (takeoff reply time, turn rate, landing speed, …) side by side, with
  the two-sample Kolmogorov-Smirnov distance D: the largest gap between the two cumulative distributions,
  0 for the same, 1 for no overlap. With samples this small, D under about 0.3 is as close as one can tell.
- outcomes: how often each stage passed its rule, on the simulator and in the 25 real flights.

Its own flights are not the data it was fitted to, but the profile came from all real flights, so this
checks that the simulator reproduces them, not that it predicts flights it has never seen. For that, fit on
some days and compare with another (`fit --days`, then `check --profile … --real-days`): the held-out check.

Measurements are compared like for like: the stages fly 0.7 m pad moves at 30 cm/s and turns of 54-90°, so
the real side keeps only moves and turns of those kinds (the logs also hold 0.2 m moves, 1 m moves at the old
50 cm/s, and 18° turns).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import statistics

from drone_harness.realsim import fit, logs, measure

METRICS = [
    # (section, key, label, unit)
    ("takeoff", "spinup_s", "Takeoff: time until it lifts off", "s"),
    ("takeoff", "climb_cm_s", "Takeoff: climb speed", "cm/s"),
    ("takeoff", "peak_cm", "Takeoff: highest point (overshoot)", "cm"),
    ("takeoff", "hover_cm", "Takeoff: height at the reply", "cm"),
    ("takeoff", "reply_s", "Takeoff: time until \"ok\"", "s"),
    ("takeoff", "h_offset_cm", "`h` below the ToF after takeoff", "cm"),
    ("turn", "rate_45_deg_s", "Turn (45° and more): yaw rate", "°/s"),
    ("turn", "undershoot_deg", "Turn: stops short by", "°"),
    ("turn", "ramp_s", "Turn: first degree to 50 °/s", "s"),
    ("move", "motion_70_s", "Move 0.7 m at 30 cm/s: time in motion", "s"),
    ("move", "motion_100_s", "Move 1 m at 30 cm/s: time in motion", "s"),
    ("move", "top_dm_s", "Move: top reported speed", "dm/s"),
    ("move", "along_70", "Move 0.7 m: distance flown / asked (pads)", "×"),
    ("move", "right_70", "Forward/back 0.7 m: ends to the right by (pads)", "m"),
    ("move", "tape_m", "Move 1 m: distance flown (tape; simulator: truth)", "m"),
    ("land", "start_s", "Land: delay before it descends", "s"),
    ("land", "descent_cm_s", "Land: descent speed", "cm/s"),
    ("hover", "height_sd_cm", "Hover: height wander (sd)", "cm"),
    ("hover", "tof_steps", "Hover: ToF change per packet", "cm"),
    ("pads", "stalls", "Pads: stall length (1.2 s and more)", "s"),
    ("battery", "drain_pct_s", "Battery: drain in flight", "%/s"),
]


def measure_all(sessions: list[logs.Session], tape: list[dict] | None = None,
                tape_sim: list[float] | None = None) -> dict:
    """Every measurement, like for like with what the stages fly (see the module's note). `tape` holds the real
    tape measurements; `tape_sim` the simulator's stage D distances from the ground truth."""
    move = measure.moves(sessions, tape)
    for cm in (70, 100):   # moves of one length at Settings' 30 cm/s, as the stages fly them
        move[f"motion_{cm}_s"] = [t for d, t, g in zip(move["distance_m"], move["motion_s"], move["speed_group"])
                                  if round(d * 100) == cm and g == "30"]
    pads = [e for e in move["error_pairs"] if e[2] is not None and abs(e[0] - 0.7) < 0.01]
    move["along_70"] = [e[1] for e in pads]
    move["right_70"] = [e[3] for e in pads if e[4] == "x"]
    move["tape_m"] = [t["moved_m"] for t in tape or []] + list(tape_sim or [])
    turn = measure.turns(sessions)
    turn["rate_45_deg_s"] = [r for (a, _), r in zip(turn["durations"], turn["rate_deg_s"]) if a >= 45]
    stalls = measure.pad_stalls(sessions)
    return {"takeoff": measure.takeoffs(sessions), "turn": turn, "move": move,
            "land": measure.landings(sessions), "hover": measure.hovers(sessions),
            "battery": measure.battery(sessions), "pads": {**stalls, "checks": measure.pad_checks(sessions, 0.7)},
            "link": measure.telemetry_gaps(sessions)}


def ks_distance(a: list[float], b: list[float]) -> float:
    """The two-sample Kolmogorov-Smirnov statistic."""
    a, b = sorted(a), sorted(b)
    i = j = 0
    gap = 0.0
    while i < len(a) and j < len(b):
        value = min(a[i], b[j])
        while i < len(a) and a[i] <= value:
            i += 1
        while j < len(b) and b[j] <= value:
            j += 1
        gap = max(gap, abs(i / len(a) - j / len(b)))
    return gap


def _ks_p(d: float, n: int, m: int) -> float:
    """Asymptotic p-value of a KS distance (Kolmogorov's series); rough for small samples."""
    if n == 0 or m == 0:
        return float("nan")
    en = math.sqrt(n * m / (n + m))
    lam = (en + 0.12 + 0.11 / en) * d
    total = sum(2 * (-1) ** (k - 1) * math.exp(-2 * k * k * lam * lam) for k in range(1, 101))
    return max(0.0, min(1.0, total))


def _spread(values: list[float]) -> tuple[float, float, float]:
    values = sorted(values)
    if len(values) < 3:
        median = statistics.median(values) if values else float("nan")
        return median, values[0] if values else math.nan, values[-1] if values else math.nan
    q = statistics.quantiles(values, n=10)
    return statistics.median(values), q[0], q[-1]


def compare(real: dict, sim: dict) -> list[dict]:
    rows = []
    for section, key, label, unit in METRICS:
        a = [float(v) for v in real[section].get(key, []) if v is not None]
        b = [float(v) for v in sim[section].get(key, []) if v is not None]
        row = {"metric": label, "unit": unit, "real_n": len(a), "sim_n": len(b)}
        if a:
            row["real"] = _spread(a)
        if b:
            row["sim"] = _spread(b)
        if a and b:
            d = ks_distance(a, b)
            row["ks"] = round(d, 2)
            row["p"] = round(_ks_p(d, len(a), len(b)), 3)
        rows.append(row)
    return rows


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """The 95% Wilson interval of a pass rate k/n: with 5 or 10 flights it is wide."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def fisher_p(a: int, n: int, b: int, m: int) -> float:
    """Two-sided Fisher exact test: could pass counts a/n and b/m come from one pass rate?"""
    total, passed = n + m, a + b

    def prob(x):
        return math.comb(n, x) * math.comb(m, passed - x) / math.comb(total, passed)

    seen = prob(a)
    return min(1.0, sum(prob(x) for x in range(max(0, passed - m), min(n, passed) + 1) if prob(x) <= seen + 1e-12))


def rates(real: dict, sim: dict) -> list[dict]:
    """Rates both sides have, beside the distributions: pad stalls per new reading, moves the pads measured,
    late state packets in turns, telemetry gaps."""
    out = []

    def row(label, a, n, b, m, unit="share"):
        out.append({"metric": label, "real": (a, n), "sim": (b, m), "unit": unit,
                    "p": round(fisher_p(round(a), n, round(b), m), 3) if n and m else None})

    rp, sp = real["pads"], sim["pads"]
    row("Pads: new readings followed by a stall", len(rp["stalls"]), rp["readings"], len(sp["stalls"]), sp["readings"])
    row("Pads: 0.7 m moves measured by the pads", rp["checks"]["measured"], rp["checks"]["flown"],
        sp["checks"]["measured"], sp["checks"]["flown"])
    rl, sl = real["link"], sim["link"]
    row("Turns: log rows with two late packets", rl["late"], rl["packets"], sl["late"], sl["packets"])
    out.append({"metric": "Telemetry gaps of 0.4 s+ per minute airborne", "unit": "rate",
                "real": (len(rl["gaps_s"]), rl["airborne_s"]), "sim": (len(sl["gaps_s"]), sl["airborne_s"]), "p": None})
    return out


def link_counts(flights) -> dict:
    out = {"lost command": 0, "reply lost": 0, "lands itself": 0}
    for flight in flights:
        for line in flight.events:
            for key, needle in (("lost command", "lost command"), ("reply lost", "reply lost:"),
                                ("lands itself", "lands itself")):
                if needle in line:
                    out[key] += 1
    return out


def report(rows: list[dict], stages: dict, *, real_about: dict, sim_flights: int, failures: float,
           baseline: bool = False, extra: list[dict] | None = None, note: str = "") -> str:
    def cell(v, unit):
        if not v:
            return "–"
        digits = 2 if unit in ("×", "m", "%/s") else 1
        return f"{v[0]:.{digits}f} [{v[1]:.{digits}f}–{v[2]:.{digits}f}]"

    lines = [
        "# Real-TT simulator check",
        "",
        f"Real: {real_about['sessions']} sessions, {real_about['packets']} state packets "
        f"({', '.join(real_about['dates'])}). Simulator: {sim_flights} flights of the recorded test stages, "
        f"link failures at {failures:g}× the measured rates.",
        *(["", note] if note else []),
        "",
        "## Behaviour",
        "",
        "Median [10th–90th percentile] of each measurement, by the same code for both. "
        "KS: Kolmogorov-Smirnov distance (0 same, 1 no overlap).",
        "",
        "| Measurement | Real | n | Simulator | n | KS |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        ks = f"{row['ks']:.2f}" if "ks" in row else "–"
        lines.append(f"| {row['metric']} ({row['unit']}) | {cell(row.get('real'), row['unit'])} | {row['real_n']} | "
                     f"{cell(row.get('sim'), row['unit'])} | {row['sim_n']} | {ks} |")
    if extra:
        lines += ["", "Rates (Fisher p: the chance of a gap this big if both had one rate; under 0.05 is a real "
                  "difference):", "", "| Rate | Real | Simulator | p |", "|---|---|---|---|"]
        for item in extra:
            (a, n), (b, m) = item["real"], item["sim"]
            if item["unit"] == "rate":
                real_text = f"{a / n * 60:.2f} ({a} in {n / 60:.1f} min)" if n else "–"
                sim_text = f"{b / m * 60:.2f} ({b} in {m / 60:.1f} min)" if m else "–"
            else:
                real_text = f"{a / n:.3f} ({a:g}/{n})" if n else "–"
                sim_text = f"{b / m:.3f} ({b:g}/{m})" if m else "–"
            p = f"{item['p']:.2f}" if item.get("p") is not None else "–"
            lines.append(f"| {item['metric']} | {real_text} | {sim_text} | {p} |")
    lines += ["", "## Test stages", "",
              "Passed/flown, with the 95% interval of the pass rate; p: Fisher's exact test of real against the "
              "real-TT simulator (5 real flights a stage can only show large differences).", ""]
    if baseline:
        lines += ["| Stage | Rule | Real (Dec 25) | Real-TT simulator | p | Old simulator |", "|---|---|---|---|---|---|"]
    else:
        lines += ["| Stage | Rule | Real (Dec 25) | Real-TT simulator | p |", "|---|---|---|---|---|"]

    def counted(k, n):
        low, high = wilson(k, n)
        return f"{k}/{n} [{low * 100:.0f}–{high * 100:.0f}%]"

    for name, item in stages.items():
        real = item["real"]
        real_text = counted(*real) if real else "–"
        p = f"{fisher_p(real[0], real[1], item['passed'], item['flown']):.2f}" if real and item["flown"] else "–"
        old = f" {item['old_passed']}/{item['old_flown']} |" if baseline else ""
        lines.append(f"| {name} | {item['rule']} | {real_text} | {counted(item['passed'], item['flown'])} | {p} |{old}")
    return "\n".join(lines) + "\n"


def run_check(out: Path, *, runs_dir: Path, tape_csv: Path | None, repeats: int = 10, jobs: int = 6,
              failures: float = 1.0, stages: str = "BCDEF", on_flight=None, baseline: bool = False,
              profile: dict | None = None, real_days: list[str] | None = None, scene=None) -> str:
    from drone_harness.realsim import flights as flying

    real_sessions = logs.real_sessions(runs_dir, days=real_days)
    if not real_sessions:
        raise ValueError(f"No real flights under {runs_dir}: nothing to compare with (give --runs)")
    missions = [flying.STAGES[s] for s in stages]
    results = flying.fly_many(missions, repeats=repeats, folder=out / "flights", failures=failures, jobs=jobs,
                              on_flight=on_flight, profile=profile, scene=scene)
    old = flying.fly_many(missions, repeats=repeats, folder=out / "old-simulator", jobs=jobs, on_flight=on_flight,
                          old_sim=True) if baseline else []
    sim_sessions = []
    for flight in results:
        if flight.folder:
            session = logs.read_session(Path(flight.folder), simulated=True)
            if session is not None:
                sim_sessions.append(session)
    tape = logs.read_tape(tape_csv) if tape_csv else []
    if real_days:
        tape = [t for t in tape if (t.get("run_file") or "")[:8] in real_days]
    real_measured = measure_all(real_sessions, tape)
    sim_measured = measure_all(sim_sessions, tape_sim=[f.moved_m for f in results if f.moved_m is not None])
    rows = compare(real_measured, sim_measured)
    extra = rates(real_measured, sim_measured)
    stage_results = {}
    for mission in missions:
        mine = [f for f in results if f.mission == mission.name]
        theirs = [f for f in old if f.mission == mission.name]
        stage_results[mission.name] = {"rule": mission.rule, "real": mission.real_passed,
                                       "passed": sum(1 for f in mine if f.passed), "flown": len(mine),
                                       "why": [f.why for f in mine],
                                       "old_passed": sum(1 for f in theirs if f.passed), "old_flown": len(theirs),
                                       "old_why": [f.why for f in theirs]}
    about = {"sessions": len(real_sessions), "packets": sum(len(s.rows) for s in real_sessions),
             "dates": sorted({s.name[:8] for s in real_sessions})}
    notes = []
    fitted = (profile or fit.load_profile()).get("about", {})
    if fitted.get("days_filter"):
        notes.append(f"Profile fitted on {', '.join(fitted['days_filter'])} only"
                     + (f"; compared with {', '.join(real_days)}: a held-out check." if real_days else "."))
    if scene is not None and scene.name != "measured":
        notes.append(f"Flown in {scene.describe()}: the real flights were not, so differences are expected.")
    text = report(rows, stage_results, real_about=about, sim_flights=len(results), failures=failures,
                  baseline=baseline, extra=extra, note=" ".join(notes))
    text += "\nLink events in the simulator's flights: " + ", ".join(
        f"{k} {v}" for k, v in link_counts(results).items()) + ".\n"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "report.json").write_text(json.dumps({
        "metrics": rows, "rates": extra, "stages": stage_results, "real": about, "failures": failures,
        "flights": [vars(f) for f in results]}, indent=1, default=str), encoding="utf-8")
    return text


__all__ = ["run_check", "compare", "measure_all", "ks_distance", "fit"]
