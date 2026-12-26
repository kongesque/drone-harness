"""Fit the real-TT simulator's profile to the flight logs.

`fit_profile(runs_dir)` measures every real flight (measure.py) and writes what the simulator needs:
distributions kept as their samples (the simulator draws from them with a little jitter, so a takeoff
reply takes 4-9 s as the real ones did, not always the average), a few fitted constants (cruise speeds and
accelerations, the hover wobble), and how often each kind of command lost its reply or was never acted on.

Every number carries how many measurements it rests on, so a thin one shows as thin.
"""
from __future__ import annotations

from datetime import datetime
import json
import math
from pathlib import Path
import statistics

from drone_harness.realsim import logs, measure

PROFILE_FILE = Path(__file__).with_name("tt_profile.json")


def dist(samples: list[float], digits: int = 3) -> dict:
    values = [float(v) for v in samples if v is not None and math.isfinite(v)]
    if not values:
        return {"n": 0, "samples": []}
    return {"n": len(values), "mean": round(statistics.fmean(values), digits),
            "sd": round(statistics.pstdev(values), digits), "median": round(statistics.median(values), digits),
            "min": round(min(values), digits), "max": round(max(values), digits),
            "samples": [round(v, digits) for v in values]}


def rate(k: float, n: int) -> dict:
    """An event seen k times in n tries. `p` is the Jeffreys estimate (k + ½) / (n + 1): it stays above zero
    for an event not seen yet, as a lost landing reply could still happen, and near k/n once n is large."""
    return {"k": k, "n": n, "p": round((k + 0.5) / (n + 1), 4) if n else 0.0}


def _threshold_time(distance: float, cruise: float, accel: float, threshold: float) -> float:
    """How long a move of `distance` with a trapezoid speed profile (cruise speed, acceleration) goes faster
    than `threshold`: what measure.move_episode sees, as the TT reports speed only in whole dm/s."""
    peak = min(cruise, math.sqrt(accel * distance))
    if peak <= threshold:
        return 0.0
    ramp_distance = peak * peak / accel           # both ramps together
    cruise_time = max(0.0, (distance - ramp_distance) / peak)
    return cruise_time + 2 * (peak - threshold) / accel


def fit_move_timing(pairs: list[tuple[float, float]]) -> dict:
    """Cruise speed and acceleration of horizontal moves, from (metres, seconds above 10 cm/s) pairs: the
    least squares over the per-distance medians."""
    groups: dict[float, list[float]] = {}
    for distance, seconds in pairs:
        groups.setdefault(round(distance, 2), []).append(seconds)
    points = [(d * 100, statistics.median(v), len(v)) for d, v in groups.items()]
    best = None
    for cruise in range(10, 81):
        for accel in range(10, 201, 5):
            error = sum(n * (_threshold_time(d, cruise, accel, 10.0) - t) ** 2 for d, t, n in points)
            if best is None or error < best[0]:
                best = (error, cruise, accel)
    # The spread of single moves about their distance's median (moves of 0.5 m and more, where the
    # cruise dominates): the simulator gives each move its own cruise speed with this spread.
    spread = [t / statistics.median(groups[round(d / 100, 2)]) - 1
              for d, ts, _ in points if d >= 50 for t in groups[round(d / 100, 2)]]
    cv = statistics.pstdev(spread) if len(spread) >= 5 else 0.1
    return {"cruise_cm_s": best[1], "accel_cm_s2": best[2], "cruise_cv": round(min(cv, 0.3), 3),
            "points": [(round(d), round(t, 2), n) for d, t, n in sorted(points)]}


def turn_accel(ramps: list[float], cruise: float) -> float | None:
    """The yaw acceleration whose time from the first degree to 50 °/s is the measured median (logged rows are
    0.1 s apart, so a ramp reads 0, 0.1 or 0.2 s: half a row is added for where in its row each end fell)."""
    if len(ramps) < 5:
        return None
    target = statistics.median(ramps) + 0.05
    best = None
    for accel in range(60, 2001, 20):
        ramp = min(50.0, cruise) / accel - math.sqrt(2 / accel)
        if best is None or abs(ramp - target) < best[0]:
            best = (abs(ramp - target), accel)
    return float(best[1])


def fit_turn_timing(durations: list[tuple[float, float]], cruise: float, accel: float | None = None) -> dict:
    """Yaw acceleration and the creep at the end of a turn, from (degrees, seconds) of clean turns. A turn
    shows from 20 °/s (2° a packet) until the heading settles. With `accel` known (from how turns start) only
    the creep is fitted: the two trade off against each other in the duration alone."""
    best = None
    for accel in ([int(accel)] if accel else range(40, 601, 10)):
        for creep10 in range(0, 11):
            creep = creep10 / 10
            error = sum((_threshold_time(a, cruise, accel, 20.0) + creep - t) ** 2 for a, t in durations)
            if best is None or error < best[0]:
                best = (error, accel, creep)
    return {"accel_deg_s2": best[1], "creep_s": best[2], "n": len(durations)}


def kaplan_meier(durations: list[float], censored: list[bool]) -> dict:
    """The survival curve of stall durations, some of them only known to be at least so long (censored)."""
    pairs = sorted(zip(durations, censored))
    at_risk, survival, times, values = len(pairs), 1.0, [], []
    for duration, cut in pairs:
        if not cut and at_risk:
            survival *= 1 - 1 / at_risk
            times.append(round(duration, 2))
            values.append(round(survival, 4))
        at_risk -= 1
    return {"times": times, "survival": values, "n": len(pairs), "censored": sum(censored),
            "longest_s": round(max(durations), 2) if durations else 0.0}


def fit_move_groups(move: dict) -> dict:
    """Move timing by speed group ("30", "fast"; see measure.speed_group): the measured times in motion of each
    length, for the simulator to draw from, and a trapezoid fit for lengths it has none of."""
    out = {}
    for group in ("30", "fast"):
        pairs = [(d, t) for d, t, g in zip(move["distance_m"], move["motion_s"], move["speed_group"]) if g == group]
        if len(pairs) < 3:
            continue
        by_length: dict[str, list[float]] = {}
        for d, t in pairs:
            by_length.setdefault(f"{d:g}", []).append(round(t, 2))
        out[group] = {**fit_move_timing(pairs), "motion_s": by_length}
    return out


def fit_profile(runs_dir: Path, tape_csv: Path | None = None, days: list[str] | None = None) -> dict:
    sessions = logs.real_sessions(runs_dir, days=days)
    if not sessions:
        raise ValueError(f"No real flights under {runs_dir}{' on ' + ', '.join(days) if days else ''}: "
                         "no session folder there has a state.csv")
    tape = logs.read_tape(tape_csv) if tape_csv else []
    if days:
        tape = [t for t in tape if (t.get("run_file") or "")[:8] in days]
    takeoff = measure.takeoffs(sessions)
    turn = measure.turns(sessions)
    move = measure.moves(sessions, tape)
    climb = measure.climbs(sessions)
    land = measure.landings(sessions)
    hover = measure.hovers(sessions)
    drift = measure.fit_drift(hover["pad_tracks"])
    sensor = measure.sensors(sessions)
    power = measure.battery(sessions)
    extra = measure.link(sessions)
    stalls = measure.pad_stalls(sessions)
    gaps = measure.telemetry_gaps(sessions)
    by_gap = measure.link_by_gap(sessions)
    # The hover wobble from steady hovers (`hv` steps): right after a move the TT still drifts a few cm a
    # second for 2-3 s, but the moves' measured errors already hold that drift.
    steady = measure.fit_drift(hover["hv_tracks"]) if len(hover["hv_tracks"]) >= 4 else drift
    if steady["wobble_cm"] is None:
        steady = drift
    # A few short tracks cannot tell a quick wobble from reading noise apart, only their sum: keep the sum,
    # with the reading noise the pads section measures (the simulator adds that to each reading).
    pad_noise = statistics.pstdev(sensor["pad_noise_cm"]) / math.sqrt(2) if sensor["pad_noise_cm"] else 2.0
    wobble = math.sqrt(max(0.0, (steady["wobble_cm"] or 0) ** 2 + (steady["noise_cm"] or 0) ** 2 - pad_noise ** 2))
    lost_by_day = {}
    for day in sorted({s.name[:8] for s in sessions}):
        day_gap = measure.link_by_gap([s for s in sessions if s.name[:8] == day])
        lost = day_gap["with_gap"][0] + day_gap["without_gap"][0]
        sent = day_gap["with_gap"][1] + day_gap["without_gap"][1]
        lost_by_day[day] = {"lost": lost, "sent": sent, "p": round((lost + 0.5) / (sent + 1), 4)}
    lost_all = sum(d["lost"] for d in lost_by_day.values())
    sent_all = sum(d["sent"] for d in lost_by_day.values())
    with_gap = by_gap["with_gap"][0] / by_gap["with_gap"][1] if by_gap["with_gap"][1] else 0.0
    without_gap = by_gap["without_gap"][0] / by_gap["without_gap"][1] if by_gap["without_gap"][1] else 0.0
    # Per reading that could show one: a wait cut short (the drone left view) before 1.2 s can't, and counting
    # it would set the simulator's rate too low by the share of such waits.
    stall_days = {day: round((d["stalls"] + 0.5) / (d["readings"] - d["unseen"] + 1), 4)
                  for day, d in stalls["by_day"].items() if d["in_view_s"] > 20}

    big_turns = [r for (a, _), r in zip(turn["durations"], turn["rate_deg_s"]) if a >= 45]
    turn_cruise = statistics.median(big_turns) if big_turns else 60.0
    # A move whose reply was lost, in an old log without velocities: split as the ones that could be told.
    known = move["lost_reply"] + move["lost_command"]
    share = move["lost_reply"] / known if known else 0.5
    move_lost_reply = move["lost_reply"] + move["lost_unknown"] * share
    move_lost_command = move["lost_command"] + move["lost_unknown"] * (1 - share)
    dates = sorted({s.name[:8] for s in sessions})
    radius = sorted(sensor["pad_radius_cm"])

    return {
        "about": {
            "fitted": datetime.now().isoformat(timespec="seconds"),
            "sessions": len(sessions), "runs": sum(len(s.runs) for s in sessions),
            "packets": sum(len(s.rows) for s in sessions),
            "airborne_minutes": round(sensor["airborne_packets"] / 10 / 60, 1),
            "dates": dates, "tape_measurements": len(tape), "days_filter": days or [],
            "units": "seconds, centimetres, degrees, percent; distributions keep their samples",
        },
        "takeoff": {
            "spinup_s": dist(takeoff["spinup_s"]), "climb_cm_s": dist(takeoff["climb_cm_s"]),
            "peak_cm": dist(takeoff["peak_cm"]), "hover_cm": dist(takeoff["hover_cm"]),
            "reply_s": dist(takeoff["reply_s"]), "offcentre_m": dist(takeoff["offcentre_m"]),
            "lost_command": rate(takeoff["lost"], takeoff["sent"]),
            "lost_reply": rate(0, takeoff["sent"]),
        },
        "turn": {
            "cruise_deg_s": round(turn_cruise, 1),
            **fit_turn_timing(turn["durations"], turn_cruise, turn_accel(turn["ramp_s"], turn_cruise)),
            "ramp_s": dist(turn["ramp_s"]),
            "start_s": dist(turn["start_s"]), "undershoot_deg": dist(turn["undershoot_deg"]),
            "reply_after_s": dist(turn["reply_after_s"]),
            "lost_reply": rate(turn["lost_reply"], turn["sent"]),
            "lost_command": rate(turn["lost_command"], turn["sent"]),
        },
        "move": {
            **fit_move_timing(list(zip(move["distance_m"], move["motion_s"]))),
            "start_s": dist(move["start_s"]), "reply_after_s": dist(move["reply_after_s"]),
            "along_ratio": dist(move["along_ratio"]), "right_m": dist(move["right_m"]),
            "forward_m": dist(move["forward_m"]),
            # (metres asked, along-track ratio, forward error m, right error m, "x" forward/back or "y"
            # sideways): the simulator draws a move's error from the measured moves of its axis nearest its
            # length.
            "errors": [[round(v, 3) if isinstance(v, float) else v for v in pair] for pair in move["error_pairs"]],
            # By speed setting: Settings' 30 cm/s, or faster (the default of 50 until December 21).
            "groups": fit_move_groups(move),
            # The scatter a pad-to-pad measure has of itself, per axis: the hover wobble at both ends and the
            # median of three readings' noise at both ends (the simulator subtracts it from the drawn errors).
            "pad_fix_noise_cm": round(math.sqrt(2 * wobble ** 2 + 2 * pad_noise ** 2 / 3), 2),
            "lost_reply": rate(round(move_lost_reply, 2), move["sent"]),
            "lost_command": rate(round(move_lost_command, 2), move["sent"]),
        },
        "climb": {
            "up_cm_s": dist(climb["up_cm_s"]), "down_cm_s": dist(climb["down_cm_s"]),
            "lost_reply": rate(extra["climb"]["lost_reply"], extra["climb"]["sent"]),
            "lost_command": rate(extra["climb"]["lost_command"], extra["climb"]["sent"]),
        },
        "pad_go": {
            "lost_reply": rate(extra["pad_go"]["lost_reply"], extra["pad_go"]["sent"]),
            "lost_command": rate(extra["pad_go"]["lost_command"], extra["pad_go"]["sent"]),
        },
        "land": {
            "start_s": dist(land["start_s"]), "descent_cm_s": dist(land["descent_cm_s"]),
            "reply_after_s": dist(land["reply_after_s"]),
            "lost_reply": rate(land["lost_reply"], land["sent"]),
            "lost_command": rate(land["lost_command"], land["sent"]),
        },
        "hover": {
            "wobble_cm": round(wobble, 2), "wobble_tau_s": round(max(0.3, steady["tau_s"] or 1.0), 2),
            "drift_cm2_s": round(steady["drift_cm2_s"] or 0.0, 3), "pad_noise_cm": round(steady["noise_cm"] or 1.5, 2),
            "drift_fit_points": steady["points"], "pad_tracks": len(hover["hv_tracks"]),
            # The same fit over every pad track (hovers and the seconds after moves), for reference: the
            # moves' after-drift makes it wider.
            "all_tracks_fit": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in drift.items()
                               if k != "points"},
            "after_move_fit": {k: (round(v, 2) if isinstance(v, float) else v)
                               for k, v in measure.fit_drift(hover["post_move_tracks"]).items() if k != "points"},
            "height_sd_cm": dist(hover["height_sd_cm"]), "height_tau_s": dist(hover["height_tau_s"]),
            "yaw_rate_deg_s": dist(hover["yaw_rate_deg_s"]),
        },
        "sensors": {
            "h_offset_cm": dist(takeoff["h_offset_cm"]),
            "tof_missing_rate": round(sensor["tof_missing_rate"] or 0.0, 4),
            "temph_start": dist(sensor["temph_start"]), "temph_rise_per_s": dist(sensor["temph_rise_per_s"]),
        },
        "pads": {
            "update_s": round(statistics.median(sensor["pad_update_s"]), 2) if sensor["pad_update_s"] else 0.4,
            "noise_cm": round(statistics.pstdev(sensor["pad_noise_cm"]) / math.sqrt(2), 2)
            if sensor["pad_noise_cm"] else 2.0,
            # Readings this far off a pad's centre (95th percentile of every new reading) at the heights flown.
            "radius_cm": radius[int(0.95 * (len(radius) - 1))] if radius else 25,
            "hold_s": dist([h for h in sensor["pad_hold_s"] if h <= 10]),
            # Pad stalls: after a new reading of a pad in plain view, the chance that the next one does not
            # come for 1.2 s or more, and how long it then takes (a survival curve: many stalls were cut
            # short by the drone flying off, so are only known to be at least so long).
            "stall_p": round((len(stalls["stalls"]) + 0.5) / (stalls["readings"] - stalls["unseen"] + 1), 4),
            "stall_readings": stalls["readings"], "stall_unseen": stalls["unseen"],
            "stall_count": len(stalls["stalls"]),
            "stall_in_view_s": round(stalls["in_view_s"], 1),
            "stall_by_day": stall_days,
            "stall_s": kaplan_meier(stalls["stalls"], stalls["censored"]),
            # Past the longest stall seen to end, a stall lasts this much longer on average (an assumption:
            # two stalls ran on until the landing, 5 and 13 s after they began).
            "stall_tail_mean_s": 10.0,
        },
        "link": {
            # Bad spells of the link: gaps of 0.4 s and more in the state packets, those 3 s or less apart
            # counted as one spell. In a spell the state packets stop for one measured gap, and commands
            # and replies are lost `loss_ratio_bad` times as often as outside one.
            "airborne_s": round(gaps["airborne_s"], 1),
            "spell_per_s": round(len(gaps["spells_s"]) / gaps["airborne_s"], 4) if gaps["airborne_s"] else 0.0,
            "spells_s": dist(gaps["spells_s"], 2), "gaps_s": dist(gaps["gaps_s"], 2),
            "with_gap": by_gap["with_gap"], "without_gap": by_gap["without_gap"],
            "loss_ratio_bad": round(with_gap / without_gap, 2) if without_gap else 1.0,
            # Steady turns read two packets' heading change in one 0.1 s log row this often: packets come
            # every 0.1 s but late.
            "late_share": round(gaps["late"] / gaps["packets"], 3) if gaps["packets"] else 0.0,
            "lost_by_day": lost_by_day,
            "lost_p": round((lost_all + 0.5) / (sent_all + 1), 4),
        },
        "battery": {
            "drain_pct_s": dist(power["drain_pct_s"]), "sag_pct": dist(power["sag_pct"]),
            "start_pct": dist(power["start_pct"]),
        },
    }


def save_profile(profile: dict, path: Path = PROFILE_FILE) -> Path:
    path.write_text(json.dumps(profile, indent=1) + "\n", encoding="utf-8")
    return path


def load_profile(path: Path = PROFILE_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def summary(profile: dict) -> str:
    """The profile in a few lines, for people."""
    def m(d, digits=1):
        return f"{d['median']:.{digits}f}" if d.get("n") else "?"

    def p(r):
        return f"{r['k']:g}/{r['n']}"

    a, t, tu, mv, ld, hv = (profile[k] for k in ("about", "takeoff", "turn", "move", "land", "hover"))
    lines = [
        f"Fitted to {a['sessions']} sessions, {a['runs']} runs, {a['packets']} state packets "
        f"({a['airborne_minutes']} min airborne) from {', '.join(a['dates'])}, plus {a['tape_measurements']} tape measurements.",
        f"Takeoff: lifts off after {m(t['spinup_s'])} s, climbs {m(t['climb_cm_s'], 0)} cm/s, peaks {m(t['peak_cm'], 0)} cm, "
        f"hovers {m(t['hover_cm'], 0)} cm, replies after {m(t['reply_s'])} s; lost {p(t['lost_command'])}.",
        f"Turn: {tu['cruise_deg_s']:g} °/s, {tu['accel_deg_s2']} °/s², stops {m(tu['undershoot_deg'])}° short; "
        f"reply lost {p(tu['lost_reply'])}, command lost {p(tu['lost_command'])}.",
        f"Move: {mv['cruise_cm_s']} cm/s, {mv['accel_cm_s2']} cm/s²; flies {m(mv['along_ratio'], 2)}× the distance "
        f"(n={mv['along_ratio']['n']}), ends {m(mv['right_m'], 2)} m to the right; reply lost {p(mv['lost_reply'])}, "
        f"command lost {p(mv['lost_command'])}.",
        f"Land: starts after {m(ld['start_s'])} s, {m(ld['descent_cm_s'], 0)} cm/s; lost {p(ld['lost_command'])}.",
        f"Hover: wobbles {hv['wobble_cm']} cm (τ {hv['wobble_tau_s']} s), height ±{m(hv['height_sd_cm'])} cm.",
        f"Battery: {m(profile['battery']['drain_pct_s'], 2)} % a second in flight.",
    ]
    return "\n".join(lines)
