"""Pulse-timed, RFID, IR, LED, and single-wire protocol tests."""

from __future__ import annotations

import re

import cocotb

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import Ws2818Decoder
from verification.protocols.decoders import (
    CLK_HZ,
    decode_dshot,
    decode_sirc,
    dshot_crc,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_ws2818,
)
from verification.protocols.sigrok import (
    PULSE_DIR,
    bit,
    capture_fixed,
    capture_pins,
    get_bit,
    pop_done,
    run_sigrok,
    setup_proto,
)
async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=PULSE_DIR, **reset_kw)

async def setup_proto_pool(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=PULSE_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=PULSE_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext_frozen(dut, filename: str, *, replace=None, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=PULSE_DIR, check_frozen=True, replace=replace, **reset_kw)

async def capture_fixed_ext(chip, prog, extract, *, step: int, n_samples: int, per_cycle_hook=None, check_done: bool = True):
    return await capture_fixed(
        chip, prog, extract, step=step, n_samples=n_samples,
        per_cycle_hook=per_cycle_hook, drive_after_hook=True,
        check_done=check_done, pop_token=False,
    )

@cocotb.test()
async def test_ws2818(dut):
    grb = (0xA5, 0x3C, 0x91)
    exp = golden_ws2818(grb, tper=25)

    chip, prog = await setup_proto_extra(dut, "ws2818.chio")
    await chip.push_tx_many(0, list(grb))

    dec = Ws2818Decoder(pin_bit=2, tper=25)

    with chip.with_hook(dec):
        await chip.start_lanes(prog, 0)
        (status,) = await chip.pop_rx_many(0, 1, max_polls=400, step=25, label="ws2818 status")

    actual = {
        "pixel": dec.pixel,
        "pulse_widths": sorted(set(dec.high_widths)),
        "bit_periods_ok": len(dec.bit_periods) == 23 and set(dec.bit_periods) == {75},
        "late": get_bit(status, 3),
    }
    compare_and_report(
        dut._log, "WS2818 800 kHz", exp, actual,
        f"pixel={actual['pixel']:#08x}, H={actual['pulse_widths']} clks, LATE={actual['late']}",
    )

@cocotb.test()
async def test_sigrok_ws2818(dut):
    with capture_pins(lambda c: bit(c.uo_out, 2), pre=[0] * 100, post=[0] * 4000) as cap:
        await test_ws2818.func(dut)
    out = run_sigrok(cap, 1, "rgb_led_ws281x:din=0")
    assert "3CA591" in out.upper(), f"WS2818 missing RGB #3CA591:\n{out}"
    dut._log.info("[PASS] sigrok WS2818 800 kHz           | RGB=#3CA591")

@cocotb.test()
async def test_pool_onewire(dut):
    chip, prog = await setup_proto_pool(dut, "onewire_link.chio")
    await chip.push_tx(0, 0xCC)  # Skip ROM command
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=2000, pre=[1] * 40, post=[1] * 40,
    )
    out = run_sigrok(cap, 1, "onewire_link:owr=0,onewire_network", samplerate=1_000_000)
    assert "Reset" in out and "Presence" in out, f"1-Wire missing Reset/Presence:\n{out}"
    assert "SKIP ROM" in out.upper() or "0XCC" in out.upper(), f"1-Wire missing Skip ROM (0xCC):\n{out}"
    dut._log.info("[PASS] pool onewire_link          | Reset + Presence + Skip ROM (0xCC)")

@cocotb.test()
async def test_pool_ir_rc5(dut):
    # 14-bit frame: SB1=1, SB2=1, T=1, Addr=0x05 (00101), Cmd=0x2A (101010)
    frame14 = (1 << 13) | (1 << 12) | (1 << 11) | (0x05 << 6) | 0x2A
    chip, prog = await setup_proto_pool(dut, "ir_rc5.chio")
    await chip.push_tx(0, frame14 << 2)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=30_000, pre=[1] * 400, post=[1] * 400,
    )
    out = run_sigrok(cap, 1, "ir_rc5:ir=0:polarity=active-low", samplerate=1_000_000)
    assert "Startbit1: 1" in out and "Startbit2: 1" in out, f"RC-5 startbits missing:\n{out}"
    assert "Toggle: 1" in out or "Togglebit: 1" in out, f"RC-5 toggle missing:\n{out}"
    assert re.search(r"Address:\s*0x0?5\b|Address:\s*5\b", out), f"RC-5 address mismatch:\n{out}"
    assert re.search(r"Command:\s*0x2[Aa]\b|Command:\s*42\b", out), f"RC-5 command mismatch:\n{out}"
    dut._log.info("[PASS] pool ir_rc5                | SB1=1 SB2=1 T=1 Addr=0x05 Cmd=0x2A")

@cocotb.test()
async def test_sirc(dut):
    addr, cmd = 0x01, 0x15  # TV Power/Channel
    chip, prog = await setup_proto_ext(dut, "sirc.chio")
    await chip.push_tx(0, (addr << 7) | cmd)
    # (4+8+2+12*6+8)*18000 = 1,692,000 clks -> step=120 -> 14,500 samples @ 500 kHz
    cap = await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 2), step=120, n_samples=14_500)
    await pop_done(chip)
    dec = decode_sirc(bytes(cap), 500_000)
    assert dec["addr"] == addr and dec["cmd"] == cmd, f"SIRC mismatch: {dec}"
    dut._log.info(f"[PASS] ext sirc                   | addr={addr:#04x} cmd={cmd:#04x}")

def build_em4100_words(tag_hex: str) -> list[int]:
    nibbles = [int(c, 16) for c in tag_hex]
    assert len(nibbles) == 10
    bits = [1] * 9
    col_p = [0, 0, 0, 0]
    for nib in nibbles:
        row_p = 0
        for j in range(4):
            b = (nib >> (3 - j)) & 1
            bits.append(b)
            row_p ^= b
            col_p[j] ^= b
        bits.append(row_p)
    bits.extend(col_p)
    bits.append(0)
    assert len(bits) == 64
    words = []
    for k in range(0, 64, 16):
        w = 0
        for b in bits[k:k + 16]:
            w = (w << 1) | b
        words.append(w)
    return words

@cocotb.test()
async def test_ext_em4100(dut):
    tag = "123456789A"
    chip, prog = await setup_proto_ext_frozen(dut, "em4100.chio")
    await chip.push_tx_many(0, build_em4100_words(tag))
    # 2 frames * 64 bits * 2 half-bits * 15360 = 3,932,160 clks -> step=120 -> 34k samples @ 500 kHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=120, n_samples=34_000, pre=[0] * 128, post=[0] * 128,
    )
    out = run_sigrok(cap, 1, "em4100:data=0:polarity=active-low", samplerate=500_000)
    assert f"TAG: {tag}" in out.upper(), f"EM4100 missing tag {tag}:\n{out}"
    assert "ERROR" not in out.upper(), f"EM4100 parity error:\n{out}"
    dut._log.info(f"[PASS] ext em4100                 | Tag={tag} (row+col parity OK)")

@cocotb.test()
async def test_ext_iso14443a(dut):
    tx_bytes = [0x93, 0x20]  # ISO 14443A Anticollision CL1
    chip, prog = await setup_proto_ext_frozen(dut, "iso14443a.chio")
    await chip.push_tx_many(0, tx_bytes)
    # (8 + 4 + 18*4 + 4 + 12)*142 = 14,200 clks -> step=10 -> 1,550 samples @ 6 MHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=10, n_samples=1_550, pre=[], post=[1] * 400,
    )
    first_hi = cap.find(1)
    assert first_hi >= 0, "ISO 14443A line never went high"
    cap = bytearray([1] * 100) + cap[first_hi:]
    out = run_sigrok(cap, 1, "miller:data=0:baudrate=106000:edge=falling", samplerate=6_000_000)
    assert "ERROR" not in out, f"ISO 14443A Miller error:\n{out}"
    bits_list = re.findall(r"miller-\d+:\s*([01])\s*$", out, flags=re.M)
    got_bits = "".join(bits_list)

    exp_parts = ["0"]  # SOF
    for b in tx_bytes:
        exp_parts.extend(str((b >> k) & 1) for k in range(8))
        exp_parts.append(str((bin(b).count("1") ^ 1) & 1))  # odd parity
    exp_parts.append("0")  # EOF
    exp_bits = "".join(exp_parts)
    assert got_bits == exp_bits, f"ISO 14443A mismatch:\ngot={got_bits}\nexp={exp_bits}\n{out}"
    dut._log.info(f"[PASS] ext iso14443a              | 106k Modified Miller {[f'{x:02X}' for x in tx_bytes]} + odd parity")

def qi_frame11(b: int) -> int:
    par = (bin(b).count("1") + 1) & 1  # odd parity
    return ((b & 0xFF) << 1) | (par << 9) | (1 << 10)

@cocotb.test()
async def test_ext_qi(dut):
    pkt = [0x01, 0x80, 0x81]  # Signal Strength=0x80, XOR checksum=0x81
    words = [qi_frame11(b) for b in pkt]
    chip, prog = await setup_proto_ext_frozen(dut, "qi.chio")
    await chip.push_tx_many(0, words)
    # (8 + 22 + 3*22 + 2 + 8)*15000 = 1,590,000 clks -> step=120 -> 14,500 samples @ 500 kHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=120, n_samples=14_500, pre=[0] * 100, post=[0] * 100,
    )
    out = run_sigrok(cap, 1, "qi:qi=0", samplerate=500_000)
    low = out.lower()
    assert "01" in low and "80" in low and "81" in low, f"Qi missing bytes:\n{out}"
    assert "checksum ok" in low or ("ok" in low and "err" not in low), f"Qi checksum error:\n{out}"
    dut._log.info("[PASS] ext qi                     | Signal Strength 0x01 0x80 CHK=0x81 (OK)")

@cocotb.test()
async def test_pool_morse(dut):
    chip, prog = await setup_proto_pool(dut, "morse.chio")
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=4200, pre=[0] * 100, post=[0] * 100,
    )
    out = run_sigrok(cap, 1, "morse:data=0:timeunit=0.0001", samplerate=1_000_000)
    assert "SOS" in out.upper(), f"Morse missing SOS:\n{out}"
    dut._log.info("[PASS] pool morse                 | decoded 'SOS'")

@cocotb.test()
async def test_pool_pwm(dut):
    chip, prog = await setup_proto_pool(dut, "pwm.chio")
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=1, n_samples=7000, pre=[0] * 100, post=[0] * 100,
    )
    out = run_sigrok(cap, 1, "pwm:data=0", samplerate=CLK_HZ)
    for duty in ("20", "50", "80"):
        assert re.search(rf"\b{duty}(?:\.0+)?%", out), f"PWM missing {duty}% duty:\n{out}"
    dut._log.info("[PASS] pool pwm                   | 100 kHz duty sweep 20% / 50% / 80%")

def build_dcf77_words() -> list[int]:
    """Encode 2026-06-15 (Mon=1) 14:35 CEST."""
    bits = [0] * 59

    def put_bcd(start: int, width: int, val: int) -> None:
        lo, hi = val % 10, val // 10
        v = lo | (hi << 4)
        for i in range(width):
            bits[start + i] = (v >> i) & 1

    bits[17] = 1  # CEST
    bits[18] = 0  # CET
    bits[20] = 1  # start of encoded time
    put_bcd(21, 7, 35)  # minute 35
    bits[28] = sum(bits[21:28]) & 1
    put_bcd(29, 6, 14)  # hour 14
    bits[35] = sum(bits[29:35]) & 1
    put_bcd(36, 6, 15)  # day 15
    put_bcd(42, 3, 1)   # Monday
    put_bcd(45, 5, 6)   # June
    put_bcd(50, 8, 26)  # 2026
    bits[58] = sum(bits[36:58]) & 1

    words = []
    for k in range(0, 64, 16):
        w = 0
        for i in range(16):
            if k + i < 59 and bits[k + i]:
                w |= 1 << i
        words.append(w)
    return words

@cocotb.test()
async def test_ext_dcf77(dut):
    # Scaled 1000x (TPER 30000->30, 1 kHz sample rate) so a 62 s minute frame fits in sim.
    chip, prog = await setup_proto_ext_frozen(
        dut, "dcf77.chio", replace=(".const TPER 30000", ".const TPER 30"),
    )
    await chip.push_tx_many(0, build_dcf77_words())
    # (4000 + 59*2000) * 30 = 3,660,000 clks -> step=60 -> 61,500 samples @ 1 kHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=61_500, pre=[0] * 100, post=[0] * 100,
    )
    out = run_sigrok(cap, 1, "dcf77:data=0", samplerate=1_000)
    for expected in (
        "Minutes: 35", "Minute parity: OK",
        "Hours: 14", "Hour parity: OK",
        "Day: 15", "June", "Year: 26", "CEST: in effect", "Date parity: OK",
    ):
        assert expected in out, f"DCF77 missing {expected!r}:\n{out}"
    assert "INVALID" not in out.upper(), f"DCF77 parity/timing error:\n{out}"
    dut._log.info("[PASS] ext dcf77                  | 2026-06-15 Mon 14:35 CEST (1000x sim scale, parities OK)")

@cocotb.test()
async def test_dshot(dut):
    throttle, telemetry = 1048, 1
    crc = dshot_crc(throttle, telemetry)
    word = (throttle << 5) | (telemetry << 4) | crc
    chip, prog = await setup_proto_ext(dut, "dshot.chio")
    await chip.push_tx(0, word)
    # (8 + 2*(128+16))*25 = 7,400 clks
    cap = await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 2), step=1, n_samples=8_200)
    await pop_done(chip)
    frames = decode_dshot(bytes(cap), CLK_HZ)
    assert len(frames) == 2, f"DShot expected 2 frames, got {frames}"
    for fr in frames:
        assert fr["throttle"] == throttle and fr["telemetry"] == telemetry and fr["crc"] == crc
    dut._log.info(f"[PASS] ext dshot300               | 2x throttle={throttle} tel={telemetry} crc={crc:#x}")
