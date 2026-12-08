"""Sends finished Reels to your phone through a Telegram bot."""
from __future__ import annotations

import os
from pathlib import Path

import requests


def telegram(video: Path, cover: Path | None, title: str, post_text: str, duration: int):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("Telegram not set up: skipping delivery (the video is still saved on GitHub).")
        return False
    api = f"https://api.telegram.org/bot{token}"
    with open(video, "rb") as v:
        files = {"video": (video.name, v, "video/mp4")}
        if cover and cover.exists():
            files["thumbnail"] = (cover.name, open(cover, "rb"), "image/jpeg")
        r = requests.post(
            f"{api}/sendVideo",
            data={"chat_id": chat, "caption": f"🎬 {title}"[:1000], "supports_streaming": "true",
                  "width": 1080, "height": 1920, "duration": duration},
            files=files,
            timeout=300,
        )
    r.raise_for_status()
    # the caption as its own message, ready to long-press and copy into Instagram
    requests.post(f"{api}/sendMessage", data={"chat_id": chat, "text": post_text[:4000]}, timeout=60).raise_for_status()
    if cover and cover.exists():
        with open(cover, "rb") as c:
            requests.post(f"{api}/sendDocument", data={"chat_id": chat, "caption": "Cover image"},
                          files={"document": (cover.name, c, "image/jpeg")}, timeout=120)
    return True


def telegram_audio(path: Path, caption: str):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    with open(path, "rb") as f:
        requests.post(f"https://api.telegram.org/bot{token}/sendAudio",
                      data={"chat_id": chat, "caption": caption[:1000], "title": path.stem},
                      files={"audio": (path.name, f, "audio/mp4")}, timeout=120).raise_for_status()
    return True
