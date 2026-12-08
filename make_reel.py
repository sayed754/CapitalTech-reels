#!/usr/bin/env python3
"""Capital Tech Reels engine: topic -> Arabic script -> voiceover -> motion graphics -> Instagram-ready MP4.

Examples:
  python make_reel.py                         # one new Reel on a fresh topic
  python make_reel.py --topic "كيف يعمل GPS"  # a Reel on a topic you choose
  python make_reel.py --count 3 --deliver     # three Reels, sent to your Telegram
  python make_reel.py --script examples/sample_script.json   # render a script you wrote yourself
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import multiprocessing as mp
import os
import random
import shutil
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from reels import sound as S
from reels import voice as V
from reels.deliver import telegram, telegram_audio
from reels.render import FPS, Renderer, Scene, concat
from reels.writer import validate, write_script

ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "data" / "history.json"
TOPICS = ROOT / "topics.txt"

_R: Renderer | None = None


def _render(job):
    i, path = job
    return str(_R.render_scene(i, Path(path)))


def next_queued_topic() -> str | None:
    """Take the first topic from topics.txt (your own ideas go first), and remove it from the list."""
    if not TOPICS.exists():
        return None
    lines = TOPICS.read_text(encoding="utf-8").splitlines()
    for k, ln in enumerate(lines):
        s = ln.strip()
        if s and not s.startswith("#"):
            del lines[k]
            TOPICS.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return s
    return None


VOICES = [
    ("ar-SA-HamedNeural", "Hamed · male · Saudi MSA"),
    ("ar-SA-ZariyahNeural", "Zariyah · female · Saudi MSA"),
    ("ar-AE-HamdanNeural", "Hamdan · male · UAE"),
    ("ar-AE-FatimaNeural", "Fatima · female · UAE"),
    ("ar-EG-ShakirNeural", "Shakir · male · Egypt"),
    ("ar-EG-SalmaNeural", "Salma · female · Egypt"),
    ("ar-JO-TaimNeural", "Taim · male · Jordan"),
    ("ar-QA-MoazNeural", "Moaz · male · Qatar"),
]
SAMPLE_TEXT = ("هَلْ تَعْلَمُ أَنَّ أَوَّلَ خَطَأٍ بَرْمَجِيٍّ مَشْهُورٍ كَانَ حَشَرَةً حَقِيقِيَّة؟ "
               "تَابِعْ كَابِيتَال تِك، لِتَعْرِفَ كُلَّ يَوْمٍ مَعْلُومَةً جَدِيدَةً عَنِ التِّقْنِيَةِ وَالذَّكَاءِ الاصْطِنَاعِيّ.")


def voice_samples(cfg: dict, out_dir: Path, deliver: bool):
    """Read the same lines with every candidate voice so you can pick one by ear."""
    folder = out_dir / "voice-samples"
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(v, label, "edge") for v, label in VOICES]
    if os.environ.get("ELEVENLABS_API_KEY") and cfg["voice"].get("elevenlabs_voice_id"):
        jobs.append((cfg["voice"]["elevenlabs_voice_id"], "ElevenLabs · your chosen voice", "elevenlabs"))
    for k, (vid, label, provider) in enumerate(jobs, 1):
        vcfg = dict(cfg["voice"], provider=provider)
        if provider == "edge":
            vcfg["edge_voice"] = vid
        wav = folder / f"{k:02d}.wav"
        try:
            V.PROVIDERS[provider](SAMPLE_TEXT, vcfg, wav)
        except Exception as e:
            print(f"  {label}: failed ({e})")
            continue
        m4a = folder / f"{k:02d} {label.split(' ·')[0]}.m4a"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "aac", "-b:a", "128k", str(m4a)], check=True)
        for junk in (wav, wav.with_suffix(".mp3"), wav.with_suffix(".piper.wav")):
            junk.unlink(missing_ok=True)
        print(f"  {k}. {label}  ->  voice: {vid}")
        if deliver:
            try:
                telegram_audio(m4a, f"{k}. {label}\nTo use it, set edge_voice: {vid} in config.yaml" if provider == "edge" else label)
            except Exception as e:
                print(f"  ::warning::{e}")


def make_one(cfg: dict, script: dict, out_dir: Path, stamp: str, seed: int, voice_provider: str | None = None):
    global _R
    work = out_dir / f".work_{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    vcfg = dict(cfg["voice"])
    if voice_provider:
        vcfg["provider"] = voice_provider

    raw = script["scenes"] + [{"voice": cfg["cta"]["voice"]}]
    scenes, voice_parts, sfx, used = [], [], [], set()
    t = 0.0
    for k, s in enumerate(raw):
        v = V.speak(s["voice"], vcfg, work / f"v{k:02d}.wav")
        used.add(v.provider)
        kind = "hook" if k == 0 else ("cta" if k == len(raw) - 1 else "point")
        lead = 0.12 if k == 0 else 0.28
        tail = 1.6 if kind == "cta" else 0.32
        dur = math.ceil((lead + v.duration + tail) * FPS) / FPS
        scenes.append(Scene(
            kind=kind, headline=s.get("headline", ""), emoji=s.get("emoji", "💡"), stat=s.get("stat", ""),
            kicker=s.get("kicker", ""), words=[(w, a + lead, b + lead) for w, a, b in v.words], duration=dur, start=t,
        ))
        voice_parts.append((V.read_wav(v.path), t + lead))
        if k > 0:
            sfx.append((S.whoosh(seed=k), max(0.0, t - 0.21), 0.5))
        sfx.append((S.pop(), t + 0.22, 0.3))
        if kind == "cta":
            sfx.append((S.ding(), t + 0.65, 0.28))
        t += dur
    total = t
    print(f"  voice: {', '.join(sorted(used))}  |  {len(scenes)} scenes, {total:.1f}s")

    _R = Renderer(cfg, scenes, seed)
    parts = [work / f"s{k:02d}.mp4" for k in range(len(scenes))]
    workers = max(1, min(len(scenes), os.cpu_count() or 1))
    with mp.get_context("fork").Pool(workers) as pool:
        pool.map(_render, [(k, str(p)) for k, p in enumerate(parts)], chunksize=1)
    silent = work / "video.mp4"
    concat(parts, silent)

    audio = S.mix(total, voice_parts, sfx, cfg["music"]["enabled"], cfg["music"]["level_db"], seed)
    wav = work / "audio.wav"
    S.write_wav(wav, audio)
    final = out_dir / f"reel_{stamp}.mp4"
    S.mux(silent, wav, final)
    cover = out_dir / f"reel_{stamp}_cover.jpg"
    _R.cover(cover)

    post = (script.get("caption", "").strip() + "\n\n" + " ".join(script.get("hashtags", []))).strip()
    (out_dir / f"reel_{stamp}_caption.txt").write_text(post + "\n", encoding="utf-8")
    (out_dir / f"reel_{stamp}_script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return final, cover, post, total


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topic", default="", help="topic for the first Reel (Arabic or English)")
    ap.add_argument("--script", help="render this script JSON instead of asking the AI to write one")
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--out", default="out")
    ap.add_argument("--deliver", action="store_true", help="send each Reel to Telegram")
    ap.add_argument("--voice", choices=["edge", "elevenlabs", "piper"], help="override the voice in config.yaml")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--voice-samples", action="store_true", help="make short samples of every Arabic voice to choose from")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.voice_samples:
        voice_samples(cfg, out_dir, args.deliver)
        return
    history = json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else []
    tz = ZoneInfo(cfg.get("timezone", "Asia/Dubai"))
    summary = []

    for n in range(max(1, args.count)):
        if args.script:
            script = validate(json.loads(Path(args.script).read_text(encoding="utf-8")))
        else:
            topic = (args.topic.strip() if n == 0 else "") or next_queued_topic()
            print(f"Writing script{' on: ' + topic if topic else ''} ...")
            script = write_script(cfg, history, topic)
        print(f"Reel {n + 1}: {script.get('title')}")
        stamp = dt.datetime.now(tz).strftime("%Y-%m-%d_%H%M") + f"_{n + 1}"
        final, cover, post, total = make_one(cfg, script, out_dir, stamp, random.randrange(1 << 30), args.voice)
        print(f"  saved {final}")
        if not args.script:
            history.append({"date": dt.datetime.now(tz).isoformat(timespec="minutes"), "topic": script.get("topic", ""),
                            "title": script.get("title", ""), "file": final.name})
            HISTORY.parent.mkdir(parents=True, exist_ok=True)
            HISTORY.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")
        if args.deliver:
            try:
                telegram(final, cover, script.get("title", ""), post, int(total))
                print("  sent to Telegram")
            except Exception as e:  # a delivery problem must not lose the video: it is still saved on GitHub
                print(f"  ::warning::{e}")
        summary.append(f"### {script.get('title', '')}\n\n`{final.name}` ({total:.0f}s)\n\n{post}\n")

    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(summary))


if __name__ == "__main__":
    main()
