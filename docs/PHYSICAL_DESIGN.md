# Physical Design & Silicon Signoff

ChronIO (`tt_um_chronio`) is hardened for the **IHP 130 nm SG13CMOS5L** process on an **`8 x 4` Tiny Tapeout tile footprint** (`1.225 mm²` die area, `1.208 mm²` core area) with one embedded **4 KB (`1024 x 32`) IHP hard SRAM macro** (`RM_IHPSG13_1P_1024x32_c2_bm_bist`), targeting **60 MHz** (`CLOCK_PERIOD = 16.67 ns`).

> **Fabrication status:** The RTL (`src/project.v`, SHA-256 `9dd508567e295c82c9f8200e6fd32d63b2e8f8c30d838c9acb72e15d296762c4`) and post-PnR netlist (`test/gate_level_netlist.v`, SHA-256 `1a2694c83c802738d8e733f2a25a1e37cef4af8719f82bbc654d7a85f3dd5c3f`) are frozen and closed in LibreLane/OpenSTA. **Nothing has been fabricated yet.**

![tt_um_chronio physical layout render](../signoff/tt_um_chronio_render.png)
*LibreLane physical layout render of `tt_um_chronio` on IHP SG13CMOS5L (`8 x 4` Tiny Tapeout tiles), showing the `1024 x 32` SRAM macro placed at the bottom-left (`[3.36, 3.78]`, flipped `FS`) with custom Metal4 power stripe alignment.*

## Signoff Summary

All figures below come directly from [`signoff/metrics.json`](../signoff/metrics.json), [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt), [`signoff/power_typ.rpt`](../signoff/power_typ.rpt), [`signoff/lvs.netgen.rpt`](../signoff/lvs.netgen.rpt), and [`signoff/manufacturability.rpt`](../signoff/manufacturability.rpt).

| Check / Metric | Result | Evidence |
| :--- | :--- | :--- |
| **Setup (`nom_slow`, 1.08 V, 125 °C)** | `+0.589 ns` (**62.19 MHz**), `0` violations | [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) |
| **Setup (`nom_typ`, 1.20 V, 25 °C)** | `+6.577 ns` (**99.07 MHz**), `0` violations | [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) |
| **Setup (`nom_fast`, 1.32 V, −40 °C)** | `+9.982 ns` (**149.53 MHz**), `0` violations | [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) |
| **Hold (`nom_fast`, worst corner)** | `+0.1303 ns` (`130.3 ps`), `0` violations | [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) |
| **Hold (`nom_typ` / `nom_slow`)** | `+0.3457 ns` / `+0.7022 ns`, `0` violations | [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) |
| **Detailed Route DRC** | `0` errors | [`signoff/metrics.json`](../signoff/metrics.json) |
| **Netgen LVS** | `0` errors (`0` device/net/pin/property mismatches) | [`signoff/lvs.netgen.rpt`](../signoff/lvs.netgen.rpt) |
| **Antenna** | `0` violating nets/pins (`194` antenna cells, `72` diodes) | [`signoff/manufacturability.rpt`](../signoff/manufacturability.rpt) |
| **Disconnected Pins** | `0` | [`signoff/metrics.json`](../signoff/metrics.json) |
| **Standard Cells & Macro** | `43,348` stdcells + `1` `1024 x 32` SRAM macro | [`signoff/metrics.json`](../signoff/metrics.json) |
| **Die / Core Area & Utilization** | `1.225 mm²` die / `1.208 mm²` core (`61.92%` total, `56.92%` stdcell) | [`signoff/metrics.json`](../signoff/metrics.json) |
| **Power (`nom_typ` @ 60 MHz)** | `20.06 mW` total (`16.34 mW` internal, `3.69 mW` switching, `32.5 uW` leakage) | [`signoff/power_typ.rpt`](../signoff/power_typ.rpt) |

## Power Breakdown (`nom_typ_1p20V_25C` @ 60 MHz)

| Group | Internal | Switching | Leakage | Total | Share |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Sequential | `12.54 mW` | `0.009 mW` | `1.80 uW` | `12.55 mW` | 62.5% |
| Clock | `3.53 mW` | `3.08 mW` | `24.24 uW` | `6.63 mW` | 33.0% |
| Combinational | `0.13 mW` | `0.61 mW` | `6.07 uW` | `0.75 mW` | 3.7% |
| Macro (SRAM) | `0.13 mW` | `0.00 mW` | `0.40 uW` | `0.14 mW` | 0.7% |
| **Total** | **`16.34 mW`** | **`3.69 mW`** | **`32.49 uW`** | **`20.06 mW`** | **100.0%** |

## LibreLane Flow & SRAM PDN Integration

Configured in [`src/config.json`](../src/config.json) and [`src/pdn_cfg.tcl`](../src/pdn_cfg.tcl):
- **SRAM placement:** The `RM_IHPSG13_1P_1024x32_c2_bm_bist` macro sits at `[3.36, 3.78]` with `FS` orientation so its signal pins face upward toward the standard-cell region.
- **Custom power stripes:** [`librelane_plugin_sram_pdn.py`](../librelane_plugin_sram_pdn.py) (`Project.ExtendPowerStripes`, backed by [`odb_stripes.py`](../odb_stripes.py)) aligns Metal4 PDN stripes (`44.96 um` pitch = `4 x 11.24 um`) directly over the SRAM macro's `VDD!`, `VDDARRAY!`, and `VSS!` columns.
- **Timing closure settings:** `SYNTH_STRATEGY = "AREA 0"`, timing-driven placement (`55%` target density), post-GRT design repair and resizer timing across all three corners (`nom_slow`, `nom_typ`, `nom_fast`).

## Open Signoff Caveats

- **Design Rule Violations (DRVs) in STA:** [`signoff/sta_summary.rpt`](../signoff/sta_summary.rpt) and [`signoff/metrics.json`](../signoff/metrics.json) report `35` max-slew, `3` max-cap, and `3` max-fanout counts on `nom_slow_1p08V_125C` (`4` max-slew, `3` max-cap, and `3` max-fanout on `nom_typ_1p20V_25C`; `0` max-slew, `3` max-cap, and `3` max-fanout on `nom_fast_1p32V_m40C`). Setup and hold timing violations are `0` across all corners.
- **Magic illegal overlap entries:** `metrics.json` records `23` `magic__illegal_overlap__count` entries associated with the SRAM macro/PDK (`RUN_MAGIC_DRC` and `ERROR_ON_ILLEGAL_OVERLAPS` are disabled in `src/config.json` per the SRAM PDN flow).
- **Zero-delay GLS only:** Post-PnR gate-level simulation in [`verification/README.md#gate-level-simulation`](../verification/README.md#gate-level-simulation) verifies 4-state reset/X-propagation and cycle-exact functionality without SDF back-annotation; timing closure relies on OpenSTA above.
- **Stale `signoff/commit_id.json`:** As noted in [`signoff/README.md`](../signoff/README.md), `signoff/commit_id.json` reflects an earlier workflow run because the local hardening log bundle did not emit an updated `commit_id.json`.
