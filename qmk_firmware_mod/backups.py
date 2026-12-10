# SPDX-License-Identifier: GPL-3.0-only
"""Automatic backups of a board's live configuration."""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path

from .model import profile
from .model.state import BoardState
from .paths import backups_dir

DEFAULT_KEEP = 50
FIRST_MARKER = "first_backup"


@dataclass
class Backup:
    path: Path
    when: str
    reason: str
    first: bool


def board_dir(device_key: str) -> Path:
    path = backups_dir() / device_key
    path.mkdir(parents=True, exist_ok=True)
    return path


def save(state: BoardState, reason: str, keep: int = DEFAULT_KEEP) -> Path:
    folder = board_dir(state.device_key)
    stamp = _dt.datetime.now().strftime("%Y.%m.%d-%H%M%S")
    path = folder / f"{stamp}.json"
    n = 1
    while path.exists():
        path = folder / f"{stamp}_{n}.json"
        n += 1
    data = profile.to_profile(state)
    data["backup_reason"] = reason
    first_file = folder / FIRST_MARKER
    if not first_file.exists():
        first_file.write_text(path.name)
    profile.save(data, path)
    prune(state.device_key, keep)
    return path


def first_backup_name(device_key: str) -> str | None:
    marker = board_dir(device_key) / FIRST_MARKER
    return marker.read_text().strip() if marker.exists() else None


def list_backups(device_key: str) -> list[Backup]:
    folder = board_dir(device_key)
    first = first_backup_name(device_key)
    out = []
    for path in sorted(folder.glob("*.json"), reverse=True):
        reason = ""
        try:
            reason = json.loads(path.read_text()).get("backup_reason", "")
        except (OSError, ValueError):
            pass
        out.append(Backup(path=path, when=path.stem, reason=reason, first=path.name == first))
    return out


def prune(device_key: str, keep: int = DEFAULT_KEEP) -> None:
    """Keep the newest `keep` backups. The board's first backup is never removed."""
    backups = list_backups(device_key)
    regular = [b for b in backups if not b.first]
    for old in regular[keep:]:
        old.path.unlink(missing_ok=True)
