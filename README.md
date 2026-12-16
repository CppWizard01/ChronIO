![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# ChronIO

**ChronIO** is a 4-lane barrel time-division-multiplexed (TDM) software-defined protocol emulator ASIC written in **Hardcaml (OCaml)**, targeting the **IHP 130nm SG13CMOS5L** process (`8x4` Tiny Tapeout tiles + 4 KB `1024x32` SRAM macro `RM_IHPSG13_1P_1024x32_c2_bm_bist`) at **60 MHz**.

- [Tiny Tapeout Datasheet](docs/info.md)
- [ISA Reference Manual](docs/ISA_REFERENCE.md)

## Architecture Highlights

- **4-Stage Hazard-Free Barrel Pipeline (`F1 -> F2 -> ID -> EX`):** Executes 4 independent protocol lanes at 15 MIPS per lane (60 MHz core clock) with zero data hazards, zero forwarding muxes, and provable cross-lane timing non-interference.
- **Shared 4 KB (`1024x32`) Hard SRAM Macro:** All 4 lanes share a single `RM_IHPSG13_1P_1024x32_c2_bm_bist` instruction memory, loaded by a host MCU over a 4-wire SPI target (`READ_ID`, `WRITE_IMEM`, `READ_IMEM`, `LANE_CTRL`, `PUSH_TX_FIFO`, `POP_RX_FIFO`, `READ_STATUS`).
- **Cycle-Exact Timed I/O Ports (`.AT`):** Absolute timestamp comparison (`TCMP` / `TIME`) with automatic `TCMP += TPER` stepping, edge timestamp capture (`TSTAMP`), and a sticky deadline-miss flag (`STATUS.LATE`) eliminate cumulative drift (`16.67 ns` edge resolution at 60 MHz).
- **Unified LUT Line Codec & CRC (`Lanes 0–1`):** Orthogonal 4-state, 2-phase TX LUT + 8-bit RX truth table (`LINK LC_LUT`, reset default NRZ), generic `1..7` run-length bit stuffer (`LCCFG`), DPLL clock recovery, and generic 16/32-bit reflected LFSR CRC (`CRCCHKL`/`CRCCHKH`) with zero hardcoded protocol modes.
- **Single-Source ISA:** `isa.yaml` + `scripts/gen_isa.py` generate [chronio_isa.ml](hw/lib/chronio_isa.ml), [chronio_isa.py](sw/chronio_isa.py), and [docs/ISA_REFERENCE.md](docs/ISA_REFERENCE.md) from one specification.

> Inspired by the Raspberry Pi RP2040 PIO state-machine model, extending it with 4-lane TDM barrel execution over a shared 4 KB SRAM macro, absolute `.AT`/`TSTAMP` cycle scheduling, programmable 2-phase LUT line coding + run-length stuffing, and generic 32-bit CRC hardware.

## Repository Layout

- `hw/` — Hardcaml RTL modules (`hw/lib/`), Verilog emitter (`hw/bin/emit.ml`), and module cocotb testbenches (`hw/tb/`).
- `sw/` — Python two-pass assembler DSL (`sw/asm.py`), generated ISA definitions (`sw/chronio_isa.py`), and cycle-accurate ISS (`sw/chronio_iss.py`).
- `src/` — Generated RTL (`src/project.v`), SRAM blackbox (`src/sram_bb.v`), and LibreLane PnR configuration (`src/config.json`, `src/pdn_cfg.tcl`).
- `test/` — Top-level Tiny Tapeout cocotb testbench (`test/test.py`) and ISS protocol regression suite (`test/test_protocols.py`).
- `isa.yaml` & `scripts/gen_isa.py` — Single source of truth for the 32-bit instruction set and SFR map.

## Build & Verification

```bash
# Regenerate ISA artifacts after editing isa.yaml
python3 scripts/gen_isa.py

# Emit Verilog from Hardcaml
dune exec --root hw bin/emit.exe -- top > src/project.v

# Lint, module testbenches, top-level testbench, and protocol tests
verilator --lint-only -Wall -Wno-DECLFILENAME src/project.v src/sram_bb.v
make -C hw/tb TEST=alu
make -C hw/tb TEST=decode
make -C hw/tb TEST=jump
make -C hw/tb TEST=crc
make -C test
pytest -v test/test_protocols.py
```
