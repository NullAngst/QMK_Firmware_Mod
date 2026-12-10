# SPDX-License-Identifier: GPL-3.0-only
"""Environment for running QMK's build and flash tools.

The bundled QMK tree is read-only. Generated keymaps live in a QMK userspace
overlay and build output goes to BUILD_DIR, both under the user's data folder.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from .. import paths

KEYMAP_NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def valid_keymap_name(name: str) -> bool:
    return bool(KEYMAP_NAME_RE.match(name)) and name not in ("default", "keychron", "via")


def tool_path_entries() -> list[str]:
    entries = []
    tc = paths.toolchain_dir()
    if tc.is_dir():
        for sub in sorted(tc.glob("**/bin")):
            if sub.is_dir():
                entries.append(str(sub))
    bundled = paths.bundled_bin_dir()
    if bundled.is_dir():
        entries.append(str(bundled))
    # The interpreter running the app also provides the qmk CLI.
    entries.append(str(Path(sys.executable).parent))
    return entries


def build_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(tool_path_entries() + [env.get("PATH", "")])
    env["QMK_HOME"] = str(paths.qmk_tree())
    env["QMK_USERSPACE"] = str(paths.userspace_dir())
    env["SKIP_GIT"] = "yes"
    env.setdefault("LC_ALL", "C")
    # QMK's CLI reads its own config; keep it out of the user's real one.
    env["XDG_CONFIG_HOME"] = str(paths.data_dir() / "qmk_config")
    return env


def which(tool: str) -> str | None:
    return shutil.which(tool, path=build_env()["PATH"])


def keymap_dir(target: str, name: str) -> Path:
    return paths.userspace_dir() / "keyboards" / target / "keymaps" / name


def firmware_target_name(target: str, keymap: str) -> str:
    return f"{target.replace('/', '_')}_{keymap}"


def tree_available() -> bool:
    return (paths.qmk_tree() / "Makefile").is_file()


def missing_tools() -> list[str]:
    needed = ["make", "arm-none-eabi-gcc", "qmk"]
    return [t for t in needed if which(t) is None]
