"""Unit tests for the ChronIO Python DSL and two-pass assembler."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sw.asm import (
    alu, assemble, bit_op, call, halt, in_, irq, jump, label, ldi,
    link, mov, nop, out, pack_op, pull, push, repeat, repeat_x, ret, save_hex,
    set_pins, sync, to_hex, wait_evt, wait_fifo, wait_pin, wait_ser,
    wait_time, xchg,
)
from sw.chronio_isa import ALU_OPS, COND_CODES, OPCODE_FIELDS, OPCODE_NAMES, SFRS, unpack_instr


def _decode(word: int):
    top = unpack_instr(word)
    op_name = OPCODE_NAMES[top["opcode"]]
    operand = top["operand"]
    fields = {
        name: (operand >> lsb) & ((1 << width) - 1)
        for name, _msb, lsb, width in OPCODE_FIELDS[op_name]
    }
    return op_name, top["delay"], top["sideset"], fields


def test_uart_tx_program(tmp_path):
    prog = [
        set_pins(1, dir=True),         # 0
        set_pins(1),                   # 1
        label("tx_loop"),
        pull(blk=True),                # 2
        set_pins(0, delay=7),          # 3: start bit
        repeat(8, [
            out("PINS", cnt=1, delay=6),  # 4: LOOP, 5: OUT
        ]),
        set_pins(1, delay=7),          # 6: stop bit
        jump("tx_loop"),               # 7
        label("sub"),
        call("sub"),                   # 8
        ret(),                         # 9
        halt(),                        # 10
    ]
    words = assemble(prog)
    assert len(words) == 11

    op_loop, _, _, f_loop = _decode(words[4])
    assert op_loop == "LOOP"
    assert f_loop["use_X"] == 0
    assert f_loop["count"] == 8
    assert f_loop["len"] == 1

    op_out, delay_out, _, _ = _decode(words[5])
    assert op_out == "OUT"
    assert delay_out == 6

    op_jmp, _, _, f_jmp = _decode(words[7])
    assert op_jmp == "JMP"
    assert f_jmp["cond"] == COND_CODES["ALWAYS"]
    assert f_jmp["addr"] == 2  # "tx_loop"

    op_call, _, _, f_call = _decode(words[8])
    assert op_call == "CALL"
    assert f_call["addr"] == 8  # "sub"

    hex_path = tmp_path / "uart_tx.hex"
    save_hex(words, hex_path)
    lines = hex_path.read_text(encoding="utf-8").splitlines()
    assert lines == to_hex(words).splitlines()
    assert len(lines) == 11
    assert all(len(line) == 8 for line in lines)


def test_alu_reg_and_imm():
    words = assemble([
        alu("ADD", "R0", "R1", "X"),
        alu("ADD", "R0", "R1", 42),
        ldi("R2", 0xABCD),
        mov("OSR", "R2", op="BSWAP"),
        bit_op("BSET", "R3", "R2", 15),
        link("CRC_REG", reg_sel="R4", cnt=4),
        wait_pin(3, pol=1, tmo=True),
        wait_evt(5, auto_clear=True),
        wait_time(),
        wait_ser(),
        wait_fifo(),
        in_("PINS", cnt=8, op="AUTOPUSH"),
        xchg(cnt=4, ser=True, at=True),
        push(blk=False, iffull=True),
        repeat_x([nop()]),
        irq(3),
        sync(1),
    ])
    assert len(words) == 18  # 17 stmts + 1 NOP inside repeat_x

    _, _, _, f_reg = _decode(words[0])
    assert f_reg["fn"] == ALU_OPS["ADD"]
    assert f_reg["imm_en"] == 0
    assert f_reg["rt_imm8"] == SFRS["X"]

    _, _, _, f_imm = _decode(words[1])
    assert f_imm["fn"] == ALU_OPS["ADD"]
    assert f_imm["imm_en"] == 1
    assert f_imm["rt_imm8"] == 42

    op_ldi, _, _, f_ldi = _decode(words[2])
    assert op_ldi == "LDI"
    assert f_ldi["imm16"] == 0xABCD

    op_loopx, _, _, f_loopx = _decode(words[14])
    assert op_loopx == "LOOP"
    assert f_loopx["use_X"] == 1
    assert f_loopx["len"] == 1


def test_encode_16_convention():
    words = assemble([
        out("PINS", cnt=16),
        repeat(16, [nop()] * 16),
    ])
    _, _, _, f_out = _decode(words[0])
    assert f_out["cnt"] == 0

    _, _, _, f_loop = _decode(words[1])
    assert f_loop["count"] == 0
    assert f_loop["len"] == 0


def test_error_guards():
    with pytest.raises(ValueError, match="SFR"):
        alu("ADD", "OSR", "R0", 1)

    with pytest.raises(ValueError, match="Unknown field"):
        pack_op("RET", bogus=1)

    with pytest.raises(ValueError, match="out of"):
        ldi("R0", 0x10000)

    with pytest.raises(ValueError, match="Nested repeat"):
        assemble([repeat(2, [repeat(2, [nop()])])])

    with pytest.raises(ValueError, match="Duplicate label"):
        assemble([label("dup"), nop(), label("dup"), halt()])

    with pytest.raises(ValueError, match="Unknown label"):
        assemble([jump("missing")])

    with pytest.raises(ValueError, match="exceeds 1024"):
        assemble([nop()] * 1025)

    with pytest.raises(ValueError, match="pin_sel=16 out of 4-bit"):
        assemble([label("a"), jump("a", cond="PIN", pin_sel=16)])

    with pytest.raises(ValueError, match="Unknown field"):
        pack_op("OUT", ph=1)
