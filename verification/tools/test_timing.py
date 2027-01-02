"""RTL cross-validation of chio_timing.py TPER_min bounds against STATUS.LATE."""

from __future__ import annotations

from pathlib import Path

import cocotb

from sw.chio import assemble_chio
from sw.chio_timing import analyze_file, analyze_source
from verification.common.driver import ChronIODriver

REPO = Path(__file__).resolve().parents[2]
PROTO = REPO / "sw" / "protocols"

async def _run_ws2818_tper(dut, tper: int, sync_off: int = 16) -> int:
    chip = ChronIODriver(dut)
    await chip.reset()
    src = (PROTO / "pulse" / "ws2818.chio").read_text(encoding="utf-8")
    src = src.replace(".const TPER 25", f".const TPER {tper}").replace("sync 16", f"sync {sync_off}")
    prog = assemble_chio(src)
    await chip.write_imem(prog.words, 0)
    await chip.push_tx_many(0, [0xA5, 0x3C, 0x91])
    await chip.start_lanes(prog, 0)
    status = await chip.pop_rx_many(0, 1, max_polls=400, step=max(16, tper), label=f"ws2818 tper={tper} s={sync_off}")
    return (status[0] >> 3) & 1

@cocotb.test()
async def test_rtl_ws2818_tper_min_boundary(dut):
    rep = analyze_file(PROTO / "pulse" / "ws2818.chio")
    tmin = rep.lanes[0].tper_min
    assert tmin == 20, f"expected ws2818 TPER_min=20, got {tmin}"

    # Sweep all 4 barrel phases (sync 16..19)
    lates_min = [await _run_ws2818_tper(dut, tmin, s) for s in range(16, 20)]
    lates_below = [await _run_ws2818_tper(dut, tmin - 1, s) for s in range(16, 20)]
    dut._log.info(f"[RTL CHECK] ws2818 | TPER_min={tmin} | LATE@{tmin}={lates_min} | LATE@{tmin-1}={lates_below}")
    assert all(x == 0 for x in lates_min), f"ws2818 tripped LATE at static TPER_min={tmin}: {lates_min}"
    assert any(x == 1 for x in lates_below), f"ws2818 never tripped LATE at TPER_min-1={tmin-1}: {lates_below}"

async def _run_blocking_in_at(dut, tper: int, sync_off: int) -> int:
    src = f"""
.const TPER {tper}
.pin RX = ui[3]
.lane 0
    .pincfg in=RX
    .set TPER = TPER
    sync {sync_off}
    repeat 8 {{
        in.at pins, 1
    }}
    mov R0, STATUS
    mov ISR, R0
    push
    halt
"""
    prog = assemble_chio(src)
    chip = ChronIODriver(dut)
    await chip.reset()
    await chip.write_imem(prog.words, 0)
    await chip.start_lanes(prog, 0)
    status = await chip.pop_rx_many(0, 1, max_polls=200, step=16, label=f"in_at tper={tper} s={sync_off}")
    return (status[0] >> 3) & 1

@cocotb.test()
async def test_rtl_blocking_in_at_tper_min(dut):
    src = """
.const TPER 8
.pin RX = ui[3]
.lane 0
    .pincfg in=RX
    .set TPER = TPER
    sync 16
    repeat 8 {
        in.at pins, 1
    }
    halt
"""
    tmin = analyze_source(src).lanes[0].tper_min
    assert tmin == 8, f"expected blocking in.at TPER_min=8, got {tmin}"

    lates_min = [await _run_blocking_in_at(dut, tmin, s) for s in range(16, 20)]
    lates_below = [await _run_blocking_in_at(dut, tmin - 1, s) for s in range(16, 20)]
    dut._log.info(f"[RTL CHECK] in.at  | TPER_min={tmin} | LATE@{tmin}={lates_min} | LATE@{tmin-1}={lates_below}")
    assert all(x == 0 for x in lates_min), f"in.at tripped LATE at TPER={tmin}: {lates_min}"
    assert any(x == 1 for x in lates_below), f"in.at never tripped LATE at TPER={tmin - 1}: {lates_below}"

@cocotb.test()
async def test_rtl_dshot_fixed_zero_late(dut):
    raw = (PROTO / "pulse" / "dshot.chio").read_text(encoding="utf-8")
    raw_stat = raw.replace("    ldi R0, 0xCAFE\n    mov ISR, R0", "    mov R0, STATUS\n    mov ISR, R0")
    assert raw_stat != raw

    async def _run_dshot(tper: int, sync_off: int) -> int:
        src = raw_stat.replace(".const TPER 25", f".const TPER {tper}").replace("sync 16", f"sync {sync_off}")
        prog = assemble_chio(src)
        chip = ChronIODriver(dut)
        await chip.reset()
        await chip.write_imem(prog.words, 0)
        await chip.push_tx(0, 0x8315)
        await chip.start_lanes(prog, 0)
        st = await chip.pop_rx_many(0, 1, max_polls=600, step=32, label=f"dshot tper={tper} s={sync_off}")
        return (st[0] >> 3) & 1

    rep = analyze_file(PROTO / "pulse" / "dshot.chio")
    lr = rep.lanes[0]
    tmin = lr.tper_min
    assert lr.status == "PASS" and tmin is not None and tmin <= 25, f"expected fixed dshot PASS <=25, got {lr.status} tmin={tmin}"
    # Fixed dshot: status=PASS, TPER_min=20 (slightly conservative from repeat-8 entry merge;
    # true steady-state loop min is 18: (32 + 4)/2 = 18). Confirm LATE@25=[0,0,0,0] and LATE@17 trips.
    lates_25 = [await _run_dshot(25, s) for s in range(16, 20)]
    lates_17 = [await _run_dshot(17, s) for s in range(16, 20)]
    dut._log.info(
        f"[RTL CHECK] dshot  | status={lr.status} TPER_min={tmin} | LATE@25={lates_25} | LATE@17={lates_17}"
    )
    assert all(x == 0 for x in lates_25), f"fixed dshot tripped LATE@25: {lates_25}"
    assert any(x == 1 for x in lates_17), f"dshot never tripped LATE@17: {lates_17}"
