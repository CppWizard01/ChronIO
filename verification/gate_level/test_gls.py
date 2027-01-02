"""Gate-level simulation tests for reset/X-propagation and post-PnR protocol checks."""

from __future__ import annotations

from itertools import groupby
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import (
    I2cOpenDrainBus,
    I2cSlave,
    ManchesterRxMonitor,
    SpiSlave,
    UartRxMonitor,
    loopback_hook,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_can,
    golden_concurrent,
    golden_ethernet,
    golden_i2c,
    golden_read_id,
    golden_spi,
    golden_uart,
    golden_usb_ls,
)

PROTO_DIR = Path(__file__).resolve().parents[2] / "sw" / "protocols"

def get_bit(value: int, n: int) -> int:
    return (value >> n) & 1

def from_first_one(samples: list[int]) -> list[int]:
    return samples[samples.index(1):] if 1 in samples else []

def run_lengths(samples: list[int]) -> list[int]:
    return [len(list(group)) for _, group in groupby(samples)]

def assert_pins_known(dut, ctx: str) -> None:
    for name in ("uo_out", "uio_out", "uio_oe"):
        val = getattr(dut, name).value
        assert val.is_resolvable, f"GLS X/Z on {name} at {ctx}: {val!r}"

def assert_sram_ctrl_known(dut, ctx: str) -> None:
    for name in ("A_MEN", "A_WEN", "A_REN", "A_BIST_EN"):
        val = getattr(dut.sram, name).value
        assert val.is_resolvable, f"GLS X/Z on sram.{name} at {ctx}: {val!r}"
    assert int(dut.sram.A_WEN.value) == 0, f"GLS spurious sram.A_WEN=1 at {ctx}"

async def setup_proto(dut, relpath: str, *, replace=None, **reset_kw):
    chip = ChronIODriver(dut)
    await chip.reset(**reset_kw)
    prog = await chip.load_chio(PROTO_DIR / relpath, replace=replace)
    return chip, prog

async def start_target_then_controller(chip: ChronIODriver, prog, wait: int = 16) -> None:
    await chip.start_lanes(prog, 1)
    await chip.tick(wait)
    await chip.start_lanes(prog, 0)

@cocotb.test()
async def test_gls_reset_x_prop(dut):
    cocotb.start_soon(Clock(dut.clk, 16666, unit="ps").start())
    dut.ena.value = 1
    dut.ui_in.value = 0x02  # cs_n = 1
    dut.uio_in.value = 0x00
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)

    for cyc in range(4):
        await FallingEdge(dut.clk)
        ctx = f"reset+{cyc}"
        assert_pins_known(dut, ctx)
        assert_sram_ctrl_known(dut, ctx)
        assert int(dut.uio_oe.value) == 0x00, f"uio_oe != 0 at {ctx}: {dut.uio_oe.value!r}"
        assert get_bit(int(dut.uo_out.value), 1) == 0, f"host_irq high at {ctx}"

    dut.rst_n.value = 1
    for cyc in range(20):
        await FallingEdge(dut.clk)
        ctx = f"idle+{cyc}"
        assert_pins_known(dut, ctx)
        assert_sram_ctrl_known(dut, ctx)
        assert int(dut.uio_oe.value) == 0x00, f"uio_oe != 0 at {ctx}: {dut.uio_oe.value!r}"
        assert get_bit(int(dut.uo_out.value), 1) == 0, f"host_irq high at {ctx}"

    chip = ChronIODriver(dut)
    chip._clk_started = True
    exp = golden_read_id()
    with chip.with_hook(lambda c: assert_pins_known(dut, f"read_id cyc={c.cycle}")):
        got = await chip.read_id()
    compare_and_report(dut._log, "GLS Reset/X-prop + READ_ID", exp, {"id": got}, f"id={got!r}")

@cocotb.test()
async def test_gls_uart_1mbaud(dut):
    tper = 60
    tx_bytes = [0x55, 0xA3]
    exp = golden_uart(tx_bytes, tper)

    chip, prog = await setup_proto(
        dut, "serial/uart.chio", replace=(".const TPER 521", f".const TPER {tper}"), ui_hi=1 << 3
    )
    await chip.push_tx_many(0, tx_bytes)

    edges: list[int] = []
    prev = None

    def track_edges(c: ChronIODriver, level: int) -> None:
        nonlocal prev
        if prev is None or level == prev:
            return
        if edges or level == 0:
            edges.append(c.cycle)
        prev = level

    with chip.with_hook(loopback_hook(observer=track_edges)):
        await chip.start_lanes(prog, 1)
        await chip.tick(48)
        prev = get_bit(chip.uo_out, 2)
        await chip.start_lanes(prog, 0)
        received = await chip.pop_rx_many(1, len(tx_bytes), max_polls=600, step=32, label="gls uart")

    offsets = [e - edges[0] for e in edges[:10]] if len(edges) >= 10 else []
    compare_and_report(
        dut._log, "GLS UART 1 Mbaud", exp, {"rx": received, "edge_offsets": offsets},
        f"bytes={[hex(b) for b in received]}",
    )

@cocotb.test()
async def test_gls_spi_mode0(dut):
    ctrl_tx = [0xA5, 0x3C]
    targ_tx = [0x5A, 0xC3]
    exp = golden_spi(ctrl_tx, targ_tx, 0)

    chip, prog = await setup_proto(dut, "serial/spi0.chio")
    await chip.push_tx_many(0, ctrl_tx)
    spi_target = SpiSlave(targ_tx, mode=0)

    def drive_inputs(c: ChronIODriver) -> None:
        miso = spi_target.step(c)
        mosi, sck, cs_n = (get_bit(c.uo_out, n) for n in (2, 3, 4))
        c.ext_ui = miso | (mosi << 4) | (sck << 5) | (cs_n << 6)

    with chip.with_hook(drive_inputs):
        await start_target_then_controller(chip, prog)
        ctrl_rx = await chip.pop_rx_many(0, len(targ_tx), label="gls spi ctrl")
        tgt_rx = await chip.pop_rx_many(1, len(ctrl_tx), label="gls spi tgt")

    compare_and_report(
        dut._log, "GLS SPI Mode 0", exp,
        {"bfm_rx": spi_target.rx, "ctrl_rx": ctrl_rx, "tgt_rx": tgt_rx},
        f"ctrl={[hex(b) for b in ctrl_rx]}, tgt={[hex(b) for b in tgt_rx]}",
    )

@cocotb.test()
async def test_gls_i2c_400khz(dut):
    tper = 50
    tx_bytes = [0xA0, 0x55]
    exp = golden_i2c(tx_bytes, tper)

    chip, prog = await setup_proto(dut, "serial/i2c.chio", uio=0b11)
    await chip.push_tx_many(0, tx_bytes)
    i2c_bus = I2cOpenDrainBus()

    with chip.with_hook(i2c_bus):
        await start_target_then_controller(chip, prog)
        ack_words = await chip.pop_rx_many(0, len(tx_bytes), max_polls=600, step=tper, label="gls i2c ack")
        tgt_rx = await chip.pop_rx_many(1, len(tx_bytes), max_polls=200, step=tper, label="gls i2c rx")

    rises = i2c_bus.scl_rises[:8]
    periods = [b - a for a, b in zip(rises, rises[1:])] if len(rises) == 8 else []
    compare_and_report(
        dut._log, "GLS I2C 400 kHz", exp,
        {"tgt_rx": tgt_rx, "acks": [w & 1 for w in ack_words], "scl_periods": periods},
        f"periods={periods[:1]} clks, rx={[hex(b) for b in tgt_rx]}",
    )

@cocotb.test()
async def test_gls_can_1mbps(dut):
    bit_clks = 60
    std_id, dlc, payload = 0x123, 2, 0xFC1F
    exp = golden_can(payload, std_id=std_id, dlc=dlc)

    chip, prog = await setup_proto(dut, "network/can.chio", ui_hi=1 << 3)
    await chip.push_tx_many(0, [(std_id << 4) | dlc, payload])
    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        rx_words = await chip.pop_rx_many(
            1, 3, max_polls=1600, step=bit_clks, label="gls can"
        )

    after_idle = from_first_one(samples)
    assert 0 in after_idle, "can wire never went low"
    start = after_idle.index(0)
    frame = after_idle[start : start + 55 * bit_clks]
    max_bits = (max(run_lengths(frame)) + 29) // bit_clks
    compare_and_report(
        dut._log, "GLS CAN 1 Mbps", exp,
        {
            "words": rx_words,
            "crc15": ((rx_words[2] & 0x1FFF) << 2) | (exp["crc15"] & 3),
            "stuff_ok": max_bits <= 5,
        },
        f"id={std_id:#x} data={payload:#06x} crc15={exp['crc15']:#06x} max_run={max_bits}b",
    )

@cocotb.test()
async def test_gls_usb_ls_1p5mbps(dut):
    payload = 0xA5FF
    exp = golden_usb_ls(payload)

    chip, prog = await setup_proto(dut, "network/usb_ls.chio", ui_hi=1 << 3)
    await chip.push_tx(0, payload)
    saw_se0 = False
    diff_ok = True

    def drive_inputs(c: ChronIODriver) -> None:
        nonlocal saw_se0, diff_ok
        dp, dm = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (dp << 3) | (dm << 4)
        if dp == 0 and dm == 0:
            saw_se0 = True
        elif dp == dm:
            diff_ok = False

    with chip.with_hook(drive_inputs):
        await chip.start_lanes(prog, 0, 1)
        await chip.tick(2800)
        hdr, rx_payload, got_fcs, status, marker = await chip.pop_rx_many(
            1, 5, max_polls=600, step=40, label="gls usb_ls"
        )

    compare_and_report(
        dut._log, "GLS USB LS 1.5 Mbps", exp,
        {
            "hdr": hdr, "payload": rx_payload, "fcs": got_fcs,
            "crc_ok": get_bit(status, 5), "se0_marker": marker,
            "saw_se0": saw_se0, "diff_ok": diff_ok,
        },
        f"payload={rx_payload:#06x}, CRCOK={get_bit(status, 5)}",
    )

@cocotb.test()
async def test_gls_ethernet_10mbps(dut):
    data = [0x1234, 0xABCD, 0x5678, 0xEF01]
    exp = golden_ethernet(data)

    chip, prog = await setup_proto(dut, "network/ethernet.chio")
    await chip.push_tx_many(0, exp["frame"])
    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        *received, status = await chip.pop_rx_many(
            1, len(exp["frame"]) + 1, max_polls=600, step=16, label="gls eth"
        )

    pulse_widths = run_lengths(from_first_one(samples))[:-1]
    widths = sorted({w for w in pulse_widths if w <= 12})
    compare_and_report(
        dut._log, "GLS 10BASE-T 10 Mbps", exp,
        {"frame": received, "crc_ok": get_bit(status, 5), "widths_ok": bool(widths) and set(widths) <= {3, 6}},
        f"widths={widths} clks, CRCOK={get_bit(status, 5)}",
    )

@cocotb.test()
async def test_gls_concurrent_4_lanes(dut):
    uart_tx = [0x55, 0xA3]
    eth_data = [0x1234, 0xABCD]
    spi_tx, spi_miso = [0xA5, 0x3C], [0x5A, 0xC3]
    i2c_tx = [0xA0, 0x55]
    exp = golden_concurrent(uart_tx, 60, eth_data, spi_tx, spi_miso, i2c_tx)

    chip, prog = await setup_proto(dut, "concurrent.chio", uio=0b11)
    await chip.push_tx_many(0, uart_tx)
    await chip.push_tx_many(1, exp["eth_frame"])
    await chip.push_tx_many(2, spi_tx)
    await chip.push_tx_many(3, i2c_tx)

    uart_mon = UartRxMonitor(src_bit=2, tper=60)
    eth_mon = ManchesterRxMonitor(src_bit=3, half_clks=3, n_words=len(exp["eth_frame"]))
    spi_slave = SpiSlave(spi_miso, mode=0, mosi_bit=5, sck_bit=6, cs_bit=7, miso_bit=4)
    i2c_slave = I2cSlave()

    def wire(c: ChronIODriver) -> None:
        uart_mon(c)
        eth_mon(c)
        c.ext_ui = spi_slave.step(c)
        i2c_slave(c)

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 0, 1, 2, 3)
        (u_status,) = await chip.pop_rx_many(0, 1, max_polls=600, label="gls conc uart")
        spi_rx = await chip.pop_rx_many(2, 2, max_polls=600, label="gls conc spi")
        ack0, ack1, i_status = await chip.pop_rx_many(3, 3, max_polls=600, label="gls conc i2c")

    eth_words, eth_widths = eth_mon.decode()
    u_offsets = [e - uart_mon.edges[0] for e in uart_mon.edges[:8]] if len(uart_mon.edges) >= 8 else []
    compare_and_report(
        dut._log, "GLS 4-Lane Concurrent", exp,
        {
            "uart_rx": uart_mon.rx,
            "uart_offsets": u_offsets,
            "uart_late": get_bit(u_status, 3),
            "eth_frame": eth_words,
            "eth_widths_ok": bool(eth_widths) and set(eth_widths) <= {3, 6},
            "spi_bfm_rx": spi_slave.rx,
            "spi_ctrl_rx": spi_rx,
            "i2c_rx": i2c_slave.rx,
            "i2c_acks": [ack0 & 1, ack1 & 1],
            "i2c_late": get_bit(i_status, 3),
        },
        f"U={uart_mon.rx}, E_w={eth_widths}, S={spi_rx}, I={i2c_slave.rx}",
    )
