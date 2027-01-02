"""Verify site/py/ stays byte-for-byte identical to sw/ and test playground_bridge.py."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "site" / "py") not in sys.path:
    sys.path.insert(0, str(REPO / "site" / "py"))

import playground_bridge as pb

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def test_python_modules_identical_to_sw():
    # Ensure site staging works cleanly even in a fresh checkout before running checks
    import subprocess
    subprocess.run([sys.executable, str(REPO / "scripts" / "build_site.py")], check=True)
    for name in ("chronio_isa.py", "asm.py", "chio.py", "chronio_iss.py", "chio_timing.py"):
        src = REPO / "sw" / name
        dst = REPO / "site" / "py" / name
        assert dst.exists(), f"Missing {dst}"
        assert _sha256(src) == _sha256(dst), f"{dst} drifted from {src}!"

def test_example_chio_files_identical_to_protocols():
    manifest = json.loads((REPO / "site/py/examples/manifest.json").read_text(encoding="utf-8"))
    assert manifest["default"] == "i2c"
    assert manifest["count"] == 71 == len(manifest["protocols"])
    for entry in manifest["protocols"]:
        src = REPO / entry["repoPath"]
        dst = REPO / "site/py/examples" / entry["file"]
        assert src.exists(), f"Missing repo source {src}"
        assert dst.exists(), f"Missing site copy {dst}"
        assert _sha256(src) == _sha256(dst), f"{dst} drifted from {src}!"

def test_all_71_manifest_protocols_run_in_bridge():
    manifest = json.loads((REPO / "site/py/examples/manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["protocols"]:
        src = (REPO / entry["repoPath"]).read_text(encoding="utf-8")
        # Cap cycles in unit test for fast smoke across all 59 files
        res = json.loads(
            pb.run_playground(
                src,
                tx_fifos=entry["txFifos"],
                max_cycles=min(entry["maxCycles"], 1500),
                open_drain_uio=entry["openDrainUio"],
                lanes=entry["lanes"],
                loopback_uart=entry["loopbackUart"],
            )
        )
        assert res["ok"] is True, f"{entry['file']} failed in bridge: {res}"
        assert res["words_count"] > 0
        assert res["iss"]["cycles_run"] > 0

def test_bridge_square_wave_and_break_it():
    sq = """.pin SIG = uo[2]
.lane 0
    .pincfg set=SIG
    .set TPER = 60
    sync 16
loop:
    set.at pins, {SIG=1}
    set.at pins, {SIG=0}
    jmp loop
"""
    res = json.loads(pb.run_playground(sq, max_cycles=600))
    assert res["ok"] is True
    assert res["timing"]["overall_status"] == "PASS"
    assert res["iss"]["lanes_late"]["0"] is False
    runs = res["iss"]["channels"]["uo[2]"]
    # After initial low lead-in, edges must alternate 60-clk HIGH / 60-clk LOW
    mid_runs = runs[1:-1]
    assert len(mid_runs) >= 6 and all(dur == 60 for _v, dur in mid_runs)

    brk = json.loads(pb.compute_break_tper(sq, max_cycles=600))
    assert brk["ok"] is True
    assert brk["break_tper"] < brk["tper_min"]
    res_bad = json.loads(pb.run_playground(brk["patched_source"], max_cycles=600))
    assert res_bad["ok"] is True
    assert res_bad["timing"]["overall_status"] == "FAIL"
    assert res_bad["iss"]["lanes_late"]["0"] is True

def test_bridge_presets_run_cleanly():
    # UART 1 Mbaud
    uart_src = (REPO / "sw/protocols/serial/uart.chio").read_text().replace(".const TPER 521", ".const TPER 60")
    u = json.loads(pb.run_playground(uart_src, tx_fifos={0: [0x55]}, max_cycles=1200, lanes=[0]))
    assert u["ok"] and u["timing"]["overall_status"] == "PASS" and not u["iss"]["lanes_late"]["0"]

    # WS2818
    ws_src = (REPO / "sw/protocols/pulse/ws2818.chio").read_text()
    w = json.loads(pb.run_playground(ws_src, tx_fifos={0: [0xA5, 0x3C, 0x91]}, max_cycles=2500, lanes=[0]))
    assert w["ok"] and not w["iss"]["lanes_late"]["0"] and w["iss"]["halted"] is True

    # DShot300
    ds_src = (REPO / "sw/protocols/pulse/dshot.chio").read_text()
    d = json.loads(pb.run_playground(ds_src, tx_fifos={0: [0x831A]}, max_cycles=8500, lanes=[0]))
    assert d["ok"] and d["timing"]["overall_status"] == "PASS" and not d["iss"]["lanes_late"]["0"]

    # I2C 400 kHz
    i2c_src = (REPO / "sw/protocols/serial/i2c.chio").read_text()
    ic = json.loads(pb.run_playground(i2c_src, tx_fifos={0: [0xA0, 0x55]}, max_cycles=5000, open_drain_uio=0b11, lanes=[0, 1]))
    assert ic["ok"] and ic["timing"]["overall_status"] == "PASS"
    assert not ic["iss"]["lanes_late"]["0"]
    assert ic["iss"]["rx_fifos"]["1"] == [0xA0, 0x55]
    assert ic["iss"]["rx_fifos"]["0"] == [0, 0]

def test_bridge_error_has_line_and_suggestion():
    bad_src = """.pin SIG = uo[2]
.lane 0
    .pincfg set=SIG
    .set TPER = 60
    jmp nonexistent
"""
    res = json.loads(pb.run_playground(bad_src))
    assert res["ok"] is False
    assert res["error"]["line"] == 5
    assert "label" in res["error"]["suggestion"].lower()
