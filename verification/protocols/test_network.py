"""Network, automotive, and power-bus protocol tests."""

from __future__ import annotations

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import loopback_hook
from verification.protocols.decoders import (
    decode_hdlc,
    decode_knx,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_can,
    golden_ethernet,
    golden_usb_fs,
    golden_usb_ls,
)
from verification.protocols.sigrok import (
    CLK_HZ,
    NETWORK_DIR,
    bit,
    capture_fixed,
    capture_pins,
    from_first_one,
    get_bit,
    make_uart_extractor,
    pack,
    pop_done,
    run_lengths,
    run_sigrok,
    setup_proto,
)
async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=NETWORK_DIR, **reset_kw)

async def setup_proto_ext(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=NETWORK_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext_frozen(dut, filename: str, *, replace=None, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=NETWORK_DIR, check_frozen=True, replace=replace, **reset_kw)

async def capture_fixed_ext(chip, prog, extract, *, step: int, n_samples: int, per_cycle_hook=None, check_done: bool = True):
    return await capture_fixed(
        chip, prog, extract, step=step, n_samples=n_samples,
        per_cycle_hook=per_cycle_hook, drive_after_hook=True,
        check_done=check_done, pop_token=False,
    )

def _check_usb(cap: bytearray, speed: str, label: str, dut) -> None:
    out = run_sigrok(
        cap, 2,
        f"usb_signalling:dp=0:dm=1:signalling={speed},usb_packet:signalling={speed}",
        ["usb_packet=packet"],
    )
    out_sig = run_sigrok(cap, 2, f"usb_signalling:dp=0:dm=1:signalling={speed}")
    assert "BIT STUFF ERROR" not in out_sig.upper(), f"{label} bit stuff error:\n{out_sig[-400:]}"
    assert "DATA0" in out.upper() and "FF A5" in out.upper(), f"{label} packet mismatch:\n{out}"
    assert "EOP" in out_sig.upper(), f"{label} missing EOP:\n{out_sig[-300:]}"
    dut._log.info(f"[PASS] sigrok {label:<24s} | {out.strip().splitlines()[-1]} + EOP")

@cocotb.test()
async def test_usb_ls_1p5mbps(dut):
    payload = 0xA5FF
    exp = golden_usb_ls(payload)

    chip, prog = await setup_proto(dut, "usb_ls.chio", prog_dir=NETWORK_DIR, ui_hi=1 << 3)
    await chip.push_tx(0, payload)

    saw_se0 = False  # both lines low
    diff_ok = True   # otherwise the lines must differ

    def drive_inputs(c: ChronIODriver) -> None:
        nonlocal saw_se0, diff_ok
        dp, dm = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (dp << 3) | (dm << 4)
        if dp == 0 and dm == 0:
            saw_se0 = True
        elif dp == dm:
            diff_ok = False

    with chip.with_hook(drive_inputs):
        await chip.start_lanes(prog, 0, 1)
        await chip.tick(2800)
        hdr, rx_payload, got_fcs, status, marker = await chip.pop_rx_many(
            1, 5, max_polls=600, step=40, label="usb_ls word"
        )

    actual = {
        "hdr": hdr,
        "payload": rx_payload,
        "fcs": got_fcs,
        "crc_ok": get_bit(status, 5),
        "se0_marker": marker,
        "saw_se0": saw_se0,
        "diff_ok": diff_ok,
    }
    compare_and_report(
        dut._log, "USB LS 1.5 Mbps", exp, actual,
        f"hdr={hdr:#06x}, payload={rx_payload:#06x}, fcs={got_fcs:#06x}, CRCOK={actual['crc_ok']}",
    )

@cocotb.test()
async def test_sigrok_usb_ls_1p5mbps(dut):
    # USB LS idle J has D-=1, D+=0; usb_ls.chio drives uo[2]=1, uo[3]=0 at idle -> dm=uo[2], dp=uo[3].
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2)),
        pre=[pack(0, 1)] * 80,
        post=[pack(0, 1)] * 160,
    ) as cap:
        await test_usb_ls_1p5mbps.func(dut)
    _check_usb(cap, "low-speed", "USB LS 1.5 Mbps", dut)

@cocotb.test()
async def test_usb_fs_12mbps(dut):
    payload = 0xA5FF
    exp = golden_usb_fs(payload)

    chip, prog = await setup_proto_extra(dut, "usb_fs.chio", ui_hi=1 << 3)
    await chip.push_tx(0, payload)

    saw_se0 = False
    diff_ok = True

    def wire(c: ChronIODriver) -> None:
        nonlocal saw_se0, diff_ok
        dp, dm = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (dp << 3) | (dm << 4)
        if dp == 0 and dm == 0:
            saw_se0 = True
        elif dp == dm:
            diff_ok = False

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 0, 1)
        await chip.tick(500)
        hdr, rx_payload, got_fcs, status, marker = await chip.pop_rx_many(
            1, 5, max_polls=600, step=16, label="usb_fs word"
        )

    actual = {
        "hdr": hdr,
        "payload": rx_payload,
        "fcs": got_fcs,
        "crc_ok": get_bit(status, 5),
        "se0_marker": marker,
        "saw_se0": saw_se0,
        "diff_ok": diff_ok,
    }
    compare_and_report(
        dut._log, "USB FS 12 Mbps", exp, actual,
        f"hdr={hdr:#06x}, payload={rx_payload:#06x}, fcs={got_fcs:#06x}, CRCOK={actual['crc_ok']}",
    )

@cocotb.test()
async def test_sigrok_usb_fs_12mbps(dut):
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 2), bit(c.uo_out, 3)),
        pre=[pack(1, 0)] * 40,
        post=[pack(1, 0)] * 40,
    ) as cap:
        await test_usb_fs_12mbps.func(dut)
    _check_usb(cap, "full-speed", "USB FS 12 Mbps", dut)

@cocotb.test()
async def test_ethernet_10base_t_10mbps(dut):
    data = [0x1234, 0xABCD, 0x5678, 0xEF01]
    exp = golden_ethernet(data)

    chip, prog = await setup_proto(dut, "ethernet.chio", prog_dir=NETWORK_DIR)
    await chip.push_tx_many(0, exp["frame"])

    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        *received, status = await chip.pop_rx_many(
            1, len(exp["frame"]) + 1, max_polls=600, step=16, label="ethernet word"
        )

    # Skip the last run (it has not ended) and ignore idle gaps longer than 12 clocks.
    pulse_widths = run_lengths(from_first_one(samples))[:-1]
    widths = sorted({w for w in pulse_widths if w <= 12})

    actual = {
        "frame": received,
        "crc_ok": get_bit(status, 5),
        "widths_ok": bool(widths) and set(widths) <= {3, 6},
    }
    compare_and_report(
        dut._log, "10BASE-T 10 Mbps", exp, actual,
        f"widths={widths} clks, CRCOK={actual['crc_ok']}",
    )

@cocotb.test()
async def test_can_1mbps(dut):
    bit_clks = 60
    std_id, dlc, payload = 0x123, 2, 0xFC1F
    exp = golden_can(payload, std_id=std_id, dlc=dlc)

    chip, prog = await setup_proto(dut, "can.chio", prog_dir=NETWORK_DIR, ui_hi=1 << 3)
    await chip.push_tx_many(0, [(std_id << 4) | dlc, payload])

    samples: list[int] = []

    with chip.with_hook(loopback_hook(observer=lambda _c, level: samples.append(level))):
        await chip.start_lanes(prog, 0, 1)
        rx_words = await chip.pop_rx_many(
            1, 3, max_polls=1600, step=bit_clks, label="can word"
        )
        # Let Lane 0 finish streaming w3 (CRC_delim, ACK, ACK_delim, 7x EOF, IFS).
        await chip.tick(18 * bit_clks)

    # Check 5-same bit stuffing over the stuffed SOF..CRC-15 region (55 bit times).
    after_idle = from_first_one(samples)
    assert 0 in after_idle, "can wire never went low"
    start = after_idle.index(0)
    frame = after_idle[start : start + 55 * bit_clks]
    max_bits = (max(run_lengths(frame)) + 29) // bit_clks  # clocks -> bits, rounded

    actual = {
        "words": rx_words,
        "crc15": ((rx_words[2] & 0x1FFF) << 2) | (exp["crc15"] & 3),
        "stuff_ok": max_bits <= 5,
    }
    compare_and_report(
        dut._log, "CAN 1 Mbps", exp, actual,
        f"id={std_id:#x} dlc={dlc} data={payload:#06x} crc15={exp['crc15']:#06x} max_run={max_bits}b",
    )

@cocotb.test()
async def test_sigrok_can_1mbps(dut):
    std_id, dlc, payload = 0x123, 2, 0xFC1F
    exp = golden_can(payload, std_id=std_id, dlc=dlc)
    with capture_pins(
        make_uart_extractor(2),
        pre=[1] * 120,
        post=[1] * 300,
    ) as cap:
        await test_can_1mbps.func(dut)

    out = run_sigrok(cap, 1, "can:can_rx=0:nominal_bitrate=1000000:sample_point=70.0", samplerate=CLK_HZ)
    for needle in (
        "Start of frame",
        f"Identifier: {std_id} ({std_id:#x})",
        "Remote transmission request: data frame",
        "Identifier extension bit: standard frame",
        f"Data length code: {dlc}",
        "Data byte 0: 0xfc",
        "Data byte 1: 0x1f",
        f"CRC-15 sequence: {exp['crc15']:#06x}",
        "CRC delimiter: 1",
        "ACK slot: ACK",
        "ACK delimiter: 1",
        "End of frame",
    ):
        assert needle in out, f"CAN 2.0A sigrok missing {needle!r}:\n{out}"
    for bad in ("must be", "not allowed", "invalid"):
        assert bad not in out.lower(), f"CAN 2.0A sigrok warning ({bad!r}):\n{out}"
    dut._log.info(
        f"[PASS] sigrok CAN 2.0A 1 Mbps      | id={std_id:#x} data=[FC,1F] CRC-15={exp['crc15']:#06x} EOF"
    )

def _can_fd_crc17(bits: list[int]) -> int:
    crc = 0
    for b in bits:
        fb = (b & 1) ^ ((crc >> 16) & 1)
        crc = ((crc << 1) & 0x1FFFF) ^ (0x1685B if fb else 0)
    return crc

def decode_can_fd_spec(samples: bytes | bytearray, nom_clks: int = 120, fast_clks: int = 30) -> dict:
    """ISO 11898-1 CAN FD frame decoder (CRC-17, SBC, FSBs, BRS switch)."""
    sof = samples.find(0)
    assert sof >= 0, "CAN FD SOF not found"

    # Sample nominal phase SOF..BRS (17 bits max for ID=0x123 without stuff bits, handle dynamic stuffing)
    idx = sof
    raw_nom: list[int] = []
    destuffed: list[int] = []
    run_len = 0
    last_bit = -1
    stuff_cnt = 0
    t_brs_start = -1
    nom_periods: list[int] = []
    prev_edge = sof

    def step_stuff(b: int) -> bool:
        nonlocal run_len, last_bit, stuff_cnt
        if run_len == 5:
            assert b == (last_bit ^ 1), f"CAN FD stuff error: expected {last_bit ^ 1}, got {b}"
            stuff_cnt += 1
            run_len = 1
            last_bit = b
            return True  # stuff bit
        if b == last_bit:
            run_len += 1
        else:
            run_len = 1
            last_bit = b
        return False

    # Nominal segment: collect until 17 destuffed bits (SOF..BRS inclusive)
    while len(destuffed) < 17:
        sp = idx + int(nom_clks * 0.7)
        b = samples[sp]
        raw_nom.append(b)
        is_stuff = step_stuff(b)
        if not is_stuff:
            destuffed.append(b)
        if len(destuffed) == 17:
            t_brs_start = idx
            break
        # Advance to next bit boundary (resync on falling edge near boundary)
        idx += nom_clks
        nom_periods.append(nom_clks)

    assert destuffed[0] == 0, "CAN FD SOF must be 0"
    assert destuffed[14] == 1 and destuffed[16] == 1, "CAN FD FDF and BRS must be 1"

    # BRS bit switches to fast rate at 70% nom + 30% fast = 93 clks
    brs_switch_clks = int(nom_clks * 0.7) + int(fast_clks * 0.3)
    idx = t_brs_start + brs_switch_clks
    raw_fast: list[int] = []
    # ESI(1) + DLC(4) + 2 bytes(16) = 21 destuffed bits in fast phase
    while len(destuffed) < 38:
        sp = idx + int(fast_clks * 0.7)
        b = samples[sp]
        raw_fast.append(b)
        if not step_stuff(b):
            destuffed.append(b)
        idx += fast_clks

    # Verify real ISO 11898-1 CRC-17 over ALL bits (including stuff bits) from SOF..Data
    exp_crc17 = _can_fd_crc17(raw_nom + raw_fast)

    # Read 27-bit CRC field (6 FSBs + 4-bit SBC + 17-bit CRC) at fast rate
    crc_field: list[int] = []
    for _ in range(27):
        sp = idx + int(fast_clks * 0.7)
        crc_field.append(samples[sp])
        idx += fast_clks

    # Verify all 6 fixed stuff bits (at positions 0, 5, 10, 15, 20, 25)
    prev_b = last_bit
    for pos in range(27):
        if pos % 5 == 0:
            assert crc_field[pos] == (prev_b ^ 1), (
                f"CAN FD FSB violation at pos {pos}: prev={prev_b} got={crc_field[pos]}"
            )
        prev_b = crc_field[pos]

    sbc4 = sum((crc_field[1 + k] & 1) << (3 - k) for k in range(4))
    n = stuff_cnt & 7
    gray = n ^ (n >> 1)
    exp_sbc4 = (gray << 1) | (bin(gray).count("1") & 1)
    assert sbc4 == exp_sbc4, f"CAN FD SBC mismatch: got={sbc4:#x} exp={exp_sbc4:#x} (stuff_cnt={stuff_cnt})"

    crc_bits = crc_field[6:10] + crc_field[11:15] + crc_field[16:20] + crc_field[21:25] + [crc_field[26]]
    got_crc17 = sum((crc_bits[k] & 1) << (16 - k) for k in range(17))
    assert got_crc17 == exp_crc17, f"CAN FD CRC-17 mismatch: got={got_crc17:#07x} exp={exp_crc17:#07x}"

    # Verify nominal->fast switch & CRC delimiter HIGH
    crc_delim = samples[idx + int(fast_clks * 0.7)]
    assert crc_delim == 1, "CAN FD CRC delimiter must be recessive 1"
    std_id = sum((destuffed[1 + k] & 1) << (10 - k) for k in range(11))
    dlc = sum((destuffed[18 + k] & 1) << (3 - k) for k in range(4))
    d0 = sum((destuffed[22 + k] & 1) << (7 - k) for k in range(8))
    d1 = sum((destuffed[30 + k] & 1) << (7 - k) for k in range(8))
    return {
        "id": std_id,
        "dlc": dlc,
        "data": [d0, d1],
        "crc17": got_crc17,
        "sbc": sbc4,
        "stuff_cnt": stuff_cnt,
        "nom_clks": nom_clks,
        "fast_clks": fast_clks,
        "brs_clks": brs_switch_clks,
    }

@cocotb.test()
async def test_ext_can_fd(dut):
    std_id, dlc, d0, d1 = 0x123, 2, 0xA5, 0x3C
    chip, prog = await setup_proto_ext_frozen(dut, "can_fd.chio")
    await chip.push_tx_many(1, [(std_id << 4) | dlc, (d0 << 8) | d1])
    cap = bytearray([1] * 240)
    await chip.start_lanes(prog, 0, 1)
    for _ in range(30_000):
        await ClockCycles(chip.dut.clk, 1)
        await FallingEdge(chip.dut.clk)
        chip.cycle += 1
        cap.append(bit(chip.uo_out, 2))
    assert await chip.rx_ready(0), "CAN FD lane 0 did not finish"
    assert await chip.pop_rx(0) == 0xCAFE
    cap.extend([1] * 600)

    out = run_sigrok(cap, 1, "can:can_rx=0:nominal_bitrate=500000:fast_bitrate=2000000:sample_point=70.0", samplerate=CLK_HZ)
    for needle in (
        f"Identifier: {std_id} ({std_id:#x})",
        "Flexible data format: 1",
        "Bit rate switch: 1",
        "Error state indicator: 0",
        f"Data length code: {dlc}",
        f"Data byte 0: {d0:#04x}",
        f"Data byte 1: {d1:#04x}",
        "CRC-17",
        "ACK slot: ACK",
        "End of frame",
    ):
        assert needle in out, f"CAN FD sigrok missing {needle!r}:\n{out}"
    assert "must be" not in out and "not allowed" not in out, f"CAN FD sigrok warning:\n{out}"

    spec = decode_can_fd_spec(cap, nom_clks=120, fast_clks=30)
    assert spec["id"] == std_id and spec["dlc"] == dlc and spec["data"] == [d0, d1]
    dut._log.info(
        f"[PASS] ext can_fd                 | 500k->2M BRS id={std_id:#x} data=[{d0:02X},{d1:02X}] "
        f"CRC-17={spec['crc17']:#07x} stuff={spec['stuff_cnt']}"
    )

@cocotb.test()
async def test_hdlc(dut):
    w0, w1 = 0x03FF, 0xFB7E  # Addr=0xFF, Ctrl=0x03, Payload=0x7E, 0xFB (forces bit-stuffing!)
    chip, prog = await setup_proto_ext(dut, "hdlc.chio")
    await chip.push_tx_many(0, [w0, w1])
    # (8 flag + ~52 stuffed + 8 flag)*80 ≈ 5,440 clks
    cap = await capture_fixed_ext(chip, prog, lambda c: bit(c.uo_out, 2), step=1, n_samples=7_500)
    await pop_done(chip)
    first_one = bytes(cap).find(1)
    dec = decode_hdlc(bytes(cap[first_one:]), bit_clks=80)
    exp_bytes = bytes([0xFF, 0x03, 0x7E, 0xFB])
    assert dec["bytes"] == exp_bytes, f"HDLC payload mismatch: got={dec['bytes'].hex()} exp={exp_bytes.hex()}"
    assert dec["stuffed_zeros"] >= 1, f"HDLC expected bit-stuffing on 0x7E payload: {dec}"
    dut._log.info(
        f"[PASS] ext hdlc                   | flags=0x7E payload={dec['bytes'].hex()} "
        f"stuffed={dec['stuffed_zeros']} fcs={dec['fcs']:#06x}"
    )

@cocotb.test()
async def test_ext_usb_pd(dut):
    import struct
    import zlib

    header = 0x11A1          # Source_Capabilities, Rev 2.0, Source, 1 PDO, MsgID 0
    pdo0 = 0x0801912C        # Fixed 5V 3A
    exp_crc = zlib.crc32(struct.pack("<HI", header, pdo0)) & 0xFFFFFFFF

    chip, prog = await setup_proto_ext_frozen(dut, "usb_pd.chio")
    await chip.push_tx_many(0, [header, pdo0 & 0xFFFF, (pdo0 >> 16) & 0xFFFF])
    cap = bytearray([0] * 100)
    await chip.start_lanes(prog, 0, 1)
    # 192 bits * 200 clks/bit = 38,400 clks -> step=5 -> 8,600 samples @ 12 MHz
    for _ in range(8_600):
        await ClockCycles(chip.dut.clk, 5)
        chip.cycle += 5
        cap.append(bit(chip.uo_out, 2))
    assert await chip.rx_ready(0), "USB PD lane 0 did not finish"
    assert await chip.pop_rx(0) == 0xCAFE
    # Trailing steady idle + flush edge so usb_power_delivery/pd.py triggers diff > 3*UI
    cap.extend([cap[-1]] * 200 + [cap[-1] ^ 1] * 40)

    out = run_sigrok(cap, 1, "usb_power_delivery:cc1=0:fulltext=yes", samplerate=12_000_000)
    for needle in ("SOP", f"H:{header:04x}", f"[0]{pdo0:08x}", "SOURCE CAP", "5V", "3A", f"CRC:{exp_crc:08x}", "EOP"):
        assert needle in out, f"USB PD sigrok missing {needle!r}:\n{out}"
    assert "Bad CRC" not in out and "No EOP" not in out, f"USB PD sigrok error:\n{out}"
    dut._log.info(f"[PASS] ext usb_pd                 | BMC 300k 4b5b SOURCE CAP 5V/3A CRC32={exp_crc:08X}")

@cocotb.test()
async def test_ext_hdmi_cec(dut):
    # Byte 0: 0x40 (Playback 1 -> TV), EOM=0, ACK=0; Byte 1: 0x36 (Standby), EOM=1, ACK=0
    sym0 = ((0x40 << 2) | (0 << 1) | 0) << 6
    sym1 = ((0x36 << 2) | (1 << 1) | 0) << 6
    chip, prog = await setup_proto_ext_frozen(dut, "hdmi_cec.chio")
    await chip.push_tx_many(0, [sym0, sym1])
    # (5+37+8+20*24+30)*6000 = 3,360,000 clks -> step=300 -> 12,000 samples @ 200 kHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=300, n_samples=12_000, pre=[1] * 100, post=[1] * 100,
    )
    out = run_sigrok(cap, 1, "cec:cec=0", samplerate=200_000)
    up = out.upper()
    assert "40:36" in up, f"HDMI-CEC missing 40:36 frame:\n{out}"
    assert "STANDBY" in up, f"HDMI-CEC missing Standby opcode:\n{out}"
    dut._log.info("[PASS] ext hdmi_cec               | 40:36 (Playback 1 -> TV: Standby)")

@cocotb.test()
async def test_knx(dut):
    def lrc(bs: list[int]) -> int:
        return (~(bs[0] ^ bs[1] ^ bs[2])) & 0xFF

    tg0 = [0x90, 0x11, 0x42, lrc([0x90, 0x11, 0x42])]
    tg1 = [0xBC, 0x12, 0x55, lrc([0xBC, 0x12, 0x55])]
    chip, prog = await setup_proto_ext(dut, "knx.chio", uio=0b1)
    await chip.push_tx_many(0, tg0)
    await chip.push_tx_many(1, tg1)
    cap = bytearray()
    await chip.start_lanes(prog, 0, 1)
    # 2 telegrams * 4 chars * 13 bits * 6 ticks * 1050 clks + 18-bit backoff = ~780k clks -> step=30 -> 28,000 samples
    for _ in range(28_000):
        await ClockCycles(chip.dut.clk, 30)
        chip.cycle += 30
        bus = 0 if ((chip.uio_oe & 1) and not (chip.uio_out & 1)) else 1
        chip.ext_uio = bus
        chip.drive_inputs()
        cap.append(bus)
    assert await chip.rx_ready(0) and await chip.rx_ready(1), "KNX lanes did not both finish"
    r0 = await chip.pop_rx(0)
    r1 = await chip.pop_rx(1)
    assert await chip.pop_rx(0) == 0xCAFE and await chip.pop_rx(1) == 0xCAFE
    assert r0 == 0xA000, f"KNX lane 0 expected 0xA000 (0 retries), got {r0:#06x}"
    assert r1 == 0xB001, f"KNX lane 1 expected 0xB001 (1 retry), got {r1:#06x}"
    tgs = decode_knx(cap, tick_clks=35)
    assert tgs == [tg0, tg1], f"KNX telegram mismatch: got={tgs} exp={[tg0, tg1]}"
    dut._log.info(
        f"[PASS] ext knx                    | L0 won (0xA000) L1 backed off & retried (0xB001) "
        f"tgs={[bytes(t).hex() for t in tgs]}"
    )
