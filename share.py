"""Shareable pick card: a 1080x1350 PNG in the app's ticket style."""
import io
import os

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


def _headshot(url, size):
    if not url:
        return None
    try:
        im = Image.open(io.BytesIO(requests.get(url, timeout=8).content)).convert("RGBA")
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
        verdict += f"  {units:g}U"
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
    d.text((nx + 120, y - 30), odds, font=FONT("BigShoulders-ExtraBold", 84), fill=CHALK)
    d.text((nx + 120, y + 66), f"at {book}", font=_fit(d, f"at {book}", "Barlow-SemiBold", 40, W - nx - 220), fill=FOG)
    if model:
        d.text((nx + 120, y + 118), f"Stats model {model:.0f}%", font=FONT("Barlow-SemiBold", 34),
               fill=HIT if model >= 50 else HEAT)
    d.rounded_rectangle((100, y + 180, W - 100, y + 196), radius=8, fill="#22344D")
    d.rounded_rectangle((100, y + 180, 100 + (W - 200) * prob / 100, y + 196), radius=8, fill=col)
    # last 10 + model
    y2 = y + 240
    if l10:
        d.text((100, y2), "Last 10", font=FONT("Barlow-SemiBold", 34), fill=FOG)
        for i, h in enumerate(l10[-10:]):
            x0 = 260 + i * 52
            d.rounded_rectangle((x0, y2 + 4, x0 + 40, y2 + 44), radius=8, fill=HIT if h else MISS)

    # gates
    if gates:
        gx, gy = 100, y2 + 82
        gf = FONT("Barlow-SemiBold", 30)
        for name, state in gates:
            tw = d.textlength(name, font=gf)
            d.rounded_rectangle((gx, gy, gx + tw + 40, gy + 54), radius=12, fill="#1F3049")
            d.ellipse((gx + 14, gy + 20, gx + 28, gy + 34), fill=GATE_COL.get(state, FOG))
            d.text((gx + 34, gy + 9), name, font=gf, fill=CHALK)
            gx += tw + 52
    d.text((W // 2, H_ - 80), "Estimates, not guarantees. Bet responsibly.", font=FONT("Barlow-Regular", 30),
           fill=FOG, anchor="ma")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
