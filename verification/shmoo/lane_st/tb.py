"""Cocotb RTL testbench for Shmoo Plot 3: 4-Lane TCMP/LATE Isolation."""

from __future__ import annotations

import csv
import os
from pathlib import Path

import cocotb

from sw.chio import assemble_file
from verification.chronio_driver import ChronIODriver

HERE = Path(__file__).resolve().parent
EXP_EDGES = 16


@cocotb.test()
async def shmoo_lane_st(dut):
    """Sweep Lane 0 TPER (1..16) vs. aggressor load level (0..4) on RTL."""
    chip = ChronIODriver(dut)
    await chip.reset()
    assert await chip.read_id() == b"ChronIO\x00"

    prog = assemble_file(HERE / "lane_st.chio")
    base_words = list(prog.words)
    patch_idx = prog.labels[0]["patch_tper"]
    pc_l0 = prog.lane_pcs[0]
    pc_l1_at = prog.labels[1]["l1_at"]
    pc_l1_ser = prog.labels[1]["l1_ser"]
    pc_l2 = prog.lane_pcs[2]
    pc_l3 = prog.lane_pcs[3]

    out_csv = Path(os.environ.get("SHMOO_OUT", str(HERE / "lane_st.csv")))
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    tper4_fail = 0
    with out_csv.open("w", encoding="ascii", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tper", "load_level", "late", "n_edges", "exact_intervals", "max_jitter", "score"])

        for load in range(5):
            for tper in range(1, 17):
                words = list(base_words)
                words[patch_idx] = (0x0B << 27) | (tper & 0xFFFF)

                await chip.reset()
                await chip.write_imem(words, 0)

                if load >= 2:
                    for k in range(8):
                        await chip.push_tx(1, 0xA500 + k * 0x11)

                if load == 1:
                    await chip.lane_start(1, pc_l1_at)
                elif load >= 2:
                    await chip.lane_start(1, pc_l1_ser)
                if load >= 3:
                    await chip.lane_start(2, pc_l2)
                    await chip.lane_start(3, pc_l3)
                if load >= 1:
                    await chip.tick(48)

                edges: list[int] = []
                prev_p2 = (chip.uo_out >> 2) & 1

                def monitor(c: ChronIODriver) -> None:
                    nonlocal prev_p2
                    p2 = (c.uo_out >> 2) & 1
                    if p2 != prev_p2:
                        edges.append(c.cycle)
                        prev_p2 = p2

                chip.hook = monitor
                await chip.lane_start(0, pc_l0)

                max_wait = 160 + 20 * tper
                end_cycle = chip.cycle + max_wait
                tx_seq = 0x5A00
                while chip.cycle < end_cycle:
                    if load == 4:
                        st = await chip.live_status()
                        if (st >> 4) & 1:
                            break
                        if (st >> 1) & 1:
                            await chip.push_tx(1, tx_seq)
                            tx_seq = (tx_seq + 1) & 0xFFFF
                    else:
                        await chip.tick(16)
                chip.hook = None

                late = 1
                for _ in range(8):
                    if await chip.rx_ready(0):
                        late = ((await chip.pop_rx(0)) >> 3) & 1
                        break
                    await chip.tick(16)

                n_edges = len(edges)
                n_int = min(max(n_edges - 1, 0), EXP_EDGES - 1)
                exact_intervals = 0
                max_jitter = 0
                for i in range(n_int):
                    err = abs((edges[i + 1] - edges[i]) - tper)
                    if err == 0:
                        exact_intervals += 1
                    if err > max_jitter:
                        max_jitter = err

                frac = exact_intervals / (EXP_EDGES - 1)
                score = frac if (late == 0 and n_edges == EXP_EDGES) else 0.5 * frac
                w.writerow([tper, load, late, n_edges, exact_intervals, max_jitter, f"{score:.6f}"])

                if tper >= 4 and (late != 0 or n_edges != EXP_EDGES or exact_intervals != EXP_EDGES - 1 or max_jitter != 0):
                    tper4_fail += 1

    assert tper4_fail == 0, f"Isolation failed on {tper4_fail} points with TPER >= 4"
