#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Build stock firmware for every Keychron and Lemokey target in the fetched tree.
#
# usage: build_firmware.sh BUNDLE_DIR [JOBS]
#   BUNDLE_DIR holds qmk_firmware/, toolchain/ and definitions/ from the other scripts.
#   Writes BUNDLE_DIR/firmware/*.bin, manifest.json and build_report.txt.
# Failed targets are listed in the report and skipped; they never fail the script.

set -euo pipefail
LC_ALL=C
export LC_ALL

die() {
    printf 'build_firmware: %s\n' "$1" >&2
    exit 1
}

[ "$#" -ge 1 ] || die "usage: build_firmware.sh BUNDLE_DIR [JOBS]"
bundle=$1
jobs=${2:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '2')}

missing=""
for tool in make python3 qmk arm-none-eabi-gcc; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
done
[ -z "$missing" ] || die "missing tools:$missing"

tree=$bundle/qmk_firmware
out=$bundle/firmware
[ -f "$tree/Makefile" ] || die "no QMK tree at $tree"
[ -f "$bundle/definitions/index.json" ] || die "run build_definitions.py first"

work=$(mktemp -d "${TMPDIR:-/tmp}/qfm_firmware.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
rm -rf -- "$out"
mkdir -p -- "$out" "$work/logs" "$work/ok"

# target<TAB>keymap<TAB>format, one per line
python3 - "$bundle" > "$work/targets.tsv" <<'PY'
import json, sys
from pathlib import Path
bundle = Path(sys.argv[1])
tree = bundle / "qmk_firmware"
index = json.loads((bundle / "definitions" / "index.json").read_text())
seen = set()
for entries in index["boards"].values():
    for e in entries:
        t = e.get("target")
        if not t or t in seen:
            continue
        seen.add(t)
        info = json.loads((bundle / "definitions" / e["info"]).read_text())
        keymap = "default"
        parts = t.split("/")
        for i in range(len(parts), 0, -1):
            if (tree / "keyboards" / "/".join(parts[:i]) / "keymaps" / "keychron").is_dir():
                keymap = "keychron"
                break
        fmt = "uf2" if info.get("bootloader") in ("rp2040", "tinyuf2") else "bin"
        print(f"{t}\t{keymap}\t{fmt}")
PY

# ccache cuts the build time a lot: most ChibiOS objects repeat across boards.
ccache_flag="USE_CCACHE=no"
if command -v ccache >/dev/null 2>&1; then
    ccache_flag="USE_CCACHE=yes"
fi

total=$(wc -l < "$work/targets.tsv" | tr -d ' ')
printf 'Building %s targets with %s jobs\n' "$total" "$jobs"

build_one() {
    target=$1
    keymap=$2
    fmt=$3
    name=$(printf '%s' "$target" | tr '/' '_')
    bdir=$work/build_$name
    if make -C "$tree" "$target:$keymap:$fmt" \
        BUILD_DIR="$bdir" SKIP_GIT=yes COPY=true "$ccache_flag" -j1 > "$work/logs/$name.log" 2>&1 \
        && [ -f "$bdir/${name}_${keymap}.$fmt" ]; then
        cp -- "$bdir/${name}_${keymap}.$fmt" "$out/${name}_${keymap}.$fmt"
        printf '%s\t%s\t%s\n' "$target" "$keymap" "${name}_${keymap}.$fmt" > "$work/ok/$name"
    fi
    rm -rf -- "$bdir"
}

running=0
while IFS="$(printf '\t')" read -r target keymap fmt; do
    build_one "$target" "$keymap" "$fmt" &
    running=$((running + 1))
    if [ "$running" -ge "$jobs" ]; then
        wait -n || true
        running=$((running - 1))
    fi
done < "$work/targets.tsv"
wait || true

python3 - "$bundle" "$work" <<'PY'
import datetime, json, subprocess, sys
from pathlib import Path
bundle, work = Path(sys.argv[1]), Path(sys.argv[2])
index = json.loads((bundle / "definitions" / "index.json").read_text())
by_target = {}
for key, entries in index["boards"].items():
    for e in entries:
        if e.get("target"):
            by_target[e["target"]] = (key, e)
firmware, ok_targets = [], set()
for f in sorted((work / "ok").iterdir()):
    target, keymap, file = f.read_text().strip().split("\t")
    key, e = by_target[target]
    info = json.loads((bundle / "definitions" / e["info"]).read_text())
    vid, pid = key.split(":")
    firmware.append({"target": target, "keymap": keymap, "file": file, "vid": vid, "pid": pid,
                     "processor": info.get("processor", ""), "bootloader": info.get("bootloader", "")})
    ok_targets.add(target)
sources = {}
try:
    sources = json.loads((bundle / "sources.json").read_text())
except (OSError, ValueError):
    pass
commit = sources.get("keychron_qmk_firmware", {}).get("commit", "")
manifest = {"commit": commit, "built": datetime.date.today().isoformat(), "firmware": firmware}
(bundle / "firmware" / "manifest.json").write_text(json.dumps(manifest, indent=1))
failed = sorted(set(by_target) - ok_targets)
lines = [f"Stock firmware build {manifest['built']} from Keychron/qmk_firmware {commit}",
         f"built: {len(firmware)}  failed: {len(failed)}", ""]
for t in failed:
    log = work / "logs" / (t.replace("/", "_") + ".log")
    tail = log.read_text(errors="replace").strip().splitlines()[-3:] if log.exists() else []
    lines.append(f"FAILED {t}")
    lines += [f"    {x}" for x in tail]
(bundle / "firmware" / "build_report.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines[:2]))
PY
