# SPDX-License-Identifier: GPL-3.0-only
"""Entry point: python -m qmk_firmware_mod [--self-test] [--debug]"""

from __future__ import annotations

import os
import sys


def main() -> int:
    if os.geteuid() == 0 and "--allow-root" not in sys.argv:
        print(
            "QMK_Firmware_Mod refuses to run as root. Keyboard access comes from a udev rule, "
            "not from privileges; the app shows the commands to install it.",
            file=sys.stderr,
        )
        return 1
    if "--self-test" in sys.argv:
        from .selftest import run

        return run(sys.argv)
    from .app import main as app_main

    return app_main(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
