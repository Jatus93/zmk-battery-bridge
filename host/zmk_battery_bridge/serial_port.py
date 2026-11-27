# SPDX-License-Identifier: GPL-3.0-or-later
"""The dongle's bridge CDC ACM port: opening it and splitting it into lines."""

import os
import tty

#: Longest line accepted; longer ones are discarded.
MAX_LINE = 256


def open_serial(path: str) -> int:
    """Open the serial port non-blocking in raw mode and return its fd.

    Raises:
        OSError: if the port is missing or not accessible.
    """
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        tty.setraw(fd)
    except OSError:
        os.close(fd)
        raise
    return fd


class LineReader:
    """Split a byte stream into ASCII lines with bounded memory."""

    def __init__(self) -> None:
        """Start with an empty buffer."""
        self._buf = b""
        self._discarding = False

    @property
    def buffered(self) -> int:
        """Bytes held for the current partial line."""
        return len(self._buf)

    def reset(self) -> None:
        """Forget any partial line, e.g. after the port reconnects."""
        self._buf = b""
        self._discarding = False

    def _accept(self, raw: bytes) -> str | None:
        """Decode one complete line, or None if it must be dropped."""
        dropped = self._discarding or len(raw) > MAX_LINE
        self._discarding = False
        return None if dropped else raw.decode("ascii", errors="replace")

    def feed(self, data: bytes) -> list[str]:
        """Add ``data`` and return the complete lines it finished, without ``\\n``."""
        *done, tail = (self._buf + data).split(b"\n")
        lines = [line for raw in done if (line := self._accept(raw)) is not None]
        if len(tail) > MAX_LINE:
            tail, self._discarding = b"", True
        self._buf = tail
        return lines
