"""Cycle-accurate Golden Instruction Set Simulator (ISS) for ChronIO v0.3."""

from __future__ import annotations
from collections import deque
from pathlib import Path

try:
    from sw.chronio_isa import (
        ALU_OPS, BIT_OPS, COND_CODES, IN_OPS, IN_SRCS, LINK_OPS, LINK_SFRS,
        MOV_OPS, NUM_LANES, NUM_LINK_LANES, OPCODE_FIELDS, OPCODE_NAMES,
        OUT_DSTS, OUT_OPS, SFRS, SYS_OPS, WAIT_MODES, unpack_instr,
    )
except ImportError:
    from chronio_isa import (
        ALU_OPS, BIT_OPS, COND_CODES, IN_OPS, IN_SRCS, LINK_OPS, LINK_SFRS,
        MOV_OPS, NUM_LANES, NUM_LINK_LANES, OPCODE_FIELDS, OPCODE_NAMES,
        OUT_DSTS, OUT_OPS, SFRS, SYS_OPS, WAIT_MODES, unpack_instr,
    )

MASK16 = 0xFFFF
MASK10 = 0x3FF
MASK32 = 0xFFFFFFFF
FIFO_DEPTH = 4

LINK_SFR_IDS = {SFRS[name] for name in LINK_SFRS}
C_UPDATE_OPS = {ALU_OPS[k] for k in ("ADD", "SUB", "ADC", "SBC", "CMP")}

ALU_NAMES     = {v: k for k, v in ALU_OPS.items()}
SFR_NAMES     = {v: k for k, v in SFRS.items()}
SYS_NAMES     = {v: k for k, v in SYS_OPS.items()}
COND_NAMES    = {v: k for k, v in COND_CODES.items()}
BIT_NAMES     = {v: k for k, v in BIT_OPS.items()}
MOV_NAMES     = {v: k for k, v in MOV_OPS.items()}
WAIT_NAMES    = {v: k for k, v in WAIT_MODES.items()}
OUT_DST_NAMES = {v: k for k, v in OUT_DSTS.items()}
OUT_OP_NAMES  = {v: k for k, v in OUT_OPS.items()}
IN_SRC_NAMES  = {v: k for k, v in IN_SRCS.items()}
IN_OP_NAMES   = {v: k for k, v in IN_OPS.items()}
LINK_NAMES    = {v: k for k, v in LINK_OPS.items()}


def decode_cnt4(v: int) -> int:
    return (v & 0xF) or 16


def get_bits(val: int, lsb: int, width: int) -> int:
    return (val >> lsb) & ((1 << width) - 1)


def bit_reverse(val: int, width: int) -> int:
    out = 0
    for _ in range(width):
        out = (out << 1) | (val & 1)
        val >>= 1
    return out


def time_delta_signed(tcmp: int, now: int) -> int:
    """Wrap-safe signed 16-bit difference (tcmp - now)."""
    d = (tcmp - now) & MASK16
    return d - 0x10000 if (d & 0x8000) else d


def write_pin_field(orig: int, base: int, width: int, val: int) -> int:
    """Write `width` bits of `val` into 16-bit `orig` starting at `base` (mod 16)."""
    out = orig & MASK16
    for i in range(width):
        bit_pos = (base + i) & 0xF
        if (val >> i) & 1:
            out |= 1 << bit_pos
        else:
            out &= ~(1 << bit_pos)
    return out & MASK16


def read_pin_field(pins: int, base: int, width: int) -> int:
    out = 0
    for i in range(width):
        if (pins >> ((base + i) & 0xF)) & 1:
            out |= 1 << i
    return out


def crc32_step(crc: int, bit_in: int, poly: int) -> int:
    """One reflected bit step of the 32-bit programmable LFSR CRC."""
    fb = (crc ^ bit_in) & 1
    return ((crc >> 1) ^ (poly if fb else 0)) & MASK32


def decode_instr(word: int) -> tuple[str, int, int, dict[str, int]]:
    instr = unpack_instr(word)
    op = OPCODE_NAMES.get(instr["opcode"], "UNUSED")
    fields: dict[str, int] = {}
    if op != "UNUSED":
        for name, _msb, lsb, width in OPCODE_FIELDS[op]:
            fields[name] = get_bits(instr["operand"], lsb, width)
    return op, instr["delay"], instr["sideset"], fields


def alu_exec(fn: int, a: int, b: int, cin: int) -> tuple[int, int, int, int]:
    """Bit-exact reference matching hw/lib/alu.ml -> returns (y, z, cout, we)."""
    a &= MASK16
    b &= MASK16
    cin &= 1
    shift = b & 0xF

    y = 0
    cout = cin
    op = ALU_NAMES[fn]
    we = int(op not in ("CMP", "TST"))

    if op in ("ADD", "ADC"):
        full = a + b + (cin if op == "ADC" else 0)
        y, cout = full, full >> 16
    elif op in ("SUB", "SBC", "CMP"):
        full = a - b - (cin if op == "SBC" else 0)
        y, cout = full, int(full < 0)
    elif op in ("AND", "TST"):
        y = a & b
    elif op == "OR":
        y = a | b
    elif op == "XOR":
        y = a ^ b
    elif op == "SHL":
        y = a << shift
    elif op == "SHR":
        y = a >> shift
    elif op == "ASR":
        sig_a = a - 0x10000 if (a & 0x8000) else a
        y = sig_a >> shift
    elif op == "ROL":
        y = (a << shift) | (a >> (16 - shift))
    elif op == "ROR":
        y = (a >> shift) | (a << (16 - shift))
    elif op == "PAR":
        y = a.bit_count() & 1
    elif op == "BREV8":
        y = bit_reverse(a & 0xFF, 8)
    else:
        raise ValueError(f"Unknown ALU op: {op}")

    y &= MASK16
    return y, int(y == 0), cout, we


class Lane:
    def __init__(self, lane_id: int, sim: ChronIOISS) -> None:
        self.lane_id = lane_id
        self.sim = sim
        self.has_link = lane_id < NUM_LINK_LANES

        # Execution control
        self.enabled = False
        self.halted = False
        self.pc = 0
        self.delay = 0
        self.waiting = False
        self.wait_just_woke = False
        self.at_blocking = False
        self.tmo_rem = 0

        # GPRs (R0..R7, X=6, Y=7) & Status Flags
        self.regs = [0] * 8
        self.z = False
        self.c = False
        self.t = False
        self.late = False

        # Shift registers & FIFOs (8-deep on link Lanes 0..1, 4-deep on Lanes 2..3)
        self.fifo_depth = 8 if self.has_link else 4
        self.osr = 0
        self.osr_cnt = 16  # 16 => OSR empty
        self.isr = 0
        self.isr_cnt = 0   # 0 => ISR empty
        self.tx_fifo: deque[int] = deque()
        self.rx_fifo: deque[int] = deque()

        # Call stack (4-deep) & Zero-overhead LOOP
        self.call_stack: list[int] = []
        self.loop_active = False
        self.loop_start = 0
        self.loop_end = 0
        self.loop_rem = 0

        # Pin & Timing SFRs
        self.pin_out = 0
        self.pin_dir = 0
        self.tcmp = 0
        self.tstamp = 0
        self.tmo = 0
        self.tper = 0
        self.pincfg0 = 0
        self.pincfg1 = 0

        # Timed Port (.AT) & Watcher state
        self.pending_at: tuple[str, dict] | None = None
        self.wait_cfg: tuple[str, int, int, int, bool, bool] | None = None
        self.sync8_div = 0

        # Link & Line-codec state (active on Lanes 0..NUM_LINK_LANES-1)
        self.link_sfrs: dict[int, int] = {idx: 0 for idx in LINK_SFR_IDS}
        self.link_sfrs[SFRS["CRCL"]] = 0xFFFF
        self.link_sfrs[SFRS["CRCH"]] = 0xFFFF
        self.ser_busy = False
        self.crc_ok = False
        self.ser_cfg: dict | None = None
        self.tx_ones = 0
        self.rx_ones = 0
        self.tx_last_bit = 1
        self.rx_last_bit = 1
        self.tx_state = 1
        self.rx_prev = 1
        self.rx_p0 = 0
        self.tx_was_stuffed = False
        self.tx_lut = [0x30] * 4
        self.rx_lut = 0xAA
        self.stuff_stall = False

    # --- Pin Config & Link Helpers ---
    def _out_base(self) -> int:     return self.pincfg0 & 0xF
    def _in_base(self) -> int:      return (self.pincfg0 >> 4) & 0xF
    def _set_base(self) -> int:     return (self.pincfg0 >> 8) & 0xF
    def _sideset_base(self) -> int: return (self.pincfg0 >> 12) & 0xF
    def _out_cnt(self) -> int:      return self.pincfg1 & 0xF
    def _set_cnt(self) -> int:      return (self.pincfg1 >> 4) & 0xF
    def _ss_cnt(self) -> int:       return (self.pincfg1 >> 8) & 0x3
    def _ss_opt(self) -> bool:      return bool((self.pincfg1 >> 10) & 1)
    def _evt_sel(self) -> int:      return (self.pincfg1 >> 13) & 0x7

    def _link_val(self, name: str) -> int:
        return self.link_sfrs[SFRS[name]] if self.has_link else 0

    def _msb_first(self) -> bool:
        return self.has_link and bool((self._link_val("SERCFG") >> 2) & 1)

    def _is_ser_busy(self) -> bool:
        return self.has_link and (
            self.ser_busy
            or (self.pending_at is not None and self.pending_at[0] == "SER")
        )

    def _crc32_get(self) -> int:
        return ((self._link_val("CRCH") << 16) | self._link_val("CRCL")) & MASK32

    def _crc32_set(self, val: int) -> None:
        self.link_sfrs[SFRS["CRCL"]] = val & MASK16
        self.link_sfrs[SFRS["CRCH"]] = (val >> 16) & MASK16

    def _poly32(self) -> int:
        return ((self._link_val("POLYH") << 16) | self._link_val("POLYL")) & MASK32

    # --- SFR Dispatch ---
    def read_sfr(self, idx: int) -> int:
        if 0 <= idx < 8:
            return self.regs[idx]
        if idx in LINK_SFR_IDS:
            return self.link_sfrs[idx] if self.has_link else 0

        match SFR_NAMES.get(idx):
            case "OSR":     return self.osr
            case "ISR":     return self.isr
            case "PINS":    return self.sim.read_pins() & MASK16
            case "PINDIRS": return self.pin_dir
            case "TIME":    return self.sim.time & MASK16
            case "TCMP":    return self.tcmp
            case "TSTAMP":  return self.tstamp
            case "TMO":     return self.tmo
            case "TPER":    return self.tper
            case "EVT":     return self.sim.evt & 0xFF
            case "FIFO":    return self.tx_fifo.popleft() if self.tx_fifo else 0
            case "LANEID":  return self.lane_id
            case "PINCFG0": return self.pincfg0
            case "PINCFG1": return self.pincfg1
            case "STATUS":
                status = (
                    int(self.z)
                    | (int(self.c) << 1)
                    | (int(self.t) << 2)
                    | (int(self.late) << 3)
                    | ((len(self.tx_fifo) & 0xF) << 8)
                    | ((len(self.rx_fifo) & 0xF) << 12)
                )
                if self.has_link:
                    status |= (int(self._is_ser_busy()) << 4) | (int(self.crc_ok) << 5)
                return status
            case _:
                return 0

    def write_sfr(self, idx: int, val: int) -> None:
        val &= MASK16
        if 0 <= idx < 8:
            self.regs[idx] = val
            return
        if idx in LINK_SFR_IDS:
            if self.has_link:
                self.link_sfrs[idx] = val
            return

        match SFR_NAMES.get(idx):
            case "OSR":
                self.osr = val
                self.osr_cnt = 0
            case "ISR":
                self.isr = val
                self.isr_cnt = 0
            case "PINS":    self.pin_out = val
            case "PINDIRS": self.pin_dir = val
            case "TCMP":    self.tcmp = val
            case "TMO":     self.tmo = val
            case "TPER":    self.tper = val
            case "EVT":     self.sim.evt = val & 0xFF
            case "FIFO":
                if len(self.rx_fifo) < self.fifo_depth:
                    self.rx_fifo.append(val)
            case "PINCFG0": self.pincfg0 = val
            case "PINCFG1": self.pincfg1 = val

    # --- Shifter & Timed I/O Helpers ---
    def _pop_osr_bits(self, n: int) -> int:
        mask = (1 << n) - 1
        if self._msb_first():
            bits = (self.osr >> (16 - n)) & mask
            self.osr = (self.osr << n) & MASK16
        else:
            bits = self.osr & mask
            self.osr = (self.osr >> n) & MASK16
        self.osr_cnt = min(16, self.osr_cnt + n)
        return bits

    def _push_isr_bits(self, bits: int, n: int, autopush: bool = False) -> None:
        mask = (1 << n) - 1
        bits &= mask
        if self._msb_first():
            self.isr = ((self.isr << n) | bits) & MASK16
        else:
            self.isr = ((self.isr >> n) | (bits << (16 - n))) & MASK16
        self.isr_cnt = min(16, self.isr_cnt + n)
        if autopush and self.isr_cnt >= 16 and len(self.rx_fifo) < self.fifo_depth:
            if (self._link_val("LCCFG") >> 9) & 1 and self.has_link:
                crc = self._crc32_get()
                poly = self._poly32()
                cfg_n = self.ser_cfg["cfg_n"] if self.ser_cfg is not None else 16
                for i in range(cfg_n):
                    crc = crc32_step(crc, (self.isr >> i) & 1, poly)
                self._crc32_set(crc)
            self.rx_fifo.append(self.isr)
            self.isr = 0
            self.isr_cnt = 0

    def _apply_sideset(self, sideset: int) -> None:
        cnt = self._ss_cnt()
        if cnt == 0:
            return
        if self._ss_opt():
            if not (sideset & 0x4):
                return
            cnt = min(cnt, 2)
        self.pin_out = write_pin_field(self.pin_out, self._sideset_base(), cnt, sideset)

    def _drive_serial_line(self, line_bit: int) -> None:
        """Drive 1 serial bit onto out_base (or D+/D- pair when LCCFG.DIFF_EN=1)."""
        base = self._out_base()
        diff_en = bool((self._link_val("LCCFG") >> 7) & 1)
        if diff_en:
            self.pin_out = write_pin_field(self.pin_out, base, 2, (line_bit & 1) | ((line_bit ^ 1) << 1))
        else:
            self.pin_out = write_pin_field(self.pin_out, base, 1, line_bit & 1)

    def _fire_io(self, kind: str, p: dict) -> None:
        """Execute a concrete parallel I/O or .SER start action (now or at TCMP)."""
        if kind == "SET":
            width = self._set_cnt()
            if width > 0:
                base = self._set_base()
                if p["dir"]:
                    self.pin_dir = write_pin_field(self.pin_dir, base, width, p["imm8"])
                else:
                    self.pin_out = write_pin_field(self.pin_out, base, width, p["imm8"])
            else:
                shift = 8 if p["hi"] else 0
                mask = 0xFF << shift
                val = (p["imm8"] & 0xFF) << shift
                if p["dir"]:
                    self.pin_dir = (self.pin_dir & ~mask) | val
                else:
                    self.pin_out = (self.pin_out & ~mask) | val

        elif kind == "OUT":
            n = p["n"]
            bits = p["bits"]
            dst = p["dst"]
            if dst == "PINS":
                w = self._out_cnt() or n
                self.pin_out = write_pin_field(self.pin_out, self._out_base(), w, bits)
            elif dst == "PINDIRS":
                w = self._out_cnt() or n
                self.pin_dir = write_pin_field(self.pin_dir, self._out_base(), w, bits)
            elif dst == "ISR":
                self._push_isr_bits(bits, n, autopush=False)

        elif kind == "IN":
            n = p["n"]
            src = p["src"]
            if src == "PINS":
                bits = read_pin_field(self.sim.read_pins(), self._in_base(), n)
            elif src == "ONES":
                bits = (1 << n) - 1
            elif src == "OSR":
                bits = self._pop_osr_bits(n)
            elif src == "TSTAMP":
                bits = self.tstamp & ((1 << n) - 1)
            else:
                bits = 0
            if p["op"] == "INVERT":
                bits ^= (1 << n) - 1
            self._push_isr_bits(bits, n, autopush=(p["op"] == "AUTOPUSH"))

        elif kind == "XCHG":
            n = p["n"]
            out_bits = self._pop_osr_bits(n)
            in_bits = read_pin_field(self.sim.read_pins(), self._in_base(), n)
            w = self._out_cnt() or n
            self.pin_out = write_pin_field(self.pin_out, self._out_base(), w, out_bits)
            self._push_isr_bits(in_bits, n, autopush=False)

        elif kind == "SER":
            self._start_ser(p)

    def _schedule_at(self, kind: str, payload: dict, block: bool = False) -> bool:
        """Schedule .AT action or fire immediately if TIME >= TCMP. Returns stalled."""
        if self.pending_at is not None:
            return True
        delta = time_delta_signed(self.tcmp, self.sim.time)
        if delta <= 0:
            if delta < 0:
                self.late = True
            self._fire_io(kind, payload)
            self.tcmp = (self.tcmp + self.tper) & MASK16
            return False
        self.pending_at = (kind, payload)
        self.at_blocking = block
        return block

    # --- Line-codec Engine (Lanes 0..NUM_LINK_LANES-1) ---
    def _start_ser(self, p: dict) -> None:
        self.ser_busy = True
        self.tx_was_stuffed = False
        self.ser_cfg = {
            "kind": p["kind"],      # "OUT", "IN", or "XCHG"
            "rem": p["n"],
            "cfg_n": p["n"],
            "op": p["op"],
            "div_cnt": max(1, self._link_val("SERDIV")),
            "half": 0,
            "tx_hold": 0,
        }

    def _ser_step_bit(self, cfg: dict) -> None:
        lccfg = self._link_val("LCCFG")
        two_phase = bool(lccfg & 1)
        stuff_len = (lccfg >> 1) & 0x7
        stuff_en = stuff_len != 0
        stuff_same = bool((lccfg >> 6) & 1)
        do_tx = cfg["kind"] in ("OUT", "XCHG")
        do_rx = cfg["kind"] in ("IN", "XCHG")
        inv_op = cfg["op"] == "INVERT"

        bit_start = (not two_phase) or (cfg["half"] == 0)
        bit_end = (not two_phase) or (cfg["half"] == 1)

        tx_stuffed_now = do_tx and stuff_en and self.stuff_stall
        tx_bit_stuffed = self.tx_was_stuffed if two_phase else tx_stuffed_now

        raw_in = read_pin_field(self.sim.read_pins(), self._in_base(), 1)
        rx_active = do_rx and (not tx_bit_stuffed)
        rx_cur_p0 = self.rx_p0 if two_phase else raw_in
        rx_idx = ((self.rx_prev & 1) << 2) | ((rx_cur_p0 & 1) << 1) | (raw_in & 1)
        rx_b = ((self.rx_lut >> rx_idx) & 1) ^ (1 if inv_op else 0)
        rx_drop = stuff_en and (self.rx_ones >= stuff_len)

        if bit_start and do_tx:
            tx_stuffed_bit = (self.tx_last_bit ^ 1) if stuff_same else 0
            if tx_stuffed_now:
                tx_b = 0
                tx_sym_bit = tx_stuffed_bit
                next_tx_ones = 1 if stuff_same else 0
                next_stuff_stall = False
            else:
                if cfg["op"] == "AUTOPULL" and self.osr_cnt >= 16 and self.tx_fifo:
                    word = self.tx_fifo.popleft()
                    if (lccfg >> 9) & 1:
                        crc = self._crc32_get()
                        poly = self._poly32()
                        for i in range(cfg["cfg_n"]):
                            crc = crc32_step(crc, (word >> i) & 1, poly)
                        self._crc32_set(crc)
                    self.osr = word
                    self.osr_cnt = 0
                tx_b = self._pop_osr_bits(1) ^ (1 if inv_op else 0)
                tx_sym_bit = tx_b
                if stuff_same:
                    next_tx_ones = (self.tx_ones + 1) if tx_b == self.tx_last_bit else 1
                else:
                    next_tx_ones = (self.tx_ones + 1) if tx_b else 0
                next_stuff_stall = stuff_en and (next_tx_ones >= stuff_len)

            entry = (self.tx_lut[self.tx_state] >> (4 if tx_sym_bit else 0)) & 0xF
            tx_p0 = entry & 1
            tx_p1 = (entry >> 1) & 1
            self._drive_serial_line(tx_p0)
            self.tx_state = (entry >> 2) & 0x3
            cfg["tx_hold"] = tx_p1
            self.tx_was_stuffed = tx_stuffed_now
            self.tx_ones = next_tx_ones
            self.stuff_stall = next_stuff_stall
            self.tx_last_bit = tx_sym_bit
        elif two_phase and cfg["half"] == 1 and do_tx:
            self._drive_serial_line(cfg["tx_hold"])

        if two_phase and (cfg["half"] == 0) and do_rx:
            self.rx_p0 = raw_in

        if bit_end and rx_active:
            if not rx_drop:
                self._push_isr_bits(rx_b, 1, autopush=(cfg["op"] == "AUTOPUSH"))
            if rx_drop:
                self.rx_ones = 1 if stuff_same else 0
            elif stuff_same:
                self.rx_ones = (self.rx_ones + 1) if rx_b == self.rx_last_bit else 1
            else:
                self.rx_ones = (self.rx_ones + 1) if rx_b else 0
            self.rx_prev = raw_in
            self.rx_last_bit = rx_b

        if two_phase:
            cfg["half"] ^= 1

        payload_done = bit_end and (not tx_bit_stuffed) and ((not do_rx) or (not rx_drop))
        if payload_done:
            cfg["rem"] -= 1

        stream_en = bool((lccfg >> 8) & 1)
        tx_stream_cont = stream_en and cfg["op"] == "AUTOPULL" and do_tx and (not do_rx) and bool(self.tx_fifo)
        rx_stream_cont = stream_en and cfg["op"] == "AUTOPUSH" and do_rx and (not do_tx) and (len(self.rx_fifo) < self.fifo_depth)
        if cfg["rem"] <= 0:
            if tx_stream_cont or rx_stream_cont:
                cfg["rem"] = cfg["cfg_n"]
                cfg["div_cnt"] = max(1, self._link_val("SERDIV"))
            else:
                self.ser_busy = False
                self.ser_cfg = None
        else:
            cfg["div_cnt"] = max(1, self._link_val("SERDIV"))

    # --- Watcher Helpers ---
    def _wait_cond_met(self, mode: str, pol: int, src_a: int, src_b: int) -> bool:
        pins = self.sim.read_pins()
        prev = self.sim.prev_pins
        base = self._in_base()

        if mode == "PIN1":
            cur = (pins >> src_a) & 1
            prv = (prev >> src_a) & 1
            match pol & 3:
                case 0: return cur == 0
                case 1: return cur == 1
                case 2: return prv == 0 and cur == 1
                case 3: return prv == 1 and cur == 0

        elif mode == "PIN2":
            # {pin1(SCL/D-), pin0(SDA/D+)} anchored at in_base
            cur0, cur1 = (pins >> base) & 1, (pins >> ((base + 1) & 0xF)) & 1
            prv0 = (prev >> base) & 1
            match pol & 3:
                case 0: return cur1 == 1 and prv0 == 1 and cur0 == 0  # P1_HI_P0_FALL
                case 1: return cur1 == 1 and prv0 == 0 and cur0 == 1  # P1_HI_P0_RISE
                case 2: return cur0 == 0 and cur1 == 0                # BOTH_LOW
                case 3: return cur0 != cur1                           # DIFF

        elif mode == "SYNC8":
            return (self.isr & 0xFF) == (((src_b & 0xF) << 4) | (src_a & 0xF))

        elif mode == "INTERNAL":
            match src_a & 3:
                case 0: return time_delta_signed(self.tcmp, self.sim.time) <= 0
                case 1: return bool((self.sim.evt >> (src_b & 7)) & 1)
                case 2: return not self._is_ser_busy()
                case 3: return (len(self.tx_fifo) > 0) if (pol & 1) == 0 else (len(self.rx_fifo) < self.fifo_depth)
        return False

    def _on_wait_wake(self, mode: str, pol: int, src_a: int, src_b: int, sync_tcmp: bool) -> None:
        self.waiting = False
        self.t = False
        self.tstamp = self.sim.time & MASK16
        if mode == "INTERNAL" and (src_a & 3) == 1 and (pol & 1):
            self.sim.evt &= ~(1 << (src_b & 7))
        if sync_tcmp:
            self.tcmp = (self.tstamp + self.tper) & MASK16

    def tick_background(self) -> None:
        """Runs every system clock on ALL lanes (timed port, watcher, .SER)."""
        # 1. Pending .AT output/input
        if self.pending_at is not None:
            delta = time_delta_signed(self.tcmp, self.sim.time)
            if delta <= 0:
                if delta < 0:
                    self.late = True
                kind, payload = self.pending_at
                self.pending_at = None
                self._fire_io(kind, payload)
                self.tcmp = (self.tcmp + self.tper) & MASK16
                if self.at_blocking:
                    self.at_blocking = False
                    self.wait_just_woke = True

        # 2. Active .SER engine
        if self.has_link and self.ser_busy and self.ser_cfg is not None:
            cfg = self.ser_cfg
            sercfg = self._link_val("SERCFG")
            ext_clk = bool((sercfg >> 3) & 1)
            if ext_clk:
                clk_pin = (sercfg >> 4) & 0xF
                cur_c = (self.sim.read_pins() >> clk_pin) & 1
                prv_c = (self.sim.prev_pins >> clk_pin) & 1
                want_rise = ((sercfg ^ (sercfg >> 1)) & 1) == 0
                if (want_rise and prv_c == 0 and cur_c == 1) or (not want_rise and prv_c == 1 and cur_c == 0):
                    self._ser_step_bit(cfg)
            else:
                if cfg["div_cnt"] <= 1:
                    self._ser_step_bit(cfg)
                else:
                    dpll_en = bool((self._link_val("LCCFG") >> 4) & 1)
                    do_rx = cfg["kind"] in ("IN", "XCHG")
                    raw_in = (self.sim.read_pins() >> self._in_base()) & 1
                    prv_in = (self.sim.prev_pins >> self._in_base()) & 1
                    if dpll_en and do_rx and (raw_in != prv_in):
                        eff = max(1, self._link_val("SERDIV"))
                        cfg["div_cnt"] = max(1, eff >> 1)
                    else:
                        cfg["div_cnt"] -= 1

        # 3. Armed WAIT watcher
        if self.waiting and self.wait_cfg is not None:
            mode, pol, src_a, src_b, _tmo_en, sync_tcmp = self.wait_cfg
            if mode == "SYNC8":
                self.sync8_div -= 1
                if self.sync8_div <= 0:
                    bit = read_pin_field(self.sim.read_pins(), self._in_base(), 1)
                    self.isr = ((self.isr << 1) | bit) & MASK16
                    self.isr_cnt = min(16, self.isr_cnt + 1)
                    self.sync8_div = max(1, self._link_val("SERDIV"))
            if self._wait_cond_met(mode, pol, src_a, src_b):
                self._on_wait_wake(mode, pol, src_a, src_b, sync_tcmp)
                self.wait_cfg = None
                self.wait_just_woke = True

    # --- Condition & Opcode Execution ---
    def _eval_cond(self, cond: str, pin_sel: int) -> bool:
        match cond:
            case "ALWAYS":  return True
            case "Z":       return self.z
            case "NZ":      return not self.z
            case "C":       return self.c
            case "NC":      return not self.c
            case "X_DEC":
                nz = self.regs[6] != 0
                self.regs[6] = (self.regs[6] - 1) & MASK16
                return nz
            case "Y_DEC":
                nz = self.regs[7] != 0
                self.regs[7] = (self.regs[7] - 1) & MASK16
                return nz
            case "PIN":     return bool((self.sim.read_pins() >> pin_sel) & 1)
            case "NPIN":    return not bool((self.sim.read_pins() >> pin_sel) & 1)
            case "OSRE":    return self.osr_cnt >= 16
            case "RXF":     return len(self.rx_fifo) >= self.fifo_depth
            case "TXE":     return len(self.tx_fifo) == 0
            case "SERBUSY": return self._is_ser_busy()
            case "T":       return self.t
            case "EVT":     return bool(self.sim.evt & (1 << self._evt_sel()))
            case "CRCOK":   return self.crc_ok if self.has_link else False
            case _:         return False

    def _exec_op(self, op: str, f: dict[str, int]) -> tuple[bool, int | None]:
        match op:
            case "SYS":
                sub = SYS_NAMES.get(f["sub"], "NOP")
                arg = f["arg"]
                match sub:
                    case "HALT": self.halted = True
                    case "SIG":  self.sim.evt |= 1 << (arg & 7)
                    case "CLR":  self.sim.evt &= ~(1 << (arg & 7))
                    case "SYNC": self.tcmp = (self.sim.time + (arg or self.tper)) & MASK16
                    case "IRQ":  self.sim.irqs.append((self.sim.cycle, self.lane_id, arg))
                return False, None

            case "LDI":
                self.regs[f["rd"]] = f["imm16"] & MASK16
                return False, None

            case "ALU":
                a = self.regs[f["rs"]]
                b = f["rt_imm8"] if f["imm_en"] else self.regs[f["rt_imm8"] & 7]
                y, z, cout, we = alu_exec(f["fn"], a, b, int(self.c))
                self.z = bool(z)
                if f["fn"] in C_UPDATE_OPS:
                    self.c = bool(cout)
                if we == 1:
                    self.regs[f["rd"]] = y
                return False, None

            case "BIT":
                fn = BIT_NAMES[f["fn"]]
                val = self.regs[f["rs"]]
                mask = 1 << f["bit_idx"]
                match fn:
                    case "BSET": self.regs[f["rd"]] = (val | mask) & MASK16
                    case "BCLR": self.regs[f["rd"]] = (val & ~mask) & MASK16
                    case "BTGL": self.regs[f["rd"]] = (val ^ mask) & MASK16
                    case "BTST": self.z = (val & mask) == 0
                return False, None

            case "MOV":
                val = self.read_sfr(f["src"])
                match MOV_NAMES[f["op"]]:
                    case "INV":   val = ~val & MASK16
                    case "BREV":  val = bit_reverse(val, 16)
                    case "BSWAP": val = ((val & 0xFF) << 8) | ((val >> 8) & 0xFF)
                    case "NONE":  pass
                self.write_sfr(f["dst"], val)
                return False, None

            case "JMP":
                if self._eval_cond(COND_NAMES[f["cond"]], f["pin_sel"]):
                    return False, f["addr"]
                return False, None

            case "CALL":
                if len(self.call_stack) >= 4:
                    self.call_stack.pop(0)
                self.call_stack.append((self.pc + 1) & MASK10)
                return False, f["addr"]

            case "RET":
                return False, (self.call_stack.pop() if self.call_stack else 0)

            case "LOOP":
                iters = self.regs[6] if f["use_X"] else decode_cnt4(f["count"])
                self.loop_start = (self.pc + 1) & MASK10
                self.loop_end = (self.pc + decode_cnt4(f["len"])) & MASK10
                self.loop_rem = max(iters - 1, 0)
                self.loop_active = iters > 1
                return False, None

            case "PUSH":
                if f["iffull"] and self.isr_cnt < 16:
                    return False, None
                if f.get("other"):
                    dst = self.sim.lanes[f.get("dst_lane", 0) & 0x3]
                    if len(dst.tx_fifo) >= dst.fifo_depth:
                        return bool(f["blk"]), None
                    dst.tx_fifo.append(self.isr)
                else:
                    if len(self.rx_fifo) >= self.fifo_depth:
                        return bool(f["blk"]), None
                    self.rx_fifo.append(self.isr)
                self.isr = 0
                self.isr_cnt = 0
                return False, None

            case "PULL":
                if f["ifempty"] and self.osr_cnt < 16:
                    return False, None
                if not self.tx_fifo:
                    if f["blk"]:
                        return True, None
                    self.osr = self.regs[6]
                else:
                    self.osr = self.tx_fifo.popleft()
                self.osr_cnt = 0
                return False, None

            case "SET":
                payload = {"dir": bool(f["dir"]), "hi": bool(f["hi"]), "imm8": f["imm8"]}
                if f["at"]:
                    return self._schedule_at("SET", payload), None
                self._fire_io("SET", payload)
                return False, None

            case "OUT":
                n = decode_cnt4(f["cnt"])
                dst = OUT_DST_NAMES.get(f["dst"], "NULL")
                op_name = OUT_OP_NAMES.get(f["op"], "NORMAL")
                if f["at"] and self.pending_at is not None:
                    return True, None
                if f["ser"] and self.has_link:
                    if self._is_ser_busy():
                        return True, None
                    if op_name == "AUTOPULL" and self.osr_cnt >= 16:
                        if not self.tx_fifo:
                            return True, None
                        word = self.tx_fifo.popleft()
                        if (self._link_val("LCCFG") >> 9) & 1:
                            crc = self._crc32_get()
                            poly = self._poly32()
                            for i in range(n):
                                crc = crc32_step(crc, (word >> i) & 1, poly)
                            self._crc32_set(crc)
                        self.osr = word
                        self.osr_cnt = 0
                    payload = {"kind": "OUT", "n": n, "op": op_name}
                    if f["at"]:
                        return self._schedule_at("SER", payload), None
                    self._start_ser(payload)
                    return False, None

                if op_name == "AUTOPULL" and self.osr_cnt >= 16:
                    if not self.tx_fifo:
                        return True, None
                    self.osr = self.tx_fifo.popleft()
                    self.osr_cnt = 0

                bits = self._pop_osr_bits(n)
                if op_name == "INVERT":
                    bits ^= (1 << n) - 1

                if dst == "PC":
                    return False, bits & MASK10

                payload = {"n": n, "dst": dst, "bits": bits}
                if f["at"]:
                    return self._schedule_at("OUT", payload, block=False), None
                self._fire_io("OUT", payload)
                return False, None

            case "IN":
                n = decode_cnt4(f["cnt"])
                src = IN_SRC_NAMES.get(f["src"], "NULL")
                op_name = IN_OP_NAMES.get(f["op"], "NORMAL")
                if op_name == "AUTOPUSH" and self.isr_cnt >= 16 and len(self.rx_fifo) >= self.fifo_depth:
                    return True, None

                if f["ser"] and self.has_link:
                    if self._is_ser_busy():
                        return True, None
                    payload = {"kind": "IN", "n": n, "op": op_name}
                    if f["at"]:
                        return self._schedule_at("SER", payload), None
                    self._start_ser(payload)
                    return False, None

                payload = {"n": n, "src": src, "op": op_name}
                if f["at"]:
                    return self._schedule_at("IN", payload, block=True), None
                self._fire_io("IN", payload)
                return False, None

            case "XCHG":
                n = decode_cnt4(f["cnt"])
                if f["ser"] and self.has_link:
                    if self._is_ser_busy():
                        return True, None
                    payload = {"kind": "XCHG", "n": n, "op": "NORMAL"}
                    if f["at"]:
                        return self._schedule_at("SER", payload), None
                    self._start_ser(payload)
                    return False, None

                payload = {"n": n}
                if f["at"]:
                    return self._schedule_at("XCHG", payload, block=True), None
                self._fire_io("XCHG", payload)
                return False, None

            case "WAIT":
                mode = WAIT_NAMES.get(f["mode"], "UNUSED")
                if mode == "UNUSED":
                    return False, None  # mode 4..7 -> NOP
                pol, src_a, src_b = f["pol"], f["srcA"], f["srcB"]
                tmo_en, sync_tcmp = bool(f["tmo_en"]), bool(f["sync_tcmp"])
                if mode != "SYNC8" and self._wait_cond_met(mode, pol, src_a, src_b):
                    self._on_wait_wake(mode, pol, src_a, src_b, sync_tcmp)
                    return False, None
                self.waiting = True
                self.t = False
                self.tmo_rem = self.tmo
                self.sync8_div = max(1, self._link_val("SERDIV"))
                self.wait_cfg = (mode, pol, src_a, src_b, tmo_en, sync_tcmp)
                return True, None

            case "LINK":
                if not self.has_link:
                    return False, None
                fn = LINK_NAMES.get(f["fn"], "UNUSED")
                n = decode_cnt4(f["cnt"])
                poly = self._poly32()
                match fn:
                    case "CRC_RST":
                        if f["cnt"] & 1:
                            self._crc32_set(0)
                        elif (self._link_val("LCCFG") >> 5) & 1:
                            self._crc32_set(MASK32)
                        else:
                            self._crc32_set(0x0000FFFF)
                    case "CRC_REG":
                        crc = self._crc32_get()
                        val = self.regs[f["reg_sel"]]
                        for i in range(n):
                            crc = crc32_step(crc, (val >> i) & 1, poly)
                        self._crc32_set(crc)
                    case "CRC_OSR":
                        crc = self._crc32_get()
                        bits = self._pop_osr_bits(n)
                        for i in range(n):
                            crc = crc32_step(crc, (bits >> i) & 1, poly)
                        self._crc32_set(crc)
                    case "CRC_ISR":
                        crc = self._crc32_get()
                        for i in range(n):
                            crc = crc32_step(crc, (self.isr >> i) & 1, poly)
                        self._crc32_set(crc)
                    case "CRC_CHK":
                        if (self._link_val("LCCFG") >> 5) & 1:
                            expected = (self._link_val("CRCCHKH") << 16) | self._link_val("CRCCHKL")
                            ok = self._crc32_get() == expected
                        else:
                            ok = self._link_val("CRCL") == self._link_val("CRCCHKL")
                        self.crc_ok = ok
                        self.z = ok
                    case "STUFF_RST":
                        self.tx_ones = self.rx_ones = 0
                        self.tx_last_bit = self.rx_last_bit = 1
                        self.tx_state = 1
                        self.rx_prev = 1
                        self.tx_was_stuffed = False
                        self.stuff_stall = False
                    case "CDR_RST":
                        if (self._link_val("LCCFG") >> 8) & 1:
                            self.ser_busy = False
                            self.ser_cfg = None
                        elif self.ser_cfg is not None:
                            self.ser_cfg["div_cnt"] = max(1, self._link_val("SERDIV"))
                    case "LC_LUT":
                        slot = f["cnt"] & 7
                        if slot < 4:
                            self.tx_lut[slot] = f["imm8"] & 0xFF
                        elif slot == 4:
                            self.rx_lut = f["imm8"] & 0xFF
                return False, None

            case _:
                return False, None

    def _finish_instr(self, delay: int, sideset: int, target_pc: int | None) -> None:
        self._apply_sideset(sideset)
        self.delay = delay
        if target_pc is not None:
            self.pc = target_pc & MASK10
        elif self.loop_active and self.pc == self.loop_end and self.loop_rem > 0:
            self.loop_rem -= 1
            self.pc = self.loop_start
            if self.loop_rem == 0:
                self.loop_active = False
        else:
            self.pc = (self.pc + 1) & MASK10

    def step_slot(self, trace: bool = False) -> None:
        if not self.enabled or self.halted:
            return

        word = self.sim.imem[self.pc]
        op, delay, sideset, f = decode_instr(word)

        # Resume after background watcher or blocking .AT matched on a previous clock
        if self.wait_just_woke:
            self.wait_just_woke = False
            self._finish_instr(delay, sideset, None)
            return

        if self.at_blocking:
            return

        if self.waiting:
            if self.wait_cfg and self.wait_cfg[4]:  # tmo_en
                self.tmo_rem -= 1
                if self.tmo_rem <= 0:
                    self.waiting = False
                    self.wait_cfg = None
                    self.t = True
                    self._finish_instr(delay, sideset, None)
            return

        if self.delay > 0:
            self.delay -= 1
            return

        if trace:
            print(f"[C={self.sim.cycle:04d} L{self.lane_id}] PC={self.pc:03X} {op:<4} dly={delay} ss={sideset} {f}")

        stalled, target_pc = self._exec_op(op, f)
        if not stalled:
            self._finish_instr(delay, sideset, target_pc)


class ChronIOISS:
    def __init__(self) -> None:
        self.imem: list[int] = [0] * 1024
        self.lanes: list[Lane] = [Lane(i, self) for i in range(NUM_LANES)]
        self.cycle = 0
        self.time = 0
        self.evt = 0
        self.irqs: list[tuple[int, int, int]] = []

        self.ui_in = 0
        self.uio_in = 0
        self.prev_pins = 0

    # --- Program & Lane Control ---
    def load(self, words: list[int]) -> None:
        self.imem = [0] * 1024
        for i, w in enumerate(words[:1024]):
            self.imem[i] = w & MASK32

    def load_hex(self, path: str | Path) -> None:
        vals = [
            int(line.strip(), 16)
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.load(vals)

    def enable_lane(self, lane_id: int, start_pc: int = 0) -> None:
        lane = self.lanes[lane_id]
        lane.pc = start_pc & MASK10
        lane.enabled = True
        lane.halted = False

    def halt_lane(self, lane_id: int) -> None:
        self.lanes[lane_id].halted = True

    # --- Host FIFO & Pin API ---
    def push_tx(self, lane_id: int, word: int) -> bool:
        lane = self.lanes[lane_id]
        if len(lane.tx_fifo) >= lane.fifo_depth:
            return False
        lane.tx_fifo.append(word & MASK16)
        return True

    def pop_rx(self, lane_id: int) -> int | None:
        fifo = self.lanes[lane_id].rx_fifo
        return fifo.popleft() if fifo else None

    def set_inputs(self, ui_in: int = 0, uio_in: int = 0) -> None:
        self.ui_in = ui_in & 0xFF
        self.uio_in = uio_in & 0xFF

    def read_pins(self) -> int:
        return ((self.uio_in & 0xFF) << 8) | (self.ui_in & 0xFF)

    def get_outputs(self) -> tuple[int, int, int]:
        uo_out, uio_out, uio_oe = 0, 0, 0
        for lane in self.lanes:
            uo_out |= lane.pin_out & 0xFF
            b_val = (lane.pin_out >> 8) & 0xFF
            b_dir = lane.pin_dir & 0xFF
            b_od = (lane.pin_dir >> 8) & 0xFF
            eff_oe = b_dir & (~b_od | ~b_val) & 0xFF
            eff_out = b_val & ~b_od
            uio_out |= eff_out & eff_oe
            uio_oe |= eff_oe
        return uo_out & 0xFF, uio_out & 0xFF, uio_oe & 0xFF

    # --- Per-Clock Loop ---
    def step_cycle(self, trace: bool = False) -> None:
        for lane in self.lanes:
            lane.tick_background()
        self.lanes[self.cycle % NUM_LANES].step_slot(trace=trace)
        self.prev_pins = self.read_pins()
        self.cycle += 1
        self.time = self.cycle & MASK16

    def run(self, cycles: int, trace: bool = False) -> None:
        for _ in range(cycles):
            self.step_cycle(trace=trace)
