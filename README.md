# QMK_Firmware_Mod

A local Linux app for remapping, lighting, tuning and reflashing keyboards that run QMK, built for Keychron boards (the Keychron V6 8K is the reference) and anything else that speaks VIA.

It does what the Keychron Launcher web page does, offline, plus what the web page can't: building your own firmware with extra features and flashing it. Everything it needs ships inside the AppImage. No toolchain to install, no browser, no account.

## What it can do

- **Live changes, no flashing.** Remap every key and the knob on every layer, edit and record macros, set lighting effects, paint per-key RGB, set up Keychron's Mix RGB regions, pick which lock indicators light up, change polling rate (up to 8000 Hz), debounce, NKRO and Snap Click. Changes land in the keyboard's own storage.
- **Key tester.** Lights each key as you press it, counts presses, flags stuck keys. Handy after swapping switches.
- **Stock firmware for every Keychron board** is prebuilt inside the AppImage. Going back to stock is pick and flash.
- **Your own firmware.** Tap dance, combos, key overrides, Caps Word, Auto Shift, layer lighting, settings toggles saved in EEPROM, and your own C code in QMK's hooks. The app turns your current keymap into QMK source and compiles it offline with the bundled toolchain.
- **Guided flashing** with an automatic backup before and a restore after.
- **Backups and profiles.** Automatic backups, profile files, import/export of VIA-style layout backups, export to QMK `keymap.json`.

## Prerequisites

- An x86_64 Linux desktop.
- FUSE to run AppImages directly (`libfuse2` on most distros). No FUSE? Run it with `--appimage-extract-and-run`.
- On X11 sessions, Qt needs `libxcb-cursor0` (Debian/Ubuntu name; `xcb-util-cursor` on Arch, openSUSE and Fedora). Wayland sessions don't need it.

## First run

1. Download `QMK_Firmware_Mod-<version>-x86_64.AppImage` from the Releases page.
2. Make it executable: `chmod +x QMK_Firmware_Mod-*.AppImage`, or tick "Allow executing" in your file manager's properties dialog.
3. Run it: `./QMK_Firmware_Mod-*.AppImage`
4. Plug in the keyboard. It shows up on the Devices page.
5. If the Devices page says the app has no permission, click "Show setup commands". It shows three commands like these, which install a udev rule so your user can talk to the keyboard:

   ```
   sudo install -m 0644 ~/.local/share/qmk_firmware_mod/udev/50-qmk_firmware_mod.rules /etc/udev/rules.d/
   sudo udevadm control --reload-rules
   sudo udevadm trigger
   ```

   Run them in a terminal, then unplug and replug the keyboard. The app never runs sudo itself, since a GUI asking for root to poke at hardware is a bad habit.

5.5. On Fedora or any other SELinux distro, the panel adds a `restorecon` line too. Run it, or the rule gets ignored silently.

6. Click Connect (or let it connect on its own when there's exactly one keyboard).

Now the keyboard is connected, the Keymap page shows its layout, and every change you make goes straight to the keyboard.

That same udev rule is also why the Keychron Launcher website can't talk to the keyboard on Linux: Chromium's WebHID needs the same access. With the rule installed, the website works too, if you ever want it.

## Flashing the Keychron V6 8K

The V6 8K uses an Artery AT32F405 chip, not an STM32. It flashes through the AT32 bootloader (`2E3C:DF11`) and only builds from Keychron's own QMK fork. The app handles all of that, but it's worth knowing when you read QMK guides that talk about STM32.

1. Open the Flash page and pick the firmware: stock, your last build, or a file.
2. Click Flash. The app backs up your setup first.
3. Unplug the keyboard, hold **Esc**, and plug it back in. The app sees the bootloader and starts writing.
4. **DO NOT UNPLUG THE KEYBOARD WHILE IT IS FLASHING.**
5. When it comes back, the app offers to restore your backup. Say yes unless you want the new defaults.

If Esc doesn't get you into the bootloader (for example after a bad flash), take off the space bar keycap and hold the small reset button on the PCB, just left of the space bar switch, while plugging the cable in. Keychron's V-series boards keep their bootloader in ROM, so a failed flash is fixed by flashing stock firmware this way.

The Flash page can also put `QK_BOOT` on Fn + Esc for you, so later flashes need no unplugging.

## A word on storage writes

The V6 8K has no real EEPROM. Settings live in flash memory through QMK's wear-levelling layer, and flash wears out after enough writes. The app is careful: it never writes a value that's already there, lighting sliders preview without saving, and Save writes once. The status bar counts storage writes for the session so you can see it.

## Where files live

| What | Where |
| --- | --- |
| Backups, generated keymaps, custom builds, logs | `~/.local/share/qmk_firmware_mod/` |
| Settings and your own keyboard definitions | `~/.config/qmk_firmware_mod/` |

Drop a VIA definition JSON or QMK `info.json` into `~/.config/qmk_firmware_mod/definitions/` to override or add a board's layout.

## Building your own firmware

1. Open the Firmware page. It starts from what's on the keyboard right now.
2. Pick a keymap name (lowercase letters, digits, underscores).
3. Turn on what you want: Caps Word, tap dance, combos, layer lighting, toggles, custom code.
4. Click "Generate and build". The log shows the compiler output; errors are clickable.
5. Click "Flash this build" and follow the Flash steps above.

The generated source lives in `~/.local/share/qmk_firmware_mod/userspace/`. "Open folder" takes you there, or edit it in whichever editor you prefer. If you hand-edit the files, the app notices and asks before overwriting them. If you share a custom binary with anyone, share its source too ("Export source bundle"), since QMK is GPL.

## Running from source

```
python3 -m pip install --user PyQt6 pyudev hjson qmk
bash scripts/fetch_sources.sh bundle
python3 scripts/build_definitions.py --tree bundle/qmk_firmware --out bundle/definitions --via-repo bundle/via_keyboards
python3 -m qmk_firmware_mod
```

`fetch_sources.sh` needs `git`, `curl`, `tar`, `zstd` and `xz`. Building firmware from a source checkout also needs `make` on your PATH.

## Making a release

1. Go to Releases and click "Draft a new release".
2. Create a new tag there, bumping the minor version (`v1.5.0` to `v1.6.0`, no patch releases), and publish the release.
3. Go to Actions and click "Build AppImage".
4. Click "Run workflow", pick that tag under "Use workflow from", and run it.
5. The workflow builds from that tag and attaches the AppImage, its checksum, `sources.json` and `build_report.txt` to that release.

The bundled QMK fork, toolchain, flash tools and definitions are fetched fresh, at their latest, every time the workflow runs. Cutting a release is how they get updated.

The full build takes a while (it compiles stock firmware for every Keychron board). If the workflow is run on a branch instead of a tag, or the tag has no release yet, it stops right away and says so.

## License

GPL-3.0-only. See `LICENSE`.

The AppImage also carries Keychron's QMK fork (GPL-2.0-or-later) and the stock firmware built from it, QMK's toolchain and flash tools, and keyboard definitions from [the-via/keyboards](https://github.com/the-via/keyboards) (GPL-3.0). Their license texts are inside the AppImage under `usr/share/qmk_firmware_mod/licenses/`, and `sources.json` records exactly which commit and release each came from.
