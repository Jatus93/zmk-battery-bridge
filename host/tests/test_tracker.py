# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the pure battery staleness tracker."""

from zmk_battery_bridge.tracker import BatteryTracker


def test_first_update_sets_all_then_dedupes():
    """New slots are set once; an identical update emits nothing."""
    t = BatteryTracker(300)
    assert t.update({0: 85, 1: 72}, 0) == [("set", 0, 85), ("set", 1, 72)]
    assert t.update({0: 85, 1: 72}, 0) == []


def test_only_changed_slot_is_set():
    """Only slots whose level changed produce a set."""
    t = BatteryTracker(300)
    t.update({0: 85, 1: 72}, 0)
    assert t.update({0: 84, 1: 72}, 10) == [("set", 0, 84)]


def test_unknown_removes_active_slot():
    """None on an active slot removes it; on an unseen slot it is a no-op."""
    t = BatteryTracker(300)
    t.update({0: 85, 1: 72}, 0)
    assert t.update({1: None}, 20) == [("remove", 1)]
    assert t.update({5: None}, 20) == []


def test_all_unknown_from_empty():
    """All-unknown from an empty tracker emits nothing and stays empty."""
    t = BatteryTracker(300)
    assert t.update({0: None, 1: None}, 0) == []
    assert t.active == frozenset()


def test_stale_slot_removed_by_tick():
    """A slot not reported for longer than stale_seconds is removed."""
    t = BatteryTracker(300)
    t.update({0: 85}, 0)
    assert t.tick(299) == []
    assert t.tick(301) == [("remove", 0)]
    assert t.active == frozenset()


def test_heartbeat_refreshes_timestamp():
    """An unchanged report still refreshes the slot's last-seen time."""
    t = BatteryTracker(300)
    t.update({0: 85}, 0)
    assert t.update({0: 85}, 200) == []
    assert t.tick(301) == []


def test_reset_removes_all():
    """reset removes every active slot."""
    t = BatteryTracker(300)
    t.update({0: 85, 1: 72}, 0)
    assert sorted(t.reset()) == [("remove", 0), ("remove", 1)]
    assert t.active == frozenset()
