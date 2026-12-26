"""Passive cycle-by-cycle monitor, SVA-style invariant checks, and functional coverage."""

from __future__ import annotations

from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence

from verification.chronio_driver import ChronIODriver
from verification.coverage import functional_cov as fcov
from verification.crv.interface import ChronIOInterface, Observation


class CoverageTracker:
    """Lightweight functional coverage hit counter (feeds `verification/coverage/`)."""

    def __init__(self) -> None:
        self.bins: Dict[str, Counter[str]] = {
            "alu_ops": Counter(),
            "bit_ops": Counter(),
            "mov_ops": Counter(),
            "conds": Counter(),
            "wait_modes": Counter(),
            "link_presets": Counter(),
            "host_cmds": Counter(),
            "corners": Counter(),
        }

    def hit(self, group: str, name: str, count: int = 1) -> None:
        self.bins[group][name] += count
        if group == "corners":
            fcov.record_corner(name)
            if name == "push_other":
                fcov.record_cross("push_other_x_host_spi")
            elif name == "nonlink_nop":
                fcov.record_cross("nonlink_x_ser_nop")
            elif name == "tmo_0":
                fcov.record_cross("wait_x_tmo0")
            elif name == "tmo_1":
                fcov.record_cross("wait_x_tmo1")
        elif group == "link_presets":
            if name == "manchester_crc32":
                fcov.record_cross("stream_x_crc_auto_x_manchester")
            elif name == "can_nrz_stuff":
                fcov.record_cross("stream_x_crc_auto_x_can5")
            elif name == "usb_nrzi_stuff":
                fcov.record_cross("stream_x_crc_auto_x_usb6")

    def summary(self) -> str:
        lines = ["=== CRV Functional Coverage Summary ==="]
        for group, counter in self.bins.items():
            items = ", ".join(f"{k}:{v}" for k, v in sorted(counter.items()))
            lines.append(f"  {group:<13s} ({len(counter):2d} bins): {items}")
        return "\n".join(lines)


class CrvMonitor:
    """Always-on runtime invariant checker and edge/IRQ observer."""

    def __init__(self, intf: ChronIOInterface, cov: Optional[CoverageTracker] = None) -> None:
        self.intf = intf
        self.cov = cov or CoverageTracker()
        self.obs = Observation()
        self._watch_bits: List[int] = []
        self._prev_bits: Dict[int, int] = {}
        self._od_mask: int = 0
        self._check_x: bool = True

    def arm(
        self,
        *,
        watch_uo_bits: Sequence[int] = (),
        od_mask: int = 0,
        check_x: bool = True,
    ) -> Observation:
        self.obs = Observation(edges={b: [] for b in watch_uo_bits})
        self._watch_bits = list(watch_uo_bits)
        self._prev_bits = {}
        self._od_mask = od_mask
        self._check_x = check_x
        return self.obs

    def __call__(self, c: ChronIODriver) -> None:
        self.obs.cycles_observed += 1

        if self._check_x:
            ok, bad = self.intf.outputs_resolvable()
            if not ok:
                if len(self.obs.x_violations) < 5:
                    self.obs.x_violations.append(f"cyc={c.cycle}: {', '.join(bad)}")
                return

        uo = self.intf.uo_out
        if (uo >> 1) & 1:
            self.obs.saw_irq = True

        if self._od_mask:
            bad_od = self.intf.uio_oe & self.intf.uio_out & self._od_mask
            if bad_od and len(self.obs.od_violations) < 5:
                self.obs.od_violations.append(
                    f"cyc={c.cycle}: od_drive1=0x{bad_od:02x} "
                    f"(oe=0x{self.intf.uio_oe:02x}, out=0x{self.intf.uio_out:02x})"
                )

        for b in self._watch_bits:
            val = (uo >> b) & 1
            prev = self._prev_bits.get(b)
            if prev is not None and val != prev:
                self.obs.edges[b].append(c.cycle)
            self._prev_bits[b] = val

    def assert_clean(self, context: str) -> None:
        assert not self.obs.x_violations, f"[{context}] X/Z violation: {self.obs.x_violations}"
        assert not self.obs.od_violations, f"[{context}] Open-drain drive-1 violation: {self.obs.od_violations}"

    def record_host_cmd(self, cmd: int) -> None:
        self.cov.hit("host_cmds", f"0x{cmd:02x}")

    def record_many(self, group: str, names: Iterable[str]) -> None:
        for n in names:
            self.cov.hit(group, n)
