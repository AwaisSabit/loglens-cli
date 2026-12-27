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


def errors_report(records, top: int = 10) -> dict:
    """Top error messages and paths, with first/last seen per message."""
    errors = [r for r in records if r.is_error]
    grouped: dict[str, list] = defaultdict(list)
    for record in errors:
        key = (record.message or "(no message)").strip()[:160]
        grouped[key].append(record)
    ranked = sorted(grouped.items(), key=lambda item: -len(item[1]))[:top]
    rows = []
    detail = []
    for message, group in ranked:
        first, last = _time_range(group)
        rows.append([len(group), message, _iso(first) or "-", _iso(last) or "-"])
        detail.append({
            "message": message, "count": len(group),
            "first_seen": _iso(first), "last_seen": _iso(last),
        })
    return {
        "title": "Errors",
        "total_errors": len(errors),
        "error_rate_pct": round(error_rate(records), 2),
        "top_messages": detail,
        "top_error_paths": [
            {"path": path, "count": count}
            for path, count in top_counts(
                (normalise_path(r.path) for r in errors), top)
        ],
        "top_error_statuses": [
            {"status": status, "count": count}
            for status, count in top_counts((r.status for r in errors), top)
        ],
        "columns": ["Count", "Message", "First seen", "Last seen"],
        "rows": rows,
    }


def _bucket_key(moment, granularity: str) -> str:
    if granularity == "day":
        return moment.strftime("%Y-%m-%d")
    if granularity == "minute":
        return moment.strftime("%Y-%m-%d %H:%M")
    return moment.strftime("%Y-%m-%d %H:00")


def traffic_report(records, top: int = 10, granularity: str = "hour",
                   normalise: bool = True) -> dict:
    buckets = Counter(
        _bucket_key(r.timestamp, granularity) for r in records if r.timestamp
    )
    series = sorted(buckets.items())
    path_of = normalise_path if normalise else strip_query
    total_bytes = sum(r.bytes_sent or 0 for r in records)
    return {
        "title": "Traffic",
        "granularity": granularity,
        "total_records": len(records),
        "total_bytes": total_bytes,
        "total_bytes_human": human_bytes(total_bytes),
        "per_period": [{"period": label, "count": count} for label, count in series],
        "top_paths": [
            {"path": path, "count": count}
            for path, count in top_counts((path_of(r.path) for r in records), top)
        ],
        "top_ips": [
            {"ip": ip, "count": count}
            for ip, count in top_counts((r.client_ip for r in records), top)
        ],
        "top_user_agents": [
            {"user_agent": ua, "count": count}
            for ua, count in top_counts((r.user_agent for r in records), top)
        ],
        "columns": ["Period", "Requests", ""],
        "rows": [[label, count, ""] for label, count in series],
        "bar": True,
    }


def slow_report(records, top: int = 10, min_count: int = 1,
                normalise: bool = True) -> dict:
    """Slowest endpoints by p95, with avg/p50/p99/max and counts.

    Endpoints need at least ``min_count`` timed requests so a single
    freak request does not top the list unless the user asks for it.
    """
    grouped: dict[str, list[float]] = defaultdict(list)
    path_of = normalise_path if normalise else strip_query
    for record in records:
        if record.duration_ms is None or not record.path:
            continue
        grouped[path_of(record.path)].append(record.duration_ms)
    entries = []
    for path, durations in grouped.items():
        if len(durations) < min_count:
            continue
        entries.append({
            "path": path,
            "count": len(durations),
            "avg_ms": round(mean(durations), 1),
            "p50_ms": round(percentile(durations, 50), 1),
            "p95_ms": round(percentile(durations, 95), 1),
            "p99_ms": round(percentile(durations, 99), 1),
            "max_ms": round(max(durations), 1),
        })
    entries.sort(key=lambda e: (-e["p95_ms"], -e["count"]))
    entries = entries[:top]
    return {
        "title": "Slowest endpoints (by p95)",
        "timed_records": sum(len(v) for v in grouped.values()),
        "endpoints": entries,
        "columns": ["Path", "Count", "Avg ms", "p50 ms", "p95 ms", "p99 ms", "Max ms"],
        "rows": [[e["path"], e["count"], e["avg_ms"], e["p50_ms"],
                  e["p95_ms"], e["p99_ms"], e["max_ms"]] for e in entries],
    }


def timeline_report(records, top: int = 10) -> dict:
    """Busiest minute and the longest quiet gaps between records."""
    stamps = sorted(r.timestamp for r in records if r.timestamp)
    per_minute = Counter(_bucket_key(s, "minute") for s in stamps)
    busiest = per_minute.most_common(1)
    gaps = []
    for earlier, later in zip(stamps, stamps[1:]):
        seconds = (later - earlier).total_seconds()
        if seconds > 0:
            gaps.append({
                "from": _iso(earlier), "to": _iso(later),
                "seconds": int(seconds),
                "human": str(timedelta(seconds=int(seconds))),
            })
    gaps.sort(key=lambda g: -g["seconds"])
    return {
        "title": "Timeline",
        "first_seen": _iso(stamps[0]) if stamps else None,
        "last_seen": _iso(stamps[-1]) if stamps else None,
        "busiest_minute": (
            {"minute": busiest[0][0], "count": busiest[0][1]} if busiest else None
        ),
        "quiet_gaps": gaps[:top],
        "columns": ["Quiet from", "Quiet until", "Gap"],
        "rows": [[g["from"], g["to"], g["human"]] for g in gaps[:top]],
    }


def anomalies_report(records, window: int = 6, factor: float = 3.0) -> dict:
    """Hourly traffic and error spikes versus a rolling baseline.

    A spike is an hour at least ``factor`` times the mean of the
    previous ``window`` hours (and at least 5 events), so the rule is
    plain enough to explain in one sentence and tune from the CLI.
    """
    traffic = Counter()
    errors = Counter()
    for record in records:
        if not record.timestamp:
            continue
        hour = _bucket_key(record.timestamp, "hour")
        traffic[hour] += 1
        if record.is_error:
            errors[hour] += 1
    hours = sorted(traffic)
    traffic_series = [(h, traffic[h]) for h in hours]
    error_series = [(h, errors.get(h, 0)) for h in hours]
    traffic_spikes = find_spikes(traffic_series, window, factor, minimum=5)
    error_spikes = find_spikes(error_series, window, factor, minimum=5)
    rows = (
        [["traffic", s["label"], s["value"], s["baseline"], f'{s["multiple"]}x']
         for s in traffic_spikes]
        + [["errors", s["label"], s["value"], s["baseline"], f'{s["multiple"]}x']
           for s in error_spikes]
    )
    return {
        "title": "Anomalies",
        "rule": (f"an hour at least {factor}x the mean of the previous "
                 f"{window} hours, and at least 5 events"),
        "traffic_spikes": traffic_spikes,
        "error_spikes": error_spikes,
        "columns": ["Kind", "Hour", "Value", "Baseline mean", "Multiple"],
        "rows": rows,
    }
