"""Cocotb RTL testbench for Shmoo Plot 2: DPLL Lock Margin."""

from __future__ import annotations

import csv
import math
import os
from pathlib import Path

import cocotb

from sw.chio import assemble_file
from verification.chronio_driver import ChronIODriver

HERE = Path(__file__).resolve().parent
SERDIV = 60.0
N_PREAMBLE = 4
N_PAYLOAD = 60
PHASES = (0.0, 0.25, 0.5, 0.75)


def _build_stream(n_run: int) -> list[int]:
    # 4-bit alternating lock preamble (1, 0, 1, 0) + 60 payload bits of run length n_run
    bits = [1, 0, 1, 0]
    for i in range(N_PAYLOAD):
        bits.append(1 if ((i // n_run) & 1) == 0 else 0)
    return bits


@cocotb.test()
async def shmoo_dpll_margin(dut):
    """Sweep TX frequency offset vs. edge-free run length across 4 fractional phases."""
    chip = ChronIODriver(dut)
    await chip.reset(ui_hi=1 << 3)
    assert await chip.read_id() == b"ChronIO\x00"

    words = assemble_file(HERE / "dpll_margin.chio").words

    quick = os.environ.get("SHMOO_QUICK") == "1"
    if quick:
        n_vals = [1, 5, 6, 12]
        df_vals = [-10.0, -7.0, 0.0, 8.5, 11.0]
    else:
        n_vals = list(range(1, 17))
        df_vals = [-15.0 + 0.5 * i for i in range(61)]

    out_csv = Path(os.environ.get("SHMOO_OUT", str(HERE / "dpll_margin.csv")))
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    nom_ok = 0
    with out_csv.open("w", encoding="ascii", newline="") as f:
        w = csv.writer(f)
        w.writerow(["df_pct", "n_run", "bit_acc", "all_pass"])

        for n_run in n_vals:
            stream = _build_stream(n_run)
            for df_pct in df_vals:
                t_tx = SERDIV / (1.0 + df_pct / 100.0)
                acc_sum = 0.0
                all_pass = 1

                for phase in PHASES:
                    await chip.reset(ui_hi=1 << 3)
                    await chip.write_imem(words, 0)
                    await chip.lane_start(0, 0)
                    await chip.tick(48)

                    # Start bit (0) with fractional phase offset
                    t_end = math.floor(phase + t_tx)
                    chip.ext_ui = 0
                    await chip.tick(t_end)
                    next_edge = phase + t_tx
                    cur_clk = t_end

                    # 64 bits (4 preamble + 60 payload) via float phase accumulator
                    for bit in stream:
                        next_edge += t_tx
                        target_clk = math.floor(next_edge)
                        chip.ext_ui = bit << 3
                        await chip.tick(target_clk - cur_clk)
                        cur_clk = target_clk

                    # Trailing edge so final bit and autopush complete cleanly
                    chip.ext_ui = (stream[-1] ^ 1) << 3
                    await chip.tick(120)

                    rx_words: list[int] = []
                    for _ in range(4):
                        if not await chip.rx_ready(0):
                            break
                        rx_words.append(await chip.pop_rx(0))

                    bits_ok = 0
                    for b in range(N_PREAMBLE, N_PREAMBLE + N_PAYLOAD):
                        widx = b // 16
                        if widx < len(rx_words) and ((rx_words[widx] >> (b % 16)) & 1) == stream[b]:
                            bits_ok += 1

                    acc_sum += bits_ok / N_PAYLOAD
                    if bits_ok != N_PAYLOAD:
                        all_pass = 0

                bit_acc = acc_sum / len(PHASES)
                w.writerow([f"{df_pct:.1f}", n_run, f"{bit_acc:.6f}", all_pass])
                if df_pct == 0.0 and all_pass == 1:
                    nom_ok += 1

    assert nom_ok == len(n_vals), f"Nominal (df=0%) failed: {nom_ok}/{len(n_vals)}"
