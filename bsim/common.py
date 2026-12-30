"""Small helpers shared by the ports. They copy JavaScript's behaviour where the original relied on it."""
import csv
import hashlib
import io
import math
import re
import unicodedata

NAN = float("nan")


def num(v):
    """JS `+v` for a CSV cell: '' / NA -> NaN."""
    if v is None or v == "" or v == "NA":
        return NAN
    try:
        return float(v)
    except (TypeError, ValueError):
        return NAN


def z(v):
    return 0.0 if v != v else v


def isnan(v):
    return v != v


def jround(x):
    """JS Math.round: halves go up."""
    return math.floor(x + 0.5)


def r2(x, d):
    if x != x or x in (math.inf, -math.inf):
        return x
    p = 10 ** d
    return math.floor(x * p + 0.5) / p


def parse_csv(text, keep=None):
    """Rows as dicts of strings, NA -> ''. keep(cells, col) filters before building the dict."""
    if not text:
        return []
    rd = csv.reader(io.StringIO(text))
    head = None
    rows = []
    for cells in rd:
        if head is None:
            head = [h.lstrip("﻿") for h in cells]
            col = {h: i for i, h in enumerate(head)}
            continue
        if len(cells) <= 1:
            continue
        if keep and not keep(cells, col):
            continue
        o = {}
        for k, h in enumerate(head):
            v = cells[k] if k < len(cells) else ""
            o[h] = "" if v == "NA" else v
        rows.append(o)
    return rows


def norm(s):
    """Player-name key used to match Underdog / Kalshi / sportsbook names to
    box-score names. Same rules as names.player_key (the sim package stays
    standalone, so the logic is mirrored): accent fold, hyphen split,
    initials merged, trailing suffix stripped, nickname first names."""
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    for a, b in (("ø", "o"), ("đ", "d"), ("ł", "l"), ("æ", "ae"), ("ß", "ss")):
        s = s.replace(a, b)
    words = re.sub(r"[^a-z ]", " ", s.replace("-", " ").replace("'", "")
                   .replace(".", "")).split()
    while words and words[-1] in {"jr", "sr", "ii", "iii", "iv", "v"}:
        words.pop()
    merged, i = [], 0
    while i < len(words):
        if len(words[i]) == 1:
            j = i
            while j < len(words) and len(words[j]) == 1:
                j += 1
            run = "".join(words[i:j])
            merged.append(run); i = j
        else:
            merged.append(words[i]); i += 1
    alias = {"nic": "nicolas", "mo": "mohamed", "cam": "cameron",
             "mitch": "mitchell", "gui": "guilherme", "bones": "nahshon",
             "sasha": "aleksandar", "bub": "carlton", "tank": "nathaniel",
             "hollywood": "marquise"}
    if merged and merged[0] in alias:
        merged[0] = alias[merged[0]]
    return " ".join(merged)


def today_et():
    """Today in America/New_York. Servers run UTC, where date.today()
    rolls over at 7pm ET in winter -- mid-slate -- and tonight's games
    vanish from the sim's upcoming list every evening."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/New_York")).date()


def days_between(a, b):
    """Whole days from date string a to date string b (YYYY-MM-DD...)."""
    from datetime import date
    da = date.fromisoformat(a[:10])
    db = date.fromisoformat(b[:10])
    return (db - da).days


def am_to_prob(am):
    if am is None or am != am:
        return None
    return -am / (-am + 100) if am < 0 else 100 / (am + 100)


# Adaptive run counts: board-wide prop checks use a quick first pass. Props near
# the price/EV decision boundary are selectively re-run at DEEP_RUNS. The
# interactive full-game Sim tab uses GAME_RUNS as its default.
# At p=0.50, Monte Carlo standard error is ~0.22 percentage points at 50k
# and ~0.16 points at 100k; doubling runs improves precision, not model quality.
FIRST_RUNS = 10000
DEEP_RUNS = 100000
DEEP_BAND = 0.03
GAME_RUNS = 50000   # default full-game run count; deep dives can opt into 100k
EV_MIN = 0.025


def game_seed(*parts):
    """Stable per-game seed."""
    src = "|".join(str(x) for x in parts if x is not None)
    return int(hashlib.sha256(src.encode()).hexdigest()[:8], 16)


def close_call(p, price):
    """Close to break-even, or a small-p tail needing 100k runs."""
    if p is not None and (p < 0.05 or p > 0.95):
        return True
    be = am_to_prob(price)
    if be is None:
        return False
    return abs(p - be * (1 + EV_MIN)) <= DEEP_BAND


def prob_to_am(p):
    if p is None or p <= 0 or p >= 1:
        return None
    return -jround(100 * p / (1 - p)) if p >= 0.5 else jround(100 * (1 - p) / p)


def over_prob(arr, line):
    """Chance of going over, pushes left out (like the books)."""
    import numpy as np
    a = np.asarray(arr)
    o = int(np.count_nonzero(a > line))
    u = int(np.count_nonzero(a < line))
    return o / (o + u) if o + u else 0.5


def median(arr):
    import numpy as np
    a = np.sort(np.asarray(arr))
    return float(a[len(a) >> 1]) if len(a) else NAN


def jsum(it):
    """Left-to-right float sum like JS reduce (Python's sum() compensates rounding, which shifts r2 ties)."""
    s = 0.0
    for x in it:
        s += x
    return s


def still_questionable(p, out):
    """True while a player's status is open. A posted lineup that has him active
    (out[id] is False) settles it, unless a what-if asked for him to be questionable."""
    return bool(p.get("q")) and ((out or {}).get(p["id"]) is not False or bool(p.get("force_q")))
