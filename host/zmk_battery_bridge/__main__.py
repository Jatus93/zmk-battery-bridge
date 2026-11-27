# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the bridge daemon: ``python3 -m zmk_battery_bridge``."""

from .main import main

raise SystemExit(main())
