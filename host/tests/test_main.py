# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Bridge event loop, with fake serial port, batteries and clock."""

import errno
import os
import threading
import time

from zmk_battery_bridge.config import Config
from zmk_battery_bridge.main import Bridge, main


class FakeClock:
    """A settable monotonic clock."""

    def __init__(self) -> None:
        """Start at t=100."""
        self.t = 100.0

    def __call__(self) -> float:
        """Return the current fake time."""
        return self.t


class FakeSerial:
    """Opener handing out pipe read ends; the test writes to ``writer``."""

    def __init__(self) -> None:
        """No opens yet; ``fail`` counts upcoming opens that raise."""
        self.calls = 0
        self.fail = 0
        self.writer: int | None = None

    def __call__(self, path: str) -> int:
        """Open a new fake port, or raise ENOENT while ``fail`` > 0."""
        self.calls += 1
        if self.fail:
            self.fail -= 1
            raise FileNotFoundError(errno.ENOENT, "no port", path)
        r, self.writer = os.pipe()
        return r

    def send(self, data: bytes) -> None:
        """Write bytes as the dongle would."""
        os.write(self.writer, data)

    def unplug(self) -> None:
        """Close the write end so the bridge reads EOF."""
        os.close(self.writer)
        self.writer = None


class FakeBattery:
    """Records what the bridge does to a battery."""

    def __init__(self, name: str, uniq: str) -> None:
        """Create with a real fd so the selector can watch it."""
        self.name, self.uniq = name, uniq
        self.levels: list[int] = []
        self.closed = False
        self._r, self._w = os.pipe()

    def fileno(self) -> int:
        """The fd the selector watches."""
        return self._r

    def set_level(self, level: int) -> None:
        """Record the level."""
        self.levels.append(level)

    def handle_event(self) -> None:
        """Never called: nothing writes to the pipe."""

    def close(self) -> None:
        """Close the fake fds once."""
        if not self.closed:
            os.close(self._r)
            os.close(self._w)
        self.closed = True


def _bridge(factory=FakeBattery):
    """Build a Bridge wired to fakes; return (bridge, serial, clock, made)."""
    made: list[FakeBattery] = []

    def make(name: str, uniq: str):
        battery = factory(name, uniq)
        made.append(battery)
        return battery

    serial, clock = FakeSerial(), FakeClock()
    bridge = Bridge(Config(port="/dev/fake"), battery_factory=make,
                    serial_opener=serial, clock=clock)
    return bridge, serial, clock, made


def test_line_creates_named_batteries():
    """A report creates one battery per slot, named from the config."""
    bridge, serial, _, made = _bridge()
    bridge.step(0)
    serial.send(b"ZBB1 0=85 1=72\n")
    bridge.step(0)
    assert [(b.name, b.uniq, b.levels) for b in made] == [
        ("Lily58 Left", "zbb-0", [85]), ("Lily58 Right", "zbb-1", [72])]
    bridge.close()


def test_unplug_closes_batteries_and_backs_off():
    """EOF closes every battery; reopen waits 1 s, then 2 s after a failure."""
    bridge, serial, clock, made = _bridge()
    bridge.step(0)
    serial.send(b"ZBB1 0=85 1=72\n")
    bridge.step(0)
    serial.unplug()
    bridge.step(0)
    assert all(b.closed for b in made)
    t0, serial.fail = clock.t, 1
    clock.t = t0 + 0.9
    bridge.step(0)
    assert serial.calls == 1
    clock.t = t0 + 1.0
    bridge.step(0)
    assert serial.calls == 2  # failed
    clock.t = t0 + 2.9
    bridge.step(0)
    assert serial.calls == 2
    clock.t = t0 + 3.0
    bridge.step(0)
    assert serial.calls == 3
    bridge.close()


def test_reconnect_does_not_glue_stale_tail():
    """A partial line from the dead connection is not joined to the next one."""
    bridge, serial, clock, made = _bridge()
    bridge.step(0)
    serial.send(b"ZBB1 0=")
    bridge.step(0)
    serial.unplug()
    bridge.step(0)
    clock.t += 1
    bridge.step(0)
    serial.send(b"ZBB1 1=60\n")
    bridge.step(0)
    assert [(b.uniq, b.levels) for b in made] == [("zbb-1", [60])]
    bridge.close()


def test_failed_creation_retries_on_next_report():
    """If creating a battery fails, the next identical report retries it."""
    attempts = []

    def flaky(name: str, uniq: str):
        attempts.append(uniq)
        if len(attempts) == 1:
            raise PermissionError(errno.EACCES, "denied", "/dev/uhid")
        return FakeBattery(name, uniq)

    bridge, serial, _, made = _bridge(flaky)
    bridge.step(0)
    serial.send(b"ZBB1 0=85\n")
    bridge.step(0)
    assert made == []
    serial.send(b"ZBB1 0=85\n")
    bridge.step(0)
    assert [b.levels for b in made] == [[85]]
    bridge.close()


def test_stop_closes_every_battery():
    """Setting stop ends run() and closes every battery."""
    bridge, serial, _, made = _bridge()
    stop = threading.Event()
    worker = threading.Thread(target=bridge.run, args=(stop,))
    worker.start()
    deadline = time.monotonic() + 5
    while serial.writer is None and time.monotonic() < deadline:
        time.sleep(0.01)
    serial.send(b"ZBB1 0=85 1=72\n")
    while len(made) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.set()
    worker.join(5)
    assert not worker.is_alive()
    assert len(made) == 2 and all(b.closed for b in made)


def test_main_bad_config_returns_2(tmp_path):
    """An unreadable config makes main() exit with status 2."""
    bad = tmp_path / "config.toml"
    bad.write_text("port = [")
    assert main(["--config", str(bad)]) == 2
