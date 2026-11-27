# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for LineReader."""

from zmk_battery_bridge.protocol import parse_line
from zmk_battery_bridge.serial_port import LineReader


def test_keeps_partial_tail():
    """A line split across reads is joined; the new partial tail is kept."""
    r = LineReader()
    assert r.feed(b"ZBB1 0=8") == []
    assert r.feed(b"5\nZBB1 1=7") == ["ZBB1 0=85"]
    assert r.feed(b"2\n") == ["ZBB1 1=72"]


def test_binary_garbage_decodes_and_is_rejected():
    """Non-ASCII bytes are replaced; parse_line rejects the result."""
    lines = LineReader().feed(b"\xff\xfe\n")
    assert len(lines) == 1
    assert parse_line(lines[0]) is None


def test_long_line_dropped():
    """A line longer than 256 characters is dropped."""
    r = LineReader()
    assert r.feed(b"x" * 300 + b"\nZBB1 0=5\n") == ["ZBB1 0=5"]


def test_newline_less_stream_is_bounded():
    """Without a newline the buffer never grows past the limit."""
    r = LineReader()
    for _ in range(100):
        assert r.feed(b"y" * 1000) == []
    assert r.buffered <= 256
    assert r.feed(b"tail\nZBB1 1=9\n") == ["ZBB1 1=9"]


def test_reset_drops_partial_line():
    """reset discards the partial tail from a dead connection."""
    r = LineReader()
    r.feed(b"ZBB1 0=")
    r.reset()
    assert r.feed(b"ZBB1 1=60\n") == ["ZBB1 1=60"]
