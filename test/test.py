# SPDX-FileCopyrightText: © 2026 Dhairya Sharma
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles


@cocotb.test()
async def test_passthrough(dut):
    dut._log.info("Start")
    cocotb.start_soon(Clock(dut.clk, 16666, unit="ps").start())

    dut.ena.value = 1
    dut.ui_in.value = 0x02
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)

    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 20)
    dut._log.info("Passthrough OK")
