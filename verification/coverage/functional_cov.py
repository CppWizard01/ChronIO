from __future__ import annotations

import atexit
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import DefaultDict, Dict, List, Optional, Sequence, Set, Tuple

from sw.chronio_isa import (
    ALU_OPS,
    BIT_OPS,
    COND_CODES,
    HOST_SPI_CMDS,
    LINK_OPS,
    MOV_OPS,
    OPCODE_FIELDS,
    OPCODE_NAMES,
    OPCODES,
    WAIT_MODES,
    unpack_instr,
)

EXPECTED_BINS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "tier1_isa": {
        "opcodes": tuple(OPCODES),
        "alu_ops": tuple(ALU_OPS),
        "bit_ops": tuple(BIT_OPS),
        "mov_ops": tuple(MOV_OPS),
        "conds": tuple(COND_CODES),
        "wait_modes": tuple(WAIT_MODES),
        "link_ops": tuple(LINK_OPS),
        "host_cmds": tuple(HOST_SPI_CMDS),
        "lanes": ("L0", "L1", "L2", "L3"),
    },
    "tier2_corners": {
        "corners": (
            "shift_cnt_1", "shift_cnt_16", "out_inv", "in_inv", "autopull",
            "autopush", "at_io", "ser_io", "loop_fixed", "loop_x",
            "late_0", "late_1", "tmo_0", "tmo_1", "time_wrap",
            "call_depth_4", "push_other", "cs_abort", "ena_reset", "nonlink_nop",
        ),
    },
    "tier3_crosses": {
        "crosses": (
            "push_other_x_host_spi",
            "stream_x_crc_auto_x_manchester",
            "stream_x_crc_auto_x_can5",
            "stream_x_crc_auto_x_usb6",
            "wait_x_tmo0",
            "wait_x_tmo1",
            "wait_x_sync_tcmp",
            "nonlink_x_ser_nop",
            "concurrent_4lane_x_late0",
        ),
    },
}


def _reverse(table: Dict[str, int]) -> Dict[int, str]:
    return {value: name for name, value in table.items()}


# opcode -> (field to decode, coverage group, value -> bin name)
_NAMED_FIELDS = {
    "ALU": ("fn", "alu_ops", _reverse(ALU_OPS)),
    "BIT": ("fn", "bit_ops", _reverse(BIT_OPS)),
    "MOV": ("op", "mov_ops", _reverse(MOV_OPS)),
    "JMP": ("cond", "conds", _reverse(COND_CODES)),
    "WAIT": ("mode", "wait_modes", _reverse(WAIT_MODES)),
    "LINK": ("fn", "link_ops", _reverse(LINK_OPS)),
}
_HOST_NAMES = _reverse(HOST_SPI_CMDS)

# Corner tables for the shift / IO instructions
_SHIFT_CNT_BINS = {1: "shift_cnt_1", 0: "shift_cnt_16"}  # cnt 0 encodes 16
_SHIFT_IO_BINS = {
    "OUT": {1: "autopull", 2: "out_inv"},
    "IN": {1: "autopush", 2: "in_inv"},
}
_AT_OPS = {"OUT", "IN", "SET", "XCHG"}
_SER_OPS = {"OUT", "IN", "XCHG"}

_OUT_PATH_STR = os.environ.get("FUNC_COV_OUT", "").strip()
_ENABLED = bool(_OUT_PATH_STR)
_HITS: DefaultDict[str, Counter] = defaultdict(Counter)
_SEEN_IMEM: Set[Tuple[int, ...]] = set()


def _hit(group: str, name: Optional[str], count: int = 1) -> None:
    if _ENABLED and name:
        _HITS[group][name] += count


def _field(op: str, operand: int, field_name: str) -> int:
    for name, _msb, lsb, width in OPCODE_FIELDS[op]:
        if name == field_name:
            return (operand >> lsb) & ((1 << width) - 1)
    return 0


def _record_instr(op: str, operand: int) -> None:
    _hit("opcodes", op)

    if op in _NAMED_FIELDS:
        field_name, group, names = _NAMED_FIELDS[op]
        _hit(group, names.get(_field(op, operand, field_name)))

    if op in _SHIFT_IO_BINS:
        _hit("corners", _SHIFT_CNT_BINS.get(_field(op, operand, "cnt")))
        _hit("corners", _SHIFT_IO_BINS[op].get(_field(op, operand, "op")))
    if op in _AT_OPS and _field(op, operand, "at"):
        _hit("corners", "at_io")
    if op in _SER_OPS and _field(op, operand, "ser"):
        _hit("corners", "ser_io")

    if op == "WAIT" and _field(op, operand, "sync_tcmp"):
        _hit("crosses", "wait_x_sync_tcmp")
    elif op == "LOOP":
        _hit("corners", "loop_x" if _field(op, operand, "use_X") else "loop_fixed")
    elif op == "PUSH" and _field(op, operand, "other"):
        _hit("corners", "push_other")


def record_imem(words: Sequence[int]) -> None:
    """Decode 32-bit IMEM words into ISA and corner bins (once per unique program)."""
    if not _ENABLED or not words:
        return
    key = tuple(int(w) & 0xFFFFFFFF for w in words)
    if key in _SEEN_IMEM:
        return
    _SEEN_IMEM.add(key)

    for word in key:
        instr = unpack_instr(word)
        op = OPCODE_NAMES.get(instr["opcode"])
        if op:
            _record_instr(op, instr["operand"])


def record_host_cmd(cmd_byte: int) -> None:
    _hit("host_cmds", _HOST_NAMES.get(int(cmd_byte) & 0xFF))


def record_lane(lane: int) -> None:
    _hit("lanes", f"L{int(lane) & 0x3}")


def record_corner(name: str) -> None:
    _hit("corners", name)


def record_cross(name: str) -> None:
    _hit("crosses", name)


def flush() -> None:
    if not _ENABLED:
        return
    out_path = Path(_OUT_PATH_STR)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(_HITS, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if _ENABLED:
    atexit.register(flush)


def _read_hits(path: Optional[Path]) -> Dict[str, Dict[str, int]]:
    if path and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _merge_dicts(a: Dict[str, Dict[str, int]], b: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, int]]:
    return {g: dict(Counter(a.get(g, {})) + Counter(b.get(g, {}))) for g in set(a) | set(b)}


def _group_stats(hits: Dict[str, Dict[str, int]], group: str, bins: Sequence[str]) -> Tuple[int, List[str]]:
    counts = hits.get(group, {})
    missed = [b for b in bins if not counts.get(b)]
    return len(bins) - len(missed), missed


def load_and_merge(directed_json: Optional[Path], crv_json: Optional[Path]) -> Dict[str, object]:
    """Load Directed and CRV JSON coverage files and compute per-tier & merged stats."""
    sources = {"dir": _read_hits(directed_json), "crv": _read_hits(crv_json)}
    sources["merged"] = _merge_dicts(sources["dir"], sources["crv"])

    rows = []
    totals = {name: [0, 0] for name in sources}
    for tier, groups in EXPECTED_BINS.items():
        for group, bins in groups.items():
            row = {"tier": tier, "group": group, "total": len(bins)}
            for name, hits in sources.items():
                n_hit, missed = _group_stats(hits, group, bins)
                row[f"{name}_hit"] = n_hit
                totals[name][0] += n_hit
                totals[name][1] += len(bins)
            row["missed"] = missed  # from "merged", the last source
            rows.append(row)
    return {"rows": rows, "totals": totals}