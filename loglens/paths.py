"""URL path helpers: query stripping and route normalisation."""

from __future__ import annotations

import re

_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_HEX = re.compile(r"^[0-9a-fA-F]{16,}$")
_NUMBER = re.compile(r"^\d+$")


def strip_query(path: str | None) -> str | None:
    """Drop the query string and fragment from a path."""
    if not path:
        return path
    return path.split("?", 1)[0].split("#", 1)[0]


def normalise_path(path: str | None, strip_query_string: bool = True) -> str | None:
    """Group concrete paths into routes: /users/123 -> /users/:id.

    Numeric segments, UUIDs and long hex tokens become ``:id`` so that
    per-endpoint reports aggregate instead of listing every object once.
    """
    if not path:
        return path
    if strip_query_string:
        path = strip_query(path)
    parts = []
    for segment in path.split("/"):
        if _NUMBER.match(segment) or _UUID.match(segment) or _HEX.match(segment):
            parts.append(":id")
        else:
            parts.append(segment)
    return "/".join(parts) or "/"
