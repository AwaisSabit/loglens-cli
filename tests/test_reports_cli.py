import json
from datetime import datetime, timedelta, timezone

import pytest

from loglens.cli import main
from loglens.config import ConfigError, load_config
from loglens.models import LogRecord, ParseStats
from loglens.reader import load_records
from loglens.render import bar_chart, render
from loglens.reports import (
    anomalies_report,
    errors_report,
    slow_report,
    status_report,
    summary_report,
    timeline_report,
    traffic_report,
)
from loglens.sample import generate_access_lines, generate_json_lines, write_samples

BASE = datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc)


def rec(minutes=0, **kwargs):
    base = dict(timestamp=BASE + timedelta(minutes=minutes), level="INFO",
                method="GET", path="/products", status=200, bytes_sent=100,
                duration_ms=50.0, client_ip="203.0.113.7",
                user_agent="curl/8.5.0", message="GET /products")
    base.update(kwargs)
    return LogRecord(**base)


def sample_records():
    return [
        rec(0), rec(5), rec(10, path="/users/1"), rec(15, path="/users/2"),
        rec(20, status=404, message="GET /missing", path="/missing"),
        rec(25, status=500, level="ERROR", message="database down", path="/api/orders"),
        rec(30, status=500, level="ERROR", message="database down", path="/api/orders"),
        rec(70, path="/reports/export", duration_ms=3000.0),
        rec(75, path="/reports/export", duration_ms=3200.0),
        rec(80, path="/reports/export", duration_ms=3400.0),
    ]


def test_summary_numbers_add_up():
    records = sample_records()
    stats = ParseStats(total_lines=12, parsed=10)
    stats.note_unparsed("junk")
    stats.blank = 1
    report = summary_report(records, stats)
    assert report["records"] == 10
    assert report["errors"] == 2
    assert report["error_rate_pct"] == pytest.approx(20.0)
    assert sum(report["status_classes"].values()) == 10
    assert sum(report["levels"].values()) == 10
    assert report["unparsed"] == 1
    assert report["total_bytes"] == 1000


def test_summary_empty():
    report = summary_report([], ParseStats())
    assert report["records"] == 0
    assert report["error_rate_pct"] == 0.0
    assert report["first_seen"] is None


def test_status_report_shares():
    report = status_report(sample_records())
    assert report["total_with_status"] == 10
    shares = {row[0]: row[2] for row in report["rows"]}
    assert shares[200] == "70.0%"
    assert shares[500] == "20.0%"


def test_errors_report_groups_messages():
    report = errors_report(sample_records())
    assert report["total_errors"] == 2
    assert report["top_messages"][0]["message"] == "database down"
    assert report["top_messages"][0]["count"] == 2
    assert report["top_messages"][0]["first_seen"] < report["top_messages"][0]["last_seen"]
    assert report["top_error_paths"][0] == {"path": "/api/orders", "count": 2}


def test_traffic_report_buckets_and_tops():
    report = traffic_report(sample_records(), top=3)
    assert sum(p["count"] for p in report["per_period"]) == 10
    paths = {entry["path"]: entry["count"] for entry in report["top_paths"]}
    assert paths["/users/:id"] == 2  # grouped, not two separate rows
    assert report["top_ips"][0]["count"] == 10


def test_slow_report_ranks_by_p95():
    report = slow_report(sample_records(), min_count=3)
    assert report["endpoints"][0]["path"] == "/reports/export"
    assert report["endpoints"][0]["p95_ms"] == 3400.0
    assert report["endpoints"][0]["count"] == 3


def test_slow_report_min_count_filters():
    report = slow_report(sample_records(), min_count=4)
    assert all(e["count"] >= 4 for e in report["endpoints"])


def test_timeline_busiest_and_gaps():
    report = timeline_report(sample_records())
    assert report["busiest_minute"]["count"] == 1
    assert report["quiet_gaps"][0]["seconds"] == 40 * 60


def test_anomalies_finds_error_spike():
    records = [rec(i * 10) for i in range(36)]  # six quiet hours
    records += [rec(360 + i, status=500, level="ERROR", message="boom")
                for i in range(12)]
    report = anomalies_report(records, window=6, factor=3.0)
    assert report["error_spikes"]
    assert "3.0x" in report["rule"]


def test_render_formats():
    report = status_report(sample_records())
    assert "Status codes" in render(report, "table")
    payload = json.loads(render(report, "json"))
    assert payload["total_with_status"] == 10
    assert "rows" not in payload
    assert render(report, "csv").splitlines()[0] == "Status,Count,Share"
    markdown = render(report, "markdown")
    assert markdown.startswith("## Status codes")
    assert "| 200 | 7 | 70.0% |" in markdown


def test_bar_chart_scales():
    lines = bar_chart([("a", 10), ("b", 5)], width=10)
    assert lines[0].count("█") == 10
    assert lines[1].count("█") == 5
    assert bar_chart([]) == []


def test_sample_generation_is_deterministic():
    assert generate_access_lines(50, seed=7) == generate_access_lines(50, seed=7)
    assert generate_access_lines(50, seed=7) != generate_access_lines(50, seed=8)
    assert len(generate_json_lines(20, seed=7)) == 20


def test_sample_files_parse_almost_fully(tmp_path):
    written = write_samples(tmp_path, seed=42)
    records, stats = load_records(written)
    assert stats.parsed == 1600
    assert stats.unparsed == 2  # the two deliberate junk lines, counted
    assert len(records) == 1600


def test_cli_summary_and_formats(tmp_path, capsys):
    written = write_samples(tmp_path, seed=42)
    assert main(["summary", written[0]]) == 0
    assert "Records analysed" in capsys.readouterr().out
    assert main(["summary", written[0], "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["records"] == 1200
    assert payload["unparsed"] == 2
    assert sum(payload["status_classes"].values()) == 1200


@pytest.mark.parametrize("command", ["status", "errors", "traffic", "slow",
                                     "timeline", "anomalies"])
def test_cli_every_report_command(tmp_path, capsys, command):
    written = write_samples(tmp_path, seed=42)
    assert main([command, written[0], "--top", "3"]) == 0
    assert capsys.readouterr().out.strip()


def test_cli_filters_and_output_file(tmp_path, capsys):
    written = write_samples(tmp_path, seed=42)
    out = tmp_path / "report.md"
    code = main(["errors", written[0], "--status", "5xx",
                 "--format", "markdown", "--output", str(out)])
    assert code == 0
    assert out.read_text(encoding="utf-8").startswith("## Errors")


def test_cli_fail_on_error_rate_exit_code(tmp_path, capsys):
    written = write_samples(tmp_path, seed=42)
    assert main(["summary", written[0], "--fail-on-error-rate", "1"]) == 2
    assert main(["summary", written[0], "--fail-on-error-rate", "50"]) == 0


def test_cli_missing_file_and_bad_filter(tmp_path, capsys):
    assert main(["summary", str(tmp_path / "nope.log")]) == 1
    written = write_samples(tmp_path, seed=42)
    assert main(["summary", written[0], "--status", "banana"]) == 1
    assert main(["summary", written[0], "--since", "whenever"]) == 1


def test_cli_no_command_shows_help(capsys):
    assert main([]) == 1
    assert "loglens" in capsys.readouterr().out


def test_cli_sample_command(tmp_path, capsys):
    target = tmp_path / "demo"
    assert main(["sample", str(target), "--seed", "3"]) == 0
    assert (target / "access.log").exists()
    assert (target / "app.jsonl").exists()


def test_cli_mixed_formats_one_run(tmp_path, capsys):
    written = write_samples(tmp_path, seed=42)
    assert main(["summary", written[0], written[1], "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["records"] == 1600


def test_config_defaults_and_errors(tmp_path):
    config = tmp_path / "loglens.toml"
    config.write_text('[loglens]\ntop = 3\nformat = "json"\n', encoding="utf-8")
    assert load_config(str(config)) == {"top": 3, "format": "json"}
    config.write_text('[loglens]\nnope = 1\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(str(config))
    with pytest.raises(ConfigError):
        load_config(str(tmp_path / "missing.toml"))
