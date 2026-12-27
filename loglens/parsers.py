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


# ---------------------------------------------------------------------------
# JSON-lines logs. Key names vary wildly between frameworks, so each field
# accepts a list of common aliases.
# ---------------------------------------------------------------------------

_ALIASES = {
    "timestamp": ("timestamp", "time", "ts", "@timestamp", "datetime", "date", "asctime"),
    "level": ("level", "severity", "levelname", "lvl", "priority"),
    "message": ("message", "msg", "event", "text"),
    "method": ("method", "request_method", "http_method", "verb"),
    "path": ("path", "url", "request_path", "uri", "endpoint", "route"),
    "status": ("status", "status_code", "code", "http_status", "response_status"),
    "bytes_sent": ("bytes", "bytes_sent", "size", "content_length", "body_bytes_sent"),
    "duration_ms": ("duration_ms", "duration", "response_time", "elapsed_ms",
                    "request_time", "latency_ms", "took_ms"),
    "client_ip": ("client_ip", "ip", "remote_addr", "remote_ip", "client"),
    "user_agent": ("user_agent", "ua", "agent", "http_user_agent"),
}


def _pick(data: dict, field: str):
    for key in _ALIASES[field]:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def _as_aware(moment: datetime | None) -> datetime | None:
    """Naive timestamps are treated as UTC so mixed-format runs compare."""
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


def parse_timestamp_value(value) -> datetime | None:
    """Parse ISO-8601 strings, epoch seconds/millis, and common formats."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 1e11:  # milliseconds since epoch
            seconds /= 1000.0
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    candidate = text.replace("Z", "+00:00") if text.endswith("Z") else text
    try:
        return _as_aware(datetime.fromisoformat(candidate))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S,%f", "%Y-%m-%d %H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%d/%b/%Y:%H:%M:%S %z"):
        try:
            return _as_aware(datetime.strptime(text, fmt))
        except ValueError:
            continue
    return None


def parse_json_log(line: str) -> LogRecord | None:
    """Parse one JSON object per line, with flexible key names.

    ``duration``/``response_time`` values under 60 are treated as seconds
    (the Nginx/Gunicorn convention) unless the key name says ``_ms``.
    """
    text = line.strip()
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    duration = _to_float(_pick(data, "duration_ms"))
    if duration is not None:
        key_used = next((k for k in _ALIASES["duration_ms"] if k in data), "")
        if not key_used.endswith("_ms") and duration < 60:
            duration *= 1000.0

    status = _to_int(_pick(data, "status"))
    level = normalise_level(_pick(data, "level"))
    if level is None and status is not None:
        level = "ERROR" if status >= 500 else "INFO"
    method = _pick(data, "method")
    return LogRecord(
        timestamp=parse_timestamp_value(_pick(data, "timestamp")),
        level=level,
        method=str(method).upper() if method else None,
        path=_pick(data, "path"),
        status=status,
        bytes_sent=_to_int(_pick(data, "bytes_sent")),
        duration_ms=duration,
        client_ip=_pick(data, "client_ip"),
        user_agent=_pick(data, "user_agent"),
        message=_pick(data, "message"),
        extra={k: v for k, v in data.items()},
    )


# ---------------------------------------------------------------------------
# Python logging default format and a generic timestamp + level fallback.
# ---------------------------------------------------------------------------

# 2026-10-10 13:55:36,123 INFO app.worker: job finished
# 2026-10-10 13:55:36 [ERROR] app.worker - database is down
_PYTHON_LOG = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)"
    r"\s+\[?(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\]?"
    r"\s+(?P<logger>[\w.\-]+)?\s*[:\-]?\s*(?P<message>.*)$"
)

# 10/Oct/2026:13:55:36 ERROR something happened
# [2026-10-10T13:55:36] WARN disk almost full
_GENERIC = re.compile(
    r"^\[?(?P<time>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:?\d{2}|Z)?"
    r"|\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}(?: [+-]\d{4})?)\]?"
    r"\s+\[?(?P<level>DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL|ERR)\]?"
    r"[:\-]?\s+(?P<message>.+)$"
)

_STATUS_IN_MESSAGE = re.compile(r"\b([1-5]\d{2})\b")


def parse_python_log(line: str) -> LogRecord | None:
    """Parse Python's default logging format."""
    match = _PYTHON_LOG.match(line.strip())
    if not match:
        return None
    parts = match.groupdict()
    return LogRecord(
        timestamp=parse_timestamp_value(parts["time"]),
        level=normalise_level(parts["level"]),
        message=parts["message"].strip() or None,
        extra={"logger": parts.get("logger")},
    )


def parse_generic(line: str) -> LogRecord | None:
    """Fallback: a timestamp, a level word, then free text."""
    match = _GENERIC.match(line.strip())
    if not match:
        return None
    parts = match.groupdict()
    message = parts["message"].strip()
    return LogRecord(
        timestamp=parse_timestamp_value(parts["time"]),
        level=normalise_level(parts["level"]),
        message=message or None,
    )


_PARSERS = (parse_json_log, parse_access_log, parse_python_log, parse_generic)


def parse_line(line: str) -> LogRecord | None:
    """Try every known format; return None when nothing matches.

    Returning None is a first-class outcome: the caller counts the line
    as unparsed instead of silently dropping it.
    """
    if not line.strip():
        return None
    for parser in _PARSERS:
        record = parser(line)
        if record is not None:
            record.raw = line.rstrip("\n")
            return record
    return None


def detect_format(lines) -> str:
    """Name the dominant format among sample lines, for display."""
    counts = {"json": 0, "access": 0, "python": 0, "generic": 0, "unknown": 0}
    for line in lines:
        if not line.strip():
            continue
        if parse_json_log(line):
            counts["json"] += 1
        elif parse_access_log(line):
            counts["access"] += 1
        elif parse_python_log(line):
            counts["python"] += 1
        elif parse_generic(line):
            counts["generic"] += 1
        else:
            counts["unknown"] += 1
    best = max(counts, key=counts.get)
    return best if counts[best] else "unknown"
