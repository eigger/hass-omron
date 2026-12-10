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
from .omron_ble.parser import StoredRecordsNotConnected, StoredRecordsSessionRefused
from .users import assigned_user_name, supports_users

_LOGGER = logging.getLogger(__name__)

SERVICE_READ_STORED_RECORDS = "read_stored_records"
ATTR_DEVICE_ID = "device_id"

READ_STORED_RECORDS_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string})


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


async def _async_read_stored_records(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Read every record slot of the device and return it; nothing is stored (#329)."""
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
                    records, unread = await device_data.async_read_stored_records(
                        ble_device
                    )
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
    finally:
        if task is not None:
            runtime.background_tasks.discard(task)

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
        "unread_users": {str(user): why for user, why in sorted(unread.items())},
        "records": records,
    }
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
