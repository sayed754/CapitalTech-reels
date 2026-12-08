"""Arabic text helpers: fonts, shaping, word sprites and right-to-left layout."""
from __future__ import annotations

import functools
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

ROOT = Path(__file__).resolve().parent.parent
FONT = str(ROOT / "assets" / "fonts" / "Cairo-Variable.ttf")
EMOJI_FONT = str(ROOT / "assets" / "fonts" / "NotoColorEmoji.ttf")

HAS_RAQM = features.check("raqm")

TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
ARABIC_LETTER = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
LATIN_OR_DIGIT = re.compile(r"[A-Za-z0-9]")


def strip_tashkeel(s: str) -> str:
    return TASHKEEL.sub("", s)


def is_rtl(word: str) -> bool:
    """Arabic words read right to left; Latin words and Western numbers read left to right."""
    if ARABIC_LETTER.search(word):
        return True
    return not LATIN_OR_DIGIT.search(word)  # punctuation-only tokens follow the Arabic flow


@functools.lru_cache(maxsize=128)
def font(size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    engine = ImageFont.Layout.RAQM if HAS_RAQM else ImageFont.Layout.BASIC
    f = ImageFont.truetype(FONT, size, layout_engine=engine)
    try:
        f.set_variation_by_axes([weight, 0])
    except Exception:
        pass
    return f


def _shape(word: str):
    """Return the string to draw and the keyword args for Pillow."""
    rtl = is_rtl(word)
    if HAS_RAQM:
        return word, {"direction": "rtl" if rtl else "ltr", "language": "ar" if rtl else "en"}
    if rtl:  # fallback without libraqm: reshape letters and reorder them ourselves
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(word)), {}
    return word, {}


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def gradient(w: int, h: int, c1, c2, horizontal=True) -> Image.Image:
    t = np.linspace(0, 1, w if horizontal else h, dtype=np.float32)
    c1 = np.array(c1, np.float32)
    c2 = np.array(c2, np.float32)
    line = (c1[None, :] * (1 - t[:, None]) + c2[None, :] * t[:, None]).astype(np.uint8)
    if horizontal:
        arr = np.repeat(line[None, :, :], h, axis=0)
    else:
        arr = np.repeat(line[:, None, :], w, axis=1)
    return Image.fromarray(arr, "RGB")


def text_sprite(
    word: str,
    size: int,
    weight: int = 800,
    fill=(255, 255, 255),
    grad: tuple | None = None,
    glow: tuple | None = None,
    glow_radius: int = 14,
    shadow: bool = False,
    pad: int = 0,
) -> Image.Image:
    """Render one word (or a short phrase) to a transparent image.

    All sprites of one font size share the same height and baseline so they line up in a row.
    """
    f = font(size, weight)
    s, kw = _shape(word)
    asc, desc = f.getmetrics()
    l, _, r, _ = f.getbbox(s, **kw)
    extra = glow_radius * 2 if (glow or shadow) else 0
    pad = pad + extra
    w = max(1, r - l) + 2 * pad
    h = asc + desc + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((pad - l, pad), s, font=f, fill=255, **kw)

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if shadow:
        sh = mask.filter(ImageFilter.GaussianBlur(glow_radius * 0.6)).point(lambda v: int(v * 0.85))
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 255))
        layer.putalpha(sh)
        out.alpha_composite(layer, (0, 6))
    if glow:
        g = mask.filter(ImageFilter.GaussianBlur(glow_radius)).point(lambda v: min(255, int(v * 1.1)))
        layer = Image.new("RGBA", (w, h), tuple(glow[:3]) + (255,))
        layer.putalpha(g.point(lambda v: int(v * (glow[3] / 255 if len(glow) > 3 else 0.6))))
        out.alpha_composite(layer)
    if grad:
        body = gradient(w, h, grad[0], grad[1]).convert("RGBA")
    else:
        body = Image.new("RGBA", (w, h), tuple(fill[:3]) + (255,))
    body.putalpha(mask)
    out.alpha_composite(body)
    out.info["pad"] = pad
    out.info["asc"] = asc
    return out


def parse_emphasis(text: str) -> list[tuple[str, bool]]:
    """'لماذا نسمي *الخطأ* Bug' -> [(word, emphasized)]. Asterisks may wrap several words."""
    out, on = [], False
    for tok in text.split():
        starts = tok.startswith("*")
        ends = tok.rstrip("؟?!.,،:").endswith("*")
        clean = tok.replace("*", "")
        if not clean:
            on = not on
            continue
        emph = on or starts
        if starts and not ends:
            on = True
        if ends:
            on = False
        out.append((clean, emph))
    return out


def break_lines(widths: list[int], max_w: int, space: int) -> list[list[int]]:
    lines, cur, cur_w = [], [], 0
    for i, w in enumerate(widths):
        new_w = w if not cur else cur_w + space + w
        if cur and new_w > max_w:
            lines.append(cur)
            cur, cur_w = [i], w
        else:
            cur.append(i)
            cur_w = new_w
    if cur:
        lines.append(cur)
    return lines


def balance_lines(widths: list[int], max_w: int, space: int) -> list[list[int]]:
    """Like break_lines, but evens out two-line titles so the last line is not a lonely word."""
    lines = break_lines(widths, max_w, space)
    if len(lines) == 2 and len(widths) >= 3:
        best, best_score = lines, None
        for cut in range(1, len(widths)):
            a = sum(widths[:cut]) + space * (cut - 1)
            b = sum(widths[cut:]) + space * (len(widths) - cut - 1)
            if a > max_w or b > max_w:
                continue
            score = abs(a - b)
            if best_score is None or score < best_score:
                best, best_score = [list(range(cut)), list(range(cut, len(widths)))], score
        lines = best
    return lines


def place_rtl(words: list[str], widths: list[int], lines: list[list[int]], cx: float, top: float, line_h: float, space: int):
    """Position words right to left. Runs of Latin words keep their own left-to-right order.

    Returns {word_index: (x_left, y_top)}.
    """
    pos = {}
    for li, line in enumerate(lines):
        total = sum(widths[i] for i in line) + space * (len(line) - 1)
        x_right = cx + total / 2
        y = top + li * line_h
        runs, cur, cur_rtl = [], [], None
        for i in line:
            r = is_rtl(words[i])
            if cur and r != cur_rtl:
                runs.append((cur_rtl, cur))
                cur = []
            cur.append(i)
            cur_rtl = r
        if cur:
            runs.append((cur_rtl, cur))
        for rtl, run in runs:
            for i in run if rtl else reversed(run):
                x = x_right - widths[i]
                pos[i] = (x, y)
                x_right = x - space
    return pos
