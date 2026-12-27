"""Report builders. Each returns a plain dict so every output format
(table, JSON, CSV, Markdown) renders exactly the same numbers."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from .paths import normalise_path, strip_query
from .stats import error_rate, find_spikes, human_bytes, mean, percentile, top_counts


def _time_range(records):
    stamps = [r.timestamp for r in records if r.timestamp]
    if not stamps:
        return None, None
    return min(stamps), max(stamps)


def _iso(moment):
    return moment.isoformat(sep=" ") if moment else None


def summary_report(records, stats, top: int = 10) -> dict:
    first, last = _time_range(records)
    classes = Counter(r.status_class for r in records if r.status_class)
    levels = Counter(r.level for r in records if r.level)
    methods = Counter(r.method for r in records if r.method)
    durations = [r.duration_ms for r in records if r.duration_ms is not None]
    total_bytes = sum(r.bytes_sent or 0 for r in records)
    errors = sum(1 for r in records if r.is_error)
    return {
        "title": "Summary",
        "records": len(records),
        "total_lines": stats.total_lines,
        "parsed": stats.parsed,
        "unparsed": stats.unparsed,
        "blank_lines": stats.blank,
        "decode_errors": stats.decode_errors,
        "parse_rate_pct": round(stats.parse_rate, 1),
        "first_seen": _iso(first),
        "last_seen": _iso(last),
        "errors": errors,
        "error_rate_pct": round(error_rate(records), 2),
        "status_classes": dict(sorted(classes.items())),
        "levels": dict(levels.most_common()),
        "methods": dict(methods.most_common()),
        "unique_ips": len({r.client_ip for r in records if r.client_ip}),
        "unique_paths": len({strip_query(r.path) for r in records if r.path}),
        "total_bytes": total_bytes,
        "total_bytes_human": human_bytes(total_bytes),
        "avg_duration_ms": round(mean(durations), 1) if durations else None,
        "p95_duration_ms": percentile(durations, 95),
        "unparsed_samples": stats.unparsed_samples,
        "rows": [
            ["Records analysed", len(records)],
            ["Lines read", stats.total_lines],
            ["Unparsed lines", stats.unparsed],
            ["Parse rate", f"{stats.parse_rate:.1f}%"],
            ["Time range", f"{_iso(first) or '-'}  to  {_iso(last) or '-'}"],
            ["Errors (5xx / ERROR+)", errors],
            ["Error rate", f"{error_rate(records):.2f}%"],
            ["Unique client IPs", len({r.client_ip for r in records if r.client_ip})],
            ["Bytes served", human_bytes(total_bytes)],
        ],
        "columns": ["Metric", "Value"],
    }


def status_report(records, top: int = 10) -> dict:
    counts = Counter(r.status for r in records if r.status is not None)
    total = sum(counts.values())
    rows = [
        [status, count, f"{count / total * 100:.1f}%" if total else "0.0%"]
        for status, count in sorted(counts.items())
    ]
    classes = Counter(r.status_class for r in records if r.status_class)
    return {
        "title": "Status codes",
        "total_with_status": total,
        "without_status": len(records) - total,
        "by_class": dict(sorted(classes.items())),
        "columns": ["Status", "Count", "Share"],
        "rows": rows,
    }
