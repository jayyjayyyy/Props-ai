"""Underdog Higher/Lower lines and Kalshi prop markets -> a Higher or Lower call from the simulation.
Port of Betting Sim's dfs.js: backtested calibration, Flex break-even math, the pick call, correlation."""
import math
import re

import numpy as np

from .common import norm, over_prob

# ---- stat keys and labels (NFL, NBA, NHL)
KEYS = ["pyds", "ptd", "ryds", "rec", "recyds", "td", "ryds+recyds", "pyds+ryds"]
NBA_KEYS = ["pts", "reb", "ast", "fg3m", "pts+reb+ast", "pts+reb", "pts+ast", "reb+ast", "stl", "blk", "stl+blk", "tov"]
NHL_KEYS = ["hsog", "hpts", "hg", "ha", "hsv", "hblk", "hhit"]
KEYS_FOR = {"NFL": KEYS, "NBA": NBA_KEYS, "NHL": NHL_KEYS}
LABEL = {"pyds": "Pass yds", "ptd": "Pass TDs", "ryds": "Rush yds", "rec": "Receptions", "recyds": "Rec yds",
         "td": "Rush + rec TDs", "ryds+recyds": "Rush + rec yds", "pyds+ryds": "Pass + rush yds",
         "pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "3-pointers", "pts+reb+ast": "Pts + reb + ast",
         "pts+reb": "Pts + reb", "pts+ast": "Pts + ast", "reb+ast": "Reb + ast", "stl": "Steals", "blk": "Blocks",
         "stl+blk": "Steals + blocks", "tov": "Turnovers",
         "hsog": "Shots on goal", "hpts": "Points", "hg": "Goals", "ha": "Assists", "hsv": "Saves",
         "hblk": "Blocked shots", "hhit": "Hits"}
# Better Bets market names -> sim stat key, by sport
MARKET_KEY = {
    "NFL": {"Pass Yds": "pyds", "Pass TDs": "ptd", "Rush Yds": "ryds", "Receptions": "rec", "Rec Yds": "recyds",
            "Anytime TD": "td", "Rush+Rec Yds": "ryds+recyds", "Completions": "cmp"},
    "NBA": {"Points": "pts", "Rebounds": "reb", "Assists": "ast", "3PM": "fg3m", "Pts+Reb+Ast": "pts+reb+ast",
            "Pts+Reb": "pts+reb", "Pts+Ast": "pts+ast", "Reb+Ast": "reb+ast", "Steals": "stl", "Blocks": "blk",
            "Turnovers": "tov"},
    "NHL": {"Shots on Goal": "hsog", "Points": "hpts", "Goals": "hg", "Assists": "ha", "Saves": "hsv",
            "Blocked Shots": "hblk"},
}

UD_STAT = {"passing_yds": "pyds", "pass_yds": "pyds", "passing_tds": "ptd", "pass_tds": "ptd", "rushing_yds": "ryds",
           "rush_yds": "ryds", "receiving_yds": "recyds", "rec_yds": "recyds", "receptions": "rec",
           "rush_rec_yds": "ryds+recyds", "pass_rush_yds": "pyds+ryds", "rush_rec_tds": "td"}
UD_NBA = {"points": "pts", "rebounds": "reb", "assists": "ast", "three_points_made": "fg3m", "threes_made": "fg3m",
          "three_pointers_made": "fg3m", "3_pointers_made": "fg3m", "pts_rebs_asts": "pts+reb+ast", "pts_rebs": "pts+reb",
          "pts_asts": "pts+ast", "rebs_asts": "reb+ast", "steals": "stl", "blocks": "blk", "blks_stls": "stl+blk",
          "turnovers": "tov"}
UD_NHL = {"shots": "hsog", "shots_on_goal": "hsog", "sog": "hsog", "points": "hpts", "goals": "hg", "assists": "ha",
          "saves": "hsv", "goalie_saves": "hsv", "blocked_shots": "hblk", "blocks": "hblk", "hits": "hhit"}


def _t(t):
    return re.sub(r"\s+", " ", str(t or "").lower())


def stat_from_text_nba(t):
    t = _t(t)
    if re.search(r"(season|playoff|career|1st|2nd|3rd|4th|first|second|quarter|half|\b[1-4]q\b|\b[12]h\b|fantasy|double|triple|minutes|free throw|field goal)", t):
        return None
    P, R, A = re.compile(r"(points|pts)"), re.compile(r"(rebounds|rebs|reb)"), re.compile(r"(assists|asts|ast)")
    if re.search(r"pra\b", t) or (P.search(t) and R.search(t) and A.search(t)):
        return "pts+reb+ast"
    if P.search(t) and R.search(t):
        return "pts+reb"
    if P.search(t) and A.search(t):
        return "pts+ast"
    if R.search(t) and A.search(t):
        return "reb+ast"
    if re.search(r"(blocks|blks).*(steals|stls)|(steals|stls).*(blocks|blks)|stocks", t):
        return "stl+blk"
    if re.search(r"(3-?pt|3-point|three|3pm|threes)", t):
        return "fg3m"
    for rx, k in ((P, "pts"), (R, "reb"), (A, "ast")):
        if rx.search(t):
            return k
    for w, k in (("steals", "stl"), ("blocks", "blk"), ("turnovers", "tov")):
        if w in t:
            return k
    return None


def stat_from_text_nhl(t):
    t = _t(t)
    if re.search(r"(season|playoff|career|1st|2nd|3rd|first|second|third|period|power ?play|fantasy|faceoff|time on ice|goals against|penalty)", t):
        return None
    if "saves" in t:
        return "hsv"
    if re.search(r"blocked|blocks", t):
        return "hblk"
    if re.search(r"shots on goal|\bsog\b|shots", t):
        return "hsog"
    if "hits" in t:
        return "hhit"
    if "points" in t:
        return "hpts"
    if re.search(r"assists?", t):
        return "ha"
    if re.search(r"goal ?scorer|score a goal|goals?", t):
        return "hg"
    return None


def stat_from_text(t):
    t = _t(t)
    if re.search(r"(season|playoff|career|week \d|weekly|1st|2nd|3rd|4th|first|second|quarter|half|\b[1-4]q\b|\b[12]h\b|longest|attempt|completion|interception|fantasy|kick|sack|tackle)", t):
        return None
    pats = [(r"rush(ing)?\s*(\+|and|&)\s*rec(eiving)?\s*(yds|yards)", "ryds+recyds"),
            (r"pass(ing)?\s*(\+|and|&)\s*rush(ing)?\s*(yds|yards)", "pyds+ryds"),
            (r"rush(ing)?\s*(\+|and|&)\s*rec(eiving)?\s*(tds|touchdowns)", "td"),
            (r"pass(ing)? (yds|yards)", "pyds"), (r"pass(ing)? (tds|touchdowns)", "ptd"),
            (r"rush(ing)? (yds|yards)", "ryds"), (r"(receiving|rec) (yds|yards)", "recyds"),
            (r"receptions|catches", "rec"),
            (r"anytime|touchdown scorer|score a (td|touchdown)|(scores?|record) (a|1\+|\d\+) ?(td|touchdown)", "td")]
    for rx, k in pats:
        if re.search(rx, t):
            return k
    return None


TEXT_FOR = {"NFL": stat_from_text, "NBA": stat_from_text_nba, "NHL": stat_from_text_nhl}
UD_FOR = {"NFL": UD_STAT, "NBA": UD_NBA, "NHL": UD_NHL}

# ---- Underdog: the /v1 board feed their web app uses
UD_URLS = ["https://api.underdogfantasy.com/v1/over_under_lines?sport_id={sport}",
           "https://api.underdogfantasy.com/v1/over_under_lines"]


def _numv(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def parse_underdog(j, sport="NFL"):
    MAP, TXT = UD_FOR[sport], TEXT_FOR[sport]
    by = lambda arr: {x["id"]: x for x in (arr or [])}
    players, apps = by(j.get("players")), by(j.get("appearances"))
    games = by((j.get("games") or []) + (j.get("solo_games") or []))
    by_key, n, total, nsport, skipped = {}, 0, 0, 0, {}
    for L in j.get("over_under_lines") or []:
        total += 1
        if L.get("status") and L["status"] != "active":
            continue
        ou = L.get("over_under") or {}
        as_ = ou.get("appearance_stat") or {}
        ap = apps.get(as_.get("appearance_id"))
        pl = ap and players.get(ap.get("player_id"))
        if not pl or str(pl.get("sport_id") or "").upper() != sport:
            continue
        nsport += 1
        k = MAP.get(str(as_.get("stat") or "").lower()) or TXT(as_.get("display_stat") or ou.get("title"))
        line = _numv(L.get("stat_value"))
        if not k or line is None:
            nm = as_.get("display_stat") or as_.get("stat") or "?"
            skipped[nm] = skipped.get(nm, 0) + 1
            continue
        hi = lo = None
        for o in L.get("options") or []:
            m = _numv(o.get("payout_multiplier"))
            m = 1 if m is None else m
            c = str(o.get("choice") or "").lower()
            if c in ("higher", "over"):
                hi = m
            elif c in ("lower", "under"):
                lo = m
        if hi is None and lo is None:
            hi = lo = 1
        name = " ".join(x for x in (pl.get("first_name"), pl.get("last_name")) if x) or pl.get("name") or ""
        g = games.get(ap.get("match_id"))
        rec = {"name": name, "k": k, "line": line, "hi": hi, "lo": lo,
               "game": (g.get("abbreviated_title") or g.get("title") or "") if g else "", "two": hi is not None and lo is not None}
        key = norm(name) + "|" + k
        old = by_key.get(key)
        off = lambda r: (0 if r["two"] else 10) + abs((r["hi"] if r["hi"] is not None else 1) - 1) + abs((r["lo"] if r["lo"] is not None else 1) - 1)
        if not old:
            n += 1
        if not old or off(rec) < off(old):
            by_key[key] = rec
    return {"byKey": by_key, "n": n, "total": total, "nsport": nsport, "skipped": skipped}


# ---- Kalshi: public market data, no login


def _dollars(d, c):
    a = _numv(d)
    if a is not None:
        return a
    b = _numv(c)
    return b / 100 if b is not None else None


def kalshi_price(m):
    """The YES ask. The bid/ask mid is not a price anyone can buy."""
    ask = _dollars(m.get("yes_ask_dollars"), m.get("yes_ask"))
    if ask and 0 < ask < 1:
        return ask
    return None


def over_point(m, k, text):
    # The title / yes_sub_title wins. A ticker suffix is not a line.
    try:
        import kalshi_client
        line = kalshi_client.line_from_text(m.get("yes_sub_title"), m.get("title"), text)
        if line is not None:
            return line
    except Exception:
        pass
    fs, st = _numv(m.get("floor_strike")), str(m.get("strike_type") or "").lower()
    if fs is not None and st == "greater":
        return fs
    if fs is not None and st in ("greater_or_equal", "greater_or_equal_to"):
        return fs - 0.5
    if st and st != "greater" and not st.startswith("greater") and st not in ("custom", "structured"):
        return None
    x = re.search(r"(\d+(?:\.\d+)?)\s*\+", text)
    if x:
        return float(x.group(1)) - 0.5
    x = re.search(r"(?:over|more than|at least)\s+(\d+(?:\.\d+)?)", text)
    if x:
        return float(x.group(1)) - 0.5 if "at least" in x.group(0) else float(x.group(1))
    if k in ("td", "hg", "ha", "hpts"):
        return 0.5
    return None



def _ladder(ks, name, k):
    nn = norm(name)
    if not nn or not ks:
        return []
    return sorted((m for m in ks if m["k"] == k and f" {nn} " in f" {m['t']} "), key=lambda m: m["o"])


def kalshi_at(ks, name, k, line):
    """Kalshi's chance the stat goes over `line`, read off that player's ladder of strikes."""
    lad = _ladder(ks, name, k)
    if not lad:
        return None
    for m in lad:
        if abs(m["o"] - line) < 0.01:
            return {"p": m["p"], "o": m["o"], "exact": True}
    for a, b in zip(lad, lad[1:]):
        if a["o"] < line < b["o"]:
            return {"p": a["p"] + (b["p"] - a["p"]) * (line - a["o"]) / (b["o"] - a["o"]),
                    "o": a["o"] if abs(a["o"] - line) < abs(b["o"] - line) else b["o"], "exact": False}
    near = min(lad, key=lambda m: abs(m["o"] - line))
    return {"p": near["p"], "o": near["o"], "exact": False} if abs(near["o"] - line) <= max(1, 0.08 * abs(line)) else None


# ---- Flex math: the per-pick hit rate where an entry breaks even.
# Underdog Flex payouts (Dec 2026): all right, one miss, two misses. 5-pick pays nothing on two misses.
PAY = {5: [10, 2.5, 0], 6: [25, 2.6, 0.25]}


def flex_need(n, pays):
    C = lambda a, b: math.comb(a, b)
    ev = lambda p: sum((m or 0) * C(n, miss) * p ** (n - miss) * (1 - p) ** miss for miss, m in enumerate(pays))
    lo, hi = 0.3, 0.95
    if ev(hi) < 1:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ev(mid) < 1 else (lo, mid)
    return hi


# ---- Calibration: the raw sim is overconfident, mostly on Overs. logit(p) = a + bOver*max(x,0) + bUnder*min(x,0),
# x = logit(raw sim). NFL fit on ~50,000 QB/RB/WR/TE stat lines 2022-25; NBA on 167,000 lines 2023-26;
# NHL on 190,000 lines 2023-26 (goals left as the sim has them). Each season held out in turn.
# [lean, slope when the raw Over chance is above 50%, slope when below], on the log-odds of the raw
# Over chance. Refit Dec 18 2026 for the fixed sims (docs/SIM_LEVEL_DEC18.md, "The correction
# curves"): the lean is refit on the walk-forward games at lines the sim sees as close calls,
# and each slope is the old one divided by how much less extreme the fixed sim's raw chances are.
# OLD_CAL is the set fitted for the sims before the fix (hsv is unchanged: saves did not move).
# Dec 20 2026: the four NFL leans (pyds, ryds, rec, recyds) refit for NFL sim version 4, which keeps
# each player's share through the run-to-run noise and prices a prop on the games he plays. How
# often the real number beat the sim's median, 2024-25 weeks 5-18 then 2026 weeks 5-15 (held out):
# passing 53% / 56%, rushing 47% / 48%, catches 56% / 56%, receiving yards 53% / 54% among players
# with a box-score line, and 2-3 points lower counting active players with none (some of those
# never took the field, which voids the bet). The leans sit between the two counts. Slopes unchanged.
# Version 5 (same day) catches 1.0 of each receiver's own rate instead of 0.96: receptions beat its
# median 53.6% / 53.2% for players who played (52.3% / 47.5% counting every listed player), so the
# catches lean went 0.15 -> 0.08. Version 7 (unlisted receivers' yards to the listed ones): passing
# yards beat the median 55.0% / 57.1% (lean 0.10 -> 0.20), receiving yards 52.2% / 53.3% for
# players who played and 50.8% / 47.5% for every listed one (0.06 -> 0.04).
OLD_CAL = {"pyds": [-0.073, 0.645, 0.323], "ryds": [-0.181, 0.468, 0.594], "rec": [-0.167, 0.445, 0.746],
           "recyds": [-0.133, 0.436, 0.661], "ptd": [-0.156, 0.885, 0.631], "td": [-0.35, 0.745, 0.718],
           "ryds+recyds": [-0.17, 0.532, 0.614], "pyds+ryds": [-0.16, 0.792, 0.28],
           "ast": [0.059, 0.729, 0.774], "blk": [0.093, 0.971, 1.005], "fg3m": [0.151, 0.849, 0.985],
           "pts": [-0.034, 0.554, 0.527], "pts+ast": [-0.005, 0.537, 0.562],
           "pts+reb": [-0.018, 0.542, 0.518], "pts+reb+ast": [0.0, 0.515, 0.526],
           "reb": [-0.025, 0.77, 0.629], "reb+ast": [0.035, 0.675, 0.648], "stl": [-0.012, 0.803, 1.008],
           "stl+blk": [-0.017, 0.789, 0.812], "tov": [-0.014, 0.896, 0.878], "ha": [-0.004, 0.912, 0.929],
           "hblk": [-0.037, 0.841, 1.11], "hg": [0, 1, 1], "hhit": [-0.015, 0.69, 0.739],
           "hpts": [0.164, 0.982, 1.144], "hsog": [0.104, 1.087, 1.129], "hsv": [0.088, 1.294, 1.528]}
CAL = {"pyds": [0.2, 0.681, 0.681], "ryds": [-0.08, 0.49, 0.623], "rec": [0.08, 0.445, 0.746],
       "recyds": [0.04, 0.436, 0.661], "ptd": [0.012, 0.885, 0.631], "td": [-0.3, 0.745, 0.718],
       "ryds+recyds": [0.013, 0.532, 0.614], "pyds+ryds": [0.028, 0.837, 0.837],
       "ast": [0.034, 0.841, 0.893], "blk": [-0.072, 1.0, 1.005], "fg3m": [0.087, 0.965, 1.0],
       "pts": [0.011, 0.631, 0.601], "pts+ast": [0.037, 0.621, 0.65], "pts+reb": [0.015, 0.645, 0.616],
       "pts+reb+ast": [0.055, 0.619, 0.632], "reb": [0.002, 0.923, 0.754],
       "reb+ast": [0.006, 0.825, 0.792], "stl": [0.076, 0.885, 1.008], "stl+blk": [0.001, 0.89, 0.916],
       "tov": [0.057, 1.0, 0.995], "ha": [-0.017, 0.947, 0.964], "hblk": [0.1, 0.836, 1.11],
       "hg": [-0.127, 1, 1], "hhit": [-0.107, 0.681, 0.728], "hpts": [0.015, 0.994, 1.144],
       "hsog": [-0.048, 1.129, 1.173], "hsv": [0.088, 1.294, 1.528]}
# Adopted refit from graded outcomes (sim_cal.py, stored in props_settings,
# loaded by core.learn()). Empty = shipped CAL above, unchanged.
CAL_OVERRIDE = {}
lgt = lambda p: math.log(p / (1 - p))
sgm = lambda x: 1 / (1 + math.exp(-x))


def calibrate(p_over, k):
    """Logit calibration with alt-tail taper.

    The fitted slopes (<1) are for ordinary lines. In deep tails they create
    an artificial floor/ceiling (raw 0.5% -> ~5%), so beyond |logit| for
    95%/5% the slope tapers back toward 1 and deep alts approach 0/1.
    """
    c = CAL_OVERRIDE.get(k) or CAL.get(k) or [0, 0.6, 0.6]
    p = min(0.9995, max(0.0005, float(p_over)))
    x = lgt(p)
    slope = c[1] if x >= 0 else c[2]
    tail_start = lgt(0.95)
    ax = abs(x)
    if ax <= tail_start:
        z = c[0] + slope * x
    else:
        # Continue from the calibrated value at 95%/5% with slope -> 1.
        z0 = c[0] + slope * (tail_start if x >= 0 else -tail_start)
        excess = ax - tail_start
        eff_slope = slope + (1.0 - slope) * min(1.0, excess / 2.0)
        z = z0 + (1 if x >= 0 else -1) * eff_slope * excess
    return min(0.999, max(0.001, sgm(z)))


def sharp_at(arr, point, fair_over, line, k):
    """Books' chance of going over Underdog's line when the books hang a different number: move the books'
    chance by however much the (calibrated) sim's chance changes between the two lines, in log-odds."""
    if abs(point - line) < 0.01:
        return fair_over
    c = lambda x: min(0.995, max(0.005, calibrate(over_prob(arr, x), k)))
    f = min(0.995, max(0.005, fair_over))
    return min(0.99, max(0.01, sgm(lgt(f) + lgt(c(line)) - lgt(c(point)))))


def market(bk, kz):
    """Market view at Underdog's line: sportsbooks (no-vig, weighted by how many books) and Kalshi."""
    s = w = 0.0
    if bk:
        wt = 1 if bk.get("oneSided") else min(3, 1 + 0.5 * (bk.get("n") or 1))
        s += wt * bk["p"]; w += wt
    if kz:
        s += kz["p"]; w += 1
    return s / w if w else None


def call(p_over, ud, m_over, cfg):
    """The call for one line: side, chance, the bar it has to clear, and a tier."""
    side = "higher" if p_over >= 0.5 else "lower"
    p = p_over if side == "higher" else 1 - p_over
    mult = ud["hi"] if side == "higher" else ud["lo"]
    need = None if mult is None else min(0.9, max(0.5, cfg["need"] / (mult if mult > 0 else 1)))
    hl = cfg["hl"] + (0.04 if cfg.get("solo") is None else cfg["solo"]) if m_over is None else cfg["hl"]
    bar = None if need is None else max(hl, need + 0.02)
    pick = bar is not None and p >= bar
    k, tier = None, "Lean" if pick else "Pass"
    if m_over is not None:
        k = m_over if side == "higher" else 1 - m_over
        if pick:
            tier = "Strong" if k >= 0.5 else "Check news" if k < 0.42 else "Lean"
    return {"side": side, "p": p, "need": need, "bar": bar, "mult": mult, "pick": pick, "k": k, "tier": tier,
            "margin": -1 if need is None else p - need}


def hit_vec(arr, line, side):
    a = np.asarray(arr)
    v = np.where((a > line) == (side == "higher"), 1, 0).astype(np.int8)
    v[a == line] = -1
    return v


def corr(a, b):
    if a is None or b is None or len(a) != len(b):
        return None
    ok = (a >= 0) & (b >= 0)
    n = int(ok.sum())
    if n < 100:
        return None
    x, y = a[ok].astype(float), b[ok].astype(float)
    va, vb = x.var(), y.var()
    return float(((x * y).mean() - x.mean() * y.mean()) / math.sqrt(va * vb)) if va > 0 and vb > 0 else None


def entry_ev(ps, pays):
    """Expected return per $1 on a Flex entry, picks treated as independent."""
    dist = [1.0]
    for p in ps:
        nd = [0.0] * (len(dist) + 1)
        for i, q in enumerate(dist):
            nd[i + 1] += q * p
            nd[i] += q * (1 - p)
        dist = nd
    n = len(ps)
    ev = sum((m or 0) * dist[n - miss] for miss, m in enumerate(pays) if n - miss >= 0)
    return {"ev": ev, "all": dist[n]}


def arr_for(st, k):
    """Per-run array for a stat key (sums the arrays for combos)."""
    if "+" not in k:
        return st.get(k)
    parts = [st.get(x) for x in k.split("+")]
    if any(a is None for a in parts):
        return None
    out = np.zeros(len(parts[0]))
    for a in parts:
        out = out + a
    return out
