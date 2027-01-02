"""Pin capture and sigrok-cli helpers for protocol tests."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path

from cocotb.triggers import ClockCycles, FallingEdge

from verification.common.driver import ChronIODriver

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PROTO_DIR = REPO / "sw" / "protocols"
SERIAL_DIR = PROTO_DIR / "serial"
NETWORK_DIR = PROTO_DIR / "network"
DEBUG_DIR = PROTO_DIR / "debug"
PULSE_DIR = PROTO_DIR / "pulse"
AUDIO_DIR = PROTO_DIR / "audio"
DEVICES_DIR = PROTO_DIR / "devices"
COMMIT_FILE = REPO / "verification" / "drand" / "commitment.json"
RTL_FILE = REPO / "src" / "project.v"

CLK_HZ = 60_000_000
SAMPLE_RATE = CLK_HZ

def bit(value: int, n: int) -> int:
    return (value >> n) & 1

get_bit = bit

def pack(*bits: int) -> int:
    return sum((b & 1) << i for i, b in enumerate(bits))

def pack_bus(clk_bit: int, data8: int) -> bytes:
    """Pack CLK on ch0 and D0..D7 on ch1..ch8 (2 bytes little-endian per sample)."""
    v = (clk_bit & 1) | ((data8 & 0xFF) << 1)
    return v.to_bytes(2, "little")

def from_first_one(samples: list[int]) -> list[int]:
    return samples[samples.index(1):] if 1 in samples else []

def run_lengths(samples: list[int]) -> list[int]:
    return [len(list(group)) for _, group in groupby(samples)]

def verify_rtl_frozen() -> None:
    commit = json.loads(COMMIT_FILE.read_text(encoding="utf-8"))
    h = hashlib.sha256(RTL_FILE.read_bytes()).hexdigest()
    assert h == commit["rtl_sha256"], (
        f"RTL hash mismatch vs commitment.json! got={h} expected={commit['rtl_sha256']}"
    )

async def setup_proto(
    dut,
    filename: str,
    *,
    prog_dir: Path = PROTO_DIR,
    check_frozen: bool = False,
    replace=None,
    **reset_kw,
):
    if check_frozen:
        verify_rtl_frozen()
    chip = ChronIODriver(dut)
    await chip.reset(**reset_kw)
    prog = await chip.load_chio(prog_dir / filename, replace=replace)
    return chip, prog

async def start_target_then_controller(chip: ChronIODriver, prog, wait: int = 16) -> None:
    await chip.start_lanes(prog, 1)
    await chip.tick(wait)
    await chip.start_lanes(prog, 0)

async def pop_done(chip: ChronIODriver, lane: int = 0) -> None:
    tok = await chip.pop_rx(lane)
    assert tok == 0xCAFE, f"unexpected completion token: {tok:#06x}"

@contextmanager
def capture_pins(extract, *, pre=(), post=()):
    cap = bytearray(pre)
    armed = False
    orig_start = ChronIODriver.start_lanes
    orig_tick = ChronIODriver.tick

    async def wrapped_start(self, prog, *lanes):
        nonlocal armed
        armed = True
        await orig_start(self, prog, *lanes)

    async def wrapped_tick(self, cycles: int = 1):
        if not armed or cycles <= 0:
            return await orig_tick(self, cycles)
        for _ in range(cycles):
            await orig_tick(self, 1)
            cap.append(extract(self))

    ChronIODriver.start_lanes = wrapped_start
    ChronIODriver.tick = wrapped_tick
    try:
        yield cap
    finally:
        ChronIODriver.start_lanes = orig_start
        ChronIODriver.tick = orig_tick
        if post:
            cap.extend(post)

async def capture_fixed(
    chip: ChronIODriver,
    prog,
    extract,
    *,
    step: int,
    n_samples: int,
    pre=b"",
    post=b"",
    per_cycle_hook=None,
    drive_after_hook: bool = False,
    check_done: bool = True,
    pop_token: bool = True,
):
    # Fixed-window capture avoids SPI polling traffic during sampling.
    cap = list(pre) if not pop_token else bytearray(pre)
    await chip.start_lanes(prog, 0)
    for _ in range(n_samples):
        if step == 1:
            await ClockCycles(chip.dut.clk, 1)
            await FallingEdge(chip.dut.clk)
            chip.cycle += 1
            if per_cycle_hook is not None:
                per_cycle_hook(chip)
                if drive_after_hook:
                    chip.drive_inputs()
        else:
            await ClockCycles(chip.dut.clk, step)
            chip.cycle += step
        val = extract(chip)
        if isinstance(val, (bytes, bytearray)):
            cap.extend(val)
        else:
            cap.append(val)
    if check_done:
        assert await chip.rx_ready(0), f"lane 0 did not finish within {n_samples * step} clocks"
    if pop_token:
        rx_word = await chip.pop_rx(0)
        assert rx_word == 0xCAFE, f"unexpected completion token: {rx_word:#06x}"
        cap.extend(post)
        return cap, rx_word
    if post:
        cap.extend(post)
    return cap

def run_sigrok(
    samples: bytes | bytearray,
    numchannels: int,
    decoder_stack: str,
    annotations: list[str] | None = None,
    *,
    samplerate: int = SAMPLE_RATE,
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
    teardown_bug = (
        allow_teardown_sigabrt
        and proc.returncode == -6
        and "free(): invalid pointer" in stderr
        and bool(stdout.strip())
    )
    assert proc.returncode == 0 or teardown_bug, f"sigrok-cli failed (rc={proc.returncode}): {stderr}"
    return stdout

def parse_hex_bytes(out: str, prefix: str) -> list[int]:
    return [int(h, 16) for h in re.findall(rf"{prefix}-\d+:\s*([0-9A-Fa-f]{{2}})\b", out)]

def make_uart_extractor(pin_bit: int = 2):
    armed = False

    def extract(c: ChronIODriver) -> int:
        nonlocal armed
        lvl = bit(c.uo_out, pin_bit)
        if not armed and lvl == 1:
            armed = True
        return lvl if armed else 1

    return extract

def split_idle_frames(cap: bytearray, clk_bit: int = 0, min_idle: int = 40) -> list[bytearray]:
    frames: list[bytearray] = []
    cur = bytearray()
    idle = 0
    for s in cap:
        if bit(s, clk_bit) == 1:
            idle += 1
        else:
            if idle >= min_idle and cur:
                frames.append(cur)
                cur = bytearray()
            idle = 0
        if idle < min_idle:
            cur.append(s)
    if cur:
        frames.append(cur)
    return [f for f in frames if any(bit(s, clk_bit) == 0 for s in f)]
