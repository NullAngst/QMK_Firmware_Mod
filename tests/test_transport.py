# SPDX-License-Identifier: GPL-3.0-only
import os

import pytest

from qmk_firmware_mod.device import hid_transport
from qmk_firmware_mod.device.hid_transport import DeviceInfo, HidTransport

QMK_DESCRIPTOR = bytes([0x06, 0x60, 0xFF, 0x09, 0x61, 0xA1, 0x01, 0x09, 0x62])
KEYBOARD_DESCRIPTOR = bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01])


def _node(root, name, descriptor, hid_id, product="Keychron V6 8K", phys="usb-0000:00:14.0-2/input1"):
    usb = root / "devices" / "usb1" / "1-2"
    iface = usb / f"1-2:1.{name[-1]}"
    hid = iface / f"0003:3434:0F60.000{name[-1]}"
    hid.mkdir(parents=True)
    (usb / "manufacturer").write_text("Keychron\n")
    (usb / "product").write_text(product + "\n")
    (usb / "serial").write_text("ABC123\n")
    (hid / "report_descriptor").write_bytes(descriptor)
    (hid / "uevent").write_text(f"HID_ID={hid_id}\nHID_NAME=Keychron Keychron V6 8K\nHID_PHYS={phys}\nHID_UNIQ=\n")
    node = root / "class" / "hidraw" / name
    node.mkdir(parents=True)
    (node / "device").symlink_to(hid)


def test_enumerate_finds_only_raw_interface(tmp_path):
    _node(tmp_path, "hidraw0", KEYBOARD_DESCRIPTOR, "0003:00003434:00000F60", phys="usb-x/input0")
    _node(tmp_path, "hidraw1", QMK_DESCRIPTOR, "0003:00003434:00000F60")
    found = hid_transport.enumerate_raw_hid(tmp_path / "class" / "hidraw")
    assert len(found) == 1
    info = found[0]
    assert info.path == b"/dev/hidraw1"
    assert (info.vid, info.pid) == (0x3434, 0x0F60)
    assert info.product == "Keychron V6 8K" and info.manufacturer == "Keychron"
    assert info.serial == "ABC123" and info.interface == 1
    assert info.key == "3434_0f60_ABC123"


def test_enumerate_missing_sysfs(tmp_path):
    assert hid_transport.enumerate_raw_hid(tmp_path / "nope") == []


def test_transport_framing_over_fifo(tmp_path):
    fifo = tmp_path / "fake_hidraw"
    os.mkfifo(fifo)
    t = HidTransport(DeviceInfo(str(fifo).encode(), 1, 2, "", "", "", 1))
    try:
        t.write(bytes([0x01]))
        # The FIFO echoes the 33-byte frame: report number 0, then the report.
        echoed = t.read(200)
        assert echoed == bytes([0x00, 0x01]) + bytes(30)
        assert t.read(10) is None
        with pytest.raises(ValueError):
            t.write(bytes(33))
    finally:
        t.close()


def test_permission_denied(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root can open anything")
    node = tmp_path / "hidraw9"
    node.write_bytes(b"")
    node.chmod(0)
    with pytest.raises(hid_transport.PermissionDenied):
        HidTransport(DeviceInfo(str(node).encode(), 1, 2, "", "", "", 1))
