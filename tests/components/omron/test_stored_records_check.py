"""A full memory read is checked, finished and, on request, sent (#234, #329).

``Memory`` is the record memory of a HEM-7380T1: an index with a counter per
user, rings of 100 slots, and a refusal (0xE3) for the slots never written.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.backends.device import BLEDevice
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.omron import history
from custom_components.omron.const import CONF_SYNC_STORED_RECORDS, DOMAIN
from custom_components.omron.omron_ble import OmronBluetoothDeviceData
from custom_components.omron.omron_ble.devices import DeviceConfig, get_device_config
from custom_components.omron.omron_ble.memory_protocol import MemoryReadRefused
from custom_components.omron.omron_ble.parser import (
    StoredRecords,
    StoredRecordsNotConnected,
    StoredRecordsSessionRefused,
)
from custom_components.omron.omron_ble.session import OmronDeviceSession
from tests.components.omron.poll_fakes import FakeSession, ble_device
from tests.components.omron.test_read_stored_records import (
    SERVICE_TARGET,
    _device_id,
)
from tests.components.omron.test_stored_records_sync import OPTED_IN
from tests.components.omron.test_user_subentries import (
    ADDRESS,
    _entry,
    _setup,
    _unload,
)

MODEL = "HEM-7380T1"
CONFIG = get_device_config(MODEL)
SIZE = CONFIG.record_byte_size
RING = 100
FIRST = dt.datetime(2026, 9, 1, 8, 0, 0)
NOW = dt.datetime(2027, 6, 1, 12, 0, 0)


def _raw(number: int, when: dt.datetime, sys: int) -> bytes:
    flags1 = when.hour | (when.day << 5) | (when.month << 10)
    flags2 = when.second | (when.minute << 6) | (1 << 12)
    raw = bytearray(SIZE)
    raw[0:4] = bytes([sys - 25, 80, 70, when.year - 2000])
    raw[4:6] = flags1.to_bytes(2, "little")
    raw[6:8] = flags2.to_bytes(2, "little")
    raw[10:12] = number.to_bytes(2, "little")
    raw[14] = sum(raw[:14]) & 0xFF
    return bytes(raw)


class Memory:
    """The memory of one cuff, shared by every session opened with it."""

    def __init__(self, *counters: int) -> None:
        self.counters = list(counters)
        self.slots: list[dict[int, bytes]] = [
            {
                (number - 1) % RING: _raw(
                    number, FIRST + dt.timedelta(hours=number), 100 + number % 50
                )
                for number in range(max(counter - RING, 0) + 1, counter + 1)
            }
            for counter in counters
        ]
        # Users (1-based) whose region drops the link, and how often.
        self.drops: dict[int, int] = {}
        self.index_error: Exception | None = None

    def change(self, user: int, number: int, when: dt.datetime, sys: int) -> None:
        self.slots[user - 1][(number - 1) % RING] = _raw(number, when, sys)

    def index(self) -> bytes:
        raw = bytearray(CONFIG.index_pointer_layout["index_region_byte_size"])
        for user, counter in zip(
            CONFIG.index_pointer_layout["users"], self.counters, strict=True
        ):
            at = user["write_cursor_offset"]
            raw[at : at + 2] = ((counter - 1) % RING + 1).to_bytes(2, "little")
            at = user["latest_sequence_offset"]
            raw[at : at + 2] = counter.to_bytes(2, "little")
        return bytes(raw)


class Session(FakeSession):
    """One connection. Like the real one, it cannot be closed once the link is gone."""

    def __init__(self, memory: Memory) -> None:
        super().__init__()
        self.cuff = memory
        self.linked = True
        self.regions: list[int] = []
        self.connect = AsyncMock()
        self.unlock = AsyncMock()
        self.memory.read_memory_range = self._read

    async def _read(self, addr: int, size: int, block_size: int = 0x10) -> bytes:
        if not self.linked:
            raise ConnectionError("Not connected")
        if addr == CONFIG.settings_read_address:
            if self.cuff.index_error is not None:
                raise self.cuff.index_error
            return self.cuff.index()
        user = max(u for u in (1, 2) if addr >= CONFIG.user_start_addresses[u - 1])
        self.regions.append(user)
        if self.cuff.drops.get(user):
            self.cuff.drops[user] -= 1
            self.linked = False
            raise ConnectionError("Failed to receive response after 4 retries")
        start = addr - CONFIG.user_start_addresses[user - 1]
        slots = self.cuff.slots[user - 1]
        found = b""
        for slot in range(start // SIZE, (start + size) // SIZE):
            if slot not in slots:
                raise MemoryReadRefused(addr, 0xE3, partial_data=found)
            found += slots[slot]
        return found

    def memory_session_after_unlock(self, pair_first: bool = False):
        session = self

        class _Open:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc_info) -> bool:
                if exc_info[0] is None and not session.linked:
                    raise TimeoutError
                return False

        return _Open()


def _connect(data: OmronBluetoothDeviceData, memory: Memory) -> list[Session]:
    """Let ``data`` open sessions with the cuff; the list fills as it does."""
    sessions: list[Session] = []

    def open_session(ble, pairing_session=False):
        sessions.append(Session(memory))
        return sessions[-1]

    data._open_session = open_session
    data._driver._now_func = lambda: NOW
    return sessions


def _parser(memory: Memory) -> tuple[OmronBluetoothDeviceData, list[Session]]:
    data = OmronBluetoothDeviceData(device_model=MODEL, get_tz=lambda: dt.UTC)
    return data, _connect(data, memory)


def _numbers(records: list[dict[str, Any]], user: int) -> list[int]:
    return [r["sequence"] for r in records if r["user"] == user]


# --- the records' numbers -----------------------------------------------------


async def test_records_carry_the_number_the_sync_gives_them() -> None:
    data, _ = _parser(Memory(13, 4))
    found = await data.async_read_stored_records(ble_device())
    assert _numbers(found.records, 1) == list(range(1, 14))
    assert _numbers(found.records, 2) == [1, 2, 3, 4]
    assert found.counters == {1: 13, 2: 4}
    assert found.unread == {}


async def test_numbers_follow_a_ring_that_went_round() -> None:
    data, _ = _parser(Memory(137, 100))
    found = await data.async_read_stored_records(ble_device())
    assert _numbers(found.records, 1) == list(range(38, 138))
    assert _numbers(found.records, 2) == list(range(1, 101))
    newest = [r for r in found.records if r["user"] == 1][-1]
    assert newest["slot"] == 36


@pytest.mark.parametrize("model", sorted(OPTED_IN))
@pytest.mark.parametrize("rounds", [0, 1])
async def test_every_profile_numbers_records_as_its_sync_does(
    model: str, rounds: int
) -> None:
    """Only the layout is the profile's: a fake record is just its number."""
    config = get_device_config(model)
    rings = config.per_user_records_count
    counters = [3 + user + rounds * ring for user, ring in enumerate(rings)]
    order = str(config.index_pointer_layout.get("endianness", config.endianness))
    index = bytearray(config.index_pointer_layout["index_region_byte_size"])
    for user, counter, ring in zip(
        config.index_pointer_layout["users"], counters, rings, strict=True
    ):
        width, at = user.get("cursor_width", 2), user["write_cursor_offset"]
        cursor = (counter - 1) % ring - user.get("slot_index_bias", -1)
        index[at : at + width] = cursor.to_bytes(width, order)
        if (at := user.get("latest_sequence_offset")) is not None:
            index[at : at + 2] = counter.to_bytes(2, order)

    def parse(self, raw: bytes) -> dict[str, Any]:
        number = int.from_bytes(raw[:2], "big")
        if number == 0xFFFF:
            raise ValueError("empty")
        values = {"sys": 120, "dia": 80, "bpm": 70, "weight": 70.0}
        when = FIRST + dt.timedelta(hours=number)
        return {**values, "datetime": when, "_record_id": number}

    async def read(addr: int, size: int, block_size: int = 0x10) -> bytes:
        if addr == config.settings_read_address:
            return bytes(index[:size])
        starts = config.user_start_addresses
        user = max(i for i, start in enumerate(starts) if addr >= start)
        first = (addr - starts[user]) // config.record_byte_size
        raw = b""
        for slot in range(first, first + size // config.record_byte_size):
            number = (
                slot + 1 + rings[user] * ((counters[user] - slot - 1) // rings[user])
            )
            raw += (number if number > 0 else 0xFFFF).to_bytes(2, "big")
            raw += bytes(config.record_byte_size - 2)
        return raw

    data = OmronBluetoothDeviceData(device_model=model, get_tz=lambda: dt.UTC)
    data._driver._now_func = lambda: NOW
    session = FakeSession()
    session.unlock = AsyncMock()
    session.memory.read_memory_range = read
    with patch.object(DeviceConfig, "parse_record", parse):
        found = await data._scan_all_records(session, None)
        synced = await data._driver.get_records_since(
            session, {user + 1: 0 for user in range(len(rings))}, max_reads=1000
        )
    for user, counter in enumerate(counters, start=1):
        times = {
            r["sequence"]: r["device_time"] for r in found.records if r["user"] == user
        }
        assert times == {
            r["sequence"]: r["datetime"].isoformat() for r in synced[user].records
        }
        assert max(times) == counter and len(times) == min(counter, rings[user - 1])


async def test_a_leftover_the_counter_no_longer_covers_has_no_number() -> None:
    memory = Memory(20, 1)
    memory.counters[0] = 3  # the memory was cleared, the old slots were not
    data, _ = _parser(memory)
    found = await data.async_read_stored_records(ble_device())
    numbers = [r["sequence"] for r in found.records if r["user"] == 1]
    assert numbers == [1, 2, 3] + [None] * 17
    check = history.check_records(found)
    assert check[1]["gaps"] == []


async def test_records_without_an_index_are_still_returned() -> None:
    memory = Memory(2, 1)
    memory.index_error = MemoryReadRefused(0x0010, 0xE3)
    data, _ = _parser(memory)
    found = await data.async_read_stored_records(ble_device())
    assert len(found.records) == 3
    assert found.counters == {}
    assert all(record["sequence"] is None for record in found.records)
    assert history.check_records(found) == {}


# --- a link that goes away ----------------------------------------------------


async def test_what_was_read_survives_a_session_that_cannot_be_closed() -> None:
    memory = Memory(13, 12)
    memory.drops = {2: 1}
    data, sessions = _parser(memory)
    found = await data.async_read_stored_records(ble_device())
    assert _numbers(found.records, 1) == list(range(1, 14))
    assert found.unread == {2: "failed"}
    assert found.counters == {1: 13}
    assert len(sessions) == 1 and sessions[0].closed


async def test_the_real_memory_session_raises_when_closed_on_a_dead_link() -> None:
    """What ``Session`` above imitates."""
    session = OmronDeviceSession(MagicMock(), CONFIG)
    session.unlock = AsyncMock()
    memory = session.memory

    async def opened() -> None:
        memory._memory_session_active = True

    memory.open_memory_session = opened
    memory._write_command_and_wait_reply = AsyncMock(side_effect=TimeoutError)
    memory._unsubscribe_notify_channels = AsyncMock()
    with pytest.raises(TimeoutError):
        async with session.memory_session_after_unlock():
            pass


async def test_only_the_asked_users_are_read() -> None:
    data, sessions = _parser(Memory(5, 4))
    found = await data.async_read_stored_records(ble_device(), {2})
    assert set(sessions[0].regions) == {2}
    assert {r["user"] for r in found.records} == {2}
    assert found.counters == {2: 4}


# --- the check ----------------------------------------------------------------


async def _check(memory: Memory) -> dict[int, dict[str, Any]]:
    data, _ = _parser(memory)
    return history.check_records(await data.async_read_stored_records(ble_device()))


async def test_a_clean_memory_has_no_findings() -> None:
    clean = {"gaps": [], "duplicates": [], "out_of_order": []}
    assert await _check(Memory(130, 1)) == {
        1: {"newest_sequence": 130, **clean},
        2: {"newest_sequence": 1, **clean},
    }


async def test_a_record_that_cannot_be_read_is_a_gap() -> None:
    memory = Memory(9, 1)
    memory.change(1, 4, dt.datetime(2001, 1, 1), 120)  # before 2010
    memory.change(1, 9, dt.datetime(2001, 1, 1), 120)  # the newest one
    check = await _check(memory)
    assert check[1]["gaps"] == [4, 9]
    assert check[2]["gaps"] == []


async def test_repeated_and_disordered_records_are_listed() -> None:
    memory = Memory(8, 1)
    memory.change(1, 4, FIRST + dt.timedelta(hours=3), 103)  # as record 3
    memory.change(1, 6, FIRST, 130)  # the clock was set back
    check = await _check(memory)
    assert check[1]["duplicates"] == [4]
    assert check[1]["out_of_order"] == [6]


# --- the action ---------------------------------------------------------------


def _listen(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The data of every ``omron_measurement`` event from here on."""
    events: list[dict[str, Any]] = []

    @callback
    def fired(event: Event) -> None:
        events.append(event.data)

    hass.bus.async_listen("omron_measurement", fired)
    return events


async def _cuff(
    hass: HomeAssistant, memory: Memory, *, sync: bool = True
) -> tuple[MockConfigEntry, list[Session], list[dict[str, Any]]]:
    """A set-up entry whose sessions reach ``memory``, and the events it fires."""
    entry = _entry(hass, MODEL, options={CONF_SYNC_STORED_RECORDS: sync})
    await _setup(hass, entry)
    sessions = _connect(entry.runtime_data.device_data, memory)
    return entry, sessions, _listen(hass)


async def _read(hass: HomeAssistant, entry: MockConfigEntry, **data: Any):
    with patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})):
        response = await hass.services.async_call(
            DOMAIN,
            "read_stored_records",
            {"device_id": _device_id(hass, entry), **data},
            blocking=True,
            return_response=True,
        )
    await hass.async_block_till_done()
    return response


async def _sync(hass: HomeAssistant, entry: MockConfigEntry, memory: Memory) -> None:
    """The stored-record part of a poll: read since the last position, publish."""
    data = entry.runtime_data.device_data
    session = Session(memory)
    await data._collect_stored_history(session, session.trace)
    await history.async_publish_history(hass, entry)
    await hass.async_block_till_done()


async def test_the_user_that_broke_off_is_read_again(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(13, 12)
    memory.drops = {2: 1}
    entry, sessions, events = await _cuff(hass, memory)
    response = await _read(hass, entry)
    assert response["users"] == {"1": 13, "2": 12}
    assert response["unread_users"] == {}
    assert set(response["check"]) == {"1", "2"}
    times = [r["measured_at"] for r in response["records"]]
    assert times == sorted(times)
    assert set(sessions[0].regions) == {1, 2}
    assert set(sessions[1].regions) == {2}
    assert len(sessions) == 2
    assert events == [] and "sent" not in response
    await _unload(hass, entry)


async def test_a_link_dropped_before_any_user_was_read_is_tried_again(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(13, 12)
    memory.drops = {1: 1}
    entry, sessions, _ = await _cuff(hass, memory)
    response = await _read(hass, entry)
    assert response["users"] == {"1": 13, "2": 12}
    assert response["unread_users"] == {}
    assert len(sessions) == 2
    await _unload(hass, entry)


@pytest.mark.parametrize(
    "then", [StoredRecordsNotConnected("asleep"), StoredRecordsSessionRefused("no")]
)
async def test_a_dropped_link_is_not_reported_as_a_lost_pairing(
    hass: HomeAssistant, enable_bluetooth: None, then: Exception
) -> None:
    entry, _, _ = await _cuff(hass, Memory(1, 1))
    reader = AsyncMock(side_effect=[ConnectionError("link lost"), then])
    with (
        patch.object(
            entry.runtime_data.device_data, "async_read_stored_records", reader
        ),
        pytest.raises(HomeAssistantError, match="link lost"),
    ):
        await _read(hass, entry)
    assert reader.await_count == 2
    await _unload(hass, entry)


@pytest.mark.parametrize("unreachable", [False, True])
async def test_a_second_failure_keeps_the_first_read(
    hass: HomeAssistant, enable_bluetooth: None, unreachable: bool
) -> None:
    memory = Memory(13, 12)
    memory.drops = {2: 2}
    entry, sessions, _ = await _cuff(hass, memory)
    data = entry.runtime_data.device_data
    read = data.async_read_stored_records

    async def first_only(ble, users=None):
        if users is not None and unreachable:
            raise StoredRecordsNotConnected("gone to sleep")
        return await read(ble, users)

    with patch.object(data, "async_read_stored_records", first_only):
        response = await _read(hass, entry)
    assert response["users"] == {"1": 13, "2": 0}
    assert response["unread_users"] == {"2": "failed"}
    assert set(response["check"]) == {"1"}
    assert len(sessions) == (1 if unreachable else 2)
    assert not entry.runtime_data.session_lock.locked()
    await _unload(hass, entry)


async def test_a_refused_user_is_not_read_again(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 1)
    memory.slots[1].clear()
    entry, sessions, _ = await _cuff(hass, memory)
    response = await _read(hass, entry)
    assert response["unread_users"] == {"2": "refused"}
    assert len(sessions) == 1
    await _unload(hass, entry)


async def test_records_from_before_the_sync_are_sent_once(
    hass: HomeAssistant, enable_bluetooth: None, hass_storage: dict[str, Any]
) -> None:
    memory = Memory(7, 12)
    entry, _, events = await _cuff(hass, memory)
    await _sync(hass, entry, memory)  # the baseline
    assert events == []
    memory = Memory(9, 12)
    _connect(entry.runtime_data.device_data, memory)
    await _sync(hass, entry, memory)
    assert [e["sequence"] for e in events] == [8, 9]
    assert all("backfilled" not in e for e in events)
    events.clear()

    response = await _read(hass, entry)
    assert response["check"]["1"]["not_sent"] == list(range(1, 8))
    assert response["check"]["2"]["not_sent"] == list(range(1, 13))
    assert events == []

    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 19
    assert response["check"]["1"]["not_sent"] == []
    assert _numbers(events, 1) == list(range(1, 8))
    assert _numbers(events, 2) == list(range(1, 13))
    times = [e["measured_at"] for e in events]
    assert times == sorted(times)
    sent = events[0]
    assert sent["backfilled"] is True
    assert sent["device_id"] and sent["address"] == ADDRESS
    assert sent["device_time"] == "2026-09-01T09:00:00"
    assert sent["sys"] == 101 and "slot" not in sent
    saved = hass_storage[f"omron.history_{entry.entry_id}"]["data"]
    assert saved["last_seq"] == {"1": 9, "2": 12}
    assert saved["start"] == {"1": -1, "2": -1}

    # Nothing is left, for the action and for the next poll.
    events.clear()
    assert (await _read(hass, entry, send_missing=True))["sent"] == 0
    await _sync(hass, entry, memory)
    assert events == []
    await _unload(hass, entry)


async def test_the_start_survives_a_reload(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(7, 12)
    entry, _, _ = await _cuff(hass, memory)
    await _sync(hass, entry, memory)
    await _read(hass, entry, send_missing=True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.device_data.history_start == {1: -1, 2: -1}
    await _unload(hass, entry)


async def test_a_sync_from_an_older_version_repeats_nothing(
    hass: HomeAssistant, enable_bluetooth: None, hass_storage: dict[str, Any]
) -> None:
    memory = Memory(9, 3)
    entry = _entry(hass, MODEL, options={CONF_SYNC_STORED_RECORDS: True})
    key = f"omron.history_{entry.entry_id}"
    hass_storage[key] = {
        "version": 1,
        "key": key,
        "data": {"last_seq": {"1": 9, "2": 3}, "shown": {"1": 9, "2": 3}},
    }
    await _setup(hass, entry)
    events = _listen(hass)
    _connect(entry.runtime_data.device_data, memory)
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 0 and events == []
    assert response["check"]["1"]["not_sent"] is None

    # A poll in between does not make the start known.
    memory = Memory(10, 3)
    _connect(entry.runtime_data.device_data, memory)
    await _sync(hass, entry, memory)
    assert _numbers(events, 1) == [10]
    assert (await _read(hass, entry, send_missing=True))["sent"] == 0

    # Switching the option off and on starts over, with everything unsent.
    for sync in (False, True):
        hass.config_entries.async_update_entry(
            entry, options={CONF_SYNC_STORED_RECORDS: sync}
        )
        await hass.async_block_till_done()
    _connect(entry.runtime_data.device_data, memory)
    assert (await _read(hass, entry, send_missing=True))["sent"] == 13
    await _unload(hass, entry)


async def test_newer_readings_are_left_to_the_poll(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(5, 1)
    entry, _, events = await _cuff(hass, memory)
    await _sync(hass, entry, memory)
    memory = Memory(7, 1)
    _connect(entry.runtime_data.device_data, memory)
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 6
    assert _numbers(events, 1) == [1, 2, 3, 4, 5]
    events.clear()
    await _sync(hass, entry, memory)
    assert _numbers(events, 1) == [6, 7]
    await _unload(hass, entry)


async def test_sending_before_the_first_poll_loses_nothing(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 1)
    entry, _, events = await _cuff(hass, memory)
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 4
    events.clear()
    memory = Memory(4, 1)
    await _sync(hass, entry, memory)
    assert _numbers(events, 1) == [4]
    await _unload(hass, entry)


async def test_a_user_that_was_not_read_stays_unsent(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 2)
    entry, _, events = await _cuff(hass, memory)
    await _sync(hass, entry, memory)
    memory.drops = {2: 2}
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 3
    assert _numbers(events, 2) == []
    events.clear()
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 2
    assert _numbers(events, 1) == [] and _numbers(events, 2) == [1, 2]
    await _unload(hass, entry)


async def test_a_counter_that_moved_back_starts_over(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(50, 1)
    entry, _, events = await _cuff(hass, memory)
    await _sync(hass, entry, memory)
    await _read(hass, entry, send_missing=True)
    events.clear()
    memory = Memory(4, 1)  # cleared, then four new readings
    _connect(entry.runtime_data.device_data, memory)

    # Before a poll has noticed, they are listed but not sent.
    response = await _read(hass, entry, send_missing=True)
    assert response["sent"] == 0
    assert response["check"]["1"]["not_sent"] == [1, 2, 3, 4]
    assert entry.runtime_data.device_data.history_last_seq == {1: 50, 2: 1}

    await _sync(hass, entry, memory)
    assert events == []
    assert (await _read(hass, entry, send_missing=True))["sent"] == 4
    assert _numbers(events, 1) == [1, 2, 3, 4]
    assert (await _read(hass, entry, send_missing=True))["sent"] == 0
    await _unload(hass, entry)


async def test_an_unread_counter_is_told_from_nothing_missing(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 1)
    memory.index_error = MemoryReadRefused(0x0010, 0xE3)
    entry, _, events = await _cuff(hass, memory)
    response = await _read(hass, entry, send_missing=True)
    assert response["count"] == 4
    assert response["check"] == {"1": None, "2": None}
    assert response["sent"] == 0 and events == []
    memory.index_error = None
    assert (await _read(hass, entry, send_missing=True))["sent"] == 4
    await _unload(hass, entry)


async def test_an_unload_during_the_second_read_sends_nothing(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 2)
    memory.drops = {2: 1}
    entry, _, events = await _cuff(hass, memory)
    data = entry.runtime_data.device_data
    read = data.async_read_stored_records
    second = asyncio.Event()

    async def hang_on_second(ble, users=None):
        if users is None:
            return await read(ble)
        second.set()
        await asyncio.Event().wait()

    with patch.object(data, "async_read_stored_records", hang_on_second):
        call = hass.async_create_task(_read(hass, entry, send_missing=True))
        await second.wait()
        assert await hass.config_entries.async_unload(entry.entry_id)
        with pytest.raises(asyncio.CancelledError):
            await call
    assert events == []
    assert data.history_last_seq == {}


async def test_sending_needs_the_sync(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry, sessions, events = await _cuff(hass, Memory(3, 1), sync=False)
    with pytest.raises(ServiceValidationError, match="Configure"):
        await _read(hass, entry, send_missing=True)
    assert sessions == []
    response = await _read(hass, entry)
    assert "not_sent" not in response["check"]["1"]
    assert response["check"]["1"]["newest_sequence"] == 3
    assert events == []
    await _unload(hass, entry)


async def test_a_read_that_fails_sends_nothing(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(3, 1)
    memory.drops = {1: 2}
    entry, _, events = await _cuff(hass, memory)
    with pytest.raises(HomeAssistantError):
        await _read(hass, entry, send_missing=True)
    assert events == []
    assert entry.runtime_data.device_data.history_last_seq == {}
    await _unload(hass, entry)


def test_a_number_is_compared_across_the_counter_s_wrap() -> None:
    found = StoredRecords(
        [{"user": 1, "sequence": n} for n in (65530, 65535, 2)], {}, {1: 2}
    )
    data = MagicMock(history_start={1: 65533}, history_last_seq={1: 2})
    assert _numbers(history.unsent_records(data, found)[1], 1) == [65530]


async def test_wrap_before_poll_and_after_reload(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    memory = Memory(1, 1)
    memory.slots[0] = dict.fromkeys(range(RING), bytes(SIZE))
    for age in range(4):
        memory.slots[0][-age % RING] = _raw(
            (1 - age) & 0xFFFF, FIRST + dt.timedelta(hours=4 - age), 105
        )
    entry, _, events = await _cuff(hass, memory)
    data = entry.runtime_data.device_data
    data.history_last_seq = {1: 65535, 2: 1}
    data.history_start = {1: 65535, 2: 1}
    response = await _read(hass, entry)
    assert _numbers(response["records"], 1) == [65534, 65535, 0, 1]
    assert response["check"]["1"]["not_sent"] == [65534, 65535]
    assert response["check"]["1"]["out_of_order"] == []
    await _sync(hass, entry, memory)
    assert _numbers(events, 1) == [0, 1]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    data = entry.runtime_data.device_data
    _connect(data, memory)
    assert data.history_wrapped == {1}
    response = await _read(hass, entry, send_missing=True)
    assert _numbers(events, 1) == [0, 1, 65534, 65535]
    assert (await _read(hass, entry, send_missing=True))["sent"] == 0
    memory.counters[0] = 0
    assert all(n is None for n in _numbers((await _read(hass, entry))["records"], 1))
    await _sync(hass, entry, memory)
    assert not data.history_wrapped
    await _unload(hass, entry)


def test_gap_at_zero() -> None:
    found = StoredRecords(
        [
            {"user": 1, "sequence": n, "device_time": t}
            for n, t in [(65535, "a"), (1, "b")]
        ],
        {},
        {1: 1},
    )
    assert history.check_records(found)[1]["gaps"] == [0]


def test_old_baseline_does_not_replay_after_half_range() -> None:
    data = MagicMock(history_start={1: 1}, history_last_seq={1: 40000})
    found = StoredRecords([{"user": 1, "sequence": 40000}], {}, {1: 40000})
    assert history.unsent_records(data, found) == {1: []}
