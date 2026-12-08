"""Crisp colour emoji: Noto Emoji 512px images, with the bundled emoji font as a backup."""
from __future__ import annotations

import io
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from .text import EMOJI_FONT, ROOT

CACHE = ROOT / "assets" / "emoji_cache"
URL = "https://raw.githubusercontent.com/googlefonts/noto-emoji/v2.047/png/512/emoji_u{code}.png"


def _code(emoji: str) -> str:
    return "_".join(f"{ord(c):04x}" for c in emoji if ord(c) != 0xFE0F)


def _from_font(emoji: str) -> Image.Image:
    f = ImageFont.truetype(EMOJI_FONT, 109)
    im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((80, 80), emoji, font=f, embedded_color=True, anchor="mm")
    box = im.getbbox() or (0, 0, 160, 160)
    return im.crop(box)


def emoji_image(emoji: str, size: int) -> Image.Image:
    """Return the emoji as an RGBA image whose longer side is `size` pixels."""
    emoji = (emoji or "💡").strip()
    code = _code(emoji)
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{code}.png"
    im = None
    if path.exists():
        im = Image.open(path).convert("RGBA")
    else:
        try:
            r = requests.get(URL.format(code=code), timeout=20)
            if r.ok and r.content[:4] == b"\x89PNG":
                path.write_bytes(r.content)
                im = Image.open(io.BytesIO(r.content)).convert("RGBA")
        except requests.RequestException:
            pass
    if im is None:
        im = _from_font(emoji)
    box = im.getbbox()
    if box:
        im = im.crop(box)
    scale = size / max(im.size)
    return im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
