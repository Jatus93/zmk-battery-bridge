# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure state logic: which halves have a battery to show, and when it changed."""

from typing import Literal

#: ``("set", slot, level)`` to create/update a battery, ``("remove", slot)`` to drop it.
Action = tuple[Literal["set"], int, int] | tuple[Literal["remove"], int]


class BatteryTracker:
    """Turn a stream of slot reports into minimal set/remove actions.

    A slot is active while it has a known level reported within the last
    ``stale_seconds``. Times are caller-supplied (monotonic seconds), so
    the class does no I/O and is fully deterministic.
    """

    def __init__(self, stale_seconds: float) -> None:
        """Create an empty tracker that expires slots after ``stale_seconds``."""
        self._stale_seconds = stale_seconds
        self._levels: dict[int, int] = {}
        self._seen: dict[int, float] = {}

    @property
    def active(self) -> frozenset[int]:
        """Slots that currently have a battery shown."""
        return frozenset(self._levels)

    def _remove(self, slot: int) -> list[Action]:
        """Forget ``slot``; return a remove action if it was active."""
        self._seen.pop(slot, None)
        if self._levels.pop(slot, None) is None:
            return []
        return [("remove", slot)]

    def update(self, levels: dict[int, int | None], now: float) -> list[Action]:
        """Apply one parsed report at time ``now``.

        Args:
            levels: slot to level, None meaning disconnected/unknown.
            now: current monotonic time in seconds.

        Returns:
            A set for each new or changed level, a remove for each active slot
            that became unknown.
        """
        actions: list[Action] = []
        for slot, level in levels.items():
            if level is None:
                actions += self._remove(slot)
                continue
            self._seen[slot] = now
            if self._levels.get(slot) != level:
                self._levels[slot] = level
                actions.append(("set", slot, level))
        return actions

    def tick(self, now: float) -> list[Action]:
        """Remove slots not reported for more than ``stale_seconds`` before ``now``."""
        stale = [s for s, seen in self._seen.items() if now - seen > self._stale_seconds]
        actions: list[Action] = []
        for slot in stale:
            actions += self._remove(slot)
        return actions

    def reset(self) -> list[Action]:
        """Remove every active slot, e.g. when the serial port goes away."""
        actions: list[Action] = []
        for slot in list(self._levels):
            actions += self._remove(slot)
        return actions
