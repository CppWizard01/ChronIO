import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sw.asm import (
    alu, assemble, crc_rst, halt, in_, jump, label, lccfg, ldi, linecode, link,
    mov, nop, out, pull, push, repeat, set_pins, sig, sync, wait_evt, wait_pin,
    wait_ser, wait_time, xchg,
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


def test_protocol_3_unified_linecode_and_stuffing():
    """Verify unified TX/RX LUT line codes and programmable bit stuffing on ISS."""
    cases = [
        ("nrz",               False, 0, False, 0xA55A),
        ("nrzi",              False, 6, False, 0xA5FF),  # NRZI + 6-ones stuffing
        ("nrz",               False, 5, True,  0xF00F),  # 5-same-bit stuffing
        ("nrz",               False, 5, True,  0xFC1F),  # CAN post-stuff run boundary (5 zeros then 1s)
        ("manchester",        True,  0, False, 0xA55A),
        ("manchester_thomas", True,  0, False, 0x3CC3),
        ("biphase_m",         True,  0, False, 0xA55A),
        ("biphase_s",         True,  0, False, 0x5AA5),
        ("miller",            True,  0, False, 0x907E),
    ]
    for lc_name, two_phase, stuff_len, stuff_same, payload in cases:
        cfg_val = lccfg(two_phase=two_phase, stuff_len=stuff_len, stuff_same=stuff_same)
        tx_prog = [
            set_pins(1),
            ldi("R0", 8),
            mov("SERDIV", "R0"),
            ldi("R0", cfg_val),
            mov("LCCFG", "R0"),
            *linecode(lc_name),
            link("STUFF_RST"),
            pull(blk=True),
            wait_evt(1),
            sig(0),
            out("PINS", cnt=16, ser=True),
            wait_ser(),
            nop(delay=8),
            set_pins(1),
            halt(),
        ]
        rx_prog = [
            ldi("R0", 8),
            mov("SERDIV", "R0"),
            ldi("R0", cfg_val),
            mov("LCCFG", "R0"),
            *linecode(lc_name),
            link("STUFF_RST"),
            sig(1),
            wait_evt(0),
            nop(),  # 1 slot + 1 cycle after Lane 0 sig(0) -> samples bit center
            in_("PINS", cnt=16, ser=True),
            wait_ser(),
            push(blk=True),
            halt(),
        ]

        rx_off = len(assemble(tx_prog))
        sim = ChronIOISS()
        sim.load(assemble(tx_prog + rx_prog))
        assert sim.push_tx(0, payload)
        sim.enable_lane(0, start_pc=0)
        sim.enable_lane(1, start_pc=rx_off)

        sim.set_inputs(ui_in=1)
        wire_samples = []
        tx_done = False
        for _ in range(1000):
            cfg0 = sim.lanes[0].ser_cfg
            bit_tick = bool(sim.lanes[0].ser_busy and cfg0 is not None and cfg0["div_cnt"] <= 1)
            sim.step_cycle()
            uo, _, _ = sim.get_outputs()
            wire_bit = uo & 1
            sim.set_inputs(ui_in=wire_bit)
            if bit_tick:
                wire_samples.append(wire_bit)
            if sim.lanes[0].halted and sim.lanes[1].halted:
                tx_done = True
                break

        assert tx_done and sim.lanes[0].halted and sim.lanes[1].halted, f"timeout on {lc_name}"
        if stuff_same and stuff_len > 0:
            # No run of (stuff_len + 1) identical bits may ever appear on the wire
            bad_runs = ("0" * (stuff_len + 1), "1" * (stuff_len + 1))
            wire_str = "".join(str(b) for b in wire_samples)
            assert bad_runs[0] not in wire_str and bad_runs[1] not in wire_str, (
                f"stuff violation on {payload:#06x}: {wire_str}"
            )
        rx_val = sim.pop_rx(1)
        assert rx_val == payload, f"{lc_name}: expected {payload:#06x}, got {rx_val:#06x}"


def test_protocol_4_generic_crc_16_and_32():
    """Verify generic 16-bit and 32-bit CRC checks with firmware-loaded CRCCHKL/H."""
    # 1) 16-bit reflected CRC (poly 0x8408, init 0xFFFF from LCCFG.crc32=0)
    poly16 = 0x8408
    data16 = 0x1234
    crc = 0xFFFF
    for k in range(16):
        fb = (crc ^ (data16 >> k)) & 1
        crc = ((crc >> 1) ^ (poly16 if fb else 0)) & 0xFFFF

    prog16 = [
        ldi("R0", 0),
        mov("LCCFG", "R0"),          # crc32 = 0 -> 16-bit mode
        ldi("R0", poly16),
        mov("POLYL", "R0"),
        ldi("R0", 0),
        mov("POLYH", "R0"),
        ldi("R0", crc),
        mov("CRCCHKL", "R0"),
        crc_rst(),                   # crc32=0 -> expects 0x0000FFFF
        ldi("R1", data16),
        link("CRC_REG", reg_sel="R1", cnt=16),
        link("CRC_CHK"),
        mov("R2", "STATUS"),
        mov("ISR", "R2"),
        push(blk=True),
        halt(),
    ]
    sim16 = ChronIOISS()
    sim16.load(assemble(prog16))
    sim16.enable_lane(0, start_pc=0)
    sim16.run(200)
    st16 = sim16.pop_rx(0)
    assert st16 is not None and (st16 & 0x21) == 0x21  # CRCOK (bit5) & Z (bit0)

    # 2) 32-bit reflected CRC (IEEE 802.3 poly 0xEDB88320, residue 0xDEBB20E3 loaded in FW)
    poly32 = 0xEDB88320
    words = [0x1234, 0xABCD]
    c32 = 0xFFFFFFFF
    for w in words:
        for k in range(16):
            fb = (c32 ^ (w >> k)) & 1
            c32 = ((c32 >> 1) ^ (poly32 if fb else 0)) & 0xFFFFFFFF
    fcs = c32 ^ 0xFFFFFFFF

    prog32 = [
        ldi("R0", lccfg(crc32=True)),
        mov("LCCFG", "R0"),
        ldi("R0", poly32 & 0xFFFF),
        mov("POLYL", "R0"),
        ldi("R0", poly32 >> 16),
        mov("POLYH", "R0"),
        ldi("R0", 0x20E3),
        mov("CRCCHKL", "R0"),
        ldi("R0", 0xDEBB),
        mov("CRCCHKH", "R0"),
        crc_rst(),                   # crc32=1 -> expects 0xFFFFFFFF
        ldi("R1", words[0]),
        link("CRC_REG", reg_sel="R1", cnt=16),
        ldi("R1", words[1]),
        link("CRC_REG", reg_sel="R1", cnt=16),
        ldi("R1", fcs & 0xFFFF),
        link("CRC_REG", reg_sel="R1", cnt=16),
        ldi("R1", fcs >> 16),
        link("CRC_REG", reg_sel="R1", cnt=16),
        link("CRC_CHK"),
        mov("R2", "STATUS"),
        mov("ISR", "R2"),
        push(blk=True),
        halt(),
    ]
    sim32 = ChronIOISS()
    sim32.load(assemble(prog32))
    sim32.enable_lane(0, start_pc=0)
    sim32.run(300)
    st32 = sim32.pop_rx(0)
    assert st32 is not None and (st32 & 0x21) == 0x21


def test_protocol_5_at_and_ser_at_fixes():
    """Verify SERBUSY covers deferred .SER .AT and immediate IN/XCHG .AT execute properly."""
    # 1) Deferred OUT .SER .AT followed by wait_ser(): wait_ser() must stall until transfer completes
    ser_at_prog = [
        set_pins(1),
        ldi("R0", 4),
        mov("SERDIV", "R0"),
        ldi("R0", 0),
        mov("LCCFG", "R0"),
        mov("SERCFG", "R0"),
        *linecode("nrz"),
        ldi("R0", 0xA5),
        mov("OSR", "R0"),
        ldi("R0", 60),
        mov("TCMP", "R0"),
        out("PINS", cnt=8, ser=True, at=True),
        wait_ser(),
        mov("R1", "TIME"),
        mov("ISR", "R1"),
        push(blk=True),
        halt(),
    ]
    sim = ChronIOISS()
    sim.load(assemble(ser_at_prog))
    sim.enable_lane(0, start_pc=0)

    wire_bits = []
    for _ in range(400):
        cfg0 = sim.lanes[0].ser_cfg
        bit_tick = bool(sim.lanes[0].ser_busy and cfg0 is not None and cfg0["div_cnt"] <= 1)
        sim.step_cycle()
        if bit_tick:
            uo, _, _ = sim.get_outputs()
            wire_bits.append(uo & 1)
        if sim.lanes[0].halted:
            break

    assert sim.lanes[0].halted
    rx_time = sim.pop_rx(0)
    assert rx_time is not None and rx_time >= 60 + 8 * 4, f"wait_ser woke early at TIME={rx_time}"
    rx_word = sum((b << i) for i, b in enumerate(wire_bits))
    assert rx_word == 0xA5, f"Expected 0xA5, got {rx_word:#04x}"

    # 2) Immediate IN .AT & XCHG .AT (TIME >= TCMP, at_due == 1)
    imm_at_prog = [
        ldi("R0", 0),
        mov("TCMP", "R0"),
        ldi("R0", 0x3C),
        mov("OSR", "R0"),
        nop(delay=10),              # ensure TIME > TCMP
        xchg(cnt=8, at=True),       # immediate XCHG .AT: outputs 0x3C, captures ui_in=0x5A
        push(blk=True),
        in_("PINS", cnt=8, at=True),  # immediate IN .AT: captures ui_in=0x5A
        push(blk=True),
        halt(),
    ]
    sim2 = ChronIOISS()
    sim2.load(assemble(imm_at_prog))
    sim2.set_inputs(ui_in=0x5A)
    sim2.enable_lane(0, start_pc=0)
    sim2.run(200)
    assert sim2.lanes[0].halted
    uo, _, _ = sim2.get_outputs()
    assert (uo & 0xFF) == 0x3C
    assert sim2.pop_rx(0) == 0x5A00
    assert sim2.pop_rx(0) == 0x5A00
