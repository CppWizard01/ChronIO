# Post-Freeze `drand` Blind Generality Trial

This directory demonstrates that **ChronIO** implements **8 blindly drawn, previously unseen protocols** purely in `.chio` firmware on the frozen RTL (`src/project.v`, SHA-256 `9dd50856...`, **0 RTL changes**), verified on Verilator RTL simulation and independently decoded at exact **60 MHz physical timing** by `sigrok-cli 0.7.2`.

## Blind-Draw Provenance

1. **Before drawing:** [`commitment.json`](commitment.json) committed to a 20-protocol candidate pool, `draw_count = 8`, the frozen RTL/netlist SHA-256 hashes, and a **future** `drand` Quicknet round (`35196645`, created when `latest_round_at_commit = 35196639`, verified `HTTP 425 Too Early` before publication).
2. **After publication:** [`draw.py`](draw.py) fetched round `35196645` ([`beacon.json`](beacon.json)), verified `sha256(signature) == randomness`, and deterministically selected 8 protocols ([`draw_result.json`](draw_result.json)).
3. **At simulation runtime:** `verify_rtl_frozen()` in [`drand_tb.py`](drand_tb.py) re-hashes `src/project.v` and asserts an exact match against `commitment.json` before every test.

| Field | Value |
| :--- | :--- |
| `drand` Network | Quicknet (`52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`) |
| Latest Round at Commit | `35196639` (`2026-12-27T17:41:24.866935+00:00`) |
| Committed Future Round | `35196645` |
| Beacon `randomness` | `e7b55eb9325a930a4361e58d527480892cb79cbe8e70339103d5d9fd60422ff3` |
| Beacon BLS `signature` | `83eab61776b292574977942663a9b4481bf9e226cf53cc97a89dfd1af634967d961dcbcb739492c8863a7da8d0b8e5d8` |
| Frozen `src/project.v` SHA-256 | `9dd508567e295c82c9f8200e6fd32d63b2e8f8c30d838c9acb72e15d296762c4` |
| Frozen `test/gate_level_netlist.v` SHA-256 | `1a2694c83c802738d8e733f2a25a1e37cef4af8719f82bbc654d7a85f3dd5c3f` |
| Selection Algorithm | `random.Random(int(randomness, 16)).sample(pool, 8)` |
| Candidate Pool (20) | `onewire_link`, `dali`, `ir_nec`, `ir_rc5`, `ir_rc6`, `mdio`, `microwire`, `wiegand`, `dmx512`, `midi`, `lin`, `modbus`, `spdif`, `tdm_audio`, `am230x`, `graycode`, `morse`, `max7219`, `ssi32`, `pwm` |
| Drawn Protocols (8) | `lin`, `ir_rc6`, `dali`, `graycode`, `ir_nec`, `wiegand`, `modbus`, `max7219` |

## Results — 8/8 PASS (Verilator + `sigrok-cli 0.7.2`)

Full clean run: `TESTS=8 PASS=8 FAIL=0 SKIP=0`, `90,090,200.01 ns` simulated, `348.92 s` wall-clock (`258,199.40 ns/s`).

| # | Protocol | Firmware | Words | Physical Timing @ 60 MHz | `sigrok-cli` Decoder Stack | Verified Decoded Output | Runtime |
| :-: | :--- | :--- | :-: | :--- | :--- | :--- | :-: |
| 1 | **LIN 2.0** | [`lin.chio`](programs/lin.chio) | 28 | `19,200 baud` (`TPER=3125`) | `uart:rx=0:baudrate=19200,lin:version=2` | `Break condition`, `Sync`, `ID: 12 Parity: 2 (ok)`, `0x34`, `0xAB`, `Checksum: 0x8D` | 12.95 s |
| 2 | **IR RC-6 (Mode 0)** | [`ir_rc6.chio`](programs/ir_rc6.chio) | 47 | `t = 444.4 us` (`TPER=26667`) | `ir_rc6:ir=0:polarity=active-high` | `Synchronisation`, `Startbit`, `Field: 0`, `Toggle: 1`, `Address: 04`, `Data: 5A` | 67.31 s |
| 3 | **DALI** | [`dali.chio`](programs/dali.chio) | 35 | `1,200 bps` Manchester (`TPER=25000`) | `dali:dali=0:polarity=active-low` | `Startbit=1`, `Short Addr=2`, `Level=128` (`0x0480`) | 43.60 s |
| 4 | **Graycode Quadrature** | [`graycode.chio`](programs/graycode.chio) | 24 | `1.0 us/edge` (`TPER=60`) | `graycode:d0=0:d1=1:edges=4` | `+8 forward, -4 reverse -> counts [0,1,2,3,4,5,6,7,8,7,6,5]` | 0.54 s |
| 5 | **IR NEC** | [`ir_nec.chio`](programs/ir_nec.chio) | 43 | `0.5t = 281.25 us` (`TPER=16875`) | `ir_nec:ir=0:polarity=active-low` | `Leader`, `Addr=0x12 (~0xED)`, `Cmd=0x34 (~0xCB)` | 174.95 s |
| 6 | **Wiegand-26** | [`wiegand.chio`](programs/wiegand.chio) | 51 | `100 us` pulse, `500 us` gap (`TPER=6000`) | `wiegand:d0=0:d1=1:active=low:bitwidth_ms=1` | `26 bits 01010100101010101101010101` (facility `0xA9`, card `0x55AA`) | 44.65 s |
| 7 | **Modbus RTU** | [`modbus.chio`](programs/modbus.chio) | 42 | `115,200 baud` (`TPER=521`) | `uart:tx=0:baudrate=115200,modbus:cschannel=TX` | `Read Holding Registers`, addr `0x10`, on-chip HW CRC-16 `0xCEC5` (`CRC correct`) | 4.19 s |
| 8 | **MAX7219 LED Matrix** | [`max7219.chio`](programs/max7219.chio) | 21 | 16-bit SPI Mode 0 | `spi:clk=0:mosi=1:cs=2:cpol=0:cpha=0,max7219` | `Shutdown: off`, `Intensity: max`, `Digit 1: 07` | 0.65 s |

## Technical Notes

- **Zero RTL changes:** All 8 protocols run on the unmodified frozen `tt_um_chronio` RTL compiled in `build/rtl/Vtop`.
- **Original blind-trial file status:** Six firmware files are exact untouched original blind-trial versions from the draw run: [`lin.chio`](programs/lin.chio), [`ir_rc6.chio`](programs/ir_rc6.chio), [`dali.chio`](programs/dali.chio), [`graycode.chio`](programs/graycode.chio), [`ir_nec.chio`](programs/ir_nec.chio), and [`max7219.chio`](programs/max7219.chio). Two files were edited on `2027-01-01` (after the `2026-12-27`/`2026-12-28` draw and initial pass) to add initial `sync` slack flagged by [`sw/chio_timing.py`](../../sw/chio_timing.py): [`modbus.chio`](programs/modbus.chio) (`sync 24`, `+4` clocks slack) and [`wiegand.chio`](programs/wiegand.chio) (`sync 40`, `+4` clocks slack). No RTL changes were made.
- **Directory-layout import updates:** During the `verification/` reorganization, only import/include paths changed in this folder: [`drand_tb.py`](drand_tb.py) (`from verification.common.driver import ChronIODriver`) and [`Makefile`](Makefile) (`include ../common/sim.mk`). No test logic or `commitment.json`/`beacon.json`/`draw_result.json` files were modified.
- **16-bit signed `TIME` half-range (`ir_nec.chio`):** ChronIO's hardware comparator uses `delta_neg = msb(tcmp - time)`, so `TPER` must be `< 32768`. Because one full NEC unit (`562.5 us`) is `33,750` clocks at 60 MHz, [`ir_nec.chio`](programs/ir_nec.chio) ticks at half-units (`TPER = 16875`, exact `281.25 us`) and emits 2 ticks per NEC unit (`1t` = 2 ticks, `3t` = 6, `8t` = 16, `16t` = 32).
- **Upstream `sigrok-cli` teardown quirk (`graycode`):** Ubuntu's `sigrok-cli 0.7.2` / `libsigrokdecode 0.5.3` aborts during process teardown on the `graycode` decoder with `SIGABRT (-6): free(): invalid pointer` after flushing all decoded annotations to `stdout` (reproducible with bare `-P graycode`). `run_sigrok()` passes `allow_teardown_sigabrt=True` only for `test_drand_graycode` and strictly verifies the full decoded count sequence `[0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 6, 5]`.
- **Hardware CRC-16 offload (`modbus.chio`):** Computes the Modbus CRC-16 (`0xA001`, init `0xFFFF`) directly on-chip using `crc.rst` / `crc.reg` and appends `[CRC_LO, CRC_HI]` (`0xC5`, `0xCE`), passing `sigrok`'s `CRC correct` check.
- **LIN Break framing (`lin.chio`):** The `uart` decoder emits an expected `Frame error` on the intentional 14-bit dominant LIN BREAK; `test_drand_lin` validates all `lin-1:` annotations (`Break condition`, `Sync`, `ID: 12 Parity: 2 (ok)`, `Data: 0x34`, `Data: 0xAB`, `Checksum: 0x8D`) with zero LIN errors.

## Reproduction

```bash
# Re-verify the published beacon and deterministic draw (does not overwrite commitment.json)
python3 verification/drand/draw.py --draw

# Run all 8 blind-drawn protocol tests against frozen RTL + sigrok-cli 0.7.2
make -C verification/drand
```

See [`docs/PROTOCOLS.md`](../../docs/PROTOCOLS.md) for the full 67-protocol catalog (including the 12 non-blind pool protocols organized by family in `sw/protocols/`).
