"""Command line interface for LogLens.

Exit codes: 0 success, 1 usage or input error, 2 when the
--fail-on-error-rate threshold is breached (handy in CI).
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .filters import FilterError, FilterSpec, apply_filters
from .models import ParseStats
from .reader import InputError, load_records
from .render import render
from .reports import errors_report, status_report, summary_report
from .sample import write_samples
from .stats import error_rate


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("files", nargs="+", metavar="FILE",
                        help="log files to read ('-' for stdin, .gz supported)")
    parser.add_argument("--since", metavar="WHEN",
                        help="only records at/after WHEN (2026-10-10, "
                             "'2026-10-10 13:00', or shorthand 2h / 7d)")
    parser.add_argument("--until", metavar="WHEN",
                        help="only records at/before WHEN (same formats as --since)")
    parser.add_argument("--level", metavar="LEVELS",
                        help="comma-separated levels, e.g. ERROR,CRITICAL")
    parser.add_argument("--status", metavar="SPEC",
                        help="status filter: 404, 5xx, 500-599, or a comma list")
    parser.add_argument("--path", metavar="TEXT",
                        help="only paths containing TEXT")
    parser.add_argument("--path-regex", metavar="REGEX",
                        help="only paths matching REGEX")
    parser.add_argument("--method", metavar="METHOD", help="only this HTTP method")
    parser.add_argument("--ip", metavar="ADDRESS", help="only this client IP")
    parser.add_argument("--search", metavar="TEXT",
                        help="only records whose message/path/raw line contains TEXT")
    parser.add_argument("--min-duration", type=float, metavar="MS",
                        help="only records at least MS milliseconds long")
    parser.add_argument("--top", type=int, default=10, metavar="N",
                        help="how many rows top lists show (default 10)")
    parser.add_argument("--format", choices=("table", "json", "csv", "markdown"),
                        default="table", help="output format (default table)")
    parser.add_argument("--output", metavar="FILE",
                        help="write the report to FILE instead of stdout")
    parser.add_argument("--no-colour", action="store_true",
                        help="never colourise output (colour is TTY-only anyway)")
    parser.add_argument("--show-unparsed", action="store_true",
                        help="show sample lines that could not be parsed")
    parser.add_argument("--fail-on-error-rate", type=float, metavar="PCT",
                        help="exit 2 if the error rate exceeds PCT percent")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loglens",
        description="Analyse Apache/Nginx, JSON-lines and Python logs "
                    "from the command line. No dependencies.",
        epilog="Example: loglens summary access.log --since 7d --format json",
    )
    parser.add_argument("--version", action="version",
                        version=f"loglens {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("summary", help="totals, error rate, status classes, levels")
    _add_common(p)
    p = sub.add_parser("status", help="status-code breakdown with shares")
    _add_common(p)
    p = sub.add_parser("errors", help="top error messages and paths")
    _add_common(p)

    p = sub.add_parser("sample", help="write sample logs to try LogLens instantly")
    p.add_argument("directory", nargs="?", default="sample-logs",
                   help="folder to write into (default sample-logs)")
    p.add_argument("--seed", type=int, default=42,
                   help="random seed; same seed, same files (default 42)")
    return parser


def _load_filtered(args):
    stats = ParseStats()
    records, stats = load_records(args.files, stats)
    spec = FilterSpec.from_options(
        since=args.since, until=args.until, level=args.level,
        status=args.status, path=args.path, path_regex=args.path_regex,
        method=args.method, ip=args.ip, search=args.search,
        min_duration=args.min_duration,
    )
    return apply_filters(records, spec), stats


def _emit(args, report: dict) -> None:
    colour = (args.format == "table" and not args.no_colour
              and not args.output and sys.stdout.isatty())
    text = render(report, args.format, colour=colour)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 1
    if args.command == "sample":
        written = write_samples(args.directory, seed=args.seed)
        for path in written:
            print(f"Wrote {path}")
        print(f"\nTry:  loglens summary {written[0]}")
        return 0
    try:
        records, stats = _load_filtered(args)
    except (InputError, FilterError) as exc:
        print(f"loglens: {exc}", file=sys.stderr)
        return 1

    if args.command == "summary":
        report = summary_report(records, stats, top=args.top)
        if not args.show_unparsed:
            report["unparsed_samples"] = []
    elif args.command == "status":
        report = status_report(records, top=args.top)
    elif args.command == "errors":
        report = errors_report(records, top=args.top)
    else:  # pragma: no cover - argparse limits the choices
        parser.print_help()
        return 1

    _emit(args, report)
    if args.fail_on_error_rate is not None:
        rate = error_rate(records)
        if rate > args.fail_on_error_rate:
            print(f"loglens: error rate {rate:.2f}% exceeds "
                  f"{args.fail_on_error_rate}%", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
