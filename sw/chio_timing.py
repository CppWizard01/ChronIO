"""Static .at deadline and WCET analyzer for ChronIO .chio firmware."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:
    from sw.chio import CompiledProgram, assemble_chio, assemble_file
    from sw.chronio_isa import (
        ALU_OPS,
        COND_CODES,
        IN_OPS,
        MOV_OPS,
        OPCODE_FIELDS,
        OPCODE_NAMES,
        OUT_DSTS,
        OUT_OPS,
        SFRS,
        SYS_OPS,
        WAIT_MODES,
        unpack_instr,
    )
except ImportError:  # allow running directly from sw/
    from chio import CompiledProgram, assemble_chio, assemble_file
    from chronio_isa import (
        ALU_OPS,
        COND_CODES,
        IN_OPS,
        MOV_OPS,
        OPCODE_FIELDS,
        OPCODE_NAMES,
        OUT_DSTS,
        OUT_OPS,
        SFRS,
        SYS_OPS,
        WAIT_MODES,
        unpack_instr,
    )

# Reverse ISA lookups
_SYS_NAMES = {v: k for k, v in SYS_OPS.items()}
_COND_NAMES = {v: k for k, v in COND_CODES.items()}
_WAIT_NAMES = {v: k for k, v in WAIT_MODES.items()}
_MOV_NAMES = {v: k for k, v in MOV_OPS.items()}
_ALU_NAMES = {v: k for k, v in ALU_OPS.items()}
_OUT_DST_NAMES = {v: k for k, v in OUT_DSTS.items()}
_OUT_OP_NAMES = {v: k for k, v in OUT_OPS.items()}
_IN_OP_NAMES = {v: k for k, v in IN_OPS.items()}
_SFR_NAMES = {v: k for k, v in SFRS.items()}

BARREL_PERIOD = 4
MAX_CALL_DEPTH = 4
TPER_HALF_RANGE_LIMIT = 32768
MAX_SEARCH_STATES = 6000
MAX_PATH_STEPS = 256

# Timed node kinds
NODE_SYNC = "SYNC"
NODE_WAIT_SYNC = "WAIT_SYNC"
NODE_AT_NB = "AT_NB"
NODE_AT_BLK = "AT_BLK"

# Affine offset: const_val + tper_num * TPER // tper_den
# Represented as (const_clks, tper_factor_float) for simple exact arithmetic.
# Common cases: (0, 0.0), (0, 0.5) for TPER//2, (k, 0.0) for constants.
AffineOffset = Tuple[int, float]

def _decode_cnt4(v: int) -> int:
    return 16 if v == 0 else v

def _get_bits(val: int, lsb: int, width: int) -> int:
    return (val >> lsb) & ((1 << width) - 1)

def _decode_word(word: int) -> Tuple[str, int, int, Dict[str, int]]:
    top = unpack_instr(word)
    op = OPCODE_NAMES.get(top["opcode"], "UNUSED")
    fields: Dict[str, int] = {}
    if op != "UNUSED":
        for name, _msb, lsb, width in OPCODE_FIELDS[op]:
            fields[name] = _get_bits(top["operand"], lsb, width)
    return op, top["delay"], top["sideset"], fields

def _instr_cost(delay: int) -> int:
    return BARREL_PERIOD * (1 + delay)

@dataclass(frozen=True)
class _DecInstr:
    pc: int
    line: int
    src: str
    op: str
    delay: int
    fields: Dict[str, int]

    @property
    def cost(self) -> int:
        return _instr_cost(self.delay)

@dataclass(frozen=True)
class _AffineExpr:
    """Tracks either an unknown value or `const + tper_coeff * TPER` (with exact integer coeff check)."""
    const: int = 0
    tper_num: int = 0
    tper_den: int = 1
    is_tcmp_base: bool = False  # True if value represents `TCMP + const + tper_num/tper_den * TPER`

    def eval_tper(self, tper: int) -> int:
        return self.const + (self.tper_num * tper) // self.tper_den

@dataclass
class TimedEdge:
    src_id: str
    dst_id: str
    src_kind: str
    dst_kind: str
    src_pc: int
    dst_pc: int
    src_line: int
    dst_line: int
    src_src: str
    dst_src: str
    cost_clks: int                     # worst-case EX(src)->EX(dst) excluding src wakeup jitter
    sync_arg: Optional[int] = None     # for NODE_SYNC: arg if arg > 0 else None (meaning TPER)
    tcmp_off_const: int = 0            # additive constant offset to TCMP on this edge
    tcmp_off_num: int = 0              # additive tper_num/tper_den * TPER offset
    tcmp_off_den: int = 1
    critical_path_pcs: List[int] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)
    has_open_wait: bool = False
    has_wait_time_hazard: bool = False
    unbounded_loop: bool = False
    tcmp_dynamic_reset: bool = False
    src_tper: Optional[int] = None

    def deadline_for_tper(self, tper: int) -> int:
        base = self.sync_arg if (self.src_kind == NODE_SYNC and self.sync_arg) else tper
        return base + self.tcmp_off_const + (self.tcmp_off_num * tper) // self.tcmp_off_den

@dataclass
class LaneTimingReport:
    lane: int
    status: str                        # "NO_AT" | "PASS" | "ASSUMED" | "FAIL"
    tper_values: List[int] = field(default_factory=list)
    tper_used: Optional[int] = None
    tper_override: bool = False
    tper_min: Optional[int] = None
    max_tick_hz: Optional[float] = None
    worst_slack: Optional[int] = None
    worst_edge: Optional[TimedEdge] = None
    max_seg_clks: int = 0
    max_seg_edge: Optional[TimedEdge] = None
    failing_edges: List[Tuple[TimedEdge, int]] = field(default_factory=list)  # (edge, slack)
    sync_violations: List[Tuple[TimedEdge, int]] = field(default_factory=list)
    positive_drift_cycle: bool = False
    wait_time_hazards: List[TimedEdge] = field(default_factory=list)
    tper_range_error: bool = False
    assumptions: List[str] = field(default_factory=list)
    has_open_wait: bool = False
    notes: List[str] = field(default_factory=list)
    edges: List[TimedEdge] = field(default_factory=list)
    node_slacks: Dict[str, int] = field(default_factory=dict)
    num_timed_nodes: int = 0
    serdiv_values: List[int] = field(default_factory=list)

@dataclass
class FileTimingReport:
    path: str
    clk_hz: float
    lanes: List[LaneTimingReport]
    diagnostics: List[str] = field(default_factory=list)

    @property
    def overall_status(self) -> str:
        statuses = [l.status for l in self.lanes]
        if "FAIL" in statuses:
            return "FAIL"
        if "ASSUMED" in statuses:
            return "ASSUMED"
        if "PASS" in statuses:
            return "PASS"
        return "NO_AT"

def _lane_pc_bounds(prog: CompiledProgram) -> Dict[int, Tuple[int, int]]:
    ordered = sorted(prog.lane_pcs.items(), key=lambda kv: kv[1])
    bounds: Dict[int, Tuple[int, int]] = {}
    for i, (lane, start) in enumerate(ordered):
        end = ordered[i + 1][1] if i + 1 < len(ordered) else len(prog.words)
        bounds[lane] = (start, end)
    return bounds

def _build_lane_instrs(prog: CompiledProgram, start: int, end: int) -> Dict[int, _DecInstr]:
    listing_src = {pc: src for pc, _w, _l, src in prog.listing}
    out: Dict[int, _DecInstr] = {}
    for pc in range(start, end):
        op, delay, _ss, fields = _decode_word(prog.words[pc])
        out[pc] = _DecInstr(
            pc=pc,
            line=prog.pc_lines.get(pc, 0),
            src=listing_src.get(pc, ""),
            op=op,
            delay=delay,
            fields=fields,
        )
    return out

def _timed_node_kind(ins: _DecInstr) -> Optional[str]:
    op = ins.op
    f = ins.fields
    if op == "SYS" and _SYS_NAMES.get(f["sub"]) == "SYNC":
        return NODE_SYNC
    if op == "WAIT" and f.get("sync_tcmp"):
        return NODE_WAIT_SYNC
    if op == "SET" and f.get("at"):
        return NODE_AT_NB
    if op == "OUT" and f.get("at"):
        return NODE_AT_NB
    if op in ("IN", "XCHG") and f.get("at"):
        return NODE_AT_NB if f.get("ser") else NODE_AT_BLK
    return None

def _is_wait_time(ins: _DecInstr) -> bool:
    return (
        ins.op == "WAIT"
        and _WAIT_NAMES.get(ins.fields["mode"]) == "INTERNAL"
        and (ins.fields["srcA"] & 3) == 0
        and not ins.fields.get("sync_tcmp")
    )

def _is_open_wait(ins: _DecInstr) -> Optional[str]:
    if ins.op != "WAIT":
        return None
    mode = _WAIT_NAMES.get(ins.fields["mode"], "UNUSED")
    if mode == "UNUSED":
        return None
    if mode == "INTERNAL" and (ins.fields["srcA"] & 3) == 0:
        return None  # wait time handled separately
    if ins.fields.get("tmo_en"):
        return None  # bounded by TMO
    if mode == "INTERNAL":
        sub = ins.fields["srcA"] & 3
        name = {1: "wait evt", 2: "wait ser", 3: "wait txe/rxf"}.get(sub, "wait internal")
        return name
    return f"wait {mode.lower()}"

def _is_blocking_fifo(ins: _DecInstr) -> Optional[str]:
    if ins.op == "PULL" and ins.fields.get("blk"):
        return "TX FIFO non-empty (pull)"
    if ins.op == "PUSH" and ins.fields.get("blk"):
        target = f"lane {ins.fields['dst_lane']} TX FIFO" if ins.fields.get("other") else "RX FIFO"
        return f"{target} not full (push)"
    if ins.op == "OUT" and _OUT_OP_NAMES.get(ins.fields.get("op", 0)) == "AUTOPULL":
        return "TX FIFO non-empty (out.autopull)"
    if ins.op == "IN" and _IN_OP_NAMES.get(ins.fields.get("op", 0)) == "AUTOPUSH":
        return "RX FIFO not full (in.autopush)"
    return None

def _is_ser_op(ins: _DecInstr) -> bool:
    return ins.op in ("OUT", "IN", "XCHG") and bool(ins.fields.get("ser"))

def _eval_alu_const(fn_name: str, a: Optional[_AffineExpr], b: Optional[_AffineExpr]) -> Optional[_AffineExpr]:
    if a is None or b is None:
        return None
    if a.is_tcmp_base and b.is_tcmp_base:
        return None
    if fn_name == "ADD":
        if a.tper_den == b.tper_den:
            return _AffineExpr(a.const + b.const, a.tper_num + b.tper_num, a.tper_den, a.is_tcmp_base or b.is_tcmp_base)
        if b.tper_num == 0:
            return _AffineExpr(a.const + b.const, a.tper_num, a.tper_den, a.is_tcmp_base or b.is_tcmp_base)
        if a.tper_num == 0:
            return _AffineExpr(a.const + b.const, b.tper_num, b.tper_den, a.is_tcmp_base or b.is_tcmp_base)
        return None
    if fn_name == "SUB":
        if b.is_tcmp_base:
            return None
        if a.tper_den == b.tper_den:
            return _AffineExpr(a.const - b.const, a.tper_num - b.tper_num, a.tper_den, a.is_tcmp_base)
        if b.tper_num == 0:
            return _AffineExpr(a.const - b.const, a.tper_num, a.tper_den, a.is_tcmp_base)
        return None
    if a.is_tcmp_base or b.is_tcmp_base:
        return None
    if a.tper_num != 0 or b.tper_num != 0:
        # Handle constant shifts on pure TPER (e.g. shr R1, TPER, 1 -> TPER/2)
        if fn_name == "SHR" and b.tper_num == 0 and a.const == 0 and a.tper_num == 1:
            return _AffineExpr(0, 1, a.tper_den * (1 << b.const), False)
        return None
    av, bv = a.const & 0xFFFF, b.const & 0xFFFF
    sh = bv & 0xF
    if fn_name == "AND":
        return _AffineExpr((av & bv) & 0xFFFF)
    if fn_name == "OR":
        return _AffineExpr((av | bv) & 0xFFFF)
    if fn_name == "XOR":
        return _AffineExpr((av ^ bv) & 0xFFFF)
    if fn_name == "SHL":
        return _AffineExpr((av << sh) & 0xFFFF)
    if fn_name == "SHR":
        return _AffineExpr((av >> sh) & 0xFFFF)
    return None

def _propagate_constants(
    instrs: Dict[int, _DecInstr],
    start_pc: int,
    tper_override: Optional[int],
) -> Tuple[
    List[int],
    List[int],
    Optional[int],
    Dict[int, Dict[int, _AffineExpr]],
    Dict[int, Optional[_AffineExpr]],
    Dict[int, Optional[int]],
]:
    """Forward flow-insensitive/simple dataflow pass to gather TPER, TMO, SERDIV, and per-PC const regs.

    Returns:
      tper_values, serdiv_values, tmo_val, reg_consts_at_pc, tcmp_offset_at_pc, tper_at_pc
    """
    tper_vals: List[int] = []
    serdiv_vals: List[int] = []
    tmo_vals: List[int] = []
    tcmp_expr_at: Dict[int, Optional[_AffineExpr]] = {}

    # Simple multi-pass worklist propagating definite constants along straight-line & branch entry
    in_regs: Dict[int, Dict[int, Optional[_AffineExpr]]] = {start_pc: {}}
    in_tper: Dict[int, Optional[int]] = {start_pc: tper_override}
    work = [start_pc]
    visits: Dict[int, int] = {}

    def _merge_map(
        dst: Dict[int, Optional[_AffineExpr]],
        src: Dict[int, Optional[_AffineExpr]],
    ) -> bool:
        changed = False
        for k, v in src.items():
            if k not in dst:
                dst[k] = v
                changed = True
            elif dst[k] != v:
                if dst[k] is not None:
                    dst[k] = None
                    changed = True
        return changed

    while work:
        pc = work.pop(0)
        if pc not in instrs:
            continue
        visits[pc] = visits.get(pc, 0) + 1
        if visits[pc] > 24:
            continue

        regs = dict(in_regs.get(pc, {}))
        cur_tper = in_tper.get(pc, tper_override)
        ins = instrs[pc]
        op, f = ins.op, ins.fields

        succs: List[int] = []
        if op == "SYS" and _SYS_NAMES.get(f["sub"]) == "HALT":
            pass
        elif op == "LDI":
            regs[f["rd"]] = _AffineExpr(f["imm16"])
            succs.append(pc + 1)
        elif op == "ALU":
            fn = _ALU_NAMES.get(f["fn"], "")
            a = regs.get(f["rs"])
            b = _AffineExpr(f["rt_imm8"]) if f["imm_en"] else regs.get(f["rt_imm8"] & 7)
            if fn not in ("CMP", "TST"):
                regs[f["rd"]] = _eval_alu_const(fn, a, b)
            succs.append(pc + 1)
        elif op == "BIT":
            fn = f["fn"]
            if fn != 3:  # not BTST
                regs[f["rd"]] = None
            succs.append(pc + 1)
        elif op == "MOV":
            src_name = _SFR_NAMES.get(f["src"], "")
            dst_name = _SFR_NAMES.get(f["dst"], "")
            mov_op = _MOV_NAMES.get(f["op"], "NONE")
            val: Optional[_AffineExpr] = None
            if 0 <= f["src"] < 8:
                val = regs.get(f["src"])
            elif src_name == "TPER":
                if tper_override is not None:
                    val = _AffineExpr(tper_override)
                else:
                    val = _AffineExpr(0, 1, 1, False)
            elif src_name == "TCMP":
                val = _AffineExpr(0, 0, 1, True)
            if mov_op != "NONE" and val is not None:
                if val.is_tcmp_base or val.tper_num != 0:
                    val = None
                elif mov_op == "INV":
                    val = _AffineExpr((~val.const) & 0xFFFF)
                elif mov_op == "BSWAP":
                    v = val.const & 0xFFFF
                    val = _AffineExpr(((v & 0xFF) << 8) | ((v >> 8) & 0xFF))
                else:
                    val = None

            if 0 <= f["dst"] < 8:
                regs[f["dst"]] = val
            elif dst_name == "TPER" and val is not None and val.tper_num == 0 and not val.is_tcmp_base:
                c = val.const & 0xFFFF
                if c not in tper_vals:
                    tper_vals.append(c)
                if tper_override is None:
                    cur_tper = c
            elif dst_name == "TMO" and val is not None and val.tper_num == 0 and not val.is_tcmp_base:
                c = val.const & 0xFFFF
                if c not in tmo_vals:
                    tmo_vals.append(c)
            elif dst_name == "SERDIV" and val is not None and val.tper_num == 0 and not val.is_tcmp_base:
                c = val.const & 0xFFFF
                if c not in serdiv_vals:
                    serdiv_vals.append(c)
            elif dst_name == "TCMP":
                if val is not None and val.is_tcmp_base:
                    tcmp_expr_at[pc] = val
                else:
                    tcmp_expr_at[pc] = None
            succs.append(pc + 1)
        elif op == "JMP":
            cond = _COND_NAMES.get(f["cond"], "ALWAYS")
            if cond == "X_DEC":
                regs[6] = None
            elif cond == "Y_DEC":
                regs[7] = None
            target = f["addr"]
            if cond == "ALWAYS":
                succs.append(target)
            else:
                succs.extend([pc + 1, target])
        elif op == "CALL":
            # Follow call target and conservatively fall through to pc + 1
            succs.extend([f["addr"], pc + 1])
        elif op == "RET":
            pass
        else:
            succs.append(pc + 1)

        for nxt in succs:
            if nxt not in instrs:
                continue
            if nxt not in in_regs:
                in_regs[nxt] = dict(regs)
                in_tper[nxt] = cur_tper
                work.append(nxt)
            else:
                if _merge_map(in_regs[nxt], regs):
                    work.append(nxt)
                prev_tper = in_tper.get(nxt)
                if cur_tper is not None and prev_tper != cur_tper and prev_tper != -1:
                    if prev_tper is None:
                        in_tper[nxt] = cur_tper
                    else:
                        in_tper[nxt] = -1  # conflicting concrete TPER values -> ambiguous
                    work.append(nxt)

    # Also catch simple `ldi Rk, N` right before loops even across back-edges (for initial counts)
    clean_regs: Dict[int, Dict[int, _AffineExpr]] = {}
    for pc, rmap in in_regs.items():
        clean_regs[pc] = {k: v for k, v in rmap.items() if v is not None}

    tper_at_pc: Dict[int, Optional[int]] = {
        pc: (val if val is not None and val > 0 else None) for pc, val in in_tper.items()
    }
    tmo_val = max(tmo_vals) if tmo_vals else None
    return tper_vals, serdiv_vals, tmo_val, clean_regs, tcmp_expr_at, tper_at_pc

def _find_entry_const_reg(
    instrs: Dict[int, _DecInstr],
    start_pc: int,
    reg_idx: int,
) -> Optional[int]:
    """Find a unique constant loaded into `reg_idx` via `ldi` before loop entry (best-effort)."""
    vals: set[int] = set()
    for pc, ins in instrs.items():
        if pc >= start_pc:
            continue
        if ins.op == "LDI" and ins.fields["rd"] == reg_idx:
            vals.add(ins.fields["imm16"])
        elif ins.op == "ALU" and ins.fields["rd"] == reg_idx and _ALU_NAMES.get(ins.fields["fn"]) not in ("CMP", "TST"):
            return None
        elif ins.op == "MOV" and ins.fields["dst"] == reg_idx:
            return None
    return next(iter(vals)) if len(vals) == 1 else None

def _detect_sw_loop_count(
    instrs: Dict[int, _DecInstr],
    header_pc: int,
    back_pc: int,
    reg_consts: Dict[int, Dict[int, _AffineExpr]],
) -> Optional[int]:
    """Recognize simple counted software loops with no `.at`:
      1. `jmp.x-- header` / `jmp.y-- header` with statically known X/Y
      2. `sub Rk, Rk, 1; [cmp Rk, 0]; jmp.nz header` with statically known initial `Rk`
    """
    back_ins = instrs[back_pc]
    cond = _COND_NAMES.get(back_ins.fields["cond"], "")
    if cond in ("X_DEC", "Y_DEC"):
        ridx = 6 if cond == "X_DEC" else 7
        init = reg_consts.get(header_pc, {}).get(ridx)
        if init is None:
            v = _find_entry_const_reg(instrs, header_pc, ridx)
            return (v + 1) if (v is not None and v >= 0) else None
        if init.tper_num == 0 and not init.is_tcmp_base:
            return init.const + 1
        return None

    if cond == "NZ":
        # Walk back 1 or 2 instructions for `sub Rk, Rk, 1` (with optional `cmp Rk, 0`)
        sub_pc = None
        if back_pc - 1 in instrs:
            p1 = instrs[back_pc - 1]
            if p1.op == "ALU" and _ALU_NAMES.get(p1.fields["fn"]) == "SUB" and p1.fields["imm_en"] and p1.fields["rt_imm8"] == 1 and p1.fields["rd"] == p1.fields["rs"]:
                sub_pc = back_pc - 1
            elif p1.op == "ALU" and _ALU_NAMES.get(p1.fields["fn"]) == "CMP" and p1.fields["imm_en"] and p1.fields["rt_imm8"] == 0 and (back_pc - 2) in instrs:
                p2 = instrs[back_pc - 2]
                if (
                    p2.op == "ALU"
                    and _ALU_NAMES.get(p2.fields["fn"]) == "SUB"
                    and p2.fields["imm_en"]
                    and p2.fields["rt_imm8"] == 1
                    and p2.fields["rd"] == p2.fields["rs"] == p1.fields["rs"]
                ):
                    sub_pc = back_pc - 2
        if sub_pc is not None:
            rk = instrs[sub_pc].fields["rd"]
            v = _find_entry_const_reg(instrs, header_pc, rk)
            if v is not None and v > 0:
                return v
    return None

def _inner_body_has_timed_or_call(instrs: Dict[int, _DecInstr], lo: int, hi: int) -> bool:
    for pc in range(lo, hi + 1):
        ins = instrs.get(pc)
        if ins is None:
            continue
        if _timed_node_kind(ins) is not None or ins.op in ("CALL", "RET"):
            return True
    return False

CallStack = Tuple[int, ...]
LoopTuple = Tuple[int, int, Optional[int]]  # (loop_start, loop_end, remaining_wraps_or_None)

def _node_id(pc: int, stack: CallStack) -> str:
    if not stack:
        return f"pc{pc}"
    return f"pc{pc}@" + "/".join(str(x) for x in stack)

def _build_timed_graph(
    instrs: Dict[int, _DecInstr],
    start_pc: int,
    reg_consts: Dict[int, Dict[int, _AffineExpr]],
    tcmp_expr_at: Dict[int, Optional[_AffineExpr]],
    tmo_val: Optional[int],
    tper_at_pc: Optional[Dict[int, Optional[int]]] = None,
) -> Tuple[Dict[str, Tuple[int, CallStack, str]], List[TimedEdge], bool]:
    """Explore all reachable timed nodes and all-path edges between them.

    Returns:
      nodes: node_id -> (pc, call_stack, kind)
      edges: worst-case TimedEdge per (src_id, dst_id)
      has_dynamic_tcmp: True if any `mov TCMP, <unknown>` occurs in the lane
    """
    nodes: Dict[str, Tuple[int, CallStack, str]] = {}
    best_edges: Dict[Tuple[str, str], TimedEdge] = {}
    has_dynamic_tcmp = False

    def _record_edge(edge: TimedEdge) -> None:
        key = (edge.src_id, edge.dst_id)
        prev = best_edges.get(key)
        if prev is None:
            best_edges[key] = edge
            return
        # Prefer worst-case cost; preserve any hazards/assumptions/open waits on either path
        eff_prev = prev.cost_clks - prev.tcmp_off_const
        eff_new = edge.cost_clks - edge.tcmp_off_const
        merged_assumptions = list(dict.fromkeys(prev.assumptions + edge.assumptions))
        merged_src_tper = prev.src_tper if prev.src_tper == edge.src_tper else None
        if (
            (edge.has_wait_time_hazard and not prev.has_wait_time_hazard)
            or eff_new > eff_prev
            or (eff_new == eff_prev and len(edge.critical_path_pcs) > len(prev.critical_path_pcs))
        ):
            edge.assumptions = merged_assumptions
            edge.has_open_wait = prev.has_open_wait or edge.has_open_wait
            edge.has_wait_time_hazard = prev.has_wait_time_hazard or edge.has_wait_time_hazard
            edge.unbounded_loop = prev.unbounded_loop or edge.unbounded_loop
            edge.tcmp_dynamic_reset = prev.tcmp_dynamic_reset or edge.tcmp_dynamic_reset
            edge.src_tper = merged_src_tper
            best_edges[key] = edge
        else:
            prev.assumptions = merged_assumptions
            prev.has_open_wait = prev.has_open_wait or edge.has_open_wait
            prev.has_wait_time_hazard = prev.has_wait_time_hazard or edge.has_wait_time_hazard
            prev.unbounded_loop = prev.unbounded_loop or edge.unbounded_loop
            prev.tcmp_dynamic_reset = prev.tcmp_dynamic_reset or edge.tcmp_dynamic_reset
            prev.src_tper = merged_src_tper

    # Phase A: find all reachable timed nodes from lane entry (ignoring path costs)
    seen_entry: set[Tuple[int, CallStack, Optional[Tuple[int, int]]]] = set()
    q: List[Tuple[int, CallStack, Optional[Tuple[int, int]]]] = [(start_pc, (), None)]
    while q and len(seen_entry) < MAX_SEARCH_STATES:
        pc, stack, lp = q.pop(0)
        if pc not in instrs:
            continue
        state = (pc, stack, lp)
        if state in seen_entry:
            continue
        seen_entry.add(state)

        ins = instrs[pc]
        kind = _timed_node_kind(ins)
        if kind is not None:
            nid = _node_id(pc, stack)
            nodes[nid] = (pc, stack, kind)

        op, f = ins.op, ins.fields
        if op == "SYS" and _SYS_NAMES.get(f["sub"]) == "HALT":
            continue
        if op == "CALL":
            nxt_stack = (stack + (pc + 1,))[-MAX_CALL_DEPTH:]
            q.append((f["addr"], nxt_stack, lp))
            continue
        if op == "RET":
            if stack:
                q.append((stack[-1], stack[:-1], lp))
            continue
        if op == "LOOP":
            l_start = pc + 1
            l_end = pc + _decode_cnt4(f["len"])
            q.append((l_start, stack, (l_start, l_end)))
            continue
        if op == "JMP":
            cond = _COND_NAMES.get(f["cond"], "ALWAYS")
            if cond == "ALWAYS":
                q.append((f["addr"], stack, lp))
                continue
            q.append((f["addr"], stack, lp))

        # Normal fallthrough (or hardware LOOP end wrap + exit)
        if lp is not None and pc == lp[1]:
            q.append((lp[0], stack, lp))     # loop wrap
            q.append((pc + 1, stack, None))  # loop exit
        else:
            q.append((pc + 1, stack, lp))

    if not nodes:
        return {}, [], False

    # Phase B: from every reachable timed node, explore ALL CFG paths until hitting next timed node
    # We keep loop_state per active hardware repeat block and track simple visited cycles for memoization.
    for src_id, (src_pc, src_stack, src_kind) in list(nodes.items()):
        src_ins = instrs[src_pc]
        src_sync_arg: Optional[int] = None
        if src_kind == NODE_SYNC:
            arg = src_ins.fields["arg"]
            src_sync_arg = arg if arg > 0 else None

        # Precompute which active hardware repeat blocks could enclose src_pc
        enclosing_loops: List[Optional[LoopTuple]] = [None]
        for lpc, lins in instrs.items():
            if lins.op == "LOOP":
                ls = lpc + 1
                le = lpc + _decode_cnt4(lins.fields["len"])
                if ls <= src_pc <= le:
                    enclosing_loops.append((ls, le, None))  # unknown remaining count on re-entry

        # Stack items for DFS from src_ins's exit (starting at src_ins.cost clocks):
        # (cur_pc, stack, lp, cost, path_pcs, assumptions, open_wait, wt_hazard, unbounded, tcmp_off, tcmp_dyn, visited_non_timed)
        work_stack: List[
            Tuple[
                int,
                CallStack,
                Optional[LoopTuple],
                int,
                Tuple[int, ...],
                Tuple[str, ...],
                bool,
                bool,
                bool,
                Tuple[int, int, int],
                bool,
                frozenset[Tuple[int, CallStack, Optional[Tuple[int, int]]]],
            ]
        ] = []

        # Deduplicate dominated partial states: (pc, stack, lp_key, wt_hazard, tcmp_off) -> best_cost
        dom: Dict[Tuple[int, CallStack, Optional[Tuple[int, int, Optional[int]]], bool, Tuple[int, int, int]], int] = {}

        def _push_next(
            nxt_pc: int,
            nxt_stack: CallStack,
            nxt_lp: Optional[LoopTuple],
            cost: int,
            path: Tuple[int, ...],
            assump: Tuple[str, ...],
            open_w: bool,
            wt_haz: bool,
            unb: bool,
            toff: Tuple[int, int, int],
            tdyn: bool,
            vis: frozenset[Tuple[int, CallStack, Optional[Tuple[int, int]]]],
        ) -> None:
            if nxt_pc not in instrs or len(path) > MAX_PATH_STEPS:
                return
            dkey = (nxt_pc, nxt_stack, nxt_lp, wt_haz, toff)
            if dom.get(dkey, -1) >= cost and not open_w and not unb and not tdyn:
                return
            dom[dkey] = max(dom.get(dkey, -1), cost)
            work_stack.append((nxt_pc, nxt_stack, nxt_lp, cost, path, assump, open_w, wt_haz, unb, toff, tdyn, vis))

        init_cost = src_ins.cost
        for enc_lp in enclosing_loops:
            if src_ins.op == "LOOP":
                continue
            if enc_lp is not None and src_pc == enc_lp[1]:
                _push_next(enc_lp[0], src_stack, enc_lp, init_cost, (src_pc,), (), False, False, False, (0, 0, 1), False, frozenset())
                _push_next(src_pc + 1, src_stack, None, init_cost, (src_pc,), (), False, False, False, (0, 0, 1), False, frozenset())
            else:
                _push_next(src_pc + 1, src_stack, enc_lp, init_cost, (src_pc,), (), False, False, False, (0, 0, 1), False, frozenset())

        explored = 0
        while work_stack and explored < MAX_SEARCH_STATES:
            explored += 1
            pc, stack, lp, cost, path, assump, open_w, wt_haz, unb, toff, tdyn, vis = work_stack.pop()
            ins = instrs[pc]
            new_path = path + (pc,)

            # Hit a timed node -> emit edge & stop this branch!
            tkind = _timed_node_kind(ins)
            if tkind is not None:
                dst_id = _node_id(pc, stack)
                if dst_id not in nodes:
                    nodes[dst_id] = (pc, stack, tkind)
                if tkind in (NODE_SYNC, NODE_WAIT_SYNC):
                    # Epoch reset terminates the prior epoch cleanly (no deadline across reset)
                    continue
                if tdyn:
                    # Dynamic mov TCMP broke the linear offset model
                    continue
                _record_edge(
                    TimedEdge(
                        src_id=src_id,
                        dst_id=dst_id,
                        src_kind=src_kind,
                        dst_kind=tkind,
                        src_pc=src_pc,
                        dst_pc=pc,
                        src_line=src_ins.line,
                        dst_line=ins.line,
                        src_src=src_ins.src,
                        dst_src=ins.src,
                        cost_clks=cost,
                        sync_arg=src_sync_arg,
                        tcmp_off_const=toff[0],
                        tcmp_off_num=toff[1],
                        tcmp_off_den=toff[2],
                        critical_path_pcs=list(new_path),
                        assumptions=list(dict.fromkeys(assump)),
                        has_open_wait=open_w,
                        has_wait_time_hazard=wt_haz,
                        unbounded_loop=unb,
                        tcmp_dynamic_reset=tdyn,
                        src_tper=(tper_at_pc.get(src_pc) if tper_at_pc is not None else None),
                    )
                )
                continue

            # Stop on HALT
            op, f = ins.op, ins.fields
            if op == "SYS" and _SYS_NAMES.get(f["sub"]) == "HALT":
                continue

            # Track non-timed cycle detection
            lp_pair = (lp[0], lp[1]) if lp is not None else None
            vkey = (pc, stack, lp_pair)
            if vkey in vis:
                # Hit a non-timed software loop without .at!
                continue
            new_vis = vis | {vkey}

            step_cost = ins.cost
            cur_assump = assump
            cur_open = open_w
            cur_wt = wt_haz
            cur_unb = unb
            cur_toff = toff
            cur_tdyn = tdyn

            # Blocking FIFO assumption
            fifo_msg = _is_blocking_fifo(ins)
            if fifo_msg is not None:
                cur_assump = cur_assump + (f"line {ins.line}: assumes {fifo_msg} (0 stall clks)",)

            # Open-ended / bounded WAIT handling
            if _is_wait_time(ins):
                cur_wt = True
                cur_assump = cur_assump + (f"line {ins.line}: wait time releases at TIME >= TCMP (next .at may be late without sync)",)
            elif op == "WAIT":
                open_name = _is_open_wait(ins)
                if open_name is not None:
                    cur_open = True
                    # Lower-bound: 0 external wait + 4 clk worst-case at_replay wakeup
                    step_cost = 4 + step_cost
                    cur_assump = cur_assump + (f"line {ins.line}: open-ended {open_name} (unproven; assumes 0 external stall + 4 clk wakeup)",)
                elif f.get("tmo_en"):
                    if tmo_val is not None:
                        step_cost = tmo_val + 4 + step_cost
                        cur_assump = cur_assump + (f"line {ins.line}: wait.tmo bounded by TMO={tmo_val} + 4 clk wakeup",)
                    else:
                        cur_open = True
                        step_cost = 4 + step_cost
                        cur_assump = cur_assump + (f"line {ins.line}: wait.tmo with unknown TMO (unproven)",)

            # Non-.at .ser op assumption
            if _is_ser_op(ins):
                cur_open = True
                cur_assump = cur_assump + (f"line {ins.line}: .ser op assumes SER engine idle (0 stall clks)",)

            # Track `mov TCMP, ...`
            if op == "MOV" and _SFR_NAMES.get(f["dst"]) == "TCMP":
                texpr = tcmp_expr_at.get(pc)
                if texpr is not None and texpr.is_tcmp_base:
                    cur_toff = (texpr.const, texpr.tper_num, texpr.tper_den)
                else:
                    has_dynamic_tcmp = True
                    cur_tdyn = True
                    cur_assump = cur_assump + (f"line {ins.line}: dynamic mov TCMP resets epoch offset",)

            # Hardware LOOP instruction
            if op == "LOOP":
                l_start = pc + 1
                l_end = pc + _decode_cnt4(f["len"])
                if f.get("use_X"):
                    x_expr = reg_consts.get(pc, {}).get(6)
                    if x_expr is not None and x_expr.tper_num == 0 and not x_expr.is_tcmp_base:
                        iters: Optional[int] = x_expr.const
                    else:
                        iters = None
                else:
                    iters = _decode_cnt4(f["count"])

                # Fast exact collapse if the repeat body has NO timed ops, NO calls, NO waits, NO branches
                has_branch = any(
                    instrs[p].op in ("JMP", "CALL", "RET", "WAIT", "LOOP")
                    for p in range(l_start, l_end + 1)
                    if p in instrs
                )
                if not _inner_body_has_timed_or_call(instrs, l_start, l_end) and not has_branch:
                    body_cost = sum(instrs[p].cost for p in range(l_start, l_end + 1) if p in instrs)
                    body_assump = list(cur_assump)
                    for p in range(l_start, l_end + 1):
                        if p in instrs:
                            fm = _is_blocking_fifo(instrs[p])
                            if fm:
                                body_assump.append(f"line {instrs[p].line}: assumes {fm} (0 stall clks)")
                    if iters is not None:
                        _push_next(
                            l_end + 1, stack, lp,
                            cost + step_cost + iters * body_cost,
                            new_path, tuple(body_assump), cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis,
                        )
                    else:
                        _push_next(
                            l_end + 1, stack, lp,
                            cost + step_cost + body_cost,
                            new_path, tuple(body_assump) + (f"line {ins.line}: repeat X with unknown X (assumes 1 iteration)",),
                            cur_open, cur_wt, True, cur_toff, cur_tdyn, new_vis,
                        )
                    continue

                rem = (iters - 1) if (iters is not None and iters >= 1) else None
                if rem is None:
                    cur_unb = True
                    cur_assump = cur_assump + (f"line {ins.line}: repeat X with unknown X (bounds single pass)",)
                _push_next(l_start, stack, (l_start, l_end, rem), cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                continue

            # CALL / RET
            if op == "CALL":
                if len(stack) >= MAX_CALL_DEPTH:
                    cur_assump = cur_assump + (f"line {ins.line}: call stack depth > {MAX_CALL_DEPTH}",)
                nxt_stack = (stack + (pc + 1,))[-MAX_CALL_DEPTH:]
                _push_next(f["addr"], nxt_stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                continue
            if op == "RET":
                if stack:
                    _push_next(stack[-1], stack[:-1], lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                continue

            # JMP (with counted inner-loop collapse when no .at inside)
            if op == "JMP":
                cond = _COND_NAMES.get(f["cond"], "ALWAYS")
                target = f["addr"]
                if cond == "ALWAYS":
                    # Check pure backward loop without .at
                    if target < pc and not _inner_body_has_timed_or_call(instrs, target, pc):
                        cur_unb = True
                        cur_assump = cur_assump + (f"line {ins.line}: unbounded backward jmp without .at",)
                        _push_next(pc + 1, stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                    else:
                        _push_next(target, stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                    continue

                # Conditional backward branch with no .at inside -> try exact counted loop collapse!
                if target <= pc and not _inner_body_has_timed_or_call(instrs, target, pc):
                    cnt = _detect_sw_loop_count(instrs, target, pc, reg_consts)
                    has_inner_wait = any(instrs[p].op == "WAIT" for p in range(target, pc + 1) if p in instrs)
                    if cnt is not None and not has_inner_wait:
                        # We already paid 1 iteration arriving at `pc`; add (cnt - 1) extra iterations
                        iter_cost = sum(instrs[p].cost for p in range(target, pc + 1) if p in instrs)
                        _push_next(
                            pc + 1, stack, lp,
                            cost + step_cost + max(0, cnt - 1) * iter_cost,
                            new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis,
                        )
                    else:
                        cur_unb = True
                        cur_assump = cur_assump + (f"line {ins.line}: software loop with unknown bound (single pass shown)",)
                        _push_next(pc + 1, stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                    continue

                # Normal conditional branch: explore both taken and not-taken
                _push_next(target, stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)

            # Hardware LOOP wrap / exit at loop_end
            if lp is not None and pc == lp[1]:
                l_start, l_end, rem = lp
                if rem is None:
                    _push_next(l_start, stack, (l_start, l_end, None), cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                    _push_next(pc + 1, stack, None, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                elif rem > 0:
                    _push_next(l_start, stack, (l_start, l_end, rem - 1), cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
                else:
                    _push_next(pc + 1, stack, None, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)
            else:
                _push_next(pc + 1, stack, lp, cost + step_cost, new_path, cur_assump, cur_open, cur_wt, cur_unb, cur_toff, cur_tdyn, new_vis)

    return nodes, list(best_edges.values()), has_dynamic_tcmp

def _solve_for_tper(
    nodes: Dict[str, Tuple[int, CallStack, str]],
    edges: List[TimedEdge],
    tper: int,
    *,
    ignore_sync_arg: bool = False,
    use_edge_tper: bool = False,
    pin_tper_gt: Optional[int] = None,
) -> Tuple[Dict[str, int], Optional[TimedEdge], List[Tuple[TimedEdge, int]], List[Tuple[TimedEdge, int]], bool]:
    """Solve worst-case lateness L[v] (arrival - TCMP) for candidate TPER.

    When `ignore_sync_arg=True` (used for TPER_min search), fixed `sync #K` edges
    still seed downstream nodes (clamped to <= 0) without flagging `sync #K` itself.
    When `use_edge_tper=True`, edges with a unique known `src_tper` use it as their
    active TPER deadline (for multi-rate protocols).
    When `pin_tper_gt` is set (during multi-rate TPER_min search), edges whose
    known `src_tper > pin_tper_gt` keep their slower `src_tper` while searching
    the minimum fast-phase TPER on the remaining edges.
    """
    NEG_INF = -10**12
    L: Dict[str, int] = {}
    pred_edge: Dict[str, Optional[TimedEdge]] = {}

    for nid, (_pc, _st, kind) in nodes.items():
        if kind in (NODE_SYNC, NODE_WAIT_SYNC):
            L[nid] = 0
        else:
            L[nid] = NEG_INF
        pred_edge[nid] = None

    active_edges = [e for e in edges if not e.has_wait_time_hazard]
    n_iters = max(1, len(nodes)) + 2
    positive_drift = False
    edge_max_late: Dict[int, int] = {}

    for it in range(n_iters):
        changed = False
        for idx, e in enumerate(active_edges):
            if use_edge_tper and e.src_tper is not None:
                eff_tper = e.src_tper
            elif pin_tper_gt is not None and e.src_tper is not None and e.src_tper > pin_tper_gt:
                eff_tper = e.src_tper
            else:
                eff_tper = tper
            if e.src_kind == NODE_SYNC:
                deadline = e.deadline_for_tper(eff_tper)
                cand = e.cost_clks - deadline
                if ignore_sync_arg and e.sync_arg:
                    # Seed reachable downstream node assuming sync anchor itself met deadline
                    cand = min(cand, 0)
            elif e.src_kind == NODE_WAIT_SYNC:
                deadline = e.deadline_for_tper(eff_tper)
                cand = (4 + e.cost_clks) - deadline
            else:
                lu = L.get(e.src_id, NEG_INF)
                if lu == NEG_INF:
                    continue
                deadline = e.deadline_for_tper(eff_tper)
                if e.src_kind == NODE_AT_BLK:
                    u_commit = max(lu, 4) if lu <= 0 else lu
                    cand = u_commit + e.cost_clks - deadline
                else:  # NODE_AT_NB (1-deep pend_vld buffer)
                    cand = max(lu + e.cost_clks - deadline, 4 - deadline)

            if not (ignore_sync_arg and e.src_kind == NODE_SYNC and e.sync_arg):
                prev_el = edge_max_late.get(idx, NEG_INF)
                if cand > prev_el:
                    edge_max_late[idx] = cand

            if cand > L.get(e.dst_id, NEG_INF):
                if it == n_iters - 1:
                    positive_drift = True
                L[e.dst_id] = cand
                pred_edge[e.dst_id] = e
                changed = True
        if not changed:
            break

    node_slacks: Dict[str, int] = {}
    failing_edges: List[Tuple[TimedEdge, int]] = []
    sync_violations: List[Tuple[TimedEdge, int]] = []

    worst_slack: Optional[int] = None
    worst_edge: Optional[TimedEdge] = None

    for nid, lv in L.items():
        if lv == NEG_INF or nodes[nid][2] in (NODE_SYNC, NODE_WAIT_SYNC):
            continue
        sl = -lv
        node_slacks[nid] = sl
        pe = pred_edge.get(nid)
        if worst_slack is None or sl < worst_slack:
            worst_slack = sl
            worst_edge = pe

    for idx, e in enumerate(active_edges):
        if idx not in edge_max_late:
            continue
        lateness = edge_max_late[idx]
        sl = -lateness
        if sl < 0:
            if e.src_kind == NODE_SYNC and e.sync_arg:
                sync_violations.append((e, sl))
            else:
                failing_edges.append((e, sl))

    failing_edges.sort(key=lambda pair: pair[1])
    sync_violations.sort(key=lambda pair: pair[1])
    return node_slacks, worst_edge, failing_edges, sync_violations, positive_drift

def _find_tper_min(
    nodes: Dict[str, Tuple[int, CallStack, str]],
    edges: List[TimedEdge],
    min_tper_written: Optional[int] = None,
) -> Optional[int]:
    """Binary search shortest TPER in [4, 32767] meeting all TPER-dependent `.at` edges."""
    if not edges:
        return None
    active = [e for e in edges if not e.has_wait_time_hazard]
    if not active:
        return None

    def _ok(tper: int) -> bool:
        slacks, _we, fails, _sv, drift = _solve_for_tper(
            nodes, active, tper, ignore_sync_arg=True, pin_tper_gt=min_tper_written
        )
        return (not drift) and (len(fails) == 0) and all(v >= 0 for v in slacks.values())

    if not _ok(TPER_HALF_RANGE_LIMIT - 1):
        return None
    lo, hi = 4, TPER_HALF_RANGE_LIMIT - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if _ok(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo

def analyze_lane(
    prog: CompiledProgram,
    lane: int,
    start_pc: int,
    end_pc: int,
    *,
    clk_hz: float = 60_000_000.0,
    tper_override: Optional[int] = None,
) -> LaneTimingReport:
    instrs = _build_lane_instrs(prog, start_pc, end_pc)
    has_at = any(_timed_node_kind(ins) in (NODE_AT_NB, NODE_AT_BLK) for ins in instrs.values())
    if not has_at:
        return LaneTimingReport(lane=lane, status="NO_AT")

    tper_vals, serdiv_vals, tmo_val, reg_consts, tcmp_expr_at, tper_at_pc = _propagate_constants(
        instrs, start_pc, tper_override
    )
    notes: List[str] = []
    use_edge_tper = tper_override is None and len(tper_vals) > 1
    if use_edge_tper:
        notes.append(f"Multiple TPER values written ({tper_vals}); using per-edge active TPER (min={min(tper_vals)})")

    tper_used = tper_override if tper_override is not None else (min(tper_vals) if tper_vals else None)
    tper_range_err = tper_used is not None and (tper_used <= 0 or tper_used >= TPER_HALF_RANGE_LIMIT)

    nodes, edges, _dyn_tcmp = _build_timed_graph(
        instrs, start_pc, reg_consts, tcmp_expr_at, tmo_val, tper_at_pc
    )
    if not nodes:
        return LaneTimingReport(
            lane=lane,
            status="ASSUMED",
            tper_values=tper_vals,
            tper_used=tper_used,
            tper_override=tper_override is not None,
            notes=notes + ["Lane has .at instructions not reachable from entry PC"],
            serdiv_values=serdiv_vals,
        )

    # Naive unbuffered single-segment worst cost (for transparency vs 1-deep pend_vld buffering)
    max_seg_clks = 0
    max_seg_edge: Optional[TimedEdge] = None
    for e in edges:
        if e.has_wait_time_hazard or (e.src_kind == NODE_SYNC and e.sync_arg):
            continue
        seg = e.cost_clks + (4 if e.src_kind in (NODE_WAIT_SYNC, NODE_AT_BLK) else 0)
        if seg > max_seg_clks:
            max_seg_clks = seg
            max_seg_edge = e

    # Collect assumptions & hazards
    all_assumptions: List[str] = []
    has_open_wait = False
    wait_time_hazards: List[TimedEdge] = []
    for e in edges:
        all_assumptions.extend(e.assumptions)
        if e.has_open_wait or e.unbounded_loop or e.tcmp_dynamic_reset:
            has_open_wait = True
        if e.has_wait_time_hazard:
            wait_time_hazards.append(e)
    all_assumptions = list(dict.fromkeys(all_assumptions))

    tper_min = _find_tper_min(
        nodes, edges, min_tper_written=(min(tper_vals) if use_edge_tper else None)
    )
    max_tick_hz = (clk_hz / tper_min) if (tper_min is not None and tper_min > 0) else None

    node_slacks: Dict[str, int] = {}
    worst_edge: Optional[TimedEdge] = None
    worst_slack: Optional[int] = None
    failing_edges: List[Tuple[TimedEdge, int]] = []
    sync_violations: List[Tuple[TimedEdge, int]] = []
    pos_drift = False

    if tper_used is not None and not tper_range_err:
        node_slacks, worst_edge, failing_edges, sync_violations, pos_drift = _solve_for_tper(
            nodes, edges, tper_used, use_edge_tper=use_edge_tper
        )
        if node_slacks:
            worst_slack = min(node_slacks.values())
    elif tper_used is None:
        notes.append("TPER not statically set in lane; specify --tper N to check slack")

    # Determine status honestly
    if (
        tper_range_err
        or pos_drift
        or bool(failing_edges)
        or bool(sync_violations)
        or bool(wait_time_hazards)
    ):
        status = "FAIL"
    elif tper_used is None or has_open_wait or bool(all_assumptions):
        status = "ASSUMED"
    else:
        status = "PASS"

    return LaneTimingReport(
        lane=lane,
        status=status,
        tper_values=tper_vals,
        tper_used=tper_used,
        tper_override=tper_override is not None,
        tper_min=tper_min,
        max_tick_hz=max_tick_hz,
        worst_slack=worst_slack,
        worst_edge=worst_edge,
        max_seg_clks=max_seg_clks,
        max_seg_edge=max_seg_edge,
        failing_edges=failing_edges,
        sync_violations=sync_violations,
        positive_drift_cycle=pos_drift,
        wait_time_hazards=wait_time_hazards,
        tper_range_error=tper_range_err,
        assumptions=all_assumptions,
        has_open_wait=has_open_wait,
        notes=notes,
        edges=edges,
        node_slacks=node_slacks,
        num_timed_nodes=len(nodes),
        serdiv_values=serdiv_vals,
    )

def analyze_program(
    prog: CompiledProgram,
    *,
    path: str = "<chio>",
    clk_hz: float = 60_000_000.0,
    tper_override: Optional[int] = None,
) -> FileTimingReport:
    bounds = _lane_pc_bounds(prog)
    lanes = [
        analyze_lane(prog, lane, start, end, clk_hz=clk_hz, tper_override=tper_override)
        for lane, (start, end) in sorted(bounds.items())
    ]
    return FileTimingReport(
        path=path,
        clk_hz=clk_hz,
        lanes=lanes,
        diagnostics=[str(d) for d in prog.diagnostics],
    )

def analyze_source(
    source: str,
    *,
    filename: str = "<chio>",
    clk_hz: float = 60_000_000.0,
    tper_override: Optional[int] = None,
) -> FileTimingReport:
    prog = assemble_chio(source, filename=filename)
    return analyze_program(prog, path=filename, clk_hz=clk_hz, tper_override=tper_override)

def analyze_file(
    path: str | Path,
    *,
    clk_hz: float = 60_000_000.0,
    tper_override: Optional[int] = None,
) -> FileTimingReport:
    p = Path(path)
    prog = assemble_file(p)
    return analyze_program(prog, path=str(p), clk_hz=clk_hz, tper_override=tper_override)

def _fmt_hz(hz: Optional[float]) -> str:
    if hz is None:
        return "-"
    if hz >= 1e6:
        return f"{hz / 1e6:.2f} MHz"
    if hz >= 1e3:
        return f"{hz / 1e3:.1f} kHz"
    return f"{hz:.1f} Hz"

def _fmt_edge(e: TimedEdge) -> str:
    off = ""
    if e.tcmp_off_const or e.tcmp_off_num:
        parts = []
        if e.tcmp_off_num:
            parts.append(f"{e.tcmp_off_num}/{e.tcmp_off_den}*TPER")
        if e.tcmp_off_const:
            parts.append(f"{e.tcmp_off_const:+d}")
        off = f" (offset {' '.join(parts)})"
    return f"line {e.src_line} ({e.src_kind}) -> line {e.dst_line} ({e.dst_kind}): {e.cost_clks} clks{off}"

def format_report_detailed(rep: FileTimingReport, *, verbose: bool = False) -> str:
    lines: List[str] = [f"=== {rep.path} ({rep.overall_status}) ==="]
    for lr in rep.lanes:
        if lr.status == "NO_AT":
            lines.append(f"  lane {lr.lane}: NO_AT (no .at instructions)")
            continue
        tper_s = str(lr.tper_used) if lr.tper_used is not None else "?"
        tmin_s = str(lr.tper_min) if lr.tper_min is not None else "n/a"
        sl_s = f"{lr.worst_slack:+d} clks" if lr.worst_slack is not None else "n/a"
        lines.append(
            f"  lane {lr.lane}: {lr.status:<7s} | TPER={tper_s} | TPER_min={tmin_s} "
            f"({_fmt_hz(lr.max_tick_hz)}) | worst_slack={sl_s} | max_seg={lr.max_seg_clks} clks"
        )
        if lr.tper_range_error:
            lines.append(f"    [FAIL] TPER={lr.tper_used} out of 16-bit signed half-range [1..{TPER_HALF_RANGE_LIMIT - 1}]")
        if lr.positive_drift_cycle:
            lines.append("    [FAIL] Positive-drift cycle: cumulative .at lateness grows without bound")
        for e, sl in lr.failing_edges[:5]:
            lines.append(f"    [FAIL] slack={sl:+d} clks | {_fmt_edge(e)}")
        for e, sl in lr.sync_violations[:5]:
            lines.append(f"    [FAIL] sync #{e.sync_arg} violated (slack={sl:+d} clks) | {_fmt_edge(e)}")
        for e in lr.wait_time_hazards[:5]:
            lines.append(f"    [FAIL] wait time before .at without sync | {_fmt_edge(e)}")
        for note in lr.notes:
            lines.append(f"    [NOTE] {note}")
        if lr.assumptions:
            for a in lr.assumptions:
                lines.append(f"    [ASSUME] {a}")
        if verbose:
            for e in lr.edges:
                lines.append(f"      edge: {_fmt_edge(e)} | path_len={len(e.critical_path_pcs)}")
    return "\n".join(lines)

def format_summary_table(reports: Sequence[FileTimingReport]) -> str:
    hdr = f"{'FILE':<42s} {'L':>1s} {'STATUS':<7s} {'TPER':>6s} {'TMIN':>6s} {'MAX_RATE':>10s} {'SLACK':>7s} {'MAXSEG':>6s} {'NOTE'}"
    lines = [hdr, "-" * len(hdr)]
    for rep in reports:
        shown = False
        for lr in rep.lanes:
            if lr.status == "NO_AT":
                continue
            shown = True
            tper_s = str(lr.tper_used) if lr.tper_used is not None else "?"
            tmin_s = str(lr.tper_min) if lr.tper_min is not None else "n/a"
            sl_s = f"{lr.worst_slack:+d}" if lr.worst_slack is not None else "n/a"
            note = ""
            if lr.tper_range_error:
                note = "TPER>=32768"
            elif lr.positive_drift_cycle:
                note = "drift-cycle"
            elif lr.failing_edges:
                e, sl = lr.failing_edges[0]
                note = f"L{e.src_line}->L{e.dst_line} ({sl:+d})"
            elif lr.sync_violations:
                e, sl = lr.sync_violations[0]
                note = f"sync#{e.sync_arg} L{e.dst_line} ({sl:+d})"
            elif lr.wait_time_hazards:
                note = f"wait_time L{lr.wait_time_hazards[0].dst_line}"
            elif lr.has_open_wait:
                note = f"open_wait/loop ({len(lr.assumptions)})"
            elif lr.assumptions:
                note = f"fifo_assume ({len(lr.assumptions)})"
            lines.append(
                f"{rep.path:<42s} {lr.lane:>1d} {lr.status:<7s} {tper_s:>6s} {tmin_s:>6s} "
                f"{_fmt_hz(lr.max_tick_hz):>10s} {sl_s:>7s} {lr.max_seg_clks:>6d} {note}"
            )
        if not shown:
            continue
    return "\n".join(lines)

def _to_json_obj(reports: Sequence[FileTimingReport]) -> List[dict]:
    out = []
    for rep in reports:
        out.append({
            "path": rep.path,
            "clk_hz": rep.clk_hz,
            "overall_status": rep.overall_status,
            "lanes": [
                {
                    "lane": lr.lane,
                    "status": lr.status,
                    "tper_values": lr.tper_values,
                    "tper_used": lr.tper_used,
                    "tper_min": lr.tper_min,
                    "max_tick_hz": lr.max_tick_hz,
                    "worst_slack": lr.worst_slack,
                    "max_seg_clks": lr.max_seg_clks,
                    "positive_drift_cycle": lr.positive_drift_cycle,
                    "tper_range_error": lr.tper_range_error,
                    "has_open_wait": lr.has_open_wait,
                    "assumptions": lr.assumptions,
                    "notes": lr.notes,
                    "failing_edges": [
                        {
                            "src_line": e.src_line,
                            "dst_line": e.dst_line,
                            "cost_clks": e.cost_clks,
                            "slack": sl,
                        }
                        for e, sl in lr.failing_edges
                    ],
                    "sync_violations": [
                        {
                            "src_line": e.src_line,
                            "dst_line": e.dst_line,
                            "sync_arg": e.sync_arg,
                            "cost_clks": e.cost_clks,
                            "slack": sl,
                        }
                        for e, sl in lr.sync_violations
                    ],
                    "wait_time_hazards": [
                        {"src_line": e.src_line, "dst_line": e.dst_line}
                        for e in lr.wait_time_hazards
                    ],
                }
                for lr in rep.lanes
            ],
        })
    return out

def _collect_chio_files(paths: Sequence[Path]) -> List[Path]:
    files: List[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.chio")))
        else:
            files.append(p)
    return files

def run_cli(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="chio_timing",
        description="Static .at deadline / WCET timing checker for ChronIO .chio firmware",
    )
    parser.add_argument("paths", nargs="+", type=Path, help=".chio files or directories")
    parser.add_argument("--clk-mhz", type=float, default=60.0, help="Core clock in MHz (default: 60)")
    parser.add_argument("--tper", type=int, default=None, help="Override TPER value (clocks)")
    parser.add_argument("--verbose", action="store_true", help="Print all timed edges")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    files = _collect_chio_files(args.paths)
    reports: List[FileTimingReport] = []
    for f in files:
        reports.append(
            analyze_file(f, clk_hz=args.clk_mhz * 1e6, tper_override=args.tper)
        )

    if args.json:
        print(json.dumps(_to_json_obj(reports), indent=2))
    elif len(reports) == 1 or args.verbose:
        print("\n\n".join(format_report_detailed(r, verbose=args.verbose) for r in reports))
    else:
        print(format_summary_table(reports))

    return 1 if any(r.overall_status == "FAIL" for r in reports) else 0

if __name__ == "__main__":
    raise SystemExit(run_cli())
