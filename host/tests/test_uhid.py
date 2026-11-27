# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for uhid event encoding (layout per linux/uhid.h, little-endian)."""

import struct

import pytest

from zmk_battery_bridge import uhid

SPIKE_DESCRIPTOR = bytes([
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x01,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7,
    0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x75, 0x08, 0x95, 0x01, 0x81, 0x01,
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65,
    0x15, 0x00, 0x25, 0x65, 0x75, 0x08, 0x95, 0x06, 0x81, 0x00,
    0x85, 0x02, 0x05, 0x06, 0x09, 0x20,
    0x15, 0x00, 0x25, 0x64, 0x75, 0x08, 0x95, 0x01, 0x81, 0x02,
    0xC0,
])


def test_constants():
    """Event codes and size match linux/uhid.h."""
    assert (uhid.UHID_DESTROY, uhid.UHID_START, uhid.UHID_STOP) == (1, 2, 3)
    assert (uhid.UHID_OPEN, uhid.UHID_CLOSE, uhid.UHID_OUTPUT) == (4, 5, 6)
    assert (uhid.UHID_GET_REPORT, uhid.UHID_GET_REPORT_REPLY) == (9, 10)
    assert (uhid.UHID_CREATE2, uhid.UHID_INPUT2) == (11, 12)
    assert (uhid.UHID_SET_REPORT, uhid.UHID_SET_REPORT_REPLY) == (13, 14)
    assert uhid.EVENT_SIZE == 4376
    assert uhid.BATTERY_REPORT_ID == 2


def test_create2_layout():
    """create2 packs name/uniq, descriptor size, bus and IDs at fixed offsets."""
    ev = uhid.create2("Lily58 Left", "zbb-0")
    assert len(ev) == uhid.EVENT_SIZE
    assert ev[0:4] == struct.pack("<I", uhid.UHID_CREATE2)
    assert ev[4:132] == b"Lily58 Left".ljust(128, b"\0")
    assert ev[196:260] == b"zbb-0".ljust(64, b"\0")
    rd_size, bus, vendor, product = struct.unpack_from("<HHII", ev, 260)
    assert rd_size == len(uhid.REPORT_DESCRIPTOR)
    assert (bus, vendor, product) == (0x06, 0x1D50, 0x615E)
    assert ev[280:280 + rd_size] == uhid.REPORT_DESCRIPTOR


def test_create2_truncates_long_name():
    """A long name is cut to 127 bytes so the field stays NUL-terminated."""
    ev = uhid.create2("x" * 300, "zbb-0")
    assert ev[4:131] == b"x" * 127
    assert ev[131] == 0


def test_descriptor_matches_spike():
    """The descriptor is the one Gate 1 validated, with Battery Strength."""
    assert uhid.REPORT_DESCRIPTOR == SPIKE_DESCRIPTOR
    assert b"\x05\x06\x09\x20" in uhid.REPORT_DESCRIPTOR


def test_input2():
    """input2 carries [report id, level]."""
    ev = uhid.input2(77)
    assert len(ev) == uhid.EVENT_SIZE
    assert struct.unpack_from("<IH", ev) == (uhid.UHID_INPUT2, 2)
    assert ev[6:8] == b"\x02\x4d"


def test_input2_clamps_and_rejects():
    """Levels above 100 clamp; negative levels are an error."""
    assert uhid.input2(150)[6:8] == b"\x02\x64"
    with pytest.raises(ValueError):
        uhid.input2(-1)


def test_get_report_reply():
    """A reply carries id, err 0 and the battery report."""
    ev = uhid.get_report_reply(7, 42)
    assert len(ev) == uhid.EVENT_SIZE
    assert struct.unpack_from("<IIHH", ev) == (uhid.UHID_GET_REPORT_REPLY, 7, 0, 2)
    assert ev[12:14] == b"\x02\x2a"


def test_get_report_reply_unknown_is_eio():
    """An unknown level answers with EIO and no data."""
    ev = uhid.get_report_reply(7, None)
    assert struct.unpack_from("<IIHH", ev) == (uhid.UHID_GET_REPORT_REPLY, 7, 5, 0)


def test_set_report_reply():
    """SET_REPORT is always refused with EIO."""
    ev = uhid.set_report_reply(3)
    assert len(ev) == uhid.EVENT_SIZE
    assert struct.unpack_from("<IIH", ev) == (uhid.UHID_SET_REPORT_REPLY, 3, 5)


def test_destroy():
    """destroy is a bare UHID_DESTROY event."""
    ev = uhid.destroy()
    assert len(ev) == uhid.EVENT_SIZE
    assert struct.unpack_from("<I", ev)[0] == uhid.UHID_DESTROY


def test_parse_event():
    """GET/SET_REPORT expose their request id; other events do not."""
    get = struct.pack("<IIBB", uhid.UHID_GET_REPORT, 9, 2, 2).ljust(uhid.EVENT_SIZE, b"\0")
    assert uhid.parse_event(get) == (uhid.UHID_GET_REPORT, 9)
    sset = struct.pack("<IIBBH", uhid.UHID_SET_REPORT, 4, 2, 2, 0)
    assert uhid.parse_event(sset) == (uhid.UHID_SET_REPORT, 4)
    assert uhid.parse_event(struct.pack("<I", uhid.UHID_START)) == (uhid.UHID_START, None)


def test_parse_event_short_buffer():
    """Buffers too short for their event type are rejected."""
    with pytest.raises(ValueError):
        uhid.parse_event(b"\x09\x00")
    with pytest.raises(ValueError):
        uhid.parse_event(struct.pack("<I", uhid.UHID_GET_REPORT) + b"\x01")
