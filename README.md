# zmk-battery-bridge

Shows both halves of a ZMK split keyboard (dongle as central, on USB) as
batteries in GNOME Settings → Power.

- `firmware/`: Zephyr/ZMK module for the dongle. It adds a second USB CDC ACM
  port and writes `ZBB1 <slot>=<0-100|?> ...` lines on it.
- `host/`: user-level daemon that turns those lines into uhid virtual HID
  batteries (work in progress).

## USB interfaces (lily58_dongle, `1d50:615e`)

Verified on hardware on 2026-11-27, with the `studio-rpc-usb-uart` snippet:

| Interface | Port          | Function           |
|-----------|---------------|--------------------|
| `00`      | `ttyACM0`     | **Battery bridge** |
| `03`      | `ttyACM1`     | ZMK Studio         |

The `ttyACMn` numbers depend on enumeration order, so the udev rule matches
`ID_USB_INTERFACE_NUM=00`, not a device name.
