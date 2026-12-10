# SPDX-License-Identifier: GPL-3.0-only
"""QMK_Firmware_Mod: configure and flash QMK keyboards on Linux."""

try:
    from ._version import VERSION
except ImportError:  # running from a source checkout
    VERSION = "dev"

APP_NAME = "QMK_Firmware_Mod"
APP_ID = "qmk_firmware_mod"
