"""Line parsers for the formats LogLens understands.

Each parser returns a :class:`~loglens.models.LogRecord` or ``None`` when
the line is not in its format. ``parse_line`` tries them in order, so a
single run can mix formats freely.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from .models import LogRecord, normalise_level

# 203.0.113.7 - alice [10/Oct/2026:13:55:36 +0500] "GET /index.html HTTP/1.1"
# 200 2326 "https://example.com/start" "Mozilla/5.0 ..."
_COMBINED = re.compile(
    r'^(?P<ip>\S+) \S+ (?P<user>\S+) \[(?P<time>[^\]]+)\] '
    r'"(?P<method>[A-Z]+) (?P<path>\S+)(?: HTTP/[\d.]+)?" '
    r'(?P<status>\d{3}|-) (?P<bytes>\d+|-)'
    r'(?: "(?P<referer>[^"]*)" "(?P<ua>[^"]*)")?'
    r'(?: (?P<duration>[\d.]+))?\s*$'
)

_ACCESS_TIME = "%d/%b/%Y:%H:%M:%S %z"


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_access_log(line: str) -> LogRecord | None:
    """Parse Apache/Nginx combined and common access log lines.

    Common format simply lacks the referer/user-agent tail, which the
    combined pattern already treats as optional. A trailing numeric field
    (Nginx ``$request_time`` in seconds) becomes ``duration_ms``.
    """
    match = _COMBINED.match(line.strip())
    if not match:
        return None
    parts = match.groupdict()
    try:
        stamp = datetime.strptime(parts["time"], _ACCESS_TIME)
    except ValueError:
        stamp = None
    duration = _to_float(parts.get("duration"))
    status = _to_int(parts["status"])
    return LogRecord(
        timestamp=stamp,
        level="ERROR" if status and status >= 500 else "INFO",
        method=parts["method"],
        path=parts["path"],
        status=status,
        bytes_sent=_to_int(parts["bytes"]),
        duration_ms=duration * 1000.0 if duration is not None else None,
        client_ip=parts["ip"],
        user_agent=parts.get("ua") or None,
        message=f'{parts["method"]} {parts["path"]}',
        extra={"referer": parts.get("referer"), "user": parts.get("user")},
    )
