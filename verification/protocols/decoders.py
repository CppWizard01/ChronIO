"""Reference waveform decoders and BFMs for extended protocols."""

from __future__ import annotations

from verification.common.crc import gf2_crc_reflected

CLK_HZ = 60_000_000

def _rle(samples: bytes | bytearray) -> list[tuple[int, int]]:
    if not samples:
        return []
    out: list[tuple[int, int]] = []
    cur = samples[0]
    cnt = 1
    for v in samples[1:]:
        if v == cur:
            cnt += 1
        else:
            out.append((cur, cnt))
            cur = v
            cnt = 1
    out.append((cur, cnt))
    return out

class Tm1637Target:
    """Open-drain TM1637 ACK target pulling DIO low on the 9th clock."""

    def __init__(self) -> None:
        self.prev_clk = 1
        self.prev_dio = 1
        self.bit_idx = 0
        self.in_tx = False
        self.saw_idle = False
        self.ack_drive_low = False

    def step(self, dio_master_low: bool, clk_master_low: bool) -> int:
        clk = 0 if clk_master_low else 1
        dio_m = 0 if dio_master_low else 1
        if not self.saw_idle:
            if clk == 1 and dio_m == 1:
                self.saw_idle = True
            self.prev_clk = clk
            self.prev_dio = dio_m
            return dio_m
        # Detect START (DIO falls while CLK=1) and STOP (DIO rises while CLK=1)
        if self.prev_clk == 1 and clk == 1:
            if self.prev_dio == 1 and dio_m == 0:
                self.in_tx = True
                self.bit_idx = -1  # ignore START's own CLK 1->0 edge before bit 0
                self.ack_drive_low = False
            elif self.prev_dio == 0 and dio_m == 1:
                self.in_tx = False
                self.bit_idx = 0
                self.ack_drive_low = False
        elif self.in_tx and self.prev_clk == 1 and clk == 0:
            self.bit_idx += 1
            if self.bit_idx == 8:
                self.ack_drive_low = True
            elif self.bit_idx == 9:
                self.ack_drive_low = False
                self.bit_idx = 0
        self.prev_clk = clk
        self.prev_dio = dio_m
        return 0 if (dio_master_low or self.ack_drive_low) else 1

def decode_tm1637(samples: list[tuple[int, int]]) -> list[tuple[list[int], list[int]]]:
    frames: list[tuple[list[int], list[int]]] = []
    cur_bytes: list[int] = []
    cur_acks: list[int] = []
    bits: list[int] = []
    in_tx = False
    saw_idle = False
    prev_clk, prev_dio = 1, 1
    for clk, dio in samples:
        if not saw_idle:
            if clk == 1 and dio == 1:
                saw_idle = True
            prev_clk, prev_dio = clk, dio
            continue
        if prev_clk == 1 and clk == 1:
            if prev_dio == 1 and dio == 0:
                in_tx = True
                cur_bytes, cur_acks, bits = [], [], []
            elif prev_dio == 0 and dio == 1 and in_tx:
                assert bits in ([], [0]), f"TM1637 partial byte at STOP: {bits}"
                frames.append((cur_bytes, cur_acks))
                in_tx = False
        elif in_tx and prev_clk == 0 and clk == 1:
            bits.append(dio)
            if len(bits) == 9:
                val = sum((bits[i] & 1) << i for i in range(8))  # LSB-first
                cur_bytes.append(val)
                cur_acks.append(bits[8])
                bits = []
        prev_clk, prev_dio = clk, dio
    return frames

def decode_sirc(samples: bytes | bytearray, samplerate: int) -> dict:
    """Sony SIRC 12-bit active-low IR decoder."""
    runs = _rle(samples)
    idx = next((i for i, (v, n) in enumerate(runs) if v == 0 and 2000 <= n * 1e6 / samplerate <= 2800), -1)
    assert idx >= 0, f"SIRC start pulse not found in runs={[(v, round(n*1e6/samplerate)) for v, n in runs[:10]]}"
    bits: list[int] = []
    i = idx + 1
    while len(bits) < 12 and i + 1 < len(runs):
        sv, sn = runs[i]
        mv, mn = runs[i + 1]
        assert sv == 1 and mv == 0, f"SIRC expected space+mark at {i}: {(sv, sn)}, {(mv, mn)}"
        sp_us = sn * 1e6 / samplerate
        mk_us = mn * 1e6 / samplerate
        assert 450 <= sp_us <= 750, f"SIRC space out of range: {sp_us:.0f} us"
        if 1000 <= mk_us <= 1400:
            bits.append(1)
        elif 450 <= mk_us <= 750:
            bits.append(0)
        else:
            raise AssertionError(f"SIRC mark width out of range: {mk_us:.0f} us")
        i += 2
    assert len(bits) == 12, f"SIRC expected 12 bits, got {len(bits)}"
    val = sum((bits[k] & 1) << k for k in range(12))
    return {"cmd": val & 0x7F, "addr": (val >> 7) & 0x1F, "raw": val}

def sent_crc4(nibbles: list[int]) -> int:
    """SAE J2716 4-bit CRC (poly 0x1D, seed 0x5)."""
    crc = 5
    for n in nibbles:
        crc ^= n & 0xF
        for _ in range(4):
            crc = ((crc << 1) ^ 0x1D) & 0xF if (crc & 0x8) else (crc << 1) & 0xF
    return crc

def decode_sent(samples: bytes | bytearray, samplerate: int, tick_us: float = 3.0) -> dict:
    """SAE J2716 SENT decoder (56-tick sync + 8 nibbles)."""
    falls = [i for i in range(1, len(samples)) if samples[i - 1] == 1 and samples[i] == 0]
    assert len(falls) >= 10, f"SENT too few falling edges: {len(falls)}"
    periods = [(falls[i + 1] - falls[i]) * 1e6 / samplerate / tick_us for i in range(len(falls) - 1)]
    sync_t = periods[0]
    assert 55.0 <= sync_t <= 57.0, f"SENT sync period out of spec: {sync_t:.2f} ticks"
    scale = sync_t / 56.0
    nibbles = []
    for p in periods[1:9]:
        ticks = round(p / scale)
        nib = ticks - 12
        assert 0 <= nib <= 15, f"SENT invalid nibble period {p:.2f} ticks -> {nib}"
        nibbles.append(nib)
    assert len(nibbles) == 8
    status, data, crc = nibbles[0], nibbles[1:7], nibbles[7]
    exp_crc = sent_crc4(data)
    assert crc == exp_crc, f"SENT CRC mismatch: got={crc:#x} exp={exp_crc:#x} data={data}"
    return {"status": status, "data": data, "crc": crc, "sync_ticks": sync_t}

def decode_dcc(samples: bytes | bytearray, samplerate: int) -> dict:
    """NMRA DCC packet decoder."""
    runs = _rle(samples)
    if runs and runs[0][0] == 0:
        runs = runs[1:]
    bits: list[int] = []
    i = 0
    while i + 1 < len(runs):
        hi_v, hi_n = runs[i]
        lo_v, lo_n = runs[i + 1]
        if hi_v != 1 or lo_v != 0:
            i += 1
            continue
        hi_us = hi_n * 1e6 / samplerate
        lo_us = lo_n * 1e6 / samplerate
        if 52 <= hi_us <= 64 and 52 <= lo_us <= 64:
            bits.append(1)
        elif 90 <= hi_us <= 150 and 90 <= lo_us <= 150:
            bits.append(0)
        else:
            break
        i += 2
    # Locate >= 10-bit '1' preamble followed by '0' start bit
    ones = 0
    pos = 0
    while pos < len(bits):
        if bits[pos] == 1:
            ones += 1
            pos += 1
        elif ones >= 10:
            break
        else:
            ones = 0
            pos += 1
    assert ones >= 10, f"DCC preamble too short: {ones} in {bits[:20]}"
    data_bytes = []
    while pos < len(bits):
        sep = bits[pos]
        pos += 1
        if sep == 1:
            break
        b = 0
        for _ in range(8):
            b = (b << 1) | bits[pos]
            pos += 1
        data_bytes.append(b)
    assert len(data_bytes) == 3, f"DCC expected 3 bytes, got {[hex(x) for x in data_bytes]}"
    assert (data_bytes[0] ^ data_bytes[1]) == data_bytes[2], f"DCC XOR err: {data_bytes}"
    return {"preamble": ones, "addr": data_bytes[0], "cmd": data_bytes[1], "chk": data_bytes[2]}

class N64ControllerBfm:
    """Open-drain N64 Joybus controller replying after poll byte 0x01."""

    def __init__(self, reply_u32: int, clk_hz: int = CLK_HZ) -> None:
        self.reply_u32 = reply_u32
        self.us = clk_hz // 1_000_000
        self.tx_queue: list[tuple[int, int]] = []  # (level, cycles_remaining)
        self.prev_bus = 1
        self.last_fall = 0
        self.rx_bits: list[int] = []
        self.saw_stop = False
        self.replied = False
        self.wait_gap = 0
        self.cur_drv = 1

    def step(self, cycle: int, master_low: bool) -> int:
        if self.tx_queue:
            lvl, rem = self.tx_queue[0]
            if rem <= 1:
                self.tx_queue.pop(0)
            else:
                self.tx_queue[0] = (lvl, rem - 1)
            self.cur_drv = lvl
            return 0 if (master_low or lvl == 0) else 1

        if self.saw_stop and not self.replied:
            self.wait_gap -= 1
            if self.wait_gap <= 0:
                self.replied = True
                # Queue 32-bit reply MSB-first ('0'=3L+1H, '1'=1L+3H) + stop (2L+1H)
                for i in range(31, -1, -1):
                    b = (self.reply_u32 >> i) & 1
                    lo_us, hi_us = (1, 3) if b else (3, 1)
                    self.tx_queue.append((0, lo_us * self.us))
                    self.tx_queue.append((1, hi_us * self.us))
                self.tx_queue.append((0, 2 * self.us))
                self.tx_queue.append((1, 1 * self.us))
            return 0 if master_low else 1

        bus = 0 if master_low else 1
        if self.prev_bus == 1 and bus == 0:
            self.last_fall = cycle
        elif self.prev_bus == 0 and bus == 1 and not self.saw_stop:
            lo_us = (cycle - self.last_fall) / self.us
            if lo_us < 0.5:
                pass  # ignore pre-init reset glitch
            elif len(self.rx_bits) < 8:
                self.rx_bits.append(1 if lo_us < 2.0 else 0)
            else:
                self.saw_stop = True
                self.wait_gap = 6 * self.us
        self.prev_bus = bus
        return bus

def decode_n64(samples: bytes | bytearray, samplerate: int) -> dict:
    """N64 Joybus poll + 32-bit reply decoder."""
    runs = _rle(samples)
    if runs and runs[0][0] == 1:
        runs = runs[1:]
    bits: list[int] = []
    segs: list[list[int]] = []
    i = 0
    while i < len(runs):
        lv, ln = runs[i]
        assert lv == 0
        lo_us = ln * 1e6 / samplerate
        if i + 1 < len(runs) and runs[i + 1][0] == 1:
            hi_us = runs[i + 1][1] * 1e6 / samplerate
        else:
            hi_us = 100.0
        if hi_us > 4.5:  # stop bit followed by turnaround/idle gap
            segs.append(bits)
            bits = []
        else:
            bits.append(1 if lo_us < 2.0 else 0)
        i += 2
    assert len(segs) >= 2 and len(segs[0]) == 8 and len(segs[1]) == 32, (
        f"N64 bad segments: lens={[len(s) for s in segs]} segs={segs} "
        f"runs={[(v, round(n*1e6/samplerate, 1)) for v, n in runs[:24]]}"
    )
    poll = sum((segs[0][k] & 1) << (7 - k) for k in range(8))
    reply = sum((segs[1][k] & 1) << (31 - k) for k in range(32))
    return {"poll": poll, "reply": reply}

class QspiFlashBfm:
    """QSPI flash BFM answering 0xEB fast read."""

    def __init__(self, data_bytes: bytes) -> None:
        self.data = data_bytes
        self.prev_sck = 0
        self.prev_cs = 1
        self.n_clks = 0
        self.cmd = 0
        self.addr_mode = 0
        self.cur_nibble = 0

    def step(self, cs_n: int, sck: int, uio_out: int, uio_oe: int) -> int:
        if cs_n == 1:
            self.n_clks = 0
            self.cur_nibble = 0
            self.prev_sck = sck
            self.prev_cs = 1
            return 0
        if self.prev_cs == 1 and cs_n == 0:
            self.n_clks = 0
            self.cmd = 0
            self.addr_mode = 0
        if sck == 1 and self.prev_sck == 0:
            self.n_clks += 1
            io = uio_out & uio_oe & 0xF
            if 1 <= self.n_clks <= 8:
                self.cmd = (self.cmd << 1) | (io & 1)
            elif 9 <= self.n_clks <= 16:
                self.addr_mode = (self.addr_mode << 4) | io
        elif sck == 0 and self.prev_sck == 1:
            # 16 cmd+addr/mode + 4 dummy = 20 clks; drive 8 read nibbles starting before clk 21
            if 20 <= self.n_clks < 20 + len(self.data) * 2:
                idx = self.n_clks - 20
                byte_val = self.data[idx >> 1]
                self.cur_nibble = (byte_val >> 4) if (idx & 1) == 0 else (byte_val & 0xF)
        self.prev_sck = sck
        self.prev_cs = cs_n
        return self.cur_nibble & 0xF

def decode_qspi(samples: list[tuple[int, int, int]]) -> dict:
    """Decode 0xEB QSPI fast read (8 cmd + 8 addr/mode + 4 dummy + 8 data nibbles)."""
    prev_sck = 0
    cmd = 0
    addr_mode = 0
    rd_nibbles: list[int] = []
    n = 0
    for cs_n, sck, io4 in samples:
        if cs_n == 1:
            prev_sck = sck
            continue
        if sck == 1 and prev_sck == 0:
            n += 1
            if 1 <= n <= 8:
                cmd = (cmd << 1) | (io4 & 1)
            elif 9 <= n <= 16:
                addr_mode = (addr_mode << 4) | (io4 & 0xF)
            elif 21 <= n <= 28:
                rd_nibbles.append(io4 & 0xF)
        prev_sck = sck
    rd_bytes = bytes((rd_nibbles[i] << 4) | rd_nibbles[i + 1] for i in range(0, len(rd_nibbles), 2))
    return {"cmd": cmd, "addr": (addr_mode >> 8) & 0xFFFFFF, "mode": addr_mode & 0xFF, "data": rd_bytes}

def dshot_crc(throttle11: int, telemetry: int) -> int:
    val = ((throttle11 & 0x7FF) << 1) | (telemetry & 1)
    return (val ^ (val >> 4) ^ (val >> 8)) & 0xF

def decode_dshot(samples: bytes | bytearray, samplerate: int) -> list[dict]:
    """DShot300 frame decoder."""
    runs = _rle(samples)
    frames: list[dict] = []
    bits: list[int] = []
    i = 0
    while i < len(runs):
        v, n = runs[i]
        if v != 1:
            i += 1
            continue
        hi_us = n * 1e6 / samplerate
        if 1.0 <= hi_us <= 1.5:
            bits.append(0)
        elif 2.2 <= hi_us <= 2.8:
            bits.append(1)
        else:
            raise AssertionError(f"DShot300 invalid high pulse: {hi_us:.3f} us")
        if len(bits) == 16:
            w = sum((bits[k] & 1) << (15 - k) for k in range(16))
            th = (w >> 5) & 0x7FF
            tel = (w >> 4) & 1
            crc = w & 0xF
            exp = dshot_crc(th, tel)
            assert crc == exp, f"DShot CRC mismatch: got={crc:#x} exp={exp:#x} w={w:#06x}"
            frames.append({"throttle": th, "telemetry": tel, "crc": crc, "raw": w})
            bits = []
        i += 1
    return frames

def decode_xy2_100(samples: list[tuple[int, int, int, int]]) -> dict:
    """XY2-100 20-bit galvo frame decoder."""
    prev_clk = 0
    xbits, ybits, sbits = [], [], []
    for clk, sync, x, y in samples:
        if clk == 1 and prev_clk == 0:
            xbits.append(x & 1)
            ybits.append(y & 1)
            sbits.append(sync & 1)
        prev_clk = clk
    assert len(xbits) == 20, f"XY2-100 expected 20 clocks, got {len(xbits)}"
    assert sbits[:19] == [1] * 19 and sbits[19] == 0, f"XY2-100 bad SYNC framing: {sbits}"
    x_ctrl = (xbits[0] << 2) | (xbits[1] << 1) | xbits[2]
    y_ctrl = (ybits[0] << 2) | (ybits[1] << 1) | ybits[2]
    assert x_ctrl == 0b001 and y_ctrl == 0b001, f"XY2-100 bad ctrl: {x_ctrl:03b}/{y_ctrl:03b}"
    assert (sum(xbits) & 1) == 0, f"XY2-100 X even parity failed: {xbits}"
    assert (sum(ybits) & 1) == 0, f"XY2-100 Y even parity failed: {ybits}"
    x_val = sum((xbits[3 + k] & 1) << (15 - k) for k in range(16))
    y_val = sum((ybits[3 + k] & 1) << (15 - k) for k in range(16))
    return {"x": x_val, "y": y_val}

def biss_crc6_inv(val18: int) -> int:
    """BiSS-C 6-bit inverted CRC (poly 0x43)."""
    crc = 0
    for i in range(17, -1, -1):
        fb = ((val18 >> i) & 1) ^ ((crc >> 5) & 1)
        crc = ((crc << 1) & 0x3F) ^ (0x03 if fb else 0)
    return (~crc) & 0x3F

class BissCEncoderBfm:
    """BiSS-C slave encoder BFM."""

    def __init__(self, pos16: int, n_err: int = 1, n_warn: int = 1) -> None:
        payload18 = ((pos16 & 0xFFFF) << 2) | ((n_err & 1) << 1) | (n_warn & 1)
        crc6 = biss_crc6_inv(payload18)
        self.seq = [0, 0, 1, 0] + [(payload18 >> i) & 1 for i in range(17, -1, -1)] + [
            (crc6 >> i) & 1 for i in range(5, -1, -1)
        ]
        self.prev_ma = 1
        self.idx = 0
        self.cur_slo = 1
        self.started = False

    def step(self, ma: int) -> int:
        if ma == 0 and self.prev_ma == 1:
            if not self.started:
                self.started = True
                self.idx = 0
            if self.idx < len(self.seq):
                self.cur_slo = self.seq[self.idx]
                self.idx += 1
            else:
                self.cur_slo = 1
        self.prev_ma = ma
        return self.cur_slo

def decode_hdlc(samples: bytes | bytearray, bit_clks: int = 80) -> dict:
    """HDLC NRZ decoder (0x7E flags, 5-ones destuffing, CRC-16-CCITT)."""
    first_lo = samples.find(0)
    assert first_lo >= 0, "HDLC line never went low"
    # Re-anchor on every transition to match HDLC CDR.
    raw_bits = []
    for v, n in _rle(samples[first_lo:]):
        cnt = max(1, round(n / bit_clks))
        raw_bits.extend([v] * cnt)
    raw_str = "".join(str(b) for b in raw_bits)
    flag = "01111110"
    s0 = raw_str.find(flag)
    assert s0 >= 0, f"HDLC opening 0x7E flag not found in {raw_str[:64]}"
    s1 = raw_str.find(flag, s0 + 8)
    assert s1 >= 0, f"HDLC closing 0x7E flag not found after idx {s0 + 8} in {raw_str[s0:]}"
    stuffed_str = raw_str[s0 + 8:s1]

    # Count stuffed zeros (zero immediately after 5 consecutive ones) and destuff
    destuffed: list[int] = []
    ones = 0
    stuffed_count = 0
    skip = False
    for ch in stuffed_str:
        b = int(ch)
        if skip:
            assert b == 0, f"HDLC bit-stuff violation: expected 0 after 5 ones at {stuffed_str}"
            stuffed_count += 1
            ones = 0
            skip = False
            continue
        destuffed.append(b)
        if b == 1:
            ones += 1
            if ones == 5:
                skip = True
        else:
            ones = 0
    assert len(destuffed) % 8 == 0 and len(destuffed) >= 32, (
        f"HDLC bad destuffed length: {len(destuffed)} frame={raw_str[s0:s1 + 8]} stuffed={stuffed_str}"
    )
    out_bytes = bytes(sum((destuffed[i + k] & 1) << k for k in range(8)) for i in range(0, len(destuffed), 8))
    payload = out_bytes[:-2]
    fcs = int.from_bytes(out_bytes[-2:], "little")
    words16 = [int.from_bytes(payload[i:i + 2], "little") for i in range(0, len(payload), 2)]
    exp_fcs = gf2_crc_reflected(words16, 16, 0x8408, 0xFFFF) ^ 0xFFFF
    assert fcs == exp_fcs, f"HDLC FCS mismatch: got={fcs:#06x} exp={exp_fcs:#06x} payload={payload.hex()}"
    return {"bytes": payload, "fcs": fcs, "stuffed_zeros": stuffed_count}

def decode_mil1553(samples: list[tuple[int, int]], half_clks: int = 30) -> list[dict]:
    """MIL-STD-1553B Manchester II decoder."""
    idx = 0
    while idx < len(samples) and samples[idx] == (0, 0):
        idx += 1
    assert idx < len(samples), "MIL-STD-1553 bus never went active"

    end = len(samples)
    while end > idx and samples[end - 1] == (0, 0):
        end -= 1

    sym: list[int] = []
    for k in range(idx, end):
        p, n = samples[k]
        assert p ^ n == 1, f"MIL-STD-1553 invalid differential pair ({p},{n}) at sample {k}"
        sym.append(1 if p == 1 else -1)

    words: list[dict] = []
    pos = 0
    word_half_bits = 6 + 17 * 2  # 6 sync half-bits + 16 data + 1 parity = 40 half-bits
    while pos + word_half_bits * half_clks <= len(sym) + half_clks // 2:
        hb: list[int] = []
        for h in range(word_half_bits):
            sp = min(len(sym) - 1, pos + h * half_clks + half_clks // 2)
            hb.append(sym[sp])
        sync = hb[:6]
        if sync == [1, 1, 1, -1, -1, -1]:
            kind = "CMD"
        elif sync == [-1, -1, -1, 1, 1, 1]:
            kind = "DATA"
        else:
            raise AssertionError(f"MIL-STD-1553 bad sync shape: {sync}")
        bits = []
        for b in range(17):
            a, c = hb[6 + b * 2], hb[6 + b * 2 + 1]
            if (a, c) == (1, -1):
                bits.append(1)
            elif (a, c) == (-1, 1):
                bits.append(0)
            else:
                raise AssertionError(f"MIL-STD-1553 Manchester violation at bit {b}: {(a, c)}")
        assert (sum(bits) & 1) == 1, f"MIL-STD-1553 odd parity failed: {bits}"
        val = sum((bits[k] & 1) << (15 - k) for k in range(16))
        words.append({"kind": kind, "word": val, "parity": bits[16]})
        pos += word_half_bits * half_clks
    return words

def decode_arinc429(samples: list[tuple[int, int]], half_clks: int = 300) -> dict:
    """ARINC 429 two-line bipolar RZ decoder."""
    for k, (hi, lo) in enumerate(samples):
        assert not (hi and lo), f"ARINC 429 forbidden state (1,1) at sample {k}"

    first_act = next((k for k, (h, l) in enumerate(samples) if h or l), -1)
    assert first_act >= 0, "ARINC 429 bus never went active"

    bits: list[int] = []
    pos = first_act
    for b in range(32):
        h0, l0 = samples[pos + half_clks // 2]
        h1, l1 = samples[pos + half_clks + half_clks // 2]
        assert (h1, l1) == (0, 0), f"ARINC 429 bit {b} did not return to NULL: {(h1, l1)}"
        if (h0, l0) == (1, 0):
            bits.append(1)
        elif (h0, l0) == (0, 1):
            bits.append(0)
        else:
            raise AssertionError(f"ARINC 429 bit {b} invalid RZ pulse: {(h0, l0)}")
        pos += 2 * half_clks

    # Verify >= 4 bit times (8 half-bits) NULL inter-word gap
    gap_end = min(len(samples), pos + 8 * half_clks)
    for k in range(pos, gap_end):
        assert samples[k] == (0, 0), f"ARINC 429 NULL gap violated at sample {k}: {samples[k]}"

    assert (sum(bits) & 1) == 1, f"ARINC 429 odd parity failed: {bits}"
    # Bits 1..8 transmitted MSB-first of label
    label = sum((bits[k] & 1) << (7 - k) for k in range(8))
    sdi = bits[8] | (bits[9] << 1)
    data = sum((bits[10 + k] & 1) << k for k in range(19))
    ssm = bits[29] | (bits[30] << 1)
    return {"label": label, "sdi": sdi, "data": data, "ssm": ssm, "parity": bits[31]}

class I3cTargetBfm:
    """I3C target ACKing 0x7E/W and dyn_addr/W before switching to push-pull SDR."""

    def __init__(self, dyn_addr: int = 0x12) -> None:
        self.dyn_addr = dyn_addr
        self.prev_scl = 1
        self.prev_sda = 1
        self.bit_cnt = 0
        self.byte_val = 0
        self.drive_ack = False
        self.in_od = True
        self.frames = 0

    def step(self, scl_low: bool, sda_low: bool) -> int:
        scl = 0 if scl_low else 1
        sda = 0 if (sda_low or self.drive_ack) else 1
        if scl == 1 and self.prev_scl == 1:
            if self.prev_sda == 1 and sda == 0:  # START / Repeated START
                self.bit_cnt = 0
                self.byte_val = 0
                self.drive_ack = False
            elif self.prev_sda == 0 and sda == 1:  # STOP
                self.drive_ack = False
                self.in_od = True
        elif self.in_od:
            if scl == 1 and self.prev_scl == 0:
                if self.bit_cnt < 8:
                    self.byte_val = (self.byte_val << 1) | sda
                self.bit_cnt += 1
            elif scl == 0 and self.prev_scl == 1:
                if self.bit_cnt == 8:
                    self.drive_ack = self.byte_val in (0xFC, self.dyn_addr << 1)
                elif self.bit_cnt == 9:
                    self.drive_ack = False
                    self.frames += 1
                    if self.byte_val == (self.dyn_addr << 1):
                        self.in_od = False  # switch to push-pull SDR!
                    self.bit_cnt = 0
                    self.byte_val = 0
        self.prev_scl = scl
        self.prev_sda = sda
        return (scl << 1) | sda

def decode_i3c_sdr(samples: list[tuple[int, int, int]]) -> dict:
    """MIPI I3C SDR decoder checking OD->PP switch, SCL speedup, and T-bits."""
    # Skip pre-init glitch until bus holds stable idle (SCL=1, SDA=1 for >= 20 clks).
    run = 0
    start_idx = 0
    for k, (scl, sda, _oe) in enumerate(samples):
        if scl == 1 and sda == 1:
            run += 1
            if run >= 20:
                start_idx = k
                break
        else:
            run = 0
    events: list[tuple] = []
    prev_scl, prev_sda = 1, 1
    for idx in range(start_idx, len(samples)):
        scl, sda, oe = samples[idx]
        if scl == 1 and prev_scl == 1:
            if prev_sda == 1 and sda == 0:
                events.append(("S", idx, oe))
            elif prev_sda == 0 and sda == 1:
                events.append(("P", idx, oe))
        elif scl == 1 and prev_scl == 0:
            events.append(("B", idx, sda, oe))
        prev_scl, prev_sda = scl, sda

    # First two segments: 0xFC (OD + ACK), 0x24 (OD + ACK)
    def take_od_byte(pos: int) -> tuple[int, int, list[int], list[int]]:
        while pos < len(events) and events[pos][0] == "B":
            pos += 1  # skip Repeated-START setup SCL rise (SDA=1 before SDA falls)
        assert events[pos][0] == "S", f"I3C expected START at {pos}: {events[pos]}"
        pos += 1
        bits, oes, ts = [], [], []
        for _ in range(8):
            assert events[pos][0] == "B"
            bits.append(events[pos][2])
            oes.append(events[pos][3])
            ts.append(events[pos][1])
            pos += 1
        ack = events[pos][2]
        assert ack == 0, f"I3C target NACK at {pos}"
        # Verify open-drain rule: SDA bit=1 must have uio_oe[0] == 0!
        for b, oe in zip(bits, oes):
            if b == 1:
                assert (oe & 1) == 0, f"I3C OD violation: drove SDA=1 push-pull (oe={oe:#x})"
        return sum((b << (7 - i)) for i, b in enumerate(bits)), pos + 1, ts, oes

    b_bcast, pos, od_ts, _ = take_od_byte(0)
    b_dyn, pos, od_ts2, _ = take_od_byte(pos)
    od_period = round((od_ts[-1] - od_ts[0]) / 7)

    # Push-pull SDR phase: 2 bytes x (8 data + 1 odd-parity T-bit)
    sdr_bytes: list[int] = []
    pp_ts: list[int] = []
    for _ in range(2):
        bits = []
        for _ in range(9):
            assert events[pos][0] == "B"
            _, t_idx, sda, oe = events[pos]
            assert (oe & 0b11) == 0b11, f"I3C PP violation at sample {t_idx}: expected oe=0b11, got {oe:#x}"
            bits.append(sda)
            pp_ts.append(t_idx)
            pos += 1
        assert (sum(bits) & 1) == 1, f"I3C odd-parity T-bit failed: {bits}"
        sdr_bytes.append(sum((b << (7 - i)) for i, b in enumerate(bits[:8])))

    while pos < len(events) and events[pos][0] == "B":
        pos += 1  # skip STOP setup SCL rise (SDA=0 before SDA rises)
    assert events[pos][0] == "P", f"I3C expected STOP at {pos}: {events[pos]}"
    pp_period = round((pp_ts[7] - pp_ts[0]) / 7)
    return {
        "bcast": b_bcast,
        "dyn_addr_w": b_dyn,
        "data": sdr_bytes,
        "od_period": od_period,
        "pp_period": pp_period,
    }

class Iso7816CardBfm:
    """ISO 7816-3 smart card BFM clocked by rising edges of card CLK."""

    def __init__(self, reply_bytes: list[int], etu_clks: int = 16) -> None:
        self.etu = etu_clks
        self.reply = reply_bytes
        self.prev_clk = 0
        self.clk_cnt = 0
        self.state = "RX_WAIT"
        self.next_sample = 0
        self.bits: list[int] = []
        self.rx_bytes: list[int] = []
        self.tx_bits: list[int] = []
        self.tx_idx = 0
        self.tx_next = 0
        self.cur_io = 1
        self.wait_until = 0

    def step(self, clk: int, host_low: bool) -> int:
        if clk == 1 and self.prev_clk == 0:
            self.clk_cnt += 1
            bus = 0 if (host_low or self.cur_io == 0) else 1
            if self.state == "RX_WAIT":
                if bus == 0:
                    self.bits = []
                    self.next_sample = self.clk_cnt + self.etu + self.etu // 2
                    self.state = "RX_BITS"
            elif self.state == "RX_BITS":
                if self.clk_cnt == self.next_sample:
                    self.bits.append(bus)
                    self.next_sample += self.etu
                    if len(self.bits) == 9:
                        val = sum((self.bits[k] & 1) << k for k in range(8))
                        assert (sum(self.bits) & 1) == 0, f"ISO7816 card RX parity error: {self.bits}"
                        self.rx_bytes.append(val)
                        self.state = "RX_STOP"
            elif self.state == "RX_STOP":
                if self.clk_cnt >= self.next_sample:
                    if len(self.rx_bytes) == 2:
                        self.state = "TX_GAP"
                        self.wait_until = self.clk_cnt + 2 * self.etu
                    else:
                        self.state = "RX_WAIT"
            elif self.state == "TX_GAP":
                if self.clk_cnt >= self.wait_until:
                    seq: list[int] = []
                    for b in self.reply:
                        par = bin(b).count("1") & 1
                        seq.append(0)
                        seq.extend((b >> k) & 1 for k in range(8))
                        seq.append(par)
                        seq.extend([1, 1])
                    self.tx_bits = seq
                    self.tx_idx = 0
                    self.tx_next = self.clk_cnt
                    self.state = "TX"
            elif self.state == "TX":
                if self.clk_cnt >= self.tx_next:
                    if self.tx_idx < len(self.tx_bits):
                        self.cur_io = self.tx_bits[self.tx_idx]
                        self.tx_idx += 1
                        self.tx_next += self.etu
                    else:
                        self.cur_io = 1
                        self.state = "DONE"
        self.prev_clk = clk
        return 0 if (host_low or self.cur_io == 0) else 1

def decode_iso7816(samples: list[tuple[int, int]], etu_clks: int = 16) -> dict:
    """ISO 7816-3 decoder sampled on rising edges of card CLK."""
    prev_clk = 0
    c_idx = 0
    clk_edges: list[tuple[int, int]] = []
    for clk, io in samples:
        if clk == 1 and prev_clk == 0:
            c_idx += 1
            clk_edges.append((c_idx, io))
        prev_clk = clk

    pos = 0
    decoded: list[int] = []
    while pos < len(clk_edges):
        if clk_edges[pos][1] == 0:
            start_c = clk_edges[pos][0]
            bits = []
            for k in range(9):
                target = start_c + etu_clks + etu_clks // 2 + k * etu_clks
                if target > clk_edges[-1][0]:
                    raise AssertionError("ISO7816 truncated byte")
                bits.append(clk_edges[target - 1][1])
            assert (sum(bits) & 1) == 0, f"ISO7816 even parity failed: {bits}"
            decoded.append(sum((bits[k] & 1) << k for k in range(8)))
            pos = start_c + 11 * etu_clks
        else:
            pos += 1
    return {"card_clks": c_idx, "bytes": decoded}

def decode_knx(samples: bytes | bytearray, tick_clks: int = 1050) -> list[list[int]]:
    """KNX TP1 open-drain telegram decoder."""
    bit_clks = 6 * tick_clks
    # Locate all frame start falling edges (each byte starts with dominant 0, 11-bit char + 2 idle bits = 13 bits)
    pos = 0
    telegrams: list[list[int]] = []
    cur_tg: list[int] = []
    last_end = 0
    n = len(samples)

    while pos < n:
        fall = samples.find(0, pos)
        if fall < 0:
            break
        # If idle gap >= 16 bit times since previous byte end, start new telegram
        if cur_tg and (fall - last_end) > 16 * bit_clks:
            telegrams.append(cur_tg)
            cur_tg = []
        # Verify dominant pulse width ~ 2 * tick_clks (35 us)
        rise = samples.find(1, fall)
        if rise < 0:
            break
        pulse_clks = rise - fall
        assert abs(pulse_clks - 2 * tick_clks) <= 200, (
            f"KNX dominant pulse width out of spec: {pulse_clks} clks (exp ~{2 * tick_clks})"
        )
        # Sample 11 bits (start=0, 8 data LSB-first, even parity, stop=1) at mid-dominant (+tick_clks)
        bits = []
        for k in range(11):
            sp = fall + k * bit_clks + tick_clks
            assert sp < n, "KNX truncated byte"
            bits.append(samples[sp])
        assert bits[0] == 0 and bits[10] == 1, f"KNX bad framing: {bits}"
        assert (sum(bits[1:10]) & 1) == 0, f"KNX even parity failed: {bits}"
        val = sum((bits[1 + k] & 1) << k for k in range(8))
        cur_tg.append(val)
        last_end = fall + 11 * bit_clks
        pos = fall + 11 * bit_clks
    if cur_tg:
        telegrams.append(cur_tg)

    for tg in telegrams:
        assert len(tg) == 4, f"KNX expected 4-byte telegram, got {tg}"
        exp_lrc = (~(tg[0] ^ tg[1] ^ tg[2])) & 0xFF
        assert tg[3] == exp_lrc, f"KNX LRC mismatch: got={tg[3]:#04x} exp={exp_lrc:#04x} tg={tg}"
    return telegrams

class AdbDeviceBfm:
    """Apple Desktop Bus device BFM."""

    def __init__(self, reply16: int, clk_hz: int = 60_000_000) -> None:
        self.reply16 = reply16
        self.us = clk_hz // 1_000_000
        self.prev_bus = 1
        self.fall_t = 0
        self.rise_t = 0
        self.state = "IDLE"
        self.cmd_bits: list[int] = []
        self.rx_cmd = 0
        self.tx_start = 0
        self.tx_segs: list[tuple[int, int]] = []  # (duration_clks, level)
        self.seg_idx = 0
        self.seg_end = 0
        self.cur_low = False

    def _build_reply(self, start_t: int) -> None:
        segs: list[tuple[int, int]] = []
        # Start bit '1': 35 us L + 65 us H
        segs.append((35 * self.us, 0))
        segs.append((65 * self.us, 1))
        for k in range(15, -1, -1):
            if (self.reply16 >> k) & 1:
                segs.append((35 * self.us, 0))
                segs.append((65 * self.us, 1))
            else:
                segs.append((65 * self.us, 0))
                segs.append((35 * self.us, 1))
        # Stop bit: 70 us L + idle H
        segs.append((70 * self.us, 0))
        segs.append((50 * self.us, 1))
        self.tx_segs = segs
        self.seg_idx = 0
        self.seg_end = start_t + segs[0][0]
        self.cur_low = segs[0][1] == 0

    def step(self, cycle: int, host_low: bool) -> int:
        if self.state == "TLT":
            if cycle >= self.tx_start:
                self._build_reply(cycle)
                self.state = "TX"
        elif self.state == "TX":
            if cycle >= self.seg_end:
                self.seg_idx += 1
                if self.seg_idx >= len(self.tx_segs):
                    self.cur_low = False
                    self.state = "DONE"
                else:
                    self.seg_end = cycle + self.tx_segs[self.seg_idx][0]
                    self.cur_low = self.tx_segs[self.seg_idx][1] == 0

        bus = 0 if (host_low or self.cur_low) else 1
        if self.state in ("IDLE", "CMD_BITS"):
            if self.prev_bus == 1 and bus == 0:
                self.fall_t = cycle
            elif self.prev_bus == 0 and bus == 1:
                lo_us = (cycle - self.fall_t) / self.us
                if self.state == "IDLE":
                    if 700 <= lo_us <= 900:
                        self.cmd_bits = []
                        self.state = "CMD_BITS"
                elif self.state == "CMD_BITS":
                    if len(self.cmd_bits) < 8:
                        self.cmd_bits.append(1 if lo_us < 50 else 0)
                    else:
                        # Stop bit (70 us low)
                        self.rx_cmd = sum((b << (7 - i)) for i, b in enumerate(self.cmd_bits))
                        self.tx_start = cycle + 200 * self.us
                        self.state = "TLT"
        self.prev_bus = bus
        return bus

def decode_adb(samples: bytes | bytearray, clk_hz: int = 60_000_000) -> dict:
    """Bidirectional Apple Desktop Bus transaction decoder."""
    us = clk_hz / 1_000_000
    runs = _rle(samples)
    attn_idx = next((i for i, (v, n) in enumerate(runs) if v == 0 and 700 <= n / us <= 900), -1)
    assert attn_idx >= 0, "ADB Attention pulse not found"
    attn_us = runs[attn_idx][1] / us
    sync_us = runs[attn_idx + 1][1] / us
    assert 60 <= sync_us <= 80, f"ADB Sync pulse out of spec: {sync_us:.1f} us"

    i = attn_idx + 2
    cmd_bits: list[int] = []
    for k in range(8):
        lo_us = runs[i][1] / us
        hi_us = runs[i + 1][1] / us
        assert abs((lo_us + hi_us) - 100.0) <= 5.0, f"ADB cmd bit {k} cell != 100 us: {lo_us + hi_us:.1f}"
        cmd_bits.append(1 if 28 <= lo_us <= 42 else 0)
        if not (28 <= lo_us <= 42 or 58 <= lo_us <= 72):
            raise AssertionError(f"ADB cmd bit {k} bad low width: {lo_us:.1f} us")
        i += 2
    cmd_stop_us = runs[i][1] / us
    assert 60 <= cmd_stop_us <= 80, f"ADB cmd stop out of spec: {cmd_stop_us:.1f} us"
    tlt_us = runs[i + 1][1] / us
    assert 140 <= tlt_us <= 260, f"ADB Tlt out of spec: {tlt_us:.1f} us"

    # Device reply: Start ('1') + 16 data bits + Stop
    i += 2
    start_lo = runs[i][1] / us
    assert 28 <= start_lo <= 42, f"ADB reply start bit bad low width: {start_lo:.1f} us"
    i += 2
    rep_bits: list[int] = []
    for k in range(16):
        lo_us = runs[i][1] / us
        hi_us = runs[i + 1][1] / us
        assert abs((lo_us + hi_us) - 100.0) <= 5.0, f"ADB reply bit {k} cell != 100 us: {lo_us + hi_us:.1f}"
        if 28 <= lo_us <= 42:
            rep_bits.append(1)
        elif 58 <= lo_us <= 72:
            rep_bits.append(0)
        else:
            raise AssertionError(f"ADB reply bit {k} bad low width: {lo_us:.1f} us")
        i += 2
    rep_stop_us = runs[i][1] / us
    assert 60 <= rep_stop_us <= 80, f"ADB reply stop out of spec: {rep_stop_us:.1f} us"
    return {
        "attn_us": attn_us,
        "sync_us": sync_us,
        "cmd": sum((b << (7 - k)) for k, b in enumerate(cmd_bits)),
        "tlt_us": tlt_us,
        "reply": sum((b << (15 - k)) for k, b in enumerate(rep_bits)),
    }
