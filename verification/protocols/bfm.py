"""Behavioral models and passive pin monitors for protocol tests."""

from __future__ import annotations

from verification.common.driver import ChronIODriver

def loopback_hook(src_bit: int = 2, dst_bit: int = 3, observer=None):
    def wire(c: ChronIODriver) -> None:
        bit = (c.uo_out >> src_bit) & 1
        c.ext_ui = bit << dst_bit
        if observer is not None:
            observer(c, bit)
    return wire

class SpiSlave:
    """SPI Mode 0..3 target."""

    def __init__(
        self,
        tx_bytes: list[int],
        *,
        mode: int = 0,
        mosi_bit: int = 2,
        sck_bit: int = 3,
        cs_bit: int = 4,
        miso_bit: int = 3,
    ) -> None:
        self.tx_bytes = tx_bytes
        self.cpol = (mode >> 1) & 1
        self.cpha = mode & 1
        self.mosi_bit = mosi_bit
        self.sck_bit = sck_bit
        self.cs_bit = cs_bit
        self.miso_bit = miso_bit
        self.sample_rising = self.cpol == self.cpha
        self.rx: list[int] = []
        self._tx_i = 0
        self._prev_cs = 1
        self._prev_sck = self.cpol
        self._shift_in = 0
        self._shift_out = 0
        self._bit_cnt = 0
        self._byte_loaded = False
        self._cs_edge_idx = 0
        self._saw_idle_cs = False
        self.miso = 0
        self.cs_fall_sck: list[int] = []
        self.first_edge_rising: list[int] = []
        self.sample_edge_rising: list[int] = []
        self.sample_phase: list[int] = []

    def _load_next(self) -> None:
        self._shift_out = self.tx_bytes[self._tx_i] if self._tx_i < len(self.tx_bytes) else 0
        self._tx_i += 1
        self._byte_loaded = True

    def step(self, c: ChronIODriver) -> int:
        uo = c.uo_out
        mosi = (uo >> self.mosi_bit) & 1
        sck = (uo >> self.sck_bit) & 1
        cs_n = (uo >> self.cs_bit) & 1
        if cs_n == 1:
            self._saw_idle_cs = True
        if self._prev_cs == 1 and cs_n == 0:
            self._shift_in = self._bit_cnt = 0
            self._cs_edge_idx = 0
            if self._saw_idle_cs:
                self.cs_fall_sck.append(sck)
            if not self._byte_loaded:
                self._load_next()
        elif cs_n == 0 and sck != self._prev_sck:
            is_rising = self._prev_sck == 0 and sck == 1
            self._cs_edge_idx += 1
            if self._saw_idle_cs and self._cs_edge_idx == 1:
                self.first_edge_rising.append(int(is_rising))
            if is_rising == self.sample_rising:
                if self._saw_idle_cs and self._bit_cnt == 0:
                    self.sample_edge_rising.append(int(is_rising))
                    self.sample_phase.append(self._cs_edge_idx - 1)
                self._shift_in = ((self._shift_in << 1) | mosi) & 0xFF
                self._bit_cnt += 1
                if self._bit_cnt == 8:
                    self.rx.append(self._shift_in)
                    self._shift_in = self._bit_cnt = 0
                    self._byte_loaded = False
            else:
                if not self._byte_loaded:
                    self._load_next()
                elif not (self.cpha == 1 and self._bit_cnt == 0):
                    self._shift_out = (self._shift_out << 1) & 0xFF

        self._prev_cs, self._prev_sck = cs_n, sck
        self.miso = ((self._shift_out >> 7) & 1) if cs_n == 0 else 0
        return self.miso << self.miso_bit

    def __call__(self, c: ChronIODriver) -> None:
        c.ext_ui = self.step(c)

class I2cOpenDrainBus:
    """Wired-AND pull-up model for Lane 0 <-> Lane 1 open-drain I2C."""

    def __init__(self) -> None:
        self.scl_rises: list[int] = []
        self._prev_scl = 1

    def __call__(self, c: ChronIODriver) -> None:
        sda = 0 if (c.uio_oe & 1) else 1
        scl = 0 if ((c.uio_oe >> 1) & 1) else 1
        c.ext_uio = sda | (scl << 1)
        if self._prev_scl == 0 and scl == 1:
            self.scl_rises.append(c.cycle)
        self._prev_scl = scl

class JtagTap:
    """JTAG TAP FSM (TDI=uo[2], TCK=uo[3], TMS=uo[4], TDO=ui[3])."""

    def __init__(self, idcode: int = 0x1BA00477) -> None:
        self.idcode = idcode
        self.state = "TLR"
        self.ir = 0x1
        self.ir_sr = 0
        self.dr_sr = idcode
        self.captured_ir: int | None = None
        self._prev_tck = 0
        self.tdo = 0

    def _next_state(self, s: str, tms: int) -> str:
        table = {
            "TLR": ("RTI", "TLR"),
            "RTI": ("RTI", "SEL_DR"),
            "SEL_DR": ("CAP_DR", "SEL_IR"),
            "CAP_DR": ("SH_DR", "EX1_DR"),
            "SH_DR": ("SH_DR", "EX1_DR"),
            "EX1_DR": ("PAUSE_DR", "UPD_DR"),
            "PAUSE_DR": ("PAUSE_DR", "EX2_DR"),
            "EX2_DR": ("SH_DR", "UPD_DR"),
            "UPD_DR": ("RTI", "SEL_DR"),
            "SEL_IR": ("CAP_IR", "TLR"),
            "CAP_IR": ("SH_IR", "EX1_IR"),
            "SH_IR": ("SH_IR", "EX1_IR"),
            "EX1_IR": ("PAUSE_IR", "UPD_IR"),
            "PAUSE_IR": ("PAUSE_IR", "EX2_IR"),
            "EX2_IR": ("SH_IR", "UPD_IR"),
            "UPD_IR": ("RTI", "SEL_DR"),
        }
        return table[s][tms]

    def __call__(self, c: ChronIODriver) -> None:
        uo = c.uo_out
        tdi, tck, tms = (uo >> 2) & 1, (uo >> 3) & 1, (uo >> 4) & 1
        if self._prev_tck == 0 and tck == 1:
            if self.state == "CAP_IR":
                self.ir_sr = 0b0001
            elif self.state == "SH_IR":
                self.ir_sr = ((self.ir_sr >> 1) | (tdi << 3)) & 0xF
            elif self.state == "CAP_DR":
                self.dr_sr = self.idcode if self.ir == 0x1 else 0
            elif self.state == "SH_DR":
                self.dr_sr = (self.dr_sr >> 1) & 0xFFFFFFFF
            nxt = self._next_state(self.state, tms)
            if self.state in ("EX1_IR", "EX2_IR") and nxt == "UPD_IR":
                self.ir = self.ir_sr
                self.captured_ir = self.ir_sr
            elif nxt == "TLR":
                self.ir = 0x1
            self.state = nxt
        elif self._prev_tck == 1 and tck == 0:
            if self.state == "SH_DR":
                self.tdo = self.dr_sr & 1
            elif self.state == "SH_IR":
                self.tdo = self.ir_sr & 1
            else:
                self.tdo = 0
        self._prev_tck = tck
        c.ext_ui = self.tdo << 3

class SwdTarget:
    """ARM SWD target answering DPIDR reads with ACK=OK, 32-bit data, and parity."""

    def __init__(self, dpidr: int = 0x2BA01477) -> None:
        self.dpidr = dpidr
        self.req_header = 0
        self._hdr_bits = 0
        self._resp_bits: list[int] = []
        self._resp_i = 0
        self._phase = "HDR"
        self._prev_clk = 0
        self._drv = 1

    def _build_resp(self) -> list[int]:
        ack = [1, 0, 0]  # OK = 0b001 LSB-first
        data = [(self.dpidr >> k) & 1 for k in range(32)]
        par = [sum(data) & 1]
        return ack + data + par

    def __call__(self, c: ChronIODriver) -> None:
        swdio_oe = c.uio_oe & 1
        swdio_out = c.uio_out & 1
        swclk = (c.uio_out >> 1) & 1
        if self._phase == "HDR" and swdio_oe:
            if self._prev_clk == 0 and swclk == 1:
                self.req_header |= swdio_out << self._hdr_bits
                self._hdr_bits += 1
                if self._hdr_bits == 8:
                    self._phase = "TRN"
                    self._resp_bits = self._build_resp()
                    self._resp_i = 0
            c.ext_uio = swdio_out | (swclk << 1)
        elif self._phase == "TRN":
            if self._prev_clk == 0 and swclk == 1:
                self._phase = "RESP"
            c.ext_uio = 1 | (swclk << 1)
        elif self._phase == "RESP":
            if self._prev_clk == 1 and swclk == 0:
                if self._resp_i < len(self._resp_bits):
                    self._drv = self._resp_bits[self._resp_i]
                    self._resp_i += 1
                else:
                    self._drv = 1
                    self._phase = "DONE"
            c.ext_uio = self._drv | (swclk << 1)
        else:
            c.ext_uio = 1 | (swclk << 1)
        self._prev_clk = swclk

async def ps2_send_frame(chip: ChronIODriver, byte: int, *, bad_parity: bool = False, half_clk: int = 12) -> None:
    ones = bin(byte).count("1")
    parity = (ones & 1) ^ 1  # odd parity
    if bad_parity:
        parity ^= 1
    bits = [0] + [(byte >> k) & 1 for k in range(8)] + [parity, 1]
    for b in bits:
        chip.ext_ui = (b << 3) | (1 << 4)
        await chip.tick(half_clk)
        chip.ext_ui = b << 3
        await chip.tick(half_clk)
        chip.ext_ui = (b << 3) | (1 << 4)
        await chip.tick(half_clk)
    chip.ext_ui = (1 << 3) | (1 << 4)
    await chip.tick(half_clk * 6)

class I2cSlave:
    """Open-drain I2C target (SDA=uio[0], SCL=uio[1]) that ACKs every byte."""

    def __init__(self) -> None:
        self.rx: list[int] = []
        self._prev_sda = 1
        self._prev_scl = 1
        self._in_frame = False
        self._bit_idx = 0
        self._shift_in = 0
        self._slave_sda_low = 0

    def __call__(self, c: ChronIODriver) -> None:
        oe, out = c.uio_oe, c.uio_out
        m_sda_low = bool((oe & 1) and not (out & 1))
        m_scl_low = bool(((oe >> 1) & 1) and not ((out >> 1) & 1))
        sda = 0 if (m_sda_low or self._slave_sda_low) else 1
        scl = 0 if m_scl_low else 1
        c.ext_uio = sda | (scl << 1)

        if self._prev_scl == 1 and scl == 1:
            if self._prev_sda == 1 and sda == 0:
                self._in_frame, self._bit_idx, self._shift_in, self._slave_sda_low = True, 0, 0, 0
            elif self._prev_sda == 0 and sda == 1 and self._in_frame:
                self._in_frame, self._slave_sda_low = False, 0
        elif self._in_frame:
            if self._prev_scl == 0 and scl == 1:
                if self._bit_idx < 8:
                    self._shift_in = ((self._shift_in << 1) | sda) & 0xFF
                self._bit_idx += 1
                if self._bit_idx == 8:
                    self.rx.append(self._shift_in)
            elif self._prev_scl == 1 and scl == 0:
                if self._bit_idx == 8:
                    self._slave_sda_low = 1
                elif self._bit_idx == 9:
                    self._slave_sda_low = 0
                    self._bit_idx = 0
                    self._shift_in = 0

        self._prev_sda, self._prev_scl = sda, scl

class I2sReceiver:
    """Philips I2S 16-bit stereo receiver (1-BCLK LRCLK lead before MSB)."""

    def __init__(self, sdata_bit: int = 2, bclk_bit: int = 3, lrclk_bit: int = 4) -> None:
        self.sdata_bit = sdata_bit
        self.bclk_bit = bclk_bit
        self.lrclk_bit = lrclk_bit
        self.left: list[int] = []
        self.right: list[int] = []
        self._prev_bclk = 0
        self._prev_ws = 1
        self._active = False
        self._chan = 0
        self._bits = 0
        self._shift = 0
        self._pending_flip = False
        self._next_chan = 0

    def __call__(self, c: ChronIODriver) -> None:
        uo = c.uo_out
        sdata = (uo >> self.sdata_bit) & 1
        bclk = (uo >> self.bclk_bit) & 1
        ws = (uo >> self.lrclk_bit) & 1
        if self._prev_bclk == 0 and bclk == 1:
            if not self._active:
                if ws != self._prev_ws:
                    self._active = True
                    self._chan = ws
                    self._bits = 0
                    self._shift = 0
            else:
                self._shift = ((self._shift << 1) | sdata) & 0xFFFF
                self._bits += 1
                if ws != self._prev_ws:
                    self._pending_flip = True
                    self._next_chan = ws
                if self._bits == 16:
                    (self.left if self._chan == 0 else self.right).append(self._shift)
                    self._bits = 0
                    self._shift = 0
                    if self._pending_flip:
                        self._chan = self._next_chan
                        self._pending_flip = False
            self._prev_ws = ws
        self._prev_bclk = bclk

class Ws2818Decoder:
    """WS2818/WS2812B single-wire pulse-width decoder."""

    def __init__(self, pin_bit: int = 2, tper: int = 25) -> None:
        self.pin_bit = pin_bit
        self.tper = tper
        self.high_widths: list[int] = []
        self.bit_periods: list[int] = []
        self._prev = 0
        self._rise_cycle: int | None = None
        self._prev_rise: int | None = None
        self._bits: list[int] = []

    def __call__(self, c: ChronIODriver) -> None:
        lvl = (c.uo_out >> self.pin_bit) & 1
        if self._prev == 0 and lvl == 1:
            if self._prev_rise is not None:
                self.bit_periods.append(c.cycle - self._prev_rise)
            self._prev_rise = c.cycle
            self._rise_cycle = c.cycle
        elif self._prev == 1 and lvl == 0 and self._rise_cycle is not None:
            w = c.cycle - self._rise_cycle
            self.high_widths.append(w)
            self._bits.append(1 if w > (self.tper * 3) // 2 else 0)
            self._rise_cycle = None
        self._prev = lvl

    @property
    def pixel(self) -> int:
        val = 0
        for b in self._bits[:24]:
            val = (val << 1) | b
        return val

class NesController:
    """Active-low 8-bit NES gamepad shift register (LATCH=uo[2], CLK=uo[3], DATA=ui[3])."""

    def __init__(self, states: list[int], latch_bit: int = 2, clk_bit: int = 3, data_bit: int = 3) -> None:
        self.states = list(states)
        self.latch_bit = latch_bit
        self.clk_bit = clk_bit
        self.data_bit = data_bit
        self._idx = 0
        self._sr = 0xFF
        self._prev_latch = 0
        self._prev_clk = 0

    def __call__(self, c: ChronIODriver) -> None:
        uo = c.uo_out
        latch = (uo >> self.latch_bit) & 1
        clk = (uo >> self.clk_bit) & 1
        if self._prev_latch == 0 and latch == 1:
            pressed = self.states[self._idx] if self._idx < len(self.states) else 0
            self._idx += 1
            self._sr = (~pressed) & 0xFF
        elif latch == 0 and self._prev_clk == 0 and clk == 1:
            self._sr = ((self._sr << 1) | 1) & 0xFF
        self._prev_latch = latch
        self._prev_clk = clk
        data = (self._sr >> 7) & 1
        c.ext_ui = data << self.data_bit

class UartRxMonitor:
    """Passive 8N1 UART decoder and edge recorder for uo_out[src_bit]."""

    def __init__(self, src_bit: int = 2, tper: int = 60) -> None:
        self.src_bit = src_bit
        self.tper = tper
        self.rx: list[int] = []
        self.edges: list[int] = []
        self._armed = False
        self._prev = 1
        self._started = False
        self._in_byte = False
        self._bit_idx = 0
        self._next_sample = 0
        self._byte = 0

    def __call__(self, c: ChronIODriver) -> None:
        lvl = (c.uo_out >> self.src_bit) & 1
        if not self._armed:
            if lvl == 1:
                self._armed = True
                self._prev = 1
            return
        if lvl != self._prev:
            if self._started or lvl == 0:
                self._started = True
                self.edges.append(c.cycle)
            if not self._in_byte and self._prev == 1 and lvl == 0:
                self._in_byte = True
                self._bit_idx = 0
                self._byte = 0
                self._next_sample = c.cycle + self.tper + self.tper // 2
            self._prev = lvl
        if self._in_byte and c.cycle >= self._next_sample:
            if self._bit_idx < 8:
                self._byte |= lvl << self._bit_idx
                self._bit_idx += 1
                self._next_sample += self.tper
            else:
                self.rx.append(self._byte)
                self._in_byte = False

class ManchesterRxMonitor:
    """Passive 10BASE-T Manchester decoder for uo_out[src_bit]."""

    def __init__(self, src_bit: int = 3, half_clks: int = 3, n_words: int = 4) -> None:
        self.src_bit = src_bit
        self.half_clks = half_clks
        self.n_words = n_words
        self.samples: list[int] = []

    def __call__(self, c: ChronIODriver) -> None:
        self.samples.append((c.uo_out >> self.src_bit) & 1)

    def decode(self) -> tuple[list[int], list[int]]:
        from itertools import groupby
        if 1 not in self.samples:
            return [], []
        active = self.samples[self.samples.index(1):]
        runs = [len(list(g)) for _, g in groupby(active)][:-1]
        widths = sorted({w for w in runs if w <= self.half_clks * 4})
        # Center-sample each second half-bit (Manchester 0 = 1->0, 1 = 0->1).
        words: list[int] = []
        n_bits = self.n_words * 16
        bits: list[int] = []
        for k in range(n_bits):
            p1_idx = k * (2 * self.half_clks) + self.half_clks + (self.half_clks // 2)
            if p1_idx >= len(active):
                break
            bits.append(active[p1_idx])
        for w_i in range(len(bits) // 16):
            val = 0
            for b_i in range(16):
                val |= bits[w_i * 16 + b_i] << b_i
            words.append(val)
        return words, widths

