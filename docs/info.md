<!---
This file is used to generate your project datasheet.
-->

## How it works

**ChronIO** is a 4-lane barrel time-division-multiplexed (TDM) software-defined protocol emulator ASIC designed for the Jane Street × Tiny Tapeout competition on the IHP 130nm SG13CMOS5L process (`8x4` tile allocation).

Key architectural highlights:
- **Shared 4 KB (`1024x32`) IHP Hard SRAM Macro (`RM_IHPSG13_1P_1024x32_c2_bm_bist`)** storing up to 1,024 32-bit fixed-width instructions shared across 4 concurrent protocol lanes.
- **4-Stage Hazard-Free Barrel Pipeline** executing 4 independent hardware threads at 15 MIPS per lane (60 MHz core clock) with provable cross-lane timing non-interference.
- **Cycle-Exact Timed I/O Ports (`.AT`)** with hardware `TCMP += TPER` auto-stepping and edge timestamp capture (`TSTAMP`) providing 16.67 ns edge placement resolution.
- **Programmable Bitstream Conditioning Pipeline** on link lanes (Lanes 0–1): serial bit-streaming (`.SER`) with a programmable 4-state, 2-phase TX LUT and 8-bit RX truth table (`LINK LC_LUT`, reset default NRZ), generic `1..7` run-length bit stuffer (`stuff_len` / `stuff_same`), edge-locking DPLL clock recovery, and a universal 16/32-bit reflected LFSR CRC engine (`POLYL`/`POLYH`, `CRCCHKL`/`CRCCHKH`).

## How to test

1. **RTL & Formal Verification:** Run `pytest test/test_protocols.py` for Python ISS protocol tests, `make formal` for SymbiYosys proofs on the leaf blocks and `lane_isolation`, `make protocols-sim` for protocol simulation, and `make -C test` (with `GATES=yes` for gate-level simulation) for top-level `tt_um_chronio` verification against the behavioral IHP SRAM model.
2. **Silicon / Host Bring-Up:** Issue 4-wire SPI Mode 0 commands over `ui_in[2:0]` (`SCK`, `CS_n`, `MOSI`) and `uo_out[0]` (`MISO`): `READ_ID` (`0x00`, returns `"ChronIO\0"`), `WRITE_IMEM` (`0x01`), `READ_IMEM` (`0x02`), `LANE_CTRL` (`0x03`), `PUSH_TX_FIFO` (`0x04`), `POP_RX_FIFO` (`0x05`), and `READ_STATUS` (`0x06`). All 4 lanes boot halted after reset so the host MCU can load firmware safely before enabling them.

## External hardware

Controlled by the onboard RP2350 microcontroller over a 4-wire Host SPI interface (`ui_in[2:0]` and `uo_out[0]`). External protocol targets connect via the remaining digital I/O pins and Pmod headers.
