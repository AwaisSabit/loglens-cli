"""The normalised record every parser produces.

Whatever the input format, the rest of LogLens only ever sees a
:class:`LogRecord`. Fields that a format does not carry stay ``None`` —
they are never invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

_LEVEL_ALIASES = {
    "WARN": "WARNING",
    "ERR": "ERROR",
    "FATAL": "CRITICAL",
    "TRACE": "DEBUG",
}


def normalise_level(value):
    """Return a canonical upper-case level name, or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Numeric severities (syslog / some JSON loggers): 0-2 critical,
        # 3 error, 4 warning, 5-6 info, 7 debug.
        n = int(value)
        if n <= 2:
            return "CRITICAL"
        if n == 3:
            return "ERROR"
        if n == 4:
            return "WARNING"
        if n in (5, 6):
            return "INFO"
        return "DEBUG"
    text = str(value).strip().upper()
    if not text:
        return None
    return _LEVEL_ALIASES.get(text, text)


@dataclass
class LogRecord:
    """One parsed log line, normalised across formats."""

    timestamp: datetime | None = None
    level: str | None = None
    method: str | None = None
    path: str | None = None
    status: int | None = None
    bytes_sent: int | None = None
    duration_ms: float | None = None
    client_ip: str | None = None
    user_agent: str | None = None
    message: str | None = None
    source: str = ""
    line_no: int = 0
    raw: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def is_error(self) -> bool:
        """True for 5xx responses and ERROR/CRITICAL log lines."""
        if self.status is not None and self.status >= 500:
            return True
        return self.level in ("ERROR", "CRITICAL")

    @property
    def status_class(self) -> str | None:
        if self.status is None:
            return None
        return f"{self.status // 100}xx"


@dataclass
class ParseStats:
    """Honest bookkeeping for a run: nothing is silently dropped."""

    total_lines: int = 0
    parsed: int = 0
    unparsed: int = 0
    blank: int = 0
    decode_errors: int = 0
    unparsed_samples: list = field(default_factory=list)

    def note_unparsed(self, line: str, keep: int = 5) -> None:
        self.unparsed += 1
        if len(self.unparsed_samples) < keep:
            self.unparsed_samples.append(line.rstrip("\n")[:200])

    @property
    def parse_rate(self) -> float:
        counted = self.parsed + self.unparsed
        return (self.parsed / counted * 100.0) if counted else 100.0
