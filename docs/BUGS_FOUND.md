# Bugs Found & Fixed

This log records real RTL, protocol-firmware, and verification-harness defects caught during ChronIO's verification campaign.

---

## 1. RTL Bug: `out.inv isr` Did Not Invert Shifted Bits

- **Status:** Fixed in [`hw/lib/core.ml`](../hw/lib/core.ml) prior to RTL freeze (`src/project.v` regenerated).
- **Caught by:** Constrained-Random Verification Profile 1 (`test_crv_datapath_isa`, Seed 2, `datapath_L1_s2`) via differential Verilator RTL vs. Python ISS ([`sw/chronio_iss.py`](../sw/chronio_iss.py)) comparison. **Missed by** all 21 directed protocol tests and all 3 margin sweeps.
- **Symptom:** Single-bit carry mismatch (`RTL: 0x78cd` vs. `ISS: 0x78dd`) traced to `ISR = 0x001F` (RTL) vs. `0x002F` (ISS) immediately after `out.inv isr, 2` with `msb_first=1`.
- **Root cause:** `hw/lib/core.ml:798` computed inverted output data `out_raw`, but `hw/lib/core.ml:958` wired un-inverted `ex_osr_data` into `isr_in_data_w` when `ex_out_isr` was asserted. `out.inv pins` and `out.inv pindirs` inverted properly, while `out.inv isr` shifted un-inverted bits.
- **Fix:** 1-line wiring change (`ex_osr_data` -> `out_raw` in `hw/lib/core.ml:958`; emitted `src/project.v` diff: 12 insertions, 12 deletions).
- **Verification:** Re-ran `test_crv_datapath_isa` Seed 2, full 15-seed CRV, and all 21 directed protocol tests — all `PASS`.

---

## 2. Firmware Bug: `usb_fs.chio` Trailing `nop [10]` Corrupted USB FS EOP

- **Status:** Fixed in [`sw/protocols/network/usb_fs.chio`](../sw/protocols/network/usb_fs.chio) (zero RTL changes).
- **Caught by:** Independent `sigrok-cli 0.7.2` decode (`verification/protocols/test_network.py`, `test_sigrok_usb_fs_12mbps` using `usb_signalling` + `usb_packet`). **Missed by** `test_usb_fs_12mbps` in the same module, because ChronIO's own Lane 1 RX stopped sampling after 3 words and only checked that SE0 appeared eventually.
- **Root cause:** A leftover `nop [10]` (copied from 1.5 Mbps `usb_ls.chio`) held the 12 Mbps differential bus in its final `K` state for ~44 clocks (~8.8 bit periods) before driving SE0, causing `sigrok-cli` to flag spurious trailing bits and a `Bit stuff error` before EOP.
- **Fix:** Removed `nop [10]` on Lane 0 so SE0 (`set pins, {DM=0, DP=0} [8]`, `0.60 us`) fires immediately after `wait ser`, and moved `wait pin2 both_low` on Lane 1 immediately after `cdr.rst` so RX catches SE0 reliably before `crc.chk`.
- **Verification:** `make -C verification/protocols FAMILY=network` (formerly `make sigrok` and `make directed`): `DATA0 [ FF A5 ] + EOP`, 0 bit-stuff errors — `PASS`.

---

## 3. Static Timing Checker Catches (Firmware `.at` Deadlines)

- **`sw/protocols/pulse/dshot.chio`:** [`sw/chio_timing.py`](../sw/chio_timing.py) statically detected a real `STATUS.LATE = 1` deadline miss at `TPER = 25` prior to fixing the bit loop. Cross-validated on the frozen Verilator RTL in [`verification/tools/test_timing.py`](../verification/tools/test_timing.py) (`TPER_min = 20`, `LATE = 0` across all 4 barrel phases at `TPER = 25`).
- **`verification/drand/programs/modbus.chio` & `wiegand.chio`:** After the blind trial (`2026-12-28`), `chio_timing.py` flagged tight initial `sync` margins before the first `set.at`. Both files were updated on `2027-01-01` (`sync 24` in `modbus.chio`, `sync 40` in `wiegand.chio`) to provide `+4` clocks of slack.

---

## 4. Verification & Coverage Hardening Catches

1. **4 unexecuted functional coverage bins masked by load-time decoding:** Switching [`verification/coverage/functional_cov.py`](../verification/coverage/functional_cov.py) from load-time `write_imem()` decoding to RTL-sampled `dut.sram.A_DOUT` fetches revealed that `XCHG`, `SYNC8`, `CRC_OSR`, and `CRC_ISR` were never executed (previously inflated to `109/109` by random `imem_burst` data words). Closed by [`verification/random/programs/isa_closure.chio`](../verification/random/programs/isa_closure.chio).
2. **`pin_matrix.chio` `PINDIRS` mask bug:** [`verification/random/programs/pin_matrix.chio`](../verification/random/programs/pin_matrix.chio) wrote `PINDIRS = 0xFF00` (open-drain bits `[15:8]`) instead of `0x00FF` (push-pull outputs `[7:0]`), leaving `uio_out[2..7]` and `uio_oe[2..7]` untoggled (`24` toggle points and `202` lines). Fixed to `0x00FF`.
3. **Mutation-testing checker gap (`CRCCHKL`/`CRCCHKH`):** Yosys `mcy` fault injection surfaced surviving mutants (`id=64` `$eq$1106` comparator and `id=112` `CRCCHKH` register) because existing tests did not assert `CRCOK = 0` on residue mismatch. Closed by [`verification/mutation/programs/survivor_killer.chio`](../verification/mutation/programs/survivor_killer.chio).
4. **Legacy Hardcaml unit testbench (`hw/tb/jump_tb.py`, later removed):** Had a hardcoded FIFO depth mismatch that was corrected during verification hardening; superseded by formal proofs and full-chip suites.
5. **GLS Ethernet testbench frame length:** Initial `test_gls_ethernet_10mbps` sent a 4-word frame to `ethernet.chio` (which expects `cmp R0, 6` words = 4 payload + 2 FCS). Updated the testbench to send the 6-word frame.
