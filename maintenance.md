# Maintenance

A checklist for every couple of months. Most of the app's moving parts (Keychron's QMK fork, the toolchain, flash tools, keyboard definitions) are fetched at their latest every time a release is built, so the main job is cutting a release and checking nothing broke.

## 1. Cut a release

Follow "Making a release" in `README.md`. That pulls in the newest:

- Keychron QMK fork (its default branch, whatever Keychron currently uses, e.g. `2025q3`)
- QMK ARM toolchain (`qmk/qmk_toolchains` latest release)
- flash tools (`qmk/qmk_flashutils` latest release)
- udev rules (`qmk/qmk_udev`)
- VIA definitions (`the-via/keyboards`)
- CPython (`python-build-standalone` latest release, newest minor version that installs the dependencies)
- PyQt6, pyudev, hjson and the qmk CLI from PyPI
- appimagetool (continuous release)

## 2. Read the build output

- `build_report.txt` on the release lists stock firmware targets that failed to compile. A handful failing is normal (Keychron sometimes ships half-finished boards). If a board you care about fails, check whether Keychron moved or renamed it.
- The "Self-test the AppImage" step must pass. It checks that the bundled tools run and that `keychron/v6_8k/ansi_encoder:keychron` compiles inside the AppImage. If it fails, read which line says FAIL.
- If the workflow fails in "Fetch sources", an upstream release probably renamed its files. `scripts/fetch_sources.sh` picks Linux x86_64 archives by name; the error message lists the asset names it saw.

## 3. Check the protocols still match

The app speaks two wire protocols written from Keychron's firmware source. If Keychron changes them, the app needs updating. Compare these files in the fork against the command tables in the code:

| Fork file | App file |
| --- | --- |
| `quantum/via.h` (command IDs, protocol version) | `qmk_firmware_mod/device/via.py` |
| `keyboards/keychron/common/keychron_raw_hid.h` and `.c` | `qmk_firmware_mod/device/keychron.py` |
| `keyboards/keychron/common/rgb/keychron_rgb.c` | `qmk_firmware_mod/device/keychron.py` (RGB part) |
| `keyboards/keychron/common/state_notify.c` | `parse_event` in `keychron.py` |

New command IDs or changed payloads mean updating those modules and `tests/fake_device.py`, which mirrors the firmware's byte layouts.

## 4. Check the fork still carries your board

- Keychron's default branch changes every quarter or so. Confirm `keyboards/keychron/v6_8k/` is still there (the self-test fails if not).
- Check whether upstream QMK has added AT32F405 support. If it has, building non-Keychron boards from upstream becomes possible; today only Keychron's fork can build the V6 8K.

## 5. Test on the real keyboard

Run the newest AppImage and go through this list:

- Connects with only the udev rule, no root
- Keymap matches what's on the keyboard; change one key and the knob; unplug and replug; the change is still there
- Record and play a macro
- Change lighting, per-key RGB and Mix RGB; Save; replug; it's still there
- Change polling rate from the app, and with the Fn key combo (the app should notice)
- Flash stock firmware with the Esc method; the app restores the backup afterwards
- Build a custom firmware with one feature turned on and flash it

## 6. Run the checks locally (optional)

```
bash scripts/fetch_test_tree.sh /tmp/qmk_tree
QMK_TEST_TREE=/tmp/qmk_tree QT_QPA_PLATFORM=offscreen python3 -m pytest -q
python3 -m ruff check .
shellcheck scripts/*.sh packaging/AppRun
```

With a full tree (submodules) and an ARM toolchain on PATH, set `QMK_TEST_FULL_TREE` too and the tests compile a generated keymap for real.

## 7. Record what changed

Add an entry to `changes.md` for anything you changed by hand. Dependency refreshes from a plain re-release don't need one.
