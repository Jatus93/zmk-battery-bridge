# zmk-battery-bridge

Shows both halves of a ZMK split keyboard (dongle as central, on USB) as
batteries in GNOME Settings → Power, via UPower.

- `firmware/`: Zephyr/ZMK module for the dongle. It adds a second USB CDC ACM
  port and writes `ZBB1 <slot>=<0-100|?> ...` lines on it: once per change and
  as a heartbeat every 60 s.
- `host/`: a stdlib-only Python daemon (user service) that reads those lines
  and creates one uhid virtual HID battery per half. The kernel exposes them as
  `hid-zbb-<slot>-battery-2` power supplies; UPower and GNOME pick them up.

## Requirements

- A ZMK dongle build with `CONFIG_ZMK_SPLIT_BLE_CENTRAL_BATTERY_LEVEL_FETCHING=y`
  and USB CDC ACM (the `studio-rpc-usb-uart` snippet already enables it).
- Linux with systemd, udev, UPower and Python ≥ 3.11 at `/usr/bin/python3`.
- Read/write access to `/dev/uhid`. Most desktops grant it through the `input`
  group or a seat ACL: check with `test -w /dev/uhid && echo ok`. Without it the
  daemon logs a permission hint and shows nothing.

## Firmware setup (zmk-config)

`config/west.yml`:

```yaml
  remotes:
    - name: jatus93
      url-base: https://github.com/Jatus93
  projects:
    - name: zmk-battery-bridge
      remote: jatus93
      revision: v0.1.0
```

Dongle overlay (`boards/shields/<dongle>/<dongle>.overlay`):

```dts
/ {
    chosen {
        zmk,battery-bridge-uart = &battery_bridge_uart;
    };
};

&zephyr_udc0 {
    battery_bridge_uart: battery_bridge_uart {
        compatible = "zephyr,cdc-acm-uart";
    };
};
```

Dongle `.conf`:

```
CONFIG_ZMK_SPLIT_BLE_CENTRAL_BATTERY_LEVEL_FETCHING=y
CONFIG_ZMK_BATTERY_BRIDGE=y
# optional, default 60:
# CONFIG_ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS=60
```

## Install

```sh
host/install.sh             # one polkit prompt for the udev rule
host/install.sh --uninstall # keeps your config file
```

It copies the package to `~/.local/share/zmk-battery-bridge/`, installs and
starts the `zmk-battery-bridge` user unit, writes a starter
`~/.config/zmk-battery-bridge/config.toml` if none exists, and installs
`/etc/udev/rules.d/70-zmk-battery-bridge.rules`. The rule names the bridge port
`/dev/zmk-battery-bridge`, grants the logged-in user access, and starts the
service whenever the dongle is plugged in. Re-running it updates everything.

## Configuration

`~/.config/zmk-battery-bridge/config.toml` (all keys optional):

```toml
port = "/dev/zmk-battery-bridge"
stale_seconds = 300   # remove a half with no report for this long

[names]
"0" = "Lily58 Right"
"1" = "Lily58 Left"
```

**Slot numbers follow the order in which the halves were first paired with
the dongle, not left/right.** On the reference Lily58 dongle slot 0 is the
right half, so the starter config maps `0` to Right. The built-in default (used
when there is no config file) is `0` = Left; if GNOME shows the names swapped,
swap them here and `systemctl --user restart zmk-battery-bridge`.

## What to expect

- The batteries appear at the first report after the port opens: within 60 s
  (the heartbeat), or sooner if a level changes.
- A half that is off or out of range is reported as `?` and disappears.
- Right after a half reconnects the dongle briefly reports `100`, then the real
  level a moment later (it comes from ZMK's battery fetching). GNOME may flash
  100% for a second.
- Unplugging the dongle removes both; the daemon retries the port with a
  backoff (1 s up to 30 s) and recreates them on replug.

## Troubleshooting

```sh
journalctl --user -u zmk-battery-bridge -f    # daemon log (add -v in the unit for debug)
ls -l /dev/zmk-battery-bridge                 # symlink to the bridge ttyACMn?
systemctl --user stop zmk-battery-bridge && cat /dev/zmk-battery-bridge   # raw ZBB1 lines
upower -d | grep -A3 hid-zbb                  # what UPower sees
```

## USB interfaces (lily58_dongle, `1d50:615e`)

Verified on hardware on 2026-11-27, with the `studio-rpc-usb-uart` snippet:

| Interface | Port          | Function           |
|-----------|---------------|--------------------|
| `00`      | `ttyACM0`     | **Battery bridge** |
| `03`      | `ttyACM1`     | ZMK Studio         |

The `ttyACMn` numbers depend on enumeration order, so the udev rule matches
`ID_USB_INTERFACE_NUM=00`, not a device name.
