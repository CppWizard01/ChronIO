#!/usr/bin/env python3
"""Stage, verify, or clean generated website copies under site/."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
MANIFEST = SITE / "py" / "examples" / "manifest.json"

SW_PY_FILES = (
    "asm.py",
    "chio.py",
    "chio_timing.py",
    "chronio_isa.py",
    "chronio_iss.py",
)

IMG_SOURCES = {
    "concurrent.png": "verification/protocols/waveforms/concurrent.png",
    "ethernet.png": "verification/protocols/waveforms/ethernet.png",
    "i2c.png": "verification/protocols/waveforms/i2c.png",
    "spi.png": "verification/protocols/waveforms/spi.png",
    "uart.png": "verification/protocols/waveforms/uart.png",
    "usb_fs.png": "verification/protocols/waveforms/usb_fs.png",
    "ws2818.png": "verification/protocols/waveforms/ws2818.png",
    "dpll_margin.png": "verification/margins/dpll/dpll_margin.png",
    "lane_st.png": "verification/margins/lane_isolation/lane_st.png",
    "uart_eye.png": "verification/margins/uart/uart_eye.png",
    "tt_um_chronio_render.png": "signoff/tt_um_chronio_render.png",
}
def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def collect_mappings() -> list[tuple[Path, Path]]:
    mappings: list[tuple[Path, Path]] = []

    for name in SW_PY_FILES:
        mappings.append((ROOT / "sw" / name, SITE / "py" / name))

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for entry in manifest["protocols"]:
        mappings.append((ROOT / entry["repoPath"], SITE / "py" / "examples" / entry["file"]))

    for src in sorted((ROOT / "docs" / "diagrams").glob("*.png")):
        mappings.append((src, SITE / "assets" / "diagrams" / src.name))

    for src in sorted((ROOT / "audio").glob("*.mp3")):
        mappings.append((src, SITE / "assets" / "audio" / src.name))

    for dst_name, rel_src in sorted(IMG_SOURCES.items()):
        mappings.append((ROOT / rel_src, SITE / "assets" / "img" / dst_name))

    res_json = ROOT / "verification" / "results.json"
    if res_json.exists():
        mappings.append((res_json, SITE / "assets" / "results.json"))

    return mappings

def cmd_build(mappings: list[tuple[Path, Path]]) -> int:
    for src, dst in mappings:
        if not src.exists():
            print(f"ERROR: missing canonical source: {src}", file=sys.stderr)
            return 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    print(f"Staged {len(mappings)} files into site/")
    return 0

def cmd_check(mappings: list[tuple[Path, Path]]) -> int:
    bad = 0
    for src, dst in mappings:
        if not src.exists():
            print(f"MISSING SRC: {src.relative_to(ROOT)}", file=sys.stderr)
            bad += 1
        elif not dst.exists():
            print(f"MISSING DST: {dst.relative_to(ROOT)}", file=sys.stderr)
            bad += 1
        elif sha256(src) != sha256(dst):
            print(f"DRIFT: {dst.relative_to(ROOT)} != {src.relative_to(ROOT)}", file=sys.stderr)
            bad += 1
    if bad:
        print(f"FAILED: {bad} site file(s) missing or drifted", file=sys.stderr)
        return 1
    print(f"OK: {len(mappings)} staged files match canonical sources (SHA-256)")
    return 0

def cmd_clean(mappings: list[tuple[Path, Path]]) -> int:
    removed = 0
    for _src, dst in mappings:
        if dst.exists():
            dst.unlink()
            removed += 1
    for rel_dir in ("assets/diagrams", "assets/img", "assets/audio"):
        d = SITE / rel_dir
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    print(f"Removed {removed} staged files from site/")
    return 0

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="verify staged copies match SHA-256")
    group.add_argument("--clean", action="store_true", help="remove staged copies only")
    args = parser.parse_args()

    mappings = collect_mappings()
    if args.check:
        return cmd_check(mappings)
    if args.clean:
        return cmd_clean(mappings)
    return cmd_build(mappings)

if __name__ == "__main__":
    raise SystemExit(main())
