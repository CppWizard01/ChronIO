from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional, Sequence

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from sw.chio import CompiledProgram, assemble_chio, assemble_file
from verification.coverage import functional_cov as fcov

HALF_SCK = 4  # 60 MHz / 8 = 7.5 MHz Host SPI

class ChronIODriver:

    def __init__(self, dut) -> None:
        self.dut = dut
        self.sck = 0
        self.cs_n = 1
        self.mosi = 0
        self.ext_ui = 0   # ui_in[7:3]
        self.ext_uio = 0  # uio_in[7:0]
        self.cycle = 0
        self.hook: Optional[Callable[["ChronIODriver"], None]] = None
        self._clk_started = False
        self._sram = getattr(dut, "sram", None)
        self._any_lane_running = False
        self._in_host_read_imem = False

    def start_clock(self, period_ns: int = 10) -> None:
        if not self._clk_started:
            cocotb.start_soon(Clock(self.dut.clk, period_ns, unit="ns").start())
            self._clk_started = True

    def drive_inputs(self) -> None:
        self.dut.ui_in.value = (
            (self.sck & 1)
            | ((self.cs_n & 1) << 1)
            | ((self.mosi & 1) << 2)
            | (self.ext_ui & 0xF8)
        )
        self.dut.uio_in.value = self.ext_uio & 0xFF

    @property
    def uo_out(self) -> int:
        return int(self.dut.uo_out.value)

    @property
    def uio_out(self) -> int:
        return int(self.dut.uio_out.value)

    @property
    def uio_oe(self) -> int:
        return int(self.dut.uio_oe.value)

    async def tick(self, cycles: int = 1) -> None:
        if cycles <= 0:
            return
        sample_cov = fcov.is_enabled() and self._any_lane_running and (self._sram is not None)
        if self.hook is None and not sample_cov:
            self.drive_inputs()
            await ClockCycles(self.dut.clk, cycles)
            await FallingEdge(self.dut.clk)
            self.cycle += cycles
            return
        for _ in range(cycles):
            self.drive_inputs()
            do_fetch = (
                sample_cov
                and not self._in_host_read_imem
                and int(self._sram.A_MEN.value) == 1
                and int(self._sram.A_REN.value) == 1
                and int(self._sram.A_WEN.value) == 0
            )
            await RisingEdge(self.dut.clk)
            await FallingEdge(self.dut.clk)
            self.cycle += 1
            if do_fetch:
                fcov.record_exec_word(int(self._sram.A_DOUT.value))
            if self.hook is not None:
                self.hook(self)

    async def reset(self, ui_hi: int = 0, uio: int = 0) -> None:
        self.start_clock()
        self.hook = None
        self.cycle = 0
        self._any_lane_running = False
        self._in_host_read_imem = False
        self.dut.ena.value = 1
        self.sck = 0
        self.cs_n = 1
        self.mosi = 0
        self.ext_ui = ui_hi & 0xF8
        self.ext_uio = uio & 0xFF
        self.dut.rst_n.value = 0
        self.drive_inputs()
        await ClockCycles(self.dut.clk, 6)
        await FallingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        await ClockCycles(self.dut.clk, 4)
        await FallingEdge(self.dut.clk)

    async def _spi_xfer_byte(self, tx: int) -> int:
        rx = 0
        for b in range(7, -1, -1):
            self.mosi = (tx >> b) & 1
            self.sck = 0
            await self.tick(HALF_SCK)
            rx = ((rx << 1) | (self.uo_out & 1)) & 0xFF
            self.sck = 1
            await self.tick(HALF_SCK)
        self.sck = 0
        await self.tick(HALF_SCK)
        return rx

    async def spi_xfer(self, tx_bytes: Sequence[int]) -> list[int]:
        is_read_imem = bool(tx_bytes and (tx_bytes[0] & 0xFF) == 0x02)
        if tx_bytes:
            fcov.record_host_cmd(tx_bytes[0])
        self._in_host_read_imem = is_read_imem
        rx: list[int] = []
        try:
            self.cs_n = 0
            await self.tick(4)
            for b in tx_bytes:
                rx.append(await self._spi_xfer_byte(b & 0xFF))
            await self.tick(4)
            self.cs_n = 1
            await self.tick(4)
        finally:
            self._in_host_read_imem = False
        return rx

    async def read_id(self) -> bytes:
        rx = await self.spi_xfer([0x00] + [0] * 8)
        return bytes(rx[1:])

    async def write_imem(self, words: Sequence[int], addr: int = 0) -> None:
        tx = [0x01, (addr >> 8) & 0x03, addr & 0xFF]
        for w in words:
            tx.extend([(w >> 24) & 0xFF, (w >> 16) & 0xFF, (w >> 8) & 0xFF, w & 0xFF])
        await self.spi_xfer(tx)

    @contextmanager
    def with_hook(self, fn: Optional[Callable[["ChronIODriver"], None]]):
        prev = self.hook
        self.hook = fn
        try:
            yield
        finally:
            self.hook = prev

    async def load_chio(
        self,
        path: str | Path,
        *,
        replace: Optional[tuple[str, str]] = None,
    ) -> CompiledProgram:
        p = Path(path)
        if replace is None:
            prog = assemble_file(p)
        else:
            src = p.read_text(encoding="utf-8")
            old, new = replace
            if old not in src:
                raise ValueError(f"pattern {old!r} not found in {p}")
            prog = assemble_chio(src.replace(old, new, 1), filename=str(p))
        await self.write_imem(prog.words, 0)
        return prog

    async def lane_start(self, lane: int, pc: int) -> None:
        self._any_lane_running = True
        fcov.record_lane(lane)
        await self.spi_xfer([0x03, 0xE8 | (lane & 0x03), (pc >> 8) & 0x03, pc & 0xFF])

    async def lane_stop(self, lane: int) -> None:
        await self.spi_xfer([0x03, 0xB0 | (lane & 0x03)])

    async def start_lanes(self, prog: CompiledProgram, *lanes: int) -> None:
        for lane in lanes:
            await self.lane_start(lane, prog.lane_pcs[lane])

    async def push_tx(self, lane: int, word: int) -> None:
        await self.spi_xfer([0x04, lane & 0x03, (word >> 8) & 0xFF, word & 0xFF])

    async def push_tx_many(self, lane: int, words: Sequence[int]) -> None:
        for w in words:
            await self.push_tx(lane, w)

    async def live_status(self) -> int:
        return (await self.spi_xfer([0x06]))[0]

    async def rx_ready(self, lane: int) -> bool:
        return bool(((await self.live_status()) >> (4 + (lane & 0x03))) & 1)

    async def pop_rx(self, lane: int) -> int:
        rx = await self.spi_xfer([0x05, lane & 0x03, 0x00, 0x00])
        return ((rx[2] << 8) | rx[3]) & 0xFFFF

    async def wait_rx(self, lane: int, max_polls: int = 200, step: int = 32) -> bool:
        for _ in range(max_polls):
            if await self.rx_ready(lane):
                return True
            await self.tick(step)
        return False

    async def pop_rx_many(
        self,
        lane: int,
        count: int,
        *,
        max_polls: int = 200,
        step: int = 32,
        label: str = "word",
    ) -> list[int]:
        out: list[int] = []
        for k in range(count):
            assert await self.wait_rx(lane, max_polls=max_polls, step=step), (
                f"timeout waiting for {label} {k}"
            )
            out.append(await self.pop_rx(lane))
        return out
