"""Original background music and sound effects, synthesised in code (no licensing worries), and the final mix."""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

SR = 48000


def _t(d):
    return np.arange(int(d * SR)) / SR


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def lowpass(x, hz, order=2):
    return sosfilt(butter(order, hz, "low", fs=SR, output="sos"), x)


def highpass(x, hz, order=2):
    return sosfilt(butter(order, hz, "high", fs=SR, output="sos"), x)


def bandpass(x, lo, hi, order=2):
    return sosfilt(butter(order, [lo, hi], "band", fs=SR, output="sos"), x)


def _add(buf, sig, start):
    i = int(start * SR)
    if i >= len(buf):
        return
    n = min(len(sig), len(buf) - i)
    buf[i : i + n] += sig[:n]


def music(duration: float, seed: int = 0) -> np.ndarray:
    """A calm, pulsing tech bed: pads, plucked arpeggio, soft drums. Different key and pattern per seed."""
    rng = np.random.default_rng(seed)
    bpm = float(rng.choice([92, 96, 100]))
    beat = 60 / bpm
    bar = beat * 4
    root = int(rng.choice([57, 55, 53, 52]))  # A, G, F or E minor
    progs = [[0, -4, 3, -2], [0, 3, -2, -4], [0, -4, -7, -5], [0, 5, 3, -2]]
    prog = progs[rng.integers(len(progs))]
    minor = [0, 3, 7, 10]
    major = [0, 4, 7, 11]
    n = int(duration * SR) + SR
    pad = np.zeros(n)
    bass = np.zeros(n)
    arp = np.zeros(n)
    drums = np.zeros(n)

    nbars = int(duration / bar) + 2
    for b in range(nbars):
        step = prog[b % 4]
        quality = minor if step in (0, 5, -5, -7, 7) else major
        chord = [root + step + q for q in quality]
        t0 = b * bar
        # pad: soft detuned sines with slow swell
        tt = _t(bar + 0.8)
        env = np.minimum(1, tt / 0.6) * np.clip((bar + 0.8 - tt) / 0.8, 0, 1)
        sig = sum(
            np.sin(2 * np.pi * midi(m) * tt) + 0.6 * np.sin(2 * np.pi * midi(m) * 1.004 * tt + 1.3)
            for m in chord
        )
        _add(pad, sig * env * 0.12, t0)
        # bass: plucked root on a syncopated pattern
        for pos in (0, 1.5, 2, 3.5):
            tb = _t(beat * 0.9)
            f = midi(root + step - 12)
            e = np.exp(-tb * 5)
            _add(bass, (np.sin(2 * np.pi * f * tb) + 0.35 * np.sin(4 * np.pi * f * tb)) * e * 0.5, t0 + pos * beat)
        # arpeggio in eighths
        pattern = [0, 2, 1, 3, 2, 1, 3, 2]
        for k, idx in enumerate(pattern):
            ta = _t(0.5)
            f = midi(chord[idx] + 12)
            e = np.exp(-ta * 9)
            _add(arp, (np.sin(2 * np.pi * f * ta) + 0.25 * np.sin(4 * np.pi * f * ta)) * e * 0.22, t0 + k * beat / 2)
        # drums: kick on 1 and 3, clap on 2 and 4, hats on off-beats
        for pos in (0, 2):
            tk = _t(0.35)
            f = 45 + 110 * np.exp(-tk * 30)
            _add(drums, np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tk * 9) * 0.9, t0 + pos * beat)
        for pos in (1, 3):
            nz = rng.standard_normal(int(0.18 * SR))
            _add(drums, bandpass(nz, 900, 3500) * np.exp(-_t(0.18) * 22) * 0.35, t0 + pos * beat)
        for k in range(8):
            nz = rng.standard_normal(int(0.05 * SR))
            _add(drums, highpass(nz, 7000) * np.exp(-_t(0.05) * 70) * (0.16 if k % 2 else 0.07), t0 + k * beat / 2)

    # simple echo on the arpeggio for space
    d = int(beat * 0.75 * SR)
    echo = np.zeros_like(arp)
    echo[d:] += arp[:-d] * 0.35
    echo[2 * d :] += arp[: -2 * d] * 0.15
    arp = lowpass(arp + echo, 4500)
    mix = lowpass(pad, 2500) + bass * 0.9 + arp + drums * 0.8
    mix = mix[: int(duration * SR)]
    fade_in, fade_out = int(0.4 * SR), int(1.6 * SR)
    mix[:fade_in] *= np.linspace(0, 1, fade_in)
    mix[-fade_out:] *= np.linspace(1, 0, fade_out)
    return mix / (np.abs(mix).max() + 1e-9)


def whoosh(d=0.42, seed=1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = _t(d)
    nz = rng.standard_normal(len(t))
    env = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 2
    lo = bandpass(nz, 300, 1500)
    hi = bandpass(nz, 1500, 6000)
    mixw = np.clip(t / d, 0, 1)
    return (lo * (1 - mixw) + hi * mixw) * env * 0.5


def pop(seed=2) -> np.ndarray:
    t = _t(0.16)
    f = 520 + 900 * (1 - np.exp(-t * 40))
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28) * 0.45


def ding() -> np.ndarray:
    t = _t(1.2)
    return sum(a * np.sin(2 * np.pi * f * t) for f, a in ((1318.5, 0.5), (1975.5, 0.25), (2637, 0.12))) * np.exp(-t * 3.5) * 0.5


def write_wav(path: Path, x: np.ndarray):
    x = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def mix(total: float, voice_parts, sfx_events, music_on=True, music_db=-17.0, seed=0) -> np.ndarray:
    """voice_parts: [(samples, start_sec)]; sfx_events: [(samples, start_sec, gain)]."""
    n = int(total * SR)
    voice = np.zeros(n)
    for x, s in voice_parts:
        _add(voice, x, s)
    peak = np.abs(voice).max() + 1e-9
    voice = voice / peak * 0.89
    out = voice.copy()
    if music_on:
        m = music(total, seed)
        # duck the music while someone is speaking
        env = np.abs(voice)
        k = int(0.08 * SR)
        env = np.convolve(env, np.ones(k) / k, mode="same")
        talking = np.clip(env / 0.04, 0, 1)
        k2 = int(0.25 * SR)
        talking = np.convolve(talking, np.ones(k2) / k2, mode="same")
        voice_rms = np.sqrt(np.mean(voice[np.abs(voice) > 0.01] ** 2)) if np.any(np.abs(voice) > 0.01) else 0.2
        m_rms = np.sqrt(np.mean(m**2)) + 1e-9
        gain = voice_rms / m_rms * 10 ** (music_db / 20)
        out += m * gain * (1 - 0.45 * talking)
    for x, s, g in sfx_events:
        _add(out, x * g, s)
    return out


def mux(video: Path, audio_wav: Path, out: Path):
    tmp = out.with_suffix(".tmp.mp4")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio_wav),
            "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp),
        ],
        check=True,
    )
    tmp.rename(out)
