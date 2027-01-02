"""HID, display, sensor, industrial, motion, and avionics protocol tests."""

from __future__ import annotations

import re

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import (
    NesController,
    ps2_send_frame,
)
from verification.protocols.decoders import (
    CLK_HZ,
    AdbDeviceBfm,
    BissCEncoderBfm,
    N64ControllerBfm,
    Tm1637Target,
    decode_adb,
    decode_arinc429,
    decode_dcc,
    decode_mil1553,
    decode_n64,
    decode_sent,
    decode_tm1637,
    decode_xy2_100,
    sent_crc4,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_nes,
    golden_ps2,
)
from verification.protocols.sigrok import (
    DEVICES_DIR,
    bit,
    capture_fixed,
    capture_pins,
    pack,
    pack_bus,
    pop_done,
    run_sigrok,
    setup_proto,
    split_idle_frames,
)
async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=DEVICES_DIR, **reset_kw)

async def setup_proto_pool(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=DEVICES_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=DEVICES_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext_frozen(dut, filename: str, *, replace=None, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=DEVICES_DIR, check_frozen=True, replace=replace, **reset_kw)

async def capture_fixed_ext(chip, prog, extract, *, step: int, n_samples: int, per_cycle_hook=None, check_done: bool = True):
    return await capture_fixed(
        chip, prog, extract, step=step, n_samples=n_samples,
        per_cycle_hook=per_cycle_hook, drive_after_hook=True,
        check_done=check_done, pop_token=False,
    )

@cocotb.test()
async def test_ps2(dut):
    frames = [(0x1C, False), (0xF0, False), (0x1C, False), (0x29, True)]  # (byte, bad_parity)
    exp = golden_ps2(frames)

    chip, prog = await setup_proto(dut, "ps2.chio", prog_dir=DEVICES_DIR, ui_hi=(1 << 3) | (1 << 4))
    await chip.start_lanes(prog, 0)
    for byte, bad in frames:
        await ps2_send_frame(chip, byte, bad_parity=bad)
    actual = {"words": await chip.pop_rx_many(0, len(frames), label="ps2 scan code")}

    compare_and_report(
        dut._log, "PS/2 Keyboard", exp, actual,
        f"words={[hex(w) for w in actual['words']]}",
    )

@cocotb.test()
async def test_sigrok_ps2(dut):
    expected = [(0x1C, False), (0xF0, False), (0x1C, False), (0x29, True)]
    with capture_pins(lambda c: pack(bit(c.ext_ui, 4), bit(c.ext_ui, 3))) as cap:
        await test_ps2.func(dut)
    frames = split_idle_frames(cap, clk_bit=0, min_idle=40)
    assert len(frames) == len(expected), f"PS/2 split {len(frames)} frames, expected {len(expected)}"
    # Upstream libsigrokdecode 0.5.3 ps2/pd.py:90 checks `bitcount < 11` (waits for 12 falling edges).
    flush = bytearray([pack(1, 1)] * 16 + [pack(0, 1)] * 16 + [pack(1, 1)] * 16)
    pre = bytearray([pack(1, 1)] * 32)
    decoded = []
    for (byte, bad), fcap in zip(expected, frames):
        out = run_sigrok(pre + fcap + flush, 2, "ps2:clk=0:data=1")
        summary = "\n".join(l for l in out.splitlines() if not re.match(r"ps2-\d+:\s*[01]\s*$", l))
        assert f"DATA: {byte:02X}" in summary.upper(), f"PS/2 expected 0x{byte:02X}:\n{summary}"
        assert ("PARITY ERROR" if bad else "PARITY OK") in summary.upper(), summary
        decoded.append(f"{byte:02X}({'ERR' if bad else 'OK'})")
    dut._log.info(f"[PASS] sigrok PS/2                     | {', '.join(decoded)}")

@cocotb.test()
async def test_nes(dut):
    states = [0x85, 0x3A, 0xFF]
    exp = golden_nes(states)

    chip, prog = await setup_proto_extra(dut, "nes.chio", ui_hi=1 << 3)
    pad = NesController(states)
    buttons: list[int] = []

    with chip.with_hook(pad):
        await chip.start_lanes(prog, 0)
        for k in range(len(states)):
            await chip.push_tx(0, 0)  # trigger one latch+read cycle
            (btn,) = await chip.pop_rx_many(0, 1, label=f"nes poll {k}")
            buttons.append(btn)

    actual = {"buttons": buttons}
    compare_and_report(dut._log, "NES Gamepad", exp, actual, f"buttons={[hex(b) for b in buttons]}")

@cocotb.test()
async def test_sigrok_nes(dut):
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 3), bit(c.ext_ui, 3)),
        pre=[pack(0, 1)] * 16,
        post=[pack(0, 1)] * 16,
    ) as cap:
        await test_nes.func(dut)
    out = run_sigrok(cap, 2, "spi:clk=0:miso=1:cpol=0:cpha=0,nes_gamepad", ["nes_gamepad=buttons"])
    assert "nes_gamepad" in out, f"NES decoder empty:\n{out}"
    dut._log.info(f"[PASS] sigrok NES Gamepad              | {out.strip().splitlines()[0]}")

@cocotb.test()
async def test_n64(dut):
    poll, reply = 0x01, 0x81002AE4
    chip, prog = await setup_proto_ext(dut, "n64.chio", uio=0b1)
    await chip.push_tx(0, poll)
    pad = N64ControllerBfm(reply, clk_hz=CLK_HZ)

    def hook(c: ChronIODriver) -> None:
        m_low = bool((c.uio_oe & 1) and not (c.uio_out & 1))
        bus = pad.step(c.cycle, m_low)
        c.ext_uio = bus

    # (6 + 8*4 + 2 + 200)*60 = 14,400 clks
    cap = await capture_fixed_ext(
        chip, prog, lambda c: c.ext_uio & 1,
        step=1, n_samples=15_500, per_cycle_hook=hook,
    )
    await pop_done(chip)
    # Trim pre-init 0s and first brief glitch (< 1 us) before console's 6 us idle HIGH
    bcap = bytes(cap)
    pos = bcap.find(b"\x01" * 180)
    assert pos >= 0, "N64 idle HIGH not found"
    dec = decode_n64(bcap[pos:], CLK_HZ)
    assert dec["poll"] == poll and dec["reply"] == reply, f"N64 mismatch: {dec}"
    dut._log.info(f"[PASS] ext n64                    | poll={poll:#04x} reply={reply:#010x}")

@cocotb.test()
async def test_adb(dut):
    cmd, reply = 0x3C, 0xA53C
    dev = AdbDeviceBfm(reply, clk_hz=CLK_HZ)
    chip, prog = await setup_proto_ext(dut, "adb.chio", uio=0b1)
    await chip.push_tx(0, cmd)
    cap = bytearray()
    await chip.start_lanes(prog, 0)
    # ~3,800 us * 60 clks/us = 228,000 clks -> step=1 (every clk for exact pulse-width check!)
    for _ in range(240_000):
        await ClockCycles(chip.dut.clk, 1)
        await FallingEdge(chip.dut.clk)
        chip.cycle += 1
        host_low = bool((chip.uio_oe & 1) and not (chip.uio_out & 1))
        bus = dev.step(chip.cycle, host_low)
        chip.ext_uio = bus
        chip.drive_inputs()
        cap.append(bus)
    assert await chip.rx_ready(0), "ADB lane 0 did not finish"
    rx_reply = await chip.pop_rx(0)
    assert await chip.pop_rx(0) == 0xCAFE
    assert dev.rx_cmd == cmd, f"ADB device RX cmd mismatch: got={dev.rx_cmd:#04x} exp={cmd:#04x}"
    assert rx_reply == reply, f"ADB host RX reply mismatch: got={rx_reply:#06x} exp={reply:#06x}"
    dec = decode_adb(cap, clk_hz=CLK_HZ)
    assert dec["cmd"] == cmd and dec["reply"] == reply, f"ADB wire mismatch: {dec}"
    dut._log.info(
        f"[PASS] ext adb                    | attn={dec['attn_us']:.0f}us cmd={cmd:#04x} "
        f"tlt={dec['tlt_us']:.0f}us reply={reply:#06x}"
    )

@cocotb.test()
async def test_tm1637(dut):
    tx_bytes = [0x40, 0xC0, 0x3F, 0x06, 0x5B, 0x8F]
    chip, prog = await setup_proto_ext(dut, "tm1637.chio", uio=0b11)
    await chip.push_tx_many(0, tx_bytes)
    target = Tm1637Target()

    def hook(c: ChronIODriver) -> None:
        dio_low = bool((c.uio_oe & 1) and not (c.uio_out & 1))
        clk_low = bool((c.uio_oe & 2) and not (c.uio_out & 2))
        dio = target.step(dio_low, clk_low)
        clk = 0 if clk_low else 1
        c.ext_uio = (clk << 1) | dio

    cap = await capture_fixed_ext(
        chip, prog, lambda c: ((c.ext_uio >> 1) & 1, c.ext_uio & 1),
        step=1, n_samples=12_000, per_cycle_hook=hook,
    )
    await pop_done(chip)
    frames = decode_tm1637(cap)
    exp = [([0x40], [0]), ([0xC0, 0x3F, 0x06, 0x5B], [0, 0, 0, 0]), ([0x8F], [0])]
    assert frames == exp, f"TM1637 mismatch: got={frames} exp={exp}"
    dut._log.info("[PASS] ext tm1637                 | [40] [C0,3F,06,5B] [8F] (all ACKs LOW)")

@cocotb.test()
async def test_ext_hd44780(dut):
    writes = [0x38, 0x0C, 0x01, ord("O"), ord("K")]
    exp_rs = [0, 0, 0, 1, 1]
    chip, prog = await setup_proto_ext_frozen(dut, "hd44780.chio")
    await chip.push_tx_many(0, writes)

    rs_on_e = []
    e_widths = []
    prev_e = 0
    e_rise = 0

    def hook(c: ChronIODriver) -> None:
        nonlocal prev_e, e_rise
        rs, e = bit(c.uo_out, 2), bit(c.uo_out, 3)
        if e == 1 and prev_e == 0:
            e_rise = c.cycle
        elif e == 0 and prev_e == 1:
            rs_on_e.append(rs)
            e_widths.append(c.cycle - e_rise)
        prev_e = e

    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack_bus(bit(c.uo_out, 3), c.uio_out & c.uio_oe),
        step=1, n_samples=1200, pre=pack_bus(0, 0) * 8, post=pack_bus(1, 0) * 8 + pack_bus(0, 0) * 8,
        per_cycle_hook=hook,
    )
    out = run_sigrok(cap, 9, "parallel:clk=0:d0=1:d1=2:d2=3:d3=4:d4=5:d5=6:d6=7:d7=8:clock_edge=falling", ["parallel=items"], allow_teardown_sigabrt=True, samplerate=CLK_HZ)
    got = [int(h, 16) for h in re.findall(r"parallel-\d+:\s*([0-9A-Fa-f]{2})\b", out)]
    assert got == writes, f"HD44780 mismatch: got={[hex(x) for x in got]} exp={[hex(x) for x in writes]}\n{out}"
    assert rs_on_e == exp_rs, f"HD44780 RS mismatch: got={rs_on_e} exp={exp_rs}"
    assert all(w >= 27 for w in e_widths), f"HD44780 E pulse < 450 ns: {e_widths} clks"
    dut._log.info(f"[PASS] ext hd44780                | cmds=[38,0C,01] text='OK' E_min={min(e_widths)*16.67:.0f} ns")

@cocotb.test()
async def test_pool_am230x(dut):
    # RH = 52.3% (0x020B), T = 24.5 C (0x00F5), checksum = (0x02+0x0B+0x00+0xF5)&0xFF = 0x02
    chip, prog = await setup_proto_pool(dut, "am230x.chio")
    await chip.push_tx_many(0, [0x020B, 0x00F5, 0x0200])
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=6600, pre=[1] * 40, post=[1] * 40,
    )
    out = run_sigrok(cap, 1, "am230x:sda=0:device=am230x", samplerate=1_000_000)
    assert "52.3" in out and "24.5" in out, f"AM230x value mismatch:\n{out}"
    assert "Checksum: OK" in out, f"AM230x checksum failed:\n{out}"
    dut._log.info("[PASS] pool am230x                | RH=52.3% T=24.5 C Checksum=OK")

@cocotb.test()
async def test_sent(dut):
    status = 0x3
    data = [0xA, 0x5, 0xC, 0x1, 0x8, 0xE]
    crc = sent_crc4(data)
    nibs = [status] + data + [crc]
    w0 = (nibs[0] << 12) | (nibs[1] << 8) | (nibs[2] << 4) | nibs[3]
    w1 = (nibs[4] << 12) | (nibs[5] << 8) | (nibs[6] << 4) | nibs[7]
    chip, prog = await setup_proto_ext(dut, "sent.chio")
    await chip.push_tx_many(0, [w0, w1])
    # (10+56+8*27+21)*180 = 54,540 clks -> step=10 -> 5,800 samples @ 6 MHz
    cap = await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 2), step=10, n_samples=5_800)
    await pop_done(chip)
    dec = decode_sent(bytes(cap), 6_000_000, tick_us=3.0)
    assert dec["status"] == status and dec["data"] == data and dec["crc"] == crc, f"SENT mismatch: {dec}"
    dut._log.info(f"[PASS] ext sent                   | status={status:#x} data={data} crc={crc:#x}")

@cocotb.test()
async def test_dcc(dut):
    addr, cmd = 0x03, 0x68
    chk = addr ^ cmd
    chip, prog = await setup_proto_ext(dut, "dcc.chio")
    await chip.push_tx_many(0, [addr, cmd, chk])
    # (16*58 + 27*100)*120 ≈ 435,000 clks -> step=30 -> 15,500 samples @ 2 MHz
    cap = await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 2), step=30, n_samples=15_500)
    await pop_done(chip)
    dec = decode_dcc(bytes(cap), 2_000_000)
    assert dec["addr"] == addr and dec["cmd"] == cmd and dec["chk"] == chk, f"DCC mismatch: {dec}"
    dut._log.info(f"[PASS] ext dcc                    | pre={dec['preamble']}b addr={addr:#04x} cmd={cmd:#04x} chk={chk:#04x}")

@cocotb.test()
async def test_xy2_100(dut):
    x_pos, y_pos = 0xA55A, 0x3C91
    chip, prog = await setup_proto_ext(dut, "xy2_100.chio")
    await chip.push_tx_many(0, [x_pos, y_pos])
    cap = await capture_fixed_ext(
        chip, prog,
        lambda c: (bit(c.uo_out, 3), bit(c.uo_out, 4), bit(c.uo_out, 2), bit(c.uo_out, 5)),
        step=1, n_samples=2_500,
    )
    await pop_done(chip)
    dec = decode_xy2_100(cap)
    assert dec["x"] == x_pos and dec["y"] == y_pos, f"XY2-100 mismatch: {dec}"
    dut._log.info(f"[PASS] ext xy2_100                | X={x_pos:#06x} Y={y_pos:#06x} (HW even parity + SYNC)")

@cocotb.test()
async def test_biss_c(dut):
    pos16 = 0xABCD
    enc = BissCEncoderBfm(pos16, n_err=1, n_warn=1)
    chip, prog = await setup_proto_ext(dut, "biss_c.chio", ui_hi=1 << 3)

    def hook(c: ChronIODriver) -> None:
        ma = bit(c.uo_out, 3)
        c.ext_ui = enc.step(ma) << 3

    await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 3), step=1, n_samples=3_500, per_cycle_hook=hook)
    rx_pos = await chip.pop_rx(0)
    rx_stat = await chip.pop_rx(0)
    await pop_done(chip)
    assert rx_pos == pos16, f"BiSS-C pos mismatch: got={rx_pos:#06x} exp={pos16:#06x}"
    assert (rx_stat >> 6) == 0b11, f"BiSS-C nErr/nWarn mismatch: {rx_stat:#04x}"
    from verification.protocols.decoders import biss_crc6_inv
    exp_crc = biss_crc6_inv((pos16 << 2) | 0b11)
    assert (rx_stat & 0x3F) == exp_crc, f"BiSS-C CRC6 mismatch: got={rx_stat & 0x3F:#x} exp={exp_crc:#x}"
    dut._log.info(f"[PASS] ext biss_c                 | pos={rx_pos:#06x} nErr/nWarn=11 invCRC6={exp_crc:#04x}")

@cocotb.test()
async def test_mil1553(dut):
    cmd_w, data_w = 0x2861, 0xA53C
    chip, prog = await setup_proto_ext(dut, "mil1553.chio")
    await chip.push_tx_many(0, [cmd_w, data_w])
    # 2 words * 40 half-bits * 30 clks = 2,400 clks
    cap = await capture_fixed_ext(
        chip, prog, lambda c: (bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=1, n_samples=2_800,
    )
    await pop_done(chip)
    words = decode_mil1553(cap, half_clks=30)
    assert len(words) == 2, f"MIL-STD-1553 expected 2 words, got {words}"
    assert words[0]["kind"] == "CMD" and words[0]["word"] == cmd_w, f"bad cmd word: {words[0]}"
    assert words[1]["kind"] == "DATA" and words[1]["word"] == data_w, f"bad data word: {words[1]}"
    dut._log.info(f"[PASS] ext mil1553                | CMD={cmd_w:#06x} DATA={data_w:#06x} (1 Mbps Manch II + sync)")

@cocotb.test()
async def test_arinc429(dut):
    label, sdi, data19, ssm = 0xCA, 1, 0x2A555, 3  # Label 0o312
    w0 = label | (sdi << 8) | ((data19 & 0x3F) << 10)
    w1 = ((data19 >> 6) & 0x1FFF) | (ssm << 13)
    chip, prog = await setup_proto_ext(dut, "arinc429.chio")
    await chip.push_tx_many(0, [w0, w1])
    # (32*2 + 8)*300 = 21,600 clks -> step=10 -> 2,350 samples (half_clks=30)
    cap = await capture_fixed_ext(
        chip, prog, lambda c: (bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=10, n_samples=2_350,
    )
    await pop_done(chip)
    dec = decode_arinc429(cap, half_clks=30)
    assert dec["label"] == label and dec["sdi"] == sdi and dec["data"] == data19 and dec["ssm"] == ssm, (
        f"ARINC 429 mismatch: {dec}"
    )
    dut._log.info(f"[PASS] ext arinc429               | label=0o{label:03o} SDI={sdi} data={data19:#07x} SSM={ssm}")

@cocotb.test()
async def test_ext_maple_bus(dut):
    # Size=0x01 (1 payload 32-bit word), SrcAP=0x00, DstAP=0x20, Cmd=0x01, Data=0xDEADBEEF -> XOR cksum = 0x02
    words = [0x0100, 0x2001, 0xDEAD, 0xBEEF]
    frame_bytes = [b for w in words for b in ((w >> 8) & 0xFF, w & 0xFF)]
    cksum = 0
    for b in frame_bytes:
        cksum ^= b
    chip, prog = await setup_proto_ext_frozen(dut, "maple_bus.chio")
    await chip.push_tx_many(0, words)
    # Start(11) + 9 bytes * 24 + End(4) = 231 phases * 48 clks = 11,088 clks (+ setup)
    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack(bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=1, n_samples=13_000, pre=[pack(1, 1)] * 32, post=[pack(1, 1)] * 64,
    )
    out = run_sigrok(cap, 2, "maple_bus:sdcka=0:sdckb=1", samplerate=CLK_HZ)
    for needle in (
        "Start pattern",
        "Size: 01",
        "SrcAP: 00",
        "DstAP: 20",
        "Cmd: 01",
        "Data: DE",
        "Data: AD",
        "Data: BE",
        "Data: EF",
        f"Cksum: {cksum:02X}",
        "End pattern",
    ):
        assert needle in out, f"Maple Bus sigrok missing {needle!r}:\n{out}"
    assert "error" not in out.lower(), f"Maple Bus sigrok error:\n{out}"
    dut._log.info(
        f"[PASS] ext maple_bus              | Src=00 Dst=20 Cmd=01 Data=DEADBEEF Cksum={cksum:02X}"
    )

@cocotb.test()
async def test_ext_gpib(dut):
    # w0=[UNL=0x3F, UNT=0x5F], w1=[Talk5=0x45, Listen3=0x23], w2=['O','K'], w3=['!' (EOI), UNL=0x3F]
    words = [0x3F5F, 0x4523, 0x4F4B, 0x213F]
    chip, prog = await setup_proto_ext_frozen(dut, "gpib.chio")
    await chip.push_tx_many(0, words)
    idle = (0x07FF).to_bytes(2, "little")

    def extract(c: ChronIODriver) -> bytes:
        dio = (c.uio_out & c.uio_oe) & 0xFF
        v = dio | (bit(c.uo_out, 2) << 8) | (bit(c.uo_out, 3) << 9) | (bit(c.uo_out, 4) << 10)
        return v.to_bytes(2, "little")

    # 8 bytes * 3 phases + EOI release + final idle ≈ 26 phases * 36 clks ≈ 936 clks
    cap, _ = await capture_fixed(
        chip, prog, extract,
        step=1, n_samples=1_600, pre=idle * 32, post=idle * 64,
    )
    out = run_sigrok(
        cap, 11,
        "ieee488:dio1=0:dio2=1:dio3=2:dio4=3:dio5=4:dio6=5:dio7=6:dio8=7:dav=8:atn=9:eoi=10",
        samplerate=CLK_HZ,
    )
    for needle in ("Unlisten", "Untalk", "Talk 5", "Listen 3", "O", "K", "!", "EOI", "OK!"):
        assert needle in out, f"IEEE-488 GPIB sigrok missing {needle!r}:\n{out}"
    assert "Unknown GPIB command" not in out and "warn" not in out.lower(), f"GPIB warning:\n{out}"
    dut._log.info("[PASS] ext gpib                   | UNL UNT Talk5 Listen3 'OK!' EOI UNL")
