# SPDX-License-Identifier: GPL-3.0-only
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    yield


def _tree() -> Path | None:
    env = os.environ.get("QMK_TEST_TREE")
    if env and Path(env).is_dir():
        return Path(env)
    from qmk_firmware_mod import paths

    t = paths.qmk_tree()
    return t if t.is_dir() else None


@pytest.fixture(scope="session")
def tree() -> Path:
    t = _tree()
    if t is None:
        pytest.skip("no QMK tree available (set QMK_TEST_TREE)")
    return t


@pytest.fixture(scope="session")
def table(tree):
    from qmk_firmware_mod.model.keycodes import KeycodeTable

    return KeycodeTable.from_tree(tree)


@pytest.fixture
def keyboard():
    from fake_device import FakeKeyboard

    return FakeKeyboard()


@pytest.fixture
def info():
    from qmk_firmware_mod.device.hid_transport import DeviceInfo

    return DeviceInfo(b"/dev/fake", 0x3434, 0x0F60, "ABC123", "Keychron", "Keychron V6 8K", 1)


@pytest.fixture
def conn(keyboard, info):
    from qmk_firmware_mod.device.connection import Connection

    c = Connection(info, keyboard)
    c.state = c.load(6, 21, 1, "Keychron V6 8K")
    return c


@pytest.fixture
def v6_via(tree):
    p = tree / "keyboards" / "keychron" / "v6_8k" / "via_json" / "v6_8k_ansi_encoder.json"
    if not p.is_file():
        pytest.skip("V6 8K VIA definition not in tree")
    return p
