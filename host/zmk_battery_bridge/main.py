# SPDX-License-Identifier: GPL-3.0-or-later
"""The daemon: read the dongle's reports and mirror them as uhid batteries."""

import argparse
import errno
import logging
import os
import selectors
import signal
import threading
import time
from pathlib import Path
from typing import Callable

from .config import Config, load_config
from .device import VirtualBattery
from .protocol import parse_line
from .serial_port import LineReader, open_serial
from .tracker import Action, BatteryTracker

log = logging.getLogger("zmk_battery_bridge")

#: First and maximum delay in seconds between attempts to reopen the port.
BACKOFF_START = 1.0
BACKOFF_MAX = 30.0
#: Bytes read from the serial port per wake-up.
READ_SIZE = 1024
#: The selector's ``data`` tag for the serial fd (batteries are tagged by slot).
SERIAL = "serial"


class Bridge:
    """Event loop joining the serial port, the tracker and the batteries."""

    def __init__(self, config: Config, battery_factory=VirtualBattery,
                 serial_opener: Callable[[str], int] = open_serial,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """Wire the loop; nothing is opened until the first ``step``.

        Args:
            config: port, slot names and staleness timeout.
            battery_factory: ``(name, uniq) -> battery`` (fileno/set_level/
                handle_event/close).
            serial_opener: ``path -> fd`` for the bridge port.
            clock: monotonic time source in seconds.
        """
        self._config = config
        self._factory = battery_factory
        self._open_serial = serial_opener
        self._clock = clock
        self._selector = selectors.DefaultSelector()
        self._tracker = BatteryTracker(config.stale_seconds)
        self._reader = LineReader()
        self._batteries: dict[int, object] = {}
        self._serial: int | None = None
        self._next_open = 0.0
        self._backoff = BACKOFF_START
        self._state = ""

    def _set_state(self, state: str, level: int = logging.INFO) -> None:
        """Log ``state`` only when it differs from the previous one."""
        if state != self._state:
            log.log(level, "%s", state)
            self._state = state

    def _try_open(self, now: float) -> None:
        """Open the serial port if it is closed and the backoff has elapsed."""
        if self._serial is not None or now < self._next_open:
            return
        try:
            self._serial = self._open_serial(self._config.port)
        except OSError as exc:
            self._set_state(f"waiting for {self._config.port}: {exc.strerror}", logging.WARNING)
            self._schedule_reopen(now)
            return
        self._selector.register(self._serial, selectors.EVENT_READ, SERIAL)
        self._backoff = BACKOFF_START
        self._set_state(f"connected to {self._config.port}")

    def _schedule_reopen(self, now: float) -> None:
        """Delay the next open by the current backoff, then double it."""
        self._next_open = now + self._backoff
        self._backoff = min(self._backoff * 2, BACKOFF_MAX)

    def _disconnect(self, now: float) -> None:
        """Close the port and every battery; schedule a reopen."""
        if self._serial is not None:
            self._selector.unregister(self._serial)
            os.close(self._serial)
            self._serial = None
        self._reader.reset()
        self._apply(self._tracker.reset(), now)
        self._set_state(f"disconnected from {self._config.port}", logging.WARNING)
        self._schedule_reopen(now)

    def _drop(self, slot: int) -> None:
        """Close and forget the battery for ``slot`` if there is one."""
        battery = self._batteries.pop(slot, None)
        if battery is None:
            return
        self._selector.unregister(battery)
        try:
            battery.close()
        except OSError as exc:
            log.debug("closing slot %d: %s", slot, exc)

    def _fail(self, slot: int, exc: OSError, now: float) -> None:
        """Log a battery failure and forget the slot so the next report retries."""
        hint = " (is /dev/uhid writable by this user?)" if exc.errno == errno.EACCES else ""
        log.error("battery for slot %d failed: %s%s", slot, exc, hint)
        self._drop(slot)
        self._tracker.update({slot: None}, now)

    def _set(self, slot: int, level: int) -> None:
        """Create the slot's battery if needed and publish ``level``."""
        battery = self._batteries.get(slot)
        if battery is None:
            battery = self._factory(self._config.name_for(slot), f"zbb-{slot}")
            self._batteries[slot] = battery
            self._selector.register(battery, selectors.EVENT_READ, slot)
        battery.set_level(level)

    def _apply(self, actions: list[Action], now: float) -> None:
        """Carry out tracker actions on the batteries."""
        for action in actions:
            slot = action[1]
            if action[0] == "remove":
                self._drop(slot)
                continue
            try:
                self._set(slot, action[2])
            except OSError as exc:
                self._fail(slot, exc, now)

    def _read_serial(self, now: float) -> None:
        """Read available bytes and apply every complete report."""
        try:
            data = os.read(self._serial, READ_SIZE)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._disconnect(now)
            return
        for line in self._reader.feed(data):
            levels = parse_line(line)
            if levels is not None:
                self._apply(self._tracker.update(levels, now), now)

    def _service(self, slot: int, now: float) -> None:
        """Answer one kernel event on the slot's battery."""
        try:
            self._batteries[slot].handle_event()
        except (OSError, ValueError) as exc:
            self._fail(slot, OSError(str(exc)) if isinstance(exc, ValueError) else exc, now)

    def step(self, timeout: float) -> None:
        """Run one loop iteration, waiting at most ``timeout`` seconds for I/O."""
        self._try_open(self._clock())
        for key, _ in self._selector.select(timeout):
            if key.data == SERIAL:
                if self._serial is not None:
                    self._read_serial(self._clock())
            elif key.data in self._batteries:
                self._service(key.data, self._clock())
        now = self._clock()
        self._apply(self._tracker.tick(now), now)

    def close(self) -> None:
        """Remove every battery and close the port and the selector."""
        self._tracker.reset()
        for slot in list(self._batteries):
            self._drop(slot)
        if self._serial is not None:
            self._selector.unregister(self._serial)
            os.close(self._serial)
            self._serial = None
        self._selector.close()

    def run(self, stop: threading.Event | None = None) -> None:
        """Loop until ``stop`` is set; always clean up, even on an exception."""
        stop = stop or threading.Event()
        try:
            while not stop.is_set():
                self.step(1.0)
        finally:
            self.close()


def _default_config_path() -> Path:
    """``$XDG_CONFIG_HOME/zmk-battery-bridge/config.toml`` (``~/.config`` fallback)."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "zmk-battery-bridge" / "config.toml"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse ``--config PATH`` and ``-v``."""
    parser = argparse.ArgumentParser(prog="zmk-battery-bridge",
                                     description="Show ZMK split battery levels via uhid.")
    parser.add_argument("--config", type=Path, default=_default_config_path(),
                        help="TOML config file (default: %(default)s)")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point: run the bridge until SIGTERM/SIGINT.

    Returns:
        0 on a clean stop, 2 if the config cannot be loaded.
    """
    args = _parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as exc:
        log.error("cannot load config: %s", exc)
        return 2
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    Bridge(config).run(stop)
    return 0
