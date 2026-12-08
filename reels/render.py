"""Motion-graphics renderer: draws 1080x1920 frames and pipes them into ffmpeg, one file per scene."""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .brand import mark
from .emoji import emoji_image
from .text import (
    balance_lines,
    break_lines,
    font,
    gradient,
    hex_rgb,
    parse_emphasis,
    place_rtl,
    text_sprite,
)

W, H, FPS = 1080, 1920, 30
CAP_CX, CAP_TOP, CAP_MAX_W = 520, 1340, 820   # captions sit left of Instagram's like/comment buttons
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-g", "60"]


@dataclass
class Scene:
    kind: str                      # hook | point | cta
    headline: str = ""
    emoji: str = "💡"
    stat: str = ""
    kicker: str = ""
    words: list = field(default_factory=list)   # [(word, start, end)] seconds from scene start
    duration: float = 3.0
    start: float = 0.0


# ------------------------------------------------------------------ helpers
def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def ease_out_back(x, s=1.9):
    x = clamp01(x) - 1
    return 1 + (s + 1) * x**3 + s * x**2


def ease_out_cubic(x):
    return 1 - (1 - clamp01(x)) ** 3


def paste(frame: Image.Image, sp: Image.Image, x: float, y: float):
    x, y = round(x), round(y)
    sx, sy = max(0, -x), max(0, -y)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame.width, x + sp.width), min(frame.height, y + sp.height)
    if x1 > x0 and y1 > y0:
        frame.alpha_composite(sp, (x0, y0), (sx, sy, sx + x1 - x0, sy + y1 - y0))


def put(frame, sp, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
    """Draw sprite centred on (cx, cy) with scale, opacity and rotation."""
    if alpha <= 0.004 or scale <= 0.02:
        return
    if abs(scale - 1) > 0.004:
        sp = sp.resize((max(1, round(sp.width * scale)), max(1, round(sp.height * scale))), Image.BILINEAR)
    if abs(rot) > 0.1:
        sp = sp.rotate(rot, Image.BICUBIC, expand=True)
    if alpha < 0.996:
        sp = sp.copy()
        sp.putalpha(sp.getchannel("A").point(lambda v: int(v * alpha)))
    paste(frame, sp, cx - sp.width / 2, cy - sp.height / 2)


def radial(size, color, alpha, power=2.2):
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    c = (size - 1) / 2
    d = np.sqrt((xx - c) ** 2 + (yy - c) ** 2) / c
    a = (np.clip(1 - d, 0, 1) ** power * alpha * 255).astype(np.uint8)
    im = Image.new("RGBA", (size, size), tuple(color) + (0,))
    im.putalpha(Image.fromarray(a, "L"))
    return im


def glitch(arr: np.ndarray, s: int, rng) -> np.ndarray:
    out = arr.copy()
    out[:, :, 0] = np.roll(arr[:, :, 0], s, axis=1)
    out[:, :, 2] = np.roll(arr[:, :, 2], -s, axis=1)
    for _ in range(5):
        y = int(rng.integers(0, H - 80))
        hh = int(rng.integers(10, 70))
        out[y : y + hh] = np.roll(out[y : y + hh], int(rng.integers(-3 * s, 3 * s + 1)), axis=1)
    return out


# ------------------------------------------------------------------ background
class Background:
    M = 90

    def __init__(self, c_top, c_bot, a1, a2, seed=0):
        rng = np.random.default_rng(seed)
        w, h = W + 2 * self.M, H + 2 * self.M
        base = gradient(w, h, c_top, c_bot, horizontal=False).convert("RGBA")
        # faint tech grid that fades towards the edges
        grid = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(grid)
        step = 96
        for x in range(0, w, step):
            d.line([(x, 0), (x, h)], fill=255, width=2)
        for y in range(0, h, step):
            d.line([(0, y), (w, y)], fill=255, width=2)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        vig = np.clip(1.15 - np.sqrt(((xx - w / 2) / (w * 0.62)) ** 2 + ((yy - h * 0.45) / (h * 0.55)) ** 2), 0, 1)
        g = (np.asarray(grid, np.float32) * 0.075 * vig).astype(np.uint8)
        layer = Image.new("RGBA", (w, h), (140, 160, 255, 0))
        layer.putalpha(Image.fromarray(g, "L"))
        base.alpha_composite(layer)
        # glowing nodes on some grid crossings
        nodes = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        nd = ImageDraw.Draw(nodes)
        for _ in range(26):
            x = int(rng.integers(1, w // step)) * step
            y = int(rng.integers(1, h // step)) * step
            col = a1 if rng.random() < 0.5 else a2
            nd.ellipse((x - 5, y - 5, x + 5, y + 5), fill=tuple(col) + (230,))
        glow = nodes.filter(ImageFilter.GaussianBlur(9))
        base.alpha_composite(glow)
        base.alpha_composite(nodes)
        # darken edges
        dark = (np.clip(1 - vig, 0, 1) ** 1.5 * 150).astype(np.uint8)
        shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shade.putalpha(Image.fromarray(dark, "L"))
        base.alpha_composite(shade)
        self.base = base

        self.orbs = [
            (radial(1100, a1, 0.34), (0.12, 0.22), (90, 120), (11.0, 13.0), rng.random() * 6),
            (radial(1250, a2, 0.38), (0.92, 0.70), (110, 90), (13.0, 9.0), rng.random() * 6),
            (radial(800, ((a1[0] + a2[0]) // 2, (a1[1] + a2[1]) // 2, 255), 0.18), (0.5, 0.48), (160, 200), (17.0, 15.0), rng.random() * 6),
        ]
        band = np.exp(-((np.arange(260) - 130) / 55.0) ** 2)
        band_a = (np.repeat(band[:, None], W, axis=1) * 22).astype(np.uint8)
        self.scan = Image.new("RGBA", (W, 260), tuple(a1) + (0,))
        self.scan.putalpha(Image.fromarray(band_a, "L"))
        self.particles = [
            (rng.random() * W, rng.random() * H, 18 + rng.random() * 45, rng.random() * 6.28,
             self._dot(1.5 + rng.random() * 2.8, a1 if rng.random() < 0.6 else (255, 255, 255)))
            for _ in range(42)
        ]

    @staticmethod
    def _dot(r, col):
        s = int(r * 2 + 4) * 4
        im = Image.new("L", (s, s), 0)
        ImageDraw.Draw(im).ellipse((8, 8, s - 8, s - 8), fill=255)
        im = im.resize((s // 4, s // 4), Image.LANCZOS)
        dot = Image.new("RGBA", im.size, tuple(col) + (0,))
        dot.putalpha(im)
        return dot

    def frame(self, t: float) -> Image.Image:
        M = self.M
        ox = M + M * 0.55 * math.sin(2 * math.pi * t / 15)
        oy = M + M * 0.55 * math.cos(2 * math.pi * t / 19)
        f = self.base.crop((round(ox), round(oy), round(ox) + W, round(oy) + H))
        for sp, (fx, fy), (ax, ay), (px, py), ph in self.orbs:
            cx = fx * W + ax * math.sin(2 * math.pi * t / px + ph)
            cy = fy * H + ay * math.cos(2 * math.pi * t / py + ph)
            paste(f, sp, cx - sp.width / 2, cy - sp.height / 2)
        sy = (t * 150) % (H + 520) - 260
        paste(f, self.scan, 0, sy - 130)
        for x, y, sp, ph, dot in self.particles:
            yy = (y - sp * t) % H
            xx = x + 10 * math.sin(t * 0.8 + ph)
            put(f, dot, xx, yy, alpha=0.3 + 0.28 * math.sin(t * 2.2 + ph))
        return f


# ------------------------------------------------------------------ renderer
class Renderer:
    def __init__(self, cfg: dict, scenes: list[Scene], seed: int = 0):
        c = cfg["brand"]["colors"]
        self.cfg = cfg
        self.a1, self.a2 = hex_rgb(c["accent1"]), hex_rgb(c["accent2"])
        self.hi = hex_rgb(c["highlight"])
        self.white = hex_rgb(c.get("text", "#FFFFFF"))
        self.scenes = scenes
        self.seed = seed
        self.bg = Background(hex_rgb(c["bg_top"]), hex_rgb(c["bg_bottom"]), self.a1, self.a2, seed)
        self.pill = self._pill(cfg["brand"]["handle"])
        self.ring, self.dash = self._ring(470)
        self.cache: dict[int, dict] = {}
        self._stat_cache: dict[str, Image.Image] = {}

    # ---- static pieces
    def _pill(self, handle):
        m = mark(64, self.a1, self.a2, fill=0.92)
        txt = text_sprite(handle, 34, 700, fill=(235, 240, 255))
        w = 26 + m.width + 10 + txt.width + 30
        h = 76
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(10, 14, 40, 170), outline=(255, 255, 255, 45), width=2)
        im.alpha_composite(m, (22, (h - m.height) // 2))
        im.alpha_composite(txt, (26 + m.width + 10, (h - txt.height) // 2 + 2))
        return im

    def _ring(self, D):
        ss = 2
        S = D * ss
        pad = 60 * ss
        T = S + 2 * pad
        c = T / 2
        # soft inner disc
        disc = radial(T, self.a2, 0.42, power=1.0)
        # gradient ring
        m = Image.new("L", (T, T), 0)
        ImageDraw.Draw(m).ellipse((c - S / 2, c - S / 2, c + S / 2, c + S / 2), outline=255, width=7 * ss)
        ringcol = gradient(T, T, self.a1, self.a2).convert("RGBA")
        ringcol.putalpha(m)
        glow = ringcol.filter(ImageFilter.GaussianBlur(14 * ss))
        out = Image.new("RGBA", (T, T), (0, 0, 0, 0))
        out.alpha_composite(disc)
        out.alpha_composite(glow)
        out.alpha_composite(glow)
        out.alpha_composite(ringcol)
        out = out.resize((T // ss, T // ss), Image.LANCZOS)
        # dashed outer orbit that rotates
        dm = Image.new("L", (T, T), 0)
        dd = ImageDraw.Draw(dm)
        R = S / 2 + 28 * ss
        for k in range(0, 360, 15):
            dd.arc((c - R, c - R, c + R, c + R), k, k + 7, fill=200, width=4 * ss)
        dash = Image.new("RGBA", (T, T), self.a1 + (0,))
        dash.putalpha(dm)
        dash = dash.resize((T // ss, T // ss), Image.LANCZOS)
        return out, dash

    # ---- per scene
    def _headline(self, text, size, max_w, cy):
        words = parse_emphasis(text)
        while True:
            sprites = [
                text_sprite(w, size, 900, grad=(self.a1, self.a2) if e else None, glow=(self.a2[0], self.a2[1], self.a2[2], 150) if e else None, shadow=not e)
                for w, e in words
            ]
            widths = [sp.width - 2 * sp.info["pad"] for sp in sprites]
            lines = balance_lines(widths, max_w, int(size * 0.28))
            if len(lines) <= 2 or size <= 64:
                break
            size -= 8
        line_h = size * 1.32
        top = cy - line_h * len(lines) / 2
        pos = place_rtl([w for w, _ in words], widths, lines, 540, top, line_h, int(size * 0.28))
        items = []
        for i, sp in enumerate(sprites):
            x, y = pos[i]
            p = sp.info["pad"]
            items.append((sp, x - p + sp.width / 2, y - p + sp.height / 2))
        # order of appearance follows reading order (right to left)
        return items

    def _captions(self, words):
        size = 58
        space = 18
        white = [text_sprite(w, size, 700, fill=self.white, shadow=True, glow_radius=8) for w, _, _ in words]
        yellow = [text_sprite(w, size, 700, fill=self.hi, shadow=True, glow_radius=8) for w, _, _ in words]
        widths = [sp.width - 2 * sp.info["pad"] for sp in white]
        lines = break_lines(widths, CAP_MAX_W, space)
        pages = [lines[i : i + 2] for i in range(0, len(lines), 2)]
        line_h = size * 1.45
        out = []
        for pg in pages:
            flat = [i for ln in pg for i in ln]
            local_lines = [[flat.index(i) for i in ln] for ln in pg]
            sub_words = [words[i][0] for i in flat]
            sub_w = [widths[i] for i in flat]
            pos = place_rtl(sub_words, sub_w, local_lines, CAP_CX, CAP_TOP, line_h, space)
            out.append([(i, pos[k]) for k, i in enumerate(flat)])
        return {"white": white, "yellow": yellow, "pages": out}

    def prepare(self, i):
        if i in self.cache:
            return self.cache[i]
        sc = self.scenes[i]
        a = {}
        if sc.kind == "hook":
            a["head"] = self._headline(sc.headline, 106, 920, 1112)
            a["emoji"] = emoji_image(sc.emoji, 250)
            if sc.kicker:
                a["kicker"] = self._chip(sc.kicker)
        elif sc.kind == "point":
            a["head"] = self._headline(sc.headline, 98, 920, 470)
            a["emoji"] = emoji_image(sc.emoji, 160 if sc.stat else 250)
        else:
            cta = self.cfg["cta"]
            a["mark"] = mark(300, self.a1, self.a2)
            a["handle"] = text_sprite("@" + self.cfg["brand"]["handle"], 62, 800, fill=self.white, shadow=True)
            a["button"] = self._button(cta.get("button", "تابعنا"))
            a["sub"] = text_sprite(cta.get("subline", ""), 44, 700, fill=(215, 222, 245), shadow=True)
            a["bookmark"] = emoji_image("🔖", 58)
            a["hand"] = emoji_image("👆", 100)
        a["cap"] = self._captions(sc.words) if sc.words else None
        self.cache[i] = a
        return a

    def _chip(self, text):
        t = text_sprite(text, 54, 900, fill=(17, 17, 34))
        p = t.info.get("pad", 0)
        w, h = t.width + 70, 104
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=26, fill=self.hi + (255,))
        im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2 + 3))
        return im

    def _button(self, text):
        t = text_sprite(text, 62, 900, fill=(255, 255, 255))
        w, h = max(420, t.width + 140), 132
        g = gradient(w, h, self.a1, self.a2).convert("RGBA")
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=255)
        g.putalpha(m)
        pad = 40
        out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
        glow = Image.new("RGBA", out.size, (0, 0, 0, 0))
        glow.alpha_composite(g, (pad, pad))
        glow = glow.filter(ImageFilter.GaussianBlur(18))
        out.alpha_composite(glow)
        out.alpha_composite(g, (pad, pad))
        out.alpha_composite(t, (pad + (w - t.width) // 2, pad + (h - t.height) // 2 + 4))
        return out

    def _stat_sprite(self, s):
        if s not in self._stat_cache:
            self._stat_cache[s] = text_sprite(s, 250, 1000, grad=(self.a1, self.a2), glow=self.a2 + (170,), glow_radius=22)
        return self._stat_cache[s]

    # ---- drawing
    def _chrome(self, f, i, t):
        sc = self.scenes[i]
        n = len(self.scenes)
        # progress bar, filling right to left like Arabic Stories; drawn on its own strip, then blended
        x0, x1, y, gap = 90, 990, 6, 12
        strip = Image.new("RGBA", (W, 20), (0, 0, 0, 0))
        d = ImageDraw.Draw(strip)
        seg = (x1 - x0 - gap * (n - 1)) / n
        for k in range(n):
            right = x1 - k * (seg + gap)
            left = right - seg
            frac = 1.0 if k < i else (clamp01(t / sc.duration) if k == i else 0.0)
            d.rounded_rectangle((left, y, right, y + 8), radius=4, fill=(255, 255, 255, 70))
            if frac > 0:
                d.rounded_rectangle((right - max(8, seg * frac), y, right, y + 8), radius=4, fill=(255, 255, 255, 240))
        f.alpha_composite(strip, (0, 126))
        put(f, self.pill, 540, 215)

    def _caps(self, f, cap, words, t, alpha):
        if not cap or alpha <= 0:
            return
        cur = -1
        for k, (_, s, _) in enumerate(words):
            if t >= s - 0.02:
                cur = k
        page = cap["pages"][0]
        for pg in cap["pages"]:
            if cur >= pg[0][0]:
                page = pg
        for k, (x, y) in page:
            if k == cur:
                sp = cap["yellow"][k]
                s0 = words[k][1]
                sc = 1 + 0.06 * (1 - ease_out_cubic((t - s0) / 0.16))
                put(f, sp, x - sp.info["pad"] + sp.width / 2, y - sp.info["pad"] + sp.height / 2, scale=sc, alpha=alpha)
            else:
                sp = cap["white"][k]
                a = alpha if k < cur else alpha * 0.5
                put(f, sp, x - sp.info["pad"] + sp.width / 2, y - sp.info["pad"] + sp.height / 2, alpha=a)

    def _head(self, f, items, t, delay, alpha, shake=(0, 0)):
        for k, (sp, cx, cy) in enumerate(items):
            p = (t - delay - k * 0.07) / 0.38
            if p <= 0:
                continue
            put(f, sp, cx + shake[0], cy + shake[1], scale=0.55 + 0.45 * ease_out_back(p), alpha=ease_out_cubic(p) * alpha)

    def _orbit(self, f, cx, cy, t, p, alpha, scale=1.0):
        put(f, self.ring, cx, cy, scale=(0.7 + 0.3 * ease_out_back(p)) * scale, alpha=ease_out_cubic(p) * alpha)
        put(f, self.dash, cx, cy, scale=(0.7 + 0.3 * ease_out_back(p)) * scale, alpha=ease_out_cubic(p) * alpha * 0.9, rot=t * 22)

    def draw(self, i: int, t: float, captions=True) -> Image.Image:
        sc = self.scenes[i]
        a = self.prepare(i)
        f = self.bg.frame(sc.start + t)
        self._chrome(f, i, t)
        alpha = clamp01((sc.duration - t) / 0.2) if i < len(self.scenes) - 1 else 1.0
        bob = 14 * math.sin(2 * math.pi * t / 2.3)
        wob = 5 * math.sin(2 * math.pi * t / 3.1)

        if sc.kind == "hook":
            shake = (0, 0)
            if t < 0.45:
                r = np.random.default_rng(int(t * 1000))
                amp = 9 * (1 - t / 0.45)
                shake = (r.uniform(-amp, amp), r.uniform(-amp, amp))
            if "kicker" in a:
                p = (t - 0.02) / 0.35
                put(f, a["kicker"], 540 + shake[0], 400 + shake[1], scale=0.4 + 0.6 * ease_out_back(p), alpha=ease_out_cubic(p) * alpha, rot=-3 + 1.5 * math.sin(t * 5))
            pe = (t - 0.05) / 0.5
            self._orbit(f, 540, 705, t, pe, alpha, scale=0.92)
            put(f, a["emoji"], 540 + shake[0], 705 + bob + shake[1], scale=0.92 * ease_out_back((t - 0.15) / 0.5), alpha=alpha, rot=wob)
            self._head(f, a["head"], t, 0.3, alpha, shake)
        elif sc.kind == "point":
            self._head(f, a["head"], t, 0.08, alpha)
            if sc.stat:
                pe = (t - 0.05) / 0.45
                put(f, a["emoji"], 540, 720 + bob * 0.6, scale=ease_out_back(pe), alpha=alpha, rot=wob)
                put(f, self._stat_sprite(self._count(sc.stat, t)), 540, 975, scale=0.7 + 0.3 * ease_out_back((t - 0.1) / 0.4), alpha=ease_out_cubic((t - 0.1) / 0.3) * alpha)
            else:
                pe = (t - 0.05) / 0.5
                self._orbit(f, 540, 880, t, pe, alpha)
                put(f, a["emoji"], 540, 880 + bob, scale=ease_out_back((t - 0.12) / 0.5), alpha=alpha, rot=wob)
        else:  # cta
            pe = (t - 0.05) / 0.55
            self._orbit(f, 540, 650, t, pe, 1.0, scale=0.9)
            put(f, a["mark"], 540, 650, scale=ease_out_back((t - 0.1) / 0.55) * (1 + 0.03 * math.sin(t * 4)))
            ph = (t - 0.35) / 0.4
            put(f, a["handle"], 540, 945, scale=0.7 + 0.3 * ease_out_back(ph), alpha=ease_out_cubic(ph))
            pb = (t - 0.55) / 0.45
            pulse = 1 + 0.045 * max(0, math.sin((t - 1.0) * 5.5)) if t > 1.0 else 1
            bx, by = 540, 1080
            put(f, a["button"], bx, by, scale=(0.5 + 0.5 * ease_out_back(pb)) * pulse, alpha=ease_out_cubic(pb))
            if t > 1.0:
                tap = abs(math.sin((t - 1.0) * 2.75))
                put(f, a["hand"], bx + 185, by + 62 + 16 * tap, alpha=ease_out_cubic((t - 1.0) / 0.3), rot=12)
            ps = (t - 0.8) / 0.4
            sub, bm = a["sub"], a["bookmark"]
            sw = sub.width - 2 * sub.info["pad"] + 14 + bm.width
            sx_right = 540 + sw / 2
            put(f, bm, sx_right - bm.width / 2, 1240, alpha=ease_out_cubic(ps))
            put(f, sub, sx_right - bm.width - 14 - (sub.width - 2 * sub.info["pad"]) / 2, 1240, alpha=ease_out_cubic(ps))

        if captions and a["cap"]:
            ca = ease_out_cubic(t / 0.2) * alpha
            if sc.kind == "cta":
                ca *= 0.0 if t < 0.3 else 1.0
            self._caps(f, a["cap"], sc.words, t, ca)
        return f

    def _count(self, stat: str, t: float) -> str:
        m = re.fullmatch(r"(\D*?)([0-9٠-٩][0-9٠-٩,.]*)(.*)", stat.strip())
        if not m:
            return stat
        pre, num, post = m.groups()
        arabic = bool(re.search(r"[٠-٩]", num))
        plain = num.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).replace(",", "")
        try:
            target = float(plain)
        except ValueError:
            return stat
        p = ease_out_cubic((t - 0.1) / 0.9)
        if p >= 1:
            return stat
        decimals = len(plain.split(".")[1]) if "." in plain else 0
        is_year = decimals == 0 and 1000 <= target <= 2100 and not post.strip()
        startv = target - 60 if is_year else 0
        v = startv + (target - startv) * p
        s = f"{v:.{decimals}f}" if decimals else str(int(v))
        if "," in num and not is_year:
            s = f"{int(v):,}"
        if arabic:
            s = s.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")).replace(",", "٬")
        return pre + s + post

    def frame_rgb(self, i, t, captions=True):
        arr = np.asarray(self.draw(i, t, captions).convert("RGB"))
        k = int(round(t * FPS))
        strengths = [18, 11, 6, 3]
        if k < len(strengths):
            arr = glitch(arr, strengths[k], np.random.default_rng(self.seed * 100 + i * 10 + k))
        return arr

    def render_scene(self, i: int, path: Path):
        sc = self.scenes[i]
        n = int(round(sc.duration * FPS))
        tmp = path.with_name(path.stem + ".part.mp4")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-r", str(FPS), "-i", "-", *X264, "-r", str(FPS), str(tmp)]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            for k in range(n):
                p.stdin.write(self.frame_rgb(i, k / FPS).tobytes())
        finally:
            p.stdin.close()
            rc = p.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed on scene {i}")
        tmp.rename(path)
        return path

    def cover(self, path: Path):
        """A clean cover image (hook scene, no captions) to pick as the Reel's cover."""
        sc = self.scenes[0]
        t = min(sc.duration - 0.25, 1.8)
        self.draw(0, t, captions=False).convert("RGB").save(path, quality=92)


def concat(parts: list[Path], out: Path):
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    tmp = out.with_name(out.stem + ".part.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(tmp)], check=True)
    tmp.rename(out)
    lst.unlink()
