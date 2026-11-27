#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Gate 1 spike: do two uhid-backed HID batteries show up in UPower/GNOME?

Throwaway script, kept as the reference for host/zmk_battery_bridge/uhid.py.
It creates "Lily58 Left" (uniq zbb-0, 42%) and "Lily58 Right" (uniq zbb-1,
77%) via /dev/uhid, answers the kernel's GET_REPORT requests with the level,
and destroys both devices on Ctrl-C / SIGTERM or after ``--seconds``.

Gate 1 PASSED on 2026-11-27 (kernel 7.3.6, GNOME Wayland): the constants
below (BUS, VENDOR, PRODUCT, REPORT_DESCRIPTOR) work unchanged. The kernel
named the supplies ``hid-zbb-<n>-battery-2`` (report id suffix), UPower
classified both as ``keyboard`` with the right model/percentage, and GNOME
Settings -> Power listed both. Right after CREATE2 the kernel sent several
GET_REPORT requests (rnum=2, rtype=2 = input) that must be answered.
"""

import argparse
import os
import select
import signal
import struct
import time

UHID_DESTROY = 1
UHID_GET_REPORT = 9
UHID_GET_REPORT_REPLY = 10
UHID_CREATE2 = 11
UHID_INPUT2 = 12
UHID_SET_REPORT = 13
UHID_SET_REPORT_REPLY = 14
EVENT_SIZE = 4376  # 4-byte type + 4372-byte create2 member
EIO = 5

BUS = 0x06  # BUS_VIRTUAL
VENDOR = 0x1D50
PRODUCT = 0x615E
BATTERY_REPORT_ID = 2

#: Keyboard application collection (report 1: modifiers, reserved, 6 keys)
#: holding a Generic Device Controls Battery Strength input (report 2, 0-100).
REPORT_DESCRIPTOR = bytes([
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01,        # Usage Page GD, Usage Keyboard, Collection App
    0x85, 0x01,                                # Report ID 1
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7,        # Keyboard page, modifiers E0-E7
    0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x75, 0x08, 0x95, 0x01, 0x81, 0x01,        # reserved byte
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65,        # keys 0-0x65
    0x15, 0x00, 0x25, 0x65, 0x75, 0x08, 0x95, 0x06, 0x81, 0x00,
    0x85, 0x02,                                # Report ID 2
    0x05, 0x06, 0x09, 0x20,                    # Generic Device Controls, Battery Strength
    0x15, 0x00, 0x25, 0x64, 0x75, 0x08, 0x95, 0x01, 0x81, 0x02,
    0xC0,
])


def pad(event: bytes) -> bytes:
    """Return ``event`` zero-padded to the size of ``struct uhid_event``."""
    return event.ljust(EVENT_SIZE, b"\0")


def create2(name: str, uniq: str) -> bytes:
    """Build a UHID_CREATE2 event for a device with ``name`` and ``uniq``."""
    body = struct.pack(
        "<128s64s64sHHIIII4096s", name.encode()[:127], b"zbb-spike", uniq.encode(),
        len(REPORT_DESCRIPTOR), BUS, VENDOR, PRODUCT, 1, 0, REPORT_DESCRIPTOR)
    return pad(struct.pack("<I", UHID_CREATE2) + body)


def input2(level: int) -> bytes:
    """Build a UHID_INPUT2 event carrying battery report ``level``."""
    data = bytes([BATTERY_REPORT_ID, level])
    return pad(struct.pack("<IH", UHID_INPUT2, len(data)) + data)


def reply(kind: int, req_id: int, level: int | None) -> bytes:
    """Build a GET/SET_REPORT reply; ``level`` None means EIO."""
    if kind == UHID_SET_REPORT_REPLY or level is None:
        return pad(struct.pack("<IIH", kind, req_id, EIO))
    data = bytes([BATTERY_REPORT_ID, level])
    return pad(struct.pack("<IIHH", kind, req_id, 0, len(data)) + data)


def handle(fd: int, level: int) -> None:
    """Read one kernel event from ``fd`` and answer report requests."""
    buf = os.read(fd, EVENT_SIZE)
    kind = struct.unpack_from("<I", buf)[0]
    if kind == UHID_GET_REPORT:
        req_id, rnum, rtype = struct.unpack_from("<IBB", buf, 4)
        print(f"fd {fd}: GET_REPORT id={req_id} rnum={rnum} rtype={rtype}")
        os.write(fd, reply(UHID_GET_REPORT_REPLY, req_id, level))
    elif kind == UHID_SET_REPORT:
        os.write(fd, reply(UHID_SET_REPORT_REPLY, struct.unpack_from("<I", buf, 4)[0], None))
    else:
        print(f"fd {fd}: event {kind}")


def main() -> None:
    """Create both devices, serve events until stopped, then destroy them."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=600)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    devices = {}
    for name, uniq, level in (("Lily58 Left", "zbb-0", 42), ("Lily58 Right", "zbb-1", 77)):
        fd = os.open("/dev/uhid", os.O_RDWR)
        os.write(fd, create2(name, uniq))
        os.write(fd, input2(level))
        devices[fd] = level
    deadline = time.monotonic() + args.seconds
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select(list(devices), [], [], 1.0)
            for fd in ready:
                handle(fd, devices[fd])
            for fd, level in devices.items():
                os.write(fd, input2(level))  # periodic refresh like the daemon will do
    except KeyboardInterrupt:
        pass
    finally:
        for fd in devices:
            os.write(fd, pad(struct.pack("<I", UHID_DESTROY)))
            os.close(fd)
        print("destroyed")


if __name__ == "__main__":
    main()
