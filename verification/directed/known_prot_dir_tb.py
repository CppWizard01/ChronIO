from __future__ import annotations

from itertools import groupby
from pathlib import Path

import cocotb
from verification.chronio_driver import ChronIODriver
from verification.directed.bfms import (
    I2cOpenDrainBus,
    JtagTap,
    SpiSlave,
    SwdTarget,
    loopback_hook,
    ps2_send_frame,
)
from verification.directed.golden import (
    compare_and_report,
    golden_can,
    golden_ethernet,
    golden_i2c,
    golden_jtag,
    golden_ps2,
    golden_read_id,
    golden_spi,
    golden_swd,
    golden_uart,
    golden_usb_ls,
)

PROTO_DIR = Path(__file__).resolve().parents[2] / "sw" / "protocols"
CLK_HZ = 60_000_000


# ==================== HELPERS ====================

# Reset Chip and Load Protocl
async def setup_proto(dut, filename: str, *, replace=None, **reset_kw):
    chip = ChronIODriver(dut)
    await chip.reset(**reset_kw)
    prog = await chip.load_chio(PROTO_DIR / filename, replace=replace)
    return chip, prog

# Start Rx (Lane 1) before Tx (Lane 0)
async def start_target_then_controller(chip, prog, wait: int = 16):
    await chip.start_lanes(prog, 1)
    await chip.tick(wait)
    await chip.start_lanes(prog, 0)


def get_bit(value: int, n: int) -> int:
    return (value >> n) & 1

# Start from first high bit
def from_first_one(samples: list[int]) -> list[int]:
    return samples[samples.index(1):] if 1 in samples else []

# Concescutive lengths
def run_lengths(samples: list[int]) -> list[int]:
    return [len(list(group)) for _, group in groupby(samples)]


# ==================== READ ID ====================

@cocotb.test()
async def test_read_id(dut):
    exp = golden_read_id()

    chip = ChronIODriver(dut)
    await chip.reset()
    actual = {"id": await chip.read_id()}

    compare_and_report(dut._log, "READ_ID", exp, actual, f"id={actual['id']!r}")


# ==================== UART ====================

# Tx (Lane 0) and Rx (Lane 1) at same time
async def _run_uart_test(dut, name: str, tper: int, tx_bytes: list[int]):
    exp = golden_uart(tx_bytes, tper)

    chip, prog = await setup_proto(
        dut, 
        "uart.chio", 
        replace=(".const TPER 521", f".const TPER {tper}"), 
        ui_hi=1 << 3
    )
    
    await chip.push_tx_many(0, tx_bytes)

    edges: list[int] = []  # cycle number of each TX edge
    prev = None            # None = not recording yet

    def track_edges(c: ChronIODriver, level: int) -> None:
        nonlocal prev
        if prev is None or level == prev:
            return
        if edges or level == 0:  # first edge must be the falling start bit
            edges.append(c.cycle)
        prev = level

    with chip.with_hook(loopback_hook(observer=track_edges)):
        await chip.start_lanes(prog, 1)
        await chip.tick(48)
        prev = get_bit(chip.uo_out, 2)  # start recording
        await chip.start_lanes(prog, 0)
        received = await chip.pop_rx_many(
            1, len(tx_bytes), max_polls=600, step=max(32, tper // 4), label="uart byte"
        )

    offsets = [e - edges[0] for e in edges[:10]] if len(edges) >= 10 else []
    actual = {"rx": received, "edge_offsets": offsets}

    compare_and_report(
        dut._log, name, exp, actual,
        f"TPER={tper} ({CLK_HZ / tper / 1e3:.1f} kbaud), bytes={[hex(b) for b in received]}",
    )


@cocotb.test()
async def test_uart_115200(dut):
    await _run_uart_test(dut, "UART 115200", 521, [0x55, 0xA3])


@cocotb.test()
async def test_uart_1mbaud(dut):
    await _run_uart_test(dut, "UART 1 Mbaud", 60, [0x55, 0xA3, 0x00, 0xFF])


# ==================== SPI ====================

@cocotb.test()
@cocotb.parametrize(mode=[0, 1, 2, 3])
async def test_spi_ctrl_and_target(dut, mode: int):
    """SPI Modes 0..3: spiN.chio (L0 Controller + L1 ext_clk Target + BFM)."""
    ctrl_tx = [0xA5, 0x3C]
    targ_tx = [0x5A, 0xC3]
    exp = golden_spi(ctrl_tx, targ_tx, mode)

    chip, prog = await setup_proto(dut, f"spi{mode}.chio")
    await chip.push_tx_many(0, ctrl_tx)
    spi_target = SpiSlave(targ_tx, mode=mode)

    def drive_inputs(c: ChronIODriver) -> None:
        miso = spi_target.step(c)
        mosi, sck, cs_n = (get_bit(c.uo_out, n) for n in (2, 3, 4))
        c.ext_ui = miso | (mosi << 4) | (sck << 5) | (cs_n << 6)

    with chip.with_hook(drive_inputs):
        await start_target_then_controller(chip, prog)
        ctrl_rx = await chip.pop_rx_many(0, len(targ_tx), label=f"spi m{mode} ctrl rx")
        tgt_rx = await chip.pop_rx_many(1, len(ctrl_tx), label=f"spi m{mode} tgt rx")

    actual = {"bfm_rx": spi_target.rx, "ctrl_rx": ctrl_rx, "tgt_rx": tgt_rx}
    compare_and_report(
        dut._log, f"SPI Mode {mode}", exp, actual,
        f"ctrl_rx={[hex(b) for b in ctrl_rx]}, tgt_rx={[hex(b) for b in tgt_rx]}",
    )


# ==================== I2C ====================

async def _run_i2c_test(dut, name: str, tper: int, tx_bytes: list[int]):
    exp = golden_i2c(tx_bytes, tper)

    chip, prog = await setup_proto(
        dut, "i2c.chio", replace=(".const TPER 50", f".const TPER {tper}"), uio=0b11
    )
    await chip.push_tx_many(0, tx_bytes)

    i2c_bus = I2cOpenDrainBus()

    with chip.with_hook(i2c_bus):
        await start_target_then_controller(chip, prog)
        ack_words = await chip.pop_rx_many(
            0, len(tx_bytes), max_polls=600, step=tper, label="i2c ACK"
        )
        tgt_rx = await chip.pop_rx_many(
            1, len(tx_bytes), max_polls=200, step=tper, label="i2c target byte"
        )

    rises = i2c_bus.scl_rises[:8]  # 8 rising edges give 7 periods
    periods = [b - a for a, b in zip(rises, rises[1:])] if len(rises) == 8 else []
    actual = {"tgt_rx": tgt_rx, "acks": [w & 1 for w in ack_words], "scl_periods": periods}

    compare_and_report(
        dut._log, name, exp, actual,
        f"SCL={CLK_HZ / (3 * tper) / 1e3:.1f} kHz, periods={periods[:1]} clks, "
        f"rx={[hex(b) for b in tgt_rx]}",
    )


@cocotb.test()
async def test_i2c_400khz_ctrl_and_target(dut):
    """I2C Fast-Mode 400.0 kHz (TPER=50): on-chip .at Controller <-> Open-Drain Target."""
    await _run_i2c_test(dut, "I2C 400 kHz", 50, [0xA0, 0x55, 0x3C])


@cocotb.test()
async def test_i2c_100khz_ctrl_and_target(dut):
    """I2C Standard-Mode 100.0 kHz (TPER=200): on-chip .at Controller <-> Open-Drain Target."""
    await _run_i2c_test(dut, "I2C 100 kHz", 200, [0xA0, 0x55])


# ==================== USB LS ====================

@cocotb.test()
async def test_usb_ls_1p5mbps(dut):
    """USB Low-Speed 1.500 Mbps (SERDIV=40): SYNC+DATA0, NRZI, 6-ones stuff, DPLL, CRC-16, SE0."""
    payload = 0xA5FF
    exp = golden_usb_ls(payload)

    chip, prog = await setup_proto(dut, "usb_ls.chio", ui_hi=1 << 3)
    await chip.push_tx(0, payload)

    saw_se0 = False  # both lines low
    diff_ok = True   # otherwise the lines must differ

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
            1, 5, max_polls=600, step=40, label="usb_ls word"
        )

    actual = {
        "hdr": hdr,
        "payload": rx_payload,
        "fcs": got_fcs,
        "crc_ok": get_bit(status, 5),
        "se0_marker": marker,
        "saw_se0": saw_se0,
        "diff_ok": diff_ok,
    }
    compare_and_report(
        dut._log, "USB LS 1.5 Mbps", exp, actual,
        f"hdr={hdr:#06x}, payload={rx_payload:#06x}, fcs={got_fcs:#06x}, CRCOK={actual['crc_ok']}",
    )


# ==================== ETHERNET ====================

@cocotb.test()
async def test_ethernet_10base_t_10mbps(dut):
    """10BASE-T 10.000 Mbps (SERDIV=3): 6-word Manchester stream + hardware auto CRC-32."""
    data = [0x1234, 0xABCD, 0x5678, 0xEF01]
    exp = golden_ethernet(data)

    chip, prog = await setup_proto(dut, "ethernet.chio")
    await chip.push_tx_many(0, exp["frame"])

    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        *received, status = await chip.pop_rx_many(
            1, len(exp["frame"]) + 1, max_polls=600, step=16, label="ethernet word"
        )

    # Skip the last run (it has not ended) and ignore idle gaps longer than 12 clocks.
    pulse_widths = run_lengths(from_first_one(samples))[:-1]
    widths = sorted({w for w in pulse_widths if w <= 12})

    actual = {
        "frame": received,
        "crc_ok": get_bit(status, 5),
        "widths_ok": bool(widths) and set(widths) <= {3, 6},
    }
    compare_and_report(
        dut._log, "10BASE-T 10 Mbps", exp, actual,
        f"widths={widths} clks, CRCOK={actual['crc_ok']}",
    )


# ==================== JTAG ====================

@cocotb.test()
async def test_jtag(dut):
    """4-wire JTAG TAP Controller: load IR=0x1 (IDCODE), shift out 32-bit IDCODE."""
    ir, idcode = 0x1, 0x1BA00477
    exp = golden_jtag(ir, idcode)

    chip, prog = await setup_proto(dut, "jtag.chio")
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


# ==================== SWD ====================

@cocotb.test()
async def test_swd(dut):
    """ARM SWD Host: DPIDR read (0xA5 w/ hardware PAR), turnaround, ACK, 32b data + PAR."""
    cmd, dpidr = 0x2, 0x2BA01477
    exp = golden_swd(cmd, dpidr)

    chip, prog = await setup_proto(dut, "swd.chio", uio=0b01)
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


# ==================== PS/2 ====================

@cocotb.test()
async def test_ps2(dut):
    """PS/2 Keyboard Host Receiver: 3 valid scan codes + 1 injected bad-parity frame."""
    frames = [(0x1C, False), (0xF0, False), (0x1C, False), (0x29, True)]  # (byte, bad_parity)
    exp = golden_ps2(frames)

    chip, prog = await setup_proto(dut, "ps2.chio", ui_hi=(1 << 3) | (1 << 4))
    await chip.start_lanes(prog, 0)
    for byte, bad in frames:
        await ps2_send_frame(chip, byte, bad_parity=bad)
    actual = {"words": await chip.pop_rx_many(0, len(frames), label="ps2 scan code")}

    compare_and_report(
        dut._log, "PS/2 Keyboard", exp, actual,
        f"words={[hex(w) for w in actual['words']]}",
    )


# ==================== CAN ====================

@cocotb.test()
async def test_can_1mbps(dut):
    """CAN 1.000 Mbps (SERDIV=60): streamed NRZ + 5-same-bit stuffing + hardware CRC-16."""
    bit_clks = 60
    payload = 0xFC1F
    exp = golden_can(payload)

    chip, prog = await setup_proto(dut, "can.chio", ui_hi=1 << 3)
    await chip.push_tx(0, payload)

    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        rx_payload, got_crc, status = await chip.pop_rx_many(
            1, 3, max_polls=1200, step=bit_clks, label="can word"
        )

    # Check bit stuffing over the first 30 bit times of the frame.
    after_idle = from_first_one(samples)
    assert 0 in after_idle, "can wire never went low"
    start = after_idle.index(0)
    frame = after_idle[start : start + 30 * bit_clks]
    max_bits = (max(run_lengths(frame)) + 29) // bit_clks  # clocks -> bits, rounded

    actual = {
        "payload": rx_payload,
        "crc": got_crc,
        "crc_ok": get_bit(status, 5),
        "stuff_ok": max_bits <= 5,
    }
    compare_and_report(
        dut._log, "CAN 1 Mbps", exp, actual,
        f"payload={rx_payload:#06x}, crc={got_crc:#06x}, max_run={max_bits}b, CRCOK={actual['crc_ok']}",
    )