"""Shareable pick card: a 1080x1350 PNG in the app's ticket style."""
import io
import math
import os
import re

import requests
from PIL import Image, ImageDraw, ImageFont

import time as _time
LOADED_AT = _time.time()  # app.py reloads this file when it changes on disk

HERE = os.path.dirname(__file__)
FONT = lambda name, size: ImageFont.truetype(os.path.join(HERE, "static", "fonts", f"{name}.ttf"), size)
NIGHT, RINK, RINK2, CHALK, FOG = "#0D1B2A", "#15263A", "#1B2F48", "#F2EFE6", "#8A9BB0"
HIT, MISS, HEAT, WAIT = "#2BD47D", "#FF5A5F", "#FFB020", "#B9A6FF"
GATE_COL = {"pass": HIT, "fail": MISS, "pending": WAIT, "caution": HEAT, "na": FOG}


def level(p):
    return MISS if p < 40 else HEAT if p < 55 else "#B7E36B" if p < 66 else HIT


def _text(x, cap=120):
    """Any payload field -> safe display text (None/numbers/dicts and
    5,000-char names used to crash or overflow the card)."""
    if x is None:
        return ""
    return " ".join(str(x).split())[:cap]


def _pct(x, default=None):
    if isinstance(x, bool):
        return default
    try:
        f = float(x)
    except (TypeError, ValueError):
        return default
    return min(max(f, 0.0), 100.0) if math.isfinite(f) else default


def _headshot(url, size):
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    try:
        # Bounded download + pixel cap: a giant or hostile image URL
        # must not hang/OOM the share render.
        with requests.get(url, timeout=8, stream=True) as resp:
            data = resp.raw.read(2_000_001, decode_content=True)
        if len(data) > 2_000_000:
            return None
        im = Image.open(io.BytesIO(data))
        if im.size[0] * im.size[1] > 25_000_000:
            return None
        im = im.convert("RGBA")
    except Exception:
        return None
    w, h = im.size
    side = min(w, h)
    im = im.crop(((w - side) // 2, 0, (w + side) // 2, side)).resize((size, size))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    bg = Image.new("RGBA", (size, size), RINK2)
    bg.paste(im, (0, 0), im)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(bg, (0, 0), mask)
    return out


def _fit(draw, text, name, size, max_w):
    while size > 20:
        f = FONT(name, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 4
    return FONT(name, size)


def card_png(*, title, pick, prob, odds, book, game, when, verdict="", verdict_col=HIT, head="",
             l10=None, gates=None, model=None, units=None):
    title, pick = _text(title, 80), _text(pick, 80)
    game, when = _text(game, 80), _text(when, 40)
    odds, book = _text(odds, 20), _text(book, 40)
    verdict = _text(verdict, 40)
    if not (isinstance(verdict_col, str)
            and re.fullmatch(r"#[0-9A-Fa-f]{6}", verdict_col)):
        verdict_col = HIT
    prob = _pct(prob, 0.0)
    model = _pct(model)
    units = units if isinstance(units, (int, float)) \
        and not isinstance(units, bool) and math.isfinite(units) \
        and 0 < units <= 100 else None
    W, H_ = 1080, 1350
    im = Image.new("RGB", (W, H_), NIGHT)
    d = ImageDraw.Draw(im)
    # masthead
    d.text((70, 60), "Better Bets", font=FONT("BigShoulders-Black", 92), fill=CHALK)
    x = 70 + d.textlength("Better Bets ", font=FONT("BigShoulders-Black", 92))
    d.text((x, 60), "AI", font=FONT("BigShoulders-Black", 92), fill=HIT)
    d.text((W - 70, 88), when, font=FONT("Barlow-SemiBold", 34), fill=FOG, anchor="ra")
    d.rectangle((70, 178, W - 70, 182), fill=CHALK)
    # ticket
    top, bot = 230, 1210
    d.rounded_rectangle((60, top, W - 60, bot), radius=34, fill=RINK)
    notch_y = top + 120
    for cx in (60, W - 60):
        d.ellipse((cx - 26, notch_y - 26, cx + 26, notch_y + 26), fill=NIGHT)
    for xx in range(100, W - 100, 36):
        d.line((xx, notch_y, xx + 18, notch_y), fill="#33465F", width=4)
    d.text((100, top + 46), game, font=_fit(d, game, "Barlow-SemiBold", 36, 620), fill=FOG)
    verdict = "".join(ch for ch in verdict if ord(ch) < 0x2000).strip()  # emoji aren't in the font
    if units and verdict:
        verdict += f"  {units:g}% STAKE"
    if verdict:
        vf = FONT("BigShoulders-ExtraBold", 44)
        tw = d.textlength(verdict, font=vf)
        d.rounded_rectangle((W - 100 - tw - 40, top + 34, W - 100, top + 96), radius=12, fill=verdict_col)
        d.text((W - 120 - tw, top + 40), verdict, font=vf, fill=NIGHT)
    # player
    y = notch_y + 60
    hs = _headshot(head, 170)
    tx = 100
    if hs:
        im.paste(hs, (100, y), hs)
        tx = 300
    d.text((tx, y + 6), title, font=_fit(d, title, "Barlow-SemiBold", 46, W - tx - 100), fill=FOG)
    d.text((tx, y + 62), pick, font=_fit(d, pick, "BigShoulders-ExtraBold", 96, W - tx - 100), fill=CHALK)
    # the number
    y = 760
    col = level(prob)
    big = FONT("BigShoulders-Black", 300)
    num = f"{prob:.0f}"
    d.text((100, y - 150), num, font=big, fill=col)
    nx = 100 + d.textlength(num, font=big)
    d.text((nx + 8, y + 18), "%", font=FONT("BigShoulders-Black", 120), fill=col)
    d.text((nx + 120, y - 92), "to hit", font=FONT("Barlow-SemiBold", 40), fill=FOG)
    d.text((nx + 120, y - 30), odds,
           font=_fit(d, odds, "BigShoulders-ExtraBold", 84, W - nx - 220),
           fill=CHALK)
    d.text((nx + 120, y + 66), f"at {book}", font=_fit(d, f"at {book}", "Barlow-SemiBold", 40, W - nx - 220), fill=FOG)
    if model:
        d.text((nx + 120, y + 118), f"Stats model {model:.0f}%", font=FONT("Barlow-SemiBold", 34),
               fill=HIT if model >= 50 else HEAT)
    d.rounded_rectangle((100, y + 180, W - 100, y + 196), radius=8, fill="#22344D")
    d.rounded_rectangle((100, y + 180, 100 + (W - 200) * prob / 100, y + 196), radius=8, fill=col)
    # last 10 + model
    y2 = y + 240
    if isinstance(l10, (list, tuple)) and l10:
        d.text((100, y2), "Last 10", font=FONT("Barlow-SemiBold", 34), fill=FOG)
        for i, h in enumerate(list(l10)[-10:]):
            x0 = 260 + i * 52
            d.rounded_rectangle((x0, y2 + 4, x0 + 40, y2 + 44), radius=8, fill=HIT if h else MISS)

    # gates
    if isinstance(gates, (list, tuple)) and gates:
        gx, gy = 100, y2 + 82
        gf = FONT("Barlow-SemiBold", 30)
        for pair in gates[:12]:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            name, state = _text(pair[0], 24), pair[1]
            if not name:
                continue
            tw = d.textlength(name, font=gf)
            if gx + tw + 40 > W - 100:  # wrap instead of running off-card
                gx, gy = 100, gy + 66
                if gy + 54 > bot - 10:
                    break
            d.rounded_rectangle((gx, gy, gx + tw + 40, gy + 54), radius=12, fill="#1F3049")
            d.ellipse((gx + 14, gy + 20, gx + 28, gy + 34),
                      fill=GATE_COL.get(state, FOG)
                      if isinstance(state, str) else FOG)
            d.text((gx + 34, gy + 9), name, font=gf, fill=CHALK)
            gx += tw + 52
    d.text((W // 2, H_ - 80), "Estimates, not guarantees. Bet responsibly.", font=FONT("Barlow-Regular", 30),
           fill=FOG, anchor="ma")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
