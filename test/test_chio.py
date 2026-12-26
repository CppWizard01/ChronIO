"""Tests for the ChronIO `.chio` assembly language, disassembler, static checker, and CLI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sw.asm import (
    alu,
    assemble,
    assemble_multi,
    bit_op,
    brk,
    call,
    clr,
    crc_rst,
    halt,
    in_,
    irq,
    jump,
    label,
    lc_lut,
    lccfg,
    ldi,
    linecode,
    link,
    mov,
    nop,
    out,
    pull,
    push,
    repeat,
    repeat_x,
    ret,
    set_pins,
    sig,
    sync,
    trig,
    wait_evt,
    wait_fifo,
    wait_pin,
    wait_pin2,
    wait_ser,
    wait_sync8,
    wait_time,
    xchg,
)
from sw.chio import (
    ChioError,
    assemble_chio,
    assemble_file,
    disassemble_chio,
    format_c_header,
    format_listing,
)
from sw.chronio_iss import ChronIOISS

PROTOCOLS = ROOT / "sw" / "protocols"
SHMOO = ROOT / "verification" / "shmoo"


def test_all_opcodes_match_sw_asm():
    """Verify every opcode class, sub-op, modifier, delay, sideset, and alias matches sw/asm.py."""
    chio_src = """
    .const K 0x10
    .const HALF K / 2
    .lane 0
    start:
        nop
        halt
        irq 3
        sig 5
        clr 5
        trig 1
        brk 2
        sync #24
        nop [7] side 3
        halt side 5 [4]
        jmp start
        jmp.z start
        jmp.nz start
        jmp.c start
        jmp.nc start
        jmp.x_dec start
        jmp.y_dec start
        jmp.pin(3) start
        jmp.npin(15) start
        jmp pin(4), start
        jmp npin(7), start
        jmp.osre start
        jmp.rxf start
        jmp.txe start
        jmp.serbusy start
        jmp.t start
        jmp.evt start
        jmp.crcok start
        call sub
        wait low pin(0)
        wait.tmo high pin(1)
        wait.sync rise pin(2)
        wait fall pin(3)
        wait pin 6, rise
        wait pin2 p1hi_p0fall
        wait pin2 p1hi_p0rise
        wait pin2 both_low
        wait pin2 diff
        wait sync8 0xA5
        wait time
        wait evt 2
        wait evt 2 keep
        wait ser
        wait fifo tx
        wait fifo rx
        out pins, 1
        out.at.ser.autopull pins, 16
        out.inv pindirs, 4
        out pc, 8
        out null, 2
        out isr, 3
        in pins, 1
        in.at.ser.autopush pins, 16
        in.inv null, 4
        in ones, 5
        in osr, 6
        in tstamp, 16
        set pins, 0x5A
        set.at pindirs.hi, 0xFF
        xchg
        xchg.at.ser 16
        mov R1, R0
        mov.inv R2, R1
        mov inv R3, R2
        mvn R4, R3
        mov.brev R5, R4
        mov.bswap R6, R5
        push
        push.noblock
        push.iffull.to(3)
        push.noblock to 2
        pull
        pull.noblock.ifempty
        ldi R0, (K << 1) | 1
        ldi R1, HALF
        add R0, R1, R2
        sub R0, R1, 4
        adc R0, R1, R2
        sbc R0, R1, 1
        and R0, R1, 0x0F
        or  R0, R1, R2
        xor R0, R1, 0xFF
        shl R0, R1, 3
        shr R0, R1, 2
        asr R0, R1, 1
        rol R0, R1, 4
        ror R0, R1, 5
        cmp R1, R2
        tst R1, 0x80
        par R0, R1
        brev8 R0, R1
        bset R0, R1, 0
        bclr R0, R1, 7
        btgl R0, R1, 15
        btst R1, 3
        crc.rst
        crc.rst.zero
        crc.reg R2, 8
        crc.osr
        crc.isr 12
        crc.chk
        stuff.rst
        cdr.rst
        lc.lut 0, 0x30
        lc.lut 4, 0xAA
        repeat 8 {
            out.at pins, 1
        }
        repeat X {
            nop [1]
        }
    sub:
        ret
    """

    asm_prog = [
        label("start"),
        nop(),
        halt(),
        irq(3),
        sig(5),
        clr(5),
        trig(1),
        brk(2),
        sync(24),
        nop(delay=7, sideset=3),
        halt(delay=4, sideset=5),
        jump("start"),
        jump("start", "Z"),
        jump("start", "NZ"),
        jump("start", "C"),
        jump("start", "NC"),
        jump("start", "X_DEC"),
        jump("start", "Y_DEC"),
        jump("start", "PIN", pin_sel=3),
        jump("start", "NPIN", pin_sel=15),
        jump("start", "PIN", pin_sel=4),
        jump("start", "NPIN", pin_sel=7),
        jump("start", "OSRE"),
        jump("start", "RXF"),
        jump("start", "TXE"),
        jump("start", "SERBUSY"),
        jump("start", "T"),
        jump("start", "EVT"),
        jump("start", "CRCOK"),
        call("sub"),
        wait_pin(0, pol=0),
        wait_pin(1, pol=1, tmo=True),
        wait_pin(2, pol=2, sync_tcmp=True),
        wait_pin(3, pol=3),
        wait_pin(6, pol=2),
        wait_pin2(0),
        wait_pin2(1),
        wait_pin2(2),
        wait_pin2(3),
        wait_sync8(0xA5),
        wait_time(),
        wait_evt(2, auto_clear=True),
        wait_evt(2, auto_clear=False),
        wait_ser(),
        wait_fifo(rx=False),
        wait_fifo(rx=True),
        out("PINS", cnt=1),
        out("PINS", cnt=16, op="AUTOPULL", ser=True, at=True),
        out("PINDIRS", cnt=4, op="INVERT"),
        out("PC", cnt=8),
        out("NULL", cnt=2),
        out("ISR", cnt=3),
        in_("PINS", cnt=1),
        in_("PINS", cnt=16, op="AUTOPUSH", ser=True, at=True),
        in_("NULL", cnt=4, op="INVERT"),
        in_("ONES", cnt=5),
        in_("OSR", cnt=6),
        in_("TSTAMP", cnt=16),
        set_pins(0x5A),
        set_pins(0xFF, dir=True, hi=True, at=True),
        xchg(1),
        xchg(16, ser=True, at=True),
        mov("R1", "R0"),
        mov("R2", "R1", op="INV"),
        mov("R3", "R2", op="INV"),
        mov("R4", "R3", op="INV"),
        mov("R5", "R4", op="BREV"),
        mov("R6", "R5", op="BSWAP"),
        push(blk=True),
        push(blk=False),
        push(blk=True, iffull=True, other=True, dst_lane=3),
        push(blk=False, other=True, dst_lane=2),
        pull(blk=True),
        pull(blk=False, ifempty=True),
        ldi("R0", 0x21),
        ldi("R1", 8),
        alu("ADD", "R0", "R1", "R2"),
        alu("SUB", "R0", "R1", 4),
        alu("ADC", "R0", "R1", "R2"),
        alu("SBC", "R0", "R1", 1),
        alu("AND", "R0", "R1", 0x0F),
        alu("OR", "R0", "R1", "R2"),
        alu("XOR", "R0", "R1", 0xFF),
        alu("SHL", "R0", "R1", 3),
        alu("SHR", "R0", "R1", 2),
        alu("ASR", "R0", "R1", 1),
        alu("ROL", "R0", "R1", 4),
        alu("ROR", "R0", "R1", 5),
        alu("CMP", "R0", "R1", "R2"),
        alu("TST", "R0", "R1", 0x80),
        alu("PAR", "R0", "R1", 0),
        alu("BREV8", "R0", "R1", 0),
        bit_op("BSET", "R0", "R1", 0),
        bit_op("BCLR", "R0", "R1", 7),
        bit_op("BTGL", "R0", "R1", 15),
        bit_op("BTST", "R0", "R1", 3),
        crc_rst(zero=False),
        crc_rst(zero=True),
        link("CRC_REG", reg_sel="R2", cnt=8),
        link("CRC_OSR", cnt=16),
        link("CRC_ISR", cnt=12),
        link("CRC_CHK"),
        link("STUFF_RST"),
        link("CDR_RST"),
        lc_lut(0, 0x30),
        lc_lut(4, 0xAA),
        repeat(8, [out("PINS", cnt=1, at=True)]),
        repeat_x([nop(delay=1)]),
        label("sub"),
        ret(),
    ]

    compiled = assemble_chio(chio_src)
    expected = assemble(asm_prog)
    assert compiled.words == expected
    assert not compiled.diagnostics

    # Round-trip disassemble -> assemble
    dis = disassemble_chio(compiled.words, compiled.lane_pcs)
    recompiled = assemble_chio(dis)
    assert recompiled.words == expected


def test_directives_bit_exact():
    src = """
    .lane 0
        .pincfg reg=R1 out=2 in=3 set=4 side=5 out_cnt=1 set_cnt=2 side_cnt=1 side_opt evt_sel=3
        .lccfg reg=R2 two_phase stuff_len=5 dpll crc32 stuff_same diff stream crc_auto
        .linecode manchester
    """
    compiled = assemble_chio(src)
    cfg0 = 2 | (3 << 4) | (4 << 8) | (5 << 12)
    cfg1 = 1 | (2 << 4) | (1 << 8) | (1 << 10) | (3 << 13)
    lc = lccfg(
        two_phase=True, stuff_len=5, dpll=True, crc32=True,
        stuff_same=True, diff=True, stream=True, crc_auto=True,
    )
    expected = assemble([
        ldi("R1", cfg0),
        mov("PINCFG0", "R1"),
        ldi("R1", cfg1),
        mov("PINCFG1", "R1"),
        ldi("R2", lc),
        mov("LCCFG", "R2"),
        *linecode("manchester"),
    ])
    assert compiled.words == expected
    assert not compiled.diagnostics


def test_examples_match_sw_asm_and_roundtrip():
    # 1. sw/protocols/uart.chio matches sw/asm.py multi-lane assembly
    tper = 521
    tx_prog = [
        ldi("R0", 2 | (2 << 8)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (1 << 4)), mov("PINCFG1", "R0"),
        set_pins(1), ldi("R0", tper), mov("TPER", "R0"),
        label("tx_loop"), pull(blk=True), sync(16), set_pins(0, at=True),
        repeat(8, [out("PINS", cnt=1, at=True)]),
        set_pins(1, at=True), wait_time(), jump("tx_loop"),
    ]
    rx_prog = [
        ldi("R0", 3 << 4), mov("PINCFG0", "R0"),
        ldi("R0", tper), mov("TPER", "R0"), ldi("R1", tper // 2),
        label("rx_loop"), wait_pin(3, pol=3, sync_tcmp=True),
        mov("R0", "TCMP"), alu("ADD", "R0", "R0", "R1"), mov("TCMP", "R0"),
        repeat(8, [in_("PINS", cnt=1, at=True)]),
        mov("R2", "ISR"), alu("SHR", "R2", "R2", 8), mov("ISR", "R2"),
        push(blk=True), wait_pin(3, pol=1), jump("rx_loop"),
    ]
    uart_lb = assemble_file(PROTOCOLS / "uart.chio")
    exp_words, exp_pcs = assemble_multi(tx_prog, rx_prog)
    assert uart_lb.words == exp_words
    assert uart_lb.lane_pcs == {0: exp_pcs[0], 1: exp_pcs[1]}

    # 2. verification/shmoo/uart_eye/uart_eye.chio
    uart_shmoo = assemble_file(SHMOO / "uart_eye" / "uart_eye.chio")
    exp_uart_shmoo = assemble([
        ldi("R0", 3 << 4), mov("PINCFG0", "R0"),
        ldi("R0", 60), mov("TPER", "R0"), ldi("R1", 90),
        label("rx_loop"), wait_pin(3, pol=3),
        mov("R0", "TSTAMP"), alu("ADD", "R0", "R0", "R1"), mov("TCMP", "R0"),
        repeat(8, [in_("PINS", cnt=1, at=True)]),
        mov("R2", "ISR"), alu("SHR", "R2", "R2", 8), mov("ISR", "R2"),
        push(blk=True), wait_pin(3, pol=1), jump("rx_loop"),
    ])
    assert len(uart_shmoo.words) == 17
    assert uart_shmoo.words == exp_uart_shmoo

    # 3. verification/shmoo/dpll_margin/dpll_margin.chio
    dpll_shmoo = assemble_file(SHMOO / "dpll_margin" / "dpll_margin.chio")
    exp_dpll_shmoo = assemble([
        ldi("R0", 3 << 4), mov("PINCFG0", "R0"),
        ldi("R0", 60), mov("SERDIV", "R0"),
        ldi("R0", lccfg(dpll=True, stream=True)), mov("LCCFG", "R0"),
        link("STUFF_RST"), link("CDR_RST"),
        wait_pin(3, pol=3), nop(delay=4),
        in_("PINS", cnt=16, op="AUTOPUSH", ser=True), halt(),
    ])
    assert len(dpll_shmoo.words) == 12
    assert dpll_shmoo.words == exp_dpll_shmoo

    # Round-trip all protocol and shmoo .chio files
    for chio_path in sorted(list(PROTOCOLS.glob("*.chio")) + list(SHMOO.glob("*/*.chio"))):
        prog = assemble_file(chio_path)
        assert not [d for d in prog.diagnostics if d.level == "error"]
        dis = disassemble_chio(prog.words, prog.lane_pcs)
        recomp = assemble_chio(dis)
        assert recomp.words == prog.words, f"Round-trip mismatch in {chio_path.name}"


def test_uart_loopback_runs_on_iss():
    src = (PROTOCOLS / "uart.chio").read_text(encoding="utf-8").replace(".const TPER 521", ".const TPER 32")
    prog = assemble_chio(src)
    sim = ChronIOISS()
    sim.load(prog.words)
    sim.enable_lane(0, start_pc=prog.lane_pcs[0])
    sim.enable_lane(1, start_pc=prog.lane_pcs[1])

    tx_bytes = [0x55, 0xA3, 0x00, 0xFF]
    for b in tx_bytes:
        assert sim.push_tx(0, b)

    edges = []
    prev_tx = 0
    sim.set_inputs(ui_in=1 << 3)
    for _ in range(2000):
        sim.step_cycle()
        uo, _, _ = sim.get_outputs()
        tx_bit = (uo >> 2) & 1
        sim.set_inputs(ui_in=tx_bit << 3)
        if tx_bit != prev_tx:
            edges.append((sim.cycle - 1, tx_bit))
            prev_tx = tx_bit
        if len(sim.lanes[1].rx_fifo) == len(tx_bytes):
            break

    assert [sim.pop_rx(1) for _ in range(len(tx_bytes))] == tx_bytes
    assert not sim.lanes[0].late and not sim.lanes[1].late
    start_idx = next(i for i, (_, bit) in enumerate(edges) if bit == 0)
    f0_t0 = edges[start_idx][0]
    assert [t - f0_t0 for t, _ in edges[start_idx : start_idx + 10]] == [k * 32 for k in range(10)]


def test_static_checks_and_errors():
    warn_src = """
    .lane 2
        crc.rst
        out.ser pins, 8
        mov R0, CRCL
        ldi R1, 2
        mov TPER, R1
        set.at pins, 1
        call s1
        halt
    s1: call s2
        ret
    s2: call s3
        ret
    s3: call s4
        ret
    s4: call s5
        ret
    s5: ret
    """
    prog = assemble_chio(warn_src)
    msgs = "\n".join(str(d) for d in prog.diagnostics)
    assert "LINK instruction on non-link lane 2" in msgs
    assert "OUT.ser on non-link lane 2" in msgs
    assert "Link SFR access on non-link lane 2" in msgs
    assert "TPER set to 1..3" in msgs
    assert "CALL depth exceeds 4" in msgs

    # Formatting helpers
    assert "PC    WORD" in format_listing(prog)
    hdr = format_c_header(prog, prefix="DEMO")
    assert "#define DEMO_LANE2_PC 0" in hdr
    assert "#define DEMO_L2_S1 " in hdr
    assert "#define DEMO_L2_S5 " in hdr

    # Verify all 3 shmoo .chio sources assemble cleanly with 0 errors and round-trip
    shmoo_dir = ROOT / "verification" / "shmoo"
    for rel in (
        "uart_eye/uart_eye.chio",
        "dpll_margin/dpll_margin.chio",
        "lane_st/lane_st.chio",
    ):
        s_prog = assemble_file(shmoo_dir / rel)
        assert not s_prog.diagnostics, f"Unexpected diagnostics in {rel}: {s_prog.diagnostics}"
        assert assemble_chio(disassemble_chio(s_prog.words, s_prog.lane_pcs)).words == s_prog.words

    # Verify all 12 flagship protocol .chio sources assemble cleanly with 0 errors and round-trip
    proto_dir = ROOT / "sw" / "protocols"
    proto_files = sorted(proto_dir.glob("*.chio"))
    assert len(proto_files) == 12
    for p_file in proto_files:
        p_prog = assemble_file(p_file)
        assert not p_prog.diagnostics, f"Unexpected diagnostics in {p_file.name}: {p_prog.diagnostics}"
        assert assemble_chio(disassemble_chio(p_prog.words, p_prog.lane_pcs)).words == p_prog.words

    # Verify all 6 extra protocol .chio sources assemble cleanly with 0 errors and round-trip
    extra_files = sorted((proto_dir / "extra").glob("*.chio"))
    assert len(extra_files) == 6
    for p_file in extra_files:
        p_prog = assemble_file(p_file)
        assert not p_prog.diagnostics, f"Unexpected diagnostics in extra/{p_file.name}: {p_prog.diagnostics}"
        assert assemble_chio(disassemble_chio(p_prog.words, p_prog.lane_pcs)).words == p_prog.words

    # Expected ChioError cases
    bad_cases = [
        "jmp nonexistent",
        "repeat 2 { repeat 2 { nop } }",
        "ldi R0, 70000",
        "nop [40]",
        "bogus_op R0, R1",
        "repeat 2 { nop",
        ".lane 4\nnop",
        "a:\na:\nnop",
    ]
    for bad in bad_cases:
        with pytest.raises(ChioError):
            assemble_chio(bad)


def test_cli_smoke(tmp_path: Path):
    out_hex = tmp_path / "uart.hex"
    out_h = tmp_path / "uart.h"

    r_asm = subprocess.run(
        [sys.executable, "-m", "sw.chio", "assemble", str(PROTOCOLS / "uart.chio"),
         "-o", str(out_hex), "--header", str(out_h), "--list"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    assert "PC    WORD" in r_asm.stdout
    assert out_hex.exists() and out_h.exists()

    r_chk = subprocess.run(
        [sys.executable, "-m", "sw.chio", "check", str(PROTOCOLS / "ethernet.chio")],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    assert "OK:" in r_chk.stdout

    r_dis = subprocess.run(
        [sys.executable, "-m", "sw.chio", "disasm", str(out_hex)],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    hex_words = [int(x, 16) for x in out_hex.read_text(encoding="ascii").splitlines() if x.strip()]
    assert assemble_chio(r_dis.stdout).words == hex_words


def test_pin_direction_checks_and_errors():
    bad_dir_cases = [
        # ui (input-only) used in output roles
        ".pin RX = ui[3]\n.pincfg out=RX",
        ".pin RX = ui[3]\n.pincfg set=RX",
        ".pin RX = ui[3]\n.pincfg side=RX",
        ".pin RX = ui[3]\n.pincfg set=uo[2] set_cnt=2\nset pins, {RX=1}",
        ".pin RX = ui[3]\n.pincfg side=uo[2] side_cnt=3 side_opt\nnop side(RX=1)",
        # uo (output-only) used in input roles
        ".pin TX = uo[2]\n.pincfg in=TX",
        ".pin TX = uo[2]\nwait high pin(TX)",
        ".pin TX = uo[2]\nloop:\njmp.pin(TX) loop",
        ".pin TX = uo[2]\n.sercfg ext_clk clk_pin=TX",
        # non-uio used in .pindirs
        ".pin TX = uo[2]\n.pindirs out=TX",
        ".pin RX = ui[3]\n.pindirs open_drain=RX",
        ".pindirs open_drain=uo[2]",
        # plain mov immediate stays rejected
        "mov TPER, 32",
        "mov R0, 32",
        # pin outside configured window
        ".pin A = uo[2], B = uo[5]\n.pincfg set=A set_cnt=2\nset pins, {B=1}",
    ]
    for bad in bad_dir_cases:
        with pytest.raises(ChioError):
            assemble_chio(bad)


def test_named_pin_maps_auto_side_opt_and_omitted_warnings():
    # SPI: omitting CS_n in side(...) or set pins, {...} must warn
    spi_warn = """
    .pin MOSI = uo[2], SCK = uo[3], CS_n = uo[4], MISO = ui[3]
    .lane 0
        .pincfg out=MOSI in=MISO set=MOSI side=SCK out_cnt=1 set_cnt=3 side_cnt=3 side_opt
        set pins, {MOSI=0, SCK=0}
        nop side(SCK=1)
    """
    p_warn = assemble_chio(spi_warn)
    w_msgs = "\n".join(str(d) for d in p_warn.diagnostics)
    assert "Omitted named pin 'CS_n' in set {...}" in w_msgs
    assert "Omitted named pin 'CS_n' in side(...)" in w_msgs
    # Auto side_opt bit 2 (0x4) + SCK=1 (0x1) == 5
    exp_nop = assemble([
        ldi("R0", 2 | (3 << 4) | (2 << 8) | (3 << 12)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (3 << 4) | (3 << 8) | (1 << 10)), mov("PINCFG1", "R0"),
        set_pins(0),
        nop(sideset=5),
    ])
    assert p_warn.words == exp_nop

    # I2C: 2nd side pin (uio[2]) is unnamed -> side(SCL=1) must produce 0 warnings
    i2c_ok = """
    .pin SDA = uio[0], SCL = uio[1]
    .lane 0
        .pincfg out=SDA in=SDA set=SDA side=SCL out_cnt=1 set_cnt=2 side_cnt=3 side_opt
        .pindirs open_drain=SDA,SCL
        .sercfg msb_first
        repeat 2 {
            out pins, 1 side(SCL=0)
            nop side(SCL=1)
        }
        set pins, {SCL=1, SDA=0}
    """
    p_ok = assemble_chio(i2c_ok)
    assert not p_ok.diagnostics
    exp_i2c = assemble([
        ldi("R0", 8 | (8 << 4) | (8 << 8) | (9 << 12)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (2 << 4) | (3 << 8) | (1 << 10)), mov("PINCFG1", "R0"),
        ldi("R0", 0x0303), mov("PINDIRS", "R0"),
        ldi("R0", 0x0004), mov("SERCFG", "R0"),
        repeat(2, [out("PINS", cnt=1, sideset=4), nop(sideset=5)]),
        set_pins(2),
    ])
    assert p_ok.words == exp_i2c


def test_setup_directives_and_clobber_warning():
    # Bit-exact .set, .sercfg, .pindirs with reg=Rn
    src = """
    .pin A = uio[0], B = uio[1], C = uio[2], CLK = ui[5]
    .const DIV 12
    .lane 0
        .set TPER = DIV * 2 reg=R2
        .sercfg reg=R3 cpol cpha msb_first ext_clk clk_pin=CLK
        .pindirs reg=R4 out=A open_drain=B,C
    """
    prog = assemble_chio(src)
    assert not prog.diagnostics
    exp = assemble([
        ldi("R2", 24), mov("TPER", "R2"),
        ldi("R3", 0x0F | (5 << 4)), mov("SERCFG", "R3"),
        ldi("R4", 0x0607), mov("PINDIRS", "R4"),
    ])
    assert prog.words == exp

    # Unread R0 clobber warning
    clobber_src = """
    .lane 0
        ldi R0, 42
        .set TPER = 32
        mov R1, R0
    """
    p_clob = assemble_chio(clobber_src)
    assert any("clobbers unread R0" in str(d) for d in p_clob.diagnostics)

    # Passing reg=R2 preserves unread R0 (0 warnings)
    safe_src = """
    .lane 0
        ldi R0, 42
        .set TPER = 32 reg=R2
        mov R1, R0
    """
    p_safe = assemble_chio(safe_src)
    assert not p_safe.diagnostics

    # Brace-balance safety: `set pins, {...}` inside `repeat { ... }`
    rep_brace = """
    .pin TX = uo[2]
    .lane 0
        .pincfg out=TX set=TX set_cnt=1
        repeat 4 {
            set pins, {TX=1}
            set pins, {TX=0}
        }
    """
    p_rep = assemble_chio(rep_brace)
    assert not p_rep.diagnostics
    assert len(p_rep.words) == 4 + 3  # pincfg(4) + LOOP + 2 set


def test_pincfg_count_inference_and_side_opt_checks():
    # Single named pins infer cnt=1
    uart_src = """
    .pin TX = uo[2], RX = ui[3]
    .lane 0
        .pincfg out=TX set=TX
        set pins, {TX=1}
    """
    p_uart = assemble_chio(uart_src)
    assert not p_uart.diagnostics
    assert p_uart.words == assemble([
        ldi("R0", 2 | (2 << 8)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (1 << 4)), mov("PINCFG1", "R0"),
        set_pins(1),
    ])

    # Contiguous pin lists (comma & bracket forms) infer base and count
    spi_src = """
    .pin MOSI = uo[2], SCK = uo[3], CS_n = uo[4], MISO = ui[3]
    .lane 0
        .pincfg out=MOSI in=MISO set=MOSI,SCK,CS_n side=SCK,CS_n side_opt
        set pins, {CS_n=1, SCK=0, MOSI=0}
        nop side(CS_n=0, SCK=1)
    """
    p_spi = assemble_chio(spi_src)
    assert not p_spi.diagnostics
    assert p_spi.words == assemble([
        ldi("R0", 2 | (3 << 4) | (2 << 8) | (3 << 12)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (3 << 4) | (2 << 8) | (1 << 10)), mov("PINCFG1", "R0"),
        set_pins(4),
        nop(sideset=5),
    ])

    i2c_bracket = """
    .pin SDA = uio[0], SCL = uio[1]
    .lane 0
        .pincfg out=SDA in=SDA set=[SDA, SCL] side=SCL side_opt
        set pins, {SCL=1, SDA=0}
        nop side(SCL=1)
    """
    p_i2c = assemble_chio(i2c_bracket)
    assert not p_i2c.diagnostics
    assert p_i2c.words == assemble([
        ldi("R0", 8 | (8 << 4) | (8 << 8) | (9 << 12)), mov("PINCFG0", "R0"),
        ldi("R0", 1 | (2 << 4) | (1 << 8) | (1 << 10)), mov("PINCFG1", "R0"),
        set_pins(2),
        nop(sideset=5),
    ])

    # Explicit *_cnt overrides inferred count
    override_src = """
    .pin TX = uo[2]
    .lane 0
        .pincfg out=TX set=TX out_cnt=0 set_cnt=3
    """
    p_ovr = assemble_chio(override_src)
    assert not p_ovr.diagnostics
    assert p_ovr.words == assemble([
        ldi("R0", 2 | (2 << 8)), mov("PINCFG0", "R0"),
        ldi("R0", 3 << 4), mov("PINCFG1", "R0"),
    ])

    # Invalid pin lists and 3-pin side_opt list
    bad_pincfg = [
        ".pincfg set=uo[2],uo[4]",
        ".pin SDA = uio[0]\n.pincfg set=SDA,SDA",
        ".pincfg side=uo[0],uo[1],uo[2],uo[3]",
        ".pincfg side=uo[0],uo[1],uo[2] side_opt",
        ".pin A = uo[0], B = uo[1], C = uo[2]\n.pincfg side=A,B,C side_opt",
    ]
    for bad in bad_pincfg:
        with pytest.raises(ChioError):
            assemble_chio(bad)

    # Mixing side(...) and non-side instructions without side_opt warns
    mix_src = """
    .pin SCL = uo[3]
    .lane 0
        .pincfg side=SCL
        nop side(SCL=1)
        nop
    """
    p_mix = assemble_chio(mix_src)
    assert any("without side_opt" in str(d) for d in p_mix.diagnostics)


