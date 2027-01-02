"""Assembler, disassembler, static checker, and CLI for ChronIO .chio files."""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:
    from sw.asm import (
        IMEM_DEPTH,
        LINECODE_TABLES,
        lccfg as build_lccfg,
        linecode as build_linecode,
        pack_op,
    )
    from sw.chronio_isa import (
        ALU_OPS,
        BIT_OPS,
        COND_CODES,
        IN_OPS,
        IN_SRCS,
        LINK_OPS,
        LINK_SFRS,
        MOV_OPS,
        NUM_LANES,
        NUM_LINK_LANES,
        OPCODE_FIELDS,
        OPCODE_NAMES,
        OPCODES,
        OUT_DSTS,
        OUT_OPS,
        SFRS,
        SYS_OPS,
        WAIT_MODES,
        encode_cnt4,
        unpack_instr,
    )
except ImportError:  # allow running directly from sw/
    from asm import (
        IMEM_DEPTH,
        LINECODE_TABLES,
        lccfg as build_lccfg,
        linecode as build_linecode,
        pack_op,
    )
    from chronio_isa import (
        ALU_OPS,
        BIT_OPS,
        COND_CODES,
        IN_OPS,
        IN_SRCS,
        LINK_OPS,
        LINK_SFRS,
        MOV_OPS,
        NUM_LANES,
        NUM_LINK_LANES,
        OPCODE_FIELDS,
        OPCODE_NAMES,
        OPCODES,
        OUT_DSTS,
        OUT_OPS,
        SFRS,
        SYS_OPS,
        WAIT_MODES,
        encode_cnt4,
        unpack_instr,
    )

# Reverse lookup maps for disassembly
_SYS_NAMES = {v: k.lower() for k, v in SYS_OPS.items()}
_COND_NAMES = {v: k.lower() for k, v in COND_CODES.items()}
_WAIT_MODE_NAMES = {v: k.lower() for k, v in WAIT_MODES.items()}
_MOV_OP_NAMES = {v: k.lower() for k, v in MOV_OPS.items()}
_BIT_OP_NAMES = {v: k.lower() for k, v in BIT_OPS.items()}
_OUT_DST_NAMES = {v: k.lower() for k, v in OUT_DSTS.items()}
_IN_SRC_NAMES = {v: k.lower() for k, v in IN_SRCS.items()}
_ALU_OP_NAMES = {v: k.lower() for k, v in ALU_OPS.items()}
_LINK_OP_NAMES = {v: k.lower() for k, v in LINK_OPS.items()}

# Canonical SFR names (prefer R6/R7 over aliases X/Y when disassembling)
_SFR_NAMES: Dict[int, str] = {}
for _name, _idx in SFRS.items():
    if _idx not in _SFR_NAMES:
        _SFR_NAMES[_idx] = _name
_LINK_SFR_IDS = {SFRS[n] for n in LINK_SFRS}

_PIN1_POLS = {"low": 0, "high": 1, "rise": 2, "fall": 3}
_PIN1_POL_NAMES = {v: k for k, v in _PIN1_POLS.items()}
_PIN2_POLS = {"p1hi_p0fall": 0, "p1hi_p0rise": 1, "both_low": 2, "diff": 3}
_PIN2_POL_NAMES = {v: k for k, v in _PIN2_POLS.items()}

_LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:(.*)$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PIN_CALL_RE = re.compile(r"^(pin|npin)\s*\(([^)]*)\)$", re.IGNORECASE)
_PIN_SPEC_RE = re.compile(r"^(ui|uo|uio)\s*\[\s*(\d+)\s*\]$", re.IGNORECASE)
_TO_CALL_RE = re.compile(r"^(to|other)\s*\(([^)]*)\)$", re.IGNORECASE)
_DELAY_RE = re.compile(r"\[([^\[\]]+)\]")
_SIDE_CALL_RE = re.compile(r"\bside\s*\(([^)]*)\)\s*$", re.IGNORECASE)
_SIDE_RE = re.compile(r"\bside\b\s+(.+)$", re.IGNORECASE)

class ChioError(Exception):
    """Syntax, semantic, or assembly error in a `.chio` source file."""

    def __init__(self, message: str, filename: str = "<chio>", line: int = 0, src: str = "") -> None:
        self.filename = filename
        self.line = line
        self.src = src
        loc = f"{filename}:{line}: " if line else f"{filename}: "
        detail = f"\n  | {src.strip()}" if src.strip() else ""
        super().__init__(f"{loc}{message}{detail}")

@dataclass(slots=True)
class Diagnostic:
    level: str   # "warning" | "error"
    lane: int
    line: int
    message: str

    def __str__(self) -> str:
        return f"[{self.level.upper()}] lane {self.lane}, line {self.line}: {self.message}"

@dataclass(slots=True)
class CompiledProgram:
    words: List[int]
    lane_pcs: Dict[int, int]
    labels: Dict[int, Dict[str, int]]
    listing: List[Tuple[int, int, int, str]]   # (pc, word, lane, src)
    diagnostics: List[Diagnostic] = field(default_factory=list)
    pc_lines: Dict[int, int] = field(default_factory=dict)

@dataclass(slots=True)
class PinDef:
    idx: int
    direction: str   # "in" | "out" | "bidir"
    spec: str        # e.g. "ui[3]", "uo[2]", "uio[0]"

@dataclass(slots=True)
class LanePinCfg:
    out_base: int = 0
    in_base: int = 0
    set_base: int = 0
    side_base: int = 0
    out_cnt: int = 0
    set_cnt: int = 0
    side_cnt: int = 0
    side_opt: int = 0
    has_set: bool = False
    has_side: bool = False

    @property
    def eff_set_cnt(self) -> int:
        return self.set_cnt if self.set_cnt else 8

    @property
    def eff_side_w(self) -> int:
        return 2 if (self.side_opt and self.side_cnt == 3) else self.side_cnt

@dataclass(slots=True)
class _PendingInstr:
    lane: int
    line: int
    src: str
    word: int
    branch_target: Optional[str] = None
    is_call: bool = False
    directive_scratch: Optional[int] = None

def _decode_cnt4(v: int) -> int:
    return 16 if v == 0 else v

def _strip_comment(line: str) -> str:
    """Remove `;` or `//` comments to end of line (`#` is kept as immediate prefix)."""
    out: List[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == ";":
            break
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        out.append(ch)
        i += 1
    return "".join(out)

def _eval_expr(text: str, consts: Dict[str, int], filename: str, line: int, src: str) -> int:
    """Safely evaluate an integer expression using `.const` bindings."""
    expr = text.strip()
    if expr.startswith("#"):
        expr = expr[1:].strip()
    if not expr:
        raise ChioError("Expected integer expression", filename, line, src)
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ChioError(f"Invalid expression {text!r}: {exc.msg}", filename, line, src) from exc

    def _eval_node(node: ast.AST) -> int:
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return int(node.value)
        if isinstance(node, ast.Name):
            if node.id not in consts:
                raise ChioError(f"Undefined constant {node.id!r}", filename, line, src)
            return consts[node.id]
        if isinstance(node, ast.UnaryOp):
            val = _eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +val
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.Invert):
                return ~val
        if isinstance(node, ast.BinOp):
            a = _eval_node(node.left)
            b = _eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, (ast.FloorDiv, ast.Div)):
                if b == 0:
                    raise ChioError("Division by zero in expression", filename, line, src)
                return a // b
            if isinstance(node.op, ast.Mod):
                if b == 0:
                    raise ChioError("Modulo by zero in expression", filename, line, src)
                return a % b
            if isinstance(node.op, ast.LShift):
                return a << b
            if isinstance(node.op, ast.RShift):
                return a >> b
            if isinstance(node.op, ast.BitOr):
                return a | b
            if isinstance(node.op, ast.BitAnd):
                return a & b
            if isinstance(node.op, ast.BitXor):
                return a ^ b
        raise ChioError(f"Unsupported expression syntax: {text!r}", filename, line, src)

    return _eval_node(tree.body)

def _parse_pin_spec(spec: str, filename: str, line: int, src: str) -> PinDef:
    m = _PIN_SPEC_RE.match(spec.strip())
    if not m:
        raise ChioError(f"Invalid pin spec {spec!r}; expected ui[0..7], uo[0..7], or uio[0..7]", filename, line, src)
    bank = m.group(1).lower()
    num = int(m.group(2))
    if not 0 <= num <= 7:
        raise ChioError(f"Pin index {num} out of range 0..7 in {spec!r}", filename, line, src)
    if bank == "ui":
        return PinDef(idx=num, direction="in", spec=f"ui[{num}]")
    if bank == "uo":
        return PinDef(idx=num, direction="out", spec=f"uo[{num}]")
    return PinDef(idx=8 + num, direction="bidir", spec=f"uio[{num}]")

def _resolve_pin(
    tok: str,
    allowed_dirs: Tuple[str, ...],
    role: str,
    consts: Dict[str, int],
    pins: Dict[str, PinDef],
    filename: str,
    line: int,
    src: str,
) -> int:
    """Resolve a pin name, inline ui/uo/uio[n] spec, or integer expression with direction checks."""
    s = tok.strip()
    if s in pins:
        p = pins[s]
        if p.direction not in allowed_dirs:
            raise ChioError(
                f"Pin {s!r} ({p.spec}, {p.direction}) cannot be used for '{role}' (requires {'/'.join(allowed_dirs)})",
                filename, line, src,
            )
        return p.idx
    if _PIN_SPEC_RE.match(s):
        p = _parse_pin_spec(s, filename, line, src)
        if p.direction not in allowed_dirs:
            raise ChioError(
                f"Pin {p.spec} ({p.direction}) cannot be used for '{role}' (requires {'/'.join(allowed_dirs)})",
                filename, line, src,
            )
        return p.idx
    if "in" not in allowed_dirs and "out" not in allowed_dirs:
        raise ChioError(f"Expected bidirectional uio[0..7] pin for '{role}', got {s!r}", filename, line, src)
    return _check_range(_eval_expr(s, consts, filename, line, src), 0, 15, role, filename, line, src)

def _eval_pin_map(
    body: str,
    base: int,
    width: int,
    role: str,
    consts: Dict[str, int],
    pins: Dict[str, PinDef],
    filename: str,
    line: int,
    src: str,
) -> Tuple[int, List[str]]:
    """Parse `PIN=0|1, ...` relative to [base, base+width); return (mask, omitted_pin_warnings)."""
    val = 0
    mentioned_idxs: set[int] = set()
    entries = [e.strip() for e in body.split(",") if e.strip()]
    if not entries:
        raise ChioError(f"Empty pin assignment list in {role}", filename, line, src)
    for entry in entries:
        if "=" not in entry:
            raise ChioError(f"Expected PIN=0|1 in {role}, got {entry!r}", filename, line, src)
        pname, vexpr = (x.strip() for x in entry.split("=", 1))
        idx = _resolve_pin(pname, ("out", "bidir"), role, consts, pins, filename, line, src)
        if not base <= idx < base + width:
            raise ChioError(
                f"Pin {pname!r} (idx {idx}) outside {role} window [{base}..{base + width - 1}]",
                filename, line, src,
            )
        bval = _eval_expr(vexpr, consts, filename, line, src)
        if bval not in (0, 1):
            raise ChioError(f"Pin value for {pname!r} in {role} must be 0 or 1, got {bval}", filename, line, src)
        if idx in mentioned_idxs:
            raise ChioError(f"Duplicate pin {pname!r} (idx {idx}) in {role}", filename, line, src)
        mentioned_idxs.add(idx)
        if bval:
            val |= 1 << (idx - base)

    warnings: List[str] = []
    for pname, pdef in pins.items():
        if pdef.direction in ("out", "bidir") and base <= pdef.idx < base + width and pdef.idx not in mentioned_idxs:
            warnings.append(f"Omitted named pin '{pname}' in {role} defaults to 0")
    return val, warnings

def _split_pincfg_tokens(rest: str) -> List[str]:
    """Split `.pincfg` args on whitespace outside `[...]`, stripping trailing commas."""
    tokens: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in rest:
        if ch == "[":
            depth += 1
            cur.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch.isspace() and depth == 0:
            if cur:
                tok = "".join(cur).rstrip(",")
                if tok:
                    tokens.append(tok)
                cur = []
        else:
            cur.append(ch)
    if cur:
        tok = "".join(cur).rstrip(",")
        if tok:
            tokens.append(tok)
    return tokens

def _parse_pincfg_pins(
    v: str,
    allowed_dirs: Tuple[str, ...],
    role: str,
    consts: Dict[str, int],
    pins: Dict[str, PinDef],
    filename: str,
    line_no: int,
    raw_src: str,
) -> Tuple[int, int, bool, bool]:
    """Parse a `.pincfg` pin or contiguous pin list; return (base, cnt, is_named_or_list, is_list)."""
    inner = v.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1].strip()
    items = [x.strip() for x in inner.split(",") if x.strip()]
    if not items:
        raise ChioError(f"Empty pin list in .pincfg {role}=", filename, line_no, raw_src)
    if len(items) == 1:
        tok = items[0]
        idx = _resolve_pin(tok, allowed_dirs, role, consts, pins, filename, line_no, raw_src)
        is_named = (tok in pins) or bool(_PIN_SPEC_RE.match(tok))
        return idx, 1, is_named, False
    idxs: List[int] = []
    seen: set[int] = set()
    for tok in items:
        idx = _resolve_pin(tok, allowed_dirs, role, consts, pins, filename, line_no, raw_src)
        if idx in seen:
            raise ChioError(f"Duplicate pin {tok!r} (idx {idx}) in .pincfg {role}=", filename, line_no, raw_src)
        seen.add(idx)
        idxs.append(idx)
    sorted_idxs = sorted(idxs)
    if sorted_idxs != list(range(sorted_idxs[0], sorted_idxs[0] + len(sorted_idxs))):
        raise ChioError(
            f"Pins in .pincfg {role}= must be contiguous (got indices {sorted_idxs})",
            filename, line_no, raw_src,
        )
    return sorted_idxs[0], len(sorted_idxs), True, True

def _extract_modifiers(
    text: str,
    consts: Dict[str, int],
    pins: Dict[str, PinDef],
    pin_cfg: Optional[LanePinCfg],
    filename: str,
    line: int,
    src: str,
    side_info: Optional[Dict[str, bool]] = None,
) -> Tuple[str, int, int, List[str]]:
    """Strip trailing `[delay]` and `side N` / `side(PIN=val, ...)` modifiers in either order."""
    delay = 0
    sideset = 0
    got_delay = False
    got_side = False
    extra_warnings: List[str] = []
    cur = text.strip()

    while True:
        # Trailing [delay]
        if cur.endswith("]"):
            open_idx = cur.rfind("[")
            if open_idx == -1:
                raise ChioError("Unmatched ']'", filename, line, src)
            if got_delay:
                raise ChioError("Duplicate delay modifier '[...]'", filename, line, src)
            delay_expr = cur[open_idx + 1 : -1]
            delay = _eval_expr(delay_expr, consts, filename, line, src)
            if not 0 <= delay <= 31:
                raise ChioError(f"Delay {delay} out of range 0..31", filename, line, src)
            got_delay = True
            cur = cur[:open_idx].strip()
            continue

        # Trailing named `side(PIN=0|1, ...)`
        mc = _SIDE_CALL_RE.search(cur)
        if mc:
            if got_side:
                raise ChioError("Duplicate 'side' modifier", filename, line, src)
            prefix = cur[: mc.start()].rstrip()
            if not prefix or prefix.startswith("."):
                break
            if pin_cfg is None or not pin_cfg.has_side or pin_cfg.eff_side_w == 0:
                raise ChioError("side(...) requires .pincfg side=... side_cnt=... in this lane", filename, line, src)
            val, warns = _eval_pin_map(
                mc.group(1),
                pin_cfg.side_base,
                pin_cfg.eff_side_w,
                "side(...)",
                consts,
                pins,
                filename,
                line,
                src,
            )
            extra_warnings.extend(warns)
            sideset = val | (0x4 if pin_cfg.side_opt else 0)
            got_side = True
            if side_info is not None:
                side_info["any"] = True
                side_info["named"] = True
            cur = prefix
            continue

        # Trailing raw `side <expr>` (backwards-compatible)
        m = _SIDE_RE.search(cur)
        if m:
            if got_side:
                raise ChioError("Duplicate 'side' modifier", filename, line, src)
            prefix = cur[: m.start()].rstrip()
            if not prefix or prefix.startswith("."):
                break
            side_expr = m.group(1).strip()
            if side_expr.startswith("="):
                break
            sideset = _eval_expr(side_expr, consts, filename, line, src)
            if not 0 <= sideset <= 7:
                raise ChioError(f"Sideset {sideset} out of range 0..7", filename, line, src)
            got_side = True
            if side_info is not None:
                side_info["any"] = True
            cur = prefix
            continue
        break

    return cur, delay, sideset, extra_warnings

def _split_args(text: str) -> List[str]:
    """Split comma-separated operands while ignoring commas inside () and {}."""
    if not text.strip():
        return []
    parts: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in text:
        if ch in ("(", "{"):
            depth += 1
        elif ch in (")", "}"):
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur).strip())
    return parts

def _parse_reg(tok: str, filename: str, line: int, src: str) -> int:
    name = tok.strip().upper()
    if name not in SFRS:
        raise ChioError(f"Unknown register {tok!r}", filename, line, src)
    return SFRS[name]

def _parse_gpr(tok: str, filename: str, line: int, src: str) -> int:
    idx = _parse_reg(tok, filename, line, src)
    if idx > 7:
        raise ChioError(f"Register {tok!r} is an SFR; expected GPR (R0..R7, X, Y)", filename, line, src)
    return idx

def _check_range(val: int, lo: int, hi: int, name: str, filename: str, line: int, src: str) -> int:
    if not lo <= val <= hi:
        raise ChioError(f"{name}={val} out of range {lo}..{hi}", filename, line, src)
    return val

def _extract_fields(word: int, opcode_name: str) -> Dict[str, int]:
    """Extract named operand fields from a packed 32-bit instruction word."""
    operand = word & 0x7FFFF
    return {
        name: (operand >> lsb) & ((1 << width) - 1)
        for name, _msb, lsb, width in OPCODE_FIELDS[opcode_name]
    }

def _pack(
    _opcode_name: str, _delay: int, _sideset: int, _filename: str, _line: int, _src: str, **fields: int
) -> int:
    try:
        return pack_op(_opcode_name, delay=_delay, sideset=_sideset, **fields)
    except (ValueError, KeyError, AssertionError) as exc:
        raise ChioError(str(exc), _filename, _line, _src) from exc

def _parse_cnt(
    tok: Optional[str], consts: Dict[str, int], filename: str, line: int, src: str, default: int = 1
) -> int:
    if tok is None:
        return default
    val = _eval_expr(tok, consts, filename, line, src)
    _check_range(val, 1, 16, "count", filename, line, src)
    return val

def _parse_directive(
    line_text: str,
    line_no: int,
    raw_src: str,
    filename: str,
    consts: Dict[str, int],
    state: dict,
) -> None:
    parts = line_text.split(None, 1)
    dname = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""

    if dname == ".const":
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$", rest)
        if not m:
            raise ChioError("Syntax: .const <NAME> <expr>", filename, line_no, raw_src)
        name, expr = m.group(1), m.group(2)
        if name in state["pins"]:
            raise ChioError(f"Constant {name!r} conflicts with declared .pin", filename, line_no, raw_src)
        consts[name] = _eval_expr(expr, consts, filename, line_no, raw_src)
        return

    if dname == ".pin":
        entries = [e.strip() for e in rest.split(",") if e.strip()]
        if not entries:
            raise ChioError("Syntax: .pin <NAME> = <ui|uo|uio>[0..7] [, ...]", filename, line_no, raw_src)
        for entry in entries:
            if "=" not in entry:
                raise ChioError(f"Expected NAME = ui|uo|uio[n], got {entry!r}", filename, line_no, raw_src)
            pname, spec = (x.strip() for x in entry.split("=", 1))
            if not _IDENT_RE.match(pname):
                raise ChioError(f"Invalid pin name {pname!r}", filename, line_no, raw_src)
            if pname.upper() in SFRS:
                raise ChioError(f"Pin name {pname!r} conflicts with register name", filename, line_no, raw_src)
            if pname in consts:
                raise ChioError(f"Pin name {pname!r} conflicts with .const name", filename, line_no, raw_src)
            if pname in state["pins"]:
                raise ChioError(f"Duplicate .pin declaration {pname!r}", filename, line_no, raw_src)
            state["pins"][pname] = _parse_pin_spec(spec, filename, line_no, raw_src)
        return

    if dname == ".lane":
        if state["in_repeat"]:
            raise ChioError("Cannot switch .lane inside a repeat block", filename, line_no, raw_src)
        if not rest:
            raise ChioError("Syntax: .lane <0..3>", filename, line_no, raw_src)
        lane = _eval_expr(rest, consts, filename, line_no, raw_src)
        _check_range(lane, 0, NUM_LANES - 1, "lane", filename, line_no, raw_src)
        if lane in state["seen_lanes"]:
            raise ChioError(f"Duplicate .lane {lane} section", filename, line_no, raw_src)
        state["seen_lanes"].add(lane)
        state["lane"] = lane
        state["lanes"].setdefault(lane, [])
        state["labels"].setdefault(lane, {})
        state["lane_order"].append(lane)
        return

    # Code-emitting directives enter the current lane (default lane 0)
    lane = state["ensure_lane"]()

    if dname == ".linecode":
        preset = rest.strip().lower()
        if preset not in LINECODE_TABLES:
            raise ChioError(
                f"Unknown linecode preset {rest!r}; expected {sorted(LINECODE_TABLES)}",
                filename, line_no, raw_src,
            )
        for stmt in build_linecode(preset):
            state["emit"](lane, line_no, f".linecode {preset}", stmt.word)
        return

    if dname == ".lccfg":
        reg_idx = 0
        flags: Dict[str, object] = {}
        for tok in rest.replace(",", " ").split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                k = k.lower()
                if k == "reg":
                    reg_idx = _parse_gpr(v, filename, line_no, raw_src)
                elif k == "stuff_len":
                    val = _eval_expr(v, consts, filename, line_no, raw_src)
                    _check_range(val, 0, 7, "stuff_len", filename, line_no, raw_src)
                    flags["stuff_len"] = val
                elif k in ("two_phase", "dpll", "crc32", "stuff_same", "diff", "stream", "crc_auto"):
                    flags[k] = bool(_eval_expr(v, consts, filename, line_no, raw_src))
                else:
                    raise ChioError(f"Unknown .lccfg field {k!r}", filename, line_no, raw_src)
            else:
                k = tok.lower()
                if k in ("two_phase", "dpll", "crc32", "stuff_same", "diff", "stream", "crc_auto"):
                    flags[k] = True
                else:
                    raise ChioError(f"Unknown .lccfg flag {k!r}", filename, line_no, raw_src)
        cfg = build_lccfg(**flags)  # type: ignore[arg-type]
        state["emit"](lane, line_no, f".lccfg {rest} (ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=cfg), directive_scratch=reg_idx)
        state["emit"](lane, line_no, f".lccfg {rest} (mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=SFRS["LCCFG"], src=reg_idx, op=0))
        return

    if dname == ".sercfg":
        reg_idx = 0
        cpol = cpha = msb_first = ext_clk = clk_pin = 0
        for tok in rest.replace(",", " ").split():
            if "=" in tok:
                k, v = (x.strip() for x in tok.split("=", 1))
                k = k.lower()
                if k == "reg":
                    reg_idx = _parse_gpr(v, filename, line_no, raw_src)
                elif k == "clk_pin":
                    clk_pin = _resolve_pin(v, ("in", "bidir"), "clk_pin", consts, state["pins"], filename, line_no, raw_src)
                elif k == "cpol":
                    cpol = int(bool(_eval_expr(v, consts, filename, line_no, raw_src)))
                elif k == "cpha":
                    cpha = int(bool(_eval_expr(v, consts, filename, line_no, raw_src)))
                elif k == "msb_first":
                    msb_first = int(bool(_eval_expr(v, consts, filename, line_no, raw_src)))
                elif k == "ext_clk":
                    ext_clk = int(bool(_eval_expr(v, consts, filename, line_no, raw_src)))
                else:
                    raise ChioError(f"Unknown .sercfg field {k!r}", filename, line_no, raw_src)
            else:
                k = tok.lower()
                if k == "cpol":
                    cpol = 1
                elif k == "cpha":
                    cpha = 1
                elif k == "msb_first":
                    msb_first = 1
                elif k == "ext_clk":
                    ext_clk = 1
                else:
                    raise ChioError(f"Unknown .sercfg flag {k!r}", filename, line_no, raw_src)
        val = cpol | (cpha << 1) | (msb_first << 2) | (ext_clk << 3) | ((clk_pin & 0xF) << 4)
        state["emit"](lane, line_no, f".sercfg {rest} (ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=val), directive_scratch=reg_idx)
        state["emit"](lane, line_no, f".sercfg {rest} (mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=SFRS["SERCFG"], src=reg_idx, op=0))
        return

    if dname == ".pindirs":
        reg_idx = 0
        out_mask = 0
        od_mask = 0
        # Keep comma-separated pin lists intact inside out=A,B / open_drain=A,B
        for tok in rest.split():
            if "=" not in tok:
                raise ChioError(f"Expected key=value in .pindirs, got {tok!r}", filename, line_no, raw_src)
            k, v = (x.strip() for x in tok.split("=", 1))
            k = k.lower()
            if k == "reg":
                reg_idx = _parse_gpr(v, filename, line_no, raw_src)
            elif k in ("out", "open_drain"):
                plist = [x.strip() for x in v.split(",") if x.strip()]
                if not plist:
                    raise ChioError(f"Empty pin list in .pindirs {k}=", filename, line_no, raw_src)
                for ptok in plist:
                    idx = _resolve_pin(ptok, ("bidir",), f".pindirs {k}", consts, state["pins"], filename, line_no, raw_src)
                    bit = 1 << (idx - 8)
                    out_mask |= bit
                    if k == "open_drain":
                        od_mask |= bit
            else:
                raise ChioError(f"Unknown .pindirs field {k!r}", filename, line_no, raw_src)
        val = out_mask | (od_mask << 8)
        state["emit"](lane, line_no, f".pindirs {rest} (ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=val), directive_scratch=reg_idx)
        state["emit"](lane, line_no, f".pindirs {rest} (mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=SFRS["PINDIRS"], src=reg_idx, op=0))
        return

    if dname == ".set":
        reg_idx = 0
        m_reg = re.search(r"\breg\s*=\s*([A-Za-z0-9_]+)\s*$", rest, re.IGNORECASE)
        body_set = rest
        if m_reg:
            reg_idx = _parse_gpr(m_reg.group(1), filename, line_no, raw_src)
            body_set = rest[: m_reg.start()].strip().rstrip(",")
        if "=" in body_set:
            sfr_tok, expr_tok = (x.strip() for x in body_set.split("=", 1))
        elif "," in body_set:
            sfr_tok, expr_tok = (x.strip() for x in body_set.split(",", 1))
        else:
            raise ChioError("Syntax: .set <SFR> = <expr> [reg=Rn]", filename, line_no, raw_src)
        dst = _parse_reg(sfr_tok, filename, line_no, raw_src)
        imm16 = _check_range(_eval_expr(expr_tok, consts, filename, line_no, raw_src), 0, 0xFFFF, "imm16", filename, line_no, raw_src)
        state["emit"](lane, line_no, f".set {rest} (ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=imm16), directive_scratch=reg_idx)
        state["emit"](lane, line_no, f".set {rest} (mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=dst, src=reg_idx, op=0))
        return

    if dname == ".pincfg":
        reg_idx = 0
        out_b = in_b = set_b = side_b = 0
        out_c = set_c = side_c = side_o = evt_s = 0
        explicit_out_cnt = explicit_set_cnt = explicit_side_cnt = False
        inferred_out_cnt: Optional[int] = None
        inferred_set_cnt: Optional[int] = None
        inferred_side_cnt: Optional[int] = None
        side_is_list = False
        has_cfg1 = False
        has_set = False
        has_side = False
        pins = state["pins"]
        for tok in _split_pincfg_tokens(rest):
            if "=" in tok:
                k, v = tok.split("=", 1)
                k = k.lower()
                if k == "reg":
                    reg_idx = _parse_gpr(v, filename, line_no, raw_src)
                elif k == "out":
                    out_b, cnt, is_named, _ = _parse_pincfg_pins(v, ("out", "bidir"), "out", consts, pins, filename, line_no, raw_src)
                    if is_named:
                        inferred_out_cnt = cnt
                elif k == "in":
                    in_b = _resolve_pin(v, ("in", "bidir"), "in", consts, pins, filename, line_no, raw_src)
                elif k == "set":
                    set_b, cnt, is_named, _ = _parse_pincfg_pins(v, ("out", "bidir"), "set", consts, pins, filename, line_no, raw_src)
                    if is_named:
                        inferred_set_cnt = cnt
                    has_set = True
                elif k == "side":
                    side_b, cnt, is_named, is_list = _parse_pincfg_pins(v, ("out", "bidir"), "side", consts, pins, filename, line_no, raw_src)
                    if is_named:
                        inferred_side_cnt = cnt
                    if is_list:
                        side_is_list = True
                    has_side = True
                elif k == "out_cnt":
                    out_c = _check_range(_eval_expr(v, consts, filename, line_no, raw_src), 0, 15, "out_cnt", filename, line_no, raw_src)
                    explicit_out_cnt = True
                    has_cfg1 = True
                elif k == "set_cnt":
                    set_c = _check_range(_eval_expr(v, consts, filename, line_no, raw_src), 0, 15, "set_cnt", filename, line_no, raw_src)
                    explicit_set_cnt = True
                    has_cfg1 = True
                elif k == "side_cnt":
                    side_c = _check_range(_eval_expr(v, consts, filename, line_no, raw_src), 0, 3, "side_cnt", filename, line_no, raw_src)
                    explicit_side_cnt = True
                    has_cfg1 = True
                elif k == "side_opt":
                    side_o = int(bool(_eval_expr(v, consts, filename, line_no, raw_src)))
                    has_cfg1 = True
                elif k == "evt_sel":
                    evt_s = _check_range(_eval_expr(v, consts, filename, line_no, raw_src), 0, 7, "evt_sel", filename, line_no, raw_src)
                    has_cfg1 = True
                else:
                    raise ChioError(f"Unknown .pincfg field {k!r}", filename, line_no, raw_src)
            elif tok.lower() == "side_opt":
                side_o = 1
                has_cfg1 = True
            else:
                raise ChioError(f"Expected key=value in .pincfg, got {tok!r}", filename, line_no, raw_src)
        if not explicit_out_cnt and inferred_out_cnt is not None:
            out_c = inferred_out_cnt
            has_cfg1 = True
        if not explicit_set_cnt and inferred_set_cnt is not None:
            set_c = inferred_set_cnt
            has_cfg1 = True
        if not explicit_side_cnt and inferred_side_cnt is not None:
            side_c = inferred_side_cnt
            has_cfg1 = True
        _check_range(out_c, 0, 15, "out_cnt", filename, line_no, raw_src)
        _check_range(set_c, 0, 15, "set_cnt", filename, line_no, raw_src)
        _check_range(side_c, 0, 3, "side_cnt", filename, line_no, raw_src)
        if side_o == 1 and side_is_list and side_c == 3:
            raise ChioError(
                "side_opt only supports 1..2 sideset pins in hardware (bit 2 is enable); got 3 pins",
                filename, line_no, raw_src,
            )
        state["lane_pincfg"][lane] = LanePinCfg(
            out_base=out_b, in_base=in_b, set_base=set_b, side_base=side_b,
            out_cnt=out_c, set_cnt=set_c, side_cnt=side_c, side_opt=side_o,
            has_set=has_set, has_side=has_side,
        )
        cfg0 = (out_b & 0xF) | ((in_b & 0xF) << 4) | ((set_b & 0xF) << 8) | ((side_b & 0xF) << 12)
        state["emit"](lane, line_no, f".pincfg {rest} (cfg0 ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=cfg0), directive_scratch=reg_idx)
        state["emit"](lane, line_no, f".pincfg {rest} (cfg0 mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=SFRS["PINCFG0"], src=reg_idx, op=0))
        if has_cfg1:
            cfg1 = (out_c & 0xF) | ((set_c & 0xF) << 4) | ((side_c & 0x3) << 8) | ((side_o & 1) << 10) | ((evt_s & 0x7) << 13)
            state["emit"](lane, line_no, f".pincfg {rest} (cfg1 ldi)", _pack("LDI", 0, 0, filename, line_no, raw_src, rd=reg_idx, imm16=cfg1), directive_scratch=reg_idx)
            state["emit"](lane, line_no, f".pincfg {rest} (cfg1 mov)", _pack("MOV", 0, 0, filename, line_no, raw_src, dst=SFRS["PINCFG1"], src=reg_idx, op=0))
        return

    raise ChioError(f"Unknown directive {dname!r}", filename, line_no, raw_src)

def _parse_instruction(
    text: str,
    consts: Dict[str, int],
    pins: Dict[str, PinDef],
    pin_cfg: Optional[LanePinCfg],
    filename: str,
    line_no: int,
    raw_src: str,
    side_info: Optional[Dict[str, bool]] = None,
) -> Tuple[int, Optional[str], bool, List[str]]:
    """Parse one `.chio` instruction into (word, branch_target, is_call, warnings)."""
    body, delay, sideset, extra_warnings = _extract_modifiers(
        text, consts, pins, pin_cfg, filename, line_no, raw_src, side_info=side_info
    )
    if not body:
        raise ChioError("Modifier with no instruction", filename, line_no, raw_src)

    parts = body.split(None, 1)
    head = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""
    head_parts = head.lower().split(".")
    mnem = head_parts[0]
    mods = head_parts[1:]

    def err(msg: str) -> ChioError:
        return ChioError(msg, filename, line_no, raw_src)

    def pk(_op: str, **fields: int) -> int:
        return _pack(_op, delay, sideset, filename, line_no, raw_src, **fields)

    if mnem in ("nop", "halt", "irq", "sig", "clr", "trig", "brk", "sync"):
        if mods:
            raise err(f"Unexpected modifiers on {mnem}: {'.'.join(mods)}")
        arg = 0
        if rest:
            arg = _check_range(_eval_expr(rest, consts, filename, line_no, raw_src), 0, 0x7FFF, "arg", filename, line_no, raw_src)
        elif mnem in ("sig", "clr"):
            raise err(f"{mnem} requires an event index argument")
        if mnem in ("sig", "clr") and not 0 <= arg <= 7:
            raise err(f"{mnem} event index {arg} out of range 0..7")
        return pk("SYS", sub=SYS_OPS[mnem.upper()], arg=arg), None, False, extra_warnings

    if mnem == "call":
        if mods or not rest:
            raise err("Syntax: call <label>")
        if not _IDENT_RE.match(rest):
            raise err(f"Invalid call target label {rest!r}")
        return pk("CALL", addr=0), rest, True, extra_warnings

    if mnem == "ret":
        if mods or rest:
            raise err("Syntax: ret")
        return pk("RET"), None, False, extra_warnings

    if mnem == "jmp":
        cond = "ALWAYS"
        pin_sel = 0
        target = ""

        # Check pin(N) / npin(N) in modifier position: `jmp.pin(3) label`
        if len(mods) == 1:
            mp = _PIN_CALL_RE.match(mods[0])
            if mp:
                cond = mp.group(1).upper()
                pin_sel = _resolve_pin(mp.group(2), ("in", "bidir"), "jmp pin", consts, pins, filename, line_no, raw_src)
                target = rest.strip()
            else:
                cu = mods[0].upper()
                if cu not in COND_CODES:
                    raise err(f"Unknown JMP condition {mods[0]!r}")
                cond = cu
                target = rest.strip()
        elif len(mods) > 1:
            raise err(f"Too many JMP modifiers: {head}")
        else:
            args = _split_args(rest)
            if len(args) == 1:
                target = args[0]
            elif len(args) == 2:
                mp = _PIN_CALL_RE.match(args[0])
                if not mp:
                    raise err(f"Expected pin(N)/npin(N) before comma in jmp, got {args[0]!r}")
                cond = mp.group(1).upper()
                pin_sel = _resolve_pin(mp.group(2), ("in", "bidir"), "jmp pin", consts, pins, filename, line_no, raw_src)
                target = args[1]
            else:
                raise err("Syntax: jmp[.cond|.pin(n)|.npin(n)] <label>")

        if not _IDENT_RE.match(target):
            raise err(f"Invalid jump target label {target!r}")
        return pk("JMP", cond=COND_CODES[cond], pin_sel=pin_sel, addr=0), target, False, extra_warnings

    if mnem == "wait":
        tmo = 0
        sync_tcmp = 0
        keep_evt = False
        for m in mods:
            if m == "tmo":
                tmo = 1
            elif m == "sync":
                sync_tcmp = 1
            elif m == "keep":
                keep_evt = True
            else:
                raise err(f"Unknown WAIT modifier '.{m}'")

        wtoks = rest.replace(",", " ").split()
        if not wtoks:
            raise err("WAIT requires a condition")
        w0 = wtoks[0].lower()

        if w0 in _PIN1_POLS:
            if len(wtoks) != 2:
                raise err(f"Syntax: wait {w0} pin(<n>)")
            mp = _PIN_CALL_RE.match(wtoks[1])
            if not mp or mp.group(1).lower() != "pin":
                raise err(f"Expected pin(<n>), got {wtoks[1]!r}")
            pin = _resolve_pin(mp.group(2), ("in", "bidir"), "wait pin", consts, pins, filename, line_no, raw_src)
            return pk("WAIT", mode=WAIT_MODES["PIN1"], pol=_PIN1_POLS[w0], srcA=pin, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "pin":
            if len(wtoks) != 3:
                raise err("Syntax: wait pin <n>, <low|high|rise|fall|0..3>")
            pin = _resolve_pin(wtoks[1], ("in", "bidir"), "wait pin", consts, pins, filename, line_no, raw_src)
            pol_tok = wtoks[2].lower()
            pol = _PIN1_POLS[pol_tok] if pol_tok in _PIN1_POLS else _check_range(_eval_expr(pol_tok, consts, filename, line_no, raw_src), 0, 3, "pol", filename, line_no, raw_src)
            return pk("WAIT", mode=WAIT_MODES["PIN1"], pol=pol, srcA=pin, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "pin2":
            if len(wtoks) != 2:
                raise err("Syntax: wait pin2 <p1hi_p0fall|p1hi_p0rise|both_low|diff|0..3>")
            pt = wtoks[1].lower()
            pol = _PIN2_POLS[pt] if pt in _PIN2_POLS else _check_range(_eval_expr(pt, consts, filename, line_no, raw_src), 0, 3, "pin2 pol", filename, line_no, raw_src)
            return pk("WAIT", mode=WAIT_MODES["PIN2"], pol=pol, srcA=0, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "sync8":
            if len(wtoks) != 2:
                raise err("Syntax: wait sync8 <pattern>")
            pat = _check_range(_eval_expr(wtoks[1], consts, filename, line_no, raw_src), 0, 255, "sync8 pattern", filename, line_no, raw_src)
            return pk("WAIT", mode=WAIT_MODES["SYNC8"], pol=0, srcA=pat & 0xF, srcB=(pat >> 4) & 0xF, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "time":
            return pk("WAIT", mode=WAIT_MODES["INTERNAL"], pol=0, srcA=0, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "evt":
            if len(wtoks) < 2 or len(wtoks) > 3:
                raise err("Syntax: wait evt <0..7> [keep]")
            evt_idx = _check_range(_eval_expr(wtoks[1], consts, filename, line_no, raw_src), 0, 7, "evt", filename, line_no, raw_src)
            auto_clear = 0 if keep_evt else 1
            if len(wtoks) == 3:
                if wtoks[2].lower() != "keep":
                    raise err(f"Unknown wait evt modifier {wtoks[2]!r}; expected 'keep'")
                auto_clear = 0
            return pk("WAIT", mode=WAIT_MODES["INTERNAL"], pol=auto_clear, srcA=1, srcB=evt_idx, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "ser":
            return pk("WAIT", mode=WAIT_MODES["INTERNAL"], pol=0, srcA=2, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        if w0 == "fifo":
            if len(wtoks) != 2 or wtoks[1].lower() not in ("tx", "rx"):
                raise err("Syntax: wait fifo <tx|rx>")
            rx = 1 if wtoks[1].lower() == "rx" else 0
            return pk("WAIT", mode=WAIT_MODES["INTERNAL"], pol=rx, srcA=3, srcB=0, tmo_en=tmo, sync_tcmp=sync_tcmp), None, False, extra_warnings

        raise err(f"Unknown WAIT target {wtoks[0]!r}")

    if mnem == "out":
        at = ser = 0
        op = "NORMAL"
        for m in mods:
            if m == "at":
                at = 1
            elif m == "ser":
                ser = 1
            elif m == "autopull":
                if op != "NORMAL":
                    raise err("Cannot combine .autopull and .inv on out")
                op = "AUTOPULL"
            elif m == "inv":
                if op != "NORMAL":
                    raise err("Cannot combine .autopull and .inv on out")
                op = "INVERT"
            else:
                raise err(f"Unknown OUT modifier '.{m}'")
        args = _split_args(rest)
        if not 1 <= len(args) <= 2:
            raise err("Syntax: out[.at][.ser][.autopull|.inv] <dst> [, <cnt=1>]")
        dst = args[0].upper()
        if dst not in OUT_DSTS:
            raise err(f"Unknown OUT destination {args[0]!r}")
        cnt = _parse_cnt(args[1] if len(args) == 2 else None, consts, filename, line_no, raw_src)
        return pk("OUT", at=at, dst=OUT_DSTS[dst], cnt=encode_cnt4(cnt), op=OUT_OPS[op], ser=ser), None, False, extra_warnings

    if mnem == "in":
        at = ser = 0
        op = "NORMAL"
        for m in mods:
            if m == "at":
                at = 1
            elif m == "ser":
                ser = 1
            elif m == "autopush":
                if op != "NORMAL":
                    raise err("Cannot combine .autopush and .inv on in")
                op = "AUTOPUSH"
            elif m == "inv":
                if op != "NORMAL":
                    raise err("Cannot combine .autopush and .inv on in")
                op = "INVERT"
            else:
                raise err(f"Unknown IN modifier '.{m}'")
        args = _split_args(rest)
        if not 1 <= len(args) <= 2:
            raise err("Syntax: in[.at][.ser][.autopush|.inv] <src> [, <cnt=1>]")
        src_name = args[0].upper()
        if src_name not in IN_SRCS:
            raise err(f"Unknown IN source {args[0]!r}")
        cnt = _parse_cnt(args[1] if len(args) == 2 else None, consts, filename, line_no, raw_src)
        return pk("IN", at=at, src=IN_SRCS[src_name], cnt=encode_cnt4(cnt), op=IN_OPS[op], ser=ser), None, False, extra_warnings

    if mnem == "set":
        at = 0
        for m in mods:
            if m == "at":
                at = 1
            else:
                raise err(f"Unknown SET modifier '.{m}'")
        args = _split_args(rest)
        if len(args) != 2:
            raise err("Syntax: set[.at] <pins|pindirs>[.hi], <imm8 | {PIN=0|1, ...}>")
        tgt_parts = args[0].lower().split(".")
        tgt = tgt_parts[0]
        if tgt not in ("pins", "pindirs"):
            raise err(f"Unknown SET target {args[0]!r}; expected pins or pindirs")
        hi = 0
        for tm in tgt_parts[1:]:
            if tm == "hi":
                hi = 1
            elif tm == "lo":
                hi = 0
            else:
                raise err(f"Unknown SET target modifier '.{tm}'")
        val_tok = args[1].strip()
        if val_tok.startswith("{") and val_tok.endswith("}"):
            if tgt != "pins" or hi:
                raise err("Named pin map {...} is only supported for 'set pins, {...}'")
            if pin_cfg is None or not pin_cfg.has_set:
                raise err("set pins, {...} requires .pincfg set=... in this lane")
            imm8, warns = _eval_pin_map(
                val_tok[1:-1],
                pin_cfg.set_base,
                pin_cfg.eff_set_cnt,
                "set {...}",
                consts,
                pins,
                filename,
                line_no,
                raw_src,
            )
            extra_warnings.extend(warns)
        else:
            imm8 = _check_range(_eval_expr(val_tok, consts, filename, line_no, raw_src), 0, 255, "imm8", filename, line_no, raw_src)
        return pk("SET", at=at, dir=1 if tgt == "pindirs" else 0, hi=hi, imm8=imm8), None, False, extra_warnings

    if mnem == "xchg":
        at = ser = 0
        for m in mods:
            if m == "at":
                at = 1
            elif m == "ser":
                ser = 1
            else:
                raise err(f"Unknown XCHG modifier '.{m}'")
        args = _split_args(rest)
        if len(args) > 1:
            raise err("Syntax: xchg[.at][.ser] [<cnt=1>]")
        cnt = _parse_cnt(args[0] if args else None, consts, filename, line_no, raw_src)
        return pk("XCHG", at=at, cnt=encode_cnt4(cnt), ser=ser), None, False, extra_warnings

    if mnem in ("mov", "mvn"):
        op_name = "INV" if mnem == "mvn" else "NONE"
        if mods:
            if mnem == "mvn" or len(mods) != 1 or mods[0].upper() not in MOV_OPS:
                raise err(f"Unknown MOV modifier: {head}")
            op_name = mods[0].upper()
        # Accept space-separated `mov inv R1, R0`
        if mnem == "mov" and op_name == "NONE":
            lead = rest.split(None, 1)
            if len(lead) == 2 and lead[0].upper() in ("INV", "BREV", "BSWAP") and "," not in lead[0]:
                op_name = lead[0].upper()
                rest = lead[1]
        args = _split_args(rest)
        if len(args) != 2:
            raise err("Syntax: mov[.inv|.brev|.bswap] <dst>, <src>")
        dst = _parse_reg(args[0], filename, line_no, raw_src)
        src_r = _parse_reg(args[1], filename, line_no, raw_src)
        return pk("MOV", dst=dst, src=src_r, op=MOV_OPS[op_name]), None, False, extra_warnings

    if mnem == "ldi":
        if mods:
            raise err(f"Unexpected modifiers on ldi: {head}")
        args = _split_args(rest)
        if len(args) != 2:
            raise err("Syntax: ldi <Rd>, <imm16>")
        rd = _parse_gpr(args[0], filename, line_no, raw_src)
        imm16 = _eval_expr(args[1], consts, filename, line_no, raw_src)
        _check_range(imm16, 0, 0xFFFF, "imm16", filename, line_no, raw_src)
        return pk("LDI", rd=rd, imm16=imm16), None, False, extra_warnings

    if mnem.upper() in ALU_OPS:
        if mods:
            raise err(f"Unexpected modifiers on {mnem}: {head}")
        fn = mnem.upper()
        args = _split_args(rest)
        if fn in ("CMP", "TST"):
            if len(args) == 2:
                rd, rs, rhs_tok = 0, _parse_gpr(args[0], filename, line_no, raw_src), args[1]
            elif len(args) == 3:
                rd, rs, rhs_tok = _parse_gpr(args[0], filename, line_no, raw_src), _parse_gpr(args[1], filename, line_no, raw_src), args[2]
            else:
                raise err(f"Syntax: {mnem} <Rs>, <Rt|imm8>")
        elif fn in ("PAR", "BREV8"):
            if len(args) == 2:
                rd, rs, rhs_tok = _parse_gpr(args[0], filename, line_no, raw_src), _parse_gpr(args[1], filename, line_no, raw_src), "0"
            elif len(args) == 3:
                rd, rs, rhs_tok = _parse_gpr(args[0], filename, line_no, raw_src), _parse_gpr(args[1], filename, line_no, raw_src), args[2]
            else:
                raise err(f"Syntax: {mnem} <Rd>, <Rs>")
        else:
            if len(args) != 3:
                raise err(f"Syntax: {mnem} <Rd>, <Rs>, <Rt|imm8>")
            rd = _parse_gpr(args[0], filename, line_no, raw_src)
            rs = _parse_gpr(args[1], filename, line_no, raw_src)
            rhs_tok = args[2]

        if rhs_tok.upper() in SFRS and not rhs_tok.startswith("#"):
            imm_en = 0
            rhs = _parse_gpr(rhs_tok, filename, line_no, raw_src)
        else:
            imm_en = 1
            rhs = _check_range(_eval_expr(rhs_tok, consts, filename, line_no, raw_src), 0, 255, "imm8", filename, line_no, raw_src)
        return pk("ALU", fn=ALU_OPS[fn], rd=rd, rs=rs, imm_en=imm_en, rt_imm8=rhs), None, False, extra_warnings

    if mnem.upper() in BIT_OPS:
        if mods:
            raise err(f"Unexpected modifiers on {mnem}: {head}")
        fn = mnem.upper()
        args = _split_args(rest)
        if fn == "BTST":
            if len(args) == 2:
                rd, rs, btok = 0, _parse_gpr(args[0], filename, line_no, raw_src), args[1]
            elif len(args) == 3:
                rd, rs, btok = _parse_gpr(args[0], filename, line_no, raw_src), _parse_gpr(args[1], filename, line_no, raw_src), args[2]
            else:
                raise err("Syntax: btst <Rs>, <bit0..15>")
        else:
            if len(args) != 3:
                raise err(f"Syntax: {mnem} <Rd>, <Rs>, <bit0..15>")
            rd = _parse_gpr(args[0], filename, line_no, raw_src)
            rs = _parse_gpr(args[1], filename, line_no, raw_src)
            btok = args[2]
        bit_idx = _check_range(_eval_expr(btok, consts, filename, line_no, raw_src), 0, 15, "bit_idx", filename, line_no, raw_src)
        return pk("BIT", fn=BIT_OPS[fn], rd=rd, rs=rs, bit_idx=bit_idx), None, False, extra_warnings

    if mnem == "push":
        blk = 1
        iffull = 0
        other = 0
        dst_lane = 0
        for m in mods:
            mt = _TO_CALL_RE.match(m)
            if mt:
                other = 1
                dst_lane = _check_range(_eval_expr(mt.group(2), consts, filename, line_no, raw_src), 0, NUM_LANES - 1, "dst_lane", filename, line_no, raw_src)
            elif m == "blk":
                blk = 1
            elif m == "noblock":
                blk = 0
            elif m == "iffull":
                iffull = 1
            elif m in ("to", "other"):
                other = 1
            else:
                raise err(f"Unknown PUSH modifier '.{m}'")
        if rest:
            rtoks = rest.split()
            if len(rtoks) == 2 and rtoks[0].lower() in ("to", "other"):
                other = 1
                dst_lane = _check_range(_eval_expr(rtoks[1], consts, filename, line_no, raw_src), 0, NUM_LANES - 1, "dst_lane", filename, line_no, raw_src)
            elif len(rtoks) == 1 and other == 1:
                dst_lane = _check_range(_eval_expr(rtoks[0], consts, filename, line_no, raw_src), 0, NUM_LANES - 1, "dst_lane", filename, line_no, raw_src)
            else:
                raise err("Syntax: push[.blk|.noblock][.iffull][.to <0..3>]")
        return pk("PUSH", blk=blk, iffull=iffull, other=other, dst_lane=dst_lane), None, False, extra_warnings

    if mnem == "pull":
        blk = 1
        ifempty = 0
        for m in mods:
            if m == "blk":
                blk = 1
            elif m == "noblock":
                blk = 0
            elif m == "ifempty":
                ifempty = 1
            else:
                raise err(f"Unknown PULL modifier '.{m}'")
        if rest:
            raise err("Syntax: pull[.blk|.noblock][.ifempty]")
        return pk("PULL", blk=blk, ifempty=ifempty), None, False, extra_warnings

    if mnem == "crc":
        if mods == ["rst"]:
            if rest:
                raise err("Syntax: crc.rst")
            return pk("LINK", fn=LINK_OPS["CRC_RST"], reg_sel=0, cnt=encode_cnt4(16), imm8=0), None, False, extra_warnings
        if mods == ["rst", "zero"]:
            if rest:
                raise err("Syntax: crc.rst.zero")
            return pk("LINK", fn=LINK_OPS["CRC_RST"], reg_sel=0, cnt=encode_cnt4(1), imm8=0), None, False, extra_warnings
        if mods == ["chk"]:
            if rest:
                raise err("Syntax: crc.chk")
            return pk("LINK", fn=LINK_OPS["CRC_CHK"], reg_sel=0, cnt=encode_cnt4(1), imm8=0), None, False, extra_warnings
        if mods == ["reg"]:
            args = _split_args(rest)
            if not 1 <= len(args) <= 2:
                raise err("Syntax: crc.reg <Rn> [, <cnt=16>]")
            rs = _parse_gpr(args[0], filename, line_no, raw_src)
            cnt = _parse_cnt(args[1] if len(args) == 2 else None, consts, filename, line_no, raw_src, default=16)
            return pk("LINK", fn=LINK_OPS["CRC_REG"], reg_sel=rs, cnt=encode_cnt4(cnt), imm8=0), None, False, extra_warnings
        if mods in (["osr"], ["isr"]):
            args = _split_args(rest)
            if len(args) > 1:
                raise err(f"Syntax: crc.{mods[0]} [<cnt=16>]")
            cnt = _parse_cnt(args[0] if args else None, consts, filename, line_no, raw_src, default=16)
            fn = "CRC_OSR" if mods[0] == "osr" else "CRC_ISR"
            return pk("LINK", fn=LINK_OPS[fn], reg_sel=0, cnt=encode_cnt4(cnt), imm8=0), None, False, extra_warnings
        raise err(f"Unknown LINK crc op {head!r}")

    if mnem == "stuff" and mods == ["rst"]:
        if rest:
            raise err("Syntax: stuff.rst")
        return pk("LINK", fn=LINK_OPS["STUFF_RST"], reg_sel=0, cnt=encode_cnt4(1), imm8=0), None, False, extra_warnings

    if mnem == "cdr" and mods == ["rst"]:
        if rest:
            raise err("Syntax: cdr.rst")
        return pk("LINK", fn=LINK_OPS["CDR_RST"], reg_sel=0, cnt=encode_cnt4(1), imm8=0), None, False, extra_warnings

    if mnem == "lc" and mods == ["lut"]:
        args = _split_args(rest)
        if len(args) != 2:
            raise err("Syntax: lc.lut <slot 0..4>, <imm8>")
        slot = _check_range(_eval_expr(args[0], consts, filename, line_no, raw_src), 0, 4, "lut slot", filename, line_no, raw_src)
        imm8 = _check_range(_eval_expr(args[1], consts, filename, line_no, raw_src), 0, 255, "imm8", filename, line_no, raw_src)
        return pk("LINK", fn=LINK_OPS["LC_LUT"], reg_sel=0, cnt=0 if slot == 0 else slot, imm8=imm8), None, False, extra_warnings

    raise err(f"Unknown instruction {head!r}")

def _run_static_checks(
    words: List[int],
    lane_pcs: Dict[int, int],
    lane_items: Dict[int, List[_PendingInstr]],
    diagnostics: List[Diagnostic],
) -> None:
    if len(words) > IMEM_DEPTH:
        diagnostics.append(Diagnostic("error", -1, 0, f"Program size {len(words)} exceeds {IMEM_DEPTH}-word IMEM"))

    for lane, items in lane_items.items():
        known_gprs: Dict[int, int] = {}
        unread_gprs: Dict[int, int] = {}
        tper_under_4_line: Optional[int] = None
        uses_at_line: Optional[int] = None
        # Collect call graph within this lane (global PC -> target PC)
        base_pc = lane_pcs[lane]
        call_edges: Dict[int, List[int]] = {}
        first_call_line: Dict[int, int] = {}

        for idx, item in enumerate(items):
            pc = base_pc + idx
            word = words[pc]
            top = unpack_instr(word)
            op = OPCODE_NAMES[top["opcode"]]

            # Check directive scratch GPR clobbering an unread live register
            if item.directive_scratch is not None:
                scr = item.directive_scratch
                if scr in unread_gprs:
                    diagnostics.append(
                        Diagnostic(
                            "warning", lane, item.line,
                            f"Directive clobbers unread R{scr} (written at line {unread_gprs[scr]}); pass reg=Rn to preserve it",
                        )
                    )
                    unread_gprs.pop(scr, None)

            # Clear unread status for GPRs read by this instruction
            if op == "MOV":
                f = _extract_fields(word, "MOV")
                if f["src"] < 8:
                    unread_gprs.pop(f["src"], None)
            elif op == "ALU":
                f = _extract_fields(word, "ALU")
                unread_gprs.pop(f["rs"], None)
                if not f["imm_en"]:
                    unread_gprs.pop(f["rt_imm8"] & 7, None)
            elif op == "BIT":
                f = _extract_fields(word, "BIT")
                unread_gprs.pop(f["rs"], None)
            elif op == "LINK":
                f = _extract_fields(word, "LINK")
                if f["fn"] == LINK_OPS["CRC_REG"]:
                    unread_gprs.pop(f["reg_sel"], None)
            elif op == "JMP":
                f = _extract_fields(word, "JMP")
                if f["cond"] == COND_CODES["X_DEC"]:
                    unread_gprs.pop(6, None)
                elif f["cond"] == COND_CODES["Y_DEC"]:
                    unread_gprs.pop(7, None)
            elif op == "LOOP":
                f = _extract_fields(word, "LOOP")
                if f["use_X"]:
                    unread_gprs.pop(6, None)

            # Non-link lane checks (Lanes 2-3)
            if lane >= NUM_LINK_LANES:
                if op == "LINK":
                    diagnostics.append(Diagnostic("warning", lane, item.line, f"LINK instruction on non-link lane {lane} executes as NOP"))
                elif op in ("OUT", "IN", "XCHG"):
                    f = _extract_fields(word, op)
                    if f["ser"]:
                        diagnostics.append(Diagnostic("warning", lane, item.line, f"{op}.ser on non-link lane {lane} is ignored (executes parallel)"))
                elif op == "MOV":
                    f = _extract_fields(word, "MOV")
                    if f["dst"] in _LINK_SFR_IDS or f["src"] in _LINK_SFR_IDS:
                        diagnostics.append(Diagnostic("warning", lane, item.line, f"Link SFR access on non-link lane {lane} (reads 0, ignores writes)"))

            # Track simple LDI constants for TPER < 4 check & unread GPR writes
            if op == "LDI":
                f = _extract_fields(word, "LDI")
                known_gprs[f["rd"]] = f["imm16"]
                if item.directive_scratch is None:
                    unread_gprs[f["rd"]] = item.line
            elif op == "MOV":
                f = _extract_fields(word, "MOV")
                if f["dst"] == SFRS["TPER"] and f["src"] in known_gprs and f["op"] == 0:
                    val = known_gprs[f["src"]]
                    if 1 <= val <= 3 and tper_under_4_line is None:
                        tper_under_4_line = item.line
                if f["dst"] < 8:
                    known_gprs.pop(f["dst"], None)
                    unread_gprs[f["dst"]] = item.line
            elif op in ("ALU", "BIT"):
                f = _extract_fields(word, op)
                if not (op == "ALU" and f["fn"] in (12, 13)) and not (op == "BIT" and f["fn"] == 3):
                    known_gprs.pop(f["rd"], None)
                    unread_gprs[f["rd"]] = item.line
            elif op in ("JMP", "CALL", "RET"):
                known_gprs.clear()
                unread_gprs.clear()

            if op in ("OUT", "IN", "SET", "XCHG"):
                f = _extract_fields(word, op)
                if f["at"] and uses_at_line is None:
                    uses_at_line = item.line

            if op == "CALL":
                tgt_pc = word & 0x3FF
                call_edges.setdefault(pc, []).append(tgt_pc)
                first_call_line.setdefault(pc, item.line)

        if tper_under_4_line is not None and uses_at_line is not None:
            diagnostics.append(
                Diagnostic(
                    "warning",
                    lane,
                    tper_under_4_line,
                    f"TPER set to 1..3 with .at used (line {uses_at_line}): exceeds 4-clock TDM limit and will set LATE=1",
                )
            )

        # Static CALL depth check (hardware return stack = 4 deep)
        # Approximate subroutine bodies from each CALL target up to the first RET
        end_pc = base_pc + len(items)
        sub_calls: Dict[int, List[int]] = {}
        targets = {t for ts in call_edges.values() for t in ts}
        for t in targets:
            callees: List[int] = []
            for p in range(t, end_pc):
                top = unpack_instr(words[p])
                op = OPCODE_NAMES[top["opcode"]]
                if op == "CALL":
                    callees.append(words[p] & 0x3FF)
                elif op == "RET":
                    break
            sub_calls[t] = callees

        warned_depth = False

        def dfs(node: int, depth: int, path: set[int]) -> None:
            nonlocal warned_depth
            if warned_depth:
                return
            if depth > 4:
                warned_depth = True
                diagnostics.append(
                    Diagnostic(
                        "warning", lane, first_call_line.get(node, 0),
                        "Static CALL depth exceeds 4-entry hardware return stack",
                    )
                )
                return
            for nxt in sub_calls.get(node, []):
                if nxt in path:
                    warned_depth = True
                    diagnostics.append(
                        Diagnostic(
                            "warning", lane, first_call_line.get(node, 0),
                            "Recursive CALL cycle exceeds 4-entry hardware return stack",
                        )
                    )
                    return
                dfs(nxt, depth + 1, path | {nxt})

        for src_pc, ts in call_edges.items():
            for t in ts:
                dfs(t, 1, {src_pc, t})

def assemble_chio(source: str, filename: str = "<chio>") -> CompiledProgram:
    """Assemble `.chio` source text into a `CompiledProgram`."""
    consts: Dict[str, int] = {}
    pins: Dict[str, PinDef] = {}
    lane_pincfg: Dict[int, LanePinCfg] = {}
    lanes: Dict[int, List[_PendingInstr]] = {}
    labels: Dict[int, Dict[str, int]] = {}
    seen_lanes: set[int] = set()
    lane_order: List[int] = []
    cur_lane: Optional[int] = None
    parse_diagnostics: List[Diagnostic] = []
    used_named_side: set[int] = set()
    has_unside_instr: set[int] = set()

    # Repeat block state
    repeat_hdr: Optional[Tuple[int, int, str, bool, int]] = None  # (lane, line, src, use_x, count)
    repeat_start_idx: Optional[int] = None
    repeat_pending_open = False

    def ensure_lane() -> int:
        nonlocal cur_lane
        if cur_lane is None:
            cur_lane = 0
            seen_lanes.add(0)
            lanes.setdefault(0, [])
            labels.setdefault(0, {})
            lane_order.append(0)
        return cur_lane

    def emit(
        lane: int,
        line_no: int,
        src: str,
        word: int,
        branch_target: Optional[str] = None,
        is_call: bool = False,
        directive_scratch: Optional[int] = None,
    ) -> None:
        lanes[lane].append(
            _PendingInstr(
                lane=lane, line=line_no, src=src, word=word,
                branch_target=branch_target, is_call=is_call,
                directive_scratch=directive_scratch,
            )
        )

    state = {
        "lane": cur_lane,
        "lanes": lanes,
        "labels": labels,
        "pins": pins,
        "lane_pincfg": lane_pincfg,
        "seen_lanes": seen_lanes,
        "lane_order": lane_order,
        "in_repeat": False,
        "ensure_lane": ensure_lane,
        "emit": emit,
    }

    for line_no, raw_line in enumerate(source.splitlines(), start=1):
        code = _strip_comment(raw_line).strip()
        if not code:
            continue

        # Handle `{` on the line right after `repeat N`
        if repeat_pending_open:
            if code.startswith("{"):
                repeat_pending_open = False
                code = code[1:].strip()
                if not code:
                    continue
            else:
                raise ChioError("Expected '{' after repeat header", filename, line_no, raw_line)

        # Handle closing `}` of repeat block
        if code == "}" or code.startswith("}"):
            if repeat_hdr is None or repeat_start_idx is None:
                raise ChioError("Unexpected '}' outside repeat block", filename, line_no, raw_line)
            r_lane, r_line, r_src, use_x, count = repeat_hdr
            n_ins = len(lanes[r_lane]) - repeat_start_idx
            if not 1 <= n_ins <= 16:
                raise ChioError(f"Repeat body must contain 1..16 instructions, got {n_ins}", filename, r_line, r_src)
            loop_word = _pack(
                "LOOP", 0, 0, filename, r_line, r_src,
                use_X=int(use_x),
                count=0 if use_x else encode_cnt4(count),
                len=encode_cnt4(n_ins),
            )
            lanes[r_lane][repeat_start_idx - 1].word = loop_word
            repeat_hdr = None
            repeat_start_idx = None
            state["in_repeat"] = False
            code = code[1:].strip()
            if not code:
                continue

        # Extract any leading `label:` prefixes
        while True:
            lm = _LABEL_RE.match(code)
            if not lm:
                break
            lbl, rest = lm.group(1), lm.group(2).strip()
            lane = ensure_lane()
            cur_lane = lane
            state["lane"] = lane
            if lbl in labels[lane]:
                raise ChioError(f"Duplicate label {lbl!r} in lane {lane}", filename, line_no, raw_line)
            labels[lane][lbl] = len(lanes[lane])
            code = rest
            if not code:
                break
        if not code:
            continue

        # Directives
        if code.startswith("."):
            state["lane"] = cur_lane
            _parse_directive(code, line_no, raw_line, filename, consts, state)
            cur_lane = state["lane"]
            continue

        # Repeat block opener
        if re.match(r"^repeat\b", code, re.IGNORECASE):
            if repeat_hdr is not None:
                raise ChioError("Nested repeat blocks are not supported", filename, line_no, raw_line)
            lane = ensure_lane()
            cur_lane = lane
            rm = re.match(r"^repeat\s+([^{\s]+(?:\s+[^{\s]+)*?)\s*(\{)?\s*$", code, re.IGNORECASE)
            if not rm:
                raise ChioError("Syntax: repeat <1..16|X> { ... }", filename, line_no, raw_line)
            cnt_tok = rm.group(1).strip()
            has_brace = rm.group(2) == "{"
            if cnt_tok.upper() == "X":
                use_x, count = True, 1
            else:
                use_x = False
                count = _check_range(_eval_expr(cnt_tok, consts, filename, line_no, raw_line), 1, 16, "repeat count", filename, line_no, raw_line)
            # Emit placeholder LOOP word, patched on matching `}`
            emit(lane, line_no, raw_line.strip(), 0)
            repeat_hdr = (lane, line_no, raw_line.strip(), use_x, count)
            repeat_start_idx = len(lanes[lane])
            repeat_pending_open = not has_brace
            state["in_repeat"] = True
            continue

        # Trailing inline `}` on same line as final instruction in repeat
        close_after = False
        if code.endswith("}") and repeat_hdr is not None and code.count("}") > code.count("{"):
            close_after = True
            code = code[:-1].strip()

        lane = ensure_lane()
        cur_lane = lane
        if code:
            side_info = {"any": False, "named": False}
            pcfg = lane_pincfg.get(lane)
            word, branch_target, is_call, warns = _parse_instruction(
                code, consts, pins, pcfg, filename, line_no, raw_line, side_info=side_info
            )
            if pcfg is not None and pcfg.has_side and pcfg.side_cnt > 0:
                if side_info["named"]:
                    used_named_side.add(lane)
                elif not side_info["any"]:
                    has_unside_instr.add(lane)
            for msg in warns:
                parse_diagnostics.append(Diagnostic("warning", lane, line_no, msg))
            emit(lane, line_no, raw_line.strip(), word, branch_target=branch_target, is_call=is_call)

        if close_after:
            r_lane, r_line, r_src, use_x, count = repeat_hdr  # type: ignore[misc]
            n_ins = len(lanes[r_lane]) - repeat_start_idx     # type: ignore[operator]
            if not 1 <= n_ins <= 16:
                raise ChioError(f"Repeat body must contain 1..16 instructions, got {n_ins}", filename, r_line, r_src)
            loop_word = _pack(
                "LOOP", 0, 0, filename, r_line, r_src,
                use_X=int(use_x),
                count=0 if use_x else encode_cnt4(count),
                len=encode_cnt4(n_ins),
            )
            lanes[r_lane][repeat_start_idx - 1].word = loop_word  # type: ignore[index]
            repeat_hdr = None
            repeat_start_idx = None
            state["in_repeat"] = False

    if repeat_hdr is not None:
        _, r_line, r_src, _, _ = repeat_hdr
        raise ChioError("Unclosed repeat block (missing '}')", filename, r_line, r_src)

    # Second pass: lay out lanes sequentially in IMEM and relocate JMP/CALL targets
    words: List[int] = []
    lane_pcs: Dict[int, int] = {}
    relocated_labels: Dict[int, Dict[str, int]] = {}
    listing: List[Tuple[int, int, int, str]] = []
    pc_lines: Dict[int, int] = {}

    for lane in lane_order:
        base_pc = len(words)
        lane_pcs[lane] = base_pc
        relocated_labels[lane] = {k: v + base_pc for k, v in labels[lane].items()}
        for item in lanes[lane]:
            word = item.word
            if item.branch_target is not None:
                if item.branch_target not in labels[lane]:
                    raise ChioError(
                        f"Unknown label {item.branch_target!r} in lane {lane}",
                        filename, item.line, item.src,
                    )
                addr = labels[lane][item.branch_target] + base_pc
                if addr >= IMEM_DEPTH:
                    raise ChioError(f"Relocated target address {addr} exceeds IMEM depth {IMEM_DEPTH}", filename, item.line, item.src)
                word = (word & ~0x3FF) | (addr & 0x3FF)
            pc = len(words)
            words.append(word)
            listing.append((pc, word, lane, item.src))
            pc_lines[pc] = item.line

    diagnostics: List[Diagnostic] = list(parse_diagnostics)
    for lane, pcfg in lane_pincfg.items():
        if pcfg.has_side and pcfg.side_cnt > 0 and pcfg.side_opt == 0 and lane in used_named_side and lane in has_unside_instr:
            diagnostics.append(
                Diagnostic(
                    "warning",
                    lane,
                    0,
                    "Lane uses side(...) on some instructions without side_opt in .pincfg; other instructions will drive 0 on sideset pins",
                )
            )
    _run_static_checks(words, lane_pcs, lanes, diagnostics)
    return CompiledProgram(
        words=words,
        lane_pcs=lane_pcs,
        labels=relocated_labels,
        listing=listing,
        diagnostics=diagnostics,
        pc_lines=pc_lines,
    )

def assemble_file(path: str | Path) -> CompiledProgram:
    p = Path(path)
    return assemble_chio(p.read_text(encoding="utf-8"), filename=str(p))

def _disasm_one(word: int, pc_labels: Dict[int, str]) -> str:
    top = unpack_instr(word)
    op = OPCODE_NAMES.get(top["opcode"])
    if op is None:
        raise ValueError(f"Unknown opcode {top['opcode']:#x}")
    delay = top["delay"]
    ss = top["sideset"]
    f = _extract_fields(word, op)

    if op == "SYS":
        sub = _SYS_NAMES.get(f["sub"], f"nop")
        if sub in ("nop", "halt", "irq", "trig", "brk", "sync"):
            txt = f"{sub} {f['arg']}" if f["arg"] else sub
        else:
            txt = f"{sub} {f['arg']}"
    elif op == "JMP":
        cond = _COND_NAMES[f["cond"]]
        lbl = pc_labels[f["addr"]]
        if cond == "always":
            txt = f"jmp {lbl}"
        elif cond in ("pin", "npin"):
            txt = f"jmp.{cond}({f['pin_sel']}) {lbl}"
        else:
            txt = f"jmp.{cond} {lbl}"
    elif op == "CALL":
        txt = f"call {pc_labels[f['addr']]}"
    elif op == "RET":
        txt = "ret"
    elif op == "WAIT":
        mods = ""
        if f["tmo_en"]:
            mods += ".tmo"
        if f["sync_tcmp"]:
            mods += ".sync"
        mode = f["mode"]
        if mode == WAIT_MODES["PIN1"]:
            txt = f"wait{mods} {_PIN1_POL_NAMES[f['pol']]} pin({f['srcA']})"
        elif mode == WAIT_MODES["PIN2"]:
            txt = f"wait{mods} pin2 {_PIN2_POL_NAMES[f['pol']]}"
        elif mode == WAIT_MODES["SYNC8"]:
            pat = f["srcA"] | (f["srcB"] << 4)
            txt = f"wait{mods} sync8 0x{pat:02X}"
        else:
            kind = f["srcA"] & 0x3
            if kind == 0:
                txt = f"wait{mods} time"
            elif kind == 1:
                keep = "" if (f["pol"] & 1) else " keep"
                txt = f"wait{mods} evt {f['srcB']}{keep}"
            elif kind == 2:
                txt = f"wait{mods} ser"
            else:
                txt = f"wait{mods} fifo {'rx' if (f['pol'] & 1) else 'tx'}"
    elif op == "OUT":
        mods = ""
        if f["at"]:
            mods += ".at"
        if f["ser"]:
            mods += ".ser"
        if f["op"] == OUT_OPS["AUTOPULL"]:
            mods += ".autopull"
        elif f["op"] == OUT_OPS["INVERT"]:
            mods += ".inv"
        dst = _OUT_DST_NAMES[f["dst"]]
        cnt = _decode_cnt4(f["cnt"])
        txt = f"out{mods} {dst}, {cnt}" if cnt != 1 else f"out{mods} {dst}"
    elif op == "IN":
        mods = ""
        if f["at"]:
            mods += ".at"
        if f["ser"]:
            mods += ".ser"
        if f["op"] == IN_OPS["AUTOPUSH"]:
            mods += ".autopush"
        elif f["op"] == IN_OPS["INVERT"]:
            mods += ".inv"
        src_n = _IN_SRC_NAMES[f["src"]]
        cnt = _decode_cnt4(f["cnt"])
        txt = f"in{mods} {src_n}, {cnt}" if cnt != 1 else f"in{mods} {src_n}"
    elif op == "SET":
        at_m = ".at" if f["at"] else ""
        tgt = "pindirs" if f["dir"] else "pins"
        hi_m = ".hi" if f["hi"] else ""
        txt = f"set{at_m} {tgt}{hi_m}, 0x{f['imm8']:02X}"
    elif op == "XCHG":
        mods = (".at" if f["at"] else "") + (".ser" if f["ser"] else "")
        cnt = _decode_cnt4(f["cnt"])
        txt = f"xchg{mods} {cnt}" if cnt != 1 else f"xchg{mods}"
    elif op == "MOV":
        m_op = _MOV_OP_NAMES[f["op"]]
        op_m = "" if m_op == "none" else f".{m_op}"
        txt = f"mov{op_m} {_SFR_NAMES[f['dst']]}, {_SFR_NAMES[f['src']]}"
    elif op == "LDI":
        txt = f"ldi R{f['rd']}, 0x{f['imm16']:04X}"
    elif op == "ALU":
        fn = _ALU_OP_NAMES[f["fn"]]
        rhs = f"0x{f['rt_imm8']:02X}" if f["imm_en"] else f"R{f['rt_imm8'] & 7}"
        if fn in ("cmp", "tst") and f["rd"] == 0:
            txt = f"{fn} R{f['rs']}, {rhs}"
        elif fn in ("par", "brev8") and f["imm_en"] and f["rt_imm8"] == 0:
            txt = f"{fn} R{f['rd']}, R{f['rs']}"
        else:
            txt = f"{fn} R{f['rd']}, R{f['rs']}, {rhs}"
    elif op == "BIT":
        fn = _BIT_OP_NAMES[f["fn"]]
        if fn == "btst" and f["rd"] == 0:
            txt = f"btst R{f['rs']}, {f['bit_idx']}"
        else:
            txt = f"{fn} R{f['rd']}, R{f['rs']}, {f['bit_idx']}"
    elif op == "PUSH":
        mods = ".noblock" if not f["blk"] else ""
        if f["iffull"]:
            mods += ".iffull"
        if f["other"]:
            mods += f".to({f['dst_lane']})"
        txt = f"push{mods}"
    elif op == "PULL":
        mods = ".noblock" if not f["blk"] else ""
        if f["ifempty"]:
            mods += ".ifempty"
        txt = f"pull{mods}"
    elif op == "LINK":
        fn = _LINK_OP_NAMES[f["fn"]]
        cnt = _decode_cnt4(f["cnt"])
        if fn == "crc_rst":
            txt = "crc.rst.zero" if (f["cnt"] & 1) else "crc.rst"
        elif fn == "crc_chk":
            txt = "crc.chk"
        elif fn == "crc_reg":
            txt = f"crc.reg R{f['reg_sel']}, {cnt}" if cnt != 16 else f"crc.reg R{f['reg_sel']}"
        elif fn == "crc_osr":
            txt = f"crc.osr {cnt}" if cnt != 16 else "crc.osr"
        elif fn == "crc_isr":
            txt = f"crc.isr {cnt}" if cnt != 16 else "crc.isr"
        elif fn == "stuff_rst":
            txt = "stuff.rst"
        elif fn == "cdr_rst":
            txt = "cdr.rst"
        else:
            slot = f["cnt"] & 0x7
            txt = f"lc.lut {slot}, 0x{f['imm8']:02X}"
    else:
        raise ValueError(f"Unsupported opcode {op!r}")

    if delay:
        txt += f" [{delay}]"
    if ss:
        txt += f" side {ss}"
    return txt

def disassemble_chio(words: Sequence[int], lane_pcs: Optional[Dict[int, int]] = None) -> str:
    """Disassemble 32-bit ChronIO words back into valid `.chio` source text."""
    pc_to_lane: Dict[int, int] = {}
    if lane_pcs:
        for lane, pc in lane_pcs.items():
            pc_to_lane[pc] = lane

    # Collect branch/call target PCs for labels
    targets: set[int] = set()
    for w in words:
        op = OPCODE_NAMES.get(unpack_instr(w)["opcode"])
        if op in ("JMP", "CALL"):
            targets.add(w & 0x3FF)
    pc_labels = {pc: f"L_{pc}" for pc in sorted(targets)}

    lines: List[str] = []
    i = 0
    n = len(words)
    loop_end: Optional[int] = None
    indent = ""

    while i < n:
        if loop_end is not None and i == loop_end:
            lines.append("}")
            loop_end = None
            indent = ""
        if i in pc_to_lane:
            if lines:
                lines.append("")
            lines.append(f".lane {pc_to_lane[i]}")
        if i in pc_labels:
            lines.append(f"{indent}{pc_labels[i]}:")

        w = words[i]
        op = OPCODE_NAMES.get(unpack_instr(w)["opcode"])
        if op == "LOOP":
            f = _extract_fields(w, "LOOP")
            cnt_s = "X" if f["use_X"] else str(_decode_cnt4(f["count"]))
            length = _decode_cnt4(f["len"])
            lines.append(f"repeat {cnt_s} {{")
            loop_end = i + 1 + length
            indent = "    "
            i += 1
            continue

        lines.append(f"{indent}{_disasm_one(w, pc_labels)}")
        i += 1

    if loop_end is not None:
        lines.append("}")
    return "\n".join(lines) + "\n"

def format_listing(prog: CompiledProgram) -> str:
    """Format an annotated PC / hex word / lane / source listing."""
    out = ["PC    WORD      L  SOURCE", "----  --------  -  ------"]
    for pc, word, lane, src in prog.listing:
        out.append(f"{pc:04d}  {word:08X}  {lane}  {src}")
    return "\n".join(out) + "\n"

def format_c_header(prog: CompiledProgram, prefix: str = "CHIO") -> str:
    """Emit a C header containing instruction words and per-lane start PCs."""
    guard = f"{prefix.upper()}_H"
    lines = [
        f"#ifndef {guard}",
        f"#define {guard}",
        "#include <stdint.h>",
        "",
        f"#define {prefix.upper()}_LEN {len(prog.words)}",
    ]
    for lane, pc in sorted(prog.lane_pcs.items()):
        lines.append(f"#define {prefix.upper()}_LANE{lane}_PC {pc}")
    for lane in sorted(prog.labels):
        for lbl, pc in sorted(prog.labels[lane].items(), key=lambda kv: (kv[1], kv[0])):
            safe_lbl = re.sub(r"[^A-Za-z0-9_]", "_", lbl).upper()
            lines.append(f"#define {prefix.upper()}_L{lane}_{safe_lbl} {pc}")
    lines.append("")
    lines.append(f"static const uint32_t {prefix.lower()}_words[{len(prog.words)}] = {{")
    for i in range(0, len(prog.words), 4):
        chunk = ", ".join(f"0x{w:08X}u" for w in prog.words[i : i + 4])
        lines.append(f"    {chunk},")
    lines.append("};")
    lines.append("")
    lines.append(f"#endif /* {guard} */")
    return "\n".join(lines) + "\n"

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="chio", description="ChronIO .chio assembler / disassembler / checker")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_asm = sub.add_parser("assemble", help="Assemble a .chio file")
    p_asm.add_argument("input", type=Path)
    p_asm.add_argument("-o", "--out", type=Path, help="Output hex file")
    p_asm.add_argument("--header", type=Path, help="Output C header file")
    p_asm.add_argument("--list", action="store_true", help="Print annotated listing")

    p_dis = sub.add_parser("disasm", help="Disassemble a hex file to .chio")
    p_dis.add_argument("input", type=Path)

    p_chk = sub.add_parser("check", help="Assemble and run static checks only")
    p_chk.add_argument("input", type=Path)

    p_tim = sub.add_parser("timing", help="Static .at deadline / WCET timing analysis")
    p_tim.add_argument("paths", nargs="+", type=Path)
    p_tim.add_argument("--clk-mhz", type=float, default=60.0)
    p_tim.add_argument("--tper", type=int, default=None)
    p_tim.add_argument("--verbose", action="store_true")
    p_tim.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "timing":
            try:
                from sw.chio_timing import run_cli as _timing_cli
            except ImportError:
                from chio_timing import run_cli as _timing_cli
            tim_argv = [str(p) for p in args.paths] + ["--clk-mhz", str(args.clk_mhz)]
            if args.tper is not None:
                tim_argv += ["--tper", str(args.tper)]
            if args.verbose:
                tim_argv.append("--verbose")
            if args.json:
                tim_argv.append("--json")
            return _timing_cli(tim_argv)

        if args.cmd == "disasm":
            words = [
                int(line.strip(), 16)
                for line in args.input.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            sys.stdout.write(disassemble_chio(words))
            return 0

        prog = assemble_file(args.input)
        for d in prog.diagnostics:
            print(str(d), file=sys.stderr)
        has_err = any(d.level == "error" for d in prog.diagnostics)

        if args.cmd == "check":
            print(f"OK: {len(prog.words)} words, lanes={prog.lane_pcs}, warnings={sum(d.level == 'warning' for d in prog.diagnostics)}")
            return 1 if has_err else 0

        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text("\n".join(f"{w:08X}" for w in prog.words) + "\n", encoding="ascii")
        if args.header:
            args.header.parent.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^A-Za-z0-9_]", "_", args.header.stem).upper()
            args.header.write_text(format_c_header(prog, prefix=stem), encoding="ascii")
        if args.list:
            sys.stdout.write(format_listing(prog))
        elif not args.out and not args.header:
            sys.stdout.write("\n".join(f"{w:08X}" for w in prog.words) + "\n")
        return 1 if has_err else 0
    except ChioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
