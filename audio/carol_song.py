"""4-lane polyphonic 'Carol of the Bells' score, hardware command compiler, and WAV renderer.

Matches `audio/carol_synth.chio` running on ChronIO at CLK_HZ = 2.88 MHz
(48 kHz audio * 60 clocks/sample) with per-voice duty-cycle attacks
(25% / 50% / 25% / 12.5%) and hardware exponential PWM bell decay computed
natively by ChronIO's ALU.

Exports `build_song_streams()` and `decay_widths()` so the future cocotb RTL
verification script can feed the exact same 16-bit TX FIFO streams and verify
every single pulse width cycle-for-cycle.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

# ==================== HARDWARE & TIMING CONSTANTS ====================

CLK_HZ = 2_880_000
SAMPLE_RATE = 48_000
CLKS_PER_SAMPLE = CLK_HZ // SAMPLE_RATE  # 60 clocks per 48 kHz sample

BPM = 160
EIGHTH_CLKS = round(CLK_HZ * (60.0 / BPM) / 2.0)  # 540,000 clks (0.1875 s)
BAR_EIGHTHS = 6                                   # 3/4 time = 6 eighth notes/bar
TOTAL_BARS = 25                                   # 25 bars (2-bar ringing finale) = 28.125 s
TOTAL_EIGHTHS = TOTAL_BARS * BAR_EIGHTHS          # 150 eighths
TOTAL_CLKS = TOTAL_EIGHTHS * EIGHTH_CLKS          # 81,000,000 clks
TAIL_SECONDS = 0.5

DUTY_SHIFTS = (2, 1, 2, 3)   # L0=25%, L1=50%, L2=25%, L3=12.5%
DECAY_SHIFTS = (6, 7, 7, 8)  # per-cycle exponential decay shift K
MIN_HI = 48                  # minimum high pulse width (matches carol_synth.chio)
MIN_REST = 200               # safe margin above pull/loop overhead
MAX_TPER = 25_000            # safely below 32768 signed 16-bit wrap limit
REST_FLAG = 0x8000

VOICE_WEIGHTS = (1.0, 0.85, 1.0, 0.9)
VOICE_NAMES = (
    "L0 Ostinato (25%, >>6)",
    "L1 Bass     (50%, >>7)",
    "L2 Melody   (25%, >>7)",
    "L3 Chimes (12.5%, >>8)",
)

SEMITONES = {
    "C": 0, "C#": 1, "Db": 1,
    "D": 2, "D#": 3, "Eb": 3,
    "E": 4,
    "F": 5, "F#": 6, "Gb": 6,
    "G": 7, "G#": 8, "Ab": 8,
    "A": 9, "A#": 10, "Bb": 10,
    "B": 11,
}


def note_hz(name: str) -> float:
    """Equal-temperament frequency (A4 = 440.0 Hz)."""
    pitch = name[:-1]
    octave = int(name[-1])
    midi = (octave + 1) * 12 + SEMITONES[pitch]
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def decay_widths(period: int, n_cycles: int, duty_shift: int, decay_shift: int) -> np.ndarray:
    """Bit-exact integer recurrence matching `carol_synth.chio` bell decay."""
    t_hi = period >> duty_shift
    out = np.empty(n_cycles, dtype=np.int64)
    for i in range(n_cycles):
        out[i] = t_hi
        step = t_hi >> decay_shift
        if step == 0:
            step = 1
        cand = t_hi - step
        if cand >= MIN_HI:
            t_hi = cand
    return out


# ==================== 4-VOICE SCORE (G MINOR, 3/4 TIME) ====================

OSTINATO = [("Bb4", 2), ("A4", 1), ("Bb4", 1), ("G4", 2)]

# Voice 0: Iconic 4-note ostinato throughout, resolving on ringing 2-bar G4
voice0 = (
    OSTINATO * 23
    + [("G4", 12)]
)

# Voice 1: Descending bass (G3 -> F3 -> Eb3 -> D3), pulsing in bars 13-16
voice1 = (
    # Bars 1-4: silent intro
    [(None, 24)]
    # Bars 5-8: bass enters
    + [("G3", 6), ("F3", 6), ("Eb3", 6), ("D3", 6)]
    # Bars 9-12: sustained descent
    + [("G3", 6), ("F3", 6), ("Eb3", 6), ("D3", 6)]
    # Bars 13-16: rhythmic quarter-note pulse
    + [("G3", 2)] * 3 + [("F3", 2)] * 3 + [("Eb3", 2)] * 3 + [("D3", 2)] * 3
    # Bars 17-20: sustained descent under scale runs
    + [("G3", 6), ("F3", 6), ("Eb3", 6), ("D3", 6)]
    # Bars 21-25: grand finale cadence -> ringing 2-bar G3
    + [("G3", 6), ("F3", 6), ("D3", 6), ("G3", 12)]
)

# Voice 2: Upper harmony in 3rds, soaring melody, ascending G melodic minor runs
voice2 = (
    # Bars 1-8: silent
    [(None, 24), (None, 24)]
    # Bars 9-12: harmony a third above the ostinato
    + [("D5", 2), ("C5", 1), ("D5", 1), ("Bb4", 2)]
    + [("C5", 2), ("Bb4", 1), ("C5", 1), ("A4", 2)]
    + [("Bb4", 2), ("A4", 1), ("Bb4", 1), ("G4", 2)]
    + [("A4", 2), ("G4", 1), ("A4", 1), ("F#4", 2)]
    # Bars 13-16: soaring melody ("Merry, merry, merry, merry Christmas!")
    + [("D5", 2), ("D5", 1), ("D5", 1), ("C5", 1), ("Bb4", 1)]
    + [("C5", 2), ("C5", 1), ("C5", 1), ("Bb4", 1), ("A4", 1)]
    + [("Bb4", 2), ("Bb4", 1), ("Bb4", 1), ("A4", 1), ("G4", 1)]
    + [("A4", 2), ("A4", 1), ("G4", 1), ("F#4", 2)]
    # Bars 17-20: ascending melodic-minor runs
    + [("D4", 1), ("E4", 1), ("F#4", 1), ("G4", 1), ("A4", 1), ("Bb4", 1)]
    + [("C5", 1), ("D5", 1), ("C5", 2), ("Bb4", 2)]
    + [("D4", 1), ("E4", 1), ("F#4", 1), ("G4", 1), ("A4", 1), ("Bb4", 1)]
    + [("C5", 1), ("D5", 1), ("C5", 2), ("A4", 2)]
    # Bars 21-25: grand finale -> ringing 2-bar Bb4
    + [("D5", 2), ("C5", 1), ("D5", 1), ("Bb4", 2)]
    + [("C5", 2), ("Bb4", 1), ("C5", 1), ("A4", 2)]
    + [("A4", 2), ("G4", 1), ("A4", 1), ("F#4", 2)]
    + [("Bb4", 12)]
)

# Voice 3: High bell chimes & octave reinforcement
voice3 = (
    # Bars 1-12: silent
    [(None, 24), (None, 24), (None, 24)]
    # Bars 13-16: high sustained bells
    + [("G5", 6), ("F5", 6), ("Eb5", 6), ("D5", 6)]
    # Bars 17-20: ringing bell octaves/fifths
    + [("G5", 2), ("D5", 2), ("G5", 2)]
    + [("F5", 2), ("C5", 2), ("F5", 2)]
    + [("Eb5", 2), ("Bb4", 2), ("Eb5", 2)]
    + [("D5", 2), ("A4", 2), ("D5", 2)]
    # Bars 21-25: grand finale -> ringing 2-bar G5
    + [("G5", 6), ("F5", 6), ("D5", 6), ("G5", 12)]
)

VOICE_SCORES = [voice0, voice1, voice2, voice3]


# ==================== HARDWARE COMMAND COMPILER ====================

def emit_rest(clks: int) -> list[tuple[int, int]]:
    """Split an exact clock rest into (0x8000 | step, count) pairs with MIN_REST <= step <= MAX_TPER."""
    assert clks >= MIN_REST, f"Rest too short: {clks} clks < {MIN_REST}"
    if clks <= MAX_TPER:
        return [(REST_FLAG | clks, 1)]

    chunk = 20_000
    q, r = divmod(clks, chunk)
    cmds: list[tuple[int, int]] = []
    if 0 < r < MIN_REST:
        q -= 1
        if q > 0:
            cmds.append((REST_FLAG | chunk, q))
        half = chunk // 2
        cmds.append((REST_FLAG | half, 1))
        cmds.append((REST_FLAG | (half + r), 1))
    else:
        if q > 0:
            cmds.append((REST_FLAG | chunk, q))
        if r > 0:
            cmds.append((REST_FLAG | r, 1))
    return cmds


def compile_voice_cmds(
    score: list[tuple[str | None, int]],
    duty_shift: int,
) -> list[tuple[int, ...]]:
    """Compile one voice score into exact `(period, count)` commands plus `(0,)` halt sentinel."""
    total_eighths = sum(dur for _, dur in score)
    assert total_eighths == TOTAL_EIGHTHS, f"Expected {TOTAL_EIGHTHS} eighths, got {total_eighths}"

    cmds: list[tuple[int, ...]] = []
    n_notes = len(score)
    for idx, (note, eighths) in enumerate(score):
        seg_clks = eighths * EIGHTH_CLKS
        if note is None:
            cmds.extend(emit_rest(seg_clks))
            continue

        period = round(CLK_HZ / note_hz(note))
        assert MIN_REST <= period <= MAX_TPER, f"Period out of range for {note}: {period}"
        init_hi = period >> duty_shift
        assert init_hi >= MIN_HI, f"Initial t_hi too small for {note}: {init_hi} < {MIN_HI}"

        is_final_chord = idx == n_notes - 1
        gap_target = 0 if is_final_chord else min(28_800, seg_clks // 12)
        n_cycles = (seg_clks - gap_target) // period
        rem_clks = seg_clks - n_cycles * period

        while rem_clks < MIN_REST:
            n_cycles -= 1
            rem_clks += period

        assert n_cycles >= 1, f"Zero cycles for {note}"
        cmds.append((period, n_cycles))
        cmds.extend(emit_rest(rem_clks))

    cmds.append((0,))
    return cmds


def build_song_cmds() -> list[list[tuple[int, ...]]]:
    """Return compiled `(cmd, count)` command lists for all 4 lanes."""
    return [compile_voice_cmds(score, ds) for score, ds in zip(VOICE_SCORES, DUTY_SHIFTS)]


def build_song_streams() -> list[list[int]]:
    """Return flat 16-bit TX FIFO word streams for all 4 lanes (ready for cocotb/ISS)."""
    streams: list[list[int]] = []
    for cmds in build_song_cmds():
        words: list[int] = []
        for cmd in cmds:
            words.extend(cmd)
        streams.append(words)
    return streams


# ==================== HARDWARE-EXACT DECAYING PWM WAV RENDERER ====================

def _tone_bin_averages(
    start_clk: int,
    period: int,
    n_cycles: int,
    duty_shift: int,
    decay_shift: int,
    n_samples: int,
) -> tuple[int, int, np.ndarray]:
    """Integrate exact HIGH-clock overlap per 60-clock 48 kHz bin using exact decaying `t_hi[k]`."""
    widths = decay_widths(period, n_cycles, duty_shift, decay_shift)
    dur_clks = period * n_cycles
    end_clk = start_clk + dur_clks
    s0 = start_clk // CLKS_PER_SAMPLE
    s1 = min(n_samples, (end_clk + CLKS_PER_SAMPLE - 1) // CLKS_PER_SAMPLE)

    prefix_high = np.empty(n_cycles + 1, dtype=np.int64)
    prefix_high[0] = 0
    np.cumsum(widths, out=prefix_high[1:])

    edges = np.clip(
        np.arange(s0, s1 + 1, dtype=np.int64) * CLKS_PER_SAMPLE - start_clk,
        0,
        dur_clks,
    )
    cyc = edges // period
    rem = edges - cyc * period

    # At x == dur_clks, cyc == n_cycles and rem == 0; clamp index safely for widths lookup.
    safe_cyc = np.minimum(cyc, n_cycles - 1)
    cum_high = prefix_high[cyc] + np.where(cyc < n_cycles, np.minimum(rem, widths[safe_cyc]), 0)
    highs = cum_high[1:] - cum_high[:-1]
    return s0, s1, highs.astype(np.float32) / float(CLKS_PER_SAMPLE)


def _dc_block(x: np.ndarray, r: float = 0.996) -> np.ndarray:
    """First-order AC coupling capacitor model: y[n] = x[n] - x[n-1] + r * y[n-1]."""
    x_list = x.tolist()
    y_list = [0.0] * len(x_list)
    prev_x = 0.0
    prev_y = 0.0
    for i, xi in enumerate(x_list):
        yi = xi - prev_x + r * prev_y
        y_list[i] = yi
        prev_x = xi
        prev_y = yi
    return np.asarray(y_list, dtype=np.float32)


def _rc_lowpass(x: np.ndarray, cutoff_hz: float = 4500.0) -> np.ndarray:
    """First-order analog RC low-pass filter: y[n] = y[n-1] + alpha * (x[n] - y[n-1])."""
    alpha = 1.0 - math.exp(-2.0 * math.pi * cutoff_hz / SAMPLE_RATE)
    x_list = x.tolist()
    y_list = [0.0] * len(x_list)
    prev_y = 0.0
    for i, xi in enumerate(x_list):
        prev_y += alpha * (xi - prev_y)
        y_list[i] = prev_y
    return np.asarray(y_list, dtype=np.float32)


def render_wav(out_path: Path) -> None:
    all_cmds = build_song_cmds()
    tail_samples = round(TAIL_SECONDS * SAMPLE_RATE)
    total_samples = TOTAL_CLKS // CLKS_PER_SAMPLE + tail_samples

    mix = np.zeros(total_samples, dtype=np.float32)
    print(f"Carol of the Bells — 4-Lane ChronIO Bell Synth ({CLK_HZ / 1e6:.2f} MHz, {SAMPLE_RATE} Hz)")
    print(f"Duration: {TOTAL_CLKS / CLK_HZ:.3f} s (+{TAIL_SECONDS:.1f} s tail), {TOTAL_BARS} bars @ {BPM} BPM\n")

    for lane, (cmds, ds, ks, weight, label) in enumerate(
        zip(all_cmds, DUTY_SHIFTS, DECAY_SHIFTS, VOICE_WEIGHTS, VOICE_NAMES)
    ):
        lane_sig = np.zeros(total_samples, dtype=np.float32)
        clk_pos = 0
        periods_used: list[int] = []
        min_init_hi = 1 << 30
        for cmd in cmds:
            w0 = cmd[0]
            if w0 == 0:
                break
            cnt = cmd[1]
            if w0 & REST_FLAG:
                clk_pos += (w0 & 0x7FFF) * cnt
            else:
                periods_used.append(w0)
                min_init_hi = min(min_init_hi, w0 >> ds)
                s0, s1, seg = _tone_bin_averages(clk_pos, w0, cnt, ds, ks, total_samples)
                lane_sig[s0:s1] += seg
                clk_pos += w0 * cnt

        assert clk_pos == TOTAL_CLKS, f"Lane {lane} drift: {clk_pos} != {TOTAL_CLKS}"
        words = sum(len(c) for c in cmds)
        print(
            f"  {label:<22s} | clks={clk_pos:,} (drift=0) | "
            f"words={words:3d} | period=[{min(periods_used)}, {max(periods_used)}] | min_hi0={min_init_hi}"
        )
        mix += weight * _dc_block(lane_sig)

    filtered = _rc_lowpass(mix, cutoff_hz=4500.0)
    peak = float(np.max(np.abs(filtered)))
    pcm = np.clip(filtered * (0.88 / peak), -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())

    print(f"\nSaved {out_path} ({out_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    render_wav(Path(__file__).resolve().parent / "carol_of_the_bells.wav")
