# SPDX-License-Identifier: GPL-3.0-only
"""Where bundled data and user data live.

Bundled data (QMK tree, toolchain, stock firmware, definitions) is read-only and
lives inside the AppImage. Everything the app writes goes under the XDG data
and config folders.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import APP_ID

_REPO_ROOT = Path(__file__).resolve().parent.parent


def share_dir() -> Path:
    """Folder holding everything bundled with the app."""
    env = os.environ.get("QMK_FIRMWARE_MOD_SHARE")
    if env:
        return Path(env)
    appdir = os.environ.get("APPDIR")
    if appdir:
        return Path(appdir) / "usr" / "share" / APP_ID
    # Source checkout: scripts/fetch_sources.sh fills ./bundle
    return _REPO_ROOT / "bundle"


def qmk_tree() -> Path:
    return share_dir() / "qmk_firmware"


def toolchain_dir() -> Path:
    return share_dir() / "toolchain"


def stock_firmware_dir() -> Path:
    return share_dir() / "firmware"


def definitions_dir() -> Path:
    return share_dir() / "definitions"


def bundled_bin_dir() -> Path:
    """Extra executables (make, dfu-util, flash tools)."""
    appdir = os.environ.get("APPDIR")
    if appdir:
        return Path(appdir) / "usr" / "bin"
    return share_dir() / "bin"


def licenses_dir() -> Path:
    return share_dir() / "licenses"


def _xdg(var: str, fallback: str) -> Path:
    value = os.environ.get(var)
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / fallback


def data_dir() -> Path:
    path = _xdg("XDG_DATA_HOME", ".local/share") / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    path = _xdg("XDG_CONFIG_HOME", ".config") / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def userspace_dir() -> Path:
    path = data_dir() / "userspace"
    path.mkdir(parents=True, exist_ok=True)
    return path


def build_dir() -> Path:
    path = data_dir() / "build"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_firmware_dir() -> Path:
    path = data_dir() / "firmware"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir() -> Path:
    path = data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def udev_dir() -> Path:
    path = data_dir() / "udev"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_definitions_dir() -> Path:
    path = config_dir() / "definitions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_file() -> Path:
    return data_dir() / "qmk_firmware_mod.log"
