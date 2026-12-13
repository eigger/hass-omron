"""The OMRON memory protocol: notify channels, command/reply, and the memory session.

Owned by ``OmronDeviceSession``. It owns the reply state the notify callback
fills in and ``_write_command_and_wait_reply`` consumes, the RX-channel
subscriptions, and the memory session with its reads, writes and the pairing
registration written on the way out. The host session provides the link
(``_client``, ``_config``, ``address``), the secure session used to wrap
frames, and ``_require_connected`` / ``_ensure_services_cache`` /
``_debug_ble_link``. A failed open clears the host's ``_unlocked`` flag.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, AsyncIterator

from bleak.exc import BleakError
from blesession import (
    DISCONNECT_TIMEOUT_S,
    guarded_write,
    start_notify_with_recovery,
    stop_notify_best_effort,
)

from .clock import local_now
from .connection import (
    _NOTIFY_SUBSCRIBE_SETTLE_SEC,
    _bleak_refresh_services,
)
from .devices import UnlockMode
from .session_trace import traced
from .settings_mirror import SettingsMirrorLayout, clock_block, slot_checksum
from .util import _hex

if TYPE_CHECKING:
    from bleak import BleakClient

    from .devices import DeviceConfig, PairingRegistration
    from .secure_session import SecureSession
    from .session_trace import SessionTrace

_LOGGER = logging.getLogger(__name__)

# BLE memory-protocol pacing (extra margin for weak RF / busy stacks).
_MEMORY_PROTOCOL_REPLY_TIMEOUT_SEC: float = 5.0
_MEMORY_PROTOCOL_TX_MAX_RETRIES: int = 4
_MEMORY_PROTOCOL_RETRY_BACKOFF_SEC: float = 0.25

# The per-transfer slot that follows the index region in the settings mirror
# (#175 BP5465 capture; same shape in the #67 HEM-7155T-MW3 capture).
_REGISTRATION_SLOT_COUNT_OFFSET: int = 4  # u32 LE, steps once per transfer

# The device answers 0x8f00 for the session-close ack and for a rejected
# command alike, so it is accepted whatever was asked for.
END_OF_TRANSMISSION_PACKET_TYPE = bytes([0x8F, 0x00])


class MemoryReadRefused(ConnectionError):
    """The device answered an EEPROM read with a result code instead of data.

    Distinct from a transport failure: the link is fine and the device
    replied, it just will not serve this address. An unregistered user's
    record region does this on the HEM-7380T1.
    """

    def __init__(self, address: int, code: int, *, partial_data: bytes = b"") -> None:
        self.address = address
        self.code = code
        self.partial_data = partial_data
        super().__init__(
            f"Device refused the read at {address:#06x} with result code {code:#04x}"
        )


class MemoryProtocol:
    """Notify channels, command/reply exchange and memory session over a Bleak client."""

    def __init__(self, host: Any) -> None:
        self._host = host
        # Created once. reset() clears this event; it must never replace it,
        # or a wait that already captured the old event hangs forever.
        self._reply_ready = asyncio.Event()
        self.reset()

    def reset(self) -> None:
        """Drop reply and registration progress. The reply Event is cleared, not replaced."""
        self._notify_subscribed = False
        self._notify_subscribed_uuids: set[str] = set()
        self._last_reply_packet_type: bytes | None = None
        self._last_reply_memory_address: bytes | None = None
        self._last_reply_payload: bytes | None = None
        self._expected_reply_packet_type: bytes | None = None
        self._expected_reply_memory_address: bytes | None = None
        self._reply_ready.clear()
        self._channel_fragments: list[bytes | None] = [None] * 4
        self._notify_handle_to_channel: dict[int, int] = {}
        self._memory_session_active = False
        self._memory_session_start_attempted = False
        self._memory_session_failed = False
        # A pairing session commits its registration once per link. The two
        # writes are tracked apart: the head write steps the cuff's transfer
        # count and must never repeat, the clock write can be redone.
        self._pairing_registration_head_done = False
        self._pairing_registration_clock_done = False
        # Result code from the last 0x8100 reply. Non-zero means the device
        # answered the read with a refusal rather than data.
        self._last_reply_result_code = 0

    @property
    def _client(self) -> BleakClient | None:
        return self._host._client

    @property
    def _config(self) -> DeviceConfig:
        return self._host._config

    @property
    def _secure_session(self) -> SecureSession | None:
        return self._host._secure_session

    @property
    def _pairing_session(self) -> bool:
        return self._host._pairing_session

    @property
    def address(self) -> str:
        return self._host.address

    @property
    def trace(self) -> SessionTrace:
        return self._host.trace

    def _require_connected(self, context: str) -> None:
        self._host._require_connected(context)

    async def _ensure_services_cache(self) -> None:
        await self._host._ensure_services_cache()

    def _debug_ble_link(self, tag: str) -> None:
        self._host._debug_ble_link(tag)

    def _rebuild_notify_handle_index_map(self) -> None:
        """Build mapping from GATT characteristic handles to notify channel indices."""
        self._notify_handle_to_channel = {}
        for idx, uuid in enumerate(self._config.rx_channel_uuids):
            char = self._client.services.get_characteristic(uuid)
            if char is not None:
                self._notify_handle_to_channel[char.handle] = idx

    async def _subscribe_notify_channels(self) -> None:
        """Enable notifications on all RX channels."""
        if self._notify_subscribed:
            _LOGGER.debug(
                "RX notify subscribe skipped (already flagged) model=%s",
                self._config.model,
            )
            return
        self._debug_ble_link("before_rx_subscribe")
        await self._ensure_services_cache()
        self._rebuild_notify_handle_index_map()

        for uuid in self._config.rx_channel_uuids:
            if uuid in self._notify_subscribed_uuids:
                continue
            await start_notify_with_recovery(
                self._client,
                uuid,
                self._on_notify_channel_data,
            )
            self._notify_subscribed_uuids.add(uuid)
        await asyncio.sleep(_NOTIFY_SUBSCRIBE_SETTLE_SEC)
        self._notify_subscribed = all(
            uuid in self._notify_subscribed_uuids
            for uuid in self._config.rx_channel_uuids
        )
        self._debug_ble_link("after_rx_subscribe")

    async def _unsubscribe_notify_channels(self, *, force: bool = False) -> None:
        """Disable notifications on all RX channels.

        ``force`` overrides ``keep_notify_subscriptions`` for the paths that
        have to release a subscription to make progress — a failed session
        teardown and ``reset_session_state``. The normal session close does
        not, so profiles that ask leave the CCCD enabled the way the app does.
        """
        if self._config.keep_notify_subscriptions and not force:
            _LOGGER.debug(
                "RX notify left enabled for %s (profile keeps its subscriptions)",
                self._config.model,
            )
            return
        for uuid in self._config.rx_channel_uuids:
            await stop_notify_best_effort(self._client, uuid)
        getattr(self, "_notify_subscribed_uuids", set()).clear()
        self._notify_subscribed = False
        self._debug_ble_link("after_rx_unsubscribe")

    def _on_notify_channel_data(self, char: Any, rx_bytes: bytearray) -> None:
        """Callback for received BLE notifications. Reassembles multi-channel packets."""
        # Determine which channel this notification came from
        if self._config.is_single_channel:
            channel_index = 0
        elif isinstance(char, int):
            channel_index = self._notify_handle_to_channel.get(char, -1)
        else:
            # Try UUID-based mapping first, then handle-based
            char_uuid = getattr(char, "uuid", char if isinstance(char, str) else None)
            if char_uuid in self._config.rx_channel_uuids:
                channel_index = self._config.rx_channel_uuids.index(char_uuid)
            else:
                char_handle = getattr(char, "handle", -1)
                channel_index = self._notify_handle_to_channel.get(char_handle, -1)

        if channel_index < 0:
            _LOGGER.warning("Received data on unknown handle/uuid: %s", char)
            return

        if channel_index == 0:
            # Devices send notification channels sequentially (ch0, ch1, ...);
            # receiving ch0 signals the start of a new frame, so discard stale fragments.
            self._channel_fragments = [None] * 4
        self._channel_fragments[channel_index] = rx_bytes

        # Check if we can assemble a complete packet
        if not self._channel_fragments[0]:
            return

        if self._config.is_single_channel:
            frame_bytes = bytearray(self._channel_fragments[0])
            self._channel_fragments = [None] * 4
            # C0 is an encrypted envelope marker, not a 192-byte length.
            secure_envelope = (
                self._config.unlock_mode == UnlockMode.SECURE_SESSION
                and self._secure_session is not None
            )
            declared = frame_bytes[0] if frame_bytes and not secure_envelope else 0
            if declared and len(frame_bytes) < declared:
                _LOGGER.warning(
                    "Truncated BLE frame: declared %d bytes, received %d: %s",
                    declared,
                    len(frame_bytes),
                    _hex(frame_bytes),
                )
                return
            if declared:
                frame_bytes = frame_bytes[:declared]
        else:
            packet_size = self._channel_fragments[0][0]
            if packet_size == 0:
                _LOGGER.warning("Received zero-length BLE frame packet_size")
                self._channel_fragments = [None] * 4
                return
            if packet_size > 64:
                _LOGGER.warning(
                    "BLE frame packet_size %d exceeds 4-channel capacity (max 64 bytes)",
                    packet_size,
                )
                self._channel_fragments = [None] * 4
                return
            required_channels = range((packet_size + 15) // 16)
            # Check all required channels are received
            for ch in required_channels:
                if (
                    ch >= len(self._channel_fragments)
                    or self._channel_fragments[ch] is None
                ):
                    return
            # Combine channels
            frame_bytes = bytearray()
            for ch in required_channels:
                frame_bytes += self._channel_fragments[ch]
            frame_bytes = frame_bytes[:packet_size]
            self._channel_fragments = [None] * 4

        # Decrypt if secure-session encryption is active
        if (
            self._config.unlock_mode == UnlockMode.SECURE_SESSION
            and self._secure_session is not None
        ):
            try:
                frame_bytes = bytearray(
                    self._secure_session.decrypt(bytes(frame_bytes))
                )
            except Exception as exc:
                _LOGGER.error("Secure session decryption failed: %s", exc)
                return
            if not frame_bytes or frame_bytes[0] != len(frame_bytes):
                _LOGGER.error("Invalid decrypted memory-frame length")
                return

        # The inner memory protocol retains its XOR checksum under CCM.
        xor_crc = 0
        for byte in frame_bytes:
            xor_crc ^= byte
        if xor_crc:
            _LOGGER.error(
                "CRC error in rx data: crc=%d, buffer=%s", xor_crc, _hex(frame_bytes)
            )
            return

        # Check minimum valid frame length (len(1) + type(2) + addr(2) + datalen(1) + rescode(1) + crc(1) = 8)
        if len(frame_bytes) < 8:
            _LOGGER.warning(
                "Received malformed or undersized BLE frame (%d bytes): %s",
                len(frame_bytes),
                _hex(frame_bytes),
            )
            return

        # Extract packet fields
        packet_type = bytes(frame_bytes[1:3])
        memory_address = bytes(frame_bytes[3:5])
        expected_data_len = frame_bytes[5]

        # Match on type and address, never the declared length (#148): every
        # memory read answers 0x8100 and only the address tells them apart.
        # 0x8f00 always passes -- it is both the close ack and the rejection.
        if packet_type != END_OF_TRANSMISSION_PACKET_TYPE:
            if (
                self._expected_reply_packet_type is not None
                and packet_type != self._expected_reply_packet_type
            ):
                _LOGGER.debug(
                    "Ignoring unexpected or late reply packet type %s (expected %s)",
                    _hex(packet_type),
                    _hex(self._expected_reply_packet_type),
                )
                return
            if (
                self._expected_reply_memory_address is not None
                and memory_address != self._expected_reply_memory_address
            ):
                _LOGGER.debug(
                    "Ignoring a late reply meant for another address: got %s, "
                    "waiting for %s",
                    _hex(memory_address),
                    _hex(self._expected_reply_memory_address),
                )
                return

        self._last_reply_packet_type = packet_type
        self._last_reply_memory_address = memory_address
        if packet_type == b"\x81\x00":
            # Memory block read: payload length in byte 5, payload at bytes 6..6+data_len
            if expected_data_len and len(frame_bytes) == 8 and frame_bytes[6]:
                # A read the device will not serve comes back as the header
                # alone with a result code in byte 6 -- the same 8-byte shape
                # 0x8f00 and the control frames use, and the shape the length
                # check above already accepts as valid. Treated as truncated
                # it leaves the reply unset, and the caller then waits out its
                # whole retry budget for data that already came back as "no".
                # A zero code there is not a refusal: with no payload it is a
                # truncated frame and takes the retry path below.
                self._last_reply_result_code = frame_bytes[6]
                self._last_reply_payload = b""
                _LOGGER.debug(
                    "Device refused the read at %s with result code 0x%02X: %s",
                    _hex(memory_address),
                    frame_bytes[6],
                    _hex(frame_bytes),
                )
                self._reply_ready.set()
                return
            if len(frame_bytes) < expected_data_len + 8:
                _LOGGER.warning(
                    "Truncated BLE read frame received (expected %d bytes payload, available %d): %s",
                    expected_data_len,
                    max(0, len(frame_bytes) - 8),
                    _hex(frame_bytes),
                )
                return
            self._last_reply_result_code = 0
            self._last_reply_payload = bytes(frame_bytes[6 : 6 + expected_data_len])
        elif packet_type == b"\x8f\x00":
            # End-of-transmission packet: error code is in byte 6
            self._last_reply_payload = bytes(frame_bytes[6:7])
        else:
            # Control frame (0x8000 session open, 0x81c0 write response): the
            # result code is the byte before the checksum. The session-open
            # reply carries the 16-byte product index ahead of it.
            self._last_reply_payload = bytes(frame_bytes[-2:-1])

        self._reply_ready.set()

    def _check_reply_rejection(self, command: bytearray) -> None:
        """Raise ConnectionError if device rejected the command with 0x8f00."""
        if (
            self._expected_reply_packet_type is not None
            and self._last_reply_packet_type == b"\x8f\x00"
            and self._expected_reply_packet_type != b"\x8f\x00"
        ):
            code = self._last_reply_payload[0] if self._last_reply_payload else -1
            raise ConnectionError(
                f"Device rejected command {_hex(command[:3])} "
                f"(error frame 0x8f00, code 0x{code:02x})"
            )

    async def _write_command_and_wait_reply(
        self,
        command: bytearray,
        timeout: float = _MEMORY_PROTOCOL_REPLY_TIMEOUT_SEC,
    ) -> None:
        """Send a command and wait for response with retry logic."""
        # Derive expected reply packet type from plaintext command before optional encryption
        if len(command) >= 3:
            if command[1] == 0x0F:
                self._expected_reply_packet_type = b"\x8f\x00"
            else:
                self._expected_reply_packet_type = bytes(
                    [command[1] | 0x80, command[2]]
                )
        else:
            self._expected_reply_packet_type = None
        # The address a reply must echo back from the command asking for it.
        if len(command) >= 5:
            self._expected_reply_memory_address = bytes(command[3:5])
        else:
            self._expected_reply_memory_address = None

        plaintext = bytearray(command)
        max_retries = _MEMORY_PROTOCOL_TX_MAX_RETRIES
        try:
            for retry in range(max_retries):
                self._reply_ready.clear()

                if (
                    self._config.unlock_mode == UnlockMode.SECURE_SESSION
                    and self._secure_session is not None
                ):
                    # Encrypt per transmission: every CCM frame carries a
                    # counter the device will not accept twice, so a retry that
                    # replayed the first attempt's ciphertext would be refused
                    # and burn the whole retry budget without ever reaching the
                    # device's command handler.
                    try:
                        command = bytearray(
                            self._secure_session.encrypt(bytes(plaintext))
                        )
                    except Exception as exc:
                        _LOGGER.error(
                            "Secure session encryption failed for command: %s", exc
                        )
                        raise
                else:
                    command = plaintext

                # Split command across TX channels
                remaining_cmd = command
                channel_width = 16
                if self._config.is_single_channel:
                    channel_width = max(channel_width, len(command))

                num_tx_channels = (len(command) + channel_width - 1) // channel_width
                try:
                    for ch_idx in range(num_tx_channels):
                        tx_segment = remaining_cmd[:channel_width]
                        if self._config.is_single_channel:
                            await guarded_write(
                                self._client,
                                self._config.tx_channel_uuids[ch_idx],
                                tx_segment,
                                step="command",
                                response=False,
                            )
                        else:
                            # No explicit response type: bleak picks from the
                            # characteristic's properties, as before.
                            await guarded_write(
                                self._client,
                                self._config.tx_channel_uuids[ch_idx],
                                tx_segment,
                                step="command",
                                response=None,
                            )
                        remaining_cmd = remaining_cmd[channel_width:]
                except BleakError as exc:
                    msg = str(exc).lower()
                    # Refresh the GATT cache when either:
                    #   1. Bleak reports services were never discovered, or
                    #   2. The TX characteristic UUID is not in the local cache
                    #      (typical right after OS bonding completes — the peer
                    #      newly exposes encryption-required characteristics that
                    #      weren't visible in the pre-bond enumeration).
                    stale_cache = (
                        "service discovery has not been performed" in msg
                        or "was not found" in msg
                    )
                    if stale_cache:
                        _LOGGER.debug(
                            "GATT cache stale during write (retry %d/%d), refreshing: %s",
                            retry + 1,
                            max_retries,
                            exc,
                        )
                        try:
                            await asyncio.sleep(_MEMORY_PROTOCOL_REPLY_TIMEOUT_SEC)
                            await _bleak_refresh_services(self._client)
                        except Exception as refresh_exc:
                            _LOGGER.debug(
                                "Service refresh during write retry failed (continuing): %s",
                                refresh_exc,
                            )
                    else:
                        _LOGGER.warning(
                            "BLE error during write (retry %d/%d): %s",
                            retry + 1,
                            max_retries,
                            exc,
                        )
                    if retry + 1 >= max_retries:
                        raise
                    continue

                # Wait for response
                try:
                    self._debug_ble_link(
                        f"await_reply attempt={retry + 1} cmd_head={_hex(command[:8])}"
                    )
                    await asyncio.wait_for(self._reply_ready.wait(), timeout=timeout)
                    self._check_reply_rejection(command)
                    return  # Success
                except asyncio.TimeoutError:
                    if not self._config.is_single_channel:
                        recovered = await self._recover_missed_rx_fragments()
                        if recovered and self._reply_ready.is_set():
                            self._check_reply_rejection(command)
                            _LOGGER.debug(
                                "Recovered missed notification fragments via direct GATT read"
                            )
                            return  # Success
                    _LOGGER.warning("TX timeout, retry %d/%d", retry + 1, max_retries)
                    self._debug_ble_link(
                        f"reply_timeout attempt={retry + 1} cmd_head={_hex(command[:8])}"
                    )
                    try:
                        if not self._client.is_connected:
                            raise ConnectionError(
                                "BLE disconnected while waiting for a memory-protocol reply "
                                "(no assembled RX within timeout); retry when the link is stable"
                            )
                    except ConnectionError:
                        raise
                    except Exception:
                        pass
                    if retry + 1 < max_retries:
                        await asyncio.sleep(_MEMORY_PROTOCOL_RETRY_BACKOFF_SEC)

            raise ConnectionError(
                f"Failed to receive response after {max_retries} retries"
            )
        finally:
            self._expected_reply_packet_type = None
            self._expected_reply_memory_address = None

    async def _recover_missed_rx_fragments(self) -> bool:
        """Attempt to recover missing response fragments on 4-channel devices by direct GATT read."""
        if (
            self._config.is_single_channel
            or not self._client
            or not getattr(self._client, "is_connected", False)
        ):
            return False
        try:
            # Without channel 0 the command may not have arrived; resend instead.
            if self._channel_fragments[0] is None:
                return False

            if self._reply_ready.is_set():
                return True

            packet_size = self._channel_fragments[0][0]
            if 0 < packet_size <= 64:
                num_channels = (packet_size + 15) // 16
                for ch in range(
                    1, min(num_channels, len(self._config.rx_channel_uuids))
                ):
                    if self._channel_fragments[ch] is None:
                        uuid = self._config.rx_channel_uuids[ch]
                        data = await self._client.read_gatt_char(uuid)
                        if data:
                            self._on_notify_channel_data(uuid, bytearray(data))
                        if self._reply_ready.is_set():
                            return True
            return self._reply_ready.is_set()
        except Exception as exc:
            _LOGGER.debug("Missed RX notification recovery attempt failed: %s", exc)
            return False

    @property
    def memory_session_active(self) -> bool:
        """True while the EEPROM readout GATT session is open."""
        return self._memory_session_active

    @asynccontextmanager
    async def memory_session(self) -> AsyncIterator[None]:
        """Hold one EEPROM readout session (idempotent if already open)."""
        await self.open_memory_session()
        try:
            yield
        except BaseException:
            self._memory_session_failed = True
            raise
        finally:
            await self.close_memory_session(error=self._memory_session_failed)

    @traced("memory_open")
    async def open_memory_session(self) -> None:
        """Start a data readout session (no-op if already open)."""
        if self._memory_session_active:
            return

        try:
            self._require_connected("open_memory_session")
            self._debug_ble_link("open_memory_session_enter")
            await self._subscribe_notify_channels()
            # Universal init command (ubpm cmd_init): byte[5]=0x10 for all devices.
            start_cmd = bytearray.fromhex("0800000000100018")
            self._memory_session_start_attempted = True
            await self._write_command_and_wait_reply(start_cmd)
            if self._last_reply_packet_type != bytearray.fromhex("8000"):
                raise ConnectionError("Invalid response to data readout start")
            if self._last_reply_payload and self._last_reply_payload[0]:
                raise ConnectionError(
                    f"Device rejected memory session open (error code 0x{self._last_reply_payload[0]:02x})"
                )
            self._memory_session_active = True
            self._memory_session_failed = False
            self._debug_ble_link("open_memory_session_ok")
            _LOGGER.debug("Memory session opened for %s", self.address)
        except BaseException:
            self._memory_session_active = False
            self._host._unlocked = False
            self._debug_ble_link("open_memory_session_fail_cleanup")
            if (
                self._memory_session_start_attempted
                and self._config.staged_classic_notifications
            ):
                try:
                    stop_cmd = bytearray.fromhex("080f000000000007")
                    async with asyncio.timeout(DISCONNECT_TIMEOUT_S):
                        await self._write_command_and_wait_reply(stop_cmd)
                except Exception as stop_exc:
                    _LOGGER.debug(
                        "Failed to stop readout session during failure cleanup: %s",
                        stop_exc,
                    )
            self._memory_session_start_attempted = False
            self._memory_session_failed = False
            await self._unsubscribe_notify_channels(force=True)
            raise

    @traced("registration")
    async def commit_pairing_registration(self) -> bool:
        """Write the settings mirror the app writes at the end of a pairing.

        A WLD3.0 cuff on the token-key transport accepts the bond it just made
        and then refuses to resume it on the next connection -- HCI 0x06, PIN
        or Key Missing -- unless the pairing session also wrote its mirror:
        the index region with every unread counter reset, the user's profile
        slot with its transfer count stepped and checksum redone, and the
        clock record stamped with the current time. The official app does all
        of it before its 080f close; hardware-verified on a BP5465 over local
        BlueZ, through a power cycle (#175). Also enabled, unverified, on the
        WLD2.0 HEM-1026T2 family (#289). Which bytes are counters, where
        the slot sits and where the clock lives all come off the profile.

        Pairing sessions only, once per link, and after the records have been
        read: the unread counters are reset here. Returns whether it wrote.
        Never raises past a layout problem -- the close that follows matters
        more than this write, and a retained-bond session that ends without it
        is still a working session. The caller logs.
        """
        cfg = self._config
        registration = cfg.pairing_registration
        if (
            registration is None
            or not self._pairing_session
            or (
                self._pairing_registration_head_done
                and self._pairing_registration_clock_done
            )
        ):
            return False
        self._require_connected("commit_pairing_registration")
        if not self._memory_session_active:
            raise ConnectionError("Pairing registration needs an open memory session")
        layout = SettingsMirrorLayout(cfg)
        head_size = registration.slot_offset + registration.slot_size
        if layout.head_read_size < head_size:
            raise ConnectionError(
                f"Settings region of {cfg.model} is {layout.head_read_size} bytes; "
                f"the registration block needs {head_size}"
            )

        written: list[str] = []
        if not self._pairing_registration_head_done:
            await self._write_registration_head(layout, registration)
            written.append(f"settings mirror 0x{layout.head_write_address:04X}")
        if not self._pairing_registration_clock_done:
            await self._write_registration_clock(layout)
            written.append(f"clock 0x{layout.clock_write_address:04X}")
        _LOGGER.info(
            "%s: pairing registration written (%s)", cfg.model, ", ".join(written)
        )
        return True

    async def _write_registration_head(
        self, layout: SettingsMirrorLayout, registration: PairingRegistration
    ) -> None:
        """Index region with every unread counter reset, plus the stepped slot."""
        cfg = self._config
        slot = registration.slot_offset
        slot_size = registration.slot_size
        head_size = slot + slot_size
        head = await self.read_memory_range(
            layout.head_read_address, layout.head_read_size, cfg.transmission_block_size
        )
        if len(head) != layout.head_read_size:
            raise ConnectionError(
                f"Short settings read for registration: {len(head)} of "
                f"{layout.head_read_size}"
            )
        block = bytearray(head[:head_size])

        # Every stream's unread counter back to its idle marker: the records
        # have been read. Widths and bounds were validated when the profile
        # was built.
        for offset, width, idle in registration.unread_clears:
            block[offset : offset + width] = idle.to_bytes(width, "little")

        if block[slot : slot + 2] == b"\xff\xff":
            # Never written: the cuff treats a slot that starts 0xFFFF as empty
            # and skips its checksum. Stepping it would only make it look
            # populated without being one, so it goes back as it came.
            _LOGGER.warning(
                "%s: the user profile slot at +0x%02X is empty; the index is "
                "reset but the slot is left untouched, and the cuff may not "
                "resume this bond",
                cfg.model,
                slot,
            )
        else:
            count_at = slot + _REGISTRATION_SLOT_COUNT_OFFSET
            count = int.from_bytes(block[count_at : count_at + 4], "little")
            block[count_at : count_at + 4] = ((count + 1) & 0xFFFFFFFF).to_bytes(
                4, "little"
            )
            block[slot + slot_size - 2] = slot_checksum(
                block[slot : slot + slot_size], slot_size
            )
        await self.write_memory_range(
            layout.head_write_address, block, block_size=len(block)
        )
        # Armed as soon as the write is out: this is the half that steps the
        # cuff's transfer count and must not run twice on this link.
        self._pairing_registration_head_done = True

    async def _write_registration_clock(self, layout: SettingsMirrorLayout) -> None:
        """The clock record stamped with the current time, flag bit set.

        Tracked apart from the head so a failure here is retried on its own:
        a pairing session skips the measurement-completion mirror, so nothing
        else on this link sets that flag bit -- the EEPROM time sync keeps the
        record's leading bytes as read and only runs on drift.
        """
        cfg = self._config
        tail = await self.read_memory_range(
            layout.clock_read_address,
            layout.clock_read_size,
            cfg.transmission_block_size,
        )
        if len(tail) < layout.clock_write_size:
            raise ConnectionError(
                f"Short clock read for registration: {len(tail)} of "
                f"{layout.clock_write_size}"
            )
        stamped = clock_block(tail, local_now(), layout.clock_write_size)
        await self.write_memory_range(
            layout.clock_write_address, bytearray(stamped), block_size=len(stamped)
        )
        self._pairing_registration_clock_done = True

    @traced("memory_close")
    async def close_memory_session(self, *, error: bool = False) -> None:
        """End a data readout session (no-op if not open)."""
        if not self._memory_session_active and not getattr(
            self, "_memory_session_start_attempted", False
        ):
            return

        is_failed = error or self._memory_session_failed

        try:
            stop_cmd = (
                bytearray.fromhex("080fffffff0000f8")
                if is_failed
                else bytearray.fromhex("080f000000000007")
            )
            try:
                async with asyncio.timeout(DISCONNECT_TIMEOUT_S):
                    await self._write_command_and_wait_reply(stop_cmd)
            except Exception as exc:
                if not is_failed:
                    raise
                _LOGGER.debug("Error-close stop command failed: %s", exc)
                return
            if self._last_reply_packet_type != bytearray.fromhex("8f00"):
                _LOGGER.warning("Invalid response to data readout end")
            elif self._last_reply_payload and self._last_reply_payload[0]:
                _LOGGER.warning(
                    "Device reported error code %d during session close",
                    self._last_reply_payload[0],
                )
        finally:
            self._memory_session_active = False
            self._memory_session_start_attempted = False
            self._memory_session_failed = False
            await self._unsubscribe_notify_channels()
            _LOGGER.debug("Memory session closed for %s", self.address)

    async def read_memory_block(self, address: int, blocksize: int) -> bytes:
        """Read a block of data from device EEPROM."""
        cmd = bytearray.fromhex("080100")
        cmd += address.to_bytes(2, "big")
        cmd += blocksize.to_bytes(1, "big")
        # Calculate XOR CRC
        xor_crc = 0
        for byte in cmd:
            xor_crc ^= byte
        cmd += b"\x00"
        cmd.append(xor_crc)

        await self._write_command_and_wait_reply(cmd)
        if self._last_reply_memory_address != address.to_bytes(2, "big"):
            raise ConnectionError(
                f"Address mismatch: got {self._last_reply_memory_address}, expected {address:#06x}"
            )
        if self._last_reply_packet_type != bytearray.fromhex("8100"):
            raise ConnectionError("Invalid packet type in EEPROM read")
        if self._last_reply_result_code:
            raise MemoryReadRefused(address, self._last_reply_result_code)
        return self._last_reply_payload

    async def write_memory_block(self, address: int, data: bytearray) -> None:
        """Write a block of data to device EEPROM."""
        cmd = bytearray()
        cmd += (len(data) + 8).to_bytes(1, "big")
        cmd += bytearray.fromhex("01c0")
        cmd += address.to_bytes(2, "big")
        cmd += len(data).to_bytes(1, "big")
        cmd += data
        # Calculate XOR CRC
        xor_crc = 0
        for byte in cmd:
            xor_crc ^= byte
        cmd += b"\x00"
        cmd.append(xor_crc)

        await self._write_command_and_wait_reply(cmd)
        if self._last_reply_memory_address != address.to_bytes(2, "big"):
            raise ConnectionError(
                f"Address mismatch in write: got {self._last_reply_memory_address}, expected {address:#06x}"
            )
        if self._last_reply_packet_type != bytearray.fromhex("81c0"):
            raise ConnectionError("Invalid packet type in EEPROM write")

    async def read_memory_range(
        self, start_address: int, bytes_to_read: int, block_size: int = 0x10
    ) -> bytearray:
        """Read a continuous range from EEPROM in blocks."""
        result = bytearray()
        while bytes_to_read > 0:
            chunk_size = min(bytes_to_read, block_size)
            try:
                result += await self.read_memory_block(start_address, chunk_size)
            except MemoryReadRefused as refused:
                if result:
                    raise MemoryReadRefused(
                        refused.address,
                        refused.code,
                        partial_data=bytes(result),
                    ) from refused
                raise
            start_address += chunk_size
            bytes_to_read -= chunk_size
        return result

    async def write_memory_range(
        self, start_address: int, data: bytearray, block_size: int = 0x08
    ) -> None:
        """Write continuous data to EEPROM in blocks."""
        while len(data) > 0:
            chunk_size = min(len(data), block_size)
            await self.write_memory_block(start_address, data[:chunk_size])
            data = data[chunk_size:]
            start_address += chunk_size
