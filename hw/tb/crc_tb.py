import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sw.chronio_iss import MASK32, crc32_step


def _clear_inputs(dut) -> None:
    dut.feed_en.value = 0
    dut.feed_data.value = 0
    dut.feed_cnt.value = 0
    dut.crc_lo_we.value = 0
    dut.crc_hi_we.value = 0
    dut.poly_lo_we.value = 0
    dut.poly_hi_we.value = 0
    dut.exp_lo_we.value = 0
    dut.exp_hi_we.value = 0
    dut.sfr_din.value = 0
    dut.rst_en.value = 0
    dut.rst_zero.value = 0
    dut.chk_en.value = 0


def _crc_val(dut) -> int:
    return ((int(dut.crc_hi.value) & 0xFFFF) << 16) | (int(dut.crc_lo.value) & 0xFFFF)


async def _write_sfr(dut, we_name: str, val: int) -> None:
    dut.sfr_din.value = val & 0xFFFF
    getattr(dut, we_name).value = 1
    await RisingEdge(dut.clk)
    getattr(dut, we_name).value = 0
    await Timer(1, unit="ns")


async def _reset_crc(dut, zero: bool, crc32: bool) -> None:
    dut.crc32.value = int(crc32)
    dut.rst_en.value = 1
    dut.rst_zero.value = int(zero)
    await RisingEdge(dut.clk)
    dut.rst_en.value = 0
    dut.rst_zero.value = 0
    await Timer(1, unit="ns")


async def _feed_barrel_slot(dut, data16: int, cnt: int) -> None:
    """Drive 1-cycle feed_en at cycle T and wait 3 clocks (cycle T+3, barrel ID boundary)."""
    dut.feed_en.value = 1
    dut.feed_data.value = data16 & 0xFFFF
    dut.feed_cnt.value = cnt
    await RisingEdge(dut.clk)
    dut.feed_en.value = 0
    dut.feed_data.value = 0
    dut.feed_cnt.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")


@cocotb.test()
async def crc_tb(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    _clear_inputs(dut)
    dut.crc32.value = 0
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.rst.value = 0
    await Timer(1, unit="ns")
    assert _crc_val(dut) == 0xFFFFFFFF

    # 1. Reset modes across crc32 x rst_zero
    await _reset_crc(dut, zero=False, crc32=False)
    assert _crc_val(dut) == 0x0000FFFF
    await _reset_crc(dut, zero=False, crc32=True)
    assert _crc_val(dut) == 0xFFFFFFFF
    await _reset_crc(dut, zero=True, crc32=True)
    assert _crc_val(dut) == 0x00000000

    # 2. Exhaustive width sweep 1..16 across multiple polynomials (back-to-back every 4 clocks)
    rng = random.Random(0xC0CC1632)
    polys = [0x00008408, 0x0000A001, 0xEDB88320, 0x82F63B78]
    for poly in polys:
        await _write_sfr(dut, "poly_lo_we", poly & 0xFFFF)
        await _write_sfr(dut, "poly_hi_we", poly >> 16)
        assert int(dut.poly_lo.value) == (poly & 0xFFFF)
        assert int(dut.poly_hi.value) == (poly >> 16)

        is_32 = (poly >> 16) != 0
        await _reset_crc(dut, zero=False, crc32=is_32)
        ref_crc = 0xFFFFFFFF if is_32 else 0x0000FFFF

        for cnt in range(1, 17):
            for _ in range(3):
                data = rng.getrandbits(16)
                await _feed_barrel_slot(dut, data, cnt)
                for k in range(cnt):
                    ref_crc = crc32_step(ref_crc, (data >> k) & 1, poly)
                got = _crc_val(dut)
                assert got == ref_crc, (
                    f"poly={poly:#010x} cnt={cnt} data={data:#06x}: exp={ref_crc:#010x}, got={got:#010x}"
                )
                # Advance 1 more clock to match exact 4-clock barrel slot cadence
                await RisingEdge(dut.clk)

    # 3. Direct CRCL/CRCH write + 16-bit chk_en (pass & fail)
    dut.crc32.value = 0
    await _write_sfr(dut, "poly_lo_we", 0x8408)
    await _write_sfr(dut, "poly_hi_we", 0x0000)
    await _reset_crc(dut, zero=False, crc32=False)
    ref16 = 0x0000FFFF
    await _feed_barrel_slot(dut, 0x1234, 16)
    for k in range(16):
        ref16 = crc32_step(ref16, (0x1234 >> k) & 1, 0x8408)
    await _write_sfr(dut, "exp_lo_we", ref16 & 0xFFFF)
    await _write_sfr(dut, "exp_hi_we", 0xBEEF)  # upper half ignored when crc32=0
    dut.chk_en.value = 1
    await RisingEdge(dut.clk)
    dut.chk_en.value = 0
    await Timer(1, unit="ns")
    assert int(dut.crc_match.value) == 1
    assert int(dut.crc_ok.value) == 1

    await _write_sfr(dut, "exp_lo_we", (ref16 ^ 1) & 0xFFFF)
    dut.chk_en.value = 1
    await RisingEdge(dut.clk)
    dut.chk_en.value = 0
    await Timer(1, unit="ns")
    assert int(dut.crc_match.value) == 0
    assert int(dut.crc_ok.value) == 0

    # 4. 32-bit IEEE 802.3 FCS residue check via firmware-loaded CRCCHKH:CRCCHKL
    poly32 = 0xEDB88320
    words = [0x1234, 0xABCD, 0x55AA]
    c32 = 0xFFFFFFFF
    for w in words:
        for k in range(16):
            c32 = crc32_step(c32, (w >> k) & 1, poly32)
    fcs = c32 ^ MASK32
    stream = words + [fcs & 0xFFFF, fcs >> 16]

    await _write_sfr(dut, "poly_lo_we", poly32 & 0xFFFF)
    await _write_sfr(dut, "poly_hi_we", poly32 >> 16)
    await _write_sfr(dut, "exp_lo_we", 0x20E3)
    await _write_sfr(dut, "exp_hi_we", 0xDEBB)
    await _reset_crc(dut, zero=False, crc32=True)
    for w in stream:
        await _feed_barrel_slot(dut, w, 16)
        await RisingEdge(dut.clk)
    assert _crc_val(dut) == 0xDEBB20E3
    dut.chk_en.value = 1
    await RisingEdge(dut.clk)
    dut.chk_en.value = 0
    await Timer(1, unit="ns")
    assert int(dut.crc_match.value) == 1
    assert int(dut.crc_ok.value) == 1
