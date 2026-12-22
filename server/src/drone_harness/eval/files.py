"""Files an evaluation writes: the same on every computer, and safe to interrupt."""
from __future__ import annotations

import json
from pathlib import Path
import platform
import subprocess
import time
import zlib


def write_json(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    for attempt in range(10):
        try:
            tmp.replace(path)
            return
        except PermissionError:  # Windows, while a virus scanner or a viewer has the file open
            if attempt == 9:
                raise
            time.sleep(0.1)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_lines(path: Path) -> list[dict]:
    """The records of a .jsonl file; a line cut short by a crash is left out."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def stable_seed(*parts) -> int:
    """The same number for the same episode on every computer and in every run."""
    return zlib.crc32("/".join(str(p) for p in parts).encode("utf-8"))


def code_version() -> dict:
    """The commit this code is at, and whether files were changed since. A zip from GitHub
    has the commit in commit.txt instead."""
    here = Path(__file__).resolve().parent

    def git(*args) -> str:
        return subprocess.run(["git", *args], cwd=here, capture_output=True, text=True, timeout=10,
                              check=True).stdout.strip()
    try:
        return {"commit": git("rev-parse", "HEAD"), "changed": bool(git("status", "--porcelain", "--", "."))}
    except (OSError, subprocess.SubprocessError):
        commit = (here / "commit.txt").read_text(encoding="utf-8").strip()
        return {} if commit.startswith("$") else {"commit": commit, "changed": None}


def computer() -> dict:
    return {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
            "python": platform.python_version()}
