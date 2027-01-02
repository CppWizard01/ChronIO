# Programming Guide: Adding a New Protocol

This guide walks end-to-end through implementing, statically timing-checking, simulating, and verifying a new protocol on ChronIO without changing any hardware RTL. As a concrete worked example, we trace **WS2818 / WS2812B 800 kHz addressable LED transmission** ([`sw/protocols/pulse/ws2818.chio`](../sw/protocols/pulse/ws2818.chio)).

## Step 1: Plan Timing, Lanes, and Pins

Before writing code, check three hardware constraints at the **60 MHz** core clock (`16.67 ns` per clock):

1. **Choose a lane:**
   - Need hardware `.ser` bit-streaming, programmable line coding (NRZI/Manchester/etc.), bit-stuffing, DPLL, or hardware CRC? Use **Lane 0 or Lane 1** (link lanes).
   - Pure timed GPIO or parallel I/O? Any lane **0–3** works.
2. **Choose pins:**
   - Avoid `ui[2:0]` and `uo[0]` (reserved for Host SPI) and `uo[1]` (`HOST_IRQ`).
   - Use `uo[7:2]` for push-pull outputs, `ui[7:3]` for inputs, and `uio[7:0]` for bidirectional or open-drain pins.
3. **Choose `TPER` (tick period in 60 MHz clocks):**
   - Must satisfy `4 <= TPER < 32768` (minimum 4 clocks per barrel TDM slot; maximum 32,767 due to 16-bit signed `TCMP - TIME` comparison).
   - For WS2818 at 800 kHz: 1 bit = `1.25 us` = `75` clocks = `3` ticks of **`TPER = 25`** (`416.7 ns` per tick):
     - Logic `'0'`: High for 1 tick (`417 ns`), Low for 2 ticks (`833 ns`).
     - Logic `'1'`: High for 2 ticks (`833 ns`), Low for 1 tick (`417 ns`).

```text
Tick:        T+0          T+25         T+50         T+75
Bit '0':  ___|¯¯¯¯¯¯¯¯¯¯¯¯|_________________________|¯¯¯
Bit '1':  ___|¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯¯|____________|¯¯¯
Instruction:  set.at 1     out.at 1     set.at 0
```

## Step 2: Write the `.chio` Firmware

Create a `.chio` file (see [`CHIO_LANGUAGE.md`](CHIO_LANGUAGE.md) for full syntax). Here is [`sw/protocols/pulse/ws2818.chio`](../sw/protocols/pulse/ws2818.chio):

```asm
// WS2818 / WS2812B 800 kHz GRB LED Driver — exact .at timing (0-clock jitter)
.const TPER 25
.pin DIN = uo[2]

.lane 0 // TX: pulls 3 bytes [G, R, B], streams 24 bits MSB-first, pushes STATUS
    .pincfg out=DIN set=DIN
    .sercfg msb_first
    .set TPER = TPER
    set pins, {DIN=0}

    ldi R3, 3
    pull                        // pull G byte from host TX FIFO into OSR
    mov R0, OSR
    shl R0, R0, 8               // left-align byte to bits [15:8] for MSB-first shift
    mov OSR, R0
    sync 16                     // set TCMP = TIME + 16 (anchor first rising edge)

pix_loop:
    repeat 8 {
        set.at pins, {DIN=1}    // T+0: rising edge
        out.at pins, 1          // T+25: stays HIGH for '1', drops LOW for '0'
        set.at pins, {DIN=0}    // T+50: always drops LOW until T+75
    }
    sub R3, R3, 1
    jmp.z done
    pull                        // next byte (runs during 25-clk LOW phase)
    mov R0, OSR
    shl R0, R0, 8
    mov OSR, R0
    jmp pix_loop

done:
    wait time                   // hold final LOW tick before exiting
    mov R0, STATUS
    mov ISR, R0
    push                        // report STATUS (bit 3 = LATE) back to host
    halt
```

Key patterns used here:
- `.pin DIN = uo[2]` binds a named pin with direction checking so `sw/chio.py` catches output/input mistakes at assemble time.
- `.pincfg out=DIN set=DIN` sets both `out_base` and `set_base` to `DIN` and infers `out_cnt=1`, `set_cnt=1`.
- `repeat 8 { ... }` uses ChronIO's zero-overhead hardware loop (`LOOP` opcode).
- `STATUS` bit 3 (`LATE`) is pushed back to the host at the end so the testbench can assert zero missed deadlines.

## Step 3: Assemble and Check Syntax

Run the `.chio` assembler (`sw/chio.py`) to verify syntax, pin directions, call depth, and shared 1,024-word SRAM budget:

```bash
python3 -m sw.chio check sw/protocols/pulse/ws2818.chio
python3 -m sw.chio assemble sw/protocols/pulse/ws2818.chio --list
```

## Step 4: Run the Static Timing Checker (`chio timing`)

Before running any simulator, check every `.at` deadline statically against ChronIO's 4-stage barrel TDM model (details in [`TIMING_CHECKER.md`](TIMING_CHECKER.md)):

```bash
python3 -m sw.chio timing sw/protocols/pulse/ws2818.chio --verbose
```

Output summary for `ws2818.chio`:
- `STATUS = ASSUMED` (because `pull` inside `pix_loop` blocks if the host TX FIFO is empty; assuming TX data is pre-loaded, all paths meet deadline).
- `TPER = 25`, `TPER_min = 20` (`3.00 MHz` max tick rate), worst slack = `+8` clocks, `MAXSEG = 36` clocks (absorbed by the 1-deep `pend_vld` buffer).
- If `STATUS = FAIL`, the checker prints the exact line number and negative slack so you can adjust `sync`, `TPER`, or instruction count before simulating.

## Step 5: Simulate on the Frozen RTL

Write a cocotb test using [`verification/common/driver.py`](../verification/common/driver.py) (which handles Host SPI `WRITE_IMEM`, `PUSH_TX_FIFO`, `LANE_CTRL`, and `POP_RX_FIFO`). The minimal pattern (adapted from [`verification/protocols/test_pulse.py`](../verification/protocols/test_pulse.py)):

```python
from pathlib import Path
import cocotb
from sw.chio import assemble_file
from verification.common.driver import ChronIODriver

@cocotb.test()
async def test_ws2818(dut):
    chip = ChronIODriver(dut)
    await chip.reset()
    prog = assemble_file(Path("sw/protocols/pulse/ws2818.chio"))
    await chip.write_imem(prog.words, 0)
    await chip.push_tx_many(0, [0xA5, 0x3C, 0x91])  # G, R, B
    await chip.start_lanes(prog, 0)
    status = await chip.pop_rx_many(0, 1)
    assert (status[0] >> 3) & 1 == 0, f"LATE flag tripped: {status[0]:#x}"
```

Run it against the shared Verilator RTL build:

```bash
make -C verification/protocols FAMILY=pulse COCOTB_TEST_FILTER=test_ws2818
```

To inspect waveforms, pass `WAVES=1` to write a VCD/FST trace using `build/rtl_trace`.

## Step 6: Verify with an Independent Decoder (`sigrok-cli`)

To avoid self-checking blind spots (see Bug #2 in [`BUGS_FOUND.md`](BUGS_FOUND.md)), capture the 60 MHz pin trace with `capture_pins()` in [`verification/protocols/sigrok.py`](../verification/protocols/sigrok.py) and decode it with `sigrok-cli`:

```bash
make -C verification/protocols FAMILY=pulse COCOTB_TEST_FILTER=test_sigrok_ws2818
```

For `ws2818.chio`, `sigrok-cli`'s `rgb_led_ws281x` decoder independently decodes `RGB=#3CA591` directly from the 60 MHz simulated pin transitions on `uo[2]`.

## Common Pitfalls

- **16-bit `TPER` limit (`< 32768`):** For slow protocols whose bit period exceeds `32,767` clocks (`546.1 us` at 60 MHz), tick at a sub-multiple and use `repeat` (as in [`verification/drand/programs/ir_nec.chio`](../verification/drand/programs/ir_nec.chio), which uses `0.5t = 16875`).
- **`sync <K>` margin:** The first `.at` after `sync K` executes after `4 * N` clocks for `N` intervening instructions; set `K` with at least `+4` clocks of margin (and verify with `chio timing`).
- **Open-drain pins:** Use `.pindirs open_drain=SDA,SCL` on `uio[7:0]`; never set push-pull `1` on a shared open-drain bus.
- **Link features on Lanes 2–3:** `.ser`, `LINK`, and link SFRs are silently ignored on Lanes 2–3; `sw/chio.py` emits a warning if you place them there.
