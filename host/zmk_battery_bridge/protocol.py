# SPDX-License-Identifier: GPL-3.0-or-later
"""Parser for the dongle's ``ZBB1 <slot>=<0-100|?> ...`` line protocol."""

#: First token of every line in protocol version 1.
HEADER = "ZBB1"

#: Highest valid state of charge, in percent.
LEVEL_MAX = 100


def _parse_level(value: str) -> int | None:
    """Return the level for one token value, None for '?'.

    Raises:
        ValueError: if ``value`` is neither '?' nor an integer in 0..100.
    """
    if value == "?":
        return None
    if not value.isdigit():
        raise ValueError(value)
    level = int(value)
    if level > LEVEL_MAX:
        raise ValueError(value)
    return level


def parse_line(line: str) -> dict[int, int | None] | None:
    """Parse one protocol line into ``{slot: level}``.

    A level of None means the half is disconnected or its level is unknown.
    Malformed or out-of-range tokens are dropped so one bad field never
    hides the others.

    Args:
        line: one line read from the serial port, with or without CR/LF.

    Returns:
        The slot-to-level mapping, or None if the line is not a ZBB1 line.
    """
    tokens = line.strip().split()
    if not tokens or tokens[0] != HEADER:
        return None
    levels: dict[int, int | None] = {}
    for token in tokens[1:]:
        slot, sep, value = token.partition("=")
        if not sep or not slot.isdigit():
            continue
        try:
            levels[int(slot)] = _parse_level(value)
        except ValueError:
            continue
    return levels
