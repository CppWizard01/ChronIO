"""Two-chip asynchronous clock-drift tests for UART, SPI0, I2C, USB LS, and CAN."""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Combine, Timer

from sw.chio import assemble_chio
from verification.common.crc import crc16_usb
from verification.common.driver import ChronIODriver
from verification.protocols.golden import golden_can
from verification.protocols.sigrok import (
    NETWORK_DIR,
    SERIAL_DIR,
    get_bit,
    verify_rtl_frozen,
)

PERIOD_NOM_PS = 16666   # 60.002 MHz
DRIFT_1P5 = (16920, 16420)  # -1.50%, +1.50%
DRIFT_2P0 = (17006, 16340)  # -2.00%, +2.00%

MODE_ISOLATED = 0
MODE_UART = 1
MODE_SPI0 = 2
MODE_I2C = 3
MODE_USB_LS = 4
MODE_CAN = 5

class ChipPortAdapter:
    def __init__(self, dut, suffix: str) -> None:
        self.clk = getattr(dut, f"clk_{suffix}")
        self.rst_n = getattr(dut, f"rst_n_{suffix}")
        self.ena = getattr(dut, f"ena_{suffix}")
        self.ui_in = getattr(dut, f"ui_in_{suffix}")
        self.uio_in = getattr(dut, f"uio_in_{suffix}")
        self.uo_out = getattr(dut, f"uo_out_{suffix}")
        self.uio_out = getattr(dut, f"uio_out_{suffix}")
        self.uio_oe = getattr(dut, f"uio_oe_{suffix}")

async def _start_async_clocks(dut, period_a_ps: int, period_b_ps: int, phase_b_ps: int = 3719) -> None:
    dut.bus_mode.value = MODE_ISOLATED
    cocotb.start_soon(Clock(dut.clk_a, period_a_ps, unit="ps").start())

    async def _clk_b() -> None:
        await Timer(phase_b_ps, unit="ps")
        await Clock(dut.clk_b, period_b_ps, unit="ps").start()

    cocotb.start_soon(_clk_b())
    await Timer(phase_b_ps + max(period_a_ps, period_b_ps), unit="ps")

def _make_drivers(dut) -> tuple[ChronIODriver, ChronIODriver]:
    chip_a = ChronIODriver(ChipPortAdapter(dut, "a"))
    chip_b = ChronIODriver(ChipPortAdapter(dut, "b"))
    # Clocks are already driven asynchronously by `_start_async_clocks`.
    chip_a._clk_started = True
    chip_b._clk_started = True
    return chip_a, chip_b

async def _reset_pair(chip_a: ChronIODriver, chip_b: ChronIODriver, *, ui_hi_a=0, ui_hi_b=0, uio=0) -> None:
    await Combine(
        cocotb.start_soon(chip_a.reset(ui_hi=ui_hi_a, uio=uio)),
        cocotb.start_soon(chip_b.reset(ui_hi=ui_hi_b, uio=uio)),
    )

def _drift_pct(period_b_ps: int) -> str:
    pct = (PERIOD_NOM_PS / period_b_ps - 1.0) * 100.0
    return f"{pct:+.2f}%"

@cocotb.test()
@cocotb.parametrize(period_b_ps=DRIFT_1P5)
async def test_two_chip_uart_drift(dut, period_b_ps: int):
    verify_rtl_frozen()
    await _start_async_clocks(dut, PERIOD_NOM_PS, period_b_ps)
    chip_a, chip_b = _make_drivers(dut)
    await _reset_pair(chip_a, chip_b, ui_hi_a=1 << 3, ui_hi_b=1 << 3)

    src = (SERIAL_DIR / "uart.chio").read_text(encoding="utf-8").replace(".const TPER 521", ".const TPER 60", 1)
    prog = assemble_chio(src, filename="uart_2chip.chio")
    await Combine(
        cocotb.start_soon(chip_a.write_imem(prog.words, 0)),
        cocotb.start_soon(chip_b.write_imem(prog.words, 0)),
    )

    msg_a2b = [0x55, 0xA3, 0x00, 0xFF]
    msg_b2a = [0xCA, 0xFE, 0x12, 0x34]
    # Start both TX lanes first (TX FIFOs empty -> both drive idle HIGH = 1),
    # then connect the bus and arm RX lanes so neither sees a reset-low fake start bit.
    await chip_a.lane_start(0, prog.lane_pcs[0])
    await chip_b.lane_start(0, prog.lane_pcs[0])
    await chip_a.tick(24)
    dut.bus_mode.value = MODE_UART
    await chip_a.lane_start(1, prog.lane_pcs[1])
    await chip_b.lane_start(1, prog.lane_pcs[1])
    await chip_a.tick(24)
    await chip_a.push_tx_many(0, msg_a2b)
    await chip_b.push_tx_many(0, msg_b2a)

    rx_b = await chip_b.pop_rx_many(1, len(msg_a2b), max_polls=600, step=48, label="2chip uart A->B")
    rx_a = await chip_a.pop_rx_many(1, len(msg_b2a), max_polls=600, step=48, label="2chip uart B->A")
    assert rx_b == msg_a2b, f"UART A->B drift {_drift_pct(period_b_ps)} got={rx_b} exp={msg_a2b}"
    assert rx_a == msg_b2a, f"UART B->A drift {_drift_pct(period_b_ps)} got={rx_a} exp={msg_b2a}"
    dut._log.info(
        f"[PASS] 2-chip UART 1 Mbaud ({_drift_pct(period_b_ps):>6s}) | A->B={[f'{x:02X}' for x in rx_b]} "
        f"B->A={[f'{x:02X}' for x in rx_a]}"
    )

@cocotb.test()
@cocotb.parametrize(period_b_ps=DRIFT_2P0)
async def test_two_chip_spi_async(dut, period_b_ps: int):
    verify_rtl_frozen()
    await _start_async_clocks(dut, PERIOD_NOM_PS, period_b_ps)
    chip_a, chip_b = _make_drivers(dut)
    await _reset_pair(chip_a, chip_b, ui_hi_b=1 << 6)  # idle CS_n=1 into B

    prog = await chip_a.load_chio(SERIAL_DIR / "spi0.chio")
    await chip_b.write_imem(prog.words, 0)

    tx_bytes = [0xA5, 0x3C, 0x91, 0x0F]
    await chip_a.push_tx_many(0, tx_bytes)

    dut.bus_mode.value = MODE_SPI0
    await chip_b.lane_start(1, prog.lane_pcs[1])
    await chip_a.tick(24)
    await chip_a.lane_start(0, prog.lane_pcs[0])

    rx_b = await chip_b.pop_rx_many(1, len(tx_bytes), max_polls=600, step=32, label="2chip spi B")
    assert rx_b == tx_bytes, f"SPI A->B drift {_drift_pct(period_b_ps)} got={rx_b} exp={tx_bytes}"
    dut._log.info(
        f"[PASS] 2-chip SPI0 ext_clk ({_drift_pct(period_b_ps):>6s}) | A->B={[f'{x:02X}' for x in rx_b]}"
    )

@cocotb.test()
@cocotb.parametrize(period_b_ps=DRIFT_2P0)
async def test_two_chip_i2c_async(dut, period_b_ps: int):
    verify_rtl_frozen()
    await _start_async_clocks(dut, PERIOD_NOM_PS, period_b_ps)
    chip_a, chip_b = _make_drivers(dut)
    await _reset_pair(chip_a, chip_b, uio=0b11)

    prog = await chip_a.load_chio(SERIAL_DIR / "i2c.chio")
    await chip_b.write_imem(prog.words, 0)

    tx_bytes = [0xA0, 0x55, 0x3C]
    await chip_a.push_tx_many(0, tx_bytes)

    dut.bus_mode.value = MODE_I2C
    await chip_b.lane_start(1, prog.lane_pcs[1])
    await chip_a.tick(24)
    await chip_a.lane_start(0, prog.lane_pcs[0])

    rx_b = await chip_b.pop_rx_many(1, len(tx_bytes), max_polls=800, step=48, label="2chip i2c B")
    ack_a = [w & 1 for w in await chip_a.pop_rx_many(0, len(tx_bytes), max_polls=800, step=48, label="2chip i2c ACK")]
    assert rx_b == tx_bytes, f"I2C A->B drift {_drift_pct(period_b_ps)} got={rx_b} exp={tx_bytes}"
    assert ack_a == [0] * len(tx_bytes), f"I2C ACK B->A drift {_drift_pct(period_b_ps)} got={ack_a}"
    dut._log.info(
        f"[PASS] 2-chip I2C 400 kHz  ({_drift_pct(period_b_ps):>6s}) | A->B={[f'{x:02X}' for x in rx_b]} ACKs={ack_a}"
    )

@cocotb.test()
@cocotb.parametrize(period_b_ps=DRIFT_1P5)
async def test_two_chip_usb_ls_dpll(dut, period_b_ps: int):
    verify_rtl_frozen()
    await _start_async_clocks(dut, PERIOD_NOM_PS, period_b_ps)
    chip_a, chip_b = _make_drivers(dut)
    await _reset_pair(chip_a, chip_b, ui_hi_b=1 << 3)

    base = (NETWORK_DIR / "usb_ls.chio").read_text(encoding="utf-8")
    # Autonomous inter-chip framing (no shared internal EVT wire between two separate chips!)
    tx_src = base.replace("    wait evt 1              // wait until RX is armed\n    sig 0                   // launch RX", "    nop [15]", 1)
    rx_src = base.replace(
        "    sig 1                   // tell TX we are ready\n    wait evt 0              // start aligned with TX\n    nop                     // enter first bit cleanly\n    in.ser.autopush pins, 16 // continuous destuffer + auto CRC-16",
        "    wait fall pin(RX_DP)    // lock onto async SYNC start edge\n    .set SERDIV = 12        // sample bit 0 near center\n    in.ser.autopush pins, 16 // continuous destuffer + DPLL + auto CRC-16\n    .set SERDIV = DIV       // full bit period for remaining bits",
        1,
    )
    assert tx_src != base and rx_src != base
    prog_a = assemble_chio(tx_src, filename="usb_ls_2chip_tx.chio")
    prog_b = assemble_chio(rx_src, filename="usb_ls_2chip_rx.chio")

    payload = 0xA5FF
    await chip_a.write_imem(prog_a.words, 0)
    await chip_b.write_imem(prog_b.words, 0)
    await chip_a.push_tx(0, payload)

    dut.bus_mode.value = MODE_USB_LS
    await chip_b.lane_start(1, prog_b.lane_pcs[1])
    await chip_a.tick(32)
    await chip_a.lane_start(0, prog_a.lane_pcs[0])
    # Let Chip B see RX_LVL >= 3 before host pops hdr (avoids stalling wait_rx3).
    await chip_a.tick(3200)

    hdr, rx_payload, got_fcs, status, marker = await chip_b.pop_rx_many(
        1, 5, max_polls=1200, step=40, label="2chip usb_ls"
    )
    exp_fcs = crc16_usb(payload)
    assert hdr == 0xC380, f"USB LS hdr mismatch ({_drift_pct(period_b_ps)}): {hdr:#06x}"
    assert rx_payload == payload, f"USB LS payload mismatch ({_drift_pct(period_b_ps)}): {rx_payload:#06x}"
    assert got_fcs == exp_fcs, f"USB LS fcs mismatch ({_drift_pct(period_b_ps)}): {got_fcs:#06x} != {exp_fcs:#06x}"
    assert get_bit(status, 5) == 1, f"USB LS CRCOK=0 ({_drift_pct(period_b_ps)}): status={status:#06x}"
    assert marker == 0x005E, f"USB LS SE0 missing ({_drift_pct(period_b_ps)}): {marker:#06x}"
    dut._log.info(
        f"[PASS] 2-chip USB LS DPLL  ({_drift_pct(period_b_ps):>6s}) | hdr={hdr:#06x} data={rx_payload:#06x} "
        f"fcs={got_fcs:#06x} CRCOK=1 SE0"
    )

@cocotb.test()
@cocotb.parametrize(period_b_ps=DRIFT_1P5)
async def test_two_chip_can_dpll(dut, period_b_ps: int):
    verify_rtl_frozen()
    await _start_async_clocks(dut, PERIOD_NOM_PS, period_b_ps)
    chip_a, chip_b = _make_drivers(dut)
    await _reset_pair(chip_a, chip_b, ui_hi_b=1 << 3)

    std_id, dlc, payload = 0x123, 2, 0xFC1F
    exp = golden_can(payload, std_id=std_id, dlc=dlc)

    base = (NETWORK_DIR / "can.chio").read_text(encoding="utf-8")
    tx_src = base.replace(
        "    wait evt 1              // wait until RX lane is armed\n    sig 0                   // launch RX lane",
        "    nop [15]",
        1,
    )
    rx_src = base.replace(
        "    .lccfg stuff_len=5 stuff_same stream crc_auto",
        "    .lccfg stuff_len=5 stuff_same dpll stream crc_auto",
        1,
    ).replace(
        "    sig 1                   // tell TX we are ready\n    wait evt 0              // start aligned with TX\n    nop [6]                 // sample near mid-bit\n    in.ser.autopush pins, 16 // 0-gap continuous RX destuffer + auto CRC",
        "    wait fall pin(RX)       // lock onto async SOF falling edge\n    .set SERDIV = 22        // sample bit 0 near center\n    in.ser.autopush pins, 16 // 0-gap continuous RX destuffer + DPLL\n    .set SERDIV = DIV       // full bit period for remaining bits",
        1,
    )
    assert tx_src != base and rx_src != base
    prog_a = assemble_chio(tx_src, filename="can_2chip_tx.chio")
    prog_b = assemble_chio(rx_src, filename="can_2chip_rx.chio")

    await chip_a.write_imem(prog_a.words, 0)
    await chip_b.write_imem(prog_b.words, 0)
    await chip_a.push_tx_many(0, [(std_id << 4) | dlc, payload])

    dut.bus_mode.value = MODE_CAN
    await chip_b.lane_start(1, prog_b.lane_pcs[1])
    await chip_a.tick(32)
    await chip_a.lane_start(0, prog_a.lane_pcs[0])

    rx_words = await chip_b.pop_rx_many(1, 3, max_polls=1600, step=60, label="2chip can")
    assert rx_words == exp["words"], (
        f"CAN A->B drift {_drift_pct(period_b_ps)} got={[hex(w) for w in rx_words]} "
        f"exp={[hex(w) for w in exp['words']]}"
    )
    dut._log.info(
        f"[PASS] 2-chip CAN 2.0A DPLL({_drift_pct(period_b_ps):>6s}) | id={std_id:#x} data={payload:#06x} "
        f"crc15={exp['crc15']:#06x} words={[f'{w:04X}' for w in rx_words]}"
    )
