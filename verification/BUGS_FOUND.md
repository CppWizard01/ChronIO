# ChronIO Verification — Bugs Found

Log of real RTL bugs caught by the verification suite and fixed in Hardcaml (`hw/` → `src/project.v`).

---

## Bug #1 — `out.inv isr` did not invert shifted bits

- **Status:** Fixed (`hw/lib/core.ml`, `src/project.v` regenerated)
- **Found by:** CRV Profile 1 (`test_crv_datapath_isa`, Seed #2, `datapath_L1_s2`) via differential Verilator RTL vs. Python ISS (`sw/chronio_iss.py`) comparison. Missed by all 21 directed protocol tests and 3 Shmoo sweeps.
- **Symptom:**
  ```text
  [seed=2 datapath_L1_s2] RTL vs ISS mismatch!
    RTL: ['0x78cd', '0x1d76', '0xadf5', '0x2']
    ISS: ['0x78dd', '0x1d76', '0xadf5', '0x2']
  ```
  Single-bit carry mismatch traced to `R3 = ISR = 0x001F` (RTL) vs. `0x002F` (ISS) immediately after `out.inv isr, 2` with `msb_first=1` (`0x9DC7 ^ 0x001F + 0xDAF5 = 0x78CD` vs. `0x9DC7 ^ 0x002F + 0xDAF5 = 0x78DD`).
- **Root Cause:**
  - `hw/lib/core.ml:798` computes `out_raw = mux2 (ex_is_out.value &: (ex_io_op.value ==:. 2)) ~:ex_osr_data ex_osr_data` for `out.inv` (`op == 2`).
  - `hw/lib/core.ml:958` wired un-inverted `ex_osr_data` instead of `out_raw` into `isr_in_data_w` when `ex_out_isr` was asserted.
  - Consequently, `out.inv pins` and `out.inv pindirs` inverted properly, while `out.inv isr` silently shifted un-inverted bits into `ISR`.
- **Fix (1 line in `hw/lib/core.ml:958`):**
  ```ocaml
  - isr_in_data_w.(l) <== mux2 bit_isr_shift bit_isr_data (mux2 wake replay_val (mux2 (lane_issue &: ex_out_isr) ex_osr_data ex_in_val));
  + isr_in_data_w.(l) <== mux2 bit_isr_shift bit_isr_data (mux2 wake replay_val (mux2 (lane_issue &: ex_out_isr) out_raw ex_in_val));
  ```
  `hw/lib/shift.ml:90` already masks `isr_in_data` to `cnt` bits via `isr_mask`, so wiring `out_raw` affects only `out.inv isr`. Emitted `src/project.v` diff: **12 insertions, 12 deletions**.
- **Verification:**
  - `make -C verification/crv SEED=2 COCOTB_TEST_FILTER=test_crv_datapath_isa` → `PASS`
  - `make -C verification/crv SEEDS=15` → `TESTS=7 PASS=7 FAIL=0 SKIP=0` (91 randomized/corner runs)
  - `make -C verification/directed ALL=1` → `TESTS=21 PASS=21 FAIL=0 SKIP=0`

---

*Future bugs caught by `formal/`, `gls/`, `mutation/`, or expanded `crv/` regressions will be appended here.*
