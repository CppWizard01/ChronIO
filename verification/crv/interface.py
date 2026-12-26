from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


def _pin(name: str, writable: bool = False) -> property:
    """Expose dut.<name> as an int; writable pins are masked to 1 bit."""

    def get(self) -> int:
        return int(getattr(self.dut, name).value)

    def put(self, val: int) -> None:
        getattr(self.dut, name).value = val & 1

    return property(get, put if writable else None)


class ChronIOInterface:
    ena = _pin("ena", writable=True)
    rst_n = _pin("rst_n", writable=True)
    ui_in = _pin("ui_in")
    uo_out = _pin("uo_out")
    uio_in = _pin("uio_in")
    uio_out = _pin("uio_out")
    uio_oe = _pin("uio_oe")

    def __init__(self, dut) -> None:
        self.dut = dut

    def outputs_resolvable(self) -> Tuple[bool, List[str]]:
        values = {n: getattr(self.dut, n).value for n in ("uo_out", "uio_out", "uio_oe")}
        bad = [f"{n}={v!s}" for n, v in values.items() if not v.is_resolvable]
        return not bad, bad


# ==================== TRANSACTION DATACLASSES ====================

@dataclass
class Tx:
    """Common base for all transactions."""
    seed: int

@dataclass
class IssProgramTx(Tx):
    """Profiles 1 (Datapath/ISA) and 2 (Control Flow): bit-exact ISS comparison."""
    label: str
    lane: int
    words: List[int]
    lane_pc: int
    tx_inputs: List[int] = field(default_factory=list)
    n_expected_rx: int = 4
    max_cycles: int = 20_000

@dataclass
class TimingTx(Tx):
    """Profile 3: `.AT` scheduling and `WAIT`/`TMO` self-checking timing templates."""
    kind: str  # "at_safe", "at_late", "wait_pin1", "wait_pin2"
    lane: int
    words: List[int]
    lane_pc: int
    tper: int = 0
    expected_edges: int = 0
    expected_late: int = 0
    expected_tmo: int = 0
    pin_mode: str = ""
    pin_pol: int = 0
    tmo_limit: int = 0
    fire_early: bool = True
    stim_delay: int = 0
    sync_tcmp: bool = False
    od_mask: int = 0
    init_ui_hi: int = 0
    init_uio: int = 0


@dataclass
class LinkTx(Tx):
    """Profile 4: link co-processor loopback, standalone CRC, or non-link NOP check."""
    kind: str  # "loopback", "crc_reg", "nonlink_nop"
    preset: str
    words: List[int]
    lane_pcs: Dict[int, int]
    payload: List[int] = field(default_factory=list)
    expected_frame: List[int] = field(default_factory=list)
    check_crc_ok: bool = False
    serdiv: int = 0
    init_ui_hi: int = 0
    expected_crc: Optional[int] = None
    expected_nop_words: List[int] = field(default_factory=list)
    nonlink_lane: int = 2
    max_polls: int = 800
    poll_step: int = 24


@dataclass
class ConcurrencyTx(Tx):
    """Profile 5: 4-lane pipeline + simultaneous Host SPI IMEM/status stress."""
    words: List[int]
    lane_pcs: Dict[int, int]
    payload: List[int]
    expected_out: List[int]
    imem_addr: int
    imem_burst: List[int]
    evt_idx: int


@dataclass
class RecoveryTx(Tx):
    """Profile 6: isolated mid-byte CS_n abort and mid-run ena=0 async reset."""
    cmd_byte: int
    partial_bits: int
    ena_low_cycles: int
    sanity_words: List[int]
    sanity_expected: int
    toggle_words: List[int]
    toggle_pcs: Dict[int, int]


@dataclass
class Observation:
    """Captured monitor state for a single transaction."""
    edges: Dict[int, List[int]] = field(default_factory=dict)
    saw_irq: bool = False
    x_violations: List[str] = field(default_factory=list)
    od_violations: List[str] = field(default_factory=list)
    cycles_observed: int = 0