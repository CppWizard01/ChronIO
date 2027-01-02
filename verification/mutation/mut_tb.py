"""Multi-mutant cocotb testbench for mcy, driving dut.mutsel over input.txt."""

from __future__ import annotations

import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import SimTimeoutError, with_timeout

from sw.chio import assemble_file
from sw.chronio_iss import ChronIOISS
from verification.common.driver import ChronIODriver
from verification.random.driver import CrvDriver
from verification.random.interface import ChronIOInterface
from verification.protocols import (
    test_audio as paudio,
    test_concurrent as pconc,
    test_control as pctrl,
    test_debug as pdbg,
    test_network as pnet,
    test_pulse as ppulse,
    test_serial as pser,
)
import crv_tb

PROGS = Path(__file__).resolve().parent / "programs"
STRESS_CHIO = PROGS / "lanes23_stress.chio"
MATRIX_CHIO = PROGS / "full_matrix.chio"
KILLER_CHIO = PROGS / "survivor_killer.chio"
_MATRIX_L1_TX = (0x907E, 0x5AA5)
_STRESS_L0_TX = (0x907E, 0x5AA5)
_STRESS_L2_TX = (0xA55A, 0x5AA5, 0xFF01, 0x00FE)
_STRESS_L3_TX = (0x1234, 0xEDCB, 0x8001, 0x7FFE)
_STRESS_HIGH_WORDS = [
    0x12345678, 0x9ABCDEF0, 0xA5A55A5A, 0x5A5AA5A5,
    0x00000000, 0xFFFFFFFF, 0xDEADBEEF, 0xCAFEBABE,
]
_STRESS_CACHE = None
_MATRIX_CACHE = None
_KILLER_CACHE = None

def _unwrap(obj):
    if hasattr(obj, "test_template"):
        obj = obj.test_template
    return getattr(obj, "func", obj)

def _get_stress_reference():
    global _STRESS_CACHE
    if _STRESS_CACHE is not None:
        return _STRESS_CACHE
    prog = assemble_file(STRESS_CHIO)
    iss = ChronIOISS()
    iss.load(prog.words)
    for w in _STRESS_L0_TX:
        iss.push_tx(0, w)
    for w in _STRESS_L2_TX:
        iss.push_tx(2, w)
    for w in _STRESS_L3_TX:
        iss.push_tx(3, w)
    for l in (1, 2, 3, 0):
        iss.enable_lane(l, prog.lane_pcs[l])
    for _ in range(20000):
        uo, uo_o, uo_e = iss.get_outputs()
        iss.set_inputs(((uo >> 2) & 1) << 3, (uo_o & uo_e) | (0xFF & ~uo_e))
        iss.step_cycle()
        if all(ln.halted for ln in iss.lanes):
            break
    assert all(ln.halted for ln in iss.lanes), "lanes23_stress.chio did not halt on ISS"
    assert not any(ln.late for ln in iss.lanes), "lanes23_stress.chio tripped LATE on ISS"
    exp_rx = [list(ln.rx_fifo) for ln in iss.lanes]
    _STRESS_CACHE = (prog, exp_rx)
    return _STRESS_CACHE

async def test_lanes23_and_link_stress(dut):
    prog, exp_rx = _get_stress_reference()
    drv = CrvDriver(dut, ChronIOInterface(dut))
    chip = drv.chip
    await chip.reset()
    await drv.write_imem(prog.words, 0)

    await drv.write_imem(_STRESS_HIGH_WORDS, addr=0x3F0)
    rb = await drv.read_imem(0x3F0, len(_STRESS_HIGH_WORDS))
    assert rb == _STRESS_HIGH_WORDS, f"READ_IMEM mismatch at 0x3F0: {rb} != {_STRESS_HIGH_WORDS}"

    for w in _STRESS_L0_TX:
        await chip.push_tx(0, w)
    for w in _STRESS_L2_TX:
        await chip.push_tx(2, w)
    for w in _STRESS_L3_TX:
        await chip.push_tx(3, w)

    seen_oe_hi = 0
    seen_out_hi = 0
    seen_out_lo = 0
    saw_irq = False

    def wire(c: ChronIODriver) -> None:
        nonlocal seen_oe_hi, seen_out_hi, seen_out_lo, saw_irq
        uo, oe, out = c.uo_out, c.uio_oe, c.uio_out
        c.ext_ui = ((uo >> 2) & 1) << 3  # keep ui[7]=0 for L2 wait.tmo
        c.ext_uio = (out & oe) | (0xFF & ~oe)
        seen_oe_hi |= oe
        seen_out_hi |= out & oe
        seen_out_lo |= (~out) & oe
        if (uo >> 1) & 1:
            saw_irq = True

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 1, 2, 3, 0)
        got = [
            await chip.pop_rx_many(l, len(exp_rx[l]), max_polls=300, step=16, label=f"stress_L{l}")
            for l in range(4)
        ]
        await drv.read_status()
        await chip.tick(4)
        irq_after_clear = (chip.uo_out >> 1) & 1

    for l in range(4):
        assert got[l] == exp_rx[l], (
            f"lanes23_stress L{l} mismatch: {[hex(x) for x in got[l]]} != {[hex(x) for x in exp_rx[l]]}"
        )
    assert got[2][1] == 0 and got[3][1] == 0, f"LATE set: L2={got[2][1]}, L3={got[3][1]}"
    assert seen_oe_hi == 0xFF, f"uio_oe did not hit all bits: {seen_oe_hi:#04x}"
    assert seen_out_hi == 0xFF, f"uio_out did not hit all 1s: {seen_out_hi:#04x}"
    assert seen_out_lo == 0xFF, f"uio_out did not hit all 0s: {seen_out_lo:#04x}"
    assert saw_irq, "L3 IRQ did not assert uo[1]"
    assert irq_after_clear == 0, "READ_STATUS did not clear host IRQ on uo[1]"

def _get_matrix_reference():
    global _MATRIX_CACHE
    if _MATRIX_CACHE is not None:
        return _MATRIX_CACHE
    prog = assemble_file(MATRIX_CHIO)
    iss = ChronIOISS()
    iss.load(prog.words)
    for w in _MATRIX_L1_TX:
        iss.push_tx(1, w)
    for l in (0, 1, 2, 3):
        iss.enable_lane(l, prog.lane_pcs[l])
    for _ in range(30000):
        uo, uo_o, uo_e = iss.get_outputs()
        iss.set_inputs(((uo >> 3) & 1) << 4, (uo_o & uo_e) | (0xFF & ~uo_e))
        iss.step_cycle()
        if all(ln.halted for ln in iss.lanes):
            break
    assert all(ln.halted for ln in iss.lanes), "full_matrix.chio did not halt on ISS"
    assert not any(ln.late for ln in iss.lanes), "full_matrix.chio tripped LATE on ISS"
    exp_rx = [list(ln.rx_fifo) for ln in iss.lanes]
    _MATRIX_CACHE = (prog, exp_rx)
    return _MATRIX_CACHE

async def test_full_matrix(dut):
    prog, exp_rx = _get_matrix_reference()
    drv = CrvDriver(dut, ChronIOInterface(dut))
    chip = drv.chip
    await chip.reset()
    await drv.write_imem(prog.words, 0)
    for w in _MATRIX_L1_TX:
        await drv.push_tx(1, w)
    # Place TIME in [0x8800, 0xD000] after write_imem so TSTAMP bit 15 is 1 on all lanes.
    cur = chip.cycle & 0xFFFF
    if cur < 0x8800:
        await chip.tick(0x8800 - cur)
    elif cur > 0xD000:
        await chip.tick((0x10000 - cur) + 0x8800)

    def wire(c: ChronIODriver) -> None:
        uo, oe, out = c.uo_out, c.uio_oe, c.uio_out
        c.ext_ui = ((uo >> 3) & 1) << 4  # uo[3] -> ui[4], keep ui[6:7]=0
        c.ext_uio = (out & oe) | (0xFF & ~oe)

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 0, 1, 2, 3)
        # Wait for L0 halt before popping so its RX_LVL polling sees all 3 link words.
        assert await drv.wait_lane_halt(0, max_polls=400, step=32), "full_matrix L0 halt timeout"
        got = [
            await chip.pop_rx_many(l, len(exp_rx[l]), max_polls=500, step=16, label=f"matrix_L{l}")
            for l in range(4)
        ]

    # L0: [miller0, miller1, stuff_word, checksum, tstamp_raw, late_bit]
    assert got[0][:4] == exp_rx[0][:4], (
        f"full_matrix L0 mismatch: {[hex(x) for x in got[0][:4]]} != {[hex(x) for x in exp_rx[0][:4]]}"
    )
    assert (got[0][4] & 0x8000) != 0, f"full_matrix L0 TSTAMP MSB=0: {got[0][4]:#06x}"
    assert got[0][5] == 0, f"full_matrix L0 LATE set: {got[0][5]:#06x}"

    # L1..L3: [checksum, tstamp_raw, late_bit]
    for l in (1, 2, 3):
        assert got[l][0] == exp_rx[l][0], (
            f"full_matrix L{l} checksum mismatch: {got[l][0]:#06x} != {exp_rx[l][0]:#06x}"
        )
        assert (got[l][1] & 0x8000) != 0, f"full_matrix L{l} TSTAMP MSB=0: {got[l][1]:#06x}"
        assert got[l][2] == 0, f"full_matrix L{l} LATE set: {got[l][2]:#06x}"

def _get_killer_reference():
    global _KILLER_CACHE
    if _KILLER_CACHE is not None:
        return _KILLER_CACHE
    prog = assemble_file(KILLER_CHIO)
    iss = ChronIOISS()
    iss.load(prog.words)
    for l in (1, 2, 3, 0):
        iss.enable_lane(l, prog.lane_pcs[l])
    for _ in range(60000):
        iss.step_cycle()
        if all(ln.halted for ln in iss.lanes):
            break
    assert all(ln.halted for ln in iss.lanes), "survivor_killer.chio did not halt on ISS"
    exp_rx = [list(ln.rx_fifo) for ln in iss.lanes]
    _KILLER_CACHE = (prog, exp_rx)
    return _KILLER_CACHE

async def test_survivor_killer(dut):
    prog, exp_rx = _get_killer_reference()
    drv = CrvDriver(dut, ChronIOInterface(dut))
    chip = drv.chip
    await chip.reset()
    await drv.write_imem(prog.words, 0)

    seen_oe_hi = 0
    seen_out_hi = 0
    seen_out_lo = 0

    def wire(c: ChronIODriver) -> None:
        nonlocal seen_oe_hi, seen_out_hi, seen_out_lo
        oe, out = c.uio_oe, c.uio_out
        seen_oe_hi |= oe
        seen_out_hi |= out & oe
        seen_out_lo |= (~out) & oe

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 1, 2, 3, 0)
        got = [
            await chip.pop_rx_many(l, len(exp_rx[l]), max_polls=600, step=32, label=f"killer_L{l}")
            for l in range(4)
        ]

    for l in range(4):
        assert got[l] == exp_rx[l], (
            f"survivor_killer L{l} mismatch: {[hex(x) for x in got[l]]} != {[hex(x) for x in exp_rx[l]]}"
        )
    assert seen_oe_hi == 0xFF, f"survivor_killer uio_oe did not hit all bits: {seen_oe_hi:#04x}"
    assert seen_out_hi == 0xFF, f"survivor_killer uio_out did not hit all 1s: {seen_out_hi:#04x}"
    assert seen_out_lo == 0xFF, f"survivor_killer uio_out did not hit all 0s: {seen_out_lo:#04x}"

def _read_mutations(path: Path) -> list[tuple[int, str]]:
    muts: list[tuple[int, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        idx_s, desc = line.split(None, 1)
        muts.append((int(idx_s), desc))
    return muts

def _tier_checks(tier: str):
    if tier == "t1":
        return 8, [
            ("read_id", None, lambda d: _unwrap(pser.test_read_id)(d)),
            ("lanes23_stress", None, test_lanes23_and_link_stress),
            ("full_matrix", None, test_full_matrix),
            ("uart_1mbaud", None, lambda d: _unwrap(pser.test_uart_1mbaud)(d)),
            ("spi_mode0", None, lambda d: _unwrap(pser.test_spi_ctrl_and_target)(d, 0)),
            ("i2c_400khz", None, lambda d: _unwrap(pser.test_i2c_400khz_ctrl_and_target)(d)),
            ("crv_datapath", "1", lambda d: _unwrap(crv_tb.test_crv_datapath_isa)(d)),
            ("crv_ctrl_flow", "1", lambda d: _unwrap(crv_tb.test_crv_control_flow)(d)),
        ]
    if tier == "t2":
        return 25, [
            ("survivor_killer", None, test_survivor_killer),
            ("crv_isa_closure", None, lambda d: _unwrap(crv_tb.test_crv_isa_closure)(d)),
            ("lanes23_stress", None, test_lanes23_and_link_stress),
            ("full_matrix", None, test_full_matrix),
            ("usart", None, lambda d: _unwrap(pser.test_usart)(d)),
            ("i2s", None, lambda d: _unwrap(paudio.test_i2s)(d)),
            ("ws2818", None, lambda d: _unwrap(ppulse.test_ws2818)(d)),
            ("usb_fs", None, lambda d: _unwrap(pnet.test_usb_fs_12mbps)(d)),
            ("nes", None, lambda d: _unwrap(pctrl.test_nes)(d)),
            ("ethernet_10mbps", None, lambda d: _unwrap(pnet.test_ethernet_10base_t_10mbps)(d)),
            ("usb_ls", None, lambda d: _unwrap(pnet.test_usb_ls_1p5mbps)(d)),
            ("can_1mbps", None, lambda d: _unwrap(pnet.test_can_1mbps)(d)),
            ("spi_mode1", None, lambda d: _unwrap(pser.test_spi_ctrl_and_target)(d, 1)),
            ("spi_mode2", None, lambda d: _unwrap(pser.test_spi_ctrl_and_target)(d, 2)),
            ("spi_mode3", None, lambda d: _unwrap(pser.test_spi_ctrl_and_target)(d, 3)),
            ("jtag", None, lambda d: _unwrap(pdbg.test_jtag)(d)),
            ("swd", None, lambda d: _unwrap(pdbg.test_swd)(d)),
            ("ps2", None, lambda d: _unwrap(pctrl.test_ps2)(d)),
            ("concurrent_4", None, lambda d: _unwrap(pconc.test_concurrent_4_lanes)(d)),
            ("crv_timing", "6", lambda d: _unwrap(crv_tb.test_crv_timing_and_wait)(d)),
            ("crv_wrap", "4", lambda d: _unwrap(crv_tb.test_crv_time_wraparound)(d)),
            ("crv_pin_matrix", "4", lambda d: _unwrap(crv_tb.test_crv_pin_matrix)(d)),
            ("crv_link", "6", lambda d: _unwrap(crv_tb.test_crv_link_coprocessor)(d)),
            ("crv_conc_spi", "6", lambda d: _unwrap(crv_tb.test_crv_concurrency_and_host_spi)(d)),
            ("crv_recovery", "6", lambda d: _unwrap(crv_tb.test_crv_protocol_recovery)(d)),
            ("crv_datapath_8", "8", lambda d: _unwrap(crv_tb.test_crv_datapath_isa)(d)),
            ("crv_ctrl_flow_8", "8", lambda d: _unwrap(crv_tb.test_crv_control_flow)(d)),
        ]
    raise ValueError(f"Unknown MUT_TIER: {tier!r}")

@cocotb.test()
async def test_mutations(dut):
    tier = os.environ.get("MUT_TIER", "t1")
    in_path = Path(os.environ["MUT_INPUT"])
    out_path = Path(os.environ["MUT_OUTPUT"])
    muts = _read_mutations(in_path)
    timeout_ms, checks = _tier_checks(tier)
    filt = os.environ.get("MUT_FILTER", "").strip()
    if filt:
        wanted = {s.strip() for s in filt.split(",") if s.strip()}
        checks = [c for c in checks if c[0] in wanted]

    # Reuse one clock across the batch so repeated resets don't spawn duplicate drivers.
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    ChronIODriver.start_clock = lambda self, period_ns=10: None

    dut.mutsel.value = 0
    await with_timeout(_unwrap(pser.test_read_id)(dut), timeout_time=timeout_ms, timeout_unit="ms")

    results: list[str] = []
    for idx, desc in muts:
        dut.mutsel.value = idx
        status = "PASS"
        killed_by = None
        for label, seeds, fn in checks:
            if seeds is not None:
                os.environ["SEEDS"] = seeds
            try:
                await with_timeout(fn(dut), timeout_time=timeout_ms, timeout_unit="ms")
            except (AssertionError, SimTimeoutError) as exc:
                status = "FAIL"
                killed_by = f"{label} ({type(exc).__name__}: {exc})"
                break
        if status == "FAIL":
            dut._log.info(f"[KILLED]   idx={idx:2d} by {killed_by}")
        else:
            dut._log.info(f"[SURVIVED] idx={idx:2d} | {desc}")
        results.append(f"{idx} {status}")

    out_path.write_text("\n".join(results) + "\n", encoding="utf-8")
