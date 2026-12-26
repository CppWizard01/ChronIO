"""CRV Driver wrapping `ChronIODriver` with extra Host SPI & reset primitives."""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

from cocotb.triggers import ClockCycles, FallingEdge

from verification.chronio_driver import HALF_SCK, ChronIODriver
from verification.crv.interface import ChronIOInterface
from verification.crv.monitor import CoverageTracker


class CrvDriver:
    """Drives Host SPI bursts, pin stimuli, mid-byte aborts, and async ena resets."""

    def __init__(
        self,
        dut,
        intf: ChronIOInterface,
        cov: Optional[CoverageTracker] = None,
    ) -> None:
        self.intf = intf
        self.chip = ChronIODriver(dut)
        self.cov = cov

    def _hit_cmd(self, cmd: int) -> None:
        if self.cov is not None:
            self.cov.hit("host_cmds", f"0x{cmd & 0xFF:02x}")

    async def reset(self, ui_hi: int = 0, uio: int = 0) -> None:
        await self.chip.reset(ui_hi=ui_hi, uio=uio)

    async def read_id(self) -> bytes:
        self._hit_cmd(0x00)
        return await self.chip.read_id()

    async def write_imem(self, words: Sequence[int], addr: int = 0) -> None:
        self._hit_cmd(0x01)
        await self.chip.write_imem(words, addr=addr)

    async def read_imem(self, addr: int, count: int) -> list[int]:
        """READ_IMEM (0x02): big-endian 32-bit words starting at rx[3:]."""
        self._hit_cmd(0x02)
        tx = [0x02, (addr >> 8) & 0x03, addr & 0xFF] + [0x00] * (4 * count)
        rx = await self.chip.spi_xfer(tx)
        out: list[int] = []
        for i in range(count):
            b = rx[3 + 4 * i : 3 + 4 * (i + 1)]
            out.append((b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3])
        return out

    async def lane_start(self, lane: int, pc: int) -> None:
        self._hit_cmd(0x03)
        await self.chip.lane_start(lane, pc)

    async def push_tx(self, lane: int, word: int) -> None:
        self._hit_cmd(0x04)
        await self.chip.push_tx(lane, word)

    async def pop_rx(self, lane: int) -> int:
        self._hit_cmd(0x05)
        return await self.chip.pop_rx(lane)

    async def read_status(self) -> Tuple[int, int]:
        """READ_STATUS (0x06): returns (live_status, halt_en_byte) and clears IRQ."""
        self._hit_cmd(0x06)
        rx = await self.chip.spi_xfer([0x06, 0x00])
        return rx[0], rx[1]

    async def wait_rx(self, lane: int, max_polls: int = 200, step: int = 24) -> bool:
        return await self.chip.wait_rx(lane, max_polls=max_polls, step=step)

    async def wait_lane_halt(self, lane: int, *, max_polls: int = 400, step: int = 32) -> bool:
        """Poll READ_STATUS until `lane` reports halted (halt_en[4 + lane] == 1)."""
        for _ in range(max_polls):
            _, halt_en = await self.read_status()
            if (halt_en >> (4 + (lane & 0x03))) & 1:
                return True
            await self.chip.tick(step)
        return False

    async def pop_rx_many(
        self,
        lane: int,
        count: int,
        *,
        max_polls: int = 200,
        step: int = 24,
        label: str = "word",
    ) -> list[int]:
        out: list[int] = []
        for k in range(count):
            assert await self.wait_rx(lane, max_polls=max_polls, step=step), (
                f"timeout waiting for {label} {k} on lane {lane}"
            )
            out.append(await self.pop_rx(lane))
        return out

    async def spi_mid_byte_abort(self, cmd_byte: int, partial_bits: int) -> None:
        """Drop CS_n, clock `1..7` bits of `cmd_byte`, then abort CS_n high mid-byte."""
        self.chip.cs_n = 0
        await self.chip.tick(4)
        for i in range(partial_bits):
            b = 7 - i
            self.chip.mosi = (cmd_byte >> b) & 1
            self.chip.sck = 0
            await self.chip.tick(HALF_SCK)
            self.chip.sck = 1
            await self.chip.tick(HALF_SCK)
        self.chip.sck = 0
        self.chip.cs_n = 1
        await self.chip.tick(6)

    async def pulse_ena_reset(self, cycles: int = 8) -> None:
        """Drop Tiny Tapeout `ena` low mid-execution to verify clean mux reset."""
        self.intf.ena = 0
        self.chip.drive_inputs()
        await ClockCycles(self.intf.dut.clk, cycles)
        await FallingEdge(self.intf.dut.clk)
        self.chip.cycle += cycles
        self.intf.ena = 1
        self.chip.cs_n = 1
        self.chip.sck = 0
        self.chip.mosi = 0
        self.chip.drive_inputs()
        await ClockCycles(self.intf.dut.clk, 6)
        await FallingEdge(self.intf.dut.clk)
        self.chip.cycle += 6
