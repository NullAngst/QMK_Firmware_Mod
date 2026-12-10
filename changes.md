# Changes

2026.12.10 - Initial release

* Live configuration over VIA raw HID: keymap on every layer, knob, macros (editor and recorder), lighting effects
* Keychron extensions: per-key RGB, Mix RGB, lock indicators, polling rate up to 8000 Hz, debounce, NKRO, Snap Click
* Key tester reading the switch matrix directly
* Firmware workspace: keymap generator with tap dance, combos, key overrides, Caps Word, Auto Shift, Repeat Key, layer lighting, EEPROM-backed settings toggles and custom code slots, built offline against the bundled Keychron QMK fork
* Guided flashing for AT32, STM32, APM32, GD32V and WB32 DFU with dfu-util and wb32-dfu-updater, other bootloaders through qmk flash, with backup before and restore after
* Prebuilt stock firmware for every Keychron and Lemokey board in the fork
* Automatic backups, profiles, VIA-style layout backup import/export, QMK keymap.json export
* udev rule generator with install commands; talks to /dev/hidraw directly, no hidapi needed
* Light and Dark themes, following the desktop by default
* GitHub Actions: checks on push and pull request; AppImage build on workflow_dispatch for an existing release tag, with a self-test

Reasons for changes: first build from the build spec
