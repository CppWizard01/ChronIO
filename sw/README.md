# Software Toolchain & Firmware (`sw/`)

Assembler, static timing checker, cycle-accurate Instruction Set Simulator (ISS), and the `.chio` protocol firmware library.

## Contents

- `chio.py` — Structured `.chio` assembler, disassembler, static checker, and CLI (`python3 -m sw.chio`).
- `chio_timing.py` — Static `.at` worst-case execution time (WCET) and deadline checker (`chio timing`).
- `chronio_iss.py` — Cycle-accurate Python Instruction Set Simulator used as the golden reference for CRV and protocol regression.
- `chronio_isa.py` — Auto-generated ISA constants and bit-field tables (from [`isa.yaml`](../isa.yaml) via [`scripts/gen_isa.py`](../scripts/gen_isa.py)).
- `asm.py` — Legacy low-level assembler retained for reference.
- `protocols/` — 62 standalone `.chio` protocol files organized by family (`serial/`, `network/`, `debug/`, `pulse/`, `audio/`, `devices/`), plus `concurrent.chio` (63 files total; see [`sw/protocols/README.md`](protocols/README.md)).

## How to Run

```bash
python3 -m sw.chio check sw/protocols/serial/uart.chio
python3 -m sw.chio assemble sw/protocols/serial/uart.chio --list
python3 -m sw.chio timing sw/protocols verification/drand/programs
pytest -q test/test_chio.py test/test_chio_timing.py test/test_protocols.py
```

## Links Onward

- `.chio` language reference: [`docs/CHIO_LANGUAGE.md`](../docs/CHIO_LANGUAGE.md)
- Worked protocol tutorial: [`docs/PROGRAMMING_GUIDE.md`](../docs/PROGRAMMING_GUIDE.md)
- Static timing checker guide: [`docs/TIMING_CHECKER.md`](../docs/TIMING_CHECKER.md)
- Full 67-protocol catalog: [`docs/PROTOCOLS.md`](../docs/PROTOCOLS.md)
