"""Debug and programming interface tests (JTAG, SWD, SWIM, UPDI)."""

from __future__ import annotations

import re

import cocotb

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import (
    JtagTap,
    SwdTarget,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_jtag,
    golden_swd,
)
from verification.protocols.sigrok import (
    CLK_HZ,
    DEBUG_DIR,
    bit,
    capture_fixed,
    capture_pins,
    pack,
    run_sigrok,
    setup_proto,
)

async def setup_proto_ext_frozen(dut, filename: str, *, replace=None, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=DEBUG_DIR, check_frozen=True, replace=replace, **reset_kw)

@cocotb.test()
async def test_jtag(dut):
    ir, idcode = 0x1, 0x1BA00477
    exp = golden_jtag(ir, idcode)

    chip, prog = await setup_proto(dut, "jtag.chio", prog_dir=DEBUG_DIR)
    await chip.push_tx(0, ir)

    jtag_tap = JtagTap(idcode=idcode)
    with chip.with_hook(jtag_tap):
        await chip.start_lanes(prog, 0)
        lo, hi = await chip.pop_rx_many(0, 2, label="jtag idcode")

    actual = {"ir": jtag_tap.captured_ir, "idcode": (hi << 16) | lo}
    compare_and_report(
        dut._log, "JTAG TAP", exp, actual,
        f"IR={actual['ir']:#x}, IDCODE={actual['idcode']:#010x}",
    )

@cocotb.test()
async def test_sigrok_jtag(dut):
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 4), bit(c.uo_out, 2), bit(c.ext_ui, 3)),
        pre=[pack(0, 1, 0, 0)] * 16,
        post=[pack(0, 1, 0, 0)] * 16,
    ) as cap:
        await test_jtag.func(dut)
    out = run_sigrok(cap, 4, "jtag:tck=0:tms=1:tdi=2:tdo=3")
    assert "SHIFT-IR" in out.upper() and "SHIFT-DR" in out.upper()
    assert "0001" in out and f"{0x1BA00477:032b}" in out
    dut._log.info("[PASS] sigrok JTAG TAP                 | SHIFT-IR=0001, SHIFT-DR=0x1ba00477")

@cocotb.test()
async def test_swd(dut):
    cmd, dpidr = 0x2, 0x2BA01477
    exp = golden_swd(cmd, dpidr)

    chip, prog = await setup_proto(dut, "swd.chio", prog_dir=DEBUG_DIR, uio=0b01)
    await chip.push_tx(0, cmd)

    swd_target = SwdTarget(dpidr=dpidr)
    with chip.with_hook(swd_target):
        await chip.start_lanes(prog, 0)
        ack, lo, hi, par_ok = await chip.pop_rx_many(0, 4, label="swd word")

    actual = {"req_header": swd_target.req_header, "ack": ack, "dpidr": (hi << 16) | lo, "par_ok": par_ok}
    compare_and_report(
        dut._log, "ARM SWD", exp, actual,
        f"hdr={actual['req_header']:#04x}, ACK={ack:#b}, DPIDR={actual['dpidr']:#010x}",
    )

@cocotb.test()
async def test_sigrok_swd(dut):
    with capture_pins(
        lambda c: pack(
            bit(c.uio_out, 1),
            bit(c.uio_out, 0) if (c.uio_oe & 1) else bit(c.ext_uio, 0),
        ),
        pre=[pack(0, 1)] * 16,
        post=[pack(0, 1)] * 16,
    ) as cap:
        await test_swd.func(dut)
    out = run_sigrok(cap, 2, "swd:swclk=0:swdio=1")
    assert "OK" in out.upper() and "2BA01477" in out.upper()
    dut._log.info("[PASS] sigrok ARM SWD                  | ACK=OK, DPIDR=0x2ba01477")

def swim_sym_word(val: int, nbits: int) -> int:
    par = bin(val).count("1") & 1
    if nbits == 6:
        frame = (0 << 5) | ((val & 0x7) << 2) | (par << 1) | 1
    else:
        frame = (0 << 10) | ((val & 0xFF) << 2) | (par << 1) | 1
    return (frame << (16 - nbits)) & 0xFFFF

def decode_swim_spec(samples: bytes | bytearray, samplerate: int) -> dict:
    """STM8 SWIM decoder (libsigrokdecode 0.5.3 swim/pd.py:116 crashes before decode)."""
    edges = [i for i in range(1, len(samples)) if samples[i] != samples[i - 1]]
    assert len(edges) >= 4, "SWIM trace has too few edges"
    sync_fall = edges[0]
    sync_rise = edges[1]
    assert samples[sync_fall] == 0 and samples[sync_rise] == 1, "SWIM must start with low sync frame"
    sync_us = (sync_rise - sync_fall) * 1e6 / samplerate
    assert 7.2 <= sync_us <= 35.6, f"SWIM sync frame out of range: {sync_us:.2f} us"

    bits_raw = []
    i = 2
    while i + 1 < len(edges):
        f_start = edges[i]
        r_mid = edges[i + 1]
        assert samples[f_start] == 0 and samples[r_mid] == 1
        lo = r_mid - f_start
        next_f = edges[i + 2] if i + 2 < len(edges) else len(samples)
        hi = next_f - r_mid
        if hi > lo * 4:
            val = 1
        else:
            val = 0 if lo >= hi else 1
        bits_raw.append(val)
        i += 2

    def take_sym(pos: int, data_len: int) -> tuple[int, int]:
        sym = bits_raw[pos:pos + data_len + 3]
        assert len(sym) == data_len + 3, f"SWIM truncated symbol at {pos}: {sym}"
        start, data, par, ack = sym[0], sym[1:1 + data_len], sym[1 + data_len], sym[2 + data_len]
        assert start == 0, f"SWIM expected host start=0 at {pos}"
        assert (sum(data) & 1) == par, f"SWIM parity error at {pos}: {data} par={par}"
        assert ack == 1, f"SWIM expected ACK=1 at {pos}"
        val = 0
        for b in data:
            val = (val << 1) | b
        return val, pos + data_len + 3

    pos = 0
    cmd, pos = take_sym(pos, 3)
    nbytes, pos = take_sym(pos, 8)
    addr_e, pos = take_sym(pos, 8)
    addr_h, pos = take_sym(pos, 8)
    addr_l, pos = take_sym(pos, 8)
    data_bytes = []
    for _ in range(nbytes):
        db, pos = take_sym(pos, 8)
        data_bytes.append(db)
    return {
        "sync_us": sync_us,
        "cmd": cmd,
        "nbytes": nbytes,
        "addr": (addr_e << 16) | (addr_h << 8) | addr_l,
        "data": data_bytes,
    }

@cocotb.test()
async def test_ext_swim(dut):
    words = [
        swim_sym_word(0x02, 6),   # WOTF
        swim_sym_word(0x01, 11),  # N = 1
        swim_sym_word(0x00, 11),  # @E
        swim_sym_word(0x50, 11),  # @H
        swim_sym_word(0x00, 11),  # @L
        swim_sym_word(0xA5, 11),  # data
    ]
    chip, prog = await setup_proto_ext_frozen(dut, "swim.chio")
    await chip.push_tx_many(0, words)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=1, n_samples=18_000, pre=[], post=[1] * 64,
    )
    first_one = cap.find(1)
    assert first_one >= 0, "SWIM line never idled high"
    decoded = decode_swim_spec(cap[first_one:], CLK_HZ)
    assert decoded["cmd"] == 0x02, f"SWIM expected WOTF (0x02): {decoded}"
    assert decoded["nbytes"] == 1 and decoded["addr"] == 0x005000 and decoded["data"] == [0xA5], f"SWIM mismatch: {decoded}"
    dut._log.info(
        f"[PASS] ext swim                   | WOTF sync={decoded['sync_us']:.2f}us "
        f"0x{decoded['addr']:06X} <- {[f'{b:#04x}' for b in decoded['data']]} (spec decoder; sigrok 0.5.3 swim bug)"
    )

@cocotb.test()
async def test_ext_updi(dut):
    tx_bytes = [0x55, 0x44, 0x00, 0x04, 0xA5]
    chip, prog = await setup_proto_ext_frozen(dut, "updi.chio")
    await chip.push_tx_many(0, tx_bytes)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=10, n_samples=3_800, pre=[], post=[1] * 100,
    )
    first_one = cap.find(1)
    assert first_one >= 0, "UPDI line never idled high"
    out = run_sigrok(cap[first_one:], 1, "uart:tx=0:baudrate=115200:data_bits=8:parity=even:stop_bits=2", samplerate=6_000_000)
    assert "Parity error" not in out and "Frame error" not in out, f"UPDI error:\n{out}"
    got = [int(h, 16) for h in re.findall(r"uart-\d+:\s*([0-9A-Fa-f]{2})\b", out)]
    assert got == tx_bytes, f"UPDI mismatch: got={[hex(x) for x in got]} exp={[hex(x) for x in tx_bytes]}\n{out}"
    dut._log.info(f"[PASS] ext updi                   | 115.2k 8E2 HW-par {[f'{x:02X}' for x in got]}")
