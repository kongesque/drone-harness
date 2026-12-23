"""The two statistics the evaluation reports, exact and without extra packages.

Both count what was asked, not how often it was flown: a repeat of a scenario nearly always ends as the
first flight did, so 225 flights of 75 scenarios say as much about new commands as 75 do.
"""
from __future__ import annotations

import math


def wilson(passed: float, total: int, z: float = 1.96) -> tuple[float, float]:
    """The 95% Wilson interval of a success rate."""
    if not total:
        return (0.0, 1.0)
    p, scale = passed / total, 1 + z * z / total
    middle = p + z * z / (2 * total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (round(max(0.0, (middle - half) / scale), 4), round(min(1.0, (middle + half) / scale), 4))


def scenario_interval(passed: int, flights: int, scenarios: int) -> tuple[float, float]:
    """The 95% interval of a success rate, from the number of different `scenarios` in the `flights`."""
    units = min(flights, scenarios)
    return wilson(passed / flights * units, units) if units else wilson(0, 0)


def paired(first: dict, second: dict) -> dict:
    """The exact two-sided sign test on two methods' success rates, by what was flown (a scenario or a
    mission): in how many the first did better, in how many the second. With one flight of each, this is
    McNemar's test."""
    pairs = [(first[key], second[key]) for key in first if key in second]
    better, worse = sum(a > b for a, b in pairs), sum(a < b for a, b in pairs)
    n, k = better + worse, min(better, worse)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    return {"pairs": len(pairs), "better": better, "worse": worse, "p": p}


def rates(results: list[tuple]) -> dict:
    """The success rate of each key in `results`, pairs of (key, passed)."""
    flown: dict = {}
    for key, passed in results:
        flown.setdefault(key, []).append(bool(passed))
    return {key: sum(outcomes) / len(outcomes) for key, outcomes in flown.items()}


def p_value(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"{p:.3f}"
