# 4-Lane Polyphonic Audio Synthesis Demos (`audio/`)

Demonstrates ChronIO's 4-lane concurrent `.at` timing by running four independent square-wave synthesizer voices in parallel on the frozen RTL and rendering the simulated pin outputs to MP3 audio.

## Contents

- `carol_synth.chio` / `carol_song.py` / `carol_of_the_bells.mp3` — 4-lane *Carol of the Bells* synthesizer firmware, driver script, and rendered RTL output.
- `gymnopedie_synth.chio` / `gymnopedie_song.py` / `gymnopedie_no1.mp3` — 4-lane *Gymnopédie No. 1* synthesizer firmware, driver script, and rendered RTL output.
- `bgm_synth.chio` / `bgm_song.py` / `chronio_bgm_smooth.mp3` — 4-lane 125 BPM Am–F–C–G loop (`211` words) with phase-continuous `(t_hi, t_lo)` vibrato/duty sweeps, soft attack/release duty tapers, on-chip 16-bit Galois LFSR (`0xACE1` / `0xB400`) snare & hi-hat percussion on Lane 3, exact 40-clock bin-average integration, warm per-voice low-pass filtering, stereo panning, and subtle room reverb (`30.720 s`, 48 kHz stereo seamless loop). Run `python audio/bgm_song.py` (`--dry` to bypass reverb; also writes git-ignored `chronio_bgm_score.json`).

## Links Onward

- Architecture (`.AT` timed I/O and 4-lane barrel TDM): [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md)
- `.chio` language syntax: [`docs/CHIO_LANGUAGE.md`](../docs/CHIO_LANGUAGE.md)
