#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build definitions/ for the AppImage: keycodes.json, merged QMK info and an index.

Uses QMK's own Python library from the fetched tree (keycode spec loader and
info.json merger) rather than re-implementing either.

usage: build_definitions.py --tree DIR --out DIR [--via-repo DIR] [--quick]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

PREFIXES = ("keychron/", "lemokey/")


def hexid(value) -> str:
    return f"{int(str(value), 16) if isinstance(value, str) else int(value):04X}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--via-repo", type=Path, help="checkout of the-via/keyboards")
    ap.add_argument("--quick", action="store_true", help="only keychron/v6_8k (for CI checks)")
    args = ap.parse_args()
    tree = args.tree.resolve()
    out = args.out.resolve()
    os.environ["QMK_HOME"] = str(tree)
    os.environ["ORIG_CWD"] = str(tree)
    os.chdir(tree)
    sys.path.insert(0, str(tree / "lib" / "python"))
    from qmk.info import info_json  # type: ignore
    from qmk.keyboard import list_keyboards  # type: ignore
    from qmk.keycodes import load_spec  # type: ignore

    if out.exists():
        shutil.rmtree(out)
    (out / "info").mkdir(parents=True)
    (out / "via").mkdir()

    spec = load_spec("latest")
    (out / "keycodes.json").write_text(json.dumps(spec, separators=(",", ":")))
    print(f"keycodes: {len(spec['keycodes'])} entries, spec {spec.get('version', '?')}")

    boards: dict[str, list[dict]] = {}
    targets = [k for k in list_keyboards() if k.startswith(PREFIXES)]
    if args.quick:
        targets = [t for t in targets if t.startswith("keychron/v6_8k/")]

    # VIA definitions shipped inside the fork, keyed by VID:PID
    fork_via: dict[str, Path] = {}
    for path in sorted((tree / "keyboards").glob("**/via_json/*.json")):
        try:
            data = json.loads(path.read_text())
            fork_via[f"{hexid(data['vendorId'])}:{hexid(data['productId'])}"] = path
        except (OSError, ValueError, KeyError):
            print(f"skipping unreadable {path}", file=sys.stderr)

    failed = []
    for target in targets:
        try:
            info = info_json(target)
        except Exception as exc:  # noqa: BLE001 - QMK raises many kinds
            failed.append((target, str(exc)))
            continue
        usb = info.get("usb", {})
        if "vid" not in usb or "pid" not in usb:
            continue
        key = f"{hexid(usb['vid'])}:{hexid(usb['pid'])}"
        slim = {
            k: info[k]
            for k in ("keyboard_name", "keyboard_folder", "manufacturer", "processor", "bootloader", "usb",
                      "matrix_size", "matrix_pins", "layouts", "encoder", "dip_switch", "rgb_matrix")
            if k in info
        }
        if "rgb_matrix" in slim:
            slim["rgb_matrix"] = {"led_count": len(slim["rgb_matrix"].get("layout", []))}
        name = target.replace("/", "_")
        (out / "info" / f"{name}.json").write_text(json.dumps(slim, separators=(",", ":")))
        entry = {"info": f"info/{name}.json", "target": target, "source": "keychron"}
        if key in fork_via:
            shutil.copy(fork_via[key], out / "via" / f"{name}.json")
            entry["via"] = f"via/{name}.json"
        boards.setdefault(key, []).append(entry)

    via_count = 0
    if args.via_repo and (args.via_repo / "v3").is_dir():
        (out / "via_ext").mkdir()
        for path in sorted((args.via_repo / "v3").glob("**/*.json")):
            try:
                data = json.loads(path.read_text())
                key = f"{hexid(data['vendorId'])}:{hexid(data['productId'])}"
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if key in boards:
                continue
            rel = path.relative_to(args.via_repo / "v3")
            dest = out / "via_ext" / str(rel).replace("/", "__")
            shutil.copy(path, dest)
            boards.setdefault(key, []).append({"via": f"via_ext/{dest.name}", "source": "via"})
            via_count += 1

    (out / "index.json").write_text(json.dumps({"version": 1, "boards": boards}, indent=0))
    print(f"targets: {len(targets)} ({len(failed)} failed), boards indexed: {len(boards)}, VIA repo definitions: {via_count}")
    for target, err in failed:
        print(f"  info failed: {target}: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
