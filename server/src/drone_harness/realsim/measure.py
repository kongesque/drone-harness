"""Measure how the TT behaves, from flight logs (see logs.py).

Every function here takes sessions and returns plain samples: how long a takeoff took to lift off, how
fast a turn went, how far a move really flew by the mission pads. `fit.py` turns them into the
simulator's profile, and `check.py` runs the same functions on the simulator's own logs, so the two are
compared by one yardstick.

Units: seconds, centimetres, degrees, percent. Velocities in the state packet are dm/s.
"""
from __future__ import annotations

import math
import re
import statistics

from drone_harness.realsim.logs import Row, Segment, Session

TURNS = ("tcw", "tccw")
MOVES = {"mf": (1, 0), "mb": (-1, 0), "mr": (0, 1), "ml": (0, -1)}   # body (forward, right)
CLIMBS = ("mu", "md")
GROUND_CM = 12        # the ToF reads 10 on the floor
LIFTOFF_CM = 20


def _unwrap(values: list[float]) -> list[float]:
    out: list[float] = []
    for value in values:
        if not out:
            out.append(value)
            continue
        step = (value - out[-1] + 180) % 360 - 180
        out.append(out[-1] + step)
    return out


def _at(rows: list[Row], t: float) -> Row:
    """The last row at or before `t` (the first row if none)."""
    best = rows[0]
    for row in rows:
        if row.t > t:
            break
        best = row
    return best


def _hspeed(row: Row) -> float | None:
    if row["vgx"] is None or row["vgy"] is None:
        return None
    return math.hypot(row["vgx"], row["vgy"])


def _flight_rows(session: Session) -> list[list[Row]]:
    """The rows of each flight: from the last ground row before a liftoff to the first ground row after."""
    flights, current, airborne = [], [], False
    for row in session.rows:
        tof = row["tof"]
        if tof is None or tof > 1000:
            if current:
                current.append(row)
            continue
        if not airborne and tof >= LIFTOFF_CM:
            airborne = True
            current = [row]
        elif airborne:
            current.append(row)
            if tof <= GROUND_CM and row["vgz"] in (0, None):
                flights.append(current)
                current, airborne = [], False
    return flights


# ---- takeoff ------------------------------------------------------------------------------------------
def takeoffs(sessions: list[Session]) -> dict:
    """Each `tk` step: when it lifted off, how high it peaked and hovered, and when the driver heard "ok"
    (its `flying` flag turns on right after the reply). A takeoff that never lifted off and got no reply
    counts as a lost command."""
    out = {"spinup_s": [], "climb_cm_s": [], "peak_cm": [], "hover_cm": [], "reply_s": [], "h_offset_cm": [],
           "offcentre_m": [], "sent": 0, "lost": 0}
    for session in sessions:
        segments = session.segments()
        for index, seg in enumerate(segments):
            if seg.kind != "tk" or not seg.rows or seg.rows[0]["flying"] != 0:
                continue
            rows = seg.rows
            record = session.step_record(seg) or {}
            reason = record.get("reason") or ""
            lift = next((r for r in rows if (r["tof"] or 0) >= LIFTOFF_CM and (r["tof"] or 0) < 1000), None)
            reply = next((r for r in rows if r["flying"] == 1), None)
            following = segments[index + 1] if index + 1 < len(segments) else None
            if reply is None and following is not None and following.run == seg.run and following.rows[0]["flying"] == 1:
                # The driver went on to the next step at once: the reply came with the step's last row.
                reply = rows[-1]
            if lift is None:
                if "takeoff" in reason and "no reply" in reason:
                    out["sent"] += 1
                    out["lost"] += 1
                continue
            out["sent"] += 1
            out["spinup_s"].append(lift.t - seg.start)
            window = [r for r in rows if lift.t <= r.t <= lift.t + 0.6 and (r["tof"] or 0) < 1000]
            if len(window) >= 3 and window[-1].t > window[0].t:
                out["climb_cm_s"].append((window[-1]["tof"] - window[0]["tof"]) / (window[-1].t - window[0].t))
            early = [r["tof"] for r in rows if lift.t <= r.t <= lift.t + 4 and (r["tof"] or 0) < 1000]
            if early:
                out["peak_cm"].append(max(early))
            if reply is not None:
                out["reply_s"].append(reply.t - seg.start)
                before = [r["tof"] for r in rows if reply.t - 1 <= r.t <= reply.t and (r["tof"] or 0) < 1000]
                if before:
                    out["hover_cm"].append(statistics.median(before))
                if reply["tof"] is not None and reply["h"] is not None and reply["tof"] < 1000:
                    out["h_offset_cm"].append(reply["tof"] - reply["h"])
            match = re.search(r"Over mission pad \d, ([\d.]+) m off its centre", reason)
            if match:
                out["offcentre_m"].append(float(match.group(1)))
    return out


# ---- turns --------------------------------------------------------------------------------------------
def _commanded_turns(session: Session, seg: Segment) -> list[float]:
    """The SDK turns a step sent, as far as the record tells. The test fault (`--test-short-turns`) cuts the
    first turns after a takeoff, so the run's first turn step sent its cut turns; any other, the DSL's."""
    record = session.runs.get(seg.run) or {}
    fault = record.get("test_fault") or {}
    first = next((s for s in session.segments() if s.run == seg.run and s.kind in TURNS), None)
    if fault.get("changed") and first is not None and first.start == seg.start:
        return [float(c["sent"].split()[1]) for c in fault["changed"]]
    return [abs(seg.argument)] if seg.argument else []


def turn_episodes(rows: list[Row]) -> list[dict]:
    """Split a yaw trace into turns: runs of rows where the heading moves, ended by 0.5 s at rest."""
    rows = [r for r in rows if r["yaw"] is not None]
    if len(rows) < 3:
        return []
    yaw = _unwrap([float(r["yaw"]) for r in rows])
    episodes, start, rest_since = [], None, None
    for i in range(1, len(rows)):
        moving = abs(yaw[i] - yaw[i - 1]) >= 2
        if moving:
            rest_since = None
            if start is None:
                start = i - 1
        elif start is not None:
            rest_since = rest_since if rest_since is not None else i
            if rows[i].t - rows[rest_since].t >= 0.5:
                episodes.append((start, rest_since))
                start, rest_since = None, None
    if start is not None:
        episodes.append((start, rest_since if rest_since is not None else len(rows) - 1))
    out = []
    for a, b in episodes:
        # Let the heading settle: the TT creeps the last few degrees after the fast part.
        settle = b
        while settle + 1 < len(rows) and rows[settle + 1].t - rows[b].t <= 1.0 and abs(yaw[settle + 1] - yaw[b]) >= 1:
            settle += 1
        change = yaw[settle] - yaw[a]
        rates = [abs(yaw[i] - yaw[i - 1]) / (rows[i].t - rows[i - 1].t)
                 for i in range(a + 1, b + 1) if rows[i].t > rows[i - 1].t]
        top = sorted(rates)[len(rates) // 2:] if rates else []
        out.append({"start": rows[a].t, "end": rows[settle].t, "change": change,
                    "rate": statistics.median(top) if top else 0.0})
    return [e for e in out if abs(e["change"]) >= 5]


def _turn_ramp(rows: list[Row]) -> float | None:
    """How long a turn takes from its first degree to 50 °/s (5° in one log row): how hard it accelerates.
    The TT is at full rate within a packet or two."""
    rows = [r for r in rows if r["yaw"] is not None]
    if len(rows) < 3:
        return None
    yaw = _unwrap([float(r["yaw"]) for r in rows])
    first = next((i for i in range(1, len(yaw)) if abs(yaw[i] - yaw[0]) >= 1), None)
    if first is None:
        return None
    for i in range(first, len(yaw)):
        if abs(yaw[i] - yaw[i - 1]) >= 5 and rows[i].t - rows[i - 1].t < 0.15:
            return rows[i].t - rows[first].t
    return None


def turns(sessions: list[Session]) -> dict:
    out = {"rate_deg_s": [], "start_s": [], "undershoot_deg": [], "reply_after_s": [], "durations": [], "sent": 0,
           "lost_reply": 0, "lost_command": 0, "ramp_s": []}
    for session in sessions:
        for seg in session.segments():
            if seg.kind not in TURNS:
                continue
            record = session.step_record(seg) or {}
            reason = record.get("reason") or ""
            episodes = turn_episodes(seg.rows)
            commanded = _commanded_turns(session, seg)
            out["sent"] += max(1, len(episodes))
            if "no reply" in reason or "Did not receive" in reason:
                if episodes:
                    out["lost_reply"] += 1
                else:
                    out["lost_command"] += 1
            if episodes and commanded and commanded[0] >= 45:
                ramp = _turn_ramp(seg.rows)
                if ramp is not None:
                    out["ramp_s"].append(ramp)
            for i, episode in enumerate(episodes):
                if i == 0:
                    out["start_s"].append(episode["start"] - seg.start)
                # Only where each turn the step sent shows as one turn in the yaw trace.
                if len(episodes) == len(commanded) and commanded[i] >= 10:
                    out["rate_deg_s"].append(episode["rate"])
                    out["undershoot_deg"].append(commanded[i] - abs(episode["change"]))
                    out["durations"].append((commanded[i], episode["end"] - episode["start"]))
            if (len(episodes) == 1 and record.get("status") == "verified" and not record.get("corrections")
                    and "no reply" not in reason):
                out["reply_after_s"].append(max(0.0, seg.end - episodes[0]["end"]))
    return out


# ---- horizontal moves ---------------------------------------------------------------------------------
_MOVED = re.compile(r"moved ([\d.]+) m (forward|back), ([\d.]+) m (right|left) "
                    r"\(wanted ([\d.]+) m (forward|back), ([\d.]+) m (right|left)\)")


def _signed(value: str, word: str) -> float:
    return -float(value) if word in ("back", "left") else float(value)


def move_episode(rows: list[Row]) -> tuple[float, float, int] | None:
    """The first horizontal motion of a step: (start, end, top speed in dm/s), by the reported velocity."""
    start = end = None
    top = 0
    for row in rows:
        speed = _hspeed(row)
        if speed is None:
            return None
        if speed >= 1:
            start = row.t if start is None else start
            end = row.t
            top = max(top, speed)
        elif start is not None and row.t - end >= 0.6:
            break
    return (start, end, top) if start is not None else None


def speed_group(session: Session) -> str:
    """"fast" for a session whose moves reached 3 dm/s, else "30". The logs do not say which `speed` was set.
    Until December 21, 2026 the default was 50 cm/s and those sessions' 1 m moves read 3 dm/s mid-move; from
    then on Settings had 30 cm/s and no move read more than 2 dm/s (whole dm/s, cut down). An inference."""
    for seg in session.segments():
        if seg.kind in MOVES and any((_hspeed(r) or 0) >= 3 for r in seg.rows):
            return "fast"
    return "30"


def moves(sessions: list[Session], tape: list[dict] | None = None) -> dict:
    """Each horizontal move: its timing by the velocity it reported, and, where the mission pads measured it
    (the driver's verdict "moved … (wanted …)"), how far it really went along and across the way it was
    meant. Readings more than 0.4 m off were a pad misread or a pad layout mistake, not a move."""
    out = {"start_s": [], "motion_s": [], "distance_m": [], "speed_group": [], "top_dm_s": [], "reply_after_s": [],
           "along_ratio": [], "right_m": [], "forward_m": [], "error_pairs": [], "sent": 0, "lost_reply": 0,
           "lost_command": 0, "lost_unknown": 0}
    for session in sessions:
        group = speed_group(session)
        for seg in session.segments():
            if seg.kind not in MOVES or seg.argument is None:
                continue
            record = session.step_record(seg) or {}
            reason = record.get("reason") or ""
            if record.get("status") in ("pending", None) and not seg.rows:
                continue
            out["sent"] += 1
            episode = move_episode(seg.rows)
            if "no reply" in reason or "Did not receive" in reason:
                known = _hspeed(seg.rows[0]) is not None
                out["lost_reply" if episode else "lost_command" if known else "lost_unknown"] += 1
            if episode:
                start, end, top = episode
                # The drone's own delay only where the driver sent the move at once: with pads it first
                # reads the pad for up to 1.5 s.
                if all((r["mid"] or -1) < 1 for r in seg.rows[:3]):
                    out["start_s"].append(start - seg.start)
                out["motion_s"].append(end - start)
                out["distance_m"].append(seg.argument)
                out["speed_group"].append(group)
                out["top_dm_s"].append(top)
                if record.get("status") == "unverified" and not record.get("corrections"):
                    out["reply_after_s"].append(max(0.0, seg.end - end))
            match = _MOVED.search(reason)
            if match:
                moved = (_signed(match.group(1), match.group(2)), _signed(match.group(3), match.group(4)))
                wanted = (_signed(match.group(5), match.group(6)), _signed(match.group(7), match.group(8)))
                if math.dist(moved, wanted) > 0.4 or not any(wanted):
                    continue
                length = math.hypot(*wanted)
                ux, uy = wanted[0] / length, wanted[1] / length
                along = moved[0] * ux + moved[1] * uy
                out["along_ratio"].append(along / length)
                axis = "x" if abs(ux) >= abs(uy) else "y"   # forward/back, or sideways
                # The error left after the along-track part, in the body frame: sideways drift of a
                # forward/back move (right_m), forward drift of a sideways move (forward_m).
                if axis == "x":
                    out["right_m"].append(moved[1] - along * uy)
                else:
                    out["forward_m"].append(moved[0] - along * ux)
                out["error_pairs"].append((length, along / length, moved[0] - along * ux, moved[1] - along * uy, axis))
    for item in tape or []:
        # The tape gives how far to the side, not which side: along-track only.
        out["along_ratio"].append(item["moved_m"] / item["wanted_m"])
        out["error_pairs"].append((item["wanted_m"], item["moved_m"] / item["wanted_m"], None, None, "x"))
    return out


def climbs(sessions: list[Session]) -> dict:
    """Climb and descent speeds outside takeoff and landing, from the ToF while vgz shows motion."""
    out = {"up_cm_s": [], "down_cm_s": []}
    for session in sessions:
        for seg in session.segments():
            if seg.kind in ("ld",) or not seg.rows:
                continue
            rows = [r for r in seg.rows if r["flying"] == 1 and r["tof"] is not None and r["tof"] < 1000]
            run: list[Row] = []
            for row in rows + [None]:
                if row is not None and row["vgz"] not in (None, 0):
                    run.append(row)
                    continue
                if len(run) >= 4 and run[-1].t > run[0].t:
                    rate = (run[-1]["tof"] - run[0]["tof"]) / (run[-1].t - run[0].t)
                    if rate >= 5:
                        out["up_cm_s"].append(rate)
                    elif rate <= -5:
                        out["down_cm_s"].append(-rate)
                run = []
    return out


# ---- landing ------------------------------------------------------------------------------------------
LAND_RESENT_S = 3.0   # a landing that starts later than this was a lost land, sent again


def landings(sessions: list[Session]) -> dict:
    out = {"start_s": [], "descent_cm_s": [], "reply_after_s": [], "sent": 0, "lost_reply": 0, "lost_command": 0}
    for session in sessions:
        for seg in session.segments():
            if seg.kind != "ld" or not seg.rows or seg.rows[0]["flying"] != 1:
                continue
            record = session.step_record(seg) or {}
            reason = record.get("reason") or ""
            rows = [r for r in seg.rows if r["tof"] is not None and r["tof"] < 1000]
            if len(rows) < 3:
                continue
            out["sent"] += 1
            top = rows[0]["tof"]
            begin = next((r for r in rows if r["tof"] <= top - 4), None)
            down = next((r for r in rows if r["tof"] <= GROUND_CM), None)
            if "no reply" in reason:
                out["lost_reply" if down else "lost_command"] += 1
            if begin is None or down is None:
                continue
            if begin.t - seg.start > LAND_RESENT_S:
                # It did not start for seconds: the command was lost and the driver sent it again.
                if "no reply" not in reason:
                    out["lost_command"] += 1
                continue
            out["start_s"].append(begin.t - seg.start)
            mid = [r for r in rows if begin.t <= r.t <= down.t and 20 <= r["tof"] <= top - 10]
            if len(mid) >= 2 and mid[-1].t > mid[0].t:
                out["descent_cm_s"].append((mid[0]["tof"] - mid[-1]["tof"]) / (mid[-1].t - mid[0].t))
            if record.get("status") == "verified":
                out["reply_after_s"].append(max(0.0, seg.end - down.t))
    return out


# ---- hovering -----------------------------------------------------------------------------------------
def _pad_tracks(rows: list[Row]) -> list[list[tuple[float, float, float]]]:
    """New readings of one pad in a row (a reading the TT repeats is not new), at least five of them."""
    tracks, track, last = [], [], None
    for r in rows + [None]:
        pad = None if r is None or r["mid"] is None or r["mid"] < 1 else r["mid"]
        if track and (pad is None or pad != last[0]):
            if len(track) >= 5:
                tracks.append(track)
            track = []
        if pad is None:
            last = None
            continue
        reading = (pad, r["x"], r["y"])
        if reading != last:
            track.append((r.t, float(r["x"]), float(r["y"])))
            last = reading
    # The TT repeats its last reading for about 5 s after it loses the pad: cut a track where it froze.
    out = []
    for track in tracks:
        cut = len(track)
        while cut >= 2 and track[cut - 1][0] - track[cut - 2][0] > 1.5:
            cut -= 1
        if cut >= 5:
            out.append(track[:cut])
    return out


def hovers(sessions: list[Session]) -> dict:
    """Height wander, heading drift and the horizontal drift the pads see while the drone hovers: in `hv`
    steps, and while it waits after a move has stopped (for a reply, or for the pad readings)."""
    out = {"height_sd_cm": [], "height_tau_s": [], "yaw_rate_deg_s": [], "pad_tracks": [], "hv_tracks": [],
           "post_move_tracks": [], "takeoff_tracks": [], "tof_steps": []}
    for session in sessions:
        for seg in session.segments():
            if seg.kind in MOVES:
                episode = move_episode(seg.rows)
                if episode:
                    tracks = _pad_tracks([r for r in seg.rows if r.t >= episode[1] + 0.8])
                    out["pad_tracks"].extend(tracks)
                    out["post_move_tracks"].extend(tracks)
                continue
            if seg.kind == "tk":
                out["takeoff_tracks"].extend(_pad_tracks([r for r in seg.rows if r["flying"] == 1]))
                continue
            if seg.kind != "hv" or seg.end - seg.start < 2:
                continue
            rows = [r for r in seg.rows if r["flying"] == 1 and r["tof"] is not None and r["tof"] < 1000]
            if len(rows) < 15:
                continue
            tof = [r["tof"] for r in rows]
            mean = statistics.fmean(tof)
            out["height_sd_cm"].append(statistics.pstdev(tof))
            dev = [v - mean for v in tof]
            var = sum(d * d for d in dev) or 1.0
            tau = None
            for lag in range(1, len(dev) // 2):
                if sum(dev[i] * dev[i + lag] for i in range(len(dev) - lag)) / var < 1 / math.e:
                    tau = rows[lag].t - rows[0].t
                    break
            if tau is not None:
                out["height_tau_s"].append(tau)
            yaw = _unwrap([float(r["yaw"]) for r in rows if r["yaw"] is not None])
            if len(yaw) > 2 and rows[-1].t > rows[0].t:
                out["yaw_rate_deg_s"].append((yaw[-1] - yaw[0]) / (rows[-1].t - rows[0].t))
            tracks = _pad_tracks(rows)
            out["pad_tracks"].extend(tracks)
            out["hv_tracks"].extend(tracks)
            # How much the ToF changes from one state packet to the next (a repeated packet is skipped).
            last = None
            for r in rows:
                key = (r["tof"], r["baro"], r["yaw"], r["pitch"], r["roll"])
                if last is not None and key != last[1]:
                    out["tof_steps"].append(abs(r["tof"] - last[0]))
                last = (r["tof"], key)
    return out


def fit_drift(tracks: list[list[tuple[float, float, float]]]) -> dict:
    """Fit how a hovering TT wanders, from how far apart its pad readings are after a lag L (per axis):
    E[d²] = 2w²(1 - e^(-L/τ)) + 2n² + 2·D·L: a wobble of spread `w` cm that forgets itself in τ s, a slow
    drift that spreads D cm² a second, and reading noise `n`. Least squares over lags of 0.3-6 s."""
    lags = [0.3, 0.5, 0.8, 1.2, 1.8, 2.5, 3.5, 4.5, 6.0]
    squares = {lag: [] for lag in lags}
    for track in tracks:
        for i, (t0, x0, y0) in enumerate(track):
            for t1, x1, y1 in track[i + 1:]:
                for lag in lags:
                    if abs(t1 - t0 - lag) <= 0.15 + 0.03 * lag:
                        squares[lag].extend(((x1 - x0) ** 2, (y1 - y0) ** 2))
    points = [(lag, statistics.fmean(v), len(v)) for lag, v in squares.items() if len(v) >= 6]
    if len(points) < 3:
        return {"wobble_cm": None, "tau_s": None, "drift_cm2_s": None, "noise_cm": None, "points": points}
    best = None
    for tau in [0.1 * 1.2 ** k for k in range(20)]:
        # msd = A·(1 - e^(-L/τ)) + B + C·L with A, B, C >= 0: tiny non-negative least squares by trying
        # every subset of the three terms.
        basis = [[1 - math.exp(-lag / tau), 1.0, lag] for lag, _, _ in points]
        target = [m for _, m, _ in points]
        for subset in ([0, 1, 2], [0, 1], [0, 2], [1, 2], [0], [1], [2]):
            coef = _least_squares([[row[j] for j in subset] for row in basis], target)
            if coef is None or min(coef) < 0:
                continue
            full = [0.0, 0.0, 0.0]
            for j, c in zip(subset, coef):
                full[j] = c
            error = sum((sum(f * b for f, b in zip(full, row)) - m) ** 2 for row, m in zip(basis, target))
            if best is None or error < best[0]:
                best = (error, tau, full)
    _, tau, (a, b, c) = best
    return {"wobble_cm": math.sqrt(a / 2), "tau_s": tau, "noise_cm": math.sqrt(b / 2), "drift_cm2_s": c / 2,
            "points": [(lag, round(m, 1), n) for lag, m, n in points]}


def _least_squares(rows: list[list[float]], target: list[float]) -> list[float] | None:
    """Solve the normal equations for a handful of unknowns (Gauss-Jordan); None if singular."""
    k = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(k)] + [sum(r[i] * t for r, t in zip(rows, target))]
         for i in range(k)]
    for col in range(k):
        pivot = max(range(col, k), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(k):
            if r != col:
                f = a[r][col] / a[col][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [a[i][k] / a[i][i] for i in range(k)]


# ---- sensors and battery ------------------------------------------------------------------------------
def sensors(sessions: list[Session]) -> dict:
    out = {"tof_missing_rate": None, "h_drift_cm2_s": [], "temph_start": [], "temph_rise_per_s": [],
           "pad_hold_s": [], "pad_update_s": [], "pad_radius_cm": [], "pad_noise_cm": []}
    airborne = missing = 0
    for session in sessions:
        for flight in _flight_rows(session):
            airborne += len(flight)
            missing += sum(1 for r in flight if r["tof"] is not None and r["tof"] > 1000)
            # `h` wanders against the ToF over a flight (it is barometric): spread of their gap's change.
            gaps = [(r.t, r["tof"] - r["h"]) for r in flight if r["tof"] is not None and r["tof"] < 1000
                    and r["h"] is not None and r["tof"] > 40]
            for (t0, g0), (t1, g1) in zip(gaps, gaps[10:]):
                if t1 > t0:
                    out["h_drift_cm2_s"].append((g1 - g0) ** 2 / (t1 - t0))
            temps = [(r["time"], r["temph"]) for r in flight if r["time"] is not None and r["temph"] is not None]
            if len(temps) > 10 and temps[-1][0] > temps[0][0]:
                out["temph_start"].append(temps[0][1])
                out["temph_rise_per_s"].append((temps[-1][1] - temps[0][1]) / (temps[-1][0] - temps[0][0]))
        # Mission-pad readings: how often they change, how far off-centre a pad is still read, and how
        # long the TT repeats a reading after it stops changing.
        last, since = None, None
        for row in session.rows:
            if row["mid"] is None:
                break
            if row["mid"] >= 1:
                reading = (row["mid"], row["x"], row["y"], row["z"], row["mpry"])
                if reading != last:
                    if last is not None and since is not None and last[0] == reading[0]:
                        gap = row.t - since
                        if gap <= 1.5:
                            out["pad_update_s"].append(gap)
                        if abs(reading[1] - last[1]) + abs(reading[2] - last[2]) <= 8:
                            out["pad_noise_cm"].append(reading[1] - last[1])
                    out["pad_radius_cm"].append(max(abs(row["x"]), abs(row["y"])))
                    last, since = reading, row.t
            elif last is not None and since is not None:
                out["pad_hold_s"].append(row.t - since)
                last, since = None, None
    out["tof_missing_rate"] = missing / airborne if airborne else None
    out["airborne_packets"] = airborne
    return out


def battery(sessions: list[Session]) -> dict:
    """The battery reading over each flight: the drop as the motors start (it sags under load), the drain
    per second of flight, and how much it comes back after the landing."""
    out = {"sag_pct": [], "drain_pct_s": [], "flight_s": [], "recover_pct": [], "start_pct": [], "rest": []}
    for session in sessions:
        rows = session.rows
        flights = _flight_rows(session)
        for before, after in zip(flights, flights[1:]):
            end, start = before[-1], after[0]
            ground = [r["bat"] for r in rows if start.t - 3 <= r.t < start.t - 0.5 and r["bat"] is not None]
            if end["bat"] is not None and ground and start.t - end.t >= 20:
                out["rest"].append((start.t - end.t, ground[-1] - end["bat"]))
        for flight in flights:
            lift, down = flight[0], flight[-1]
            if down.t - lift.t < 8:
                continue
            before = [r["bat"] for r in rows if lift.t - 3 <= r.t < lift.t - 0.5 and r["bat"] is not None]
            early = _at(flight, lift.t + 3)["bat"]
            late = _at(flight, down.t)["bat"]
            after = [r["bat"] for r in rows if down.t + 2 <= r.t <= down.t + 4 and r["bat"] is not None]
            if early is None or late is None:
                continue
            rate = (early - late) / (down.t - lift.t - 3)
            out["drain_pct_s"].append(rate)
            out["flight_s"].append(down.t - lift.t)
            if before:
                out["start_pct"].append(before[-1])
                out["sag_pct"].append(before[-1] - early - 3 * rate)
            if after:
                out["recover_pct"].append(max(after) - late)
    return out


def link(sessions: list[Session]) -> dict:
    """Commands that got no reply, and whether the drone acted on them, by kind: from the steps that failed
    with "no reply" (or that the driver passed although "the drone sent no reply")."""
    out = {"climb": {"sent": 0, "lost_reply": 0, "lost_command": 0},
           "pad_go": {"sent": 0, "lost_reply": 0, "lost_command": 0}}
    for session in sessions:
        for seg in session.segments():
            record = session.step_record(seg) or {}
            reason = record.get("reason") or ""
            if seg.kind in CLIMBS:
                out["climb"]["sent"] += 1
            for name, kind in ((r"\bup \d+", "climb"), (r"\bdown \d+", "climb"), (r"go -?\d+ -?\d+ \d+ \d+ m\d", "pad_go")):
                if re.search(name + r": the drone sent no reply", reason):
                    if kind == "climb":
                        moved = any((r["vgz"] or 0) != 0 for r in seg.rows)
                    else:  # a pad `go` that flew shows on the pad readings: they head for the target
                        moved = any((_hspeed(r) or 0) >= 1 for r in seg.rows)
                    out[kind]["lost_reply" if moved else "lost_command"] += 1
            if "Over mission pad" in reason and "flown" in reason:
                out["pad_go"]["sent"] += 1
            if "was flown to make it up" in reason:
                out["pad_go"]["sent"] += 1
            if re.search(r"go -?\d+ -?\d+ \d+ \d+ m\d: the drone sent no reply", reason):
                out["pad_go"]["sent"] += 1
            if seg.kind == "tk" and "flown up" in reason:
                out["climb"]["sent"] += 1
    return out


def low_voltage(sessions: list[Session]) -> list[int]:
    """Battery readings when the TT refused a command with "error Low voltage land"."""
    found = []
    for session in sessions:
        for seg in session.segments():
            record = session.step_record(seg) or {}
            if "Low voltage" in (record.get("reason") or ""):
                values = [r["bat"] for r in seg.rows if r["bat"] is not None]
                if values:
                    found.append(min(values))
    return found


# ---- mission-pad stalls -------------------------------------------------------------------------------
STALL_S = 1.2          # no new pad reading for this long, over a pad, is a stall (readings come every 0.3-0.6 s)
STALL_VIEW_CM = 20     # a reading this near the centre has the pad well in view (readings reach about 25 cm)


def _pad_key(row: Row) -> tuple:
    return row["mid"], row["x"], row["y"], row["z"], row["mpry"]


def pad_stalls(sessions: list[Session]) -> dict:
    """How often the TT stops sending new pad readings while a pad is plainly in view, and for how long.

    From each new reading within STALL_VIEW_CM of a pad's centre at 0.5-1.2 m, the wait for the next one,
    while the reported velocity says the drone has not gone more than 5 cm further out. A wait cut short by
    the drone leaving, landing, or reading another pad far off is censored: a stall at least that long. The
    stalls happen at rest and in motion, just after a pad is reached and in steady hover, so they come from
    the TT, not from where it is. Landings (`ld`) are left out: the pad goes out of focus as it descends."""
    out = {"in_view_s": 0.0, "readings": 0, "unseen": 0, "stalls": [], "censored": [], "by_day": {}}
    for session in sessions:
        rows = session.rows
        if all(r["mid"] is None for r in rows):
            continue
        day = out["by_day"].setdefault(session.name[:8], {"in_view_s": 0.0, "readings": 0, "unseen": 0, "stalls": 0})
        news, last = [], None
        for i, r in enumerate(rows):
            if (r["mid"] or -1) >= 1:
                if _pad_key(r) != last:
                    news.append(i)
                    last = _pad_key(r)
            else:
                last = None
        for a, b in zip(news, news[1:] + [None]):
            ra = rows[a]
            if ra["flying"] != 1 or not ra["tof"] or not 50 <= ra["tof"] <= 120 or ra.step.startswith("ld"):
                continue
            off = math.hypot(ra["x"], ra["y"])
            if off > STALL_VIEW_CM or ra["vgx"] is None:
                continue
            moved = [0.0, 0.0]
            end, outcome = None, None
            for k in range(a, len(rows) - 1):
                r, nxt = rows[k], rows[k + 1]
                dt = nxt.t - r.t
                moved[0] += (r["vgx"] or 0) * 10 * dt
                moved[1] += (r["vgy"] or 0) * 10 * dt
                if k + 1 == b:
                    end, outcome = nxt.t, "new"
                    break
                if nxt["flying"] != 1 or not nxt["tof"] or not 50 <= nxt["tof"] <= 1000 or nxt.step.startswith("ld"):
                    end, outcome = nxt.t, "censored"
                    break
                if off + math.hypot(*moved) > STALL_VIEW_CM + 5:
                    end, outcome = nxt.t, "censored"
                    break
            if end is None:
                continue
            gap = end - ra.t
            if outcome == "new":
                rb = rows[b]
                if rb["mid"] != ra["mid"] or math.hypot(rb["x"], rb["y"]) > STALL_VIEW_CM + 5:
                    outcome = "censored"
            # Time in view: a whole wait that ended in a new reading, else only the usual 0.4 s of it (what
            # follows may be out of view).
            seen = gap if outcome == "new" else min(gap, 0.6)
            out["in_view_s"] += seen
            day["in_view_s"] += seen
            out["readings"] += 1
            day["readings"] += 1
            if outcome != "new" and gap < STALL_S:
                # Cut short before it could show a stall: whether one began is unknown (`unseen`).
                out["unseen"] += 1
                day["unseen"] += 1
            if gap >= STALL_S:
                out["stalls"].append(gap)
                out["censored"].append(outcome != "new")
                day["stalls"] += 1
    return out


def pad_checks(sessions: list[Session], length_m: float | None = None) -> dict:
    """Horizontal moves flown with mission pads on, and how many the pads measured: the outcome stage E
    turns on. From the driver's verdicts ("Mission pad…" measured; "no mission pad was in view" not).
    `length_m` keeps moves of that length only (0.7 m: from pad to pad, as stage E flies them)."""
    out = {"flown": 0, "measured": 0, "no_pad_end": 0, "no_pad_start": 0}
    for session in sessions:
        for seg in session.segments():
            if seg.kind not in MOVES or (length_m is not None and seg.argument != length_m):
                continue
            reason = (session.step_record(seg) or {}).get("reason") or ""
            if reason.startswith("Mission pad"):
                out["flown"] += 1
                out["measured"] += 1
            elif "no mission pad was in view at the end" in reason:
                out["flown"] += 1
                out["no_pad_end"] += 1
            elif "no mission pad was in view at the start" in reason:
                out["flown"] += 1
                out["no_pad_start"] += 1
    return out


# ---- the link -----------------------------------------------------------------------------------------
_STATE_KEYS = ("baro", "yaw", "pitch", "roll", "tof", "h", "vgx", "vgy", "vgz", "bat", "temph", "time", "mid",
               "x", "y", "z")


def telemetry_gaps(sessions: list[Session]) -> dict:
    """Gaps in the state packets while flying: four or more logged rows (0.4 s and more) identical in every
    field, so no packet came. Gaps 3 s or less apart count as one bad spell of the link. Also how many state
    packets came late (the logger saw none in its 0.1 s, then two at once: a heading step twice the usual
    during the steady part of a turn)."""
    out = {"airborne_s": 0.0, "gaps_s": [], "spells_s": [], "late": 0, "packets": 0}
    for session in sessions:
        for flight in _flight_rows(session):
            rows = [r for r in flight if r["tof"] is not None and r["tof"] < 1000 and r["tof"] > 20]
            if len(rows) < 20:
                continue
            out["airborne_s"] += len(rows) * 0.1
            gaps, i = [], 0
            while i < len(rows):
                j = i
                while (j + 1 < len(rows) and rows[j + 1].t - rows[j].t < 0.15
                       and all(rows[j + 1][k] == rows[i][k] for k in _STATE_KEYS)):
                    j += 1
                if j - i >= 3:
                    gaps.append((rows[i].t, rows[j].t + 0.1))
                i = j + 1
            out["gaps_s"].extend(b - a for a, b in gaps)
            spells: list[list[float]] = []
            for a, b in gaps:
                if spells and a - spells[-1][1] <= 3:
                    spells[-1][1] = b
                else:
                    spells.append([a, b])
            out["spells_s"].extend(b - a for a, b in spells)
        for seg in session.segments():
            if seg.kind not in TURNS:
                continue
            for episode in turn_episodes(seg.rows)[:1]:
                rows = [r for r in seg.rows if episode["start"] <= r.t <= episode["end"]]
                steps = [abs((b["yaw"] - a["yaw"] + 180) % 360 - 180) for a, b in zip(rows, rows[1:])]
                fast = [i for i, v in enumerate(steps) if v >= 5]
                if len(fast) < 4:
                    continue
                core = steps[fast[0]:fast[-1] + 1]
                out["packets"] += sum(1 for v in core if v > 0)
                out["late"] += sum(1 for v in core if v >= 10)
    return out


def link_by_gap(sessions: list[Session]) -> dict:
    """Flight commands that lost their reply (or were never acted on), split by whether the state packets
    also had a gap around that step: whether the losses come in bad spells of the link."""
    out = {"with_gap": [0, 0], "without_gap": [0, 0]}   # [lost, sent]
    kinds = ("tk", "ld") + TURNS + tuple(MOVES) + CLIMBS
    for session in sessions:
        rows = session.rows
        gap = [False] * len(rows)
        i = 0
        while i < len(rows):
            j = i
            while j + 1 < len(rows) and all(rows[j + 1][k] == rows[i][k] for k in _STATE_KEYS):
                j += 1
            if j - i >= 3:
                for k in range(i, j + 1):
                    gap[k] = True
            i = j + 1
        for seg in session.segments():
            if seg.kind not in kinds:
                continue
            reason = (session.step_record(seg) or {}).get("reason") or ""
            lost = "no reply" in reason or "Did not receive" in reason
            near = [k for k, r in enumerate(rows) if seg.start - 2 <= r.t <= seg.end + 1]
            bucket = out["with_gap" if any(gap[k] for k in near) else "without_gap"]
            bucket[0] += int(lost)
            bucket[1] += 1
    return out
