"""Board, tracker, and live payloads for the PWA API.

Supabase is used when keys are present. Otherwise the API serves labeled
sample data so the PWA still opens. Live scores come from ESPN; a failed
feed returns an empty list rather than invented scores.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone

import demo_board
import live_pbp
import live_scores
import prop_lab
import wave1

SPORTS = ("NBA", "NHL", "NFL", "MLB")
# ESPN live scoreboards are cached ~12s; share one snapshot across PWA viewers.
LIVE_SNAPSHOT_TTL_S = 11
BOARD_CACHE_TTL_S = 20
_LIVE_SNAP = {}
_LIVE_SNAP_LOCK = threading.Lock()
_BOARD_CACHE = {}
_BOARD_CACHE_LOCK = threading.Lock()


def demo_forced():
    return str(os.environ.get("DEMO", "")).strip().lower() in ("1", "true", "yes", "board")


def supabase_on():
    try:
        import core
        return bool(core.SB_ON)
    except Exception:
        return False


def _now():
    return datetime.now(timezone.utc).isoformat()


def _player(row):
    return str((row or {}).get("selection") or (row or {}).get("player/team") or "").strip()


def serialize_row(row):
    row = row if isinstance(row, dict) else {}
    score = row.get("bet_score")
    if score is None:
        try:
            scored = prop_lab.bet_score(row)
            score = scored.get("score") if isinstance(scored, dict) else scored
        except Exception:
            score = None
    gap = {}
    try:
        gap = prop_lab.discrepancy_info(row)
    except Exception:
        gap = {}
    l10 = None
    form = row.get("form") if isinstance(row.get("form"), dict) else {}
    if isinstance(form.get("l10"), (list, tuple)) and form["l10"]:
        l10 = form["l10"][0]
    elif row.get("recent_rate") is not None:
        l10 = row.get("recent_rate")
    return {
        "id": "|".join(str(row.get(k) or "") for k in (
            "event_id", "selection", "player/team", "market", "side", "point")),
        "sport": row.get("sport") or "",
        "event_id": row.get("event_id") or "",
        "game": row.get("game") or "",
        "player": _player(row),
        "market": row.get("market") or "",
        "side": row.get("side") or "",
        "point": row.get("point"),
        "price": row.get("price"),
        "book": row.get("book") or "",
        "ev": row.get("ev"),
        "prob": row.get("prob"),
        "verdict": row.get("verdict") or "",
        "bet_score": score,
        "hit_rate": l10,
        "discrepancy": bool(gap.get("discrepancy") or gap.get("middle") or gap.get("arb")),
        "gap_label": gap.get("label") or "",
        "move_pp": row.get("move_pp"),
        "kalshi": row.get("kalshi"),
        "sample": bool(row.get("sample")),
    }


_DEMO_GAMES = {
    "demo-bos-nyk": "NYK @ BOS",
    "demo-lal-den": "LAL @ DEN",
    "demo-bos-tor": "BOS @ TOR",
    "demo-edm-cgy": "EDM @ CGY",
    "demo-kc-buf": "KC @ BUF",
    "demo-duke-unc": "DUKE @ UNC",
    "demo-mil-phi": "MIL @ PHI",
    "demo-nyr-pit": "NYR @ PIT",
}


def _demo_rows():
    rows = []
    for row in demo_board.night_rows():
        item = dict(row)
        item["sample"] = True
        item["game"] = _DEMO_GAMES.get(item.get("event_id"), item.get("game") or "")
        point = item.get("point")
        price = item.get("price")
        if point is not None and price is not None:
            item["book_lines"] = [
                {"book": "FanDuel", "line": point, "price": price},
                {"book": "DraftKings", "line": float(point) + 1.0, "price": int(price) + 5},
            ]
        rows.append(item)
    extra = demo_board.sample_rows()
    for row in extra:
        item = dict(row)
        item["sample"] = True
        item["game"] = _DEMO_GAMES.get(item.get("event_id"), item.get("game") or "NYK @ BOS")
        if not any(serialize_row(item)["id"] == serialize_row(r)["id"] for r in rows):
            rows.append(item)
    return rows


def load_board_rows(sport=None, use_cache=True):
    """Saved boards when Supabase is on; otherwise labeled demo rows."""
    sport = str(sport or "").upper()
    cache_key = sport or "ALL"
    if use_cache:
        now = time.time()
        with _BOARD_CACHE_LOCK:
            hit = _BOARD_CACHE.get(cache_key)
            if hit and now - hit[0] < BOARD_CACHE_TTL_S:
                packed = hit[1]
                return {
                    "source": packed["source"],
                    "sample": packed["sample"],
                    "note": packed.get("note") or "",
                    "rows": [dict(r) for r in packed.get("rows") or []],
                }
    packed = _load_board_rows_uncached(sport)
    if use_cache:
        with _BOARD_CACHE_LOCK:
            _BOARD_CACHE[cache_key] = (time.time(), packed)
            while len(_BOARD_CACHE) > 8:
                _BOARD_CACHE.pop(next(iter(_BOARD_CACHE)))
    return {
        "source": packed["source"],
        "sample": packed["sample"],
        "note": packed.get("note") or "",
        "rows": [dict(r) for r in packed.get("rows") or []],
    }


def _load_board_rows_uncached(sport=None):
    """Saved boards when Supabase is on; otherwise labeled demo rows."""
    sport = str(sport or "").upper()
    if supabase_on() and not demo_forced():
        try:
            import core
            sports = [sport] if sport in SPORTS or sport in getattr(core, "SPORTS", {}) else list(SPORTS)
            rows = []
            for sp in sports:
                boards = core.load_boards(sp, limit=20) or {}
                for gv in boards.values():
                    if not isinstance(gv, dict):
                        continue
                    for row in gv.get("rows") or []:
                        if isinstance(row, dict):
                            item = dict(row)
                            item.setdefault("sport", sp)
                            item.setdefault("event_id", gv.get("id") or (gv.get("game") or {}).get("id"))
                            rows.append(item)
            if rows:
                return {"source": "supabase", "sample": False, "rows": rows}
        except Exception:
            pass
    rows = _demo_rows()
    if sport:
        filtered = [r for r in rows if str(r.get("sport") or "").upper() == sport]
        rows = filtered or rows
    return {"source": "demo", "sample": True, "rows": rows,
            "note": "Sample board. Connect SUPABASE_URL and SUPABASE_KEY for saved boards."}


def filter_explore(rows, sport=None, min_bet_score=None, min_hit_rate=None,
                   discrepancy=False, sort="bet_score", query=""):
    out = []
    q = str(query or "").strip().lower()
    sport = str(sport or "").strip().upper()
    min_score = None if min_bet_score in (None, "") else float(min_bet_score)
    min_hit = None if min_hit_rate in (None, "") else float(min_hit_rate)
    if min_hit is not None and min_hit > 1:
        min_hit = min_hit / 100.0
    for raw in rows or []:
        row = serialize_row(raw) if "player" not in (raw or {}) else raw
        if sport and sport != "ALL" and str(row.get("sport") or "").upper() != sport:
            continue
        if min_score is not None and (row.get("bet_score") is None or float(row["bet_score"]) < min_score):
            continue
        hit = row.get("hit_rate")
        if min_hit is not None:
            try:
                hv = float(hit)
            except (TypeError, ValueError):
                continue
            if hv > 1:
                hv = hv / 100.0
            if hv < min_hit:
                continue
        if discrepancy and not row.get("discrepancy"):
            continue
        blob = " ".join(str(row.get(k) or "") for k in ("player", "market", "game", "sport")).lower()
        if q and q not in blob:
            continue
        out.append(row)
    key = str(sort or "bet_score")
    reverse = True
    if key == "player":
        out.sort(key=lambda r: str(r.get("player") or "").lower(), reverse=False)
    elif key == "ev":
        out.sort(key=lambda r: (r.get("ev") is None, -(r.get("ev") or 0)))
    elif key == "hit_rate":
        out.sort(key=lambda r: (r.get("hit_rate") is None, -(float(r.get("hit_rate") or 0))))
    else:
        out.sort(key=lambda r: (r.get("bet_score") is None, -(r.get("bet_score") or 0)))
    _ = reverse
    return out


def explore_payload(sport=None, **filters):
    packed = load_board_rows(sport)
    rows = filter_explore(packed["rows"], sport=sport, **filters)
    return {
        "source": packed["source"],
        "sample": packed["sample"],
        "note": packed.get("note") or "",
        "n": len(rows),
        "rows": rows,
        "updated_at": _now(),
    }


def board_payload(sport=None):
    """Compact unfiltered board for client-side PWA filtering/sorting."""
    packed = load_board_rows(sport)
    rows = [serialize_row(r) if "player" not in (r or {}) else r for r in packed["rows"]]
    if sport and str(sport).upper() not in ("", "ALL"):
        want = str(sport).upper()
        rows = [r for r in rows if str(r.get("sport") or "").upper() == want]
    return {
        "source": packed["source"],
        "sample": packed["sample"],
        "note": packed.get("note") or "",
        "n": len(rows),
        "rows": rows,
        "compact": True,
        "updated_at": _now(),
    }


def _espn_day():
    try:
        return live_scores.sports_day()
    except Exception:
        return None


def _clone_live(payload):
    games = []
    for game in payload.get("games") or []:
        item = dict(game)
        item["plays"] = [dict(p) for p in game.get("plays") or []]
        item["props"] = [dict(p) for p in game.get("props") or []]
        games.append(item)
    out = dict(payload)
    out["games"] = games
    return out


def live_snapshot(sport="NBA", demo=False, ttl=None):
    """One cached live board per sport, shared across PWA viewers."""
    sport = str(sport or "NBA").upper()
    demo = bool(demo or demo_forced())
    ttl = LIVE_SNAPSHOT_TTL_S if ttl is None else float(ttl)
    key = (sport, demo)
    now = time.time()
    with _LIVE_SNAP_LOCK:
        hit = _LIVE_SNAP.get(key)
        if hit and now - hit[0] < ttl:
            cached = _clone_live(hit[1])
            cached["cached"] = True
            cached["cache_age_s"] = round(now - hit[0], 2)
            return cached
    built = _build_live_snapshot(sport, demo=demo)
    with _LIVE_SNAP_LOCK:
        _LIVE_SNAP[key] = (time.time(), built)
        while len(_LIVE_SNAP) > 8:
            _LIVE_SNAP.pop(next(iter(_LIVE_SNAP)))
    out = _clone_live(built)
    out["cached"] = False
    out["cache_age_s"] = 0
    return out


def _build_live_snapshot(sport="NBA", demo=False):
    sport = str(sport or "NBA").upper()
    if demo or demo_forced():
        slate = live_pbp.demo_live_slate()
        slate["games"] = [g for g in slate["games"] if g.get("sport") == sport] or slate["games"]
        return slate
    path = live_pbp.SPORT_PATHS.get(sport)
    if not path:
        return {"sample": False, "source": "unavailable", "games": [],
                "note": f"No live path for {sport}.", "updated_at": _now()}
    try:
        board = live_scores.scoreboard(path, None if sport == "NFL" else _espn_day())
        games = live_scores.parse_games(board)
    except Exception:
        games = []
    quotes = []
    try:
        quotes = live_pbp.fetch_kalshi_game_quotes(sport)
    except Exception:
        quotes = []
    packed = []
    live_games = [g for g in games if g.get("state") == "in"] or games[:8]
    board_rows = load_board_rows(sport).get("rows") or []
    for game in live_games:
        summary = {}
        try:
            summary = live_scores.summary(path, game.get("id"))
        except Exception:
            summary = {}
        plays = live_pbp.parse_plays(summary)
        kalshi = live_pbp.kalshi_win_prob(game, quotes)
        props = []
        try:
            box = live_scores.box_dict(summary) if summary else {}
            frac = live_scores.game_fraction(sport, game.get("period") or 0, game.get("short") or "")
            event_rows = [r for r in board_rows if str(r.get("event_id") or "") == str(game.get("id"))]
            props = live_pbp.live_prop_bars(
                live_scores.live_props(event_rows, box, game.get("state"), frac)[:12]
            ) if event_rows else []
        except Exception:
            props = []
        packed.append({
            "id": game.get("id"),
            "sport": sport,
            "state": game.get("state"),
            "detail": game.get("short") or game.get("detail") or "",
            "clock": game.get("short") or "",
            "away": game.get("away") or {},
            "home": game.get("home") or {},
            "kalshi": kalshi,
            "plays": plays[-12:],
            "props": props,
        })
    note = ""
    if not packed:
        note = "No live ESPN games returned. Scores are omitted rather than guessed."
    return {
        "sample": False,
        "source": "espn",
        "games": packed,
        "note": note,
        "updated_at": _now(),
    }


def live_payload(sport="NBA", slip_names=None, demo=False):
    payload = live_snapshot(sport=sport, demo=demo)
    if slip_names:
        for game in payload.get("games") or []:
            game["plays"] = live_pbp.highlight_slip_players(
                (game.get("plays") or [])[-12:], slip_names)
            game["plays"] = (game.get("plays") or [])[-8:]
    else:
        for game in payload.get("games") or []:
            game["plays"] = (game.get("plays") or [])[-8:]
    return payload


def tracker_payload():
    bets = []
    sample = False
    source = "demo"
    if supabase_on() and not demo_forced():
        try:
            import core
            bets = core.my_bets() if hasattr(core, "my_bets") else []
            if not isinstance(bets, list):
                bets = []
            source = "supabase"
        except Exception:
            bets = []
    if not bets:
        try:
            import ui_propsmadness as pm
            bets = pm.sample_bets()
            from datetime import timedelta
            tips = (20, 45, 75, 150, 400, 25, 80, 200, 50, 360, 15, 90)
            for i, bet in enumerate(bets):
                start = datetime.now(timezone.utc) - timedelta(days=i, hours=3)
                placed = start - timedelta(minutes=tips[i % len(tips)])
                bet["commence_time"] = start.isoformat()
                bet["created_at"] = placed.isoformat()
                bet["executed_at"] = placed.isoformat()
                if i % 3 == 0:
                    bet["book"] = "DraftKings"
        except Exception:
            bets = []
        sample = True
        source = "demo"
    diag = wave1.performance_diagnostics(bets)
    return {
        "source": source,
        "sample": sample,
        "note": "Sample graded book." if sample else "",
        "diagnostics": diag,
        "bets": bets[:200],
        "updated_at": _now(),
    }


def snapshots_payload(sport=None, event_id=None, selection=None, market=None, side=None):
    rows = []
    sample = False
    source = "unavailable"
    note = "No saved snapshots. Line movement stays empty rather than guessed."
    if supabase_on() and not demo_forced():
        try:
            import core
            params = {"select": "sport,event_id,market,selection,side,point,fair_prob,best_price,best_book,n_books,taken_at"}
            if sport:
                params["sport"] = f"eq.{sport}"
            if event_id:
                params["event_id"] = f"eq.{event_id}"
            rows = core._paged_snapshots(params, cap=4000) or []
            source = "supabase"
            note = ""
        except Exception:
            rows = []
    if not rows:
        sample = True
        source = "demo"
        note = "Sample snapshot path for layout. Not a real market history."
        rows = _demo_snapshots()
    series = wave1.build_line_movement(rows, event_id=event_id, market=market,
                                       selection=selection, side=side)
    return {"source": source, "sample": sample, "note": note, "series": series,
            "updated_at": _now()}


def _demo_snapshots():
    return [
        {"sport": "NBA", "event_id": "demo-bos-nyk", "market": "Points",
         "selection": "Jayson Tatum", "side": "Over", "point": 26.5,
         "fair_prob": 0.51, "best_price": -110, "best_book": "FanDuel",
         "n_books": 5, "taken_at": "2026-12-28T16:00:00Z"},
        {"sport": "NBA", "event_id": "demo-bos-nyk", "market": "Points",
         "selection": "Jayson Tatum", "side": "Over", "point": 27.5,
         "fair_prob": 0.55, "best_price": -115, "best_book": "DraftKings",
         "n_books": 6, "taken_at": "2026-12-28T18:30:00Z"},
        {"sport": "NBA", "event_id": "demo-bos-nyk", "market": "Points",
         "selection": "Jayson Tatum", "side": "Over", "point": 27.5,
         "fair_prob": 0.57, "best_price": -118, "best_book": "FanDuel",
         "n_books": 6, "taken_at": "2026-12-28T22:00:00Z"},
    ]


def parlay_payload(n=3, mode="Standard", stake=10):
    packed = load_board_rows()
    legs = prop_lab.generate_parlay(packed["rows"], n=n, mode=mode)
    payout = prop_lab.parlay_payout(legs, stake)
    combo = {"mode": "fallback", "message": "Polymarket US combo builder is available when markets match."}
    try:
        import polymarket_combos as pmc
        markets = []
        try:
            markets = pmc.fetch_markets()
        except Exception:
            markets = []
        creds = pmc.resolve_credentials(env=os.environ)
        combo = pmc.plan(legs, markets, creds)
    except Exception as exc:
        combo = {"mode": "fallback", "message": str(exc)[:200]}
    return {
        "source": packed["source"],
        "sample": packed["sample"],
        "legs": [serialize_row(leg) for leg in legs],
        "payout": payout,
        "combo": {
            "mode": combo.get("mode"),
            "message": combo.get("message") or "",
            "link": combo.get("link") or "",
            "matches": combo.get("matches") or [],
        },
        "updated_at": _now(),
    }


def health():
    return {
        "ok": True,
        "supabase": supabase_on(),
        "demo": demo_forced() or not supabase_on(),
        "updated_at": _now(),
    }
