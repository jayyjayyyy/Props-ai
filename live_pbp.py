"""Live play-by-play: ESPN scoring feed, Kalshi win prices, slip highlights.

Parsing is pure so tests never need the network. Fetches fail closed to an
empty payload. Demo rows are labeled sample and are never mixed into a live
ESPN response.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

import requests

ESPN = "https://site.api.espn.com/apis/site/v2/sports"
SPORT_PATHS = {
    "NBA": "basketball/nba",
    "NHL": "hockey/nhl",
    "NFL": "football/nfl",
    "MLB": "baseball/mlb",
}
KALSHI_GAME = {
    "NBA": "KXNBAGAME",
    "NHL": "KXNHLGAME",
    "NFL": "KXNFLGAME",
    "MLB": "KXMLBGAME",
}
_SCORE_HINTS = (
    "makes", "made", "dunk", "layup", "jumper", "three", "free throw",
    "goal", "touchdown", "field goal", "safety", "home run", "scores",
    "homer", "rbi", "sacrifice fly",
)
_LEAD_NAME = re.compile(
    r"^([A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+){0,3})\s+"
    r"(makes|made|misses|scores|dunks|lays|hits|homers)",
)
# Shared across PWA viewers so a 4s poll does not refetch Kalshi per client.
KALSHI_QUOTE_TTL_S = 11
_KALSHI_QUOTE_CACHE = {}
_KALSHI_QUOTE_LOCK = threading.Lock()


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n != n or abs(n) == float("inf"):
        return None
    return n


def _text(value):
    return str(value or "").strip()


def _norm_name(value):
    return " ".join(_text(value).lower().replace(".", " ").split())


def fetch_json(url, params=None, timeout=6, get=None):
    get = get or requests.get
    try:
        resp = get(url, params=params or {}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def fetch_summary(sport, event_id, get=None):
    path = SPORT_PATHS.get(str(sport or "").upper())
    if not path or not event_id:
        return {}
    return fetch_json(f"{ESPN}/{path}/summary", {"event": str(event_id)}, get=get)


def fetch_scoreboard(sport, day=None, get=None):
    path = SPORT_PATHS.get(str(sport or "").upper())
    if not path:
        return {}
    params = {"limit": 500}
    if day is not None:
        params["dates"] = day.strftime("%Y%m%d") if hasattr(day, "strftime") else str(day)
    return fetch_json(f"{ESPN}/{path}/scoreboard", params, get=get)


def _athlete_name(play):
    play = play if isinstance(play, dict) else {}
    for key in ("participants", "athletesInvolved"):
        rows = play.get(key) or []
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            athlete = item.get("athlete") if isinstance(item.get("athlete"), dict) else item
            name = _text(athlete.get("displayName") or athlete.get("shortName")
                         or athlete.get("fullName"))
            if name:
                return name
    text = _text(play.get("text") or play.get("shortText"))
    lead = _LEAD_NAME.match(text)
    if lead:
        return lead.group(1)
    team = play.get("team") if isinstance(play.get("team"), dict) else {}
    return _text(team.get("displayName") or team.get("abbreviation"))


def _play_id(play, idx):
    play = play if isinstance(play, dict) else {}
    return _text(play.get("id") or play.get("sequenceNumber") or idx)


def _is_scoring(play):
    play = play if isinstance(play, dict) else {}
    if play.get("scoringPlay") is True:
        return True
    score_value = _num(play.get("scoreValue"))
    if score_value is not None and score_value > 0:
        return True
    text = _text(play.get("text") or play.get("shortText")).lower()
    kind = _text((play.get("type") or {}).get("text") if isinstance(play.get("type"), dict)
                 else play.get("type")).lower()
    blob = f"{text} {kind}"
    return any(hint in blob for hint in _SCORE_HINTS) and (
        "miss" not in blob and "saved" not in blob)


def _points_added(play, prev_away, prev_home):
    play = play if isinstance(play, dict) else {}
    scored = _num(play.get("scoreValue"))
    away = _num(play.get("awayScore"))
    home = _num(play.get("homeScore"))
    if scored is not None and scored > 0:
        return int(scored)
    if away is not None and home is not None and prev_away is not None and prev_home is not None:
        delta = (away - prev_away) + (home - prev_home)
        if delta > 0:
            return int(delta)
    return None


def parse_plays(summary):
    """ESPN summary JSON -> chronological scoring plays."""
    summary = summary if isinstance(summary, dict) else {}
    raw = summary.get("plays")
    if not isinstance(raw, list) or not raw:
        raw = summary.get("scoringPlays") if isinstance(summary.get("scoringPlays"), list) else []
    out = []
    prev_away = prev_home = None
    for idx, play in enumerate(raw):
        if not isinstance(play, dict):
            continue
        away = _num(play.get("awayScore"))
        home = _num(play.get("homeScore"))
        scoring = _is_scoring(play)
        points = _points_added(play, prev_away, prev_home) if scoring else None
        if away is not None:
            prev_away = away
        if home is not None:
            prev_home = home
        if not scoring:
            continue
        period = play.get("period") if isinstance(play.get("period"), dict) else {}
        clock = play.get("clock") if isinstance(play.get("clock"), dict) else {}
        team = play.get("team") if isinstance(play.get("team"), dict) else {}
        out.append({
            "id": _play_id(play, idx),
            "player": _athlete_name(play),
            "text": _text(play.get("text") or play.get("shortText")),
            "points": points,
            "clock": _text(clock.get("displayValue") or play.get("clock")),
            "period": period.get("number") or play.get("period"),
            "away_score": None if away is None else int(away),
            "home_score": None if home is None else int(home),
            "score": (
                None if away is None or home is None else f"{int(away)}-{int(home)}"
            ),
            "team": _text(team.get("abbreviation") or team.get("displayName")),
            "wallclock": play.get("wallclock") or play.get("modified") or "",
        })
    return out


def scoring_deltas(previous_ids, plays):
    """Plays whose ids were not in the previous snapshot."""
    seen = {str(x) for x in (previous_ids or [])}
    fresh = []
    for play in plays or []:
        pid = str((play or {}).get("id") or "")
        if pid and pid not in seen:
            fresh.append(play)
    return fresh


def highlight_slip_players(plays, names):
    """Badge plays whose player matches a tracked bet or slip leg."""
    wanted = [_norm_name(n) for n in (names or []) if _norm_name(n)]
    out = []
    for play in plays or []:
        row = dict(play) if isinstance(play, dict) else {}
        player = _norm_name(row.get("player"))
        text = _norm_name(row.get("text"))
        on_slip = False
        for name in wanted:
            if not name:
                continue
            if player == name or (player and (name in player or player in name)):
                on_slip = True
                break
            if name in text:
                on_slip = True
                break
        row["on_slip"] = on_slip
        out.append(row)
    return out


def parse_clock_board(summary, sport=""):
    """Score, period, and clock from a summary or scoreboard competition."""
    summary = summary if isinstance(summary, dict) else {}
    header = summary.get("header") if isinstance(summary.get("header"), dict) else {}
    comps = header.get("competitions") if isinstance(header.get("competitions"), list) else []
    comp = comps[0] if comps and isinstance(comps[0], dict) else {}
    if not comp:
        box = summary.get("boxscore") if isinstance(summary.get("boxscore"), dict) else {}
        teams = box.get("teams") if isinstance(box.get("teams"), list) else []
        status = ((summary.get("header") or {}).get("competitions") or [{}])
        comp = {"competitors": []}
        _ = (teams, status, sport)
    status = (comp.get("status") or header.get("status") or {})
    stype = status.get("type") if isinstance(status.get("type"), dict) else {}
    competitors = [c for c in (comp.get("competitors") or []) if isinstance(c, dict)]
    sides = {}
    for c in competitors:
        team = c.get("team") if isinstance(c.get("team"), dict) else {}
        ha = c.get("homeAway")
        if ha in ("home", "away"):
            sides[ha] = {
                "abbr": _text(team.get("abbreviation")),
                "name": _text(team.get("displayName") or team.get("shortDisplayName")),
                "score": _text(c.get("score")),
            }
    situation = comp.get("situation") if isinstance(comp.get("situation"), dict) else {}
    return {
        "state": _text(stype.get("state") or "pre").lower(),
        "detail": _text(stype.get("shortDetail") or stype.get("detail")),
        "clock": _text(status.get("displayClock") or situation.get("lastPlay", {}).get("clock")
                       if isinstance(situation.get("lastPlay"), dict) else status.get("displayClock")),
        "period": status.get("period"),
        "away": sides.get("away") or {},
        "home": sides.get("home") or {},
    }


def kalshi_win_prob(game, quotes):
    """Home/away win probability from live Kalshi GAME markets, or None."""
    game = game if isinstance(game, dict) else {}
    home = _norm_name((game.get("home") or {}).get("name") or (game.get("home") or {}).get("abbr"))
    away = _norm_name((game.get("away") or {}).get("name") or (game.get("away") or {}).get("abbr"))
    home_abbr = _text((game.get("home") or {}).get("abbr")).lower()
    away_abbr = _text((game.get("away") or {}).get("abbr")).lower()
    best = {"home": None, "away": None, "source": None}
    for q in quotes or []:
        if not isinstance(q, dict):
            continue
        kind = _text(q.get("kind") or q.get("market")).lower()
        if kind and kind not in ("ml", "moneyline", "game"):
            continue
        blob = _norm_name(" ".join(_text(q.get(k)) for k in (
            "team", "title", "yes_sub_title", "player", "selection")))
        yes = _num(q.get("yes_ask") if q.get("yes_ask") is not None else q.get("ask"))
        if yes is None:
            cents = _num(q.get("ask_cents") or q.get("yes_ask_cents"))
            yes = None if cents is None else cents / 100.0
        if yes is None or not 0 < yes < 1:
            continue
        hit_home = home and (home in blob or (home_abbr and home_abbr in blob.split()))
        hit_away = away and (away in blob or (away_abbr and away_abbr in blob.split()))
        if hit_home and not hit_away:
            best["home"] = yes
            best["source"] = "kalshi"
        elif hit_away and not hit_home:
            best["away"] = yes
            best["source"] = "kalshi"
    if best["home"] is None and best["away"] is None:
        return None
    if best["home"] is None and best["away"] is not None:
        best["home"] = 1.0 - best["away"]
    if best["away"] is None and best["home"] is not None:
        best["away"] = 1.0 - best["home"]
    return best


def fetch_kalshi_game_quotes(sport, get=None, ttl=None):
    series = KALSHI_GAME.get(str(sport or "").upper())
    if not series:
        return []
    sport_key = str(sport or "").upper()
    ttl = KALSHI_QUOTE_TTL_S if ttl is None else float(ttl)
    now = time.time()
    if get is None and ttl > 0:
        with _KALSHI_QUOTE_LOCK:
            hit = _KALSHI_QUOTE_CACHE.get(sport_key)
            if hit and now - hit[0] < ttl:
                return [dict(q) for q in hit[1]]
    data = fetch_json(
        "https://api.elections.kalshi.com/trade-api/v2/markets",
        {"series_ticker": series, "status": "open", "limit": 200},
        timeout=8,
        get=get,
    )
    markets = data.get("markets") if isinstance(data.get("markets"), list) else []
    quotes = []
    for m in markets:
        if not isinstance(m, dict):
            continue
        yes = m.get("yes_ask")
        quotes.append({
            "kind": "ml",
            "market": "Moneyline",
            "title": m.get("title") or m.get("yes_sub_title") or "",
            "yes_sub_title": m.get("yes_sub_title") or "",
            "team": m.get("yes_sub_title") or "",
            "yes_ask": None if yes is None else (_num(yes) / 100.0 if _num(yes) and _num(yes) > 1.5 else _num(yes)),
            "ticker": m.get("ticker") or "",
        })
    if get is None and ttl > 0:
        with _KALSHI_QUOTE_LOCK:
            _KALSHI_QUOTE_CACHE[sport_key] = (time.time(), [dict(q) for q in quotes])
    return quotes


def live_prop_bars(props):
    """Attach a 0-100 progress percent. Missing stats stay None."""
    try:
        import prop_lab
    except Exception:
        prop_lab = None
    out = []
    for prop in props or []:
        if not isinstance(prop, dict):
            continue
        row = dict(prop)
        progress = None
        if prop_lab is not None:
            progress = prop_lab.live_progress(row.get("now"), row.get("line"), row.get("side") or "Over")
        row["progress"] = progress
        out.append(row)
    return out


def demo_live_slate():
    """Labeled sample live board for layout when DEMO is on. Not real scores."""
    now = datetime.now(timezone.utc).isoformat()
    return {
        "sample": True,
        "source": "demo",
        "updated_at": now,
        "note": "Sample live board for layout. These are not real scores.",
        "games": [{
            "id": "demo-live-bos-nyk",
            "sport": "NBA",
            "state": "in",
            "detail": "Q3 4:12",
            "clock": "4:12",
            "period": 3,
            "away": {"abbr": "NYK", "name": "New York Knicks", "score": "78"},
            "home": {"abbr": "BOS", "name": "Boston Celtics", "score": "82"},
            "kalshi": {"home": 0.58, "away": 0.42, "source": "demo"},
            "plays": [{
                "id": "demo-play-1",
                "player": "Jayson Tatum",
                "text": "Jayson Tatum makes 26-foot three pointer",
                "points": 3,
                "clock": "4:18",
                "period": 3,
                "away_score": 78,
                "home_score": 82,
                "score": "78-82",
                "team": "BOS",
                "on_slip": True,
            }],
            "props": [{
                "player": "Jayson Tatum",
                "market": "Points",
                "side": "Over",
                "line": 27.5,
                "now": 21,
                "progress": {"now": 21, "line": 27.5, "pct": 76.4, "reached": False},
            }],
        }],
    }
