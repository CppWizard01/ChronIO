# Hardware Freeze Signoff (`3ace70f`)

LibreLane signoff reports for the frozen **60 MHz** `tt_um_chronio` tapeout candidate (`IHP SG13CMOS5L`, `8×4` Tiny Tapeout tiles, workflow run `50648136255`).

| Check / Metric | Result |
|---|---|
| **Setup (`nom_slow`, 1.08 V, 125 °C)** | `+0.305 ns` (**61.11 MHz**), `0` violations |
| **Setup (`nom_typ`, 1.20 V, 25 °C)** | `+6.272 ns` (**96.18 MHz**), `0` violations |
| **Setup (`nom_fast`, 1.32 V, −40 °C)** | `+9.868 ns` (**147.01 MHz**), `0` violations |
| **Hold (`nom_fast`, worst corner)** | `+0.0416 ns` (`41.6 ps`), `0` violations |
| **Detailed Route DRC** | `0` |
| **Netgen LVS** | `0` errors (`0` device/net/pin/property mismatches) |
| **Antennas** | `0` violations (`211` antenna cells / `74` diodes) |
| **Disconnected Pins** | `0` |
| **Area & Utilization** | `61.08%` (`43,043` stdcells + `1` `1024×32` SRAM macro on `1.225 mm²`) |
| **Power (`nom_typ` @ 60 MHz)** | `20.09 mW` (`16.34 mW` internal, `3.71 mW` switching, `32.8 µW` leakage) |

## Tracked Reports (`signoff/`)
- `commit_id.json` — exact workflow and commit metadata (`3ace70f`)
- `metrics.json` — full LibreLane metrics dump
- `sta_summary.rpt` — post-RCX multi-corner timing & DRV summary
- `power_typ.rpt` — typical-corner power breakdown
- `manufacturability.rpt` — antenna / LVS summary
- `lvs.netgen.rpt` — Netgen LVS comparison report
- `tt_um_chronio_render.png` — LibreLane layout render

## Local-Only Large Artifacts (Gitignored)
Large binaries and netlists are staged locally in gitignored paths:
- `runs/wokwi/final/` — `gds/tt_um_chronio.gds`, `def/tt_um_chronio.def`, `nl/tt_um_chronio.nl.v`, `pnl/tt_um_chronio.pnl.v`, `sdf/`, `lib/`, `sdc/`, `lef/`, `metrics.*`, `render/`
- `test/gate_level_netlist.v` — post-PnR netlist used by `test/Makefile` (`GATES=yes`)
