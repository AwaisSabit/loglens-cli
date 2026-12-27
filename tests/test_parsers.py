import pytest

from loglens.models import LogRecord, ParseStats, normalise_level
from loglens.parsers import (
    detect_format,
    parse_access_log,
    parse_generic,
    parse_json_log,
    parse_line,
    parse_python_log,
    parse_timestamp_value,
)
from loglens.paths import normalise_path, strip_query

COMBINED = ('203.0.113.7 - alice [10/Oct/2026:13:55:36 +0500] '
            '"GET /users/42?page=2 HTTP/1.1" 200 2326 '
            '"https://example.com/" "Mozilla/5.0" 0.123')
COMMON = ('198.51.100.9 - - [10/Oct/2026:14:00:00 +0500] '
          '"POST /checkout HTTP/1.1" 500 512')


def test_combined_access_log_fields():
    record = parse_access_log(COMBINED)
    assert record.client_ip == "203.0.113.7"
    assert record.method == "GET"
    assert record.path == "/users/42?page=2"
    assert record.status == 200
    assert record.bytes_sent == 2326
    assert record.user_agent == "Mozilla/5.0"
    assert record.duration_ms == pytest.approx(123.0)
    assert record.timestamp.hour == 13
    assert record.level == "INFO"


def test_common_access_log_without_tail():
    record = parse_access_log(COMMON)
    assert record.status == 500
    assert record.level == "ERROR"
    assert record.user_agent is None
    assert record.duration_ms is None
    assert record.is_error


def test_access_log_dash_bytes_and_status():
    line = ('203.0.113.7 - - [10/Oct/2026:13:55:36 +0500] '
            '"GET / HTTP/1.0" 304 -')
    record = parse_access_log(line)
    assert record.bytes_sent is None
    assert record.status == 304


def test_access_log_rejects_other_text():
    assert parse_access_log("hello world") is None


def test_json_log_flexible_keys():
    record = parse_json_log(
        '{"ts": "2026-10-10T13:55:36+05:00", "severity": "error", '
        '"msg": "boom", "status_code": 503, "url": "/api/orders", '
        '"duration_ms": 812, "ip": "203.0.113.1"}'
    )
    assert record.level == "ERROR"
    assert record.message == "boom"
    assert record.status == 503
    assert record.path == "/api/orders"
    assert record.duration_ms == 812
    assert record.client_ip == "203.0.113.1"


def test_json_log_seconds_duration_converted():
    record = parse_json_log('{"level": "info", "message": "ok", "response_time": 0.25}')
    assert record.duration_ms == pytest.approx(250.0)


def test_json_log_level_inferred_from_status():
    record = parse_json_log('{"message": "x", "status": 502}')
    assert record.level == "ERROR"


def test_json_log_epoch_millis_timestamp():
    record = parse_json_log('{"ts": 1760000000000, "message": "x"}')
    assert record.timestamp is not None
    assert record.timestamp.tzinfo is not None


def test_json_log_rejects_non_json():
    assert parse_json_log("not json") is None
    assert parse_json_log('{"broken": ') is None
    assert parse_json_log("[1, 2]") is None


def test_python_logging_format():
    record = parse_python_log("2026-10-10 13:55:36,123 ERROR app.worker: database is down")
    assert record.level == "ERROR"
    assert record.message == "database is down"
    assert record.extra["logger"] == "app.worker"
    assert record.timestamp.tzinfo is not None  # naive treated as UTC


def test_python_logging_bracketed_level():
    record = parse_python_log("2026-10-10 13:55:36 [WARNING] app.db - slow query")
    assert record.level == "WARNING"
    assert "slow query" in record.message


def test_generic_fallback():
    record = parse_generic("[2026-10-10T13:55:36] WARN disk almost full")
    assert record.level == "WARNING"
    assert record.message == "disk almost full"


def test_parse_line_dispatch_and_unparsed():
    assert parse_line(COMBINED).status == 200
    assert parse_line('{"level": "info", "message": "hi"}').message == "hi"
    assert parse_line("total garbage") is None
    assert parse_line("   ") is None


def test_detect_format():
    assert detect_format([COMBINED, COMMON]) == "access"
    assert detect_format(['{"message": "x"}']) == "json"
    assert detect_format(["junk", "more junk"]) == "unknown"


@pytest.mark.parametrize("value,expected", [
    ("2026-10-10T13:55:36Z", 13),
    ("2026-10-10 13:55:36", 13),
    ("2026-10-10 13:55:36,500", 13),
])
def test_parse_timestamp_formats(value, expected):
    assert parse_timestamp_value(value).hour == expected


def test_parse_timestamp_bad_value():
    assert parse_timestamp_value("next tuesday-ish") is None
    assert parse_timestamp_value(None) is None


@pytest.mark.parametrize("value,expected", [
    ("warn", "WARNING"), ("FATAL", "CRITICAL"), ("err", "ERROR"),
    (3, "ERROR"), (4, "WARNING"), (6, "INFO"), (None, None), ("", None),
])
def test_normalise_level(value, expected):
    assert normalise_level(value) == expected


def test_record_is_error_rules():
    assert LogRecord(status=500).is_error
    assert LogRecord(level="CRITICAL").is_error
    assert not LogRecord(status=404, level="INFO").is_error
    assert LogRecord(status=404).status_class == "4xx"
    assert LogRecord().status_class is None


def test_parse_stats_rate_and_samples():
    stats = ParseStats(total_lines=10, parsed=8)
    stats.note_unparsed("junk one")
    stats.note_unparsed("junk two")
    assert stats.unparsed == 2
    assert stats.parse_rate == pytest.approx(80.0)
    assert stats.unparsed_samples == ["junk one", "junk two"]


@pytest.mark.parametrize("path,expected", [
    ("/users/123", "/users/:id"),
    ("/users/123/orders/9", "/users/:id/orders/:id"),
    ("/products?page=2", "/products"),
    ("/items/550e8400-e29b-41d4-a716-446655440000", "/items/:id"),
    ("/about", "/about"),
    ("/", "/"),
])
def test_normalise_path(path, expected):
    assert normalise_path(path) == expected


def test_strip_query():
    assert strip_query("/a/b?x=1#top") == "/a/b"
    assert strip_query(None) is None
