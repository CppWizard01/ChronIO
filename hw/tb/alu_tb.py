import random
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sw.chronio_isa import ALU_OPS
from sw.chronio_iss import alu_exec

MASK16 = 0xFFFF
ALU_NAMES = {v: k for k, v in ALU_OPS.items()}
EDGE_VALS = (0x0000, 0x0001, 0x7FFF, 0x8000, 0xFFFF)


async def _check_vec(dut, label: str, op: int, a: int, b: int, c_in: int) -> None:
    dut.a.value = a
    dut.b.value = b
    dut.cin.value = c_in
    dut.fn.value = op

    await Timer(1, unit="ns")

    exp_y, exp_z, exp_cout, exp_we = alu_exec(op, a, b, c_in)
    act_y = int(dut.y.value)
    act_z = int(dut.z.value)
    act_cout = int(dut.cout.value)
    act_we = int(dut.we.value)

    assert (act_y, act_z, act_cout, act_we) == (exp_y, exp_z, exp_cout, exp_we), (
        f"{label} [{ALU_NAMES[op]}] a=0x{a:04X}, b=0x{b:04X}, cin={c_in} | "
        f"Expected (y=0x{exp_y:04X}, z={exp_z}, cout={exp_cout}, we={exp_we}), "
        f"Got (y=0x{act_y:04X}, z={act_z}, cout={act_cout}, we={act_we})"
    )


@cocotb.test()
async def alu_tb(dut):
    valid_ops = list(ALU_NAMES.keys())

    # 1. corner cases (5x5 edge values x 16 ops x 2 cin = 800 vectors)
    for op in valid_ops:
        for a in EDGE_VALS:
            for b in EDGE_VALS:
                for c_in in (0, 1):
                    await _check_vec(dut, "Edge", op, a, b, c_in)

    # 2. Reproducible constrained-random fuzzing (2,000 vectors)
    rng = random.Random(0xC4010)
    for i in range(2000):
        a = rng.randint(0, MASK16)
        b = rng.randint(0, MASK16)
        c_in = rng.randint(0, 1)
        op = rng.choice(valid_ops)
        await _check_vec(dut, f"Iter {i}", op, a, b, c_in)
