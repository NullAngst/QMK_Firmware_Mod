# SPDX-License-Identifier: GPL-3.0-only
import json

import pytest

from qmk_firmware_mod.model import kle, macros, showif
from qmk_firmware_mod.model.definitions import from_via, load_file
from qmk_firmware_mod.model.keycodes import KeycodeError
from qmk_firmware_mod.model.macros import Action

# --- macros ------------------------------------------------------------------

def test_macro_roundtrip():
    m = [Action("text", "Hi!"), Action("tap", 0x28), Action("delay", 250), Action("down", 0xE1), Action("up", 0xE1)]
    raw = macros.encode_macro(m)
    assert raw == b"Hi!\x01\x01\x28\x01\x04250|\x01\x02\xe1\x01\x03\xe1"
    assert macros.decode_macro(raw) == m


def test_macro_buffer_padding_and_limits():
    buf = macros.encode_buffer([[Action("text", "a")], [], [Action("text", "b")]], 16)
    assert buf == b"a\x00\x00b\x00" + bytes(11)
    assert macros.decode_buffer(buf, 4)[2] == [Action("text", "b")]
    with pytest.raises(macros.MacroError):
        macros.encode_buffer([[Action("text", "x" * 20)]], 16)
    with pytest.raises(macros.MacroError):
        macros.encode_macro([Action("tap", 0x7C00)])
    with pytest.raises(macros.MacroError):
        macros.encode_macro([Action("text", "café")])


# --- showIf --------------------------------------------------------------------

def test_showif():
    v = {"id_qmk_rgb_matrix_effect": 19}
    expr = "({id_qmk_rgb_matrix_effect} >= 1 && {id_qmk_rgb_matrix_effect} <= 3) || ({id_qmk_rgb_matrix_effect} >= 18 && {id_qmk_rgb_matrix_effect} <= 20)"
    assert showif.evaluate(expr, v)
    v["id_qmk_rgb_matrix_effect"] = 23
    assert not showif.evaluate(expr, v)
    assert showif.evaluate("!({a} == 1)", {"a": 0})
    assert showif.evaluate("{a} != 1", {"a": 2})


@pytest.mark.parametrize("bad", ["{a} ==", "((1)", "{a} = 1", "__import__('os')", "1 2"])
def test_showif_malformed_shows(bad):
    assert showif.evaluate(bad, {"a": 1}) is True
    with pytest.raises(showif.ShowIfError):
        showif.evaluate_strict(bad, {"a": 1})


# --- KLE -------------------------------------------------------------------------

def test_kle_basic_positions():
    rows = [
        ["0,0", {"x": 0.5}, "0,1"],
        [{"w": 1.5}, "1,0", "1,1\n\n\n0,1", {"x2": -0.25, "w2": 1.5, "h2": 2, "h": 2}, "1,2"],
    ]
    keys = kle.parse(rows)
    assert [(k.row, k.col) for k in keys] == [(0, 0), (0, 1), (1, 0), (1, 1), (1, 2)]
    assert keys[1].x == 1.5
    assert keys[2].w == 1.5 and keys[3].x == 1.5
    assert keys[3].option == (0, 1)
    assert keys[4].h == 2 and keys[4].x2 == -0.25
    assert keys[3].y == 1


def test_kle_encoder_and_rotation():
    rows = [["0,13\n\n\n\n\n\n\n\n\ne0"], [{"r": 15, "rx": 2, "ry": 3, "x": 1}, "1,0"]]
    keys = kle.parse(rows)
    assert keys[0].encoder == 0
    assert keys[1].r == 15 and keys[1].x == 3 and keys[1].y == 3


def test_layout_options_filter():
    rows = [["0,0\n\n\n0,0", "0,0\n\n\n0,1", "0,1"]]
    keys = kle.parse(rows)
    assert len(kle.visible_keys(keys, 0, ["Split"])) == 2
    shown = kle.visible_keys(keys, 1, ["Split"])
    assert [k.option for k in shown] == [(0, 1), None]


def test_v6_definition(v6_via):
    defn = load_file(v6_via)
    assert defn.vid == 0x3434 and defn.pid == 0x0F60
    assert defn.rows == 6 and defn.cols == 21
    assert len(defn.keys) == 109
    assert defn.encoders == 1
    assert any(k.encoder == 0 and (k.row, k.col) == (0, 13) for k in defn.keys)
    assert defn.effect_index("Per Key RGB") == 23
    assert defn.effect_index("Mix RGB") == 24
    assert len(defn.custom_keycodes) == 11


def test_every_bundled_via_definition_parses(tree):
    files = sorted((tree / "keyboards").glob("**/via_json/*.json"))
    if not files:
        pytest.skip("no VIA definitions in tree")
    for path in files:
        defn = from_via(json.loads(path.read_text()))
        assert defn.keys, path
        for k in defn.keys:
            assert 0 <= k.row < defn.rows and 0 <= k.col < defn.cols, (path, k)
        seen = set()
        for k in defn.keys_for_options(0):
            spot = (round(k.x, 2), round(k.y, 2), k.r)
            assert spot not in seen, (path, spot)
            seen.add(spot)


# --- keycodes ---------------------------------------------------------------------

def test_keycode_parse_and_names(table):
    cases = {
        "KC_A": 0x0004,
        "KC_ESC": 0x0029,
        "LCTL(KC_C)": 0x0106,
        "C(S(KC_A))": 0x0304,
        "RALT(KC_E)": 0x1408,
        "MO(1)": 0x5221,
        "TG(3)": 0x5263,
        "LT(1, KC_SPC)": 0x412C,
        "MT(MOD_LCTL | MOD_LSFT, KC_A)": 0x2304,
        "LSFT_T(KC_Z)": 0x221D,
        "OSM(MOD_LSFT)": 0x52A2,
        "TD(2)": 0x5702,
        "QK_BOOT": 0x7C00,
        "0x7E00": 0x7E00,
        "_______": 0x0001,
    }
    for text, code in cases.items():
        assert table.parse(text) == code, text
        assert table.parse(table.to_c(code)) == code, text


@pytest.mark.parametrize("bad", ["KC_NOPE", "LT(1)", "LT(20, KC_A)", "MO(", "LCTL(MO(1))", "KC_A KC_B"])
def test_keycode_parse_errors(table, bad):
    with pytest.raises(KeycodeError):
        table.parse(bad)


def test_every_named_keycode_roundtrips(table):
    for code in table.by_code:
        assert table.parse(table.to_c(code)) == code


def test_legends(table):
    assert table.legend(0x0001) == ["TRNS"]
    assert table.legend(0x0000) == ["NO"]
    assert table.legend(0x412C)[0] == "LT1"
    assert table.legend(0x5221) == ["MO 1"]
    table.set_custom_keycodes([{"name": "Mission Control", "shortName": "MCtrl"}])
    assert table.legend(0x7E00) == ["MCtrl"]
