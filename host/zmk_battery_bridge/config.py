# SPDX-License-Identifier: GPL-3.0-or-later
"""User configuration: serial port, per-slot device names, stale timeout."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

#: Default device names; slot order follows the dongle's BLE pairing order.
DEFAULT_NAMES = {0: "Lily58 Left", 1: "Lily58 Right"}


@dataclass(frozen=True)
class Config:
    """Daemon settings; every field has a default.

    Attributes:
        port: serial device the dongle's bridge port appears as.
        names: device name shown in GNOME for each peripheral slot.
        stale_seconds: drop a battery if no report arrives for this long.
    """

    port: str = "/dev/zmk-battery-bridge"
    names: dict[int, str] = field(default_factory=lambda: dict(DEFAULT_NAMES))
    stale_seconds: float = 300.0

    def name_for(self, slot: int) -> str:
        """Return the configured name for ``slot``, or a generic fallback."""
        return self.names.get(slot, f"Lily58 slot {slot}")


def _parse_names(raw: object, path: Path) -> dict[int, str]:
    """Merge a TOML ``[names]`` table over the defaults.

    Raises:
        ValueError: if the table, a key, or a value has the wrong type.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: [names] must be a table")
    names = dict(DEFAULT_NAMES)
    for key, value in raw.items():
        if not key.isdigit() or not isinstance(value, str):
            raise ValueError(f"{path}: [names] entries must be \"<slot>\" = \"<name>\"")
        names[int(key)] = value
    return names


def _build(data: dict, path: Path) -> Config:
    """Build a Config from parsed TOML, validating each known key.

    Raises:
        ValueError: if a key has the wrong type.
    """
    kwargs: dict = {}
    if "port" in data:
        if not isinstance(data["port"], str):
            raise ValueError(f"{path}: port must be a string")
        kwargs["port"] = data["port"]
    if "stale_seconds" in data:
        value = data["stale_seconds"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{path}: stale_seconds must be a positive number")
        kwargs["stale_seconds"] = float(value)
    if "names" in data:
        kwargs["names"] = _parse_names(data["names"], path)
    return Config(**kwargs)


def load_config(path: Path) -> Config:
    """Load the config file at ``path``; a missing file means all defaults.

    Raises:
        ValueError: if the file is not valid TOML or a value has the wrong type;
            the message names the file.
    """
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return Config()
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    return _build(data, path)
