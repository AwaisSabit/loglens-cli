"""Record filters shared by every subcommand."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .models import normalise_level
from .parsers import parse_timestamp_value


class FilterError(ValueError):
    """A filter value the user typed could not be understood."""


def parse_when(text: str, now: datetime | None = None) -> datetime:
    """Parse a --since/--until value.

    Accepts ISO dates and datetimes (``2026-10-10``, ``2026-10-10 13:00``,
    ``2026-10-10T13:00:00+05:00``) and relative shorthand: ``30m``, ``2h``,
    ``7d``, ``1w`` meaning that long ago.
    """
    if text is None:
        raise FilterError("empty date value")
    value = text.strip()
    relative = re.fullmatch(r"(\d+)\s*([mhdw])", value.lower())
    if relative:
        amount = int(relative.group(1))
        unit = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}[relative.group(2)]
        base = now or datetime.now(timezone.utc)
        return base - timedelta(**{unit: amount})
    parsed = parse_timestamp_value(value)
    if parsed is None:
        # A bare date means midnight at the start of that day.
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            raise FilterError(
                f"could not understand date {text!r}; try 2026-10-10, "
                "'2026-10-10 13:00', or shorthand like 2h / 7d"
            ) from None
    return parsed


def _aware(moment: datetime) -> datetime:
    """Treat naive timestamps as UTC so comparisons never crash."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class StatusMatcher:
    """Matches exact codes (404), classes (5xx) and ranges (500-599)."""

    def __init__(self, spec: str):
        self.spec = spec
        self.exact: set[int] = set()
        self.classes: set[int] = set()
        self.ranges: list[tuple[int, int]] = []
        for part in str(spec).split(","):
            part = part.strip().lower()
            if not part:
                continue
            if re.fullmatch(r"[1-5]xx", part):
                self.classes.add(int(part[0]))
            elif re.fullmatch(r"\d{3}-\d{3}", part):
                low, high = (int(x) for x in part.split("-"))
                if low > high:
                    raise FilterError(f"status range {part!r} starts after it ends")
                self.ranges.append((low, high))
            elif re.fullmatch(r"\d{3}", part):
                self.exact.add(int(part))
            else:
                raise FilterError(
                    f"could not understand status filter {part!r}; "
                    "try 404, 5xx, or 500-599"
                )
        if not (self.exact or self.classes or self.ranges):
            raise FilterError("empty status filter")

    def matches(self, status) -> bool:
        if status is None:
            return False
        if status in self.exact or status // 100 in self.classes:
            return True
        return any(low <= status <= high for low, high in self.ranges)


@dataclass
class FilterSpec:
    since: datetime | None = None
    until: datetime | None = None
    levels: set | None = None
    status: StatusMatcher | None = None
    path_contains: str | None = None
    path_regex: re.Pattern | None = None
    method: str | None = None
    ip: str | None = None
    search: str | None = None
    min_duration_ms: float | None = None

    @classmethod
    def from_options(cls, **options) -> "FilterSpec":
        spec = cls()
        if options.get("since"):
            spec.since = parse_when(options["since"])
        if options.get("until"):
            spec.until = parse_when(options["until"])
        if spec.since and spec.until and _aware(spec.since) > _aware(spec.until):
            raise FilterError("--since is after --until")
        if options.get("level"):
            spec.levels = {normalise_level(x) for x in options["level"].split(",")}
        if options.get("status"):
            spec.status = StatusMatcher(options["status"])
        spec.path_contains = options.get("path")
        if options.get("path_regex"):
            try:
                spec.path_regex = re.compile(options["path_regex"])
            except re.error as exc:
                raise FilterError(f"bad --path-regex: {exc}") from exc
        if options.get("method"):
            spec.method = options["method"].upper()
        spec.ip = options.get("ip")
        spec.search = options.get("search")
        if options.get("min_duration") is not None:
            spec.min_duration_ms = float(options["min_duration"])
        return spec

    def matches(self, record) -> bool:
        if self.since or self.until:
            if record.timestamp is None:
                return False
            moment = _aware(record.timestamp)
            if self.since and moment < _aware(self.since):
                return False
            if self.until and moment > _aware(self.until):
                return False
        if self.levels and record.level not in self.levels:
            return False
        if self.status and not self.status.matches(record.status):
            return False
        if self.path_contains and self.path_contains not in (record.path or ""):
            return False
        if self.path_regex and not self.path_regex.search(record.path or ""):
            return False
        if self.method and (record.method or "").upper() != self.method:
            return False
        if self.ip and record.client_ip != self.ip:
            return False
        if self.search:
            haystack = " ".join(
                str(x) for x in (record.message, record.path, record.raw) if x
            ).lower()
            if self.search.lower() not in haystack:
                return False
        if self.min_duration_ms is not None:
            if record.duration_ms is None or record.duration_ms < self.min_duration_ms:
                return False
        return True


def apply_filters(records, spec: FilterSpec):
    return [r for r in records if spec.matches(r)]
