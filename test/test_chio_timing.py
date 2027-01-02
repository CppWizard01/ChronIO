"""Unit tests for ChronIO's static timing checker (sw/chio_timing.py & `chio timing`)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from sw.chio_timing import analyze_file, analyze_source, run_cli

def test_straight_line_at_pass_and_fail():
    src_ok = """
.const TPER 12
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
    set.at pins, {TX=1}
    halt
"""
    rep = analyze_source(src_ok)
    lr = rep.lanes[0]
    assert lr.status == "PASS"
    assert lr.tper_used == 12
    assert lr.tper_min == 4
    assert lr.worst_slack == 8  # max(12-4=8, 16-4=12) -> +8

    src_fail = """
.const TPER 12
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
loop:
    set.at pins, {TX=0}
    nop [3]
    set.at pins, {TX=1}
    jmp loop
"""
    # Loop cycle: (20 + 8) / 2 = 14 clks/edge > TPER(12) -> positive drift FAIL, TPER_min = 14
    rep_fail = analyze_source(src_fail)
    lr_f = rep_fail.lanes[0]
    assert lr_f.status == "FAIL"
    assert lr_f.positive_drift_cycle is True
    assert lr_f.tper_min == 14
    assert any(e.dst_line == 11 and sl < 0 for e, sl in lr_f.failing_edges)

def test_branch_worst_case_selected():
    src = """
.const TPER 15
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
    jmp.z fast
    nop [4]
fast:
    set.at pins, {TX=1}
    halt
"""
    # sync 16 -> set.at arrives at L = -12; slow branch = 28 clks -> L = -12 + 28 - 15 = +1 (slack -1)
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "FAIL"
    assert lr.max_seg_clks == 28
    assert lr.tper_min == 16
    assert lr.worst_slack == -1

def test_repeat_with_and_without_at():
    src = """
.const TPER 60
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
loop:
    set.at pins, {TX=0}
    repeat 3 {
        nop
    }
    set.at pins, {TX=1}
    jmp loop
"""
    # set.at(4) + LOOP(4) + 3*nop(12) = 20 clks; return set.at(4)+jmp(4)=8 clks -> buffered TPER_min = 14
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "PASS"
    assert lr.max_seg_clks == 20
    assert lr.tper_min == 14

def test_sw_counted_inner_loop():
    src = """
.const TPER 100
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    ldi R1, 4
    sync 16
    set.at pins, {TX=0}
inner:
    sub R1, R1, 1
    cmp R1, 0
    jmp.nz inner
    set.at pins, {TX=1}
    halt
"""
    # set.at(4) + 4*(sub+cmp+jmp=12)=48 -> 52 clks; sync 16 gives 12 clks early buffer -> TPER_min = 40
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "PASS"
    assert lr.max_seg_clks == 52
    assert lr.tper_min == 40

def test_unbounded_loop_reports_assumption():
    src = """
.const TPER 100
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
spin:
    sub R1, R1, 1
    jmp.nz spin
    set.at pins, {TX=1}
    halt
"""
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "ASSUMED"
    assert lr.has_open_wait is True
    assert any("unknown bound" in a for a in lr.assumptions)

def test_context_sensitive_call_ret():
    src = """
.const TPER 30
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    call emit_pulse
    set.at pins, {TX=0}
    halt
emit_pulse:
    set.at pins, {TX=1}
    ret
"""
    # sync 16 -> call(4)+set.at(4)=8 -> ret(4)+set.at(4)=8
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "PASS"
    assert lr.max_seg_clks == 8
    assert lr.tper_min == 4

def test_ws2818_buffered_tper_min_20():
    rep = analyze_file(REPO / "sw" / "protocols" / "pulse" / "ws2818.chio")
    lr = rep.lanes[0]
    assert lr.tper_used == 25
    assert lr.max_seg_clks == 36
    assert lr.tper_min == 20
    assert lr.worst_slack == 8  # sync 16 - 8 = +8; inter-byte buffered slack = +10
    assert lr.status == "ASSUMED"  # pull assumes TX FIFO non-empty
    assert any("pull" in a for a in lr.assumptions)

def test_blocking_in_at_wakeup_jitter():
    src = """
.const TPER 8
.pin RX = ui[3]
.lane 0
    .pincfg in=RX
    .set TPER = TPER
    sync 16
    repeat 4 {
        in.at pins, 1
    }
    halt
"""
    # AT_BLK u_commit=4 + in.at(4) = 8 clks -> TPER_min = 8
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.tper_min == 8
    assert lr.status == "PASS"

    rep_bad = analyze_source(src, tper_override=7)
    assert rep_bad.lanes[0].status == "FAIL"
    assert rep_bad.lanes[0].worst_slack == -1

def test_uart_tcmp_offset_and_tper_min():
    rep = analyze_file(REPO / "sw" / "protocols" / "serial" / "uart.chio")
    l0, l1 = rep.lanes[0], rep.lanes[1]
    assert l0.status == "PASS" and l0.tper_min == 4
    assert l1.status == "PASS" and l1.tper_min == 8
    assert any(e.tcmp_off_const == 260 for e in l1.edges)

def test_sync_fixed_violation():
    src = """
.const TPER 100
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 8
    nop
    nop
    set.at pins, {TX=0}
    halt
"""
    # sync 8 -> nop(4) + nop(4) + set.at(4) = 12 clks > 8 -> slack -4
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "FAIL"
    assert len(lr.sync_violations) == 1
    assert lr.sync_violations[0][1] == -4

def test_open_wait_and_fifo_never_claim_proven():
    src = """
.const TPER 100
.pin TX = uo[2], RX = ui[3]
.lane 0
    .pincfg set=TX in=RX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
    wait rise pin(RX)
    set.at pins, {TX=1}
    halt
"""
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "ASSUMED"
    assert lr.has_open_wait is True
    assert any("open-ended wait pin1" in a for a in lr.assumptions)

def test_wait_time_hazard_without_sync():
    src = """
.const TPER 100
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
    wait time
    set.at pins, {TX=1}
    halt
"""
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "FAIL"
    assert len(lr.wait_time_hazards) == 1

def test_tper_half_range_error():
    src = """
.const TPER 40000
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    .set TPER = TPER
    sync 16
    set.at pins, {TX=0}
    halt
"""
    rep = analyze_source(src)
    lr = rep.lanes[0]
    assert lr.status == "FAIL"
    assert lr.tper_range_error is True

def test_cli_json_and_exit_codes(capsys):
    rc_ok = run_cli([str(REPO / "sw" / "protocols" / "serial" / "i2c.chio"), "--json"])
    out = capsys.readouterr().out
    assert rc_ok == 0
    data = json.loads(out)
    assert data[0]["overall_status"] == "PASS"
    assert data[0]["lanes"][0]["tper_min"] == 8

    rc_dshot_ok = run_cli([str(REPO / "sw" / "protocols" / "pulse" / "dshot.chio")])
    assert rc_dshot_ok == 0

    rc_fail = run_cli([str(REPO / "sw" / "protocols" / "pulse" / "dshot.chio"), "--tper", "10"])
    assert rc_fail == 1

    proc = subprocess.run(
        [sys.executable, "-m", "sw.chio", "timing", str(REPO / "sw" / "protocols" / "serial" / "uart.chio")],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "TPER_min=8" in proc.stdout

def test_multi_rate_tper_switch():
    """CAN-FD-style TPER=120 -> TCMP -= 27 -> TPER=30 must pass with per-edge active TPER."""
    src_ok = """
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    ldi R1, 30
    ldi R2, 120
    mov TPER, R2
    sync 16
    set.at pins, {TX=0}
    set.at pins, {TX=1}
    mov R0, TCMP
    sub R0, R0, 27
    mov TCMP, R0
    mov TPER, R1
    set.at pins, {TX=0}
    repeat 4 {
        set.at pins, {TX=1}
    }
    halt
"""
    rep_ok = analyze_source(src_ok)
    lr_ok = rep_ok.lanes[0]
    assert lr_ok.status == "PASS", f"Expected PASS for multi-rate switch, got {lr_ok}"
    assert lr_ok.worst_slack is not None and lr_ok.worst_slack >= 0

    src_late = """
.pin TX = uo[2]
.lane 0
    .pincfg set=TX
    ldi R1, 12
    ldi R2, 120
    mov TPER, R2
    sync 16
    set.at pins, {TX=1}
    mov R0, TCMP
    sub R0, R0, 27
    mov TCMP, R0
    mov TPER, R1
    set.at pins, {TX=0}
    repeat 4 {
        nop [4]
        set.at pins, {TX=1}
    }
    halt
"""
    rep_late = analyze_source(src_late)
    assert rep_late.lanes[0].status == "FAIL"
