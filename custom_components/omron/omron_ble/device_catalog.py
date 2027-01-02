"""Canonical Omron BLE device profile catalog."""

from __future__ import annotations

from .const import MODERN_STACK_PARENT_SERVICE_UUID
from .devices import (
    ConnectType,
    DeviceConfig,
    Endianness,
    HostPairingMode,
    MeasurementCompletion,
    MeasurementKind,
    PairingRegistration,
    RecordParser,
    TimeSyncLayout,
    UnlockMode,
)

# Leave the notify CCCDs enabled at session close instead of writing 0x0000.
#
# Disabling them was why the cuff dropped its side of the bond and answered
# every reconnect with "PIN or Key Missing" (#91). The app never writes 0x0000
# to a CCCD in either phone capture; the spec has a peripheral keep CCCD
# configuration per bonded client (Vol 3 Part G, 3.3.3.3) and small stacks
# store it inside the bond record.
#
# Family-wide because it only ever removes a write and the evidence spans both
# families.
#
# HEM-1026T2 (WLD2.0) also uses it, on trial for #289, without capture evidence.
_WLD_KEEP_NOTIFY = True

# One connect attempt on the two profiles taken apart in #91, so a poll is one
# observation. Kept until 2.8.4 confirms a failed attempt no longer costs the
# stored bond.
_WLD3_SINGLE_CONNECT_ATTEMPT = 1

_MODERN_OS_BONDING_BASE = {
    "parent_service_uuid": MODERN_STACK_PARENT_SERVICE_UUID,
    "rx_channel_uuids": ["49123040-aee8-11e1-a74d-0002a5d5c51b"],
    "tx_channel_uuids": ["db5b55e0-aee7-11e1-965e-0002a5d5c51b"],
    "host_pairing_mode": HostPairingMode.OS_BONDING,
}

CANONICAL_DEVICE_PROFILES: dict[str, DeviceConfig] = {
    "HEM-6320T": DeviceConfig(
        model="HEM-6320T",
        connect_type=ConnectType.WLB1_0,
        endianness=Endianness.BIG,
        user_start_addresses=[0x0370],
        per_user_records_count=[100],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0F74,
        settings_write_address=0x0F9A,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                },
            ],
        },
        # Vendor map: same record and clock layout as HEM-7322T (reverseSendData=1).
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-6320T-SH",
            "HEM-6320T-Z",
            "HEM-6322T-SH",
            "HEM-6323T",
            "HEM-6325T",
        ),
    ),
    "HEM-6321T": DeviceConfig(
        model="HEM-6321T",
        connect_type=ConnectType.WLB1_0,
        endianness=Endianness.BIG,
        user_start_addresses=[0x0370, 0x08E8],
        per_user_records_count=[100, 100],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0F74,
        settings_write_address=0x0F9A,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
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
        # Vendor map: same record and clock layout as HEM-7322T (reverseSendData=1).
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-6321T-Z",
            "HEM-6324T",
        ),
    ),
    "HEM-6401T": DeviceConfig(
        model="HEM-6401T",
        connect_type=ConnectType.WLB1_0,
        endianness=Endianness.LITTLE,
        # HEM-6401T exposes multiple data types; only the BP data_5 area is mapped here.
        user_start_addresses=[0x1350],
        per_user_records_count=[100],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0100,
        settings_write_address=0x0160,
        settings_time_sync_bytes=[0x10, 0x20],
        time_sync_layout=TimeSyncLayout.AT_0,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x06,
                    "unread_counter_offset": 0x0E,
                    "write_cursor_mask": 0x3FFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": 0,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_16_6401_FAMILY,
        equivalent_model_ids=(
            "HEM-6401T-Z",
            "HEM-6402T-Z",
        ),
    ),
    "HEM-6410T": DeviceConfig(
        model="HEM-6410T",
        connect_type=ConnectType.WLB1_0,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x5590],
        per_user_records_count=[100],
        record_byte_size=0x20,
        transmission_block_size=0x10,
        settings_read_address=0x0100,
        settings_write_address=0x0170,
        settings_time_sync_bytes=[0x10, 0x20],
        time_sync_layout=TimeSyncLayout.AT_0,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x06,
                    "unread_counter_offset": 0x0E,
                    "write_cursor_mask": 0x3FFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": 0,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_16_6401_FAMILY,
        equivalent_model_ids=(
            "HEM-6410T-Z",
            "HEM-6410T-Z_BP",
            "HEM-6410T-Z_BP+EV",
            "HEM-6411T-MAE",
        ),
    ),
    "HEM-7320T": DeviceConfig(
        model="HEM-7320T",
        connect_type=ConnectType.WLB1_0,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC, 0x05F4],
        per_user_records_count=[60, 60],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        # Vendor map: same record and clock layout as HEM-7322T (reverseSendData=1).
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-7320T-CA",
            "HEM-7320T-CACS",
            "HEM-7320T-ZV",
            "HEM-7320T_TI-CA",
            "HEM-7320T_TI-Z",
            "HEM-8725T-WM",
        ),
    ),
    "HEM-7322T": DeviceConfig(
        model="HEM-7322T",
        connect_type=ConnectType.WLB1_0,
        # BP786N (HEM-7321T-ZV) sends an incoming SMP RequestAuthorization right
        # after connect, before session.pair() runs StartNotify.
        register_pairing_agent=True,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC, 0x0824],
        per_user_records_count=[100, 100],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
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
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-7321T-CA",
            "HEM-7321T_TI-CA",
            "HEM-7321T_TI-Z",
            "HEM-7280T-AP",
            "HEM-7280T-D",
            "HEM-7280T-E",
            "HEM-7280T_TI-D",
            "HEM-7280T_TI-E",
            "HEM-7281T",
            "HEM-7282T",
            "HEM-7321T-ZV",
            "HEM-7322T-D",
            "HEM-7322T-E",
            "HEM-7280T",
        ),
    ),
    "HEM-7511T": DeviceConfig(
        model="HEM-7511T",
        connect_type=ConnectType.WLB1_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC, 0x0798],
        per_user_records_count=[90, 90],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 89,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 89,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
    ),
    "HEM-8732T": DeviceConfig(
        model="HEM-8732T",
        connect_type=ConnectType.WLB1_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC, 0x05F4],
        per_user_records_count=[60, 60],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=("HEM-8732T-SH",),
    ),
    "HEM-8732K": DeviceConfig(
        model="HEM-8732K",
        connect_type=ConnectType.WLB1_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC, 0x0522],
        per_user_records_count=[45, 45],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 44,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 44,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=("HEM-8732K-SH",),
    ),
    "HEM-7600T": DeviceConfig(
        model="HEM-7600T",
        connect_type=ConnectType.WLB1_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC],
        per_user_records_count=[100],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        # classic-mixed field order (confirmed from HEM-7600T-E EEPROM dumps)
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                },
            ],
        },
        # bit-packed big-endian record layout (confirmed from HEM-7600T-E:
        # byte-aligned classic_vital_14 yielded dia>sys / bpm=26 / no date)
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HCR-7608T2",
            "HEM-7270C",
            "HEM-7271T",
            "HEM-7600T",
            "HEM-7600T-E",
            "HEM-7600T-Z",
            "HEM-7600T-ZCD6BK",
            "HEM-7600T-SH3BK",
            "HEM-7600T2-JF",
            "HEM-7600T_W",
            "HEM-7600T_W-SH3W",
            "HEM-7600T_W-Z",
        ),
    ),
    # HEM-9601T ("HeartGuide" watch-style blood pressure monitor) — 24-byte records
    # at 0x041A (350 slots), single-user, index size 20 at 0x0356, WLS3.0.
    # Note: Profile is derived from vendor specs (reverseSendData=1, word-swap group)
    # and marked unverified until validated with real-device EEPROM dump / logs.
    "HEM-9601T": DeviceConfig(
        model="HEM-9601T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x041A],
        per_user_records_count=[350],
        record_byte_size=0x18,
        transmission_block_size=0x2C,
        settings_read_address=0x0356,
        settings_write_address=0x03B8,
        settings_time_sync_bytes=[
            0x50,
            0x5A,
        ],  # Window 80..90 in Block 3 (72..90); clock at 82..87 (cached[2:8])
        time_sync_layout=TimeSyncLayout.AT_2,
        index_pointer_layout={
            "index_region_byte_size": 0x14,
            "endianness": "big",
            "backtrack_slots": 5,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0x3FFF,
                    "slot_index_min": 0,
                    "slot_index_max": 349,
                    "slot_index_bias": -1,
                    "clear_value": 0x8000,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_24_HEARTGUIDE,
        equivalent_model_ids=(
            "HEM-9601T-J3",
            "HEM-9601T2-BR3",
            "HEM-9601T_E3",
            "HEM-9601T-E3",
        ),
    ),
    # HEM-9700T ("HeartGuide" 1000-slot variant)
    # Note: Profile is derived from vendor specs and marked unverified until validated.
    "HEM-9700T": DeviceConfig(
        model="HEM-9700T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x041A],
        per_user_records_count=[1000],
        record_byte_size=0x18,
        transmission_block_size=0x2C,
        settings_read_address=0x0356,
        settings_write_address=0x03B8,
        settings_time_sync_bytes=[
            0x50,
            0x5A,
        ],  # Window 80..90 in Block 3 (72..90); clock at 82..87 (cached[2:8])
        time_sync_layout=TimeSyncLayout.AT_2,
        index_pointer_layout={
            "index_region_byte_size": 0x14,
            "endianness": "big",
            "backtrack_slots": 5,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0x3FFF,
                    "slot_index_min": 0,
                    "slot_index_max": 999,
                    "slot_index_bias": -1,
                    "clear_value": 0x8000,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_24_HEARTGUIDE,
    ),
    "HEM-7325T": DeviceConfig(
        model="HEM-7325T",
        connect_type=ConnectType.WLB1_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02AC],
        per_user_records_count=[90],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x0286,
        settings_time_sync_bytes=[0x14, 0x1E],
        time_sync_layout=TimeSyncLayout.AT_2_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 89,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
    ),
    "HEM-6232T": DeviceConfig(
        model="HEM-6232T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8, 0x0860],
        per_user_records_count=[100, 100],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_6232_FAMILY,
        equivalent_model_ids=(
            "HEM-6232T-AP",
            "HEM-6232T-D",
            "HEM-6232T-E",
            "HEM-6232T-Z",
            "HEM-6233T",
        ),
    ),
    # WLD2.0 modern FE4A stack, like HEM-7155T-K4 (#289). Three trial changes for
    # the cuff dropping every link ~0.25 s after pairing, all unverified on
    # hardware: keep the notify CCCDs at session close (beta.2, same suspected
    # cause as #91), write the pairing registration (beta.3) and run the
    # per-connection token handshake (beta.4), as the WLD3.0 cuffs (e.g.
    # HEM-7155T-MW3, HEM-7380T1) do.
    "HEM-1026T2": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-1026T2",
        connect_type=ConnectType.WLD2_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        # Same layout rule as the HEM-7380T1 entry: the 24-byte index region
        # with its unread counters at 4, 6, 0x11, 0x13 and 0x15, followed by
        # the 10-byte profile slot. Targets the post-pairing drop in #289
        # (every later connect dropped ~0.25 s after link-up with the index
        # block's unread counter never cleared). Not verified on hardware. On OS_BONDING this also makes a
        # dropped handed-off pairing link reconnect as a pairing session
        # (pair_on_connect, local BlueZ only), as on the HEM-7380T1 family.
        pairing_registration=PairingRegistration(
            slot_offset=0x18,
            unread_clears=(
                (0x04, 2, 0x8000),
                (0x06, 2, 0x8000),
                (0x11, 1, 0x80),
                (0x13, 1, 0x80),
                (0x15, 1, 0x80),
            ),
        ),
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x02E8, 0x0928],
        per_user_records_count=[100, 100],
        record_byte_size=0x10,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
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
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HCR-1901T2",
            "HCR-1902T2",
            "HEM-1026T2-AJC",
            "HEM-1026T2-AJE",
            "HEM-1026T2-AKA",
        ),
    ),
    "HEM-7530T": DeviceConfig(
        model="HEM-7530T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8],
        per_user_records_count=[90],
        record_byte_size=0x0E,
        transmission_block_size=0x10,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        # Unread counter unsupported; time sync at [0x2C, 0x3C] uses classic offset8
        # field order (same 16-byte block as HEM-6232T, not modern linear order).
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 89,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        # bit-packed record layout (confirmed from HEM-6161T-RU; byte-aligned
        # classic_vital_14 yields bpm=26 and no valid datetime on this family).
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HCR-7800T",
            "HEM-6231T2-JC",
            "HEM-6231T2-JE",
            "HEM-6231T2-JT3",
            "HEM-7271P-SH3",
            "HEM-7271T_SH3",
            "HEM-7530T-Z",
            "HEM-7530T1-BR3",
            "HEM-7530T_AP3",
            "HEM-7530T_E3",
            "HEM-7530T_J3",
            "HEM-7530T_JT3",
            "HEM-8630T-SH",
        ),
    ),
    # Single-user 30-slot variant of the 7530T EEPROM family (0x260/0x2E8).
    "HEM-6161T": DeviceConfig(
        model="HEM-6161T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8],
        per_user_records_count=[30],
        record_byte_size=0x0E,
        transmission_block_size=0x10,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-6161T-D",
            "HEM-6161T-E",
            "HEM-6161T-RU",
            "HEM-6161T2-BR",
            "HEM-7271L-SH3",
        ),
    ),
    # Single-user 60-slot variant of the 7530T EEPROM family (0x260/0x2E8).
    "HEM-7136T": DeviceConfig(
        model="HEM-7136T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8],
        per_user_records_count=[60],
        record_byte_size=0x0E,
        transmission_block_size=0x10,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=(
            "HEM-7136T-SH3",
            "HEM-7138JT-SH",
            "HEM-7138T-SH",
            "HEM-7139T-SH3",
        ),
    ),
    # Single-user 100-slot variant of the 7530T EEPROM family (0x260/0x2E8).
    "HEM-6231T": DeviceConfig(
        model="HEM-6231T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8],
        per_user_records_count=[100],
        record_byte_size=0x0E,
        transmission_block_size=0x10,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
        equivalent_model_ids=("HEM-6231T-SH",),
    ),
    # Single-user 90-slot variant of the 7530T EEPROM family (0x260/0x2E8).
    "HEM-6231T_Z": DeviceConfig(
        model="HEM-6231T_Z",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02E8],
        per_user_records_count=[90],
        record_byte_size=0x0E,
        transmission_block_size=0x10,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8_SWAPPED,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "big",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 89,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_BITPACKED,
    ),
    # HEM-7153JT: same layout as HEM-7150T but has 30 record slots
    "HEM-7153JT": DeviceConfig(
        model="HEM-7153JT",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098],
        per_user_records_count=[30],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=("HEM-7153JT_ASH",),
    ),
    # HEM-7150T family: the low-battery bit (byte 12 bit 2) is experimental here
    # (#334). HEM-7157T / 7151T / 7155T share the layout but are not extended
    # without evidence.
    "HEM-7150T": DeviceConfig(
        model="HEM-7150T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098],
        per_user_records_count=[60],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_LOW_BATTERY,
        equivalent_model_ids=(
            "HEM-7150T-CA",
            "HEM-7150T-Z",
            "HEM-7153T_ASH",
            "HEM-7156T-BR",
            "HEM-7156T-LA",
            "HEM-7156T_AAP",
            "HEM-7156T_AP",
            "HEM-7156T",
            "HEM-7156T-A",
            "HEM-7156T-AAP",
        ),
    ),
    # HEM-7157T / HEM-7158T: same layout as HEM-7150T but has 100 record slots
    "HEM-7157T": DeviceConfig(
        model="HEM-7157T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098],
        per_user_records_count=[100],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HCR-7501T",
            "HEM-7157T-AP",
            "HEM-7158T-JC",
            "HEM-7158T_AP3",
        ),
    ),
    # HEM-7151T: same layout as HEM-7150T but has 80 record slots
    "HEM-7151T": DeviceConfig(
        model="HEM-7151T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098],
        per_user_records_count=[80],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 79,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=("HEM-7151T-Z",),
    ),
    "HEM-7155T": DeviceConfig(
        model="HEM-7155T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098, 0x0458],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HEM-7155T-ALRU",
            "HEM-7155T-D",
            "HEM-7155T-EBK",
            "HEM-7155T-EBL",
            "HEM-7155T_AP",
            "HEM-7155T_ASH3BK",
            "HEM-7155T_ASH3SL",
            # Classic-stack X4 Smart. The modern-firmware variant is
            # "HEM-7155T_ESL1" under the HEM-7155T-MW3 profile.
            "HEM-7155T_ESL",
            "HEM-7340T-CA",
            "HEM-7340T-Z",
            "HEM-7341T-Z",
            "HEM-7155T-AP",
        ),
    ),
    # HEM-7155T modern stack V2 — OS bonding only, same EEPROM addresses as V1
    "HEM-7155T-MW": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7155T-MW",
        connect_type=ConnectType.WLS3_0,
        unlock_mode=UnlockMode.NONE,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098, 0x0458],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x2C,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        # EEPROM time sync confirmed via omblepy hem-7155t.py (settings block at
        # 0x0010, time bytes [0x2C, 0x3C], modern offset8 layout). Addresses
        # match the classic HEM-7155T V1 profile exactly.
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
    ),
    # HEM-7155T K4 — modern stack, MW3 EEPROM layout, no secure session.
    "HEM-7155T-K4": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7155T-K4",
        connect_type=ConnectType.WLD2_0,
        unlock_mode=UnlockMode.NONE,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x02E8, 0x06A8],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HEM-7155T_K4-D",
            "HEM-7155T_K4-EBK",
            "HEM-7155T_K4-ESL",
            "HEM-7340T_K4-CA",
            "HEM-7340T_K4-Z",
            "HEM-7341T_K4-Z",
        ),
    ),
    # HEM-7155T modern stack V3 — OS bonding + stateless token handshake.
    # Confirmed via HCI btsnoop of HEM-7155T-ESL ("X4 Smart"): a Just Works bond
    # plus a 0x11/0x91 token handshake (host sends 0x11 + 4 nonce bytes, device
    # echoes them in a 0x91 0x00 ack), then plaintext 08-frame memory protocol
    # with XOR CRC — NOT the app-layer secure session (no ECDH/AES-CCM).
    # The token is required for memory access outside the device's -P- pairing
    # grace window: a normal-mode poll without it returns no data.
    "HEM-7155T-MW3": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7155T-MW3",
        # Modern-fe4a-firmware HEM-7155T_ESL ("X4 Smart"); WLD3.0 like 7380T1.
        connect_type=ConnectType.WLD3_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x02E8, 0x06A8],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        # EEPROM time sync: the V3 settings block moved to 0x0260, but the
        # time-bytes slice [0x2C, 0x3C] is a block-relative offset (same as the
        # 7155T family) so it applies unchanged. EEPROM sync runs before CTS and
        # falls back to it, so CTS still works if these offsets are wrong.
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            # Fields are 2 bytes, so user2 sits at 0x02 like every other profile.
            # 0x08 counts user1's own measurements in the #67 capture (30 -> 31 ->
            # 32 across two user1 readings), and 0x02 reads 0x8000 there because
            # that cuff's user2 had never recorded.
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            # HEM-7155T_ESL1 ("X4 Smart", modern firmware): modern FE4A stack
            # with V3 EEPROM at 0x0260, classic plaintext transport over a Just
            # Works bond (NOT secure session) plus a 0x11/0x91 token unlock —
            # confirmed via HCI btsnoop. The classic-stack HEM-7155T_ESL maps to
            # the "HEM-7155T" profile instead.
            "HEM-7155T_ESL1",
        ),
    ),
    # HEM-7146T modern stack — OS bonding only, 1 user, 30 records
    "HEM-7146T": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7146T",
        connect_type=ConnectType.WLD1_0,
        unlock_mode=UnlockMode.NONE,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x02E8],
        per_user_records_count=[30],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HCR-7206T2",
            "HCR-7308T2",
            "HEM-7143T1-AIN",
            "HEM-7143T1-AP",
            "HEM-7143T1-D",
            "HEM-7143T1-E",
            "HEM-7143T1_D",
            "HEM-7143T1_EBK",
            "HEM-7143T2-E",
            "HEM-7143T2_ESL",
            "HEM-7144T1-AU",
            "HEM-7144T2-BR",
            "HEM-7144T2-LA",
            "HEM-7146T2",
            "HEM-7146T2-EBK",
            "HEM-7146T2-ESL",
            "HEM-7146T2-JD",
            "HEM-7146T2-JF",
            "HEM-716DT2-LA",
            "HEM-7143T1",
            "HEM-7143T1-EBK",
            "HEM-7143T2",
            "HEM-7143T2-ESL",
            "HEM-7144T1",
        ),
    ),
    "HEM-7342T": DeviceConfig(
        model="HEM-7342T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098, 0x06D8],
        per_user_records_count=[100, 100],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193).
            "truread_sequence": True,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HCR-7502T",
            "HCR-750AT",
            "HCR-7601T",
            "HCR-7602T",
            "HCR-7612T2",
            "HCR-761AT2",
            "HCR-7711T2",
            "HCR-7712T2",
            "HEM-7159T_AP3",
            "HEM-7342T-CA",
            "HEM-7342T-Z",
            "HEM-7342T1-ACACD6",
            "HEM-7343T",
            "HEM-7343T-Z",
            "HEM-7344JT_ASH3",
            "HEM-7344T_ASH3BK",
            "HEM-7344T_ASH3SL",
            "HEM-7346T-AJC3",
            "HEM-7346T-AJE3",
            "HEM-7346T2-AJC32",
            "HEM-7346T2-AJE32",
            "HEM-7346T_ABR3",
            "HEM-7346T_AP3",
            "HEM-7347T-AJC3",
            "HEM-7347T-AJE3",
            "HEM-7347T2-AJC32",
            "HEM-7347T2-AJE32",
            "HEM-7349T_ABR",
        ),
    ),
    "HEM-7361T": DeviceConfig(
        model="HEM-7361T",
        connect_type=ConnectType.WLS3_0,
        aggressive_gatt_timing=True,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x0098, 0x06D8],
        per_user_records_count=[100, 100],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            # These all used to sit on the HEM-7342T profile.  The two profiles
            # carry identical settings today, so nothing changes behaviourally,
            # but HEM-7361T is an AFib model and carries extra AFib/validity
            # fields in the record (byte 12 bits 1-2) that HEM-7342T does not
            # have — decoding those later requires them to resolve here.
            # HEM-7361T1-BS shares the HEM-7361T memory map exactly.
            "HEM-7361T-ALRU",
            "HEM-7361T-AP",
            "HEM-7361T-D",
            "HEM-7361T-EBK",
            "HEM-7361T1-BS",
            "HEM-7361T_ESL",
        ),
    ),
    # HEM-7191T1 family ("M3 Comfort AFib" / "X3 Comfort AFib") —
    # 1-user, 60 records (data_1=0x01C4) on WLD4.0 transport with token-key unlock.
    "HEM-7191T1": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7191T1",
        connect_type=ConnectType.WLD4_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x01C4],
        per_user_records_count=[60],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=("HEM-7191T1-LZ",),
    ),
    # HEM-7196T1 / HEM-7194T1 family ("M4 Connect AFib" / "X4 Connect AFib" etc.) —
    # 2-user, 60 records per user (data_1=0x01C4, data_2=0x0584) on WLD4.0
    # transport.
    #
    # Secure session, like HEM-7188T1. The #45 phone capture syncs a FLE outside
    # -P- over an unencrypted link with the secure-session resume (0x70 0x05,
    # 0x70 0x06, 0xC0 frames). Token-key polls fail outside -P- over an ESP32
    # proxy (#45, #268); #268 reports they worked over a local BlueZ bond.
    # Untested on this profile (#268).
    "HEM-7196T1": DeviceConfig(
        parent_service_uuid=MODERN_STACK_PARENT_SERVICE_UUID,
        rx_channel_uuids=["49123040-aee8-11e1-a74d-0002a5d5c51b"],
        tx_channel_uuids=["db5b55e0-aee7-11e1-965e-0002a5d5c51b"],
        host_pairing_mode=HostPairingMode.NONE,
        register_pairing_agent=True,
        model="HEM-7196T1",
        connect_type=ConnectType.WLD4_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.SECURE_SESSION,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x01C4, 0x0584],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193, #359).
            "truread_sequence": True,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=(
            "HEM-7194T1-FLAP",
            "HEM-7194T1-FLCAP",
            "HEM-7194T1_FLBIN",
            "HEM-7194T1_FLIN",
            "HEM-7196T1-FLE",
            "HEM-7196T1-FLEO",
        ),
    ),
    "HEM-7380T1": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7380T1",
        connect_type=ConnectType.WLD3_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        # Same protocol family as HEM-7386T1 and the same reported symptom
        # (issue #20), so it runs the same experiment rather than a variant.
        connect_settle_attempts=_WLD3_SINGLE_CONNECT_ATTEMPT,
        # Its settings geometry is the HEM-7155T-MW3's, not the HEM-7386T1's:
        # 0x44 between region and mirror, clock at [0x2C, 0x3C], and the #67
        # MW3 capture puts the transfer slot at 0x18 -- which is also this
        # profile's index region size. Six unread counters in a 0x18 index
        # region. Everything written is the mirror region's own bytes read
        # back; records start at 0x01C4 and are not involved.
        pairing_registration=PairingRegistration(
            slot_offset=0x18,
            unread_clears=(
                (0x04, 2, 0x8000),
                (0x06, 2, 0x8000),
                (0x11, 1, 0x80),
                (0x13, 1, 0x80),
                (0x15, 1, 0x80),
                (0x17, 1, 0x80),
            ),
        ),
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x01C4, 0x0804],
        per_user_records_count=[100, 100],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193).
            "truread_sequence": True,
            # Record counters at 0x08/0x0C, as on the HEM-7361T; checked on a
            # HEM-7380T1-EBK, not yet past 100 records (#234).
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 99,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x0C,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=(
            # OMRON Plus 5.2.8 maps these China-market variants to the same
            # WLD3.0 transport and settings/record layout; see docs/hem-7374t1.md.
            "HEM-7374T1",
            "HEM-7374T1-A2SHBK",
            "HEM-7374T1-A2SHDS",
            "HEM-7380T",
            "HEM-7380T1-EBK",
            "HEM-7380T1-EOSL",
            "HEM-7383T1-AP",
            "HEM-7384T1-NBBR",
        ),
    ),
    # HEM-7376T1 / -AJAZ3/-JM3 siblings: 2-user, 60 records per user
    # (data_1=0x080C, data_2=0x0BCC), write address 0x0058, +4 time offset ([0x30, 0x40]).
    "HEM-7376T1": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7376T1",
        connect_type=ConnectType.WLD3_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        # Same settings geometry as HEM-7386T1 -- 0x0010 -> 0x0058, [0x30, 0x40],
        # 0x1C index region -- so the registration write lands on the same
        # bytes at the same addresses as the one #175 verified there. Not yet
        # confirmed on this model itself.
        pairing_registration=PairingRegistration(
            slot_offset=0x1C,
            unread_clears=(
                (0x04, 2, 0x8000),
                (0x06, 2, 0x8000),
                (0x11, 1, 0x80),
                (0x13, 1, 0x80),
                (0x19, 1, 0x80),
                (0x1B, 1, 0x80),
            ),
        ),
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x080C, 0x0BCC],
        per_user_records_count=[60, 60],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0058,
        settings_time_sync_bytes=[0x30, 0x40],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x1C,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193). Enabled by analogy with the
            # HEM-7386T1 (#369); not yet confirmed on this model itself.
            "truread_sequence": True,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 59,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=(
            "HEM-7376T1-ACACD6",
            "HEM-7376T1-Z",
            "HEM-7385T1-AJAZ3",
            "HEM-7387T1-AJAZ3",
            "HEM-7389T1-JM3",
        ),
    ),
    # HEM-7377T1 family (7 Series Upper Arm / BP5360) — 2-user, 80 records per
    # user (data_1=0x080C, data_2=0x0D0C), write address 0x0058, +4 time offset.
    "HEM-7377T1": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7377T1",
        connect_type=ConnectType.WLD3_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        # Same settings geometry as HEM-7386T1 -- 0x0010 -> 0x0058, [0x30, 0x40],
        # 0x1C index region -- so the registration write lands on the same
        # bytes at the same addresses as the one #175 verified there. Not yet
        # confirmed on this model itself.
        pairing_registration=PairingRegistration(
            slot_offset=0x1C,
            unread_clears=(
                (0x04, 2, 0x8000),
                (0x06, 2, 0x8000),
                (0x11, 1, 0x80),
                (0x13, 1, 0x80),
                (0x19, 1, 0x80),
                (0x1B, 1, 0x80),
            ),
        ),
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x080C, 0x0D0C],
        per_user_records_count=[80, 80],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0058,
        settings_time_sync_bytes=[0x30, 0x40],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x1C,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193). Enabled by analogy with the
            # HEM-7386T1 (#369); not yet confirmed on this model itself.
            "truread_sequence": True,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 79,
                    "slot_index_bias": -1,
                },
                {
                    "write_cursor_offset": 0x02,
                    "unread_counter_offset": 0x06,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 79,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=("HEM-7377T1-ZAZ",),
    ),
    # HEM-7386T1 family (HEM-7386T1, HEM-7388T1, HEM-7381T1-AZ, HEM-7382T1-AZAZ):
    # 2-user, 100 records per user (data_1=0x080C, data_2=0x0E4C), write address 0x0058,
    # +4 time offset ([0x30, 0x40]). HEM-7382T1-AZAZ maps to 100 records per user (see hass-omron#91).
    "HEM-7386T1": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7386T1",
        connect_type=ConnectType.WLD3_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.TOKEN_KEY,
        connect_settle_attempts=_WLD3_SINGLE_CONNECT_ATTEMPT,
        # Hardware-validated BP5465/HEM-7382T1-AZAZ readout completion:
        # after a decoded measurement is published, mirror the index
        # completion byte and clock-record completion byte before close.
        measurement_completion=MeasurementCompletion(
            index_flag_offset=0x1B,
        ),
        # The cuff accepts the bond a fresh pairing makes and then refuses to
        # resume it (HCI 0x06) unless that session also wrote the settings
        # mirror the app writes before closing. Verified on a BP5465 over local
        # BlueZ, through a power cycle (#175): slot right after the 0x1C index
        # region, and every stream's unread counter reset -- the byte 0x11 the
        # capture showed going to 0x80 is one of the one-byte ones.
        pairing_registration=PairingRegistration(
            slot_offset=0x1C,
            unread_clears=(
                (0x04, 2, 0x8000),
                (0x06, 2, 0x8000),
                (0x11, 1, 0x80),
                (0x13, 1, 0x80),
                (0x16, 1, 0x80),
                (0x18, 1, 0x80),
                (0x19, 1, 0x80),
                (0x1B, 1, 0x80),
            ),
        ),
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x080C, 0x0E4C],
        per_user_records_count=[100, 100],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0058,
        settings_time_sync_bytes=[0x30, 0x40],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x1C,
            "endianness": "little",
            # TruRead stores each session as three pos=1/2/3 slots and shows
            # only their average (#58, #193, #369).
            "truread_sequence": True,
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
        record_parser=RecordParser.CLASSIC_VITAL_14_AFIB,
        equivalent_model_ids=(
            "HEM-7381T1-AZ",
            "HEM-7382T1",
            "HEM-7382T1-AZAZ",
            "HEM-7386T1-AJF3",
            "HEM-7388T1-AJF3",
        ),
    ),
    # HEM-7188T1 / HEM-7183T1 family ("M2+" / "X2+") — single-user WLD4.0,
    # 30 slots of 16 bytes at 0x01C4, index block at 0x0010.
    #
    # One profile on the secure session. Token-key reads inside the -P- window
    # and every reconnect after it is refused (#24, discussions#119). The ECDH
    # path is verified end-to-end on the LEO: pairing, records over a resumed
    # credential, 9/9 unattended polls across two proxies (#92). The LE and the
    # HEM-7183T1 variants are untested on it.
    #
    # No explicit Pair(): the cuff raises its own Security Request and a
    # registered agent answers it.
    #
    # No record counter in the index: stored-record sync reads the newest
    # record's id ([10:11]), as on the HBF-222T (#234, #337).
    "HEM-7188T1": DeviceConfig(
        parent_service_uuid=MODERN_STACK_PARENT_SERVICE_UUID,
        rx_channel_uuids=["49123040-aee8-11e1-a74d-0002a5d5c51b"],
        tx_channel_uuids=["db5b55e0-aee7-11e1-965e-0002a5d5c51b"],
        host_pairing_mode=HostPairingMode.NONE,
        register_pairing_agent=True,
        model="HEM-7188T1",
        connect_type=ConnectType.WLD4_0,
        keep_notify_subscriptions=_WLD_KEEP_NOTIFY,
        unlock_mode=UnlockMode.SECURE_SESSION,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x01C4],
        per_user_records_count=[30],
        record_byte_size=0x10,
        transmission_block_size=0x38,
        settings_read_address=0x0010,
        settings_write_address=0x0054,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x18,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                    "sequence_source": "record_id",
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HEM-7183T1-AP",
            "HEM-7183T1-CAP",
            "HEM-7183T1_FLBIN",
            "HEM-7183T1_FLIN",
            "HEM-7183T1_LAP",
            "HEM-7188T1-LE",
            "HEM-7188T1-LEO",
        ),
    ),
    # HEM-716BT2 family (30-slot variant of HEM-7142T2 / WLD1.0 stack)
    "HEM-716BT2": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-716BT2",
        connect_type=ConnectType.WLD1_0,
        unlock_mode=UnlockMode.TOKEN_KEY,
        endianness=Endianness.LITTLE,
        user_start_addresses=[0x02E8],
        per_user_records_count=[30],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HEM-7149T2-E",
            "HEM-716BT2-ZAZ",
            "HEM-716CT2-Z",
        ),
    ),
    # HEM-7142T2 — modern stack, MW3-style EEPROM, stateless 0x11/0x91 token
    # handshake (same pattern as HEM-7155T-MW3).
    "HEM-7142T2": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HEM-7142T2",
        connect_type=ConnectType.WLD1_0,
        unlock_mode=UnlockMode.TOKEN_KEY,
        endianness=Endianness.LITTLE,
        # Single on-device measurement buffer region for this profile.
        user_start_addresses=[0x02E8],
        per_user_records_count=[14],
        record_byte_size=0x0E,
        transmission_block_size=0x2C,
        settings_read_address=0x0260,
        settings_write_address=0x02A4,
        settings_time_sync_bytes=[0x2C, 0x3C],
        time_sync_layout=TimeSyncLayout.AT_8,
        index_pointer_layout={
            "index_region_byte_size": 0x10,
            "endianness": "little",
            "backtrack_slots": 0,
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0xFF,
                    "slot_index_min": 0,
                    "slot_index_max": 13,
                    "slot_index_bias": -1,
                    "latest_sequence_offset": 0x08,
                },
            ],
            "record_addresses": [0x02E8],
            "record_byte_size": 0x0E,
            "record_step": 0x0E,
        },
        record_parser=RecordParser.CLASSIC_VITAL_14,
        equivalent_model_ids=(
            "HEM-7138K-SH",
            "HEM-7140T1-AP",
            "HEM-7141T1-AP",
            "HEM-7142T1-AP",
            "HEM-7142T2-AP",
            "HEM-7142T2-Z",
            "HEM-7142T2-ZAZ",
            "HEM-7142T2_JAZ",
            "HEM-7140T1",
            "HEM-7141T1",
            "HEM-7142T1",
        ),
    ),
    # HN-300T2 -- weight-only scale on the same modern stack and WLD1.0 memory
    # protocol as the HEM-716BT2 cuff (#233). Beta: no device on hand, the
    # layout comes from a reporter's capture; see docs/hn-300t2-memory-map.md.
    # Index cursor: bit 7 is odd parity and bit 6 a flag; the pointer is the
    # low six bits. The app reads at most 16 bytes per request, writes 12.
    "HN-300T2": DeviceConfig(
        **_MODERN_OS_BONDING_BASE,
        model="HN-300T2",
        connect_type=ConnectType.WLD1_0,
        measurement_kind=MeasurementKind.WEIGHT,
        unlock_mode=UnlockMode.TOKEN_KEY,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02C0],
        per_user_records_count=[30],
        record_byte_size=0x10,
        transmission_block_size=0x10,
        settings_read_address=0x01A0,
        settings_write_address=0x0230,
        settings_time_sync_bytes=[0x18, 0x20],
        time_sync_layout=TimeSyncLayout.AT_0_CHECKSUM,
        index_pointer_layout={
            "index_region_byte_size": 0x0C,
            "endianness": "little",
            "users": [
                {
                    "write_cursor_offset": 0x00,
                    "unread_counter_offset": 0x04,
                    "write_cursor_mask": 0x3F,
                    "cursor_parity": "odd",
                    "clear_value": 0x80,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                },
            ],
        },
        record_parser=RecordParser.WEIGHT_16,
        equivalent_model_ids=(
            "HN-300T2-Z",
            "HN-300T2_AP",
            "HN-300T2_E-BK",
            "HN-300T2_E-GY",
            "HN-300T2_J-BK",
            "HN-300T2_J-W",
            "HN-300T2_JT-BK",
            "HN-300T2_JT-W",
            "HN-300T2_JT_TW-BK",
        ),
    ),
    # HBF-222T / VIVA body-composition scale. Record and cursor layout are
    # decoded from the existing HBF protocol notes; profile writing remains
    # deliberately disabled until HA has age and sex inputs for each user.
    "HBF-222T": DeviceConfig(
        model="HBF-222T",
        connect_type=ConnectType.WLC3_0,
        measurement_kind=MeasurementKind.BODY_COMPOSITION,
        unlock_mode=UnlockMode.CLASSIC_KEY,
        endianness=Endianness.BIG,
        user_start_addresses=[0x02C0, 0x06A0, 0x0A80, 0x0E60],
        per_user_records_count=[30, 30, 30, 30],
        record_byte_size=0x20,
        transmission_block_size=0x30,
        settings_read_address=0x01A0,
        index_pointer_layout={
            "index_region_byte_size": 0x08,
            "endianness": "little",
            "backtrack_slots": 29,
            "users": [
                {
                    "write_cursor_offset": idx,
                    "cursor_width": 1,
                    "write_cursor_mask": 0x3F,
                    "cursor_parity": "even",
                    "clear_value": 0x80,
                    "slot_index_min": 0,
                    "slot_index_max": 29,
                    "slot_index_bias": -1,
                    "sequence_source": "record_id",
                }
                for idx in range(4)
            ],
        },
        record_parser=RecordParser.HBF_32,
        staged_classic_notifications=True,
        keep_notify_subscriptions=True,
        equivalent_model_ids=(
            "HBF-222T-AP",
            "HBF-222T_E",
            "HBF-222T_Z",
        ),
    ),
}
