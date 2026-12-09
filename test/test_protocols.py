import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sw.asm import (
    alu, assemble, in_, jump, label, ldi, mov, nop, out, pull, push,
    repeat, set_pins, sync, wait_pin, wait_time,
)
from sw.chronio_iss import ChronIOISS


def test_protocol_1_uart_tx_rx():
    """Protocol 1: 8N1 UART TX (Lane 0) -> wire loopback -> UART RX (Lane 1)."""
    tper = 32  # clocks per bit (1.875 Mbaud @ 60 MHz)

    tx_prog = [
        set_pins(1),                         # idle TX line high
        ldi("R0", tper),
        mov("TPER", "R0"),
        label("tx_loop"),
        pull(blk=True),
        sync(16),                            # schedule start bit 16 clocks ahead
        set_pins(0, at=True),                # start bit
        repeat(8, [
            out("PINS", cnt=1, at=True),     # 8 data bits LSB-first
        ]),
        set_pins(1, at=True),                # stop bit
        wait_time(),                         # hold full stop bit before next byte
        jump("tx_loop"),
    ]

    rx_prog = [
        ldi("R0", tper),
        mov("TPER", "R0"),
        ldi("R1", tper // 2),
        label("rx_loop"),
        wait_pin(0, pol=3, sync_tcmp=True),  # falling start edge -> TCMP = TSTAMP + TPER
        mov("R0", "TCMP"),
        alu("ADD", "R0", "R0", "R1"),        # +TPER/2 -> sample at exact center of bit 0
        mov("TCMP", "R0"),
        repeat(8, [
            in_("PINS", cnt=1, at=True),     # shifts LSB-first into ISR[15:8]
        ]),
        mov("R2", "ISR"),
        alu("SHR", "R2", "R2", 8),
        mov("ISR", "R2"),
        push(blk=True),
        wait_pin(0, pol=1),                  # ensure stop bit high before next start detect
        jump("rx_loop"),
    ]

    rx_offset = len(assemble(tx_prog))
    sim = ChronIOISS()
    sim.load(assemble(tx_prog + rx_prog))
    sim.enable_lane(0, start_pc=0)
    sim.enable_lane(1, start_pc=rx_offset)

    tx_bytes = [0x55, 0xA3, 0x00, 0xFF]
    for b in tx_bytes:
        assert sim.push_tx(0, b)

    edges = []
    prev_tx = 1
    sim.set_inputs(ui_in=1)
    for _ in range(2000):
        sim.step_cycle()
        uo, _, _ = sim.get_outputs()
        tx_bit = uo & 1
        sim.set_inputs(ui_in=tx_bit)
        if tx_bit != prev_tx:
            edges.append((sim.cycle - 1, tx_bit))
            prev_tx = tx_bit
        if len(sim.lanes[1].rx_fifo) == len(tx_bytes):
            break

    rx_bytes = [sim.pop_rx(1) for _ in range(len(tx_bytes))]
    assert rx_bytes == tx_bytes
    assert not sim.lanes[0].late and not sim.lanes[1].late
    # First frame (0x55 = 01010101) toggles every single bit -> 10 edges spaced by exact TPER
    f0_t0 = edges[0][0]
    assert [t - f0_t0 for t, _ in edges[:10]] == [k * tper for k in range(10)]


class SpiTargetModel:
    """Behavioral SPI Mode 0 target (CPOL=0, CPHA=0): MOSI=uo[0], SCK=uo[1], CS_n=uo[2]."""

    def __init__(self, tx_bytes: list[int]) -> None:
        self.tx_queue = list(tx_bytes)
        self.rx_bytes: list[int] = []
        self.prev_cs = 0  # matches reset uo_out=0 until controller drives idle CS_n=1
        self.prev_sck = 0
        self.shift_in = 0
        self.shift_out = 0
        self.bit_idx = 0

    def tick(self, uo_out: int) -> int:
        mosi = uo_out & 1
        sck = (uo_out >> 1) & 1
        cs_n = (uo_out >> 2) & 1

        if self.prev_cs == 1 and cs_n == 0:
            self.shift_in = 0
            self.bit_idx = 0
            self.shift_out = self.tx_queue.pop(0) if self.tx_queue else 0
        elif cs_n == 0:
            if self.prev_sck == 0 and sck == 1:  # rising edge: sample MOSI
                self.shift_in = ((self.shift_in << 1) | mosi) & 0xFF
                self.bit_idx += 1
            elif self.prev_sck == 1 and sck == 0:  # falling edge: advance MISO
                self.shift_out = (self.shift_out << 1) & 0xFF
        elif self.prev_cs == 0 and cs_n == 1:
            if self.bit_idx == 8:
                self.rx_bytes.append(self.shift_in)

        self.prev_cs = cs_n
        self.prev_sck = sck
        return (self.shift_out >> 7) & 1 if cs_n == 0 else 0


def test_protocol_2_spi_mode0_full_duplex():
    """Protocol 2: SPI Mode 0 full-duplex controller (Lane 0) <-> Python SPI target."""
    # PINCFG0: sideset_base=1 (SCK=out[1], CS_n=out[2]), in_base=0 (MISO=in[0]), out_base=0 (MOSI=out[0])
    # PINCFG1: ss_opt=1 (bit10), ss_cnt=3 (bits[9:8] -> enable bit2, CS_n bit1, SCK bit0), out_cnt=1
    pincfg0 = (1 << 12) | (0 << 4) | 0
    pincfg1 = (1 << 10) | (3 << 8) | 1

    spi_prog = [
        set_pins(0b100),                 # drive CS_n=1, SCK=0 immediately before PINCFG
        ldi("R0", pincfg0),
        mov("PINCFG0", "R0"),
        ldi("R0", pincfg1),
        mov("PINCFG1", "R0"),
        ldi("R0", 0x0004),               # SERCFG[2] = 1 -> MSB_First
        mov("SERCFG", "R0"),
        nop(sideset=0b110),              # idle: CS_n=1, SCK=0
        label("spi_loop"),
        pull(blk=True),
        mov("R0", "OSR"),
        alu("SHL", "R0", "R0", 8),       # align byte into OSR[15:8] for MSB-first shift
        mov("OSR", "R0"),
        nop(sideset=0b100),              # assert CS_n=0, SCK=0
        repeat(8, [
            out("PINS", cnt=1, sideset=0b100),  # drive MOSI with SCK=0
            in_("PINS", cnt=1, sideset=0b101),  # sample MISO & raise SCK=1
        ]),
        nop(sideset=0b110),              # deassert CS_n=1, SCK=0
        push(blk=True),
        jump("spi_loop"),
    ]

    ctrl_tx = [0xA5, 0x3C, 0x91]
    targ_tx = [0x5A, 0xC3, 0x6E]

    sim = ChronIOISS()
    sim.load(assemble(spi_prog))
    for b in ctrl_tx:
        assert sim.push_tx(0, b)

    target = SpiTargetModel(targ_tx)
    sim.enable_lane(0, start_pc=0)

    for _ in range(600):
        sim.step_cycle()
        uo, _, _ = sim.get_outputs()
        miso = target.tick(uo)
        sim.set_inputs(ui_in=miso)
        if len(target.rx_bytes) == len(ctrl_tx) and len(sim.lanes[0].rx_fifo) == len(ctrl_tx):
            break

    ctrl_rx = [sim.pop_rx(0) for _ in range(len(targ_tx))]
    assert target.rx_bytes == ctrl_tx
    assert ctrl_rx == targ_tx
