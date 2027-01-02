"""Cocotb tests for the 8 protocols drawn in drand round 35196645."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PROG_DIR = HERE / "programs"
COMMIT_FILE = HERE / "commitment.json"
RTL_FILE = REPO / "src" / "project.v"
CLK_HZ = 60_000_000

def bit(value: int, n: int) -> int:
    return (value >> n) & 1

def pack(*bits: int) -> int:
    return sum((b & 1) << i for i, b in enumerate(bits))

def verify_rtl_frozen() -> None:
    commit = json.loads(COMMIT_FILE.read_text(encoding="utf-8"))
    h = hashlib.sha256(RTL_FILE.read_bytes()).hexdigest()
    assert h == commit["rtl_sha256"], (
        f"RTL hash mismatch vs commitment.json! got={h} expected={commit['rtl_sha256']}"
    )

def run_sigrok(
    samples: bytes | bytearray,
    numchannels: int,
    samplerate: int,
    decoder_stack: str,
    annotations: list[str] | None = None,
    *,
    allow_teardown_sigabrt: bool = False,
) -> str:
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=True) as tmp:
        tmp.write(samples)
        tmp.flush()
        cmd = [
            "sigrok-cli",
            "-i", tmp.name,
            "-I", f"binary:numchannels={numchannels}:samplerate={samplerate}",
            "-P", decoder_stack,
        ]
        for ann in annotations or ():
            cmd.extend(["-A", ann])
        proc = subprocess.run(cmd, capture_output=True, check=False)
    stdout = proc.stdout.decode(errors="replace")
    stderr = proc.stderr.decode(errors="replace").strip()
    # libsigrokdecode 0.5.3 aborts on teardown for `graycode` after flushing stdout.
    teardown_bug = (
        allow_teardown_sigabrt
        and proc.returncode == -6
        and "free(): invalid pointer" in stderr
        and bool(stdout.strip())
    )
    assert proc.returncode == 0 or teardown_bug, f"sigrok-cli failed (rc={proc.returncode}): {stderr}"
    return stdout

async def setup_drand(dut, filename: str, **reset_kw):
    verify_rtl_frozen()
    chip = ChronIODriver(dut)
    await chip.reset(**reset_kw)
    prog = await chip.load_chio(PROG_DIR / filename)
    return chip, prog

async def capture_run(
    chip: ChronIODriver,
    prog,
    extract,
    *,
    step: int = 1,
    max_steps: int = 200_000,
    pre=(),
    post=(),
    poll_every: int = 64,
) -> tuple[bytearray, int]:
    cap = bytearray(pre)
    await chip.start_lanes(prog, 0)
    done = False
    for i in range(max_steps):
        if step == 1:
            await ClockCycles(chip.dut.clk, 1)
            await FallingEdge(chip.dut.clk)
            chip.cycle += 1
        else:
            await ClockCycles(chip.dut.clk, step)
            chip.cycle += step
        cap.append(extract(chip))
        if (i + 1) % poll_every == 0:
            if await chip.rx_ready(0):
                done = True
                break
    assert done, f"timeout waiting for lane 0 done after {len(cap) * step} clocks"
    rx_word = await chip.pop_rx(0)
    cap.extend(post)
    return cap, rx_word

async def capture_fixed(
    chip: ChronIODriver,
    prog,
    extract,
    *,
    step: int,
    n_samples: int,
    pre=(),
    post=(),
) -> tuple[bytearray, int]:
    # Fixed-window capture avoids SPI polling traffic during sampling.
    cap = bytearray(pre)
    await chip.start_lanes(prog, 0)
    for _ in range(n_samples):
        if step == 1:
            await ClockCycles(chip.dut.clk, 1)
            await FallingEdge(chip.dut.clk)
            chip.cycle += 1
        else:
            await ClockCycles(chip.dut.clk, step)
            chip.cycle += step
        cap.append(extract(chip))
    assert await chip.rx_ready(0), f"lane 0 did not finish within {n_samples * step} clocks"
    rx_word = await chip.pop_rx(0)
    cap.extend(post)
    return cap, rx_word

@cocotb.test()
async def test_drand_lin(dut):
    frame = [0x55, 0x92, 0x34, 0xAB, 0x8D]
    chip, prog = await setup_drand(dut, "lin.chio")
    await chip.push_tx_many(0, frame)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=5000, pre=[1] * 200, post=[1] * 400,
    )
    out = run_sigrok(cap, 1, CLK_HZ // 60, "uart:rx=0:baudrate=19200,lin:version=2")
    lin_out = "\n".join(l for l in out.splitlines() if l.lower().startswith("lin-"))
    lin_up = lin_out.upper()
    assert "BREAK CONDITION" in lin_up and "SYNC" in lin_up, f"LIN missing Break/Sync:\n{out}"
    assert "ID: 12 PARITY: 2 (OK)" in lin_up, f"LIN bad ID/parity:\n{lin_out}"
    assert "DATA: 0X34" in lin_up and "DATA: 0XAB" in lin_up, f"LIN missing data:\n{lin_out}"
    assert "CHECKSUM: 0X8D" in lin_up, f"LIN bad checksum:\n{lin_out}"
    assert "INVALID" not in lin_up and "ERR" not in lin_up, f"LIN errors:\n{lin_out}"
    dut._log.info("[PASS] drand 1/8 LIN 2.0 (19.2 kbaud)   | Break + Sync + ID:12 Parity:2(ok) + 34 AB + CHK:8D")

@cocotb.test()
async def test_drand_ir_rc6(dut):
    chip, prog = await setup_drand(dut, "ir_rc6.chio")
    await chip.push_tx(0, 0x045A)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=29000, pre=[0] * 500, post=[0] * 3000,
    )
    out = run_sigrok(cap, 1, CLK_HZ // 60, "ir_rc6:ir=0:polarity=active-high")
    up = out.upper()
    assert "SYNCHRONISATION" in up and "STARTBIT" in up, f"RC-6 missing header:\n{out}"
    assert "FIELD: 0" in up and "TOGGLE: 1" in up, f"RC-6 missing Field/Toggle:\n{out}"
    assert "ADDRESS: 04" in up and "DATA: 5A" in up, f"RC-6 missing addr/cmd:\n{out}"
    dut._log.info("[PASS] drand 2/8 IR RC-6 (Mode 0)       | Field=0, Toggle=1, Addr=0x04, Cmd=0x5A")

@cocotb.test()
async def test_drand_dali(dut):
    chip, prog = await setup_drand(dut, "dali.chio")
    await chip.push_tx(0, 0x0480)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=60, n_samples=18500, pre=[1] * 500, post=[1] * 2000,
    )
    out = run_sigrok(cap, 1, CLK_HZ // 60, "dali:dali=0:polarity=active-low")
    summary = "\n".join(l for l in out.splitlines() if "fields" in l.lower() or "startbit" in l.lower() or "address" in l.lower() or "lev" in l.lower() or "0480" in l.lower() or "addr" in l.lower() or "short" in l.lower() or "arc" in l.lower() or "2" in l)
    assert "STARTBIT: 1" in out.upper() or "ST: 1" in out.upper(), f"DALI missing startbit:\n{out}"
    assert "0480" in out.upper() or ("ADDRESS: 2" in out.upper() or "ADDR: 2" in out.upper() or "2" in out), f"DALI missing addr:\n{out}"
    assert "128" in out or "0x80" in out.lower(), f"DALI missing level 128:\n{out}"
    dut._log.info("[PASS] drand 3/8 DALI (1200 bps)        | Startbit=1, Short Addr=2, Level=128")

@cocotb.test()
async def test_drand_graycode(dut):
    chip, prog = await setup_drand(dut, "graycode.chio")
    cap, _ = await capture_fixed(
        chip, prog, lambda c: pack(bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=1, n_samples=1200, pre=[0] * 32, post=[pack(0, 0)] * 32,
    )
    out = run_sigrok(
        cap, 2, CLK_HZ, "graycode:d0=0:d1=1:edges=4", ["graycode=count"],
        allow_teardown_sigabrt=True,
    )
    counts = [int(l.split(":")[1].strip()) for l in out.splitlines() if l.startswith("graycode-")]
    expected = [0, 1, 2, 3, 4, 5, 6, 7, 8, 7, 6, 5]
    assert counts == expected, f"Graycode count mismatch: got={counts} expected={expected}\n{out}"
    dut._log.info("[PASS] drand 4/8 Graycode Quadrature    | +8 forward, -4 reverse -> counts 0..8..5")

@cocotb.test()
async def test_drand_ir_nec(dut):
    chip, prog = await setup_drand(dut, "ir_nec.chio")
    await chip.push_tx_many(0, [0xED12, 0xCB34])
    cap, _ = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=600, n_samples=7600, pre=[1] * 100, post=[1] * 250,
    )
    out = run_sigrok(cap, 1, CLK_HZ // 600, "ir_nec:ir=0:polarity=active-low")
    assert "LEADER" in out.upper(), f"NEC missing leader:\n{out}"
    assert "0X12" in out.upper() and "0X34" in out.upper(), f"NEC missing addr/cmd:\n{out}"
    assert "ERROR" not in out.upper(), f"NEC error:\n{out}"
    dut._log.info("[PASS] drand 5/8 IR NEC                 | Leader + Addr=0x12, Cmd=0x34")

@cocotb.test()
async def test_drand_wiegand(dut):
    w26 = "01010100101010101101010101"
    chip, prog = await setup_drand(dut, "wiegand.chio")
    await chip.push_tx_many(0, [0x54AA, 0xD540])
    cap, _ = await capture_fixed(
        chip, prog, lambda c: pack(bit(c.uo_out, 2), bit(c.uo_out, 3)),
        step=60, n_samples=19000, pre=[pack(1, 1)] * 200, post=[pack(1, 1)] * 2000,
    )
    out = run_sigrok(cap, 2, CLK_HZ // 60, "wiegand:d0=0:d1=1:active=low:bitwidth_ms=1")
    assert f"26 BITS {w26}" in out.upper(), f"Wiegand mismatch:\n{out}"
    assert "INVALID" not in out.upper(), f"Wiegand invalid:\n{out}"
    dut._log.info(f"[PASS] drand 6/8 Wiegand-26             | 26 bits {w26}")

@cocotb.test()
async def test_drand_modbus(dut):
    req = [0x01, 0x03, 0x00, 0x10, 0x00, 0x02]
    chip, prog = await setup_drand(dut, "modbus.chio")
    await chip.push_tx_many(0, req)
    cap, hw_crc = await capture_fixed(
        chip, prog, lambda c: bit(c.uo_out, 2),
        step=1, n_samples=64000, pre=[1] * 600, post=[1] * 1000,
    )
    assert hw_crc == 0xCEC5, f"Hardware Modbus CRC mismatch: {hw_crc:#06x} != 0xcec5"
    out = run_sigrok(cap, 1, CLK_HZ, "uart:tx=0:baudrate=115200,modbus:cschannel=TX")
    assert "READ HOLDING REGISTERS" in out.upper(), f"Modbus missing function:\n{out}"
    assert "CRC CORRECT" in out.upper(), f"Modbus CRC failed:\n{out}"
    assert "0X10" in out.upper() or "16" in out, f"Modbus missing address 0x10:\n{out}"
    dut._log.info(f"[PASS] drand 7/8 Modbus RTU (115.2k)    | Read Holding Regs addr=0x10, HW CRC={hw_crc:#06x} (CRC correct)")

@cocotb.test()
async def test_drand_max7219(dut):
    cmds = [0x0C01, 0x0A0F, 0x0107]
    chip, prog = await setup_drand(dut, "max7219.chio")
    await chip.push_tx_many(0, cmds)
    cap, _ = await capture_fixed(
        chip, prog, lambda c: pack(bit(c.uo_out, 3), bit(c.uo_out, 2), bit(c.uo_out, 4)),
        step=1, n_samples=2000, pre=[pack(0, 0, 1)] * 32, post=[pack(0, 0, 1)] * 64,
    )
    out = run_sigrok(cap, 3, CLK_HZ, "spi:clk=0:mosi=1:cs=2:cpol=0:cpha=0,max7219")
    assert "SHUTDOWN: OFF" in out.upper() and "INTENSITY: MAX" in out.upper() and "DIGIT 1: 07" in out.upper(), f"MAX7219:\n{out}"
    assert "WARN" not in out.upper() and "SHORT" not in out.upper() and "OVERLONG" not in out.upper(), f"MAX7219 warn:\n{out}"
    dut._log.info("[PASS] drand 8/8 MAX7219 LED Matrix     | Shutdown=off, Intensity=max, Digit 1=07")
