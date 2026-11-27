# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for VirtualBattery against a socketpair standing in for /dev/uhid."""

import socket
import struct

import pytest

from zmk_battery_bridge import uhid
from zmk_battery_bridge.device import VirtualBattery


@pytest.fixture
def pair():
    """A SEQPACKET pair: (battery under test, kernel side read by the test)."""
    ours, kernel = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    battery = VirtualBattery("Lily58 Left", "zbb-0", opener=lambda: ours.detach())
    yield battery, kernel
    battery.close()
    kernel.close()


def _recv(kernel: socket.socket) -> bytes:
    """Read one event the battery wrote."""
    return kernel.recv(uhid.EVENT_SIZE)


def _no_more(kernel: socket.socket) -> bool:
    """True if the battery wrote nothing further."""
    kernel.setblocking(False)
    try:
        kernel.recv(uhid.EVENT_SIZE)
    except BlockingIOError:
        return True
    finally:
        kernel.setblocking(True)
    return False


def _get_report(req_id: int) -> bytes:
    """A kernel GET_REPORT request for the battery report."""
    body = struct.pack("<IBB", req_id, uhid.BATTERY_REPORT_ID, 2)
    return (struct.pack("<I", uhid.UHID_GET_REPORT) + body).ljust(uhid.EVENT_SIZE, b"\0")


def test_first_set_level_creates_then_inputs(pair):
    """The first set_level sends create2 then input2; later ones only input2."""
    battery, kernel = pair
    battery.set_level(42)
    assert _recv(kernel) == uhid.create2("Lily58 Left", "zbb-0")
    assert _recv(kernel) == uhid.input2(42)
    battery.set_level(42)
    assert _recv(kernel) == uhid.input2(42)
    assert _no_more(kernel)
    assert battery.level == 42


def test_get_report_answered_with_level(pair):
    """GET_REPORT is answered with the current level."""
    battery, kernel = pair
    battery.set_level(42)
    _recv(kernel), _recv(kernel)
    kernel.send(_get_report(3))
    battery.handle_event()
    assert _recv(kernel) == uhid.get_report_reply(3, 42)


def test_get_report_before_level_is_eio(pair):
    """GET_REPORT before any level is answered with EIO."""
    battery, kernel = pair
    kernel.send(_get_report(7))
    battery.handle_event()
    assert _recv(kernel) == uhid.get_report_reply(7, None)


def test_set_report_is_eio_and_others_ignored(pair):
    """SET_REPORT gets EIO; other events produce no reply."""
    battery, kernel = pair
    set_req = struct.pack("<II", uhid.UHID_SET_REPORT, 9).ljust(uhid.EVENT_SIZE, b"\0")
    kernel.send(set_req)
    battery.handle_event()
    assert _recv(kernel) == uhid.set_report_reply(9)
    kernel.send(struct.pack("<I", uhid.UHID_START).ljust(uhid.EVENT_SIZE, b"\0"))
    battery.handle_event()
    assert _no_more(kernel)


def test_close_destroys_once(pair):
    """close sends destroy once; a second close is a no-op."""
    battery, kernel = pair
    battery.set_level(50)
    _recv(kernel), _recv(kernel)
    battery.close()
    assert _recv(kernel) == uhid.destroy()
    battery.close()
    assert kernel.recv(uhid.EVENT_SIZE) == b""  # fd closed, nothing more
