# ChronIO Verification (`verification/`)

Canonical reference for all verification suites targeting the **frozen RTL** (`src/project.v`, SHA-256 `9dd508567e295c82c9f8200e6fd32d63b2e8f8c30d838c9acb72e15d296762c4`). All Verilator suites share one compiled model per variant (`build/rtl`, `build/rtl_trace`, `build/rtl_cov`) via [`common/sim.mk`](common/sim.mk).

## Verification Status Boundary

- **Formally proved (specific blocks only):** 9 SymbiYosys (`sby v0.72`) suites covering 8 leaf blocks plus 3-module `lane_isolation` (`regfile`, `ctx`, `gpio_ctrl`). **The integrated top-level `core.ml` is not formally proved.** See [`formal/README.md`](formal/README.md).
- **Simulated / statically analyzed:** Verilator RTL simulation (67 protocols, 48 via `sigrok-cli 0.7.2`, 19 via project reference decoders), live single-lane SRAM reload, two-chip asynchronous clock-drift interop, constrained-random differential testing against the Python ISS, RTL-sampled coverage, Yosys `mcy` fault injection, margin sweeps, zero-delay functional Gate-Level Simulation (GLS), OpenSTA multi-corner static timing, and [`sw/chio_timing.py`](../sw/chio_timing.py) static WCET checks.
- **Not yet tested:** **No silicon has been fabricated**, **FPGA hardware testing has not been done yet**, and **SDF timing-annotated GLS (Level 3)** has not been run yet.

## Overview

| Method | Result | Command | Typical Time | Key Limits |
| :--- | :--- | :--- | :--- | :--- |
| [**Protocols** (`protocols/`)](#protocols) | **59/59 non-blind PASS** (+ 4-lane demo, live reload; `78 tests / 84 cases`; **67/67** with `drand/`) | `make protocols-sim` (`make protocols-all` adds `drand/`) | minutes | `48` `sigrok-cli` + `19` project ref; `dcf77` at `1000x`; `swim` upstream crash |
| [**Two-Chip Async** (`two_chip/`)](#two-chip-async-clock-drift) | **10/10 PASS** (`±1.5–2.0%` drift, 5 protocols) | `make two-chip` | ~46 s | Behavioral SRAM, no SDF delays |
| [**Tools & Parity** (`tools/`)](#tools--parity) | **8/8 PASS** | `make tools` | ~20 s | Covers ISS/RTL parity & `TPER_min` boundaries |
| [**Formal** (`formal/README.md`)](formal/README.md) | **9/9 PASS** (`prove` + `cover`, SBY `v0.72`) | `make formal` | ~6 min | Leaf blocks + 3-module `lane_isolation`; `core.ml` not proved |
| [**Constrained-Random** (`random/`)](#constrained-random) | **9/9 PASS** (seeded RTL vs. ISS) | `make random SEEDS=15` | minutes | `make verify` runs `SEEDS=3` |
| [**Coverage** (`coverage/`)](#coverage) | **91.09% line · 95.82% branch · 100% toggle · 109/109 func** | `make coverage` | ~6 min | RTL-sampled `A_DOUT` fetches; SRAM models & `gnd`/`vdd` waived |
| [**Mutation** (`mutation/`)](#mutation-audit) | **134 killed · 2 equiv · 64 unclassified** (`200` mutants) | `make mutation` | hours | Fast `mut_tb` subset + unreset `equiv_induct -seq 5` |
| [**Gate-Level Sim** (`gate_level/`)](#gate-level-simulation) | **8/8 + 1/1 PASS** (`iverilog 14.0`, zero `X`/`Z`) | `make gate-level` | minutes | Zero-delay functional GLS only; no SDF back-annotation |
| [**Margin Sweeps** (`margins/`)](#margin-sweeps) | **3/3 sweeps** (`2,673 + 976 + 80` pts) | `make margins` | minutes | Synthetic stimulus sweeps |
| [**Blind Draw** (`drand/README.md`)](drand/README.md) | **8/8 PASS** (`drand` round `35196645`) | `make drand` | ~6 min | Post-trial `sync` slack edits disclosed on 2 files |
| [**Top-Level & Python** (`test/` + `common/`)](#top-level--python-tests) | **40/40 pytest** (`36` in `test/` + `4` in `common/test_crc.py`) + **`test-top` PASS** | `make test-top` / `pytest` | ~20 s | `test/` uses Tiny Tapeout cocotb template |

In addition, `make timing` runs unit tests ([`test/test_chio_timing.py`](../test/test_chio_timing.py)) and the static timing sweep across all **71** `.chio` files (**25 `PASS`**, **21 `ASSUMED`**, **0 `FAIL`**, **43 `NO_AT`** lanes; **20 `PASS` / 21 `ASSUMED` / 26 `NO_AT`** by protocol; see [`docs/TIMING_CHECKER.md`](../docs/TIMING_CHECKER.md)).

## Running Verification

`make verify` runs the frozen-RTL hash check, Verilator lint, pytest, static timing sweep, top-level `test/`, `tools/`, all 67 protocols + 4-lane concurrent demo + live single-lane SRAM reload, `two-chip` async clock-drift suite, `drand/`, `random (SEEDS=3)`, results generation, and site staging. It does **not** run formal, gate-level, or mutation by default — run those separately:

```bash
make verify JOBS=4  # one-command core verification (excludes formal, gate-level, mutation)
make smoke          # lint + concurrent + 3-seed random
make protocols-all  # check-frozen + all 67 protocols (protocols-sim + drand)
make two-chip       # 2 independent frozen chips with ±1.5–2.0% clock drift (5 protocols)
make timing         # static .at WCET unit tests + protocol sweep (71 .chio files)
make formal         # all 9 SymbiYosys prove + cover suites (or: make verify FORMAL=1)
make coverage       # RTL-sampled code + functional coverage report
make gate-level     # zero-delay functional gate-level simulation (IHP PDK + iverilog 14.0)
make margins        # regenerate UART eye, DPLL margin, and lane isolation plots
make mutation       # 200-mutant mcy campaign (hours)
```

## Shared Infrastructure (`common/`)

- **`common/sim.mk`** — Shared cocotb/Verilator flags, sources, and `PYTHONPATH` (shared models in `build/rtl`, `build/rtl_trace`, `build/rtl_cov`).
- **`common/driver.py`** — Shared Host SPI driver for cocotb testbenches.
- **`common/crc.py`** / **`common/test_crc.py`** — Independent GF(2)/`zlib` CRC reference model and unit tests.

## Protocols

`verification/protocols/` merges the former `directed/` and `sigrok/` directories into 7 protocol-family test modules running unmodified `.chio` firmware on the frozen RTL (`src/project.v`, SHA-256 checked against `verification/drand/commitment.json` for pool and extended tests):

- **Third-party `sigrok-cli 0.7.2` decoders** (48 protocols)
- **Project-written BFMs and reference decoders** (`bfm.py`, `golden.py`, `decoders.py`; 19 protocols)

| File | Purpose |
| :--- | :--- |
| `bfm.py` | Bus functional models (SPI, I²C, JTAG, SWD, PS/2, I²S, WS2818, NES, UART/Manchester monitors) |
| `golden.py` | Golden expectations and `compare_and_report()` for core and extra tests |
| `decoders.py` | Project-written reference decoders and BFMs for extended protocols without native `sigrok-cli` decoders |
| `sigrok.py` | Shared capture loops, frozen-RTL hash check, and `sigrok-cli` subprocess wrapper |
| `test_serial.py` | `READ_ID`, UART, SPI 0–3, I²C, USART, QSPI, I3C SDR, ISO 7816, Microwire, MDIO, MIDI, DMX512, SSI32, SD-SPI, SD-Bus, SDI-12, 8080, LPC (24 tests / 30 cases) |
| `test_network.py` | USB LS/FS, 10BASE-T Ethernet, CAN 2.0A, CAN FD, HDLC, USB PD, HDMI-CEC, KNX (12 tests) |
| `test_debug.py` | JTAG, SWD, STM8 SWIM, AVR UPDI (6 tests) |
| `test_pulse.py` | WS2818, 1-Wire, RC-5, SIRC, EM4100, ISO 14443A, Qi, Morse, PWM, DCF77, DShot300 (12 tests) |
| `test_audio.py` | I²S, TDM Audio, S/PDIF (4 tests) |
| `test_control.py` | PS/2, NES, N64, ADB, TM1637, HD44780, AM230x/DHT22, SENT, DCC, XY2-100, BiSS-C, MIL-STD-1553B, ARINC 429, Maple Bus, IEEE-488 GPIB (17 tests) |
| `test_concurrent.py` | 4-lane simultaneous UART 1M + 10BASE-T + SPI0 + I²C 400k + live single-lane SRAM reload `test_live_lane_reload` (3 tests) |
| `waveforms/` | Captured waveform plots (`*.png`) and JSON traces (`*.json`) |

```bash
make -C verification/protocols                # all 7 family modules (78 tests / 84 cases)
make -C verification/protocols FAMILY=serial  # run one family
make -C verification/protocols waves          # regenerate VCD traces in waveforms/
```

See [`docs/PROTOCOLS.md`](../docs/PROTOCOLS.md) for the full 67-protocol index and caveats, and [`docs/RESULTS.md`](../docs/RESULTS.md) for the generated results table.

## Two-Chip Async Clock-Drift

`verification/two_chip/` instantiates **two independent, unmodified copies** of the frozen `tt_um_chronio` ASIC inside [`two_chip/tb_two_chip.v`](two_chip/tb_two_chip.v) driven by **separate, non-phase-aligned clocks** (`60.000 MHz` vs. `60.000 MHz ± 1.5–2.0%`), wired pin-to-pin across five protocols (`10/10 PASS`, `-` and `+` drift each):

| Test | Protocol | Drift | Direction | Hardware Exercised |
| :--- | :--- | :---: | :---: | :--- |
| `test_two_chip_uart_drift` | UART 1 Mbaud | `±1.5%` | A ↔ B full-duplex | 2-FF sync, `wait.sync`, `TSTAMP` re-anchor |
| `test_two_chip_spi_async` | SPI Mode 0 | `±2.0%` | A → B | Hardware `ext_clk` target |
| `test_two_chip_i2c_async` | I²C 400 kHz | `±2.0%` | A ↔ B open-drain | Wired-AND `SDA`/`SCL`, ACK return |
| `test_two_chip_usb_ls_dpll` | USB LS 1.5 Mbps | `±1.5%` | A → B | Diff NRZI, 6-ones stuff, **DPLL lock**, CRC-16, SE0 |
| `test_two_chip_can_dpll` | CAN 2.0A 1 Mbps | `±1.5%` | A → B | 5-same stuff, **DPLL lock**, HW destuff, CRC-15 |

```bash
make two-chip
```

## Tools & Parity

`verification/tools/` cross-checks ChronIO's software tools directly against the frozen Verilator RTL (`src/project.v`):

- [`tools/test_timing.py`](tools/test_timing.py) — Boundary validation of [`sw/chio_timing.py`](../sw/chio_timing.py) (`TPER_min` and `STATUS.LATE` across barrel phases).
- [`tools/test_playground.py`](tools/test_playground.py) — Edge-for-edge parity between the Python ISS used in the browser playground (`site/py/`) and RTL pin waveforms.

```bash
make -C verification/tools
```

## Constrained-Random

`verification/random/` runs seeded random `.chio` programs on both the RTL (cocotb/Verilator) and the Python ISS (`sw/chronio_iss.py`); the scoreboard compares results (including exact `±0`-cycle `.at`/`TMO` checks, `time_wrap`, `pin_matrix`, and `isa_closure`). A failing run prints its seed; rerun with that seed to reproduce. See [`docs/BUGS_FOUND.md`](../docs/BUGS_FOUND.md) for the RTL bug caught by Profile 1.

| File | Role |
| :--- | :--- |
| `random/generator.py` | Seeded program and stimulus generation (6 seeded profiles) |
| `random/interface.py` | Transaction types |
| `random/driver.py` / `random/monitor.py` | Drive the DUT; observe outputs |
| `random/scoreboard.py` | RTL vs. expectation checks |
| `random/crv_tb.py` | 9 cocotb tests (6 seeded profiles + `time_wraparound`, `pin_matrix`, `isa_closure`) |
| `random/programs/*.chio` | Parameterised program templates |

```bash
make -C verification/random SEEDS=15
make -C verification/random SEEDS=1 COCOTB_TEST_FILTER=test_crv_datapath_isa
make -C verification/random WAVES=1 ...     # VCD in waves/
```

## Coverage

Verilator code coverage (`--coverage-line --coverage-toggle`, vendor SRAM models and constant `gnd`/`vdd` tie-offs waived via [`coverage/coverage.vlt`](coverage/coverage.vlt)) plus **RTL-sampled** 3-tier functional coverage (`dut.sram.A_DOUT` executed fetches + post-pass scoreboard observations). The saved `91.09%` snapshot in [`coverage/report/coverage_summary.md`](coverage/report/coverage_summary.md) was measured over the 21-test core/extra protocol subset (`directed/`) + 9 `random/` tests; `make coverage` now merges all 7 `protocols/` modules + 9 `random/` tests.

```bash
make coverage        # rebuilds/runs on shared build/rtl_cov, merges, writes coverage/report/coverage_summary.md
```

**Load-time vs. RTL-sampled functional coverage:**

| Metric | Before (load-time fcov) | After (RTL-sampled fcov) | Delta |
| :--- | ---: | ---: | ---: |
| **Line** (`src/project.v`) | 1484/1851 (**80.17%**) | 1686/1851 (**91.09%**) | **+10.92%** (+202 lines) |
| **Branch** (`src/project.v`) | 3154/3300 (**95.58%**) | 3162/3300 (**95.82%**) | **+0.24%** (+8 branches) |
| **Toggle** (`src/project.v`) | 63/90 (**70.00%**) | 86/86 (**100.00%**) | **+30.00%** (24 real + 4 constant waived) |
| **Functional (3-tier)** | 109/109 *(inflated)* → **105/109 (96.3%)** honest | **109/109 (100.0%)** honest | Closed 4 unexecuted bins |

**Real gaps caught by RTL-sampled coverage:**
1. **4 previously faked functional bins (`109/109 → 105/109`):** Switching [`coverage/functional_cov.py`](coverage/functional_cov.py) from load-time `write_imem()` decoding to actual RTL fetches (`dut.sram.A_MEN=1, A_REN=1, A_WEN=0` → `A_DOUT`, excluding host `READ_IMEM`; note that in ChronIO's 4-lane barrel TDM, a lane has at most one instruction in flight so there is no same-lane speculative prefetching or branch-shadow squash) revealed that `XCHG`, `SYNC8`, `CRC_OSR`, and `CRC_ISR` were **never executed** in `protocols/` or `random/`. Added [`random/programs/isa_closure.chio`](random/programs/isa_closure.chio) (`test_crv_isa_closure`) to genuinely execute and verify all four.
2. **`pin_matrix.chio` `PINDIRS` bug (24/27 uncovered toggles):** [`random/programs/pin_matrix.chio`](random/programs/pin_matrix.chio) wrote `.set PINDIRS = 0xFF00` (open-drain bits `[15:8]` in `hw/lib/gpio_ctrl.ml`) instead of `0x00FF` (push-pull outputs `[7:0]`), leaving `uio_out[2..7]` and `uio_oe[2..7]` untoggled. Fixing `0xFF00 → 0x00FF` and sweeping per-lane `SERCFG`/`PINCFG0` closed 24 toggle points and 202 uncovered lines.

**Waivers ([`coverage/coverage.vlt`](coverage/coverage.vlt)):** Only non-DUT and physically constant nets are waived:

| Scope | Reason |
| :--- | :--- |
| `*/test/sram_model/*`, `*/src/sram_bb.v` | Vendor SRAM behavioral & blackbox simulation models |
| `src/project.v:7695` (`gnd`) | Constant `1'b0` tie-off net emitted by Hardcaml (2 untoggleable transitions) |
| `src/project.v:7743` (`vdd`) | Constant `1'b1` tie-off net emitted by Hardcaml (2 untoggleable transitions) |

**Remaining uncovered lines triage (`165/1851` = `8.91%`):** All 165 are sparse `case (...)` arms in Hardcaml-generated `src/project.v` (36 contiguous clusters):
- **4 repeated per-lane mux banks (`105/165` lines = `63.6%`):** `L10935–11041` (25), `L17019–17172` (28), `L17944–18099` (33), `L18968–19091` (19).
- **Other sparse `case` indices (`60/165` lines = `36.4%`):** `L9622–9634` (7), `L10628–10638` (6), `L10809–10817` (5), `L11275–11285` (6), `L12871–12883` (7), `L14470–14482` (7), `L19594–19604` (4), plus 1–2-line rare arms.

`coverage/data/` and `coverage/report/annotated/` are regenerated and git-ignored.

## Mutation Audit

A **testbench fault-injection audit** using Yosys `mcy`: injects single-cell mutations into the frozen `src/project.v` (`tt_um_chronio`, excluding SRAM blackbox `RM_IHPSG13_1P_1024x32_c2_bm_bist`) to expose checker blind spots.

| Parameter | Value |
| :--- | :--- |
| Config | [`mutation/config.mcy`](mutation/config.mcy) |
| Sample | `size = 200` (`199` real mutations + `1` `-mode none` control), `seed = 42` |
| Toolchain | Yosys `0.72+113`, `mcy`, Verilator (single-compile `mutsel` batching via [`mutation/test_sim.sh`](mutation/test_sim.sh)) |
| Tier 1 (`test_sim_t1`) | Fast gate in [`mutation/mut_tb.py`](mutation/mut_tb.py): `read_id`, [`lanes23_stress.chio`](mutation/programs/lanes23_stress.chio), [`full_matrix.chio`](mutation/programs/full_matrix.chio), UART 1 Mbaud, SPI0, I²C 400k, random datapath & ctrl-flow (`SEED=1`) |
| Tier 2 (`test_sim_t2`) | Broader gate: [`survivor_killer.chio`](mutation/programs/survivor_killer.chio), `crv_isa_closure`, core/extra protocols + random profiles (`timing`, `wrap`, `pin_matrix`, `link`, `conc_spi`, `recovery`, `datapath`/`ctrl_flow`) |
| Equivalence (`test_eq`) | [`mutation/test_eq.sh`](mutation/test_eq.sh): `equiv_simple -short -seq 1` + `equiv_induct -seq 5` (75 s timeout) |

> **Scope note:** Two structural limits keep `64` mutants unclassified (`UNCOVERED`): (1) `mut_tb.py` runs only a fast subset (no `sigrok-cli`, `drand/`, `margins/`, `gate_level/`, formal, or full 15-seed random); (2) `test_eq.sh` runs `equiv_induct -seq 5` **without reset constraints** on flattened Hardcaml Verilog, so reset-invariant equivalents (e.g. `id=39`) and deeper equivalents stay unclassified.

**Recorded results (frozen RTL, `seed = 42`):** Initial full 200-mutant campaign ran `3h 33m 34s` (132 killed · 2 equiv · 66 unclassified). Re-running only the 66 survivors (`1h 09m 48s`, preserving cached kills) closed 2 additional real faults (`id=64` `CRCCHKL/H` `$eq$1106` comparator; `id=112` `CRCCHKH` `ff` @ `src/project.v:10490`).

| Metric | Initial (`t1`+`t2`) | After `survivor_killer` | Share |
| :--- | :-: | :-: | :-: |
| Total mutants | **200** | **200** | — |
| Killed by `test_sim_t1` | **108** | **108** | 54.00% |
| Killed by `test_sim_t2` (additional) | **24** | **26** | 13.00% |
| **Total Killed (`COVERED`)** | **132** | **134** | **67.00%** of total |
| Proven Equivalent (`EQUIV`, `seq≤5`) | **2** | **2** | `id=1` (`-mode none` control) + `id=89` (`$lt$1463`) |
| Unclassified (`UNCOVERED`, unproven at `seq=5`) | **66** | **64** | 32.00% |
| **Raw Kill Rate** (`COVERED / non-EQUIV`, fast-subset lower bound) | **132 / 198 (66.67%)** | **134 / 198 (67.68%)** | **+1.01%** |

**Survivor triage (`64 UNCOVERED`):** All 64 `test_eq` runs completed without hitting the 75 s timeout.
- **By mode:** `const0`: `20`, `inv`: `15`, `const1`: `12`, `cnot1`: `12`, `cnot0`: `5`.
- **By Yosys cell type:** `ternary (mux)`: `27` (`42.2%`), `procmux`: `13` (`20.3%`), `and`/`or`/`not`: `17` (`26.6%`), `ff`: `2` (`3.1%`: `id=93` @ `8760`, `id=96` @ `20966`), `sub`/`lt`: `2` (`3.1%`: `id=39` @ `13470`, `id=47` @ `11511`), `opt_expr`/`simple`: `3` (`4.7%`).
- **Key takeaways:** `62.5%` (`40/64`) are mux bits (`src/project.v:8000–13999`: `37`; `16000–19999`: `19`) and `26.6%` (`17/64`) are conditional `cnot0`/`cnot1` faults. Further classification requires reset-aware formal equivalence rather than more hand-written firmware.

```bash
# Requires mcy & yosys on PATH (e.g. OSS CAD Suite) and cocotb in $CHRONIO_VENV (default ~/.venvs/chronio)
make mutation JOBS=4
make -C verification/mutation survivors
```

`mutation/database/` and `mutation/tasks/` are regenerated and git-ignored.

## Gate-Level Simulation

**Zero-delay functional** 4-state Gate-Level Simulation (Levels 1, 2, and 4) for ChronIO's frozen post-PnR netlist (`test/gate_level_netlist.v`, SHA-256 `1a2694c8...`) using **unmodified official `IHP-GmbH/IHP-Open-PDK` Verilog models** and the unmodified behavioral `RM_IHPSG13_1P_1024x32_c2_bm_bist` SRAM model.

> **Zero-delay timing caveat:** Runs with `-DFUNCTIONAL` and **no SDF back-annotation**. Even though `sg13cmos5l_stdcell.v` contains `$setuphold`/`$recrem` `specify` blocks, Icarus Verilog 14.0 does **not** perform timing checks here — these runs verify 4-state reset/X-propagation and post-PnR functional equivalence only. Timing closure is signed off separately by OpenSTA across all 3 corners ([`docs/PHYSICAL_DESIGN.md`](../docs/PHYSICAL_DESIGN.md)). Level 3 (SDF timing-annotated GLS) has not been run yet.

**Unmodified models used:**

| Model | Source | SHA-256 |
| :--- | :--- | :--- |
| `sg13cmos5l_stdcell.v` | `IHP-GmbH/IHP-Open-PDK` (`main`) | `485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735` |
| `sg13cmos5l_udp.v` | `IHP-GmbH/IHP-Open-PDK` (`main`) | `5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055` |
| `sg13cmos5l_io.v` | `IHP-GmbH/IHP-Open-PDK` (`main`) | `ae986803821a9d6c3af9c221c33c3aa58ca23c283d3ad93ed4b3a2c45d6ccb4d` |
| `RM_IHPSG13_1P_1024x32_c2_bm_bist.v` | `test/sram_model/` (IHP PDK Authors) | — |
| `RM_IHPSG13_1P_core_behavioral_bm_bist.v` | `test/sram_model/` (IHP PDK Authors) | — |

**Simulator versions (local vs. Tiny Tapeout CI):**

| Environment | `iverilog` | `cocotb` | Notes |
| :--- | :--- | :--- | :--- |
| **Local GLS** | OSS CAD Suite `14.0 (devel)` | `2.1.0.dev0` | Clean compile, zero warnings |
| **TT `gl_test` CI** (`gds.yaml`) | `TinyTapeout/iverilog` `v13.0` | `2.0.1` | `ubuntu-24.04` |
| **TT RTL CI** (`test.yaml`) | `ubuntu-24.04` apt `iverilog` | `2.0.1` | RTL sim only |
| **Local `/usr/bin/iverilog`** | `11.0 (stable)` | `2.0.1` | Fails on `$setuphold`/`$recrem` `delayed_*` — do **not** use for GLS |

**Results (frozen 60 MHz netlist, zero `X`/`Z`):**

| Test | Level | Result | Detail | Real Time |
| :--- | :--- | :--- | :--- | ---: |
| `test_gls_reset_x_prop` | Level 1 | **PASS** | Zero `X`/`Z` on pins & SRAM controls, `A_WEN=0`, `uio_oe=0`, `id=b'ChronIO\x00'` | 2.00 s |
| `test_gls_uart_1mbaud` | Level 2 | **PASS** | `.at` timestamped 1 Mbaud TX/RX, `bytes=['0x55', '0xa3']` | 26.88 s |
| `test_gls_spi_mode0` | Level 2 | **PASS** | Controller + `ext_clk` Target + `SpiSlave`, `ctrl=['0x5a', '0xc3']`, `tgt=['0xa5', '0x3c']` | 23.61 s |
| `test_gls_i2c_400khz` | Level 2 | **PASS** | Open-drain `uio_oe`/`uio_out`, `periods=[150]` clks, `rx=['0xa0', '0x55']` | 44.43 s |
| `test_gls_can_1mbps` | Level 2 | **PASS** | ISO 11898-1 CAN 2.0A + HW 5-same stuffing + CRC-15 + live unstuffed EOF, `id=0x123 data=0xfc1f crc15=0x3074 max_run=5b` | 119.31 s |
| `test_gls_usb_ls_1p5mbps` | Level 2 | **PASS** | Differential NRZI + 6-ones stuffing + DPLL + SE0, `payload=0xa5ff`, `CRCOK=1` | 58.69 s |
| `test_gls_ethernet_10mbps` | Level 2 | **PASS** | 6-word Manchester stream + auto CRC-32, `widths=[3, 6]` clks, `CRCOK=1` | 47.95 s |
| `test_gls_concurrent_4_lanes` | Level 2 | **PASS** | UART 1M + 10BASE-T 10M + SPI0 + I²C 400k, `LATE=(0,0)` | 81.70 s |
| `test.test_passthrough` | Level 4 | **PASS** | Tiny Tapeout `test/Makefile` `GATES=yes` (`483.31 ns` sim) | 3.36 s |

```bash
export PATH="$HOME/oss-cad-suite/bin:/usr/local/bin:/usr/bin:/bin"
export PDK_ROOT="$HOME/pdk"
make -C verification/gate_level   # Levels 1 & 2
make -C test GATES=yes            # Level 4 (Tiny Tapeout official gate-level CI check)
```

## Margin Sweeps

Parameter sweeps in `verification/margins/` producing CSV + plot (requires `numpy` + `matplotlib`; uses shared `build/rtl` via `margins/Makefile.cocotb`):

| UART Sampling Eye (`2,673` points) | DPLL Clock Recovery Margin (`976` points) | Lane Timing Isolation (`80` points) |
| :---: | :---: | :---: |
| ![UART sampling eye margin plot](margins/uart/uart_eye.png) | ![DPLL clock recovery margin plot](margins/dpll/dpll_margin.png) | ![Lane timing isolation margin plot](margins/lane_isolation/lane_st.png) |

```bash
make -C verification/margins       # all three sweeps
make -C verification/margins dpll  # single sweep (uart | dpll | lane_isolation)
```

## Top-Level & Python Tests

`test/` holds the Tiny Tapeout top-level cocotb testbench (`tb.v`, `test.py`, `Makefile`, `sram_model/`) plus `36` Python `pytest` regressions (`test_chio.py` assembler, `test_chio_timing.py` static timing checker, `test_protocols.py` ISS regression, `test_playground_sync.py` site asset parity) and the local gitignored `gate_level_netlist.v` (SHA-256 `1a2694c8...`). Combined with the `4` CRC reference tests in [`common/test_crc.py`](common/test_crc.py), the command below runs all `40` Python tests.

```bash
pytest -q test/test_chio.py test/test_chio_timing.py test/test_protocols.py test/test_playground_sync.py verification/common/test_crc.py
make test-top                # Tiny Tapeout RTL cocotb test
make -C test -B GATES=yes    # Tiny Tapeout zero-delay functional gate-level test
```

## Formal Verification & Post-Freeze Blind Trial

- **Formal proofs (`sby v0.72`):** See [`formal/README.md`](formal/README.md) (8 leaf blocks + 3-module `lane_isolation`; integrated `core.ml` not formally proved).
- **Post-freeze blind protocol trial (`drand` round `35196645`):** See [`drand/README.md`](drand/README.md).
- **Bugs found & fixed:** See [`docs/BUGS_FOUND.md`](../docs/BUGS_FOUND.md).
