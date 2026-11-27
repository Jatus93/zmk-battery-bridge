# ZMK Split Battery over USB Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Both Lily58 halves show up as "Lily58 Left" / "Lily58 Right" in GNOME Settings → Power, fed over USB from the ZMK dongle.

**Architecture:** A ZMK/Zephyr module on the dongle writes `ZBB1 0=85 1=72` lines on a second USB CDC ACM port. A stdlib-only Python user service reads them and creates one `/dev/uhid` virtual keyboard per half that reports HID Battery Strength. The kernel turns that into a power supply, and UPower/GNOME pick it up.

**Tech Stack:** C (Zephyr, ZMK `main`), devicetree, Kconfig; Python 3.13 stdlib (`termios`, `selectors`, `struct`, `tomllib`); pytest (dev only, via `uv run --with pytest`); systemd user unit; udev.

**Spec:** `docs/superpowers/specs/2026-11-27-split-battery-usb-design.md`

## Global Constraints

- No patches to ZMK core; everything lives in this module or in `~/projects/zmk-config` config/overlay files.
- Studio's CDC ACM instance (`zmk,studio-rpc-uart`) stays untouched and must keep working.
- Firmware never blocks on output: drop the line when no host has the port open (DTR low) or the TX buffer is full.
- Wire protocol: ASCII, one line per update, `ZBB1 <slot>=<0-100|?> ...\n`; parsers ignore unknown tokens. ZMK level `0` is sent as `?` (ZMK raises level 0 on disconnect).
- Heartbeat default 60 s (`CONFIG_ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS=60`), plus a line on every change.
- Host runtime is Python stdlib only; no pip/venv for running it.
- Device names default `Lily58 Left` (slot 0) / `Lily58 Right` (slot 1); stale timeout default 300 s; config file `~/.config/zmk-battery-bridge/config.toml`, every key optional.
- Serial port path default `/dev/zmk-battery-bridge` (udev symlink), never a raw `ttyACMn`.
- Runs as a systemd **user** service, no root, no `enable-linger`; one-time udev rule installed with `pkexec`.
- Dongle USB ID `1d50:615e`.
- `west.yml` pins this module to a tag or commit, never a moving branch (except temporarily on the feature branch during Task 2–3).
- Both gates (Task 1, Task 2) must pass before any later task starts; on failure **stop and report**, with no fallback to approach A or B.
- Commits: Conventional Commits, one line, English, no Co-Authored-By. Feature branch `feat/battery-bridge` from `develop`, in both repos.

## Review Focus

1. **Kernel GET_REPORT on a uhid battery**: when UPower reads capacity before the first input report, the kernel sends `UHID_GET_REPORT` and waits up to 5 s. The daemon must answer with the current level, or with an error when it has none, and never leave it hanging. Test in Task 5 and Task 7.
2. **Dongle unplugged mid-read / replugged**: the serial read returns an error or EOF. All virtual devices go away and the daemon reopens with backoff without crashing. Test in Task 7.
3. **Garbage or partial lines** (boot noise, a line split across reads, a non-`ZBB1` prefix, out-of-range numbers): ignored, never a crash or a bogus 0%. Test in Task 4 and Task 7.
4. **A half that never connects after the daemon starts**: no device is created for it (no fake 0%). Test in Task 6.
5. **Daemon stopped (logout, `systemctl --user stop`)**: every uhid device is destroyed on SIGTERM, so GNOME doesn't keep ghosts. Test in Task 7.

## File Structure

```
zephyr/module.yml                    # Zephyr module entry: cmake=firmware, kconfig=firmware/Kconfig
firmware/Kconfig                     # ZMK_BATTERY_BRIDGE, ..._HEARTBEAT_SECONDS
firmware/CMakeLists.txt              # adds sources to `app` when enabled
firmware/src/zbb_format.c|.h         # pure line formatter (host-testable)
firmware/src/battery_bridge.c        # event listener, heartbeat, non-blocking UART TX
firmware/tests/test_zbb_format.c     # host gcc unit test for the formatter
firmware/tests/run.sh                # builds + runs the C test
spikes/uhid_battery_spike.py         # Task 1 throwaway, kept as reference
host/zmk_battery_bridge/__init__.py
host/zmk_battery_bridge/protocol.py  # parse_line
host/zmk_battery_bridge/config.py    # Config + load_config
host/zmk_battery_bridge/uhid.py      # report descriptor + uhid event (de)serialization
host/zmk_battery_bridge/tracker.py   # pure staleness/state logic → actions
host/zmk_battery_bridge/device.py    # VirtualBattery: owns one /dev/uhid fd
host/zmk_battery_bridge/serial_port.py # open raw tty, LineReader
host/zmk_battery_bridge/main.py      # event loop, reconnect, signals; `python -m zmk_battery_bridge`
host/zmk_battery_bridge/__main__.py
host/tests/test_*.py
host/packaging/zmk-battery-bridge.service
host/packaging/70-zmk-battery-bridge.rules
host/install.sh
README.md
```

zmk-config (`~/projects/zmk-config`), changed in Tasks 2 and 9:
`config/west.yml`, `boards/shields/lily58_dongle/lily58_dongle.overlay`, `boards/shields/lily58_dongle/lily58_dongle.conf`.

## Execution notes

- **No parallel agents.** The two gates are sequential, the firmware work after them is one small task, and the host tasks share one package and build on each other's interfaces. Splitting would save little wall-clock and lose context.
- **Firmware is built by GitHub Actions** (zmk-config's `build.yml` runs on every push; there is no local Zephyr toolchain). Fetch artifacts with `gh run watch` + `gh run download`. **Flashing needs the user:** ask them to double-tap reset on the dongle, then copy `lily58_dongle-nice_nano-zmk.uf2` to the mounted `NICENANO` drive.
- Pushes go to `Jatus93/zmk-battery-bridge` and to a `feat/battery-bridge` branch of `Jatus93/zmk-config`; both were approved for this work.

---

### Task 1: Gate 1 — GNOME shows a uhid battery (throwaway spike)

**Files:**
- Create: `spikes/uhid_battery_spike.py`

**Interfaces:**
- Produces: the validated HID report descriptor bytes and create2 parameters (bus, vendor/product, uniq), copied verbatim into `uhid.REPORT_DESCRIPTOR` in Task 5. Record them in the spike's docstring.

- [ ] **Step 1: Write the spike.** It opens `/dev/uhid` and sends `UHID_CREATE2` for two devices (`Lily58 Left` uniq `zbb-0`, `Lily58 Right` uniq `zbb-1`, bus `BUS_VIRTUAL` 0x06, vendor 0x1d50, product 0x615e). The descriptor is a keyboard application collection with report ID 1 (8 modifier bits, 1 reserved byte, 6 key bytes) and report ID 2 holding a Generic Device Controls (0x06) Battery Strength (0x20) input, logical 0–100, 8 bits. It sends `UHID_INPUT2` `[0x02, 42]` and `[0x02, 77]`, answers any `UHID_GET_REPORT` with `UHID_GET_REPORT_REPLY` holding the level, sleeps until Ctrl-C, then sends `UHID_DESTROY`.
- [ ] **Step 2: Run it** with `python3 spikes/uhid_battery_spike.py` and keep it running.
- [ ] **Step 3: Verify the kernel side.** Run `ls /sys/class/power_supply/`; expected: `hid-zbb-0-battery` and `hid-zbb-1-battery` with `capacity` 42 / 77.
- [ ] **Step 4: Verify UPower.** Run `upower -d | grep -A12 -i lily58`; expected: two devices, kind `keyboard`, `percentage: 42%` / `77%`, `model: Lily58 Left/Right`.
- [ ] **Step 5: Ask the user** to open GNOME Settings → Power and confirm both appear. If kind is not `keyboard` or the devices are missing, try one descriptor/ID change at a time (e.g. bus 0x03, dropping report IDs). If nothing works, **stop and report**.
- [ ] **Step 6: Commit** `spikes/uhid_battery_spike.py` with the validated parameters in its docstring: `chore: add uhid battery spike (gate 1 passed)`.

### Task 2: Gate 2 — second CDC ACM next to Studio, heartbeat skeleton

**Files:**
- Create: `zephyr/module.yml`, `firmware/Kconfig`, `firmware/CMakeLists.txt`, `firmware/src/battery_bridge.c`
- Modify (zmk-config, branch `feat/battery-bridge` from its current branch): `config/west.yml`, `boards/shields/lily58_dongle/lily58_dongle.overlay`, `boards/shields/lily58_dongle/lily58_dongle.conf`

**Interfaces:**
- Produces: Kconfig `ZMK_BATTERY_BRIDGE` (bool, `depends on USB_CDC_ACM && ZMK_SPLIT_BLE_CENTRAL_BATTERY_LEVEL_FETCHING`) and `ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS` (int, default 60); devicetree chosen `zmk,battery-bridge-uart`; the static non-blocking `bridge_send(const char *line, size_t len)` in `battery_bridge.c` used by Task 3; the USB interface number of the bridge port (recorded in the README, used in Task 8).

- [ ] **Step 1: Module scaffolding.** `zephyr/module.yml` → `build: {cmake: firmware, kconfig: firmware/Kconfig}`. `CMakeLists.txt`: `if(CONFIG_ZMK_BATTERY_BRIDGE) target_sources(app PRIVATE src/battery_bridge.c) endif()`.
- [ ] **Step 2: `battery_bridge.c` skeleton.** Get the device via `DEVICE_DT_GET(DT_CHOSEN(zmk_battery_bridge_uart))`. Use interrupt-driven TX from a ring buffer (`ring_buf`, 256 B); `bridge_send` drops the line if `uart_line_ctrl_get(..., UART_LINE_CTRL_DTR)` reports 0 or the ring lacks space. A `k_work_delayable` heartbeat sends `ZBB1 0=? 1=?\n` every `CONFIG_ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS`. Init with `SYS_INIT(..., APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY)`.
- [ ] **Step 3: zmk-config wiring.** In `lily58_dongle.overlay` add, mirroring the Studio snippet:
  ```dts
  / { chosen { zmk,battery-bridge-uart = &battery_bridge_uart; }; };
  &zephyr_udc0 { battery_bridge_uart: battery_bridge_uart { compatible = "zephyr,cdc-acm-uart"; }; };
  ```
  In `lily58_dongle.conf` add `CONFIG_ZMK_BATTERY_BRIDGE=y`. In `west.yml` add `- name: zmk-battery-bridge`, `remote: jatus93`, `revision: feat/battery-bridge` (temporary; it gets pinned in Task 9).
- [ ] **Step 4: Push both branches and wait for CI.** Run `gh run watch` in zmk-config. Expected: the `lily58_dongle` build succeeds. On a build error, fix it and repeat (at most 3 attempts, then stop and report).
- [ ] **Step 5: Flash the dongle** (user action, see Execution notes).
- [ ] **Step 6: Verify enumeration.** Run `ls /dev/ttyACM*`; expected: two ports. Run `udevadm info /dev/ttyACM1 | grep -E 'ID_USB_INTERFACE_NUM|ID_MODEL_ID'`, and the same for ACM0, to identify the bridge port. Then `timeout 70 cat /dev/ttyACMx`; expected: at least one `ZBB1 0=? 1=?` line.
- [ ] **Step 7: Verify Studio still works.** Ask the user to connect https://zmk.studio over USB; expected: the keymap loads. Also check the keyboard types normally.
- [ ] **Step 8: Commit** in this repo: `feat(firmware): add bridge CDC ACM port with heartbeat`. In zmk-config: `feat: enable battery bridge on dongle`. Record the interface number in `README.md` (stub). **If enumeration or Studio fails: stop and report.**

### Task 3: Firmware — real battery levels

**Files:**
- Create: `firmware/src/zbb_format.h`, `firmware/src/zbb_format.c`, `firmware/tests/test_zbb_format.c`, `firmware/tests/run.sh`
- Modify: `firmware/src/battery_bridge.c`, `firmware/CMakeLists.txt`

**Interfaces:**
- Consumes: `bridge_send` (Task 2); ZMK `zmk_peripheral_battery_state_changed { uint8_t source; uint8_t state_of_charge; }`.
- Produces: `int zbb_format_line(char *buf, size_t buf_len, const uint8_t *levels, size_t count);` returns the length written (excluding NUL), or -1 if `buf_len` is too small. `levels[i] == 0` → `?`; values > 100 are clamped to 100.

- [ ] **Step 1: Write the failing C test** `test_zbb_format.c` (plain `assert`, `strcmp`):
  - `{85, 72}` → `"ZBB1 0=85 1=72\n"`, return 15
  - `{0, 72}` → `"ZBB1 0=? 1=72\n"`
  - `{100, 1}` → `"ZBB1 0=100 1=1\n"`; `{150}` → `"ZBB1 0=100\n"`
  - `count == 0` → `"ZBB1\n"`
  - `buf_len` 8 with `{85,72}` → returns -1, no overflow
  
  `run.sh`: `gcc -Wall -Werror -I../src ../src/zbb_format.c test_zbb_format.c -o /tmp/zbb_test && /tmp/zbb_test`
- [ ] **Step 2: Run** `firmware/tests/run.sh`; expected: compile FAIL (no `zbb_format.c`).
- [ ] **Step 3: Implement `zbb_format_line`** in `zbb_format.c` (plain C, no Zephyr headers, `snprintf`).
- [ ] **Step 4: Run** `firmware/tests/run.sh`; expected: exit 0.
- [ ] **Step 5: Wire it up.** In `battery_bridge.c`, a `ZMK_LISTENER`/`ZMK_SUBSCRIPTION` on `zmk_peripheral_battery_state_changed` stores `state_of_charge` in `static uint8_t levels[CONFIG_ZMK_SPLIT_BLE_CENTRAL_PERIPHERALS]` (ignore `source` out of range), then sends a line immediately. The heartbeat sends the same formatted line. Add `zbb_format.c` to CMake.
- [ ] **Step 6: Push, CI, flash, verify.** Run `cat /dev/ttyACMx`; expected: within 60 s, `ZBB1 0=NN 1=MM` with real values. Ask the user to switch the right half off; expected: within seconds `1=?`, and it returns after the half is back on.
- [ ] **Step 7: Commit** `feat(firmware): report peripheral battery levels`.

### Task 4: Host — protocol parser and config

**Files:**
- Create: `host/zmk_battery_bridge/__init__.py`, `protocol.py`, `config.py`, `host/tests/test_protocol.py`, `host/tests/test_config.py`

**Interfaces:**
- Produces: `parse_line(line: str) -> dict[int, int | None] | None` (None = not a ZBB1 line). `@dataclass(frozen=True) class Config: port: str = "/dev/zmk-battery-bridge"; names: dict[int, str] (default {0: "Lily58 Left", 1: "Lily58 Right"}); stale_seconds: float = 300.0`. `load_config(path: Path) -> Config` (missing file → defaults; TOML keys `port`, `stale_seconds`, `[names]` with string keys `"0"`, `"1"`). `Config.name_for(slot: int) -> str` (unmapped → `f"Lily58 slot {slot}"`).

- [ ] **Step 1: Write failing tests** (run with `cd host && uv run --with pytest pytest -q`):
  - `parse_line("ZBB1 0=85 1=72")` == `{0: 85, 1: 72}`; trailing `\r\n` tolerated
  - `"ZBB1 0=? 1=72"` → `{0: None, 1: 72}`
  - `"ZBB1 0=85 foo 2=x 3=101 1=-5 bat=7"` → `{0: 85}` (bad tokens dropped, out of range dropped)
  - `"ZBB2 0=85"`, `""`, `"garbage\x00\xff"`, `"ZBB1"` → `None`, `None`, `None`, `{}`
  - `load_config(missing)` == `Config()`; a TOML with `stale_seconds = 60` and `[names] "0" = "Right"` overrides only those; malformed TOML → `ValueError` naming the file
- [ ] **Step 2: Run** them; expected: FAIL (import error).
- [ ] **Step 3: Implement** `protocol.py` and `config.py` (`tomllib`).
- [ ] **Step 4: Run** them; expected: PASS.
- [ ] **Step 5: Commit** `feat(host): add line protocol parser and config`.

### Task 5: Host — uhid encoding

**Files:**
- Create: `host/zmk_battery_bridge/uhid.py`, `host/tests/test_uhid.py`

**Interfaces:**
- Consumes: descriptor and parameters from Task 1.
- Produces: constants `UHID_DESTROY=1, UHID_START=2, UHID_STOP=3, UHID_OPEN=4, UHID_CLOSE=5, UHID_OUTPUT=6, UHID_GET_REPORT=9, UHID_GET_REPORT_REPLY=10, UHID_CREATE2=11, UHID_INPUT2=12, UHID_SET_REPORT=13, UHID_SET_REPORT_REPLY=14`; `EVENT_SIZE` (= 4376, sizeof `struct uhid_event`: 4-byte type + the 4372-byte create2 member); `REPORT_DESCRIPTOR: bytes`; `BATTERY_REPORT_ID = 2`; `create2(name: str, uniq: str) -> bytes`; `input2(level: int) -> bytes`; `destroy() -> bytes`; `get_report_reply(req_id: int, level: int | None) -> bytes` (None → err=EIO, empty data); `set_report_reply(req_id: int) -> bytes` (err=EIO); `parse_event(buf: bytes) -> tuple[int, int | None]` (type, and `id` for GET/SET_REPORT, else None). Every builder returns exactly `EVENT_SIZE` bytes.

- [ ] **Step 1: Write failing tests:**
  - `len(create2("Lily58 Left", "zbb-0")) == EVENT_SIZE`; bytes 0–3 == `UHID_CREATE2` LE; name field NUL-padded and truncated to 127; `rd_size` == `len(REPORT_DESCRIPTOR)`; bus == 0x06, vendor 0x1d50, product 0x615e (or whatever Task 1 validated)
  - `REPORT_DESCRIPTOR` equals Task 1's bytes and contains `b"\x05\x06\x09\x20"`
  - `input2(77)`: type `UHID_INPUT2`, size 2, data `b"\x02\x4d"`; `input2(150)` clamps to 100; `input2(-1)` raises `ValueError`
  - `get_report_reply(7, 42)`: id 7, err 0, size 2, data `b"\x02\x2a"`; `get_report_reply(7, None)`: err 5, size 0
  - `parse_event` of a packed GET_REPORT event with id 9 → `(UHID_GET_REPORT, 9)`; a START event → `(UHID_START, None)`; a short buffer → `ValueError`
- [ ] **Step 2: Run**; expected: FAIL.
- [ ] **Step 3: Implement with `struct`** (little-endian, layout per `linux/uhid.h`: `__u32 type` + union; create2 = `128s64s64sHHIIII4096s`; input2 = `H4096s`; get_report_reply = `IHH4096s` for id, err, size).
- [ ] **Step 4: Run**; expected: PASS.
- [ ] **Step 5: Commit** `feat(host): add uhid event encoding`.

### Task 6: Host — battery tracker (pure state logic)

**Files:**
- Create: `host/zmk_battery_bridge/tracker.py`, `host/tests/test_tracker.py`

**Interfaces:**
- Consumes: `parse_line` output shape.
- Produces: `Action = tuple[Literal["set"], int, int] | tuple[Literal["remove"], int]`; `class BatteryTracker(stale_seconds: float)` with `update(levels: dict[int, int | None], now: float) -> list[Action]`, `tick(now: float) -> list[Action]`, `reset() -> list[Action]` (removes all), and the `active: frozenset[int]` property. `set` is emitted only when the value changed or the slot is new.

- [ ] **Step 1: Write failing tests:**
  - first `update({0: 85, 1: 72}, 0)` → `[("set",0,85),("set",1,72)]`; the same update again → `[]`
  - `update({0: 84, 1: 72}, 10)` → `[("set",0,84)]`
  - `update({1: None}, 20)` on active slot 1 → `[("remove",1)]`; `None` on a never-seen slot → `[]`
  - `update({0: None, 1: None}, 0)` from empty → `[]`, `active == frozenset()` (Review Focus 4)
  - a slot updated at t=0, `tick(299)` → `[]`, `tick(301)` → `[("remove",0)]` (stale_seconds=300); a heartbeat with the same value refreshes the timestamp, so after `update` at 200 → `tick(301)` == `[]`
  - `reset()` with slots 0 and 1 active → both removed; then `active` is empty
- [ ] **Step 2: Run**; expected: FAIL.
- [ ] **Step 3: Implement** `BatteryTracker`.
- [ ] **Step 4: Run**; expected: PASS.
- [ ] **Step 5: Commit** `feat(host): add battery staleness tracker`.

### Task 7: Host — devices, serial reader, event loop

**Files:**
- Create: `host/zmk_battery_bridge/device.py`, `serial_port.py`, `main.py`, `__main__.py`, `host/tests/test_device.py`, `host/tests/test_serial_port.py`, `host/tests/test_main.py`

**Interfaces:**
- Consumes: Tasks 4–6.
- Produces:
  - `class VirtualBattery(name: str, uniq: str, opener: Callable[[], int] = open_uhid)`: `level: int`, `fileno() -> int`, `set_level(level: int) -> None` (first call creates the device, then sends input2), `handle_event() -> None` (reads one event and answers GET_REPORT with the current level, SET_REPORT with EIO, ignores others), `close() -> None` (destroy + close fd; idempotent). The uniq is `f"zbb-{slot}"`.
  - `open_serial(path: str) -> int` (O_RDWR|O_NOCTTY|O_NONBLOCK, `tty.setraw`); `class LineReader`: `feed(data: bytes) -> list[str]` (splits on `\n`, keeps the partial tail, decodes ASCII with `errors="replace"`, drops lines > 256 chars).
  - `class Bridge(config: Config, battery_factory=VirtualBattery, serial_opener=open_serial, clock=time.monotonic)` with `run(stop: threading.Event | None = None) -> None`; `main(argv: list[str] | None = None) -> int` (`--config PATH`, `-v`).
  - Loop: a `selectors` loop over the serial fd + every battery fd, 1 s timeout → `tracker.tick`. On serial EOF/`OSError`: `reset()` (close all batteries), then reopen with backoff 1, 2, 4 … capped at 30 s, logging once per state change. SIGTERM/SIGINT → close all and exit 0.

- [ ] **Step 1: Write failing tests** using fakes (an `os.pipe` or `socketpair` standing in for the uhid fd and the serial fd; a fake clock):
  - `VirtualBattery.set_level(42)` writes create2 then input2(42) to the fake fd; a second `set_level(42)` writes only input2
  - a GET_REPORT(id=3) written into the fake fd → `handle_event()` writes `get_report_reply(3, 42)` (Review Focus 1); before any level → reply with err EIO
  - `close()` writes destroy once; a second `close()` is a no-op
  - `LineReader.feed(b"ZBB1 0=8")` → `[]`, then `feed(b"5\nZBB1 1=7")` → `["ZBB1 0=85"]`; `feed(b"\xff\xfe\n")` → one line that `parse_line` rejects (Review Focus 3)
  - Bridge: feed `ZBB1 0=85 1=72\n` → two fake batteries created with levels 85/72, names from config; close the serial pipe → both batteries closed, opener retried after the backoff (fake clock) (Review Focus 2)
  - Bridge: set `stop` → every battery closed (Review Focus 5)
- [ ] **Step 2: Run**; expected: FAIL.
- [ ] **Step 3: Implement** `device.py`, `serial_port.py`, `main.py`, `__main__.py`. Logging goes through `logging` to stderr (the journal captures it).
- [ ] **Step 4: Run** the whole suite; expected: PASS.
- [ ] **Step 5: Manual end-to-end** (dongle flashed from Task 3). Write a scratch config with `port = "/dev/ttyACMx"` (the bridge port from Task 2), then run `cd host && python3 -m zmk_battery_bridge -v --config <scratch config>`. Expected: `upower -d` lists `Lily58 Left/Right` with real percentages. Ctrl-C → both disappear.
- [ ] **Step 6: Commit** `feat(host): add uhid devices, serial reader and event loop`.

### Task 8: Packaging — udev, systemd, installer, README

**Files:**
- Create: `host/packaging/70-zmk-battery-bridge.rules`, `host/packaging/zmk-battery-bridge.service`, `host/install.sh`, `README.md`

**Interfaces:**
- Consumes: the interface number from Task 2; `python3 -m zmk_battery_bridge` from Task 7.

- [ ] **Step 1: udev rule:**
  ```
  SUBSYSTEM=="tty", ATTRS{idVendor}=="1d50", ATTRS{idProduct}=="615e", ENV{ID_USB_INTERFACE_NUM}=="<NN from Task 2>", SYMLINK+="zmk-battery-bridge", TAG+="uaccess", TAG+="systemd", ENV{SYSTEMD_USER_WANTS}+="zmk-battery-bridge.service"
  KERNEL=="uhid", TAG+="uaccess"
  ```
- [ ] **Step 2: User unit:** `ExecStart=/usr/bin/python3 -m zmk_battery_bridge` with `Environment=PYTHONPATH=%h/.local/share/zmk-battery-bridge`, `Restart=on-failure`, `RestartSec=5`, `WantedBy=default.target`.
- [ ] **Step 3: `install.sh`** (idempotent, `set -euo pipefail`):
  - copy the package to `~/.local/share/zmk-battery-bridge/` and the unit to `~/.config/systemd/user/`
  - `pkexec install -m644` the rule to `/etc/udev/rules.d/`, then `pkexec udevadm control --reload` and `udevadm trigger`
  - `systemctl --user daemon-reload && systemctl --user enable --now zmk-battery-bridge`
  - `--uninstall` reverses all of it
- [ ] **Step 4: Verify.** Run `host/install.sh`. Expected:
  - `ls -l /dev/zmk-battery-bridge` → symlink to the bridge `ttyACMn`
  - `systemctl --user status zmk-battery-bridge` → active
  - `upower -d` shows both halves
  - the user confirms GNOME Settings → Power
  - unplug the dongle → both disappear; replug → back within ~60 s
  - suspend/resume → back
  - a half switched off → it disappears
- [ ] **Step 5: README:** what it is, requirements, the firmware setup snippets (west.yml, overlay, conf), installing and uninstalling, the slot-swap config, troubleshooting (`journalctl --user -u zmk-battery-bridge`, `cat /dev/zmk-battery-bridge`).
- [ ] **Step 6: Commit** `feat: add udev rule, systemd unit and installer`.

### Task 9: Release and pin

**Files:**
- Modify (zmk-config): `config/west.yml`

- [ ] **Step 1:** Merge `feat/battery-bridge` → `develop` → `main` in this repo, after the user agrees. Tag `v0.1.0` and push the tag.
- [ ] **Step 2:** In zmk-config, set `revision: v0.1.0`. Push; expected: CI is green with the same dongle artifact behavior (flash and do one `cat` check).
- [ ] **Step 3: Commit** in zmk-config: `chore: pin zmk-battery-bridge to v0.1.0`. Ask the user how to merge the zmk-config branch (it is their repo's workflow).
