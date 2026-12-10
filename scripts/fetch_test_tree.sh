#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Fetch the small parts of Keychron's QMK fork the tests read: keycode data,
# QMK's Python library and the keyboard folders. No submodules, no toolchain.
#
# usage: fetch_test_tree.sh DEST

set -euo pipefail
LC_ALL=C
export LC_ALL

die() {
    printf 'fetch_test_tree: %s\n' "$1" >&2
    exit 1
}

[ "$#" -eq 1 ] || die "usage: fetch_test_tree.sh DEST"
command -v git >/dev/null 2>&1 || die "missing tools: git"
dest=$1
rm -rf -- "$dest"
# The default branch holds Keychron's current boards (not master).
git clone --quiet --filter=blob:none --no-checkout --depth 1 \
    https://github.com/Keychron/qmk_firmware.git "$dest"
git -C "$dest" sparse-checkout set --no-cone /data/ /lib/python/ /keyboards/
git -C "$dest" checkout --quiet
printf 'Test tree ready at %s\n' "$dest"
