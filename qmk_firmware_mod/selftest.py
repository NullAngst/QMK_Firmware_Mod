# SPDX-License-Identifier: GPL-3.0-only
"""--self-test: prove a built AppImage carries everything it needs.

Run in CI with --appimage-extract-and-run. Exits non-zero on the first failure.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import paths
from .firmware import build, workspace

TEST_TARGET = "keychron/v6_8k/ansi_encoder"


def _check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'ok' if ok else 'FAIL'}] {name}{': ' + detail if detail else ''}", flush=True)
    return ok


def _version(cmd: list[str], env: dict) -> tuple[bool, str]:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    text = (out.stdout or out.stderr).strip().splitlines()
    return out.returncode == 0, text[0] if text else ""


def run(argv: list[str]) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ok = True
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication(argv[:1])
        from . import themes

        themes.apply(app, "dark")
        ok &= _check("PyQt6 and themes", True)
    except Exception as exc:  # noqa: BLE001
        ok &= _check("PyQt6 and themes", False, str(exc))
    try:
        import pyudev  # noqa: F401

        from .device import hid_transport

        hid_transport.enumerate_raw_hid()
        ok &= _check("pyudev and hidraw enumeration", True)
    except Exception as exc:  # noqa: BLE001
        ok &= _check("pyudev and hidraw enumeration", False, str(exc))

    ok &= _check("bundled QMK tree", workspace.tree_available(), str(paths.qmk_tree()))
    env = workspace.build_env()
    for tool in (["make", "--version"], ["arm-none-eabi-gcc", "--version"], ["dfu-util", "--version"],
                 ["dfu-suffix", "--version"], ["qmk", "--version"]):
        good, line = _version(tool, env)
        ok &= _check(tool[0], good, line)

    from .model.definitions import DefinitionLibrary
    from .model.keycodes import load_table

    table = load_table(paths.definitions_dir(), paths.qmk_tree())
    ok &= _check("keycode table", len(table.by_code) > 200, f"{len(table.by_code)} keycodes")
    lib = DefinitionLibrary(paths.definitions_dir(), Path(tempfile.mkdtemp()))
    defn = lib.lookup(0x3434, 0x0F60)
    ok &= _check("V6 8K definition", defn is not None and len(defn.keys) == 109 and bool(defn.layouts))

    from .firmware import stock

    items = stock.for_board(0x3434, 0x0F60)
    ok &= _check("V6 8K stock firmware", bool(items), items[0].file.name if items else "missing")

    if "--no-build" not in argv and ok:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            us, bdir = tmpdir / "userspace", tmpdir / "build"
            us.mkdir()
            cmd = build.build_command(TEST_TARGET, "keychron", userspace=us, build_dir=bdir)
            proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
            out = bdir / f"{workspace.firmware_target_name(TEST_TARGET, 'keychron')}.bin"
            good = proc.returncode == 0 and out.is_file()
            if not good:
                print(proc.stdout[-4000:], proc.stderr[-2000:], sep="\n")
            ok &= _check("compile keychron/v6_8k/ansi_encoder:keychron", good,
                         f"{out.stat().st_size} bytes" if good else "")
            shutil.rmtree(bdir, ignore_errors=True)
    print("SELF-TEST PASSED" if ok else "SELF-TEST FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv))
