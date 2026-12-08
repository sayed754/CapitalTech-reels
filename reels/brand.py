"""The Capital Tech mark: the Arabic word تك (Tech) in Cairo Black with the cyan-to-violet gradient."""
from __future__ import annotations

from PIL import Image

from .text import text_sprite


def mark(size: int, c1=(34, 211, 238), c2=(139, 92, 246), fill: float = 0.78) -> Image.Image:
    """Square transparent image with the تك mark centred, about `fill` of the width."""
    sp = text_sprite("تك", 400, 1000, grad=(c1, c2))
    box = sp.getbbox()
    sp = sp.crop(box)
    scale = size * fill / sp.width
    sp = sp.resize((max(1, round(sp.width * scale)), max(1, round(sp.height * scale))), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.alpha_composite(sp, ((size - sp.width) // 2, (size - sp.height) // 2))
    return out
