# Static Timing Checker (`chio timing`)

[`sw/chio_timing.py`](../sw/chio_timing.py) is a zero-dependency static Worst-Case Execution Time (WCET) and `.at` deadline analyzer for ChronIO `.chio` firmware. It checks every feasible control-flow path between timed events before simulation so deadline misses (`STATUS.LATE = 1`) are caught at compile time.

## Timing Model

The analyzer models ChronIO's exact 4-stage barrel TDM hardware behavior from [`hw/lib/core.ml`](../hw/lib/core.ml), [`hw/lib/ctx.ml`](../hw/lib/ctx.ml), and [`hw/lib/timebase.ml`](../hw/lib/timebase.ml):

- **Instruction cost:** Every non-blocking instruction with inline `[delay]` `d` (`0..31`) costs exactly `4 * (1 + d)` system clocks.
- **Zero branch penalty:** `JMP`, `CALL`, `RET`, and hardware `LOOP` (`repeat N { ... }`) wrap cost `0` extra clocks; `LOOP` setup itself costs `4 * (1 + d)`.
- **Call stack:** Context-sensitive `CALL`/`RET` traversal up to the hardware depth of `4`.
- **1-deep `pend_vld` buffer:** Non-blocking `.at` instructions (`set.at`, `out.at`) can overlap execution with a pending pin event. The checker solves worst-case arrival times across the timed-event graph via Bellman-Ford fixed-point propagation.
- **Blocking `.at` wakeup jitter:** Blocking `.at` instructions (`in.at`, `xchg.at`) and `wait.sync` include worst-case `+4` clocks of `at_replay` wakeup jitter when releasing from a parked state.
- **Affine `TCMP` tracking:** Tracks additive `mov TCMP` offsets (such as UART RX's `+TPER / 2` mid-bit sampling shift).

## Status Semantics

Every lane in a `.chio` file receives one of four statuses:

| Status | Meaning |
| :--- | :--- |
| **`NO_AT`** | Lane contains no `.at` instructions. |
| **`PASS`** | Every statically reachable path between timed events meets its deadline (`slack >= 0`) with **no** open-wait assumptions. |
| **`ASSUMED`** | Every path meets its deadline (`slack >= 0`) **under explicit assumptions** listed in the `NOTE` column (e.g., `fifo_assume`: blocking `pull`/`push` does not stall because the host pre-filled/drained the FIFO; or an open-ended `wait pin`/`evt`/`ser`). |
| **`FAIL`** | At least one path violates a deadline (`slack < 0`), forms a positive-drift `.at` cycle, violates `sync #K`, uses `wait time` before `.at` without `sync`, or sets `TPER >= 32768`. Causes non-zero exit code (`1`). |

Reporting `PASS` and `ASSUMED` separately prevents the checker from claiming an unconditional proof when a loop contains a blocking FIFO or pin wait.

## Protocol Library Sweep Results

Running `python3 sw/chio_timing.py sw/protocols verification/drand/programs` across all **71** `.chio` files (**89** total lanes) yields:

- **`PASS`:** **25** lanes (**20** protocols)
- **`ASSUMED`:** **21** lanes (**21** protocols, all `fifo_assume`, 1–4 blocking FIFO ops inside timed loops)
- **`FAIL`:** **0** lanes
- **`NO_AT`:** **43** lanes (**26** protocols)

### Per-Lane Breakdown (All 46 `.at`-Using Lanes)

| File | Lane | Status | `TPER` | `TPER_min` | Max Rate @ 60 MHz | Worst Slack | `MAXSEG` | Note |
| :--- | :-: | :---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `sw/protocols/audio/spdif.chio` | 0 | `ASSUMED` | 80 | 58 | 1.03 MHz | +4 | 92 | `fifo_assume (1)` |
| `sw/protocols/concurrent.chio` | 0 | `PASS` | 60 | 4 | 15.00 MHz | +12 | 8 | — |
| `sw/protocols/concurrent.chio` | 3 | `PASS` | 50 | 8 | 7.50 MHz | +12 | 8 | — |
| `sw/protocols/debug/swim.chio` | 0 | `ASSUMED` | 48 | 32 | 1.88 MHz | +8 | 60 | `fifo_assume (1)` |
| `sw/protocols/debug/updi.chio` | 0 | `ASSUMED` | 521 | 16 | 3.75 MHz | +12 | 28 | `fifo_assume (1)` |
| `sw/protocols/devices/adb.chio` | 0 | `PASS` | 300 | 18 | 3.33 MHz | +16 | 28 | — |
| `sw/protocols/devices/am230x.chio` | 0 | `ASSUMED` | 600 | 46 | 1.30 MHz | +8 | 64 | `fifo_assume (1)` |
| `sw/protocols/devices/arinc429.chio` | 0 | `PASS` | 300 | 22 | 2.73 MHz | +0 | 40 | — |
| `sw/protocols/devices/dcc.chio` | 0 | `ASSUMED` | 120 | 44 | 1.36 MHz | +0 | 68 | `fifo_assume (1)` |
| `sw/protocols/devices/gpib.chio` | 0 | `PASS` | 36 | 12 | 5.00 MHz | +8 | 20 | — |
| `sw/protocols/devices/hd44780.chio` | 0 | `ASSUMED` | 36 | 14 | 4.29 MHz | +4 | 24 | `fifo_assume (2)` |
| `sw/protocols/devices/maple_bus.chio` | 0 | `PASS` | 48 | 32 | 1.88 MHz | +20 | 60 | — |
| `sw/protocols/devices/mil1553.chio` | 0 | `PASS` | 30 | 18 | 3.33 MHz | +16 | 32 | — |
| `sw/protocols/devices/n64.chio` | 0 | `PASS` | 60 | 24 | 2.50 MHz | +8 | 44 | — |
| `sw/protocols/devices/sent.chio` | 0 | `ASSUMED` | 180 | 40 | 1.50 MHz | +8 | 60 | `fifo_assume (1)` |
| `sw/protocols/network/can_fd.chio` | 0 | `ASSUMED` | 30 | 14 | 4.29 MHz | +8 | 24 | `fifo_assume (4)` |
| `sw/protocols/network/hdmi_cec.chio` | 0 | `ASSUMED` | 6000 | 38 | 1.58 MHz | +8 | 72 | `fifo_assume (1)` |
| `sw/protocols/network/knx.chio` | 0 | `PASS` | 1050 | 36 | 1.67 MHz | +52 | 48 | — |
| `sw/protocols/network/knx.chio` | 1 | `PASS` | 1050 | 36 | 1.67 MHz | +52 | 48 | — |
| `sw/protocols/pulse/dcf77.chio` | 0 | `ASSUMED` | 30000 | 78 | 769.2 kHz | +8 | 112 | `fifo_assume (1)` |
| `sw/protocols/pulse/dshot.chio` | 0 | `PASS` | 25 | 20 | 3.00 MHz | +5 | 32 | — |
| `sw/protocols/pulse/em4100.chio` | 0 | `PASS` | 15360 | 38 | 1.58 MHz | +8 | 72 | — |
| `sw/protocols/pulse/ir_rc5.chio` | 0 | `PASS` | 26670 | 24 | 2.50 MHz | +12 | 44 | — |
| `sw/protocols/pulse/iso14443a.chio` | 0 | `ASSUMED` | 142 | 42 | 1.43 MHz | +16 | 80 | `fifo_assume (1)` |
| `sw/protocols/pulse/morse.chio` | 0 | `PASS` | 3000 | 12 | 5.00 MHz | +8 | 20 | — |
| `sw/protocols/pulse/onewire_link.chio` | 0 | `ASSUMED` | 120 | 30 | 2.00 MHz | +8 | 52 | `fifo_assume (1)` |
| `sw/protocols/pulse/pwm.chio` | 0 | `PASS` | 60 | 15 | 4.00 MHz | +8 | 24 | — |
| `sw/protocols/pulse/qi.chio` | 0 | `ASSUMED` | 15000 | 52 | 1.15 MHz | +8 | 80 | `fifo_assume (1)` |
| `sw/protocols/pulse/sirc.chio` | 0 | `PASS` | 18000 | 24 | 2.50 MHz | +8 | 36 | — |
| `sw/protocols/pulse/ws2818.chio` | 0 | `ASSUMED` | 25 | 20 | 3.00 MHz | +8 | 36 | `fifo_assume (1)` |
| `sw/protocols/serial/dmx512.chio` | 0 | `ASSUMED` | 240 | 16 | 3.75 MHz | +8 | 20 | `fifo_assume (1)` |
| `sw/protocols/serial/i2c.chio` | 0 | `PASS` | 50 | 8 | 7.50 MHz | +12 | 8 | — |
| `sw/protocols/serial/i3c_sdr.chio` | 0 | `PASS` | 32 | 22 | 2.73 MHz | +20 | 48 | — |
| `sw/protocols/serial/iso7816.chio` | 0 | `PASS` | 16 | 8 | 7.50 MHz | +12 | 12 | — |
| `sw/protocols/serial/iso7816.chio` | 1 | `PASS` | 512 | 24 | 2.50 MHz | +24 | 24 | — |
| `sw/protocols/serial/midi.chio` | 0 | `ASSUMED` | 1920 | 12 | 5.00 MHz | +12 | 20 | `fifo_assume (1)` |
| `sw/protocols/serial/sdi12.chio` | 0 | `ASSUMED` | 25000 | 32 | 1.88 MHz | +8 | 60 | `fifo_assume (1)` |
| `sw/protocols/serial/uart.chio` | 0 | `PASS` | 521 | 4 | 15.00 MHz | +12 | 8 | — |
| `sw/protocols/serial/uart.chio` | 1 | `PASS` | 521 | 8 | 7.50 MHz | +513 | 24 | — |
| `verification/drand/programs/dali.chio` | 0 | `PASS` | 25000 | 24 | 2.50 MHz | +12 | 44 | — |
| `verification/drand/programs/graycode.chio` | 0 | `PASS` | 60 | 4 | 15.00 MHz | +8 | 4 | — |
| `verification/drand/programs/ir_nec.chio` | 0 | `ASSUMED` | 16875 | 28 | 2.14 MHz | +8 | 52 | `fifo_assume (1)` |
| `verification/drand/programs/ir_rc6.chio` | 0 | `PASS` | 26667 | 24 | 2.50 MHz | +12 | 44 | — |
| `verification/drand/programs/lin.chio` | 0 | `ASSUMED` | 3125 | 12 | 5.00 MHz | +12 | 20 | `fifo_assume (1)` |
| `verification/drand/programs/modbus.chio` | 0 | `ASSUMED` | 521 | 16 | 3.75 MHz | +4 | 28 | `fifo_assume (1)` |
| `verification/drand/programs/wiegand.chio` | 0 | `ASSUMED` | 6000 | 28 | 2.14 MHz | +4 | 52 | `fifo_assume (2)` |

## Real Firmware Issues Caught & RTL Cross-Validation

1. **RTL boundary cross-validation ([`verification/tools/test_timing.py`](../verification/tools/test_timing.py)):** Checks `STATUS.LATE` directly on the frozen Verilator RTL across all 4 barrel phases (`sync 16..19`):
   - `ws2818.chio` (buffered `AT_NB`): predicted `TPER_min = 20` -> `LATE=0` at `20`, `LATE=1` at `19`.
   - Tight `in.at` loop (blocking `AT_BLK`): predicted `TPER_min = 8` -> `LATE=0` at `8`, `LATE=1` at `7`.
   - `dshot.chio`: statically caught a real `LATE=1` bug at `TPER=25` prior to fixing the loop; after the firmware fix, `TPER_min = 20` and `LATE=0` across all 4 phases at `TPER=25` (tripping `LATE=1` at `17`).
2. **Post-trial blind-firmware `sync` updates:** After the `drand` blind trial (`2026-12-28`), `chio_timing.py` flagged insufficient initial `sync` margin on two blind-trial files: [`verification/drand/programs/modbus.chio`](../verification/drand/programs/modbus.chio) (`sync 24`, 20 clocks to first `set.at`, `+4` slack) and [`verification/drand/programs/wiegand.chio`](../verification/drand/programs/wiegand.chio) (`sync 40`, 36 clocks to first `set.at`, `+4` slack), which were updated on `2027-01-01`.

## Running the Checker

```bash
make timing                                                # pytest unit tests + full protocol sweep
python3 -m sw.chio timing sw/protocols/pulse/ws2818.chio --verbose
python3 sw/chio_timing.py --json sw/protocols verification/drand/programs
```
