"""Optional TOML config for defaults: top, format, no_colour.

Example ``loglens.toml``::

    [loglens]
    top = 20
    format = "json"
    no_colour = true

Command-line flags always win over the config file.
"""

from __future__ import annotations

import os

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None

_ALLOWED = {"top": int, "format": str, "no_colour": bool}
_FORMATS = ("table", "json", "csv", "markdown")


class ConfigError(ValueError):
    pass


def load_config(path: str | None) -> dict:
    """Load defaults from ``path``, or ./loglens.toml when it exists."""
    if path is None:
        path = "loglens.toml" if os.path.exists("loglens.toml") else None
    if path is None:
        return {}
    if tomllib is None:
        raise ConfigError("config files need Python 3.11 or newer")
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc.strerror or exc}") from exc
    except Exception as exc:  # tomllib.TOMLDecodeError
        raise ConfigError(f"bad config {path}: {exc}") from exc
    section = data.get("loglens", data)
    defaults = {}
    for key, value in section.items():
        if key not in _ALLOWED:
            raise ConfigError(f"unknown config key {key!r} "
                              f"(allowed: {', '.join(sorted(_ALLOWED))})")
        if not isinstance(value, _ALLOWED[key]) or isinstance(value, bool) != (key == "no_colour"):
            raise ConfigError(f"config key {key!r} has the wrong type")
        if key == "format" and value not in _FORMATS:
            raise ConfigError(f"config format must be one of {', '.join(_FORMATS)}")
        defaults[key] = value
    return defaults
