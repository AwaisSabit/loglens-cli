"""Streaming input: many files, stdin, and gzip, line by line.

Records are yielded one at a time so multi-gigabyte logs never need to
fit in memory. Bad bytes are replaced and counted, never fatal.
"""

from __future__ import annotations

import gzip
import sys
from contextlib import contextmanager

from .models import ParseStats
from .parsers import parse_line


class InputError(Exception):
    """A file could not be opened or read."""


@contextmanager
def _open_source(path: str):
    if path == "-":
        yield sys.stdin.buffer, "<stdin>"
        return
    try:
        if path.endswith(".gz"):
            handle = gzip.open(path, "rb")
        else:
            handle = open(path, "rb")
    except OSError as exc:
        raise InputError(f"cannot open {path}: {exc.strerror or exc}") from exc
    try:
        yield handle, path
    finally:
        handle.close()


def iter_records(paths, stats: ParseStats | None = None):
    """Yield parsed records from every path, updating ``stats``.

    Unparsed and blank lines are counted in ``stats``; a few unparsed
    samples are kept so the user can see what did not match.
    """
    if stats is None:
        stats = ParseStats()
    for path in paths:
        with _open_source(path) as (handle, label):
            for line_no, raw_bytes in enumerate(handle, start=1):
                stats.total_lines += 1
                try:
                    line = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    stats.decode_errors += 1
                    line = raw_bytes.decode("utf-8", errors="replace")
                if not line.strip():
                    stats.blank += 1
                    continue
                record = parse_line(line)
                if record is None:
                    stats.note_unparsed(line)
                    continue
                record.source = label
                record.line_no = line_no
                stats.parsed += 1
                yield record


def load_records(paths, stats: ParseStats | None = None):
    """Read everything into a list (reports aggregate over the whole set)."""
    if stats is None:
        stats = ParseStats()
    return list(iter_records(paths, stats)), stats
