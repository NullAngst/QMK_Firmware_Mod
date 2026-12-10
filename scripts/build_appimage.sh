#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Assemble the AppDir and pack the AppImage.
#
# usage: build_appimage.sh BUNDLE_DIR VERSION OUT_DIR
#   BUNDLE_DIR comes from fetch_sources.sh, build_definitions.py and build_firmware.sh.
#   Writes OUT_DIR/QMK_Firmware_Mod-VERSION-x86_64.AppImage and its .sha256.
#
# Downloads the latest python-build-standalone CPython and the latest appimagetool.
# Nothing is pinned: the newest CPython minor version that installs the app's
# dependencies is used.

set -euo pipefail
LC_ALL=C
export LC_ALL

die() {
    printf 'build_appimage: %s\n' "$1" >&2
    exit 1
}

[ "$#" -eq 3 ] || die "usage: build_appimage.sh BUNDLE_DIR VERSION OUT_DIR"
bundle=$(cd "$1" && pwd)
version=$2
outdir=$3

missing=""
for tool in curl tar python3 make sha256sum ldd; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
done
[ -z "$missing" ] || die "missing tools:$missing"

repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/qfm_appimage.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
appdir=$work/AppDir
mkdir -p -- "$appdir/usr/bin" "$appdir/usr/lib" "$appdir/usr/share/qmk_firmware_mod" "$outdir"

api() {
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" "https://api.github.com/$1"
    else
        curl -fsSL -H "Accept: application/vnd.github+json" "https://api.github.com/$1"
    fi
}

# --- CPython ----------------------------------------------------------------------
printf 'Resolving the latest python-build-standalone release\n'
api repos/astral-sh/python-build-standalone/releases/latest > "$work/pbs.json"
# Candidate install_only builds for x86_64 Linux glibc, newest minor version first.
python3 - "$work/pbs.json" > "$work/pythons.txt" <<'PY'
import json, re, sys
rel = json.load(open(sys.argv[1]))
pat = re.compile(r"^cpython-3\.(\d+)\.(\d+)\+\d+-x86_64-unknown-linux-gnu-install_only_stripped\.tar\.gz$")
found = {}
for a in rel["assets"]:
    m = pat.match(a["name"])
    if m:
        key = (int(m.group(1)), int(m.group(2)))
        found[key] = a["browser_download_url"]
for key in sorted(found, reverse=True):
    print(found[key])
PY
[ -s "$work/pythons.txt" ] || die "no CPython build found in the latest python-build-standalone release"

installed=no
while IFS= read -r url; do
    printf 'Trying %s\n' "${url##*/}"
    rm -rf -- "$appdir/usr/python" "$work/python"
    mkdir -p -- "$work/python"
    curl -fsSL "$url" | tar -xzf - -C "$work/python"
    mv -- "$work/python/python" "$appdir/usr/python"
    py=$appdir/usr/python/bin/python3
    if "$py" -m pip install --quiet --no-cache-dir --upgrade pip \
        && "$py" -m pip install --quiet --no-cache-dir PyQt6 pyudev hjson qmk \
        && "$py" -m pip install --quiet --no-cache-dir "$repo"; then
        installed=yes
        break
    fi
    printf 'Dependencies did not install on this Python, trying the next one\n'
done < "$work/pythons.txt"
[ "$installed" = yes ] || die "no CPython version could install the dependencies"

# Console scripts carry the build machine's interpreter path; replace qmk with a shim.
rm -f -- "$appdir/usr/python/bin/qmk"
cat > "$appdir/usr/bin/qmk" <<'SH'
#!/bin/sh
# Runs the bundled qmk CLI with the bundled Python.
exec "${APPDIR:?}/usr/python/bin/python3" -c 'import sys; from qmk_cli.script_qmk import main; sys.argv[0] = "qmk"; sys.exit(main())' "$@"
SH
chmod 0755 "$appdir/usr/bin/qmk"

# Version shown in the app
printf 'VERSION = "%s"\n' "$version" > "$work/_version.py"
site=$("$appdir/usr/python/bin/python3" -c 'import qmk_firmware_mod, os; print(os.path.dirname(qmk_firmware_mod.__file__))')
cp -- "$work/_version.py" "$site/_version.py"

# --- GNU make --------------------------------------------------------------------------
make_path=$(command -v make)
cp -- "$make_path" "$appdir/usr/bin/make"
# Copy any library make needs beyond the C library itself.
ldd "$make_path" | while IFS= read -r line; do
    lib=$(printf '%s\n' "$line" | sed -n 's/.*=> \(\/[^ ]*\).*/\1/p')
    case "$lib" in
        "" | */libc.so* | */ld-linux* | */libm.so* | */libdl.so* | */libpthread.so* | */librt.so*) ;;
        *) cp -- "$lib" "$appdir/usr/lib/" ;;
    esac
done

# --- bundled data and tools ------------------------------------------------------------------
share=$appdir/usr/share/qmk_firmware_mod
for item in qmk_firmware toolchain firmware definitions udev licenses sources.json; do
    [ -e "$bundle/$item" ] || die "bundle is missing $item"
    cp -R -- "$bundle/$item" "$share/$item"
done
cp -- "$bundle"/bin/* "$appdir/usr/bin/"
cp -- "$repo/LICENSE" "$share/licenses/QMK_Firmware_Mod_LICENSE"

# --- desktop integration --------------------------------------------------------------------------
cp -- "$repo/packaging/AppRun" "$appdir/AppRun"
chmod 0755 "$appdir/AppRun"
cp -- "$repo/packaging/qmk_firmware_mod.desktop" "$appdir/qmk_firmware_mod.desktop"
cp -- "$repo/packaging/qmk_firmware_mod.svg" "$appdir/qmk_firmware_mod.svg"
mkdir -p -- "$appdir/usr/share/applications" "$appdir/usr/share/icons/hicolor/scalable/apps"
cp -- "$repo/packaging/qmk_firmware_mod.desktop" "$appdir/usr/share/applications/"
cp -- "$repo/packaging/qmk_firmware_mod.svg" "$appdir/usr/share/icons/hicolor/scalable/apps/"

# --- pack ---------------------------------------------------------------------------------------------
printf 'Fetching the latest appimagetool\n'
curl -fsSL -o "$work/appimagetool" \
    https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
chmod 0755 "$work/appimagetool"
name="QMK_Firmware_Mod-$version-x86_64.AppImage"
ARCH=x86_64 "$work/appimagetool" --appimage-extract-and-run --comp zstd "$appdir" "$outdir/$name"
(cd "$outdir" && sha256sum -- "$name" > "$name.sha256")
printf 'Built %s/%s\n' "$outdir" "$name"
