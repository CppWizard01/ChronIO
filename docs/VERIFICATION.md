# ChronIO Verification Methodology & Results

> **Canonical reference:** All verification suites, results tables, caveats, coverage/mutation breakdowns, gate-level model hashes, margin plots, and run commands live in **[`verification/README.md`](../verification/README.md)**.

Summary pointers:
- **Full suite table, caveats, and commands:** [`verification/README.md`](../verification/README.md)
- **Generated 67-protocol results table:** [`docs/RESULTS.md`](RESULTS.md) ([`verification/results.json`](../verification/results.json))
- **Formal proofs (`sby v0.72`, 9/9 PASS; `core.ml` not proved):** [`verification/formal/README.md`](../verification/formal/README.md)
- **Post-freeze blind protocol trial (`drand` round `35196645`, 8/8 PASS):** [`verification/drand/README.md`](../verification/drand/README.md)
- **Static `.at` timing checker:** [`docs/TIMING_CHECKER.md`](TIMING_CHECKER.md)
- **Bugs found & fixed:** [`docs/BUGS_FOUND.md`](BUGS_FOUND.md)

**Status boundary:** Formal proofs cover 8 leaf blocks plus 3-module `lane_isolation` (not integrated `core.ml`). Gate-level simulation is zero-delay functional GLS (timing closed by OpenSTA). **Nothing has been fabricated yet, and FPGA hardware testing has not been done yet.**
