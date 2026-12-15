#!/usr/bin/env python3
"""
ChronIO Single-Source-of-Truth ISA Code Generator (Step 2.2)
Reads isa.yaml and generates:
  1. hw/lib/chronio_isa.ml (OCaml types, constants & Hardcaml wire slicers)
  2. sw/chronio_isa.py     (Python ISA dictionaries & bit-field definitions)
  3. docs/ISA_REFERENCE.md (Auto-generated Markdown ISA reference manual)
"""
import re
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
ISA_YAML = ROOT / "isa.yaml"
OUT_OCAML = ROOT / "hw" / "lib" / "chronio_isa.ml"
OUT_PY = ROOT / "sw" / "chronio_isa.py"
OUT_DOC = ROOT / "docs" / "ISA_REFERENCE.md"


def norm_key(k) -> str:
    """In YAML 1.1, unquoted NULL is parsed as None and ON/OFF as True/False."""
    if k is None:
        return "NULL"
    if k is True:
        return "ON"
    if k is False:
        return "OFF"
    return str(k)


def norm_dict(d: dict) -> dict:
    return {norm_key(k): v for k, v in d.items()}


def parse_format_fields(fmt_str: str):
    """Parse 'cond[18:15] pin_sel[14:10] addr[9:0]' -> list of (name, msb, lsb, width)."""
    fields = []
    for token in fmt_str.strip().split():
        m = re.match(r"^([A-Za-z0-9_]+)\[(\d+)(?::(\d+))?\]$", token)
        if not m:
            continue
        name = m.group(1)
        msb = int(m.group(2))
        lsb = int(m.group(3)) if m.group(3) is not None else msb
        width = msb - lsb + 1
        fields.append((name, msb, lsb, width))
    return fields


def generate_ocaml(isa: dict) -> str:
    num_lanes = isa.get("meta", {}).get("num_lanes", 4)
    num_link_lanes = isa.get("meta", {}).get("num_link_lanes", 2)
    lines = [
        "(* ========================================================================== *)",
        "(* AUTO-GENERATED FROM isa.yaml BY scripts/gen_isa.py — DO NOT EDIT MANUALLY  *)",
        "(* ========================================================================== *)",
        "open Base",
        "open Hardcaml",
        "",
        "let instr_width    = 32",
        "let data_width     = 16",
        "let pc_width       = 10",
        f"let num_lanes      = {num_lanes}",
        f"let num_link_lanes = {num_link_lanes}",
        "",
        "(* --- Common 32-Bit Instruction Word Bit Slices (Hardcaml Signal) --- *)",
        "module Slice = struct",
        "  open Signal",
        "  let opcode  i = select i 31 27",
        "  let delay   i = select i 26 22",
        "  let sideset i = select i 21 19",
        "  let operand i = select i 18 0",
        "",
        "  (* Shared bit positions across OUT, IN, SET, XCHG *)",
        "  let at_bit  i = bit i 18",
        "  let cnt4    i = select i 11 8",
        "  let ser_bit i = bit i 5",
        "end",
        "",
    ]

    def emit_enum_module(mod_name: str, bit_width: int, section_key: str):
        items = norm_dict(isa[section_key])
        lines.append(f"module {mod_name} = struct")
        lines.append(f"  let width = {bit_width}")
        lines.append("  type t =")
        for k, info in items.items():
            desc = info.get("desc", "")
            lines.append(f"    | {k:<10} (* 0x{info['val']:02X}: {desc} *)")
        lines.append("  [@@deriving sexp_of, compare, equal, enumerate]")
        lines.append("")
        lines.append("  let to_int = function")
        for k, info in items.items():
            lines.append(f"    | {k:<10} -> 0x{info['val']:02X}")
        lines.append("")
        lines.append("  let to_signal t = Signal.of_int ~width (to_int t)")
        lines.append("end")
        lines.append("")

    emit_enum_module("Opcode", 5, "opcodes")
    emit_enum_module("Sys_op", 4, "sys_ops")
    emit_enum_module("Cond", 4, "cond_codes")
    emit_enum_module("Wait_mode", 3, "wait_modes")
    emit_enum_module("Mov_op", 2, "mov_ops")
    emit_enum_module("Bit_op", 2, "bit_ops")
    emit_enum_module("Out_dst", 4, "out_dsts")
    emit_enum_module("Out_op", 2, "out_ops")
    emit_enum_module("In_src", 4, "in_srcs")
    emit_enum_module("In_op", 2, "in_ops")
    emit_enum_module("Link_op", 4, "link_ops")
    emit_enum_module("Alu_op", 4, "alu_ops")
    emit_enum_module("Host_cmd", 8, "host_spi_cmds")

    # SFR addresses (expand R0_R7 span: 8 into R0..R5, X, Y)
    lines.append("module Sfr = struct")
    lines.append("  let width = 5")
    lines.append("  type t =")
    sfr_list = [
        ("R0", 0x00, "GPR 0"),
        ("R1", 0x01, "GPR 1"),
        ("R2", 0x02, "GPR 2"),
        ("R3", 0x03, "GPR 3"),
        ("R4", 0x04, "GPR 4"),
        ("R5", 0x05, "GPR 5"),
        ("X",  0x06, "GPR 6 / Loop counter X"),
        ("Y",  0x07, "GPR 7 / Loop counter Y"),
    ]
    for k, info in norm_dict(isa["sfrs"]).items():
        if k == "R0_R7":
            continue
        sfr_list.append((k, info["val"], info.get("desc", "")))

    for name, val, desc in sfr_list:
        lines.append(f"    | {name:<10} (* 0x{val:02X}: {desc} *)")
    lines.append("  [@@deriving sexp_of, compare, equal, enumerate]")
    lines.append("")
    lines.append("  let to_int = function")
    for name, val, _ in sfr_list:
        lines.append(f"    | {name:<10} -> 0x{val:02X}")
    lines.append("")
    lines.append("  let gpr_index = function")
    for idx, (name, _, _) in enumerate(sfr_list[:8]):
        lines.append(f"    | {name:<10} -> {idx}")
    lines.append("    | _ -> failwith \"Target register is an SFR, not a 3-bit GPR (R0..R5, X, Y)\"")
    lines.append("")
    lines.append("  let to_signal t = Signal.of_int ~width (to_int t)")
    lines.append("end")
    lines.append("")

    # Bit-packing helper for 32-bit instructions in OCaml
    lines.extend([
        "(* Encode 4-bit count field (1..16 where 0 encodes 16) *)",
        "let encode_cnt4 (n : int) : int =",
        "  assert (n >= 1 && n <= 16);",
        "  if n = 16 then 0 else n",
        "",
        "(* Pack a 32-bit ChronIO instruction word from opcode, delay, sideset, operand *)",
        "let pack_instr ~(opcode : Opcode.t) ?(delay = 0) ?(sideset = 0) (operand : int) : int =",
        "  assert (delay >= 0 && delay < 32);",
        "  assert (sideset >= 0 && sideset < 8);",
        "  assert (operand >= 0 && operand < (1 lsl 19));",
        "  ((Opcode.to_int opcode) lsl 27)",
        "  lor (delay lsl 22)",
        "  lor (sideset lsl 19)",
        "  lor (operand land 0x7FFFF)",
        "",
    ])
    return "\n".join(lines)


def generate_python(isa: dict) -> str:
    num_lanes = isa.get("meta", {}).get("num_lanes", 4)
    num_link_lanes = isa.get("meta", {}).get("num_link_lanes", 2)
    sfr_map = {
        "R0": 0x00, "R1": 0x01, "R2": 0x02, "R3": 0x03,
        "R4": 0x04, "R5": 0x05, "R6": 0x06, "R7": 0x07,
        "X":  0x06, "Y":  0x07,
    }
    for k, info in norm_dict(isa["sfrs"]).items():
        if k != "R0_R7":
            sfr_map[k] = info["val"]

    opcodes = {k: v["val"] for k, v in norm_dict(isa["opcodes"]).items()}
    opcode_fields = {k: parse_format_fields(v["format"]) for k, v in norm_dict(isa["opcodes"]).items()}
    sys_ops = {k: v["val"] for k, v in norm_dict(isa["sys_ops"]).items()}
    cond_codes = {k: v["val"] for k, v in norm_dict(isa["cond_codes"]).items()}
    wait_modes = {k: v["val"] for k, v in norm_dict(isa["wait_modes"]).items()}
    mov_ops = {k: v["val"] for k, v in norm_dict(isa["mov_ops"]).items()}
    bit_ops = {k: v["val"] for k, v in norm_dict(isa["bit_ops"]).items()}
    out_dsts = {k: v["val"] for k, v in norm_dict(isa["out_dsts"]).items()}
    out_ops = {k: v["val"] for k, v in norm_dict(isa["out_ops"]).items()}
    in_srcs = {k: v["val"] for k, v in norm_dict(isa["in_srcs"]).items()}
    in_ops = {k: v["val"] for k, v in norm_dict(isa["in_ops"]).items()}
    link_ops = {k: v["val"] for k, v in norm_dict(isa["link_ops"]).items()}
    alu_ops = {k: v["val"] for k, v in norm_dict(isa["alu_ops"]).items()}
    host_spi_cmds = {k: v["val"] for k, v in norm_dict(isa["host_spi_cmds"]).items()}

    return f'''"""
AUTO-GENERATED FROM isa.yaml BY scripts/gen_isa.py — DO NOT EDIT MANUALLY
"""

INSTR_WIDTH = 32
DATA_WIDTH = 16
PC_WIDTH = 10
NUM_LANES = {num_lanes}
NUM_LINK_LANES = {num_link_lanes}

OPCODES = {opcodes!r}
OPCODE_NAMES = {{v: k for k, v in OPCODES.items()}}
OPCODE_FIELDS = {opcode_fields!r}

SYS_OPS = {sys_ops!r}
COND_CODES = {cond_codes!r}
WAIT_MODES = {wait_modes!r}
MOV_OPS = {mov_ops!r}
BIT_OPS = {bit_ops!r}
OUT_DSTS = {out_dsts!r}
OUT_OPS = {out_ops!r}
IN_SRCS = {in_srcs!r}
IN_OPS = {in_ops!r}
LINK_OPS = {link_ops!r}
ALU_OPS = {alu_ops!r}
HOST_SPI_CMDS = {host_spi_cmds!r}
SFRS = {sfr_map!r}
LINK_SFRS = ('CRCL', 'CRCH', 'POLYL', 'POLYH', 'SERDIV', 'SERCFG', 'LCCFG', 'CRCCHKL', 'CRCCHKH')


def encode_cnt4(n: int) -> int:
    """Encode 4-bit count field (1..16 where 0 encodes 16)."""
    assert 1 <= n <= 16
    return 0 if n == 16 else n


def pack_instr(opcode: int, operand: int, delay: int = 0, sideset: int = 0) -> int:
    """Pack a 32-bit ChronIO instruction word."""
    assert 0 <= opcode < 32
    assert 0 <= delay < 32
    assert 0 <= sideset < 8
    assert 0 <= operand < (1 << 19)
    return ((opcode & 0x1F) << 27) | ((delay & 0x1F) << 22) | ((sideset & 0x7) << 19) | (operand & 0x7FFFF)


def unpack_instr(word: int) -> dict:
    """Unpack top-level fields of a 32-bit ChronIO instruction word."""
    return {{
        "opcode": (word >> 27) & 0x1F,
        "delay": (word >> 22) & 0x1F,
        "sideset": (word >> 19) & 0x7,
        "operand": word & 0x7FFFF,
    }}
'''


def generate_markdown(isa: dict) -> str:
    max_op = max(v["val"] for v in norm_dict(isa["opcodes"]).values())
    lines = [
        f"# {isa['meta']['name']} v{isa['meta']['version']} — ISA Reference Manual",
        "",
        "> **Auto-generated from `isa.yaml` by `scripts/gen_isa.py`.**",
        "",
        "## 1. 32-Bit Fixed Instruction Word Format",
        "```text",
        " 31   27 26   22 21  19 18                                  0",
        "+-------+-------+------+-------------------------------------+",
        "|OPCODE | DELAY |  SS  |            OPERAND (19b)            |",
        "+-------+-------+------+-------------------------------------+",
        "   5b      5b      3b                   19b",
        "```",
        "",
        f"## 2. Opcode Table (`0x00` – `0x{max_op:02X}`)",
        "| Hex | Mnemonic | Operand Format `[18:0]` | Description |",
        "|---|---|---|---|",
    ]
    for k, info in norm_dict(isa["opcodes"]).items():
        lines.append(f"| `0x{info['val']:02X}` | **{k}** | `{info['format']}` | {info.get('desc', '')} |")

    lines.extend([
        "",
        "## 3. Special Function Registers (`0x00` – `0x1F`)",
        "| Hex | Register | Access | Description |",
        "|---|---|---|---|",
    ])
    for k, info in norm_dict(isa["sfrs"]).items():
        lines.append(f"| `0x{info['val']:02X}` | **{k}** | `{info['access']}` | {info.get('desc', '')} |")

    lines.extend([
        "",
        "## 4. Branch Condition Codes (`0x0` – `0xF`)",
        "| Hex | Condition | Description |",
        "|---|---|---|",
    ])
    for k, info in norm_dict(isa["cond_codes"]).items():
        lines.append(f"| `0x{info['val']:01X}` | **{k}** | {info.get('desc', '')} |")

    lines.extend([
        "",
        "## 5. ALU Operations (`0x0` – `0xF`)",
        "| Hex | Operation | Description |",
        "|---|---|---|",
    ])
    for k, info in norm_dict(isa["alu_ops"]).items():
        lines.append(f"| `0x{info['val']:01X}` | **{k}** | {info.get('desc', '')} |")

    if "deterministic_fallbacks" in isa:
        lines.extend([
            "",
            "## 6. Deterministic Fallbacks & Non-Link Lanes",
            "| Category | Rule | Behavior |",
            "|---|---|---|",
        ])
        for cat, rules in norm_dict(isa["deterministic_fallbacks"]).items():
            for rule, desc in norm_dict(rules).items():
                lines.append(f"| `{cat}` | **{rule}** | {desc} |")

    return "\n".join(lines) + "\n"


def main():
    isa = yaml.safe_load(ISA_YAML.read_text(encoding="utf-8"))
    OUT_OCAML.parent.mkdir(parents=True, exist_ok=True)
    OUT_PY.parent.mkdir(parents=True, exist_ok=True)
    OUT_DOC.parent.mkdir(parents=True, exist_ok=True)

    OUT_OCAML.write_text(generate_ocaml(isa), encoding="utf-8")
    OUT_PY.write_text(generate_python(isa), encoding="utf-8")
    OUT_DOC.write_text(generate_markdown(isa), encoding="utf-8")

    print(f"[OK] Generated {OUT_OCAML.relative_to(ROOT)}")
    print(f"[OK] Generated {OUT_PY.relative_to(ROOT)}")
    print(f"[OK] Generated {OUT_DOC.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
