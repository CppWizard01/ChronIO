"""Check-vector tests for the reference CRC helpers."""

from __future__ import annotations

import zlib

from verification.common.crc import (
    crc16_can,
    crc16_usb,
    crc32_ieee_fcs,
    gf2_crc_reflected,
)

def test_ieee_crc32_check_vector():
    raw = b"123456789"
    got = (~gf2_crc_reflected(list(raw), 8, 0xEDB88320, 0xFFFFFFFF)) & 0xFFFFFFFF
    assert got == 0xCBF43926
    assert got == (zlib.crc32(raw) & 0xFFFFFFFF)

def test_ieee_crc32_fcs_and_residue():
    words = [0x1234, 0xABCD, 0x55AA]
    raw = b"".join(w.to_bytes(2, "little") for w in words)
    fcs = crc32_ieee_fcs(words)
    assert fcs == (zlib.crc32(raw) & 0xFFFFFFFF)
    assert fcs == ((~gf2_crc_reflected(words, 16, 0xEDB88320, 0xFFFFFFFF)) & 0xFFFFFFFF)
    # Appending FCS yields the IEEE 802.3 residue before final inversion.
    residue = gf2_crc_reflected(words + [fcs & 0xFFFF, fcs >> 16], 16, 0xEDB88320, 0xFFFFFFFF)
    assert residue == 0xDEBB20E3

def test_usb_crc16_check_vector_and_residue():
    raw = b"123456789"
    modbus_crc = gf2_crc_reflected(list(raw), 8, 0xA001, 0xFFFF)
    assert modbus_crc == 0x4B37
    assert ((~modbus_crc) & 0xFFFF) == 0xB4C8

    for word in (0xA5FF, 0xFFFF, 0x0000, 0x1234):
        fcs = crc16_usb(word)
        residue = gf2_crc_reflected([word, fcs], 16, 0xA001, 0xFFFF)
        assert residue == 0xB001

def test_can_crc16_matches_zero_residue_property():
    for word in (0xFC1F, 0x0000, 0xFFFF, 0x5AA5):
        crc = crc16_can(word)
        residue = gf2_crc_reflected([word, crc], 16, 0x4599, 0xFFFF)
        assert residue == 0x0000
