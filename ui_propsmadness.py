"""PropsMadness-style research UI for Better Bets AI.

Presentation only: matchup grades, hit-rate charts, board filters, and
bet-tracker math. The 100k simulator and the gates stay in their own
modules. Kalshi's taker fee is read from pricing.kalshi_fee so the
explore pill and the Price vs sim card use the same fee the check uses.

Game logs on a row are either `pm_games` (oldest first, one dict per
game) or the board's `recent_games` pairs. Grades read opponent defense
rank, recent hit rate, home/away and rest splits, and the model/sim edge
already stored on the row.
"""

import copy
import hashlib
import html
import random
import re
from datetime import datetime, timedelta, timezone

from signals import effective_verdict
from ui_board import book_name


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n != n or abs(n) == float("inf"):
        return None
    return n


def _int(value):
    n = _num(value)
    if n is None:
        return None
    return int(round(n))


# Letter grades, best first. Cuts are the minimum 0-100 score for that grade.
GRADES = (
    ("A+", 90), ("A", 84), ("A-", 76),
    ("B+", 70), ("B", 64), ("B-", 58),
    ("C+", 52), ("C", 46), ("C-", 40),
    ("D+", 34), ("D", 28), ("F", 0),
)
GRADE_RANK = {name: i for i, (name, _) in enumerate(GRADES)}
WINDOWS = ("L5", "L10", "L15", "L30", "Season", "H2H", "2-Yr")
BOARD_WINDOWS = ("L5", "L10", "L15", "L30", "Season", "H2H")
LEAGUES = ("All", "NBA", "NHL", "NFL", "MLB")
ODDS_CHIPS = ("Any", "Favored", "Near even", "Plus money")
GRADE_FILTERS = ("Any", "A+", "A or better", "B or better", "C or better")
SORTS = ("Hit rate", "Hit rate vs price", "BetScore", "Matchup grade", "Sim edge", "Best EV", "Line")
VENUES = ("All", "Home", "Away")
RESTS = ("All", "0D", "1D", "2D", "3D+")
# One-tap Explore chips. Keys are filter_board flags; labels are the chips.
QUICK_FILTERS = (
    ("five_gate", "5-Gate plays"),
    ("confirmed", "Confirmed goalies / lineups"),
    ("kalshi_ev", "+EV Kalshi"),
    ("positive_ev", "Positive EV"),
    ("discrepancy", "Discrepancies / +EV"),
)
_FIVE_GATES = ("Lineup", "Price", "Matchup", "Situation", "Risk")


def grade_name(score):
    s = _num(score)
    if s is None:
        return "F"
    for name, cut in GRADES:
        if s >= cut:
            return name
    return "F"


def grade_class(name):
    letter = (name or "F")[:1]
    return {"A": "ga", "B": "gb", "C": "gc", "D": "gd"}.get(letter, "gf")


def implied_prob(price):
    """American odds -> no-vig-not-removed implied probability, 0-1."""
    p = _num(price)
    if p is None or abs(p) < 100:
        return None
    if p < 0:
        return -p / (-p + 100.0)
    return 100.0 / (p + 100.0)


def decimal_odds(price):
    p = _num(price)
    if p is None or abs(p) < 100:
        return None
    if p < 0:
        return 1.0 + 100.0 / -p
    return 1.0 + p / 100.0


def fmt_odds(price):
    p = _num(price)
    if p is None:
        return ""
    n = int(round(p))
    if abs(n) < 100:
        return ""
    return f"+{n}" if n > 0 else str(n)


def fmt_line(value):
    n = _num(value)
    if n is None:
        return ""
    text = f"{n:.1f}" if abs(n - round(n)) > 0.05 else f"{n:.0f}"
    return text


def odds_bucket(price):
    p = _num(price)
    if p is None or abs(p) < 100:
        return None
    if p <= -130:
        return "Favored"
    if p > 0:
        return "Plus money"
    return "Near even"


def row_id(row):
    row = row if isinstance(row, dict) else {}
    parts = []
    for key in ("sport", "event_id", "selection", "market", "side", "point"):
        parts.append("" if row.get(key) is None else str(row.get(key)))
    return "|".join(parts)


def find_row(rows, rid):
    for row in rows or []:
        if isinstance(row, dict) and row_id(row) == rid:
            return row
    return None


def games_of(row):
    """Oldest-first game dicts: opp, value, home, rest, date, h2h, mate_off, season."""
    row = row if isinstance(row, dict) else {}
    raw = row.get("pm_games")
    out = []
    if isinstance(raw, list):
        for g in raw:
            if not isinstance(g, dict):
                continue
            val = _num(g.get("value"))
            if val is None:
                continue
            rest = _num(g.get("rest"))
            season = _int(g.get("season"))
            out.append({
                "opp": str(g.get("opp") or ""),
                "value": val,
                "home": g.get("home") if isinstance(g.get("home"), bool) else None,
                "rest": None if rest is None else int(rest),
                "date": str(g.get("date") or ""),
                "h2h": bool(g.get("h2h")),
                "mate_off": bool(g.get("mate_off")),
                "mate": str(g.get("mate") or row.get("teammate") or ""),
                "season": season,
                "id": str(g.get("id") or ""),
                "minutes": _num(g.get("minutes")),
                "mates": dict(g.get("mates") or {}) if isinstance(g.get("mates"), dict) else {},
            })
        if out:
            return out
    series = []
    recent = row.get("recent_games")
    if isinstance(recent, list):
        for item in recent:
            if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], list):
                series = item[1]
                break
    for item in reversed(series):
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            val = _num(item[1])
            if val is None:
                continue
            out.append({
                "opp": str(item[0] or ""),
                "value": val,
                "home": None,
                "rest": None,
                "date": "",
                "h2h": False,
                "mate_off": False,
                "mate": "",
                "season": None,
                "id": "",
                "minutes": None,
                "mates": {},
            })
    return out


def _side_over(side):
    return str(side or "Over") not in ("Under", "No", "Lower")


def same_line(a, b):
    """True when two prop lines are the same posted number."""
    na, nb = _num(a), _num(b)
    if na is None or nb is None:
        return False
    return abs(na - nb) < 1e-9


def as_percent(prob):
    """Sim and model chances are already 0-100. 0.5 is half a percent, not 50."""
    return _num(prob)


def result_mark(value, line, side):
    """'hit', 'miss', or 'push'. A tie is a push and stays out of the hit rate."""
    val, ln = _num(value), _num(line)
    if val is None or ln is None:
        return None
    if val == ln:
        return "push"
    if _side_over(side):
        return "hit" if val > ln else "miss"
    return "hit" if val < ln else "miss"


def is_hit(value, line, side):
    return result_mark(value, line, side) == "hit"


def filter_games(games, window="L10", venue="All", h2h=False, rest="All",
                 mate="All", opp="", season_year=None):
    """Apply research splits, then the window, keeping chronological order."""
    xs = list(games or [])
    opp = (opp or "").upper()
    if window == "Season":
        years = [g.get("season") for g in xs if g.get("season")]
        if years:
            year = season_year or max(years)
            xs = [g for g in xs if g.get("season") in (None, year)]
    # Window first (the recent games), then the stackable splits, so
    # Home + L10 is the home games inside the last 10, not the last 10 homes.
    cap = {"L5": 5, "L10": 10, "L15": 15, "L30": 30}.get(window)
    if cap:
        xs = xs[-cap:]
    if h2h or window == "H2H":
        xs = [g for g in xs if g.get("h2h") or (opp and str(g.get("opp") or "").upper() == opp)]
    if venue == "Home":
        xs = [g for g in xs if g.get("home") is True]
    elif venue == "Away":
        xs = [g for g in xs if g.get("home") is False]
    if rest == "0D":
        xs = [g for g in xs if g.get("rest") == 0]
    elif rest == "1D":
        xs = [g for g in xs if g.get("rest") == 1]
    elif rest == "2D":
        xs = [g for g in xs if g.get("rest") == 2]
    elif rest == "3D+":
        xs = [g for g in xs if isinstance(g.get("rest"), int) and g["rest"] >= 3]
    if mate == "Off":
        xs = [g for g in xs if g.get("mate_off")]
    elif mate == "On":
        xs = [g for g in xs if g.get("mate") and not g.get("mate_off")]
    return xs


def hit_summary(games, line, side):
    """Hit rate with pushes removed from the denominator, matching core.rate."""
    vals = [g["value"] for g in games if _num(g.get("value")) is not None]
    if not vals or _num(line) is None:
        return {"hits": 0, "n": 0, "rate": None, "avg": None, "marks": [], "pushes": 0}
    marks = [result_mark(v, line, side) for v in vals]
    hits = sum(1 for m in marks if m == "hit")
    pushes = sum(1 for m in marks if m == "push")
    graded = sum(1 for m in marks if m in ("hit", "miss"))
    return {
        "hits": hits,
        "n": graded,
        "rate": (hits / graded) if graded else None,
        "avg": sum(vals) / len(vals),
        "marks": marks,
        "pushes": pushes,
    }


def _form_rate(row, key):
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    raw = form.get(key)
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        rate, hits, n = _num(raw[0]), _num(raw[1]), _num(raw[2])
        if rate is not None and n:
            return rate, int(hits or 0), int(n)
    return None


def _form_window(window):
    return {"Season": "season", "H2H": "h2h"}.get(window)


def board_hit(row, window, line=None, use_form=True):
    """Hit rate for the board window.

    Saved boards keep only the last 10 games on the row. Season and
    head-to-head totals live in form, and those are the numbers to show
    at the posted line. An adjusted line cannot use that summary.
    """
    row = row if isinstance(row, dict) else {}
    posted = row.get("_posted_point", row.get("point"))
    line = posted if line is None else line
    form_key = _form_window(window)
    if use_form and form_key and same_line(line, posted):
        parsed = _form_rate(row, form_key)
        if parsed:
            rate, hits, n = parsed
            return {"hits": hits, "n": n, "rate": rate, "avg": None, "marks": [], "pushes": 0,
                    "source": "form"}
    games = games_of(row)
    if games and _num(line) is not None:
        opp = _opp_abbr(row)
        picked = filter_games(games, window=window, opp=opp)
        return hit_summary(picked, line, row.get("side"))
    key = {"L5": "l5", "L10": "l10", "Season": "season", "H2H": "h2h"}.get(window, "l10")
    parsed = _form_rate(row, key)
    if parsed:
        rate, hits, n = parsed
        return {"hits": hits, "n": n, "rate": rate, "avg": None, "marks": [], "pushes": 0,
                "source": "form"}
    rate = _num(row.get("recent_rate"))
    n = _int(row.get("recent_n"))
    if window == "L10" and rate is not None and n:
        return {"hits": int(round(rate * n)), "n": n, "rate": rate, "avg": None, "marks": [],
                "pushes": 0}
    return {"hits": 0, "n": 0, "rate": None, "avg": None, "marks": [], "pushes": 0}


def window_summary(row, games, line, window, side, splits=False):
    """Research headline. Full season / H2H summaries win at the posted line
    when no extra split is stacked on top of them."""
    if not splits:
        saved = board_hit(row, window, line=line)
        if saved.get("source") == "form":
            return saved
    return hit_summary(games, line, side)


def _opp_abbr(row):
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    opp = form.get("opp") or row.get("opp") or ""
    if opp:
        return str(opp)
    game = str(row.get("game") or "")
    team = str(row.get("abbr") or row.get("team") or "")
    if " @ " in game:
        away, home = [p.strip() for p in game.split(" @ ", 1)]
        if team and team == home:
            return away
        if team and team == away:
            return home
    return ""


def _defense_score(row):
    """0-100. Rank 1 is the toughest defense (harder on an Over)."""
    rank = _num(row.get("_def_rank"))
    of = _num(row.get("_def_rank_of")) or 30
    if rank is None or of <= 1:
        return None, None
    soft = (rank - 1) / (of - 1)
    if not _side_over(row.get("side")):
        soft = 1 - soft
    return max(0.0, min(100.0, soft * 100.0)), int(rank)


def _edge_score(row):
    """0-100 from sim or model chance minus the price's implied chance."""
    sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
    model = row.get("model") if isinstance(row.get("model"), dict) else {}
    prob = as_percent(sim.get("prob"))
    if prob is None:
        prob = as_percent(model.get("prob"))
    if prob is None:
        prob = as_percent(row.get("prob"))
    if prob is None:
        return None, None
    implied = implied_prob(row.get("price"))
    if implied is None:
        edge = _num(row.get("edge_pp"))
        if edge is None:
            return None, None
    else:
        edge = prob - implied * 100.0
    # 0 points of edge sits at 50. ±15 points spans the scale.
    score = max(0.0, min(100.0, 50.0 + edge * (50.0 / 15.0)))
    return score, edge


def _split_score(row, games):
    """Home/away hit rate when we know which games were home."""
    venue = None
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    label = form.get("venue_lbl")
    if label in ("Home", "Away"):
        venue = label
    elif isinstance(row.get("home"), bool):
        venue = "Home" if row.get("home") else "Away"
    if venue:
        picked = [g for g in games if g.get("home") is (venue == "Home")]
        summary = hit_summary(picked, row.get("point"), row.get("side"))
        if summary["n"] >= 3 and summary["rate"] is not None:
            return summary["rate"] * 100.0, f"{venue} {summary['hits']}/{summary['n']}"
    parsed = _form_rate(row, "venue")
    if parsed and parsed[2] >= 3:
        return parsed[0] * 100.0, f"{label or 'Split'} {parsed[1]}/{parsed[2]}"
    return None, None


def _rest_score(row, games):
    rest = _int(row.get("rest_days"))
    if rest is None and isinstance(row.get("rest"), int):
        rest = row.get("rest")
    if rest is None:
        alerts = str(row.get("alerts") or "").lower()
        if "back-to-back" in alerts or "b2b" in alerts:
            rest = 0
    if rest is None:
        return None, None
    if rest <= 0:
        score, label = 32.0, "0 days (back-to-back)"
    elif rest == 1:
        score, label = 58.0, "1 day rest"
    elif rest == 2:
        score, label = 78.0, "2 days rest"
    else:
        score, label = 88.0, f"{rest} days rest"
    # A back-to-back that still hits softens the penalty; a rested slump does not get a free pass.
    same = [g for g in games if g.get("rest") is not None and (
        (rest <= 0 and g["rest"] == 0) or (rest >= 3 and g["rest"] >= 3) or g["rest"] == rest)]
    summary = hit_summary(same, row.get("point"), row.get("side"))
    if summary["n"] >= 3 and summary["rate"] is not None:
        score = 0.55 * score + 0.45 * summary["rate"] * 100.0
        label = f"{label} · {summary['hits']}/{summary['n']}"
    return max(0.0, min(100.0, score)), label


def matchup_grade(row, window="L10", line=None, use_form=True):
    """A+ to F from defense, hit rate, splits, rest, and model/sim edge.

    Returns score (0-100), letter, and the pieces that built it. Missing
    pieces are left out of the average instead of being treated as zero.
    """
    row = row if isinstance(row, dict) else {}
    row = dict(row)
    if "_posted_point" not in row:
        row["_posted_point"] = row.get("point")
    if line is not None:
        row["point"] = line
    games = games_of(row)
    summary = board_hit(row, window, line=row.get("point"), use_form=use_form)
    parts = []
    if summary["rate"] is not None and summary["n"]:
        parts.append(("Hit rate", summary["rate"] * 100.0, 0.34,
                      f"{summary['hits']}/{summary['n']} {window}"))
    dscore, drank = _defense_score(row)
    if dscore is not None:
        of = _int(row.get("_def_rank_of")) or 30
        tough = "softer" if (_side_over(row.get("side")) and drank >= of / 2) or (
            not _side_over(row.get("side")) and drank < of / 2) else "tougher"
        parts.append(("Defense", dscore, 0.22, f"Rank {drank} of {of} · {tough}"))
    sscore, slabel = _split_score(row, games)
    if sscore is not None:
        parts.append(("Home/away", sscore, 0.14, slabel))
    rscore, rlabel = _rest_score(row, games)
    if rscore is not None:
        parts.append(("Rest", rscore, 0.10, rlabel))
    escore, edge = _edge_score(row)
    if escore is not None:
        parts.append(("Sim edge", escore, 0.20,
                      "No price to compare" if edge is None else f"{edge:+.1f} pts vs price"))
    if not parts:
        score = 50.0
    else:
        weight = sum(w for _, _, w, _ in parts)
        score = sum(val * w for _, val, w, _ in parts) / weight
    # A hot recent run against a soft defense, with the sim still ahead of
    # the price, is the spot the board should mark as an A.
    rate = summary["rate"]
    edge = _edge_score(row)[1]
    if rate is not None and rate >= 0.8 and dscore is not None and dscore >= 60 and edge is not None and edge > 0:
        score += 6
    score = max(0.0, min(100.0, score))
    return {
        "score": round(score, 1),
        "grade": grade_name(score),
        "parts": [{"label": lab, "score": round(val, 1), "detail": detail}
                  for lab, val, _, detail in parts],
        "hit": summary,
        "edge": None if escore is None else round(_edge_score(row)[1] or 0, 1),
    }


def _passes_grade(grade, filt):
    if filt in (None, "", "Any"):
        return True
    rank = GRADE_RANK.get(grade, len(GRADES))
    if filt == "A+":
        return grade == "A+"
    floors = {"A or better": "A-", "B or better": "B-", "C or better": "C-"}
    floor = floors.get(filt)
    if floor is None:
        return True
    return rank <= GRADE_RANK[floor]


def prepare(row, window="L10"):
    """Grade plus the fields the card and the filters share."""
    row = row if isinstance(row, dict) else {}
    graded = matchup_grade(row, window=window)
    hit = graded["hit"]
    sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
    sim_p = as_percent(sim.get("prob"))
    price = _num(row.get("price"))
    if price is None or abs(price) < 100:
        raw = str(row.get("best odds") or "").replace("+", "").strip()
        alt = _num(raw)
        if alt is not None and abs(alt) >= 100:
            price = alt
    return {
        "row": row,
        "id": row_id(row),
        "grade": graded["grade"],
        "score": graded["score"],
        "parts": graded["parts"],
        "hit": hit,
        "edge": graded["edge"],
        "sim": sim_p,
        "price": price,
        "bucket": odds_bucket(price),
        "ev": _num(row.get("ev")),
        "line": _num(row.get("point")),
        "window": window,
        "bet_score": _bet_score_of(row, hit, graded["score"], window),
    }


def _bet_score_of(row, hit, matchup_score, window):
    import prop_lab
    games = games_of(row)
    l5 = board_hit(row, "L5", line=row.get("point"))
    l10 = hit if window == "L10" else board_hit(row, "L10", line=row.get("point"))
    got = prop_lab.bet_score(row, hit_l5=l5, hit_l10=l10, matchup_score=matchup_score,
                             games=games, line=row.get("point"))
    return got.get("score")


def passes_five_gates(row):
    """True when Lineup, Price, Matchup, Situation, and Risk all pass."""
    row = row if isinstance(row, dict) else {}
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else None
    if not gates:
        return False
    for name in _FIVE_GATES:
        raw = gates.get(name)
        if isinstance(raw, (list, tuple)):
            state = raw[0] if raw else ""
        else:
            state = raw
        if str(state or "") != "pass":
            return False
    return True


def confirmed_listing(row):
    """Confirmed NHL goalie, or an NBA starter lift / posted lineup.

    Probable goalies, IR / Out goalies, and late scratches stay off.
    """
    row = row if isinstance(row, dict) else {}
    goalie = goalie_badge(row)
    if goalie and goalie.get("tone") == "go":
        return True
    lineup = lineup_badge(row)
    return bool(lineup and lineup.get("label") in ("Starter lift", "Lineup confirmed"))


def kalshi_plus(row, sim_prob=None):
    """True when the Kalshi net edge (sim minus ask minus taker fee) is positive."""
    row = row if isinstance(row, dict) else {}
    if sim_prob is None:
        sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
        sim_prob = as_percent(sim.get("prob"))
    view = kalshi_view(row, sim_prob)
    net = None if not view else view.get("net")
    return net is not None and net > 0


def active_filter_count(league="All", window="L10", min_hit=0, grade="Any",
                        odds="Any", sort="Hit rate", favorites_only=False,
                        venue="All", rest="All", query=""):
    """How many Explore filters differ from the defaults.

    The search box sits outside the Filters popover, so `query` is ignored.
    """
    n = 0
    if str(league or "All") not in ("All", ""):
        n += 1
    if str(window or "L10") not in ("L10", ""):
        n += 1
    hit = _num(min_hit)
    if hit not in (None, 0):
        n += 1
    if str(grade or "Any") not in ("Any", ""):
        n += 1
    if str(odds or "Any") not in ("Any", ""):
        n += 1
    if str(sort or "Hit rate") not in ("Hit rate", ""):
        n += 1
    if favorites_only:
        n += 1
    if str(venue or "All") not in ("All", ""):
        n += 1
    if str(rest or "All") not in ("All", ""):
        n += 1
    return n


def research_bar_title(row, line=None):
    """Slim Player Research title: player, side, line, and market."""
    row = row if isinstance(row, dict) else {}
    shown = row.get("point") if line is None else line
    return (f"{_player(row)} · {row.get('side') or 'Over'} "
            f"{fmt_line(shown)} {row.get('market') or 'Prop'}").strip()


def same_game_peers(rows, row, window="L10", limit=4):
    """Comparable players in the same game, market, and side.

    Each player keeps their own posted line; this is a context comparison,
    not a shared-line projection. Missing game-log samples are not ranked.
    """
    row = row if isinstance(row, dict) else {}
    event_id = row.get("event_id")
    market = row.get("market")
    sport = row.get("sport")
    side = row.get("side")
    current = str(row.get("selection") or row.get("player/team") or "").strip().lower()
    if not event_id or not market or not current:
        return []
    peers, seen = [], set()
    for candidate in rows or []:
        if not isinstance(candidate, dict):
            continue
        who = str(candidate.get("selection") or candidate.get("player/team") or "").strip()
        key = who.lower()
        if (not who or key == current or key in seen
                or candidate.get("event_id") != event_id
                or candidate.get("sport") != sport
                or candidate.get("market") != market
                or candidate.get("side") != side):
            continue
        prepared = prepare(candidate, window=window)
        hit = prepared.get("hit") or {}
        if not hit.get("n") or hit.get("rate") is None:
            continue
        seen.add(key)
        peers.append({"name": who, "prepared": prepared})
    peers.sort(key=lambda item: (
        item["prepared"]["hit"].get("rate") if item["prepared"]["hit"].get("rate") is not None else -1,
        item["prepared"].get("score") or 0), reverse=True)
    try:
        limit = max(0, min(int(limit), 8))
    except (TypeError, ValueError):
        limit = 4
    return peers[:limit]


def peer_compare_html(peers):
    """Compact, escaped same-game comparison cards for mobile research."""
    cards = []
    for item in peers or []:
        if not isinstance(item, dict):
            continue
        p = item.get("prepared") if isinstance(item.get("prepared"), dict) else {}
        hit = p.get("hit") if isinstance(p.get("hit"), dict) else {}
        rate, n = _num(hit.get("rate")), _int(hit.get("n"))
        hit_text = f"{rate:.0%} · {n} games" if rate is not None and n else "No sample"
        sim = p.get("sim")
        sim_text = f"{sim:.0f}%" if _num(sim) is not None else "—"
        line = p.get("line")
        line_text = fmt_line(line) if line is not None else "—"
        grade = esc(p.get("grade") or "—")
        name = esc(item.get("name") or "Player")
        cards.append(
            '<div class="pm-peer-row" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:10px 0;border-bottom:1px solid rgba(128,128,128,.22);font-size:13px">'
            f'<b style="flex:1 1 100%">{name}</b><span>{esc(line_text)} line</span>'
            f'<span>{esc(hit_text)}</span><span>{grade} grade</span>'
            f'<span>{esc(sim_text)} sim</span></div>')
    if not cards:
        return ""
    return ('<div class="pm-peer-list" style="margin:8px 0">'
            '<div class="pm-peer-head" style="font-weight:650;padding-bottom:6px">Other players · same game and market</div>'
            + "".join(cards) + '</div>')


def filter_board(rows, league="All", window="L10", min_hit=0, grade="Any",
                 odds="Any", query="", favorites_only=False, names=None, sort="Hit rate",
                 venue="All", rest="All", five_gate=False, confirmed=False,
                 kalshi_ev=False, positive_ev=False, discrepancy=False):
    """Return prepared cards that pass the board filters, best match first.

    five_gate, confirmed, and kalshi_ev are the one-tap chips: all five gates
    passing, a confirmed goalie or NBA lineup/lift, and a positive Kalshi net.
    """
    names = {str(n).strip().lower() for n in (names or []) if str(n).strip()}
    q = (query or "").strip().lower()
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if league not in ("All", "", None) and str(row.get("sport") or "") != league:
            continue
        who = str(row.get("selection") or row.get("player/team") or "")
        blob = " ".join(str(row.get(k) or "") for k in (
            "selection", "player/team", "team", "game", "market", "sport")).lower()
        if q and q not in blob:
            continue
        if favorites_only and who.strip().lower() not in names:
            continue
        if venue != "All":
            home = row.get("home") if isinstance(row.get("home"), bool) else row.get("is_home")
            raw_venue = str(row.get("venue") or "").strip().lower()
            is_home = home if isinstance(home, bool) else (raw_venue == "home" if raw_venue in ("home", "away") else None)
            if is_home is None:
                # Live board rows carry neither: `home` is the home team's name.
                # Players: the form's venue label; team bets: the side's team.
                form = row.get("form") if isinstance(row.get("form"), dict) else {}
                lbl = str(form.get("venue_lbl") or "").strip().lower()
                if lbl in ("home", "away"):
                    is_home = lbl == "home"
                elif isinstance(row.get("home"), str) and row.get("home"):
                    import core as _core
                    mk = str(row.get("market") or "")
                    if mk in _core.TEAM_MARKETS and not mk.endswith("Game Total"):
                        team = row.get("selection") if mk.endswith("Team Total") else row.get("side")
                        is_home = _core.is_home_side(team, row.get("home"), row.get("away"))
            if is_home is None or (venue == "Home") != is_home:
                continue
        if rest != "All":
            rest_days = _int(row.get("rest_days"))
            if rest_days is None:
                raw_rest = row.get("rest")
                rest_days = _int(raw_rest)
            if rest_days is None and ("back-to-back" in str(row.get("alerts") or "").lower()
                                      or "b2b" in str(row.get("alerts") or "").lower()):
                rest_days = 0
            if rest_days is None or rest_days < 0:
                continue
            if rest == "0D" and rest_days > 0:
                continue
            if rest == "1D" and rest_days != 1:
                continue
            if rest == "2D" and rest_days != 2:
                continue
            if rest == "3D+" and rest_days < 3:
                continue
        card = prepare(row, window=window if window in BOARD_WINDOWS else "L10")
        rate = card["hit"]["rate"]
        if min_hit and (rate is None or rate * 100.0 < float(min_hit)):
            continue
        if not _passes_grade(card["grade"], grade):
            continue
        if odds not in ("Any", "", None) and card["bucket"] != odds:
            continue
        if five_gate and not passes_five_gates(row):
            continue
        if confirmed and not confirmed_listing(row):
            continue
        if kalshi_ev and not kalshi_plus(row, card.get("sim")):
            continue
        # Generic sportsbook EV is expressed in percentage points by core.
        # This filter is a price screen, not a replacement for the 5 gates.
        if positive_ev and (_num(row.get("ev")) is None or _num(row.get("ev")) <= 0):
            continue
        if discrepancy:
            import prop_lab
            if not prop_lab.has_discrepancy_or_ev(row):
                continue
        card["starred"] = who.strip().lower() in names
        out.append(card)
    def key(card):
        if sort == "Hit rate vs price":
            gap = hit_gap(card)
            return (gap if gap is not None else -999, card["score"])
        if sort == "BetScore":
            return (card.get("bet_score") if card.get("bet_score") is not None else -1, card["score"])
        if sort == "Matchup grade":
            return (card["score"], card["hit"]["rate"] or -1)
        if sort == "Sim edge":
            return (card["edge"] if card["edge"] is not None else -999, card["score"])
        if sort == "Best EV":
            ev = _num(card["row"].get("ev"))
            return (ev if ev is not None else -999, card["score"])
        if sort == "Line":
            return (card["line"] if card["line"] is not None else -1, card["score"])
        return (card["hit"]["rate"] if card["hit"]["rate"] is not None else -1, card["score"])
    out.sort(key=key, reverse=True)
    return out


LEAGUE_CAP = 80


def cap_by_league(rows, cap=LEAGUE_CAP, leagues=("NBA", "NHL", "NFL", "MLB")):
    """Keep up to `cap` props from each league. One league cannot fill the slate."""
    buckets = {lg: [] for lg in leagues}
    other = []
    cap = max(int(cap or 0), 0)
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sport = row.get("sport")
        if sport in buckets:
            if len(buckets[sport]) < cap:
                buckets[sport].append(row)
        elif len(other) < cap:
            other.append(row)
    out = []
    for lg in leagues:
        out.extend(buckets[lg])
    out.extend(other)
    return out


def siblings(rows, row):
    """Other markets for this player in this game. A doubleheader stays separate."""
    row = row if isinstance(row, dict) else {}
    out = []
    seen = set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        if r.get("selection") != row.get("selection") or r.get("sport") != row.get("sport"):
            continue
        if r.get("event_id") != row.get("event_id"):
            continue
        rid = row_id(r)
        if rid in seen:
            continue
        seen.add(rid)
        out.append(r)
    return out


def sim_cache_key(row_id, line):
    """Cache a sim run for this prop at this adjusted line, not the posted one."""
    n = _num(line)
    return f"{row_id}@{'' if n is None else f'{n:.2f}'}"


def dedupe_rows(rows):
    """One card per game, player, market, and side. Keeps the higher EV.

    event_id stays in the key so a doubleheader does not collapse into one game.
    """
    best = {}
    order = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key = (row.get("sport"), row.get("event_id"), row.get("selection"),
               row.get("market"), row.get("side"))
        prev = best.get(key)
        ev = _num(row.get("ev")) or -999
        if prev is None:
            best[key] = row
            order.append(key)
        elif ev > (_num(prev.get("ev")) or -999):
            best[key] = row
    return [best[k] for k in order]


def ten_marks(row, line=None):
    """Last 10 games vs the line, oldest first. Each mark is hit, miss, or push."""
    line = row.get("point") if line is None else line
    games = games_of(row)
    if games and _num(line) is not None:
        last = games[-10:]
        return [result_mark(g["value"], line, row.get("side")) or "miss" for g in last]
    marks = row.get("l10_marks")
    if isinstance(marks, list) and marks:
        out = []
        for m in marks[-10:]:
            if m == "push":
                out.append("push")
            elif m in ("hit", True, 1):
                out.append("hit")
            else:
                out.append("miss")
        return out
    return []


def _mark_class(mark):
    if mark in ("hit", True, 1):
        return "hit"
    if mark == "push":
        return "push"
    return "miss"


def dots_html(marks):
    if not marks:
        return ""
    cells = [f'<i class="{_mark_class(m)}"></i>' for m in marks[-10:]]
    return f'<span class="pm-dots">{"".join(cells)}</span>'


def _player(row):
    return str(row.get("selection") or row.get("player/team") or "Player")


def _matchup(row):
    game = str(row.get("game") or "").strip()
    team = str(row.get("team") or "").strip()
    sport = str(row.get("sport") or "").strip()
    bits = [b for b in (team, game, sport) if b]
    # Drop a repeated team name when the game string already contains it.
    if team and game and team in game:
        bits = [b for b in (game, sport) if b]
    return " · ".join(bits)


def status_badge(row):
    alerts = str(row.get("alerts") or "")
    low = alerts.lower()
    if "out" in low and "without" not in low:
        return "Out", "bad"
    if "question" in low:
        return "Questionable", "warn"
    mins = _num(row.get("exp_min"))
    if mins:
        return f"Exp {mins:g} min", "ok"
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    lineup = gates.get("Lineup")
    if isinstance(lineup, (list, tuple)) and lineup:
        state = str(lineup[0])
        if state == "fail":
            return "Lineup flag", "bad"
        if state == "pending":
            return "Unconfirmed", "warn"
        if state == "pass":
            return "Active", "ok"
    return "Active", "ok"


def kalshi_of(row):
    k = row.get("kalshi")
    if isinstance(k, dict) and _num(k.get("ask_cents")) is not None:
        return k
    return None


def _team_key(name):
    """Nickname key, same last-word rule the board uses for team joins."""
    words = str(name or "").lower().replace(".", "").split()
    if not words:
        return ""
    return " ".join(words[-2:]) if words[-1] == "sox" else words[-1]


def _pkey(name):
    try:
        from names import player_key
        return player_key(name)
    except Exception:
        return " ".join(str(name or "").lower().split())


def _same_player(a, b):
    ka, kb = _pkey(a), _pkey(b)
    return bool(ka) and ka == kb


def _same_team(a, b):
    aa = " ".join(str(a or "").strip().lower().replace(".", "").split())
    bb = " ".join(str(b or "").strip().lower().replace(".", "").split())
    if not aa or not bb:
        return False
    if aa == bb:
        return True
    ka, kb = _team_key(aa), _team_key(bb)
    if ka and ka == kb:
        return True
    try:
        from names import team_match_keys
        return bool(set(team_match_keys(aa)) & set(team_match_keys(bb)))
    except Exception:
        return False


def _last_name(name):
    parts = str(name or "").replace(".", " ").split()
    while parts and parts[-1].lower().rstrip(".") in {"jr", "sr", "ii", "iii", "iv"}:
        parts.pop()
    return parts[-1] if parts else ""


def _out_kind(text):
    """IR, suspension, out-for-season, doubtful, or a plain Out. None otherwise."""
    low = " ".join(str(text or "").lower().replace("-", " ").replace("_", " ").split())
    if not low:
        return None
    if "injured reserve" in low:
        return "IR"
    if "out for season" in low or "out for the season" in low:
        return "Out"
    if "suspen" in low:
        return "Suspended"
    if "doubtful" in low:
        return "Doubtful"
    padded = f" {low} "
    if " ir " in padded:
        return "IR"
    if " out " in padded:
        return "Out"
    return None


_GAME_INFO_KEYS = ("probable_ids", "probable_status", "probables", "lineup", "goalies", "abbr")


def _is_game_info(ctx):
    return isinstance(ctx, dict) and any(k in ctx for k in _GAME_INFO_KEYS)


def board_game_context(ctx, row=None):
    """The one game's context dict.

    ``load_boards`` stores ``{event_id: info}``. A row that already carries
    the inner info dict (the sample slate) is returned as-is.
    """
    if not isinstance(ctx, dict) or not ctx:
        return None
    if _is_game_info(ctx):
        return ctx
    eid = ""
    if isinstance(row, dict):
        eid = str(row.get("event_id") or row.get("event") or "")
    if eid and isinstance(ctx.get(eid), dict):
        return ctx[eid]
    infos = [v for v in ctx.values() if _is_game_info(v)]
    if len(infos) == 1:
        return infos[0]
    return None


def attach_board_context(row, board_ctx):
    """Copy ``row`` with this board's game context on ``ctx``.

    Live rows do not carry ``ctx``; it sits beside them on the board. The
    cached row and the cached context are not mutated.
    """
    if not isinstance(row, dict):
        return row
    if isinstance(row.get("ctx"), dict) and row.get("ctx"):
        return row
    info = board_game_context(board_ctx, row)
    if not isinstance(info, dict) or not info:
        return row
    copied = dict(row)
    # Deep copy so a later read-modify of the row cannot write into the cached board.
    copied["ctx"] = copy.deepcopy(info)
    return copied


def _sources(row):
    """The row, then a nested game context when the board attached one.

    Also unwraps a ``{event_id: info}`` map, and reads goalie maps keyed by
    nickname (``core.tkey`` or ``maple leafs``) as well as the full name.
    """
    found = []
    if isinstance(row, dict):
        found.append(row)
        for key in ("ctx", "context"):
            nested = row.get(key)
            if not isinstance(nested, dict):
                continue
            found.append(nested)
            info = board_game_context(nested, row)
            if isinstance(info, dict) and all(info is not item for item in found):
                found.append(info)
    return found


def _lookup_team(mapping, team):
    """Value stored under this team, trying full name and nickname keys."""
    if not isinstance(mapping, dict) or not team:
        return None
    try:
        from names import team_match_keys
        forms = team_match_keys(team)
    except Exception:
        forms = []
    raw = str(team).strip()
    for key in (raw, raw.lower()):
        if key and key not in forms:
            forms.append(key)
    for key in forms:
        if key in mapping:
            return mapping[key]
    lowered = {}
    for key, val in mapping.items():
        lowered.setdefault(str(key).strip().lower(), val)
    for key in forms:
        hit = lowered.get(str(key).strip().lower())
        if hit is not None:
            return hit
    return None


def _is_goalie_market(row):
    market = str(row.get("market") or "").lower()
    pos = str(row.get("pos") or row.get("position") or "").lower()
    if "save" in market:
        return True
    return pos in ("g", "gk", "goalie")


def _side_name(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def _side_names(row):
    """Home and away display names. Live rows use ``home`` / ``away``; the sample uses ``home_team``."""
    home = _side_name(row.get("home_team")) or _side_name(row.get("home"))
    away = _side_name(row.get("away_team")) or _side_name(row.get("away"))
    game = str(row.get("game") or "")
    if " @ " in game:
        left, right = [part.strip() for part in game.split(" @ ", 1)]
        away = away or left
        home = home or right
    return home, away


def _abbr_nick(row):
    """``{ESPN ABBR: nickname}`` from the board context. Row ``team`` is that abbreviation."""
    out = {}
    for src in _sources(row):
        raw = src.get("abbr")
        if not isinstance(raw, dict):
            continue
        for nick, ab in raw.items():
            if nick and ab:
                out[str(ab).strip().upper()] = str(nick)
    return out


def _opp_team(row):
    home, away = _side_names(row)
    mine = str(row.get("team") or "").strip()
    if mine and home and _same_team(mine, home):
        return away
    if mine and away and _same_team(mine, away):
        return home
    if row.get("home") is True and away:
        return away
    if row.get("home") is False and home:
        return home
    nick = _abbr_nick(row).get(mine.upper())
    if nick:
        if home and _same_team(home, nick):
            return away
        if away and _same_team(away, nick):
            return home
    return str(row.get("opp") or row.get("opponent") or "")


def _goalie_records(row):
    """Named starters from probables / probable_status, plus any goalie list."""
    records = []
    for src in _sources(row):
        raw = src.get("goalies")
        if isinstance(raw, dict):
            items = []
            for team, val in raw.items():
                if isinstance(val, list):
                    items.extend({**g, "team": g.get("team") or team} for g in val if isinstance(g, dict))
                elif isinstance(val, dict):
                    items.append({**val, "team": val.get("team") or team})
                elif isinstance(val, str) and val:
                    items.append({"name": val, "team": team})
            raw = items
        if isinstance(raw, list):
            for goalie in raw:
                if isinstance(goalie, dict):
                    records.append({
                        "name": goalie.get("name") or goalie.get("n") or "",
                        "team": goalie.get("team") or "",
                        "status": goalie.get("status") or "",
                        "out": goalie.get("out"),
                        "inj": goalie.get("inj") or "",
                        "role": goalie.get("role") or "",
                    })
        probs = src.get("probables") if isinstance(src.get("probables"), dict) else {}
        status = src.get("probable_status") if isinstance(src.get("probable_status"), dict) else {}
        ids = src.get("probable_ids") if isinstance(src.get("probable_ids"), dict) else {}
        teams = list(probs) + [t for t in list(status) + list(ids) if t not in probs]
        seen = set()
        for team in teams:
            if team in seen:
                continue
            seen.add(team)
            val = probs.get(team)
            extra = val if isinstance(val, dict) else {}
            name = val if isinstance(val, str) else (extra.get("name") or extra.get("n") or "")
            named = _lookup_team(ids, team)
            if isinstance(named, dict) and not name:
                name = named.get("name") or named.get("n") or ""
            st = _lookup_team(status, team) or ""
            if not isinstance(st, str):
                st = str(st or "")
            if not st:
                st = extra.get("status") or ""
            if not name and not st:
                continue
            records.append({
                "name": name,
                "team": extra.get("team") or team,
                "status": st,
                "out": extra.get("out"),
                "inj": extra.get("inj") or "",
                "role": extra.get("role") or "",
            })
        for key, role in (("goalie", ""), ("my_goalie", "self"), ("opp_goalie", "opp")):
            goalie = src.get(key)
            if isinstance(goalie, dict):
                records.append({
                    "name": goalie.get("name") or goalie.get("n") or "",
                    "team": goalie.get("team") or "",
                    "status": goalie.get("status") or "",
                    "out": goalie.get("out"),
                    "inj": goalie.get("inj") or "",
                    "role": goalie.get("role") or role,
                })
            elif isinstance(goalie, str) and goalie and role == "opp":
                records.append({"name": goalie, "team": "", "status": "", "out": None,
                                "inj": "", "role": "opp"})
    return _merge_goalies(records)


def _merge_goalies(records):
    """One row per goalie. An IR flag on any copy sticks, so a confirmed listing cannot hide it."""
    by, order = {}, []
    for rec in records:
        name = rec.get("name") or ""
        key = _pkey(name) or f"anon:{_team_key(rec.get('team'))}:{len(order)}"
        if key not in by:
            by[key] = dict(rec)
            by[key]["name"] = name
            order.append(key)
            continue
        dest = by[key]
        if rec.get("out"):
            dest["out"] = True
        if rec.get("inj") and not dest.get("inj"):
            dest["inj"] = rec["inj"]
        if rec.get("status") and not dest.get("status"):
            dest["status"] = rec["status"]
        if rec.get("team") and not dest.get("team"):
            dest["team"] = rec["team"]
        if rec.get("role") and not dest.get("role"):
            dest["role"] = rec["role"]
    return [by[key] for key in order]


def _goalie_state(rec):
    """Out beats confirmed: the sim will not start an IR, suspended, or doubtful goalie."""
    status = str(rec.get("status") or "")
    kind = _out_kind(rec.get("inj"))
    if status.lower() not in ("confirmed", "probable"):
        kind = kind or _out_kind(status)
    if rec.get("out") is True or kind:
        return "out", kind or "Out"
    low = status.lower()
    if low == "confirmed":
        return "confirmed", "Confirmed"
    if low == "probable":
        return "probable", "Probable"
    return None, None


def _prefer_goalie(records):
    """The announced starter, not an IR backup who never got a confirmed/probable tag."""
    if not records:
        return None
    def rank(rec):
        announced = 0 if str(rec.get("status") or "").lower() in ("confirmed", "probable") else 1
        named = 0 if rec.get("name") else 1
        return (announced, named)
    return sorted(records, key=rank)[0]


def _goalie_label(role, name, text):
    if role != "opp":
        return text
    last = _last_name(name)
    if last:
        return f"Opp {last} · {text}"
    return f"Opp {text}"


def _badge_from_goalie(rec, role):
    state, kind = _goalie_state(rec)
    if state is None:
        return None
    who = rec.get("name") or "Goalie"
    if state == "out":
        label, tone = _goalie_label(role, who, "IR / Out"), "no"
        title = f"{who} is flagged {kind or 'out'}"
    elif state == "confirmed":
        label, tone = _goalie_label(role, who, "Confirmed"), "go"
        title = f"{who} is confirmed to start"
    else:
        label, tone = _goalie_label(role, who, "Probable"), "cy"
        title = f"{who} is probable to start"
    if role == "opp":
        title = "Opposing goalie. " + title
    return {"label": label, "tone": tone, "title": title}


def _goalie_from_gates(row):
    """A saves row with no context still shows the lineup gate the board already stored."""
    if not _is_goalie_market(row):
        return None
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    raw = gates.get("Lineup")
    state, detail = "", ""
    if isinstance(raw, (list, tuple)) and raw:
        state = str(raw[0] or "")
        detail = str(raw[1] or "") if len(raw) > 1 else ""
    kind = _out_kind(row.get("alerts")) or _out_kind(row.get("status")) or _out_kind(row.get("inj")) or _out_kind(detail)
    if kind:
        return _badge_from_goalie({"name": _player(row), "out": True, "inj": kind}, "self")
    if state == "pass" and not row.get("goalie_uncertain"):
        return _badge_from_goalie({"name": _player(row), "status": "confirmed"}, "self")
    return None


def goalie_badge(row):
    """Confirmed, probable, or IR / Out for the goalie this prop cares about.

    A saves prop badges that goalie. A skater badges the opposing starter
    when the row or its game context names one. Nothing when it does not.
    """
    row = row if isinstance(row, dict) else {}
    sport = str(row.get("sport") or "").upper()
    if sport and sport != "NHL":
        return None
    if not sport and not _is_goalie_market(row):
        return None
    records = _goalie_records(row)
    if _is_goalie_market(row):
        mine = [rec for rec in records if rec.get("name") and _same_player(rec["name"], _player(row))]
        if not mine:
            mine = [rec for rec in records
                    if _same_team(rec.get("team"), row.get("team")) and _goalie_state(rec)[0]]
        picked = _prefer_goalie(mine)
        if picked and _goalie_state(picked)[0]:
            return _badge_from_goalie(picked, "self")
        return _goalie_from_gates(row)
    opp = _opp_team(row)
    pool = [rec for rec in records if rec.get("role") == "opp" or (opp and _same_team(rec.get("team"), opp))]
    announced = [rec for rec in pool
                 if str(rec.get("status") or "").lower() in ("confirmed", "probable") or rec.get("role") == "opp"]
    picked = _prefer_goalie(announced or pool)
    if not picked:
        return None
    return _badge_from_goalie(picked, "opp")


def _lineup_map(row):
    for src in _sources(row):
        lineup = src.get("lineup")
        if isinstance(lineup, dict) and lineup:
            return lineup
    return {}


def _lineup_entry(row, lineup):
    if not lineup:
        return {}
    name = _player(row)
    for cand in (_pkey(name), name, str(name).lower()):
        info = lineup.get(cand)
        if isinstance(info, dict):
            return info
    for key, info in lineup.items():
        if not isinstance(info, dict):
            continue
        if _same_player(key, name) or _same_player(info.get("name") or info.get("n") or "", name):
            return info
    return {}


def lineup_badge(row):
    """Posted NBA lineup: starter-minutes lift, a confirmed lineup, or a late scratch.

    Reads the ESPN lineup dict the sim uses (`starter` / `active` / `did_not_play`),
    on the row or on row['ctx']. One pill, scratch first.
    """
    row = row if isinstance(row, dict) else {}
    if str(row.get("sport") or "").upper() != "NBA":
        return None
    lineup = _lineup_map(row)
    info = _lineup_entry(row, lineup)
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    raw = gates.get("Lineup")
    detail, state = "", ""
    if isinstance(raw, (list, tuple)) and raw:
        state = str(raw[0] or "")
        detail = str(raw[1] or "") if len(raw) > 1 else ""
    low = detail.lower()
    scratched = bool(info.get("did_not_play")) or info.get("active") is False
    if row.get("late_scratch") is True or row.get("did_not_play") in (True, "true", "True"):
        scratched = True
    if not scratched and state == "fail" and ("inactive" in low or "scratch" in low or "did not play" in low):
        scratched = True
    if scratched:
        return {"label": "Late scratch", "tone": "no",
                "title": "Posted lineup lists him inactive. The scratch adjustment is on."}
    if info.get("starter"):
        return {"label": "Starter lift", "tone": "go",
                "title": "Confirmed starter. Minutes move toward a starter night."}
    if lineup or row.get("lineup_posted") is True:
        return {"label": "Lineup confirmed", "tone": "cy",
                "title": "Pregame lineup is posted."}
    return None


def signal_badges(row):
    badges = []
    goalie = goalie_badge(row)
    if goalie:
        badges.append(goalie)
    lineup = lineup_badge(row)
    if lineup:
        badges.append(lineup)
    return badges


def _pill(label, tone, title=""):
    tip = f' title="{esc(title)}"' if title else ""
    return f'<span class="pm-pill {esc(tone)}"{tip}>{esc(label)}</span>'


def pills_html(row):
    badges = signal_badges(row)
    if not badges:
        return ""
    return '<div class="pm-pills">' + "".join(
        _pill(b["label"], b["tone"], b.get("title") or "") for b in badges) + "</div>"


def _kalshi_market_url(quote):
    try:
        import kalshi_client
        return kalshi_client.market_url(quote.get("ticker"), quote.get("event_ticker"))
    except Exception:
        return "https://kalshi.com/markets"


def _kalshi_settle_note(quote, row=None):
    try:
        import kalshi_client
        return kalshi_client.settlement_warning(quote, row)
    except Exception:
        return ""


def kalshi_view(row, sim_prob=None):
    """Ask, implied percent, taker fee, and net edge vs the sim.

    Net edge is the sim hit chance minus the ask and pricing.kalshi_fee,
    in percentage points. None when the row has no usable Kalshi ask.
    A missing sim leaves the fee in place and the net empty.
    """
    row = row if isinstance(row, dict) else {}
    quote = row.get("kalshi")
    if not isinstance(quote, dict):
        return None
    cents = _num(quote.get("ask_cents"))
    if cents is None:
        ask = _num(quote.get("ask"))
        if ask is not None and 0 < ask < 1:
            cents = ask * 100.0
        elif ask is not None and 1 < ask < 100:
            cents = ask
    if cents is None or not 0 < cents < 100:
        return None
    action = str(quote.get("action") or "YES").strip().upper() or "YES"
    if action not in ("YES", "NO"):
        action = "YES"
    fee_cents = None
    try:
        import pricing
        fee = pricing.kalshi_fee(cents / 100.0)
    except Exception:
        fee = None
    fee_n = _num(fee)
    if fee_n is not None and fee_n >= 0:
        fee_cents = fee_n * 100.0
    sim = _num(sim_prob)
    net = None
    if sim is not None and fee_cents is not None:
        net = sim - cents - fee_cents
    entry = quote.get("entry") if isinstance(quote.get("entry"), dict) else None
    if entry is None:
        try:
            import kalshi_client
            entry = kalshi_client.quote_entry_plan(quote, None if sim is None else sim / 100.0)
        except Exception:
            entry = None
    return {
        "action": action,
        "cents": cents,
        "implied": cents,
        "fee_cents": fee_cents,
        "net": None if net is None else net,
        "stale": bool(quote.get("stale")),
        "entry": entry,
        "settlement_note": quote.get("settlement_note") or _kalshi_settle_note(quote, row),
        "ticker": quote.get("ticker") or "",
        "market_url": quote.get("market_url") or _kalshi_market_url(quote),
        "book": quote.get("book") if isinstance(quote.get("book"), dict) else None,
        "walk": quote.get("walk") if isinstance(quote.get("walk"), dict) else None,
    }


def kalshi_label(view):
    """Compact explore text. `Kalshi 54¢ · +7.4% net`, or the implied percent when no sim."""
    if not view:
        return ""
    action = ""
    if view.get("action") and view["action"] != "YES":
        action = f"{view['action']} "
    cents = view["cents"]
    stale = " · stale" if view.get("stale") else ""
    if view.get("net") is not None:
        return f"Kalshi {action}{cents:.0f}¢ · {view['net']:+.1f}% net{stale}"
    return f"Kalshi {action}{cents:.0f}¢ ({view['implied']:.0f}%){stale}"


def _fee_text(fee_cents):
    if fee_cents is None:
        return "—"
    if abs(fee_cents - round(fee_cents)) < 0.05:
        return f"{fee_cents:.0f}¢"
    return f"{fee_cents:.1f}¢"


def kalshi_break_html(view, compare=True):
    """Full ask / implied / fee / net breakdown. Net stays off when the sim is for another line."""
    if not view:
        return ""
    action = esc(view.get("action") or "YES")
    net_cell = ""
    if compare:
        if view.get("net") is None:
            net_cell = '<div><small>Net vs sim</small><b>—</b></div>'
        else:
            net = view["net"]
            cls = "up" if net >= 0 else "down"
            net_cell = (
                f'<div title="Sim hit chance minus the ask and the taker fee">'
                f'<small>Net vs sim</small><b class="{cls}">{net:+.1f}%</b></div>'
            )
    return (
        f'<div class="pm-kx-break">'
        f'<div><small>Kalshi {action}</small><b>{view["cents"]:.0f}¢</b></div>'
        f'<div><small>Implied</small><b>{view["implied"]:.0f}%</b></div>'
        f'<div><small>Taker fee</small><b>{esc(_fee_text(view.get("fee_cents")))}</b></div>'
        f'{net_cell}</div>'
        f'{_kalshi_entry_html(view, compare)}'
        f'{_kalshi_walk_html(view)}'
        f'{_kalshi_settle_html(view)}'
        f'{_kalshi_open_html(view)}'
    )


def _kalshi_entry_html(view, compare=True):
    entry = (view or {}).get("entry") if isinstance(view, dict) else None
    if not isinstance(entry, dict):
        return ""
    buy, post = entry.get("buy_now") or {}, entry.get("post_limit") or {}
    buy_fee = None if buy.get("fee") is None else buy["fee"] * 100.0
    post_fee = None if post.get("fee") is None else post["fee"] * 100.0
    buy_ev = "" if not compare or buy.get("ev") is None else f' · {buy["ev"]:+.1f}% EV'
    post_ev = "" if not compare or post.get("ev") is None else f' · {post["ev"]:+.1f}% EV'
    post_px = "—" if post.get("cents") is None else f'{post["cents"]:.0f}¢'
    maker_bit = "maker fee unknown, using taker fallback" if not entry.get("fee_known") else "maker"
    return (
        '<div class="pm-kx-entry">'
        f'<div><small>Buy now</small><b>{buy.get("cents", "—")}¢</b>'
        f'<span>taker fee {esc(_fee_text(buy_fee))}{esc(buy_ev)}</span></div>'
        f'<div><small>Post limit</small><b>{esc(post_px)}</b>'
        f'<span>{esc(maker_bit)} {esc(_fee_text(post_fee))}{esc(post_ev)}</span></div>'
        f'<p>{esc(post.get("note") or "Passive fills aren\'t guaranteed.")}</p>'
        '</div>'
    )


def _kalshi_walk_html(view):
    walk = (view or {}).get("walk") if isinstance(view, dict) else None
    if not isinstance(walk, dict) or not walk.get("filled"):
        return ""
    avg = walk.get("avg_cents")
    fees = walk.get("total_fees")
    mx = walk.get("max_contracts_at_edge")
    avg_txt = "—" if avg is None else f"{avg:.1f}¢"
    fee_txt = "—" if fees is None else f"${fees:.2f}"
    mx_txt = "—" if mx is None else f"{mx:.0f}"
    return (
        '<div class="pm-kx-walk">'
        f'<div><small>Avg fill</small><b>{esc(avg_txt)}</b></div>'
        f'<div><small>Fees for stake</small><b>{esc(fee_txt)}</b></div>'
        f'<div><small>Max at edge</small><b>{esc(mx_txt)}</b></div>'
        '</div>'
    )


def _kalshi_settle_html(view):
    note = str((view or {}).get("settlement_note") or "").strip()
    if not note:
        return ""
    return f'<div class="pm-kx-settle">{esc(note)}</div>'


def _kalshi_open_html(view):
    ticker = str((view or {}).get("ticker") or "").strip()
    if not ticker:
        return ""
    url = str((view or {}).get("market_url") or "").strip() or "https://kalshi.com/markets"
    action = esc((view or {}).get("action") or "YES")
    cents = (view or {}).get("cents")
    label = f"{ticker} {action} {cents:.0f}¢" if cents is not None else ticker
    return (
        f'<div class="pm-kx-open"><a href="{esc(url)}" target="_blank" rel="noopener">'
        f'Open in Kalshi</a><small>{esc(label)}</small></div>'
    )


def underdog_of(row):
    u = row.get("underdog")
    if isinstance(u, dict) and (u.get("line") is not None or u.get("price") is not None):
        return u
    for book in row.get("book_lines") or []:
        if isinstance(book, dict) and str(book.get("book") or "").lower() == "underdog":
            return book
    return None


def _esc_signed(value, digits=1, unit="%"):
    n = _num(value)
    return "" if n is None else f"{n:+.{digits}f}{unit}".replace("-", "\u2212")


def gate_states(row):
    """[(name, state)] in card order. Empty when the row stored no gates."""
    row = row if isinstance(row, dict) else {}
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    if not gates:
        return []
    out = []
    for name in _FIVE_GATES:
        raw = gates.get(name)
        state = (raw[0] if raw else "") if isinstance(raw, (list, tuple)) else raw
        state = str(state or "na")
        out.append((name, state if state in ("pass", "fail", "pending", "caution") else "na"))
    return out


_GATE_TONE = {"pass": "ok", "fail": "no", "pending": "wait", "caution": "wait"}


def gate_note(row):
    """Short read of the five checks: (text, tone). Names the first one that isn't a pass."""
    states = gate_states(row)
    if not states:
        return "Checks not run", "na"
    passed = sum(1 for _, state in states if state == "pass")
    if passed == len(states):
        return "All 5 checks pass", "ok"
    for want, words in (("fail", "check failed"), ("caution", "caution"),
                        ("pending", "check pending"), ("na", "not checked")):
        for name, state in states:
            if state == want:
                return f"{name} {words}", _GATE_TONE.get(state, "na")
    return f"{passed}/5 checks pass", "wait"


def gate_segs_html(row, labels=False):
    """The five checks as a segmented bar. State is in the label too, never color alone."""
    states = gate_states(row)
    if not states:
        return ""
    passed = sum(1 for _, state in states if state == "pass")
    said = ", ".join(f"{name} {state if state != 'na' else 'not checked'}" for name, state in states)
    cells = "".join(
        f'<span><i class="{_GATE_TONE.get(state, "na")}"></i>'
        + (f"<small>{esc(name)}</small>" if labels else "") + "</span>"
        for name, state in states)
    return (f'<div class="pm-segs{" big" if labels else ""}" role="img" '
            f'aria-label="{passed} of 5 checks pass: {esc(said)}">{cells}</div>')


def final_chance(row):
    """The app's final chance for this side: p_cal (a fraction), else the board percent."""
    row = row if isinstance(row, dict) else {}
    p = _num(row.get("p_cal"))
    if p is not None and 0 < p < 1:
        return p * 100.0
    return as_percent(row.get("prob"))


def ring_html(pct, label, size=62):
    """Chance as a ring. Nothing is drawn when the row has no number."""
    pct = _num(pct)
    if pct is None:
        return ""
    pct = max(0.0, min(100.0, pct))
    around = 2 * 3.14159265 * 26
    return (
        f'<div class="pm-ring" style="width:{size}px;height:{size}px" role="img" '
        f'aria-label="{esc(label)} {pct:.0f} percent">'
        f'<svg viewBox="0 0 62 62" aria-hidden="true"><circle class="t" cx="31" cy="31" r="26"/>'
        f'<circle class="v" cx="31" cy="31" r="26" stroke-dasharray="{around * pct / 100:.1f} {around:.1f}" '
        f'transform="rotate(-90 31 31)"/></svg>'
        f'<div><b>{pct:.0f}%</b><small>{esc(label)}</small></div></div>'
    )


def _card_ring(card, size=62):
    if card.get("sim") is not None:
        return ring_html(card["sim"], "sim", size)
    return ring_html(final_chance(card["row"]), "chance", size)


def _card_text(card):
    row = card["row"]
    hit = card["hit"]
    return {
        "who": _player(row),
        "odds": fmt_odds(row.get("price")) or str(row.get("best odds") or ""),
        "book": book_name(row.get("book")),
        "line": fmt_line(row.get("point")),
        "side": str(row.get("side") or "Over"),
        "market": str(row.get("market") or "Prop"),
        "hits": f"{hit['hits']}/{hit['n']}" if hit["n"] else "no log",
        "window": str(card.get("window") or "L10"),
    }


def _ev_record(ev):
    """What the record of past flagged bets backs for this EV, as "+1.9%", or "" (core.ev_backed)."""
    try:
        import core as _core
        note = _core.ev_backed({"ev": ev})
    except Exception:
        return ""
    return note.strip(" ()").replace("record backs ", "")


def _ev_html(ev):
    if ev is None:
        return ""
    rec = _ev_record(ev)
    rec = f'<span class="book" title="What bets shown as value have really paid">record {esc(rec)}</span>' if rec else ""
    return f'<span class="{"up" if ev >= 0 else "down"}">{_esc_signed(ev)} EV</span>{rec}'


def _kalshi_pill(card):
    view = kalshi_view(card["row"], card.get("sim"))
    return f'<span class="pm-kx-pill">{esc(kalshi_label(view))}</span>' if view else ""


def _kalshi_open_chip(row):
    k = kalshi_of(row)
    if not k or not k.get("ticker"):
        return ""
    url = k.get("market_url") or ""
    if not url:
        try:
            import kalshi_client
            url = kalshi_client.market_url(k.get("ticker"), k.get("event_ticker"))
        except Exception:
            url = "https://kalshi.com/markets"
    return (f'<a class="pm-kx-pill" href="{esc(url)}" target="_blank" rel="noopener" '
            f'onclick="event.stopPropagation()">Open in Kalshi</a>')


def _kalshi_settle_badge(row):
    """Only when this player might sit. Kalshi's general rule is spelled out on Research; as a red
    tag on every card it warned about nothing in particular."""
    try:
        import kalshi_client
        who = " ".join(str(row.get(k) or "") for k in ("alerts", "injury_status"))
        note = kalshi_view(row) and kalshi_client.settlement_warning({}, {"injury_status": who})
    except Exception:
        note = ""
    return f'<span class="pm-pill no" title="{esc(note)}">Questionable: check Kalshi rules</span>' if note else ""


def _side_letter(side):
    side = str(side or "").strip().lower()
    return "O" if side in ("over", "higher", "yes") else "U" if side in ("under", "lower", "no") else ""


def _face_html(row):
    """The player's team as a colored circle. Initials when the team isn't known."""
    import team_colors
    teams = _team_abbrs(row)
    ab = ""
    if teams:
        opp = _opp_team(row)
        ab = teams[3] if opp and _same_team(opp, teams[0]) else teams[1] if opp and _same_team(opp, teams[2]) else ""
    if not ab:
        raw = str(row.get("abbr") if isinstance(row.get("abbr"), str) else "").strip()
        ab = raw.upper() if 2 <= len(raw) <= 4 else ""
    text = ab or "".join(w[0] for w in _player(row).split()[:2]).upper()
    return f'<i class="face" style="background:#{team_colors.color(row.get("sport"), ab)}" aria-hidden="true">{esc(text)}</i>'


def hit_gap(card):
    """Points the hit rate sits above what the price needs (below: negative). None without both."""
    rate, need = (card.get("hit") or {}).get("rate"), breakeven(card["row"])[0]
    return None if rate is None or need is None else rate * 100.0 - need


def hit_tone(card):
    """Hit rate color, judged against the price: 6 of 10 is good at +120 and bad at -200.

    Green also needs the app's own chance to clear the price. Ten games is a small sample and books
    price hot runs in (SIM_REVIEW.md, "Do streaks beat the price?"), so 10/10 on a losing price stays plain.
    """
    gap = hit_gap(card)
    if gap is None:
        return ""
    chance, need = final_chance(card["row"]), breakeven(card["row"])[0]
    if gap >= 5:
        return "up" if chance is None or chance >= need else ""
    return "down" if gap <= -5 else ""


def hit_strip_html(card):
    """"L10 Hit" and one dash per game, newest on the right. Longer windows get a plain bar."""
    hit = card["hit"]
    window = str(card.get("window") or "L10")
    if not hit.get("n"):
        return '<div class="hits"><span class="lab">No game log yet</span></div>'
    size = {"L5": 5, "L10": 10}.get(window)
    marks = ten_marks(card["row"])[-size:] if size else []
    if marks:
        strip = "".join(f'<i class="{_mark_class(m)}"></i>' for m in marks)
        strip = f'<span class="strip10" style="--n:{len(marks)}" aria-hidden="true">{strip}</span>'
    else:
        strip = f'<span class="strip10 bar" aria-hidden="true"><i class="hit" style="width:{hit["rate"] * 100:.0f}%"></i></span>'
    tone = hit_tone(card)
    return (f'<div class="hits"><span class="lab">{esc(window)} Hit</span>{strip}'
            f'<b class="{tone}">{hit["hits"]}/{hit["n"]}</b>'
            f'<span class="gr">Matchup <span class="badge {grade_class(card["grade"])}">{esc(card["grade"])}</span></span></div>')


def need_html(card, bar=False):
    """The chance to hit next to what the price needs. EV is worked out from this same final chance."""
    row = card["row"]
    pct, word = final_chance(row), "chance to hit"
    if pct is None and card.get("sim") is not None:
        pct, word = card["sim"], "chance in the sim"
    ev = _ev_html(card["ev"])
    if pct is None:
        return f'<div class="need"><span></span><span class="ev">{ev}</span></div>' if ev else ""
    need, _ = breakeven(row)
    needs = "" if need is None else f'<span class="nd">needs {need:.0f}%</span>'
    line = ""
    if bar:
        mark = "" if need is None else f'<em style="left:{need:.1f}%"></em>'
        line = f'<div class="nbar"><i style="width:{max(0, min(100, pct)):.1f}%"></i>{mark}</div>'
    return (f'<div class="need"><span><b>{pct:.0f}%</b> {word}{needs}</span><span class="ev">{ev}</span></div>{line}')


def _odds_key_html(row, t):
    letter = _side_letter(row.get("side"))
    side = f'<small class="{letter.lower()}">{letter}</small>' if letter else ""
    return f'<span class="key">{side}<b class="odds">{esc(t["odds"] or "—")}</b></span>'


def _kalshi_line(card):
    """Kalshi in one quiet line: price, net after fee, and a warning when the player might sit."""
    row = card["row"]
    return f'{_kalshi_pill(card)}{_kalshi_settle_badge(row)}'


def card_html(card):
    """One prop: who, how often it hit, the chance against the price, then the line and odds.

    The whole card opens Research; app.py lays the + (add to parlay) button over its corner.
    """
    row = card["row"]
    t = _card_text(card)
    star = '<span class="pm-star">★</span>' if card.get("starred") else ""
    note, tone = gate_note(row)
    flagged = " out" if _row_flagged(row) else ""
    side = "" if _side_letter(row.get("side")) else f'{esc(t["side"])} '
    return (
        f'<article class="pm-card pm-row{flagged}">'
        f'<div class="who">{_face_html(row)}<div class="t"><div class="name">{esc(t["who"])}{star}</div>'
        f'<div class="sub" title="{esc(_matchup(row))}">{esc(_short_matchup(row))}</div></div>{_betscore_badge(card)}</div>'
        f'{hit_strip_html(card)}{need_html(card)}'
        f'<div class="foot">{gate_segs_html(row)}<span class="note {tone}">{esc(note)}</span></div>'
        f'<div class="tags">{pills_html(row)}{_kalshi_line(card)}{_gap_badge(row)}</div>'
        f'<div class="line"><div class="ln"><b>{side}{esc(t["line"])}</b> {esc(t["market"])}'
        f'<small>{esc(t["book"])}</small></div>{_odds_key_html(row, t)}<span class="plus" aria-hidden="true"></span></div>'
        f'</article>'
    )


def _betscore_badge(card):
    import prop_lab
    return prop_lab.betscore_badge_html((card or {}).get("bet_score"), compact=True)


def _gap_badge(row):
    import prop_lab
    return prop_lab.discrepancy_badge_html(prop_lab.discrepancy_info(row))


def _row_flagged(row):
    """A scratch, IR / Out, or similar warning is on the card."""
    return any(b.get("tone") == "no" for b in signal_badges(row)) or status_badge(row)[1] == "bad"


def top_card(cards):
    """The board's featured pick: the best grade that passes all five checks.

    With none passing, the best grade that isn't flagged out and isn't a losing
    price. None when nothing qualifies, so a weak board never gets a fake star.
    """
    clean = [c for c in cards or [] if not _row_flagged(c["row"])]
    best = [c for c in clean if passes_five_gates(c["row"]) and (c["ev"] is None or c["ev"] >= 0)]
    if not best:
        best = [c for c in clean if c["ev"] is not None and c["ev"] > 0]
    return max(best, key=lambda c: (c["score"], c["ev"] or 0)) if best else None


def _short_team(name, known=""):
    known = str(known or "").strip().upper()
    if 2 <= len(known) <= 4:
        return known
    words = str(name or "").split()
    if len(words) == 1 and len(words[0]) <= 4:
        return words[0].upper()
    return (words[-1][:3] if words else "").upper()


def _team_abbrs(row):
    """(away name, away short, home name, home short), or None when the game isn't known."""
    home, away = _side_names(row)
    if not home or not away:
        return None
    opp = _opp_team(row)
    at_home = True if opp and _same_team(opp, away) else False if opp and _same_team(opp, home) else None
    mine = row.get("abbr") if isinstance(row.get("abbr"), str) else row.get("team")
    # A stored abbreviation is used only when it's clear which team it belongs to.
    ab_home = _short_team(home, "" if at_home is None else mine if at_home else _opp_abbr(row))
    ab_away = _short_team(away, "" if at_home is None else _opp_abbr(row) if at_home else mine)
    return away, ab_away, home, ab_home


def _short_matchup(row):
    """NYK @ BOS · NBA. Falls back to the full text when the teams aren't known."""
    teams = _team_abbrs(row)
    if not teams:
        return _matchup(row)
    bits = (f"{teams[1]} @ {teams[3]}", str(row.get("sport") or ""), str(row.get("time") or ""))
    return " · ".join(b.strip() for b in bits if b.strip())


def _teams_html(row, middle):
    """Away and home badges around the player. Just the player when the game isn't known."""
    teams = _team_abbrs(row)
    if not teams:
        return f'<div class="pm-vs solo">{middle}</div>'
    away, ab_away, home, ab_home = teams

    def team(name, ab, side):
        nick = str(name).split()[-1]
        return f'<div class="tm {side}"><i>{esc(ab)}</i><span>{esc(nick)}</span></div>'
    return f'<div class="pm-vs">{team(away, ab_away, "away")}{middle}{team(home, ab_home, "home")}</div>'


def _projection(row):
    model = row.get("model") if isinstance(row.get("model"), dict) else {}
    for value in (row.get("proj"), model.get("proj")):
        n = _num(value)
        if n is not None:
            return n
    return None


def stat_tiles(pairs):
    """[(label, value, class)] as glass tiles. A pair with no value is left out."""
    cells = "".join(
        f'<div><b class="{cls}">{esc(value)}</b><small>{esc(label)}</small></div>'
        for label, value, cls in pairs if value not in (None, ""))
    return f'<div class="pm-tiles">{cells}</div>' if cells else ""


def _form_tile(row, window, label):
    got = board_hit(row, window, line=row.get("point"))
    if not got.get("n"):
        return (label, "", "")
    return (label, f"{got['hits']}/{got['n']}", "")


def _ev_tile(ev, label="EV"):
    rec = _ev_record(ev)
    return (f"{label} · record {rec}" if rec else label, _esc_signed(ev), "up" if (ev or 0) >= 0 else "down")


def hero_html(card):
    """The featured pick at the top of the board: the same card, larger, with its checks named."""
    row = card["row"]
    t = _card_text(card)
    states = gate_states(row)
    passed = sum(1 for _, state in states if state == "pass")
    full = bool(states) and passed == len(states)
    proj = _projection(row)
    sub = " · ".join(x for x in (_short_matchup(row), f"Projected {proj:g}" if proj is not None else "") if x)
    star = '<span class="pm-star">★</span>' if card.get("starred") else ""
    checks = ""
    if states:
        checks = (f'<div class="chk"><span>Checks passed</span><b>{passed} / 5</b></div>'
                  f'{gate_segs_html(row, labels=True)}')
    # The best grade on a weak night is still not a bet, so it says so.
    label = ("Top pick, all 5 checks pass" if full else
             "Top graded pick" if effective_verdict(row) == "PLAY" else "Top graded pick, not a play")
    side = "" if _side_letter(row.get("side")) else f'{esc(t["side"])} '
    return (
        f'<article class="pm-card pm-row pm-hero"><div class="top"><span>{label}</span>{_betscore_badge(card)}</div>'
        f'<div class="who">{_face_html(row)}<div class="t"><h3 class="name">{esc(t["who"])}{star}</h3>'
        f'<div class="sub">{esc(sub)}</div></div></div>'
        f'{hit_strip_html(card)}{need_html(card, bar=True)}'
        f'<div class="line"><div class="ln"><b>{side}{esc(t["line"])}</b> {esc(t["market"])}'
        f'<small>{esc(t["book"])}</small></div>{_odds_key_html(row, t)}</div>{checks}'
        f'<div class="tags">{pills_html(row)}{_kalshi_line(card)}{_gap_badge(row)}</div></article>'
    )


def board_groups(cards):
    """(passing, missed, out): props that pass all five checks, the rest, and players flagged out.

    Each group keeps the order the person sorted by. A flagged player never sits above a playable prop.
    """
    passing, missed, out = [], [], []
    for c in cards or []:
        (out if _row_flagged(c["row"]) else passing if passes_five_gates(c["row"]) else missed).append(c)
    return passing, missed, out


def board_summary_html(cards):
    """One line over the board: how many pass all five checks, of how many, and the best EV."""
    cards = cards or []
    if not cards:
        return ""
    # A scratched player's price is stale, so it can't be the board's best value.
    evs = [c["ev"] for c in cards if c["ev"] is not None and not _row_flagged(c["row"])]
    passing = len(board_groups(cards)[0])
    head = (f'{passing} prop{"s pass" if passing != 1 else " passes"} all 5 checks' if passing
            else "Nothing passes all 5 checks")
    best = f' · best EV <b class="{"up" if max(evs) >= 0 else "down"}">{_esc_signed(max(evs))}</b>' if evs else ""
    return f'<div class="pm-more first"><div class="big" role="heading" aria-level="3">{head}</div><span>of {len(cards)}{best}</span></div>'


def breakeven(row):
    """(percent this pick must hit, plain reason) at the price on the card."""
    row = row if isinstance(row, dict) else {}
    view = kalshi_view(row)
    if view and str(row.get("book") or "").strip().lower() == "kalshi":
        fee = view.get("fee_cents") or 0.0
        need = view["cents"] + fee
        if 0 < need < 100:
            return need, (f"Kalshi asks {view['cents']:.0f}¢ plus a {_fee_text(fee)} fee, "
                          f"so this pick needs to hit {need:.0f}% to break even.")
    price = _num(row.get("price"))
    if price is None or abs(price) < 100:
        price = _num(str(row.get("best odds") or "").replace("+", ""))
    p = implied_prob(price)
    if p is None or not 0 < p < 1:
        return None, ""
    book = book_name(row.get("book")) or "the book"
    return p * 100.0, (f"At {fmt_odds(price)} on {book}, this pick needs to hit "
                       f"{p * 100:.0f}% to break even.")


def chance_html(row, sim_prob=None, line=None, posted=True):
    """Final, sim, model and market chances against the break-even mark.

    Only the sim follows a moved line. The other three belong to the posted
    number, so they leave the panel instead of being shown against a new one.
    """
    row = row if isinstance(row, dict) else {}
    saved_sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
    if saved_sim.get("sat"):
        # Priced before he was ruled out, so every number here is stale.
        return ('<section class="pm-block pm-chance"><h3>Listed out</h3>'
                '<div class="pm-muted">These odds were set before he was ruled out, so there is no chance '
                'to show. Most books void a prop when the player doesn\'t play.</div></section>')
    model = row.get("model") if isinstance(row.get("model"), dict) else {}
    market = row.get("market_prob") if row.get("market_prob") is not None else row.get("prob_market")
    pairs = [("Sim", as_percent(sim_prob), "cy")]
    if posted:
        pairs = [("Final", final_chance(row), "go")] + pairs + [
            ("Model", as_percent(model.get("prob")), "cy"), ("Market", as_percent(market), "mk")]
    pairs = [(n, v, c) for n, v, c in pairs if v is not None]
    if not pairs:
        return ""
    need, why = breakeven(row) if posted else (None, "")
    mark = "" if need is None else f'<em style="left:{need:.1f}%"></em>'
    bars = "".join(
        f'<div class="ln"><span>{esc(name)}</span><div class="bar"><i class="{cls}" style="width:{pct:.1f}%"></i>'
        f'{mark}</div><b>{pct:.0f}%</b></div>' for name, pct, cls in pairs)
    head = "" if need is None else f"<span>Needs {need:.0f}%</span>"
    side = str(row.get("side") or "Over").lower()
    at = fmt_line(line if line is not None else row.get("point"))
    agree = str(row.get("agreement") or "").strip()
    # Sample rows say "5 of 6"; live rows say High / Medium / Low.
    if why and " of " in agree:
        why += f" {agree} books agree on the side."
    note = f'<div class="pm-muted">{esc(why)}</div>' if why else ""
    return (f'<section class="pm-block pm-chance"><div class="hd"><h3>Chance of {esc(side)} {esc(at)}</h3>'
            f'{head}</div>{bars}{note}</section>')


def chart_html(games, line, side, market):
    """Responsive SVG hit-rate bars. Green clears the line, red misses it."""
    games = list(games or [])
    ln = _num(line)
    if not games or ln is None:
        return '<div class="pm-empty">No games in this split. Widen a filter to bring the chart back.</div>'
    vals = [g["value"] for g in games]
    raw_lo = min(vals + [ln])
    hi = max(vals + [ln])
    # Start at zero unless every result sits high, so a miss under the line
    # is still a visible bar. Zoom only for tight ranges like 24 to 33.
    lo = 0.0 if raw_lo >= 0 else raw_lo
    if raw_lo > 0 and raw_lo > 0.45 * max(hi, 1):
        lo = max(0.0, raw_lo - (hi - raw_lo) * 0.5)
    if hi - lo < 1:
        hi = lo + 1
    pad = (hi - lo) * 0.22
    hi += pad
    width, height, top, bot = 360, 176, 18, 34
    span = hi - lo
    def y(v):
        return top + (hi - v) / span * (height - top - bot)
    n = len(games)
    gap = 4 if n <= 12 else 2
    gutter = 46  # room for the line-value pill on the right
    inner = width - 8 - gutter
    bw = max(4.0, (inner / n) - gap)
    hits = pushes = graded = 0
    bars = []
    prop_y = y(ln)
    roomy = n <= 10  # room for a readable number inside each bar
    gid = abs(hash((market, ln, n, tuple(vals[:3])))) % 100000
    for i, g in enumerate(games):
        val = g["value"]
        kind = result_mark(val, ln, side) or "miss"
        # A miss is an outlined bar, so it reads without telling red from green.
        edge = ' stroke="#FF7A8F" stroke-width="1.5"' if kind == "miss" else ""
        if kind == "push":
            pushes += 1
            fill = "#64748B"
            word = "push"
            label_y = max(11, y(val) - 5)
            label_fill = "#F4F8FF"
        elif kind == "hit":
            hits += 1
            graded += 1
            fill = f"url(#pmHit{gid})"
            word = "over" if _side_over(side) else "under"
            label_y = max(11, y(val) - 5)
            label_fill = "#F4F8FF"
        else:
            graded += 1
            fill = f"url(#pmMiss{gid})"
            word = "miss"
            # A miss whose top sits on the dashed line gets its number inside the bar.
            if abs(y(val) - prop_y) <= 14:
                label_y = y(val) + 11
                label_fill = "#FFE4E6"
            else:
                label_y = max(11, y(val) - 5)
                label_fill = "#F4F8FF"
        x = 4 + i * (inner / n) + (inner / n - bw) / 2
        base = 0 if lo <= 0 else lo
        y0, y1 = sorted((y(base), y(val)))
        lab = f"{val:.0f}" if abs(val - round(val)) < 0.05 else f"{val:.1f}"
        opp = str(g.get("opp") or "").strip()
        for lead in ("vs ", "@ "):
            opp = opp.removeprefix(lead)
        opp = opp[:4]
        date = str(g.get("date") or "")
        num_size, opp_size, inside = 9, 8, False
        if roomy:
            num_size, opp_size = 12, 10
            inside = (y1 - y0) >= 20
            if inside:
                label_y = y1 - 7
                label_fill = "#04130D" if kind == "hit" else "#F4F8FF"
        tip = f"vs {g.get('opp') or '—'} {date} · {lab} · {word} {fmt_line(ln)}"
        bars.append(
            f'<g><title>{esc(tip)}</title>'
            f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw:.1f}" height="{max(y1 - y0, 1.5):.1f}" '
            f'rx="5" fill="{fill}"{edge}/>'
            f'<text x="{x + bw / 2:.1f}" y="{label_y:.1f}" text-anchor="middle" '
            f'style="fill:{label_fill};font-size:{num_size}px" class="v{" in" if inside else ""}">{esc(lab)}</text>'
            f'<text x="{x + bw / 2:.1f}" y="{height - 12}" text-anchor="middle" style="font-size:{opp_size}px" class="o">{esc(opp)}</text></g>'
        )
    avg = sum(vals) / len(vals)
    rate = (hits / graded) if graded else 0
    push_txt = f'<span>{pushes} push</span>' if pushes else ""
    return (
        f'<div class="pm-chart"><div class="pm-sum">'
        f'<b class="{grade_class("A" if rate >= 0.55 else "F")}">{hits}/{graded or n}</b>'
        f'<span>{rate * 100:.0f}% hit</span>'
        f'{push_txt}'
        f'<span>avg {avg:.1f}</span>'
        f'<span class="ln">line {esc(fmt_line(ln))}</span>'
        f'<span>{esc(market)}</span></div>'
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Hit rate by game">'
        f'<defs>'
        f'<linearGradient id="pmHit{gid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="#A9FBDA"/><stop offset="38%" stop-color="#10E8A0"/><stop offset="100%" stop-color="#1FB989"/>'
        f'</linearGradient>'
        f'<linearGradient id="pmMiss{gid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="#FF4D6A" stop-opacity=".34"/><stop offset="100%" stop-color="#BE123C" stop-opacity=".2"/>'
        f'</linearGradient></defs>'
        f'<line class="axis" x1="0" x2="{width}" y1="{y(0 if lo <= 0 else lo):.1f}" y2="{y(0 if lo <= 0 else lo):.1f}"/>'
        f'<line class="prop" x1="0" x2="{width - gutter}" y1="{prop_y:.1f}" y2="{prop_y:.1f}" '
        f'stroke="#FFB830" stroke-width="1.4" stroke-dasharray="4 3"/>'
        f'{"".join(bars)}'
        f'<g class="pm-line-pill"><rect x="{width - 38}" y="{prop_y - 8:.1f}" width="36" height="16" rx="8" fill="#FFB830"/>'
        f'<text x="{width - 20}" y="{prop_y + 3.5:.1f}" text-anchor="middle" fill="#3A2500" '
        f'font-size="9" font-weight="700">{esc(fmt_line(ln))}</text></g>'
        f'</svg>'
        f'<div class="pm-legend"><i class="hit"></i> cleared <i class="miss"></i> missed '
        f'<i class="push"></i> push <i class="prop"></i> line · older left</div></div>'
    )


def _sim_view(sim):
    sim = sim if isinstance(sim, dict) else {}
    prob = as_percent(sim.get("prob"))
    runs = _int(sim.get("runs"))
    median = _num(sim.get("median"))
    p10, p90 = _num(sim.get("p10")), _num(sim.get("p90"))
    return prob, runs, median, p10, p90, str(sim.get("src") or "")


def sim_html(sim, line, note=""):
    prob, runs, median, p10, p90, src = _sim_view(sim)
    if prob is None and median is None:
        body = '<div class="pm-muted">No sim on this prop yet. Run the 100k sim to price it.</div>'
    else:
        runs_txt = f"{runs:,} runs" if runs else "saved sim"
        if runs and runs >= 100000:
            runs_txt = "100k runs"
        bits = []
        if prob is not None:
            bits.append(f'<div><small>Hit chance</small><b>{prob:.1f}%</b></div>')
        if median is not None:
            bits.append(f'<div><small>Median</small><b>{median:.1f}</b></div>')
        bits.append(f'<div><small>Runs</small><b>{esc(runs_txt)}</b></div>')
        band = ""
        if p10 is not None and p90 is not None and p90 > p10:
            ln = _num(line)
            left = 0 if ln is None else max(0.0, min(100.0, (ln - p10) / (p90 - p10) * 100))
            mid = 50 if median is None else max(0.0, min(100.0, (median - p10) / (p90 - p10) * 100))
            band = (
                f'<div class="pm-band" title="10th to 90th percentile">'
                f'<i style="left:{left:.1f}%"></i><b style="left:{mid:.1f}%"></b>'
                f'<span>{p10:.0f}</span><span>{p90:.0f}</span></div>'
                f'<div class="pm-muted">Bar is the 10th–90th percentile. Tick is the median. '
                f'Gold mark is the line.</div>'
            )
        src_html = f'<div class="pm-muted">{esc(src)}</div>' if src else ""
        body = f'<div class="pm-metrics">{"".join(bits)}</div>{band}{src_html}'
    note_html = f'<div class="pm-muted">{esc(note)}</div>' if note else ""
    return f'<section class="pm-block"><h3>100k sim</h3>{body}{note_html}</section>'


def sportsbook_price_rows(row, limit=6):
    """Validated sportsbook quotes at this exact prop line, best payout first.

    The prices map is populated by the Odds API board builder for the same
    event, selection, market, side, and point. Invalid quotes are ignored.
    """
    row = row if isinstance(row, dict) else {}
    raw = row.get("prices") if isinstance(row.get("prices"), dict) else {}
    quotes = []
    for book, price in raw.items():
        odds = _num(price)
        if odds is None or abs(odds) < 100:
            continue
        quotes.append({"book": str(book), "price": int(round(odds))})
    quotes.sort(key=lambda q: q["price"], reverse=True)
    try:
        cap = max(1, min(12, int(limit)))
    except (TypeError, ValueError):
        cap = 6
    return quotes[:cap]


def line_movement_html(row):
    """Explain saved market movement for this exact selection and line.

    Movement is measured in fair-probability percentage points, not points
    on the player's stat line. Missing snapshots stay explicitly unavailable.
    """
    row = row if isinstance(row, dict) else {}
    move = _num(row.get("move_pp"))
    recent = _num(row.get("recent_move_pp"))
    velocity = _num(row.get("move_velocity_pp_hr"))
    try:
        count = max(0, int(row.get("snapshots_n") or 0))
    except (TypeError, ValueError):
        count = 0
    if move is None and recent is None and count == 0:
        return '<div class="pm-muted">Line movement: waiting for saved market snapshots.</div>'
    parts = []
    if move is not None:
        direction = "toward this side" if move > 0 else "against this side" if move < 0 else "unchanged"
        parts.append(f'<div><small>Since first seen</small><b>{move:+.1f} pp</b><span>{direction}</span></div>')
    if recent is not None:
        parts.append(f'<div><small>Recent move</small><b>{recent:+.1f} pp</b><span>Since last saved quote</span></div>')
    if velocity is not None:
        parts.append(f'<div><small>Move speed</small><b>{velocity:+.1f} pp/hr</b><span>Recent market pace</span></div>')
    detail = esc(row.get("move") or "")
    count_txt = f'{count} saved snapshots' if count else 'Snapshot count unavailable'
    context = f'{detail} · {esc(count_txt)}' if detail else esc(count_txt)
    return (f'<div class="pm-line-move"><div class="pm-line-move-grid">{"".join(parts)}</div>'
            f'<small>{context}</small>'
            '<p>pp = percentage points in the market’s fair chance for this side; it is not a change in the player’s stat line.</p></div>')


def prices_html(row, sim_prob=None, compare=True):
    """Kalshi ask, Underdog line, and the best sportsbook price with edge.

    compare=False when the slider has left the posted line: those quotes
    belong to the original number, so edge and EV stay off the panel.
    """
    if not compare:
        sim_prob = None
    blocks = []
    # Net edge uses the sim only while it still belongs to this posted line.
    lead = kalshi_break_html(kalshi_view(row, sim_prob if compare else None), compare=compare)
    u = underdog_of(row)
    if u:
        line = u.get("line", u.get("point"))
        side = u.get("side") or ("Higher" if _side_over(row.get("side")) else "Lower")
        price = fmt_odds(u.get("price"))
        blocks.append(
            f'<div><small>Underdog</small><b>{esc(side)} {esc(fmt_line(line) or "—")}</b>'
            f'<span>{esc(price)}</span></div>'
        )
    book = str(row.get("book") or "Book")
    odds = fmt_odds(row.get("price")) or str(row.get("best odds") or "—")
    ev = _num(row.get("ev")) if compare else None
    ev_txt = "" if ev is None else f'<span class="{"up" if ev >= 0 else "down"}">{ev:+.1f}% EV</span>'
    implied = implied_prob(row.get("price"))
    edge = None
    if compare and sim_prob is not None and implied is not None:
        edge = sim_prob - implied * 100.0
    edge_txt = "" if edge is None else f'<span class="pm-edge-pill">{edge:+.1f} pts</span>'
    blocks.append(f'<div><small>{esc(book)}</small><b>{esc(odds)}</b>{edge_txt}{ev_txt}</div>')
    # Show every available quote for this exact line; never mix alternate lines.
    quotes = sportsbook_price_rows(row)
    shopping = ""
    if len(quotes) > 1:
        items = []
        best_price = quotes[0]["price"]
        for q in quotes:
            best_mark = '<em>BEST</em>' if q["price"] == best_price else ''
            items.append(
                f'<li><span>{esc(q["book"])}</span>'
                f'<b>{esc(fmt_odds(q["price"]))}</b>{best_mark}</li>'
            )
        shopping = (
            '<div class="pm-book-shop"><small>Compare books · same line</small>'
            f'<ul>{"".join(items)}</ul></div>'
        )
    note = "" if compare else (
        '<div class="pm-muted">Prices are for the posted line. '
        'Edge shows after a sim at the adjusted line.</div>')
    movement = line_movement_html(row)
    return (f'<section class="pm-block"><h3>Price vs sim</h3>'
            f'{lead}<div class="pm-prices">{"".join(blocks)}</div>{shopping}{note}{movement}</section>')


def grade_html(graded):
    parts = "".join(
        f'<li><span>{esc(p["label"])}</span><b>{p["score"]:.0f}</b><small>{esc(p["detail"])}</small></li>'
        for p in graded.get("parts") or []
    )
    if not parts:
        parts = "<li><span>Grade</span><b>—</b><small>Not enough to grade this matchup.</small></li>"
    g = graded.get("grade") or "F"
    return (
        f'<section class="pm-block"><h3>Matchup grade</h3>'
        f'<div class="pm-grade"><div class="pm-badge-lg {grade_class(g)}">{esc(g)}</div>'
        f'<div><b>{graded.get("score", 0):.0f}</b><span>/ 100</span></div></div>'
        f'<ul class="pm-parts">{parts}</ul></section>'
    )


def both_sides(row, grade=None):
    """(why it could hit, why it could miss): short facts already on the card, strongest first.

    Nothing here is a new number or feeds a pick. Both lists are empty when he's listed out.
    """
    row = row if isinstance(row, dict) else {}
    sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
    chance, need = final_chance(row), breakeven(row)[0]
    if sim.get("sat") or _row_flagged(row) or chance is None:
        return [], []
    hit, miss = [], []
    if need is not None:
        d = 1 if round(chance) == round(need) else 0      # never "54%, but needs 54%"
        if chance >= need + 1:
            hit.append(f"The app gives it {chance:.{d}f}%, and this price needs {need:.{d}f}%.")
        elif chance < need:
            miss.append(f"The app gives it {chance:.{d}f}%, but this price needs {need:.{d}f}%.")
    market = as_percent(row.get("prob_market") if row.get("prob_market") is not None else row.get("market_prob"))
    if market is not None and chance - market >= 3:
        miss.append(f"The books are less sure: they put it at {market:.0f}%.")
    elif market is not None and need is not None and market >= need:
        hit.append(f"The books' own number, {market:.0f}%, clears this price.")
    bar = need if need is not None else 50.0
    last, season = board_hit(row, "L10"), board_hit(row, "Season")
    for got, words, least in ((last, "the last", 8), (season, "", 15)):
        n = got.get("n") or 0
        if n < least or got.get("rate") is None:
            continue
        gap = got["rate"] * 100.0 - bar
        text = f"Hit in {got['hits']} of {words} {n}." if words else f"Hit in {got['hits']} of {n} this season."
        if gap >= 5:
            hit.append(text)
        elif gap <= -5:
            miss.append(text)
    tested = (row.get("sport"), row.get("side"))          # only the groups SIM_REVIEW.md measured
    if last.get("n") == 10 and last["hits"] >= 8 and tested in (("NBA", "Over"), ("NHL", "Under")):
        miss.append(f"Hot runs are already in the price: {tested[0]} {tested[1]}s that hit 8 or more of 10 "
                    "have lost money this season.")
    move = _num(row.get("move_pp"))
    if move is not None and abs(move) >= 2:
        (hit if move > 0 else miss).append(
            f"The odds have moved {'toward' if move > 0 else 'against'} it since the open ({abs(move):.0f} points).")
    if grade:
        rank = GRADE_RANK.get(grade, len(GRADES))
        if rank <= GRADE_RANK["A-"]:
            hit.append(f"The matchup grades {grade}.")
        elif rank >= GRADE_RANK["C-"]:
            miss.append(f"The matchup grades {grade}.")
    good, bad = _split_facts(row, bar)
    hit, miss = (hit + good)[:4], miss + bad
    import ui_panels
    state, lines = ui_panels.gate_explain(row, "Lineup")
    if state in ("fail", "caution", "pending"):
        text = str(lines[0]).strip() if lines else ""
        if text and not text.startswith("Early board"):
            from core import TEAM_MARKETS
            if row.get("market") not in TEAM_MARKETS:       # on a team bet it may be the other side's injury
                miss.insert(0, text.rstrip(".") + ".")
        else:
            miss = miss[:3] + ["Lineups aren't settled yet."]
    miss = miss[:4]
    if len(miss) < 2:
        miss.append(f"Even at {chance:.0f}%, it misses about {max(1, round((100 - chance) / 10))} times in 10.")
    return hit, miss


_SPLIT = re.compile(r"(Home|Away|vs [^·/]+?|without [^·/]+?) (\d+)/(\d+)")


def _split_facts(row, bar):
    """The biggest home/away, opponent or teammate-out sample on each side of the price, from the matchup check."""
    import ui_panels
    lines = ui_panels.gate_explain(row, "Matchup")[1]
    text = str(lines[0]).split("held back by")[0] if lines else ""
    good, bad = [], []
    for name, hits, n in _SPLIT.findall(text):
        hits, n = int(hits), int(n)
        gap = hits / n * 100.0 - bar if n >= 10 else 0
        if abs(gap) >= 5:
            where = {"Home": "at home", "Away": "on the road"}.get(name, name.replace("vs ", "against ", 1))
            (good if gap > 0 else bad).append((n, f"Hit in {hits} of {n} {where}."))
    return tuple([max(x)[1]] if x else [] for x in (good, bad))


def both_sides_html(row, grade=None):
    hit, miss = both_sides(row, grade)
    if not hit and not miss:
        return ""
    items = lambda xs: "".join(f"<li>{esc(x)}</li>" for x in xs)
    return ('<section class="pm-block pm-sides"><h3>Both sides</h3>'
            f'<h4 class="up">Why it could hit</h4><ul>{items(hit or ["Nothing on this card favors it at this price."])}</ul>'
            f'<h4 class="down">Why it could miss</h4><ul>{items(miss)}</ul></section>')


def gates_html(row):
    """Five gates. A tap opens the reason the engine stored for that gate."""
    import ui_panels
    gates = row.get("gates") if isinstance(row.get("gates"), dict) else {}
    order = ("Lineup", "Price", "Matchup", "Situation", "Risk")
    tone = {"pass": "ok", "fail": "no", "pending": "wait", "caution": "caution"}
    if not gates:
        checks = row.get("profile_checks")
        cells, passed = [], 0
        if isinstance(checks, list):
            for c in checks[:5]:
                if not isinstance(c, dict):
                    continue
                state = str(c.get("status") or "na")
                if state == "pass":
                    passed += 1
                cls = tone.get(state, "na")
                cells.append(
                    f'<div class="gate {cls}" title="{esc(c.get("detail") or "")}">'
                    f'<b>{esc(c.get("label") or "Check")}</b><span>{esc(state)}</span></div>'
                )
        return (
            f'<section class="pm-block"><h3>5-gate verdict</h3>'
            f'<div class="pm-gates">{"".join(cells)}</div>'
            f'<div class="pm-muted">{passed} passing on this card. The engine still decides PLAY.</div></section>'
        )
    gid = hashlib.sha1(row_id(row).encode()).hexdigest()[:10]
    inputs, tiles, panels = [], [], []
    passed = 0
    for name in order:
        status, lines = ui_panels.gate_explain(row, name)
        if status == "pass":
            passed += 1
        word = ui_panels.GATE_STATUS.get(status, "NO DATA")
        slug = name.lower()
        fid = f"g5-{gid}-{slug}"
        inputs.append(
            f'<input class="g5-in g5-pick-{slug}" type="radio" name="g5-{gid}" id="{fid}">')
        tiles.append(
            f'<label class="gate g5-tile g5-lab-{slug} {tone.get(status, "na")}" for="{fid}">'
            f'<b>{esc(name)}</b><span>{esc(word)}</span></label>')
        body = "".join(f"<p>{esc(line)}</p>" for line in lines)
        panels.append(
            f'<div class="g5-why g5-panel-{slug}"><div class="g5-why-h">{esc(name)}'
            f' · <span>{esc(word)}</span></div>{body}</div>')
    return (
        f'<section class="pm-block"><div class="hd"><h3>5-gate verdict</h3><b>{passed} / 5</b></div>'
        f'{gate_segs_html(row)}'
        f'<div class="pm-gates">{"".join(inputs)}{"".join(tiles)}{"".join(panels)}</div>'
        f'<div class="pm-muted">{passed} passing on this card. The engine still decides PLAY. '
        f'Tap a gate to see why.</div></section>'
    )


def research_head(row, line, window_hit, grade=None, bet_score=None, accuracy_html=""):
    badge, tone = status_badge(row)
    rate = window_hit or {}
    who = _player(row)
    when = str(row.get("time") or "").strip()
    sub = " · ".join(x for x in (_matchup(row), when) if x)
    hit = "" if not rate.get("n") else f"{rate['hits']}/{rate['n']}"
    avg = rate.get("avg")
    proj = _projection(row)
    import prop_lab
    score_html = prop_lab.betscore_badge_html(bet_score, compact=False)
    big = "" if not grade else (
        f'<div class="badge {grade_class(grade)}" title="Matchup grade">{esc(grade)}</div>')
    big = f'{big}{score_html}'
    posted = same_line(line, row.get("point"))
    odds = fmt_odds(row.get("price")) or str(row.get("best odds") or "")
    tone = hit_tone({"row": row, "hit": rate}) if hit and same_line(line, row.get("point")) else ""
    tiles = [("Hit rate", hit, tone),
             ("Average", "" if avg is None else f"{avg:.1f}", ""),
             ("Projected", "" if proj is None else f"{proj:g}", "")]
    if posted:
        tiles += [_ev_tile(_num(row.get("ev"))),
                  (book_name(row.get("book")) or "Price", odds, "gold")]
    return (
        f'<section class="pm-card pm-hero pm-rhead"><header>{_face_html(row)}'
        f'<div class="t"><h2>{esc(who)}</h2><div class="sub">{esc(sub)}</div></div>'
        f'<div class="pm-rhead-scores">{big}</div></header>'
        f'<div class="pm-line-read"><b>{esc(str(row.get("side") or "Over"))} {esc(fmt_line(line))}</b>'
        f' {esc(row.get("market") or "")}<span class="badge sm {tone}">{esc(badge)}</span></div>'
        f'{accuracy_html}{pills_html(row)}{stat_tiles(tiles)}</section>'
    )


def empty_html(title, body):
    return f'<div class="pm-empty"><b>{esc(title)}</b><span>{esc(body)}</span></div>'


def _lineup_people(names, limit=8):
    names = [str(n) for n in names or [] if str(n or "").strip()]
    if not names:
        return "—"
    if len(names) <= limit:
        return ", ".join(names)
    return ", ".join(names[:limit]) + f" +{len(names) - limit}"


def _lineup_tagged(rows):
    bits = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        status = str(row.get("status") or "").strip()
        bits.append(f"{name} ({status})" if status else name)
    return _lineup_people(bits, limit=6)


def lineup_panel_html(result):
    """Compact team-lineup drawer. Empty when there is nothing to show."""
    if not isinstance(result, dict):
        return ""
    games = [g for g in (result.get("games") or []) if isinstance(g, dict)]
    notice = str(result.get("notice") or "").strip()
    if not games:
        return note_html(notice) if notice else ""
    when = str(result.get("refreshed_label") or "").strip() or "just now"
    blocks = []
    for game in games[:12]:
        team_html = []
        for team in game.get("teams") or []:
            if not isinstance(team, dict):
                continue
            goalie = team.get("goalie") if isinstance(team.get("goalie"), dict) else None
            goalie_html = ""
            if goalie and (goalie.get("name") or goalie.get("status")):
                st = str(goalie.get("status") or "").strip()
                who = str(goalie.get("name") or "Goalie")
                tag = f"{who} · {st}" if st else who
                tone = "in" if st == "confirmed" else "q"
                goalie_html = f'<p class="{tone}"><span class="lbl">Goalie</span> {esc(tag)}</p>'
            team_html.append(
                f'<div class="pm-lineup-team"><b>{esc(team.get("name") or "Team")}</b>'
                f'<p class="in"><span class="lbl">Starters</span> {esc(_lineup_people(team.get("starters"), 5))}</p>'
                f'<p><span class="lbl">Active</span> {esc(_lineup_people(team.get("active")))}</p>'
                f'<p class="out"><span class="lbl">Out</span> {esc(_lineup_tagged(team.get("out")))}</p>'
                f'<p class="q"><span class="lbl">Questionable</span> {esc(_lineup_tagged(team.get("questionable")))}</p>'
                f'{goalie_html}</div>'
            )
        changes = [str(c) for c in (game.get("changes") or []) if str(c).strip()]
        change_html = (
            f'<div class="pm-lineup-chg">New · {esc("; ".join(changes))}</div>'
            if changes else '<div class="pm-lineup-chg quiet">No new scratches since the last check.</div>'
        )
        win = game.get("win") if isinstance(game.get("win"), dict) else None
        win_html = ""
        if win and win.get("home") is not None and win.get("away") is not None:
            win_html = (
                f'<div class="pm-lineup-win">Win · {esc(win.get("away_name") or "Away")} '
                f'{win["away"]:.0f}% · {esc(win.get("home_name") or "Home")} {win["home"]:.0f}%</div>'
            )
        note = str(game.get("note") or "").strip()
        note_html_bit = f'<div class="pm-lineup-win">{esc(note)}</div>' if note else ""
        blocks.append(
            f'<div class="pm-lineup-game"><div class="vs">{esc(game.get("label") or "Game")}'
            f' · {esc(game.get("sport") or "")}</div>'
            f'<div class="pm-lineup-teams">{"".join(team_html)}</div>'
            f'{win_html}{change_html}{note_html_bit}</div>'
        )
    notice_html = f'<div class="pm-lineup-win">{esc(notice)}</div>' if notice else ""
    return (
        f'<section class="pm-lineup"><div class="pm-lineup-top">'
        f'<b>Team lineup</b><span>Refreshed {esc(when)}</span></div>'
        f'{"".join(blocks)}{notice_html}</section>'
    )


def note_html(text):
    return f'<div class="pm-note">{esc(text)}</div>'


# ----- bet tracker -------------------------------------------------------

def _roi_stake(bet):
    """The stake that counts toward ROI: settled losses and priced wins.
    Pushes and voids risk nothing that counts (bankroll.py's rule too), and a
    win with no price has no known profit, so neither goes in the base."""
    bet = bet if isinstance(bet, dict) else {}
    result = str(bet.get("result") or "")
    stake = _num(bet.get("stake")) or 0.0
    if result == "loss" or (result == "win" and decimal_odds(bet.get("price")) is not None):
        return stake
    return 0.0


def bet_profit(bet):
    bet = bet if isinstance(bet, dict) else {}
    result = str(bet.get("result") or "")
    stake = _num(bet.get("stake")) or 0.0
    if result == "win":
        dec = decimal_odds(bet.get("price"))
        if dec is None:
            return 0.0
        return stake * (dec - 1.0)
    if result == "loss":
        return -stake
    return 0.0


def unit_profit(bet):
    """Flat 1 unit. A win without a usable price is left out (None), not a fake 0.

    Losses without a price are left out too, so a missing number cannot
    count on one side of the ledger only.
    """
    bet = bet if isinstance(bet, dict) else {}
    result = str(bet.get("result") or "")
    if result == "push":
        return 0.0
    if result not in ("win", "loss"):
        return None
    dec = decimal_odds(bet.get("price"))
    if dec is None:
        return None
    return (dec - 1.0) if result == "win" else -1.0


_LEAGUE_ORDER = ("NBA", "NHL", "NFL", "MLB", "NCAAB", "NCAAF")


def bet_league(bet):
    """League on the bet, or the single league shared by every leg."""
    if not isinstance(bet, dict):
        return ""
    # Legs first: a saved ticket carries its first leg's sport at the top, even
    # when the other legs are from another league.
    legs = bet.get("legs")
    sports = []
    for leg in legs if isinstance(legs, list) else ():
        if not isinstance(leg, dict):
            continue
        name = str(leg.get("sport") or "").strip()
        if name and name not in sports:
            sports.append(name)
    if sports:
        return sports[0] if len(sports) == 1 else ""
    return str(bet.get("sport") or bet.get("league") or "").strip()


def graded_league_options(bets):
    """All, then the supported leagues that actually appear, then any other."""
    seen = []
    for bet in bets or []:
        league = bet_league(bet)
        if league and league not in seen:
            seen.append(league)
    ordered = [league for league in _LEAGUE_ORDER if league in seen]
    rest = sorted(league for league in seen if league not in ordered)
    return ["All"] + ordered + rest


def filter_by_league(bets, league="All"):
    """Keep the book for one league. All returns every bet, order unchanged.

    A parlay that mixes leagues stays in All and drops out of a single-league view.
    """
    league = str(league or "All")
    out = []
    for bet in bets or []:
        if not isinstance(bet, dict):
            continue
        if league not in ("All", "") and bet_league(bet) != league:
            continue
        out.append(bet)
    return out


def _graded(bets):
    out = []
    for bet in bets or []:
        if isinstance(bet, dict) and bet.get("result") in ("win", "loss", "push", "void"):
            out.append(bet)
    return out


def streak_of(bets):
    """Current streak from the front of the list (newest first)."""
    kind = None
    n = 0
    for bet in bets or []:
        if not isinstance(bet, dict):
            continue
        result = bet.get("result")
        if result not in ("win", "loss"):
            if result in ("push", "void", None, ""):
                continue
            break
        if kind is None:
            kind = result
        if result != kind:
            break
        n += 1
    if not n:
        return "—"
    return f'{"W" if kind == "win" else "L"}{n}'


def _group(bets, key):
    groups = {}
    for bet in _graded(bets):
        if bet.get("result") not in ("win", "loss", "push"):
            continue
        name = str(bet.get(key) or "—") or "—"
        bucket = groups.setdefault(name, {"name": name, "w": 0, "l": 0, "p": 0, "profit": 0.0, "staked": 0.0})
        result = bet.get("result")
        bucket[{"win": "w", "loss": "l", "push": "p"}[result]] += 1
        bucket["profit"] += bet_profit(bet)
        bucket["staked"] += _roi_stake(bet)
    rows = list(groups.values())
    for row in rows:
        row["roi"] = (row["profit"] / row["staked"]) if row["staked"] else None
        row["n"] = row["w"] + row["l"] + row["p"]
    rows.sort(key=lambda r: r["profit"], reverse=True)
    return rows


def tracker_stats(bets, clv_avg=None):
    """Net profit, ROI, record, streak, and CLV, plus sport/market/side splits."""
    bets = [b for b in (bets or []) if isinstance(b, dict)]
    done = [b for b in _graded(bets) if b.get("result") in ("win", "loss", "push")]
    wins = sum(1 for b in done if b.get("result") == "win")
    losses = sum(1 for b in done if b.get("result") == "loss")
    pushes = sum(1 for b in done if b.get("result") == "push")
    profit = sum(bet_profit(b) for b in done)
    staked = sum(_roi_stake(b) for b in done)
    clv_vals = [_num(b.get("clv")) for b in done]
    clv_vals = [v for v in clv_vals if v is not None]
    if clv_avg is None and clv_vals:
        clv_avg = sum(clv_vals) / len(clv_vals)
    curve = []
    running = 0.0
    # Curve is oldest first so it reads left to right.
    for bet in reversed(done):
        running += bet_profit(bet)
        curve.append(running)
    units_known = [u for u in (unit_profit(b) for b in done) if u is not None]
    decided = wins + losses
    return {
        "n": len(bets),
        "open": sum(1 for b in bets if b.get("result") not in ("win", "loss", "push", "void")),
        "profit": profit,
        "units": sum(units_known) if units_known else 0.0,
        "roi": (profit / staked) if staked else None,
        "staked": staked,
        "record": f"{wins}-{losses}" + (f"-{pushes}" if pushes else ""),
        "win_pct": (wins / decided) if decided else None,
        "wins": wins,
        "losses": losses,
        "pushes": pushes,
        "streak": streak_of(bets),
        "clv": clv_avg,
        "clv_n": len(clv_vals),
        "by_sport": _group(done, "sport"),
        "by_market": _group(done, "market"),
        "by_side": _group(done, "side"),
        "curve": curve,
    }


def _money(n):
    """Sign before the dollar sign: +$49.19 and -$9.25, not $+49.19."""
    v = _num(n) or 0.0
    sign = "+" if v >= 0 else "-"
    amount = abs(v)
    if amount >= 100:
        return f"{sign}${amount:,.0f}"
    return f"{sign}${amount:,.2f}"


def _axis_money(value):
    """Dollar axis text. The zero baseline reads $0; the rest keep the sign."""
    v = _num(value) or 0.0
    if abs(v) < 0.005:
        return "$0"
    return _money(v)


def _profit_dense(curve):
    """Running profit with a point inserted wherever the line crosses zero."""
    pts = [(float(i), float(v)) for i, v in enumerate(curve)]
    dense = [pts[0]]
    for i in range(len(pts) - 1):
        x1, v1 = pts[i]
        x2, v2 = pts[i + 1]
        crosses = v1 != 0 and v2 != 0 and (v1 > 0) != (v2 > 0)
        if crosses:
            t = (0.0 - v1) / (v2 - v1)
            dense.append((x1 + (x2 - x1) * t, 0.0))
        dense.append(pts[i + 1])
    return dense


def _profit_runs(dense):
    """Split the dense line into above-zero and below-zero runs."""
    def side(v):
        if v > 0:
            return 1
        if v < 0:
            return -1
        return 0

    runs = []
    current = [dense[0]]
    prev = side(dense[0][1])
    for pt in dense[1:]:
        mark = side(pt[1])
        current.append(pt)
        if mark == 0:
            runs.append(current)
            current = [pt]
            prev = 0
        elif prev == 0:
            prev = mark
        elif mark != prev:
            runs.append(current)
            current = [pt]
            prev = mark
    if len(current) >= 2:
        runs.append(current)
    return runs


def profit_svg(curve):
    """Midnight Pop profit chart: dollar axis, bet numbers, fill, and callouts.

    Each bet is a hover/tap target. The callout sits in the SVG (hidden until
    hover or focus) and a <title> supplies the native tooltip.
    """
    vals = []
    for value in curve or []:
        n = _num(value)
        if n is None:
            return ""
        vals.append(n)
    if len(vals) < 2:
        return ""
    width, height = 360, 188
    left, right, top, bot = 72, 14, 18, 30
    lo, hi = min(vals + [0.0]), max(vals + [0.0])
    if hi - lo < 1:
        hi = lo + 1
    pad = (hi - lo) * 0.14
    lo -= pad
    hi += pad
    span = hi - lo
    plot_w = width - left - right
    plot_h = height - top - bot

    def x_of(i):
        return left + (i / (len(vals) - 1)) * plot_w

    def y_of(v):
        return top + (hi - v) / span * plot_h

    zero_y = y_of(0.0)
    emerald, coral, gold = "#10E8A0", "#FF5C7C", "#F5B731"
    ink, surface, fog, chalk = "#0B1020", "#131B2E", "#9BAAC2", "#F4F8FF"

    fills = []
    for run in _profit_runs(_profit_dense(vals)):
        nonzero = [v for _, v in run if abs(v) > 1e-9]
        if len(run) < 2 or not nonzero:
            continue
        color = emerald if sum(nonzero) >= 0 else coral
        cmds = [f"M {x_of(run[0][0]):.1f} {y_of(run[0][1]):.1f}"]
        for idx, val in run[1:]:
            cmds.append(f"L {x_of(idx):.1f} {y_of(val):.1f}")
        cmds.append(f"L {x_of(run[-1][0]):.1f} {zero_y:.1f}")
        cmds.append(f"L {x_of(run[0][0]):.1f} {zero_y:.1f} Z")
        fills.append(
            f'<path class="fill" d="{" ".join(cmds)}" fill="{color}" fill-opacity="0.20"/>'
        )

    lines = []
    for i in range(len(vals) - 1):
        v1, v2 = vals[i], vals[i + 1]
        crosses = v1 != 0 and v2 != 0 and (v1 > 0) != (v2 > 0)
        if not crosses:
            color = gold if v1 == 0 and v2 == 0 else (emerald if (v1 + v2) >= 0 else coral)
            lines.append(
                f'<line x1="{x_of(i):.1f}" y1="{y_of(v1):.1f}" x2="{x_of(i + 1):.1f}" y2="{y_of(v2):.1f}" '
                f'stroke="{color}" stroke-width="2.3" stroke-linecap="round"/>'
            )
            continue
        t = (0.0 - v1) / (v2 - v1)
        xm = x_of(i + t)
        c1 = emerald if v1 > 0 else coral
        c2 = emerald if v2 > 0 else coral
        lines.append(
            f'<line x1="{x_of(i):.1f}" y1="{y_of(v1):.1f}" x2="{xm:.1f}" y2="{zero_y:.1f}" '
            f'stroke="{c1}" stroke-width="2.3" stroke-linecap="round"/>'
        )
        lines.append(
            f'<line x1="{xm:.1f}" y1="{zero_y:.1f}" x2="{x_of(i + 1):.1f}" y2="{y_of(v2):.1f}" '
            f'stroke="{c2}" stroke-width="2.3" stroke-linecap="round"/>'
        )

    y_labels = []
    seen = set()
    for val in (max(vals), 0.0, min(vals)):
        text = _axis_money(val)
        if text in seen:
            continue
        seen.add(text)
        y_labels.append([y_of(val), text])
    y_labels.sort(key=lambda item: item[0])
    for i in range(1, len(y_labels)):
        if y_labels[i][0] - y_labels[i - 1][0] < 13:
            y_labels[i][0] = y_labels[i - 1][0] + 13
    for item in y_labels:
        item[0] = min(max(item[0], 12), height - 14)
    y_svg = "".join(
        f'<text class="ylab" x="{left - 8:.0f}" y="{y + 3:.1f}" text-anchor="end" '
        f'fill="{fog}" font-size="10">{esc(text)}</text>'
        for y, text in y_labels
    )

    n = len(vals)
    indexes = [0, n - 1]
    if n >= 5:
        indexes.insert(1, (n - 1) // 2)
    if n >= 9:
        indexes = [0, (n - 1) // 4, (n - 1) // 2, (3 * (n - 1)) // 4, n - 1]
    kept = []
    for i in indexes:
        xx = x_of(i)
        if kept and xx - kept[-1][0] < 26:
            if i == n - 1:
                while kept and xx - kept[-1][0] < 26:
                    kept.pop()
            else:
                continue
        kept.append((xx, i))
    x_svg = "".join(
        f'<text class="xlab" x="{xx:.1f}" y="{height - 9}" text-anchor="middle" '
        f'fill="{fog}" font-size="10">{i + 1}</text>'
        for xx, i in kept
    )

    bets = []
    for i, val in enumerate(vals):
        color = gold if abs(val) < 1e-9 else (emerald if val > 0 else coral)
        cx, cy = x_of(i), y_of(val)
        label = f"Bet {i + 1} · {_money(val)}"
        tw = min(6.5 * len(label) + 16, width - 8)
        th = 18
        tx = min(max(4.0, cx - tw / 2), width - tw - 4)
        ty = cy - th - 10
        if ty < 6:
            ty = min(cy + 12, height - th - 6)
        bets.append(
            f'<g class="bet" tabindex="0">'
            f'<title>{esc(label)}</title>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="13" fill="transparent"/>'
            f'<circle class="dot" cx="{cx:.1f}" cy="{cy:.1f}" r="3.4" fill="{ink}" '
            f'stroke="{color}" stroke-width="1.8"/>'
            f'<g class="call">'
            f'<rect x="{tx:.1f}" y="{ty:.1f}" width="{tw:.1f}" height="{th:.1f}" rx="7" '
            f'fill="{ink}" stroke="{color}" stroke-width="1"/>'
            f'<text x="{tx + tw / 2:.1f}" y="{ty + 12.5:.1f}" text-anchor="middle" '
            f'fill="{chalk}" font-size="10">{esc(label)}</text></g></g>'
        )

    aria = f"Profit by bet, ending at {_money(vals[-1])}"
    return (
        f'<div class="pm-profit">'
        f'<svg class="pm-spark" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(aria)}">'
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" '
        f'fill="{surface}" stroke="rgba(148,178,224,.28)"/>'
        f'{"".join(fills)}'
        f'<line class="zero" x1="{left}" x2="{width - right}" y1="{zero_y:.1f}" y2="{zero_y:.1f}" '
        f'stroke="{gold}" stroke-width="1.25" stroke-dasharray="3 3"/>'
        f'{"".join(lines)}{y_svg}{x_svg}{"".join(bets)}'
        f'</svg></div>'
    )


def _break_html(title, rows):
    if not rows:
        return ""
    body = []
    for row in rows[:8]:
        roi = "—" if row["roi"] is None else f'{row["roi"] * 100:+.0f}%'
        body.append(
            f'<div class="br"><span>{esc(row["name"])}</span>'
            f'<span>{row["w"]}-{row["l"]}</span>'
            f'<b class="{"up" if row["profit"] >= 0 else "down"}">{_money(row["profit"])}</b>'
            f'<span>{esc(roi)}</span></div>'
        )
    return f'<section class="pm-block"><h3>{esc(title)}</h3><div class="pm-break">{"".join(body)}</div></section>'


def tracker_html(stats):
    roi = "—" if stats["roi"] is None else f'{stats["roi"] * 100:+.1f}%'
    clv = "—" if stats["clv"] is None else f'{stats["clv"]:+.1f} pts'
    win = "—" if stats.get("win_pct") is None else f'{stats["win_pct"] * 100:.1f}%'
    units = stats.get("units") or 0.0
    tiles = [
        ("Net profit", _money(stats["profit"]), "up" if stats["profit"] >= 0 else "down"),
        ("Units", f"{units:+.2f}u", "up" if units >= 0 else "down"),
        ("ROI", roi, "up" if (stats["roi"] or 0) >= 0 else "down"),
        ("Record", stats["record"] or "0-0", ""),
        ("Win %", win, ""),
        ("Streak", stats["streak"], ""),
        ("CLV", clv, "up" if (stats["clv"] or 0) >= 0 else "down"),
    ]
    kpis = "".join(
        f'<div class="kpi {cls}"><small>{esc(lab)}</small><b>{esc(val)}</b></div>'
        for lab, val, cls in tiles
    )
    clv_note = "" if not stats["clv_n"] else f' · CLV on {stats["clv_n"]} graded'
    return (
        f'<div class="pm-kpis">{kpis}</div>'
        f'{profit_svg(stats["curve"])}'
        f'<div class="pm-muted">{stats["n"]} bets · {stats["open"]} open · '
        f'{stats["wins"]} wins, {stats["losses"]} losses{clv_note}</div>'
        f'{_break_html("By league", stats["by_sport"])}'
        f'{_break_html("By market", stats["by_market"])}'
        f'{_break_html("By side", stats["by_side"])}'
    )


def graded_list_html(bets, limit=16):
    """The graded bets behind the summary, newest first as the book is stored."""
    rows = [b for b in _graded(bets) if b.get("result") in ("win", "loss", "push", "void")]
    if not rows:
        return ""
    mark = {"win": "W", "loss": "L", "push": "P", "void": "V"}
    tone = {"win": "up", "loss": "down"}
    body = []
    for bet in rows[:limit]:
        result = str(bet.get("result") or "")
        who = esc(bet.get("selection") or bet.get("game") or "Bet")
        league = esc(bet_league(bet) or "—")
        desc = " ".join(
            part for part in (
                str(bet.get("side") or ""),
                fmt_line(bet.get("point")),
                str(bet.get("market") or ""),
            ) if part
        )
        body.append(
            f'<div class="br bet"><span>{who}</span>'
            f'<span>{league} {esc(desc)}</span>'
            f'<b class="{tone.get(result, "")}">{mark.get(result, "·")}</b>'
            f'<span>{_money(bet_profit(bet))}</span></div>'
        )
    more = "" if len(rows) <= limit else (
        f'<div class="pm-muted">Showing {limit} of {len(rows)} graded.</div>')
    return (f'<section class="pm-block"><h3>Graded bets</h3>'
            f'<div class="pm-break">{"".join(body)}</div>{more}</section>')


def as_bet(row, stake=10):
    """A tracked prop in the same shape as a props_bets row, still open."""
    row = row if isinstance(row, dict) else {}
    return {
        "sport": row.get("sport") or "",
        "market": row.get("market") or "",
        "selection": _player(row),
        "side": row.get("side") or "",
        "point": row.get("point"),
        "price": _int(row.get("price")) or -110,
        "stake": stake,
        "book": row.get("book") or "",
        "game": row.get("game") or "",
        "result": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": "track",
    }


# ----- sample slate (layout + offline demo) ------------------------------

_OPP = {
    "NBA": ["MIA", "PHI", "MIL", "DET", "CLE", "ORL", "ATL", "CHI", "TOR", "IND", "BKN", "SAC"],
    "NHL": ["TOR", "FLA", "VGK", "NYR", "BOS", "DAL", "CAR", "COL", "WPG", "MIN"],
    "NFL": ["BUF", "BAL", "DET", "SF", "PHI", "DAL", "MIA", "CIN", "GB", "LAC"],
    "MLB": ["SF", "SD", "ARI", "COL", "CHC", "ATL", "NYM", "PHI", "SEA", "NYY"],
}


def _build_games(rng, n, mean, sd, h2h, mate, mate_boost):
    games = []
    start = datetime(2025, 11, 2)
    for i in range(n):
        home = (i % 5) in (0, 1, 2)
        rest = (0, 1, 1, 2, 2, 3, 4)[i % 7]
        h2h_game = i % 6 == 0
        mate_off = i % 5 == 4
        mu = mean + (1.1 if home else -0.7)
        mu += -1.6 if rest == 0 else 0.4 if rest >= 2 else 0
        if mate_off:
            mu += mate_boost
        val = max(0, int(round(rng.gauss(mu, sd))))
        minutes = 28 + (i % 9) + (2 if home else 0) - (4 if rest == 0 else 0)
        games.append({
            "id": f"g{i}",
            "opp": h2h if h2h_game else rng.choice(_OPP["NBA"]),
            "value": val,
            "home": home,
            "rest": rest,
            "date": (start + timedelta(days=i * 2)).strftime("%Y-%m-%d"),
            "h2h": h2h_game,
            "mate_off": mate_off,
            "mate": mate,
            "season": 2025 if i < 4 else 2026,
            "minutes": minutes,
            "mates": {mate: (not mate_off)} if mate else {},
        })
    return games


def _sample_kalshi(spec, side):
    series = f"KX{spec['sport']}PROP"
    try:
        import kalshi_client
        for ticker, market, _kind in kalshi_client.SERIES.get(spec["sport"], []):
            if market == spec["market"]:
                series = ticker
                break
    except Exception:
        pass
    event = "".join(ch for ch in str(spec.get("event") or "GAME").upper() if ch.isalnum())[:16] or "GAME"
    player = "".join(ch for ch in str(spec.get("player") or "PLAYER").split()[-1].upper() if ch.isalnum())[:8]
    player_prop = spec["market"] not in ("Moneyline", "Spread", "Game Total", "Team Total")
    return {
        "action": "YES" if side == "Over" else "NO",
        "ask_cents": spec["kalshi"],
        "depth": 120,
        "ticker": f"{series}-{event}-{player}",
        "event_ticker": f"{series}-{event}",
        "yes_bid": max(0.01, spec["kalshi"] / 100.0 - 0.04),
        "fee_type": "quadratic",
        "fee_multiplier": 1,
        "rules_secondary": ("If a player is inactive, or active but never takes the court, "
                            "the market settles to a fair price.") if player_prop else "",
    }


def _spec_row(spec, games):
    price = spec["price"]
    dec = decimal_odds(price) or 1.91
    prob = spec["prob"]
    ev = round((prob / 100.0 * dec - 1) * 100, 1)
    side = spec.get("side") or "Over"
    line = spec["line"]
    last = games[-10:]
    marks = [is_hit(g["value"], line, side) for g in last]
    hits = sum(1 for m in marks if m)
    gates = {
        "Lineup": ("pass", "Active, usual minutes"),
        "Price": ("pass" if ev >= 2.5 else "fail", f"{ev:+.1f}% EV at {fmt_odds(price)}"),
        "Matchup": ("pass" if hits >= 6 else "fail", f"L10 {hits}/10"),
        "Situation": ("pass" if spec.get("rest", 1) else "fail",
                      "Rested" if spec.get("rest", 1) else "Back-to-back"),
        "Risk": ("pass", "No injury flag"),
    }
    if spec.get("cold"):
        gates["Matchup"] = ("fail", "Cold vs this defense")
        gates["Price"] = ("fail", "Price is short")
    return {
        "sport": spec["sport"],
        "event_id": spec["event"],
        "selection": spec["player"],
        "player/team": spec["player"],
        "team": spec["team"],
        "abbr": spec["abbr"],
        "game": spec["game"],
        "home_team": spec["home_team"],
        "away_team": spec["away_team"],
        "home": spec.get("home", True),
        "market": spec["market"],
        "side": side,
        "point": line,
        "price": price,
        "best odds": fmt_odds(price),
        "book": spec.get("book", "FanDuel"),
        "prob": prob,
        "ev": ev,
        "edge_pp": round(prob - (implied_prob(price) or 0) * 100, 1),
        "rest_days": spec.get("rest", 2),
        "rest": spec.get("rest", 2),
        "exp_min": spec.get("exp_min"),
        "teammate": spec.get("mate") or "",
        "_def_rank": spec["def_rank"],
        "_def_rank_of": spec.get("def_of", 30),
        "l10_marks": marks,
        "recent_rate": hits / 10,
        "recent_n": 10,
        "pm_games": games,
        "sim": {
            "prob": spec["sim"],
            "runs": 100000,
            "median": spec.get("median", round(sum(g["value"] for g in games[-10:]) / 10, 1)),
            "p10": spec.get("p10"),
            "p90": spec.get("p90"),
            "src": "full rosters",
        },
        "model": {"prob": spec.get("model", spec["sim"] - 1), "n": 40, "kind": "player"},
        "kalshi": _sample_kalshi(spec, side),
        "underdog": {"line": spec.get("ud_line", line), "side": "Higher" if side == "Over" else "Lower",
                     "price": spec.get("ud_price", price)},
        "gates": gates,
        "book_lines": [
            {"book": "FanDuel", "line": line, "price": price, "fair": prob - 2, "sharp": False},
            {"book": "DraftKings", "line": spec.get("dk_line", line), "price": spec.get("dk_price", price - 5 if price < 0 else price - 10),
             "fair": prob - 3, "sharp": False},
            {"book": "Underdog", "line": spec.get("ud_line", line), "price": spec.get("ud_price", price),
             "fair": prob - 3, "sharp": False},
        ],
        "prices": {"FanDuel": price, "DraftKings": spec.get("dk_price", price - 5 if price < 0 else price - 10)},
        "agreement": "High" if not spec.get("cold") else "Low",
        "spread_pp": 2.0 if not spec.get("cold") else 7.5,
        "form": {"opp": spec["opp"], "venue_lbl": "Home" if spec.get("home", True) else "Away"},
        "alerts": spec.get("alerts") or "",
        "verdict": "PLAY" if ev >= 2.5 and hits >= 6 and not spec.get("cold") else "NO",
    }


def sample_slate():
    """A full multi-league board with real-looking logs. Not live odds."""
    specs = [
        dict(sport="NBA", player="Jayson Tatum", team="Boston Celtics", abbr="BOS", opp="NYK",
             game="New York Knicks @ Boston Celtics", home_team="Boston Celtics",
             away_team="New York Knicks", home=True, event="pm-bos-nyk", market="Points",
             line=27.5, price=-115, prob=61, sim=63.4, model=62.0, def_rank=24, rest=2,
             exp_min=36, mate="Jaylen Brown", mean=30.4, sd=5.5, kalshi=54, median=29.0,
             p10=19, p90=41, book="FanDuel", dk_line=28.5, dk_price=-105),
        dict(sport="NBA", player="Jayson Tatum", team="Boston Celtics", abbr="BOS", opp="NYK",
             game="New York Knicks @ Boston Celtics", home_team="Boston Celtics",
             away_team="New York Knicks", home=True, event="pm-bos-nyk", market="Rebounds",
             line=8.5, price=-125, prob=58, sim=57.0, model=56.0, def_rank=18, rest=2,
             exp_min=36, mate="Jaylen Brown", mean=8.8, sd=2.4, kalshi=57, median=9,
             p10=5, p90=13, book="DraftKings"),
        dict(sport="NBA", player="Jaylen Brown", team="Boston Celtics", abbr="BOS", opp="NYK",
             game="New York Knicks @ Boston Celtics", home_team="Boston Celtics",
             away_team="New York Knicks", home=True, event="pm-bos-nyk", market="Points",
             line=22.5, price=-110, prob=55, sim=56.0, model=55.0, def_rank=24, rest=2,
             exp_min=34, mate="Jayson Tatum", mean=23.4, sd=5.0, kalshi=52, median=23,
             p10=14, p90=33, book="FanDuel"),
        dict(sport="NBA", player="Jaylen Brown", team="Boston Celtics", abbr="BOS", opp="NYK",
             game="New York Knicks @ Boston Celtics", home_team="Boston Celtics",
             away_team="New York Knicks", home=True, event="pm-bos-nyk", market="Rebounds",
             line=5.5, price=-120, prob=54, sim=53.0, model=54.0, def_rank=18, rest=2,
             exp_min=34, mate="Jayson Tatum", mean=5.8, sd=1.8, kalshi=51, median=6,
             p10=3, p90=9, book="DraftKings"),
        dict(sport="NBA", player="Jaylen Brown", team="Boston Celtics", abbr="BOS", opp="NYK",
             game="New York Knicks @ Boston Celtics", home_team="Boston Celtics",
             away_team="New York Knicks", home=True, event="pm-bos-nyk", market="Assists",
             line=3.5, price=-105, prob=52, sim=51.0, model=52.0, def_rank=16, rest=2,
             exp_min=34, mate="Jayson Tatum", mean=3.6, sd=1.4, kalshi=50, median=4,
             p10=1, p90=6, book="FanDuel"),
        dict(sport="NBA", player="Nikola Jokic", team="Denver Nuggets", abbr="DEN", opp="LAL",
             game="Los Angeles Lakers @ Denver Nuggets", home_team="Denver Nuggets",
             away_team="Los Angeles Lakers", home=True, event="pm-lal-den", market="Rebounds",
             line=12.5, price=-155, prob=64, sim=66.0, model=65.0, def_rank=26, rest=3,
             exp_min=35, mate="Jamal Murray", mean=13.4, sd=3.1, kalshi=61, median=13,
             p10=8, p90=18, book="FanDuel"),
        dict(sport="NBA", player="Giannis Antetokounmpo", team="Milwaukee Bucks", abbr="MIL", opp="PHI",
             game="Milwaukee Bucks @ Philadelphia 76ers", home_team="Philadelphia 76ers",
             away_team="Milwaukee Bucks", home=False, event="pm-mil-phi", market="Pts+Reb+Ast",
             line=46.5, price=125, prob=52, sim=54.0, model=53.0, def_rank=11, rest=1,
             exp_min=34, mate="Damian Lillard", mean=52.0, sd=6.0, kalshi=46, median=51,
             p10=33, p90=58, book="BetMGM"),
        dict(sport="NBA", player="Shai Gilgeous-Alexander", team="Oklahoma City Thunder", abbr="OKC",
             opp="MIN", game="Minnesota Timberwolves @ Oklahoma City Thunder",
             home_team="Oklahoma City Thunder", away_team="Minnesota Timberwolves", home=True,
             event="pm-min-okc", market="Points", line=31.5, price=-135, prob=57, sim=59.0,
             model=58.0, def_rank=8, rest=2, exp_min=34, mate="Jalen Williams", mean=31.8, sd=6.0,
             kalshi=58, median=32, p10=21, p90=43, book="FanDuel"),
        dict(sport="NHL", player="Connor McDavid", team="Edmonton Oilers", abbr="EDM", opp="CGY",
             game="Calgary Flames @ Edmonton Oilers", home_team="Edmonton Oilers",
             away_team="Calgary Flames", home=True, event="pm-cgy-edm", market="Points",
             line=1.5, price=-140, prob=66, sim=68.0, model=67.0, def_rank=27, rest=2,
             exp_min=22, mate="Leon Draisaitl", mean=1.7, sd=0.9, kalshi=60, median=2,
             p10=0, p90=3, book="FanDuel", def_of=32),
        dict(sport="NHL", player="Auston Matthews", team="Toronto Maple Leafs", abbr="TOR", opp="BOS",
             game="Toronto Maple Leafs @ Boston Bruins", home_team="Boston Bruins",
             away_team="Toronto Maple Leafs", home=False, event="pm-tor-bos", market="Shots on Goal",
             line=3.5, price=105, prob=48, sim=47.0, model=49.0, def_rank=3, rest=0,
             exp_min=20, mate="Mitch Marner", mean=4.2, sd=1.3, kalshi=52, median=4,
             p10=1, p90=6, book="DraftKings", def_of=32,
             alerts="😴 Back-to-back"),
        dict(sport="NFL", player="Travis Kelce", team="Kansas City Chiefs", abbr="KC", opp="BUF",
             game="Buffalo Bills @ Kansas City Chiefs", home_team="Kansas City Chiefs",
             away_team="Buffalo Bills", home=True, event="pm-buf-kc", market="Receptions",
             line=5.5, price=-118, prob=59, sim=60.0, model=58.5, def_rank=20, rest=7,
             exp_min=None, mate="Patrick Mahomes", mean=6.1, sd=2.2, kalshi=55, median=6,
             p10=3, p90=10, book="FanDuel", def_of=32),
        dict(sport="MLB", player="Shohei Ohtani", team="Los Angeles Dodgers", abbr="LAD", opp="SF",
             game="San Francisco Giants @ Los Angeles Dodgers", home_team="Los Angeles Dodgers",
             away_team="San Francisco Giants", home=True, event="pm-sf-lad", market="Hits",
             line=1.5, price=-125, prob=56, sim=57.5, model=55.0, def_rank=16, rest=1,
             exp_min=None, mate="Mookie Betts", mean=1.6, sd=1.0, kalshi=53, median=2,
             p10=0, p90=3, book="FanDuel"),
        dict(sport="NBA", player="RJ Barrett", team="Toronto Raptors", abbr="TOR", opp="BOS",
             game="Toronto Raptors @ Boston Celtics", home_team="Boston Celtics",
             away_team="Toronto Raptors", home=False, event="pm-tor-bos-nba", market="Points",
             line=19.5, price=140, prob=44, sim=43.0, model=45.0, def_rank=2, rest=0,
             exp_min=30, mate="Scottie Barnes", mean=16.4, sd=5.0, kalshi=49, median=16,
             p10=8, p90=26, book="BetMGM", cold=True, alerts="Questionable — ankle"),
        dict(sport="NHL", player="Joonas Korpisalo", team="Boston Bruins", abbr="BOS", opp="TOR",
             game="Toronto Maple Leafs @ Boston Bruins", home_team="Boston Bruins",
             away_team="Toronto Maple Leafs", home=True, event="pm-tor-bos-gk", market="Saves",
             line=24.5, price=115, prob=41, sim=39.0, model=40.0, def_rank=14, rest=2,
             exp_min=None, mate="", mean=29.0, sd=3.2, kalshi=48, median=29,
             p10=16, p90=30, book="FanDuel", def_of=32, alerts="Injured Reserve"),
    ]
    rows = []
    for i, spec in enumerate(specs):
        rng = random.Random(1100 + i * 17)
        games = _build_games(rng, 18, spec["mean"], spec["sd"], spec["opp"], spec["mate"],
                             1.5 if spec["market"] != "Points" else 2.4)
        # Retag opponents to the sport's pool, keeping head-to-head games.
        pool = _OPP.get(spec["sport"], _OPP["NBA"])
        for g in games:
            if not g["h2h"]:
                g["opp"] = pool[rng.randrange(len(pool))]
            else:
                g["opp"] = spec["opp"]
        # Push cold specs under the line more often so the grade separates.
        if spec.get("cold"):
            for g in games:
                if rng.random() < 0.72:
                    g["value"] = max(0, int(g["value"] * 0.72))
        rows.append(_spec_row(spec, games))
    _stamp_demo_signals(rows)
    return rows


def _stamp_demo_signals(rows):
    """Sample context so DEMO=1 shows the three live signals.

    Shapes match the board: NHL `probables` / `probable_status`, NBA `lineup`
    entries `{starter, active, did_not_play}`.
    """
    def pk(name):
        return _pkey(name)

    bos = {
        pk("Jayson Tatum"): {"starter": True, "active": True, "did_not_play": False},
        pk("Jaylen Brown"): {"starter": True, "active": True, "did_not_play": False},
        pk("Derrick White"): {"starter": True, "active": True, "did_not_play": False},
        pk("Jrue Holiday"): {"starter": True, "active": True, "did_not_play": False},
        pk("Al Horford"): {"starter": True, "active": True, "did_not_play": False},
    }
    den = {
        pk("Nikola Jokic"): {"starter": False, "active": True, "did_not_play": False},
        pk("Jamal Murray"): {"starter": True, "active": True, "did_not_play": False},
    }
    mil = {
        pk("Giannis Antetokounmpo"): {"starter": False, "active": False, "did_not_play": True},
        pk("Damian Lillard"): {"starter": True, "active": True, "did_not_play": False},
    }
    for row in rows:
        who = row.get("selection")
        if who == "Jayson Tatum":
            row["ctx"] = {"lineup": bos}
        elif who == "Nikola Jokic":
            row["ctx"] = {"lineup": den}
        elif who == "Giannis Antetokounmpo":
            row["ctx"] = {"lineup": mil}
            row["exp_min"] = None
            row["alerts"] = ""
            gates = dict(row.get("gates") or {})
            gates["Lineup"] = ("fail", "Inactive in confirmed lineup")
            row["gates"] = gates
        elif who == "Connor McDavid":
            row["ctx"] = {
                "probables": {"Edmonton Oilers": "Stuart Skinner", "Calgary Flames": "Dustin Wolf"},
                "probable_status": {"oilers": "probable", "flames": "confirmed"},
                "probable_ids": {
                    "oilers": {"id": "1", "name": "Stuart Skinner"},
                    "flames": {"id": "2", "name": "Dustin Wolf"},
                },
            }
        elif who == "Auston Matthews":
            row["ctx"] = {
                "probables": {"Toronto Maple Leafs": "Joseph Woll", "Boston Bruins": "Jeremy Swayman"},
                "probable_status": {"leafs": "confirmed", "bruins": "probable"},
                "probable_ids": {
                    "leafs": {"name": "Joseph Woll"},
                    "bruins": {"name": "Jeremy Swayman"},
                },
            }
        elif who == "Joonas Korpisalo":
            row["ctx"] = {
                "probables": {"Boston Bruins": "Joonas Korpisalo", "Toronto Maple Leafs": "Joseph Woll"},
                "probable_status": {"bruins": "confirmed", "leafs": "confirmed"},
                "goalies": [{
                    "name": "Joonas Korpisalo", "team": "Boston Bruins",
                    "status": "confirmed", "out": True, "inj": "Injured Reserve",
                }],
            }
            gates = dict(row.get("gates") or {})
            gates["Lineup"] = ("fail", "Listed Injured Reserve")
            row["gates"] = gates


def sample_bets():
    """A graded book so the tracker has profit, ROI, streak, and CLV."""
    book = [
        ("NBA", "Points", "Over", -115, 25, "win", 2.4),
        ("NBA", "Points", "Over", -110, 20, "win", 1.1),
        ("NHL", "Shots on Goal", "Over", 105, 15, "win", 3.0),
        ("NBA", "Rebounds", "Over", -140, 30, "loss", -1.2),
        ("NFL", "Receptions", "Over", -118, 20, "win", 0.8),
        ("MLB", "Hits", "Over", -125, 10, "loss", -0.4),
        ("NBA", "Pts+Reb+Ast", "Over", 120, 15, "win", 4.2),
        ("NHL", "Points", "Over", -140, 25, "loss", -2.0),
        ("NBA", "Points", "Under", -110, 20, "win", 1.5),
        ("NFL", "Receptions", "Over", -105, 20, "push", 0.0),
        ("MLB", "Hits", "Over", 115, 10, "loss", -3.1),
        ("NBA", "Rebounds", "Over", -130, 20, "win", 0.6),
    ]
    out = []
    now = datetime.now(timezone.utc)
    for i, (sport, market, side, price, stake, result, clv) in enumerate(book):
        out.append({
            "sport": sport, "market": market, "side": side, "price": price,
            "stake": stake, "result": result, "clv": clv, "book": "FanDuel",
            "selection": "Sample", "created_at": (now - timedelta(days=i)).isoformat(),
        })
    return out


CSS = """
.pm {color: #F4F8FF; font-family: "DM Sans", "Barlow", system-ui, sans-serif;
  font-variant-numeric: tabular-nums; border-top: none !important;}
.pm * {box-sizing: border-box;}
.pm h2, .pm h3, .pm-badge-lg, .badge, .kpi b {
  font-family: "Barlow Condensed", "Barlow", sans-serif;}
.pm-lineup {background: linear-gradient(180deg, #142038 0%, #0C1425 100%);
  border: 1px solid rgba(148,178,224,.22); border-radius: 18px; padding: 12px; margin: 0 0 10px;}
.pm-lineup-top {display: flex; justify-content: space-between; gap: 8px; align-items: baseline; flex-wrap: wrap;}
.pm-lineup-top b {color: #F4F8FF; font-size: 15px;}
.pm-lineup-top span {color: #9BAAC2; font-size: 12px;}
.pm-lineup-game {margin-top: 8px; padding-top: 8px; border-top: 1px solid rgba(148,178,224,.16);}
.pm-lineup-game .vs {color: #F4F8FF; font-weight: 700; font-size: 13px; margin-bottom: 6px;}
.pm-lineup-teams {display: grid; grid-template-columns: 1fr 1fr; gap: 8px;}
.pm-lineup-team {background: rgba(7,11,20,.45); border-radius: 12px; padding: 8px; min-width: 0;}
.pm-lineup-team b {display: block; color: #F4F8FF; font-size: 13px; margin-bottom: 4px;}
.pm-lineup-team p {margin: 0 0 4px; font-size: 12px; line-height: 1.35; color: #C5D2E6; overflow-wrap: anywhere;}
.pm-lineup-team .lbl {display: inline-block; min-width: 78px; color: #9BAAC2; font-weight: 700; font-size: 10px; letter-spacing: .04em; text-transform: uppercase;}
.pm-lineup-team .out {color: #FDA4AF;}.pm-lineup-team .q {color: #FFD166;}.pm-lineup-team .in {color: #4ADE80;}
.pm-lineup-chg {margin-top: 8px; font-size: 12.5px; color: #FFD166;}.pm-lineup-chg.quiet {color: #9BAAC2;}
.pm-lineup-win {color: #9BAAC2; font-size: 12px; margin-top: 4px;}
.st-key-pm_lineup_bar_explore button, .st-key-pm_lineup_bar_research button {min-height: 44px !important;}
@media (max-width: 640px) {.pm-lineup-teams {grid-template-columns: 1fr;}}
.pm-note {background: linear-gradient(180deg, #142038 0%, #0C1425 100%);
  border: 1px solid rgba(148,178,224,.22); border-radius: 14px;
  padding: 10px 12px; color: #9BAAC2; font-size: 13px; margin: 0 0 10px;}
.pm-empty {background: linear-gradient(180deg, #142038 0%, #0C1425 100%);
  border: 1px dashed rgba(148,178,224,.35); border-radius: 18px;
  padding: 18px 14px; color: #9BAAC2; display: flex; flex-direction: column; gap: 4px;}
.pm-empty b {color: #F4F8FF; font-weight: 600;}
.pm-card, .pm-block, .pm-chart, .kpi {
  background: linear-gradient(180deg, #142038 0%, #0C1425 100%);
  border: 1px solid rgba(148, 178, 224, 0.22);
  border-radius: 18px;
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.05);}
.pm-card {padding: 12px 12px 10px; margin: 0 0 8px; min-width: 0;}
.pm-card header {display: flex; justify-content: space-between; gap: 8px; align-items: flex-start;}
.pm-card .who {min-width: 0;}
.pm-card .name {font-weight: 700; font-size: 16px; letter-spacing: -.01em; color: #F4F8FF;
  overflow-wrap: anywhere;}
.pm-card .sub, .pm-head .sub {color: #9BAAC2; font-size: 12.5px; margin-top: 2px; overflow-wrap: anywhere;}
.pm-star {color: #FFD166; margin-left: 4px;}
.badge, .pm-badge-lg {flex: 0 0 auto; text-align: center; font-weight: 800;
  border-radius: 10px; border: 1px solid transparent; letter-spacing: .02em;}
.badge {min-width: 36px; font-size: 14px; padding: 4px 7px;}
.pm-badge-lg {min-width: 64px; min-height: 64px; width: auto !important; height: auto !important;
  font-size: 32px; line-height: 1; padding: 8px 10px; border-radius: 14px;
  display: inline-flex; align-items: center; justify-content: center;}
.badge.sm {font-size: 12px; font-weight: 700;}
.badge.ga, .pm-badge-lg.ga {background: rgba(16,232,160,.16); color: #4ADE80;
  border-color: rgba(16,232,160,.52); box-shadow: 0 0 14px rgba(16,232,160,.22);}
.badge.gb, .pm-badge-lg.gb {background: rgba(56,189,248,.14); color: #7DD3FC;
  border-color: rgba(56,189,248,.45); box-shadow: 0 0 12px rgba(56,189,248,.18);}
.badge.gc, .pm-badge-lg.gc {background: rgba(255,184,48,.16); color: #FFD166;
  border-color: rgba(255,184,48,.50); box-shadow: 0 0 12px rgba(255,184,48,.18);}
.badge.gd, .pm-badge-lg.gd {background: rgba(251,146,60,.15); color: #FDBA74;
  border-color: rgba(251,146,60,.45);}
.badge.gf, .pm-badge-lg.gf {background: rgba(255,77,106,.16); color: #FDA4AF;
  border-color: rgba(255,77,106,.48); box-shadow: 0 0 12px rgba(255,77,106,.18);}
.badge.ok {background: rgba(16,232,160,.16); color: #4ADE80; border-color: rgba(16,232,160,.45);}
.badge.warn {background: rgba(255,184,48,.16); color: #FFD166; border-color: rgba(255,184,48,.45);}
.badge.bad {background: rgba(255,77,106,.16); color: #FDA4AF; border-color: rgba(255,77,106,.45);}
.pm .edge, .pm-edge-pill {height: auto !important; overflow: visible !important; margin-top: 0 !important;
  display: inline-flex !important; align-items: center; width: auto !important;
  padding: 1px 7px; border-radius: 999px; background: rgba(255,184,48,.16); color: #FFD166 !important;
  border: 1px solid rgba(255,184,48,.45); font-size: 11px; font-weight: 700; line-height: 1.35;}
.pm .kx, .pm-kx-pill {display: inline-flex !important; align-items: center; width: auto !important;
  max-width: 100%; height: auto !important; margin: 0 !important; padding: 1px 7px !important;
  border-radius: 999px; background: rgba(56,189,248,.14) !important; color: #7DD3FC !important;
  border: 1px solid rgba(56,189,248,.45) !important; font-size: 11px; font-weight: 700; line-height: 1.35;
  white-space: nowrap; box-shadow: none !important; font-variant-numeric: tabular-nums;}
.pm-pills {display: flex; flex-wrap: wrap; gap: 4px; margin: 6px 0 0; min-width: 0; max-width: 100%;}
.pm-pill {display: inline-flex; align-items: center; max-width: 100%; width: auto;
  padding: 1px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; line-height: 1.35;
  white-space: nowrap; letter-spacing: .01em; border: 1px solid transparent;
  font-variant-numeric: tabular-nums;}
.pm-pill.go {background: rgba(16,232,160,.16); color: #4ADE80; border-color: rgba(16,232,160,.45);}
.pm-pill.cy {background: rgba(56,189,248,.14); color: #7DD3FC; border-color: rgba(56,189,248,.45);}
.pm-pill.no {background: rgba(255,77,106,.16); color: #FDA4AF; border-color: rgba(255,77,106,.45);}
.pm-kx-break {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin: 0 0 8px;}
.pm-kx-break div {background: rgba(7,11,20,.45); border-radius: 10px; padding: 8px 6px; min-width: 0;}
.pm-kx-break small {display: block; color: #9BAAC2; font-size: 11px; line-height: 1.3; overflow-wrap: anywhere;}
.pm-kx-break b {font-size: 16px; display: block; color: #F4F8FF; font-variant-numeric: tabular-nums;
  white-space: nowrap;}
.pm-kx-break .up {color: #4ADE80;}
.pm-kx-break .down {color: #FDA4AF;}
.pm-kx-entry, .pm-kx-walk {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; margin: 0 0 8px;}
.pm-kx-walk {grid-template-columns: repeat(3, minmax(0, 1fr));}
.pm-kx-entry div, .pm-kx-walk div {background: rgba(7,11,20,.45); border-radius: 10px; padding: 8px 6px; min-width: 0;}
.pm-kx-entry small, .pm-kx-walk small {display: block; color: #9BAAC2; font-size: 11px;}
.pm-kx-entry b, .pm-kx-walk b {display: block; color: #F4F8FF; font-variant-numeric: tabular-nums;}
.pm-kx-entry span, .pm-kx-entry p, .pm-kx-settle, .pm-kx-open small {color: #9BAAC2; font-size: 12px; line-height: 1.35;}
.pm-kx-settle {margin: 0 0 8px; padding: 6px 8px; border-radius: 8px; background: rgba(255,184,48,.12); color: #FFD166;}
.pm-kx-open {display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 0 0 8px;}
.pm-kx-open a {display: inline-flex; align-items: center; min-height: 44px; color: #7DD3FC; font-weight: 700; text-decoration: none;}
.pm-kx-scan ul {margin: 0; padding-left: 18px;}
.pm-kx-scan li {margin: 0 0 4px; color: #F4F8FF; font-size: 13px;}
.pm-card .mkt {margin-top: 8px; font-size: 13.5px; color: #F4F8FF; display: flex; flex-wrap: wrap;
  gap: 6px; align-items: center;}
.pm-card .mkt b {font-size: 16px; color: #F4F8FF;}
.pm-card .side {color: #9BAAC2; text-transform: uppercase; font-size: 11px; letter-spacing: .04em;}
.pm-card .odds {margin-left: auto; font-weight: 700; color: #FFD166;}
.pm-card .book {color: #9BAAC2; font-size: 12px;}
.pm-card .strip {display: flex; align-items: center; gap: 8px; margin-top: 8px; min-width: 0;}
.pm-card .strip b {font-size: 15px; color: #F4F8FF;}
.pm-card .strip span {color: #9BAAC2; font-size: 12px;}
.pm-dots {display: inline-flex; gap: 3px; flex-wrap: nowrap;}
.pm-dots i {width: 9px; height: 9px; border-radius: 50%; display: inline-block;}
.pm-dots i.hit, .pm-legend i.hit {background: #10E8A0; box-shadow: 0 0 6px rgba(16,232,160,.55);}
.pm-dots i.miss, .pm-legend i.miss {background: #FF4D6A; box-shadow: 0 0 6px rgba(255,77,106,.45);}
.pm-dots i.push, .pm-legend i.push {background: #64748B;}
.pm-card .nums {display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center;
  margin-top: 8px; font-size: 12.5px; color: #9BAAC2;}
.pm-card .nums .up, .up {color: #4ADE80;}
.pm-card .nums .down, .down {color: #FDA4AF;}
.pm-head {display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; margin-bottom: 6px;}
.pm-head h2 {margin: 0; font-size: 26px; line-height: 1.1; letter-spacing: -.02em; overflow-wrap: anywhere;}
.pm-head .kicker {color: #4ADE80; font-size: 11px; letter-spacing: .08em; text-transform: uppercase; font-weight: 700;}
.pm-line-read {display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; margin: 4px 0 8px; color: #F4F8FF;}
.pm-line-read b {font-size: 18px; color: #F4F8FF;}
.pm-line-read span {color: #9BAAC2; font-size: 13px;}
.pm-chart {padding: 10px 10px 8px; margin: 8px 0;}
.pm-sum {display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: baseline; font-size: 13px; color: #9BAAC2; margin-bottom: 4px;}
.pm-sum b {font-size: 18px; color: #F4F8FF;}
.pm-sum .ln {color: #FFD166;}
.pm-chart svg {width: 100%; height: auto; display: block;}
.pm-chart text.v {fill: #e8eef7; font-size: 9px; font-family: "DM Sans", system-ui, sans-serif;}
.pm-chart text.o {fill: #93a0b5; font-size: 8px; font-family: "DM Sans", system-ui, sans-serif;}
.pm-chart text.d {fill: #64748b; font-size: 7px; font-family: "DM Sans", system-ui, sans-serif;}
.pm-chart .axis {stroke: rgba(148,163,184,.25); stroke-width: 1;}
.pm-chart .prop {stroke: #f5b942; stroke-width: 1.4; stroke-dasharray: 4 3;}
.pm-legend {display: flex; gap: 8px; align-items: center; color: #93a0b5; font-size: 11px; margin-top: 4px;}
.pm-legend i {width: 8px; height: 8px; border-radius: 2px; display: inline-block;}
.pm-legend i.prop {background: transparent; border-top: 2px dashed #f5b942; width: 14px; height: 0; border-radius: 0;}
.pm-block {padding: 12px; margin: 8px 0;}
.pm-block h3 {margin: 0 0 8px; font-size: 13px; letter-spacing: .06em; text-transform: uppercase; color: #9BAAC2; font-weight: 700;}
.pm-grade {display: flex; align-items: center; gap: 12px; margin-bottom: 8px;}
.pm-grade b {font-size: 22px; color: #F4F8FF;}
.pm-grade span {color: #9BAAC2;}
.pm-parts {list-style: none; margin: 0; padding: 0;}
.pm-parts li {display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 8px;
  padding: 6px 0; border-top: 1px solid rgba(148,163,184,.16); font-size: 13px;}
.pm-parts small {grid-column: 1 / -1; color: #6B7C96;}
.pm-metrics, .pm-prices {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px;}
.pm-metrics div, .pm-prices div {background: rgba(7,11,20,.45); border-radius: 10px; padding: 8px; min-width: 0;}
.pm-metrics small, .pm-prices small {display: block; color: #9BAAC2; font-size: 11px;}
.pm-metrics b, .pm-prices b {font-size: 16px; display: block; overflow-wrap: anywhere; color: #F4F8FF;}
.pm-prices span {display: block; font-size: 12px;}
.pm-book-shop {margin-top: 9px; padding: 9px 10px; border-radius: 10px; background: rgba(7,11,20,.34);}
.pm-book-shop > small {display: block; color: #9BAAC2; font-size: 11px; margin-bottom: 5px;}
.pm-book-shop ul {list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 12px;}
.pm-book-shop li {display: flex; align-items: center; gap: 6px; min-width: 0; font-size: 12px; padding: 3px 0;}
.pm-book-shop li span {overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #D6E0EF;}
.pm-book-shop li b {order: 2; margin-left: auto; font-size: 12px; color: #F4F8FF;}
.pm-book-shop li em {font-style: normal; font-size: 9px; font-weight: 800; color: #2FD17C;}
.pm-line-move {margin-top: 10px; padding: 9px 10px; border-radius: 10px; background: rgba(7,11,20,.34);}
.pm-line-move-grid {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px;}
.pm-line-move-grid div {min-width: 0;}
.pm-line-move-grid small, .pm-line-move > small {display: block; color: #9BAAC2; font-size: 10px;}
.pm-line-move-grid b {display: block; color: #F4F8FF; font-size: 14px; overflow-wrap: anywhere;}
.pm-line-move-grid span {display: block; color: #9BAAC2; font-size: 10px;}
.pm-line-move p {margin: 5px 0 0; color: #8292AA; font-size: 10px;}
.pm-band {position: relative; height: 10px; margin: 12px 8px 22px; background: #161f30; border-radius: 99px;}
.pm-band i {position: absolute; top: -3px; width: 2px; height: 16px; background: #f5b942;}
.pm-band b {position: absolute; top: -2px; width: 8px; height: 14px; margin-left: -4px; border-radius: 2px; background: #e8eef7;}
.pm-band span {position: absolute; top: 14px; font-size: 11px; color: #93a0b5;}
.pm-band span:last-child {right: 0;}
.pm-muted {color: #6B7C96; font-size: 12px; margin-top: 6px;}
.pm-gates {display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 6px; position: relative;}
.pm-gates .g5-in {position: absolute; opacity: 0; width: 0; height: 0; pointer-events: none;}
.gate {background: rgba(7,11,20,.45); border-radius: 10px; padding: 8px 4px; text-align: center; min-width: 0;
  min-height: 44px; display: flex; flex-direction: column; align-items: center; justify-content: center; cursor: pointer;}
.gate b {display: block; font-size: 11px; font-weight: 700;}
.gate span {font-size: 10px; text-transform: uppercase; letter-spacing: .04em; color: #9BAAC2;}
.gate.ok b {color: #4ADE80;} .gate.no b {color: #FDA4AF;} .gate.wait b, .gate.caution b {color: #FFD166;}
.pm-gates .g5-why {display: none; grid-column: 1 / -1; text-align: left; background: rgba(7,11,20,.65);
  border-radius: 12px; padding: 10px 12px;}
.pm-gates .g5-why p {margin: 0 0 6px; font-size: 13px; line-height: 1.4; color: #F4F8FF;}
.pm-gates .g5-why-h {font-weight: 800; margin-bottom: 6px;}
.g5-pick-lineup:checked ~ .g5-lab-lineup,
.g5-pick-price:checked ~ .g5-lab-price,
.g5-pick-matchup:checked ~ .g5-lab-matchup,
.g5-pick-situation:checked ~ .g5-lab-situation,
.g5-pick-risk:checked ~ .g5-lab-risk {box-shadow: inset 0 0 0 2px currentColor;}
.g5-pick-lineup:checked ~ .g5-panel-lineup,
.g5-pick-price:checked ~ .g5-panel-price,
.g5-pick-matchup:checked ~ .g5-panel-matchup,
.g5-pick-situation:checked ~ .g5-panel-situation,
.g5-pick-risk:checked ~ .g5-panel-risk {display: block;}
.pm-kpis {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 4px 0 8px;}
.kpi {padding: 10px 12px; min-width: 0;}
.kpi small {display: block; color: #9BAAC2; font-size: 11px; letter-spacing: .04em; text-transform: uppercase;}
.kpi b {font-size: 22px; letter-spacing: -.02em; color: #F4F8FF;}
.kpi.up b {color: #4ADE80;} .kpi.down b {color: #FDA4AF;}
.pm-spark, .pm-profit svg {width: 100%; height: auto; display: block; margin: 4px 0 8px;}
.pm-profit {margin: 2px 0 8px; min-width: 0;}
.pm-profit svg {overflow: visible;}
.pm-profit text {font-family: "DM Sans", system-ui, sans-serif;}
.pm-profit .call {opacity: 0; pointer-events: none;}
.pm-profit .bet {cursor: pointer; outline: none;}
.pm-profit .bet:hover .call,
.pm-profit .bet:focus .call,
.pm-profit .bet:focus-visible .call {opacity: 1;}
.pm-back-title {color: #F4F8FF; font-weight: 700; font-size: 14px; line-height: 1.25;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0;}
.pm-break {display: flex; flex-direction: column;}
.br {display: grid; grid-template-columns: minmax(0, 1.4fr) auto auto auto; gap: 8px; align-items: center;
  padding: 7px 0; border-top: 1px solid rgba(148,163,184,.16); font-size: 13px;}
.br.bet {grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.4fr) auto auto;}
.br span:first-child {overflow: hidden; text-overflow: ellipsis; white-space: nowrap;}

@media (max-width: 520px) {
  .pm-line-move-grid {grid-template-columns: repeat(2, minmax(0, 1fr));}
  .pm-book-shop ul {grid-template-columns: minmax(0, 1fr);}
}
@media (max-width: 420px) {
  .br.bet {grid-template-columns: minmax(0, 1fr) auto auto;}
  .br.bet span:nth-child(2) {grid-column: 1 / -1; order: 2; white-space: normal; color: #9BAAC2;}
}
@media (min-width: 800px) {
  .pm-kpis {grid-template-columns: repeat(4, minmax(0, 1fr));}
}
.st-key-pm_trk_bar [data-testid="stButtonGroup"] > div,
.st-key-pm_trk_league [data-testid="stButtonGroup"] > div,
.st-key-graded_league_bar [data-testid="stButtonGroup"] > div,
.st-key-pms_simstat [data-testid="stButtonGroup"] > div,
[class*="_simstat"] [data-testid="stButtonGroup"] > div {
  flex-wrap: wrap !important; gap: 6px !important;
}
@media (max-width: 700px) {
  [class*="st-key-pm_grid_"] [data-testid="stHorizontalBlock"] {flex-direction: column !important;}
  [class*="st-key-pm_grid_"] [data-testid="stColumn"] {width: 100% !important; flex: 1 1 100% !important; min-width: 0 !important;}
  [class*="st-key-pm_grid_"] [class*="st-key-btnrow"] [data-testid="stHorizontalBlock"] {flex-direction: row !important;}
  [class*="st-key-pm_grid_"] [class*="st-key-btnrow"] [data-testid="stColumn"] {
    width: auto !important; flex: 0 0 auto !important; min-width: 0 !important;}
  .st-key-pm_split [data-testid="stHorizontalBlock"] {flex-direction: column !important;}
  .st-key-pm_split [data-testid="stColumn"] {width: 100% !important; flex: 1 1 auto !important; min-width: 0 !important;}
  .pm-metrics, .pm-prices {grid-template-columns: repeat(3, minmax(0, 1fr)) !important; gap: 6px !important;}
  .pm-kx-break, .pm-kx-entry, .pm-kx-walk {grid-template-columns: repeat(2, minmax(0, 1fr)) !important;}
  .pm-metrics div, .pm-prices div {padding: 8px 6px;}
  .pm-metrics b, .pm-prices b {font-size: 15px;}
  .pm-gates {grid-template-columns: repeat(3, minmax(0, 1fr));}
  .pm-head h2 {font-size: 22px;}
  .pm-kpis .kpi:last-child:nth-child(odd) {grid-column: 1 / -1;}
}
[data-testid="stMain"]:has(.pm) [data-testid="stButtonGroup"] > div {
  flex-wrap: wrap !important; overflow: visible !important;
  mask-image: none !important; -webkit-mask-image: none !important; gap: 6px !important;}
[data-testid="stMain"]:has(.pm) .block-container {max-width: 1080px;}
.st-key-pm_filters [data-testid="stWidgetLabel"] {padding: 0 !important; margin: 0 !important;}
.st-key-pm_filters [data-testid="stWidgetLabel"] p {font-size: 12px !important; color: #9BAAC2 !important; margin: 0 !important;}
.st-key-pm_filters [data-testid="stElementContainer"] {margin-bottom: -6px;}
[data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stHorizontalBlock"] {
  flex-direction: row !important; flex-wrap: nowrap !important; gap: 8px !important;
  align-items: center !important; justify-content: flex-start !important;
  width: max-content !important; max-width: 100% !important;}
[data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stColumn"] {
  flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; max-width: none !important;}
[data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stColumn"]:first-child {
  flex: 0 0 auto !important; width: auto !important; min-width: 44px !important; max-width: 52px !important;}
[data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) button {
  min-height: 44px !important; white-space: nowrap !important; width: auto !important;
  padding-left: 12px !important; padding-right: 12px !important;}
[data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stColumn"]:first-child button {
  min-width: 44px !important; min-height: 44px !important; padding-left: 0 !important; padding-right: 0 !important;}
[class*="st-key-pm_grid_"] [class*="st-key-btnrow"] {margin-top: -4px; margin-bottom: 8px;}
/* The layout wrapper around the bar is only as tall as the bar, so sticky
   would scroll away with it. Drop that box and stick the bar in the page column. */
[data-testid="stLayoutWrapper"]:has(.st-key-pm_backbar) {display: contents;}
.st-key-pm_backbar {
  position: sticky; top: 2.75rem; z-index: 40;
  background: #0B1020; border: 1px solid rgba(148, 178, 224, 0.28);
  border-radius: 14px; padding: 4px 8px 4px 4px; margin: 0 0 10px;
  box-shadow: 0 10px 24px rgba(0, 0, 0, 0.45);}
.st-key-pm_backbar [data-testid="stHorizontalBlock"] {
  flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important;
  gap: 6px !important; width: 100% !important;}
.st-key-pm_backbar [data-testid="stColumn"] {min-width: 0 !important; width: auto !important;}
.st-key-pm_backbar [data-testid="stColumn"]:first-child {
  flex: 0 0 auto !important; width: auto !important; max-width: 46% !important;}
.st-key-pm_backbar [data-testid="stColumn"]:last-child {flex: 1 1 auto !important;}
.st-key-pm_backbar [data-testid="stElementContainer"] {margin-bottom: 0 !important;}
.st-key-pm_backbar button {
  min-height: 36px !important; white-space: nowrap !important; width: auto !important;
  padding: 2px 10px !important;}
@media (min-width: 801px) {
  .st-key-pm_backbar {top: 4rem;}
}
.st-key-pm_filterbar [data-testid="stHorizontalBlock"] {
  flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important;
  gap: 8px !important; width: 100% !important;}
.st-key-pm_filterbar [data-testid="stColumn"] {min-width: 0 !important;}
.st-key-pm_filterbar [data-testid="stColumn"]:first-child {
  flex: 1 1 auto !important; width: auto !important;}
.st-key-pm_filterbar [data-testid="stColumn"]:last-child {
  flex: 0 0 auto !important; width: auto !important; min-width: 112px !important; max-width: 150px !important;}
.st-key-pm_filterbar [data-testid="stPopover"] button,
.st-key-pm_filterbar button[data-testid="stPopoverButton"] {
  min-height: 40px !important; white-space: nowrap !important; width: 100% !important;
  padding-left: 10px !important; padding-right: 10px !important;}
.st-key-pm_chips {margin: 2px 0 6px;}
.st-key-pm_chips [data-testid="stButtonGroup"] > div,
.st-key-pm_chips [data-baseweb="button-group"] {
  flex-wrap: wrap !important; gap: 6px !important; overflow: visible !important;
  mask-image: none !important; -webkit-mask-image: none !important;}
.st-key-pm_chips button {
  min-height: 36px !important; white-space: nowrap !important; width: auto !important;}
/* The filter popover is portaled to the page body, outside the main scroller. */
[data-testid="stPopoverBody"] {
  max-width: calc(100vw - 16px) !important;
  max-height: min(78vh, 640px) !important;
  overflow: auto !important;
  box-sizing: border-box !important;}
[data-testid="stPopoverBody"] [data-testid="stButtonGroup"],
[data-testid="stPopoverBody"] [data-testid="stButtonGroup"] > div,
[data-testid="stPopoverBody"] [data-baseweb="button-group"] {
  flex-wrap: wrap !important; width: 100% !important; max-width: 100% !important;
  overflow: visible !important; mask-image: none !important; -webkit-mask-image: none !important;
  gap: 6px !important;}
[data-testid="stPopoverBody"] [data-testid="stVerticalBlock"] {padding-bottom: 8px;}
/* Under half the screen, so it fits above or below the button and its first row is never cut off. */
html body [data-testid="stPopoverBody"]:has(.st-key-pm_chips) {max-height: min(640px, 44dvh) !important; overflow-y: auto !important;}
@media (max-width: 800px) {
  .pm-head {margin-bottom: 10px;}
  .pm-note {padding: 8px 10px; margin: 0 0 6px;}
}
.st-key-pm_narrow_sync, .st-key-pm_scroll {
  position: fixed !important; width: 1px !important; height: 1px !important;
  margin: 0 !important; padding: 0 !important; overflow: hidden !important;
  opacity: 0 !important; clip: rect(0 0 0 0) !important; white-space: nowrap !important;}
[data-testid="stMain"]:has(.pm) [data-testid="stVerticalBlock"],
[data-testid="stMain"]:has(.pm) [data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stMain"]:has(.pm) .block-container {overflow: visible;}
.st-key-btnrow_pm_research [data-testid="stHorizontalBlock"] {
  flex-direction: row !important; flex-wrap: nowrap !important; gap: 6px !important;}
.st-key-btnrow_pm_research [data-testid="stColumn"] {
  flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;}
.st-key-btnrow_pm_research button {
  padding: 0 10px !important; min-height: 40px !important; width: auto !important; white-space: nowrap !important;}
.st-key-btnrow_pm_research button p {
  font-size: 13px !important; white-space: nowrap !important; overflow: visible !important; text-overflow: clip !important;}
[class*="st-key-pm_leg_"] [data-testid="stHorizontalBlock"] {
  flex-direction: row !important; flex-wrap: nowrap !important; gap: 8px !important; align-items: center !important;}
[class*="st-key-pm_leg_"] [data-testid="stColumn"]:first-child {flex: 1 1 auto !important; min-width: 0 !important; width: auto !important;}
[class*="st-key-pm_leg_"] [data-testid="stColumn"]:last-child {
  flex: 0 0 44px !important; width: 44px !important; max-width: 44px !important; min-width: 44px !important;}
.st-key-pm_combo_copy pre, .st-key-pm_combo_copy code {
  white-space: pre-wrap !important; word-break: break-word !important;}
.st-key-pm_slip_jump {margin: 4px 0 8px;}
.st-key-pm_slip_jump button {
  background: #131B2E !important; border: 1px solid #10E8A0 !important;
  border-radius: 999px !important; box-shadow: none !important; min-height: 40px !important; width: 100% !important;}
.st-key-pm_slip_jump button p {
  color: #F4F8FF !important; font-weight: 700 !important; white-space: nowrap !important;
  overflow: visible !important; text-overflow: clip !important;}
.pm-combo {background: #131B2E; color: #F4F8FF; border: 1px solid rgba(16,232,160,.45);
  border-radius: 16px; padding: 12px 12px 8px; margin: 8px 0 10px;}
.pm-combo h3 {margin: 0; font-size: 18px; letter-spacing: .01em; color: #F4F8FF;}
.pm-combo-kicker, .pm-combo-note {margin: 6px 0; color: #C5D0E2; font-size: 13px; line-height: 1.35;}
.pm-combo ul {list-style: none; margin: 8px 0 4px; padding: 0;}
.pm-combo li {display: flex; flex-direction: column; gap: 2px; padding: 8px 0;
  border-top: 1px solid rgba(245,183,49,.28); min-width: 0;}
.pm-combo .who {font-weight: 700; overflow-wrap: anywhere;}
.pm-combo .st {font-size: 12px; overflow-wrap: anywhere;}
.pm-combo li.ok .st {color: #10E8A0;}
.pm-combo li.no .st {color: #FF5C7C;}
.pm-combo li.wait .st {color: #F5B731;}
.pm-combo-id {background: #0B1020; border-radius: 10px; padding: 8px 10px; margin-top: 8px;}
.pm-combo-id b {display: block; color: #10E8A0; overflow-wrap: anywhere;}
.pm-combo-id span {color: #C5D0E2; font-size: 12px;}
.pm-leg {display: flex; flex-direction: column; gap: 2px; padding: 6px 0; min-width: 0;}
.pm-leg b {color: #F4F8FF; overflow-wrap: anywhere;}
.pm-leg span {color: #C5D0E2; font-size: 13px;}
a.pm-link {display: block; text-align: center; margin: 8px 0 12px; padding: 10px 12px;
  background: #131B2E; color: #10E8A0 !important; border: 1px solid #10E8A0; border-radius: 999px;
  font-weight: 700; text-decoration: none;}
@media (max-width: 420px) {
  [data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) button {
    padding-left: 8px !important; padding-right: 8px !important;}
}
/* Ask AI sits under the prop. Closed it is one button; open, the chips,
   field, and Send stay full-width 44px targets on a 390px phone.
   Scoped to st-key-askai_ so the card star/research row keeps its own sizing. */
[class*="st-key-askai_"] {margin: 2px 0 10px; max-width: 100%; min-width: 0;}
[class*="st-key-askai_"] .stButton > button {
  min-height: 44px !important; height: auto !important;
  white-space: normal !important; padding: 8px 12px !important;}
[class*="st-key-askai_"] .stButton > button p {
  white-space: normal !important; line-height: 1.3 !important; overflow-wrap: anywhere;}
[class*="st-key-askai_"] [data-testid="stTextInput"] input {min-height: 44px !important;}
[class*="st-key-askai_"] [data-testid="stChatMessage"],
[class*="st-key-askai_"] [data-testid="stMarkdown"] {
  max-width: 100%; overflow-wrap: anywhere;}

/* Better Bets research-card refinement: clearer hierarchy and more legible
   detail density without changing grades, model values, or interactions. */
.pm-card {
  position: relative; overflow: hidden;
  background: linear-gradient(145deg, rgba(20,33,53,.98), rgba(10,18,31,.98));
  border-color: rgba(148,163,184,.2);
  box-shadow: 0 12px 28px rgba(0,0,0,.22), inset 0 1px 0 rgba(255,255,255,.035);
  transition: border-color .16s ease, transform .16s ease, box-shadow .16s ease;
}
.pm-card:focus-within, .pm-card:hover {
  border-color: rgba(16,232,160,.42);
  box-shadow: 0 14px 30px rgba(0,0,0,.28), 0 0 0 1px rgba(16,232,160,.08);
}
.pm-card header {align-items: center; padding-bottom: 9px; border-bottom: 1px solid rgba(148,163,184,.13); margin-bottom: 9px;}
.pm-card .name {font-size: 17px; line-height: 1.18;}
.pm-card .sub {line-height: 1.35;}
.pm-card .pm-badge-lg {min-width: 58px; min-height: 58px; font-size: 28px; box-shadow: 0 6px 18px rgba(0,0,0,.18);}
.pm-block, .pm-chart {background: linear-gradient(180deg, rgba(20,33,53,.86), rgba(12,20,37,.9)); border-color: rgba(148,163,184,.17);}
.pm-block h3 {display: flex; align-items: center; gap: 7px; letter-spacing: .075em;}
.pm-kpis {gap: 9px;}
.pm-kpis .kpi {min-height: 82px; display: flex; flex-direction: column; justify-content: space-between;
  background: linear-gradient(145deg, rgba(255,255,255,.055), rgba(255,255,255,.018));
  border-color: rgba(148,163,184,.18); box-shadow: inset 0 1px 0 rgba(255,255,255,.035);}
.pm-kpis .kpi b {font-size: clamp(20px, 4vw, 25px); line-height: 1.1; font-variant-numeric: tabular-nums;}
.pm-metrics div, .pm-prices div {border: 1px solid rgba(148,163,184,.12); background: rgba(4,10,20,.42); min-height: 62px;}
.pm-metrics small, .pm-prices small {font-size: 10px; letter-spacing: .055em; text-transform: uppercase; line-height: 1.25;}
.pm-metrics b, .pm-prices b {font-size: 17px; line-height: 1.2; margin-top: 3px; font-variant-numeric: tabular-nums;}
.pm-parts li {padding: 9px 2px; line-height: 1.35;}
.pm-parts li > b {font-variant-numeric: tabular-nums;}
.pm-line-read {border: 1px solid rgba(16,232,160,.2); background: rgba(16,232,160,.055); border-radius: 12px; padding: 9px 11px;}
.pm-line-read b {font-variant-numeric: tabular-nums;}
.pm-book-shop {border: 1px solid rgba(148,163,184,.12);}
.pm-book-shop li {min-height: 32px;}
.pm-card :focus-visible, .pm-block :focus-visible, .pm-chart :focus-visible {
  outline: 2px solid #10E8A0 !important; outline-offset: 3px !important;
}
@media (max-width: 560px) {
  .pm-card {padding: 11px 10px 9px;}
  .pm-card header {gap: 7px;}
  .pm-card .name {font-size: 16px;}
  .pm-card .pm-badge-lg {min-width: 52px; min-height: 52px; font-size: 25px;}
  .pm-kpis {gap: 7px;}
  .pm-kpis .kpi {min-height: 76px; padding: 9px 10px;}
  .pm-metrics, .pm-prices {grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px;}
  .pm-metrics div, .pm-prices div {padding: 8px 9px; min-height: 58px;}
  .pm-book-shop ul {grid-template-columns: minmax(0, 1fr);}
}

"""


# The glass look for Explore, Research, Favorites and Tracker. Static highlights
# only: no backdrop blur or animation on the cards, so a long board still scrolls
# smoothly on a phone.
GLASS_CSS = """
/* ---- glass restyle ---- */
/* The --g-* values come from ui_board.SKIN_CSS. */
.pm-card, .pm-block, .pm-chart, .pm-empty, .pm-note, .pm-lineup, .pm-combo, .pm-kpis .kpi {
  background: var(--g-card); border: 1px solid var(--g-edge); border-radius: 18px;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.2);}
.pm-empty {border-style: dashed;}
.pm-block, .pm-chart {padding: 14px; margin: 10px 0;}
.pm-block h3 {font-size: 17px; letter-spacing: 0; text-transform: none; color: #F4F8FF; padding: 0 !important;
  font-family: "DM Sans", system-ui, sans-serif; margin: 0 0 10px;}
.pm-block .hd {display: flex; justify-content: space-between; align-items: baseline; gap: 10px;}
.pm-block .hd > b {font-size: 20px; color: #D3F76E;}
.pm-block .hd > span {font-size: 13px; color: var(--g-gold); font-weight: 600; white-space: nowrap;}
.pm-muted {color: var(--g-dim); font-size: 13px; line-height: 1.45;}
.up, .pm-card .up {color: var(--g-mint);} .down, .pm-card .down {color: var(--g-red);} .gold {color: var(--g-gold) !important;}
.pm-card .odds {color: var(--g-gold); margin: 0;}
.pm-card .sub, .pm-card .book, .pm-card small {color: var(--g-dim);}

/* grade badge: solid gloss for A, tinted glass below it */
.badge, .pm-badge-lg {box-shadow: inset 0 1px 0 rgba(255,255,255,.3) !important;}
.badge.ga, .pm-badge-lg.ga {background: var(--g-seg); color: #04130D; border-color: transparent;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.6) !important;}

/* stat tiles */
.pm-tiles {display: grid; grid-template-columns: repeat(auto-fit, minmax(68px, 1fr)); gap: 8px 2px; text-align: center;
  padding: 10px 4px; border-radius: 14px; background: var(--g-well);
  box-shadow: inset 0 1px 4px rgba(0,0,0,.6), inset 0 -1px 0 rgba(255,255,255,.08);}
.pm-tiles div {min-width: 0;}
.pm-tiles b {display: block; font-size: 19px; line-height: 1.2; color: #F4F8FF; font-weight: 700; white-space: nowrap;}
.pm-tiles b.up {color: var(--g-mint);} .pm-tiles b.down {color: var(--g-red);}
.pm-tiles small {display: block; font-size: 12.5px; color: var(--g-dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}

/* five checks */
.pm-segs {display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 3px; width: 84px; flex: none;}
.pm-segs i {display: block; height: 7px; border-radius: 2px; background: #2A3B55;}
.pm-segs i.ok {background: var(--g-seg);} .pm-segs i.wait {background: linear-gradient(180deg, #FFE29A, #E9A72F);}
.pm-segs i.no {background: transparent; border: 1.5px solid #F27782;}
.pm-segs.big, .pm-block .pm-segs {width: 100%; gap: 5px;}
.pm-segs.big i, .pm-block .pm-segs i {height: 12px; border-radius: 4px;}
.pm-segs.big i.ok, .pm-block .pm-segs i.ok {box-shadow: inset 0 1px 0 rgba(255,255,255,.6);}
.pm-segs small {display: block; margin-top: 5px; font-size: 12px; text-align: center; color: var(--g-dim);}
.pm-block .pm-segs {margin-bottom: 10px;}

/* ring */
.pm-ring {position: relative; flex: none;}
.pm-ring svg {width: 100%; height: 100%; display: block;}
.pm-ring circle {fill: none; stroke-width: 5.5;}
.pm-ring .t {stroke: #22364F; fill: rgba(2,10,18,.4);} .pm-ring .v {stroke: #5CEDB9; stroke-linecap: round;}
.pm-ring > div {position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; line-height: 1.05;}
.pm-ring b {font-size: 15px; color: #F4F8FF;} .pm-ring small {font-size: 11px;}
.pm-hero .pm-ring .v {stroke: #4FDDF3;} .pm-hero .pm-ring b {font-size: 19px;} .pm-hero .pm-ring small {font-size: 12px;}

/* prop card: who, hit strip, chance, checks, then the line and odds */
.pm-card.pm-row {display: flex; flex-direction: column; gap: 10px; padding: 13px 14px; margin: 0; border-radius: 14px;}
html body .pm-card.pm-row:not(.pm-hero) {background: #0D1523 !important; box-shadow: none !important; border-color: #223049;}
.pm-row .who {display: flex; align-items: center; gap: 11px; min-width: 0;}
.pm-row .who .t {flex: 1; min-width: 0;}
.pm-row .face {flex: none; display: grid; place-items: center; width: 42px; height: 42px; border-radius: 50%; font-style: normal; color: #fff;
  font: 700 15px/1 "Barlow Condensed", sans-serif; border: 2px solid rgba(255,255,255,.28);}
.pm-row .name {font-size: 16.5px; line-height: 1.2; font-weight: 700; color: #F4F8FF; overflow-wrap: anywhere;}
.pm-row .sub {font-size: 13px; margin-top: 2px;}
.pm-row .hits > b.up {color: var(--g-mint);} .pm-row .hits > b.down {color: var(--g-red);}
.pm-sides h4 {margin: 8px 0 4px !important; padding: 0 !important; font: 700 14px/1.3 "DM Sans", system-ui, sans-serif !important; letter-spacing: 0 !important;}
.pm-sides h4.up {color: var(--g-mint);} .pm-sides h4.down {color: var(--g-red);}
.pm-sides ul {margin: 0 0 6px; padding-left: 18px;} .pm-sides li {font-size: 14px; line-height: 1.45; color: #D5E0EF; margin: 3px 0;}
.pm-row .hits {display: flex; align-items: center; gap: 9px; font-size: 13px; color: #F4F8FF;}
.pm-row .hits .lab {flex: none; font-weight: 600;}
.pm-row .hits > b {flex: none; font-size: 14px; font-variant-numeric: tabular-nums;}
.pm-row .strip10 {flex: 1; min-width: 0; display: grid; grid-template-columns: repeat(var(--n, 10), minmax(0, 1fr)); gap: 3px;}
.pm-row .strip10 i {display: block; height: 5px; border-radius: 3px; background: var(--g-mint);}
.pm-row .strip10 i.miss {background: var(--g-red);} .pm-row .strip10 i.push {background: #64748B;}
.pm-row .strip10.bar {display: block; height: 5px; border-radius: 3px; background: #2A3B55; overflow: hidden;}
.pm-row .hits .gr {flex: none; display: inline-flex; align-items: center; gap: 6px; padding-left: 10px; border-left: 1px solid var(--g-edge); color: var(--g-dim);}
.pm-row .hits .badge {font-size: 13px; min-width: 0; padding: 2px 7px; border-radius: 6px;}
.pm-row .need {display: flex; justify-content: space-between; align-items: baseline; gap: 10px; font-size: 14px; color: #F4F8FF;}
.pm-row .need .nd {margin-left: 7px; color: var(--g-gold);}
.pm-row .need .ev {font-weight: 700; text-align: right;} .pm-row .need .book {margin-left: 6px; font-size: 12px; font-weight: 400;}
.pm-row .nbar {position: relative; height: 9px; margin-top: -4px; border-radius: 5px; background: rgba(2,10,18,.62);}
.pm-row .nbar i {position: absolute; inset: 0 auto 0 0; border-radius: 5px; background: var(--g-mint);}
.pm-row .nbar em {position: absolute; top: -4px; bottom: -4px; width: 2px; background: var(--g-gold);}
.pm-row .foot {display: flex; align-items: center; gap: 9px; font-size: 13px;}
.pm-row .note.ok {color: var(--g-mint);} .pm-row .note.no {color: var(--g-red);} .pm-row .note.wait {color: var(--g-gold);} .pm-row .note.na {color: var(--g-dim);}
.pm-row .tags {display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px;}
.pm-row .tags:empty {display: none;} .pm-row .pm-pills {margin: 0; gap: 4px 12px;}
/* tags are quiet text on a card; the color still says good or bad */
html body .pm-row .tags :is(.pm-pill, .pm-kx-pill, .pm-gap-pill) {padding: 0 !important; margin: 0; border: 0 !important; background: none !important; min-height: 0 !important; box-shadow: none; font-size: 12.5px; font-weight: 500; color: var(--g-dim);}
html body .pm-row .tags .pm-pill.go {color: var(--g-mint);} html body .pm-row .tags .pm-pill.cy {color: #7BD8F5;}
html body .pm-row .tags .pm-pill.no {color: var(--g-red);} html body .pm-row .tags .pm-gap-pill {color: var(--g-gold);}
.pm-row .line {display: flex; align-items: center; gap: 8px; padding-top: 10px; border-top: 1px solid var(--g-edge);}
.pm-row .line .ln {flex: 1; min-width: 0; font-size: 14px; color: #D5E0EF; line-height: 1.25; overflow-wrap: anywhere;}
.pm-row .line .ln b {font-size: 18px; color: #F4F8FF;} .pm-row .line .ln small {display: block; font-size: 12.5px;}
.pm-row .key {flex: none; display: inline-flex; align-items: center; gap: 7px; min-height: 44px; padding: 0 14px; border-radius: 11px; background: var(--g-btn);}
.pm-row .key .odds {font-size: 17px; font-variant-numeric: tabular-nums;} .pm-row .key small {font-size: 14px; font-weight: 700;}
.pm-row .key small.o {color: var(--g-mint);} .pm-row .key small.u {color: var(--g-red);}
.pm-row .plus {flex: none; width: 44px;}
.pm-row.out:not(.pm-hero) {border-color: rgba(242,119,130,.45);}
.pm-row.out:not(.pm-hero) :is(.face, .hits, .need, .line) {opacity: .62;}
.pm-kx-pill, .pm-pill {font-size: 12px; padding: 2px 9px;}
/* the + button, sitting in the space the card leaves for it */
[class*="st-key-pmrow_"] [class*="st-key-pmadd_"] {position: absolute !important; right: 15px; bottom: 14px; width: 44px !important; height: 44px !important; z-index: 3; gap: 0 !important;}
html body [data-testid="stMain"]:has(.pm) [class*="st-key-pmrow_"] [class*="st-key-pmadd_"] .stButton button {
  width: 44px !important; height: 44px !important; min-height: 44px !important; padding: 0 !important; border-radius: 50% !important; background: var(--g-btn) !important; color: #F4F8FF !important;}
[class*="st-key-pmadd_"] .stButton button::before {content: "+"; position: absolute; inset: 0; display: grid; place-items: center; font: 500 24px/1 "DM Sans", system-ui, sans-serif;}
html body [data-testid="stMain"]:has(.pm) [class*="st-key-pmrow_"] [class*="st-key-pmadd_on"] .stButton button {background: var(--g-mint) !important; color: #04130D !important;}
[class*="st-key-pmadd_on"] .stButton button::before {content: "✓"; font-size: 19px; font-weight: 700;}

.pm-tiles {margin: 0;} .pm-head h2 {padding: 0 !important;}
.pm-vs h3 *, .pm-rhead h2 * {font-family: inherit !important; font-size: inherit; letter-spacing: 0 !important;}
.pm-vs h3 .pm-star {font-size: 18px; vertical-align: 4px;}
[data-testid="stHeaderActionElements"] {display: none;}
[data-testid="stMarkdownContainer"]:has(> .pm-tiles), [data-testid="stMarkdownContainer"]:has(> .pm-more), [data-testid="stMarkdownContainer"]:has(> .pm-hero) {margin-bottom: 0 !important;}
.pm-more.first {margin-top: 2px; align-items: baseline;}  .pm-more b {font-weight: 700;}
.pm-more {display: flex; justify-content: space-between; align-items: baseline; margin: 6px 4px 0;}
.pm-more h3 {margin: 0; padding: 0 !important; font-size: 18px !important; font-family: "DM Sans", system-ui, sans-serif; color: #F4F8FF;}
.pm-more.first {flex-wrap: wrap; gap: 2px 10px;} .pm-more.first span {white-space: nowrap;}
.pm-more .big {font-size: 18px; font-weight: 700; line-height: 1.2; color: #F4F8FF;}
.pm-more span {font-size: 13px; color: #B1C3D9;}

/* the whole row is one real button laid over the card */
[class*="st-key-pmrow_"] {position: relative; gap: 0 !important; margin-bottom: 2px;}
[class*="st-key-pmrow_"] [data-testid="stElementContainer"], [class*="st-key-pmrow_"] [data-testid="stMarkdownContainer"] {margin-bottom: 0 !important;}
[class*="st-key-pm_grid_"], [class*="st-key-pm_grid_"] [data-testid="stVerticalBlock"] {gap: 10px !important;}
[class*="st-key-pm_grid_"] [class*="st-key-pmrow_"] {gap: 0 !important;}
[class*="st-key-pmrow_"] [data-testid="stElementContainer"]:has(.stButton) {position: absolute !important; inset: 0; width: 100% !important; height: 100% !important; margin: 0 !important; z-index: 2;}
[class*="st-key-pmrow_"] .stButton, [class*="st-key-pmrow_"] .stButton > div {width: 100%; height: 100%;}
[class*="st-key-pmrow_"] .stButton button {width: 100% !important; height: 100% !important; min-height: 44px !important;
  background: transparent !important; border: 0 !important; box-shadow: none !important; border-radius: 18px !important;
  backdrop-filter: none !important; -webkit-backdrop-filter: none !important;}
[class*="st-key-pmrow_"] .stButton button p {position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);}
[class*="st-key-pmrow_"] .stButton button:focus-visible {outline: 2px solid #7BEBF6 !important; outline-offset: 2px;}
[class*="st-key-pmrow_"]:active .pm-card {border-color: #5CEDB9;}

/* featured pick and the Research header */
.pm-card.pm-hero {background: var(--g-hero); border-color: #2A97A0; border-radius: 22px; padding: 16px; display: flex; flex-direction: column; gap: 13px;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.38), 0 14px 30px rgba(0,0,0,.42);}
.pm-hero .top {display: flex; justify-content: space-between; align-items: center; color: #7BEBF6; font-weight: 700; font-size: 14px;}
.pm-hero .who .face {width: 54px; height: 54px; font-size: 19px;}
html body .pm-hero .who h3.name {margin: 0 !important; padding: 0 !important; font: 800 30px/1.02 "Barlow Condensed", sans-serif !important; letter-spacing: 0 !important;}
.pm-hero .need {font-size: 15px;} .pm-hero .need b {font-size: 20px;} .pm-hero .line .ln b {font-size: 22px;}
.pm-vs {display: grid; grid-template-columns: 70px minmax(0, 1fr) 70px; align-items: center; gap: 4px;}
.pm-vs.solo {grid-template-columns: 1fr;}
.pm-vs .tm {text-align: center; font-size: 13px; font-weight: 600; min-width: 0;}
.pm-vs .tm span {display: block; margin-top: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;}
.pm-vs .tm i, .pm-rhead .face {display: grid; place-items: center; margin: 0 auto; width: 54px; height: 54px; border-radius: 50%; font-style: normal;
  font-family: "Barlow Condensed", sans-serif; font-weight: 800; font-size: 19px; text-shadow: 0 1px 3px rgba(0,0,0,.8);
  border: 2px solid #7FB8F5; box-shadow: 0 6px 14px rgba(0,0,0,.45);
  background: radial-gradient(90% 60% at 50% 8%, rgba(255,255,255,.6), rgba(255,255,255,0) 72%), #1B4A86;}
.pm-vs .tm.home i {background: radial-gradient(90% 60% at 50% 8%, rgba(255,255,255,.6), rgba(255,255,255,0) 72%), #0B6B4F; border-color: #5CEDB9;}
.pm-vs .mid {text-align: center; min-width: 0;}
.pm-vs h3 {margin: 0; padding: 0 !important; font-family: "Barlow Condensed", sans-serif !important; font-weight: 800 !important; font-size: 30px !important; line-height: 1.02 !important; letter-spacing: 0 !important; color: #F4F8FF; overflow-wrap: anywhere;}
.pm-vs .mid small {display: block; margin-top: 5px; font-size: 13.5px;}
.pm-hero .bet {display: flex; gap: 12px; align-items: center;}
.pm-hero .box {flex: 1; min-width: 0; min-height: 66px; padding: 8px 14px; border: 1px solid #3A8593; border-radius: 16px; display: flex; justify-content: space-between; align-items: center; gap: 8px;
  background: var(--g-key); box-shadow: inset 0 1px 0 rgba(255,255,255,.26);}
.pm-hero .box b {display: block; font-size: 19px; line-height: 1.2;} .pm-hero .box small {font-size: 13.5px;}
.pm-hero .box .r {text-align: right;}
.pm-hero .pm-kx-pill {align-self: flex-start;} .pm-hero .pm-pills {margin: 0;}
.pm-hero .chk {display: flex; justify-content: space-between; font-size: 14px; font-weight: 600; margin-bottom: -6px;}
.pm-hero .chk b {color: #D3F76E;}
.pm-rhead header {display: flex; align-items: center; gap: 12px; border: 0; padding: 0; margin: 0; flex-wrap: wrap;}
.pm-rhead .face {margin: 0; width: 64px; height: 64px; font-size: 26px; flex: none;}
.pm-rhead .t {flex: 1; min-width: 0;}
.pm-rhead h2 {margin: 0; padding: 0 !important; font-family: "Barlow Condensed", sans-serif !important; font-weight: 800 !important; font-size: 30px !important; line-height: 1 !important; letter-spacing: 0 !important; overflow-wrap: anywhere;}
.pm-rhead .sub {margin-top: 5px;} .pm-rhead header .badge {font-size: 20px; padding: 8px 11px; border-radius: 13px;}
.pm-rhead .pm-line-read {margin: 0; align-items: center; background: var(--g-key); border-color: #3A8593; box-shadow: inset 0 1px 0 rgba(255,255,255,.26);}
.pm-rhead .pm-line-read .badge {margin-left: auto; color: inherit; font-size: 12px;}
.pm-rhead .pm-line-read .badge.ok {color: var(--g-mint);} .pm-rhead .pm-line-read .badge.warn {color: var(--g-gold);} .pm-rhead .pm-line-read .badge.bad {color: var(--g-red);}
.pm-rhead .pm-tiles {grid-template-columns: repeat(auto-fit, minmax(68px, 1fr));}

/* chance bars */
.pm-chance .ln {display: grid; grid-template-columns: 58px minmax(0, 1fr) 42px; gap: 10px; align-items: center; font-size: 14px; margin: 0 0 11px;}
.pm-chance .ln b {text-align: right; font-size: 16px;}
.pm-chance .bar {position: relative; height: 14px; border-radius: 7px; background: var(--g-well); box-shadow: inset 0 1px 4px rgba(0,0,0,.6), inset 0 -1px 0 rgba(255,255,255,.08);}
.pm-chance .bar i {position: absolute; left: 0; top: 0; bottom: 0; border-radius: 7px; box-shadow: inset 0 1px 0 rgba(255,255,255,.5);}
.pm-chance .bar i.go {background: var(--g-seg);} .pm-chance .bar i.cy {background: linear-gradient(180deg, #B9F6FF, #38D5F0 50%, #1C9CBF);}
.pm-chance .bar i.mk {background: linear-gradient(180deg, #C3D0E2, #7F92AE 50%, #64779A);}
.pm-chance .bar em {position: absolute; top: -3px; bottom: -3px; border-left: 2px solid var(--g-gold);}

/* chart, gates, price tiles */
.pm-chart text.o {fill: #B1C3D9;} .pm-chart text.v.in {font-weight: 700;}
.pm-legend, .pm-sum {color: var(--g-dim);} .pm-legend {font-size: 12px;}
.pm-legend i.miss {background: transparent; border: 1.5px solid #FF7A8F; box-shadow: none;}
.gate, .pm-metrics div, .pm-prices div, .pm-kx-break div {background: var(--g-well);
  box-shadow: inset 0 1px 4px rgba(0,0,0,.5), inset 0 -1px 0 rgba(255,255,255,.08);}
.gate b {font-size: 13px;} .gate span {font-size: 11px; color: var(--g-dim);}
.pm-metrics small, .pm-prices small, .pm-kx-break small {font-size: 12px; letter-spacing: 0; text-transform: none; color: var(--g-dim);}
.pm-parts small, .pm-line-move p, .pm-line-move-grid span, .pm-line-move-grid small, .pm-line-move > small {color: var(--g-dim); font-size: 12px;}

/* Streamlit controls: ui_board.SKIN_CSS. A row's cover button stays invisible. */
[data-testid="stMain"]:has(.pm) [class*="st-key-pmrow_"] .stButton button {background: transparent !important; border: 0 !important; box-shadow: none !important;}

/* line stepper: minus, big line, plus on one row */
[class*="st-key-row_pm_line_step"] [data-testid="stHorizontalBlock"] {flex-direction: row !important; flex-wrap: nowrap !important; align-items: center !important; gap: 8px !important;}
[class*="st-key-row_pm_line_step"] [data-testid="stColumn"] {min-width: 0 !important; flex: 0 0 74px !important; width: 74px !important;}
[class*="st-key-row_pm_line_step"] [data-testid="stColumn"]:nth-child(2) {flex: 1 1 auto !important; width: auto !important;}
[class*="st-key-row_pm_line_step"] button {min-height: 50px !important; padding: 0 !important;}
[class*="st-key-row_pm_line_step"] .line-now {margin: 0; flex-direction: column; align-items: center; gap: 2px; font-size: 13px; text-align: center;}
[class*="st-key-row_pm_line_step"] .line-now b {font-size: 2.3rem; line-height: 1;}
.st-key-btnrow_pm_research [data-testid="stColumn"] {flex: 1 1 auto !important; width: 30% !important;}
.st-key-btnrow_pm_research button {width: 100% !important; min-height: 48px !important;}
html body [data-testid="stMain"] [class*="st-key-row_pm_line_step"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:is(:first-child, :last-child) {flex: 0 0 70px !important; width: 70px !important;}
/* the featured pick's buttons fill the row, Research widest */
html body [data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stHorizontalBlock"] {width: 100% !important;}
html body [data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stColumn"]:nth-child(2) {flex: 1 1 auto !important;}
html body [data-testid="stMain"]:has(.pm) [class*="st-key-btnrow_pm_"]:not([class*="btnrow_pm_line"]):not([class*="btnrow_pm_nav"]):not([class*="btnrow_pm_research"]) [data-testid="stColumn"]:nth-child(2) :is([data-testid="stElementContainer"], .stButton, button) {width: 100% !important;}
@media (max-width: 700px) {
  .pm-rhead h2 {font-size: 28px !important;}
  .pm-chart {padding: 12px 10px;}
}
.pm-betscore {display: inline-flex; align-items: baseline; gap: 4px; margin-left: 6px;
  padding: 2px 7px; border-radius: 999px; border: 1px solid rgba(148,178,224,.28);
  background: rgba(7,11,20,.45); vertical-align: middle; flex: none; white-space: nowrap;}
.pm-betscore small {font-size: 9px; letter-spacing: .04em; text-transform: uppercase; color: #9BAAC2;}
.pm-betscore b {font-size: 13px; color: #F4F8FF;}
.pm-betscore.large {padding: 6px 10px; margin-left: 0; width: auto; height: auto;}
.pm-betscore.large b {font-size: 20px;}
.pm-betscore.compact {width: auto; height: auto;}
.pm-rhead-scores {display: flex; align-items: center; gap: 6px; flex: none;}
.pm-betscore.hot {border-color: #10E8A0;} .pm-betscore.hot b {color: #10E8A0;}
.pm-betscore.mid {border-color: #FFD166;} .pm-betscore.mid b {color: #FFD166;}
.pm-betscore.cold b {color: #9BAAC2;}
.pm-acc-pill {display: inline-block; margin: 8px 0 0; padding: 4px 10px; border-radius: 999px;
  font-size: 12px; border: 1px solid rgba(148,178,224,.28); color: #C5D2E6;}
.pm-acc-pill.ok {border-color: #10E8A0; color: #10E8A0;}
.pm-acc-pill.wait {border-color: #FFD166; color: #FFD166;}
.pm-gap-pill {display: inline-block; margin-left: 6px; padding: 2px 8px; border-radius: 999px;
  font-size: 11px; color: #FFD166; border: 1px solid rgba(255,209,102,.45);}
.pm-shop-fair {color: #9BAAC2; font-size: 12px; margin: 0 0 8px;}
.pm-shop-head, .pm-shop-row {display: grid; grid-template-columns: minmax(0,1.4fr) 64px 48px 52px 52px auto;
  gap: 6px; align-items: center; font-size: 12px; padding: 6px 0; border-bottom: 1px solid rgba(148,178,224,.12);}
.pm-shop-head {color: #9BAAC2; text-transform: uppercase; letter-spacing: .04em; font-size: 10px;}
.pm-shop-row.best b {color: #10E8A0;} .pm-shop-row em {color: #10E8A0; font-style: normal; font-size: 10px;}
.pm-shop-row .up {color: #10E8A0;} .pm-shop-row .down {color: #FF4D6A;}
.pm-corr-row {display: flex; flex-wrap: wrap; gap: 6px 12px; padding: 8px 0;
  border-bottom: 1px solid rgba(148,178,224,.16); font-size: 13px;}
.pm-corr-row em {margin-left: auto; color: #FFD166; font-style: normal;}
.pm-payout {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 8px 0;}
.pm-payout div {background: rgba(7,11,20,.45); border-radius: 12px; padding: 8px 10px;}
.pm-payout small {display: block; color: #9BAAC2; font-size: 11px;}
.pm-payout b {color: #F4F8FF; font-size: 16px;}
.pm-livebar {margin: 6px 0 10px;} .pm-livebar .lab {font-size: 12px; color: #C5D2E6; margin-bottom: 4px;}
.pm-livebar .bar {height: 8px; border-radius: 99px; background: rgba(7,11,20,.6); overflow: hidden;}
.pm-livebar .bar i {display: block; height: 100%; background: linear-gradient(90deg, #38D5F0, #10E8A0);}
.pm-split-read {font-size: 13px; color: #F4F8FF; margin: 4px 0 8px;}
.pm-b2-card {background: linear-gradient(180deg, #142038 0%, #0C1425 100%);
  border: 1px solid rgba(148,178,224,.22); border-radius: 16px; padding: 12px; margin: 10px 0;}
.pm-b2-top {display: flex; justify-content: space-between; gap: 8px; align-items: baseline; flex-wrap: wrap;}
.pm-b2-top b {color: #F4F8FF; font-size: 15px;}
.pm-b2-top span {color: #9BAAC2; font-size: 12px;}
.pm-b2-lead, .pm-b2-note, .pm-b2-best {color: #C5D2E6; font-size: 12px; margin: 6px 0 8px;}
.pm-b2-best b {color: #10E8A0;}
.pm-b2-exp {color: #FFD166 !important; border: 1px solid rgba(255,209,102,.45); border-radius: 999px;
  padding: 1px 8px; font-size: 11px;}
.pm-b2-table {display: grid; gap: 0;}
.pm-b2-row {display: grid; grid-template-columns: minmax(0,1.6fr) 48px 52px 58px 62px;
  gap: 6px; align-items: center; font-size: 12px; padding: 6px 0;
  border-bottom: 1px solid rgba(148,178,224,.12); color: #F4F8FF;}
.pm-b2-row.head {color: #9BAAC2; text-transform: uppercase; letter-spacing: .04em; font-size: 10px;}
.pm-b2-row.best {background: rgba(16,232,160,.08); border-radius: 8px; padding-left: 6px; padding-right: 6px;}
.pm-b2-row.best span:first-child {color: #10E8A0; font-weight: 700;}
.pm-b2-row.three {grid-template-columns: minmax(0,1.4fr) 1fr 1fr;}
.pm-b2-row.live, .pm-b2-row.head.live {grid-template-columns: minmax(0,1.3fr) 64px minmax(0,1.4fr);}
.pm-b2-kpis {display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 8px 0;}
.pm-b2-kpis div {background: rgba(7,11,20,.45); border-radius: 12px; padding: 8px 10px;}
.pm-b2-kpis small {display: block; color: #9BAAC2; font-size: 11px;}
.pm-b2-kpis b {color: #F4F8FF; font-size: 16px;}
.pm-b2-rfq {font-size: 12px; margin-top: 6px; color: #C5D2E6;}
.pm-b2-rfq.ok {color: #10E8A0;} .pm-b2-rfq.wait {color: #FFD166;}
@media (max-width: 480px) {
  .pm-shop-head, .pm-shop-row {grid-template-columns: minmax(0,1.2fr) 58px 44px 48px 46px;}
  .pm-shop-row em {display: none;}
  .pm-rhead header {align-items: flex-start;}
  .pm-rhead-scores {width: 100%; justify-content: flex-start; padding-left: 76px;}
  .pm-b2-row {grid-template-columns: minmax(0,1.4fr) 40px 46px 50px 54px; font-size: 11px;}
  .pm-b2-row.live, .pm-b2-row.head.live {grid-template-columns: minmax(0,1fr) 52px minmax(0,1.2fr);}
}
html body [data-testid="stMain"] .st-key-pm_chips [data-testid="stButtonGroup"] > div {
  flex-wrap: wrap !important; overflow-x: visible !important;
}
@media (max-width: 359px) {.pm-row .hits .gr {font-size: 0; gap: 0; padding-left: 8px;}}
"""

CSS += GLASS_CSS
