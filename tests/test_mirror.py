# SPDX-License-Identifier: GPL-3.0-only
import copy

import pytest

from qmk_firmware_mod import backups
from qmk_firmware_mod.device import mirror
from qmk_firmware_mod.model import profile


def test_load_reads_everything(conn, keyboard):
    st = conn.state
    assert st.layers == 4 and st.rows == 6 and st.cols == 21
    assert st.keymap[3][5][20] == 0x0004
    assert st.encoder_map[0][0] == [0x00AA, 0x00AB]
    assert st.macro_size == 512 and st.macro_count == 16
    assert st.keychron_info is not None
    kc = st.keychron
    assert kc.debounce == (4, 5)
    assert kc.report_rate == 0
    assert kc.led_count == 108
    assert len(kc.per_key_colors) == 108
    assert kc.mixed_regions_count == 2 and len(kc.mixed_effects) == 2
    assert kc.layer.default_layer == 2


def test_identical_profile_sends_zero_writes(conn, keyboard):
    prof = profile.to_profile(conn.state)
    desired = profile.apply_profile(prof, conn.state)
    before = conn.session.storage_writes
    ops_before = keyboard.storage_ops
    assert mirror.apply_state(conn, desired) == 0
    assert conn.session.storage_writes == before
    assert keyboard.storage_ops == ops_before


def test_one_changed_key_sends_one_write(conn, keyboard):
    desired = copy.deepcopy(conn.state)
    desired.keymap[2][3][4] = 0x0029
    ops_before = keyboard.storage_ops
    assert mirror.apply_state(conn, desired) == 1
    assert keyboard.key(2, 3, 4) == 0x0029
    assert keyboard.storage_ops == ops_before + 1
    assert keyboard.writes[0x05] == 1


def test_runs_use_buffer_writes(conn, keyboard):
    desired = copy.deepcopy(conn.state)
    for c in range(21):
        desired.keymap[1][0][c] = 0x0005
    writes = mirror.apply_keymap(conn, desired.keymap)
    assert writes == 2  # 42 bytes -> 28 + 14
    assert all(keyboard.key(1, 0, c) == 5 for c in range(21))
    assert conn.state.keymap[1][0][0] == 5


def test_set_key_skips_same_value(conn, keyboard):
    assert not mirror.set_key(conn, 0, 0, 0, 0x0004)
    assert mirror.set_key(conn, 0, 0, 0, 0x0005)
    assert keyboard.key(0, 0, 0) == 5


def test_keychron_settings_apply(conn, keyboard):
    desired = copy.deepcopy(conn.state)
    desired.keychron.report_rate = 3
    desired.keychron.debounce = (1, 9)
    desired.keychron.per_key_colors[5] = (1, 2, 3)
    desired.keychron.mixed_regions[0] = 1
    n = mirror.apply_keychron(conn, desired)
    assert keyboard.report_div == 3
    assert keyboard.debounce == (1, 9)
    assert keyboard.per_key[5] == [1, 2, 3]
    assert keyboard.regions[0] == 1
    assert n == 3  # report rate, debounce, one RGB save


def test_profile_for_other_board_rejected(conn):
    prof = profile.to_profile(conn.state)
    prof["board"]["pid"] = 0x1234
    with pytest.raises(profile.ProfileError):
        profile.apply_profile(prof, conn.state)


def test_macro_profile_roundtrip(conn, keyboard):
    desired = copy.deepcopy(conn.state)
    desired.macro_buffer = b"hello\x00" + bytes(506)
    mirror.apply_state(conn, desired)
    prof = profile.to_profile(conn.state)
    assert prof["macro_buffer"] == b"hello".hex()
    back = profile.apply_profile(prof, conn.state)
    assert back.macro_buffer == conn.state.macro_buffer


def test_backups_keep_first(conn):
    paths = [backups.save(conn.state, "test", keep=3) for _ in range(6)]
    listed = backups.list_backups(conn.state.device_key)
    assert len(listed) == 4  # 3 newest + first
    assert any(b.first and b.path == paths[0] for b in listed)
