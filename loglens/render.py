"""Render a report dict as a table, JSON, CSV, or Markdown."""

from __future__ import annotations

import csv
import io
import json

_BOLD = "\033[1m"
_RESET = "\033[0m"


def bar_chart(rows, width: int = 40) -> list[str]:
    """Text bars for (label, count) rows, scaled to the largest count."""
    if not rows:
        return []
    peak = max(count for _, count in rows) or 1
    lines = []
    for label, count in rows:
        filled = max(1, round(count / peak * width)) if count else 0
        lines.append(f"{label}  {'█' * filled} {count}")
    return lines


def _table(columns, rows) -> str:
    text_rows = [[str(cell) for cell in row] for row in rows]
    widths = [len(str(col)) for col in columns]
    for row in text_rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    def fmt(cells):
        return "  ".join(str(c).ljust(widths[i]) for i, c in enumerate(cells)).rstrip()
    lines = [fmt(columns), fmt(["-" * w for w in widths])]
    lines.extend(fmt(row) for row in text_rows)
    return "\n".join(lines)


def render_text(report: dict, colour: bool = False) -> str:
    title = report.get("title", "Report")
    heading = f"{_BOLD}{title}{_RESET}" if colour else title
    parts = [heading, "=" * len(title)]
    rows = report.get("rows") or []
    if report.get("bar") and rows:
        parts.extend(bar_chart([(r[0], r[1]) for r in rows]))
    elif rows:
        parts.append(_table(report["columns"], rows))
    else:
        parts.append("(no data)")
    for key in ("top_paths", "top_ips", "top_user_agents", "top_error_paths"):
        entries = report.get(key)
        if entries:
            label = key.replace("_", " ").title()
            parts.append("")
            parts.append(label)
            parts.append("-" * len(label))
            for entry in entries:
                name = next(v for k, v in entry.items() if k != "count")
                parts.append(f"{entry['count']:>6}  {name}")
    if report.get("rule"):
        parts.append("")
        parts.append(f"Rule: {report['rule']}")
    if report.get("unparsed_samples"):
        parts.append("")
        parts.append("Sample unparsed lines:")
        parts.extend(f"  {line}" for line in report["unparsed_samples"])
    return "\n".join(parts) + "\n"


def render_json(report: dict) -> str:
    payload = {k: v for k, v in report.items() if k not in ("rows", "columns", "bar")}
    return json.dumps(payload, indent=2, default=str) + "\n"


def render_csv(report: dict) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(report.get("columns") or [])
    writer.writerows(report.get("rows") or [])
    return buffer.getvalue()


def render_markdown(report: dict) -> str:
    columns = report.get("columns") or []
    lines = [f"## {report.get('title', 'Report')}", ""]
    if columns:
        lines.append("| " + " | ".join(str(c) for c in columns) + " |")
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for row in report.get("rows") or []:
            cells = [str(c).replace("|", "\\|") for c in row]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def render(report: dict, fmt: str = "table", colour: bool = False) -> str:
    if fmt == "json":
        return render_json(report)
    if fmt == "csv":
        return render_csv(report)
    if fmt == "markdown":
        return render_markdown(report)
    return render_text(report, colour=colour)
