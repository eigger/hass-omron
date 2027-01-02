"""The read_stored_records action returns the device's records and stores nothing (#329).

The check of what was read, the second read of a user whose region broke off and
``send_missing`` are covered in ``test_stored_records_check.py``.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from bleak.backends.device import BLEDevice
from blesession import NotificationTimeout, WriteTimeout
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.omron.const import DOMAIN
from custom_components.omron.const import (
    READ_STORED_RECORDS_BLOCK_SECONDS,
    READ_STORED_RECORDS_CONNECT_SECONDS,
    READ_STORED_RECORDS_MIN_SECONDS,
)
from custom_components.omron.omron_ble import OmronBluetoothDeviceData
from custom_components.omron.omron_ble.parser import (
    StoredRecords,
    StoredRecordsNotConnected,
    StoredRecordsSessionRefused,
)
from custom_components.omron.services import read_timeout_seconds
from custom_components.omron.omron_ble.driver import OmronDeviceDriver
from custom_components.omron.omron_ble.memory_protocol import MemoryReadRefused
from tests.components.omron.poll_fakes import FakeSession, ble_device, raising
from tests.components.omron.test_full_scan_user_filter import (
    RECORD,
    USER1_BASE,
    USER2_BASE,
    _config,
    _record,
)
from tests.components.omron.test_user_subentries import (
    ADDRESS,
    CUFF,
    SCALE,
    _entry,
    _setup,
    _subentry,
    _unload,
)

SERVICE_TARGET = "custom_components.omron.services.async_ble_device_from_address"
NOW = dt.datetime(2026, 9, 21, 12, 0, 0)


class _ScanSession(FakeSession):
    """A session whose memory serves two record regions."""

    def __init__(
        self,
        regions: dict[int, bytearray],
        refuse: set[int] = frozenset(),
        fail: set[int] = frozenset(),
    ):
        super().__init__()
        self.unlock = AsyncMock()
        self.connect = AsyncMock()
        self.regions = regions
        self.refuse = refuse
        self.fail = fail
        self.memory.read_memory_range = self._read
        self.memory.write_memory_block = AsyncMock()
        self.memory.write_memory_range = AsyncMock()

    async def _read(self, addr, size, block_size=0x10):
        if addr in self.refuse:
            raise MemoryReadRefused(addr, 0xE3)
        if addr in self.fail:
            raise ConnectionError("Failed to receive response after 4 retries")
        return self.regions[addr][:size]


def _region(*records: bytearray | None) -> bytearray:
    region = bytearray(b"\xff" * (100 * RECORD))
    for slot, raw in enumerate(records):
        if raw is not None:
            region[slot * RECORD : (slot + 1) * RECORD] = raw
    return region


def _parser(session: _ScanSession) -> OmronBluetoothDeviceData:
    data = OmronBluetoothDeviceData(device_model="HEM-7155T", get_tz=lambda: dt.UTC)
    config = _config()
    driver = OmronDeviceDriver(config)
    driver._now_func = lambda: NOW
    data._device_config = config
    data._driver = driver
    data._open_session = lambda ble, pairing_session=False: session
    return data


def _snapshot(data: OmronBluetoothDeviceData) -> tuple:
    return (
        data.history_last_seq,
        data.pending_history,
        list(data.history_updates),
        dict(data.history_shown),
        data.last_record,
        data.last_session_trace,
        data.pending_credential,
    )


async def test_two_cuff_users_sorted_and_implausible_dropped() -> None:
    garbage = _record(dt.datetime(2005, 1, 1), 120)  # before 2010: not a record
    session = _ScanSession(
        {
            USER1_BASE: _region(
                _record(dt.datetime(2026, 9, 20, 8, 0, 0), 130),
                garbage,
                _record(dt.datetime(2026, 9, 18, 8, 0, 0), 118),
            ),
            USER2_BASE: _region(_record(dt.datetime(2026, 9, 19, 7, 0, 0), 111)),
        }
    )
    data = _parser(session)
    before = _snapshot(data)

    records, unread, _ = await data.async_read_stored_records(ble_device())

    assert unread == {}
    assert [(r["user"], r["sys"]) for r in records] == [(1, 118), (2, 111), (1, 130)]
    assert [r["slot"] for r in records] == [2, 0, 0]
    first = records[0]
    assert first["measured_at"] == "2026-09-18T08:00:00+00:00"
    assert first["device_time"] == "2026-09-18T08:00:00"
    assert {"dia", "bpm", "irregular_pulse", "body_movement"} <= first.keys()
    assert "sequence" not in first
    assert _snapshot(data) == before


async def test_a_refused_user_region_does_not_fail_the_read() -> None:
    session = _ScanSession(
        {USER1_BASE: _region(_record(dt.datetime(2026, 9, 20, 8, 0, 0), 130))},
        refuse={USER2_BASE},
    )
    records, unread, _ = await _parser(session).async_read_stored_records(ble_device())
    assert [(r["user"], r["sys"]) for r in records] == [(1, 130)]
    assert unread == {2: "refused"}


async def test_a_user_whose_read_failed_is_told_from_an_empty_one() -> None:
    session = _ScanSession(
        {
            USER1_BASE: _region(_record(dt.datetime(2026, 9, 20, 8, 0, 0), 130)),
            USER2_BASE: _region(),
        },
        fail={USER2_BASE},
    )
    records, unread, _ = await _parser(session).async_read_stored_records(ble_device())
    assert [(r["user"], r["sys"]) for r in records] == [(1, 130)]
    assert unread == {2: "failed"}

    # The poll's own scan reports nothing and behaves as before.
    session = _ScanSession(
        {USER1_BASE: _region(), USER2_BASE: _region()}, fail={USER2_BASE}
    )
    data = _parser(session)
    assert await data._driver.get_all_records(session) == [[], []]


async def test_a_failed_connect_is_told_from_a_failed_read() -> None:
    session = _ScanSession({})
    session.connect.side_effect = ConnectionError("no connection")
    with pytest.raises(StoredRecordsNotConnected):
        await _parser(session).async_read_stored_records(ble_device())

    session = _ScanSession({})
    session.has_service = False
    with pytest.raises(StoredRecordsSessionRefused):
        await _parser(session).async_read_stored_records(ble_device())

    session = _ScanSession({})
    session.unlock_steps = [raising(ConnectionError("pairing key mismatch"))]
    with pytest.raises(StoredRecordsSessionRefused, match="pairing key mismatch"):
        await _parser(session).async_read_stored_records(ble_device())
    assert session.unlock_calls == 3

    session = _ScanSession({}, fail={USER1_BASE, USER2_BASE})
    with pytest.raises(ConnectionError) as raised:
        await _parser(session).async_read_stored_records(ble_device())
    assert not isinstance(
        raised.value, (StoredRecordsNotConnected, StoredRecordsSessionRefused)
    )


async def test_the_read_writes_nothing_and_syncs_no_time() -> None:
    session = _ScanSession(
        {
            USER1_BASE: _region(_record(dt.datetime(2026, 9, 20, 8, 0, 0), 130)),
            USER2_BASE: _region(),
        }
    )
    data = _parser(session)
    data._driver.write_user_profile = AsyncMock()
    data._driver.complete_measurement_readout = AsyncMock()
    with (
        patch("custom_components.omron.omron_ble.parser.async_sync_eeprom_time") as a,
        patch("custom_components.omron.omron_ble.parser.async_sync_device_time") as b,
    ):
        await data.async_read_stored_records(ble_device())
    for spy in (
        a,
        b,
        data._driver.write_user_profile,
        data._driver.complete_measurement_readout,
        session.memory.write_memory_block,
        session.memory.write_memory_range,
    ):
        assert not spy.called
    assert session.closed


def test_the_deadline_grows_with_the_memory_size() -> None:
    small = read_timeout_seconds(10)
    assert small == READ_STORED_RECORDS_MIN_SECONDS
    # 1000 slots of 24 bytes in 44-byte blocks, as the HEM-9700T has.
    big = read_timeout_seconds(546)
    assert (
        big
        == READ_STORED_RECORDS_CONNECT_SECONDS + 546 * READ_STORED_RECORDS_BLOCK_SECONDS
    )
    assert big > 1000
    assert OmronBluetoothDeviceData(
        device_model="HEM-9700T"
    ).stored_record_block_reads == -(-1000 * 24 // 44)


async def test_a_model_without_a_record_region_is_not_supported() -> None:
    data = OmronBluetoothDeviceData(device_model="HEM-7155T")
    data._device_config = SimpleNamespace(
        user_start_addresses=[], per_user_records_count=[], model="X"
    )
    assert not data.can_read_stored_records
    with pytest.raises(NotImplementedError):
        await data.async_read_stored_records(ble_device())


def _device_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, ADDRESS)},
    )
    return device.id


def _two_users() -> list[dict]:
    return [
        {
            "user": 1,
            "measured_at": "2026-09-18T08:00:00+00:00",
            "device_time": "2026-09-18T08:00:00",
            "sys": 118,
            "dia": 80,
            "bpm": 70,
            "slot": 2,
        },
        {
            "user": 2,
            "measured_at": "2026-09-19T07:00:00+00:00",
            "device_time": "2026-09-19T07:00:00",
            "sys": 111,
            "dia": 80,
            "bpm": 70,
            "slot": 0,
        },
    ]


async def _call(hass: HomeAssistant, entry: MockConfigEntry):
    return await hass.services.async_call(
        DOMAIN,
        "read_stored_records",
        {"device_id": _device_id(hass, entry)},
        blocking=True,
        return_response=True,
    )


async def test_response_has_counts_per_cuff_user_and_changes_nothing(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    events: list = []
    hass.bus.async_listen("omron_measurement", events.append)
    data_before = runtime.poll_coordinator.data
    saved: list = []
    reader = AsyncMock(return_value=StoredRecords(_two_users(), {}, {}))
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(runtime.device_data, "async_read_stored_records", reader),
        patch("homeassistant.helpers.storage.Store.async_save", saved.append),
    ):
        first = await _call(hass, entry)
        second = await _call(hass, entry)
    await hass.async_block_till_done()

    assert first == second
    assert first["count"] == 2
    assert first["users"] == {"1": 1, "2": 1}
    assert first["unread_users"] == {}
    assert [r["user"] for r in first["records"]] == [1, 2]
    assert "assigned_user" not in first["records"][0]
    assert events == []
    assert saved == []
    assert runtime.poll_coordinator.data is data_before
    assert runtime.device_data.history_last_seq is None
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_device_out_of_range_is_reported(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    reader = AsyncMock()
    with (
        patch(SERVICE_TARGET, return_value=None),
        patch.object(
            entry.runtime_data.device_data, "async_read_stored_records", reader
        ),
    ):
        with pytest.raises(HomeAssistantError, match="Bluetooth"):
            await _call(hass, entry)
    reader.assert_not_awaited()
    await _unload(hass, entry)


async def test_a_busy_session_lock_is_not_overlapped(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    reader = AsyncMock(return_value=([], {}))
    await runtime.session_lock.acquire()
    try:
        with (
            patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
            patch.object(runtime.device_data, "async_read_stored_records", reader),
        ):
            with pytest.raises(HomeAssistantError, match="already in progress"):
                await _call(hass, entry)
    finally:
        runtime.session_lock.release()
    reader.assert_not_awaited()
    await _unload(hass, entry)


async def test_the_read_holds_the_session_lock(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    held: list[bool] = []

    async def reader(ble_device):
        held.append(runtime.session_lock.locked())
        return StoredRecords([], {}, {})

    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(runtime.device_data, "async_read_stored_records", reader),
    ):
        response = await _call(hass, entry)
    assert held == [True]
    assert response["count"] == 0
    assert response["users"] == {"1": 0, "2": 0}
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_failed_read_is_reported_and_releases_the_lock(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(side_effect=ConnectionError("link lost")),
        ),
    ):
        with pytest.raises(HomeAssistantError, match="link lost"):
            await _call(hass, entry)
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_read_that_never_ends_times_out(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data

    async def hang(ble_device):
        await asyncio.Event().wait()

    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch(
            "custom_components.omron.services.read_timeout_seconds", return_value=0.05
        ),
        patch.object(runtime.device_data, "async_read_stored_records", hang),
    ):
        with pytest.raises(HomeAssistantError, match="did not finish"):
            await _call(hass, entry)
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_model_without_records_is_refused_before_connecting(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})) as lookup,
        patch.object(
            type(runtime.device_data),
            "can_read_stored_records",
            new=property(lambda self: False),
        ),
    ):
        with pytest.raises(ServiceValidationError, match="readable record memory"):
            await _call(hass, entry)
    lookup.assert_not_called()
    await _unload(hass, entry)


async def test_an_unknown_device_is_rejected(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "read_stored_records",
            {"device_id": "nope"},
            blocking=True,
            return_response=True,
        )
    await _unload(hass, entry)


async def test_assigned_user_is_computed_without_learning(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(
        hass,
        SCALE,
        users=[
            _subentry("u1", "Ann", expected_weight=60.0),
            _subentry("u2", "Bob", expected_weight=90.0),
        ],
    )
    await _setup(hass, entry)
    runtime = entry.runtime_data
    users = runtime.users
    state_before = users.as_dict()
    saved: list = []
    records = [
        {
            "user": 1,
            "measured_at": "2026-09-18T08:00:00+00:00",
            "device_time": "2026-09-18T08:00:00",
            "weight": 60.4,
            "slot": 0,
        },
        {
            "user": 1,
            "measured_at": "2026-09-19T08:00:00+00:00",
            "device_time": "2026-09-19T08:00:00",
            "weight": 90.2,
            "slot": 1,
        },
        {
            "user": 1,
            "measured_at": "2026-09-20T08:00:00+00:00",
            "device_time": "2026-09-20T08:00:00",
            "weight": 140.0,
            "slot": 2,
        },
    ]
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "scale", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(return_value=StoredRecords(records, {}, {})),
        ),
        patch("homeassistant.helpers.storage.Store.async_save", saved.append),
    ):
        response = await _call(hass, entry)

    assert [r["assigned_user"] for r in response["records"]] == ["Ann", "Bob", None]
    assert users.as_dict() == state_before
    assert users.recent == {}
    assert saved == []
    await _unload(hass, entry)


async def test_assigned_user_by_rules_on_a_cuff(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(
        hass,
        CUFF,
        users=[
            _subentry("u1", "Ann", sys_min=100, sys_max=125),
            _subentry("u2", "Bob", sys_min=126, sys_max=180),
        ],
    )
    await _setup(hass, entry)
    runtime = entry.runtime_data
    records = [
        {
            "user": 1,
            "measured_at": "2026-09-18T08:00:00+00:00",
            "device_time": "2026-09-18T08:00:00",
            "sys": 118,
            "dia": 80,
            "bpm": 70,
            "slot": 0,
        },
        {
            "user": 1,
            "measured_at": "2026-09-19T08:00:00+00:00",
            "device_time": "2026-09-19T08:00:00",
            "sys": 150,
            "dia": 90,
            "bpm": 70,
            "slot": 1,
        },
    ]
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(return_value=StoredRecords(records, {}, {})),
        ),
    ):
        response = await _call(hass, entry)
    assert [r["assigned_user"] for r in response["records"]] == ["Ann", "Bob"]
    assert response["users"] == {"1": 2}
    await _unload(hass, entry)


async def test_a_failed_connect_is_reported(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(side_effect=StoredRecordsNotConnected("no connection")),
        ),
    ):
        with pytest.raises(HomeAssistantError, match="Could not connect"):
            await _call(hass, entry)
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_parked_pairing_session_blocks_the_read(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    reader = AsyncMock(return_value=([], {}))
    hass.data[DOMAIN].setdefault("_setup_sessions", {})[ADDRESS] = object()
    try:
        with (
            patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
            patch.object(runtime.device_data, "async_read_stored_records", reader),
        ):
            with pytest.raises(HomeAssistantError, match="already in progress"):
                await _call(hass, entry)
    finally:
        hass.data[DOMAIN]["_setup_sessions"].pop(ADDRESS)
    reader.assert_not_awaited()
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_the_action_end_to_end_with_a_fake_session(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    session = _ScanSession(
        {
            USER1_BASE: _region(
                _record(dt.datetime(2026, 9, 20, 8, 0, 0), 130),
                _record(dt.datetime(2005, 1, 1), 120),
            ),
            USER2_BASE: _region(),
        },
        fail={USER2_BASE},
    )
    parser = _parser(session)
    runtime.device_data._device_config = parser._device_config
    runtime.device_data._driver = parser._driver
    runtime.device_data._open_session = parser._open_session
    with patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})):
        response = await _call(hass, entry)

    assert response["count"] == 1
    assert response["users"] == {"1": 1, "2": 0}
    assert response["unread_users"] == {"2": "failed"}
    record = response["records"][0]
    assert (record["user"], record["sys"], record["slot"]) == (1, 130, 0)
    assert record["measured_at"].startswith("2026-09-20T08:00:00")
    assert session.closed
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_refused_session_is_not_reported_as_a_connect_failure(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(side_effect=StoredRecordsSessionRefused("pairing key mismatch")),
        ),
    ):
        with pytest.raises(HomeAssistantError, match="refused the session") as err:
            await _call(hass, entry)
    assert "pairing key mismatch" in str(err.value)
    assert "Could not connect" not in str(err.value)
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_write_timeout_is_a_failed_read_not_the_deadline(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    entry = _entry(hass, "HEM-7155T")
    await _setup(hass, entry)
    runtime = entry.runtime_data
    assert issubclass(WriteTimeout, TimeoutError)
    with (
        patch(SERVICE_TARGET, return_value=BLEDevice(ADDRESS, "cuff", {})),
        patch.object(
            runtime.device_data,
            "async_read_stored_records",
            AsyncMock(side_effect=WriteTimeout(10.0, step="command")),
        ),
    ):
        with pytest.raises(HomeAssistantError, match="command") as err:
            await _call(hass, entry)
    assert "did not finish" not in str(err.value)
    assert not runtime.session_lock.locked()
    await _unload(hass, entry)


async def test_a_notification_timeout_while_opening_the_session_is_refused() -> None:
    session = _ScanSession({})
    session.unlock_steps = [
        raising(NotificationTimeout(5.0, step="unlock", message="no unlock reply"))
    ]
    with pytest.raises(StoredRecordsSessionRefused, match="no unlock reply"):
        await _parser(session).async_read_stored_records(ble_device())

    session = _ScanSession({})
    session.connect.side_effect = NotificationTimeout(
        5.0, step="connect", message="connect stalled"
    )
    with pytest.raises(StoredRecordsNotConnected):
        await _parser(session).async_read_stored_records(ble_device())
