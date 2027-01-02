# ChronIO `.chio` Assembly Language Reference

`.chio` is the human-readable assembly language for the frozen 32-bit ChronIO v0.3 ISA. Every instruction maps **1-to-1** to a machine word (multi-word expansion only happens in explicit `.` setup directives: `.linecode`, `.lccfg`, `.sercfg`, `.pindirs`, `.pincfg`, and `.set`). It is implemented in [sw/chio.py](../sw/chio.py).

## Syntax Basics

- **Comments:** `//` to end of line (`;` is also accepted; `#` is an optional immediate prefix, e.g. `#16`, never a comment).
- **Case:** Mnemonics, modifiers, and registers are case-insensitive. Labels and `.const` names are case-sensitive.
- **Labels:** `name:` (standalone or prefixing an instruction), scoped per `.lane`.
- **Expressions:** Safe integer arithmetic inside immediates, counts, `[delay]`, `side`, and `.const` (`+ - * / // % << >> | & ^ ~`, hex `0x..`, binary `0b..`, decimal). `/` performs integer floor division.
- **Inline header modifiers (any instruction, either order):**
  - `[delay]` — stall `0..31` lane cycles after completion.
  - `side N` — raw sideset value `0..7` driven onto the configured sideset pins.
  - `side(PIN=0|1, ...)` — named sideset using `.pin` declarations (or inline `uo[n]`/`uio[n]`). Automatically ORs in the `side_opt` enable bit (`0x4`) when `.pincfg ... side_opt` is active on the lane. Omitted declared `out`/`bidir` pins inside the sideset window default to `0` and emit a warning.

## Directives

| Directive | Expansion |
|---|---|
| `.const NAME expr` | Compile-time integer constant. |
| `.pin NAME = <ui\|uo\|uio>[0..7] [, ...]` | Named pin alias with direction tracking (`ui`=in, `uo`=out, `uio`=bidir). Prevents placing input-only pins in `out=`/`set=`/`side=`/`{...}`, output-only pins in `in=`/`wait pin`/`jmp.pin`/`clk_pin=`, or non-`uio` pins in `.pindirs`. |
| `.lane 0..3` | Starts a lane section (relocated sequentially into shared 1024-word IMEM; defaults to lane 0). |
| `.linecode <preset>` | Expands to 5 `lc.lut` writes (`nrz`, `nrz_inv`, `nrzi`, `manchester`, `manchester_thomas`, `biphase_m`, `biphase_s`, `miller`). |
| `.lccfg [reg=R0] [two_phase] [stuff_len=N] [dpll] [crc32] [stuff_same] [diff] [stream] [crc_auto]` | Expands to `ldi reg, val; mov LCCFG, reg`. |
| `.sercfg [reg=R0] [cpol] [cpha] [msb_first] [ext_clk] [clk_pin=PIN]` | Expands to `ldi reg, val; mov SERCFG, reg`. |
| `.pindirs [reg=R0] [out=PIN,...] [open_drain=PIN,...]` | Expands to `ldi reg, val; mov PINDIRS, reg` for bidirectional `uio[0..7]` pins (`open_drain` sets both OE and open-drain bits). |
| `.set <SFR> = <expr> [reg=R0]` | Expands to `ldi reg, expr; mov SFR, reg` (keeps `mov` strictly 1-to-1 register-to-register; plain `mov TPER, 32` is rejected). |
| `.pincfg [reg=R0] [out=PINS] [in=PIN] [set=PINS] [side=PINS] [out_cnt=N] [set_cnt=N] [side_cnt=N] [side_opt] [evt_sel=N]` | Expands to `PINCFG0` (plus `PINCFG1` if any count/flag or inferred width is set). For `out=`, `set=`, and `side=`, accepts a single pin or a contiguous pin list (`set=SDA,SCL`, `side=SCK,CS_n`, or `[SDA, SCL]`) and automatically infers `out_cnt`/`set_cnt`/`side_cnt` from named pins or lists (explicit `*_cnt=` still overrides; raw numeric bases like `set=2` keep legacy behavior). Rejects non-contiguous/duplicate lists and 3-pin lists with `side_opt`. Records pin windows for `{...}` and `side(...)`. |

## Instruction Reference

### System & Control Flow
- **SYS:** `nop`, `halt`, `irq [arg]`, `sig <0..7>`, `clr <0..7>`, `trig [arg]`, `brk [arg]`, `sync [arg]`
- **JMP:** `jmp <label>`, `jmp.<cond> <label>` (`always`, `z`, `nz`, `c`, `nc`, `x_dec`, `y_dec`, `osre`, `rxf`, `txe`, `serbusy`, `t`, `evt`, `crcok`), `jmp.pin(<0..15>) <label>`, `jmp.npin(<0..15>) <label>` (also accepts `jmp pin(n), label`)
- **CALL / RET:** `call <label>`, `ret` (4-deep per-lane hardware return stack)
- **LOOP:** `repeat <1..16|X> { ... }` (zero-overhead hardware loop; 1..16 instructions, no nesting)

### Wait & Timing
`wait[.tmo][.sync][.keep]`:
- 1-pin: `low|high|rise|fall pin(<0..15>)` or `pin <n>, <low|high|rise|fall|0..3>`
- 2-pin: `pin2 <p1hi_p0fall|p1hi_p0rise|both_low|diff|0..3>`
- Sync word: `sync8 <0..255>`
- Internal: `time`, `evt <0..7> [keep]`, `ser`, `fifo <tx|rx>`

### I/O & FIFOs
- **OUT:** `out[.at][.ser][.autopull|.inv] <pins|pindirs|pc|null|isr> [, <cnt=1>]`
- **IN:** `in[.at][.ser][.autopush|.inv] <pins|null|ones|osr|tstamp> [, <cnt=1>]`
- **SET:** `set[.at] <pins|pindirs>[.hi], <imm8>` or `set[.at] pins, {PIN=0|1, ...}` (omitted declared `out`/`bidir` pins inside `[set_base, set_base+eff_set_cnt)` default to `0` and emit a warning)
- **XCHG:** `xchg[.at][.ser] [<cnt=1>]`
- **PUSH:** `push[.blk|.noblock][.iffull][.to(<0..3>)|.to <0..3>]`
- **PULL:** `pull[.blk|.noblock][.ifempty]`

### Registers, ALU, Bit Ops & Link Co-Processor
- **MOV:** `mov[.inv|.brev|.bswap] <dst>, <src>` (also accepts `mov inv dst, src` and alias `mvn dst, src`)
- **LDI:** `ldi <Rd>, <imm16>`
- **ALU:**
  - 3-op: `<add|sub|adc|sbc|and|or|xor|shl|shr|asr|rol|ror> <Rd>, <Rs>, <Rt|imm8>`
  - 2-op (or 3-op): `<cmp|tst> <Rs>, <Rt|imm8>`
  - 2-op (or 3-op): `<par|brev8> <Rd>, <Rs>`
- **BIT:** `<bset|bclr|btgl> <Rd>, <Rs>, <0..15>`; `btst <Rs>, <0..15>`
- **LINK:** `crc.rst`, `crc.rst.zero`, `crc.reg <Rn> [, <cnt=16>]`, `crc.osr [<cnt=16>]`, `crc.isr [<cnt=16>]`, `crc.chk`, `stuff.rst`, `cdr.rst`, `lc.lut <0..4>, <imm8>`

## Static Checks

Automatically run during `assemble` and `check`:
- **Error:** total image exceeds `1024` words.
- **Warning:** `.ser`, `LINK` op, or `LINK_SFRS` access on non-link lanes (`2` or `3`).
- **Warning:** `TPER` statically loaded with `1..3` in a lane using `.at` (exceeds 4-clock TDM limit → `LATE=1`).
- **Warning:** static `CALL` depth or recursion exceeds the 4-entry hardware return stack.
- **Warning:** setup directive (`.pincfg`, `.lccfg`, `.sercfg`, `.pindirs`, `.set`) overwrites an unread live GPR (default `R0` or `reg=Rn`).
- **Warning:** named `set pins, {...}` or `side(...)` omits a declared `out`/`bidir` pin inside the configured pin window (defaults to `0`).
- **Warning:** lane mixes `side(...)` and non-`side` instructions without `side_opt` in `.pincfg` (instructions without `side` will drive `0` on sideset pins).

## CLI Usage

```bash
python3 -m sw.chio assemble sw/protocols/serial/uart.chio -o out.hex --header out.h --list
python3 -m sw.chio check sw/protocols/network/ethernet.chio
python3 -m sw.chio disasm out.hex
python3 -m sw.chio timing sw/protocols/pulse/ws2818.chio --verbose
python3 -m sw.chio timing sw/protocols verification/drand/programs
```

## Static Timing Checker (`chio timing`)

[`sw/chio_timing.py`](../sw/chio_timing.py) analyzes every control-flow path between timed events (`sync`, `wait.sync`, `.at`) before simulation using ChronIO's exact 4-stage barrel-TDM model. See [`TIMING_CHECKER.md`](TIMING_CHECKER.md) for the full cycle model, `PASS`/`ASSUMED`/`FAIL` semantics, and protocol sweep results, and [`PROGRAMMING_GUIDE.md`](PROGRAMMING_GUIDE.md) for a worked end-to-end example.
