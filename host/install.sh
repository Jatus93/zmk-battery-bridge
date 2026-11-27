#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Install (or with --uninstall, remove) the zmk-battery-bridge host daemon:
# package -> ~/.local/share, user unit -> ~/.config/systemd/user, udev rule ->
# /etc/udev/rules.d (via pkexec). Safe to re-run.
set -euo pipefail

#: Directory holding this script (the repo's host/ folder).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
#: Installed package root, put on PYTHONPATH by the unit.
SHARE="$HOME/.local/share/zmk-battery-bridge"
#: User unit directory.
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
#: User config file the daemon reads.
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/zmk-battery-bridge/config.toml"
#: Installed udev rule.
RULE=/etc/udev/rules.d/70-zmk-battery-bridge.rules
#: Unit name.
UNIT=zmk-battery-bridge.service

# Copy the Python package, replacing any older copy.
install_package() {
    rm -rf "$SHARE/zmk_battery_bridge"
    mkdir -p "$SHARE"
    cp -r "$HERE/zmk_battery_bridge" "$SHARE/"
    find "$SHARE" -name __pycache__ -prune -exec rm -rf {} +
}

# Write a starter config unless the user already has one.
install_config() {
    [[ -e "$CONFIG" ]] && return
    mkdir -p "$(dirname "$CONFIG")"
    cat > "$CONFIG" <<'TOML'
# zmk-battery-bridge config. Slots follow the order the halves were first
# paired with the dongle; if GNOME shows the names swapped, swap them here.
port = "/dev/zmk-battery-bridge"

[names]
"0" = "Lily58 Right"
"1" = "Lily58 Left"
TOML
    echo "wrote $CONFIG"
}

# Install the udev rule as root (one polkit prompt), only if it changed.
install_rule() {
    if cmp -s "$HERE/packaging/70-zmk-battery-bridge.rules" "$RULE"; then
        return
    fi
    pkexec /bin/sh -c 'install -m644 "$1" "$2" && udevadm control --reload && udevadm trigger --subsystem-match=tty --action=add' \
        sh "$HERE/packaging/70-zmk-battery-bridge.rules" "$RULE"
}

# Install and start the user unit.
install_unit() {
    mkdir -p "$UNIT_DIR"
    install -m644 "$HERE/packaging/$UNIT" "$UNIT_DIR/$UNIT"
    systemctl --user daemon-reload
    systemctl --user enable "$UNIT"
    systemctl --user restart "$UNIT"
}

# Remove everything install did, except the user's config.
uninstall() {
    systemctl --user disable --now "$UNIT" 2>/dev/null || true
    rm -f "$UNIT_DIR/$UNIT"
    systemctl --user daemon-reload
    rm -rf "$SHARE"
    if [[ -e "$RULE" ]]; then
        pkexec /bin/sh -c 'rm -f "$1" && udevadm control --reload' sh "$RULE"
    fi
    echo "uninstalled; kept $CONFIG"
}

case "${1:-}" in
    --uninstall) uninstall ;;
    "") install_package; install_config; install_rule; install_unit
        echo "installed; logs: journalctl --user -u $UNIT -f" ;;
    *) echo "usage: $0 [--uninstall]" >&2; exit 2 ;;
esac
