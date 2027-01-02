# Physical Signoff Files (`signoff/`)

> Full physical design write-up, multi-corner STA summary, power breakdown, SRAM PDN details, and DRV/overlap caveats live in **[`docs/PHYSICAL_DESIGN.md`](../docs/PHYSICAL_DESIGN.md)**.

## Tracked Files

- `metrics.json` — LibreLane metrics dump for the frozen 60 MHz `tt_um_chronio` run.
- `sta_summary.rpt` — Post-RCX multi-corner OpenSTA timing summary.
- `power_typ.rpt` — Typical-corner (`1.20 V`, `25 °C`) power report at `60 MHz`.
- `lvs.netgen.rpt` — Netgen LVS comparison report.
- `manufacturability.rpt` — Antenna and LVS pass summary.
- `tt_um_chronio_render.png` — Physical layout render.
- `commit_id.json` — Earlier workflow metadata (the local hardening log bundle did not emit an updated `commit_id.json`).

## Local-Only Artifacts (Gitignored)

- `runs/wokwi/final/` — GDS, DEF, netlists, SDF, LIB, SDC, LEF, and renders.
- `test/gate_level_netlist.v` — Frozen post-PnR netlist (SHA-256 `1a2694c83c802738d8e733f2a25a1e37cef4af8719f82bbc654d7a85f3dd5c3f`).
