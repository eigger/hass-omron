"""Services of the Omron integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import (
    DOMAIN,
    READ_STORED_RECORDS_BLOCK_SECONDS,
    READ_STORED_RECORDS_CONNECT_SECONDS,
    READ_STORED_RECORDS_MIN_SECONDS,
)
from .history import async_send_unsent_records, check_records, unsent_records
from .omron_ble.parser import (
    StoredRecords,
    StoredRecordsNotConnected,
    StoredRecordsSessionRefused,
    stored_record_order,
)
from .users import assigned_user_name, supports_users

_LOGGER = logging.getLogger(__name__)

SERVICE_READ_STORED_RECORDS = "read_stored_records"
ATTR_DEVICE_ID = "device_id"
ATTR_SEND_MISSING = "send_missing"

READ_STORED_RECORDS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional(ATTR_SEND_MISSING, default=False): cv.boolean,
    }
)


def read_timeout_seconds(block_reads: int) -> float:
    """Deadline for a full scan of ``block_reads`` memory block reads."""
    return max(
        READ_STORED_RECORDS_MIN_SECONDS,
        READ_STORED_RECORDS_CONNECT_SECONDS
        + READ_STORED_RECORDS_BLOCK_SECONDS * block_reads,
    )


def _loaded_entry(hass: HomeAssistant, device_id: str):
    """The loaded Omron config entry of a device, or a translated error."""
    device = dr.async_get(hass).async_get(device_id)
    if device is not None:
        for entry_id in device.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain != DOMAIN:
                continue
            if entry.state is not ConfigEntryState.LOADED:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="entry_not_loaded"
                )
            return entry
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="device_not_found"
    )


async def _async_read_users(device_data, ble_device) -> StoredRecords:
    """Read every user, once more if the link went away before any was read."""
    try:
        return await device_data.async_read_stored_records(ble_device)
    except (StoredRecordsNotConnected, StoredRecordsSessionRefused):
        raise
    except Exception as err:
        _LOGGER.debug("Nothing read, trying once more: %s", err)
        try:
            return await device_data.async_read_stored_records(ble_device)
        except (StoredRecordsNotConnected, StoredRecordsSessionRefused):
            # The dropped link is the cause, not a pairing that was lost.
            raise err from None


async def _async_reread_failed_users(
    hass: HomeAssistant, runtime, found: StoredRecords, timeout: float
) -> StoredRecords:
    """Read the users whose region broke off once more, over a new link.

    A cuff can drop the link in one user's region. Whatever happens here, the
    users already read are kept.
    """
    failed = {user for user, why in found.unread.items() if why == "failed"}
    ble_device = async_ble_device_from_address(hass, runtime.address)
    if not failed or ble_device is None:
        return found
    try:
        async with asyncio.timeout(timeout):
            again = await runtime.device_data.async_read_stored_records(
                ble_device, failed
            )
    except Exception as err:
        _LOGGER.debug("Reading user(s) %s again failed: %s", sorted(failed), err)
        return found
    return StoredRecords(
        sorted(found.records + again.records, key=stored_record_order),
        {user: why for user, why in found.unread.items() if user not in failed}
        | again.unread,
        found.counters | again.counters,
    )


async def _async_read_stored_records(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Read every record slot of the device and return it (#329).

    Nothing is stored or sent unless ``send_missing`` asks for it.
    """
    # Imported here: the package imports this module.
    from . import _persist_transport_credential

    entry = _loaded_entry(hass, call.data[ATTR_DEVICE_ID])
    runtime = entry.runtime_data
    device_data = runtime.device_data
    if runtime.unloading:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="entry_not_loaded"
        )
    if not device_data.can_read_stored_records:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="records_not_supported",
            translation_placeholders={"model": runtime.model},
        )
    send_missing = call.data[ATTR_SEND_MISSING]
    # Without the sync nothing remembers what was sent before.
    if send_missing and device_data.history_last_seq is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="sync_is_off"
        )
    address = runtime.address
    ble_device = async_ble_device_from_address(hass, address)
    if ble_device is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_not_available",
            translation_placeholders={"address": address},
        )
    session_lock = runtime.session_lock
    # One cuff connection at a time, and a link parked by pairing is not ours
    # to take. Not waited for: the cuff sleeps again once that session ends.
    if session_lock.locked() or address in hass.data.get(DOMAIN, {}).get(
        "_setup_sessions", {}
    ):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="session_busy",
            translation_placeholders={"address": address},
        )

    timeout = read_timeout_seconds(device_data.stored_record_block_reads)
    # A service call is not cancelled with the entry; unload does that.
    task = asyncio.current_task()
    if task is not None:
        runtime.background_tasks.add(task)
    try:
        async with session_lock:
            try:
                async with asyncio.timeout(timeout) as deadline:
                    found = await _async_read_users(device_data, ble_device)
            except StoredRecordsNotConnected as err:
                _LOGGER.debug("Could not open a session for the read: %s", err)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="connect_failed",
                    translation_placeholders={"address": address},
                ) from err
            except StoredRecordsSessionRefused as err:
                _LOGGER.debug("The device refused the session: %s", err)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="session_refused",
                    translation_placeholders={"address": address, "error": str(err)},
                ) from err
            except TimeoutError as err:
                # A write or notification timeout is a TimeoutError too, and
                # one failed step, not the deadline running out.
                if not deadline.expired():
                    _LOGGER.debug("Reading stored records failed", exc_info=err)
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="read_failed",
                        translation_placeholders={
                            "error": str(err) or type(err).__name__
                        },
                    ) from err
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="read_timeout",
                    translation_placeholders={"seconds": f"{timeout:.0f}"},
                ) from err
            except Exception as err:
                _LOGGER.debug("Reading stored records failed", exc_info=err)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="read_failed",
                    translation_placeholders={"error": str(err) or type(err).__name__},
                ) from err
            _persist_transport_credential(hass, entry, device_data)
            found = await _async_reread_failed_users(hass, runtime, found, timeout)
            _persist_transport_credential(hass, entry, device_data)
            sent = 0
            if send_missing:
                async with runtime.history_lock:
                    if not runtime.unloading:
                        sent = await async_send_unsent_records(hass, entry, found)
    finally:
        if task is not None:
            runtime.background_tasks.discard(task)

    check = check_records(found)
    if device_data.history_last_seq is not None:
        for user, unsent in unsent_records(device_data, found).items():
            check[user]["not_sent"] = (
                None if unsent is None else [record["sequence"] for record in unsent]
            )
    records = found.records
    if supports_users(entry) and runtime.users is not None:
        for record in records:
            record["assigned_user"] = assigned_user_name(
                entry, record, is_scale=runtime.is_scale
            )
    per_user: dict[str, int] = {
        str(user): 0 for user in range(1, device_data.num_users + 1)
    }
    for record in records:
        per_user[str(record["user"])] += 1
    response: dict[str, Any] = {
        "model": runtime.model,
        "count": len(records),
        "users": per_user,
        "unread_users": {str(user): why for user, why in sorted(found.unread.items())},
        "check": {
            str(user): check.get(user)
            for user in range(1, device_data.num_users + 1)
            if device_data.numbers_stored_records and user not in found.unread
        },
        "records": records,
    }
    if send_missing:
        response["sent"] = sent
    return response


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions (once, not per entry)."""

    async def read_stored_records(call: ServiceCall) -> ServiceResponse:
        return await _async_read_stored_records(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_READ_STORED_RECORDS,
        read_stored_records,
        schema=READ_STORED_RECORDS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
