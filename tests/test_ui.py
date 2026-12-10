# SPDX-License-Identifier: GPL-3.0-only
"""UI smoke tests against the fake keyboard, on Qt's offscreen platform."""

import json
import shutil

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture
def share(tmp_path, tree, monkeypatch):
    share = tmp_path / "share"
    (share / "definitions" / "via").mkdir(parents=True)
    (share / "definitions" / "info").mkdir(parents=True)
    (share / "qmk_firmware").symlink_to(tree)
    shutil.copy(tree / "keyboards/keychron/v6_8k/via_json/v6_8k_ansi_encoder.json", share / "definitions/via/v6.json")
    shutil.copy(__import__("pathlib").Path(__file__).parent / "data/v6_8k_ansi_encoder_info.json", share / "definitions/info/v6.json")
    index = {"version": 1, "boards": {"3434:0F60": [
        {"via": "via/v6.json", "info": "info/v6.json", "target": "keychron/v6_8k/ansi_encoder", "source": "keychron"}]}}
    (share / "definitions" / "index.json").write_text(json.dumps(index))
    monkeypatch.setenv("QMK_FIRMWARE_MOD_SHARE", str(share))
    return share


@pytest.fixture
def window(qtbot, share, info, monkeypatch):
    from fake_device import FakeKeyboard

    from qmk_firmware_mod import themes
    from qmk_firmware_mod.device import hid_transport
    from qmk_firmware_mod.device.worker import DeviceWorker
    from qmk_firmware_mod.settings import Settings
    from qmk_firmware_mod.ui.context import AppContext
    from qmk_firmware_mod.ui.main_window import MainWindow

    monkeypatch.setattr(hid_transport, "enumerate_raw_hid", lambda: [info])
    monkeypatch.setattr(hid_transport, "can_open", lambda p: True)
    kb = FakeKeyboard()
    worker = DeviceWorker(transport_factory=lambda i: kb)
    settings = Settings(auto_connect=False, show_raw_console=True)
    from PyQt6.QtWidgets import QApplication

    themes.apply(QApplication.instance(), "dark")
    ctx = AppContext(settings, worker)
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    with qtbot.waitSignal(ctx.board_loaded, timeout=10000):
        ctx.connect_board(info)
    yield win, ctx, kb
    worker.stop()


def test_every_page_opens(window, qtbot):
    win, ctx, kb = window
    titles = [win.sidebar.item(i).text() for i in range(win.sidebar.count())]
    for expected in ("Devices", "Keymap", "Knob", "Macros", "Lighting", "Performance", "Key tester",
                     "Firmware", "Flash", "Backups", "Profiles", "Raw console", "Settings"):
        assert expected in titles
    for i in range(win.sidebar.count()):
        win.sidebar.setCurrentRow(i)
        qtbot.wait(20)
    assert ctx.state.keychron.led_count == 108


def test_keymap_edit_reaches_keyboard(window, qtbot):
    win, ctx, kb = window
    win.show_page(win.keymap)
    win.keymap._key_clicked(0, 1)
    win.keymap.picker.picked.emit(0x0029)
    qtbot.waitUntil(lambda: kb.key(win.keymap.layer, 0, 1) == 0x0029, timeout=3000)
    win.keymap.undo()
    qtbot.waitUntil(lambda: kb.key(win.keymap.layer, 0, 1) == 0x0004, timeout=3000)


def test_pages_hide_without_features(qtbot, share, info, monkeypatch):
    from fake_device import FakeKeyboard

    from qmk_firmware_mod.device import hid_transport
    from qmk_firmware_mod.device.worker import DeviceWorker
    from qmk_firmware_mod.settings import Settings
    from qmk_firmware_mod.ui.context import AppContext
    from qmk_firmware_mod.ui.main_window import MainWindow

    monkeypatch.setattr(hid_transport, "enumerate_raw_hid", lambda: [info])
    monkeypatch.setattr(hid_transport, "can_open", lambda p: True)
    kb = FakeKeyboard(keychron=False)
    worker = DeviceWorker(transport_factory=lambda i: kb)
    ctx = AppContext(Settings(auto_connect=False), worker)
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    with qtbot.waitSignal(ctx.board_loaded, timeout=10000):
        ctx.connect_board(info)
    titles = [win.sidebar.item(i).text() for i in range(win.sidebar.count())]
    assert "Performance" not in titles
    assert "Raw console" not in titles
    assert "Keymap" in titles
    worker.stop()


def test_lighting_save_writes_once(window, qtbot):
    win, ctx, kb = window
    win.show_page(win.lighting)
    page = win.lighting
    page._pk_fill((10, 255, 255))
    page.colors_send.flush()
    qtbot.waitUntil(lambda: kb.per_key[0] == [10, 255, 255], timeout=3000)
    before = kb.storage_ops
    page.save()
    qtbot.waitUntil(lambda: not page.has_unsaved(), timeout=3000)
    assert kb.storage_ops == before + 1


def test_first_connection_backup(window):
    from qmk_firmware_mod import backups

    win, ctx, kb = window
    assert backups.first_backup_name(ctx.state.device_key) is not None


@pytest.mark.skipif(
    not __import__("os").environ.get("QMK_TEST_FULL_TREE") or not shutil.which("arm-none-eabi-gcc"),
    reason="needs QMK_TEST_FULL_TREE with submodules and an ARM toolchain",
)
def test_firmware_page_builds(window, qtbot):
    win, ctx, kb = window
    win.show_page(win.firmware)
    page = win.firmware
    page.caps_word.setChecked(True)
    page._add_toggle()
    page.generate_and_build()
    qtbot.waitUntil(lambda: page.build_btn.isEnabled() and page.size_label.text() != "", timeout=600000)
    assert page.last_build is not None and page.last_build.is_file(), page.log.toPlainText()[-3000:]
    assert "of 262,144 bytes" in page.size_label.text()
