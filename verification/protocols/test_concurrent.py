"""4-lane concurrent protocol and live SRAM reload tests."""

from __future__ import annotations

import cocotb

from sw.chio import assemble_chio
from verification.common.driver import ChronIODriver
from verification.protocols.bfm import (
    I2cSlave,
    ManchesterRxMonitor,
    SpiSlave,
    UartRxMonitor,
)
from verification.protocols.golden import (
    compare_and_report,
    golden_concurrent,
)
from verification.protocols.sigrok import (
    PROTO_DIR,
    bit,
    capture_pins,
    get_bit,
    make_uart_extractor,
    pack,
    parse_hex_bytes,
    run_sigrok,
    setup_proto,
    verify_rtl_frozen,
)

def _relocate_words(words: list[int], base_pc: int) -> list[int]:
    """Relocate JMP/CALL 10-bit targets in standalone lane code."""
    out: list[int] = []
    for w in words:
        op = (w >> 27) & 0x1F
        if op in (1, 2):
            addr = ((w & 0x3FF) + base_pc) & 0x3FF
            w = (w & ~0x3FF) | addr
        out.append(w)
    return out

async def setup_proto_extra(dut, filename: str, **reset_kw):
    return await setup_proto(dut, filename, prog_dir=PROTO_DIR, **reset_kw)

@cocotb.test()
async def test_concurrent_4_lanes(dut):
    uart_tx = [0x55, 0xA3]
    eth_data = [0x1234, 0xABCD]
    spi_tx, spi_miso = [0xA5, 0x3C], [0x5A, 0xC3]
    i2c_tx = [0xA0, 0x55]
    exp = golden_concurrent(uart_tx, 60, eth_data, spi_tx, spi_miso, i2c_tx)

    chip, prog = await setup_proto_extra(dut, "concurrent.chio", uio=0b11)
    await chip.push_tx_many(0, uart_tx)
    await chip.push_tx_many(1, exp["eth_frame"])
    await chip.push_tx_many(2, spi_tx)
    await chip.push_tx_many(3, i2c_tx)

    uart_mon = UartRxMonitor(src_bit=2, tper=60)
    eth_mon = ManchesterRxMonitor(src_bit=3, half_clks=3, n_words=len(exp["eth_frame"]))
    spi_slave = SpiSlave(spi_miso, mode=0, mosi_bit=5, sck_bit=6, cs_bit=7, miso_bit=4)
    i2c_slave = I2cSlave()

    def wire(c: ChronIODriver) -> None:
        uart_mon(c)
        eth_mon(c)
        c.ext_ui = spi_slave.step(c)
        i2c_slave(c)

    with chip.with_hook(wire):
        await chip.start_lanes(prog, 0, 1, 2, 3)
        (u_status,) = await chip.pop_rx_many(0, 1, max_polls=600, label="conc uart status")
        spi_rx = await chip.pop_rx_many(2, 2, max_polls=600, label="conc spi rx")
        ack0, ack1, i_status = await chip.pop_rx_many(3, 3, max_polls=600, label="conc i2c")

    eth_words, eth_widths = eth_mon.decode()
    u_offsets = [e - uart_mon.edges[0] for e in uart_mon.edges[:8]] if len(uart_mon.edges) >= 8 else []

    actual = {
        "uart_rx": uart_mon.rx,
        "uart_offsets": u_offsets,
        "uart_late": get_bit(u_status, 3),
        "eth_frame": eth_words,
        "eth_widths_ok": bool(eth_widths) and set(eth_widths) <= {3, 6},
        "spi_bfm_rx": spi_slave.rx,
        "spi_ctrl_rx": spi_rx,
        "i2c_rx": i2c_slave.rx,
        "i2c_acks": [ack0 & 1, ack1 & 1],
        "i2c_late": get_bit(i_status, 3),
    }
    compare_and_report(
        dut._log, "4-Lane Concurrent", exp, actual,
        f"U={uart_mon.rx}, E_w={eth_widths}, S={spi_rx}, I={i2c_slave.rx}, LATE=(0,0)",
    )

@cocotb.test()
async def test_sigrok_concurrent_4_lanes(dut):
    u_ext = make_uart_extractor(2)
    with capture_pins(
        lambda c: pack(
            u_ext(c),            # 0: uart_tx
            bit(c.uo_out, 6),    # 1: spi_sck
            bit(c.uo_out, 5),    # 2: spi_mosi
            bit(c.ext_ui, 4),    # 3: spi_miso
            bit(c.uo_out, 7),    # 4: spi_cs
            bit(c.ext_uio, 1),   # 5: i2c_scl
            bit(c.ext_uio, 0),   # 6: i2c_sda
        ),
        pre=[pack(1, 0, 0, 0, 1, 1, 1)] * 64,
        post=[pack(1, 0, 0, 0, 1, 1, 1)] * 64,
    ) as cap:
        await test_concurrent_4_lanes.func(dut)

    u_got = parse_hex_bytes(run_sigrok(cap, 7, "uart:tx=0:baudrate=1000000", ["uart=tx-data"]), "uart")
    assert u_got == [0x55, 0xA3], f"Concurrent UART got={u_got}"
    s_dec = "spi:clk=1:mosi=2:miso=3:cs=4:cpol=0:cpha=0"
    s_mosi = parse_hex_bytes(run_sigrok(cap, 7, s_dec, ["spi=mosi-data"]), "spi")
    s_miso = parse_hex_bytes(run_sigrok(cap, 7, s_dec, ["spi=miso-data"]), "spi")
    assert s_mosi == [0xA5, 0x3C] and s_miso == [0x5A, 0xC3], f"Concurrent SPI {s_mosi}/{s_miso}"
    i_out = run_sigrok(cap, 7, "i2c:scl=5:sda=6:address_format=unshifted")
    assert "Start" in i_out and "Stop" in i_out and "ACK" in i_out
    assert "A0" in i_out.upper() and "55" in i_out.upper()
    dut._log.info("[PASS] sigrok 4-Lane Concurrent        | UART=['55', 'A3'] SPI=['A5', '3C']/['5A', 'C3'] I2C=['A0', '55']")

@cocotb.test()
async def test_live_lane_reload(dut):
    """Swap Lane 2 from SPI0 to WS2818 over shared SRAM while L0 UART and L3 I2C keep running."""
    verify_rtl_frozen()

    uart_tper = 180  # 333.3 kbaud -> 8 bytes (L0 depth-8 FIFO) stream ~14,400 clks across WRITE_IMEM
    i2c_tper = 140   # 142.9 kHz -> 4 bytes (L3 depth-4 FIFO) stream ~15,600 clks across WRITE_IMEM
    uart_tx = [0x55, 0xA3, 0x3C, 0x91, 0x0F, 0xE7, 0x5A, 0xC3]
    spi_tx, spi_miso = [0xA5, 0x3C], [0x5A, 0xC3]
    i2c_tx = [0xA0, 0x55, 0x3C, 0x91]
    ws_grb = [0xA5, 0x3C, 0x91]  # GRB -> RGB #3CA591

    base_src = (PROTO_DIR / "concurrent.chio").read_text(encoding="utf-8")
    src = base_src.replace(".const UART_TPER 60", f".const UART_TPER {uart_tper}", 1)
    src = src.replace(".const I2C_TPER  50", f".const I2C_TPER  {i2c_tper}", 1)
    src = src.replace(
        "    .set TPER = UART_TPER\n    ldi R3, 2",
        f"    .set TPER = UART_TPER\n    ldi R3, {len(uart_tx)}",
        1,
    )
    src = src.replace(
        "    .pindirs open_drain=I2C_SDA,I2C_SCL\n    ldi R3, 2",
        f"    .pindirs open_drain=I2C_SDA,I2C_SCL\n    ldi R3, {len(i2c_tx)}",
        1,
    )
    assert f"ldi R3, {len(uart_tx)}" in src and f"ldi R3, {len(i2c_tx)}" in src, (
        "expected L0 and L3 counts patched"
    )
    prog = assemble_chio(src, filename="concurrent_reload.chio")

    ws_src = """
.const TPER 25
.pin DIN = uo[5], SPI_SCK = uo[6], SPI_CS = uo[7]
.lane 2
    .pincfg out=DIN set=DIN,SPI_SCK,SPI_CS
    .set TPER = TPER
    set pins, {DIN=0, SPI_SCK=0, SPI_CS=1}
    ldi R3, 3
    pull
    mov R0, OSR
    brev8 R0, R0
    mov OSR, R0
    sync 16
pix_loop:
    repeat 8 {
        set.at pins, {DIN=1, SPI_SCK=0, SPI_CS=1}
        out.at pins, 1
        set.at pins, {DIN=0, SPI_SCK=0, SPI_CS=1}
    }
    sub R3, R3, 1
    jmp.z done
    pull
    mov R0, OSR
    brev8 R0, R0
    mov OSR, R0
    jmp pix_loop
done:
    wait time
    mov R0, STATUS
    mov ISR, R0
    push
    halt
"""
    reload_addr = 256
    ws_prog = assemble_chio(ws_src, filename="reload_ws2818.chio")
    ws_words = _relocate_words(ws_prog.words, reload_addr)

    chip = ChronIODriver(dut)
    await chip.reset(uio=0b11)
    await chip.write_imem(prog.words, 0)
    await chip.push_tx_many(0, uart_tx)
    await chip.push_tx_many(2, spi_tx)
    await chip.push_tx_many(3, i2c_tx)

    uart_mon = UartRxMonitor(src_bit=2, tper=uart_tper)
    spi_slave = SpiSlave(spi_miso, mode=0, mosi_bit=5, sck_bit=6, cs_bit=7, miso_bit=4)
    i2c_slave = I2cSlave()
    u_ext = make_uart_extractor(2)
    cap = bytearray([pack(1, 0, 0, 0, 1, 1, 1)] * 64)
    pre_len = len(cap)
    i2c_edge_indices: list[int] = []
    prev_sda = 1

    def wire(c: ChronIODriver) -> None:
        nonlocal prev_sda
        uart_mon(c)
        c.ext_ui = spi_slave.step(c)
        i2c_slave(c)
        sda = c.ext_uio & 1
        if sda != prev_sda:
            i2c_edge_indices.append(len(cap))
            prev_sda = sda
        cap.append(pack(
            u_ext(c),            # 0: uart_tx
            bit(c.uo_out, 6),    # 1: spi_sck
            bit(c.uo_out, 5),    # 2: spi_mosi / ws2818 DIN
            bit(c.ext_ui, 4),    # 3: spi_miso
            bit(c.uo_out, 7),    # 4: spi_cs
            (c.ext_uio >> 1) & 1,# 5: i2c_scl
            sda,                 # 6: i2c_sda
        ))

    with chip.with_hook(wire):
        cap_start_cycle = chip.cycle
        await chip.start_lanes(prog, 0, 2, 3)
        spi_rx = await chip.pop_rx_many(2, len(spi_tx), max_polls=600, label="reload pre-spi")
        assert spi_rx == spi_miso and spi_slave.rx == spi_tx, (
            f"pre-reload SPI mismatch: rx={spi_rx} slave_rx={spi_slave.rx}"
        )

        # Reload Lane 2 through shared SRAM while L0 and L3 keep running.
        reload_start_idx = len(cap)
        await chip.lane_stop(2)
        await chip.write_imem(ws_words, addr=reload_addr)
        await chip.push_tx_many(2, ws_grb)
        await chip.lane_start(2, reload_addr)
        reload_end_idx = len(cap)

        (ws_status,) = await chip.pop_rx_many(2, 1, max_polls=600, label="reload ws2818 status")
        (u_status,) = await chip.pop_rx_many(0, 1, max_polls=800, label="reload uart status")
        i2c_res = await chip.pop_rx_many(3, len(i2c_tx) + 1, max_polls=1600, label="reload i2c")
        await chip.tick(128)

    cap.extend([pack(1, 0, 0, 0, 1, 1, 1)] * 128)
    i2c_acks = [x & 1 for x in i2c_res[:-1]]
    i_status = i2c_res[-1]

    assert get_bit(u_status, 3) == 0, f"UART tripped LATE during live reload: status={u_status:#x}"
    assert get_bit(i_status, 3) == 0, f"I2C tripped LATE during live reload: status={i_status:#x}"
    assert get_bit(ws_status, 3) == 0, f"WS2818 tripped LATE after live reload: status={ws_status:#x}"
    assert i2c_acks == [0] * len(i2c_tx), f"I2C ACKs bad: {i2c_acks}"

    u_first_cap = pre_len + (uart_mon.edges[0] - cap_start_cycle)
    u_last_cap = pre_len + (uart_mon.edges[-1] - cap_start_cycle)
    assert u_first_cap < reload_start_idx < reload_end_idx < u_last_cap, (
        f"UART did not overlap reload: u=[{u_first_cap},{u_last_cap}] reload=[{reload_start_idx},{reload_end_idx}]"
    )
    assert i2c_edge_indices[0] < reload_start_idx < reload_end_idx < i2c_edge_indices[-1], (
        f"I2C did not overlap reload: i=[{i2c_edge_indices[0]},{i2c_edge_indices[-1]}] reload=[{reload_start_idx},{reload_end_idx}]"
    )

    # Inter-byte sync 16 adds +36 clks; intra-byte edges must be exact multiples of uart_tper.
    assert uart_mon.rx == uart_tx, f"UART RX mismatch: got={uart_mon.rx} exp={uart_tx}"
    assert [e - uart_mon.edges[0] for e in uart_mon.edges[:10]] == [k * uart_tper for k in range(10)]
    deltas = [b - a for a, b in zip(uart_mon.edges, uart_mon.edges[1:])]
    bad_deltas = [d for d in deltas if d % uart_tper != 0]
    assert len(bad_deltas) == len(uart_tx) - 1 and all((d - 36) % uart_tper == 0 for d in bad_deltas), (
        f"UART jitter during live SRAM reload! bad deltas (mod {uart_tper}): {bad_deltas}"
    )

    u_baud = round(60_000_000 / uart_tper)
    u_got = parse_hex_bytes(run_sigrok(cap, 7, f"uart:tx=0:baudrate={u_baud}", ["uart=tx-data"]), "uart")
    assert u_got == uart_tx, f"sigrok UART got={[hex(x) for x in u_got]} exp={[hex(x) for x in uart_tx]}"

    i_out = run_sigrok(cap, 7, "i2c:scl=5:sda=6:address_format=unshifted")
    assert "Start" in i_out and "Stop" in i_out and "ACK" in i_out
    for b in i2c_tx:
        assert f"{b:02X}" in i_out.upper(), f"sigrok I2C missing 0x{b:02X}:\n{i_out}"

    pre_cap = cap[:reload_start_idx]
    s_dec = "spi:clk=1:mosi=2:miso=3:cs=4:cpol=0:cpha=0"
    s_mosi = parse_hex_bytes(run_sigrok(pre_cap, 7, s_dec, ["spi=mosi-data"]), "spi")
    s_miso = parse_hex_bytes(run_sigrok(pre_cap, 7, s_dec, ["spi=miso-data"]), "spi")
    assert s_mosi == spi_tx and s_miso == spi_miso, f"pre-reload sigrok SPI mosi={s_mosi} miso={s_miso}"

    ws_din = bytearray(bit(s, 2) for s in cap[reload_end_idx:]) + bytearray([0] * 4000)
    ws_out = run_sigrok(ws_din, 1, "rgb_led_ws281x:din=0")
    exp_rgb = f"{ws_grb[1]:02X}{ws_grb[0]:02X}{ws_grb[2]:02X}"
    assert exp_rgb in ws_out.upper(), f"post-reload sigrok WS2818 missing #{exp_rgb}:\n{ws_out}"

    dut._log.info(
        f"[PASS] Live SRAM Lane Reload         | L2: SPI0->WS2818 (#{exp_rgb}) over {len(ws_words)}w WRITE_IMEM | "
        f"L0 UART(8B, +-0 clk) & L3 I2C(4B) LATE=(0,0,0)"
    )
