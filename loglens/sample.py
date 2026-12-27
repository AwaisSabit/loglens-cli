"""Deterministic sample logs so a new user can try LogLens instantly.

The same seed always produces the same files. The data is synthetic but
shaped like real traffic: mostly 200s, some 404s, a burst of 500s on one
endpoint, two slow endpoints, and a traffic spike in one hour.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

_PATHS = [
    ("/", 18), ("/products", 16), ("/products/:id", 14), ("/cart", 8),
    ("/checkout", 6), ("/api/search", 10), ("/api/orders", 7),
    ("/api/orders/:id", 5), ("/reports/export", 2), ("/about", 4),
    ("/static/app.css", 6), ("/static/app.js", 6),
]
_SLOW = {"/reports/export": (1800, 4200), "/api/search": (600, 1600)}
_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1",
    "Mozilla/5.0 (X11; Linux x86_64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "curl/8.5.0",
]
_MESSAGES = [
    ("INFO", "request handled"),
    ("INFO", "cache warmed for catalogue"),
    ("WARNING", "slow database query took {ms} ms"),
    ("ERROR", "database connection timed out"),
    ("ERROR", "payment gateway returned 502"),
    ("WARNING", "retrying upstream request"),
    ("INFO", "background job finished"),
]


def _weighted_path(rng):
    total = sum(weight for _, weight in _PATHS)
    pick = rng.uniform(0, total)
    for path, weight in _PATHS:
        pick -= weight
        if pick <= 0:
            return path
    return _PATHS[0][0]


def _concrete(path, rng):
    return path.replace(":id", str(rng.randint(1, 900)))


def generate_access_lines(count: int = 1200, seed: int = 42) -> list[str]:
    rng = random.Random(seed)
    start = datetime(2026, 10, 10, 0, 0, tzinfo=timezone(timedelta(hours=5)))
    lines = []
    moment = start
    for index in range(count):
        # A busy lunch hour: compress gaps between 13:00 and 14:00.
        gap = rng.randint(2, 20) if moment.hour == 13 else rng.randint(25, 85)
        moment += timedelta(seconds=gap)
        route = _weighted_path(rng)
        path = _concrete(route, rng)
        if rng.random() < 0.15:
            path += f"?page={rng.randint(1, 9)}"
        method = "POST" if route in ("/checkout", "/api/orders") and rng.random() < 0.7 else "GET"
        roll = rng.random()
        if route in ("/api/orders", "/checkout") and 11 <= moment.hour < 12 and roll < 0.65:
            status = 500  # an incident hour on the ordering endpoints
        elif roll < 0.82:
            status = 200
        elif roll < 0.88:
            status = 301
        elif roll < 0.95:
            status = 404
        elif roll < 0.98:
            status = 403
        else:
            status = 502
        low, high = _SLOW.get(route, (8, 220))
        duration = rng.uniform(low, high) / 1000.0
        ip = f"203.0.113.{rng.randint(2, 240)}"
        stamp = moment.strftime("%d/%b/%Y:%H:%M:%S +0500")
        lines.append(
            f'{ip} - - [{stamp}] "{method} {path} HTTP/1.1" {status} '
            f'{rng.randint(180, 48000)} "https://example.com/" '
            f'"{rng.choice(_AGENTS)}" {duration:.3f}'
        )
    # Two honest junk lines so unparsed counting is visible in the demo.
    lines.insert(count // 3, "this line is not a log line at all")
    lines.append("--- log rotated ---")
    return lines


def generate_json_lines(count: int = 400, seed: int = 42) -> list[str]:
    rng = random.Random(seed + 1)
    start = datetime(2026, 10, 10, 0, 0, tzinfo=timezone(timedelta(hours=5)))
    lines = []
    moment = start
    for _ in range(count):
        moment += timedelta(seconds=rng.randint(20, 240))
        level, template = rng.choices(
            _MESSAGES, weights=[40, 6, 10, 7, 4, 6, 12], k=1)[0]
        route = _weighted_path(rng)
        entry = {
            "timestamp": moment.isoformat(),
            "level": level,
            "message": template.format(ms=rng.randint(400, 3000)),
            "path": _concrete(route, rng),
            "method": "GET",
            "status": 500 if level == "ERROR" else 200,
            "duration_ms": round(rng.uniform(5, 900), 1),
            "client_ip": f"198.51.100.{rng.randint(2, 240)}",
        }
        lines.append(json.dumps(entry))
    return lines


def write_samples(directory, seed: int = 42) -> list[str]:
    """Write access.log and app.jsonl into ``directory``; return paths."""
    import os

    os.makedirs(directory, exist_ok=True)
    written = []
    for name, lines in (
        ("access.log", generate_access_lines(seed=seed)),
        ("app.jsonl", generate_json_lines(seed=seed)),
    ):
        path = os.path.join(str(directory), name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        written.append(path)
    return written
