"""TruRead sequence collection on the index read path (#58, #193).

A TruRead session is stored as three consecutive slots tagged pos=1, 2, 3;
the monitor displays only their average. The index probe has to reach back
past the cursor to rebuild it, but only on models that opt in and only while
the slots still count down 3 → 2 → 1.
"""

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock

from custom_components.omron.omron_ble.devices import (
    DeviceConfig,
    Endianness,
    get_device_config,
)
from custom_components.omron.omron_ble.driver import OmronDeviceDriver
from custom_components.omron.omron_ble.session import OmronDeviceSession

INDEX_ADDR = 0x0010
USER1_BASE = 0x01C4
USER2_BASE = 0x0804
SLOTS = 100
RECORD_SIZE = 0x10
NOW = dt.datetime(2026, 9, 20, 9, 0, 0)


def _record(sys: int, dia: int, bpm: int, when: dt.datetime, pos: int = 0) -> bytearray:
    """Encode a classic 14-byte vital record (byte-aligned layout) into a 0x10 slot."""
    flags1 = when.hour | (when.day << 5) | (when.month << 10)
    flags2 = when.second | (when.minute << 6) | (1 << 12) | (pos << 14)
    raw = bytearray(b"\xff" * RECORD_SIZE)
    raw[0] = sys - 25
    raw[1] = dia
    raw[2] = bpm
    raw[3] = when.year - 2000
    raw[4] = flags1 & 0xFF
    raw[5] = flags1 >> 8
    raw[6] = flags2 & 0xFF
    raw[7] = flags2 >> 8
    raw[8:12] = b"\x00\x00\x00\x00"
    return raw


def _config(truread: bool, users: int = 1) -> DeviceConfig:
    layout = {
        "index_region_byte_size": 0x18,
        "endianness": "little",
        "users": [
            {
                "write_cursor_offset": 0x00,
                "unread_counter_offset": 0x04,
                "write_cursor_mask": 0xFF,
                "slot_index_min": 0,
                "slot_index_max": SLOTS - 1,
                "slot_index_bias": -1,
            },
            {
                "write_cursor_offset": 0x02,
                "unread_counter_offset": 0x06,
                "write_cursor_mask": 0xFF,
                "slot_index_min": 0,
                "slot_index_max": SLOTS - 1,
                "slot_index_bias": -1,
            },
        ][:users],
    }
    if truread:
        layout["truread_sequence"] = True
    return DeviceConfig(
        model="HEM-7380T1",
        endianness=Endianness.LITTLE,
        user_start_addresses=[USER1_BASE, USER2_BASE][:users],
        per_user_records_count=[SLOTS] * users,
        record_byte_size=RECORD_SIZE,
        settings_read_address=INDEX_ADDR,
        index_pointer_layout=layout,
    )


def _run(
    config: DeviceConfig,
    cursor_slot: int,
    slots: dict[int, bytearray],
    *,
    user2: tuple[int, dict[int, bytearray]] | None = None,
    return_all_users: bool = True,
):
    """Probe with user 1's cursor on ``cursor_slot``; return (result, user-1 slots read).

    ``user2`` is an optional ``(cursor_slot, slots)`` pair for the second user.
    """
    driver = OmronDeviceDriver(config)
    driver._now_func = lambda: NOW
    transport = OmronDeviceSession(MagicMock(), config)
    transport.unlock = AsyncMock()

    index_bytes = bytearray(0x18)
    # slot_index_bias=-1: the cursor holds the *next* write position.
    index_bytes[0:2] = (cursor_slot + 1).to_bytes(2, "little")
    if user2 is not None:
        index_bytes[2:4] = (user2[0] + 1).to_bytes(2, "little")
    probed: list[int] = []

    async def fake_read(addr, size, block_size=0x10):
        if addr == INDEX_ADDR:
            return index_bytes
        if user2 is not None and addr >= USER2_BASE:
            slot = (addr - USER2_BASE) // RECORD_SIZE
            return user2[1].get(slot, bytearray(b"\xff" * RECORD_SIZE))
        slot = (addr - USER1_BASE) // RECORD_SIZE
        probed.append(slot)
        return slots.get(slot, bytearray(b"\xff" * RECORD_SIZE))

    transport.memory.read_memory_range = AsyncMock(side_effect=fake_read)
    result = asyncio.run(
        driver._get_latest_via_index(transport, return_all_users=return_all_users)
    )
    if return_all_users:
        result, _empty = result
    return result, probed


def _session(
    first_slot: int, start: dt.datetime, span: dt.timedelta = dt.timedelta(minutes=2)
) -> dict[int, bytearray]:
    """Three TruRead sub-measurements starting at first_slot, the last one ``span`` after the first."""
    return {
        first_slot % SLOTS: _record(120, 88, 70, start, pos=1),
        (first_slot + 1) % SLOTS: _record(119, 85, 74, start + span / 2, pos=2),
        (first_slot + 2) % SLOTS: _record(118, 82, 71, start + span, pos=3),
    }


class TestTruReadIndexSequence:
    def test_public_latest_normalizes_sequence_position_for_full_scan_fallback(self):
        driver = OmronDeviceDriver(_config(True))

        record = driver._finalize_public_latest_record(
            {"sys": 123, "dia": 80, "pos": 3}, user=1
        )

        assert record["pos"] == 0

    def test_opted_in_model_reports_average(self):
        start = NOW - dt.timedelta(hours=1)
        result, probed = _run(_config(True), 22, _session(20, start))

        rec = result[1]
        assert rec["measurement_type"] == "truread_average"
        assert (rec["sys"], rec["dia"], rec["bpm"]) == (119, 85, 72)
        assert rec["pos"] == 0
        assert [d["pos"] for d in rec["truread_details"]] == [1, 2, 3]
        assert probed == [22, 21, 20]

    def test_sequence_across_ring_wrap(self):
        # Slots 98, 99, 0: the cursor sits on slot 0 and the older two are at
        # the top of the ring. Slot numbers restart, but probe order does not.
        start = NOW - dt.timedelta(hours=1)
        result, probed = _run(_config(True), 0, _session(98, start))

        assert result[1]["measurement_type"] == "truread_average"
        assert probed == [0, 99, 98]

    def test_single_measurement_reads_one_slot(self):
        # A Single at the cursor (pos=0) must not trigger the extra reads,
        # even when an older TruRead session sits just behind it.
        start = NOW - dt.timedelta(hours=2)
        slots = _session(20, start)
        slots[23] = _record(130, 90, 65, NOW - dt.timedelta(hours=1))
        result, probed = _run(_config(True), 23, slots)

        rec = result[1]
        assert rec["measurement_type"] == "single"
        assert (rec["sys"], rec["dia"], rec["bpm"]) == (130, 90, 65)
        assert probed == [23]

    def test_cursor_record_wins_over_older_later_timestamp(self):
        # Device clock was set back: the slot behind the cursor carries a
        # later timestamp. The cursor slot is still the newest measurement.
        slots = {
            21: _record(140, 95, 80, NOW - dt.timedelta(minutes=10), pos=2),
            22: _record(125, 85, 70, NOW - dt.timedelta(minutes=70), pos=3),
        }
        result, probed = _run(_config(True), 22, slots)

        rec = result[1]
        assert rec["measurement_type"] == "single"
        assert rec["sys"] == 125
        # pos=3 is a sequence index here, not a posture flag.
        assert rec["pos"] == 0
        assert probed == [22, 21, 20]

    def test_partial_sequence_falls_back_to_cursor(self):
        # Polled mid-session: pos=3 at the cursor but pos=1 is missing.
        slots = {
            21: _record(119, 85, 74, NOW - dt.timedelta(minutes=2), pos=2),
            22: _record(118, 82, 71, NOW - dt.timedelta(minutes=1), pos=3),
        }
        result, probed = _run(_config(True), 22, slots)

        assert result[1]["measurement_type"] == "single"
        assert result[1]["sys"] == 118
        assert result[1]["pos"] == 0
        assert probed == [22, 21, 20]

    def test_model_without_flag_keeps_single_read(self):
        start = NOW - dt.timedelta(hours=1)
        result, probed = _run(_config(False), 22, _session(20, start))

        rec = result[1]
        assert rec["measurement_type"] == "single"
        assert rec["sys"] == 118
        assert probed == [22]

    def test_session_window_boundary(self):
        start = NOW - dt.timedelta(hours=1)
        inside, _ = _run(
            _config(True), 22, _session(20, start, dt.timedelta(minutes=15))
        )
        outside, _ = _run(
            _config(True), 22, _session(20, start, dt.timedelta(minutes=15, seconds=1))
        )

        assert inside[1]["measurement_type"] == "truread_average"
        assert outside[1]["measurement_type"] == "single"

    def test_single_record_path_reports_average(self):
        # get_latest_record() (single-user devices) takes the
        # return_all_users=False path and must reconstruct the average too.
        start = NOW - dt.timedelta(hours=1)
        record, probed = _run(
            _config(True), 22, _session(20, start), return_all_users=False
        )

        assert record["measurement_type"] == "truread_average"
        assert (record["sys"], record["dia"], record["bpm"]) == (119, 85, 72)
        assert record["user"] == 1
        assert probed == [22, 21, 20]

    def test_two_users_reduced_independently(self):
        start = NOW - dt.timedelta(hours=1)
        user2_slots = {5: _record(135, 92, 66, NOW - dt.timedelta(minutes=30))}
        result, probed = _run(
            _config(True, users=2), 22, _session(20, start), user2=(5, user2_slots)
        )

        assert result[1]["measurement_type"] == "truread_average"
        assert result[1]["sys"] == 119
        assert result[2]["measurement_type"] == "single"
        assert result[2]["sys"] == 135
        assert probed == [22, 21, 20]


class TestCatalogOptIn:
    def test_confirmed_models_opt_in(self):
        for model in ("HEM-7342T", "HEM-7380T1", "HEM-7196T1", "HEM-7386T1", "BP5465"):
            assert (
                get_device_config(model).index_pointer_layout.get("truread_sequence")
                is True
            )

    def test_unconfirmed_siblings_opt_in(self):
        # Same record layout as the HEM-7386T1; no hardware report yet (#369).
        for model in ("HEM-7376T1", "HEM-7377T1"):
            assert (
                get_device_config(model).index_pointer_layout.get("truread_sequence")
                is True
            )

    def test_other_models_do_not(self):
        for model in ("HEM-7155T-MW3", "HEM-7142T2", "HEM-7361T", "HEM-9601T"):
            assert not get_device_config(model).index_pointer_layout.get(
                "truread_sequence"
            )


def _afib_candidates(afibs, ihbs=(1, 1, 1)):
    base = dt.datetime(2026, 9, 20, 9, 0, 0)
    out = []
    for i, (afib, ihb) in enumerate(zip(afibs, ihbs)):
        pos = 3 - i
        out.append(
            (
                0,
                {
                    "sys": 120,
                    "dia": 80,
                    "bpm": 70,
                    "pos": pos,
                    "datetime": base - dt.timedelta(minutes=i),
                    "afib": afib,
                    "ihb": ihb,
                    "mov": 1,
                },
            )
        )
    return out


def _average(candidates):
    driver = OmronDeviceDriver.__new__(OmronDeviceDriver)
    driver._config = get_device_config("HEM-7380T1")
    return driver._truread_average(candidates)


def test_truread_average_afib_is_or_of_the_three_slots():
    # Only the oldest slot (pos=1) has the flag.
    avg = _average(_afib_candidates((0, 0, 1)))

    assert avg["afib"] == 1
    assert avg["ihb"] == 1
    assert avg["mov"] == 1
    assert [d["afib"] for d in avg["truread_details"]] == [1, 0, 0]


def test_truread_average_low_battery_follows_the_newest_reading():
    for newest_first in ((1, 0, 0), (0, 0, 1)):
        candidates = _afib_candidates((0, 0, 0))
        for (_, record), low in zip(candidates, newest_first):
            record["low_battery"] = low

        assert _average(candidates)["low_battery"] == newest_first[0]


def test_truread_average_without_afib_keeps_ihb_and_mov():
    avg = _average(_afib_candidates((0, 0, 0)))

    assert avg["afib"] == 0
    assert avg["ihb"] == 1
    assert avg["mov"] == 1


def test_truread_average_without_afib_key_leaves_it_out():
    candidates = _afib_candidates((0, 0, 0))
    for _, record in candidates:
        del record["afib"]

    avg = _average(candidates)

    assert "afib" not in avg
    assert all(d["afib"] is None for d in avg["truread_details"])
