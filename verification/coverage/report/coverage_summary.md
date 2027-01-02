# ChronIO Coverage Summary

RTL-sampled code coverage (Verilator `--coverage-line --coverage-toggle`, vendor SRAM models and constant `gnd`/`vdd` tie-offs waived via `coverage.vlt`) and RTL-sampled 3-tier functional coverage (`dut.sram.A_DOUT` executed fetches + post-pass scoreboard observations) across `directed/` (21 tests) and `crv/` (9 tests).

## 1. Code Coverage (`src/project.v`)

| Metric | Directed (21) | CRV (9) | Merged |
| :--- | ---: | ---: | ---: |
| **Line** | 1345/1851 (**72.66%**) | 1668/1851 (**90.11%**) | 1686/1851 (**91.09%**) |
| **Branch** | 2992/3300 (**90.67%**) | 3128/3300 (**94.79%**) | 3162/3300 (**95.82%**) |
| **Toggle** | 45/86 (**52.33%**) | 82/86 (**95.35%**) | 86/86 (**100.00%**) |

- Uncovered lines in `src/project.v`: **165** (sample: [8128, 8130, 8307, 8309, 9622, 9624, 9626, 9628, 9630, 9632, 9634, 10628, 10630, 10632, 10634, 10636, 10638, 10809, 10811, 10813])
- Uncovered toggle points total: **0** (incl. **0** matching `bist`/`sram`/`ena`/`vpwr`/`vgnd`)

### Top 20 Uncovered Toggle Signals (`merged.dat`)

| Signal | Uncovered Toggle Points |
| :--- | ---: |
| *(none — all non-waived toggles covered)* | 0 |

## 2. Functional Coverage (3-Tier Spec Bins)

| Tier | Group | Directed | CRV | Merged | Missed Bins |
| :--- | :--- | ---: | ---: | ---: | :--- |
| `tier1_isa` | `opcodes` | 14/17 | 17/17 | **17/17** | — |
| `tier1_isa` | `alu_ops` | 10/16 | 16/16 | **16/16** | — |
| `tier1_isa` | `bit_ops` | 1/4 | 4/4 | **4/4** | — |
| `tier1_isa` | `mov_ops` | 2/4 | 4/4 | **4/4** | — |
| `tier1_isa` | `conds` | 5/16 | 16/16 | **16/16** | — |
| `tier1_isa` | `wait_modes` | 3/4 | 4/4 | **4/4** | — |
| `tier1_isa` | `link_ops` | 6/8 | 8/8 | **8/8** | — |
| `tier1_isa` | `host_cmds` | 6/7 | 7/7 | **7/7** | — |
| `tier1_isa` | `lanes` | 4/4 | 4/4 | **4/4** | — |
| `tier2_corners` | `corners` | 10/20 | 20/20 | **20/20** | — |
| `tier3_crosses` | `crosses` | 5/9 | 8/9 | **9/9** | — |
| **Total** | **All Bins** | **66/109 (60.6%)** | **108/109 (99.1%)** | **109/109 (100.0%)** | — |
