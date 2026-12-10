# SPDX-License-Identifier: GPL-3.0-only
"""Turn a live keymap plus feature settings into QMK keymap source.

Output: keymap.c, rules.mk, config.h and a sidecar qmk_firmware_mod.json that
records what was generated (so the app can regenerate and notice hand edits).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..model.definitions import Definition
from ..model.keycodes import KeycodeTable
from ..model.state import BoardState

SIDECAR = "qmk_firmware_mod.json"
GENERATED_FILES = ("keymap.c", "rules.mk", "config.h")

HOOK_SLOTS = {
    "globals": "Code placed at file scope: includes, variables, helper functions, deferred exec callbacks.",
    "process_record_user": "Runs on every key press and release. Return false to stop QMK handling the key.",
    "keyboard_post_init_user": "Runs once when the keyboard finishes starting up.",
    "layer_state_set_user": "Runs when layers change. `state` holds the new layer state.",
    "housekeeping_task_user": "Runs every loop. Keep it short.",
    "matrix_scan_user": "Runs on every matrix scan, thousands of times a second. Keep it very short.",
    "suspend_power_down_user": "Runs while the computer is asleep.",
    "suspend_wakeup_init_user": "Runs when the computer wakes up.",
    "shutdown_user": "Runs before a reset or a jump to the bootloader. `jump_to_bootloader` says which.",
}


class GeneratorError(ValueError):
    pass


@dataclass
class TapDance:
    tap: int = 0
    double_tap: int = 0
    hold: int = 0


@dataclass
class Combo:
    keys: list[int] = field(default_factory=list)
    result: int = 0


@dataclass
class KeyOverride:
    mods: list[str] = field(default_factory=lambda: ["SHIFT"])  # CTRL SHIFT ALT GUI
    trigger: int = 0
    replacement: int = 0


@dataclass
class Toggle:
    name: str
    default: bool = False
    description: str = ""


@dataclass
class Features:
    tap_dances: list[TapDance] = field(default_factory=list)
    combos: list[Combo] = field(default_factory=list)
    combo_term: int = 50
    key_overrides: list[KeyOverride] = field(default_factory=list)
    caps_word: bool = False
    both_shifts_caps_word: bool = False
    auto_shift: bool = False
    auto_shift_timeout: int = 175
    repeat_key: bool = False
    tapping_term: int = 200
    quick_tap_term: int | None = None
    permissive_hold: bool = False
    hold_on_other_key_press: bool = False
    layer_colors: dict[str, list[int]] = field(default_factory=dict)  # layer -> [h, s, v]
    layer_lighting_only_mapped: bool = False
    layer_lighting_toggle: bool = True
    toggles: list[Toggle] = field(default_factory=list)
    deferred_exec: bool = False
    code: dict[str, str] = field(default_factory=dict)  # slot -> C source

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> Features:
        f = cls()
        for key, value in data.items():
            if not hasattr(f, key):
                continue
            if key == "tap_dances":
                value = [TapDance(**v) for v in value]
            elif key == "combos":
                value = [Combo(**v) for v in value]
            elif key == "key_overrides":
                value = [KeyOverride(**v) for v in value]
            elif key == "toggles":
                value = [Toggle(**v) for v in value]
            setattr(f, key, value)
        return f

    def all_toggles(self) -> list[Toggle]:
        out = []
        if self.layer_colors and self.layer_lighting_toggle:
            out.append(Toggle("layer_lighting", True, "Layer lighting on/off"))
        out += self.toggles
        return out


def _c_ident(name: str) -> str:
    out = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name.strip().lower())
    if not out or out[0].isdigit():
        out = "t_" + out
    return out


def toggle_keycode_names(features: Features) -> list[str]:
    return [f"TOG_{_c_ident(t.name).upper()}" for t in features.all_toggles()]


def _mod_mask(mods: list[str]) -> str:
    names = {"CTRL": "MOD_MASK_CTRL", "SHIFT": "MOD_MASK_SHIFT", "ALT": "MOD_MASK_ALT", "GUI": "MOD_MASK_GUI"}
    parts = [names[m] for m in mods if m in names]
    if not parts:
        raise GeneratorError("a key override needs at least one modifier")
    return " | ".join(parts)


@dataclass
class Generated:
    files: dict[str, str]
    sidecar: dict


def generate(
    state: BoardState,
    defn: Definition,
    table: KeycodeTable,
    features: Features,
    keymap_name: str,
) -> Generated:
    if not defn.layouts:
        raise GeneratorError("this board's definition has no LAYOUT macro, so a keymap cannot be generated")
    if not defn.target:
        raise GeneratorError("this board has no QMK build target in the bundled tree")
    layout = defn.layouts[0]
    for r, c in layout.matrix:
        if r >= state.rows or c >= state.cols:
            raise GeneratorError(f"{layout.name} uses matrix position {r},{c} outside the board")
    c = table.to_c
    toggles = features.all_toggles()
    if len(toggles) > 32:
        raise GeneratorError("at most 32 settings toggles")
    toggle_names = [_c_ident(t.name) for t in toggles]
    if len(set(toggle_names)) != len(toggle_names):
        raise GeneratorError("toggle names must be unique")
    toggle_codes = toggle_keycode_names(features)

    rules = [
        "# Generated by QMK_Firmware_Mod. Edits here are overwritten on the next generate.",
        "VIA_ENABLE = yes",
    ]
    if state.encoders:
        rules.append("ENCODER_MAP_ENABLE = yes")
    if features.tap_dances:
        rules.append("TAP_DANCE_ENABLE = yes")
    if features.combos:
        rules.append("COMBO_ENABLE = yes")
    if features.key_overrides:
        rules.append("KEY_OVERRIDE_ENABLE = yes")
    if features.caps_word:
        rules.append("CAPS_WORD_ENABLE = yes")
    if features.auto_shift:
        rules.append("AUTO_SHIFT_ENABLE = yes")
    if features.repeat_key:
        rules.append("REPEAT_KEY_ENABLE = yes")
    if features.deferred_exec:
        rules.append("DEFERRED_EXEC_ENABLE = yes")

    config = ["// Generated by QMK_Firmware_Mod.", "#pragma once", ""]
    config.append(f"#define TAPPING_TERM {int(features.tapping_term)}")
    if features.quick_tap_term is not None:
        config.append(f"#define QUICK_TAP_TERM {int(features.quick_tap_term)}")
    if features.permissive_hold:
        config.append("#define PERMISSIVE_HOLD")
    if features.hold_on_other_key_press:
        config.append("#define HOLD_ON_OTHER_KEY_PRESS")
    if features.combos:
        config.append(f"#define COMBO_TERM {int(features.combo_term)}")
    if features.auto_shift:
        config.append(f"#define AUTO_SHIFT_TIMEOUT {int(features.auto_shift_timeout)}")
    if features.caps_word and features.both_shifts_caps_word:
        config.append("#define BOTH_SHIFTS_TURNS_ON_CAPS_WORD")

    km: list[str] = [
        "// SPDX-License-Identifier: GPL-2.0-or-later",
        "// Generated by QMK_Firmware_Mod from the keyboard's live configuration.",
        "// Edit through the app, or change the code slots there; hand edits are detected.",
        "",
        "#include QMK_KEYBOARD_H",
        "#if __has_include(\"keychron_common.h\")",
        "#    include \"keychron_common.h\"",
        "#endif",
        "",
    ]
    if toggles:
        base = "QK_USER_0"
        km.append("enum qmk_firmware_mod_keycodes {")
        for i, name in enumerate(toggle_codes):
            km.append(f"    {name} = {base}" + (f" + {i}" if i else "") + ",")
        km.append("};")
        km.append("")
        km.append("typedef union {")
        km.append("    uint32_t raw;")
        km.append("    struct {")
        for name in toggle_names:
            km.append(f"        bool {name} : 1;")
        km.append("    };")
        km.append("} user_config_t;")
        km.append("")
        km.append("static user_config_t user_config;")
        km.append("")

    if features.code.get("globals", "").strip():
        km += ["// --- user code: globals ---", features.code["globals"].rstrip(), "// --- end user code ---", ""]

    # keymaps
    km.append("// clang-format off")
    km.append("const uint16_t PROGMEM keymaps[][MATRIX_ROWS][MATRIX_COLS] = {")
    for li, layer in enumerate(state.keymap):
        args = [c(layer[r][col]) for r, col in layout.matrix]
        km.append(f"    [{li}] = {layout.name}(")
        lines = []
        for i in range(0, len(args), 12):
            lines.append("        " + ", ".join(args[i : i + 12]))
        km.append(",\n".join(lines))
        km.append("    ),")
    km.append("};")
    if state.encoders:
        km.append("")
        km.append("#if defined(ENCODER_MAP_ENABLE)")
        km.append("const uint16_t PROGMEM encoder_map[][NUM_ENCODERS][NUM_DIRECTIONS] = {")
        for li, layer in enumerate(state.encoder_map):
            pairs = ", ".join(f"ENCODER_CCW_CW({c(ccw)}, {c(cw)})" for ccw, cw in layer)
            km.append(f"    [{li}] = {{ {pairs} }},")
        km.append("};")
        km.append("#endif")
    km.append("// clang-format on")
    km.append("")

    # tap dance
    if features.tap_dances:
        km.append("// Tap dance: tap, double tap and hold per dance")
        km.append(f"static uint16_t td_held[{len(features.tap_dances)}];")
        km.append("")
        km.append("static void td_press(uint16_t kc) {")
        km.append("    if (IS_QK_MOMENTARY(kc)) { layer_on(QK_MOMENTARY_GET_LAYER(kc)); }")
        km.append("    else if (kc != KC_NO) { register_code16(kc); }")
        km.append("}")
        km.append("static void td_release(uint16_t kc) {")
        km.append("    if (IS_QK_MOMENTARY(kc)) { layer_off(QK_MOMENTARY_GET_LAYER(kc)); }")
        km.append("    else if (kc != KC_NO) { unregister_code16(kc); }")
        km.append("}")
        km.append("static void td_tap(uint16_t kc) {")
        km.append("    if (kc != KC_NO) { tap_code16(kc); }")
        km.append("}")
        for i, td in enumerate(features.tap_dances):
            for kc in (td.tap, td.double_tap, td.hold):
                if kc > 0x1FFF and not table.in_range("QK_MOMENTARY", kc):
                    raise GeneratorError(f"tap dance {i}: only basic keys, modifier combos or MO() can be used")
            km.append(f"static void td_{i}_finished(tap_dance_state_t *state, void *user_data) {{")
            km.append(f"    td_held[{i}] = KC_NO;")
            if td.hold:
                km.append("    if (state->count == 1 && state->pressed && !state->interrupted) {")
                km.append(f"        td_held[{i}] = {c(td.hold)};")
                km.append(f"        td_press(td_held[{i}]);")
                km.append("        return;")
                km.append("    }")
            if td.double_tap:
                km.append("    if (state->count == 2) {")
                km.append(f"        td_tap({c(td.double_tap)});")
                km.append("        return;")
                km.append("    }")
            km.append("    for (uint8_t i = 0; i < state->count; i++) {")
            km.append(f"        td_tap({c(td.tap) if td.tap else 'KC_NO'});")
            km.append("    }")
            km.append("}")
            km.append(f"static void td_{i}_reset(tap_dance_state_t *state, void *user_data) {{")
            km.append(f"    if (td_held[{i}] != KC_NO) {{ td_release(td_held[{i}]); td_held[{i}] = KC_NO; }}")
            km.append("}")
        km.append("tap_dance_action_t tap_dance_actions[] = {")
        for i in range(len(features.tap_dances)):
            km.append(f"    [{i}] = ACTION_TAP_DANCE_FN_ADVANCED(NULL, td_{i}_finished, td_{i}_reset),")
        km.append("};")
        km.append("")

    # combos
    if features.combos:
        for i, combo in enumerate(features.combos):
            if not 2 <= len(combo.keys) <= 8:
                raise GeneratorError(f"combo {i}: needs 2 to 8 keys")
            keys = ", ".join(c(k) for k in combo.keys)
            km.append(f"const uint16_t PROGMEM combo_{i}[] = {{{keys}, COMBO_END}};")
        km.append("combo_t key_combos[] = {")
        for i, combo in enumerate(features.combos):
            km.append(f"    COMBO(combo_{i}, {c(combo.result)}),")
        km.append("};")
        km.append("")

    # key overrides
    if features.key_overrides:
        for i, ko in enumerate(features.key_overrides):
            km.append(
                f"const key_override_t ko_{i} = ko_make_basic({_mod_mask(ko.mods)}, {c(ko.trigger)}, {c(ko.replacement)});"
            )
        km.append("const key_override_t *key_overrides[] = {")
        for i in range(len(features.key_overrides)):
            km.append(f"    &ko_{i},")
        km.append("};")
        km.append("")

    # layer lighting
    if features.layer_colors:
        km.append("#if defined(RGB_MATRIX_ENABLE)")
        km.append("bool rgb_matrix_indicators_advanced_user(uint8_t led_min, uint8_t led_max) {")
        if "layer_lighting" in toggle_names:
            km.append("    if (!user_config.layer_lighting) return true;")
        km.append("    uint8_t layer = get_highest_layer(layer_state | default_layer_state);")
        km.append("    hsv_t hsv;")
        km.append("    switch (layer) {")
        for layer_key, hsv in sorted(features.layer_colors.items(), key=lambda kv: int(kv[0])):
            h, s, v = (int(x) & 0xFF for x in hsv)
            km.append(f"        case {int(layer_key)}: hsv = (hsv_t){{{h}, {s}, {v}}}; break;")
        km.append("        default: return true;")
        km.append("    }")
        km.append("    if (hsv.v > rgb_matrix_get_val()) hsv.v = rgb_matrix_get_val();")
        km.append("    rgb_t rgb = hsv_to_rgb(hsv);")
        if features.layer_lighting_only_mapped:
            km.append("    for (uint8_t row = 0; row < MATRIX_ROWS; row++) {")
            km.append("        for (uint8_t col = 0; col < MATRIX_COLS; col++) {")
            km.append("            uint8_t idx = g_led_config.matrix_co[row][col];")
            km.append("            if (idx == NO_LED || idx < led_min || idx >= led_max) continue;")
            km.append("            if (keymap_key_to_keycode(layer, (keypos_t){col, row}) > KC_TRNS) {")
            km.append("                rgb_matrix_set_color(idx, rgb.r, rgb.g, rgb.b);")
            km.append("            }")
            km.append("        }")
            km.append("    }")
        else:
            km.append("    for (uint8_t i = led_min; i < led_max; i++) {")
            km.append("        rgb_matrix_set_color(i, rgb.r, rgb.g, rgb.b);")
            km.append("    }")
        km.append("    return true;")
        km.append("}")
        km.append("#endif")
        km.append("")

    # EEPROM-backed toggles, following QMK's persistent configuration pattern
    if toggles:
        km.append("void eeconfig_init_user(void) {")
        km.append("    user_config.raw = 0;")
        for t, name in zip(toggles, toggle_names, strict=True):
            if t.default:
                km.append(f"    user_config.{name} = true;")
        km.append("    eeconfig_update_user(user_config.raw);")
        km.append("}")
        km.append("")

    def hook(signature: str, slot: str, generated_before: list[str], ret: str | None) -> None:
        user = features.code.get(slot, "").strip()
        if not user and not generated_before and slot != "keyboard_post_init_user":
            return
        if slot == "keyboard_post_init_user" and not user and not toggles:
            return
        km.append(signature + " {")
        km.extend(generated_before)
        if user:
            km.append(f"    // --- user code: {slot} ---")
            km.extend("    " + line if line else "" for line in user.splitlines())
            km.append("    // --- end user code ---")
        if ret is not None:
            km.append(f"    return {ret};")
        km.append("}")
        km.append("")

    init_lines = ["    user_config.raw = eeconfig_read_user();"] if toggles else []
    hook("void keyboard_post_init_user(void)", "keyboard_post_init_user", init_lines, None)

    record_lines: list[str] = []
    if toggles:
        record_lines.append("    switch (keycode) {")
        for code_name, name in zip(toggle_codes, toggle_names, strict=True):
            record_lines.append(f"        case {code_name}:")
            record_lines.append("            if (record->event.pressed) {")
            record_lines.append(f"                user_config.{name} ^= 1;")
            record_lines.append("                eeconfig_update_user(user_config.raw); // one write per press")
            record_lines.append("            }")
            record_lines.append("            return false;")
        record_lines.append("    }")
    hook("bool process_record_user(uint16_t keycode, keyrecord_t *record)", "process_record_user", record_lines, "true")
    hook("layer_state_t layer_state_set_user(layer_state_t state)", "layer_state_set_user", [], "state")
    hook("void housekeeping_task_user(void)", "housekeeping_task_user", [], None)
    hook("void matrix_scan_user(void)", "matrix_scan_user", [], None)
    hook("void suspend_power_down_user(void)", "suspend_power_down_user", [], None)
    hook("void suspend_wakeup_init_user(void)", "suspend_wakeup_init_user", [], None)
    hook("bool shutdown_user(bool jump_to_bootloader)", "shutdown_user", [], "true")

    files = {
        "keymap.c": "\n".join(km).rstrip() + "\n",
        "rules.mk": "\n".join(rules) + "\n",
        "config.h": "\n".join(config) + "\n",
    }
    sidecar = {
        "format": "qmk_firmware_mod.keymap",
        "version": 1,
        "target": defn.target,
        "keymap": keymap_name,
        "layout": layout.name,
        "features": features.to_json(),
        "custom_keycodes": [
            {"code": table.range_start("QK_USER") + i, "name": n, "title": t.description or t.name}
            for i, (n, t) in enumerate(zip(toggle_codes, toggles, strict=True))
        ],
        "hashes": {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()},
    }
    return Generated(files, sidecar)


def hand_edited(folder: Path) -> list[str]:
    """Generated files whose content no longer matches what was generated."""
    side = folder / SIDECAR
    if not side.is_file():
        return [n for n in GENERATED_FILES if (folder / n).exists()]
    hashes = json.loads(side.read_text()).get("hashes", {})
    changed = []
    for name in GENERATED_FILES:
        path = folder / name
        if not path.exists():
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes.get(name):
            changed.append(name)
    return changed


def write(folder: Path, gen: Generated, force: bool = False) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    edited = hand_edited(folder)
    if edited and not force:
        raise GeneratorError("hand-edited files would be overwritten: " + ", ".join(edited))
    for name, text in gen.files.items():
        (folder / name).write_text(text)
    (folder / SIDECAR).write_text(json.dumps(gen.sidecar, indent=1))


def load_features(folder: Path) -> Features | None:
    side = folder / SIDECAR
    if not side.is_file():
        return None
    return Features.from_json(json.loads(side.read_text()).get("features", {}))


def custom_keycode_names(folder: Path) -> dict[int, tuple[str, str]]:
    side = folder / SIDECAR
    if not side.is_file():
        return {}
    out = {}
    for e in json.loads(side.read_text()).get("custom_keycodes", []):
        out[int(e["code"])] = (e["name"], e.get("title", e["name"]))
    return out


def export_source_bundle(folder: Path, dest: Path, sources_json: Path | None) -> Path:
    """Tar of the keymap folder plus sources.json, for sharing a custom binary's source."""
    import tarfile

    with tarfile.open(dest, "w:gz") as tar:
        tar.add(folder, arcname=folder.name)
        if sources_json and sources_json.is_file():
            tar.add(sources_json, arcname="sources.json")
    return dest
