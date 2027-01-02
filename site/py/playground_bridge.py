"""Pyodide bridge for the ChronIO web playground."""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

try:
    from sw.chio import ChioError, assemble_chio
    from sw.chio_timing import analyze_program, analyze_source
    from sw.chronio_iss import ChronIOISS
except ImportError:
    from chio import ChioError, assemble_chio  # type: ignore[no-redef]
    from chio_timing import analyze_program, analyze_source  # type: ignore[no-redef]
    from chronio_iss import ChronIOISS  # type: ignore[no-redef]

def _suggest_fix(exc: ChioError) -> str:
    msg = str(exc).lower()
    if "unknown label" in msg:
        return "Check that the label is defined in the same .lane with a trailing colon (e.g. loop:)."
    if "duplicate label" in msg:
        return "Rename one of the duplicate labels inside this .lane."
    if "undefined constant" in msg:
        return "Define it first with `.const NAME <value>` before using it."
    if "cannot be used for" in msg:
        return "Check pin direction: `ui[n]` is input-only, `uo[n]` is output-only, `uio[n]` is bidirectional."
    if "outside" in msg and "window" in msg:
        return "Add the pin to `.pincfg set=...` or `.pincfg out=...` so it sits inside the active pin window."
    if "unclosed repeat" in msg:
        return "Add a matching `}` to close the `repeat N { ... }` block."
    if "nested repeat" in msg:
        return "ChronIO hardware supports one active `repeat` loop per lane; unroll the outer loop or use a register counter."
    if "repeat body must contain" in msg:
        return "A hardware `repeat` block must hold between 1 and 16 instructions."
    if "out of range" in msg or "out of" in msg:
        return "Check immediate/pin/count limits (e.g. pins 0..7, repeat 1..16, delay [0..31], sync 0..32767)."
    if "invalid pin spec" in msg:
        return "Use `ui[0..7]`, `uo[0..7]`, or `uio[0..7]`."
    if "unexpected '}'" in msg:
        return "Remove the extra `}` or add the opening `repeat N {` line above it."
    if "unknown instruction" in msg or "unsupported" in msg:
        return "Check the spelling and operand order against docs/CHIO_LANGUAGE.md."
    if "expected integer" in msg:
        return "Supply a decimal, hex (`0x..`), binary (`0b..`), or `.const` expression."
    if "division by zero" in msg:
        return "Make sure the divisor constant evaluates to a non-zero integer."
    return "Inspect the highlighted line and verify its directive/operand syntax in docs/CHIO_LANGUAGE.md."

def _rle_encode(samples: List[int]) -> List[List[int]]:
    if not samples:
        return []
    runs: List[List[int]] = []
    cur = samples[0]
    cnt = 1
    for v in samples[1:]:
        if v == cur:
            cnt += 1
        else:
            runs.append([cur, cnt])
            cur = v
            cnt = 1
    runs.append([cur, cnt])
    return runs

def _detect_i2c_mode(source: str, lanes_to_run: List[int]) -> bool:
    return (
        0 in lanes_to_run
        and 1 in lanes_to_run
        and "open_drain" in source.lower()
        and "p1hi_p0fall" in source.lower()
    )

def _format_timing_json(rep) -> dict:
    lanes_out = []
    for lr in rep.lanes:
        lanes_out.append({
            "lane": lr.lane,
            "status": lr.status,
            "tper_values": lr.tper_values,
            "tper_used": lr.tper_used,
            "tper_min": lr.tper_min,
            "max_tick_hz": lr.max_tick_hz,
            "worst_slack": lr.worst_slack,
            "max_seg_clks": lr.max_seg_clks,
            "positive_drift_cycle": lr.positive_drift_cycle,
            "tper_range_error": lr.tper_range_error,
            "has_open_wait": lr.has_open_wait,
            "assumptions": lr.assumptions,
            "notes": lr.notes,
            "failing_edges": [
                {
                    "src_line": e.src_line,
                    "dst_line": e.dst_line,
                    "src_kind": e.src_kind,
                    "dst_kind": e.dst_kind,
                    "cost_clks": e.cost_clks,
                    "slack": sl,
                }
                for e, sl in lr.failing_edges
            ],
            "sync_violations": [
                {
                    "src_line": e.src_line,
                    "dst_line": e.dst_line,
                    "sync_arg": e.sync_arg,
                    "cost_clks": e.cost_clks,
                    "slack": sl,
                }
                for e, sl in lr.sync_violations
            ],
            "wait_time_hazards": [
                {"src_line": e.src_line, "dst_line": e.dst_line}
                for e in lr.wait_time_hazards
            ],
            "edges": [
                {
                    "src_line": e.src_line,
                    "dst_line": e.dst_line,
                    "src_kind": e.src_kind,
                    "dst_kind": e.dst_kind,
                    "cost_clks": e.cost_clks,
                    "tcmp_off_const": e.tcmp_off_const,
                }
                for e in lr.edges
            ],
        })
    return {
        "overall_status": rep.overall_status,
        "clk_hz": rep.clk_hz,
        "lanes": lanes_out,
    }

def _run_iss(
    prog,
    source: str,
    tx_fifos: Dict[int, List[int]],
    max_cycles: int,
    open_drain_uio: int,
    lanes: Optional[List[int]],
    loopback_uart: bool,
) -> dict:
    iss = ChronIOISS()
    iss.load(prog.words)

    for lane_key, vals in (tx_fifos or {}).items():
        lid = int(lane_key)
        if lid in prog.lane_pcs:
            for v in vals:
                iss.push_tx(lid, int(v) & 0xFFFF)

    active_lanes = [int(l) for l in (lanes if lanes is not None else sorted(prog.lane_pcs.keys())) if int(l) in prog.lane_pcs]
    i2c_mode = open_drain_uio != 0 and _detect_i2c_mode(source, active_lanes)

    # Track per-pin RLE traces for uo[2..7] and active uio[0..7] (+ oe)
    uo_traces: Dict[int, List[int]] = {i: [] for i in range(2, 8)}
    uio_traces: Dict[int, List[int]] = {i: [] for i in range(8)}
    uio_oe_traces: Dict[int, List[int]] = {i: [] for i in range(8)}
    active_uo_mask = 0
    active_uio_mask = 0

    def _sample(uo_out: int, uio_bus: int, uio_oe: int) -> None:
        nonlocal active_uo_mask, active_uio_mask
        for b in range(2, 8):
            bit = (uo_out >> b) & 1
            if bit:
                active_uo_mask |= 1 << b
            uo_traces[b].append(bit)
        for b in range(8):
            val = (uio_bus >> b) & 1
            oe = (uio_oe >> b) & 1
            if oe:
                active_uio_mask |= 1 << b
            uio_traces[b].append(val)
            uio_oe_traces[b].append(oe)

    def _step_one() -> None:
        uo_out, uio_out, uio_oe = iss.get_outputs()
        bus_uio = uio_out
        if open_drain_uio:
            bus_uio = 0xFF
            for b in range(8):
                if (open_drain_uio >> b) & 1:
                    if ((uio_oe >> b) & 1) and not ((uio_out >> b) & 1):
                        bus_uio &= ~(1 << b)
                else:
                    if (uio_oe >> b) & 1:
                        if (uio_out >> b) & 1:
                            bus_uio |= 1 << b
                        else:
                            bus_uio &= ~(1 << b)
                    else:
                        bus_uio &= ~(1 << b)
        ui_in = ((uo_out >> 2) & 1) << 3 if loopback_uart else 0
        iss.set_inputs(ui_in=ui_in, uio_in=bus_uio)
        iss.step_cycle()
        uo2, uio_out2, uio_oe2 = iss.get_outputs()
        bus2 = uio_out2
        if open_drain_uio:
            bus2 = 0xFF
            for b in range(8):
                if (open_drain_uio >> b) & 1:
                    if ((uio_oe2 >> b) & 1) and not ((uio_out2 >> b) & 1):
                        bus2 &= ~(1 << b)
                else:
                    if (uio_oe2 >> b) & 1:
                        if (uio_out2 >> b) & 1:
                            bus2 |= 1 << b
                        else:
                            bus2 &= ~(1 << b)
                    else:
                        bus2 &= ~(1 << b)
        _sample(uo2, bus2, uio_oe2)

    if i2c_mode:
        iss.enable_lane(1, prog.lane_pcs[1])
        for _ in range(16):
            _step_one()
        iss.enable_lane(0, prog.lane_pcs[0])
    else:
        for lid in active_lanes:
            iss.enable_lane(lid, prog.lane_pcs[lid])

    limit = max(1, min(int(max_cycles), 250000))
    all_halted = False
    for _ in range(limit):
        _step_one()
        if active_lanes and all(iss.lanes[l].halted for l in active_lanes):
            all_halted = True
            break
        # Stop cleanly once I2C controller finishes all requested bytes + target captured
        if i2c_mode and tx_fifos.get(0) and len(iss.lanes[0].rx_fifo) >= len(tx_fifos[0]) and not iss.lanes[0].waiting and not iss.lanes[0].pending_at:
            # Capture a brief trailing idle window
            for _ in range(60):
                _step_one()
            break

    # Collect active channels (also include pins that transitioned or were mentioned in pin_dir/pin_out)
    channels: Dict[str, List[List[int]]] = {}
    for b in range(2, 8):
        if (active_uo_mask >> b) & 1 or len(set(uo_traces[b])) > 1:
            channels[f"uo[{b}]"] = _rle_encode(uo_traces[b])
    for b in range(8):
        if (active_uio_mask >> b) & 1 or (open_drain_uio >> b) & 1:
            channels[f"uio[{b}]"] = _rle_encode(uio_traces[b])
            if len(set(uio_oe_traces[b])) > 1 or ((open_drain_uio >> b) & 1):
                channels[f"uio_oe[{b}]"] = _rle_encode(uio_oe_traces[b])

    # Ensure at least uo[2] is present even if line stayed low the entire run
    if not channels:
        channels["uo[2]"] = _rle_encode(uo_traces[2])

    return {
        "cycles_run": len(uo_traces[2]),
        "halted": all_halted,
        "lanes_late": {str(l): bool(iss.lanes[l].late) for l in active_lanes},
        "rx_fifos": {str(l): [int(x) for x in iss.lanes[l].rx_fifo] for l in active_lanes},
        "channels": channels,
    }

def run_playground(
    source: str,
    tx_fifos: Optional[Dict[int, List[int]]] = None,
    max_cycles: int = 8000,
    clk_mhz: float = 60.0,
    open_drain_uio: int = 0,
    lanes: Optional[List[int]] = None,
    loopback_uart: bool = False,
) -> str:
    """Assemble, run static timing analysis, and simulate `source` in ChronIOISS."""
    try:
        prog = assemble_chio(source, filename="playground.chio")
    except ChioError as exc:
        return json.dumps({
            "ok": False,
            "error": {
                "line": exc.line or 1,
                "message": str(exc),
                "src": exc.src,
                "suggestion": _suggest_fix(exc),
            },
        })
    except Exception as exc:  # pragma: no cover - defensive browser error boundary
        return json.dumps({
            "ok": False,
            "error": {
                "line": 1,
                "message": str(exc),
                "src": "",
                "suggestion": "Check syntax against docs/CHIO_LANGUAGE.md.",
            },
        })

    try:
        timing_rep = analyze_program(prog, path="playground.chio", clk_hz=float(clk_mhz) * 1e6)
        iss_res = _run_iss(
            prog=prog,
            source=source,
            tx_fifos=tx_fifos or {},
            max_cycles=max_cycles,
            open_drain_uio=int(open_drain_uio),
            lanes=lanes,
            loopback_uart=bool(loopback_uart),
        )
    except Exception as exc:
        return json.dumps({
            "ok": False,
            "error": {
                "line": 1,
                "message": f"Runtime/analysis error: {exc}",
                "src": "",
                "suggestion": "Try reducing max cycles or simplifying dynamic register expressions.",
            },
        })

    listing = [
        [pc, f"0x{word:08X}", lane, prog.pc_lines.get(pc, 0), src]
        for pc, word, lane, src in prog.listing
    ]
    return json.dumps({
        "ok": True,
        "words_count": len(prog.words),
        "lane_pcs": {str(k): v for k, v in prog.lane_pcs.items()},
        "listing": listing,
        "diagnostics": [str(d) for d in prog.diagnostics],
        "timing": _format_timing_json(timing_rep),
        "iss": iss_res,
    })

def patch_tper(source: str, new_tper: int) -> str:
    """Replace the first `.const TPER <n>` or `.set TPER = <n>` in `source`."""
    s1, n1 = re.subn(
        r"(^\s*\.const\s+TPER\s+)([^\s;/]+)",
        rf"\g<1>{int(new_tper)}",
        source,
        count=1,
        flags=re.MULTILINE | re.IGNORECASE,
    )
    if n1:
        return s1
    s2, n2 = re.subn(
        r"(^\s*\.set\s+TPER\s*=\s*)([^\s;/]+)",
        rf"\g<1>{int(new_tper)}",
        source,
        count=1,
        flags=re.MULTILINE | re.IGNORECASE,
    )
    if n2:
        return s2
    return source

def compute_break_tper(
    source: str,
    tx_fifos: Optional[Dict[int, List[int]]] = None,
    max_cycles: int = 8000,
    clk_mhz: float = 60.0,
    open_drain_uio: int = 0,
    lanes: Optional[List[int]] = None,
) -> str:
    """Find a lowered TPER that fails static timing AND trips ISS STATUS.LATE=1."""
    try:
        rep = analyze_source(source, filename="playground.chio", clk_hz=float(clk_mhz) * 1e6)
    except ChioError as exc:
        return json.dumps({
            "ok": False,
            "error": {"line": exc.line or 1, "message": str(exc), "suggestion": _suggest_fix(exc)},
        })

    timed = [l for l in rep.lanes if l.status != "NO_AT" and l.tper_used is not None]
    if not timed:
        return json.dumps({"ok": False, "error": {"line": 1, "message": "Program has no .at instruction with a static TPER."}})

    # Use lane 0 if present, else first timed lane
    lr = next((l for l in timed if l.lane == 0), timed[0])
    cur_tper = int(lr.tper_used)
    tper_min = int(lr.tper_min) if lr.tper_min is not None else cur_tper

    # Lower TPER starting just below tper_min until ChronIOISS reports LATE=True
    start_cand = max(4, min(cur_tper - 1, tper_min - 1))
    chosen = start_cand
    for cand in range(start_cand, 3, -1):
        patched = patch_tper(source, cand)
        if patched == source:
            break
        prog = assemble_chio(patched, filename="playground.chio")
        iss_res = _run_iss(
            prog=prog,
            source=patched,
            tx_fifos=tx_fifos or {},
            max_cycles=min(max_cycles, 12000),
            open_drain_uio=int(open_drain_uio),
            lanes=lanes,
            loopback_uart=False,
        )
        if any(iss_res["lanes_late"].values()):
            chosen = cand
            break

    return json.dumps({
        "ok": True,
        "current_tper": cur_tper,
        "tper_min": tper_min,
        "break_tper": chosen,
        "patched_source": patch_tper(source, chosen),
    })
