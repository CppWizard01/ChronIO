# Formal Verification (SymbiYosys / SBY v0.72)

Each suite has `<block>_formal.sv` (wrapper, reference model, assertions, covers) and `<block>.sby`. Verilog under test is freshly emitted from Hardcaml into `build/formal/` by `hw/bin/emit.exe`.

## Frozen-RTL Tie-In

`make -C verification/formal check-frozen` verifies bit-for-bit equality between `emit.exe top` and the frozen RTL source:

```text
Frozen RTL match: 9dd508567e295c82c9f8200e6fd32d63b2e8f8c30d838c9acb72e15d296762c4  src/project.v
```

## Results — 9/9 Suites PASS (Prove & Cover)

All 8 sequential suites are **genuinely unbounded proofs** (zero BMC-only fallbacks). `alu` is purely combinational, so `mode bmc` at `depth 1` is an exhaustive proof over the full input space.

| Suite | Prove Mode / Engine | Unbounded? | Prove | Cover | Prove Time | Key Properties |
| :--- | :--- | :-: | :-: | :-: | :-: | :--- |
| **`alu`** | `bmc` depth 1 (`smtbmc bitwuzla`) | Exhaustive (comb.) | **PASS** | **PASS** | 1 s | All 16 ALU opcodes, flags (`Z`, `C`) |
| **`fifo`** | `prove` (`abc pdr`) | **Yes** | **PASS** | **PASS** | 76 s | Ordering, count bounds, full/empty, overflow/underflow safety |
| **`timebase`** | `prove` (`smtbmc bitwuzla`, base+induct) | **Yes** | **PASS** | **PASS** | 2 s | 16-bit `TIME` advance, `TPER`/`TCMP`/`TSTAMP`, `at_due`/`at_late`/`at_fire` |
| **`shift`** | `prove` (`abc pdr`) | **Yes** | **PASS** | **PASS** | 2 s | OSR/ISR LSB/MSB-first shifts, autopull/autopush counts |
| **`crc`** | `prove` (`smtbmc bitwuzla`, base+induct) | **Yes** | **PASS** | **PASS** | 19 s | Programmable poly LFSR step, reset modes, residue check |
| **`wait`** | `prove` (`smtbmc bitwuzla`, base+induct) | **Yes** | **PASS** | **PASS** | 1 s | `PIN1`/`PIN2`/`SYNC8`/`STATUS` match, timeout, `sync_tcmp` |
| **`host_spi`** | `prove` (`abc pdr`) | **Yes** | **PASS** | **PASS** | 2 s | Host SPI FSM framing, `CS_n` abort recovery, IMEM/FIFO strobes |
| **`line_codec`** | `prove` (`abc pdr`) | **Yes** | **PASS** | **PASS** | 2 s | Bit-stuffing, NRZ/NRZI/Manchester LUT, DPLL phase tracking |
| **`lane_isolation`** | `prove` (`abc pdr`) | **Yes** | **PASS** | **PASS** | 5 s | **Lane non-interference** (see below) |

## `lane_isolation` — Unbounded Multi-Lane Non-Interference Proof

[`lane_isolation_formal.sv`](lane_isolation_formal.sv) proves ChronIO's headline isolation claim across 3 modules:

1. **Per-lane GPR bank (`chronio_regfile`):** For any symbolic `(* anyconst *)` `(victim_lane, victim_reg)`, writes to any other lane never corrupt `victim_val` on `rs`, `rt`, `x`, or `y` reads.
2. **Twin-instance 4-lane GPIO matrix (`chronio_gpio_ctrl`):** Two instances run with identical victim lane inputs and completely independent arbitrary symbolic aggressor activity on the other 3 lanes (disjoint pin masks). Proves unbounded equality of the victim's `uo_out`, `uio_out`, `uio_oe`, plus input synchronizer equality, 4-lane open-drain safety (never actively driving `1` when all 4 lanes select open-drain), and Host SPI `MISO`/`IRQ` priority on `uo[1:0]`.
3. **Per-lane context freeze (`chronio_ctx`):** Outside a lane's barrel-TDM slot (with no Host SPI write targeting that lane), `pc`, `en`, `halt`, `dly_cnt`, `z`, `c`, `t`, and `late` are strictly unchanged; `halt` and `late` are sticky until reset/reconfigure.

## Reproduction

```bash
export PATH="$HOME/.opam/chronio-5.1.1/bin:$HOME/oss-cad-suite/bin:$PATH"
make -C verification/formal check-frozen
make formal                              # runs all 9 suites (prove + cover)
make -C verification/formal lane_isolation
```

Work directories `*_prove/`, `*_cover/` and status DBs are git-ignored.

> **Scope note:** Formal verification covers these 8 leaf blocks plus 3-module `lane_isolation` (`regfile`, `gpio_ctrl`, `ctx`), **not** the integrated top-level `core.ml`. See [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md) for the full verification overview.
