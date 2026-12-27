"""Pure statistics helpers: percentiles, rates, spike detection.

Kept free of I/O so every function is directly unit-testable.
"""

from __future__ import annotations

import math
from collections import Counter


def percentile(values, pct: float):
    """Nearest-rank percentile of a sequence; None when empty.

    ``percentile([1..100], 95) == 95``. Values need not be pre-sorted.
    """
    if not values:
        return None
    if not 0 < pct <= 100:
        raise ValueError("pct must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(pct / 100.0 * len(ordered))
    return ordered[max(0, min(rank, len(ordered)) - 1)]


def mean(values):
    return sum(values) / len(values) if values else None


def error_rate(records) -> float:
    """Percentage of records that are errors (5xx or ERROR/CRITICAL)."""
    if not records:
        return 0.0
    errors = sum(1 for r in records if r.is_error)
    return errors / len(records) * 100.0


def top_counts(values, limit: int = 10):
    """Most common non-empty values as [(value, count), ...]."""
    counter = Counter(v for v in values if v not in (None, "", "-"))
    return counter.most_common(limit)


def human_bytes(count) -> str:
    if count is None:
        return "-"
    size = float(count)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def human_ms(value) -> str:
    if value is None:
        return "-"
    if value < 1000:
        return f"{value:.0f} ms"
    return f"{value / 1000.0:.2f} s"


def find_spikes(series, window: int = 6, factor: float = 3.0, minimum: float = 5.0):
    """Flag points far above the rolling mean of the points before them.

    ``series`` is a list of (label, value). A point is a spike when it is
    at least ``factor`` times the mean of the previous ``window`` points
    and at least ``minimum`` in absolute terms (so 1 -> 4 requests in a
    quiet hour is not called an incident). The first point can never be
    a spike because it has no baseline.
    """
    spikes = []
    values = [v for _, v in series]
    for index, (label, value) in enumerate(series):
        if index == 0:
            continue
        baseline_values = values[max(0, index - window):index]
        baseline = mean(baseline_values) or 0.0
        if value >= minimum and value >= factor * max(baseline, 1.0):
            spikes.append({
                "label": label,
                "value": value,
                "baseline": round(baseline, 2),
                "multiple": round(value / max(baseline, 1.0), 1),
            })
    return spikes
