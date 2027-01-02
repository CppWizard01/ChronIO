"""4-voice 125 BPM Am-F-C-G loop compiler and audio renderer for audio/bgm_synth.chio."""

from __future__ import annotations

import argparse
import json
import math
import wave
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from scipy.signal import butter, lfilter, sosfilt, butter as sp_butter

CLK_HZ = 1_920_000
SAMPLE_RATE = 48_000
CLKS_PER_SAMPLE = CLK_HZ // SAMPLE_RATE  # 40 clocks per 48 kHz sample

BPM = 125
S16 = CLK_HZ * 60 // BPM // 4            # 230,400 clocks (120 ms, exact integer!)
BAR = 16 * S16                           # 3,686,400 clocks (1.92 s)
BARS = 16
LOOP_CLKS = BARS * BAR                   # 58,982,400 clocks (30.720 s exact!)

REST_TAG = 0x8000
NOISE_TAG = 0xC000
LFSR_SEED = 0xACE1
LFSR_POLY = 0xB400

MIN_PULSE = 64        # guaranteed STATUS.LATE == 0 for tone/rest
MIN_NOISE_STEP = 120  # guaranteed STATUS.LATE == 0 for LFSR loop
MAX_TPER = 27_000     # safely below 16-bit signed half-range 32,768

SEMITONES = {
    "C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5,
    "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11,
}

def note_hz(name: str) -> float:
    return 440.0 * (2.0 ** ((SEMITONES[name[:-1]] + 12 * (int(name[-1]) + 1) - 69) / 12.0))

def chord(bar: int) -> Tuple[str, List[str], str]:
    return [
        ("A", ["A4", "C5", "E5", "A5"], "A2"),
        ("F", ["F4", "A4", "C5", "F5"], "F2"),
        ("C", ["G4", "C5", "E5", "G5"], "C3"),
        ("G", ["G4", "B4", "D5", "G5"], "G2"),
    ][bar % 4]

def _emit_rest(cmds: List[Tuple], length: int) -> int:
    """Append REST command(s) covering exactly `length` clocks (exact remainder)."""
    emitted = 0
    rem = int(length)
    while rem > 0:
        if rem < MIN_PULSE:
            return emitted
        if rem <= 16000:
            cmds.append(("REST", rem, 1))
            emitted += rem
            rem = 0
        else:
            step = min(16000, max(MIN_PULSE, rem // max(1, (rem + 15999) // 16000)))
            cnt = rem // step
            cmds.append(("REST", step, cnt))
            emitted += step * cnt
            rem -= step * cnt
            if 0 < rem < MIN_PULSE:
                # Borrow 1 step to split evenly into two valid rests
                if cnt > 1:
                    cmds[-1] = ("REST", step, cnt - 1)
                    left = step + rem
                    s1 = left // 2
                    s2 = left - s1
                    cmds.append(("REST", s1, 1))
                    cmds.append(("REST", s2, 1))
                    emitted += rem
                    rem = 0
                else:
                    # Single chunk: adjust previous step down slightly
                    s1 = (step + rem) // 2
                    s2 = (step + rem) - s1
                    cmds[-1] = ("REST", s1, 1)
                    cmds.append(("REST", s2, 1))
                    emitted += rem
                    rem = 0
    return emitted

def _emit_tone_pair(cmds: List[Tuple], t_hi: int, t_lo: int, count: int) -> int:
    assert MIN_PULSE <= t_hi <= MAX_TPER, f"t_hi={t_hi} out of safe range"
    assert MIN_PULSE <= t_lo <= MAX_TPER, f"t_lo={t_lo} out of safe range"
    assert 1 <= count <= 65535
    if cmds and cmds[-1][0] == "TONE" and cmds[-1][1] == t_hi and cmds[-1][2] == t_lo and cmds[-1][3] + count <= 65535:
        cmds[-1] = ("TONE", t_hi, t_lo, cmds[-1][3] + count)
    else:
        cmds.append(("TONE", t_hi, t_lo, count))
    return (t_hi + t_lo) * count

def _emit_noise(cmds: List[Tuple], step: int, count: int) -> int:
    assert MIN_NOISE_STEP <= step <= 16000, f"noise step={step} out of range"
    assert 1 <= count <= 65535
    cmds.append(("NOISE", step, count))
    return step * count

def _emit_tapered_note(
    cmds: List[Tuple],
    length_clks: int,
    base_hz: float,
    peak_duty: float,
    *,
    vib_depth: float = 0.0,
    vib_rate_hz: float = 5.2,
    vib_delay_clks: int = 0,
    attack_frac: float = 0.14,
    release_frac: float = 0.18,
) -> int:
    """Emit a single phase-continuous note with smooth duty attack/release & optional vibrato."""
    used = 0
    t_rel = 0
    base_p = CLK_HZ / base_hz
    atk_len = max(1, int(length_clks * attack_frac))
    rel_start = int(length_clks * (1.0 - release_frac))

    while True:
        # Smooth raised-sine vibrato after initial onset
        if vib_depth > 0.0 and t_rel > vib_delay_clks:
            ramp = min(1.0, (t_rel - vib_delay_clks) / (1.5 * S16))
            vib = 1.0 + vib_depth * ramp * math.sin(2.0 * math.pi * vib_rate_hz * (t_rel - vib_delay_clks) / CLK_HZ)
        else:
            vib = 1.0
        p = max(MIN_PULSE * 2, min(MAX_TPER * 2, round(base_p / vib)))
        if t_rel + p > length_clks:
            break

        # Smooth duty envelope (soft onset & release avoids brick-wall pop)
        if t_rel < atk_len:
            u = t_rel / atk_len
            env = 0.25 + 0.75 * math.sin(0.5 * math.pi * u)
        elif t_rel > rel_start:
            u = (t_rel - rel_start) / max(1, length_clks - rel_start)
            env = 0.20 + 0.80 * math.cos(0.5 * math.pi * min(1.0, u))
        else:
            env = 1.0

        duty = peak_duty * env
        t_hi = max(MIN_PULSE, min(MAX_TPER, round(p * duty)))
        t_lo = max(MIN_PULSE, min(MAX_TPER, p - t_hi))
        used += _emit_tone_pair(cmds, t_hi, t_lo, 1)
        t_rel += t_hi + t_lo

    return used

def _pad_to(cmds: List[Tuple], cur_clk: int, target_clk: int) -> int:
    diff = target_clk - cur_clk
    if diff > 0:
        cur_clk += _emit_rest(cmds, diff)
    return cur_clk

def build_song_commands() -> Tuple[Dict[int, List[Tuple]], Dict[int, List[int]]]:
    """Compile the 16-bar 125 BPM Am-F-C-G composition into exact bgm_synth.chio commands."""
    cmds: Dict[int, List[Tuple]] = {0: [], 1: [], 2: [], 3: []}
    cur = {0: 0, 1: 0, 2: 0, 3: 0}

    A = [
        ("E5", 6), ("D5", 2), ("C5", 4), ("A4", 4),
        ("C5", 6), ("D5", 2), ("C5", 4), ("A4", 4),
        ("E5", 6), ("G5", 2), ("E5", 4), ("C5", 4),
        ("D5", 8), ("B4", 4), ("D5", 4),
    ]
    B = [
        ("A5", 4), ("G5", 2), ("E5", 6), ("C5", 2), ("E5", 2),
        ("F5", 6), ("E5", 2), ("C5", 8),
        ("G5", 4), ("E5", 4), ("C6", 4), ("B5", 2), ("G5", 2),
        ("B5", 8), ("G5", 4), ("-", 4),
    ]
    t = 4 * BAR
    cur[0] = _pad_to(cmds[0], cur[0], t)
    for note, d in A + A + B:
        length = d * S16
        if note != "-":
            gate = length - S16 // 4
            cur[0] += _emit_tapered_note(
                cmds[0],
                gate,
                note_hz(note),
                peak_duty=0.34,
                vib_depth=0.0055,
                vib_rate_hz=5.2,
                vib_delay_clks=int(1.6 * S16),
                attack_frac=0.14,
                release_frac=0.20,
            )
        t += length
        cur[0] = _pad_to(cmds[0], cur[0], t)
    cur[0] = _pad_to(cmds[0], cur[0], LOOP_CLKS)

    for bar in range(BARS):
        _, notes, _ = chord(bar)
        b = bar * BAR
        peak_d = 0.16 if bar < 4 else 0.24
        for i, k in enumerate([0, 1, 2, 3, 2, 1, 2, 3] * 2):
            ns = b + i * S16
            cur[1] = _pad_to(cmds[1], cur[1], ns)
            cur[1] += _emit_tapered_note(
                cmds[1],
                int(S16 * 0.78),
                note_hz(notes[k]),
                peak_duty=peak_d,
                attack_frac=0.12,
                release_frac=0.26,
            )
            cur[1] = _pad_to(cmds[1], cur[1], ns + S16)
    cur[1] = _pad_to(cmds[1], cur[1], LOOP_CLKS)

    for bar in range(BARS):
        _, _, root = chord(bar)
        b = bar * BAR
        for i in range(8):
            ns = b + i * 2 * S16
            cur[2] = _pad_to(cmds[2], cur[2], ns)
            f = note_hz(root) * (2.0 if i % 2 else 1.0)
            cur[2] += _emit_tapered_note(
                cmds[2],
                int(2 * S16 * 0.80),
                f,
                peak_duty=0.46,
                attack_frac=0.06,
                release_frac=0.22,
            )
            cur[2] = _pad_to(cmds[2], cur[2], ns + 2 * S16)
    cur[2] = _pad_to(cmds[2], cur[2], LOOP_CLKS)

    drum_events: Dict[int, List[Tuple[str, int, int]]] = {3: []}  # (kind, start_clk, len_clk)
    cur[3] = _pad_to(cmds[3], cur[3], 2 * BAR)
    for bar in range(2, BARS):
        b = bar * BAR
        for i in range(16):
            s = b + i * S16
            cur[3] = _pad_to(cmds[3], cur[3], s)
            if i in (0, 8, 10):
                # Smooth exponential pitch-drop kick (210 Hz -> 52 Hz)
                k_start = cur[3]
                for f_k, dur_s in [(210, 0.011), (155, 0.013), (115, 0.015), (88, 0.018), (70, 0.020), (58, 0.024), (50, 0.020)]:
                    seg = int(dur_s * CLK_HZ)
                    p = max(MIN_PULSE * 2, min(MAX_TPER * 2, round(CLK_HZ / f_k)))
                    cnt = max(1, seg // p)
                    th = p // 2
                    tl = p - th
                    cur[3] += _emit_tone_pair(cmds[3], th, tl, cnt)
                drum_events[3].append(("kick", k_start, cur[3] - k_start))
            elif i in (4, 12):
                # Crisp hardware Galois LFSR snare burst (step=160 -> 12 kHz texture, ~95 ms)
                n_start = cur[3]
                cur[3] += _emit_noise(cmds[3], step=160, count=1140)
                drum_events[3].append(("snare", n_start, cur[3] - n_start))
            elif i % 2 == 0 or (bar % 4 == 3 and i > 12):
                # Tight airy hardware Galois LFSR hi-hat tick (step=120 -> 16 kHz, ~28 ms)
                n_start = cur[3]
                cur[3] += _emit_noise(cmds[3], step=120, count=450)
                drum_events[3].append(("hat", n_start, cur[3] - n_start))
            cur[3] = _pad_to(cmds[3], cur[3], s + S16)
    cur[3] = _pad_to(cmds[3], cur[3], LOOP_CLKS)

    # Encode exact 16-bit TX FIFO words per lane
    streams: Dict[int, List[int]] = {}
    for lane in range(4):
        words: List[int] = []
        for c in cmds[lane]:
            if c[0] == "TONE":
                words.extend([c[1], c[2], c[3]])
            elif c[0] == "REST":
                words.extend([REST_TAG | c[1], c[2]])
            elif c[0] == "NOISE":
                words.extend([NOISE_TAG | c[1], c[2]])
        words.append(0x0000)
        streams[lane] = words

    # Store drum hit map as attribute on streams? Return cleanly via helper below
    return cmds, streams, drum_events

def build_song_streams() -> Dict[int, List[int]]:
    _, streams, _ = build_song_commands()
    return streams

def _lfsr_step(state: int) -> int:
    lsb = state & 1
    state >>= 1
    if lsb:
        state ^= LFSR_POLY
    return state & 0xFFFF

def simulate_lane_timeline(cmds: List[Tuple], total_clks: int, *, lfsr_seed: int = LFSR_SEED) -> np.ndarray:
    """Bit-exact cycle-level bin-average integrator matching `audio/bgm_synth.chio` at 48 kHz."""
    n_samples = total_clks // CLKS_PER_SAMPLE
    acc = np.zeros(n_samples, dtype=np.float64)
    t = 0
    lfsr = lfsr_seed

    def _add_high(a: int, b: int) -> None:
        if b <= a or a >= total_clks:
            return
        b = min(b, total_clks)
        sa = a // CLKS_PER_SAMPLE
        sb = (b - 1) // CLKS_PER_SAMPLE
        if sa == sb:
            acc[sa] += (b - a)
        else:
            acc[sa] += (sa + 1) * CLKS_PER_SAMPLE - a
            if sb > sa + 1:
                acc[sa + 1:sb] += CLKS_PER_SAMPLE
            acc[sb] += b - sb * CLKS_PER_SAMPLE

    for c in cmds:
        if c[0] == "TONE":
            _, th, tl, cnt = c
            p = th + tl
            if cnt == 1:
                _add_high(t, t + th)
                t += p
            else:
                for _ in range(cnt):
                    _add_high(t, t + th)
                    t += p
        elif c[0] == "REST":
            _, step, cnt = c
            t += step * cnt
        elif c[0] == "NOISE":
            _, step, cnt = c
            for _ in range(cnt):
                if lfsr & 1:
                    _add_high(t, t + step)
                lfsr = _lfsr_step(lfsr)
                t += step

    # Convert duty fraction [0..1] -> bipolar [-1..+1] (matching 1-bit pin voltage)
    return (acc / CLKS_PER_SAMPLE) * 2.0 - 1.0

def _schroeder_reverb(sig: np.ndarray, sr: int, wet: float = 0.16) -> np.ndarray:
    """Gentle warm stereo-friendly Schroeder room reverb."""
    def _comb(x: np.ndarray, delay_ms: float, fb: float, damp: float) -> np.ndarray:
        d = max(1, int(sr * delay_ms / 1000.0))
        y = np.zeros_like(x)
        lp = 0.0
        for i in range(d, len(x)):
            lp = (1.0 - damp) * y[i - d] + damp * lp
            y[i] = x[i - d] + fb * lp
        return y

    def _allpass(x: np.ndarray, delay_ms: float, g: float) -> np.ndarray:
        d = max(1, int(sr * delay_ms / 1000.0))
        buf = np.zeros(d, dtype=np.float64)
        idx = 0
        y = np.empty_like(x)
        for i, xi in enumerate(x):
            bv = buf[idx]
            yi = -g * xi + bv
            buf[idx] = xi + g * yi
            idx = (idx + 1) % d
            y[i] = yi
        return y

    # Fast vectorized approximation for long buffers? Wait: 1.47M samples in Python loop is slow!
    # Use IIR scipy lfilter for exact comb filters (instant C speed!)
    acc = np.zeros_like(sig)
    for delay_ms, fb in ((29.7, 0.72), (37.1, 0.70), (41.1, 0.68), (43.7, 0.66)):
        d = max(1, int(sr * delay_ms / 1000.0))
        b = np.zeros(d + 1, dtype=np.float64)
        b[d] = 1.0
        a = np.zeros(d + 1, dtype=np.float64)
        a[0] = 1.0
        a[d] = -fb
        acc += lfilter(b, a, sig)
    acc *= 0.25
    sos = butter(2, 4200.0 / (sr / 2.0), btype="low", output="sos")
    acc = sosfilt(sos, acc)
    return (1.0 - wet) * sig + wet * acc

def _drum_envelope(drum_events: List[Tuple[str, int, int]], n_samples: int) -> np.ndarray:
    """Smooth external analog RC VCA envelope per drum hit (silences idle DC, shapes kick/snare/hat)."""
    env = np.zeros(n_samples, dtype=np.float64)
    for kind, start_clk, len_clk in drum_events:
        a = start_clk // CLKS_PER_SAMPLE
        b = min(n_samples, (start_clk + len_clk) // CLKS_PER_SAMPLE)
        if b <= a:
            continue
        k = b - a
        u = np.linspace(0.0, 1.0, k, endpoint=False)
        if kind == "kick":
            hit = np.exp(-3.4 * u) * np.minimum(1.0, u * 45.0)
            gain = 0.85
        elif kind == "snare":
            hit = np.exp(-5.0 * u) * np.minimum(1.0, u * 80.0)
            gain = 0.42
        else:  # hat
            hit = np.exp(-7.5 * u) * np.minimum(1.0, u * 100.0)
            gain = 0.20
        env[a:b] = np.maximum(env[a:b], gain * hit)
    return env

def _active_gate_envelope(cmds: List[Tuple], n_samples: int) -> np.ndarray:
    """Soft gate following hardware active-tone vs rest intervals (removes rest DC bias)."""
    env = np.zeros(n_samples, dtype=np.float64)
    t = 0
    for c in cmds:
        if c[0] == "TONE":
            dur = (c[1] + c[2]) * c[3]
            a = t // CLKS_PER_SAMPLE
            b = min(n_samples, (t + dur) // CLKS_PER_SAMPLE)
            if b > a:
                env[a:b] = 1.0
            t += dur
        elif c[0] == "REST":
            t += c[1] * c[2]
        elif c[0] == "NOISE":
            t += c[1] * c[2]
    # 2 ms analog smoothing on gate edges so rest entry/exit is silky smooth
    win = max(1, int(SAMPLE_RATE * 0.002))
    alpha = 1.0 / win
    return lfilter([alpha], [1.0, -(1.0 - alpha)], env)

def render_wav(out_wav: Path, out_json: Path, *, dry: bool = False) -> None:
    cmds, streams, drum_events = build_song_commands()
    n_samples = LOOP_CLKS // CLKS_PER_SAMPLE

    # Warmed-up filtering (tile 2x, keep 2nd half) so the loop wraps seamlessly with zero click
    hp_sos = sp_butter(2, 32.0 / (SAMPLE_RATE / 2.0), btype="high", output="sos")
    voice_lp = {
        0: sp_butter(3, 2400.0 / (SAMPLE_RATE / 2.0), btype="low", output="sos"),
        1: sp_butter(3, 1750.0 / (SAMPLE_RATE / 2.0), btype="low", output="sos"),
        2: sp_butter(3, 560.0 / (SAMPLE_RATE / 2.0), btype="low", output="sos"),
        3: sp_butter(2, 6800.0 / (SAMPLE_RATE / 2.0), btype="low", output="sos"),
    }
    voice_gain = {0: 0.72, 1: 0.34, 2: 0.68, 3: 0.85}
    voice_pan = {
        0: (0.46, 0.54),  # Lead slightly right
        1: (0.72, 0.28),  # Arp left
        2: (0.50, 0.50),  # Bass centered
        3: (0.52, 0.48),  # Drums centered
    }

    left = np.zeros(n_samples, dtype=np.float64)
    right = np.zeros(n_samples, dtype=np.float64)

    for lane in range(4):
        raw = simulate_lane_timeline(cmds[lane], LOOP_CLKS)
        if lane < 3:
            env = _active_gate_envelope(cmds[lane], n_samples)
            sig = raw * env
        else:
            sig = raw * _drum_envelope(drum_events[3], n_samples)

        tiled = np.tile(sig, 2)
        filt = sosfilt(voice_lp[lane], sosfilt(hp_sos, tiled))[n_samples:]
        filt *= voice_gain[lane]
        gl, gr = voice_pan[lane]
        left += gl * filt
        right += gr * filt

    if not dry:
        l_tile = np.tile(left, 2)
        r_tile = np.tile(right, 2)
        left = _schroeder_reverb(l_tile, SAMPLE_RATE, wet=0.14)[n_samples:]
        right = _schroeder_reverb(r_tile, SAMPLE_RATE, wet=0.14)[n_samples:]

    # Soft analog saturation + headroom normalization
    left = np.tanh(left * 1.15)
    right = np.tanh(right * 1.15)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-9)
    scale = 0.86 / peak
    left *= scale
    right *= scale

    stereo = np.empty(n_samples * 2, dtype="<i2")
    stereo[0::2] = np.clip(left * 32767.0, -32767, 32767).astype("<i2")
    stereo[1::2] = np.clip(right * 32767.0, -32767, 32767).astype("<i2")

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(stereo.tobytes())

    out_json.write_text(
        json.dumps(
            {
                "clk_hz": CLK_HZ,
                "bpm": BPM,
                "bars": BARS,
                "loop_clocks": LOOP_CLKS,
                "duration_s": LOOP_CLKS / CLK_HZ,
                "lfsr_seed": f"0x{LFSR_SEED:04X}",
                "lfsr_poly": f"0x{LFSR_POLY:04X}",
                "cmd_counts": {str(k): len(v) for k, v in cmds.items()},
                "fifo_words": {str(k): len(v) for k, v in streams.items()},
                "lanes": {str(k): v for k, v in cmds.items()},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    rms_db = 20.0 * math.log10(float(np.sqrt(0.5 * (np.mean(left ** 2) + np.mean(right ** 2)))) + 1e-12)
    print(f"Wrote {out_wav} ({n_samples / SAMPLE_RATE:.3f} s, 48 kHz stereo, peak=0.86, RMS={rms_db:.1f} dBFS)")
    print(f"Commands per lane: { {k: len(v) for k, v in cmds.items()} }")
    print(f"TX FIFO words:     { {k: len(v) for k, v in streams.items()} }")

def main() -> None:
    parser = argparse.ArgumentParser(description="Compile & render ChronIO smooth 4-voice BGM")
    parser.add_argument("--dry", action="store_true", help="Bypass room reverb")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    render_wav(here / "chronio_bgm_smooth.wav", here / "chronio_bgm_score.json", dry=args.dry)

if __name__ == "__main__":
    main()
