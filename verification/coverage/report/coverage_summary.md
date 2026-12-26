# ChronIO Coverage Summary

Baseline code coverage (Verilator `--coverage-line --coverage-toggle`, vendor SRAM models waived via `coverage.vlt`) and 3-tier Python functional coverage across `directed/` (21 tests) and `crv/` (7 profiles).

## 1. Code Coverage (`src/project.v`)

| Metric | Directed (21) | CRV (7) | Merged |
| :--- | ---: | ---: | ---: |
| **Line** | 1345/1851 (**72.66%**) | 1453/1851 (**78.50%**) | 1484/1851 (**80.17%**) |
| **Branch** | 2992/3300 (**90.67%**) | 3115/3300 (**94.39%**) | 3154/3300 (**95.58%**) |
| **Toggle** | 46/90 (**51.11%**) | 51/90 (**56.67%**) | 63/90 (**70.00%**) |

- Uncovered lines in `src/project.v`: **367** (sample: [8128, 8130, 8307, 8309, 8584, 8586, 8588, 8590, 8592, 8594, 8596, 8598, 8600, 8602, 8604, 8606, 8608, 8610, 8612, 8638])
- Uncovered toggle points total: **27** (incl. **0** matching `bist`/`sram`/`ena`/`vpwr`/`vgnd`)

### Top 20 Uncovered Toggle Signals (`merged.dat`)

| Signal | Uncovered Toggle Points |
| :--- | ---: |
| `uio_out` | 12 |
| `uio_oe` | 12 |
| `gnd:0->1` | 1 |
| `gnd:1->0` | 1 |
| `vdd:1->0` | 1 |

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
