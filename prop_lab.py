"""Prop research math for Better Bets AI.

Pure functions: BetScore, historical market accuracy, situational splits,
correlated teammate props, line shopping / middles, smart parlay builds,
and live progress. Every number comes from a board row, a stored game
log, a graded outcome, or a live box score. Missing inputs drop out;
nothing is invented to fill a gap.
"""
from __future__ import annotations

import html
import math
from datetime import datetime, timezone

# Transparent BetScore weights. Missing signals drop out and the rest
# renormalize, so a thin card is not scored as if the missing piece were 50.
BET_WEIGHTS = (
    ("model", 0.28),
    ("ev", 0.18),
    ("l10", 0.12),
    ("l5", 0.10),
    ("matchup", 0.14),
    ("venue", 0.08),
    ("consensus", 0.10),
)
ACCURACY_MIN_SHOW = 8
ACCURACY_SMALL = 20
CORR_MIN_N = 4
RESEARCH_RESTS = ("All", "Back-to-back", "1+ day rest")
MINUTES_FLOORS = ("All", "25+", "30+")
NHL_MINUTES_FLOORS = ("All", "15+", "18+")
KEY_MARKETS = {
    "NBA": ("Points", "Rebounds", "Assists"),
    "NCAAB": ("Points", "Rebounds", "Assists"),
    "NHL": ("Points", "Shots on Goal", "Assists"),
    "NFL": ("Pass Yds", "Rush Yds", "Rec Yds", "Receptions"),
    "MLB": ("Hits", "Total Bases", "Strikeouts"),
}
PARLAY_MODES = ("Standard", "SGP", "SGPx")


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
    return None if n is None else int(round(n))


def _clamp(n, lo, hi):
    return max(lo, min(hi, n))


def _side_over(side):
    return str(side or "Over") not in ("Under", "No", "Lower")


def implied_prob(price):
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


def american_from_prob(prob):
    """Fair American odds from a 0-1 probability. None when unusable."""
    p = _num(prob)
    if p is None or not 0 < p < 1:
        return None
    if p >= 0.5:
        return int(round(-100.0 * p / (1.0 - p)))
    return int(round(100.0 * (1.0 - p) / p))


def _player(row):
    row = row if isinstance(row, dict) else {}
    return str(row.get("selection") or row.get("player/team") or "").strip()


def _same_name(a, b):
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def _parse_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z",
                "%m/%d", "%-m/%-d"):
        try:
            if fmt in ("%m/%d", "%-m/%-d"):
                return datetime.strptime(text[:5] if "/" in text else text, "%m/%d")
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def minutes_of(stats):
    """Minutes or ice time from an ESPN stats dict. None when absent."""
    stats = stats if isinstance(stats, dict) else {}
    for key in ("minutes", "min", "MIN"):
        n = _num(stats.get(key))
        if n is not None:
            return n
    for key in ("timeOnIce", "toi", "TOI"):
        raw = stats.get(key)
        if raw in (None, ""):
            continue
        text = str(raw)
        if ":" in text:
            parts = text.split(":")
            try:
                return int(parts[0]) + int(parts[1]) / 60.0
            except (TypeError, ValueError, IndexError):
                continue
        n = _num(raw)
        if n is not None:
            return n
    return None


def rest_days(prev_date, date):
    a, b = _parse_date(prev_date), _parse_date(date)
    if a is None or b is None:
        return None
    delta = (b.date() - a.date()).days if hasattr(b, "date") else None
    if delta is None:
        return None
    return max(0, delta - 1)


# ----- BetScore ----------------------------------------------------------

def _model_signal(row):
    row = row if isinstance(row, dict) else {}
    for src in (row.get("sim"), row.get("model")):
        if isinstance(src, dict):
            p = _num(src.get("prob"))
            if p is not None:
                return _clamp(p, 0, 100)
    p = _num(row.get("prob"))
    if p is None:
        return None
    # Board probs are 0-100. A 0-1 value is treated as a share.
    if 0 < p <= 1:
        p *= 100.0
    return _clamp(p, 0, 100)


def _ev_signal(row):
    ev = _num((row or {}).get("ev"))
    if ev is None:
        return None
    # -10% EV -> 20, 0 -> 50, +10% -> 80, clamped to 1-100.
    return _clamp(50.0 + ev * 3.0, 1, 100)


def _hit_signal(hit):
    if not isinstance(hit, dict):
        return None
    rate, n = _num(hit.get("rate")), _int(hit.get("n"))
    if rate is None or not n:
        return None
    return _clamp(rate * 100.0, 0, 100)


def _matchup_signal(score):
    n = _num(score)
    return None if n is None else _clamp(n, 0, 100)


def _venue_signal(row, games, line, side):
    """Home or away hit rate matching tonight's venue, when the log has it."""
    row = row if isinstance(row, dict) else {}
    home = row.get("home") if isinstance(row.get("home"), bool) else None
    if home is None:
        form = row.get("form") if isinstance(row.get("form"), dict) else {}
        lbl = str(form.get("venue_lbl") or "").strip().lower()
        if lbl in ("home", "away"):
            home = lbl == "home"
    if home is None or _num(line) is None:
        return None
    picked = [g for g in games or [] if g.get("home") is home]
    if len(picked) < 3:
        return None
    hits = graded = 0
    for g in picked:
        val = _num(g.get("value"))
        if val is None:
            continue
        if val == line:
            continue
        graded += 1
        over = val > line
        if over == _side_over(side):
            hits += 1
    if graded < 3:
        return None
    return hits / graded * 100.0


def _consensus_signal(row):
    row = row if isinstance(row, dict) else {}
    agree = str(row.get("agreement") or "").strip().lower()
    mapped = {"high": 88.0, "medium": 62.0, "low": 38.0}.get(agree)
    spread = _num(row.get("spread_pp"))
    if spread is not None:
        # 0 pp spread -> 95, 8 pp -> ~40.
        from_spread = _clamp(95.0 - spread * 7.0, 15, 95)
        if mapped is None:
            return from_spread
        return (mapped + from_spread) / 2.0
    return mapped


def bet_score(row, hit_l5=None, hit_l10=None, matchup_score=None, games=None, line=None):
    """Deterministic 1-100 BetScore from signals already on the row.

    Returns {"score": int|None, "parts": [...], "used": n}. Score is None
    when every signal is missing.
    """
    row = row if isinstance(row, dict) else {}
    line = row.get("point") if line is None else line
    games = games if games is not None else (row.get("pm_games") or [])
    signals = {
        "model": _model_signal(row),
        "ev": _ev_signal(row),
        "l10": _hit_signal(hit_l10),
        "l5": _hit_signal(hit_l5),
        "matchup": _matchup_signal(matchup_score),
        "venue": _venue_signal(row, games, _num(line), row.get("side")),
        "consensus": _consensus_signal(row),
    }
    parts, weight_sum, acc = [], 0.0, 0.0
    for key, weight in BET_WEIGHTS:
        value = signals.get(key)
        if value is None:
            parts.append({"key": key, "value": None, "weight": weight, "used": False})
            continue
        parts.append({"key": key, "value": round(value, 1), "weight": weight, "used": True})
        weight_sum += weight
        acc += value * weight
    if weight_sum <= 0:
        return {"score": None, "parts": parts, "used": 0}
    score = int(round(_clamp(acc / weight_sum, 1, 100)))
    return {"score": score, "parts": parts, "used": sum(1 for p in parts if p["used"])}


def bet_score_label(score):
    n = _int(score)
    return "" if n is None else str(n)


# ----- Historical accuracy ----------------------------------------------

def market_accuracy(outcomes, sport, market, side=None, min_n=ACCURACY_MIN_SHOW):
    """Hit rate of graded props_outcomes for one league + market (+ side).

    Only win/loss rows count. Pushes and voids stay out. Returns None when
    the sample is below min_n or the inputs are empty.
    """
    sport = str(sport or "").strip()
    market = str(market or "").strip()
    side = None if side in (None, "", "All") else str(side)
    if not sport or not market:
        return None
    wins = losses = 0
    for row in outcomes or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("sport") or "") != sport:
            continue
        if str(row.get("market") or "") != market:
            continue
        if side and str(row.get("side") or "") != side:
            continue
        result = str(row.get("result") or "").strip().lower()
        if result == "win":
            wins += 1
        elif result == "loss":
            losses += 1
    n = wins + losses
    if n < max(1, int(min_n or 0)):
        return {"wins": wins, "losses": losses, "n": n, "rate": None,
                "small": True, "label": _accuracy_label(sport, market, side, None, n, small=True)}
    rate = wins / n
    return {"wins": wins, "losses": losses, "n": n, "rate": rate,
            "small": n < ACCURACY_SMALL,
            "label": _accuracy_label(sport, market, side, rate, n, small=n < ACCURACY_SMALL)}


def _accuracy_label(sport, market, side, rate, n, small=False):
    side_bit = f" {side}s" if side else ""
    head = f"{sport} {market}{side_bit}"
    if rate is None:
        if n:
            return f"{head}: small sample (n={n})"
        return f"{head}: no graded history yet"
    text = f"{head}: {rate * 100:.1f}% (n={n})"
    return text + " · small sample" if small else text


def accuracy_html(info):
    if not isinstance(info, dict) or not info.get("label"):
        return ""
    tone = "wait" if info.get("rate") is None or info.get("small") else "ok"
    return (f'<div class="pm-acc-pill {tone}" title="Graded Better Bets AI outcomes">'
            f'{esc(info["label"])}</div>')


# ----- Situational splits ------------------------------------------------

def filter_research_games(games, window="L10", venue="All", rest="All",
                          minutes="All", teammate="", teammate_mode="All",
                          h2h=False, opp="", season_year=None):
    """Stackable research splits. Window is applied first, then the rest."""
    xs = [g for g in (games or []) if isinstance(g, dict)]
    opp = (opp or "").upper()
    if window == "Season":
        years = [g.get("season") for g in xs if g.get("season")]
        if years:
            year = season_year or max(years)
            xs = [g for g in xs if g.get("season") in (None, year)]
    cap = {"L5": 5, "L10": 10, "L15": 15, "L30": 30}.get(window)
    if cap:
        xs = xs[-cap:]
    if h2h or window == "H2H":
        xs = [g for g in xs if g.get("h2h") or (opp and str(g.get("opp") or "").upper().endswith(opp))]
    if venue == "Home":
        xs = [g for g in xs if g.get("home") is True]
    elif venue == "Away":
        xs = [g for g in xs if g.get("home") is False]
    if rest in ("0D", "Back-to-back"):
        xs = [g for g in xs if g.get("rest") == 0]
    elif rest == "1D":
        xs = [g for g in xs if g.get("rest") == 1]
    elif rest == "2D":
        xs = [g for g in xs if g.get("rest") == 2]
    elif rest == "3D+":
        xs = [g for g in xs if isinstance(g.get("rest"), int) and g["rest"] >= 3]
    elif rest == "1+ day rest":
        xs = [g for g in xs if isinstance(g.get("rest"), int) and g["rest"] >= 1]
    floor = None
    if isinstance(minutes, str) and minutes.endswith("+"):
        floor = _num(minutes[:-1])
    elif _num(minutes) is not None:
        floor = _num(minutes)
    if floor is not None:
        xs = [g for g in xs if _num(g.get("minutes")) is not None and g["minutes"] >= floor]
    mate = str(teammate or "").strip()
    mode = str(teammate_mode or "All")
    if mate and mode in ("With", "Without"):
        kept = []
        for g in xs:
            flag = _mate_played(g, mate)
            if flag is None:
                continue
            if mode == "With" and flag:
                kept.append(g)
            elif mode == "Without" and not flag:
                kept.append(g)
        xs = kept
    return xs


def _mate_played(game, teammate):
    """True/False when the log records that teammate; None when unknown."""
    mates = game.get("mates") if isinstance(game.get("mates"), dict) else None
    if mates:
        for name, played in mates.items():
            if _same_name(name, teammate):
                return bool(played)
        return None
    stored = str(game.get("mate") or "").strip()
    if stored and _same_name(stored, teammate):
        if "mate_off" in game:
            return not bool(game.get("mate_off"))
    if game.get("mate_off") is True and stored and _same_name(stored, teammate):
        return False
    return None


def split_readout(summary, sample_n=None):
    """'7/9 · 77.8% · avg 24.1' from a hit_summary dict."""
    summary = summary if isinstance(summary, dict) else {}
    hits, n = _int(summary.get("hits")), _int(summary.get("n"))
    rate, avg = _num(summary.get("rate")), _num(summary.get("avg"))
    if not n:
        shown = 0 if sample_n is None else sample_n
        return f"0/{shown} · no graded games"
    bits = [f"{hits}/{n}"]
    if rate is not None:
        bits.append(f"{rate * 100:.1f}%")
    if avg is not None:
        bits.append(f"avg {avg:.1f}")
    return " · ".join(bits)


def minutes_floors_for(sport):
    return NHL_MINUTES_FLOORS if sport == "NHL" else MINUTES_FLOORS


def logs_to_pm_games(log, market, stat_fn, opp_abbr=""):
    """ESPN/model season logs (newest first) -> oldest-first pm_games."""
    games = [g for g in (log or []) if isinstance(g, dict)]
    chronological = list(reversed(games))
    out, prev = [], None
    opp_abbr = str(opp_abbr or "").upper()
    for g in chronological:
        stats = g.get("stats") if isinstance(g.get("stats"), dict) else g.get("nums") or {}
        value = None
        if callable(stat_fn):
            try:
                value = stat_fn(stats, market)
            except Exception:
                value = None
        if value is None:
            value = _num(g.get("value"))
        if value is None:
            continue
        date = str(g.get("date") or "")
        home = g.get("home") if isinstance(g.get("home"), bool) else (
            False if g.get("away") is True else True if g.get("away") is False else None)
        opp = str(g.get("opp_abbr") or g.get("opp") or "")
        season = None
        parsed = _parse_date(date)
        if parsed is not None:
            season = parsed.year
        out.append({
            "id": str(g.get("id") or ""),
            "opp": opp,
            "value": float(value),
            "home": home,
            "rest": rest_days(prev, date) if prev else None,
            "date": date,
            "h2h": bool(opp_abbr and opp_abbr in opp.upper()),
            "mate_off": False,
            "mate": "",
            "season": season,
            "minutes": minutes_of(stats) if stats else _num(g.get("minutes")),
            "mates": dict(g.get("mates") or {}) if isinstance(g.get("mates"), dict) else {},
        })
        prev = date or prev
    return out


def attach_teammate_flags(games, teammate_logs):
    """Mark, per game id/date, whether each teammate appeared in that game.

    teammate_logs: {name: [espn games newest or oldest]}. A teammate with
    no log is left unmarked rather than guessed.
    """
    index = {}
    for name, log in (teammate_logs or {}).items():
        ids, dates = set(), set()
        for g in log or []:
            if not isinstance(g, dict):
                continue
            if g.get("id"):
                ids.add(str(g["id"]))
            if g.get("date"):
                dates.add(str(g["date"])[:10])
        index[str(name)] = (ids, dates)
    out = []
    for g in games or []:
        row = dict(g)
        mates = dict(row.get("mates") or {})
        gid, day = str(row.get("id") or ""), str(row.get("date") or "")[:10]
        for name, (ids, dates) in index.items():
            if gid and ids:
                mates[name] = gid in ids
            elif day and dates:
                mates[name] = day in dates
        row["mates"] = mates
        out.append(row)
    return out


def roster_teammates(rows, row):
    """Board teammates in this game, OUT/Doubtful names first."""
    row = row if isinstance(row, dict) else {}
    me = _player(row).lower()
    team = str(row.get("team") or row.get("abbr") or "").strip().lower()
    event = row.get("event_id")
    seen, out, flagged = set(), [], []
    out_keys = {str(x).lower() for x in (row.get("mates_out_keys") or [])}
    for other in rows or []:
        if not isinstance(other, dict):
            continue
        if other.get("event_id") != event:
            continue
        who = _player(other)
        key = who.lower()
        if not who or key == me or key in seen:
            continue
        other_team = str(other.get("team") or other.get("abbr") or "").strip().lower()
        if team and other_team and other_team != team:
            continue
        seen.add(key)
        status = str(other.get("status") or other.get("injury") or "")
        alerts = str(other.get("alerts") or "")
        hurt = (key in out_keys or "out" in status.lower() or "doubt" in status.lower()
                or "out" in alerts.lower())
        item = {"name": who, "out": hurt, "status": status or ("Out" if hurt else "")}
        (flagged if hurt else out).append(item)
    # Injury-only names that never made the board.
    for key in row.get("mates_out_keys") or []:
        name = str(key).strip()
        if name and name.lower() not in seen and name.lower() != me:
            flagged.append({"name": name, "out": True, "status": "Out"})
            seen.add(name.lower())
    flagged.sort(key=lambda x: x["name"].lower())
    out.sort(key=lambda x: x["name"].lower())
    return flagged + out


# ----- Correlated teammate props ----------------------------------------

def _game_key(game):
    if game.get("id"):
        return ("id", str(game["id"]))
    day = str(game.get("date") or "")[:10]
    return ("date", day) if day else None


def correlated_teammates(player_games, player_line, player_side, teammates,
                         min_n=CORR_MIN_N):
    """When this player hits (or stays under) the line, how often teammates hit.

    teammates: [{"name", "market", "line", "side", "games": pm_games, "row": board row}]
    Only pairs with real overlapping games n >= min_n are returned.
    """
    player_line = _num(player_line)
    if player_line is None:
        return []
    mine = {}
    for g in player_games or []:
        key = _game_key(g)
        val = _num(g.get("value"))
        if key is None or val is None:
            continue
        if val == player_line:
            continue
        hit = (val > player_line) if _side_over(player_side) else (val < player_line)
        mine[key] = hit
    out = []
    for mate in teammates or []:
        if not isinstance(mate, dict):
            continue
        line = _num(mate.get("line"))
        if line is None:
            continue
        side = mate.get("side") or "Over"
        hits = overlap = 0
        for g in mate.get("games") or []:
            key = _game_key(g)
            val = _num(g.get("value"))
            if key not in mine or val is None or val == line:
                continue
            if not mine[key]:
                continue
            overlap += 1
            mate_hit = (val > line) if _side_over(side) else (val < line)
            if mate_hit:
                hits += 1
        if overlap < max(1, int(min_n or 0)):
            continue
        out.append({
            "name": mate.get("name") or "",
            "market": mate.get("market") or "",
            "line": line,
            "side": side,
            "hits": hits,
            "n": overlap,
            "rate": hits / overlap,
            "row": mate.get("row"),
        })
    out.sort(key=lambda r: (r["rate"], r["n"], r["hits"]), reverse=True)
    return out


def correlated_html(pairs):
    if not pairs:
        return ('<div class="pm-muted">No teammate pair has 4+ overlapping games '
                'with a posted line on tonight\'s board.</div>')
    rows = []
    for p in pairs:
        rows.append(
            f'<div class="pm-corr-row"><b>{esc(p["name"])}</b>'
            f'<span>{esc(p["side"])} {esc(p["line"])} {esc(p["market"])}</span>'
            f'<em>{p["hits"]}/{p["n"]} · {p["rate"] * 100:.0f}%</em></div>'
        )
    return '<div class="pm-corr">' + "".join(rows) + "</div>"


# ----- Line shopper, discrepancies, middles -----------------------------

def _book_line_rows(row):
    row = row if isinstance(row, dict) else {}
    raw = row.get("book_lines") or []
    out = []
    for item in raw:
        if isinstance(item, dict):
            book, line, price = item.get("book"), item.get("line"), item.get("price")
            fair = item.get("fair")
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            book, line, price = item[0], item[1], item[2]
            fair = item[3] if len(item) > 3 else None
        else:
            continue
        odds = _num(price)
        if not book or odds is None or abs(odds) < 100:
            continue
        out.append({
            "book": str(book),
            "line": _num(line),
            "price": int(round(odds)),
            "fair": _num(fair),
            "converted": bool(item.get("converted")) if isinstance(item, dict) else False,
        })
    if not out:
        prices = row.get("prices") if isinstance(row.get("prices"), dict) else {}
        point = _num(row.get("point"))
        for book, price in prices.items():
            odds = _num(price)
            if odds is None or abs(odds) < 100:
                continue
            out.append({"book": str(book), "line": point, "price": int(round(odds)),
                        "fair": None, "converted": False})
    return out


def line_shop_table(row, side_row=None):
    """Best-to-worst book comparison for this side, with no-vig fair and edge."""
    row = row if isinstance(row, dict) else {}
    quotes = _book_line_rows(row)
    fair_p = _num(row.get("market_prob") or row.get("prob_market") or row.get("prob"))
    if fair_p is not None and fair_p > 1:
        fair_p = fair_p / 100.0
    if fair_p is None:
        fairs = [q["fair"] / 100.0 for q in quotes if q.get("fair") is not None]
        if fairs:
            fair_p = sum(fairs) / len(fairs)
    fair_odds = american_from_prob(fair_p) if fair_p is not None else None
    ranked = []
    for q in quotes:
        implied = implied_prob(q["price"])
        edge = None
        book_fair = (q["fair"] / 100.0) if q.get("fair") is not None else fair_p
        if book_fair is not None and implied is not None:
            edge = (book_fair - implied) * 100.0
        ranked.append({
            **q,
            "implied": implied,
            "fair_prob": book_fair,
            "fair_odds": american_from_prob(book_fair) if book_fair is not None else fair_odds,
            "edge": edge,
        })
    ranked.sort(key=lambda q: (q["price"], q["edge"] if q["edge"] is not None else -999),
                reverse=True)
    best = ranked[0]["price"] if ranked else None
    for q in ranked:
        q["best"] = best is not None and q["price"] == best
    return {"quotes": ranked, "fair_prob": fair_p, "fair_odds": fair_odds,
            "side_row": side_row}


def line_shop_html(table):
    table = table if isinstance(table, dict) else {}
    quotes = table.get("quotes") or []
    if len(quotes) < 1:
        return '<div class="pm-muted">No sportsbook quotes on this line yet.</div>'
    fair = table.get("fair_odds")
    head = (f'<div class="pm-shop-fair">No-vig fair {esc(fmt_odds(fair) or "—")}</div>'
            if fair is not None else "")
    body = []
    for q in quotes:
        mark = '<em>BEST</em>' if q.get("best") else ""
        edge = "" if q.get("edge") is None else f'{q["edge"]:+.1f}%'
        line = "" if q.get("line") is None else f'{q["line"]:g}'
        body.append(
            f'<div class="pm-shop-row{" best" if q.get("best") else ""}">'
            f'<span>{esc(q["book"])}</span><b>{esc(fmt_odds(q["price"]))}</b>'
            f'<small>{esc(line)}</small><small>{esc(fmt_odds(q.get("fair_odds")) or "—")}</small>'
            f'<small class="{"up" if (q.get("edge") or 0) >= 0 else "down"}">{esc(edge or "—")}</small>'
            f'{mark}</div>'
        )
    return (f'<section class="pm-block pm-shop"><h3>Book odds comparison</h3>{head}'
            f'<div class="pm-shop-head"><span>Book</span><span>Price</span><span>Line</span>'
            f'<span>Fair</span><span>Edge</span></div>{"".join(body)}</section>')


def posted_lines(row):
    lines = []
    for q in _book_line_rows(row):
        if q.get("line") is not None and not q.get("converted"):
            lines.append(q["line"])
        elif q.get("line") is not None:
            lines.append(q["line"])
    return lines


def discrepancy_info(row, other_side=None):
    """Line gap across books, plus a middle or arb when both sides are known."""
    lines = posted_lines(row)
    uniq = sorted({round(x, 3) for x in lines})
    gap = (uniq[-1] - uniq[0]) if len(uniq) >= 2 else 0.0
    info = {
        "discrepancy": gap >= 0.5,
        "gap": gap,
        "low": uniq[0] if uniq else None,
        "high": uniq[-1] if uniq else None,
        "middle": False,
        "arb": False,
        "label": "",
    }
    if info["discrepancy"]:
        info["label"] = f"Lines {info['low']:g}–{info['high']:g}"
        # A middle exists when one book hangs a lower Over line than another
        # book's Under line (or the reverse on this side's quotes).
        info["middle"] = gap >= 1.0 or (gap >= 0.5 and any(
            abs(x * 2 - round(x * 2)) > 0.01 for x in uniq))
    if other_side:
        over = row if _side_over(row.get("side")) else other_side
        under = other_side if _side_over(row.get("side")) else row
        best_over = max((q["price"] for q in _book_line_rows(over)), default=None)
        best_under = max((q["price"] for q in _book_line_rows(under)), default=None)
        io, iu = implied_prob(best_over), implied_prob(best_under)
        if io is not None and iu is not None and io + iu < 1.0:
            info["arb"] = True
            info["label"] = (info["label"] + " · arb").strip(" ·")
        over_lines = posted_lines(over)
        under_lines = posted_lines(under)
        if over_lines and under_lines and min(over_lines) < max(under_lines):
            info["middle"] = True
            if "middle" not in info["label"]:
                info["label"] = (info["label"] + " · middle").strip(" ·")
    elif info["middle"] and "middle" not in info["label"]:
        info["label"] = (info["label"] + " · middle").strip(" ·")
    if info["arb"] and "arb" not in info["label"]:
        info["label"] = (info["label"] + " · arb").strip(" ·")
    return info


def discrepancy_badge_html(info):
    if not isinstance(info, dict) or not (info.get("discrepancy") or info.get("arb") or info.get("middle")):
        return ""
    label = info.get("label") or "Line gap"
    return f'<span class="pm-gap-pill">{esc(label)}</span>'


def has_discrepancy_or_ev(row):
    info = discrepancy_info(row)
    ev = _num((row or {}).get("ev"))
    return bool(info.get("discrepancy") or info.get("arb") or info.get("middle")
                or (ev is not None and ev > 0))


# ----- Smart parlay + payout --------------------------------------------

def _leg_rank(row, score=None):
    s = _num(score)
    if s is None:
        s = _num((row or {}).get("bet_score"))
    ev = _num((row or {}).get("ev"))
    prob = _model_signal(row) or 0
    return (s if s is not None else -1, ev if ev is not None else -999, prob)


def _conflict(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    if a.get("event_id") != b.get("event_id"):
        return False
    if _player(a).lower() != _player(b).lower():
        return False
    if str(a.get("market") or "") != str(b.get("market") or ""):
        return False
    return str(a.get("side") or "") != str(b.get("side") or "")


def _row_score_key(row):
    row = row if isinstance(row, dict) else {}
    return "|".join(str(row.get(k) or "") for k in (
        "event_id", "selection", "player/team", "market", "side", "point"))


def generate_parlay(rows, n=3, mode="Standard", scores=None):
    """Pick n legs from the active board by BetScore, then EV.

    Standard: one leg per game. SGP: all legs from the single best game.
    SGPx: mix, preferring unused games first, then filling from the same game.
    """
    try:
        n = max(2, min(8, int(n)))
    except (TypeError, ValueError):
        n = 3
    mode = mode if mode in PARLAY_MODES else "Standard"
    scores = scores if isinstance(scores, dict) else {}
    pool = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("alt"):
            continue
        if not _player(row) or row.get("point") is None:
            continue
        key = _row_score_key(row)
        pool.append((_leg_rank(row, scores.get(key) or row.get("bet_score")), row))
    pool.sort(key=lambda item: item[0], reverse=True)
    chosen = []

    def take(row):
        if any(_conflict(row, c) for c in chosen):
            return False
        if any(_player(row) == _player(c) and row.get("market") == c.get("market")
               and row.get("event_id") == c.get("event_id") for c in chosen):
            return False
        chosen.append(row)
        return True

    if mode == "SGP":
        by_game = {}
        for _, row in pool:
            by_game.setdefault(row.get("event_id"), []).append(row)
        best_game, best_score = None, None
        for eid, group in by_game.items():
            if not eid or len(group) < 2:
                continue
            top = sum(_leg_rank(r, scores.get(_row_score_key(r)) or r.get("bet_score"))[0]
                      for r in group[:n])
            if best_score is None or top > best_score:
                best_game, best_score = eid, top
        for row in by_game.get(best_game, []):
            take(row)
            if len(chosen) == n:
                break
        return chosen

    used_games = set()
    for _, row in pool:
        eid = row.get("event_id")
        if mode == "Standard" and eid in used_games:
            continue
        if mode == "SGPx" and eid in used_games:
            continue
        if take(row):
            used_games.add(eid)
        if len(chosen) == n:
            return chosen
    if mode == "SGPx":
        for _, row in pool:
            if row in chosen:
                continue
            take(row)
            if len(chosen) == n:
                break
    return chosen


def parlay_payout(legs, stake):
    """Stake -> combined decimal odds, break-even %, estimated payout.

    Combined odds multiply each leg's best American price. Missing prices
    drop the payout rather than assuming -110.
    """
    stake_n = _num(stake)
    dec = 1.0
    used = 0
    for leg in legs or []:
        price = None
        if isinstance(leg, dict):
            price = leg.get("price")
            if price is None:
                price = str(leg.get("best odds") or "").replace("+", "")
        d = decimal_odds(price)
        if d is None:
            return {"ok": False, "reason": "A leg has no usable price.",
                    "decimal": None, "breakeven": None, "payout": None, "profit": None}
        dec *= d
        used += 1
    if used < 1 or stake_n is None or stake_n < 0:
        return {"ok": False, "reason": "Need at least one priced leg and a stake.",
                "decimal": None, "breakeven": None, "payout": None, "profit": None}
    payout = stake_n * dec
    return {
        "ok": True,
        "reason": "",
        "decimal": dec,
        "american": fmt_odds(american_from_prob(1.0 / dec) if dec > 1 else None)
                    or (f"+{int(round((dec - 1) * 100))}" if dec >= 2
                        else str(int(round(-100 / (dec - 1))))),
        "breakeven": (1.0 / dec) * 100.0,
        "payout": payout,
        "profit": payout - stake_n,
        "legs": used,
    }


def payout_html(result, stake):
    result = result if isinstance(result, dict) else {}
    if not result.get("ok"):
        return f'<div class="pm-muted">{esc(result.get("reason") or "Payout unavailable.")}</div>'
    return (
        f'<div class="pm-payout">'
        f'<div><small>Stake</small><b>${_num(stake) or 0:,.2f}</b></div>'
        f'<div><small>Combined odds</small><b>{esc(result.get("american") or "—")}</b></div>'
        f'<div><small>Break-even</small><b>{result["breakeven"]:.1f}%</b></div>'
        f'<div><small>Payout</small><b>${result["payout"]:,.2f}</b></div>'
        f'</div>'
    )


# ----- Live progress -----------------------------------------------------

def live_progress(now, line, side="Over"):
    """Current stat vs line and percent of the target reached.

    Unders treat remaining room as progress toward staying under; missing
    stats return None rather than a fake 0.
    """
    now_n, line_n = _num(now), _num(line)
    if now_n is None or line_n is None or line_n == 0:
        return None
    if _side_over(side):
        pct = _clamp(now_n / abs(line_n) * 100.0, 0, 100)
        reached = now_n > line_n
    else:
        # Under: 100% means still under with the game done-ish; while live,
        # progress is how much of the line is still unused.
        pct = _clamp((1.0 - now_n / abs(line_n)) * 100.0, 0, 100) if now_n <= line_n else 0.0
        reached = now_n < line_n
    return {"now": now_n, "line": line_n, "pct": pct, "reached": reached,
            "label": f"{now_n:g} of {line_n:g} · {pct:.0f}%"}


def live_progress_html(now, line, side="Over", tone=""):
    info = live_progress(now, line, side)
    if not info:
        return ""
    cls = tone or ("hit" if info["reached"] and _side_over(side) else "go")
    return (
        f'<div class="pm-livebar t-{esc(cls)}">'
        f'<div class="lab">{esc(info["label"])}</div>'
        f'<div class="bar"><i style="width:{info["pct"]:.0f}%"></i></div></div>'
    )


# ----- HTML badges -------------------------------------------------------

def betscore_badge_html(score, compact=True):
    n = _int(score)
    if n is None:
        return ""
    tone = "hot" if n >= 75 else "mid" if n >= 55 else "cold"
    size = "compact" if compact else "large"
    return (f'<span class="pm-betscore {tone} {size}" title="BetScore {n} / 100">'
            f'<small>BetScore</small><b>{n}</b></span>')


def sample_minutes_floor_ok(games):
    return any(_num(g.get("minutes")) is not None for g in games or [])
