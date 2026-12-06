"""Maps a raw match score to a confidence the reviewer can read as a probability.

The knots are fitted by `evals/discovery_eval.py --fit` on development variants of the
synthetic schemas, by isotonic regression (pool adjacent violators), and the fit is
measured on different, held-out variants. The file is data, not code:
`calibration.json` next to this module. Without it a conservative default is used.
"""

from __future__ import annotations

import itertools
import json
from functools import lru_cache
from pathlib import Path

DEFAULT_KNOTS: list[tuple[float, float]] = [
    (0.0, 0.0),
    (0.4, 0.2),
    (0.7, 0.6),
    (0.9, 0.85),
    (1.0, 0.95),
]
PATH = Path(__file__).with_name("calibration.json")


@lru_cache(maxsize=1)
def load_knots() -> tuple[tuple[float, float], ...]:
    if PATH.exists():
        data = json.loads(PATH.read_text(encoding="utf-8"))
        knots = [(float(x), float(y)) for x, y in data["knots"]]
        if len(knots) >= 2:
            return tuple(sorted(knots))
    return tuple(DEFAULT_KNOTS)


def calibrate(raw: float, knots: tuple[tuple[float, float], ...] | None = None) -> float:
    pts = knots or load_knots()
    if raw <= pts[0][0]:
        return round(pts[0][1], 4)
    for (x0, y0), (x1, y1) in itertools.pairwise(pts):
        if raw <= x1:
            t = (raw - x0) / (x1 - x0) if x1 > x0 else 0.0
            return round(y0 + t * (y1 - y0), 4)
    return round(pts[-1][1], 4)


def fit_knots(
    samples: list[tuple[float, bool]], *, bins: int = 12, floor: float = 0.0, ceil: float = 0.995
) -> list[tuple[float, float]]:
    """Isotonic fit of P(correct | raw score), as knots at the mean raw score of each pool.

    `floor` and `ceil` keep the fit from claiming certainty a finite sample cannot support.
    """
    if not samples:
        return list(DEFAULT_KNOTS)
    ordered = sorted(samples)
    size = max(1, len(ordered) // bins)
    pools: list[list[float]] = []  # [sum_raw, sum_correct, count]
    for i in range(0, len(ordered), size):
        chunk = ordered[i : i + size]
        pools.append([sum(r for r, _ in chunk), float(sum(c for _, c in chunk)), float(len(chunk))])
    merged: list[list[float]] = []
    for p in pools:  # pool adjacent violators
        merged.append(p)
        while len(merged) > 1 and merged[-2][1] / merged[-2][2] > merged[-1][1] / merged[-1][2]:
            last = merged.pop()
            merged[-1] = [a + b for a, b in zip(merged[-1], last, strict=True)]
    knots: list[tuple[float, float]] = [(0.0, floor)]
    for sr, sc, n in ((float(m[0]), float(m[1]), float(m[2])) for m in merged):
        # shrink towards the middle a little: a pool of 20 correct is not probability 1
        frac = (sc + 0.5) / (n + 1.0)
        knots.append((round(sr / n, 4), round(min(ceil, max(floor, frac)), 4)))
    knots.append((1.0, knots[-1][1]))
    out: list[tuple[float, float]] = []
    for x, y in knots:
        if out and x <= out[-1][0]:
            continue
        out.append((x, max(y, out[-1][1] if out else y)))
    return out


def save_knots(knots: list[tuple[float, float]], path: Path = PATH) -> None:
    path.write_text(json.dumps({"knots": knots}, indent=1) + "\n", encoding="utf-8")
    load_knots.cache_clear()
