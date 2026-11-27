# ZMK split battery over USB → GNOME Power — design

Date: 2026-11-27
Status: draft, awaiting approval (builder check done)

## Intent

The Lily58 is a ZMK split keyboard with a dedicated **dongle** as central;
both halves are BLE peripherals of the dongle, and the dongle is connected to
the PC by **USB**. The dongle already fetches both halves' battery levels
(`CONFIG_ZMK_SPLIT_BLE_CENTRAL_BATTERY_LEVEL_FETCHING=y`), but ZMK only proxies
them to the host over the BLE Battery Service, which a USB host never sees.
BLE-based host tools already tried (zmkBATx, zmk-battery-center) therefore
can't show anything while the dongle is on USB.

Goal: see both halves' battery levels **from the OS**, over USB, integrated in
GNOME's power management.

## Goals

- Both halves appear as separate devices ("Lily58 Left", "Lily58 Right") in
  GNOME **Settings → Power**, with their percentage.
- GNOME's normal low-battery notifications work for them (gsd-power, for free).
- Transport is **USB only**; no BLE connection between PC and keyboard.
- Survives replug of the dongle, suspend/resume, and login/logout.

## Non-goals

- Top-bar widget (possible later: a GNOME extension reading UPower; not now).
- Charging state, voltage, or history — only state of charge.
- Supporting other keyboards / generic ZMK distribution (keep it clean enough
  to be reusable, but don't design for it).
- Other desktops than GNOME (anything UPower-based will likely work, untested).

## Anti-goals

- Patching ZMK core (the config tracks `zmk` `main`; a fork would rot).
- Breaking ZMK Studio on the dongle (it uses its own CDC ACM serial port).
- Running anything as root, or a daemon that needs `sudo` to install beyond a
  one-time udev rule.
- Showing stale numbers as if they were current (a dead half must not keep
  reporting 80% forever).

## Constraints (verified)

- Host: Arch Linux, kernel 7.3, GNOME on Wayland. UPower already shows a
  Logitech HID++ battery, so the UPower → GNOME path works.
- `/dev/uhid` exists (`root:input`, user has ACL + is in `input`); the user is
  in `uucp` (serial ports).
- Dongle: `nice_nano//zmk` + `lily58_dongle` shield, USB ID `1d50:615e`,
  built with `studio-rpc-usb-uart` snippet (one CDC ACM instance already used
  by Studio, `/dev/ttyACM0`).
- ZMK Studio in the pinned ZMK has a fixed set of RPC subsystems
  (core/keymap/behavior) and no extension hook → not usable as transport
  without patching core.
- ZMK raises `zmk_peripheral_battery_state_changed { source, state_of_charge }`
  on the dongle; `source` is the peripheral slot index (0/1), assigned by
  pairing order, **not** by left/right.
- Firmware is built from `~/projects/zmk-config` (west manifest +
  `build.yaml`, also locally with `.zmk/`).

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Dongle exposes HID battery reports itself (extra USB HID interface(s)); kernel creates the power supply directly, no daemon | Most native; but deepest change to ZMK's USB stack, likely needs one HID interface per half (kernel binds one battery per HID device), unproven |
| B | Firmware sends levels over a 2nd CDC ACM serial; GNOME Shell extension reads it and draws a top-bar widget | Widget only: no Power panel, no notifications; extensions break on GNOME upgrades |
| **C** | Same firmware serial link; a user-level host daemon creates two **virtual HID devices via `/dev/uhid`** reporting battery strength; kernel turns them into power supplies → UPower → GNOME | Native Power panel + notifications, firmware change is a self-contained module; costs a small daemon + udev rule |

**Chosen: C** (user decision). A top-bar widget can be added later on top of
UPower without touching this design.

## Design

```
[left half]──BLE──┐
                  ├─[dongle: zmk + battery-bridge module]──USB CDC ACM #2──▶ zmk-battery-bridge daemon
[right half]─BLE──┘        (CDC ACM #1 = ZMK Studio, untouched)                   │ /dev/uhid ×2
                                                                                   ▼
                                                    kernel hid-input battery → power_supply → UPower → GNOME Power
```

Repo layout (`~/projects/zmk-battery-bridge`, one repo, two parts):

- `firmware/` — a Zephyr/ZMK **module** (`zephyr/module.yml`, Kconfig,
  CMake, source), pulled into `zmk-config` via `west.yml`.
- `host/` — the Python daemon, systemd user unit, udev rule, install script.

### 1. Firmware module (dongle only)

- Enabled by `CONFIG_ZMK_BATTERY_BRIDGE=y`, only in the dongle build.
- Adds a **second CDC ACM instance** via devicetree overlay; the module uses it
  through a `chosen` node (e.g. `zmk,battery-bridge-uart`), so Studio's
  `zmk,studio-rpc-uart` instance is untouched.
- Listens to `zmk_peripheral_battery_state_changed`, keeps the last known level
  per slot, and writes a line on each change **and** periodically
  (heartbeat, e.g. every 60 s, so a host that connects later gets values
  promptly).
- Disconnect detection needs no core patch: on a half's disconnect, ZMK's
  split central (`split_central_disconnected` in `split/bluetooth/central.c`)
  already raises `zmk_peripheral_battery_state_changed` with **level 0** for
  that slot. The module therefore reports level 0 as `?` (a half at a true 0%
  is off anyway). The explicit `?` from the dongle is the "dead half" signal;
  the host timeout only covers a silent/dead dongle or port.
- Line protocol, ASCII, one line per update, versioned:
  `ZBB1 0=85 1=72\n` — slot=percent, `?` for unknown/disconnected
  (`ZBB1 0=85 1=?`). Extra fields can be appended later; parser ignores unknown
  tokens.
- Writes are non-blocking; if no host has the port open (DTR low), output is
  dropped. Must never stall the keyboard.

### 2. Host daemon (`zmk-battery-bridge`)

- Python 3, **stdlib only** (termios for the serial port, `os`/`struct` for
  uhid), so no pip/venv needed on Arch.
- Opens the bridge serial port via a stable udev symlink
  (`/dev/zmk-battery-bridge`), not `ttyACMn`.
- For each slot with a known level, creates one uhid device:
  - name `Lily58 Left` / `Lily58 Right` (slot→name mapping configurable,
    default 0=Left, 1=Right). Slots are bound to the bonded peripheral
    addresses (`reserve_peripheral_slot` → `zmk_ble_put_peripheral_addr`), so
    the mapping is stable across reconnects and only changes on re-pairing; a
    one-time manual swap in the config is acceptable (*builder's call*);
  - the daemon creates one device per slot seen, so the count isn't
    hardcoded to two; the dongle's own battery is not reported (USB-powered);
  - HID report descriptor with a **keyboard application collection** (so
    UPower classifies it as a keyboard; no keys are ever sent) plus a
    Generic Device Controls **Battery Strength** input (0–100);
  - sends an input report with the level on each update.
- Staleness: if a slot is `?` or no line arrives for N minutes (default 5),
  **destroy** that virtual device, so GNOME shows nothing rather than a stale
  value.
- Dongle unplug / port error → destroy all devices, retry opening with
  backoff; replug resumes automatically. Survives suspend the same way.
- Runs as a **systemd user service**; logs to the journal. It runs only while
  the user is logged in, which is all that's needed (GNOME shows it only in a
  session). No `enable-linger`. "Survives login/logout" means it starts on
  login and cleans up its devices on logout.
- Config file: `~/.config/zmk-battery-bridge/config.toml` (port path, names,
  stale timeout) — all optional, sensible defaults.

### 3. Host integration

- udev rule (one-time install with pkexec): matches `1d50:615e` and the
  bridge's interface number (read off the real device with
  `udevadm info` after the first flash; set a distinct CDC ACM interface
  string too if the Zephyr USB stack allows it, *builder's call*) → symlink `/dev/zmk-battery-bridge`,
  `TAG+="uaccess"`; ensures `/dev/uhid` is accessible to the session user
  (already true here, rule makes it explicit).
- Install script: copies daemon, unit, rule; `systemctl --user enable --now`.

### 4. zmk-config changes

- This repo becomes its own **GitHub repo** (`Jatus93/zmk-battery-bridge`,
  user decision) so `zmk-config`'s GitHub Actions can fetch it. *My call:*
  public, because a private module would need a token in the zmk-config
  workflow; confirm before the first push.
- `west.yml`: add a `zmk-battery-bridge` project under the existing `jatus93`
  remote, pinned to a tag or commit (not a moving branch), so firmware builds
  are reproducible. For local iteration, `west` can point at the local
  checkout temporarily.
- Dongle `.conf`: `CONFIG_ZMK_BATTERY_BRIDGE=y`; dongle overlay: 2nd CDC ACM
  + chosen node. Halves unchanged.

## Risks to settle first (spike)

1. **UPower/GNOME pick up a uhid-backed battery** and show it in Settings →
   Power with the right kind and name. Verify with a 30-line throwaway script
   before writing firmware. If UPower classifies it as unknown/hidden,
   adjust the descriptor (keyboard collection, vendor/product IDs).
2. **Two CDC ACM instances + Studio** on the nice!nano in current ZMK `main`
   build and enumerate; Studio still connects.

Both spikes are **hard gates**: nothing else is built until they pass. If one
fails, stop and report back with the findings; no automatic fallback to
approach A or B.

## Testing

- Firmware: build in CI (`build.yaml`) and locally; manual check
  `cat /dev/zmk-battery-bridge` shows lines; Studio still works.
- Daemon: unit tests for line parsing, staleness logic, and the HID
  descriptor/report bytes (pure functions); uhid I/O behind a small
  interface so tests use a fake. Manual end-to-end: `upower -d` lists both
  halves; power off a half → its device disappears within the timeout.

## Left to the builder

- Exact Kconfig names, heartbeat interval, file/function layout.
- Exact HID descriptor bytes (within the constraints above).
- Backoff timings, log verbosity.
