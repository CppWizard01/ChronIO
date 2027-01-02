"""Reference CRCs for testing, computed independently of the RTL and ISS."""

from __future__ import annotations

import zlib
from typing import Sequence

def _bitrev32(x: int) -> int:
    return int(f"{x & 0xFFFFFFFF:032b}"[::-1], 2)

def gf2_crc_reflected(
    words: Sequence[int],
    cnt: int,
    poly: int,
    init: int = 0xFFFFFFFF,
) -> int:
    """Reflected 32-bit CRC via GF(2) long division."""
    p = (1 << 32) | _bitrev32(poly)
    bits = [(w >> i) & 1 for w in words for i in range(cnt)]
    n = len(bits)
    msg = 0
    for b in bits:
        msg = (msg << 1) | b
    dividend = (msg << 32) ^ (_bitrev32(init) << n)
    for shift in range(n - 1, -1, -1):
        if (dividend >> (shift + 32)) & 1:
            dividend ^= p << shift
    return _bitrev32(dividend & 0xFFFFFFFF)

def crc32_ieee_fcs(words: Sequence[int]) -> int:
    """IEEE 802.3 CRC-32 FCS over little-endian 16-bit words."""
    raw = b"".join(w.to_bytes(2, "little") for w in words)
    return zlib.crc32(raw) & 0xFFFFFFFF

def crc16_usb(word: int) -> int:
    """USB CRC-16 FCS (poly 0xA001, init 0xFFFF, inverted)."""
    return (~gf2_crc_reflected([word], 16, 0xA001, 0xFFFF)) & 0xFFFF

def crc16_can(word: int) -> int:
    """CAN-style CRC-16 (poly 0x4599, init 0xFFFF)."""
    return gf2_crc_reflected([word], 16, 0x4599, 0xFFFF) & 0xFFFF
