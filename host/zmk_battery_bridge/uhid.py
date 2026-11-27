# SPDX-License-Identifier: GPL-3.0-or-later
"""Encode and decode ``struct uhid_event`` messages (linux/uhid.h, packed, little-endian).

Every builder returns exactly :data:`EVENT_SIZE` bytes, the size the kernel
expects for each write to ``/dev/uhid``.
"""

import struct

UHID_DESTROY = 1
UHID_START = 2
UHID_STOP = 3
UHID_OPEN = 4
UHID_CLOSE = 5
UHID_OUTPUT = 6
UHID_GET_REPORT = 9
UHID_GET_REPORT_REPLY = 10
UHID_CREATE2 = 11
UHID_INPUT2 = 12
UHID_SET_REPORT = 13
UHID_SET_REPORT_REPLY = 14

#: sizeof(struct uhid_event): 4-byte type + the 4372-byte create2 member.
EVENT_SIZE = 4376

#: errno returned for report requests we cannot or will not satisfy.
EIO = 5

#: Bus type BUS_VIRTUAL; the IDs reuse the dongle's USB vendor/product.
BUS = 0x06
VENDOR = 0x1D50
PRODUCT = 0x615E

#: Report ID of the Battery Strength input report.
BATTERY_REPORT_ID = 2

#: Highest valid battery level, in percent.
LEVEL_MAX = 100

#: Longest device name, leaving room for the terminating NUL in the 128-byte field.
NAME_MAX = 127

#: Keyboard application collection (report 1: modifiers, reserved, 6 keys)
#: holding a Generic Device Controls Battery Strength input (report 2, 0-100).
#: Validated in Gate 1 (spikes/uhid_battery_spike.py).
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

_TYPE = struct.Struct("<I")
_REQUEST_ID = struct.Struct("<I")
_CREATE2 = struct.Struct("<I128s64s64sHHIIII4096s")


def _pad(event: bytes) -> bytes:
    """Return ``event`` zero-padded to :data:`EVENT_SIZE`."""
    return event.ljust(EVENT_SIZE, b"\0")


def _battery_report(level: int) -> bytes:
    """Return the battery input report for ``level``, clamped to 100.

    Raises:
        ValueError: if ``level`` is negative.
    """
    if level < 0:
        raise ValueError(f"battery level must be >= 0, got {level}")
    return bytes([BATTERY_REPORT_ID, min(level, LEVEL_MAX)])


def create2(name: str, uniq: str) -> bytes:
    """Build a UHID_CREATE2 event for a battery-reporting keyboard.

    Args:
        name: device name shown by UPower/GNOME; truncated to 127 bytes.
        uniq: stable unique id, e.g. ``"zbb-0"``; truncated to 63 bytes.
    """
    return _CREATE2.pack(
        UHID_CREATE2, name.encode()[:NAME_MAX], b"zmk-battery-bridge", uniq.encode()[:63],
        len(REPORT_DESCRIPTOR), BUS, VENDOR, PRODUCT, 1, 0, REPORT_DESCRIPTOR)


def input2(level: int) -> bytes:
    """Build a UHID_INPUT2 event carrying battery ``level`` (clamped to 100).

    Raises:
        ValueError: if ``level`` is negative.
    """
    data = _battery_report(level)
    return _pad(struct.pack("<IH", UHID_INPUT2, len(data)) + data)


def destroy() -> bytes:
    """Build a UHID_DESTROY event."""
    return _pad(_TYPE.pack(UHID_DESTROY))


def get_report_reply(req_id: int, level: int | None) -> bytes:
    """Answer GET_REPORT ``req_id`` with ``level``; None replies EIO with no data."""
    if level is None:
        return _pad(struct.pack("<IIHH", UHID_GET_REPORT_REPLY, req_id, EIO, 0))
    data = _battery_report(level)
    return _pad(struct.pack("<IIHH", UHID_GET_REPORT_REPLY, req_id, 0, len(data)) + data)


def set_report_reply(req_id: int) -> bytes:
    """Refuse SET_REPORT ``req_id`` with EIO."""
    return _pad(struct.pack("<IIH", UHID_SET_REPORT_REPLY, req_id, EIO))


def parse_event(buf: bytes) -> tuple[int, int | None]:
    """Decode the type of a kernel event, and its request id for GET/SET_REPORT.

    Returns:
        ``(type, id)``, where ``id`` is None for events that carry none.

    Raises:
        ValueError: if ``buf`` is too short for its event type.
    """
    if len(buf) < _TYPE.size:
        raise ValueError(f"uhid event too short: {len(buf)} bytes")
    kind = _TYPE.unpack_from(buf)[0]
    if kind not in (UHID_GET_REPORT, UHID_SET_REPORT):
        return kind, None
    if len(buf) < _TYPE.size + _REQUEST_ID.size:
        raise ValueError(f"uhid report request too short: {len(buf)} bytes")
    return kind, _REQUEST_ID.unpack_from(buf, _TYPE.size)[0]
