"""4-lane polyphonic 'Gymnopedie No. 1' (Erik Satie) score, compiler, and warm stereo WAV renderer.

Matches `audio/gymnopedie_synth.chio` running on ChronIO at CLK_HZ = 1.92 MHz
(48 kHz audio * 40 clocks/sample) with per-cycle hardware Attack-Decay (AD)
PWM envelopes computed natively by ChronIO's ALU.

Post-silicon analog signal chain (modeled in Python for playback):
  - Exact 40-clock bin-average PWM integration (no aliasing shortcuts)
  - AC-coupling DC blocker (r = 0.997)
  - 3-pole warm analog RC low-pass per voice (750 / 920 / 920 / 1250 Hz)
  - Stereo panning across the 4 voices
  - Warm damped Schroeder concert-hall reverb (~28% wet; bypass with --dry)

Exports `build_song_streams()` and `ad_widths()` so ISS/cocotb verification can
feed the exact same 16-bit TX FIFO streams and verify every pulse width to the
single clock cycle.
"""

from __future__ import annotations

import argparse
import math
import wave
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

# ==================== HARDWARE & TIMING CONSTANTS ====================

CLK_HZ = 1_920_000
SAMPLE_RATE = 48_000
CLKS_PER_SAMPLE = CLK_HZ // SAMPLE_RATE  # 40 clocks per 48 kHz sample

BPM = 72
BEAT_CLKS = round(CLK_HZ * 60.0 / BPM)   # 1,600,000 clks (exact 40,000 samples/beat)
BAR_BEATS = 3                            # 3/4 time
TOTAL_BARS = 21                          # 21 bars (2-bar ringing final Dmaj7) = 52.500 s
TOTAL_BEATS = TOTAL_BARS * BAR_BEATS     # 63 beats
TOTAL_CLKS = TOTAL_BEATS * BEAT_CLKS     # 100,800,000 clks
TAIL_SECONDS = 2.5                       # lush concert-hall reverb tail
FADE_SECONDS = 0.5                       # smooth fade-out at end of tail

ATK_SHIFTS = (2, 3, 3, 3)   # L0 bass >>2, L1..L3 pads & melody >>3
DEC_SHIFTS = (8, 9, 9, 9)   # L0 bass >>8, L1..L3 pads & melody >>9
MIN_HI = 48                 # matches gymnopedie_synth.chio MIN_HI
MIN_REST = 200              # safe margin above pull/loop overhead
MAX_TPER = 27_000           # safely below 32768 signed 16-bit wrap limit
REST_FLAG = 0x8000

VOICE_LP_HZ = (750.0, 920.0, 920.0, 1250.0)
VOICE_PAN = (
    (0.50 * 0.95, 0.50 * 0.95),  # L0 Bass: centered, warm foundation
    (0.68 * 0.78, 0.32 * 0.78),  # L1 Lower pad: gentle left
    (0.32 * 0.78, 0.68 * 0.78),  # L2 Upper pad: gentle right
    (0.44 * 1.05, 0.56 * 1.05),  # L3 Melody: slightly right of center
)
VOICE_NAMES = (
    "L0 Bass      (50%,   a>>2 d>>8)",
    "L1 Lower Pad (50%,   a>>3 d>>9)",
    "L2 Upper Pad (50%,   a>>3 d>>9)",
    "L3 Melody    (37.5%, a>>3 d>>9)",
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


def peak_hi_for_lane(period: int, lane: int) -> int:
    """Peak high pulse width matching `gymnopedie_synth.chio`."""
    if lane == 3:
        return (period >> 2) + (period >> 3)  # 37.5%
    return period >> 1                        # 50%


def ad_widths(period: int, n_cycles: int, lane: int) -> np.ndarray:
    """Bit-exact integer recurrence matching `gymnopedie_synth.chio` AD envelope."""
    t_hi = MIN_HI
    peak = peak_hi_for_lane(period, lane)
    atk_shift = ATK_SHIFTS[lane]
    dec_shift = DEC_SHIFTS[lane]
    in_attack = True

    out = np.empty(n_cycles, dtype=np.int64)
    for i in range(n_cycles):
        out[i] = t_hi
        if in_attack:
            step = (peak - t_hi) >> atk_shift
            if step < 4:
                step = 4
            cand = t_hi + step
            if cand < peak:
                t_hi = cand
            else:
                t_hi = peak
                in_attack = False
        else:
            step = t_hi >> dec_shift
            if step == 0:
                step = 1
            cand = t_hi - step
            if cand >= MIN_HI:
                t_hi = cand
    return out


# ==================== 4-VOICE SCORE (D MAJOR, 3/4 TIME, 21 BARS) ====================

# Lane 0: Warm bass foundation (G2 - D2 alternation, then modal shift, final D2 pedal)
voice0 = (
    # Bars 1-4 (intro)
    [("G2", 3), ("D2", 3), ("G2", 3), ("D2", 3)]
    # Bars 5-8 (Theme A)
    + [("G2", 3), ("D2", 3), ("G2", 3), ("D2", 3)]
    # Bars 9-12 (Theme B)
    + [("F#2", 3), ("B2", 3), ("E2", 3), ("E2", 3)]
    # Bars 13-16 (Theme C)
    + [("A2", 3), ("B2", 3), ("E2", 3), ("A2", 3)]
    # Bars 17-21 (reprise & 2-bar final Dmaj7)
    + [("G2", 3), ("D2", 3), ("G2", 3), ("D2", 6)]
)

# Lane 1: Lower chord pad (beats 2-3 of each bar)
voice1 = (
    # Bars 1-4
    [(None, 1), ("B3", 2), (None, 1), ("A3", 2)] * 2
    # Bars 5-8
    + [(None, 1), ("B3", 2), (None, 1), ("A3", 2), (None, 1), ("B3", 2), (None, 1), ("F#3", 2)]
    # Bars 9-12
    + [(None, 1), ("A3", 2), (None, 1), ("D4", 2), (None, 1), ("G3", 2), (None, 1), ("G3", 2)]
    # Bars 13-16
    + [(None, 1), ("E3", 2), (None, 1), ("F#3", 2), (None, 1), ("G3", 2), (None, 1), ("G3", 2)]
    # Bars 17-21
    + [(None, 1), ("B3", 2), (None, 1), ("A3", 2), (None, 1), ("B3", 2), ("A3", 6)]
)

# Lane 2: Upper chord pad (beats 2-3 of each bar)
voice2 = (
    # Bars 1-4
    [(None, 1), ("F#3", 2), (None, 1), ("C#4", 2)] * 2
    # Bars 5-8
    + [(None, 1), ("D4", 2), (None, 1), ("F#3", 2), (None, 1), ("F#3", 2), (None, 1), ("C#4", 2)]
    # Bars 9-12
    + [(None, 1), ("C#4", 2), (None, 1), ("F#4", 2), (None, 1), ("B3", 2), (None, 1), ("D4", 2)]
    # Bars 13-16
    + [(None, 1), ("C#4", 2), (None, 1), ("D4", 2), (None, 1), ("B3", 2), (None, 1), ("C#4", 2)]
    # Bars 17-21
    + [(None, 1), ("D4", 2), (None, 1), ("F#3", 2), (None, 1), ("F#3", 2), ("C#4", 6)]
)

# Lane 3: Slow, singing legato melody (D2..A4 register keeps warmth without buzz)
voice3 = (
    # Bars 1-4 (intro)
    [(None, 12)]
    # Bars 5-8
    + [(None, 1), ("F#4", 1), ("A4", 1), ("G4", 1), ("F#4", 1), ("C#4", 1),
       ("B3", 1), ("C#4", 1), ("D4", 1), ("A3", 3)]
    # Bars 9-12
    + [("F#3", 3), ("F#3", 3), ("F#3", 3), ("E3", 3)]
    # Bars 13-16
    + [(None, 1), ("E4", 1), ("F#4", 1), ("G4", 1), ("F#4", 1), ("D4", 1),
       ("E4", 1), ("D4", 1), ("B3", 1), ("C#4", 3)]
    # Bars 17-21
    + [(None, 1), ("F#4", 1), ("A4", 1), ("G4", 1), ("F#4", 1), ("C#4", 1),
       ("B3", 1), ("C#4", 1), ("D4", 1), ("F#4", 6)]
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


def compile_voice_cmds(score: list[tuple[str | None, int]], lane: int) -> list[tuple[int, ...]]:
    """Compile one voice score into exact `(period, count)` commands plus `(0,)` halt sentinel."""
    total_beats = sum(dur for _, dur in score)
    assert total_beats == TOTAL_BEATS, f"Lane {lane}: expected {TOTAL_BEATS} beats, got {total_beats}"

    cmds: list[tuple[int, ...]] = []
    for note, beats in score:
        seg_clks = beats * BEAT_CLKS
        if note is None:
            cmds.extend(emit_rest(seg_clks))
            continue

        period = round(CLK_HZ / note_hz(note))
        assert MIN_REST <= period <= MAX_TPER, f"Period out of range for {note}: {period}"
        peak_hi = peak_hi_for_lane(period, lane)
        assert peak_hi > MIN_HI, f"Peak t_hi too small for {note}: {peak_hi} <= {MIN_HI}"

        # Pure legato: fill the entire note duration with tone cycles, leaving only
        # the minimal safe remainder (>= MIN_REST clks, ~0.1 ms) between notes.
        n_cycles = seg_clks // period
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
    return [compile_voice_cmds(score, lane) for lane, score in enumerate(VOICE_SCORES)]


def build_song_streams() -> list[list[int]]:
    """Return flat 16-bit TX FIFO word streams for all 4 lanes (ready for cocotb/ISS)."""
    streams: list[list[int]] = []
    for cmds in build_song_cmds():
        words: list[int] = []
        for cmd in cmds:
            words.extend(cmd)
        streams.append(words)
    return streams


# ==================== HARDWARE-EXACT AD PWM & ANALOG STEREO RENDERER ====================

def _tone_bin_averages(
    start_clk: int,
    period: int,
    n_cycles: int,
    lane: int,
    n_samples: int,
) -> tuple[int, int, np.ndarray]:
    """Integrate exact HIGH-clock overlap per 40-clock 48 kHz bin using exact AD `t_hi[k]`."""
    widths = ad_widths(period, n_cycles, lane)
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

    safe_cyc = np.minimum(cyc, n_cycles - 1)
    cum_high = prefix_high[cyc] + np.where(cyc < n_cycles, np.minimum(rem, widths[safe_cyc]), 0)
    highs = cum_high[1:] - cum_high[:-1]
    return s0, s1, highs.astype(np.float32) / float(CLKS_PER_SAMPLE)


def _dc_block(x: np.ndarray, r: float = 0.997) -> np.ndarray:
    """First-order AC-coupling capacitor: y[n] = x[n] - x[n-1] + r * y[n-1]."""
    return lfilter([1.0, -1.0], [1.0, -r], x).astype(np.float32)


def _rc_lowpass_3pole(x: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """3 cascaded 1-pole analog RC low-pass filters (-18 dB/oct) for a warm, mellow timbre."""
    alpha = 1.0 - math.exp(-2.0 * math.pi * cutoff_hz / SAMPLE_RATE)
    b = [alpha]
    a = [1.0, -(1.0 - alpha)]
    y = x
    for _ in range(3):
        y = lfilter(b, a, y)
    return y.astype(np.float32)


def _damped_comb(x: np.ndarray, delay: int, feedback: float, damp: float) -> np.ndarray:
    """Schroeder comb filter with 1-pole HF damping inside the feedback loop.

    Exact rational transfer function:
      Y(z) * (1 - d*z^-1 - g*(1-d)*z^-D) = X(z) * (z^-D - d*z^-(D+1))
    """
    b = np.zeros(delay + 2, dtype=np.float64)
    b[delay] = 1.0
    b[delay + 1] = -damp
    a = np.zeros(delay + 1, dtype=np.float64)
    a[0] = 1.0
    a[1] = -damp
    a[delay] -= feedback * (1.0 - damp)
    return lfilter(b, a, x).astype(np.float32)


def _allpass(x: np.ndarray, delay: int, gain: float) -> np.ndarray:
    """Schroeder allpass diffuser: H(z) = (-g + z^-M) / (1 - g*z^-M)."""
    b = np.zeros(delay + 1, dtype=np.float64)
    b[0] = -gain
    b[delay] = 1.0
    a = np.zeros(delay + 1, dtype=np.float64)
    a[0] = 1.0
    a[delay] = -gain
    return lfilter(b, a, x).astype(np.float32)


def _hall_reverb(dry_l: np.ndarray, dry_r: np.ndarray, wet_mix: float = 0.28) -> tuple[np.ndarray, np.ndarray]:
    """Lush stereo Schroeder concert-hall reverb with warm HF damping."""
    # Mutually prime comb delays (~30-42 ms) scaled for 48 kHz, offset slightly for stereo width
    comb_delays_l = (1559, 1747, 1931, 2113)
    comb_delays_r = (1597, 1787, 1973, 2153)
    comb_feedback = 0.84
    comb_damp = 0.42
    ap_delays_l = (263, 739)
    ap_delays_r = (293, 769)
    ap_gain = 0.50

    mono_l = 0.70 * dry_l + 0.30 * dry_r
    mono_r = 0.70 * dry_r + 0.30 * dry_l

    wet_l = np.zeros_like(dry_l)
    wet_r = np.zeros_like(dry_r)
    for dl, dr in zip(comb_delays_l, comb_delays_r):
        wet_l += _damped_comb(mono_l, dl, comb_feedback, comb_damp)
        wet_r += _damped_comb(mono_r, dr, comb_feedback, comb_damp)
    wet_l *= 0.25
    wet_r *= 0.25

    for al, ar in zip(ap_delays_l, ap_delays_r):
        wet_l = _allpass(wet_l, al, ap_gain)
        wet_r = _allpass(wet_r, ar, ap_gain)

    # Extra warmth roll-off on the reverb tail
    wet_l = _rc_lowpass_3pole(wet_l, 2200.0)
    wet_r = _rc_lowpass_3pole(wet_r, 2200.0)

    out_l = (1.0 - wet_mix) * dry_l + wet_mix * wet_l
    out_r = (1.0 - wet_mix) * dry_r + wet_mix * wet_r
    return out_l, out_r


def render_wav(out_path: Path, dry_only: bool = False) -> None:
    all_cmds = build_song_cmds()
    tail_sec = 0.5 if dry_only else TAIL_SECONDS
    tail_samples = round(tail_sec * SAMPLE_RATE)
    total_samples = TOTAL_CLKS // CLKS_PER_SAMPLE + tail_samples

    mix_l = np.zeros(total_samples, dtype=np.float32)
    mix_r = np.zeros(total_samples, dtype=np.float32)
    mode_tag = "DRY (no reverb)" if dry_only else "WARM STEREO (3-pole RC + concert-hall reverb)"
    print(f"Gymnopedie No. 1 — 4-Lane ChronIO AD Synth ({CLK_HZ / 1e6:.2f} MHz, {SAMPLE_RATE} Hz)")
    print(f"Mode: {mode_tag}")
    print(f"Duration: {TOTAL_CLKS / CLK_HZ:.3f} s (+{tail_sec:.1f} s tail), {TOTAL_BARS} bars @ {BPM} BPM\n")

    for lane, (cmds, lp_hz, (pan_l, pan_r), label) in enumerate(
        zip(all_cmds, VOICE_LP_HZ, VOICE_PAN, VOICE_NAMES)
    ):
        lane_sig = np.zeros(total_samples, dtype=np.float32)
        clk_pos = 0
        periods_used: list[int] = []
        for cmd in cmds:
            w0 = cmd[0]
            if w0 == 0:
                break
            cnt = cmd[1]
            if w0 & REST_FLAG:
                clk_pos += (w0 & 0x7FFF) * cnt
            else:
                periods_used.append(w0)
                s0, s1, seg = _tone_bin_averages(clk_pos, w0, cnt, lane, total_samples)
                lane_sig[s0:s1] += seg
                clk_pos += w0 * cnt

        assert clk_pos == TOTAL_CLKS, f"Lane {lane} drift: {clk_pos} != {TOTAL_CLKS}"
        words = sum(len(c) for c in cmds)
        print(
            f"  {label:<32s} | clks={clk_pos:,} (drift=0) | "
            f"words={words:3d} | period=[{min(periods_used)}, {max(periods_used)}]"
        )
        warm = _rc_lowpass_3pole(_dc_block(lane_sig, r=0.997), lp_hz)
        mix_l += pan_l * warm
        mix_r += pan_r * warm

    if not dry_only:
        mix_l, mix_r = _hall_reverb(mix_l, mix_r, wet_mix=0.28)

    # Gentle cosine fade-out on the final 0.5 s of the tail
    fade_n = min(round(FADE_SECONDS * SAMPLE_RATE), total_samples)
    fade = 0.5 * (1.0 + np.cos(np.linspace(0.0, math.pi, fade_n, dtype=np.float32)))
    mix_l[-fade_n:] *= fade
    mix_r[-fade_n:] *= fade

    peak = float(max(np.max(np.abs(mix_l)), np.max(np.abs(mix_r))))
    gain = 0.88 / peak if peak > 0.0 else 0.0
    stereo = np.empty((total_samples, 2), dtype="<i2")
    stereo[:, 0] = (np.clip(mix_l * gain, -1.0, 1.0) * 32767.0).astype("<i2")
    stereo[:, 1] = (np.clip(mix_r * gain, -1.0, 1.0) * 32767.0).astype("<i2")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(stereo.tobytes())

    print(f"\nSaved {out_path} ({out_path.stat().st_size:,} bytes, {total_samples / SAMPLE_RATE:.2f} s stereo)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile & render Erik Satie's Gymnopedie No. 1 for ChronIO")
    parser.add_argument("--dry", action="store_true", help="Bypass concert-hall reverb for dry comparison")
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "gymnopedie_no1.wav",
        help="Output WAV path",
    )
    args = parser.parse_args()
    render_wav(args.output, dry_only=args.dry)


if __name__ == "__main__":
    main()
