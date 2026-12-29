"""Public Kalshi trade API (no login). Prices are the ask, not the bid/ask mid.

Strikes come from yes_sub_title / title. The ticker suffix is not a line: on
KXNHLTEAMTOTAL the suffix N means "N+ goals", which is over N−0.5, and the
title already says "over N−0.5". Reading the suffix as the line is off by half a goal.

Every open market in the series we use is paged until the cursor ends. A safety
stop sets a warning instead of dropping the rest without saying so.
"""
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter

from names import player_key
from pricing import beats_ask, canonical_prob, cost_per_contract, ev_pct, kalshi_entry_plan

API = "https://api.elections.kalshi.com/trade-api/v2"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BetterBetsAI)", "Accept": "application/json"}
# High on purpose. The old client stopped at 40 series and 5 pages and never said so.
SAFETY_PAGES = 40
PAGE_LIMIT = 1000
THIN_CONTRACTS = 100
SERIES_WORKERS = 5
_FEE_TTL_S = 3600
_FEE_CACHE = {}
_FEE_LOCK = threading.Lock()
LAST_FAILED_SERIES = []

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
    yes_bid = _dollars(m.get("yes_bid_dollars"))
    if yes_bid is None:
        yes_bid = _cents(m.get("yes_bid"))
    no_bid = _dollars(m.get("no_bid_dollars"))
    if no_bid is None:
        no_bid = _cents(m.get("no_bid"))
    yes_depth = _size(m.get("yes_ask_size_fp"))
    if yes_depth is None:
        yes_depth = _size(m.get("yes_ask_size"))
    # Buying NO lifts the resting YES bid, so that size is the NO-ask depth.
    no_depth = _size(m.get("yes_bid_size_fp"))
    if no_depth is None:
        no_depth = _size(m.get("yes_bid_size"))
    settle = _settlement_dollars(m.get("settlement_value_dollars"))
    series = str(m.get("series_ticker") or "").strip()
    if not series:
        series = str(m.get("ticker") or "").split("-")[0]
    base = {
        "ticker": m.get("ticker") or "",
        "event_ticker": m.get("event_ticker") or "",
        "series_ticker": series,
        "sport": sport,
        "market": market,
        "kind": kind,
        "yes_ask": yes_ask,
        "no_ask": no_ask,
        "yes_bid": yes_bid,
        "no_bid": no_bid,
        "yes_depth": yes_depth,
        "no_depth": no_depth,
        "text": " ".join(x for x in (sub, title) if x),
        "event_date": _event_date(m.get("event_ticker") or m.get("ticker") or ""),
        "close_time": m.get("close_time") or m.get("expiration_time") or m.get("latest_expiration_time"),
        "fetched_at": m.get("_fetched_at"),
        "rules_primary": m.get("rules_primary") or "",
        "rules_secondary": m.get("rules_secondary") or "",
        "settlement_value_dollars": settle,
        "fee_type": m.get("_fee_type"),
        "fee_multiplier": m.get("_fee_multiplier"),
        "stale": bool(m.get("_stale")),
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


def _settlement_dollars(v):
    """Official settlement in dollars, including 0.00 / 1.00 / fair-price fractions."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x < 0:
        return None
    if x > 1.5:
        x = x / 100.0
    return x if x <= 1 else None


def make_session():
    """Shared HTTPS session with a bounded adapter pool for concurrent series pulls."""
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=SERIES_WORKERS, pool_maxsize=SERIES_WORKERS * 2)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(HEADERS)
    return session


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


def series_meta(series_ticker):
    """(sport, market, kind) for a series we trade, or None."""
    want = str(series_ticker or "").strip().upper()
    for sport, rows in SERIES.items():
        for ticker, market, kind in rows:
            if ticker == want:
                return sport, market, kind
    return None


def fetch_series_fee(series_ticker, session=None):
    """Cached fee_type / fee_multiplier from GET /series/{ticker}. None on error."""
    ticker = str(series_ticker or "").strip().upper()
    if not ticker:
        return None
    now = datetime.now(timezone.utc).timestamp()
    with _FEE_LOCK:
        hit = _FEE_CACHE.get(ticker)
        if hit and now - hit[0] < _FEE_TTL_S:
            return dict(hit[1])
    get = (session or requests).get
    try:
        r = get(f"{API}/series/{ticker}", headers=HEADERS, timeout=15)
        r.raise_for_status()
        payload = r.json()
        series = payload.get("series") if isinstance(payload, dict) else None
        if not isinstance(series, dict):
            series = payload if isinstance(payload, dict) else {}
        fee_type = series.get("fee_type")
        fee_multiplier = series.get("fee_multiplier")
        out = {"fee_type": fee_type, "fee_multiplier": fee_multiplier, "series_ticker": ticker}
    except Exception:
        return None
    with _FEE_LOCK:
        _FEE_CACHE[ticker] = (now, dict(out))
    return out


def _load_one_series(ticker, market, kind, sport, session, fee):
    raw, warnings = _pages(ticker, session)
    quotes = []
    if not raw:
        return quotes, warnings
    fetched_at = datetime.now(timezone.utc).isoformat()
    fee = fee if isinstance(fee, dict) else {}
    extra = {
        "_fetched_at": fetched_at,
        "_fee_type": fee.get("fee_type"),
        "_fee_multiplier": fee.get("fee_multiplier"),
    }
    for m in raw:
        q = parse_market({**m, **extra}, sport, market, kind)
        if q and (q.get("yes_ask") or q.get("no_ask")):
            q["fetched_at"] = fetched_at
            quotes.append(q)
    return quotes, warnings


def load(sport, session=None):
    """Parsed quotes for one sport, plus any truncation warnings.

    Series are fetched concurrently on a small pool that shares one Session.
    A failed series is skipped and recorded; other series still load.
    """
    global LAST_FAILED_SERIES
    quotes, warnings, failed = [], [], []
    series = list(SERIES.get(sport, []))
    if not series:
        LAST_FAILED_SERIES = []
        return quotes, warnings
    owned = session is None
    sess = session if session is not None else make_session()
    try:
        fees = {}
        workers = max(1, min(SERIES_WORKERS, len(series)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fee_futs = {pool.submit(fetch_series_fee, ticker, sess): ticker
                        for ticker, _, _ in series}
            for fut in as_completed(fee_futs):
                ticker = fee_futs[fut]
                try:
                    fees[ticker] = fut.result()
                except Exception:
                    fees[ticker] = None
            load_futs = {pool.submit(_load_one_series, ticker, market, kind, sport, sess,
                                     fees.get(ticker)): ticker
                         for ticker, market, kind in series}
            by_series = {}
            warn_by = {}
            for fut in as_completed(load_futs):
                ticker = load_futs[fut]
                try:
                    got, w = fut.result()
                    by_series[ticker] = got
                    warn_by[ticker] = w
                except Exception as exc:
                    failed.append(ticker)
                    warnings.append(f"{ticker}: {exc}")
        for ticker, _, _ in series:
            if ticker in by_series:
                quotes.extend(by_series[ticker])
                warnings.extend(warn_by.get(ticker) or [])
    finally:
        if owned:
            try:
                sess.close()
            except Exception:
                pass
    LAST_FAILED_SERIES = failed
    return quotes, warnings


def fetch_market(ticker, session=None):
    """Live quote for one contract, or None on error/offline."""
    ticker = str(ticker or "").strip()
    if not ticker:
        return None
    series = ticker.split("-")[0]
    meta = series_meta(series)
    if not meta:
        return None
    sport, market, kind = meta
    owned = session is None
    sess = session if session is not None else make_session()
    try:
        r = sess.get(f"{API}/markets/{ticker}", headers=HEADERS, timeout=15)
        r.raise_for_status()
        payload = r.json()
        raw = payload.get("market") if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            raw = payload if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            return None
        fee = fetch_series_fee(series, sess) or {}
        fetched_at = datetime.now(timezone.utc).isoformat()
        q = parse_market({**raw, "_fetched_at": fetched_at,
                          "_fee_type": fee.get("fee_type"),
                          "_fee_multiplier": fee.get("fee_multiplier")},
                         sport, market, kind)
        if q:
            q["fetched_at"] = fetched_at
        return q
    except Exception:
        return None
    finally:
        if owned:
            try:
                sess.close()
            except Exception:
                pass


def _book_levels(raw):
    """[(price_dollars, qty)] from Kalshi orderbook rows. Empty on junk."""
    out = []
    if not isinstance(raw, list):
        return out
    for row in raw:
        price = qty = None
        if isinstance(row, (list, tuple)) and len(row) >= 2:
            price, qty = row[0], row[1]
        elif isinstance(row, dict):
            price = row.get("price", row.get("price_dollars"))
            qty = row.get("quantity", row.get("count", row.get("size")))
        p = _dollars(price)
        if p is None:
            p = _cents(price)
        q = _size(qty)
        if p is None or q is None or q <= 0 or not 0 < p < 1:
            continue
        out.append((p, q))
    return out


def parse_orderbook(payload):
    """YES/NO bid levels from a Kalshi orderbook payload, or None."""
    if not isinstance(payload, dict):
        return None
    book = payload.get("orderbook_fp") or payload.get("orderbook") or payload
    if not isinstance(book, dict):
        return None
    yes = _book_levels(book.get("yes_dollars") or book.get("yes"))
    no = _book_levels(book.get("no_dollars") or book.get("no"))
    return {"yes": yes, "no": no}


def fetch_orderbook(ticker, session=None):
    """Public orderbook for one ticker, or None on error/offline."""
    ticker = str(ticker or "").strip()
    if not ticker:
        return None
    owned = session is None
    sess = session if session is not None else make_session()
    try:
        r = sess.get(f"{API}/markets/{ticker}/orderbook", headers=HEADERS, timeout=15)
        r.raise_for_status()
        return parse_orderbook(r.json())
    except Exception:
        return None
    finally:
        if owned:
            try:
                sess.close()
            except Exception:
                pass


def ask_levels_from_book(book, action="YES"):
    """Ask ladder for buying `action`. Best (lowest) ask first.

    Kalshi books list bids only: a NO bid at X is a YES ask at 1−X.
    """
    if not isinstance(book, dict):
        return []
    action = str(action or "YES").upper()
    bids = book.get("no") if action == "YES" else book.get("yes")
    levels = []
    for price, qty in bids or []:
        try:
            p, q = float(price), float(qty)
        except (TypeError, ValueError):
            continue
        ask = round(1.0 - p, 4)
        if 0 < ask < 1 and q > 0:
            levels.append((ask, q))
    levels.sort(key=lambda x: x[0])
    return levels


def walk_orderbook(levels, side, target_contracts, fair_prob, min_edge, fee_fn):
    """Average fill, fees, and max contracts that still clear `min_edge`.

    `levels` are (ask_price, quantity) with the best ask first. `fee_fn(price,
    contracts)` returns the fee in dollars for that slice. Walking stops at
    `target_contracts` for the average fill; max-at-edge keeps going while the
    next contract still clears fair_prob − cost ≥ min_edge.
    """
    side = str(side or "YES").upper()
    try:
        target = float(target_contracts)
    except (TypeError, ValueError):
        target = 0.0
    try:
        fair = float(fair_prob) if fair_prob is not None else None
    except (TypeError, ValueError):
        fair = None
    try:
        edge_min = float(min_edge or 0.0)
    except (TypeError, ValueError):
        edge_min = 0.0
    filled = cost = fees = 0.0
    max_at_edge = 0.0
    remaining = max(0.0, target)
    parsed = []
    for row in levels or []:
        try:
            if isinstance(row, dict):
                price, qty = float(row.get("price")), float(row.get("qty", row.get("quantity")))
            else:
                price, qty = float(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if not (0 < price < 1) or qty <= 0:
            continue
        parsed.append((price, qty))
    parsed.sort(key=lambda x: x[0])
    for price, qty in parsed:
        take_target = min(qty, remaining) if remaining > 0 else 0.0
        if take_target > 0:
            slice_fee = 0.0
            try:
                slice_fee = float(fee_fn(price, take_target)) if fee_fn else 0.0
            except Exception:
                slice_fee = 0.0
            if not math.isfinite(slice_fee) or slice_fee < 0:
                slice_fee = 0.0
            filled += take_target
            cost += take_target * price
            fees += slice_fee
            remaining -= take_target
        # Max contracts whose marginal fill still clears the edge.
        step = qty
        taken = 0.0
        while taken + 1e-12 < step:
            chunk = min(1.0, step - taken)
            try:
                fee_one = float(fee_fn(price, chunk)) if fee_fn else 0.0
            except Exception:
                fee_one = 0.0
            if not math.isfinite(fee_one) or fee_one < 0:
                fee_one = 0.0
            unit_cost = price + fee_one / chunk
            clears = True
            if fair is not None and math.isfinite(fair):
                clears = (fair - unit_cost) + 1e-12 >= edge_min
            if not clears:
                step = taken
                break
            taken += chunk
        if taken <= 0:
            break
        max_at_edge += taken
        if taken + 1e-12 < qty:
            break
    avg = (cost / filled) if filled else None
    return {
        "side": side,
        "filled": filled,
        "avg_price": avg,
        "avg_cents": None if avg is None else round(avg * 100, 2),
        "total_fees": fees,
        "total_cost": cost + fees,
        "max_contracts_at_edge": max_at_edge,
        "target_contracts": target,
    }


def market_url(ticker, event_ticker=None):
    """Kalshi market page for a contract, with a markets-index fallback."""
    event = str(event_ticker or "").strip()
    ticker = str(ticker or "").strip()
    if not event:
        if not ticker:
            return "https://kalshi.com/markets"
        event = "-".join(ticker.split("-")[:2]) if "-" in ticker else ticker
    return f"https://kalshi.com/markets/{event}"


def settlement_warning(quote, row=None):
    """Compact note when Kalshi may settle a DNP/GTD to a fair price."""
    quote = quote if isinstance(quote, dict) else {}
    row = row if isinstance(row, dict) else {}
    rules = " ".join(str(quote.get(k) or "") for k in ("rules_primary", "rules_secondary")).lower()
    status = str(row.get("injury_status") or row.get("status") or row.get("lineup_status") or "").lower()
    flagged_player = any(tok in status for tok in ("questionable", "gtd", "game time", "doubtful"))
    fair_rule = ("fair price" in rules) or ("never takes the court" in rules) or (
        "does not play" in rules) or ("inactive" in rules and "fair" in rules)
    if not (fair_rule or flagged_player):
        return ""
    if fair_rule:
        return ("Kalshi may settle this to a fair price if the player never enters, "
                "instead of voiding like a sportsbook.")
    return ("Questionable/GTD: check Kalshi settlement rules before treating a DNP as a void.")


def quote_entry_plan(quote, model_p=None, min_edge=0.0, contracts=1.0):
    """Taker vs maker plan for a parsed quote / matched order."""
    quote = quote if isinstance(quote, dict) else {}
    action = str(quote.get("action") or "YES").upper()
    ask = quote.get("ask")
    if ask is None:
        ask = quote.get("yes_ask") if action == "YES" else quote.get("no_ask")
    if ask is None and quote.get("ask_cents") is not None:
        try:
            ask = float(quote.get("ask_cents")) / 100.0
        except (TypeError, ValueError):
            ask = None
    bid = quote.get("yes_bid") if action == "YES" else quote.get("no_bid")
    if bid is None:
        bid = quote.get("bid")
    return kalshi_entry_plan(ask, bid, model_p if model_p is not None else quote.get("model_p"),
                             quote.get("fee_type"), quote.get("fee_multiplier"),
                             min_edge=min_edge, contracts=contracts)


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
        "yes_bid": q.get("yes_bid"),
        "no_bid": q.get("no_bid"),
        "bid": q.get("yes_bid") if action == "YES" else q.get("no_bid"),
        "fee_type": q.get("fee_type"),
        "fee_multiplier": q.get("fee_multiplier"),
        "rules_primary": q.get("rules_primary") or "",
        "rules_secondary": q.get("rules_secondary") or "",
        "settlement_value_dollars": q.get("settlement_value_dollars"),
        "stale": bool(q.get("stale")),
        "series_ticker": q.get("series_ticker") or "",
        "event_ticker": q.get("event_ticker") or "",
        "sport": q.get("sport") or "",
        "kind": q.get("kind") or "",
        "yes_ask": q.get("yes_ask"),
        "no_ask": q.get("no_ask"),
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
        stale = bool(q.get("stale"))
        q["stale"] = stale
        # Stale fallbacks keep the last good ask for display, but they are not
        # fresh PLAY prices: beats stays false until a live quote lands.
        q["beats"] = (False if stale else
                      (beats_ask(model_p, q["ask"]) if model_p is not None else False))
        ev = ev_pct(model_p, q["ask"]) if model_p is not None else None
        q["ev"] = None if ev is None else round(ev, 1)
        try:
            q["entry"] = quote_entry_plan(q, model_p)
        except Exception:
            q["entry"] = None
        q["settlement_note"] = settlement_warning(q, r)
        q["market_url"] = market_url(q.get("ticker"))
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
