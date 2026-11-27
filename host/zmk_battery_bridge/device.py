# SPDX-License-Identifier: GPL-3.0-or-later
"""One virtual HID battery backed by its own /dev/uhid file descriptor."""

import os
from typing import Callable

from . import uhid

#: Path of the kernel's userspace HID character device.
UHID_PATH = "/dev/uhid"


def open_uhid() -> int:
    """Open /dev/uhid for reading and writing.

    Raises:
        OSError: e.g. PermissionError when the user may not access /dev/uhid.
    """
    return os.open(UHID_PATH, os.O_RDWR | os.O_CLOEXEC)


class VirtualBattery:
    """A uhid device exposing one battery level that UPower picks up.

    The fd is opened at construction; the kernel device is created on the
    first ``set_level`` so it never appears without a level.
    """

    def __init__(self, name: str, uniq: str, opener: Callable[[], int] = open_uhid) -> None:
        """Open the uhid fd for a device called ``name`` with serial ``uniq``."""
        self.name = name
        self.uniq = uniq
        #: Last level set, or None before the first ``set_level``.
        self.level: int | None = None
        self._created = False
        self._fd: int | None = opener()

    def fileno(self) -> int:
        """Return the uhid fd, for ``selectors``.

        Raises:
            ValueError: if the battery is closed.
        """
        if self._fd is None:
            raise ValueError("battery is closed")
        return self._fd

    def set_level(self, level: int) -> None:
        """Publish ``level`` (0-100), creating the device on first use.

        The level is stored before any write so the kernel's GET_REPORT probe
        right after CREATE2 is answered with it.
        """
        self.level = level
        if not self._created:
            os.write(self.fileno(), uhid.create2(self.name, self.uniq))
            self._created = True
        os.write(self.fileno(), uhid.input2(level))

    def handle_event(self) -> None:
        """Read one kernel event and answer it if it is a report request."""
        kind, req_id = uhid.parse_event(os.read(self.fileno(), uhid.EVENT_SIZE))
        if kind == uhid.UHID_GET_REPORT:
            os.write(self.fileno(), uhid.get_report_reply(req_id, self.level))
        elif kind == uhid.UHID_SET_REPORT:
            os.write(self.fileno(), uhid.set_report_reply(req_id))

    def close(self) -> None:
        """Destroy the device and close the fd; safe to call twice."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if self._created:
                os.write(fd, uhid.destroy())
        finally:
            os.close(fd)
