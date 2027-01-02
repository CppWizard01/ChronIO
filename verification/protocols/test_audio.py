"""Audio protocol tests (I2S, TDM, S/PDIF)."""

from __future__ import annotations

import cocotb

from verification.protocols.bfm import I2sReceiver
from verification.protocols.golden import (
    compare_and_report,
    golden_i2s,
)
from verification.protocols.sigrok import (
    CLK_HZ,
    AUDIO_DIR,
    bit,
    capture_fixed,
    capture_pins,
    pack,
    run_sigrok,
    setup_proto,
)

async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=AUDIO_DIR, **reset_kw)

async def setup_proto_pool(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=AUDIO_DIR, check_frozen=True, **reset_kw)

@cocotb.test()
async def test_i2s(dut):
    left = [0x1234, 0xA55A]
    right = [0x5678, 0x0F0F]
    interleaved = [s for pair in zip(left, right) for s in pair]
    exp = golden_i2s(left, right)

    chip, prog = await setup_proto_extra(dut, "i2s.chio")
    await chip.push_tx_many(0, interleaved)

    rx = I2sReceiver()
    with chip.with_hook(rx):
        await chip.start_lanes(prog, 0)
        await chip.tick(1400)

    actual = {"left": rx.left[: len(left)], "right": rx.right[: len(right)]}
    compare_and_report(
        dut._log, "I2S Stereo Audio", exp, actual,
        f"L={[hex(x) for x in actual['left']]}, R={[hex(x) for x in actual['right']]}",
    )

@cocotb.test()
async def test_sigrok_i2s(dut):
    # Append one trailing WS flip so sigrok's i2s decoder flushes the 4th sample.
    flush_ws = [pack(0, 0, 0)] * 4 + [pack(0, 1, 0)] * 4 + [pack(1, 1, 0)] * 4 + [pack(0, 1, 0)] * 4
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 4), bit(c.uo_out, 2)),
        pre=[pack(0, 1, 0)] * 16,
        post=flush_ws,
    ) as cap:
        await test_i2s.func(dut)
    out = run_sigrok(cap, 3, "i2s:sck=0:ws=1:sd=2")
    for val in (0x1234, 0x5678, 0xA55A, 0x0F0F):
        assert f"{val:04X}" in out.upper(), f"I2S missing 0x{val:04X}:\n{out}"
    dut._log.info("[PASS] sigrok I2S Stereo Audio         | L=['1234', 'A55A'] R=['5678', '0F0F']")

@cocotb.test()
async def test_pool_tdm_audio(dut):
    frame = [0x1234, 0x5678, 0xA55A, 0x0F0F]
    chip, prog = await setup_proto_pool(dut, "tdm_audio.chio")
    await chip.push_tx_many(0, frame + frame)
    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 4), bit(c.uo_out, 2)),
        step=1, n_samples=10_500, pre=[pack(0, 0, 0)] * 16, post=[pack(0, 0, 0)] * 16,
    )
    out = run_sigrok(cap, 3, "tdm_audio:clock=0:frame=1:data=2:bps=16:channels=4:edge=rising", samplerate=CLK_HZ)
    low = out.lower()
    for s in frame:
        assert f"{s:04x}" in low, f"TDM missing sample {s:#06x}:\n{out}"
    dut._log.info(f"[PASS] pool tdm_audio             | 4-ch x 16-bit {[f'{x:04X}' for x in frame]}")

def spdif_words(audio24: int, *, v: int = 0, s: int = 0, c: int = 0) -> tuple[int, int]:
    w = (audio24 & 0xFFFFFF) | ((v & 1) << 24) | ((s & 1) << 25) | ((c & 1) << 26)
    parity = bin(w).count("1") & 1
    w |= parity << 27
    return w & 0xFFFF, (w >> 16) & 0x0FFF

@cocotb.test()
async def test_pool_spdif(dut):
    sf0 = spdif_words(0x123456, c=0)  # B preamble
    sf1 = spdif_words(0xA55A30, c=1)  # W preamble
    sf2 = spdif_words(0x3C3C90, c=0)  # M preamble
    chip, prog = await setup_proto_pool(dut, "spdif.chio")
    await chip.push_tx_many(0, [*sf0, *sf1, *sf2])
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=1, n_samples=17_000, pre=[], post=[0] * 80,
    )
    # libsigrokdecode spdif/pd.py:229 drops the first edge without updating samplenum_prev_edge,
    # so trim leading zeros to put edge 0 at index 0.
    first_one = cap.find(1)
    assert first_one >= 0, "SPDIF line never toggled high"
    cap = cap[first_one:]
    out = run_sigrok(cap, 1, "spdif:data=0", samplerate=CLK_HZ)
    up = out.upper()
    assert "PREAMBLE W" in up and "PREAMBLE M" in up, f"SPDIF missing W/M preambles:\n{out}"
    assert "A55A30" in up and "3C3C90" in up, f"SPDIF missing audio samples:\n{out}"
    dut._log.info("[PASS] pool spdif                 | Preambles W/M + Audio 0xA55A30 / 0x3C3C90")
