"""Arabic voiceover with word timings.

Providers:
  edge        free Microsoft neural voices (default)
  elevenlabs  paid, most natural; needs ELEVENLABS_API_KEY and a voice id
  piper       offline backup voice, used automatically if the others fail
"""
from __future__ import annotations

import asyncio
import base64
import os
import subprocess
import tarfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import requests

from .text import strip_tashkeel

SR = 48000
PIPER_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-ar_JO-kareem-medium.tar.bz2"
PIPER_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "capitaltech" / "piper"


@dataclass
class Voice:
    path: Path                     # 48 kHz mono wav
    duration: float
    words: list = field(default_factory=list)   # [(display_word, start, end)] seconds from clip start
    provider: str = ""


def to_wav(src: Path, dst: Path) -> np.ndarray:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", str(SR), str(dst)], check=True
    )
    return read_wav(dst)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return data


def speech_span(x: np.ndarray) -> tuple[float, float]:
    """First and last moment the clip is louder than near-silence."""
    hop = SR // 100
    n = len(x) // hop
    if n == 0:
        return 0.0, len(x) / SR
    env = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(1))
    on = np.where(env > max(env.max() * 0.06, 1e-4))[0]
    if len(on) == 0:
        return 0.0, len(x) / SR
    return on[0] * hop / SR, (on[-1] + 1) * hop / SR


def proportional_words(display: list[str], start: float, end: float):
    """Estimate when each word is spoken from its length, with small pauses after punctuation."""
    weights = []
    for w in display:
        letters = sum(ch.isalpha() or ch.isdigit() for ch in w)
        pause = 2.5 if w[-1:] in "،,.!?؟:؛" else 0
        weights.append(max(1, letters) + 1.2 + pause)
    total = sum(weights)
    out, t = [], start
    for w, wt in zip(display, weights):
        d = (end - start) * wt / total
        out.append((w, t, t + d))
        t += d
    return out


# ---------------------------------------------------------------- edge
async def _edge(text: str, voice: str, rate: str, mp3: Path):
    import edge_tts

    com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    bounds = []
    with open(mp3, "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                bounds.append((chunk["text"], s, s + chunk["duration"] / 1e7))
    return bounds


def edge(text: str, cfg: dict, out: Path) -> Voice:
    mp3 = out.with_suffix(".mp3")
    bounds = asyncio.run(_edge(text, cfg.get("edge_voice", "ar-SA-HamedNeural"), cfg.get("edge_rate", "+0%"), mp3))
    x = to_wav(mp3, out)
    display = strip_tashkeel(text).split()
    if len(bounds) == len(display):
        words = [(d, s, e) for d, (_, s, e) in zip(display, bounds)]
    elif bounds:
        words = proportional_words(display, bounds[0][1], bounds[-1][2])
    else:
        words = proportional_words(display, *speech_span(x))
    return Voice(out, len(x) / SR, words, "edge")


# ---------------------------------------------------------------- elevenlabs
def elevenlabs(text: str, cfg: dict, out: Path) -> Voice:
    key = os.environ.get("ELEVENLABS_API_KEY")
    vid = cfg.get("elevenlabs_voice_id")
    if not key or not vid:
        raise RuntimeError("ElevenLabs needs ELEVENLABS_API_KEY and voice.elevenlabs_voice_id")
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{vid}/with-timestamps",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": key},
        json={
            "text": text,
            "model_id": cfg.get("elevenlabs_model", "eleven_multilingual_v2"),
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.25},
        },
        timeout=120,
    )
    r.raise_for_status()
    data = r.json()
    mp3 = out.with_suffix(".mp3")
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    x = to_wav(mp3, out)
    display = strip_tashkeel(text).split()
    al = data.get("alignment") or {}
    chars, starts, ends = al.get("characters", []), al.get("character_start_times_seconds", []), al.get("character_end_times_seconds", [])
    spans, cur = [], None
    for c, s, e in zip(chars, starts, ends):
        if c.isspace():
            if cur:
                spans.append(cur)
            cur = None
        else:
            cur = [s, e] if cur is None else [cur[0], e]
    if cur:
        spans.append(cur)
    if len(spans) == len(display):
        words = [(d, s, e) for d, (s, e) in zip(display, spans)]
    else:
        words = proportional_words(display, *speech_span(x))
    return Voice(out, len(x) / SR, words, "elevenlabs")


# ---------------------------------------------------------------- piper (offline)
def _piper_model() -> Path:
    model = PIPER_DIR / "vits-piper-ar_JO-kareem-medium" / "ar_JO-kareem-medium.onnx"
    if not model.exists():
        PIPER_DIR.mkdir(parents=True, exist_ok=True)
        tar = PIPER_DIR / "kareem.tar.bz2"
        with requests.get(PIPER_URL, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(tar, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        with tarfile.open(tar) as t:
            t.extractall(PIPER_DIR, filter="data")
        tar.unlink()
    return model


_PIPER = {}


def piper(text: str, cfg: dict, out: Path) -> Voice:
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError:
        from piper import PiperVoice, SynthesisConfig
    model = Path(os.environ.get("PIPER_MODEL", "") or _piper_model())
    if "v" not in _PIPER:
        _PIPER["v"] = PiperVoice.load(str(model), config_path=str(model) + ".json")
    raw = out.with_suffix(".piper.wav")
    with wave.open(str(raw), "wb") as w:
        _PIPER["v"].synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=0.76))
    x = to_wav(raw, out)
    display = strip_tashkeel(text).split()
    return Voice(out, len(x) / SR, proportional_words(display, *speech_span(x)), "piper")


PROVIDERS = {"edge": edge, "elevenlabs": elevenlabs, "piper": piper}


def speak(text: str, cfg: dict, out: Path) -> Voice:
    order = [cfg.get("provider", "edge")] + ["edge", "piper"]
    seen, errors = set(), []
    for name in order:
        if name in seen or name not in PROVIDERS:
            continue
        seen.add(name)
        for attempt in range(3 if name != "piper" else 1):
            try:
                return PROVIDERS[name](text, cfg, out)
            except Exception as e:  # network hiccups: retry, then fall back to the next voice
                errors.append(f"{name}: {e}")
                time.sleep(2 * (attempt + 1))
    raise RuntimeError("All voices failed:\n" + "\n".join(errors))
