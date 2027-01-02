# ChronIO Documentation

This directory holds the canonical reference guides for ChronIO. Each topic is documented in one place and linked from the rest of the repository.

## Guides

| Document | Contents |
| :--- | :--- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 4-lane barrel pipeline, shared 4 KB SRAM, `.AT` timed I/O, link-lane codec/CRC, Host SPI, and GPIO matrix |
| [`ISA_REFERENCE.md`](ISA_REFERENCE.md) | Auto-generated 32-bit ISA, opcode table, SFR map, branch conditions, and ALU operations (from [`isa.yaml`](../isa.yaml)) |
| [`CHIO_LANGUAGE.md`](CHIO_LANGUAGE.md) | `.chio` structured assembly syntax, directives, modifiers, and static checks |
| [`PROGRAMMING_GUIDE.md`](PROGRAMMING_GUIDE.md) | Worked end-to-end tutorial: adding, timing-checking, and verifying a new protocol |
| [`TIMING_CHECKER.md`](TIMING_CHECKER.md) | Static `.at` worst-case execution time (WCET) analyzer (`sw/chio_timing.py`) and full protocol sweep |
| [`RESULTS.md`](RESULTS.md) | Auto-generated 67-protocol verification results table (from `make verify`) |
| [`PROTOCOLS.md`](PROTOCOLS.md) | Complete 67-protocol catalog, 6 family directories, `sigrok-cli` vs. reference decoders, blind trial, and caveats |
| [`VERIFICATION.md`](VERIFICATION.md) | Pointer to canonical [`verification/README.md`](../verification/README.md), formal proofs, and blind trial |
| [`PHYSICAL_DESIGN.md`](PHYSICAL_DESIGN.md) | IHP 130 nm SG13CMOS5L physical implementation, multi-corner static timing, DRC/LVS, power, and caveats |
| [`BUGS_FOUND.md`](BUGS_FOUND.md) | Log of RTL, firmware, and testbench defects caught during verification |
| [`info.md`](info.md) | Tiny Tapeout datasheet (used directly by the Tiny Tapeout documentation build) |

## Block Diagrams (`docs/diagrams/`)

Rendered architecture diagrams for the top-level core, barrel pipeline, and leaf hardware blocks live in `docs/diagrams/` and are embedded in [`ARCHITECTURE.md`](ARCHITECTURE.md).
