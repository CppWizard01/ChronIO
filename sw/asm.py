"""Compact Python DSL and two-pass assembler for ChronIO v0.3."""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Union

try:
    from sw.chronio_isa import (
        ALU_OPS, BIT_OPS, COND_CODES, IN_OPS, IN_SRCS, LINK_OPS, MOV_OPS,
        OPCODE_FIELDS, OPCODES, OUT_DSTS, OUT_OPS, PC_WIDTH, SFRS, SYS_OPS,
        WAIT_MODES, encode_cnt4, pack_instr,
    )
except ImportError:  # allow running directly inside sw/
    from chronio_isa import (
        ALU_OPS, BIT_OPS, COND_CODES, IN_OPS, IN_SRCS, LINK_OPS, MOV_OPS,
        OPCODE_FIELDS, OPCODES, OUT_DSTS, OUT_OPS, PC_WIDTH, SFRS, SYS_OPS,
        WAIT_MODES, encode_cnt4, pack_instr,
    )

IMEM_DEPTH = 1 << PC_WIDTH  # 1024 instructions max


def reg(name: str) -> int:
    if name not in SFRS:
        raise ValueError(f"Unknown register: {name!r}")
    return SFRS[name]


def gpr(name: Union[str, int]) -> int:
    if isinstance(name, int):
        if not 0 <= name <= 7:
            raise ValueError(f"GPR index out of range 0..7: {name}")
        return name
    idx = reg(name)
    if idx > 7:
        raise ValueError(f"{name} is an SFR, expected 3-bit GPR (R0..R7, X, Y)")
    return idx


def pack_op(opcode_name: str, delay: int = 0, sideset: int = 0, **fields: int) -> int:
    """Pack an instruction word from OPCODE_FIELDS bit definitions."""
    spec = {name: (lsb, width) for name, _msb, lsb, width in OPCODE_FIELDS[opcode_name]}
    unknown = set(fields) - set(spec)
    if unknown:
        raise ValueError(f"Unknown field(s) for {opcode_name}: {sorted(unknown)}")
    operand = 0
    for name, (lsb, width) in spec.items():
        val = int(fields.get(name, 0))
        if not 0 <= val < (1 << width):
            raise ValueError(f"{opcode_name}.{name}={val} out of {width}-bit unsigned range")
        operand |= val << lsb
    return pack_instr(OPCODES[opcode_name], operand, delay=delay, sideset=sideset)


@dataclass(slots=True)
class Label:
    name: str


@dataclass(slots=True)
class Raw:
    word: int


@dataclass(slots=True)
class Branch:
    op: str
    target: str
    cond: str = "ALWAYS"
    pin_sel: int = 0
    delay: int = 0
    sideset: int = 0


@dataclass(slots=True)
class Repeat:
    use_x: bool
    count: int
    body: List["Stmt"]


Stmt = Union[Label, Raw, Branch, Repeat]


# --- Labels & System ---
def label(name: str) -> Stmt: return Label(name)
def sys_op(sub: str, arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("SYS", delay, sideset, sub=SYS_OPS[sub], arg=arg))
def nop(delay: int = 0, sideset: int = 0) -> Stmt:  return sys_op("NOP", 0, delay, sideset)
def halt(delay: int = 0, sideset: int = 0) -> Stmt: return sys_op("HALT", 0, delay, sideset)
def irq(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:  return sys_op("IRQ", arg, delay, sideset)
def sig(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:  return sys_op("SIG", arg, delay, sideset)
def clr(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:  return sys_op("CLR", arg, delay, sideset)
def trig(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt: return sys_op("TRIG", arg, delay, sideset)
def brk(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:  return sys_op("BRK", arg, delay, sideset)
def sync(arg: int = 0, delay: int = 0, sideset: int = 0) -> Stmt: return sys_op("SYNC", arg, delay, sideset)


# --- Control Flow ---
def jump(target: str, cond: str = "ALWAYS", pin_sel: int = 0, delay: int = 0, sideset: int = 0) -> Stmt:
    return Branch("JMP", target, cond, pin_sel, delay, sideset)
def call(target: str, delay: int = 0, sideset: int = 0) -> Stmt:
    return Branch("CALL", target, delay=delay, sideset=sideset)
def ret(delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("RET", delay, sideset))
def repeat(count: int, body: List[Stmt]) -> Stmt: return Repeat(False, count, body)
def repeat_x(body: List[Stmt]) -> Stmt:           return Repeat(True, 1, body)


# --- Wait & Timing ---
def wait(mode: str, pol: int = 0, src_a: int = 0, src_b: int = 0,
         tmo: bool = False, sync_tcmp: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("WAIT", delay, sideset, mode=WAIT_MODES[mode], pol=pol,
                       srcA=src_a, srcB=src_b, tmo_en=int(tmo), sync_tcmp=int(sync_tcmp)))

def wait_pin(pin: int, pol: int = 1, tmo: bool = False, sync_tcmp: bool = False,
             delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("PIN1", pol, pin, 0, tmo, sync_tcmp, delay, sideset)

def wait_time(tmo: bool = False, sync_tcmp: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("INTERNAL", 0, 0, 0, tmo, sync_tcmp, delay, sideset)

def wait_evt(evt: int = 0, auto_clear: bool = True, tmo: bool = False,
             delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("INTERNAL", int(auto_clear), 1, evt, tmo, False, delay, sideset)

def wait_pin2(pol: int = 0, tmo: bool = False, sync_tcmp: bool = False,
              delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("PIN2", pol, 0, 0, tmo, sync_tcmp, delay, sideset)

def wait_sync8(pattern: int, tmo: bool = False, sync_tcmp: bool = False,
               delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("SYNC8", 0, pattern & 0xF, (pattern >> 4) & 0xF, tmo, sync_tcmp, delay, sideset)

def wait_ser(tmo: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("INTERNAL", 0, 2, 0, tmo, False, delay, sideset)

def wait_fifo(rx: bool = False, tmo: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return wait("INTERNAL", int(rx), 3, 0, tmo, False, delay, sideset)


# --- I/O & FIFOs ---
def out(dst: str, cnt: int = 1, op: str = "NORMAL", ser: bool = False,
        at: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("OUT", delay, sideset, at=int(at), dst=OUT_DSTS[dst],
                       cnt=encode_cnt4(cnt), op=OUT_OPS[op], ser=int(ser)))

def in_(src: str, cnt: int = 1, op: str = "NORMAL", ser: bool = False,
        at: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("IN", delay, sideset, at=int(at), src=IN_SRCS[src],
                       cnt=encode_cnt4(cnt), op=IN_OPS[op], ser=int(ser)))

def set_pins(imm8: int, dir: bool = False, hi: bool = False,
             at: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("SET", delay, sideset, at=int(at), dir=int(dir), hi=int(hi), imm8=imm8))

def xchg(cnt: int = 1, ser: bool = False, at: bool = False,
         delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("XCHG", delay, sideset, at=int(at), cnt=encode_cnt4(cnt), ser=int(ser)))

def push(blk: bool = True, iffull: bool = False, other: bool = False, dst_lane: int = 0,
         delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("PUSH", delay, sideset, blk=int(blk), iffull=int(iffull),
                       other=int(other), dst_lane=dst_lane & 0x3))

def pull(blk: bool = True, ifempty: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("PULL", delay, sideset, blk=int(blk), ifempty=int(ifempty)))


# --- Registers, ALU & Co-processor Link ---
def mov(dst: str, src: str, op: str = "NONE", delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("MOV", delay, sideset, dst=reg(dst), src=reg(src), op=MOV_OPS[op]))

def ldi(rd: str, imm16: int, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("LDI", delay, sideset, rd=gpr(rd), imm16=imm16))

def alu(fn: str, rd: str, rs: str, rt_or_imm: Union[str, int] = 0,
        delay: int = 0, sideset: int = 0) -> Stmt:
    imm_en = not isinstance(rt_or_imm, str)
    rhs = int(rt_or_imm) if imm_en else gpr(rt_or_imm)
    return Raw(pack_op("ALU", delay, sideset, fn=ALU_OPS[fn], rd=gpr(rd), rs=gpr(rs),
                       imm_en=int(imm_en), rt_imm8=rhs))

def bit_op(fn: str, rd: str, rs: str, bit_idx: int, delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("BIT", delay, sideset, fn=BIT_OPS[fn], rd=gpr(rd), rs=gpr(rs), bit_idx=bit_idx))

def link(fn: str, reg_sel: Union[str, int] = 0, cnt: int = 1, imm8: int = 0,
         delay: int = 0, sideset: int = 0) -> Stmt:
    return Raw(pack_op("LINK", delay, sideset, fn=LINK_OPS[fn], reg_sel=gpr(reg_sel),
                       cnt=encode_cnt4(cnt), imm8=imm8))

def crc_rst(zero: bool = False, delay: int = 0, sideset: int = 0) -> Stmt:
    return link("CRC_RST", cnt=1 if zero else 16, delay=delay, sideset=sideset)

def lc_lut(slot: int, imm8: int, delay: int = 0, sideset: int = 0) -> Stmt:
    if not 0 <= slot <= 4:
        raise ValueError(f"Line-codec LUT slot out of range 0..4: {slot}")
    return link("LC_LUT", reg_sel=0, cnt=16 if slot == 0 else slot, imm8=imm8,
                delay=delay, sideset=sideset)

def lccfg(two_phase: bool = False, stuff_len: int = 0, dpll: bool = False,
          crc32: bool = False, stuff_same: bool = False, diff: bool = False,
          stream: bool = False, crc_auto: bool = False) -> int:
    if not 0 <= stuff_len <= 7:
        raise ValueError(f"stuff_len out of range 0..7: {stuff_len}")
    return (
        int(two_phase)
        | (stuff_len << 1)
        | (int(dpll) << 4)
        | (int(crc32) << 5)
        | (int(stuff_same) << 6)
        | (int(diff) << 7)
        | (int(stream) << 8)
        | (int(crc_auto) << 9)
    )

LINECODE_TABLES = {
    "nrz":               ([0x30, 0x30, 0x30, 0x30], 0xAA),
    "nrz_inv":           ([0x03, 0x03, 0x03, 0x03], 0x55),
    "nrzi":              ([0x07, 0x70, 0x07, 0x70], 0xA5),
    "manchester":        ([0x21, 0x21, 0x21, 0x21], 0xAA),
    "manchester_thomas": ([0x12, 0x12, 0x12, 0x12], 0xCC),
    "biphase_m":         ([0x17, 0x60, 0x17, 0x60], 0x66),
    "biphase_s":         ([0x71, 0x06, 0x71, 0x06], 0x99),
    "miller":            ([0xE7, 0x90, 0xE0, 0x97], 0x66),
}

def linecode(name: str) -> List[Stmt]:
    if name not in LINECODE_TABLES:
        raise ValueError(f"Unknown linecode preset {name!r}; expected {sorted(LINECODE_TABLES)}")
    tx_rows, rx_lut = LINECODE_TABLES[name]
    stmts = [lc_lut(idx, val) for idx, val in enumerate(tx_rows)]
    stmts.append(lc_lut(4, rx_lut))
    return stmts


# --- Two-Pass Assembler ---
def _flatten(stmts: Iterable[Stmt], in_repeat: bool = False) -> List[Stmt]:
    out: List[Stmt] = []
    for s in stmts:
        if isinstance(s, Repeat):
            if in_repeat:
                raise ValueError("Nested repeat blocks are not supported")
            body = _flatten(s.body, in_repeat=True)
            n_ins = sum(not isinstance(x, Label) for x in body)
            if not 1 <= n_ins <= 16:
                raise ValueError(f"Repeat body must contain 1..16 instructions, got {n_ins}")
            cnt = 0 if s.use_x else encode_cnt4(s.count)
            out.append(Raw(pack_op("LOOP", use_X=int(s.use_x), count=cnt, len=encode_cnt4(n_ins))))
            out.extend(body)
        else:
            out.append(s)
    return out


def assemble(program: Iterable[Stmt]) -> List[int]:
    """Assemble statements into a list of 32-bit machine words."""
    flat = _flatten(program)
    labels: dict[str, int] = {}
    pc = 0
    for s in flat:
        if isinstance(s, Label):
            if s.name in labels:
                raise ValueError(f"Duplicate label: {s.name!r}")
            labels[s.name] = pc
        else:
            pc += 1
    if pc > IMEM_DEPTH:
        raise ValueError(f"Program size {pc} exceeds {IMEM_DEPTH}-word IMEM")

    words: List[int] = []
    for s in flat:
        if isinstance(s, Raw):
            words.append(s.word)
        elif isinstance(s, Branch):
            if s.target not in labels:
                raise ValueError(f"Unknown label: {s.target!r}")
            addr = labels[s.target]
            if s.op == "JMP":
                words.append(pack_op("JMP", s.delay, s.sideset,
                                     cond=COND_CODES[s.cond], pin_sel=s.pin_sel, addr=addr))
            else:
                words.append(pack_op("CALL", s.delay, s.sideset, addr=addr))
    return words


def assemble_multi(*programs: Iterable[Stmt]) -> tuple[List[int], List[int]]:
    """Assemble multiple lane programs sequentially into one shared IMEM image with relocated JMP/CALL PCs."""
    from sw.chronio_isa import OPCODE_NAMES, unpack_instr
    all_words: List[int] = []
    start_pcs: List[int] = []
    for prog in programs:
        base = len(all_words)
        start_pcs.append(base)
        for w in assemble(prog):
            u = unpack_instr(w)
            op = OPCODE_NAMES[u["opcode"]]
            if op in ("JMP", "CALL"):
                addr = (w & 0x3FF) + base
                if addr >= IMEM_DEPTH:
                    raise ValueError(f"Relocated target {addr} exceeds {IMEM_DEPTH}")
                w = (w & ~0x3FF) | (addr & 0x3FF)
            all_words.append(w)
    if len(all_words) > IMEM_DEPTH:
        raise ValueError(f"Combined IMEM size {len(all_words)} exceeds {IMEM_DEPTH}")
    return all_words, start_pcs


def to_hex(words: Iterable[int]) -> str:
    return "\n".join(f"{w:08X}" for w in words) + "\n"


def save_hex(words: Iterable[int], path: Union[str, Path]) -> None:
    Path(path).write_text(to_hex(words), encoding="utf-8")
