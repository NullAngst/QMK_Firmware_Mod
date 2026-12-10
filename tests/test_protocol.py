# SPDX-License-Identifier: GPL-3.0-only
import pytest
from fake_device import LEDS, MACRO_SIZE, FakeKeyboard

from qmk_firmware_mod.device import keychron as kcm
from qmk_firmware_mod.device.keychron import KeychronClient, MixedEffect, SnapPair
from qmk_firmware_mod.device.session import Denied, DeviceTimeout, Session, Unsupported
from qmk_firmware_mod.device.via import Geometry, ViaClient


def make(kb=None):
    kb = kb or FakeKeyboard()
    events = []
    s = Session(kb, on_event=events.append, timeout_ms=50)
    return kb, s, ViaClient(s), KeychronClient(s), events


def test_protocol_version_and_layers():
    _, _, via, _, _ = make()
    assert via.protocol_version() == 0x000C
    assert via.layer_count() == 4
    assert via.uptime_ms() == 123456


def test_keycode_roundtrip():
    kb, _, via, _, _ = make()
    via.set_keycode(1, 2, 3, 0x7C00)
    assert kb.key(1, 2, 3) == 0x7C00
    assert via.get_keycode(1, 2, 3) == 0x7C00


def test_bulk_keymap_read_matches_single_reads():
    kb, _, via, _, _ = make()
    kb.keymap[10], kb.keymap[11] = 0x12, 0x34
    km = via.read_keymap(Geometry(4, 6, 21))
    assert km[0][0][5] == 0x1234
    assert len(km) == 4 and len(km[0]) == 6 and len(km[0][0]) == 21
    assert kb.writes[0x12] == 36  # 1008 bytes / 28


def test_matrix_state():
    kb, _, via, _, _ = make()
    kb.matrix[2] = (1 << 0) | (1 << 20)
    m = via.matrix_state(6, 21)
    assert m[2][0] and m[2][20] and not m[2][1]
    assert not any(m[0])


def test_encoder():
    kb, _, via, _, _ = make()
    assert via.get_encoder(0, 0, True) == 0x00AB
    via.set_encoder(0, 0, False, 0x0080)
    assert kb.encoders[0][0][0] == 0x0080


def test_macro_buffer_roundtrip():
    kb, _, via, _, _ = make()
    data = bytes(range(1, 60)) + bytes(MACRO_SIZE - 59)
    via.write_macro_buffer(data)
    assert bytes(kb.macros) == data
    assert via.read_macro_buffer() == data


def test_unsupported_raises():
    _, _, via, _, _ = make()
    assert not via.supports(0x0A)
    with pytest.raises(Unsupported):
        via.s.request([0x0B])


def test_deny_list():
    _, s, _, _, _ = make()
    for cmd in (0xA9, 0xAA, 0xAB):
        with pytest.raises(Denied):
            s.request([cmd])


def test_unsolicited_events_are_routed():
    kb, s, via, _, events = make()
    kb.unsolicited_before_reply = [bytes([0xA3, 2, 3]) + bytes(29)]
    assert via.layer_count() == 4
    assert len(events) == 1 and events[0][0] == 0xA3
    ev = kcm.parse_event(events[0])
    assert ev.kind == "layer" and ev.data["active_layer"] == 3


def test_report_rate_notify_does_not_answer_other_misc():
    kb, s, _, kc, events = make()
    kb.unsolicited_before_reply = [bytes([0xA7, 0x0D, 0, 1, 0x7F]) + bytes(27)]
    algo, time_ms = kc.debounce()
    assert (algo, time_ms) == (4, 5)
    assert kcm.parse_event(events[0]).data["divider"] == 1


def test_timeout_then_retry_succeeds():
    kb, s, via, _, _ = make()
    kb.drop_next = 1
    assert via.layer_count() == 4


def test_timeout_raises():
    kb, s, via, _, _ = make()
    kb.drop_next = 5
    with pytest.raises(DeviceTimeout):
        via.layer_count()


def test_keychron_probe():
    _, _, _, kc, _ = make()
    info = kc.probe()
    assert info.protocol_version == 2
    assert info.firmware.startswith("v1.1.0")
    assert info.has(kcm.FEATURE_KEYCHRON_RGB) and info.has(kcm.FEATURE_NKRO)
    assert info.misc(kcm.MISC_REPORT_RATE)
    assert info.mcu == "AT32F405"
    assert info.bootloader_kind == 0
    assert info.rgb_version == 1


def test_non_keychron_probe_is_none():
    _, _, _, kc, _ = make(FakeKeyboard(keychron=False))
    assert kc.probe() is None


def test_report_rate_and_debounce():
    kb, _, _, kc, _ = make()
    kc.set_report_rate(3)
    assert kc.report_rate() == (3, 0x7F)
    assert kcm.report_rate_hz(3) == 1000
    kc.set_debounce(2, 7)
    assert kb.debounce == (2, 7)
    with pytest.raises(ValueError):
        kc.set_report_rate(7)


def test_nkro_adaptive_set_fails():
    _, _, _, kc, _ = make()
    state = kc.nkro()
    assert state == {"enabled": True, "switchable": False, "adaptive": True}
    with pytest.raises(kcm.CommandFailed):
        kc.set_nkro(False)


def test_snap_click_pairs():
    kb, _, _, kc, _ = make()
    assert kc.snap_click_count() == 20
    pairs = [SnapPair(2, 0x04, 0x07)] * 11
    kc.set_snap_click_pairs(0, pairs)
    assert kb.snap_pairs[10] == [2, 4, 7]
    got = kc.snap_click_pairs()
    assert got[10] == SnapPair(2, 4, 7) and got[11] == SnapPair(0, 0, 0)


def test_rgb_per_key_and_mixed():
    kb, _, _, kc, _ = make()
    assert kc.led_count() == LEDS
    colors = [(i, 255, 200) for i in range(LEDS)]
    kc.set_per_key_colors(0, colors)
    assert kc.per_key_colors(LEDS) == colors
    assert kc.led_map_row(1, 21)[0] == 21
    assert kc.led_map_row(5, 21)[20] == 0xFF
    regions = [i % 2 for i in range(LEDS)]
    kc.set_mixed_regions(0, regions)
    assert kc.mixed_regions(LEDS) == regions
    effects = [MixedEffect(4, 10, 20, 30, 70000), MixedEffect(5, 1, 2, 3, 1)]
    kc.set_mixed_effects(1, 2, effects)
    assert kc.mixed_effects(1, 5)[2:4] == effects
    ind = kc.indicators()
    assert ind.supported == 0x03
    kc.set_indicators(0x02, 1, 2, 3)
    assert kb.indicators[4] == 128  # floored


def test_storage_write_counter():
    kb, s, via, kc, _ = make()
    via.layer_count()
    via.get_keycode(0, 0, 0)
    assert s.storage_writes == 0
    via.set_keycode(0, 0, 0, 5)
    kc.rgb_save()
    kc.set_indicators(0, 0, 0, 200)  # RAM only
    assert s.storage_writes == 2
