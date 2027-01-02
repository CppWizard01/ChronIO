"""CRV scoreboard comparing DUT outputs against ChronIOISS and self-checking profiles."""

from __future__ import annotations

from typing import Dict, List, Sequence

from sw.chronio_iss import ChronIOISS
from verification.coverage import functional_cov as fcov
from verification.random.interface import ConcurrencyTx, IssProgramTx, LinkTx, Observation, RecoveryTx, TimingTx

class CrvScoreboard:
    def check_vs_iss(self, tx: IssProgramTx, actual_rx: List[int]) -> None:
        iss = ChronIOISS()
        iss.load(tx.words)
        for w in tx.tx_inputs:
            iss.push_tx(tx.lane, w)
        iss.enable_lane(tx.lane, tx.lane_pc)

        for _ in range(tx.max_cycles):
            iss.step_cycle()
            if iss.lanes[tx.lane].halted:
                break

        ln = iss.lanes[tx.lane]
        assert ln.halted, f"[seed={tx.seed} {tx.label}] ISS watchdog hit (pc={ln.pc})"
        exp_rx: List[int] = []
        while ln.rx_fifo:
            exp_rx.append(iss.pop_rx(tx.lane))

        assert actual_rx == exp_rx, (
            f"[seed={tx.seed} {tx.label}] RTL vs ISS mismatch!\n"
            f"  RTL: {[hex(x) for x in actual_rx]}\n"
            f"  ISS: {[hex(x) for x in exp_rx]}"
        )
        if tx.call_depth >= 4:
            fcov.record_corner("call_depth_4")

    def check_timing(self, tx: TimingTx, status: int, obs: Observation) -> None:
        late = (status >> 3) & 1
        tmo_flag = (status >> 2) & 1

        if tx.kind == "at_safe":
            assert late == 0, f"[seed={tx.seed} at_safe L{tx.lane}] expected LATE=0, got status={status:#06x}"
            edges = obs.edges.get(2, [])
            assert len(edges) >= tx.expected_edges, (
                f"[seed={tx.seed} at_safe L{tx.lane}] expected >= {tx.expected_edges} edges, got {len(edges)}: {edges}"
            )
            deltas = [b - a for a, b in zip(edges[: tx.expected_edges], edges[1 : tx.expected_edges])]
            expected = [tx.tper] * (tx.expected_edges - 1)
            assert deltas == expected, (
                f"[seed={tx.seed} at_safe L{tx.lane}] edge deltas {deltas} != expected {expected}"
            )
            fcov.record_corner("late_0")
        elif tx.kind == "at_late":
            assert late == 1, f"[seed={tx.seed} at_late L{tx.lane}] expected LATE=1, got status={status:#06x}"
            fcov.record_corner("late_1")
        else:
            assert tmo_flag == tx.expected_tmo, (
                f"[seed={tx.seed} {tx.kind} pol={tx.pin_pol} early={tx.fire_early}] "
                f"expected T={tx.expected_tmo}, got T={tmo_flag} (status={status:#06x})"
            )
            fcov.record_corner("tmo_0" if tx.expected_tmo == 0 else "tmo_1")
            fcov.record_cross("wait_x_tmo0" if tx.expected_tmo == 0 else "wait_x_tmo1")

    def check_link(self, tx: LinkTx, actual_rx: List[int]) -> None:
        if tx.kind == "crc_reg":
            lo, hi = actual_rx
            got = ((hi << 16) | lo) & 0xFFFFFFFF
            assert got == tx.expected_crc, (
                f"[seed={tx.seed} crc_reg] got={got:#010x} != expected={tx.expected_crc:#010x}"
            )
        elif tx.kind == "nonlink_nop":
            assert actual_rx == tx.expected_nop_words, (
                f"[seed={tx.seed} {tx.preset}] got={[hex(x) for x in actual_rx]} "
                f"!= expected={[hex(x) for x in tx.expected_nop_words]}"
            )
            fcov.record_corner("nonlink_nop")
            fcov.record_cross("nonlink_x_ser_nop")
        else:
            if tx.check_crc_ok:
                *frame, status = actual_rx
                assert frame == tx.expected_frame, (
                    f"[seed={tx.seed} {tx.preset} div={tx.serdiv}] "
                    f"frame={[hex(x) for x in frame]} != expected={[hex(x) for x in tx.expected_frame]}"
                )
                assert (status >> 5) & 1, (
                    f"[seed={tx.seed} {tx.preset} div={tx.serdiv}] CRCOK=0 (status={status:#06x})"
                )
            else:
                assert actual_rx == tx.expected_frame, (
                    f"[seed={tx.seed} {tx.preset} div={tx.serdiv}] "
                    f"frame={[hex(x) for x in actual_rx]} != expected={[hex(x) for x in tx.expected_frame]}"
                )
            if tx.preset == "manchester_crc32":
                fcov.record_cross("stream_x_crc_auto_x_manchester")
            elif tx.preset == "can_nrz_stuff":
                fcov.record_cross("stream_x_crc_auto_x_can5")
            elif tx.preset == "usb_nrzi_stuff":
                fcov.record_cross("stream_x_crc_auto_x_usb6")

    def check_concurrency(
        self,
        tx: ConcurrencyTx,
        actual_rx: List[int],
        readback_imem: Sequence[int],
        obs: Observation,
    ) -> None:
        assert actual_rx == tx.expected_out, (
            f"[seed={tx.seed} concurrency] "
            f"RX={[hex(x) for x in actual_rx]} != expected={[hex(x) for x in tx.expected_out]}"
        )
        assert list(readback_imem) == tx.imem_burst, (
            f"[seed={tx.seed} concurrency] IMEM readback mismatch at addr={tx.imem_addr}"
        )
        assert obs.saw_irq, f"[seed={tx.seed} concurrency] expected host_irq (uo[1]) to assert"
        fcov.record_cross("push_other_x_host_spi")

    def check_recovery(
        self,
        tx: RecoveryTx,
        got_id: bytes,
        sanity_rx: List[int],
        obs: Observation,
    ) -> None:
        assert got_id == b"ChronIO\x00", f"[seed={tx.seed} recovery] READ_ID mismatch: {got_id!r}"
        assert sanity_rx == [tx.sanity_expected], (
            f"[seed={tx.seed} recovery] sanity got={[hex(x) for x in sanity_rx]} "
            f"!= expected={[hex(tx.sanity_expected)]}"
        )
        assert not obs.x_violations, f"[seed={tx.seed} recovery] X/Z after recovery: {obs.x_violations}"
        fcov.record_corner("cs_abort")
        fcov.record_corner("ena_reset")
