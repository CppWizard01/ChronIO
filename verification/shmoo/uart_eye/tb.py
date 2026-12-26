from __future__ import annotations

import csv
import os
from pathlib import Path

import cocotb

from sw.chio import assemble_file
from verification.chronio_driver import ChronIODriver

HERE = Path(__file__).resolve().parent
TPER_RX = 60
TEST_BYTES = [0x55, 0xAA, 0xA3, 0x5C, 0x0F, 0xF0, 0x81, 0x7E]


async def _send_uart_byte(chip: ChronIODriver, byte_val: int, t_tx: int) -> None:
    chip.ext_ui = 0  # start bit LOW on ui_in[3]
    await chip.tick(t_tx)
    for b in range(8):
        chip.ext_ui = ((byte_val >> b) & 1) << 3
        await chip.tick(t_tx)
    chip.ext_ui = 1 << 3  # 3 stop/idle bits HIGH
    await chip.tick(3 * t_tx)


@cocotb.test()
async def shmoo_uart_eye(dut):
    """Sweep TX bit period vs. RX sample offset directly on RTL via cocotb."""
    chip = ChronIODriver(dut)
    await chip.reset(ui_hi=1 << 3)
    assert await chip.read_id() == b"ChronIO\x00"

    prog = assemble_file(HERE / "uart_eye.chio")
    patch_idx = prog.labels[0]["patch_t0"]
    base_words = list(prog.words)

    quick = os.environ.get("SHMOO_QUICK") == "1"
    if quick:
        s_vals = [-8, 0, 30, 58, 66]
        t_vals = [52, 56, 60, 64, 68]
    else:
        s_vals = list(range(-10, 71))
        t_vals = list(range(44, 77))

    out_csv = Path(os.environ.get("SHMOO_OUT", str(HERE / "uart_eye.csv")))
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    nom_bytes = -1
    with out_csv.open("w", encoding="ascii", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tper_tx", "sample_offset_s", "bits_ok", "bytes_ok", "bit_acc", "all_pass"])

        for s in s_vals:
            words = list(base_words)
            words[patch_idx] = (0x0B << 27) | (1 << 16) | ((TPER_RX + s) & 0xFFFF)

            for t_tx in t_vals:
                await chip.reset(ui_hi=1 << 3)
                await chip.write_imem(words, 0)
                await chip.lane_start(0, 0)
                await chip.tick(32)

                for b in TEST_BYTES:
                    await _send_uart_byte(chip, b, t_tx)
                await chip.tick(96)

                bits_ok = 0
                bytes_ok = 0
                for exp in TEST_BYTES:
                    if not await chip.rx_ready(0):
                        continue
                    got = (await chip.pop_rx(0)) & 0xFF
                    bits_ok += (~(got ^ exp) & 0xFF).bit_count()
                    if got == exp:
                        bytes_ok += 1

                bit_acc = bits_ok / 64.0
                all_pass = 1 if bytes_ok == 8 else 0
                w.writerow([t_tx, s, bits_ok, bytes_ok, f"{bit_acc:.6f}", all_pass])
                if t_tx == TPER_RX and s == 30:
                    nom_bytes = bytes_ok

    assert nom_bytes == 8, f"Nominal (60, 30) failed: {nom_bytes}/8 bytes"
