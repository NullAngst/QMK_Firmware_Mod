# SPDX-License-Identifier: GPL-3.0-only
"""QMK keycode tables and expression parsing.

Keycode numbers changed between QMK releases, so the table always comes from
the QMK tree the firmware was built from: the build step dumps QMK's merged
keycode spec to definitions/keycodes.json. In a source checkout without that
file, QMK's own loader in the bundled tree is used directly.

Encoding of the parameterised ranges (mods, mod-tap, layer-tap, layer
functions) follows QMK's quantum_keycodes.h and has been stable since the
0.0.1 keycode spec.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# Fallback range bases, used when the spec file has no ranges.
_DEFAULT_RANGES = {
    "QK_BASIC": (0x0000, 0x00FF),
    "QK_MODS": (0x0100, 0x1EFF),
    "QK_MOD_TAP": (0x2000, 0x1FFF),
    "QK_LAYER_TAP": (0x4000, 0x0FFF),
    "QK_LAYER_MOD": (0x5000, 0x01FF),
    "QK_TO": (0x5200, 0x001F),
    "QK_MOMENTARY": (0x5220, 0x001F),
    "QK_DEF_LAYER": (0x5240, 0x001F),
    "QK_TOGGLE_LAYER": (0x5260, 0x001F),
    "QK_ONE_SHOT_LAYER": (0x5280, 0x001F),
    "QK_ONE_SHOT_MOD": (0x52A0, 0x001F),
    "QK_LAYER_TAP_TOGGLE": (0x52C0, 0x001F),
    "QK_TAP_DANCE": (0x5700, 0x00FF),
    "QK_MACRO": (0x7700, 0x007F),
    "QK_KB": (0x7E00, 0x003F),
    "QK_USER": (0x7E40, 0x01BF),
}

MOD_CTL = 0x01
MOD_SFT = 0x02
MOD_ALT = 0x04
MOD_GUI = 0x08
MOD_RIGHT = 0x10

MOD_CONSTANTS = {
    "MOD_LCTL": 0x01,
    "MOD_LSFT": 0x02,
    "MOD_LALT": 0x04,
    "MOD_LGUI": 0x08,
    "MOD_RCTL": 0x11,
    "MOD_RSFT": 0x12,
    "MOD_RALT": 0x14,
    "MOD_RGUI": 0x18,
    "MOD_MEH": 0x07,
    "MOD_HYPR": 0x0F,
}

# Wrapper functions that add modifiers to a basic keycode: name -> mod bits.
MOD_WRAPPERS = {
    "LCTL": 0x01, "C": 0x01,
    "LSFT": 0x02, "S": 0x02,
    "LALT": 0x04, "A": 0x04, "LOPT": 0x04,
    "LGUI": 0x08, "G": 0x08, "LCMD": 0x08, "LWIN": 0x08,
    "RCTL": 0x11, "RSFT": 0x12, "RALT": 0x14, "ROPT": 0x14, "ALGR": 0x14,
    "RGUI": 0x18, "RCMD": 0x18, "RWIN": 0x18,
    "LCS": 0x03, "LCA": 0x05, "LCG": 0x09, "LSA": 0x06, "LSG": 0x0A, "LAG": 0x0C,
    "RCS": 0x13, "RCA": 0x15, "RCG": 0x19, "RSA": 0x16, "RSG": 0x1A, "RAG": 0x1C,
    "LCAG": 0x0D, "MEH": 0x07, "HYPR": 0x0F,
}

# Mod-tap shorthands: NAME_T(kc) == MT(mods, kc)
MOD_TAP_SHORTHANDS = {
    "LCTL_T": 0x01, "LSFT_T": 0x02, "LALT_T": 0x04, "LGUI_T": 0x08,
    "LOPT_T": 0x04, "LCMD_T": 0x08, "LWIN_T": 0x08,
    "RCTL_T": 0x11, "RSFT_T": 0x12, "RALT_T": 0x14, "RGUI_T": 0x18,
    "ROPT_T": 0x14, "RCMD_T": 0x18, "RWIN_T": 0x18,
    "MEH_T": 0x07, "HYPR_T": 0x0F, "ALL_T": 0x0F,
    "C_S_T": 0x03, "LCS_T": 0x03,
}

LAYER_FUNCS = {
    "TO": "QK_TO",
    "MO": "QK_MOMENTARY",
    "DF": "QK_DEF_LAYER",
    "TG": "QK_TOGGLE_LAYER",
    "OSL": "QK_ONE_SHOT_LAYER",
    "TT": "QK_LAYER_TAP_TOGGLE",
    "PDF": "QK_PERSISTENT_DEF_LAYER",
}


@dataclass
class Keycode:
    code: int
    key: str
    group: str = ""
    label: str = ""
    aliases: list[str] = field(default_factory=list)

    @property
    def short(self) -> str:
        names = [self.key, *self.aliases]
        return min(names, key=len)


class KeycodeError(ValueError):
    pass


def mods_to_c(mods: int) -> str:
    """Mod bits as a MOD_* expression."""
    right = bool(mods & MOD_RIGHT)
    side = "R" if right else "L"
    parts = []
    for bit, name in ((MOD_CTL, "CTL"), (MOD_SFT, "SFT"), (MOD_ALT, "ALT"), (MOD_GUI, "GUI")):
        if mods & bit:
            parts.append(f"MOD_{side}{name}")
    return " | ".join(parts) if parts else "0"


def mods_to_text(mods: int) -> str:
    side = "R" if mods & MOD_RIGHT else ""
    names = []
    for bit, name in ((MOD_CTL, "Ctl"), (MOD_SFT, "Sft"), (MOD_ALT, "Alt"), (MOD_GUI, "Gui")):
        if mods & bit:
            names.append(side + name)
    return "+".join(names)


class KeycodeTable:
    def __init__(self, keycodes: dict[int, Keycode], ranges: dict[str, tuple[int, int]], version: str = ""):
        self.by_code = keycodes
        self.version = version
        self.ranges = dict(_DEFAULT_RANGES)
        self.ranges.update(ranges)
        self.by_name: dict[str, int] = {}
        for kc in keycodes.values():
            self.by_name[kc.key] = kc.code
            for alias in kc.aliases:
                self.by_name[alias] = kc.code
        # Names that keymaps use but the spec spells differently.
        self.by_name.setdefault("_______", self.by_name.get("KC_TRANSPARENT", 1))
        self.by_name.setdefault("XXXXXXX", self.by_name.get("KC_NO", 0))
        self.custom_names: dict[int, tuple[str, str]] = {}  # code -> (short, title)

    # --- loading --------------------------------------------------------
    @classmethod
    def from_json(cls, path: Path) -> KeycodeTable:
        data = json.loads(path.read_text())
        return cls._from_spec(data)

    @classmethod
    def from_tree(cls, tree: Path) -> KeycodeTable:
        """Use QMK's own spec loader from the bundled tree."""
        lib = str(tree / "lib" / "python")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import os

        old = os.getcwd()
        try:
            os.chdir(tree)
            from qmk.keycodes import load_spec  # type: ignore

            spec = load_spec("latest")
        finally:
            os.chdir(old)
        return cls._from_spec(spec)

    @classmethod
    def _from_spec(cls, spec: dict) -> KeycodeTable:
        keycodes: dict[int, Keycode] = {}
        for code_text, entry in spec.get("keycodes", {}).items():
            code = int(code_text, 16)
            keycodes[code] = Keycode(
                code=code,
                key=entry["key"],
                group=entry.get("group", ""),
                label=entry.get("label", ""),
                aliases=list(entry.get("aliases", [])),
            )
        ranges: dict[str, tuple[int, int]] = {}
        for span, entry in spec.get("ranges", {}).items():
            start_text, size_text = span.split("/")
            ranges[entry["define"]] = (int(start_text, 16), int(size_text, 16))
        return cls(keycodes, ranges, str(spec.get("version", "")))

    @classmethod
    def empty(cls) -> KeycodeTable:
        return cls({}, {})

    # --- custom (board) keycodes ---------------------------------------
    def set_custom_keycodes(self, entries: list[dict]) -> None:
        """VIA definition customKeycodes map to QK_KB_0, QK_KB_1, ..."""
        base = self.range_start("QK_KB")
        self.custom_names = {}
        for i, entry in enumerate(entries):
            short = entry.get("shortName") or entry.get("name") or f"KB{i}"
            title = entry.get("title") or entry.get("name") or short
            self.custom_names[base + i] = (short, title)

    # --- ranges -----------------------------------------------------------
    def range_start(self, name: str) -> int:
        return self.ranges[name][0]

    def in_range(self, name: str, code: int) -> bool:
        if name not in self.ranges:
            return False
        start, size = self.ranges[name]
        return start <= code <= start + size

    # --- code -> C expression ------------------------------------------
    def to_c(self, code: int) -> str:
        """A C expression for this keycode that compiles in a QMK keymap.

        Falls back to a hex literal, which is always valid because keymaps
        are arrays of uint16_t built from the same numbering.
        """
        kc = self.by_code.get(code)
        if kc is not None:
            return kc.key
        basic = code & 0xFF
        basic_name = self.by_code[basic].key if basic in self.by_code else f"0x{basic:02X}"
        if self.in_range("QK_MODS", code) and code >= 0x0100:
            mods = (code >> 8) & 0x1F
            expr = basic_name
            side = "R" if mods & MOD_RIGHT else "L"
            for bit, name in ((MOD_GUI, "GUI"), (MOD_ALT, "ALT"), (MOD_SFT, "SFT"), (MOD_CTL, "CTL")):
                if mods & bit:
                    expr = f"{side}{name}({expr})"
            return expr
        if self.in_range("QK_MOD_TAP", code):
            mods = (code >> 8) & 0x1F
            return f"MT({mods_to_c(mods)}, {basic_name})"
        if self.in_range("QK_LAYER_TAP", code):
            layer = (code >> 8) & 0x0F
            return f"LT({layer}, {basic_name})"
        if self.in_range("QK_LAYER_MOD", code):
            layer = (code >> 5) & 0x0F
            return f"LM({layer}, {mods_to_c(code & 0x1F)})"
        if self.in_range("QK_ONE_SHOT_MOD", code):
            return f"OSM({mods_to_c(code & 0x1F)})"
        for func, rng in LAYER_FUNCS.items():
            if self.in_range(rng, code):
                return f"{func}({code - self.range_start(rng)})"
        if self.in_range("QK_TAP_DANCE", code):
            return f"TD({code - self.range_start('QK_TAP_DANCE')})"
        if self.in_range("QK_KB", code):
            return f"QK_KB_{code - self.range_start('QK_KB')}"
        if self.in_range("QK_USER", code):
            return f"QK_USER_{code - self.range_start('QK_USER')}"
        return f"0x{code:04X}"

    # --- code -> legend -------------------------------------------------
    def _basic_label(self, basic: int) -> str:
        kc = self.by_code.get(basic)
        if kc is None:
            return f"{basic:02X}"
        if kc.label:
            return kc.label
        return kc.short.removeprefix("KC_")

    def legend(self, code: int) -> list[str]:
        """Short keycap text, one or two lines."""
        if code in self.custom_names:
            return [self.custom_names[code][0]]
        kc = self.by_code.get(code)
        if kc is not None:
            if code == self.by_name.get("KC_TRANSPARENT", 1):
                return ["TRNS"]
            if code == 0:
                return ["NO"]
            if kc.label and len(kc.label) <= 8:
                return [kc.label]
            short = kc.short
            for prefix in ("KC_", "QK_", "RGB_", "RM_"):
                if short.startswith(prefix) and len(short) > len(prefix):
                    short = short[len(prefix):]
                    break
            return [short]
        basic = self._basic_label(code & 0xFF)
        if self.in_range("QK_MODS", code) and code >= 0x0100:
            return [mods_to_text((code >> 8) & 0x1F), basic]
        if self.in_range("QK_MOD_TAP", code):
            return [mods_to_text((code >> 8) & 0x1F) + " tap", basic]
        if self.in_range("QK_LAYER_TAP", code):
            return [f"LT{(code >> 8) & 0x0F}", basic]
        if self.in_range("QK_LAYER_MOD", code):
            return [f"LM{(code >> 5) & 0x0F}", mods_to_text(code & 0x1F)]
        if self.in_range("QK_ONE_SHOT_MOD", code):
            return ["OSM", mods_to_text(code & 0x1F)]
        for func, rng in LAYER_FUNCS.items():
            if self.in_range(rng, code):
                return [f"{func} {code - self.range_start(rng)}"]
        if self.in_range("QK_TAP_DANCE", code):
            return [f"TD {code - self.range_start('QK_TAP_DANCE')}"]
        if self.in_range("QK_KB", code):
            return [f"KB {code - self.range_start('QK_KB')}"]
        if self.in_range("QK_USER", code):
            return [f"USER {code - self.range_start('QK_USER')}"]
        return [f"0x{code:04X}"]

    def describe(self, code: int) -> str:
        """Longer text for tooltips."""
        if code in self.custom_names:
            short, title = self.custom_names[code]
            return f"{title} ({self.to_c(code)})"
        kc = self.by_code.get(code)
        if kc is not None:
            names = ", ".join([kc.key, *kc.aliases])
            return f"{kc.label + ': ' if kc.label else ''}{names}"
        return self.to_c(code)

    # --- text -> code ---------------------------------------------------
    def parse(self, text: str) -> int:
        """Parse a keycode expression like LT(1,KC_SPC), LCTL(KC_C) or 0x7C00."""
        tokens = re.findall(r"0[xX][0-9a-fA-F]+|\d+|[A-Za-z_][A-Za-z0-9_]*|[(),|]", text)
        joined = "".join(tokens)
        stripped = re.sub(r"\s+", "", text)
        if joined != stripped:
            raise KeycodeError(f"cannot read {text!r}")
        pos = 0

        def peek() -> str | None:
            return tokens[pos] if pos < len(tokens) else None

        def take(expected: str | None = None) -> str:
            nonlocal pos
            if pos >= len(tokens):
                raise KeycodeError("unexpected end of expression")
            tok = tokens[pos]
            if expected is not None and tok != expected:
                raise KeycodeError(f"expected {expected!r}, got {tok!r}")
            pos += 1
            return tok

        def number_or_mods() -> int:
            value = atom_value()
            while peek() == "|":
                take("|")
                value |= atom_value()
            return value

        def atom_value() -> int:
            tok = take()
            if re.fullmatch(r"0[xX][0-9a-fA-F]+", tok):
                return int(tok, 16)
            if tok.isdigit():
                return int(tok)
            if tok in MOD_CONSTANTS:
                return MOD_CONSTANTS[tok]
            if peek() == "(":
                return call(tok)
            if tok in self.by_name:
                return self.by_name[tok]
            raise KeycodeError(f"unknown keycode {tok}")

        def call(name: str) -> int:
            take("(")
            args = [number_or_mods()]
            while peek() == ",":
                take(",")
                args.append(number_or_mods())
            take(")")
            return apply(name, args)

        def apply(name: str, args: list[int]) -> int:
            def need(n: int) -> None:
                if len(args) != n:
                    raise KeycodeError(f"{name} takes {n} argument(s)")

            if name in MOD_WRAPPERS:
                need(1)
                inner = args[0]
                if inner > 0x1FFF:
                    raise KeycodeError(f"{name} needs a basic keycode")
                mods = MOD_WRAPPERS[name]
                existing = (inner >> 8) & 0x1F
                return (((existing | mods) & 0x1F) << 8) | (inner & 0xFF)
            if name == "MT":
                need(2)
                return self.range_start("QK_MOD_TAP") | ((args[0] & 0x1F) << 8) | (args[1] & 0xFF)
            if name in MOD_TAP_SHORTHANDS:
                need(1)
                return self.range_start("QK_MOD_TAP") | (MOD_TAP_SHORTHANDS[name] << 8) | (args[0] & 0xFF)
            if name == "LT":
                need(2)
                if args[0] > 15:
                    raise KeycodeError("LT only reaches layers 0-15")
                return self.range_start("QK_LAYER_TAP") | (args[0] << 8) | (args[1] & 0xFF)
            if name == "LM":
                need(2)
                return self.range_start("QK_LAYER_MOD") | ((args[0] & 0x0F) << 5) | (args[1] & 0x1F)
            if name == "OSM":
                need(1)
                return self.range_start("QK_ONE_SHOT_MOD") | (args[0] & 0x1F)
            if name in LAYER_FUNCS:
                need(1)
                rng = LAYER_FUNCS[name]
                if rng not in self.ranges:
                    raise KeycodeError(f"{name} is not supported by this QMK version")
                if args[0] > self.ranges[rng][1]:
                    raise KeycodeError(f"{name} layer out of range")
                return self.range_start(rng) + args[0]
            if name == "TD":
                need(1)
                return self.range_start("QK_TAP_DANCE") + (args[0] & 0xFF)
            raise KeycodeError(f"unknown function {name}")

        value = number_or_mods()
        if pos != len(tokens):
            raise KeycodeError(f"unexpected {tokens[pos]!r}")
        if not 0 <= value <= 0xFFFF:
            raise KeycodeError("keycode out of range")
        return value

    # --- picker data ------------------------------------------------------
    def group(self, *groups: str) -> list[Keycode]:
        wanted = set(groups)
        return [kc for kc in sorted(self.by_code.values(), key=lambda k: k.code) if kc.group in wanted]


def load_table(definitions_dir: Path, tree: Path) -> KeycodeTable:
    """Load the keycode table for the bundled QMK tree."""
    json_path = definitions_dir / "keycodes.json"
    if json_path.is_file():
        try:
            return KeycodeTable.from_json(json_path)
        except (OSError, ValueError, KeyError):
            log.exception("bad keycodes.json")
    if (tree / "data" / "constants" / "keycodes").is_dir():
        try:
            return KeycodeTable.from_tree(tree)
        except Exception:  # noqa: BLE001 - QMK's loader may need extra modules
            log.exception("could not load keycodes from the QMK tree")
    log.warning("no keycode table found; keycodes will show as hex")
    return KeycodeTable.empty()
