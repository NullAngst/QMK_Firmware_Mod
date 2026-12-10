# SPDX-License-Identifier: GPL-3.0-only
"""App settings, stored as JSON in the config folder."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .paths import config_dir


@dataclass
class Settings:
    theme: str = "system"  # system, light, dark
    backups_kept: int = 50
    tester_hz: int = 60
    auto_connect: bool = True
    show_raw_console: bool = False
    debug_log: bool = False
    last_board: str = ""

    @classmethod
    def load(cls) -> Settings:
        path = config_dir() / "settings.json"
        s = cls()
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return s
        for key, value in data.items():
            if hasattr(s, key) and isinstance(value, type(getattr(s, key))):
                setattr(s, key, value)
        return s

    def save(self) -> None:
        path = config_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=1))
        tmp.replace(path)
