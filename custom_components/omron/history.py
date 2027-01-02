"""Stored-record sync: every measurement the cuff took between two polls (#234).

The cuff keeps its measurements in EEPROM, but a poll only surfaces the newest.
The parser reads the ones in between; this module hands each to Home Assistant
as an ``omron_measurement`` event and remembers how far it got, so the next
poll starts after it. What the cuff held before the sync began is never sent by
a poll; a full read of the memory can check it and send it on request (#329).
"""

from __future__ import annotations

import asyncio
import logging
from itertools import chain, pairwise
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.storage import Store
from sensor_state_data import SensorUpdate

from .const import DOMAIN
from .omron_ble.parser import StoredRecords, stored_record_order

if TYPE_CHECKING:
    from .types import OmronConfigEntry

_LOGGER = logging.getLogger(__name__)

EVENT_MEASUREMENT = "omron_measurement"
STORE_VERSION = 1
# Outside the 16-bit range. A missing key means an unknown legacy baseline.
BACKFILL_DONE = -1


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    # Not entry.data: updating it fires the update listener, which reloads
    # the integration in the middle of the poll that wrote it.
    return Store(hass, STORE_VERSION, f"{DOMAIN}.history_{entry_id}")


def _int_map(raw: Any) -> dict[int, int]:
    """``{"1": 5}`` from the Store back to ``{1: 5}``, dropping anything odd."""
    result: dict[int, int] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            try:
                result[int(key)] = int(value)
            except (TypeError, ValueError):
                continue
    return result


async def async_load_history_state(
    hass: HomeAssistant, entry_id: str
) -> tuple[dict[int, int], dict[int, int], dict[int, int], set[int]]:
    """Per user (1-based): the last cuff sequence handled, the newest one shown,
    the backfill boundary and users with an observed counter wrap.

    All are empty before the first sync. A position saved before the start was
    kept has none: where that sync began is not known.
    """
    stored = await _store(hass, entry_id).async_load()
    if not isinstance(stored, dict):
        return {}, {}, {}, set()
    return (
        _int_map(stored.get("last_seq")),
        _int_map(stored.get("shown")),
        _int_map(stored.get("start")),
        set(_int_map(stored.get("wrapped"))),
    )


async def _async_save_position(
    hass: HomeAssistant,
    entry: OmronConfigEntry,
    last_seq: dict[int, int],
    shown: dict[int, int],
    start: dict[int, int],
    wrapped: set[int],
) -> None:
    """Remember the sync position, rewriting the file only when it changed."""
    device_data = entry.runtime_data.device_data
    if (
        last_seq != device_data.history_last_seq
        or shown != device_data.history_shown
        or start != device_data.history_start
        or wrapped != device_data.history_wrapped
    ):
        await _store(hass, entry.entry_id).async_save(
            {
                "last_seq": {str(user): seq for user, seq in last_seq.items()},
                "shown": {str(user): seq for user, seq in shown.items()},
                "start": {str(user): seq for user, seq in start.items()},
                "wrapped": {str(user): True for user in wrapped},
            }
        )
    device_data.history_last_seq = last_seq
    device_data.history_shown = shown
    device_data.history_start = start
    device_data.history_wrapped = wrapped


async def async_setup_history(
    hass: HomeAssistant,
    entry_id: str,
    device_data,
    *,
    supported: bool,
    enabled: bool,
) -> None:
    """Switch the parser's stored-record sync on or off for this entry.

    Off leaves the parser untouched, so a poll does exactly what it did before
    the feature existed. The saved position is dropped, so turning it on later
    starts from the cuff's counter instead of replaying what piled up.
    """
    if not supported:
        return
    if enabled:
        (
            device_data.history_last_seq,
            device_data.history_shown,
            device_data.history_start,
            device_data.history_wrapped,
        ) = await async_load_history_state(hass, entry_id)
    else:
        await async_remove_history(hass, entry_id)


async def async_remove_history(hass: HomeAssistant, entry_id: str) -> None:
    """Forget the sync position of a removed entry."""
    await _store(hass, entry_id).async_remove()


async def async_push_history_updates(
    poll_coordinator, updates: list[SensorUpdate], merge
) -> None:
    """Give each older record its own state change, oldest first.

    Yielding after each one lets the state machine (and the recorder) see them
    as separate changes before the poll's own, newest result lands.
    """
    for update in updates:
        previous = poll_coordinator.data
        poll_coordinator.async_set_updated_data(
            merge(previous, update) if previous is not None else update
        )
        await asyncio.sleep(0)


def async_entry_device(hass: HomeAssistant, entry: OmronConfigEntry):
    """The entry's own (main) device, or None before it is registered."""
    registry = dr.async_get(hass)
    connection = (CONNECTION_BLUETOOTH, entry.runtime_data.address)
    if hasattr(registry, "async_get_device_by_connection"):
        return registry.async_get_device_by_connection(connection, entry.entry_id)
    # Home Assistant added the entry-scoped lookup after our minimum
    # supported version (2025.12.0).
    return registry.async_get_device(connections={connection})


def _fire_measurements(
    hass: HomeAssistant, entry: OmronConfigEntry, events: list[dict[str, Any]]
) -> None:
    """Fire one ``omron_measurement`` event per record."""
    device = async_entry_device(hass, entry)
    for event in events:
        hass.bus.async_fire(
            EVENT_MEASUREMENT,
            {
                "device_id": device.id if device else None,
                "address": entry.runtime_data.address,
                **event,
            },
        )


async def async_publish_history(hass: HomeAssistant, entry: OmronConfigEntry) -> None:
    """Fire one event per synced record, then remember the new position."""
    device_data = entry.runtime_data.device_data
    pending = device_data.pending_history
    if pending is None:
        return
    device_data.pending_history = None
    _fire_measurements(hass, entry, pending["events"])
    # After the events, so a crash in between replays them (at least once)
    # instead of dropping them.
    known = device_data.history_last_seq or {}
    last_seq = {**known, **pending["next_seq"]}
    shown = {**device_data.history_shown, **pending.get("shown", {})}
    start = dict(device_data.history_start)
    wrapped = set(device_data.history_wrapped)
    for user, seq in pending["next_seq"].items():
        # A baseline, or a counter that moved back: the sync begins here.
        if user not in known or pending.get("rebased", {}).get(user):
            start[user] = seq
            wrapped.discard(user)
            continue
        if seq < known[user]:
            wrapped.add(user)
        # Expire the boundary permanently before the counter can lap it.
        boundary = start.get(user, BACKFILL_DONE)
        if boundary != BACKFILL_DONE:
            elapsed = (seq - boundary) & 0xFFFF
            if elapsed >= device_data.record_capacity(user):
                start[user] = BACKFILL_DONE
    await _async_save_position(hass, entry, last_seq, shown, start, wrapped)
    if pending["events"]:
        _LOGGER.debug(
            "Published %d stored measurement(s) for %s",
            len(pending["events"]),
            entry.entry_id,
        )


def _at_or_before(sequence: int, other: int) -> bool:
    """Compare two 16-bit record numbers across the counter's wrap."""
    return ((other - sequence) & 0xFFFF) < 0x8000


def _moved_back(device_data, user: int, newest: int) -> bool:
    """Whether the cuff's memory was cleared since the last poll."""
    last = (device_data.history_last_seq or {}).get(user)
    return last is not None and not _at_or_before(last, newest)


def unsent_records(
    device_data, found: StoredRecords
) -> dict[int, list[dict[str, Any]] | None]:
    """Per user, the records from before the sync began, oldest first.

    Those newer than the sync position are not among them: the next poll sends
    them, together with the sensors and the registered users. None when it is
    not known where the sync began, so that nothing is sent twice.
    """
    result: dict[int, list[dict[str, Any]] | None] = {}
    for user, newest in found.counters.items():
        start = device_data.history_start.get(user)
        if user not in (device_data.history_last_seq or {}) or _moved_back(
            device_data, user, newest
        ):
            start = newest
        if start == BACKFILL_DONE:
            result[user] = []
            continue
        result[user] = (
            None
            if start is None
            else [
                record
                for record in found.records
                if record["user"] == user
                and record["sequence"] is not None
                and ((newest - record["sequence"]) & 0xFFFF)
                >= ((newest - start) & 0xFFFF)
            ]
        )
    return result


async def async_send_unsent_records(
    hass: HomeAssistant, entry: OmronConfigEntry, found: StoredRecords
) -> int:
    """Fire the events no poll will send and remember that they were sent."""
    device_data = entry.runtime_data.device_data
    # A counter that moved back is the next poll's to sort out: it also resets
    # what the sensors and the registered users remember.
    unsent = {
        user: records
        for user, records in unsent_records(device_data, found).items()
        if records is not None
        and not _moved_back(device_data, user, found.counters[user])
    }
    to_send = sorted(chain.from_iterable(unsent.values()), key=stored_record_order)
    _fire_measurements(
        hass,
        entry,
        [
            {
                **{k: v for k, v in record.items() if k != "slot"},
                "backfilled": True,
            }
            for record in to_send
        ],
    )
    # A user no poll has read yet starts at this read, or the first poll would
    # take a later reading as its baseline and never send it.
    last_seq = dict(device_data.history_last_seq or {})
    start = dict(device_data.history_start)
    for user, records in unsent.items():
        last_seq.setdefault(user, found.counters[user])
        start.setdefault(user, found.counters[user])
        if records:
            start[user] = BACKFILL_DONE
    await _async_save_position(
        hass,
        entry,
        last_seq,
        dict(device_data.history_shown),
        start,
        device_data.history_wrapped,
    )
    return len(to_send)


def check_records(found: StoredRecords) -> dict[int, dict[str, Any]]:
    """Compare each user's records with the cuff's own counter.

    Lists sequence numbers: ``gaps`` were counted but not read, ``duplicates``
    repeat an earlier reading, ``out_of_order`` carry an earlier time than the
    record before them (the clock was changed).
    """
    result: dict[int, dict[str, Any]] = {}
    for user, newest in sorted(found.counters.items()):
        records = {
            r["sequence"]: r
            for r in found.records
            if r["user"] == user and r["sequence"] is not None
        }

        # Walk the ring in measurement order, including 65535 -> 0.
        oldest_age = max(((newest - n) & 0xFFFF for n in records), default=-1)
        numbers = []
        gaps = []
        for offset in range(oldest_age, -1, -1):
            number = (newest - offset) & 0xFFFF
            if number in records:
                numbers.append(number)
            else:
                gaps.append(number)
        seen: set[tuple[Any, ...]] = set()
        duplicates: list[int] = []
        for number in numbers:
            record = records[number]
            reading = tuple(
                record.get(key)
                for key in ("device_time", "sys", "dia", "bpm", "weight")
            )
            if reading in seen:
                duplicates.append(number)
            seen.add(reading)
        result[user] = {
            "newest_sequence": newest,
            # From the oldest record read: a cleared memory is not a gap.
            "gaps": gaps,
            "duplicates": duplicates,
            "out_of_order": [
                later
                for earlier, later in pairwise(numbers)
                if records[later]["device_time"] < records[earlier]["device_time"]
            ],
        }
    return result
