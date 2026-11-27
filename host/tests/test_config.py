# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for config loading."""

import pytest

from zmk_battery_bridge.config import Config, load_config


def test_missing_file_gives_defaults(tmp_path):
    """A missing config file yields the default Config."""
    assert load_config(tmp_path / "nope.toml") == Config()


def test_defaults():
    """Defaults match the documented values."""
    cfg = Config()
    assert cfg.port == "/dev/zmk-battery-bridge"
    assert cfg.names == {0: "Lily58 Left", 1: "Lily58 Right"}
    assert cfg.stale_seconds == 300.0


def test_overrides_only_given_keys(tmp_path):
    """Keys present in the file override defaults; others keep them."""
    path = tmp_path / "config.toml"
    path.write_text('stale_seconds = 60\n[names]\n"0" = "Right"\n')
    cfg = load_config(path)
    assert cfg.stale_seconds == 60.0
    assert cfg.names == {0: "Right", 1: "Lily58 Right"}
    assert cfg.port == "/dev/zmk-battery-bridge"


def test_malformed_toml_names_file(tmp_path):
    """Malformed TOML raises ValueError mentioning the file path."""
    path = tmp_path / "bad.toml"
    path.write_text("stale_seconds = = 3\n")
    with pytest.raises(ValueError, match="bad.toml"):
        load_config(path)


def test_name_for_unmapped_slot():
    """Slots without a configured name get a generic one."""
    assert Config().name_for(0) == "Lily58 Left"
    assert Config().name_for(5) == "Lily58 slot 5"
