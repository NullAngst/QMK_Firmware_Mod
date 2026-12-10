# SPDX-License-Identifier: GPL-3.0-only
"""Run QMK's make build and pick useful facts out of its output."""

from __future__ import annotations

import datetime as _dt
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from . import workspace

ERROR_RE = re.compile(r"^(?P<file>[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<kind>error|warning|fatal error):\s*(?P<msg>.*)$")

# Flash sizes in bytes for MCUs the app knows; used for the size check.
FLASH_SIZES = {
    "AT32F405": 256 * 1024,
    "AT32F415": 256 * 1024,
    "STM32F401": 256 * 1024,
    "STM32F411": 512 * 1024,
    "STM32F072": 128 * 1024,
    "STM32L432": 256 * 1024,
    "WB32F3G71": 128 * 1024,
    "WB32FQ95": 256 * 1024,
}


@dataclass
class Diagnostic:
    file: str
    line: int
    col: int
    kind: str
    message: str


@dataclass
class BuildResult:
    ok: bool
    firmware: Path | None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    size: int = 0
    flash_size: int | None = None
    log: str = ""


def parse_diagnostic(line: str) -> Diagnostic | None:
    m = ERROR_RE.match(line.strip())
    if not m:
        return None
    return Diagnostic(m["file"], int(m["line"]), int(m["col"] or 0), m["kind"], m["msg"])


def build_command(
    target: str,
    keymap: str,
    fmt: str = "bin",
    userspace: Path | None = None,
    build_dir: Path | None = None,
) -> list[str]:
    """The make invocation. The ':bin' goal stops before QMK copies the
    firmware into the (read-only) tree."""
    return [
        "make",
        "-C",
        str(paths.qmk_tree()),
        f"{target}:{keymap}:{fmt}",
        f"QMK_USERSPACE={userspace or paths.userspace_dir()}",
        f"BUILD_DIR={build_dir or paths.build_dir()}",
        "SKIP_GIT=yes",
        # QMK's %.bin rule also copies the firmware into the tree root, which is
        # read-only inside the AppImage. The copy is not needed, so disable it.
        "COPY=true",
        "-j",
        str(max(1, os.cpu_count() or 2)),
    ]


def run(
    target: str,
    keymap: str,
    processor: str = "",
    on_line: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    fmt: str = "bin",
) -> BuildResult:
    cmd = build_command(target, keymap, fmt)
    env = workspace.build_env()
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True, errors="replace"
    )
    lines: list[str] = []
    diags: list[Diagnostic] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip("\n")
        lines.append(line)
        d = parse_diagnostic(line)
        if d:
            diags.append(d)
        if on_line:
            on_line(line)
        if should_stop and should_stop():
            proc.terminate()
            break
    code = proc.wait()
    built = paths.build_dir() / f"{workspace.firmware_target_name(target, keymap)}.{fmt}"
    result = BuildResult(ok=code == 0 and built.is_file(), firmware=None, diagnostics=diags, log="\n".join(lines))
    if result.ok:
        stamp = _dt.datetime.now().strftime("%Y.%m.%d-%H%M")
        out = paths.user_firmware_dir() / f"{workspace.firmware_target_name(target, keymap)}_{stamp}.{fmt}"
        shutil.copy2(built, out)
        result.firmware = out
        result.size = out.stat().st_size
        result.flash_size = FLASH_SIZES.get(processor.upper())
    return result


def source_snippet(diag: Diagnostic, context: int = 3) -> str:
    """Lines around a diagnostic, for the build page."""
    candidates = [Path(diag.file), paths.qmk_tree() / diag.file]
    for path in candidates:
        if path.is_file():
            try:
                text = path.read_text(errors="replace").splitlines()
            except OSError:
                continue
            start = max(0, diag.line - 1 - context)
            end = min(len(text), diag.line + context)
            return "\n".join(f"{n + 1:5d}{'>' if n + 1 == diag.line else ' '} {text[n]}" for n in range(start, end))
    return ""
