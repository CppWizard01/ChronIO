[![verify](https://github.com/CppWizard01/ChronIO/actions/workflows/verify.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/verify.yaml) [![site](https://github.com/CppWizard01/ChronIO/actions/workflows/site.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/site.yaml) [![gds](https://github.com/CppWizard01/ChronIO/actions/workflows/gds.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/gds.yaml) [![docs](https://github.com/CppWizard01/ChronIO/actions/workflows/docs.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/docs.yaml) [![test](https://github.com/CppWizard01/ChronIO/actions/workflows/test.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/test.yaml) [![fpga](https://github.com/CppWizard01/ChronIO/actions/workflows/fpga.yaml/badge.svg)](https://github.com/CppWizard01/ChronIO/actions/workflows/fpga.yaml)

# ChronIO

ChronIO (`tt_um_chronio`) is a 4-lane software-defined protocol emulator Application-Specific Integrated Circuit (ASIC) designed for the Jane Street Protocol Emulator ASIC Competition on Tiny Tapeout (IHP 130 nm SG13CMOS5L, `8 x 4` tiles, **60 MHz**). Written in Hardcaml (OCaml), it executes 32-bit instructions from a shared 4 KB hard Static RAM (SRAM) macro so new digital protocols can be loaded as firmware after fabrication with zero hardcoded protocol modes.

> **Current status:** The RTL (`src/project.v`, SHA-256 `9dd50856...`) and post-place-and-route netlist are frozen and verified in simulation, formal block proofs, and multi-corner static timing. **Nothing has been fabricated yet, and FPGA hardware testing has not been done yet.**

---

## 1. Block Diagram

![ChronIO core overview block diagram](docs/diagrams/core_overview.png)
*ChronIO top-level core architecture: Pins & Serial Interface (`OSR/ISR` shifters x4, Link-Lane `Line Codec` x2, `CRC` x2), Timing/Event/Pin Control (`Global Timebase`, `Wait Units` x4, `Timebase Ports` x4, `Pin Out/Dir Regs` x4), and Host Interface & Core Execution (`HOST I/F`, 4-stage `Pipeline`, `Ctx` x4, `Tx/Rx FIFOs` x4).*

Full architectural breakdown and per-module block diagrams: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## 2. What Makes ChronIO Different

- **Post-fabrication generality (zero hardcoded protocol modes):** All 67 demonstrated protocols run as `.chio` firmware on the unmodified frozen RTL, including 8 unseen protocols drawn blindly via a future `drand` beacon after RTL freeze.
- **4-stage hazard-free barrel time-division multiplexing (TDM):** Four independent lanes rotate through `F1 -> F2 -> ID -> EX` over one single-port 4 KB SRAM (`1024 x 32`) with zero data hazards, zero branch penalty, and `15 MIPS/lane` at `60 MHz`.
- **Cycle-exact timed I/O (`.AT`) with static deadline checking:** Hardware absolute timestamp comparison (`TCMP` vs. `TIME`), automatic `TCMP += TPER` stepping, edge timestamp capture (`TSTAMP`), and sticky deadline-miss detection (`STATUS.LATE`) eliminate software timing drift (`16.67 ns` resolution). [`sw/chio_timing.py`](sw/chio_timing.py) (`chio timing`) statically checks `.at` paths before simulation.
- **Unified programmable line codec & CRC on Link Lanes (0–1):** Instead of fixed protocol blocks, Lanes 0–1 provide a programmable 4-state, 2-phase TX lookup table and 8-bit RX truth table (`lc.lut`, default NRZ), a generic `1..7` run-length bit stuffer (`stuff_len`/`stuff_same`), edge-locking Digital Phase-Locked Loop (DPLL) clock recovery, and a programmable 16/32-bit reflected Linear Feedback Shift Register (LFSR) Cyclic Redundancy Check (CRC) engine.
- **Single-source ISA & `.chio` toolchain:** [`isa.yaml`](isa.yaml) + [`scripts/gen_isa.py`](scripts/gen_isa.py) generate the Hardcaml ISA definitions, Python assembler/ISS definitions, and [`docs/ISA_REFERENCE.md`](docs/ISA_REFERENCE.md) from one specification.

---

## 3. Key Results

<!-- BEGIN:RESULTS_SUMMARY -->
> **Verified Protocol Table ([`docs/RESULTS.md`](docs/RESULTS.md) · [`verification/results.json`](verification/results.json)):** **67/67 protocols PASS** (+ 4-lane concurrent demo **PASS**) — **48** decoded by `sigrok-cli 0.7.2` (**8** blind `drand` round `35196645`) + **19** project reference decoders · static `.at` timing: **20 `PASS`**, **21 `ASSUMED`** (TX FIFO), **26 `NO_AT`**, **0 `FAIL`** across **71** `.chio` files · frozen RTL `9dd50856...` (`MATCH`).
<!-- END:RESULTS_SUMMARY -->

| Area | Result | Evidence |
| :--- | :--- | :--- |
| **Post-Freeze Blind Trial** | **8/8 PASS** unseen protocols (`drand` Quicknet round `35196645`, `0` RTL changes, decoded by `sigrok-cli 0.7.2`; post-trial `sync` slack edits to `modbus.chio` & `wiegand.chio` disclosed) | [`docs/PROTOCOLS.md`](docs/PROTOCOLS.md) · [`verification/drand/README.md`](verification/drand/README.md) |
| **Total Protocols Verified** | **67 protocols** (+ 4-lane concurrent demo): **48** decoded by `sigrok-cli 0.7.2` (`12` core/extra, `8` blind `drand`, `12` non-blind pool, `16` extended) and **19** by project reference decoders (`dcf77` at `1000x` sim scale) | [`docs/PROTOCOLS.md`](docs/PROTOCOLS.md) · [`verification/README.md#protocols`](verification/README.md#protocols) |
| **Static Timing Checker** | **25 `PASS`**, **21 `ASSUMED`** (`fifo_assume`), **0 `FAIL`** across 46 `.at`-using lanes (**43 `NO_AT`** lanes; **20 `PASS` / 21 `ASSUMED` / 26 `NO_AT`** by protocol); `TPER_min` cross-validated against RTL `STATUS.LATE` | [`docs/TIMING_CHECKER.md`](docs/TIMING_CHECKER.md) |
| **Physical Signoff (60 MHz)** | `62.19 MHz` slow (`+0.589 ns` setup) · `99.07 MHz` typ · `+0.1303 ns` fast hold · `0` DRC / LVS / Antenna · `43,348` stdcells + `1` SRAM macro (`61.92%` util) · `20.06 mW` typ | [`docs/PHYSICAL_DESIGN.md`](docs/PHYSICAL_DESIGN.md) · [`signoff/sta_summary.rpt`](signoff/sta_summary.rpt) |
| **Formal Verification** | **9/9 PASS** (`prove` + `cover`, SBY `v0.72`): 8 leaf blocks + `lane_isolation` on `regfile`, `ctx`, and `gpio_ctrl` (`check-frozen` SHA-256 match). *Integrated `core.ml` not formally proved.* | [`verification/formal/README.md`](verification/formal/README.md) |
| **Coverage (RTL-Sampled)** | **91.09% line** · **95.82% branch** · **100.00% toggle (`86/86`)** · **109/109 (100%) functional** (`dut.sram.A_DOUT` fetches) | [`verification/coverage/report/coverage_summary.md`](verification/coverage/report/coverage_summary.md) |
| **Mutation Audit (`mcy`)** | **134 killed · 2 equivalent · 64 unclassified** (`200` mutants, `seed=42`, fast `mut_tb` subset + unreset `equiv_induct -seq 5`) | [`verification/README.md#mutation-audit`](verification/README.md#mutation-audit) |
| **Gate-Level Simulation** | **8/8 + 1/1 PASS** on frozen netlist with unmodified IHP-Open-PDK models (`iverilog 14.0`, zero `X`/`Z`). *Zero-delay functional GLS only; timing closed by OpenSTA.* | [`verification/README.md#gate-level-simulation`](verification/README.md#gate-level-simulation) |
| **Live Reload & 2-Chip Async** | **1/1 + 10/10 PASS**: single-port SRAM reload of Lane 2 (`SPI0 → WS2818`, `29` words) with `±0`-clk jitter & `LATE=0` on live UART/I²C; two independent frozen chips across `±1.5–2.0%` clock drift (UART, SPI0, I²C, USB LS DPLL, CAN 2.0A DPLL) | [`verification/README.md#two-chip-async-clock-drift`](verification/README.md#two-chip-async-clock-drift) |
| **Real Bugs Caught** | Caught 1 RTL bug (`out.inv isr` via CRV), 1 firmware EOP bug (`usb_fs.chio` via `sigrok-cli`), 3 firmware timing issues (`dshot`, `modbus`, `wiegand` via `chio timing`), and 5 testbench/coverage gaps | [`docs/BUGS_FOUND.md`](docs/BUGS_FOUND.md) |

---

## 4. Quick Start

Run from Linux or WSL2 with Python 3, Verilator, Icarus Verilog, OSS CAD Suite (`sby`, `mcy`), `sigrok-cli`, and OCaml `dune` (only needed to regenerate RTL from Hardcaml) on `PATH`:

```bash
# 1. Clone and install Python dependencies (see scripts/setup_wsl.sh for full WSL toolchain setup)
git clone https://github.com/CppWizard01/ChronIO.git
cd ChronIO
pip install -r requirements.txt

# 2. Verify the frozen RTL hash and run one protocol (UART loopback)
make check-frozen
make -C verification/protocols FAMILY=serial COCOTB_TEST_FILTER=test_uart_115200

# 3. Run the static timing checker across all protocols
make timing

# 4. Run one-command verification (generates results.json + docs/RESULTS.md)
make verify JOBS=4              # local toolchain
# Or run inside the pinned Dockerfile:
docker build --target verify -t chronio-verify .
docker run --rm -v "$PWD:/work" -w /work chronio-verify make verify JOBS=4

# Scope note: `make verify` runs frozen-RTL check, lint, pytest, static timing,
# top-level test/, tools/, all 67 protocols + concurrent + live lane reload,
# two-chip async clock-drift suite, drand/, random (SEEDS=3), and site staging.
# It does NOT run formal, gate-level, or mutation by default:
make formal                     # or: make verify FORMAL=1  (requires dune + sby)
make gate-level                 # zero-delay functional GLS (requires IHP PDK + iverilog 14.0)
make mutation                   # 200-mutant mcy audit (hours)
```

Run `make help` for the complete list of targets.

---

## 5. Firmware Example & Waveform

Below is the full **UART 8N1 loopback** firmware ([`sw/protocols/serial/uart.chio`](sw/protocols/serial/uart.chio)) running TX on Lane 0 and RX on Lane 1 concurrently at `115,200 baud` (`TPER = 521` clocks at `60 MHz`, `0.03%` error):

```asm
.const TPER 521
.pin TX = uo[2], RX = ui[3]

.lane 0 // TX
    .pincfg out=TX set=TX
    set pins, {TX=1}        // idle line HIGH
    .set TPER = TPER
tx_loop:
    pull                    // wait for byte from host TX FIFO
    sync 16                 // anchor start bit 16 clocks from now
    set.at pins, {TX=0}     // start bit (LOW)
    repeat 8 {
        out.at pins, 1      // 8 data bits, LSB first, spaced by TPER
    }
    set.at pins, {TX=1}     // stop bit (HIGH)
    wait time               // hold full stop bit
    jmp tx_loop

.lane 1 // RX
    .pincfg in=RX
    .set TPER = TPER
    ldi R1, TPER / 2        // half-bit offset to sample mid-bit
rx_loop:
    wait.sync fall pin(RX)  // latch TSTAMP on start-bit falling edge; TCMP = TSTAMP + TPER
    mov R0, TCMP
    add R0, R0, R1          // TCMP = edge + 1.5 bit times
    mov TCMP, R0
    repeat 8 {
        in.at pins, 1       // sample 8 bits into ISR[15:8]
    }
    mov R2, ISR
    shr R2, R2, 8           // right-align byte to ISR[7:0]
    mov ISR, R2
    push                    // send byte to host RX FIFO
    wait high pin(RX)       // wait for stop bit HIGH
    jmp rx_loop
```

![UART 8N1 RTL simulation waveform](verification/protocols/waveforms/uart.png)
*Captured Verilator RTL simulation waveform of `sw/protocols/serial/uart.chio` transmitting `0xA3` (`11000101` LSB-first) with exact `.at` bit placement.*

Want to implement your own protocol? Follow the step-by-step tutorial in [`docs/PROGRAMMING_GUIDE.md`](docs/PROGRAMMING_GUIDE.md).

---

## 6. Limitations & Open Caveats

- **Not fabricated / no FPGA testing yet:** All results are from RTL simulation, zero-delay functional GLS, formal block proofs, and OpenSTA static timing. No silicon or FPGA board run has been performed yet.
- **No SDF timing-annotated GLS yet:** `verification/gate_level/` runs zero-delay 4-state functional GLS (`-DFUNCTIONAL`); timing closure rests on OpenSTA across `nom_slow`, `nom_typ`, and `nom_fast`.
- **Formal proof boundary:** SymbiYosys proves 8 leaf blocks plus 3-module `lane_isolation` (`regfile`, `ctx`, `gpio_ctrl`), **not** the integrated `core.ml` pipeline wrapper.
- **16-bit signed `TIME` half-range:** Because `.at` compares `msb(TCMP - TIME)`, `TPER` must be `< 32768` (`546.1 us` at `60 MHz`); slower protocols tick at a sub-multiple with `repeat`.
- **Simulation & decoder caveats:** `dcf77.chio` is simulated at `1000x` real time; `swim.chio` uses a project reference decoder due to an upstream `libsigrokdecode 0.5.3` crash (`swim/pd.py:116`); `graycode`, `bus8080`, and `hd44780` hit an upstream teardown `SIGABRT` after flushing output; `mcy` mutation testing leaves `64/200` mutants unclassified under the fast `mut_tb` subset and unreset `equiv_induct -seq 5`.
- **Physical signoff DRVs:** `signoff/metrics.json` reports `35` max-slew, `3` max-cap, and `3` max-fanout DRV counts on `nom_slow_1p08V_125C` and `23` `magic__illegal_overlap` entries (SRAM macro/PDK artifact); setup/hold timing, detailed-route DRC, LVS, and antenna violations are all `0`.

---

## 7. Repository & Documentation Map

### Documentation (`docs/`)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Barrel pipeline, shared SRAM, `.AT` timebase, link codec/CRC, Host SPI, GPIO matrix
- [`docs/ISA_REFERENCE.md`](docs/ISA_REFERENCE.md) — Generated 32-bit ISA & SFR reference (from [`isa.yaml`](isa.yaml))
- [`docs/CHIO_LANGUAGE.md`](docs/CHIO_LANGUAGE.md) — `.chio` assembly language syntax and directives
- [`docs/PROGRAMMING_GUIDE.md`](docs/PROGRAMMING_GUIDE.md) — Worked end-to-end guide: adding a new protocol
- [`docs/TIMING_CHECKER.md`](docs/TIMING_CHECKER.md) — Static `.at` WCET checker (`sw/chio_timing.py`) & full sweep
- [`docs/RESULTS.md`](docs/RESULTS.md) — Generated single-source-of-truth protocol results table (also [`verification/results.json`](verification/results.json))
- [`docs/PROTOCOLS.md`](docs/PROTOCOLS.md) — Complete 67-protocol index, decoder split, blind trial disclosure, caveats
- [`docs/VERIFICATION.md`](docs/VERIFICATION.md) — Pointer to canonical [`verification/README.md`](verification/README.md) (all verification suites, caveats, and commands)
- [`docs/PHYSICAL_DESIGN.md`](docs/PHYSICAL_DESIGN.md) — IHP SG13CMOS5L layout, multi-corner STA, power, SRAM PDN
- [`docs/BUGS_FOUND.md`](docs/BUGS_FOUND.md) — Real RTL, firmware, and verification bugs caught and fixed
- [`docs/info.md`](docs/info.md) — Tiny Tapeout project datasheet

### Main Directories

| Directory | Purpose | Guide |
| :--- | :--- | :--- |
| **`hw/`** | Hardcaml (OCaml) RTL design and Verilog emitter | [`hw/README.md`](hw/README.md) |
| **`sw/`** | `.chio` assembler, static timing checker, Python ISS, and 63 `.chio` programs (62 standalone + `concurrent.chio`) | [`sw/README.md`](sw/README.md) |
| **`verification/`** | Protocol, two-chip async, formal, random, coverage, gate-level, mutation, margin, and blind-draw suites | [`verification/README.md`](verification/README.md) |
| **`docs/`** | Architecture, ISA reference, language/programming guides, and bug log | [`docs/README.md`](docs/README.md) |
| **`site/`** | Interactive Pyodide playground and showcase site (`make site`, `python3 -m http.server -d site 8080`, `make site-clean`) | [`site/`](site/) |

Tiny Tapeout build/signoff files (`src/`, `test/`, `signoff/`, `info.yaml`, `librelane_plugin_sram_pdn.py`, `odb_stripes.py`) stay at the root as required by the GDS/CI flow; `scripts/` holds helpers (`gen_isa.py`, `build_site.py`, `run_verify.py`, `gen_results.py`, `setup_wsl.sh`); `audio/` holds the 4-lane synth demos; and `editors/vscode-chio/` provides `.chio` syntax highlighting.
