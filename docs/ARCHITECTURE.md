# ChronIO Architecture

ChronIO (`tt_um_chronio`) is a 4-lane software-defined protocol emulator Application-Specific Integrated Circuit (ASIC) written in Hardcaml (OCaml) and targeting the IHP 130 nm SG13CMOS5L process at **60 MHz**. Instead of hardcoding fixed UART, SPI, I2C, USB, or Ethernet peripherals, four programmable hardware lanes execute 32-bit instructions from a shared 4 KB instruction memory to synthesize and sample arbitrary digital wire protocols.

## Top-Level System Organization

![ChronIO core overview block diagram](diagrams/core_overview.png)
*Top-level internal organization of `tt_um_chronio`: Pins & Serial Interface (`OSR/ISR` shifters x4, `Line Codec` x2, `CRC` x2), Timing/Event/Pin Control (`Global Timebase`, `Wait Units` x4, `Timebase Ports` x4, `Pin Out/Dir Regs` x4), and Host Interface & Core Execution (`HOST I/F`, `Pipeline`, `Ctx` x4, `Tx/Rx FIFOs` x4).*

### Top-Level Pin Allocation

Defined in [`info.yaml`](../info.yaml) and enforced in [`hw/lib/gpio_ctrl.ml`](../hw/lib/gpio_ctrl.ml):

- **Host SPI & IRQ (reserved):** `ui_in[0]` = `HOST_SCK`, `ui_in[1]` = `HOST_CS_N`, `ui_in[2]` = `HOST_MOSI`, `uo_out[0]` = `HOST_MISO`, `uo_out[1]` = `HOST_IRQ`.
- **Protocol Inputs:** `ui_in[7:3]` (plus `ui_in[2:0]` readable as general inputs when not used by Host SPI) and `uio_in[7:0]`.
- **Protocol Outputs:** `uo_out[7:2]` (dedicated outputs) and `uio_out[7:0]` / `uio_oe[7:0]` (8 bidirectional pins with per-pin push-pull or open-drain control).

Reset (`rst = ~rst_n | ~ena`) passes through a 2-flip-flop synchronizer in [`hw/lib/tt_um_chronio.ml`](../hw/lib/tt_um_chronio.ml). All four lanes boot halted (`en = 0`) so the host microcontroller can load instruction memory before starting execution.

## 4-Stage Hazard-Free Barrel Pipeline

ChronIO uses a **time-division-multiplexed (TDM) barrel pipeline** with four stages:

1. **F1 (Fetch 1):** Selects the active lane (`f1_lane`, rotating `0 -> 1 -> 2 -> 3 -> 0` every clock) and drives its Program Counter (`PC`) onto the single-port 4 KB SRAM address bus.
2. **F2 (Fetch 2):** Captures the 32-bit instruction word returning from the synchronous 1-cycle-latency SRAM macro.
3. **ID (Instruction Decode):** Decodes the 32-bit instruction ([`hw/lib/decode.ml`](../hw/lib/decode.ml)) and reads the lane's General-Purpose Registers (`R0`–`R7`, where `R6 = X`, `R7 = Y`) and Special Function Registers (SFRs).
4. **EX (Execute & Commit):** Executes Arithmetic Logic Unit (ALU), shift, timed I/O, FIFO, branch, or link-lane operations, updates the lane's architectural state (`ctx`, `regfile`, `shift`, `timebase`), and commits `PC`.

```text
Clock cycle:   t+0     t+1     t+2     t+3     t+4     t+5
F1 (SRAM addr) Lane 0  Lane 1  Lane 2  Lane 3  Lane 0  Lane 1
F2 (SRAM data) Lane 3  Lane 0  Lane 1  Lane 2  Lane 3  Lane 0
ID (Decode)    Lane 2  Lane 3  Lane 0  Lane 1  Lane 2  Lane 3
EX (Execute)   Lane 1  Lane 2  Lane 3  Lane 0  Lane 1  Lane 2
```

![ChronIO 4-stage barrel pipeline diagram](diagrams/barrel_pipeline.png)
*Four-stage barrel TDM schedule: each lane visits EX once every 4 clock cycles (15 MIPS per lane at 60 MHz).*

**Why barrel TDM matters:**
- **Zero data or control hazards:** A lane completes `EX` before its next `F1` fetch begins. No forwarding multiplexers, branch predictors, or pipeline flush logic are needed, and `JMP`/`CALL`/`RET`/hardware `LOOP` wrap incur **0 penalty cycles**.
- **Deterministic per-lane throughput:** Every non-stalled instruction with inline `[delay]` `d` (`0..31`) takes exactly `4 * (1 + d)` system clocks.
- **Single-port SRAM sharing:** All four lanes share one `1024 x 32` hard SRAM macro (`RM_IHPSG13_1P_1024x32_c2_bm_bist`) without arbitration stalls between lanes. Host SPI instruction writes/reads steal an `F1` cycle only when the host explicitly issues `WRITE_IMEM` or `READ_IMEM`.
- **Cross-lane isolation:** Each lane has its own context, register bank, 4-deep hardware call stack, TX/RX FIFOs (8-deep on Lanes 0–1, 4-deep on Lanes 2–3), shift registers, and timebase. Formal proofs in [`verification/formal/`](../verification/formal/README.md) prove unbounded state isolation for `regfile`, `ctx`, and `gpio_ctrl` (see [`VERIFICATION.md`](VERIFICATION.md) for the exact scope).

## Shared 4 KB Instruction SRAM

All four lanes execute out of a single `1024 x 32` (4 KB) single-port IHP hard SRAM macro ([`hw/lib/sram.ml`](../hw/lib/sram.ml), [`src/sram_bb.v`](../src/sram_bb.v)). The `.chio` assembler relocates each `.lane` section sequentially into the 1,024-word address space and records each lane's start `PC`, which the host writes via `LANE_CTRL` before enabling the lanes.

![Shared 1024x32 single-port SRAM wrapper diagram](diagrams/sram.png)
*Single-port `1024 x 32` SRAM wrapper (`sram.ml`) gating `MEN` with reset and multiplexing read/write enables (`REN`/`WEN`).*

## Cycle-Exact Timed I/O (`.AT` and `TSTAMP`)

Software delay loops accumulate drift whenever a branch or FIFO check takes an extra cycle. ChronIO solves this in [`hw/lib/timebase.ml`](../hw/lib/timebase.ml) with a global 16-bit free-running cycle counter (`TIME`, incrementing every 60 MHz clock = `16.67 ns`) and three per-lane registers:

- **`TPER`:** Tick period in 60 MHz clocks.
- **`TCMP`:** Target absolute timestamp for the next `.at` instruction.
- **`TSTAMP`:** Hardware-captured `TIME` latched on the exact clock a `WAIT` wake condition becomes true.

When an instruction with the `.at` modifier (`out.at`, `in.at`, `set.at`, `xchg.at`) reaches `EX`:
- **Non-blocking outputs (`set.at`, `out.at`):** Enqueued into a 1-deep pending buffer (`pend_vld`) if `TCMP` is still in the future. The hardware fires the pin update on the exact clock `TIME == TCMP` and automatically advances `TCMP <= TCMP + TPER`, while the lane continues executing the next instruction immediately.
- **Blocking inputs/exchanges (`in.at`, `xchg.at`):** Park the lane until `TIME == TCMP`, latch the pin sample on that exact clock, advance `TCMP <= TCMP + TPER`, and wake the lane on its next barrel slot (up to `+4` clocks wakeup jitter before the following instruction issues).
- **Deadline miss detection (`STATUS.LATE`):** The hardware compares `TCMP` against `TIME` using 16-bit signed wrap-around (`msb(TCMP - TIME)`). If `TCMP` has already passed when an `.at` instruction arrives, `STATUS.LATE` (bit 3) latches `1` (sticky until reset). Because of the signed comparison, `TPER` must be `< 32768`.

`sync <K>` initializes `TCMP = TIME + K`. `wait.sync` latches `TSTAMP` on a pin edge and sets `TCMP = TSTAMP + TPER` in hardware, enabling drift-free RX sampling (for example, adding `TPER / 2` to sample mid-bit in UART).

![Timebase and timed I/O port block diagram](diagrams/timebase.png)
*Global 16-bit `time_r` counter, event flag set/clear logic, `tstamp`/`tper`/`tcmp` update mux, `at_due`/`at_late` comparator, and 1-deep pending output buffer (`timebase.ml`).*

## Asymmetric Lane Capabilities: Link Lanes (0–1) vs. General Lanes (2–3)

To fit inside the `8 x 4` tile area budget while supporting high-speed serial protocols (12 Mbps USB Full-Speed, 10 Mbps 10BASE-T Ethernet, 1 Mbps CAN, HDLC), **Lanes 0 and 1** include a hardware bitstream-conditioning pipeline ([`hw/lib/line_codec.ml`](../hw/lib/line_codec.ml) and [`hw/lib/crc.ml`](../hw/lib/crc.ml)):

| Feature | Lanes 0–1 (Link Lanes) | Lanes 2–3 (General Lanes) |
| :--- | :--- | :--- |
| Barrel TDM, 32-bit ISA, 8 GPRs, 4-deep call stack | Yes | Yes |
| 16-bit TX/RX FIFOs, OSR/ISR, `.AT` timebase | 8-deep FIFOs | 4-deep FIFOs |
| Hardware `.SER` bit-streamer (`SERDIV`, `SERCFG`, `ext_clk`) | Yes | No (`ser=1` falls back to parallel) |
| Programmable LUT line codec (`LC_LUT 0..4`, 1-phase/2-phase, differential) | Yes | No (`LINK` executes as NOP) |
| Generic `1..7` run-length bit stuffer (`stuff_len`, `stuff_same`) | Yes | No |
| Edge-locking Digital Phase-Locked Loop (DPLL) clock recovery | Yes | No |
| Programmable 16/32-bit reflected LFSR CRC (`POLYL/H`, `CRCCHKL/H`) | Yes | No |

### Unified LUT Line Codec & CRC (`Lanes 0–1`)

Rather than hardcoding separate NRZI, Manchester, and differential blocks, `line_codec.ml` implements a 4-state, 2-phase TX lookup table and an 8-bit RX truth table programmed by five `lc.lut` instructions (reset default: NRZ). Presets in `.chio` (`.linecode nrz | nrz_inv | nrzi | manchester | manchester_thomas | biphase_m | biphase_s | miller`) expand directly into those five writes. Combined with:
- **Run-length bit stuffer/unstuffer:** Inserts/strips a complement bit after `stuff_len` (`1..7`) consecutive ones (`stuff_same=0`, e.g., USB/HDLC) or consecutive identical bits (`stuff_same=1`, e.g., CAN).
- **DPLL:** Locks onto incoming line transitions when `dpll_en=1` in `LCCFG` to recover bit timing under frequency skew.
- **Reflected LFSR CRC:** Supports any 16-bit or 32-bit polynomial (`POLYL`/`POLYH`), manual byte/word feeding (`crc.reg`, `crc.osr`, `crc.isr`) or automatic streaming (`crc_auto`), and residue comparison against `CRCCHKL`/`CRCCHKH` (`crc.chk` sets `STATUS.CRCOK`).

| Programmable LUT Line Codec (`line_codec.ml`) | Generic 16/32-Bit CRC Engine (`crc.ml`) |
| :---: | :---: |
| ![Programmable LUT line codec block diagram](diagrams/line_codec.png) | ![Generic 16/32-bit reflected LFSR CRC engine block diagram](diagrams/crc.png) |

## Host SPI Interface

The host microcontroller (RP2350 on the Tiny Tapeout carrier board) communicates over 4-wire SPI Mode 0 (`ui_in[2:0]`, `uo_out[0]`, [`hw/lib/host_spi.ml`](../hw/lib/host_spi.ml)):

| Command | Opcode | Function |
| :--- | :---: | :--- |
| `READ_ID` | `0x00` | Returns 8-byte ASCII identifier `"ChronIO\0"` |
| `WRITE_IMEM` | `0x01` | Writes 32-bit instruction words to shared SRAM |
| `READ_IMEM` | `0x02` | Reads 32-bit instruction words back from shared SRAM |
| `LANE_CTRL` | `0x03` | Sets lane start `PC`, `en`, `halt`, and clears `host_irq` |
| `PUSH_TX_FIFO` | `0x04` | Pushes a 16-bit word into a lane's TX FIFO (8-deep on L0–1, 4-deep on L2–3) |
| `POP_RX_FIFO` | `0x05` | Pops a 16-bit word from a lane's RX FIFO (8-deep on L0–1, 4-deep on L2–3) |
| `READ_STATUS` | `0x06` | Reads lane `en`, `halt`, `tx_rdy`, and `rx_rdy` bitmasks |

![Host SPI command FSM diagram](diagrams/host_spi.png)
*4-wire Host SPI target command state machine (`host_spi.ml`) handling opcodes `0x00` through `0x06`.*

## GPIO Pin Matrix & Open-Drain Control

[`hw/lib/gpio_ctrl.ml`](../hw/lib/gpio_ctrl.ml) synchronizes all 16 external inputs (`{uio_in[7:0], ui_in[7:0]}`) through a 2-flip-flop synchronizer and retains `pins_prev` for edge detection (`rise`/`fall` in `WAIT`). Each lane configures its own `out_base`/`out_cnt`, `in_base`, `set_base`/`set_cnt`, and `sideset_base`/`sideset_cnt`/`sideset_opt` windows via `PINCFG0`/`PINCFG1`. Bidirectional pins (`uio[7:0]`) support per-pin open-drain mode (`PINDIRS[15:8]`): when open-drain is enabled, driving `1` releases `uio_oe` to `0` (high-Z) so external pull-ups govern the line (used by I2C, 1-Wire, HDMI-CEC, and N64 Joybus).

![GPIO synchronizer and 4-lane pin matrix block diagram](diagrams/gpio_ctrl.png)
*2-FF input synchronizer with `pins_prev` edge delay and 4-way OR lane output/direction merge with `host_irq` (`uo_out[1]`) and `spi_miso` (`uo_out[0]`) priority (`gpio_ctrl.ml`).*

## Additional Submodule Diagrams

All 17 Hardcaml RTL modules live in [`hw/lib/`](../hw/README.md). Remaining leaf block diagrams in [`docs/diagrams/`](diagrams/):
- [`alu.png`](diagrams/alu.png) · [`ctx.png`](diagrams/ctx.png) · [`fifo.png`](diagrams/fifo.png) · [`jump.png`](diagrams/jump.png) · [`regfile.png`](diagrams/regfile.png) · [`shift.png`](diagrams/shift.png) · [`wait.png`](diagrams/wait.png)

For the complete instruction encoding and SFR bit fields, see [`ISA_REFERENCE.md`](ISA_REFERENCE.md).
