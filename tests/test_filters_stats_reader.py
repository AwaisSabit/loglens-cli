import gzip
import io
import sys
from datetime import datetime, timedelta, timezone

import pytest

from loglens.filters import FilterError, FilterSpec, StatusMatcher, parse_when
from loglens.models import LogRecord, ParseStats
from loglens.reader import InputError, load_records
from loglens.stats import error_rate, find_spikes, human_bytes, human_ms, percentile, top_counts

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)


def test_parse_when_iso_and_date():
    assert parse_when("2026-10-10").day == 10
    assert parse_when("2026-10-10 13:30").hour == 13
    assert parse_when("2026-10-10T13:30:00+05:00").utcoffset() == timedelta(hours=5)


@pytest.mark.parametrize("text,delta", [
    ("30m", timedelta(minutes=30)), ("2h", timedelta(hours=2)),
    ("7d", timedelta(days=7)), ("1w", timedelta(weeks=1)),
])
def test_parse_when_relative(text, delta):
    assert parse_when(text, now=NOW) == NOW - delta


def test_parse_when_bad():
    with pytest.raises(FilterError):
        parse_when("last friday-ish")


@pytest.mark.parametrize("spec,status,expected", [
    ("404", 404, True), ("404", 200, False),
    ("5xx", 503, True), ("5xx", 404, False),
    ("500-599", 500, True), ("500-599", 499, False),
    ("404,5xx", 502, True), ("404,5xx", 301, False),
    ("5xx", None, False),
])
def test_status_matcher(spec, status, expected):
    assert StatusMatcher(spec).matches(status) is expected


@pytest.mark.parametrize("spec", ["abc", "599-500", "6xx", ""])
def test_status_matcher_bad(spec):
    with pytest.raises(FilterError):
        StatusMatcher(spec)


def _record(**kwargs):
    base = dict(timestamp=NOW, level="INFO", method="GET", path="/products",
                status=200, client_ip="203.0.113.7", message="ok", duration_ms=50)
    base.update(kwargs)
    return LogRecord(**base)


def test_filter_since_until():
    spec = FilterSpec.from_options(since="2026-10-10 11:00", until="2026-10-10 13:00")
    assert spec.matches(_record())
    assert not spec.matches(_record(timestamp=NOW - timedelta(hours=2)))
    assert not spec.matches(_record(timestamp=None))


def test_filter_since_after_until_rejected():
    with pytest.raises(FilterError):
        FilterSpec.from_options(since="2026-10-11", until="2026-10-10")


def test_filter_level_status_method_ip():
    spec = FilterSpec.from_options(level="ERROR,CRITICAL", status="5xx",
                                   method="post", ip="203.0.113.7")
    assert spec.matches(_record(level="ERROR", status=500, method="POST"))
    assert not spec.matches(_record(level="ERROR", status=500, method="GET"))
    assert not spec.matches(_record(level="INFO", status=500, method="POST"))


def test_filter_path_search_duration():
    spec = FilterSpec.from_options(path="/api", search="timeout", min_duration=100)
    good = _record(path="/api/orders", message="gateway timeout", duration_ms=250)
    assert spec.matches(good)
    assert not spec.matches(_record(path="/api/orders", message="ok", duration_ms=250))
    assert not spec.matches(_record(path="/api/orders", message="timeout", duration_ms=20))
    assert not spec.matches(_record(path="/api/orders", message="timeout", duration_ms=None))


def test_filter_path_regex_and_bad_regex():
    spec = FilterSpec.from_options(path_regex=r"^/users/\d+$")
    assert spec.matches(_record(path="/users/42"))
    assert not spec.matches(_record(path="/users/abc"))
    with pytest.raises(FilterError):
        FilterSpec.from_options(path_regex="([")


def test_percentile_nearest_rank():
    values = list(range(1, 101))
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 95
    assert percentile(values, 99) == 99
    assert percentile(values, 100) == 100
    assert percentile([7], 95) == 7
    assert percentile([], 95) is None
    with pytest.raises(ValueError):
        percentile(values, 0)


def test_error_rate():
    records = [_record(status=200), _record(status=500),
               _record(status=404), _record(level="ERROR", status=None)]
    assert error_rate(records) == pytest.approx(50.0)
    assert error_rate([]) == 0.0


def test_top_counts_skips_empty():
    assert top_counts(["/a", "/a", "/b", None, "", "-"], 2) == [("/a", 2), ("/b", 1)]


def test_human_units():
    assert human_bytes(512) == "512 B"
    assert human_bytes(2048) == "2.0 KB"
    assert human_bytes(None) == "-"
    assert human_ms(250) == "250 ms"
    assert human_ms(2500) == "2.50 s"
    assert human_ms(None) == "-"


def test_find_spikes_flags_jump_not_noise():
    series = [("h1", 10), ("h2", 11), ("h3", 9), ("h4", 60)]
    spikes = find_spikes(series, window=3, factor=3.0, minimum=5)
    assert len(spikes) == 1
    assert spikes[0]["label"] == "h4"
    quiet = [("h1", 1), ("h2", 4)]
    assert find_spikes(quiet, factor=3.0, minimum=5) == []
    assert find_spikes([("h1", 100)]) == []  # no baseline


ACCESS = ('203.0.113.7 - - [10/Oct/2026:13:55:36 +0500] '
          '"GET / HTTP/1.1" 200 100 "-" "curl/8.5.0" 0.010\n')


def test_reader_counts_unparsed_and_blank(tmp_path):
    path = tmp_path / "a.log"
    path.write_text(ACCESS + "\nnot a log line\n" + ACCESS, encoding="utf-8")
    records, stats = load_records([str(path)])
    assert len(records) == 2
    assert stats.total_lines == 4
    assert stats.blank == 1
    assert stats.unparsed == 1
    assert stats.unparsed_samples == ["not a log line"]
    assert records[0].source == str(path)
    assert records[0].line_no == 1


def test_reader_gzip_and_multiple_files(tmp_path):
    plain = tmp_path / "a.log"
    plain.write_text(ACCESS, encoding="utf-8")
    zipped = tmp_path / "b.log.gz"
    with gzip.open(zipped, "wt", encoding="utf-8") as handle:
        handle.write(ACCESS * 2)
    records, stats = load_records([str(plain), str(zipped)])
    assert len(records) == 3
    assert stats.parsed == 3


def test_reader_stdin(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(ACCESS.encode())))
    records, _ = load_records(["-"])
    assert len(records) == 1
    assert records[0].source == "<stdin>"


def test_reader_bad_encoding_counted(tmp_path):
    path = tmp_path / "bad.log"
    path.write_bytes(ACCESS.encode() + b"\xff\xfe broken bytes\n")
    records, stats = load_records([str(path)])
    assert len(records) == 1
    assert stats.decode_errors == 1
    assert stats.unparsed == 1


def test_reader_missing_file(tmp_path):
    with pytest.raises(InputError):
        load_records([str(tmp_path / "nope.log")])


def test_reader_empty_file(tmp_path):
    path = tmp_path / "empty.log"
    path.write_text("", encoding="utf-8")
    records, stats = load_records([str(path)])
    assert records == []
    assert stats.total_lines == 0
    assert stats.parse_rate == 100.0
