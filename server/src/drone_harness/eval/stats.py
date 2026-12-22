"""The two statistics the evaluation reports, exact and without extra packages."""
from __future__ import annotations

import math


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """The 95% Wilson interval of a success rate."""
    if not total:
        return (0.0, 1.0)
    p, scale = passed / total, 1 + z * z / total
    middle = p + z * z / (2 * total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (round(max(0.0, (middle - half) / scale), 4), round(min(1.0, (middle + half) / scale), 4))


def paired(pairs: list[tuple[bool, bool]]) -> dict:
    """The exact two-sided McNemar test on pairs of (first passed, second passed)."""
    only_first = sum(a and not b for a, b in pairs)
    only_second = sum(b and not a for a, b in pairs)
    n, k = only_first + only_second, min(only_first, only_second)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    return {"pairs": len(pairs), "only_first": only_first, "only_second": only_second, "p": p}
