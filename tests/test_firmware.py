# SPDX-License-Identifier: GPL-3.0-only
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from qmk_firmware_mod.firmware import build, flash, generator
from qmk_firmware_mod.model.definitions import apply_qmk_info, load_file


def _v6_definition(tree: Path):
    defn = load_file(tree / "keyboards/keychron/v6_8k/via_json/v6_8k_ansi_encoder.json")
    info_file = Path(__file__).parent / "data" / "v6_8k_ansi_encoder_info.json"
    if not info_file.is_file():
        pytest.skip("V6 8K QMK info fixture missing")
    apply_qmk_info(defn, json.loads(info_file.read_text()), "keychron/v6_8k/ansi_encoder")
    return defn


def full_features(table):
    g = generator
    return g.Features(
        tap_dances=[g.TapDance(4, 5, table.parse("MO(1)")), g.TapDance(6, 0, table.parse("LCTL(KC_C)"))],
        combos=[g.Combo([4, 5], 0x29)],
        key_overrides=[g.KeyOverride(["SHIFT"], 0x2A, 0x4C)],
        caps_word=True,
        both_shifts_caps_word=True,
        auto_shift=True,
        repeat_key=True,
        permissive_hold=True,
        quick_tap_term=120,
        layer_colors={"1": [85, 255, 200], "3": [0, 255, 255]},
        layer_lighting_only_mapped=True,
        toggles=[g.Toggle("Gaming mode", False, "Disable Win key")],
        deferred_exec=True,
        code={
            "globals": "static uint32_t blink(uint32_t t, void *a) { return 0; }",
            "process_record_user": "if (keycode == KC_F13 && record->event.pressed) { defer_exec(100, blink, NULL); }",
            "shutdown_user": "rgb_matrix_set_color_all(0, 0, 0);",
        },
    )


def _state(conn, table):
    st = conn.state
    st.keymap[0][0][0] = table.parse("LT(1, KC_ESC)")
    st.keymap[0][1][0] = table.parse("MT(MOD_LCTL | MOD_LSFT, KC_A)")
    st.keymap[1][0][1] = table.parse("QK_KB_3")
    st.keymap[2][0][3] = table.parse("TD(0)")
    st.keymap[3][0][4] = table.parse("LCTL(LSFT(KC_T))")
    st.keymap[3][0][6] = table.parse("QK_BOOT")
    return st


def test_generate_contents(tree, table, conn, tmp_path):
    defn = _v6_definition(tree)
    st = _state(conn, table)
    gen = generator.generate(st, defn, table, full_features(table), "mine")
    km = gen.files["keymap.c"]
    assert "LAYOUT_ansi_109(" in km
    assert "LT(1, KC_ESCAPE)" in km
    assert "MT(MOD_LCTL | MOD_LSFT, KC_A)" in km
    assert "ENCODER_CCW_CW(" in km
    assert "eeconfig_update_user(user_config.raw)" in km
    assert "TOG_GAMING_MODE = QK_USER_0 + 1" in km
    assert "rgb_matrix_indicators_advanced_user" in km
    assert "// --- user code: process_record_user ---" in km
    rules = gen.files["rules.mk"]
    for flag in ("VIA_ENABLE", "TAP_DANCE_ENABLE", "COMBO_ENABLE", "KEY_OVERRIDE_ENABLE", "DEFERRED_EXEC_ENABLE"):
        assert f"{flag} = yes" in rules
    folder = tmp_path / "mine"
    generator.write(folder, gen)
    assert generator.hand_edited(folder) == []
    (folder / "keymap.c").write_text(km + "// edit\n")
    assert generator.hand_edited(folder) == ["keymap.c"]
    with pytest.raises(generator.GeneratorError):
        generator.write(folder, gen)
    loaded = generator.load_features(folder)
    assert loaded.toggles[0].name == "Gaming mode"
    assert generator.custom_keycode_names(folder)[0x7E41][0] == "TOG_GAMING_MODE"


def test_generator_rejects_layer_key_in_tap_dance(tree, table, conn):
    defn = _v6_definition(tree)
    f = generator.Features(tap_dances=[generator.TapDance(table.parse("TG(1)"), 0, 0)])
    with pytest.raises(generator.GeneratorError):
        generator.generate(conn.state, defn, table, f, "x")


@pytest.mark.skipif(
    not os.environ.get("QMK_TEST_FULL_TREE") or not shutil.which("arm-none-eabi-gcc"),
    reason="needs QMK_TEST_FULL_TREE with submodules and an ARM toolchain",
)
def test_generated_keymap_compiles_against_read_only_tree(table, conn, tmp_path, monkeypatch):
    full = Path(os.environ["QMK_TEST_FULL_TREE"])
    defn = _v6_definition(full)
    gen = generator.generate(_state(conn, table), defn, table, full_features(table), "qfmtest")
    us = tmp_path / "us"
    generator.write(us / "keyboards/keychron/v6_8k/ansi_encoder/keymaps/qfmtest", gen)
    bdir = tmp_path / "build"
    monkeypatch.setenv("QMK_FIRMWARE_MOD_SHARE", str(tmp_path / "share"))
    (tmp_path / "share").mkdir()
    (tmp_path / "share" / "qmk_firmware").symlink_to(full)
    cmd = build.build_command("keychron/v6_8k/ansi_encoder", "qfmtest", userspace=us, build_dir=bdir)
    proc = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, "QMK_HOME": str(full)})
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-2000:]
    assert (bdir / "keychron_v6_8k_ansi_encoder_qfmtest.bin").stat().st_size > 10000
    assert " error" not in proc.stdout


def test_parse_diagnostic():
    d = build.parse_diagnostic("keyboards/x/keymap.c:12:5: error: 'FOO' undeclared")
    assert d.file == "keyboards/x/keymap.c" and d.line == 12 and d.col == 5 and d.kind == "error"
    assert build.parse_diagnostic("Compiling: quantum/foo.c [OK]") is None


def test_flash_commands(tmp_path):
    fw = tmp_path / "a.bin"
    assert flash.command_for("at32-dfu", fw) == [
        "dfu-util", "-d", "2E3C:DF11", "-a", "0", "-s", "0x08000000:leave", "-D", str(fw),
    ]
    assert flash.command_for("stm32-dfu", fw)[2] == "0483:DF11"
    assert flash.command_for("wb32-dfu", fw)[0] == "wb32-dfu-updater_cli"
    assert flash.command_for("caterina", fw, "atmega32u4") == ["qmk", "flash", "-m", "atmega32u4", str(fw)]
    assert flash.enter_instructions("keychron/v6_8k/ansi_encoder").startswith("Unplug the keyboard, hold Esc")
    assert flash.all_bootloader_ids()[(0x2E3C, 0xDF11)] == "at32-dfu"
