import random
import sys
from collections import deque
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sw.chronio_isa import COND_CODES
from sw.chronio_iss import COND_NAMES, ChronIOISS

X_DEC = COND_CODES["X_DEC"]
Y_DEC = COND_CODES["Y_DEC"]


async def _check_branch(
    dut, label: str, *, is_jmp: int, cond: int, pin_sel: int, evt_sel: int,
    has_link: int, z: int, c: int, t: int, osre: int, rxf: int, txe: int,
    ser_busy: int, crc_ok: int, x: int, y: int, pins: int, evt: int,
) -> None:
    dut.is_jmp.value = is_jmp
    dut.cond.value = cond
    dut.pin_sel.value = pin_sel
    dut.evt_sel.value = evt_sel
    dut.has_link.value = has_link
    dut.z.value = z
    dut.c.value = c
    dut.t.value = t
    dut.osre.value = osre
    dut.rxf.value = rxf
    dut.txe.value = txe
    dut.ser_busy.value = ser_busy
    dut.crc_ok.value = crc_ok
    dut.x.value = x
    dut.y.value = y
    dut.pins.value = pins
    dut.evt.value = evt

    await Timer(1, unit="ns")

    sim = ChronIOISS()
    sim.set_inputs(ui_in=pins & 0xFF, uio_in=(pins >> 8) & 0xFF)
    sim.evt = evt
    lane = sim.lanes[0 if has_link else 2]
    lane.z = bool(z)
    lane.c = bool(c)
    lane.t = bool(t)
    lane.osr_cnt = 16 if osre else 0
    lane.rx_fifo = deque([0] * (4 if rxf else 0))
    lane.tx_fifo = deque([] if txe else [0])
    lane.ser_busy = bool(ser_busy)
    lane.crc_ok = bool(crc_ok)
    lane.regs[6] = x
    lane.regs[7] = y
    lane.pincfg1 = (evt_sel & 0x7) << 13

    cond_met = lane._eval_cond(COND_NAMES[cond], pin_sel)
    exp_taken = int(bool(is_jmp) and cond_met)
    exp_dec_x = int(bool(is_jmp) and cond == X_DEC)
    exp_dec_y = int(bool(is_jmp) and cond == Y_DEC)

    act_taken = int(dut.taken.value)
    act_decr_x = int(dut.decr_x.value)
    act_decr_y = int(dut.decr_y.value)

    assert (act_taken, act_decr_x, act_decr_y) == (exp_taken, exp_dec_x, exp_dec_y), (
        f"{label} cond={COND_NAMES[cond]} jmp={is_jmp} link={has_link} | "
        f"Expected {(exp_taken, exp_dec_x, exp_dec_y)}, got {(act_taken, act_decr_x, act_decr_y)}"
    )


@cocotb.test()
async def branch_tb(dut):
    for cond in range(16):
        for is_jmp in (0, 1):
            for has_link in (0, 1):
                for xy in (0, 1, 0xFFFF):
                    await _check_branch(
                        dut, "Sweep",
                        is_jmp=is_jmp, cond=cond, pin_sel=cond & 0xF, evt_sel=cond & 7,
                        has_link=has_link, z=1, c=1, t=1, osre=1, rxf=1, txe=1,
                        ser_busy=1, crc_ok=1, x=xy, y=xy, pins=0xA55A, evt=0x5A,
                    )

    for pin_sel in range(16):
        await _check_branch(
            dut, f"Pin {pin_sel}",
            is_jmp=1, cond=COND_CODES["PIN"], pin_sel=pin_sel, evt_sel=0,
            has_link=1, z=0, c=0, t=0, osre=0, rxf=0, txe=0,
            ser_busy=0, crc_ok=0, x=0, y=0, pins=1 << pin_sel, evt=0,
        )
    for evt_sel in range(8):
        await _check_branch(
            dut, f"Evt {evt_sel}",
            is_jmp=1, cond=COND_CODES["EVT"], pin_sel=0, evt_sel=evt_sel,
            has_link=1, z=0, c=0, t=0, osre=0, rxf=0, txe=0,
            ser_busy=0, crc_ok=0, x=0, y=0, pins=0, evt=1 << evt_sel,
        )

    rng = random.Random(0xB4A4C4)
    for i in range(2000):
        await _check_branch(
            dut, f"Rand {i}",
            is_jmp=rng.randint(0, 1),
            cond=rng.randint(0, 15),
            pin_sel=rng.randint(0, 15),
            evt_sel=rng.randint(0, 7),
            has_link=rng.randint(0, 1),
            z=rng.randint(0, 1),
            c=rng.randint(0, 1),
            t=rng.randint(0, 1),
            osre=rng.randint(0, 1),
            rxf=rng.randint(0, 1),
            txe=rng.randint(0, 1),
            ser_busy=rng.randint(0, 1),
            crc_ok=rng.randint(0, 1),
            x=rng.choice((0, 1, rng.randint(0, 0xFFFF))),
            y=rng.choice((0, 1, rng.randint(0, 0xFFFF))),
            pins=rng.randint(0, 0xFFFF),
            evt=rng.randint(0, 0xFF),
        )
