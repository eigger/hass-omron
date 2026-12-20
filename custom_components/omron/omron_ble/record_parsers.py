"""Omron EEPROM record byte-layout parsers."""

from __future__ import annotations

import datetime
from typing import Any


def _bytearray_bits_to_int(
    bytes_array: bytes | bytearray,
    endianness: str,
    first_bit: int,
    last_bit: int,
) -> int:
    """Extract an integer from a bit range within a byte array."""
    big_int = int.from_bytes(bytes_array, endianness)
    num_valid_bits = (last_bit - first_bit) + 1
    shifted = big_int >> (len(bytes_array) * 8 - (last_bit + 1))
    bitmask = (2**num_valid_bits) - 1
    return shifted & bitmask


def parse_classic_vital_14_bitpacked(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 14-byte bit-packed vital record (big-endian bitfields).

    Unlike ``parse_classic_vital_14`` (byte-aligned fields), this layout packs
    sys/dia/bpm/date into a continuous bitfield read big-endian.  Used by the
    HEM-7322T, HEM-7600T, HEM-6320T, HEM-6321T and HEM-7320T families.  The year
    is 6 bits; the top 2 bits of that byte are another field on some models.
    """
    record: dict[str, Any] = {}
    record["dia"] = _bytearray_bits_to_int(data, endianness, 0, 7)
    record["sys"] = _bytearray_bits_to_int(data, endianness, 8, 15) + 25
    year = _bytearray_bits_to_int(data, endianness, 18, 23) + 2000
    record["bpm"] = _bytearray_bits_to_int(data, endianness, 24, 31)
    # BE mappings derived from standard bit packing
    record["mov"] = _bytearray_bits_to_int(data, endianness, 32, 32)
    record["ihb"] = _bytearray_bits_to_int(data, endianness, 33, 33)
    month = _bytearray_bits_to_int(data, endianness, 34, 37)
    day = _bytearray_bits_to_int(data, endianness, 38, 42)
    hour = _bytearray_bits_to_int(data, endianness, 43, 47)
    minute = _bytearray_bits_to_int(data, endianness, 52, 57)
    second = min(_bytearray_bits_to_int(data, endianness, 58, 63), 59)
    # BE mappings derived from standard bit packing.  Bit 50 (byte 7 bit 5) is
    # deliberately left undecoded: see parse_classic_vital_14.
    record["pos"] = _bytearray_bits_to_int(data, endianness, 48, 49)
    record["cuff"] = _bytearray_bits_to_int(data, endianness, 51, 51)
    record["datetime"] = datetime.datetime(year, month, day, hour, minute, second)
    return record


def parse_classic_vital_14_6232_family(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 14-byte parser for HEM-6232T family."""
    record: dict[str, Any] = {}
    record["dia"] = _bytearray_bits_to_int(data, endianness, 0, 7)
    record["sys"] = _bytearray_bits_to_int(data, endianness, 8, 15) + 25
    year = _bytearray_bits_to_int(data, endianness, 18, 23) + 2000
    record["bpm"] = _bytearray_bits_to_int(data, endianness, 24, 31)
    # BE mappings derived from standard bit packing
    record["mov"] = _bytearray_bits_to_int(data, endianness, 32, 32)
    record["ihb"] = _bytearray_bits_to_int(data, endianness, 33, 33)
    month = _bytearray_bits_to_int(data, endianness, 34, 37)
    day = _bytearray_bits_to_int(data, endianness, 38, 42)
    hour = _bytearray_bits_to_int(data, endianness, 43, 47)
    minute = _bytearray_bits_to_int(data, endianness, 52, 57)
    second = min(_bytearray_bits_to_int(data, endianness, 58, 63), 59)
    # BE mappings derived from standard bit packing.  Bit 50 (byte 7 bit 5) is
    # deliberately left undecoded: see parse_classic_vital_14.
    record["pos"] = _bytearray_bits_to_int(data, endianness, 48, 49)
    record["cuff"] = _bytearray_bits_to_int(data, endianness, 51, 51)
    record["datetime"] = datetime.datetime(year, month, day, hour, minute, second)
    return record


def parse_classic_vital_14(data: bytes | bytearray, endianness: str) -> dict[str, Any]:
    """Classic Omron memory-map vital record (14-byte / 0x0E slots).

    Byte layout:
      [0]   sys - 25 (>0xE1 means empty slot)
      [1]   dia
      [2]   bpm
      [3]   year - 2000 (lower 6 bits)
      [4:5] flags1 (hour, day, month, ihb, mov)
      [6:7] flags2 (second, minute, cuff, position)
      [10:11] sequenceNo (_record_id)
    """
    # NOTE:
    # This format is byte/bit packed in a fixed little-endian on-wire layout.
    # Keep explicit byte slicing here; generic bit-range extraction across the full
    # buffer can change semantics and break existing devices.
    raw_sys = data[0]
    if raw_sys > 0xE1:
        raise ValueError("record slot is empty")

    record: dict[str, Any] = {}
    record["sys"] = raw_sys + 25
    record["dia"] = data[1]
    record["bpm"] = data[2]

    year = 2000 + (data[3] & 0x3F)
    flags1 = data[4] | (data[5] << 8)
    flags2 = data[6] | (data[7] << 8)

    hour = flags1 & 0x1F
    day = (flags1 >> 5) & 0x1F
    month = (flags1 >> 10) & 0x0F
    record["ihb"] = (flags1 >> 14) & 0x01
    record["mov"] = (flags1 >> 15) & 0x01
    second = min(flags2 & 0x3F, 59)
    minute = min((flags2 >> 6) & 0x3F, 59)
    # flags2 bits: 12=Cuff, 14-15=Position. Bit 13 is left undecoded here; the
    # AFib profiles read it in parse_classic_vital_14_afib (#362).
    #
    # No battery field is known elsewhere in this layout. Byte 12 bit 2 is the
    # experimental exception for the HEM-7386T1 family (#276) and the HEM-7150T
    # family (#334); see parse_classic_vital_14_low_battery. The OMRON connect
    # app does notify "battery is low" for some monitors (HEM-7156T, #334), but
    # no battery key is known in its BLE library or measurement model, and the
    # standard Blood Pressure Measurement Status this layout mirrors has no
    # battery bit. Other devices may report one through the standard Battery
    # Level characteristic, which few of these carry.
    record["cuff"] = (flags2 >> 12) & 0x01
    record["pos"] = (flags2 >> 14) & 0x03

    # Devices may return partially initialized entries that are not 0xFF-filled.
    # Treat obviously empty placeholders as invalid slots.
    if (
        data[1] == 0
        and data[2] == 0
        and (data[3] & 0x3F) == 0
        and flags1 == 0
        and flags2 == 0
    ):
        raise ValueError("record slot is empty")

    # Record sequence number.  It sits at offset 10, size 2 for every model on
    # this layout (0x0E and 0x10 slots alike) — not at the end of the slot,
    # which is where a previous guess read it from.  Kept for latest-record
    # selection heuristics.
    if len(data) >= 12:
        record["_record_id"] = int.from_bytes(bytes(data[10:12]), "little")

    try:
        record["datetime"] = datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        # Keep record usable for slot-based latest selection.
        record["datetime"] = None
    return record


def parse_classic_vital_14_low_battery(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 14-byte layout plus the experimental low-battery bit."""
    record = parse_classic_vital_14(data, endianness)
    # HEM-7386T1 family: byte 12 bit 2 was set on records taken with the low-battery
    # symbol showing (#276). The HEM-7150T family shares the layout and the OMRON
    # connect app reports its low battery (#334), but the bit is unconfirmed there.
    if len(data) >= 13:
        record["low_battery"] = (data[12] >> 2) & 0x01
    return record


def parse_classic_vital_14_afib(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 14-byte layout plus the possible-AFib flag (#362).

    flags2 bit 13 is inferred to be the flag; no real record with it set has
    been seen yet. While it is set, the IHB and movement bits read as 0.
    """
    record = parse_classic_vital_14(data, endianness)
    flags2 = data[6] | (data[7] << 8)
    record["afib"] = (flags2 >> 13) & 0x01
    if record["afib"]:
        record["ihb"] = 0
        record["mov"] = 0
    return record


def parse_classic_vital_16_6401_family(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 16-byte parser for HEM-6401 family."""
    if len(data) < 16:
        raise ValueError("record too short")

    year_off = int(data[0])
    month = int(data[1])
    day = int(data[2])
    hour = int(data[3])
    minute = int(data[4])
    second = min(int(data[5]), 59)

    raw_sys = int(data[6])
    dia = int(data[7])
    bpm = int(data[8])

    # Empty-slot guard for partially initialized records.
    if (
        year_off == 0
        and month == 0
        and day == 0
        and hour == 0
        and minute == 0
        and int(data[5]) == 0
        and raw_sys == 0
        and dia == 0
        and bpm == 0
    ):
        raise ValueError("record slot is empty")

    if raw_sys > 0xE1:
        raise ValueError("record slot is empty")

    flags = int(data[11])
    record: dict[str, Any] = {
        "sys": raw_sys + 25,
        "dia": dia,
        "bpm": bpm,
        # Map status flags to existing integration keys.
        "ihb": flags & 0x03,
        "mov": (flags >> 2) & 0x03,
        "datetime": datetime.datetime(
            year_off + 2000, month, day, hour, minute, second
        ),
    }
    return record


def parse_classic_vital_24_heartguide(
    data: bytes | bytearray, endianness: str
) -> dict[str, Any]:
    """Classic 24-byte vital record for HeartGuide (HEM-9601T / HEM-9700T).

    Byte layout:
      [0]     sys - 25 (>0xE1 means empty slot)
      [1]     dia
      [2]     bpm
      [3]     year - 2000 (lower 6 bits)
      [4:5]   flags1 (hour, day, month, mov, ihb)
      [6:7]   flags2 (second, minute, cuff, pos)
      [10:11] sequenceNo (_record_id)
      [17]    error status code (0 = success)
    """
    if len(data) < 24:
        raise ValueError("record too short")

    raw_sys = data[0]
    # Empty slot marker: 0xFF / > 0xE1 indicates unwritten or cleared record
    if raw_sys > 0xE1:
        raise ValueError("record slot is empty")

    err = data[17]
    if err != 0:
        raise ValueError(f"measurement error code 0x{err:02X}")

    record: dict[str, Any] = {}
    record["sys"] = raw_sys + 25
    record["dia"] = data[1]
    record["bpm"] = data[2]

    year = 2000 + (data[3] & 0x3F)
    flags1 = data[4] | (data[5] << 8)
    flags2 = data[6] | (data[7] << 8)

    hour = flags1 & 0x1F
    day = (flags1 >> 5) & 0x1F
    month = (flags1 >> 10) & 0x0F
    record["ihb"] = (flags1 >> 14) & 0x01
    record["mov"] = (flags1 >> 15) & 0x01
    second = min(flags2 & 0x3F, 59)
    minute = min((flags2 >> 6) & 0x3F, 59)
    record["cuff"] = (flags2 >> 12) & 0x01
    record["pos"] = (flags2 >> 14) & 0x03

    if (
        data[1] == 0
        and data[2] == 0
        and (data[3] & 0x3F) == 0
        and flags1 == 0
        and flags2 == 0
    ):
        raise ValueError("record slot is empty")

    record["_record_id"] = int.from_bytes(data[10:12], "little")

    try:
        record["datetime"] = datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        record["datetime"] = None
    return record


def parse_weight_16(data: bytes | bytearray, endianness: str) -> dict[str, Any]:
    """16-byte weight-scale record (HN-300T2).

    Byte layout:
      [0:2]   weight in 0.05 kg steps (0xFFFF means empty)
      [2:8]   year-2000, month, day, hour, minute, second
      [9:11]  sequence number
    """
    if len(data) < 16:
        raise ValueError("record too short")
    raw_weight = int.from_bytes(bytes(data[0:2]), endianness)
    if raw_weight == 0xFFFF:
        raise ValueError("record slot is empty")

    record: dict[str, Any] = {
        "weight": round(raw_weight * 0.05, 2),
        "_record_id": int.from_bytes(bytes(data[9:11]), endianness),
    }
    try:
        record["datetime"] = datetime.datetime(
            2000 + int(data[2]),
            int(data[3]),
            int(data[4]),
            int(data[5]),
            int(data[6]),
            min(int(data[7]), 59),
        )
    except ValueError:
        # Keep record usable for slot-based latest selection.
        record["datetime"] = None
    return record


_LB_TO_KG = 0.45359237
# Byte 23 of an HBF record is 0x01 when the scale displays lb or st.
_HBF_UNIT_IMPERIAL = 0x01
# 0.2 lb and 0.05 kg rounding together differ by at most ~0.07 kg.
_HBF_IMPERIAL_TOLERANCE_KG = 0.1


def parse_hbf_32(data: bytes | bytearray, _endianness: str) -> dict[str, Any]:
    """Decode one 32-byte HBF-222T body-composition record.

    Fields use MSB-first bit offsets across the complete record. Zero
    composition fields mean the scale did not calculate that metric.
    """
    if len(data) != 32:
        raise ValueError("HBF record must be exactly 32 bytes")

    def field(start_bit: int, bit_size: int) -> int:
        value = int.from_bytes(data, "big")
        shift = len(data) * 8 - start_bit - bit_size
        return (value >> shift) & ((1 << bit_size) - 1)

    # The second weight copy is always in 0.05 kg steps. The first copy
    # matches it on scales set to kg; on scales set to lb or st (byte 23 ==
    # _HBF_UNIT_IMPERIAL) it is in 0.2 lb steps instead (#358).
    first_weight = field(0, 12)
    kg_weight = field(208, 12)
    weight = round(kg_weight * 0.05, 2)
    if first_weight != kg_weight:
        first_weight_kg = first_weight * 0.2 * _LB_TO_KG
        if (
            data[23] != _HBF_UNIT_IMPERIAL
            or abs(first_weight_kg - weight) > _HBF_IMPERIAL_TOLERANCE_KG
        ):
            raise ValueError("HBF record weight copies do not match")
    if not 2 <= weight <= 300:
        raise ValueError("HBF record weight is outside a plausible range")

    year = 2000 + field(58, 6)
    month = field(92, 4)
    day = field(96, 5)
    hour = field(101, 5)
    minute = field(74, 6)
    try:
        measured_at = datetime.datetime(year, month, day, hour, minute)
    except ValueError:
        measured_at = None

    def optional_scaled(start_bit: int, bit_size: int) -> float | None:
        value = field(start_bit, bit_size)
        return round(value / 10, 1) if value else None

    visceral = field(27, 5)
    bmr = field(32, 12)
    record: dict[str, Any] = {
        "weight": weight,
        "body_fat": optional_scaled(16, 10),
        "visceral_fat": visceral or None,
        "basal_metabolic_rate": bmr or None,
        "skeletal_muscle": optional_scaled(48, 10),
        "bmi": optional_scaled(64, 10),
        "datetime": measured_at,
        "_record_id": int.from_bytes(data[24:26], "big"),
    }
    return record


# Status flags each blood-pressure record parser decodes, as the keys of
# ``_history_event``'s flag fields. Only the 6401 family has no cuff-fit or
# position bits. ``tests`` parse a sample record per parser to keep this honest.
_PRESSURE_FLAGS_ALL = (
    "irregular_pulse",
    "body_movement",
    "cuff_loose",
    "improper_position",
)
_PRESSURE_FLAGS_BY_PARSER: dict[str, tuple[str, ...]] = {
    "classic_vital_14": _PRESSURE_FLAGS_ALL,
    "classic_vital_14_bitpacked": _PRESSURE_FLAGS_ALL,
    "classic_vital_14_6232_family": _PRESSURE_FLAGS_ALL,
    "classic_vital_14_low_battery": _PRESSURE_FLAGS_ALL,
    "classic_vital_14_afib": (*_PRESSURE_FLAGS_ALL, "possible_afib"),
    "classic_vital_24_heartguide": _PRESSURE_FLAGS_ALL,
    "classic_vital_16_6401_family": ("irregular_pulse", "body_movement"),
}


def recorded_pressure_flags(parser_name: str) -> tuple[str, ...]:
    """Status flags a blood-pressure record parser fills in (empty if none)."""
    return _PRESSURE_FLAGS_BY_PARSER.get(str(parser_name), ())
