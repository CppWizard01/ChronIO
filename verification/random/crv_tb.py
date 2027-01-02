"""Constrained-random cocotb testbench for ChronIO."""

from __future__ import annotations

import os
from pathlib import Path

import cocotb
from sw.chio import assemble_file
from verification.coverage import functional_cov as fcov
from verification.common.crc import gf2_crc_reflected
from verification.random.driver import CrvDriver
from verification.random.generator import CrvGenerator
from verification.random.interface import ChronIOInterface
from verification.random.monitor import CoverageTracker, CrvMonitor
from verification.random.scoreboard import CrvScoreboard

PROGRAMS_DIR = Path(__file__).resolve().parent / "programs"
COV = CoverageTracker()

def _get_seeds() -> list[int]:
    single = os.environ.get("SEED")
    if single is not None:
        return [int(single)]
    n = int(os.environ.get("SEEDS", "15"))
    return list(range(1, n + 1))

class CrvEnv:
    def __init__(self, dut, seed: int) -> None:
        self.intf = ChronIOInterface(dut)
        self.gen = CrvGenerator(seed, cov=COV)
        self.drv = CrvDriver(dut, self.intf, cov=COV)
        self.mon = CrvMonitor(self.intf, cov=COV)
        self.sb = CrvScoreboard()

@cocotb.test()
async def test_crv_datapath_isa(dut):
    seeds = _get_seeds()
    for i, seed in enumerate(seeds):
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_datapath(i)
        await env.drv.reset()
        env.mon.arm()
        with env.drv.chip.with_hook(env.mon):
            await env.drv.write_imem(tx.words, 0)
            await env.drv.lane_start(tx.lane, tx.lane_pc)
            got = await env.drv.pop_rx_many(
                tx.lane, tx.n_expected_rx, max_polls=300, step=32, label=tx.label
            )
        env.mon.assert_clean(tx.label)
        env.sb.check_vs_iss(tx, got)
    dut._log.info(f"[PASS] CRV Profile 1 (Datapath/ISA)       | seeds={len(seeds)}")

@cocotb.test()
async def test_crv_control_flow(dut):
    seeds = _get_seeds()
    for i, seed in enumerate(seeds):
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_control_flow(i)
        await env.drv.reset()
        env.mon.arm()
        with env.drv.chip.with_hook(env.mon):
            await env.drv.write_imem(tx.words, 0)
            await env.drv.lane_start(tx.lane, tx.lane_pc)
            got = await env.drv.pop_rx_many(
                tx.lane, tx.n_expected_rx, max_polls=400, step=32, label=tx.label
            )
        env.mon.assert_clean(tx.label)
        env.sb.check_vs_iss(tx, got)
    dut._log.info(f"[PASS] CRV Profile 2 (Control Flow)       | seeds={len(seeds)}")

@cocotb.test()
async def test_crv_timing_and_wait(dut):
    seeds = _get_seeds()
    for i, seed in enumerate(seeds):
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_timing(i)
        await env.drv.reset(ui_hi=tx.init_ui_hi, uio=tx.init_uio)
        obs = env.mon.arm(watch_uo_bits=(2,) if tx.kind == "at_safe" else ())

        toggled = False
        start_cycle = 1 << 60  # armed only AFTER lane_start finishes Host SPI shift

        def stim_and_mon(c):
            nonlocal toggled
            env.mon(c)
            if tx.kind == "wait_pin1" and not toggled and (c.cycle - start_cycle) >= tx.stim_delay:
                # Toggle ui[3] to satisfy the wait condition
                c.ext_ui = (0 if tx.init_ui_hi else (1 << 3))
                toggled = True
            elif tx.kind == "wait_pin2" and not toggled and (c.cycle - start_cycle) >= tx.stim_delay:
                # Keep uio[1]=1, toggle uio[0]
                c.ext_uio = 0b10 if tx.pin_pol == 0 else 0b11
                toggled = True

        with env.drv.chip.with_hook(stim_and_mon):
            await env.drv.write_imem(tx.words, 0)
            await env.drv.lane_start(tx.lane, tx.lane_pc)
            start_cycle = env.drv.chip.cycle
            (status,) = await env.drv.pop_rx_many(
                tx.lane, 1, max_polls=300, step=32, label=f"timing_{tx.kind}"
            )
        env.mon.assert_clean(f"{tx.kind}_s{seed}")
        env.sb.check_timing(tx, status, obs)
    dut._log.info(f"[PASS] CRV Profile 3 (.AT & WAIT/TMO)     | seeds={len(seeds)}")

@cocotb.test()
async def test_crv_time_wraparound(dut):
    env = CrvEnv(dut, 1)
    tper = 32
    prog = assemble_file(PROGRAMS_DIR / "time_wrap.chio")
    await env.drv.reset()
    await env.drv.write_imem(prog.words, 0)

    # Fast-forward TIME to ~0xFF80 without per-cycle Python hook overhead
    cur_t = int(env.drv.chip.cycle)
    target_t = 0xFF80
    if target_t > cur_t:
        await env.drv.chip.tick(target_t - cur_t)

    obs = env.mon.arm(watch_uo_bits=(2,))
    with env.drv.chip.with_hook(env.mon):
        await env.drv.lane_start(0, 0)
        (status,) = await env.drv.pop_rx_many(0, 1, max_polls=200, step=16, label="time_wrap")

    env.mon.assert_clean("time_wraparound")
    edges = obs.edges[2]
    assert len(edges) == 4, f"time_wrap: expected 4 edges, got {edges}"
    deltas = [b - a for a, b in zip(edges, edges[1:])]
    assert deltas == [tper, tper, tper], f"time_wrap: bad deltas {deltas}"
    assert ((status >> 3) & 1) == 0, f"time_wrap: LATE=1 (status={status:#06x})"
    fcov.record_corner("time_wrap")
    COV.hit("corners", "time_wrap")
    dut._log.info(f"[PASS] CRV Time Wrap (0xFFFF->0x0000)     | edges={edges}, deltas={deltas}, LATE=0")

@cocotb.test()
async def test_crv_pin_matrix(dut):
    env = CrvEnv(dut, 1)
    prog = assemble_file(PROGRAMS_DIR / "pin_matrix.chio")
    await env.drv.reset(ui_hi=0xF8, uio=0xFF)
    env.mon.arm()

    with env.drv.chip.with_hook(env.mon):
        await env.drv.write_imem(prog.words, 0)
        for lane in (1, 2, 3, 0):
            await env.drv.lane_start(lane, prog.lane_pcs[lane])
        # Let Phase 1 finish with Host SPI idle (CS_n=1) so pin(0..2) checks stay stable
        await env.drv.chip.tick(800)
        for lane, exp in ((0, 0xA000), (1, 0xA001), (2, 0xA002), (3, 0xA003)):
            (got,) = await env.drv.pop_rx_many(lane, 1, max_polls=200, step=16, label=f"pin_p1_L{lane}")
            assert got == exp, f"pin_matrix phase 1 L{lane}: got {got:#06x} != {exp:#06x}"

        # Phase 2: drop all external inputs low and let L0 finish with SPI idle
        env.drv.chip.ext_ui = 0x00
        env.drv.chip.ext_uio = 0x00
        await env.drv.chip.tick(800)
        (got_p2,) = await env.drv.pop_rx_many(0, 1, max_polls=200, step=16, label="pin_p2_L0")
        assert got_p2 == 0xB000, f"pin_matrix phase 2 L0: got {got_p2:#06x} != 0xb000"

    env.mon.assert_clean("pin_matrix")
    dut._log.info("[PASS] CRV Pin Matrix (0..15 + NPIN)     | p1=0xA000..0xA003, p2=0xB000")

@cocotb.test()
async def test_crv_isa_closure(dut):
    env = CrvEnv(dut, 1)
    prog = assemble_file(PROGRAMS_DIR / "isa_closure.chio")
    await env.drv.reset(ui_hi=1 << 3)
    env.mon.arm()

    with env.drv.chip.with_hook(env.mon):
        await env.drv.write_imem(prog.words, 0)
        await env.drv.lane_start(0, 0)
        got = await env.drv.pop_rx_many(0, 6, max_polls=200, step=16, label="isa_closure")

    env.mon.assert_clean("isa_closure")
    xchg_isr, sync8_status, osr_lo, osr_hi, isr_lo, isr_hi = got
    assert xchg_isr == 0x1100, f"isa_closure XCHG ISR got {xchg_isr:#06x} != 0x1100"
    assert ((sync8_status >> 2) & 1) == 0, f"isa_closure SYNC8 TMO=1 (status={sync8_status:#06x})"
    assert ((sync8_status >> 3) & 1) == 0, f"isa_closure LATE=1 (status={sync8_status:#06x})"
    exp_osr_crc = gf2_crc_reflected([0xA55A], 16, 0xEDB88320, 0xFFFFFFFF)
    exp_isr_crc = gf2_crc_reflected([0x1234], 16, 0xEDB88320, 0xFFFFFFFF)
    got_osr_crc = ((osr_hi << 16) | osr_lo) & 0xFFFFFFFF
    got_isr_crc = ((isr_hi << 16) | isr_lo) & 0xFFFFFFFF
    assert got_osr_crc == exp_osr_crc, f"isa_closure CRC.OSR got {got_osr_crc:#010x} != {exp_osr_crc:#010x}"
    assert got_isr_crc == exp_isr_crc, f"isa_closure CRC.ISR got {got_isr_crc:#010x} != {exp_isr_crc:#010x}"
    dut._log.info(
        f"[PASS] CRV ISA Closure (XCHG/SYNC8/CRC)   | "
        f"xchg={xchg_isr:#06x}, crc_osr={got_osr_crc:#010x}, crc_isr={got_isr_crc:#010x}"
    )

@cocotb.test()
async def test_crv_link_coprocessor(dut):
    seeds = _get_seeds()
    for i, seed in enumerate(seeds):
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_link(i)
        await env.drv.reset(ui_hi=tx.init_ui_hi)
        env.mon.arm()

        def loopback(c):
            env.mon(c)
            if tx.kind == "loopback":
                if tx.preset == "usb_nrzi_stuff":
                    dp = (c.uo_out >> 2) & 1
                    dm = (c.uo_out >> 3) & 1
                    c.ext_ui = (dp << 3) | (dm << 4)
                else:
                    bit = (c.uo_out >> 2) & 1
                    c.ext_ui = bit << 3

        with env.drv.chip.with_hook(loopback):
            await env.drv.write_imem(tx.words, 0)
            if tx.kind == "crc_reg":
                await env.drv.lane_start(0, tx.lane_pcs[0])
                got = await env.drv.pop_rx_many(0, 2, max_polls=200, step=16, label="crc_reg")
            elif tx.kind == "nonlink_nop":
                await env.drv.lane_start(tx.nonlink_lane, tx.lane_pcs[tx.nonlink_lane])
                got = await env.drv.pop_rx_many(
                    tx.nonlink_lane, 1, max_polls=200, step=16, label=tx.preset
                )
            else:
                for w in tx.payload:
                    await env.drv.push_tx(0, w)
                await env.drv.lane_start(0, tx.lane_pcs[0])
                await env.drv.lane_start(1, tx.lane_pcs[1])
                n_pop = len(tx.expected_frame) + (1 if tx.check_crc_ok else 0)
                assert await env.drv.wait_lane_halt(
                    1, max_polls=tx.max_polls, step=tx.poll_step
                ), f"[seed={seed} {tx.preset}] timeout waiting for Lane 1 halt"
                got = await env.drv.pop_rx_many(
                    1, n_pop, max_polls=tx.max_polls, step=tx.poll_step, label=tx.preset
                )

        env.mon.assert_clean(f"{tx.preset}_s{seed}")
        env.sb.check_link(tx, got)
    dut._log.info(f"[PASS] CRV Profile 4 (Link Co-Processor)  | seeds={len(seeds)}")

@cocotb.test()
async def test_crv_concurrency_and_host_spi(dut):
    seeds = _get_seeds()
    for seed in seeds:
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_concurrency()
        await env.drv.reset()
        obs = env.mon.arm()

        with env.drv.chip.with_hook(env.mon):
            await env.drv.write_imem(tx.words, 0)
            for l in (3, 2, 1, 0):
                await env.drv.lane_start(l, tx.lane_pcs[l])
            for w in tx.payload:
                await env.drv.push_tx(0, w)
            # Hammer Host SPI with unused-IMEM write/read burst while 4 lanes execute
            await env.drv.write_imem(tx.imem_burst, addr=tx.imem_addr)
            readback = await env.drv.read_imem(tx.imem_addr, len(tx.imem_burst))
            got = await env.drv.pop_rx_many(
                3, len(tx.expected_out), max_polls=300, step=16, label="conc_L3"
            )
            await env.drv.read_status()

        env.mon.assert_clean(f"concurrency_s{seed}")
        env.sb.check_concurrency(tx, got, readback, obs)
    dut._log.info(f"[PASS] CRV Profile 5 (4-Lane + Host SPI)  | seeds={len(seeds)}")

@cocotb.test()
async def test_crv_protocol_recovery(dut):
    seeds = _get_seeds()
    for seed in seeds:
        env = CrvEnv(dut, seed)
        tx = env.gen.gen_recovery()
        await env.drv.reset()
        obs = env.mon.arm()

        with env.drv.chip.with_hook(env.mon):
            # Start all 4 lanes toggling
            await env.drv.write_imem(tx.toggle_words, 0)
            for l in range(4):
                await env.drv.lane_start(l, tx.toggle_pcs[l])
            # Inject mid-byte SPI abort while chip is busy
            await env.drv.spi_mid_byte_abort(tx.cmd_byte, tx.partial_bits)
            id_after_abort = await env.drv.read_id()
            assert id_after_abort == b"ChronIO\x00", (
                f"[seed={seed}] READ_ID failed after CS_n abort: {id_after_abort!r}"
            )
            # Inject mid-run Tiny Tapeout ena=0 reset
            await env.drv.pulse_ena_reset(tx.ena_low_cycles)
            got_id = await env.drv.read_id()
            # Load and execute fresh sanity program
            await env.drv.write_imem(tx.sanity_words, 0)
            await env.drv.lane_start(0, 0)
            sanity_rx = await env.drv.pop_rx_many(0, 1, max_polls=200, step=16, label="recovery")

        env.sb.check_recovery(tx, got_id, sanity_rx, obs)

    dut._log.info(f"[PASS] CRV Profile 6 (Protocol Recovery)  | seeds={len(seeds)}")
    dut._log.info("\n" + COV.summary())
