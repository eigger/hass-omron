"""record_parsers.py 단위 테스트.

바이트 문자열은 실기기 HA 디버그 로그에서 그대로 가져온 것으로, 로그에 함께
찍힌 sys/dia/bpm/datetime 파싱 결과와 대조해 검증됐다 (HEM-7142T2, 2026-06-18).
"""

import datetime

import pytest

from custom_components.omron.omron_ble.devices import get_device_config
from custom_components.omron.omron_ble.record_parsers import (
    parse_classic_vital_14,
    parse_classic_vital_14_afib,
    parse_classic_vital_14_bitpacked,
    parse_hbf_32,
    recorded_pressure_flags,
)


class TestParseHbf32:
    def test_viva_record_matches_reported_omron_connect_values(self):
        # User1 [HBF-222T] slot=24 from the #239 sanitized debug log.
        raw = bytes.fromhex(
            "a06c5b948a6c401a6327503a6d290e1f1255324612b4c0000019a060ffff9e61"
        )

        record = parse_hbf_32(raw, "big")

        assert record["weight"] == 128.3
        assert record["body_fat"] == 36.6
        assert record["skeletal_muscle"] == 25.6
        assert record["visceral_fat"] == 20
        assert record["basal_metabolic_rate"] == 2214
        assert record["bmi"] == 39.6
        assert record["datetime"] == datetime.datetime(2026, 10, 13, 20, 39)
        assert record["_record_id"] == 25

    def test_body_composition_fields_keep_their_high_bit(self):
        raw = bytearray.fromhex(
            "a06c5b948a6c401a6327503a6d290e1f1255324612b4c0000019a060ffff9e61"
        )

        def set_field(start_bit: int, bit_size: int, value: int) -> None:
            record_value = int.from_bytes(raw, "big")
            shift = len(raw) * 8 - start_bit - bit_size
            mask = (1 << bit_size) - 1
            record_value = (record_value & ~(mask << shift)) | (value << shift)
            raw[:] = record_value.to_bytes(len(raw), "big")

        set_field(16, 10, 550)
        set_field(48, 10, 450)

        record = parse_hbf_32(raw, "big")

        assert record["body_fat"] == 55.0
        assert record["skeletal_muscle"] == 45.0

    @staticmethod
    def _imperial_record(first_weight: int, unit_byte: int) -> bytearray:
        # The #239 record (128.3 kg) with its first weight copy rewritten in
        # 0.2 lb steps, as a scale set to lb or st stores it (#358).
        raw = bytearray.fromhex(
            "a06c5b948a6c401a6327503a6d290e1f1255324612b4c0000019a060ffff9e61"
        )
        value = int.from_bytes(raw, "big")
        shift = len(raw) * 8 - 12
        value = (value & ~(0xFFF << shift)) | (first_weight << shift)
        raw[:] = value.to_bytes(len(raw), "big")
        raw[23] = unit_byte
        return raw

    def test_imperial_record_reads_weight_from_kg_copy(self):
        # 128.3 kg = 282.85 lb -> 1414 steps of 0.2 lb.
        record = parse_hbf_32(self._imperial_record(1414, 0x01), "big")

        assert record["weight"] == 128.3

    def test_mismatched_copies_without_imperial_flag_are_rejected(self):
        with pytest.raises(ValueError, match="do not match"):
            parse_hbf_32(self._imperial_record(1414, 0x00), "big")

    def test_imperial_copies_that_disagree_are_rejected(self):
        # 1420 steps = 284.0 lb = 128.82 kg, 0.5 kg off the kg copy.
        with pytest.raises(ValueError, match="do not match"):
            parse_hbf_32(self._imperial_record(1420, 0x01), "big")


class TestParseClassicVital14:
    def test_slot13_hem7142t2(self):
        # User1 [HEM-7142T2] slot=13 raw=6558541a331ade1800004c00ba00
        # -> sys=126 dia=88 bpm=84 dt=2026-06-17 19:35:30
        raw = bytes.fromhex("6558541a331ade1800004c00ba00")
        record = parse_classic_vital_14(raw, endianness="little")
        assert record["sys"] == 126
        assert record["dia"] == 88
        assert record["bpm"] == 84
        assert record["datetime"] == datetime.datetime(2026, 6, 17, 19, 35, 30)

    def test_slot7_hem7142t2(self):
        # User1 [HEM-7142T2] slot=7 raw=6457431a7316161c000046001900
        # -> sys=125 dia=87 bpm=67 dt=2026-05-19 19:48:22
        raw = bytes.fromhex("6457431a7316161c000046001900")
        record = parse_classic_vital_14(raw, endianness="little")
        assert record["sys"] == 125
        assert record["dia"] == 87
        assert record["bpm"] == 67
        assert record["datetime"] == datetime.datetime(2026, 5, 19, 19, 48, 22)

    def test_record_id_reads_official_sequence_no_offset(self):
        # The record sequence number sits at offset 10, size 2. On the two real
        # HEM-7142T2 slots above that yields 70 (slot 7) and 76 (slot 13) —
        # monotonic with the slot index, as a sequence number must be. Reading
        # the last two bytes instead gives 25 and 186.
        slot7 = parse_classic_vital_14(
            bytes.fromhex("6457431a7316161c000046001900"), endianness="little"
        )
        slot13 = parse_classic_vital_14(
            bytes.fromhex("6558541a331ade1800004c00ba00"), endianness="little"
        )
        assert slot7["_record_id"] == 70
        assert slot13["_record_id"] == 76
        assert slot13["_record_id"] - slot7["_record_id"] == 13 - 7

    def test_no_battery_field(self):
        # flags2 bit 13 is not a battery flag; the parser must not invent one.
        record = parse_classic_vital_14(
            bytes.fromhex("6558541a331ade1800004c00ba00"), endianness="little"
        )
        assert "battery" not in record
        assert record["cuff"] == 1
        assert record["pos"] == 0

    def test_empty_slot_all_ff_raises(self):
        raw = bytes.fromhex("ff" * 14)
        with pytest.raises(ValueError):
            parse_classic_vital_14(raw, endianness="little")

    def test_zero_filled_slot_raises(self):
        # sys byte alone (0x00) is a valid decode (25 mmHg) but the rest being
        # all-zero is the device's "never written" placeholder, not a real
        # reading — must still raise.
        raw = bytes(14)
        with pytest.raises(ValueError):
            parse_classic_vital_14(raw, endianness="little")

    def test_sys_above_0xe1_is_empty_marker(self):
        raw = bytes([0xE2]) + bytes(13)
        with pytest.raises(ValueError):
            parse_classic_vital_14(raw, endianness="little")


class TestParseClassicVital14Bitpacked:
    def test_hem7600t_slot23(self):
        # HEM-7600T-E slot=23 raw=5b781a4819d71b42000014006996
        # -> sys=145 dia=91 bpm=72 (confirmed against device EEPROM dump)
        raw = bytes.fromhex("5b781a4819d71b42000014006996")
        record = parse_classic_vital_14_bitpacked(raw, endianness="big")
        assert record["sys"] == 145
        assert record["dia"] == 91
        assert record["bpm"] == 72
        assert "battery" not in record

    def test_no_battery_field_6232_family(self):
        from custom_components.omron.omron_ble.record_parsers import (
            parse_classic_vital_14_6232_family,
        )

        record = parse_classic_vital_14_6232_family(
            bytes.fromhex("5b781a4819d71b42000014006996"), endianness="big"
        )
        assert "battery" not in record


class TestParseClassicVital24Heartguide:
    def test_valid_heartguide_record(self):
        from custom_components.omron.omron_ble.record_parsers import (
            parse_classic_vital_24_heartguide,
        )

        raw = bytearray(24)
        raw[0] = 100  # sys: 100 + 25 = 125
        raw[1] = 80  # dia: 80
        raw[2] = 70  # bpm: 70
        raw[3] = 26  # year: 2026
        # flags1: hour=19, day=17, month=6, ihb=1, mov=1
        # -> 19 | (17<<5) | (6<<10) | (1<<14) | (1<<15) = 6707 | 16384 | 32768 = 55859 (0xDA33)
        raw[4:6] = (55859).to_bytes(2, "little")
        # flags2: second=30, minute=35, cuff=1 -> 30 | (35<<6) | (1<<12) = 6366 (0x18DE)
        raw[6:8] = (6366).to_bytes(2, "little")
        raw[10:12] = (42).to_bytes(2, "little")  # _record_id = 42
        raw[17] = 0x00  # success status

        record = parse_classic_vital_24_heartguide(raw, endianness="little")
        assert record["sys"] == 125
        assert record["dia"] == 80
        assert record["bpm"] == 70
        assert record["datetime"] == datetime.datetime(2026, 6, 17, 19, 35, 30)
        assert record["ihb"] == 1
        assert record["mov"] == 1
        assert record["cuff"] == 1
        assert record["_record_id"] == 42

    def test_heartguide_error_code_rejected(self):
        from custom_components.omron.omron_ble.record_parsers import (
            parse_classic_vital_24_heartguide,
        )

        raw = bytearray(24)
        raw[0] = 100
        raw[1] = 80
        raw[17] = 0x05  # error status code
        with pytest.raises(ValueError, match="measurement error code 0x05"):
            parse_classic_vital_24_heartguide(raw, endianness="little")

    def test_heartguide_empty_slot_rejected(self):
        from custom_components.omron.omron_ble.record_parsers import (
            parse_classic_vital_24_heartguide,
        )

        raw = bytes([0xFF] * 24)
        with pytest.raises(ValueError, match="record slot is empty"):
            parse_classic_vital_24_heartguide(raw, endianness="little")

    def test_heartguide_too_short_rejected(self):
        from custom_components.omron.omron_ble.record_parsers import (
            parse_classic_vital_24_heartguide,
        )

        raw = bytes(20)
        with pytest.raises(ValueError, match="record too short"):
            parse_classic_vital_24_heartguide(raw, endianness="little")


def _flags_record(*, bit13: bool, ihb: bool = False, mov: bool = False) -> bytes:
    """cuff=1 인 14바이트 레코드. flags1 bit14=ihb, bit15=mov, flags2 bit13=bit13."""
    flags1 = 0x1E54 | (int(ihb) << 14) | (int(mov) << 15)
    flags2 = (1 << 12) | (int(bit13) << 13)
    return bytes(
        [100, 71, 80, 26, flags1 & 0xFF, flags1 >> 8, flags2 & 0xFF, flags2 >> 8]
    ) + bytes(6)


def test_plain_parser_does_not_decode_flags2_bit_13():
    """일반 파서는 bit 13을 읽지 않는다. 어떤 키로도 새어나오지 않는다."""
    record = parse_classic_vital_14(_flags_record(bit13=True), "little")

    assert record["cuff"] == 1
    assert record["pos"] == 0
    assert "afib" not in record
    assert not any("batt" in k.lower() for k in record), sorted(record)


@pytest.mark.parametrize("afib", [0, 1])
@pytest.mark.parametrize("ihb", [0, 1])
@pytest.mark.parametrize("mov", [0, 1])
def test_afib_parser_reads_the_three_flags_independently(afib, ihb, mov):
    data = _flags_record(bit13=bool(afib), ihb=bool(ihb), mov=bool(mov))

    record = parse_classic_vital_14_afib(data, "little")

    assert (record["afib"], record["ihb"], record["mov"]) == (afib, ihb, mov)
    assert record["cuff"] == 1
    assert record["sys"] == 125


@pytest.mark.parametrize("model", ["HEM-7361T", "HEM-7155T", "HEM-7150T"])
def test_other_profiles_do_not_use_afib_parser(model):
    config = get_device_config(model)

    assert "afib" not in config.parse_record(_flags_record(bit13=True))


def test_afib_parser_exposes_possible_afib_flag():
    assert "possible_afib" in recorded_pressure_flags("classic_vital_14_afib")
    assert "possible_afib" not in recorded_pressure_flags("classic_vital_14")


@pytest.mark.parametrize(
    "model",
    [
        "BP5465",
        "HEM-7191T1",
        "HEM-7196T1",
        "HEM-7376T1",
        "HEM-7377T1",
        "HEM-7380T1",
        "HEM-7382T1-AZAZ",
    ],
)
@pytest.mark.parametrize("afib", [0, 1])
@pytest.mark.parametrize("low", [0, 1])
def test_afib_profiles_read_afib_and_low_battery_independently(model, afib, low):
    raw = bytearray(_flags_record(bit13=bool(afib), ihb=True, mov=True))
    raw[12] = low << 2

    record = get_device_config(model).parse_record(bytes(raw))

    assert record["afib"] == afib
    assert record["low_battery"] == low
    assert record["ihb"] == 1
    assert record["mov"] == 1


# HEM-7386T1 family stored records (#276): bytes 3..15 of the 16-byte slot.
_LOW_BATTERY_TAILS = {
    "flashing_1": ("1aea2c091a000094000401f700", True),
    "flashing_2": ("1a292ef5100000a50004012200", True),
    # Bit set although no warning was showing (#276).
    "no_warning": ("1a292d01130000960004013500", True),
    "clear_1": ("1a292df51e0000970000011200", False),
    "clear_2": ("1a2a2d47100000980000015700", False),
    "clear_3": ("1a2a2de51400009a0000010400", False),
    "clear_4": ("1a292eb3170000a7000001e200", False),
}


def _record_16(tail: str) -> bytes:
    return bytes([100, 80, 70]) + bytes.fromhex(tail)


@pytest.mark.parametrize(("tail", "low"), _LOW_BATTERY_TAILS.values())
def test_hem7386_family_reads_low_battery_from_byte_12_bit_2(tail, low):
    from custom_components.omron.omron_ble.devices import get_device_config

    raw = _record_16(tail)
    assert len(raw) == 16

    record = get_device_config("HEM-7386T1").parse_record(raw)

    assert record["low_battery"] == int(low)
    assert record["afib"] == 0
    assert record["sys"] == 125


@pytest.mark.parametrize(
    "model",
    [
        "HEM-7386T1",
        "HEM-7386T1-AJF3",
        "HEM-7388T1-AJF3",
        "HEM-7381T1-AZ",
        "HEM-7382T1",
        "HEM-7382T1-AZAZ",
    ],
)
def test_hem7386_family_models_share_the_parser(model):
    from custom_components.omron.omron_ble.devices import (
        RecordParser,
        get_device_config,
    )

    config = get_device_config(model)
    assert config.record_parser == RecordParser.CLASSIC_VITAL_14_AFIB
    assert config.reports_low_battery


def test_hem7386_family_needs_byte_12():
    from custom_components.omron.omron_ble.record_parsers import (
        parse_classic_vital_14_low_battery,
    )

    raw = _record_16(_LOW_BATTERY_TAILS["flashing_2"][0])

    assert "low_battery" not in parse_classic_vital_14_low_battery(raw[:12], "little")
    assert parse_classic_vital_14_low_battery(raw[:13], "little")["low_battery"] == 1
    assert "low_battery" not in parse_classic_vital_14_afib(raw[:12], "little")
    assert parse_classic_vital_14_afib(raw[:13], "little")["low_battery"] == 1


@pytest.mark.parametrize(
    "model",
    [
        "HEM-7150T",
        "HEM-7150T-CA",
        "HEM-7150T-Z",
        "HEM-7153T_ASH",
        "HEM-7156T",
        "HEM-7156T-A",
        "HEM-7156T-BR",
    ],
)
@pytest.mark.parametrize(("tail", "low"), _LOW_BATTERY_TAILS.values())
def test_hem7150_family_reads_low_battery_from_byte_12_bit_2(model, tail, low):
    """The HEM-7150T family (#334) reuses the 7386 bit; unconfirmed on hardware."""
    from custom_components.omron.omron_ble.devices import (
        RecordParser,
        get_device_config,
    )

    config = get_device_config(model)
    assert config.record_parser == RecordParser.CLASSIC_VITAL_14_LOW_BATTERY
    assert config.reports_low_battery

    record = config.parse_record(_record_16(tail))

    assert record["low_battery"] == int(low)


def test_low_battery_is_limited_to_the_afib_and_7150_profiles():
    from custom_components.omron.omron_ble.devices import CANONICAL_DEVICE_PROFILES

    supported = {
        model
        for model, config in CANONICAL_DEVICE_PROFILES.items()
        if config.reports_low_battery
    }
    assert supported == {
        "HEM-7150T",
        "HEM-7191T1",
        "HEM-7196T1",
        "HEM-7376T1",
        "HEM-7377T1",
        "HEM-7380T1",
        "HEM-7386T1",
    }
    # Siblings of the 7150T layout stay off until there is evidence. On the
    # HEM-7361T the same bit has another meaning.
    for model in ("HEM-7157T", "HEM-7151T", "HEM-7155T", "HEM-7361T"):
        assert not CANONICAL_DEVICE_PROFILES[model].reports_low_battery


def test_other_classic_vital_14_profiles_have_no_low_battery():
    from custom_components.omron.omron_ble.devices import (
        CANONICAL_DEVICE_PROFILES,
        RecordParser,
    )

    raw = _record_16(_LOW_BATTERY_TAILS["flashing_2"][0])
    profiles = [
        config
        for config in CANONICAL_DEVICE_PROFILES.values()
        if config.record_parser == RecordParser.CLASSIC_VITAL_14
    ]
    assert profiles
    for config in profiles:
        assert "low_battery" not in config.parse_record(raw), config.model
