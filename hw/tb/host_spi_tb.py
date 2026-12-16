from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer


def _clear_inputs(dut) -> None:
    dut.sck.value = 0
    dut.cs_n.value = 1
    dut.mosi.value = 0
    dut.imem_dout.value = 0
    dut.rx_dout.value = 0
    dut.rx_rdy.value = 0
    dut.tx_rdy.value = 0xF
    dut.lane_en.value = 0
    dut.lane_halt.value = 0


async def _spi_xfer_byte(dut, tx_byte: int, half_clks: int = 8) -> tuple[int, list[dict]]:
    """Transfer 1 Mode-0 SPI byte while recording all control pulses each sys_clk."""
    events: list[dict] = []
    rx_byte = 0
    for bit_idx in range(7, -1, -1):
        dut.mosi.value = (tx_byte >> bit_idx) & 1
        dut.sck.value = 0
        for _ in range(half_clks):
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            events.append(_sample_events(dut))
        miso_bit = int(dut.miso.value) & 1
        rx_byte = (rx_byte << 1) | miso_bit
        dut.sck.value = 1
        for _ in range(half_clks):
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            events.append(_sample_events(dut))
    dut.sck.value = 0
    return rx_byte, events


def _safe_int(val) -> int:
    return int(val) if val.is_resolvable else 0


def _sample_events(dut) -> dict:
    return {
        "rx_re": _safe_int(dut.rx_re.value),
        "fifo_lane": _safe_int(dut.fifo_lane.value),
        "cfg_lane": _safe_int(dut.cfg_lane.value),
        "cfg_en_we": _safe_int(dut.cfg_en_we.value),
        "cfg_en": _safe_int(dut.cfg_en.value),
        "cfg_halt_we": _safe_int(dut.cfg_halt_we.value),
        "cfg_halt": _safe_int(dut.cfg_halt.value),
        "cfg_pc_we": _safe_int(dut.cfg_pc_we.value),
        "cfg_pc": _safe_int(dut.cfg_pc.value),
    }


async def _run_fifo_model(dut, rx_fifos: list[deque[int]], pop_log: list[tuple[int, int]]) -> None:
    """Combinational-head FIFO model synced to sys_clk edges."""
    while True:
        lane = _safe_int(dut.fifo_lane.value) & 3
        dut.rx_rdy.value = sum((1 << idx) for idx, q in enumerate(rx_fifos) if q)
        dut.rx_dout.value = rx_fifos[lane][0] if rx_fifos[lane] else 0
        await RisingEdge(dut.clk)
        if _safe_int(dut.rx_re.value) == 1:
            assert rx_fifos[lane], f"Unexpected rx_re on empty lane {lane}"
            popped = rx_fifos[lane].popleft()
            pop_log.append((lane, popped))
        await Timer(1, unit="ns")
        lane = _safe_int(dut.fifo_lane.value) & 3
        dut.rx_rdy.value = sum((1 << idx) for idx, q in enumerate(rx_fifos) if q)
        dut.rx_dout.value = rx_fifos[lane][0] if rx_fifos[lane] else 0


async def _cs_begin(dut) -> None:
    dut.cs_n.value = 0
    for _ in range(4):
        await RisingEdge(dut.clk)


async def _cs_end(dut) -> None:
    dut.sck.value = 0
    dut.cs_n.value = 1
    for _ in range(6):
        await RisingEdge(dut.clk)


@cocotb.test()
async def test_host_spi_fixes(dut):
    """Verify READ_ID, peek-then-pop POP_RX_FIFO, and atomic LANE_CTRL set_pc."""
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())
    _clear_inputs(dut)
    dut.rst.value = 1
    for _ in range(4):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)

    rx_fifos = [deque(), deque([0x1234, 0xABCD]), deque([0x1122, 0x3344, 0x5566]), deque()]
    pop_log: list[tuple[int, int]] = []
    cocotb.start_soon(_run_fifo_model(dut, rx_fifos, pop_log))

    # 1. READ_ID -> b"ChronIO\x00"
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x00)
    id_bytes = bytes([(await _spi_xfer_byte(dut, 0x00))[0] for _ in range(8)])
    await _cs_end(dut)
    assert id_bytes == b"ChronIO\x00", f"Expected b'ChronIO\\x00', got {id_bytes!r}"

    # 2. Single-word POP_RX_FIFO on lane 1 must leave 0xABCD untouched!
    pop_log.clear()
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x05)
    await _spi_xfer_byte(dut, 0x01)
    hi, _ = await _spi_xfer_byte(dut, 0x00)
    lo, _ = await _spi_xfer_byte(dut, 0x00)
    await _cs_end(dut)
    assert ((hi << 8) | lo) == 0x1234, f"Expected 0x1234, got {((hi << 8) | lo):#06x}"
    assert pop_log == [(1, 0x1234)], f"Single pop popped wrong words: {pop_log}"
    assert list(rx_fifos[1]) == [0xABCD], f"W1 corrupted after single pop: {list(rx_fifos[1])}"

    # Follow-up single-word read gets the preserved 0xABCD
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x05)
    await _spi_xfer_byte(dut, 0x01)
    hi, _ = await _spi_xfer_byte(dut, 0x00)
    lo, _ = await _spi_xfer_byte(dut, 0x00)
    await _cs_end(dut)
    assert ((hi << 8) | lo) == 0xABCD
    assert list(rx_fifos[1]) == []

    # 3. 2-word burst POP_RX_FIFO on lane 2 returns [0x1122, 0x3344] and preserves 0x5566
    pop_log.clear()
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x05)
    await _spi_xfer_byte(dut, 0x02)
    w0 = ((await _spi_xfer_byte(dut, 0x00))[0] << 8) | (await _spi_xfer_byte(dut, 0x00))[0]
    w1 = ((await _spi_xfer_byte(dut, 0x00))[0] << 8) | (await _spi_xfer_byte(dut, 0x00))[0]
    await _cs_end(dut)
    assert [w0, w1] == [0x1122, 0x3344], f"Burst got {[hex(w0), hex(w1)]}"
    assert pop_log == [(2, 0x1122), (2, 0x3344)], f"Burst pops mismatch: {pop_log}"
    assert list(rx_fifos[2]) == [0x5566], f"Trailing word corrupted: {list(rx_fifos[2])}"

    # 4. LANE_CTRL with set_pc=1 (en_we=1, en=1, halt_we=1, halt=0, set_pc=1, lane=2, pc=0x015A)
    b1 = (1 << 7) | (1 << 6) | (1 << 5) | (0 << 4) | (1 << 3) | 2
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x03)
    _, ev_b1 = await _spi_xfer_byte(dut, b1)
    _, ev_pch = await _spi_xfer_byte(dut, 0x01)
    _, ev_pcl = await _spi_xfer_byte(dut, 0x5A)
    await _cs_end(dut)

    assert all(e["cfg_en_we"] == 0 and e["cfg_halt_we"] == 0 and e["cfg_pc_we"] == 0 for e in ev_b1 + ev_pch), (
        "LANE_CTRL pulsed en_we/halt_we before Lctrl_pcl"
    )
    pcl_pulses = [e for e in ev_pcl if e["cfg_pc_we"] == 1]
    assert len(pcl_pulses) == 1, f"Expected 1 cfg_pc_we pulse, got {len(pcl_pulses)}"
    p = pcl_pulses[0]
    assert (p["cfg_en_we"], p["cfg_en"], p["cfg_halt_we"], p["cfg_halt"], p["cfg_lane"], p["cfg_pc"]) == (
        1, 1, 1, 0, 2, 0x015A
    ), f"Atomic LANE_CTRL mismatch: {p}"

    # 5. LANE_CTRL with set_pc=0 pulses cfg_en_we immediately on Lctrl_b1 without cfg_pc_we
    b1_imm = (1 << 7) | (0 << 6) | (0 << 3) | 1
    await _cs_begin(dut)
    await _spi_xfer_byte(dut, 0x03)
    _, ev_imm = await _spi_xfer_byte(dut, b1_imm)
    await _cs_end(dut)
    imm_pulses = [e for e in ev_imm if e["cfg_en_we"] == 1]
    assert len(imm_pulses) == 1 and imm_pulses[0]["cfg_pc_we"] == 0 and imm_pulses[0]["cfg_en"] == 0
