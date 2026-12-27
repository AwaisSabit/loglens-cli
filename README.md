# LogLens

A fast, dependency-free command line log analyser. Point it at Apache/Nginx
access logs, JSON-lines application logs, or Python logging output and get
clear answers about errors, traffic, slow endpoints, and spikes — without
installing anything beyond Python itself.

Built as part of a 30-day portfolio challenge, Nov–Dec 2026.

## Quick start

No install needed from a checkout:

```bash
python3 -m loglens sample sample-logs     # write realistic sample logs
python3 -m loglens summary sample-logs/access.log
python3 -m loglens errors  sample-logs/access.log --top 5
python3 -m loglens slow    sample-logs/access.log
```

Or install it properly to get the `loglens` command:

```bash
pip install .
loglens summary /var/log/nginx/access.log
```

## What it reads

Formats are auto-detected per line, so one run can mix files of different
kinds:

- **Apache/Nginx combined and common access logs**, including an optional
  trailing request-time field (seconds), which powers the `slow` report.
- **JSON-lines logs** with flexible key names (`timestamp`/`time`/`ts`,
  `level`/`severity`, `message`/`msg`, `status`/`status_code`,
  `path`/`url`, `duration_ms`/`response_time`, and more).
- **Python logging** default format (`2026-10-10 13:55:36,123 ERROR app: ...`).
- **Generic** `timestamp LEVEL message` lines as a fallback.

Input streams line by line, so large files are fine. Multiple files, stdin
(`-`), and gzip files (`.gz`) are supported:

```bash
loglens summary access.log access.log.1.gz
zcat access.log.gz | loglens traffic -
```

Lines that match no format are **counted and reported**, never silently
dropped; add `--show-unparsed` to see samples. Bad UTF-8 bytes are replaced
and counted too. Naive timestamps are treated as UTC so mixed-format runs
compare correctly.

## Commands

| Command | What it shows |
| --- | --- |
| `summary` | Totals, time range, error rate, status classes, levels, bytes |
| `status` | Status-code breakdown with percentage shares |
| `errors` | Top error messages and paths, first/last seen |
| `traffic` | Requests per hour/day/minute with a text bar chart, top paths, IPs, user agents |
| `slow` | Slowest endpoints by p95, with avg/p50/p99/max and counts |
| `timeline` | Busiest minute and the longest quiet gaps |
| `anomalies` | Traffic/error spikes versus a rolling baseline |
| `sample` | Write deterministic sample logs to try everything instantly |

Paths are grouped into routes by default (`/users/123` → `/users/:id`, query
strings stripped); use `--exact-paths` on `traffic`/`slow` to turn that off.

## Filters (every report command)

```bash
loglens errors access.log --since 7d --status 5xx
loglens traffic access.log --since "2026-10-10 09:00" --until "2026-10-10 17:00"
loglens slow access.log --path /api --min-duration 500
loglens summary app.jsonl --level ERROR,CRITICAL --search timeout
```

- `--since` / `--until`: ISO dates/datetimes, or shorthand `30m`, `2h`, `7d`, `1w`.
  Naive times are treated as UTC; add an offset for local time, e.g.
  `--since "2026-10-10T11:00:00+05:00"`
- `--level`: comma-separated levels, e.g. `ERROR,CRITICAL`
- `--status`: exact (`404`), class (`5xx`), range (`500-599`), or a comma list
- `--path`, `--path-regex`, `--method`, `--ip`, `--search`, `--min-duration`

## Output

```bash
loglens summary access.log --format json
loglens traffic access.log --format csv --output traffic.csv
loglens errors access.log --format markdown --top 20
```

Formats: `table` (default, colour only on a TTY; `--no-colour` to disable),
`json`, `csv`, `markdown`. `--output FILE` writes to a file instead of
stdout. Every format renders the same underlying numbers.

**Exit codes:** `0` success, `1` usage/input error, `2` when
`--fail-on-error-rate PCT` is breached — handy as a CI gate:

```bash
loglens summary access.log --fail-on-error-rate 2 || echo "error rate too high"
```

## Config file

Optional defaults in `loglens.toml` (or `--config FILE`); flags always win:

```toml
[loglens]
top = 20
format = "json"
no_colour = true
```

## How anomalies work

An hour is flagged when it is at least 3× the mean of the previous 6 hours
and has at least 5 events, so a quiet hour going from 1 to 4 requests is not
called an incident. Tune with `--window` and `--factor`. The rule is printed
with every anomalies report.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install pytest
.venv/bin/pytest
```

The tool itself uses only the Python standard library (3.10+; config files
need 3.11+ for `tomllib`). Tests cover parsers, filters, percentiles, spike
detection, the streaming reader, every report, rendering, config, and the
CLI end to end, including empty files, all-unparsed files, missing files,
bad dates, gzip, stdin, and mixed formats in one run.

Small example logs live in `examples/`; `loglens sample` generates larger
deterministic ones (same seed, same files) with an incident hour, slow
endpoints, and a traffic spike built in.

## Honest limits

- Reports aggregate the filtered records in memory after streaming them in;
  parsing is line-by-line, but a `summary` over tens of millions of records
  will still use RAM proportional to the record count.
- The generic fallback needs a timestamp and a level word; free-form logs
  without either are counted as unparsed rather than guessed at.
- JSON duration fields without an `_ms` suffix and under 60 are treated as
  seconds (the Nginx/Gunicorn convention); a genuine 30 ms value stored as
  plain `duration` would be read as 30 seconds.
- Anomaly detection is a plain rolling-baseline rule, not a statistical
  model; it is meant to point at hours worth a human look.
- No live tailing/follow mode and no chart images — text bars only.

## License

MIT. See [LICENSE](LICENSE).
