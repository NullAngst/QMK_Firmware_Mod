#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Fetch everything the AppImage bundles, each at its latest release or branch head.
#
# usage: fetch_sources.sh BUNDLE_DIR
#
# Fills BUNDLE_DIR with:
#   qmk_firmware/   Keychron's QMK fork (its default branch) with the submodules ARM builds need
#   toolchain/      QMK's prebuilt ARM toolchain (latest qmk/qmk_toolchains release)
#   bin/            flash tools from the latest qmk/qmk_flashutils release
#   udev/           QMK's udev rules (qmk/qmk_udev)
#   via_keyboards/  the-via/keyboards checkout (definitions only)
#   licenses/       license texts of bundled components
#   sources.json    what was fetched: repo, ref, commit or release, date
#
# Nothing is pinned. Set GITHUB_TOKEN to avoid API rate limits.

set -euo pipefail
LC_ALL=C
export LC_ALL

die() {
    printf 'fetch_sources: %s\n' "$1" >&2
    exit 1
}

[ "$#" -eq 1 ] || die "usage: fetch_sources.sh BUNDLE_DIR"
out=$1

missing=""
for tool in git curl tar python3 zstd xz; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
done
[ -z "$missing" ] || die "missing tools:$missing"

work=$(mktemp -d "${TMPDIR:-/tmp}/qfm_fetch.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p -- "$out" "$out/licenses" "$out/udev" "$out/bin"

api() {
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" "https://api.github.com/$1"
    else
        curl -fsSL -H "Accept: application/vnd.github+json" "https://api.github.com/$1"
    fi
}

# pick_asset RELEASE_JSON: print "tag<TAB>name<TAB>url" for the Linux x86_64 archive
pick_asset() {
    python3 - "$1" <<'PY'
import json, re, sys
rel = json.load(open(sys.argv[1]))
assets = rel.get("assets", [])
def score(name):
    n = name.lower()
    if not re.search(r"linux", n) or re.search(r"aarch64|arm64|armv7|rv64|macos|darwin|windows|wsl|\.sha|\.sig|\.asc", n):
        return -1
    if not re.search(r"x86_64|x64|amd64", n):
        return -1
    if not re.search(r"\.(tar\.zst|tar\.xz|tar\.gz|tgz|zip)$", n):
        return -1
    if re.search(r"baremetalavr|baremetalrv32", n):
        return -1
    # A per-target ARM toolchain is smaller than the combined one.
    return 2 if "baremetalarm" in n else 1
best = sorted((a for a in assets if score(a["name"]) > 0), key=lambda a: (-score(a["name"]), a["name"]))
if not best:
    print("no Linux x86_64 archive in release %s; assets: %s" % (rel.get("tag_name"), [a["name"] for a in assets]), file=sys.stderr)
    sys.exit(1)
a = best[0]
print(f"{rel.get('tag_name', '')}\t{a['name']}\t{a['browser_download_url']}")
PY
}

extract() {
    archive=$1
    dest=$2
    mkdir -p -- "$dest"
    case "$archive" in
        *.tar.zst) zstd -dc -- "$archive" | tar -xf - -C "$dest" ;;
        *.tar.xz) xz -dc -- "$archive" | tar -xf - -C "$dest" ;;
        *.tar.gz | *.tgz) tar -xzf "$archive" -C "$dest" ;;
        *.zip) python3 -m zipfile -e "$archive" "$dest" ;;
        *) die "unknown archive type: $archive" ;;
    esac
}

# --- Keychron QMK fork ---------------------------------------------------------
# Keychron keeps current boards on the default branch (a quarterly branch such as
# 2025q3, not master), so follow whatever the default branch is.
printf 'Fetching Keychron/qmk_firmware default branch\n'
rm -rf -- "$out/qmk_firmware"
git clone --quiet --depth 1 https://github.com/Keychron/qmk_firmware.git "$out/qmk_firmware"
fork_branch=$(git -C "$out/qmk_firmware" rev-parse --abbrev-ref HEAD)
# ChibiOS, its contrib HALs, printf, and LUFA (whose USB headers ChibiOS builds include).
git -C "$out/qmk_firmware" submodule update --quiet --init --depth 1 \
    lib/chibios lib/chibios-contrib lib/printf lib/lufa
fork_commit=$(git -C "$out/qmk_firmware" rev-parse HEAD)
for lic in "$out"/qmk_firmware/license_* "$out"/qmk_firmware/LICENSE*; do
    if [ -f "$lic" ]; then
        cp -- "$lic" "$out/licenses/qmk_firmware_$(basename -- "$lic")"
    fi
done
# Git metadata is not needed at runtime (builds use SKIP_GIT=yes).
find "$out/qmk_firmware" -name .git -prune -exec rm -rf {} +

# --- toolchain -----------------------------------------------------------------------
printf 'Fetching qmk/qmk_toolchains latest release\n'
api repos/qmk/qmk_toolchains/releases/latest > "$work/toolchains.json"
IFS="$(printf '\t')" read -r tc_tag tc_name tc_url < <(pick_asset "$work/toolchains.json")
curl -fsSL -o "$work/$tc_name" "$tc_url"
rm -rf -- "$out/toolchain"
extract "$work/$tc_name" "$out/toolchain"
# Only ARM boards are built; drop AVR and RISC-V parts to save space.
find "$out/toolchain" -maxdepth 4 -type d \( -name 'avr' -o -name 'avr-*' -o -name 'riscv32*' \) -prune -exec rm -rf {} +
gcc_path=$(find "$out/toolchain" -type f -name arm-none-eabi-gcc | head -n 1)
[ -n "$gcc_path" ] || die "arm-none-eabi-gcc not found in $tc_name"
find "$out/toolchain" -maxdepth 3 -iname 'LICENSE*' -type f -exec cp -- {} "$out/licenses/" \; 2>/dev/null || true

# --- flash tools ----------------------------------------------------------------------
printf 'Fetching qmk/qmk_flashutils latest release\n'
api repos/qmk/qmk_flashutils/releases/latest > "$work/flashutils.json"
IFS="$(printf '\t')" read -r fu_tag fu_name fu_url < <(pick_asset "$work/flashutils.json")
curl -fsSL -o "$work/$fu_name" "$fu_url"
extract "$work/$fu_name" "$work/flashutils"
find "$work/flashutils" -type f -perm -u+x ! -name '*.so*' -exec cp -- {} "$out/bin/" \;
for tool in dfu-util dfu-suffix; do
    [ -x "$out/bin/$tool" ] || die "$tool missing from $fu_name"
done

# --- udev rules -------------------------------------------------------------------------
printf 'Fetching qmk/qmk_udev\n'
if git clone --quiet --depth 1 https://github.com/qmk/qmk_udev.git "$work/qmk_udev" \
    && rule=$(find "$work/qmk_udev" -name '50-qmk.rules' | head -n 1) && [ -n "$rule" ]; then
    cp -- "$rule" "$out/udev/50-qmk.rules"
    udev_commit=$(git -C "$work/qmk_udev" rev-parse HEAD)
else
    cp -- "$out/qmk_firmware/util/udev/50-qmk.rules" "$out/udev/50-qmk.rules"
    udev_commit="from Keychron/qmk_firmware util/udev"
fi

# --- VIA definitions --------------------------------------------------------------------
printf 'Fetching the-via/keyboards\n'
rm -rf -- "$out/via_keyboards"
git clone --quiet --depth 1 https://github.com/the-via/keyboards.git "$work/via"
via_commit=$(git -C "$work/via" rev-parse HEAD)
mkdir -p -- "$out/via_keyboards"
cp -R -- "$work/via/v3" "$out/via_keyboards/v3"
cp -- "$work/via/LICENSE" "$out/licenses/via_keyboards_LICENSE" 2>/dev/null || true

python3 - "$out/sources.json" <<PY
import datetime, json, sys
json.dump({
    "fetched": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "keychron_qmk_firmware": {"repo": "https://github.com/Keychron/qmk_firmware", "branch": "$fork_branch", "commit": "$fork_commit"},
    "qmk_toolchains": {"repo": "https://github.com/qmk/qmk_toolchains", "release": "$tc_tag", "asset": "$tc_name"},
    "qmk_flashutils": {"repo": "https://github.com/qmk/qmk_flashutils", "release": "$fu_tag", "asset": "$fu_name"},
    "qmk_udev": {"repo": "https://github.com/qmk/qmk_udev", "commit": "$udev_commit"},
    "via_keyboards": {"repo": "https://github.com/the-via/keyboards", "commit": "$via_commit"},
}, open(sys.argv[1], "w"), indent=1)
PY
printf 'Sources fetched into %s\n' "$out"
