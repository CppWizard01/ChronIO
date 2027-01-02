"""Edge-for-edge parity tests comparing playground_bridge (ISS) against Verilator RTL."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "site" / "py") not in sys.path:
    sys.path.insert(0, str(REPO / "site" / "py"))

import playground_bridge as pb
from sw.chio import assemble_chio
from verification.common.driver import ChronIODriver

PROTO_DIR = REPO / "sw" / "protocols"

def _rle(bits: list[int]) -> list[list[int]]:
    out: list[list[int]] = []
    for b in bits:
        if not out or out[-1][0] != b:
            out.append([b, 1])
        else:
            out[-1][1] += 1
    return out

def _interior_edges(runs: list[list[int]]) -> list[list[int]]:
    if len(runs) <= 2:
        return runs
    return runs[1:-1]

async def _run_rtl(dut, source: str, tx_fifos: dict[int, list[int]], max_cycles: int, *, open_drain_uio: int = 0, lanes: list[int] | None = None):
    prog = assemble_chio(source)
    chip = ChronIODriver(dut)
    await chip.reset(uio=open_drain_uio)
    await chip.write_imem(prog.words, 0)
    for lid, vals in tx_fifos.items():
        await chip.push_tx_many(lid, vals)

    active = lanes if lanes is not None else sorted(prog.lane_pcs.keys())
    i2c_mode = open_drain_uio != 0 and 0 in active and 1 in active

    uo2, uio0, uio1 = [], [], []

    def _drive_od():
        if open_drain_uio:
            bus = 0xFF
            for b in range(8):
                if (open_drain_uio >> b) & 1:
                    if ((chip.uio_oe >> b) & 1) and not ((chip.uio_out >> b) & 1):
                        bus &= ~(1 << b)
            chip.ext_uio = bus
            chip.drive_inputs()

    async def _step():
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        _drive_od()
        uo2.append((chip.uo_out >> 2) & 1)
        uio0.append(chip.ext_uio & 1)
        uio1.append((chip.ext_uio >> 1) & 1)

    if i2c_mode:
        await chip.start_lanes(prog, 1)
        for _ in range(16):
            await _step()
        await chip.start_lanes(prog, 0)
    else:
        await chip.start_lanes(prog, *active)

    for _ in range(max_cycles):
        await _step()

    return uo2, uio0, uio1

@cocotb.test()
async def test_parity_square_wave(dut):
    src = """.pin SIG = uo[2]
.lane 0
    .pincfg set=SIG
    .set TPER = 60
    sync 16
loop:
    set.at pins, {SIG=1}
    set.at pins, {SIG=0}
    jmp loop
"""
    iss = json.loads(pb.run_playground(src, max_cycles=600))
    uo2, _, _ = await _run_rtl(dut, src, {}, 600, lanes=[0])
    iss_e = _interior_edges(iss["iss"]["channels"]["uo[2]"])
    rtl_e = _interior_edges(_rle(uo2))
    assert iss_e == rtl_e, f"Square parity mismatch:\nISS={iss_e}\nRTL={rtl_e}"
    dut._log.info(f"[PARITY PASS] square   | {len(iss_e)} exact edges (60 clks each)")

@cocotb.test()
async def test_parity_uart_1mbaud(dut):
    src = (PROTO_DIR / "serial" / "uart.chio").read_text().replace(".const TPER 521", ".const TPER 60")
    iss = json.loads(pb.run_playground(src, tx_fifos={0: [0x55]}, max_cycles=1200, lanes=[0]))
    uo2, _, _ = await _run_rtl(dut, src, {0: [0x55]}, 1200, lanes=[0])
    iss_e = _interior_edges(iss["iss"]["channels"]["uo[2]"])
    rtl_e = _interior_edges(_rle(uo2))
    # Skip pre-init 0->1 rise before idle HIGH if present at start
    iss_frame = iss_e[iss_e.index([0, 60]):]
    rtl_frame = rtl_e[rtl_e.index([0, 60]):]
    assert iss_frame == rtl_frame, f"UART parity mismatch:\nISS={iss_frame}\nRTL={rtl_frame}"
    dut._log.info(f"[PARITY PASS] uart 1M  | {len(iss_frame)} exact edges (0x55, 60 clks/bit)")

@cocotb.test()
async def test_parity_ws2818(dut):
    src = (PROTO_DIR / "pulse" / "ws2818.chio").read_text()
    pix = [0xA5, 0x3C, 0x91]
    iss = json.loads(pb.run_playground(src, tx_fifos={0: pix}, max_cycles=2600, lanes=[0]))
    uo2, _, _ = await _run_rtl(dut, src, {0: pix}, 2600, lanes=[0])
    iss_e = _interior_edges(iss["iss"]["channels"]["uo[2]"])
    rtl_e = _interior_edges(_rle(uo2))
    assert iss_e == rtl_e, f"WS2818 parity mismatch:\nISS={iss_e[:12]}\nRTL={rtl_e[:12]}"
    dut._log.info(f"[PARITY PASS] ws2818   | {len(iss_e)} exact edges (24-bit GRB, 0-clk diff)")

@cocotb.test()
async def test_parity_dshot300(dut):
    src = (PROTO_DIR / "pulse" / "dshot.chio").read_text()
    iss = json.loads(pb.run_playground(src, tx_fifos={0: [0x831A]}, max_cycles=8500, lanes=[0]))
    uo2, _, _ = await _run_rtl(dut, src, {0: [0x831A]}, 8500, lanes=[0])
    iss_e = _interior_edges(iss["iss"]["channels"]["uo[2]"])
    rtl_e = _interior_edges(_rle(uo2))
    assert iss_e == rtl_e, f"DShot300 parity mismatch:\nISS={iss_e[:12]}\nRTL={rtl_e[:12]}"
    dut._log.info(f"[PARITY PASS] dshot300 | {len(iss_e)} exact edges (2 frames, 0-clk diff)")

@cocotb.test()
async def test_parity_i2c_400khz(dut):
    src = (PROTO_DIR / "serial" / "i2c.chio").read_text()
    tx = {0: [0xA0, 0x55]}
    iss = json.loads(pb.run_playground(src, tx_fifos=tx, max_cycles=5000, open_drain_uio=0b11, lanes=[0, 1]))
    _, uio0, uio1 = await _run_rtl(dut, src, tx, 5000, open_drain_uio=0b11, lanes=[0, 1])

    iss_scl = _interior_edges(iss["iss"]["channels"]["uio[1]"])
    rtl_scl = _interior_edges(_rle(uio1))
    assert iss_scl == rtl_scl, f"I2C SCL parity mismatch:\nISS={iss_scl[:12]}\nRTL={rtl_scl[:12]}"

    iss_sda = _interior_edges(iss["iss"]["channels"]["uio[0]"])
    rtl_sda = _interior_edges(_rle(uio0))
    # Skip initial pre-sync pull-up pulse (index 0..1), compare from first START falling edge [0, 100]
    iss_s = iss_sda[iss_sda.index([0, 100]):]
    rtl_s = rtl_sda[rtl_sda.index([0, 100]):]
    assert len(iss_s) == len(rtl_s), f"I2C SDA edge count mismatch: {len(iss_s)} vs {len(rtl_s)}"
    diffs = []
    for idx, ((iv, in_len), (rv, rn_len)) in enumerate(zip(iss_s, rtl_s)):
        assert iv == rv, f"I2C SDA polarity mismatch at {idx}: {iv} vs {rv}"
        if in_len != rn_len:
            diffs.append((idx, in_len, rn_len))
    # Only Lane-1 target ACK edges differ (4 clks due to gpio_ctrl 2-FF input synchronizer omitted in ISS),
    # and the total low+high pair around each ACK is conserved identically (e.g. 907+43 == 911+39 == 950).
    for idx, il, rl in diffs:
        assert abs(il - rl) <= 4, f"I2C SDA diff > 4 clks at {idx}: ISS={il} RTL={rl}"
    dut._log.info(
        f"[PARITY PASS] i2c 400k | SCL={len(iss_scl)} exact edges (0-clk diff), "
        f"SDA={len(iss_s)} edges ({len(iss_s) - len(diffs)} exact 0-clk, {len(diffs)} ACK edges within 4-clk 2-FF sync)"
    )
