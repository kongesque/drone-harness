"""Read the real TT's flight logs: `runtime/runs/<session>/state.csv` and the run records beside it.

The flight server writes `state.csv` only for the real drone (`FlightSession._log_state`), so a session
folder with one is a real flight, whatever its run records say (records before December 25, 2026 have no
`drone` field). Folders the real-TT simulator wrote carry a `SIMULATED` file and are left out, so the
simulator is never fitted to itself.

Rows are the raw state packets, about ten a second, each labelled with the run and the step being flown.
Older logs lack some columns (`vgx`, `vgy`, the mission-pad fields): those read as None.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
from pathlib import Path

SIMULATED_MARK = "SIMULATED"
NUMBERS = ("flying", "height_m", "h_offset_m", "h", "tof", "baro", "vgx", "vgy", "vgz", "pitch", "roll", "yaw",
           "bat", "templ", "temph", "time", "mid", "x", "y", "z")


@dataclass
class Row:
    t: float                 # seconds since the epoch, local clock
    run: str
    step: str
    values: dict

    def __getitem__(self, key):
        return self.values.get(key)


@dataclass
class Segment:
    """Consecutive rows of one step of one run (or of no run: `run` is "")."""
    run: str
    step: str
    rows: list[Row]

    @property
    def start(self) -> float:
        return self.rows[0].t

    @property
    def end(self) -> float:
        return self.rows[-1].t

    @property
    def kind(self) -> str:
        """The DSL command's name: tk, ld, tcw, tccw, mf, mb, mr, ml, mu, md, hv, …"""
        return self.step.split("(")[0].rstrip(";")

    @property
    def argument(self) -> float | None:
        if "(" not in self.step:
            return None
        try:
            return float(self.step.split("(")[1].split(")")[0])
        except ValueError:
            return None


@dataclass
class Session:
    folder: Path
    rows: list[Row]
    runs: dict[str, dict] = field(default_factory=dict)   # run id (as in the rows) -> its record

    @property
    def name(self) -> str:
        return self.folder.name

    def segments(self) -> list[Segment]:
        out: list[Segment] = []
        for row in self.rows:
            if out and out[-1].run == row.run and out[-1].step == row.step:
                out[-1].rows.append(row)
            else:
                out.append(Segment(row.run, row.step, [row]))
        return out

    def step_record(self, segment: Segment) -> dict | None:
        """The run record's entry for `segment`'s step (the first of that command not used before)."""
        record = self.runs.get(segment.run)
        if not record:
            return None
        for step in record.get("steps", []):
            if step.get("command") == segment.step:
                return step
        return None


def _number(text: str | None):
    if text is None or text == "":
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return int(value) if value.is_integer() and "." not in text else value


def read_session(folder: Path, *, simulated: bool = False) -> Session | None:
    """The session in `folder`, if it holds a state log: a real one, or with `simulated` one the real-TT
    simulator flew."""
    path = folder / "state.csv"
    if not path.exists() or (folder / SIMULATED_MARK).exists() != simulated:
        return None
    try:
        day = datetime.strptime(folder.name[:8], "%Y%m%d")
    except ValueError:
        return None
    rows: list[Row] = []
    last = None
    with path.open(newline="", encoding="utf-8") as file:
        for raw in csv.DictReader(file):
            try:
                clock = datetime.strptime(raw["clock"], "%H:%M:%S.%f")
            except (KeyError, ValueError):
                continue
            when = day.replace(hour=clock.hour, minute=clock.minute, second=clock.second,
                               microsecond=clock.microsecond)
            if last is not None and when < last - timedelta(hours=12):
                day += timedelta(days=1)   # the session went past midnight
                when += timedelta(days=1)
            last = when
            values = {key: _number(raw.get(key)) for key in NUMBERS}
            values["mpry"] = raw.get("mpry")
            rows.append(Row(when.timestamp(), raw.get("run", ""), raw.get("step", ""), values))
    session = Session(folder, rows)
    for record_path in sorted(folder.glob("run_*.json")):
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        session.runs[str(record.get("id", int(record_path.stem.split("_")[1])))] = record
    return session if rows else None


def real_sessions(runs_dir: Path, *, simulated: bool = False, days: list[str] | None = None) -> list[Session]:
    """Every real-drone session under `runs_dir`, oldest first (with `simulated`, the simulator's instead).
    `days` keeps only sessions from those dates ("20261225"), to fit on some days and check on others."""
    sessions = []
    for folder in sorted(p for p in runs_dir.iterdir() if p.is_dir()) if runs_dir.exists() else []:
        if days and folder.name[:8] not in days:
            continue
        session = read_session(folder, simulated=simulated)
        if session is not None:
            sessions.append(session)
    return sessions


def read_tape(csv_path: Path) -> list[dict]:
    """Tape-measured forward moves from docs/real-drone-flights.csv: the commanded metres and how far the
    drone really went (`drone_measured` reads "moved 70.5 cm, 5 cm to the side")."""
    if not csv_path.exists():
        return []
    out = []
    with csv_path.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            text = row.get("drone_measured") or ""
            if not text.startswith("moved ") or "Forward" not in (row.get("mission") or ""):
                continue
            try:
                moved = float(text.split()[1])
                side = float(text.split(",")[1].split()[0])
            except (IndexError, ValueError):
                continue
            out.append({"wanted_m": 1.0, "moved_m": moved / 100, "side_m": side / 100,
                        "flight": row.get("flight"), "run_file": row.get("run_file")})
    return out
