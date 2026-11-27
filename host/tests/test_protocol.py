# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the ZBB1 line parser."""

from zmk_battery_bridge.protocol import parse_line


def test_parses_levels():
    """A well-formed line maps each slot to its level."""
    assert parse_line("ZBB1 0=85 1=72") == {0: 85, 1: 72}


def test_tolerates_crlf():
    """Trailing CR/LF from the serial port is ignored."""
    assert parse_line("ZBB1 0=85 1=72\r\n") == {0: 85, 1: 72}


def test_question_mark_is_unknown():
    """A '?' level means the half is disconnected or unknown."""
    assert parse_line("ZBB1 0=? 1=72") == {0: None, 1: 72}


def test_bad_tokens_dropped():
    """Malformed and out-of-range tokens are dropped; valid ones kept."""
    assert parse_line("ZBB1 0=85 foo 2=x 3=101 1=-5 bat=7") == {0: 85}


def test_non_zbb1_lines_are_none():
    """Anything that is not a ZBB1 line yields None."""
    assert parse_line("ZBB2 0=85") is None
    assert parse_line("") is None
    assert parse_line("garbage\x00\xff") is None


def test_bare_header_is_empty():
    """A header with no slots is a valid, empty report."""
    assert parse_line("ZBB1") == {}
