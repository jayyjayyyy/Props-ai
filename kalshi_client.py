"""Public Kalshi trade API (no login). Prices are the ask, not the bid/ask mid.

Strikes come from yes_sub_title / title. The ticker suffix is not a line: on
KXNHLTEAMTOTAL the suffix N means "N+ goals", which is over N−0.5, and the
title already says "over N−0.5". Reading the suffix as the line is off by half a goal.

Every open market in the series we use is paged until the cursor ends. A safety
stop sets a warning instead of dropping the rest without saying so.
"""
import math
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import requests

from names import player_key
from pricing import beats_ask, canonical_prob, cost_per_contract, ev_pct

API = "https://api.elections.kalshi.com/trade-api/v2"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BetterBetsAI)", "Accept": "application/json"}
# High on purpose. The old client stopped at 40 series and 5 pages and never said so.
SAFETY_PAGES = 40
PAGE_LIMIT = 1000
THIN_CONTRACTS = 100

# Series that are tonight's game markets. Period, season, and futures series are not in here.
SERIES = {
    "NBA": [
        ("KXNBAPTS", "Points", "player"),
        ("KXNBAREB", "Rebounds", "player"),
        ("KXNBAAST", "Assists", "player"),
        ("KXNBA3PT", "3PM", "player"),
        ("KXNBABLK", "Blocks", "player"),
        ("KXNBASTL", "Steals", "player"),
        ("KXNBAPRA", "Pts+Reb+Ast", "player"),
        ("KXNBAPR", "Pts+Reb", "player"),
        ("KXNBAPA", "Pts+Ast", "player"),
        ("KXNBAGAME", "Moneyline", "ml"),
        ("KXNBASPREAD", "Spread", "spread"),
        ("KXNBATOTAL", "Game Total", "total"),
        ("KXNBATEAMTOTAL", "Team Total", "team"),
    ],
    "NHL": [
        ("KXNHLGOAL", "Goals", "player"),
        ("KXNHLPTS", "Points", "player"),
        ("KXNHLAST", "Assists", "player"),
        ("KXNHLSAVE", "Saves", "player"),
        ("KXNHLGAME", "Moneyline", "ml"),
        ("KXNHLSPREAD", "Spread", "spread"),
        ("KXNHLTOTAL", "Game Total", "total"),
        ("KXNHLTEAMTOTAL", "Team Total", "team"),
    ],
    "NFL": [
        ("KXNFLPASSYDS", "Pass Yds", "player"),
        ("KXNFLRECYDS", "Rec Yds", "player"),
        ("KXNFLREC", "Receptions", "player"),
        ("KXNFLPASSTDS", "Pass TDs", "player"),
        ("KXNFLANYTD", "Anytime TD", "player"),
        ("KXNFLPASSCOMP", "Completions", "player"),
        ("KXNFLGAME", "Moneyline", "ml"),
        ("KXNFLSPREAD", "Spread", "spread"),
        ("KXNFLTOTAL", "Game Total", "total"),
        ("KXNFLTEAMTOTAL", "Team Total", "team"),
    ],
}

_OVER = re.compile(r"over\s+(\d+(?:\.\d+)?)", re.I)
_PLUS = re.compile(r"(\d+)\s*\+")
_WINS_BY = re.compile(r"(.+?)\s+wins by over\s+(\d+(?:\.\d+)?)", re.I)
_PLAYER = re.compile(r"^(.+?):\s*(?:over\s+(\d+(?:\.\d+)?)|(\d+)\s*\+)", re.I)
_TEAM_OVER = re.compile(r"^(.+?)\s+over\s+(\d+(?:\.\d+)?)", re.I)


def _dollars(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x < 0:
        return None
    if x > 1.5:  # a cents quote slipped into a dollars field
        x = x / 100.0
    return x if x <= 1 else None


def _cents(v):
    """A cents field (yes_ask = 37) as dollars. _dollars only rescales values
    above 1.5, so a 1-cent ask read as $1.00."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x < 0:
        return None
    x = x / 100.0
    return x if x <= 1 else None


def _size(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x >= 0 else None


def line_from_text(*parts):
    """The over/under number in the market text, or None.

    '20+' and '4+' are over 19.5 and over 3.5. 'over 5.5' is 5.5. The ticker is not read.
    """
    text = " ".join(str(p) for p in parts if p)
    if not text:
        return None
    # A trailing "20+" on a player line wins over an earlier number in the title.
    plus = list(_PLUS.finditer(text))
    over = list(_OVER.finditer(text))
    if plus and (not over or plus[-1].start() >= over[-1].start()):
        return int(plus[-1].group(1)) - 0.5
    if over:
        return float(over[-1].group(1))
    return None


_MONTHS = {m: i + 1 for i, m in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}


def _event_date(ticker):
    """Date encoded in a Kalshi event ticker (YYMONDD...), ISO string or None."""
    parts = str(ticker or "").upper().split("-")
    if len(parts) < 2:
        return None
    m = re.match(r"^(\d{2})([A-Z]{3})(\d{2})", parts[1])
    if not m or m.group(2) not in _MONTHS:
        return None
    try:
        return date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3))).isoformat()
    except ValueError:
        return None


def _row_date(row):
    raw = row.get("commence") or row.get("commence_time") or row.get("start") or row.get("date")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return str(raw)[:10] if len(str(raw)) >= 10 else None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def parse_market(m, sport, market, kind):
    """One Kalshi market → a quote, or None when the text has no strike we can trust.

    `kind` is player, ml, spread, total, or team. The ticker suffix is ignored.
    """
    if not isinstance(m, dict):
        return None
    sub = str(m.get("yes_sub_title") or "")
    title = str(m.get("title") or "")
    yes_ask = _dollars(m.get("yes_ask_dollars"))
    if yes_ask is None:
        yes_ask = _cents(m.get("yes_ask"))
    no_ask = _dollars(m.get("no_ask_dollars"))
    if no_ask is None:
        no_ask = _cents(m.get("no_ask"))
    yes_depth = _size(m.get("yes_ask_size_fp"))
    if yes_depth is None:
        yes_depth = _size(m.get("yes_ask_size"))
    # Buying NO lifts the resting YES bid, so that size is the NO-ask depth.
    no_depth = _size(m.get("yes_bid_size_fp"))
    if no_depth is None:
        no_depth = _size(m.get("yes_bid_size"))
    base = {
        "ticker": m.get("ticker") or "",
        "event_ticker": m.get("event_ticker") or "",
        "sport": sport,
        "market": market,
        "kind": kind,
        "yes_ask": yes_ask,
        "no_ask": no_ask,
        "yes_depth": yes_depth,
        "no_depth": no_depth,
        "text": " ".join(x for x in (sub, title) if x),
        "event_date": _event_date(m.get("event_ticker") or m.get("ticker") or ""),
        "close_time": m.get("close_time") or m.get("expiration_time") or m.get("latest_expiration_time"),
        "fetched_at": m.get("_fetched_at"),
    }
    if kind == "ml":
        team = re.sub(r"\s+wins$", "", sub or title, flags=re.I).strip()
        if not team:
            return None
        base.update(player="", team=team, line=None)
        return base
    if kind == "spread":
        mo = _WINS_BY.search(title) or _WINS_BY.search(sub)
        if not mo:
            return None
        base.update(player="", team=mo.group(1).strip(), line=-float(mo.group(2)))
        return base
    if kind == "team":
        mo = _TEAM_OVER.search(sub) or _TEAM_OVER.search(title)
        if mo:
            base.update(player="", team=mo.group(1).strip(), line=float(mo.group(2)))
            return base
        line = line_from_text(sub, title)
        if line is None:
            return None
        base.update(player="", team="", line=line)
        return base
    if kind == "total":
        line = line_from_text(sub, title)
        if line is None:
            return None
        base.update(player="", team="", line=line)
        return base
    mo = _PLAYER.search(sub) or _PLAYER.search(title)
    if mo:
        line = float(mo.group(2)) if mo.group(2) else int(mo.group(3)) - 0.5
        base.update(player=mo.group(1).strip(), team="", line=line)
        return base
    line = line_from_text(sub, title)
    if line is None:
        return None
    base.update(player="", team="", line=line)
    return base


def _pages(series_ticker, session=None):
    """Every open market in a series. Returns (markets, warnings)."""
    get = (session or requests).get
    out, warnings, cursor, pages, seen_cursors = [], [], "", 0, set()
    while True:
        pages += 1
        if pages > SAFETY_PAGES:
            warnings.append(
                f"Kalshi page cap hit for {series_ticker} after {SAFETY_PAGES} pages "
                f"({len(out)} markets). Raise SAFETY_PAGES; the rest were not loaded.")
            break
        params = {"series_ticker": series_ticker, "status": "open", "limit": PAGE_LIMIT}
        if cursor:
            params["cursor"] = cursor
        r = get(f"{API}/markets", params=params, headers=HEADERS, timeout=30)
        r.raise_for_status()
        j = r.json()
        markets = j.get("markets") if isinstance(j, dict) else None
        out += [m for m in markets if isinstance(m, dict)] if isinstance(markets, list) else []
        new_cursor = j.get("cursor") if isinstance(j, dict) else None
        cursor = new_cursor if isinstance(new_cursor, str) else ""
        if not cursor or cursor in seen_cursors:
            break
        seen_cursors.add(cursor)
    return out, warnings


def load(sport, session=None):
    """Parsed quotes for one sport, plus any truncation warnings."""
    quotes, warnings = [], []
    for ticker, market, kind in SERIES.get(sport, []):
        try:
            raw, w = _pages(ticker, session)
        except Exception as exc:
            warnings.append(f"{ticker}: {exc}")
            continue
        warnings += w
        if not raw:
            continue
        fetched_at = datetime.now(timezone.utc).isoformat()
        for m in raw:
            q = parse_market({**m, "_fetched_at": fetched_at}, sport, market, kind)
            # A NO-only book is still a usable ask for Under/No legs.
            if q and (q.get("yes_ask") or q.get("no_ask")):
                q["fetched_at"] = fetched_at
                quotes.append(q)
    return quotes, warnings


def _norm(s):
    """Accent-folded team/title key (player names use names.player_key)."""
    import unicodedata
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s.replace("-", " "))).strip()


def _team_hit(short, full):
    """Nickname or full name matches; a bare city does not. "Los Angeles"
    is a prefix of both LA clubs and "New York" of both NY clubs, so the
    old substring test could attach the wrong club's contract in a derby.
    The nickname is the SUFFIX of the full name ("Red Sox", "Rangers")."""
    def norm_team(s):
        t = _norm(s)
        return "los angeles " + t[3:] if t.startswith("la ") else t
    a, b = norm_team(short), norm_team(full)
    if not a or not b:
        return False
    # Bare "Sox" suffix-matches both Boston and Chicago; never guess.
    if a in ("sox", "city", "united") and a != b:
        return False
    if a == b:
        return True
    at, bt = a.split(), b.split()
    return bt[-len(at):] == at or at[-len(bt):] == bt


def _player_exact(a, b):
    x, y = player_key(a), player_key(b)
    return bool(x and y and x == y)


def _player_hit(a, b):
    """Exact, or surname + an abbreviated first name ("J. Williams").
    Two different full first names never fuzzy-match: Jalen Williams must
    not take Jaylin Williams' ask just because only Jaylin is quoted."""
    if _player_exact(a, b):
        return True
    x, y = player_key(a).split(), player_key(b).split()
    if not x or not y or x[-1] != y[-1]:
        return False
    fa, fb = x[0], y[0]
    short, long = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    return len(short) <= 2 and long.startswith(short)


# Team abbreviations differ by source in BOTH directions: the sim table
# has GS/NY/SA/NO/WSH/UTAH while Kalshi tickers use GSW/NYK/SAS/NOP/WAS/UTA,
# and NHL flips the other way (table SJS/TBL/NJD/LAK, tickers SJ/TB/NJ/LA).
# Alias SETS, so neither direction can silently fail to split a ticker.
_ALIASES = {}
for _group in ({"GS", "GSW"}, {"NY", "NYK"}, {"SA", "SAS"}, {"NO", "NOP"},
               {"WSH", "WAS"}, {"UTAH", "UTA"}, {"PHX", "PHO"}, {"CHA", "CHO"},
               {"LA", "LAR"}, {"JAX", "JAC"}, {"SJS", "SJ"}, {"TBL", "TB"},
               {"NJD", "NJ"}, {"LAK", "LA"}):
    for _c in _group:
        _ALIASES.setdefault(_c, set()).update(_group)


def _codes_for(name, abbr):
    raw = ((abbr or {}).get(name) or "").upper()
    return set(_ALIASES.get(raw, {raw})) if raw else set()


def _event_blob(q):
    raw = q.get("event_ticker") or q.get("ticker") or ""
    parts = raw.split("-")
    if len(parts) < 2:
        return raw.upper()
    return re.sub(r"^\d{2}[A-Z]{3}\d{2}", "", parts[1].upper())



def _split_codes(blob, codes):
    """Pull concatenated abbreviations out of a ticker chunk. 'BUFOTT' → ['BUF', 'OTT']."""
    codes = sorted({c for c in codes if c}, key=len, reverse=True)
    i, found = 0, []
    while i < len(blob):
        hit = next((c for c in codes if blob.startswith(c, i)), None)
        if not hit:
            return []
        found.append(hit)
        i += len(hit)
    return found


def _same_game(q, row, abbr):
    """True when this quote is for the row's game.

    Game totals have no team in the title, so both clubs have to be in the ticker.
    A team, spread, moneyline, or player quote also matches when it names one of the clubs
    and the ticker agrees.
    """
    qd, rd = q.get("event_date") or _event_date(q.get("event_ticker") or q.get("ticker")), _row_date(row)
    if qd and rd and qd != rd:
        return False
    home, away = row.get("home") or "", row.get("away") or ""
    blob = _event_blob(q)
    codes = set()
    for name in (abbr or {}):
        codes |= _codes_for(name, abbr)
    parts = set(_split_codes(blob, codes)) if blob and codes else set()
    ch, ca = _codes_for(home, abbr), _codes_for(away, abbr)
    ticker_ok = bool(ch and ca and ch & parts and ca & parts)
    named = bool(q.get("team")) and (_team_hit(q["team"], home) or _team_hit(q["team"], away))
    if q.get("kind") == "total":
        return ticker_ok
    if ticker_ok:
        return True
    if named and (not parts or ch & parts or ca & parts or not (ch and ca)):
        return True
    # No abbreviation table: trust a player name, never a bare total.
    if not abbr and q.get("kind") == "player":
        return True
    return False


def _line_ok(q, point):
    if q.get("line") is None or point is None:
        return q.get("line") is None and point is None
    try:
        a, b = float(q["line"]), float(point)
    except (TypeError, ValueError):
        return False
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) < 0.011


def match_quote(row, quotes, abbr=None):
    """The ask to buy for this row, or None.

    Overs and the favorite's spread buy YES. Unders and the other side of a spread buy NO.
    Moneylines buy YES on that team's contract when it exists.
    """
    if not isinstance(row, dict):
        return None
    market = row.get("market")
    side = row.get("side") or ""
    point = row.get("point")
    try:
        point = None if point is None else float(point)
    except (TypeError, ValueError):
        return None
    if point is not None and not math.isfinite(point):
        return None
    quotes = [q for q in quotes or [] if isinstance(q, dict)]
    # Surname+initial is only a fallback when it identifies one distinct
    # player in this market/game; otherwise J. Smith vs John Smith is a guess.
    fuzzy_names = {
        player_key(q.get("player")) for q in quotes
        if q.get("market") == market and q.get("kind") == "player"
        and _same_game(q, row, abbr) and _player_hit(q.get("player"), row.get("selection"))
        and not _player_exact(q.get("player"), row.get("selection"))}
    exact_exists = any(
        q.get("market") == market and q.get("kind") == "player" and _same_game(q, row, abbr)
        and _player_exact(q.get("player"), row.get("selection")) for q in quotes)
    fuzzy_ambiguous = len(fuzzy_names) > 1 and not exact_exists
    best = None
    for q in quotes:
        if q.get("market") != market or not _same_game(q, row, abbr):
            continue
        kind = q.get("kind")
        if kind == "player":
            if not _player_hit(q.get("player"), row.get("selection")):
                continue
            if fuzzy_ambiguous and not _player_exact(q.get("player"), row.get("selection")):
                continue
            if not _line_ok(q, point):
                continue
            action = "YES" if side in ("Over", "Yes") else "NO"
        elif kind == "total":
            if not _line_ok(q, point):
                continue
            action = "YES" if side == "Over" else "NO"
        elif kind == "team":
            # Team totals require team identity: an anonymous team contract
            # could be either club's total.
            if not q.get("team") or not _team_hit(q["team"], row.get("selection")):
                continue
            if not _line_ok(q, point):
                continue
            action = "YES" if side == "Over" else "NO"
        elif kind == "spread":
            if not _line_ok(q, point) and not (q.get("line") is not None and point is not None
                                               and abs(abs(float(q["line"])) - abs(float(point))) < 0.011):
                continue
            if _team_hit(q.get("team"), side) and point is not None and float(point) < 0:
                action = "YES"
            elif point is not None and float(point) > 0 and not _team_hit(q.get("team"), side):
                action = "NO"
            else:
                continue
        elif kind == "ml":
            if _team_hit(q.get("team"), side):
                action = "YES"
            else:
                # Only use the opponent's contract when this row's team is the other club.
                home, away = row.get("home") or "", row.get("away") or ""
                other = away if _team_hit(side, home) else home if _team_hit(side, away) else ""
                if not other or not _team_hit(q.get("team"), other):
                    continue
                action = "NO"
        else:
            continue
        ask = q["yes_ask"] if action == "YES" else q["no_ask"]
        depth = q["yes_depth"] if action == "YES" else q["no_depth"]
        try:
            ask = float(ask)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(ask) or ask <= 0 or ask >= 1:
            continue
        cand = _order(q, action, ask, depth)
        # Exact player match beats a cheaper surname/initial lookalike;
        # lowest ask only breaks ties inside the same tier.
        tier = 0 if kind != "player" or _player_exact(q.get("player"),
                                                      row.get("selection")) else 1
        cand["_tier"] = tier
        if best is None or (tier, cand["ask"]) < (best.get("_tier", 0), best["ask"]):
            best = cand
    if best is not None:
        best.pop("_tier", None)
    return best


def fair_prob(yes_ask, no_ask, action="YES"):
    """De-vigged Kalshi chance for `action` from both asks, or None."""
    try:
        y, n = float(yes_ask), float(no_ask)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(y) and math.isfinite(n)) or y <= 0 or n <= 0 or y >= 1 or n >= 1:
        return None
    p_yes = y / (y + n)
    p = p_yes if action == "YES" else 1 - p_yes
    return round(min(0.99, max(0.01, p)), 4)


def _order(q, action, ask, depth):
    thin = depth is None or depth < THIN_CONTRACTS
    cost = cost_per_contract(ask)
    return {
        "ticker": q["ticker"],
        "action": action,
        "ask": ask,
        # What Kalshi says the chance is, with its spread taken out: this side's
        # ask over both asks (yes + no asks sum to one plus the spread). None
        # when only one side is quoted. This is the exchange's opinion; `ask`
        # is still what the bet costs.
        "fair": fair_prob(q.get("yes_ask"), q.get("no_ask"), action),
        "ask_cents": int(round(ask * 100)),
        "depth": None if depth is None or not math.isfinite(depth)
        else int(math.floor(max(0.0, depth))),
        "thin": thin,
        "cost": cost,
        "implied": cost,
        "fee": cost - ask,
        "market": q.get("market"),
        "line": q.get("line"),
        "fetched_at": q.get("fetched_at"),
        "event_date": q.get("event_date"),
        "close_time": q.get("close_time"),
        "player": q.get("player") or "",
        "team": q.get("team") or "",
    }


def attach(rows, quotes, abbr=None):
    """Set row['kalshi'] and the fee-adjusted EV fields. Returns how many rows matched."""
    n = 0
    for r in rows:
        q = match_quote(r, quotes, abbr)
        r["kalshi"] = q
        if not q:
            continue
        n += 1
        # Canonical fields only: a NaN p_cal must fall through to a valid
        # mirror, and an unstamped row must not price against its market
        # prob (the profile stamp re-prices it once p_cal exists).
        shipped = {k: r.get(k) for k in
                   ("p_cal", "p_canonical", "prob_canonical", "true_prob")}
        shipped["book_probs"] = r.get("book_probs")
        model_p = canonical_prob(shipped)
        if model_p is None and (r.get("model") or {}).get("prob") is not None:
            try:
                mp = float(r["model"]["prob"])
            except (TypeError, ValueError):
                mp = None
            model_p = mp / 100.0 if mp is not None and 0 < mp < 100 else None
        r["_kalshi_fetched_at"] = q.get("fetched_at")
        q["model_p"] = model_p
        q["beats"] = beats_ask(model_p, q["ask"]) if model_p is not None else False
        ev = ev_pct(model_p, q["ask"]) if model_p is not None else None
        q["ev"] = None if ev is None else round(ev, 1)
    return n


def combo_allows(legs):
    """Kalshi combo contracts do not include NHL team totals, so a multi-leg slip can't either."""
    if len(legs) <= 1:
        return True
    for leg in legs:
        if (leg.get("sport") == "NHL") and (leg.get("market") == "Team Total"
                                            or str(leg.get("market") or "").endswith("Team Total")):
            return False
    return True
