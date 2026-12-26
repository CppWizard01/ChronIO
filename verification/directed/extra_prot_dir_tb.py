from __future__ import annotations

from pathlib import Path

import cocotb
from verification.chronio_driver import ChronIODriver
from verification.directed.bfms import (
    I2cSlave,
    I2sReceiver,
    ManchesterRxMonitor,
    NesController,
    SpiSlave,
    UartRxMonitor,
    Ws2818Decoder,
)
from verification.directed.golden import (
    compare_and_report,
    golden_concurrent,
    golden_i2s,
    golden_nes,
    golden_usart,
    golden_usb_fs,
    golden_ws2818,
)

EXTRA_DIR = Path(__file__).resolve().parents[2] / "sw" / "protocols" / "extra"


async def setup_extra(dut, filename: str, **reset_kw):
    chip = ChronIODriver(dut)
    await chip.reset(**reset_kw)
    prog = await chip.load_chio(EXTRA_DIR / filename)
    return chip, prog


def get_bit(value: int, n: int) -> int:
    return (value >> n) & 1


# ==================== USART ====================

@cocotb.test()
async def test_usart(dut):
    """Synchronous UART (USART): L0 TX+XCK -> L1 RX sampled on rising XCK."""
    tx_bytes = [0x55, 0xA3, 0x0F]
    exp = golden_usart(tx_bytes)

    chip, prog = await setup_extra(dut, "usart.chio", ui_hi=1 << 3)
    await chip.push_tx_many(0, tx_bytes)

    def wire(c: ChronIODriver) -> None:
        tx, xck = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (tx << 3) | (xck << 4)

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 1)
        await chip.tick(16)
        await chip.start_lanes(prog, 0)
        received = await chip.pop_rx_many(1, len(tx_bytes), label="usart byte")

    actual = {"rx": received}
    compare_and_report(dut._log, "USART (Sync UART)", exp, actual, f"rx={[hex(b) for b in received]}")


# ==================== I2S ====================

@cocotb.test()
async def test_i2s(dut):
    """Philips I2S 16-bit Stereo Audio TX with 1-BCLK LRCLK (WS) lead."""
    left = [0x1234, 0xA55A]
    right = [0x5678, 0x0F0F]
    interleaved = [s for pair in zip(left, right) for s in pair]
    exp = golden_i2s(left, right)

    chip, prog = await setup_extra(dut, "i2s.chio")
    await chip.push_tx_many(0, interleaved)

    rx = I2sReceiver()
    with chip.with_hook(rx):
        await chip.start_lanes(prog, 0)
        await chip.tick(1400)

    actual = {"left": rx.left[: len(left)], "right": rx.right[: len(right)]}
    compare_and_report(
        dut._log, "I2S Stereo Audio", exp, actual,
        f"L={[hex(x) for x in actual['left']]}, R={[hex(x) for x in actual['right']]}",
    )


# ==================== WS2818 ====================

@cocotb.test()
async def test_ws2818(dut):
    """WS2818 / WS2812B 800 kHz GRB LED driver (exact .at 25/50/75-clk timing)."""
    grb = (0xA5, 0x3C, 0x91)
    exp = golden_ws2818(grb, tper=25)

    chip, prog = await setup_extra(dut, "ws2818.chio")
    await chip.push_tx_many(0, list(grb))

    dec = Ws2818Decoder(pin_bit=2, tper=25)

    with chip.with_hook(dec):
        await chip.start_lanes(prog, 0)
        (status,) = await chip.pop_rx_many(0, 1, max_polls=400, step=25, label="ws2818 status")

    actual = {
        "pixel": dec.pixel,
        "pulse_widths": sorted(set(dec.high_widths)),
        "bit_periods_ok": len(dec.bit_periods) == 23 and set(dec.bit_periods) == {75},
        "late": get_bit(status, 3),
    }
    compare_and_report(
        dut._log, "WS2818 800 kHz", exp, actual,
        f"pixel={actual['pixel']:#08x}, H={actual['pulse_widths']} clks, LATE={actual['late']}",
    )


# ==================== USB FULL-SPEED (12 Mbps) ====================

@cocotb.test()
async def test_usb_fs_12mbps(dut):
    """USB Full-Speed 12.000 Mbps (SERDIV=5): SYNC+DATA0, NRZI, stuff, DPLL, CRC-16, SE0."""
    payload = 0xA5FF
    exp = golden_usb_fs(payload)

    chip, prog = await setup_extra(dut, "usb_fs.chio", ui_hi=1 << 3)
    await chip.push_tx(0, payload)

    saw_se0 = False
    diff_ok = True

    def wire(c: ChronIODriver) -> None:
        nonlocal saw_se0, diff_ok
        dp, dm = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (dp << 3) | (dm << 4)
        if dp == 0 and dm == 0:
            saw_se0 = True
        elif dp == dm:
            diff_ok = False

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 0, 1)
        await chip.tick(500)
        hdr, rx_payload, got_fcs, status, marker = await chip.pop_rx_many(
            1, 5, max_polls=600, step=16, label="usb_fs word"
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
        dut._log, "USB FS 12 Mbps", exp, actual,
        f"hdr={hdr:#06x}, payload={rx_payload:#06x}, fcs={got_fcs:#06x}, CRCOK={actual['crc_ok']}",
    )


# ==================== NES GAMEPAD ====================

@cocotb.test()
async def test_nes(dut):
    """NES Gamepad Controller: active-low buttons inverted via hardware in.inv."""
    states = [0x85, 0x3A, 0xFF]  # (A+Select+Down), etc.
    exp = golden_nes(states)

    chip, prog = await setup_extra(dut, "nes.chio", ui_hi=1 << 3)
    pad = NesController(states)
    buttons: list[int] = []

    with chip.with_hook(pad):
        await chip.start_lanes(prog, 0)
        for k in range(len(states)):
            await chip.push_tx(0, 0)  # trigger one latch+read cycle
            (btn,) = await chip.pop_rx_many(0, 1, label=f"nes poll {k}")
            buttons.append(btn)

    actual = {"buttons": buttons}
    compare_and_report(dut._log, "NES Gamepad", exp, actual, f"buttons={[hex(b) for b in buttons]}")


# ==================== 4-LANE CONCURRENT ====================

@cocotb.test()
async def test_concurrent_4_lanes(dut):
    """4 distinct protocols simultaneously: UART 1M + 10BASE-T 10M + SPI0 + I2C 400k."""
    uart_tx = [0x55, 0xA3]
    eth_data = [0x1234, 0xABCD]
    spi_tx, spi_miso = [0xA5, 0x3C], [0x5A, 0xC3]
    i2c_tx = [0xA0, 0x55]
    exp = golden_concurrent(uart_tx, 60, eth_data, spi_tx, spi_miso, i2c_tx)

    chip, prog = await setup_extra(dut, "concurrent.chio", uio=0b11)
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
        (u_status,) = await chip.pop_rx_many(0, 1, max_polls=600, label="conc uart status")
        spi_rx = await chip.pop_rx_many(2, 2, max_polls=600, label="conc spi rx")
        ack0, ack1, i_status = await chip.pop_rx_many(3, 3, max_polls=600, label="conc i2c")

    eth_words, eth_widths = eth_mon.decode()
    u_offsets = [e - uart_mon.edges[0] for e in uart_mon.edges[:8]] if len(uart_mon.edges) >= 8 else []

    actual = {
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
    }
    compare_and_report(
        dut._log, "4-Lane Concurrent", exp, actual,
        f"U={uart_mon.rx}, E_w={eth_widths}, S={spi_rx}, I={i2c_slave.rx}, LATE=(0,0)",
    )
