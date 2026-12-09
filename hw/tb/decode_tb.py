import random
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sw.chronio_isa import IN_SRCS, OPCODES, OUT_DSTS
from sw.chronio_iss import decode_cnt4, decode_instr, get_bits

FLAG_NAMES = (
    "is_sys", "is_jmp", "is_call", "is_ret", "is_wait", "is_out", "is_in",
    "is_set", "is_mov", "is_push", "is_pull", "is_ldi", "is_alu", "is_bit",
    "is_link", "is_xchg", "is_loop",
)

async def _check_decode(dut, label: str, word: int, has_link: int) -> None:
    dut.instr.value = word
    dut.has_link.value = has_link
    await Timer(1, unit="ns")

    op, exp_dly, exp_ss, f = decode_instr(word)

    assert int(dut.delay.value) == exp_dly, f"{label} delay"
    assert int(dut.sideset.value) == exp_ss, f"{label} sideset"

    expected_flag = None
    if op == "SYS" and f["sub"] <= 7:
        expected_flag = "is_sys"
    elif op == "WAIT" and f["mode"] <= 3:
        expected_flag = "is_wait"
    elif op == "LINK" and has_link and f["fn"] <= 6:
        expected_flag = "is_link"
    elif op in OPCODES and op not in ("SYS", "WAIT", "LINK"):
        expected_flag = f"is_{op.lower()}"

    for flag in FLAG_NAMES:
        exp_val = int(flag == expected_flag)
        act_val = int(getattr(dut, flag).value)
        assert act_val == exp_val, (
            f"{label} op={op} has_link={has_link} {flag}: expected {exp_val}, got {act_val}"
        )

    # 3. Direct bit slices & sanitized fields
    assert int(dut.sub4.value) == get_bits(word, 15, 4)
    assert int(dut.addr.value) == get_bits(word, 0, 10)
    assert int(dut.imm16.value) == get_bits(word, 0, 16)
    assert int(dut.imm8.value) == get_bits(word, 0, 8)
    assert int(dut.imm_en.value) == get_bits(word, 8, 1)
    assert int(dut.sys_arg.value) == get_bits(word, 0, 15)
    assert int(dut.pin_sel.value) == get_bits(word, 10, 4)
    assert int(dut.sfr_dst.value) == get_bits(word, 14, 5)
    assert int(dut.sfr_src.value) == get_bits(word, 9, 5)
    assert int(dut.mov_op.value) == get_bits(word, 7, 2)
    assert int(dut.bit_fn.value) == get_bits(word, 17, 2)
    assert int(dut.bit_idx.value) == get_bits(word, 0, 4)
    assert int(dut.rt_gpr.value) == get_bits(word, 0, 3)

    assert int(dut.at.value) == get_bits(word, 18, 1)
    assert int(dut.ser.value) == (get_bits(word, 5, 1) & has_link)
    assert int(dut.cnt5.value) == decode_cnt4(get_bits(word, 8, 4))
    assert int(dut.cnt_raw_lsb.value) == get_bits(word, 8, 1)

    raw_io_sel = get_bits(word, 12, 4)
    assert int(dut.out_dst.value) == (OUT_DSTS["NULL"] if raw_io_sel > 4 else raw_io_sel)
    assert int(dut.in_src.value) == (IN_SRCS["NULL"] if raw_io_sel > 4 else raw_io_sel)

    raw_io_op = get_bits(word, 6, 2)
    assert int(dut.io_op.value) == (0 if raw_io_op == 3 else raw_io_op)

    assert int(dut.set_dir.value) == get_bits(word, 15, 1)
    assert int(dut.set_hi.value) == get_bits(word, 14, 1)
    assert int(dut.fifo_blk.value) == get_bits(word, 18, 1)
    assert int(dut.fifo_cond.value) == get_bits(word, 17, 1)
    assert int(dut.wait_mode.value) == get_bits(word, 16, 2)
    assert int(dut.wait_pol.value) == get_bits(word, 14, 2)
    assert int(dut.wait_src_a.value) == get_bits(word, 10, 4)
    assert int(dut.wait_src_b.value) == get_bits(word, 6, 4)
    assert int(dut.wait_tmo_en.value) == get_bits(word, 5, 1)
    assert int(dut.wait_sync_tcmp.value) == get_bits(word, 4, 1)
    assert int(dut.loop_use_x.value) == get_bits(word, 18, 1)
    assert int(dut.loop_cnt5.value) == decode_cnt4(get_bits(word, 14, 4))
    assert int(dut.loop_len5.value) == decode_cnt4(get_bits(word, 10, 4))

    # 4. Opcode-muxed register fields verified against decode_instr(word)
    if op == "LDI":
        assert int(dut.rd_gpr.value) == f["rd"]
    elif op == "ALU":
        assert int(dut.rd_gpr.value) == f["rd"]
        assert int(dut.rs_gpr.value) == f["rs"]
        assert int(dut.rt_gpr.value) == (f["rt_imm8"] & 7)
    elif op == "BIT":
        assert int(dut.rd_gpr.value) == f["rd"]
        assert int(dut.rs_gpr.value) == f["rs"]
    elif op == "MOV":
        assert int(dut.rd_gpr.value) == (f["dst"] & 7)
        assert int(dut.rs_gpr.value) == (f["src"] & 7)
    elif op == "LINK":
        assert int(dut.rs_gpr.value) == f["reg_sel"]


@cocotb.test()
async def decode_tb(dut):

    for opcode in range(32):
        hdr = (opcode << 27) | ((opcode & 0x1F) << 22) | ((opcode & 0x7) << 19)
        for has_link in (0, 1):
            for n in range(16):
                operand = (n << 15) | (n << 12) | (n << 8) | ((n & 3) << 6) | (1 << 5) | n
                await _check_decode(dut, f"Sweep op={opcode} n={n}", hdr | operand, has_link)

    rng = random.Random(0xDEC0DE)
    for i in range(2000):
        word = rng.getrandbits(32)
        for has_link in (0, 1):
            await _check_decode(dut, f"Rand {i}", word, has_link)
