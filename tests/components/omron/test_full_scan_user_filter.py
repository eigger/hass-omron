"""The full-scan fallback reads only the users it still needs.

``get_latest_records_per_user`` already knew which users were confirmed
empty by the index path, but ``get_all_records`` read every user anyway.
On a cuff that refuses reads in an unregistered user's region (#197) the
whole scan died there and took the users that do read with it.
"""

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.omron.omron_ble.devices import DeviceConfig, Endianness
from custom_components.omron.omron_ble.driver import OmronDeviceDriver
from custom_components.omron.omron_ble.memory_protocol import MemoryReadRefused
from custom_components.omron.omron_ble.session import OmronDeviceSession

USER1_BASE = 0x01C4
USER2_BASE = 0x0804
RECORD = 0x10


def _config() -> DeviceConfig:
    return DeviceConfig(
        model="HEM-7380T1",
        endianness=Endianness.LITTLE,
        user_start_addresses=[USER1_BASE, USER2_BASE],
        per_user_records_count=[100, 100],
        record_byte_size=RECORD,
        settings_read_address=0x0010,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                },
            ],
        },
    )


def _record(when: dt.datetime, sys_val: int) -> bytearray:
    flags1 = when.hour | (when.day << 5) | (when.month << 10)
    flags2 = when.second | (when.minute << 6)
    raw = bytearray(b"\xff" * RECORD)
    raw[0] = sys_val - 25
    raw[1] = 80
    raw[2] = 70
    raw[3] = when.year - 2000
    raw[4], raw[5] = flags1 & 0xFF, flags1 >> 8
    raw[6], raw[7] = flags2 & 0xFF, flags2 >> 8
    raw[8:12] = b"\x00\x00\x00\x00"
    return raw


def _driver_and_transport(*, user2_error: Exception | None = None):
    config = _config()
    driver = OmronDeviceDriver(config)
    driver._now_func = lambda: dt.datetime(2026, 9, 21, 12, 0, 0)
    transport = OmronDeviceSession(MagicMock(), config)
    transport.unlock = AsyncMock()

    # User 1 has one record in slot 0; everything else is the empty marker.
    user1_region = bytearray(b"\xff" * (100 * RECORD))
    user1_region[0:RECORD] = _record(dt.datetime(2026, 9, 21, 11, 30, 0), 121)
    reads: list[int] = []

    async def fake_read(addr, size, block_size=0x10):
        reads.append(addr)
        if addr == 0x0010:
            return bytearray(0x18)
        if addr >= USER2_BASE:
            if user2_error is not None:
                raise user2_error
            return bytearray(b"\xff" * size)
        return user1_region[addr - USER1_BASE : addr - USER1_BASE + size]

    transport.memory.read_memory_range = AsyncMock(side_effect=fake_read)
    return driver, transport, reads


class TestGetAllRecords:
    def test_users_filter_skips_the_other_region_without_a_read(self):
        driver, transport, reads = _driver_and_transport()

        result = asyncio.run(driver.get_all_records(transport, users={1}))

        assert len(result) == 2
        assert [r["sys"] for r in result[0]] == [121]
        assert result[1] == []
        assert all(a < USER2_BASE for a in reads)

    def test_no_filter_reads_every_user(self):
        driver, transport, reads = _driver_and_transport()

        result = asyncio.run(driver.get_all_records(transport))

        assert [r["sys"] for r in result[0]] == [121]
        assert result[1] == []
        assert any(a >= USER2_BASE for a in reads)

    def test_a_refused_region_is_skipped_and_the_rest_kept(self):
        driver, transport, _ = _driver_and_transport(
            user2_error=MemoryReadRefused(USER2_BASE, 0xE3)
        )

        result = asyncio.run(driver.get_all_records(transport))

        assert [r["sys"] for r in result[0]] == [121]
        assert result[1] == []

    def test_a_silent_region_is_skipped_when_another_user_read(self):
        # No answer from user 2 after user 1 read fine: user 1's records
        # must not be thrown away with it. The caller leaves user 2's
        # sensors as they were.
        driver, transport, _ = _driver_and_transport(
            user2_error=ConnectionError("Failed to receive response after 4 retries")
        )

        result = asyncio.run(driver.get_all_records(transport))

        assert [r["sys"] for r in result[0]] == [121]
        assert result[1] == []

    def test_a_scan_where_nothing_answered_still_raises(self):
        # Every scanned user went silent: that is a dead link, and the poll
        # must fail rather than report an empty device.
        driver, transport, _ = _driver_and_transport(
            user2_error=ConnectionError("Failed to receive response after 4 retries")
        )

        with pytest.raises(ConnectionError):
            asyncio.run(driver.get_all_records(transport, users={2}))

    def test_a_refusal_does_not_count_as_an_answer_for_the_raise(self):
        # User 1 silent, user 2 refused: nothing was actually read, so the
        # silent failure still comes out.
        config = _config()
        driver = OmronDeviceDriver(config)
        transport = OmronDeviceSession(MagicMock(), config)
        transport.unlock = AsyncMock()

        async def fake_read(addr, size, block_size=0x10):
            if addr >= USER2_BASE:
                raise MemoryReadRefused(addr, 0xE3)
            raise ConnectionError("Failed to receive response after 4 retries")

        transport.memory.read_memory_range = AsyncMock(side_effect=fake_read)

        with pytest.raises(ConnectionError):
            asyncio.run(driver.get_all_records(transport))


class TestLatestPerUserFallback:
    def test_fallback_reads_only_the_users_it_still_needs(self):
        # Index path: nothing for user 1, user 2 confirmed empty. The scan
        # must go into user 1's region only.
        driver, transport, reads = _driver_and_transport(
            user2_error=MemoryReadRefused(USER2_BASE, 0xE3)
        )
        driver._get_latest_via_index = AsyncMock(return_value=({}, {2}))

        latest = asyncio.run(driver.get_latest_records_per_user(transport))

        assert latest[1]["sys"] == 121
        assert 2 not in latest
        assert all(a < USER2_BASE for a in reads)

    def test_fallback_survives_a_refused_region_it_had_to_read(self):
        # Index path gave nothing and confirmed nothing, so both users are
        # scanned; user 2 refuses. User 1 must still come back.
        driver, transport, _ = _driver_and_transport(
            user2_error=MemoryReadRefused(USER2_BASE, 0xE3)
        )
        driver._get_latest_via_index = AsyncMock(return_value=({}, set()))

        latest = asyncio.run(driver.get_latest_records_per_user(transport))

        assert latest[1]["sys"] == 121
        assert 2 not in latest

    def test_fallback_keeps_the_index_result_when_the_scanned_user_goes_silent(self):
        # Index path already has user 1; user 2 stays unconfirmed and goes
        # silent in the scan. User 1's fresh record must reach the caller.
        driver, transport, _ = _driver_and_transport(
            user2_error=ConnectionError("Failed to receive response after 4 retries")
        )
        indexed_user1 = {
            "sys": 130,
            "dia": 85,
            "bpm": 66,
            "datetime": dt.datetime(2026, 9, 21, 11, 45, 0),
            "user": 1,
        }
        driver._get_latest_via_index = AsyncMock(
            return_value=({1: indexed_user1}, set())
        )

        latest = asyncio.run(driver.get_latest_records_per_user(transport))

        assert latest == {1: indexed_user1}


def _partial_refusal_scan(stored_slots: dict[int, bytearray], *, refuse_from_slot: int):
    config = DeviceConfig(
        model="HEM-7188T1-LEO",
        endianness=Endianness.LITTLE,
        user_start_addresses=[USER1_BASE],
        per_user_records_count=[30],
        record_byte_size=RECORD,
        transmission_block_size=0x38,
    )
    driver = OmronDeviceDriver(config)
    driver._now_func = lambda: dt.datetime(2026, 9, 21, 12, 0, 0)
    transport = OmronDeviceSession(MagicMock(), config)
    transport.unlock = AsyncMock()

    region_bytes = bytearray(b"\xff" * (30 * RECORD))
    for slot_idx, raw in stored_slots.items():
        start = slot_idx * RECORD
        region_bytes[start : start + RECORD] = raw

    block_reads: list[tuple[int, int]] = []
    refuse_byte_offset = refuse_from_slot * RECORD

    async def fake_block(addr: int, size: int) -> bytes:
        block_reads.append((addr, size))
        offset = addr - USER1_BASE
        if offset + size > refuse_byte_offset:
            raise MemoryReadRefused(addr, 0xE3)
        return bytes(region_bytes[offset : offset + size])

    transport.memory.read_memory_block = AsyncMock(side_effect=fake_block)
    return driver, transport, block_reads


class TestPartialRefusalFallback:
    def test_two_stored_records_when_unwritten_slot_refuses_0xe3(self):
        driver, transport, block_reads = _partial_refusal_scan(
            {
                0: _record(dt.datetime(2026, 9, 21, 10, 0, 0), 133),
                1: _record(dt.datetime(2026, 9, 21, 10, 5, 0), 128),
            },
            refuse_from_slot=2,
        )
        unread: dict[int, str] = {}

        result = asyncio.run(driver.get_all_records(transport, unread=unread))

        assert unread == {}
        assert [r["sys"] for r in result[0]] == [133, 128]
        assert block_reads == [
            (USER1_BASE, 0x38),
            (USER1_BASE, RECORD),
            (USER1_BASE + RECORD, RECORD),
            (USER1_BASE + 2 * RECORD, RECORD),
        ]

    def test_non_aligned_bulk_prefix_trims_to_slot_boundary(self):
        driver, transport, block_reads = _partial_refusal_scan(
            {
                0: _record(dt.datetime(2026, 9, 21, 10, 0, 0), 121),
                1: _record(dt.datetime(2026, 9, 21, 10, 5, 0), 122),
                2: _record(dt.datetime(2026, 9, 21, 10, 10, 0), 123),
                3: _record(dt.datetime(2026, 9, 21, 10, 15, 0), 124),
            },
            refuse_from_slot=4,
        )
        unread: dict[int, str] = {}

        result = asyncio.run(driver.get_all_records(transport, unread=unread))

        assert unread == {}
        assert [r["sys"] for r in result[0]] == [121, 122, 123, 124]
        assert block_reads == [
            (USER1_BASE, 0x38),
            (USER1_BASE + 0x38, 0x38),
            (USER1_BASE + 3 * RECORD, RECORD),
            (USER1_BASE + 4 * RECORD, RECORD),
        ]

    def test_empty_first_slot_with_refused_second_slot_is_not_marked_refused(self):
        driver, transport, _ = _partial_refusal_scan({}, refuse_from_slot=1)
        unread: dict[int, str] = {}

        result = asyncio.run(driver.get_all_records(transport, unread=unread))

        assert result == [[]]
        assert unread == {}

    def test_slot_zero_refusal_marks_user_unread_as_refused(self):
        driver, transport, _ = _partial_refusal_scan({}, refuse_from_slot=0)
        unread: dict[int, str] = {}

        result = asyncio.run(driver.get_all_records(transport, unread=unread))

        assert result == [[]]
        assert unread == {1: "refused"}
