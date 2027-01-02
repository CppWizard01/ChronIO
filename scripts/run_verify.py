#!/usr/bin/env python3
"""Verification runner for `make verify`."""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "build" / "results"

def run_step(label: str, cmd: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> float:
    t0 = time.monotonic()
    print(f"\n==> [{label}] {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, check=False)
    dt = time.monotonic() - t0
    if proc.returncode != 0:
        raise RuntimeError(f"Step '{label}' failed with exit code {proc.returncode} ({dt:.1f}s)")
    print(f"<== [{label}] PASS ({dt:.1f}s)", flush=True)
    return dt

def run_parallel_suite(label: str, cmd: list[str], xml_path: Path) -> tuple[str, int, float, str]:
    t0 = time.monotonic()
    env = os.environ.copy()
    env["COCOTB_RESULTS_FILE"] = str(xml_path)
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    dt = time.monotonic() - t0
    tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-30:])
    return label, proc.returncode, dt, tail

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jobs", type=int, default=4, help="parallel simulation workers (default: 4)")
    ap.add_argument("--seeds", type=int, default=3, help="CRV seeds per profile (default: 3)")
    ap.add_argument("--formal", action="store_true", help="also run `make formal` (requires dune + sby)")
    args = ap.parse_args()

    t_start = time.monotonic()
    timings: list[tuple[str, float]] = []

    try:
        timings.append(("check-frozen", run_step("check-frozen", ["make", "check-frozen"])))
        timings.append(("lint", run_step("lint", ["make", "lint"])))
        timings.append((
            "pytest",
            run_step(
                "pytest",
                [
                    sys.executable, "-m", "pytest", "-q",
                    "test/test_chio.py",
                    "test/test_chio_timing.py",
                    "test/test_protocols.py",
                    "test/test_playground_sync.py",
                    "verification/common/test_crc.py",
                ],
            ),
        ))
        timings.append(("timing", run_step("timing", ["make", "timing"])))

        # Tiny Tapeout top-level Icarus test (clean afterwards so repo stays spotless)
        dt_clean = run_step("test-top-clean", ["make", "-C", "test", "clean"])
        dt_run = run_step("test-top", ["make", "-C", "test"])
        timings.append(("test-top", dt_clean + dt_run))
        for p in (ROOT / "test" / "sim_build", ROOT / "test" / "results.xml", ROOT / "test" / "tb.fst"):
            if p.is_dir():
                shutil.rmtree(p)
            elif p.is_file():
                p.unlink()

        # Build shared build/rtl/Vtop once and run tools suite
        timings.append(("tools", run_step("tools", ["make", "-C", "verification/tools"])))

        # Parallel protocol + drand + random suites (each writes its own JUnit XML)
        if RESULTS_DIR.exists():
            shutil.rmtree(RESULTS_DIR)
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)

        # Schedule slowest suites first for optimal load balance
        suites = [
            ("pulse", ["make", "-C", "verification/protocols", "FAMILY=pulse"]),
            ("drand", ["make", "-C", "verification/drand"]),
            ("network", ["make", "-C", "verification/protocols", "FAMILY=network"]),
            ("serial", ["make", "-C", "verification/protocols", "FAMILY=serial"]),
            ("control", ["make", "-C", "verification/protocols", "FAMILY=control"]),
            ("random", ["make", "-C", "verification/random", f"SEEDS={args.seeds}"]),
            ("debug", ["make", "-C", "verification/protocols", "FAMILY=debug"]),
            ("audio", ["make", "-C", "verification/protocols", "FAMILY=audio"]),
            ("concurrent", ["make", "-C", "verification/protocols", "FAMILY=concurrent"]),
            ("two-chip", ["make", "-C", "verification/two_chip"]),
        ]

        print(f"\n==> [rtl-suites] Running {len(suites)} cocotb suites with JOBS={args.jobs}...", flush=True)
        t_par = time.monotonic()
        failures: list[tuple[str, int, str]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futs = {
                pool.submit(run_parallel_suite, name, cmd, RESULTS_DIR / f"{name}.xml"): name
                for name, cmd in suites
            }
            for fut in concurrent.futures.as_completed(futs):
                name, rc, dt, tail = fut.result()
                status = "PASS" if rc == 0 else f"FAIL(rc={rc})"
                print(f"    [{name:<10s}] {status:<10s} ({dt:.1f}s)", flush=True)
                if rc != 0:
                    failures.append((name, rc, tail))

        if failures:
            for name, rc, tail in failures:
                print(f"\n--- FAILURE LOG: {name} (rc={rc}) ---\n{tail}", file=sys.stderr)
            raise RuntimeError(f"{len(failures)} cocotb suite(s) failed: {[f[0] for f in failures]}")
        timings.append(("rtl-suites", time.monotonic() - t_par))

        # Generate single source-of-truth results table + update README & docs
        timings.append((
            "gen-results",
            run_step(
                "gen-results",
                [sys.executable, "scripts/gen_results.py", "--xml-dir", str(RESULTS_DIR), "--write"],
            ),
        ))

        # Stage and verify site assets (including site/assets/results.json)
        timings.append(("site-build", run_step("site-build", [sys.executable, "scripts/build_site.py"])))
        timings.append(("site-check", run_step("site-check", [sys.executable, "scripts/build_site.py", "--check"])))

        if args.formal:
            timings.append(("formal", run_step("formal", ["make", "formal"])))

    except RuntimeError as exc:
        print(f"\nVERIFY FAILED: {exc}", file=sys.stderr)
        return 1

    total = time.monotonic() - t_start
    print("\n================ VERIFY SUMMARY ================")
    for name, dt in timings:
        print(f"  {name:<14s} PASS  ({dt:6.1f}s)")
    print(f"  {'TOTAL':<14s} PASS  ({total:6.1f}s)")
    print("================================================")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
