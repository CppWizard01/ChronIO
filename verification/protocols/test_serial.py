"""Serial, bus, and memory protocol tests."""

from __future__ import annotations

import re

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver
from verification.protocols.bfm import (
    I2cOpenDrainBus,
    SpiSlave,
    loopback_hook,
)
from verification.protocols.decoders import (
    I3cTargetBfm,
    Iso7816CardBfm,
    QspiFlashBfm,
    decode_i3c_sdr,
    decode_iso7816,
    decode_qspi,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_i2c,
    golden_read_id,
    golden_spi,
    golden_uart,
    golden_usart,
)
from verification.protocols.sigrok import (
    CLK_HZ,
    SERIAL_DIR,
    bit,
    capture_fixed,
    capture_pins,
    get_bit,
    make_uart_extractor,
    pack,
    pack_bus,
    parse_hex_bytes,
    pop_done,
    run_sigrok,
    setup_proto,
    start_target_then_controller,
)
async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=SERIAL_DIR, **reset_kw)

async def setup_proto_pool(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=SERIAL_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=SERIAL_DIR, check_frozen=True, **reset_kw)

async def setup_proto_ext_frozen(dut, filename: str, *, replace=None, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=SERIAL_DIR, check_frozen=True, replace=replace, **reset_kw)

async def capture_fixed_ext(chip, prog, extract, *, step: int, n_samples: int, per_cycle_hook=None, check_done: bool = True):
    return await capture_fixed(
        chip, prog, extract, step=step, n_samples=n_samples,
        per_cycle_hook=per_cycle_hook, drive_after_hook=True,
        check_done=check_done, pop_token=False,
    )

@cocotb.test()
async def test_read_id(dut):
    exp = golden_read_id()

    chip = ChronIODriver(dut)
    await chip.reset()
    actual = {"id": await chip.read_id()}

    compare_and_report(dut._log, "READ_ID", exp, actual, f"id={actual['id']!r}")

async def _run_uart_test(dut, name: str, tper: int, tx_bytes: list[int]):
    exp = golden_uart(tx_bytes, tper)

    chip, prog = await setup_proto(
        dut, 
        "uart.chio",
        prog_dir=SERIAL_DIR,
        replace=(".const TPER 521", f".const TPER {tper}"), 
        ui_hi=1 << 3
    )

    await chip.push_tx_many(0, tx_bytes)

    edges: list[int] = []  # cycle number of each TX edge
    prev = None            # None = not recording yet

    def track_edges(c: ChronIODriver, level: int) -> None:
        nonlocal prev
        if prev is None or level == prev:
            return
        if edges or level == 0:  # first edge must be the falling start bit
            edges.append(c.cycle)
        prev = level

    with chip.with_hook(loopback_hook(observer=track_edges)):
        await chip.start_lanes(prog, 1)
        await chip.tick(48)
        prev = get_bit(chip.uo_out, 2)  # start recording
        await chip.start_lanes(prog, 0)
        received = await chip.pop_rx_many(
            1, len(tx_bytes), max_polls=600, step=max(32, tper // 4), label="uart byte"
        )

    offsets = [e - edges[0] for e in edges[:10]] if len(edges) >= 10 else []
    actual = {"rx": received, "edge_offsets": offsets}

    compare_and_report(
        dut._log, name, exp, actual,
        f"TPER={tper} ({CLK_HZ / tper / 1e3:.1f} kbaud), bytes={[hex(b) for b in received]}",
    )

@cocotb.test()
async def test_uart_115200(dut):
    await _run_uart_test(dut, "UART 115200", 521, [0x55, 0xA3])

@cocotb.test()
async def test_sigrok_uart_115200(dut):
    with capture_pins(make_uart_extractor(), pre=[1] * 1042, post=[1] * 1042) as cap:
        await test_uart_115200.func(dut)
    got = parse_hex_bytes(run_sigrok(cap, 1, "uart:tx=0:baudrate=115200", ["uart=tx-data"]), "uart")
    assert got == [0x55, 0xA3], f"UART 115200 sigrok mismatch: {got}"
    dut._log.info(f"[PASS] sigrok UART 115200              | decoded={[f'{x:02X}' for x in got]}")

@cocotb.test()
async def test_uart_1mbaud(dut):
    await _run_uart_test(dut, "UART 1 Mbaud", 60, [0x55, 0xA3, 0x00, 0xFF])

@cocotb.test()
async def test_sigrok_uart_1mbaud(dut):
    with capture_pins(make_uart_extractor(), pre=[1] * 120, post=[1] * 120) as cap:
        await test_uart_1mbaud.func(dut)
    got = parse_hex_bytes(run_sigrok(cap, 1, "uart:tx=0:baudrate=1000000", ["uart=tx-data"]), "uart")
    assert got == [0x55, 0xA3, 0x00, 0xFF], f"UART 1 Mbaud sigrok mismatch: {got}"
    dut._log.info(f"[PASS] sigrok UART 1 Mbaud             | decoded={[f'{x:02X}' for x in got]}")

@cocotb.test()
@cocotb.parametrize(mode=[0, 1, 2, 3])
async def test_spi_ctrl_and_target(dut, mode: int):
    ctrl_tx = [0xA5, 0x3C]
    targ_tx = [0x5A, 0xC3]
    exp = golden_spi(ctrl_tx, targ_tx, mode)

    chip, prog = await setup_proto(dut, f"spi{mode}.chio", prog_dir=SERIAL_DIR)
    await chip.push_tx_many(0, ctrl_tx)
    spi_target = SpiSlave(targ_tx, mode=mode)

    def drive_inputs(c: ChronIODriver) -> None:
        miso = spi_target.step(c)
        mosi, sck, cs_n = (get_bit(c.uo_out, n) for n in (2, 3, 4))
        c.ext_ui = miso | (mosi << 4) | (sck << 5) | (cs_n << 6)

    with chip.with_hook(drive_inputs):
        await start_target_then_controller(chip, prog)
        ctrl_rx = await chip.pop_rx_many(0, len(targ_tx), label=f"spi m{mode} ctrl rx")
        tgt_rx = await chip.pop_rx_many(1, len(ctrl_tx), label=f"spi m{mode} tgt rx")

    actual = {
        "bfm_rx": spi_target.rx,
        "ctrl_rx": ctrl_rx,
        "tgt_rx": tgt_rx,
        "idle_sck": spi_target.cs_fall_sck,
        "first_edge_rising": spi_target.first_edge_rising,
        "sample_edge_rising": spi_target.sample_edge_rising,
        "sample_phase": spi_target.sample_phase,
    }
    compare_and_report(
        dut._log, f"SPI Mode {mode}", exp, actual,
        f"ctrl_rx={[hex(b) for b in ctrl_rx]}, tgt_rx={[hex(b) for b in tgt_rx]}",
    )

@cocotb.test()
@cocotb.parametrize(mode=[0, 1, 2, 3])
async def test_sigrok_spi_modes(dut, mode: int):
    cpol, cpha = (mode >> 1) & 1, mode & 1
    idle = pack(cpol, 0, 0, 1)
    with capture_pins(
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2), bit(c.ext_ui, 3), bit(c.uo_out, 4)),
        pre=[idle] * 32,
        post=[idle] * 32,
    ) as cap:
        await test_spi_ctrl_and_target.test_template.func(dut, mode)
    dec = f"spi:clk=0:mosi=1:miso=2:cs=3:cpol={cpol}:cpha={cpha}"
    mosi = parse_hex_bytes(run_sigrok(cap, 4, dec, ["spi=mosi-data"]), "spi")
    miso = parse_hex_bytes(run_sigrok(cap, 4, dec, ["spi=miso-data"]), "spi")
    assert mosi == [0xA5, 0x3C] and miso == [0x5A, 0xC3], f"SPI{mode} mosi={mosi} miso={miso}"
    dut._log.info(f"[PASS] sigrok SPI Mode {mode:<15} | MOSI=['A5', '3C'] MISO=['5A', 'C3']")

async def _run_i2c_test(dut, name: str, tper: int, tx_bytes: list[int]):
    exp = golden_i2c(tx_bytes, tper)

    chip, prog = await setup_proto(
        dut, "i2c.chio", prog_dir=SERIAL_DIR, replace=(".const TPER 50", f".const TPER {tper}"), uio=0b11
    )
    await chip.push_tx_many(0, tx_bytes)

    i2c_bus = I2cOpenDrainBus()

    with chip.with_hook(i2c_bus):
        await start_target_then_controller(chip, prog)
        ack_words = await chip.pop_rx_many(
            0, len(tx_bytes), max_polls=600, step=tper, label="i2c ACK"
        )
        tgt_rx = await chip.pop_rx_many(
            1, len(tx_bytes), max_polls=200, step=tper, label="i2c target byte"
        )

    rises = i2c_bus.scl_rises[:8]  # 8 rising edges give 7 periods
    periods = [b - a for a, b in zip(rises, rises[1:])] if len(rises) == 8 else []
    actual = {"tgt_rx": tgt_rx, "acks": [w & 1 for w in ack_words], "scl_periods": periods}

    compare_and_report(
        dut._log, name, exp, actual,
        f"SCL={CLK_HZ / (3 * tper) / 1e3:.1f} kHz, periods={periods[:1]} clks, "
        f"rx={[hex(b) for b in tgt_rx]}",
    )

@cocotb.test()
async def test_i2c_400khz_ctrl_and_target(dut):
    await _run_i2c_test(dut, "I2C 400 kHz", 50, [0xA0, 0x55, 0x3C])

@cocotb.test()
async def test_sigrok_i2c_400khz(dut):
    with capture_pins(
        lambda c: pack(bit(c.ext_uio, 1), bit(c.ext_uio, 0)),
        pre=[pack(1, 1)] * 64,
        post=[pack(1, 1)] * 64,
    ) as cap:
        await test_i2c_400khz_ctrl_and_target.func(dut)
    out = run_sigrok(cap, 2, "i2c:scl=0:sda=1:address_format=unshifted")
    assert "Start" in out and "Stop" in out and "ACK" in out, f"I2C framing:\n{out}"
    for b in (0xA0, 0x55, 0x3C):
        assert f"{b:02X}" in out.upper(), f"I2C missing 0x{b:02X}:\n{out}"
    dut._log.info("[PASS] sigrok I2C 400 kHz              | Start/Stop/ACK + ['A0', '55', '3C']")

@cocotb.test()
async def test_i2c_100khz_ctrl_and_target(dut):
    await _run_i2c_test(dut, "I2C 100 kHz", 200, [0xA0, 0x55])

@cocotb.test()
async def test_usart(dut):
    tx_bytes = [0x55, 0xA3, 0x0F]
    exp = golden_usart(tx_bytes)

    chip, prog = await setup_proto_extra(dut, "usart.chio", ui_hi=1 << 3)
    await chip.push_tx_many(0, tx_bytes)

    def wire(c: ChronIODriver) -> None:
        tx, xck = get_bit(c.uo_out, 2), get_bit(c.uo_out, 3)
        c.ext_ui = (tx << 3) | (xck << 4)

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 1)
        await chip.tick(16)
        await chip.start_lanes(prog, 0)
        received = await chip.pop_rx_many(1, len(tx_bytes), label="usart byte")

    actual = {"rx": received}
    compare_and_report(dut._log, "USART (Sync UART)", exp, actual, f"rx={[hex(b) for b in received]}")

@cocotb.test()
async def test_qspi(dut):
    flash_bytes = bytes([0xDE, 0xAD, 0xBE, 0xEF])
    chip, prog = await setup_proto_ext(dut, "qspi.chio", uio=0xF)
    await chip.push_tx_many(0, [0xEB00, 0x1234, 0x5600])
    flash = QspiFlashBfm(flash_bytes)

    def hook(c: ChronIODriver) -> None:
        cs_n = bit(c.uo_out, 4)
        sck = bit(c.uo_out, 3)
        nib = flash.step(cs_n, sck, c.uio_out, c.uio_oe)
        # Merge master-driven bits and flash-driven Hi-Z bits on uio[3:0]
        oe = c.uio_oe & 0xF
        c.ext_uio = (c.uio_out & oe) | (nib & (~oe & 0xF))

    cap = await capture_fixed_ext(
        chip, prog, lambda c: (bit(c.uo_out, 4), bit(c.uo_out, 3), c.ext_uio & 0xF),
        step=1, n_samples=3_500, per_cycle_hook=hook,
    )
    rx_hi = await chip.pop_rx(0)
    rx_lo = await chip.pop_rx(0)
    await pop_done(chip)
    dec = decode_qspi(cap)
    assert dec["cmd"] == 0xEB and dec["addr"] == 0x123456 and dec["mode"] == 0x00, f"QSPI wire mismatch: {dec}"
    assert dec["data"] == flash_bytes, f"QSPI wire data mismatch: {dec}"
    assert rx_hi == 0xDEAD and rx_lo == 0xBEEF, f"QSPI RX FIFO mismatch: {rx_hi:#06x} {rx_lo:#06x}"
    dut._log.info(f"[PASS] ext qspi                   | cmd=0xEB addr=0x123456 rx=0x{rx_hi:04X}{rx_lo:04X}")

@cocotb.test()
async def test_i3c_sdr(dut):
    b0, b1 = 0xA5, 0x3C
    chip, prog = await setup_proto_ext(dut, "i3c_sdr.chio", uio=0b11)
    await chip.push_tx_many(0, [b0, b1])
    tgt = I3cTargetBfm(dyn_addr=0x12)

    def hook(c: ChronIODriver) -> None:
        oe = c.uio_oe & 0b11
        sda_low = bool((oe & 1) and not (c.uio_out & 1))
        scl_low = bool((oe & 2) and not (c.uio_out & 2))
        c.ext_uio = tgt.step(scl_low, sda_low)

    cap = await capture_fixed_ext(
        chip, prog, lambda c: ((c.ext_uio >> 1) & 1, c.ext_uio & 1, c.uio_oe & 0b11),
        step=1, n_samples=7_500, per_cycle_hook=hook,
    )
    acks = await chip.pop_rx(0)
    await pop_done(chip)
    assert acks == 0, f"I3C expected both ACKs=0, got {acks:#x}"
    dec = decode_i3c_sdr(cap)
    assert dec["bcast"] == 0xFC and dec["dyn_addr_w"] == 0x24 and dec["data"] == [b0, b1], (
        f"I3C decode mismatch: {dec}"
    )
    assert dec["pp_period"] < dec["od_period"] // 3, (
        f"I3C expected >3x SCL speedup: OD={dec['od_period']} PP={dec['pp_period']}"
    )
    dut._log.info(
        f"[PASS] ext i3c_sdr                | OD={dec['od_period']}clk -> PP={dec['pp_period']}clk "
        f"data=[{b0:02X},{b1:02X}] + odd T-bits"
    )

@cocotb.test()
async def test_iso7816(dut):
    cmd = [0x00, 0xA4]
    reply = [0x90, 0x00]
    card = Iso7816CardBfm(reply, etu_clks=16)
    chip, prog = await setup_proto_ext(dut, "iso7816.chio", uio=0b1)
    await chip.push_tx_many(1, cmd)
    cap = []
    await chip.start_lanes(prog, 0, 1)
    for _ in range(31_000):
        await ClockCycles(chip.dut.clk, 1)
        await FallingEdge(chip.dut.clk)
        chip.cycle += 1
        clk_pin = bit(chip.uo_out, 3)
        host_low = bool((chip.uio_oe & 1) and not (chip.uio_out & 1))
        io_pin = card.step(clk_pin, host_low)
        chip.ext_uio = io_pin
        chip.drive_inputs()
        cap.append((clk_pin, io_pin))
    assert await chip.rx_ready(1), "ISO 7816 lane 1 did not finish"
    sw = await chip.pop_rx(1)
    assert await chip.pop_rx(1) == 0xCAFE
    assert sw == 0x9000, f"ISO 7816 SW1/SW2 mismatch: got={sw:#06x} exp=0x9000"
    assert card.rx_bytes == cmd, f"ISO 7816 card RX mismatch: got={card.rx_bytes} exp={cmd}"
    dec = decode_iso7816(cap, etu_clks=16)
    assert dec["bytes"] == cmd + reply, f"ISO 7816 wire mismatch: {dec['bytes']}"
    assert dec["card_clks"] >= 700, f"ISO 7816 too few card clocks: {dec['card_clks']}"
    dut._log.info(
        f"[PASS] ext iso7816                | CLK=1.875MHz ({dec['card_clks']} clks) "
        f"cmd=[00,A4] reply=[90,00]"
    )

@cocotb.test()
async def test_pool_microwire(dut):
    # Start=1, OP=10 (READ), Addr=0x15 (010101) -> 9 bits left-aligned in [15:7]
    cmd9 = (1 << 8) | (0b10 << 6) | 0x15
    so_byte = 0xA5
    chip, prog = await setup_proto_pool(dut, "microwire.chio")
    await chip.push_tx(0, cmd9 << 7)

    prev_sk = 0
    edge_idx = 0
    cur_so = 0

    def hook(c: ChronIODriver) -> None:
        nonlocal prev_sk, edge_idx, cur_so
        cs = bit(c.uo_out, 4)
        sk = bit(c.uo_out, 3)
        if cs == 0:
            edge_idx = 0
            cur_so = 0
        elif sk == 1 and prev_sk == 0:
            edge_idx += 1
            if 10 <= edge_idx <= 17:
                cur_so = (so_byte >> (17 - edge_idx)) & 1
            else:
                cur_so = 0
        c.ext_ui = cur_so << 3
        prev_sk = sk

    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack(bit(c.uo_out, 4), bit(c.uo_out, 3), bit(c.uo_out, 2), bit(c.ext_ui, 3)),
        step=1, n_samples=3200, pre=[pack(0, 0, 0, 0)] * 16, post=[pack(0, 0, 0, 0)] * 16,
        per_cycle_hook=hook,
    )
    out = run_sigrok(cap, 4, "microwire:cs=0:sk=1:si=2:so=3", samplerate=CLK_HZ)
    assert "Start bit" in out, f"Microwire missing Start bit:\n{out}"
    si_bits = "".join(re.findall(r"SI bit:\s*([01])", out))
    so_bits = "".join(re.findall(r"SO bit:\s*([01])", out))
    assert "10010101" in si_bits, f"Microwire SI mismatch ({si_bits}):\n{out}"
    assert f"{so_byte:08b}" in so_bits, f"Microwire SO mismatch ({so_bits}):\n{out}"
    dut._log.info(f"[PASS] pool microwire             | SI=1_{si_bits[:8]} SO={so_byte:#04x}")

@cocotb.test()
async def test_pool_mdio(dut):
    phy, reg, data = 5, 18, 0xA55A
    # ST=01 (C22), OP=01 (Write), PHY=5, REG=18, TA=10
    hdr = (0b01 << 14) | (0b01 << 12) | (phy << 7) | (reg << 2) | 0b10
    chip, prog = await setup_proto_pool(dut, "mdio.chio")
    await chip.push_tx_many(0, [0xFFFF, 0xFFFF, hdr, data])
    cap, _ = await capture_fixed(
        chip, prog, lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2)),
        step=1, n_samples=7500, pre=[pack(0, 1)] * 32, post=[pack(0, 1)] * 32,
    )
    out = run_sigrok(cap, 2, "mdio:mdc=0:mdio=1", samplerate=CLK_HZ)
    up = out.upper()
    assert "WRITE" in up, f"MDIO missing WRITE:\n{out}"
    assert f"0X{data:04X}" in up or f"{data:04X}" in up, f"MDIO missing data {data:#06x}:\n{out}"
    assert f"{phy}" in out and (f"0X{reg:02X}" in up or f"{reg}" in out), f"MDIO missing PHY/REG:\n{out}"
    dut._log.info(f"[PASS] pool mdio                  | C22 WRITE PHY={phy} REG={reg} DATA={data:#06x}")

@cocotb.test()
async def test_pool_midi(dut):
    msgs = [0x90, 0x3C, 0x64, 0x80, 0x3C, 0x00]
    chip, prog = await setup_proto_pool(dut, "midi.chio")
    await chip.push_tx_many(0, msgs)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=10, n_samples=13_500, pre=[1] * 80, post=[1] * 80,
    )
    out = run_sigrok(cap, 1, "uart:rx=0:baudrate=31250,midi", samplerate=6_000_000)
    low = out.lower()
    assert "note on" in low and "note off" in low, f"MIDI missing note on/off:\n{out}"
    assert "c4" in low or "60" in low, f"MIDI missing note C4 (60):\n{out}"
    dut._log.info("[PASS] pool midi                  | 31.25 kbaud Note On C4 vel=100 + Note Off")

@cocotb.test()
async def test_pool_dmx512(dut):
    payload = [0x00, 0xAA, 0x55, 0x7F]
    chip, prog = await setup_proto_pool(dut, "dmx512.chio")
    await chip.push_tx_many(0, payload)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=10, n_samples=2400, pre=[1] * 40, post=[1] * 40,
    )
    out = run_sigrok(cap, 1, "dmx512:dmx=0", samplerate=6_000_000)
    assert "Break" in out and "MAB" in out, f"DMX512 missing Break/MAB:\n{out}"
    assert "Invalid" not in out and "Error" not in out, f"DMX512 reported error:\n{out}"
    for b in payload[1:]:
        assert f"0x{b:02x}" in out.lower(), f"DMX512 missing channel byte {b:#04x}:\n{out}"
    dut._log.info(f"[PASS] pool dmx512                | Break/MAB + SC=0x00 + {[hex(x) for x in payload[1:]]}")

@cocotb.test()
async def test_pool_ssi32(dut):
    mosi_words = [0x0102, 0x045A, 0xDEAD, 0xBEEF, 0x8100, 0x0000]
    miso_bytes = [0x01, 0x02, 0x04, 0xA5, 0x12, 0x34, 0x56, 0x78, 0x82, 0x00, 0x00, 0x00]
    chip, prog = await setup_proto_pool(dut, "ssi32.chio")
    await chip.push_tx_many(0, mosi_words)

    prev_sck = 0
    prev_cs = 1
    b_idx = 0
    bit_pos = 7
    cur_miso = 0

    def hook(c: ChronIODriver) -> None:
        nonlocal prev_sck, prev_cs, b_idx, bit_pos, cur_miso
        cs_n = bit(c.uo_out, 4)
        sck = bit(c.uo_out, 3)
        if cs_n == 1:
            if prev_cs == 0 and b_idx > 0:
                b_idx = 8
            cur_miso = (miso_bytes[b_idx] >> 7) & 1 if b_idx < len(miso_bytes) else 0
            bit_pos = 7
        elif sck == 0 and prev_sck == 1:
            bit_pos -= 1
            if bit_pos < 0:
                bit_pos = 7
                b_idx += 1
            cur_miso = (miso_bytes[b_idx] >> bit_pos) & 1 if b_idx < len(miso_bytes) else 0
        c.ext_ui = cur_miso << 3
        prev_sck = sck
        prev_cs = cs_n

    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2), bit(c.ext_ui, 3), bit(c.uo_out, 4)),
        step=1, n_samples=8000, pre=[pack(0, 0, 0, 1)] * 16, post=[pack(0, 0, 0, 1)] * 16,
        per_cycle_hook=hook,
    )
    out = run_sigrok(cap, 4, "spi:clk=0:mosi=1:miso=2:cs=3:cpol=0:cpha=0,ssi32:msgsize=8", samplerate=CLK_HZ)
    low = out.lower()
    assert "ctrl:0x01" in low and "deadbeef" in low, f"SSI32 missing MOSI CTRL:\n{out}"
    assert "12345678" in low, f"SSI32 missing MISO CTRL:\n{out}"
    assert "ack:0x82" in low or "0x82" in low, f"SSI32 missing ACK:\n{out}"
    dut._log.info("[PASS] pool ssi32                 | CTRL 0xDEADBEEF / 0x12345678 + ACK 0x82")

def sd_crc7(data_bytes: bytes) -> int:
    crc = 0
    for b in data_bytes:
        for i in range(7, -1, -1):
            inv = ((b >> i) & 1) ^ ((crc >> 6) & 1)
            crc = ((crc << 1) & 0x7F) ^ (0x09 if inv else 0)
    return crc

@cocotb.test()
async def test_ext_sd_spi(dut):
    # Push only 6 command words (<= depth-8 TX FIFO); sd_spi.chio clocks dummy 0xFF bytes inline
    cmd0_w = [0x4000, 0x0000, 0x0095]
    cmd8_w = [0x4800, 0x0001, 0xAA87]
    tx_words = cmd0_w + cmd8_w

    miso_f0 = [0xFF] * 6 + [0xFF, 0x01]
    miso_f1 = [0xFF] * 6 + [0xFF, 0x01, 0x00, 0x00, 0x01, 0xAA]
    miso_all = miso_f0 + miso_f1

    chip, prog = await setup_proto_ext_frozen(dut, "sd_spi.chio")
    await chip.push_tx_many(0, tx_words)

    prev_sck = 0
    prev_cs = 1
    b_idx = 0
    bit_pos = 7
    cur_miso = 1

    def hook(c: ChronIODriver) -> None:
        nonlocal prev_sck, prev_cs, b_idx, bit_pos, cur_miso
        cs_n = bit(c.uo_out, 4)
        sck = bit(c.uo_out, 3)
        if cs_n == 1:
            if prev_cs == 0 and b_idx > 0:
                b_idx = len(miso_f0)
            cur_miso = (miso_all[b_idx] >> 7) & 1 if b_idx < len(miso_all) else 1
            bit_pos = 7
        elif sck == 0 and prev_sck == 1:
            bit_pos -= 1
            if bit_pos < 0:
                bit_pos = 7
                b_idx += 1
            cur_miso = (miso_all[b_idx] >> bit_pos) & 1 if b_idx < len(miso_all) else 1
        c.ext_ui = cur_miso << 3
        prev_sck = sck
        prev_cs = cs_n

    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2), bit(c.ext_ui, 3), bit(c.uo_out, 4)),
        step=1, n_samples=12_000, pre=[pack(0, 1, 1, 1)] * 16, post=[pack(0, 1, 1, 1)] * 16,
        per_cycle_hook=hook,
    )
    out = run_sigrok(cap, 4, "spi:clk=0:mosi=1:miso=2:cs=3:cpol=0:cpha=0,sdcard_spi", samplerate=CLK_HZ)
    up = out.upper()
    assert "CMD0" in up and "CMD8" in up, f"SD-SPI missing CMD0/CMD8:\n{out}"
    assert "0XAA" in up or "AA" in up, f"SD-SPI missing R7 check pattern:\n{out}"
    dut._log.info("[PASS] ext sd_spi                 | CMD0->R1(0x01) + CMD8->R7(0x01AA)")

@cocotb.test()
async def test_ext_sd_bus(dut):
    # sd_bus.chio emits CMD0 inline, pulls 6 words (<= depth-8 TX FIFO) for CMD8 + R7
    cmd8 = bytes([0x48, 0x00, 0x00, 0x01, 0xAA, (sd_crc7(b"\x48\x00\x00\x01\xAA") << 1) | 1])
    r7 = bytes([0x08, 0x00, 0x00, 0x01, 0xAA, (sd_crc7(b"\x08\x00\x00\x01\xAA") << 1) | 1])
    tok_bytes = cmd8 + r7
    words = [(tok_bytes[i] << 8) | tok_bytes[i + 1] for i in range(0, len(tok_bytes), 2)]

    chip, prog = await setup_proto_ext_frozen(dut, "sd_bus.chio")
    await chip.push_tx_many(0, words)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: pack(bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=1, n_samples=13_000, pre=[pack(1, 0)] * 16, post=[pack(1, 0)] * 16,
    )
    out = run_sigrok(cap, 2, "sdcard_sd:cmd=0:clk=1", samplerate=CLK_HZ)
    up = out.upper()
    assert "CMD0" in up and "CMD8" in up, f"SD-Bus missing CMD0/CMD8:\n{out}"
    assert "CHECK PATTERN" in up or "0XAA" in up, f"SD-Bus missing CMD8/R7 fields:\n{out}"
    dut._log.info("[PASS] ext sd_bus                 | CMD0 + CMD8 + R7 response (valid CRC-7)")

def sdi12_word10(ch: int) -> int:
    d7 = ch & 0x7F
    par = bin(d7).count("1") & 1  # even parity
    normal = (d7 << 1) | (par << 8) | (1 << 9)
    return normal ^ 0x3FF

@cocotb.test()
async def test_ext_sdi12(dut):
    text = "0I!"
    words = [sdi12_word10(ord(c)) for c in text]
    chip, prog = await setup_proto_ext_frozen(dut, "sdi12.chio")
    await chip.push_tx_many(0, words)
    # (4+30+22+3*20+4)*25000 = 3,000,000 clks -> step=300 -> 11,000 samples @ 200 kHz
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=300, n_samples=11_000, pre=[0] * 100, post=[0] * 100,
    )
    # Check break >= 12.0 ms and mark >= 8.33 ms on exact captured trace
    first_hi = cap.find(1)
    first_lo_after = cap.find(0, first_hi)
    next_hi = cap.find(1, first_lo_after)
    brk_ms = (first_lo_after - first_hi) / 200.0
    mark_ms = (next_hi - first_lo_after) / 200.0
    assert brk_ms >= 12.0 and mark_ms >= 8.33, f"SDI-12 break/mark short: {brk_ms:.2f}/{mark_ms:.2f} ms"

    # Pass signal starting from mark just before characters to avoid break frame-error confusion
    out = run_sigrok(cap[first_lo_after:], 1, "uart:tx=0:baudrate=1200:data_bits=7:parity=even:stop_bits=1:invert_tx=yes", ["uart=tx-data"], samplerate=200_000)
    got = [int(h, 16) for h in re.findall(r"uart-\d+:\s*([0-9A-Fa-f]{2})\b", out)]
    exp = [ord(c) for c in text]
    assert got == exp, f"SDI-12 mismatch: got={got} exp={exp}\n{out}"
    dut._log.info(f"[PASS] ext sdi12                  | break={brk_ms:.2f}ms mark={mark_ms:.2f}ms decoded={text!r}")

@cocotb.test()
async def test_ext_bus8080(dut):
    writes = [0x2A, 0x12, 0x34, 0xAB]
    exp_dc = [0, 1, 1, 1]
    chip, prog = await setup_proto_ext_frozen(dut, "bus8080.chio")
    await chip.push_tx_many(0, writes)

    dc_on_wr = []
    ctrl_bad = []
    prev_wr = 1
    saw_idle_wr = False

    def hook(c: ChronIODriver) -> None:
        nonlocal prev_wr, saw_idle_wr
        cs_n, dc, wr_n, rd_n = bit(c.uo_out, 2), bit(c.uo_out, 3), bit(c.uo_out, 4), bit(c.uo_out, 5)
        if not saw_idle_wr:
            if wr_n == 1:
                saw_idle_wr = True
            prev_wr = wr_n
            return
        if wr_n == 1 and prev_wr == 0:
            dc_on_wr.append(dc)
            if cs_n != 0 or rd_n != 1:
                ctrl_bad.append((cs_n, rd_n))
        prev_wr = wr_n

    cap, _ = await capture_fixed(
        chip, prog,
        lambda c: pack_bus(bit(c.uo_out, 4), c.uio_out & c.uio_oe),
        step=1, n_samples=1000, pre=b"", post=pack_bus(0, 0) * 8 + pack_bus(1, 0) * 8,
        per_cycle_hook=hook,
    )
    # Trim pre-init samples where WR_N starts LOW out of reset before bus8080.chio sets WR_N=1
    start = 0
    while start + 2 <= len(cap) and (cap[start] & 1) == 0:
        start += 2
    out = run_sigrok(cap[start:], 9, "parallel:clk=0:d0=1:d1=2:d2=3:d3=4:d4=5:d5=6:d6=7:d7=8:clock_edge=rising", ["parallel=items"], allow_teardown_sigabrt=True, samplerate=CLK_HZ)
    got = [int(h, 16) for h in re.findall(r"parallel-\d+:\s*([0-9A-Fa-f]{2})\b", out)]
    assert got == writes, f"8080 bus mismatch: got={[hex(x) for x in got]} exp={[hex(x) for x in writes]}\n{out}"
    assert dc_on_wr == exp_dc, f"8080 DC mismatch: got={dc_on_wr} exp={exp_dc}"
    assert not ctrl_bad, f"8080 CS_N/RD_N violation: {ctrl_bad}"
    dut._log.info(f"[PASS] ext bus8080                | writes={[f'{x:02X}' for x in got]} DC={dc_on_wr}")

class LpcPeripheralBfm:
    """LPC I/O read peripheral (samples on rising LCLK, updates LAD on falling LCLK)."""

    def __init__(self, io_map: dict[int, int]) -> None:
        self.io_map = io_map
        self.prev_lclk = 0
        self.state = "IDLE"
        self.addr = 0
        self.cnt = 0
        self.data = 0
        self.drive_val = 0xF
        self.drive_oe = False
        self.next_drive_val = 0xF
        self.next_drive_oe = False

    def step(self, lframe: int, lclk: int, lad_host: int, host_oe: int) -> tuple[int, bool]:
        if lclk == 1 and self.prev_lclk == 0:
            lad = lad_host if host_oe == 0xF else 0xF
            if self.state == "IDLE":
                if lframe == 0 and lad == 0x0:
                    self.state = "START"
            elif self.state == "START":
                if lframe == 1:
                    self.state = "CT_DR"
            elif self.state == "CT_DR":
                self.addr = 0
                self.cnt = 0
                self.state = "ADDR" if lad == 0x0 else "IDLE"
            elif self.state == "ADDR":
                self.addr = (self.addr << 4) | lad
                self.cnt += 1
                if self.cnt == 4:
                    self.state = "TAR1_0"
            elif self.state == "TAR1_0":
                self.state = "TAR1_1"
            elif self.state == "TAR1_1":
                self.data = self.io_map.get(self.addr, 0xFF)
                self.next_drive_val = 0x0  # SYNC Ready
                self.next_drive_oe = True
                self.state = "SYNC"
            elif self.state == "SYNC":
                self.next_drive_val = self.data & 0xF  # DATA LSN
                self.next_drive_oe = True
                self.state = "DATA_L"
            elif self.state == "DATA_L":
                self.next_drive_val = (self.data >> 4) & 0xF  # DATA MSN
                self.next_drive_oe = True
                self.state = "DATA_H"
            elif self.state == "DATA_H":
                self.next_drive_val = 0xF  # TAR2 cycle 0
                self.next_drive_oe = True
                self.state = "TAR2_0"
            elif self.state == "TAR2_0":
                self.next_drive_val = 0xF
                self.next_drive_oe = False
                self.state = "IDLE"
        elif lclk == 0 and self.prev_lclk == 1:
            self.drive_val = self.next_drive_val
            self.drive_oe = self.next_drive_oe
        self.prev_lclk = lclk
        return self.drive_val & 0xF, self.drive_oe

@cocotb.test()
async def test_ext_lpc(dut):
    io_addr, io_val = 0x03F8, 0x5A
    periph = LpcPeripheralBfm({io_addr: io_val})
    chip, prog = await setup_proto_ext_frozen(dut, "lpc.chio", uio=0xF)
    await chip.push_tx(0, io_addr)
    cap = bytearray()
    for _ in range(16):
        cap.append(pack(1, 0, 1, 1, 1, 1))

    def hook(c: ChronIODriver) -> None:
        lclk = bit(c.uo_out, 3)
        lframe = bit(c.uo_out, 4)
        oe = c.uio_oe & 0xF
        p_val, p_oe = periph.step(lframe, lclk, c.uio_out & 0xF, oe)
        if oe == 0xF:
            bus = c.uio_out & 0xF
        elif p_oe:
            bus = p_val
        else:
            bus = 0xF  # pulled up during turnaround
        c.ext_uio = bus

    await chip.start_lanes(prog, 0)
    for _ in range(1_500):
        await ClockCycles(chip.dut.clk, 1)
        await FallingEdge(chip.dut.clk)
        chip.cycle += 1
        hook(chip)
        chip.drive_inputs()
        bus = chip.ext_uio & 0xF
        cap.append(pack(bit(chip.uo_out, 4), bit(chip.uo_out, 3), bus & 1, (bus >> 1) & 1, (bus >> 2) & 1, (bus >> 3) & 1))
    assert await chip.rx_ready(0), "LPC lane 0 did not finish"
    rx_byte = await chip.pop_rx(0)
    assert await chip.pop_rx(0) == 0xCAFE
    assert rx_byte == io_val, f"LPC host RX mismatch: got={rx_byte:#04x} exp={io_val:#04x}"

    out = run_sigrok(cap, 6, "lpc:lframe=0:lclk=1:lad0=2:lad1=3:lad2=4:lad3=5", samplerate=CLK_HZ)
    for needle in (
        "Start of cycle for a target",
        "Cycle type: I/O read",
        f"Address: {io_addr:#06x}",
        "TAR",
        "SYNC",
        f"DATA: {io_val:#04x}",
    ):
        assert needle in out, f"LPC sigrok missing {needle!r}:\n{out}"
    dut._log.info(f"[PASS] ext lpc                    | I/O read addr={io_addr:#06x} data={io_val:#04x} (4b LAD + TAR)")
