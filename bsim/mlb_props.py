"""The MLB full-roster sim as a check on the board's MLB player props.

    n = mlb_props.prop_checks(rows, ctx)      # adds r["rsim"] like bsim.engine.prop_checks

Players are built (bsim.mlb.build) from last season's lines (bsim/mlb_history_<year>.json.gz,
made by scripts/mlb_espn_season.py) plus this season's stored rows in props_player_game_logs
(the x_ fields backfill_5wk counts from ESPN's play-by-play). The game comes from the board's
ESPN context: both teams' abbreviations, the probable starters' ESPN ids, and the posted
lineup when there is one (else each team's usual nine).

Markets: Hits, Total Bases (batters) and Strikeouts (starting pitchers), the ones the
walk-forward showed the sim pricing better than the stats model (docs/MLB_SIM.md). Anything
missing (no history, no probable starter, the player not in tonight's nine) leaves the row
alone, so the board falls back to its stats model and light sim.
"""
import glob
import gzip
import json
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np

from . import mlb, mlb_espn

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = 10000
VERSION = 1
# board market -> (who, stat in the sim's output)
MARKETS = {"Hits": ("bat", "H"), "Total Bases": ("bat", "TB"), "Strikeouts": ("pit", "K")}
# Opening day of each season (players' older games count at the sim's prior weight).
SEASON_START = {2026: date(2026, 3, 25), 2027: date(2027, 3, 25)}
_CACHE = {}
_LOCK = threading.Lock()


def _key(name):
    try:
        from names import player_key
        return player_key(name)
    except Exception:
        return " ".join(str(name or "").lower().replace(".", "").split())


def history_rows():
    """Every saved season file's rows (oldest season first)."""
    rows = []
    for p in sorted(glob.glob(os.path.join(HERE, "mlb_history_*.json.gz"))):
        try:
            with gzip.open(p, "rt") as f:
                rows += json.load(f).get("rows") or []
        except (OSError, ValueError):
            continue
    return rows


def recent_rows(since):
    """This season's stored MLB rows from Supabase (empty when it can't be reached)."""
    try:
        import core
        return core._paged("props_player_game_logs", {
            "select": "espn_event_id,game_date,player_id,player_name,team_abbr,home_away,stats",
            "league": "eq.MLB", "game_date": f"gte.{since}", "played": "eq.true",
            "order": "game_date.asc,espn_event_id.asc,player_id.asc"}, cap=120000)
    except Exception:
        return []


def season_start(today):
    return SEASON_START.get(today.year, date(today.year, 3, 25))


def load(today=None, rows=None):
    """(D, names, bat_logs) for today, cached for an hour. rows: pass stored rows directly
    (tests); otherwise history files + Supabase."""
    today = today or datetime.now(timezone.utc).date()
    ck = (today.isoformat(), id(rows) if rows is not None else None)
    with _LOCK:
        hit = _CACHE.get(ck)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
    ss = season_start(today)
    if rows is None:
        rows = history_rows() + recent_rows((ss - timedelta(days=40)).isoformat())
    # one row per (event, player): the newest copy of a game wins
    uniq = {}
    for r in rows:
        uniq[(str(r.get("espn_event_id")), str(r.get("player_id")))] = r
    rows = list(uniq.values())
    bat, pit, hands = mlb_espn.logs_from_rows(rows)
    if not bat or not pit:
        return None
    D = mlb.build(bat, pit, hands, today, ss)
    names = {}
    for r in rows:
        if r.get("player_name") and r.get("player_id"):
            names.setdefault(_key(r["player_name"]), str(r["player_id"]))
    out = (D, names, bat)
    with _LOCK:
        _CACHE.clear()
        _CACHE[ck] = (time.time(), out)
    return out


def game_from_ctx(ctx, home_name, away_name, D, names, bat_logs, today):
    """The sim's game dict from the board's ESPN context for one game, or None."""
    from core import tkey
    abbr = ctx.get("abbr") or {}
    h, a = abbr.get(tkey(home_name)), abbr.get(tkey(away_name))
    pids = ctx.get("probable_ids") or {}
    sp = {}
    for nm, t in ((home_name, h), (away_name, a)):
        pid = (pids.get(tkey(nm)) or {}).get("id")
        if pid:
            sp[t] = str(pid)
    if not h or not a or len(sp) < 2:
        return None
    lineups = {}
    posted = ctx.get("lineup") or {}
    for t in (h, a):
        usual = mlb_espn.usual_lineup(bat_logs, t, today)
        starters = [names.get(k) for k, v in posted.items()
                    if isinstance(v, dict) and v.get("starter") and names.get(k)]
        mine = [p for p in starters if (D["bat"].get(p) or {}).get("t") == t]
        if len(mine) >= 9:
            # posted nine, kept in the usual batting order where known
            order = {p: i for i, p in enumerate(usual)}
            lineups[t] = sorted(mine[:9], key=lambda p: order.get(p, 99))
        elif len(usual) == 9:
            lineups[t] = usual
        else:
            return None
    return {"home": h, "away": a, "lineups": lineups, "sp": sp, "park": mlb_espn.PARK.get(h, h)}


def _arrs(R):
    """{espn id: {stat: per-run array}} for every batter and both starters."""
    out = {}
    for side in R["sides"]:
        for b, st in zip(side["act"], side["stats"]):
            out[str(b["id"])] = {"H": st["H"], "TB": st["TB"]}
    for side in R["sides"]:
        sp, g = side.get("goalie") or {}, side.get("gStats") or {}
        if sp.get("id") is not None and "K" in g:
            out[str(sp["id"])] = {"K": g["K"]}
    return out


def prop_checks(rows, ctx, home_name=None, away_name=None, today=None, n=RUNS, data=None):
    """Adds r["rsim"] to the MLB player props the sim covers. Returns how many it priced."""
    todo = [r for r in rows if r.get("market") in MARKETS and r.get("point") is not None
            and r.get("side") in ("Over", "Under")]
    if not todo:
        return 0
    today = today or datetime.now(timezone.utc).date()
    got = data or load(today)
    if not got:
        return 0
    D, names, bat_logs = got
    home_name = home_name or rows[0].get("home", "")
    away_name = away_name or rows[0].get("away", "")
    g = game_from_ctx(ctx or {}, home_name, away_name, D, names, bat_logs, today)
    if not g:
        return 0
    R = mlb.simulate(D, g, n=n, seed=abs(hash((g["home"], g["away"], today.isoformat()))) % (2 ** 31))
    arrs = _arrs(R)
    priced = 0
    for r in todo:
        pid = names.get(_key(r.get("selection")))
        st = arrs.get(pid) if pid else None
        k = MARKETS[r["market"]][1]
        arr = (st or {}).get(k)
        if arr is None:
            continue
        line = float(r["point"])
        raw_over = float(np.mean(arr > line))
        p = raw_over if r["side"] == "Over" else 1 - raw_over
        r["rsim"] = {"prob": round(p * 100, 1), "median": float(np.median(arr)), "runs": int(len(arr)),
                     "src": "full rosters", "raw_prob": round(p * 100, 2),
                     "raw_over_prob": round(raw_over, 4), "cal_bucket": f"mlb_{k}", "v": VERSION}
        priced += 1
    return priced
