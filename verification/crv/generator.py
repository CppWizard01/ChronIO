"""Seeded constrained-random `.chio` program & stimulus generators for all 6 CRV profiles.

Zero raw `sw.asm` usage:
- Profiles 1-2 dynamically emit human-readable `.chio` source and assemble via `sw.chio.assemble_chio`.
- Profiles 3-6 load and parameterize standalone `.chio` files from `verification/crv/programs/`.
"""

from __future__ import annotations

import random
import re
import zlib
from pathlib import Path
from typing import Dict, List, Optional

from sw.chio import CompiledProgram, assemble_chio
from sw.chronio_isa import ALU_OPS, BIT_OPS, MOV_OPS
from sw.chronio_iss import crc32_step
from verification.crv.interface import (
    ConcurrencyTx,
    IssProgramTx,
    LinkTx,
    RecoveryTx,
    TimingTx,
)
from verification.crv.monitor import CoverageTracker

PROGRAMS_DIR = Path(__file__).resolve().parent / "programs"

CORNER_VALUES = (
    0x0000, 0x0001, 0x007F, 0x0080, 0x00FF,
    0x5555, 0xAAAA, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF,
)
ALL_ALU = tuple(ALU_OPS)
ALL_BIT = tuple(BIT_OPS)
ALL_MOV = tuple(MOV_OPS)
TWO_REG_ALU = ("PAR", "BREV8")
FLAG_ONLY_ALU = ("CMP", "TST")
SHIFT_COUNTS = (1, 2, 4, 7, 8, 12, 15, 16)

ETH_POLY = 0xEDB88320
USB_POLY = 0xA001
CAN_POLY = 0x4599

PIN1_POL_NAMES = ("low", "high", "rise", "fall")
PIN2_POL_NAMES = ("p1hi_p0fall", "p1hi_p0rise")

# (condition, lines that set it up before the jump)
COND_SETUPS = (
    ("ALWAYS", ()),
    ("Z", ("    cmp R1, R1",)),
    ("NZ", ("    ldi R4, 1", "    tst R4, R4")),
    ("C", ("    ldi R4, 1", "    cmp R4, 5")),
    ("NC", ("    ldi R4, 9", "    cmp R4, 5")),
    ("TXE", ()),
    ("RXF", ()),
    ("SERBUSY", ()),
    ("T", ()),
    ("EVT", ("    sig 0",)),
)


def _crc_ref(words: List[int], cnt: int, poly: int, init: int) -> int:
    crc = init
    for w in words:
        for i in range(cnt):
            crc = crc32_step(crc, (w >> i) & 1, poly)
    return crc & 0xFFFFFFFF


def _push(reg: str) -> List[str]:
    return [f"    mov ISR, {reg}", "    push"]


def _source(
    name: str,
    consts: Optional[Dict[str, object]] = None,
    first: Optional[Dict[str, str]] = None,
    every: Optional[Dict[str, str]] = None,
) -> str:
    """Load a template and patch it. Any pattern that is missing raises.

    consts: new values for `.const NAME` lines, whatever their default is.
    first / every: text replacements (first occurrence / all occurrences).
    """
    path = PROGRAMS_DIR / name
    src = path.read_text(encoding="utf-8")
    for key, value in (consts or {}).items():
        src, n = re.subn(rf"(\.const[ \t]+{key}[ \t]+)\S+", rf"\g<1>{value}", src, count=1)
        if not n:
            raise ValueError(f".const {key} not found in {path}")
    for subs, count in ((first, 1), (every, -1)):
        for old, new in (subs or {}).items():
            if old not in src:
                raise ValueError(f"pattern {old!r} not found in {path}")
            src = src.replace(old, new, count)
    return src


def _assemble(name: str, src: str) -> CompiledProgram:
    return assemble_chio(src, filename=str(PROGRAMS_DIR / name))


def _load(name: str, consts=None, first=None, every=None) -> CompiledProgram:
    return _assemble(name, _source(name, consts, first, every))


class CrvGenerator:
    """Deterministic seeded `.chio` generator for all 6 ChronIO CRV profiles."""

    def __init__(self, seed: int, cov: CoverageTracker | None = None) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.cov = cov

    def _hit(self, group: str, name: str) -> None:
        if self.cov is not None:
            self.cov.hit(group, name)

    def rand_val(self) -> int:
        if self.rng.random() < 0.5:
            return self.rng.choice(CORNER_VALUES)
        return self.rng.randrange(0, 0x10000)

    def _dly(self, hi: int = 4) -> str:
        """Random ` [n]` delay suffix, empty when there is no delay."""
        d = self.rng.randint(0, hi) if self.rng.random() < 0.45 else 0
        return f" [{d}]" if d else ""

    def _reg(self) -> str:
        return f"R{self.rng.randrange(8)}"

    def _rhs(self) -> str:
        if self.rng.random() < 0.45:
            return f"{self.rng.randrange(256):#04x}"
        return self._reg()

    def _iss_tx(self, label: str, lane: int, lines: List[str], max_cycles: int) -> IssProgramTx:
        prog = assemble_chio("\n".join(lines), filename=f"{label}.chio")
        return IssProgramTx(
            seed=self.seed,
            label=label,
            lane=lane,
            words=prog.words,
            lane_pc=prog.lane_pcs[lane],
            n_expected_rx=4,
            max_cycles=max_cycles,
        )

    # ==================== PROFILE 1: DATAPATH / ISA (.chio) ====================

    def gen_datapath(self, idx: int) -> IssProgramTx:
        """Emit straight-line random ALU / BIT / MOV / shift `.chio` program."""
        lane = idx % 4
        lines = [
            f"// CRV Profile 1: datapath seed={self.seed} lane={lane}",
            f".lane {lane}",
        ]
        lines += [f"    ldi R{r}, {self.rand_val():#06x}" for r in range(8)]

        if lane < 2:
            msb_first = self.rng.randint(0, 1)
            lines += [
                "    .set SERDIV = 4",
                f"    ldi R0, {msb_first << 2}",
                "    mov SERCFG, R0",
                f"    ldi R0, {self.rand_val():#06x}",
            ]

        # Every ALU op once in random order, then 18 random extras.
        ops = list(ALL_ALU)
        self.rng.shuffle(ops)
        ops += [self.rng.choice(ALL_ALU) for _ in range(18)]
        for op in ops:
            rd, rs, dly = self._reg(), self._reg(), self._dly(3)
            if op in TWO_REG_ALU:
                args = f"{rd}, {rs}"
            elif op in FLAG_ONLY_ALU:
                args = f"{rs}, {self._rhs()}"
            else:
                args = f"{rd}, {rs}, {self._rhs()}"
            lines.append(f"    {op.lower()} {args}{dly}")
            self._hit("alu_ops", op)

        for fn in ALL_BIT:
            rd, rs = self._reg(), self._reg()
            bit, dly = self.rng.randrange(16), self._dly(2)
            args = f"{rs}, {bit}" if fn == "BTST" else f"{rd}, {rs}, {bit}"
            lines.append(f"    {fn.lower()} {args}{dly}")
            self._hit("bit_ops", fn)

        for fn in ALL_MOV:
            rd, rs, dly = self._reg(), self._reg(), self._dly(2)
            mnem = "mov" if fn == "NONE" else f"mov.{fn.lower()}"
            lines.append(f"    {mnem} {rd}, {rs}{dly}")
            self._hit("mov_ops", fn)

        # Shift engine operations (also exercises the out.inv isr Bug #1 fix).
        cnt1 = self.rng.choice(SHIFT_COUNTS)
        cnt2 = self.rng.choice(SHIFT_COUNTS)
        in_mnem = "in.inv" if self.rng.random() < 0.35 else "in"
        out_mnem = "out.inv" if self.rng.random() < 0.35 else "out"
        lines += [
            f"    ldi R4, {self.rand_val():#06x}",
            "    mov OSR, R4",
            "    ldi R5, 0",
            "    mov ISR, R5",
            f"    {in_mnem} osr, {cnt1}",
            f"    {out_mnem} isr, {cnt2}",
            f"    in ones, {self.rng.choice((1, 4, 8, 16))}",
            "    mov R3, ISR",
            "    xor R0, R0, R3",
            "    add R0, R0, R4",
            "    xor R1, R1, R5",
            "    add R1, R1, R6",
            "    xor R2, R2, R7",
            "    mov R7, STATUS",
            "    and R7, R7, 0x03",
        ]
        for reg in ("R0", "R1", "R2", "R7"):
            lines += _push(reg)
        lines.append("    halt")

        return self._iss_tx(f"datapath_L{lane}_s{self.seed}", lane, lines, 6_000)

    # ==================== PROFILE 2: CONTROL FLOW (.chio) ====================

    def gen_control_flow(self, idx: int) -> IssProgramTx:
        """Emit randomized CALL depth 1..4, LOOP/repeat X, JMPs, X/Y_DEC `.chio` program."""
        lane = idx % 4
        depth = 4 if idx % 3 == 0 else self.rng.randint(1, 4)
        if depth == 4:
            self._hit("corners", "call_depth_4")

        rep_cnt = self.rng.randint(1, 10)
        repx_cnt = self.rng.randint(1, 8)
        x_loop = self.rng.randint(1, 5)
        y_loop = self.rng.randint(1, 5)

        lines = [
            f"// CRV Profile 2: control_flow seed={self.seed} lane={lane} depth={depth}",
            f".lane {lane}",
        ]
        lines += [f"    ldi R{r}, {self.rand_val():#06x}" for r in range(3)]
        lines += [
            "    ldi R3, 0",
            f"    call sub_1{self._dly(4)}",
            "    add R0, R0, 0x13",
            f"    repeat {rep_cnt} {{",
        ]
        for _ in range(self.rng.randint(2, 5)):
            op = self.rng.choice(("ADD", "XOR", "ROL", "ROR", "SUB"))
            imm = self.rng.randint(1, 15 if op in ("ROL", "ROR") else 97)
            lines.append(f"        {op.lower()} R0, R0, {imm}")
        lines.append("    }")

        lines += [
            f"    ldi X, {repx_cnt}",
            "    repeat X {",
            "        add R1, R1, R0",
            "        xor R0, R0, 0x3C",
            "    }",
        ]
        self._hit("corners", "loop_x")

        # Locked X/Y (R6/R7) backward-JMP loops
        lines += [
            f"    ldi X, {x_loop}",
            "loop_x:",
            f"    add R2, R2, 0x21{self._dly(3)}",
            "    rol R2, R2, 3",
            "    jmp.x_dec loop_x",
            f"    ldi Y, {y_loop}",
            "loop_y:",
            "    xor R3, R3, R2",
            "    add R3, R3, 7",
            "    jmp.y_dec loop_y",
        ]
        self._hit("conds", "X_DEC")
        self._hit("conds", "Y_DEC")

        for cond, setup in COND_SETUPS:
            lines += [
                *setup,
                f"    jmp.{cond.lower()} skip_{cond}{self._dly(2)}",
                "    add R0, R0, 0x5A",
                f"    jmp done_{cond}",
                f"skip_{cond}:",
                "    xor R0, R0, 0xA5",
                f"done_{cond}:",
            ]
            self._hit("conds", cond)

        lines += [
            "    clr 0",
            "    out null, 16",
            "    jmp.osre skip_osre",
            "    add R0, R0, 0x11",
            "skip_osre:",
        ]
        self._hit("conds", "OSRE")

        if lane < 2:
            lines += [
                "    crc.rst.zero",
                "    ldi R4, 0",
                "    mov CRCCHKL, R4",
                "    mov CRCCHKH, R4",
                "    crc.chk",
                "    jmp.crcok skip_crcok",
                "    add R0, R0, 0x77",
                "skip_crcok:",
            ]
            self._hit("conds", "CRCOK")

        for reg in ("R0", "R1", "R2", "R3"):
            lines += _push(reg)
        lines.append("    halt")

        for d in range(1, depth + 1):
            lines += [f"sub_{d}:", f"    add R0, R0, {0x10 * d + 3}"]
            if d < depth:
                lines += [f"    call sub_{d + 1}{self._dly(2)}", f"    rol R0, R0, {d}"]
            else:
                lines.append("    xor R0, R0, 0x55")
            lines.append(f"    ret{self._dly(2)}")

        return self._iss_tx(f"ctrl_L{lane}_d{depth}_s{self.seed}", lane, lines, 10_000)

    # ==================== PROFILE 3: .AT TIMING & WAIT/TMO (.chio) ====================

    def gen_timing(self, idx: int) -> TimingTx:
        roll = idx % 10
        if roll < 5:
            return self._gen_at_safe(idx)
        if roll < 7:
            return self._gen_at_late(idx)
        return self._gen_wait(idx, two_pins=roll == 9)

    def _timing_tx(self, kind: str, lane: int, prog: CompiledProgram, **extra) -> TimingTx:
        return TimingTx(
            seed=self.seed, kind=kind, lane=lane,
            words=prog.words, lane_pc=prog.lane_pcs[lane], **extra,
        )

    def _gen_at_safe(self, idx: int) -> TimingTx:
        lane = idx % 4
        tper = self.rng.randint(12, 48)
        sync_off = self.rng.randint(16, 48)
        pairs = self.rng.randint(3, 5)
        prog = _load(
            "at_safe.chio",
            consts={"TPER": tper, "SYNC_OFF": sync_off, "PAIRS": pairs},
            first={".lane 0": f".lane {lane}"},
        )
        self._hit("corners", "late_0")
        return self._timing_tx("at_safe", lane, prog, tper=tper, expected_edges=pairs * 2)

    def _gen_at_late(self, idx: int) -> TimingTx:
        lane = idx % 4
        tper = self.rng.choice((1, 2, 3))
        prog = _load("at_late.chio", consts={"TPER": tper}, first={".lane 0": f".lane {lane}"})
        self._hit("corners", "late_1")
        return self._timing_tx("at_late", lane, prog, tper=tper, expected_late=1)

    def _gen_wait(self, idx: int, two_pins: bool) -> TimingTx:
        lane = idx % 4
        pol = idx % (2 if two_pins else 4)
        tmo_limit = self.rng.randint(40, 100)
        fire_early = self.rng.random() < 0.5
        sync = not two_pins and self.rng.random() < 0.5
        stim_delay = self.rng.randint(12, tmo_limit * 2) if fire_early else tmo_limit * 6

        if two_pins:
            kind, mode, file = "wait_pin2", "PIN2", "wait_pin2.chio"
            old = "wait.tmo pin2 p1hi_p0fall"
            new = f"wait.tmo pin2 {PIN2_POL_NAMES[pol]}"
            idle = {"init_uio": 0b11 if pol == 0 else 0b10}
        else:
            kind, mode, file = "wait_pin1", "PIN1", "wait_pin1.chio"
            old = "wait.tmo rise pin(RX)"
            new = f"{'wait.tmo.sync' if sync else 'wait.tmo'} {PIN1_POL_NAMES[pol]} pin(RX)"
            idle = {"init_ui_hi": (1 << 3) if pol in (0, 3) else 0}

        prog = _load(file, consts={"TMO_LIM": tmo_limit}, first={".lane 0": f".lane {lane}", old: new})
        self._hit("wait_modes", f"{mode}_{pol}")
        self._hit("corners", "tmo_0" if fire_early else "tmo_1")
        return self._timing_tx(
            kind, lane, prog,
            expected_tmo=int(not fire_early),
            pin_mode=mode, pin_pol=pol, tmo_limit=tmo_limit,
            fire_early=fire_early, stim_delay=stim_delay, sync_tcmp=sync,
            **idle,
        )

    # ==================== PROFILE 4: LINK CO-PROCESSOR (.chio) ====================

    def gen_link(self, idx: int) -> LinkTx:
        mod = idx % 8
        if mod == 1:
            return self._gen_link_usb_nrzi()
        if mod == 2:
            return self._gen_link_can_nrz()
        if mod == 3:
            return self._gen_link_biphase_miller()
        if mod == 4:
            return self._gen_link_freestyle()
        if mod == 5:
            return self._gen_crc_reg_check()
        if mod == 6:
            return self._gen_nonlink_nop(lane=self.rng.choice((2, 3)))
        return self._gen_link_manchester_crc32()  # mod 0 and 7

    def _loopback(
        self, preset: str, prog: CompiledProgram, serdiv: int,
        payload: List[int], frame: List[int], poll_step: int, **extra,
    ) -> LinkTx:
        self._hit("link_presets", preset)
        return LinkTx(
            seed=self.seed, kind="loopback", preset=preset,
            words=prog.words, lane_pcs={i: prog.lane_pcs[i] for i in (0, 1)},
            payload=payload, expected_frame=frame, serdiv=serdiv,
            max_polls=900, poll_step=poll_step, **extra,
        )

    def _gen_link_manchester_crc32(self) -> LinkTx:
        serdiv = self.rng.randint(3, 8)
        data = [self.rand_val() for _ in range(self.rng.choice((2, 3, 4)))]
        fcs = zlib.crc32(b"".join(w.to_bytes(2, "little") for w in data))
        frame = data + [fcs & 0xFFFF, fcs >> 16]
        prog = _load("link_manchester_crc32.chio", consts={"DIV": serdiv, "N_FRAME": len(frame)})
        return self._loopback(
            "manchester_crc32", prog, serdiv, frame, frame,
            max(16, serdiv * 4), check_crc_ok=True,
        )

    def _gen_link_usb_nrzi(self) -> LinkTx:
        serdiv = self.rng.randint(8, 24)
        word = self.rng.choice((0xFFFF, 0xA5FF, 0x7FFF, self.rand_val()))
        fcs = ~_crc_ref([word], 16, USB_POLY, 0xFFFF) & 0xFFFF
        prog = _load("link_usb_nrzi.chio", consts={"DIV": serdiv})
        return self._loopback(
            "usb_nrzi_stuff", prog, serdiv, [word], [0xC380, word, fcs],  # 0xC380 = SYNC + PID
            max(20, serdiv * 2), check_crc_ok=True, init_ui_hi=1 << 3,
        )

    def _gen_link_can_nrz(self) -> LinkTx:
        serdiv = self.rng.randint(12, 32)
        word = self.rng.choice((0xFC1F, 0x0000, 0xFFFF, self.rand_val()))
        crc = _crc_ref([word], 16, CAN_POLY, 0xFFFF)
        prog = _load("link_can_nrz.chio", consts={"DIV": serdiv})
        return self._loopback(
            "can_nrz_stuff", prog, serdiv, [word], [word, crc],
            max(20, serdiv * 2), check_crc_ok=True, init_ui_hi=1 << 3,
        )

    def _stream(self, preset: str, linecode: str, serdiv: int, two_phase: bool = True) -> LinkTx:
        """Loopback built from link_stream.chio with the given line code."""
        data = [self.rand_val(), self.rand_val()]
        every = {".linecode biphase_m": f".linecode {linecode}"}
        if not two_phase:
            every[".lccfg two_phase stream"] = ".lccfg stream"
        prog = _load("link_stream.chio", consts={"DIV": serdiv, "N_WORDS": len(data)}, every=every)
        return self._loopback(
            preset, prog, serdiv, data, data, max(16, serdiv * 4), check_crc_ok=False,
        )

    def _gen_link_biphase_miller(self) -> LinkTx:
        code = self.rng.choice(("biphase_m", "biphase_s", "miller"))
        return self._stream(code, code, self.rng.randint(4, 10))

    def _gen_link_freestyle(self) -> LinkTx:
        code = self.rng.choice(("nrz", "nrz_inv", "manchester_thomas"))
        return self._stream(
            f"freestyle_{code}", code, self.rng.randint(4, 12),
            two_phase=code == "manchester_thomas",
        )

    def _gen_crc_reg_check(self) -> LinkTx:
        poly = self.rng.choice((ETH_POLY, USB_POLY, CAN_POLY, self.rng.getrandbits(32)))
        zero_init = self.rng.random() < 0.35
        cnt = self.rng.choice((1, 4, 8, 12, 16))
        data = [self.rand_val() for _ in range(self.rng.randint(2, 4))]
        expected = _crc_ref(data, cnt, poly, 0 if zero_init else 0xFFFFFFFF)

        src = _source(
            "crc_reg.chio",
            consts={"POLY_LO": f"{poly & 0xFFFF:#06x}", "POLY_HI": f"{poly >> 16:#06x}"},
            first={"crc.rst": "crc.rst.zero"} if zero_init else None,
        )
        feeds = "\n".join(f"    ldi R1, {w:#06x}\n    crc.reg R1, {cnt}" for w in data)
        start = src.index("    // FEEDS_START")
        end_marker = "    // FEEDS_END"
        end = src.index(end_marker) + len(end_marker)
        prog = _assemble("crc_reg.chio", src[:start] + feeds + src[end:])

        self._hit("link_presets", "crc_reg")
        return LinkTx(
            seed=self.seed, kind="crc_reg", preset="crc_reg",
            words=prog.words, lane_pcs={0: prog.lane_pcs[0]},
            expected_crc=expected,
        )

    def _gen_nonlink_nop(self, lane: int) -> LinkTx:
        a, b = self.rand_val(), self.rand_val()
        prog = _load(
            "nonlink_nop.chio",
            consts={"VAL_A": f"{a:#06x}", "VAL_B": f"{b:#06x}"},
            first={".lane 2": f".lane {lane}"},
        )
        self._hit("corners", "nonlink_nop")
        return LinkTx(
            seed=self.seed, kind="nonlink_nop", preset=f"nonlink_nop_L{lane}",
            words=prog.words, lane_pcs={lane: prog.lane_pcs[lane]},
            expected_nop_words=[a ^ b], nonlink_lane=lane,
        )

    # ==================== PROFILE 5: 4-LANE CONCURRENCY & HOST SPI (.chio) ====================

    def gen_concurrency(self) -> ConcurrencyTx:
        n = self.rng.randint(2, 4)
        payload = [self.rand_val() for _ in range(n)]
        k0 = self.rand_val() & 0xFF
        k1 = self.rand_val() & 0xFF
        evt_idx = self.rng.randrange(8)

        def transform(w: int) -> int:
            v = ((w ^ k0) + k1) & 0xFFFF
            return ~((v << 8) | (v >> 8)) & 0xFFFF  # byte swap, then invert

        prog = _load("concurrency_4lane.chio", consts={
            "COUNT": n, "K0": f"{k0:#04x}", "K1": f"{k1:#04x}", "EVT_ID": evt_idx,
        })
        imem_addr = self.rng.randint(512, 900)
        imem_burst = [self.rng.getrandbits(32) for _ in range(self.rng.randint(2, 6))]
        self._hit("corners", "push_other")
        return ConcurrencyTx(
            seed=self.seed,
            words=prog.words,
            lane_pcs={i: prog.lane_pcs[i] for i in range(4)},
            payload=payload,
            expected_out=[transform(w) for w in payload],
            imem_addr=imem_addr,
            imem_burst=imem_burst,
            evt_idx=evt_idx,
        )

    # ==================== PROFILE 6: PROTOCOL RECOVERY (.chio) ====================

    def gen_recovery(self) -> RecoveryTx:
        cmd_byte = self.rng.randint(0, 6)
        partial_bits = self.rng.randint(1, 7)
        ena_low_cycles = self.rng.randint(4, 20)
        val = self.rand_val()
        toggle = _load("recovery_toggle.chio")
        sanity = _load("recovery_sanity.chio", consts={"VAL": f"{val:#06x}"})
        self._hit("corners", "cs_abort")
        self._hit("corners", "ena_reset")
        return RecoveryTx(
            seed=self.seed,
            cmd_byte=cmd_byte,
            partial_bits=partial_bits,
            ena_low_cycles=ena_low_cycles,
            sanity_words=sanity.words,
            sanity_expected=((val & 0xFF) << 8) | (val >> 8),
            toggle_words=toggle.words,
            toggle_pcs={i: toggle.lane_pcs[i] for i in range(4)},
        )