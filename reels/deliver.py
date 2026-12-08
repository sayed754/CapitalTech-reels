"""Sends finished Reels to your phone through a Telegram bot."""
from __future__ import annotations

import os
from pathlib import Path

import requests


def _creds():
    # remove spaces and line breaks that sneak in when a token is copied on a phone
    token = "".join((os.environ.get("TELEGRAM_BOT_TOKEN") or "").split())
    chat = "".join((os.environ.get("TELEGRAM_CHAT_ID") or "").split())
    return token, chat


def _call(token: str, method: str, timeout=120, **kw):
    """Call the Telegram API without ever putting the token in an error message or log."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=timeout, **kw)
    except requests.RequestException as e:
        raise RuntimeError(f"Telegram {method}: could not connect ({type(e).__name__})") from None
    if not r.ok:
        try:
            desc = r.json().get("description", "")
        except ValueError:
            desc = ""
        hint = " (check the TELEGRAM_BOT_TOKEN secret)" if r.status_code in (401, 404) else ""
        hint = hint or (" (check TELEGRAM_CHAT_ID, and press Start in your bot)" if r.status_code in (400, 403) else "")
        raise RuntimeError(f"Telegram {method} failed: {r.status_code} {desc}{hint}")
    return r


def telegram(video: Path, cover: Path | None, title: str, post_text: str, duration: int) -> bool:
    token, chat = _creds()
    if not token or not chat:
        print("Telegram not set up: skipping delivery (the video is still saved on GitHub).")
        return False
    files = {}
    with open(video, "rb") as v:
        files["video"] = (video.name, v, "video/mp4")
        if cover and cover.exists():
            files["thumbnail"] = (cover.name, open(cover, "rb"), "image/jpeg")
        _call(token, "sendVideo", timeout=300, files=files,
              data={"chat_id": chat, "caption": f"🎬 {title}"[:1000], "supports_streaming": "true",
                    "width": 1080, "height": 1920, "duration": duration})
    # the caption as its own message, ready to long-press and copy into Instagram
    _call(token, "sendMessage", data={"chat_id": chat, "text": post_text[:4000]})
    if cover and cover.exists():
        with open(cover, "rb") as c:
            _call(token, "sendDocument", data={"chat_id": chat, "caption": "Cover image"},
                  files={"document": (cover.name, c, "image/jpeg")})
    return True


def telegram_audio(path: Path, caption: str) -> bool:
    token, chat = _creds()
    if not token or not chat:
        return False
    with open(path, "rb") as f:
        _call(token, "sendAudio", data={"chat_id": chat, "caption": caption[:1000], "title": path.stem},
              files={"audio": (path.name, f, "audio/mp4")})
    return True
