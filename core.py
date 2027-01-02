"""Props AI engine: odds, fair prices, ESPN data, the 5 gates, tracking.

Shared by the Streamlit app (app.py) and the scheduled odds job (jobs/pull.py), so it must
not depend on a running Streamlit page. Secrets come from environment variables first, then
Streamlit secrets.
"""
import copy
import math
import json
import os
import re
import sys
import functools
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from statistics import NormalDist
from zoneinfo import ZoneInfo

import requests

import feeds
import gates
import gates as gate_rules  # apply_checks has a local dict named gates
import grading
import judge
import kalshi_client
import learn as learn_mod
import price_first
import rush_under
import pricing
import profiles
import pull_progress
import signals as signals_mod
import usage_feeds
import bettingpros as _bp_mod
from logutil import log_fail, classify_db_error, note_success, redact, clear_where
from pricing import canonical_prob, decimal, devig, fmt_odds, implied
from names import player_key as _player_key, team_name_key as _team_name_key
from game_rules import (  # noqa: E402,F401  (moved out of core.py; same names here)
    ts, tkey, team_full, same_team, nickname_clash, is_home_side, same_side_team, pkey,
    period_points, team_score, lineup_player_unavailable, efficiency_expected_total,
    scope_params, _player_on_team)
from board_pack import (  # noqa: F401  (moved out of core.py; same names here)
    _BOARD_CONST_KEYS, _BOOK_LINE_KEYS, _MODEL_CHECK_KEYS, _PROFILE_CHECK_KEYS,
    _derived_book_probs, _derived_prices, pack_board_rows, unpack_board_rows,
    compress_board_rows)


import time as _time
LOADED_AT = _time.time()  # app.py reloads this file when it changes on disk


def secret(name, default=""):
    v = os.environ.get(name)
    if v:
        return v
    try:
        import streamlit as st
        return st.secrets.get(name, default)
    except Exception as exc:
        log_fail("secret", exc, level="debug")
        return default


def _stored_size(val):
    """Resident bytes for a cache value, estimated from its pickle.
    Entry-count caps alone did not bound memory: 320 season logs or
    192 odds payloads are each hundreds of MB as live dicts even though
    the count looks small (Streamlit Cloud OOM again after PR #101)."""
    try:
        import pickle as _pickle
        return len(_pickle.dumps(val, 5))
    except Exception:
        return 4096


# ---------- memory guard (Streamlit Cloud OOM prevention) ----------
# Dec 16: the app hit Streamlit Cloud's resource limit twice. Cache
# byte budgets (PR #102) bound what caches retain, but nothing watched
# total process RSS or shed load before the platform killed the app.
# The guard below is that missing circuit breaker: every core cache
# registers itself, RSS is sampled (throttled) on cache inserts and
# board loads, expired entries purge at the warn line, and the largest
# caches are evicted at the evict line -- re-fetching free data later
# is always cheaper than an OOM page. Thresholds are deliberately
# below Streamlit Cloud's ~1GB-class limit and env-tunable.
_CACHE_REGISTRY = []
_MEMORY_GUARD = {"last_check": 0.0, "last_evict": 0.0, "evictions": 0}


def _env_mb(name, default):
    try:
        v = float(os.environ.get(name) or default)
    except (TypeError, ValueError):
        return float(default)
    return v if 100 <= v <= 8192 else float(default)


def memory_thresholds():
    warn = _env_mb("PROPS_MEMORY_WARN_MB", 650)
    evict = _env_mb("PROPS_MEMORY_EVICT_MB", 800)
    if evict <= warn:
        evict = warn + 100
    return warn, evict


def rss_mb():
    """Current resident set size in MB, or None when unavailable.
    /proc VmRSS is the live number; ru_maxrss is only a peak, so it
    is a last resort (it never goes down after a transient)."""
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    try:
        import resource as _resource
        kb = _resource.getrusage(_resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KB, macOS bytes.
        return kb / 1024.0 if kb < 10_000_000 else kb / (1024.0 * 1024.0)
    except Exception:
        return None


def cache_stats():
    """Registered caches: count, summed byte budgets, bytes stored."""
    stored = 0
    for w in _CACHE_REGISTRY:
        try:
            stored += w._stored_bytes()
        except Exception:
            pass
    return {"caches": len(_CACHE_REGISTRY),
            "budget_mb": round(sum(getattr(w, "_budget", 0)
                                   for w in _CACHE_REGISTRY) / 1048576, 1),
            "stored_mb": round(stored / 1048576, 1)}


def evict_caches(reason="memory guard", keep=None):
    """Clear registered caches largest-first until stored bytes halve
    (or all are clear). Returns how many caches were cleared."""
    ranked = []
    for w in _CACHE_REGISTRY:
        if keep is not None and w is keep:
            continue
        try:
            ranked.append((w._stored_bytes(), w))
        except Exception:
            pass
    ranked.sort(key=lambda t: t[0], reverse=True)
    total = sum(n for n, _w in ranked)
    cleared, freed = 0, 0
    for n, w in ranked:
        if total and freed >= total / 2 and cleared:
            break
        try:
            w.clear()
            cleared += 1
            freed += n
        except Exception:
            pass
    # These bounded-but-large memos are intentionally outside the generic
    # cache decorator (they avoid expensive deep copies). They must join
    # the same circuit breaker or an RSS eviction only clears the small
    # decorated caches while the biggest retained payloads stay resident.
    auxiliary = (("_ESPN_DAY_MEMO", "_ESPN_DAY_LOCK"),
                 ("_SNAP_MEMO", "_SNAP_MEMO_LOCK"),
                 ("_BOARD_STORE", "_BOARD_STORE_LOCK"))
    for memo_name, lock_name in auxiliary:
        memo = globals().get(memo_name)
        if hasattr(memo, "clear"):
            lock = globals().get(lock_name)
            try:
                if lock is not None:
                    with lock:
                        memo.clear()
                else:
                    memo.clear()
                cleared += 1
            except Exception:
                pass
    if cleared:
        _MEMORY_GUARD["evictions"] += 1
        _MEMORY_GUARD["last_evict"] = time.time()
        trim_memory()
        log_fail("memory guard",
                 Exception(f"evicted {cleared} caches and auxiliary memos ({reason})"),
                 optional=True)
    return cleared


def memory_guard_check(force=False, rss=None, keep=None):
    """Sample RSS (throttled to once per 15s unless forced) and shed
    cache load before the platform does it for us. Returns a status
    dict; never raises, never trips the data banner."""
    now = time.time()
    if not force and now - _MEMORY_GUARD["last_check"] < 15:
        return {"checked": False}
    _MEMORY_GUARD["last_check"] = now
    cur = rss_mb() if rss is None else rss
    warn, evict = memory_thresholds()
    status = {"checked": True, "rss_mb": None if cur is None else round(cur),
              "warn_mb": warn, "evict_mb": evict, "action": "none",
              **cache_stats()}
    if cur is None:
        return status
    try:
        if cur >= evict:
            status["action"] = "evict"
            status["cleared"] = evict_caches(
                f"RSS {cur:.0f}MB >= {evict:.0f}MB", keep=keep)
        elif cur >= warn:
            status["action"] = "purge-expired"
            for w in _CACHE_REGISTRY:
                try:
                    w._purge_expired()
                except Exception:
                    pass
            trim_memory()
    except Exception as _exc:
        log_fail("memory guard", _exc, optional=True)
    return status


def trim_memory():
    """Return freed arenas to the OS after a big transient (board load,
    slate pull). Python/glibc otherwise hold the peak RSS forever, so
    one 13-game pull keeps the process at its high-water mark and the
    next rerun tips it over Streamlit Cloud's limit."""
    try:
        import gc as _gc
        _gc.collect()
    except Exception:
        pass
    try:
        import ctypes as _ctypes
        _ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


FLIGHT_WAIT_S = 90   # longest one thread waits for another's identical call before making its own


def cache(ttl, max_entries=128, max_bytes=8 * 1024 * 1024):
    """Thread-safe TTL cache, LRU-capped by entries AND resident bytes.

    Large payloads (odds responses, season logs, box scores) are stored
    zlib-compressed pickle and re-inflated per hit: resident cost drops
    roughly 5-10x versus live dicts, and every hit is still an
    independent copy, so callers can't mutate what's cached. Small
    values keep the old deepcopy path. Eviction is LRU until both the
    entry cap and the byte budget fit; a single value bigger than the
    whole budget is returned but not retained."""
    from collections import OrderedDict

    def deco(fn):
        store, lock = OrderedDict(), threading.Lock()
        budget = max(65536, int(max_bytes))
        # key -> (Event, thread) for a call that is running now. A board prices its players
        # side by side, and threads that missed the cache together each fetched the same
        # thing: on Dec 30 2026 the app made 110 game-log requests for 55 players.
        flights = {}

        def _pack(val):
            # pickle once: measure the same bytes we may compress, instead
            # of _stored_size() dumping a second copy of every large value
            try:
                import pickle as _pickle
                raw = _pickle.dumps(val, 5)
            except Exception:
                raw = None
            if raw is not None and len(raw) > 16384:
                try:
                    import zlib as _zlib
                    blob = _zlib.compress(raw, 6)
                    return ("z", blob), len(blob) + 128
                except Exception:
                    pass
            size = len(raw) if raw is not None else _stored_size(val)
            return ("o", copy.deepcopy(val)), size + 128

        def _unpack(packed):
            kind, payload = packed
            if kind == "z":
                import pickle as _pickle
                import zlib as _zlib
                return _pickle.loads(_zlib.decompress(payload))
            return copy.deepcopy(payload)

        def _hit(key, now):
            hit = store.get(key)
            if hit and now - hit[0] < ttl:
                store.move_to_end(key)
                return hit[1]
            if hit:
                store.pop(key, None)
            return None

        def wrapper(*args, **kw):
            key = (args, tuple(sorted(kw.items())))
            now = time.time()
            me, mine, other = threading.get_ident(), None, None
            with lock:
                packed = _hit(key, now)
                if packed is None:
                    other = flights.get(key)
                    if other is None:
                        mine = flights[key] = (threading.Event(), me)
            if packed is None and other is not None and other[1] != me:
                # The same call is already running on another thread: wait for its answer.
                # If it fails, is too big to keep, or takes too long, fetch it here after all.
                other[0].wait(FLIGHT_WAIT_S)
                now = time.time()
                with lock:
                    packed = _hit(key, now)
                    if packed is None and key not in flights:
                        mine = flights[key] = (threading.Event(), me)
            if packed is not None:
                return _unpack(packed)
            try:
                val = fn(*args, **kw)
            finally:
                if mine is not None:
                    with lock:
                        if flights.get(key) is mine:
                            flights.pop(key, None)
                    mine[0].set()
            now = time.time()
            packed, size = _pack(val)
            if size <= budget:
                with lock:
                    for k in [k for k, v in store.items()
                              if now - v[0] >= ttl]:
                        store.pop(k, None)
                    store[key] = (now, packed, size)
                    store.move_to_end(key)
                    total = sum(v[2] for v in store.values())
                    while store and (len(store) > max(1, int(max_entries))
                                     or total > budget):
                        _k, _v = store.popitem(last=False)
                        total -= _v[2]
            # Circuit breaker: if total RSS is nearing the platform
            # limit, shed other caches now instead of OOMing later.
            # Throttled inside; keep=this cache so the value just
            # computed (often the board being rendered) survives.
            try:
                memory_guard_check(keep=wrapper)
            except Exception:
                pass
            return val

        def clear_matching(pred):
            with lock:
                for k in [k for k in store if pred(k)]:
                    store.pop(k, None)

        def clear():
            with lock:
                store.clear()

        def _stored_bytes():
            with lock:
                return sum(v[2] for v in store.values())

        def _purge_expired():
            cutoff = time.time() - ttl
            with lock:
                for k in [k for k, v in store.items() if v[0] <= cutoff]:
                    store.pop(k, None)
        wrapper.clear = clear
        wrapper.clear_matching = clear_matching
        wrapper._store = store  # tests / memory audits
        wrapper._budget = budget
        wrapper._max_entries = max(1, int(max_entries))
        wrapper._stored_bytes = _stored_bytes
        wrapper._purge_expired = _purge_expired
        wrapper.__wrapped__ = fn
        wrapper.__name__ = getattr(fn, "__name__", "cached")
        _CACHE_REGISTRY.append(wrapper)
        return wrapper
    return deco


ODDS_KEY = secret("ODDS_API_KEY")      # the-odds-api.com
GEMINI_KEY = secret("GEMINI_API_KEY")  # aistudio.google.com
SB_URL = str(secret("SUPABASE_URL") or "").strip().rstrip("/")
SB_KEY = str(secret("SUPABASE_KEY") or "").strip()  # the SECRET key (server-side only)
SB_ON = bool(SB_URL and SB_KEY)


def key_kind(key=None):
    """Classify a Supabase key WITHOUT logging it: secret / publishable /
    service_role / anon / unknown. Lets error messages say 'swap the key'
    only when swapping is actually the fix."""
    k = str(SB_KEY if key is None else key or "").strip()
    if k.startswith("sb_secret_"):
        return "secret"
    if k.startswith("sb_publishable_"):
        return "publishable"
    if k.startswith("eyJ"):
        try:
            import base64
            payload = k.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            role = json.loads(base64.urlsafe_b64decode(payload)).get("role")
            if role in ("service_role", "anon"):
                return role
        except Exception:
            pass
    return "unknown" if k else "missing"


def parse_credits(v):
    """Odds API credits-left as int, or None when unknown/garbage.
    Automatic pulls must fail CLOSED on None (see jobs/pull.py)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return int(f)

BASE = "https://api.the-odds-api.com/v4/sports"
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
ESPN_WEB = "https://site.web.api.espn.com/apis/common/v3/sports"
LOCAL_TZ = ZoneInfo("America/New_York")
MIN_BOOKS = 3
N = NormalDist()

_NBA_PROPS = ["player_points", "player_rebounds", "player_assists", "player_threes"]
_NFL_PROPS = ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"]
SPORTS = {  # (Odds API key, ESPN path, prop markets the multi-game scan pulls)
    "NBA": ("basketball_nba", "basketball/nba", _NBA_PROPS),
    "NHL": ("icehockey_nhl", "hockey/nhl", ["player_shots_on_goal", "player_points"]),
    "NFL": ("americanfootball_nfl", "football/nfl", _NFL_PROPS),
    "NCAAB": ("basketball_ncaab", "basketball/mens-college-basketball", ["player_points"]),
    "NCAAF": ("americanfootball_ncaaf", "football/college-football", ["player_pass_yds"]),
    "MLB": ("baseball_mlb", "baseball/mlb",
            ["batter_hits", "pitcher_strikeouts", "batter_total_bases"]),
}
# Every prop market the single-game view can pull. Each one costs API credits per game,
# so the sidebar lets you pick; the first ones listed are on by default.
PROP_MARKETS = {
    "NBA": _NBA_PROPS + ["player_points_rebounds_assists", "player_points_rebounds",
                         "player_points_assists", "player_rebounds_assists", "player_blocks",
                         "player_steals", "player_turnovers"],
    "NHL": ["player_shots_on_goal", "player_points", "player_assists", "player_goals",
            "player_total_saves", "player_blocked_shots", "player_power_play_points"],
    # Receptions sit with the default NFL markets (Dec 20 2026: Justin wants to see and track
    # them; the scheduled pull already takes them).
    "NFL": _NFL_PROPS[:3] + ["player_receptions"] + _NFL_PROPS[3:]
           + ["player_rush_reception_yds", "player_pass_tds", "player_pass_completions"],
    "NCAAB": ["player_points", "player_rebounds", "player_assists", "player_threes"],
    "NCAAF": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"],
    "MLB": ["batter_hits", "pitcher_strikeouts", "batter_total_bases"],
}
DEFAULT_PROPS = {"NBA": 5, "NHL": 4, "NFL": 5, "NCAAB": 4, "NCAAF": 4, "MLB": 3}
# A saved market list that is exactly an older default gets the markets added since, once:
# a list you chose yourself is left alone.
OLD_DEFAULT_PROPS = {"NFL": [_NFL_PROPS]}


def upgrade_saved_markets(sport, saved):
    """A saved prop-market list, with the current default markets added when it is an old default."""
    if not isinstance(saved, list):
        return saved
    for old in OLD_DEFAULT_PROPS.get(sport, []):
        if list(saved) == list(old):
            new = PROP_MARKETS[sport][:DEFAULT_PROPS[sport]]
            return list(saved) + [m for m in new if m not in saved]
    return saved
OUTDOOR_SPORTS = {"NFL", "MLB", "NCAAF"}
B2B_SPORTS = {"NBA", "NHL", "NCAAB"}
SPREAD_SPORTS = {"NFL", "NBA", "NCAAB", "NCAAF"}

MARKET_NAMES = {
    "h2h": "Moneyline", "spreads": "Spread", "totals": "Game Total",
    "player_pass_yds": "Pass Yds", "player_rush_yds": "Rush Yds",
    "player_reception_yds": "Rec Yds", "player_anytime_td": "Anytime TD",
    "player_receptions": "Receptions", "player_rush_reception_yds": "Rush+Rec Yds",
    "player_pass_tds": "Pass TDs", "player_pass_completions": "Completions",
    "player_points": "Points", "player_rebounds": "Rebounds",
    "player_assists": "Assists", "player_threes": "3PM",
    "player_points_rebounds_assists": "Pts+Reb+Ast", "player_points_rebounds": "Pts+Reb",
    "player_points_assists": "Pts+Ast", "player_rebounds_assists": "Reb+Ast",
    "player_blocks": "Blocks", "player_steals": "Steals", "player_turnovers": "Turnovers",
    "player_shots_on_goal": "Shots on Goal", "player_goals": "Goals",
    "player_total_saves": "Saves", "player_blocked_shots": "Blocked Shots",
    "player_power_play_points": "PP Points",
    "batter_hits": "Hits", "pitcher_strikeouts": "Strikeouts",
    "batter_total_bases": "Total Bases",
}
# Team props: team totals plus first-half / first-quarter / first-period lines.
MARKET_NAMES.update({
    "team_totals": "Team Total",
    "h2h_h1": "1H Moneyline", "spreads_h1": "1H Spread", "totals_h1": "1H Total",
    "h2h_q1": "1Q Moneyline", "spreads_q1": "1Q Spread", "totals_q1": "1Q Total",
    "totals_p1": "1P Total",
})
TEAM_PROPS = {  # what "Team props" pulls per sport (each market costs API credits per game)
    "NBA": ["team_totals", "spreads_h1", "totals_h1", "h2h_h1", "spreads_q1", "totals_q1"],
    "NCAAB": ["team_totals", "spreads_h1", "totals_h1", "h2h_h1"],
    "NFL": ["team_totals", "spreads_h1", "totals_h1", "h2h_h1", "spreads_q1", "totals_q1"],
    "NCAAF": ["team_totals", "spreads_h1", "totals_h1", "h2h_h1"],
    "NHL": ["team_totals", "totals_p1"],
    "MLB": ["team_totals"],
}
PERIODS = {"1H": 0.5, "1Q": 0.25, "1P": 1 / 3}
BASE_OF = {"Moneyline": "Moneyline", "Spread": "Spread", "Total": "Game Total", "Game Total": "Game Total",
           "Team Total": "Team Total"}


def split_market(mk):
    """'1H Spread' -> ('1H', 'Spread'); 'Team Total' -> (None, 'Team Total'); props -> (None, mk)."""
    head, _, rest = (mk or "").partition(" ")
    if head in PERIODS and rest in BASE_OF:
        return head, BASE_OF[rest]
    return None, BASE_OF.get(mk, mk)


def base_market(mk):
    return split_market(mk)[1]


TEAM_MARKETS = {"Moneyline", "Spread", "Game Total", "Team Total"} | {
    v for k, v in MARKET_NAMES.items() if k.endswith(("_h1", "_q1", "_p1"))}
WEATHER_MARKETS = {"Game Total", "Pass Yds", "Rec Yds", "Hits", "Total Bases"}

# How much a stat swings game to game, used to compare books that hang different lines
# (e.g. 265.5 vs 270.5). Player stats swing roughly with the square root of the line
# (a 2.5-assist player varies far less than a 9.5-assist one); game lines use a fixed spread.
SIGMA_K = {
    # Refit Dec 17 2026 from props_player_game_logs (within-player SD / sqrt(mean),
    # NBA 259 players 8+ games at 15+ min, NHL 639 skaters/goalies 8+ games, NFL 752
    # players 4+ games -- scripts/sigma_fit.sql). The old priors had NBA points too
    # narrow (1.3 vs 1.6 fitted) and rebounds/assists too wide (1.3/1.2 vs 1.08/1.04);
    # NHL saves (1.1 vs 1.53) and NFL rush yards (2.6 vs 4.1) were far too narrow.
    # NFL is five weeks of data, so it moved halfway; the rest took the fit.
    "player_pass_yds": 4.4, "player_rush_yds": 3.4, "player_reception_yds": 3.6,
    "player_points": 1.6, "player_rebounds": 1.1, "player_assists": 1.05, "player_threes": 0.95,
    "player_points_rebounds_assists": 1.55, "player_points_rebounds": 1.55,
    "player_points_assists": 1.55, "player_rebounds_assists": 1.1, "player_blocks": 0.8,
    "player_steals": 0.95, "player_turnovers": 0.95, "player_shots_on_goal": 1.0,
    "player_total_saves": 1.5, "player_blocked_shots": 0.9, "player_receptions": 0.95,
    "player_rush_reception_yds": 3.5, "player_pass_tds": 0.8, "player_pass_completions": 1.0,
    "pitcher_strikeouts": 0.9,
}
SIGMA_FIXED = {
    "totals": {"NFL": 13, "NCAAF": 15, "NBA": 18, "NCAAB": 16, "MLB": 3.2, "NHL": 1.9},
    "spreads": {"NFL": 13.5, "NCAAF": 15, "NBA": 12, "NCAAB": 11},
}

# Sharp books and exchanges set the most accurate lines, so they count more.
# Novig and ProphetX are the exception: on graded props Dec 13-23 2026 (27,000
# rows each) both were less accurate than the plain consensus, before and after
# Dec 20, so they count half and stay out of the sharp number (NOT_SHARP).
BOOK_WEIGHT = {"pinnacle": 3.0, "betonlineag": 1.5, "lowvig": 1.5,
               "kalshi": 2.0, "novig": 0.5, "prophetx": 0.5, "betopenly": 1.5, "limitless": 1.5}
NOT_SHARP = {"novig", "prophetx"}
# Exchanges charge fees on top of the price, so they feed the fair odds but aren't
# shown as the "best price".
EXCHANGES = {"kalshi", "novig", "prophetx", "betopenly", "limitless", "polymarket"}
# Line sources: feed the consensus and the market projection, but are not a
# sportsbook you can bet at this price (never "best odds", never one of the
# MIN_BOOKS real books a market needs). Underdog pick'em lines (underdog_feed).
LINE_SOURCES = {"underdog"}
BOOK_WEIGHT["underdog"] = 0.5
# Books you can actually bet at. Every book still feeds the consensus; only
# these may be the headline "best price" (and so the price the Price gate,
# EV and Kelly use). Graded props Dec 12-17 2026: Bovada was the best price
# on 7,000 of 12,000 rows and its books-clear picks ran -4.5%, while FanDuel
# / BetRivers / Coolbet / Circa books-clear picks ran +9% to +13% -- an
# offshore outlier price you cannot take is noise in the headline. Setting
# "my_books" (Settings -> Books you can bet at) overrides; empty = all.
MY_BOOKS_DEFAULT = {  # Odds API keys; Justin bets from Massachusetts
    # The seven books licensed in Massachusetts (checked Dec 29 2026; espnbet is theScore Bet).
    # BetRivers and Hard Rock aren't, and BetRivers was half of the best-price picks.
    "justin": ("draftkings", "fanduel", "betmgm", "williamhill_us",
               "fanatics", "espnbet", "ballybet"),
    "standard": (),
}
_MY_BOOKS_MEMO = {"t": 0.0, "v": None}


def my_books(profile_id=None):
    """Set of Odds API book keys allowed to headline a price, or an empty set for 'any'."""
    now = time.time()
    if _MY_BOOKS_MEMO["v"] is None or now - _MY_BOOKS_MEMO["t"] > 300:
        raw = None
        try:
            raw = setting("my_books")
        except Exception:
            raw = None
        try:
            v = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            v = None
        _MY_BOOKS_MEMO.update(t=now, v=v if isinstance(v, list) else None)
    v = _MY_BOOKS_MEMO["v"]
    if isinstance(v, list):
        return {str(b).strip().lower() for b in v if str(b).strip()}
    pid = profile_id
    if pid is None:
        try:
            pid = active_profile().get("id")
        except Exception:
            pid = "standard"
    return set(MY_BOOKS_DEFAULT.get(pid, ()))
LEARNED_WEIGHT = {}  # filled from the track record once enough picks are graded
# How much the game simulation moves the stats model's chance on a prop. Doubled
# Dec 25 2026: on the newest 74 of 184 graded games, together with the season,
# home/away and opponent weights in model.BASE_W, it cut the model's squared
# error by 0.0023 (95% range 0.0013 to 0.0033) against 0.25 with learning on.
# Replayed on past seasons too (scripts/engine_weight_replay.py, SIM_REVIEW.md):
# better in all 10 league-seasons. 0.75 was not adopted: it only won when the
# sim was told exactly who sat out.
SIM_W = 0.5  # keep the same as learn.SIM_W
RSIM_SPORTS = {"NFL", "NBA", "NHL"}  # props priced by the full-roster simulator (bsim)
# MLB Hits / Total Bases / Strikeouts from the plate-appearance sim (bsim/mlb_props.py). It
# beat the stats model on all three in the 2025 and 2026 walk-forwards (docs/MLB_SIM.md);
# it needs the season history file and probable starters, and leaves a row alone without them.
MLB_FULL_SIM = True


def book_weight(book):
    return BOOK_WEIGHT.get(book, 1.0) * LEARNED_WEIGHT.get(book, 1.0)


def _finite_prob(v):
    """Probability (0-1) or None; NaN (pandas NULL) falls through."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    v = v / 100.0 if v > 1 else v
    return v if 0 < v < 1 else None


def market_anchor(r):
    """The no-vig market chance (0-1) a board row is calibrated against.
    prob_market / market_prob / prob are PERCENT fields on board rows."""
    for k in ("prob_market", "market_prob", "prob"):
        p = _pct_prob(r.get(k))
        if p is not None:
            return p
    return None


def _pct_prob(v):
    """Probability (0-1) from a field stored in PERCENT (prob, prob_market,
    market_prob, model/sim "prob"), or None.

    _finite_prob guesses the unit (above 1 means percent), so a long shot
    whose percent is under 1 (0.7% at +9900) was read as a 70% chance and
    shipped EVs like +6,900%. Percent fields always divide by 100."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    v = v / 100.0
    return v if 0 < v < 1 else None




def prob_meta(r):
    """Saved-probability metadata for picks/outcomes: final canonical +
    calibrated + raw sim + calibration bucket key. Stored in book_probs
    under _meta_ keys (no schema change needed; learn._book_probs skips
    them) and mirrored to optional columns when the DB has them."""
    stamp_canonical(r)
    sim = r.get("sim") or {}
    # Only full-roster (bsim) probs may train the bsim CAL refit; light-sim
    # probs are a different simulator and would contaminate the curve.
    if sim.get("src") != "full rosters":
        sim = {}
    sim_p = _pct_prob(sim.get("prob"))
    meta = {
        "_meta_p_canonical": _finite_prob(r.get("p_canonical")),
        "_meta_p_cal": _finite_prob(r.get("p_cal")),
        # Before the market guard (learn.guard): what fit_guard learns from.
        "_meta_p_pre_guard": _finite_prob(r.get("p_pre_guard")),
        # Before the big-gap fade (learn.fade): what fit_fade learns from.
        "_meta_p_pre_fade": _finite_prob(r.get("p_pre_fade")),
        "_meta_p_pre_sim_share": _finite_prob(r.get("p_pre_sim_share")),
        "_meta_p_pre_move": _finite_prob(r.get("p_pre_move")),
        # Before the player / teammates-out offsets: what fit_player_bias learns from.
        "_meta_p_pre_player": _finite_prob(r.get("p_pre_player")),
        "_meta_mates_out": int(r["mates_out_n"]) if isinstance(r.get("mates_out_n"), int) else None,
        # Who was out (player keys) and the model's measured with/without effect,
        # so learn.fit_player_bias can learn which absences really move teammates.
        "_meta_mates_out_keys": list(r["mates_out_keys"]) if isinstance(r.get("mates_out_keys"), list) else None,
        "_meta_opp_out_keys": list(r["opp_out_keys"]) if isinstance(r.get("opp_out_keys"), list) else None,
        "_meta_sim_adj_prob": _finite_prob(r.get("sim_adj_prob")),
        "_meta_pair_shrunk": (round(sum(_num(e.get("shrunk")) or 0 for e in (r.get("model") or {}).get("pair") or []), 4)
                              if isinstance(r.get("model"), dict) and (r["model"].get("pair") or []) else None),
        # Blocking checks' pass/fail, so learn.fit_check_value can tell
        # which checks actually separate winners from losers.
        "_meta_checks": ({c["key"]: c["status"][0] for c in r["profile_checks"]
                          if isinstance(c, dict) and c.get("key") and (c.get("blocks") or c.get("demoted"))
                          and c.get("status") in ("pass", "fail")}
                         if isinstance(r.get("profile_checks"), list) else None) or None,
        "_meta_anchor_cal": _pct_prob(r.get("anchor_cal")),
        "_meta_move_edge_w": _num(r.get("move_edge_w")),
        "_meta_sim_share_w": _num(r.get("sim_share_w")),
        # BettingPros' chance for this side and our number before its share (learn.fit_bp_share).
        "_meta_bp_prob": _finite_prob(r.get("bp_prob")),
        "_meta_p_pre_bp_share": _finite_prob(r.get("p_pre_bp_share")),
        "_meta_bp_share_w": _num(r.get("bp_share_w")),
        # Before the calibration nudge (learn.nudge): what fit_nudge learns from.
        "_meta_p_pre_nudge": _finite_prob(r.get("p_pre_nudge")),
        # The app's own number while the safety switch ships the books' (judge.update_switch).
        "_meta_p_pre_switch": _finite_prob(r.get("p_pre_switch")) if r.get("switch_on") else None,
        # The test model's pre-game chance (shadow_trainer.board_shadow_prob).
        "_meta_shadow_prob": _finite_prob(r.get("shadow_prob")),
        # Point-in-time opportunity signal; evaluated in Shadow Trainer only.
        "_meta_role_shift": (r.get("role_shift_feature")
                             if isinstance(r.get("role_shift_feature"), dict) else None),
        # Post-CAL sim prob (the refit learns a residual on this; see sim_cal.py).
        "_meta_raw_sim_prob": round(sim_p, 4) if sim_p is not None else None,
        # True pre-CAL raw + dfs bucket (stamped by bsim.engine.prop_checks;
        # before that stamp existed these were always None and the sim CAL
        # refit had no usable rows). raw_true is this side's raw chance;
        # raw_over is over-space, the space dfs.calibrate operates in.
        # raw_prob is stamped in PERCENT (bsim.engine); _finite_prob guessed
        # the unit and read a 0.75% long shot as 75%.
        "_meta_sim_raw_true": _pct_prob(sim.get("raw_prob")),
        "_meta_sim_raw_over": _finite_prob(sim.get("raw_over_prob")),
        "_meta_cal_bucket": sim.get("cal_bucket"),
        # Simulator generation (bsim.engine.SIM_VERSION); sim_cal skips older ones.
        "_meta_sim_v": sim.get("v"),
        "_meta_sim_lv": sim.get("lv"),      # the light sim's own generation (sim.VERSION)
        "_meta_cal_key": f"{r.get('sport') or ''}|{r.get('market') or ''}|{r.get('side') or ''}",
        # Market microstructure at log time (display/learning diagnostics;
        # no verdict reads these back). Lets CLV/calibration be sliced by
        # steam/stale/agreement later without a schema change.
        "_meta_move_pp": _num(r.get("move_pp")),
        "_meta_move_velocity_pp_hr": _num(r.get("move_velocity_pp_hr")),
        "_meta_spread_pp": _num(r.get("spread_pp")),
        "_meta_agreement": r.get("agreement"),
        "_meta_books": int(r["books"]) if isinstance(r.get("books"), (int, float)) else None,
        "_meta_ev": _num(r.get("ev")),
        "_meta_quote_at": r.get("_quote_at") or r.get("quote_at"),
        "_meta_best_quote_at": r.get("best_quote_at"),
        "_meta_second_gap_pp": _num(r.get("second_gap_pp")),
        # Market anchor pieces: the full no-vig consensus before the sharp tilt,
        # the sharp-book consensus, how many sharp books priced it, and Kalshi's
        # de-vigged quote. learn.fit_sharp_anchor picks the tilt from these.
        "_meta_consensus_prob": _pct_prob(r.get("prob_consensus")),
        "_meta_sharp_prob": _pct_prob(r.get("prob_sharp")),   # stored in percent
        "_meta_sharp_books": int(r["sharp_books"]) if isinstance(r.get("sharp_books"), (int, float))
        and r.get("sharp_books") else None,
        "_meta_kalshi_fair": _finite_prob((r.get("kalshi") or {}).get("fair"))
        if isinstance(r.get("kalshi"), dict) else None,
        "_meta_sharp_anchor_w": _num(r.get("sharp_anchor_w")),
        "_meta_books_clear": (True if r.get("books_clear") else False) if "books_clear" in r else None,
        "_meta_books_need": _num(r.get("books_need")),
        "_meta_steam": True if signals_mod.steam_flag(r) else None,
        "_meta_stale": True if signals_mod.stale_flag(r) else None,
        # Officials crew (assignment only; no tendency claim). Recorded so
        # crew tendencies can be learned from our own graded rows later.
        "_meta_officials": [o.get("name") for o in (r.get("_officials") or [])
                            if isinstance(o, dict) and o.get("name")] or None,
    }
    return {k: v for k, v in meta.items() if v is not None}


def _push_q(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and 0 <= v < 1 else None


def _push_estimate(r, bm, point):
    """Normal-approx push mass for a whole line with no sim/model number
    (bsim never stamps one): P(stat lands exactly on the line) from the
    projection and the market's usual swing. An estimate, labeled as one
    wherever it is used; still far closer than claiming q=0."""
    sport = r.get("sport")
    period, _ = split_market(r.get("market"))
    scale = math.sqrt(PERIODS.get(period, 1.0))
    mu = _num((r.get("model") or {}).get("proj"))
    if mu is None:
        mu = _num(r.get("proj"))
    if bm == "Spread" or bm == "Moneyline":
        line = -float(point or 0)
        sd = (SIGMA_FIXED.get("spreads", {}).get(sport)
              or SIGMA_FIXED.get("totals", {}).get(sport) or 12.0) * scale
        mu = mu if mu is not None else line
    elif bm in ("Game Total", "Team Total"):
        line = float(point)
        sd = (SIGMA_FIXED.get("totals", {}).get(sport) or 12.0) * scale
        if bm == "Team Total":
            sd *= 0.62
        mu = mu if mu is not None else line
    else:
        line = float(point)
        key = {v: k for k, v in MARKET_NAMES.items()}.get(r.get("market"))
        sd = sigma_for(key, sport, max(abs(line), 0.5)) if key else None
        sd = sd or max(0.8, 1.2 * math.sqrt(max(abs(line), 0.5)))
        mu = mu if mu is not None else line
    if not sd:
        return None
    q = N.cdf((line + 0.5 - mu) / sd) - N.cdf((line - 0.5 - mu) / sd)
    return min(max(q, 0.0), 0.95)


def push_info(r):
    """(push chance q 0-1 or None, source) for a row. Leg probabilities
    are push-CONDITIONAL (a push refunds), so EV needs q separately.
    Half-lines and settled-tie moneylines are exactly 0; whole lines take
    the model/sim mass when stamped, else a labeled estimate. A stamped
    push_prob from an older board is honored only while the line is still
    whole -- a line change must not inherit the old line's q."""
    if not isinstance(r, dict):
        return None, "unknown"
    bm = base_market(r.get("market"))
    point = r.get("point")
    try:
        point = float(point) if point is not None else None
    except (TypeError, ValueError):
        point = None
    if bm == "Moneyline" and r.get("sport") not in ("NFL", "NCAAF"):
        return 0.0, "zero"          # OT/shootout settles the tie
    if point is not None and not point.is_integer():
        return 0.0, "zero"          # half-line cannot push
    if point is None and bm != "Moneyline":
        return 0.0, "zero"          # Yes/No, anytime TD: no line to land on
    q = _push_q((r.get("model") or {}).get("push_prob")) \
        if isinstance(r.get("model"), dict) else None
    if q is not None:
        return q, "model"
    sim = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    q = _num(sim.get("push"))                # sim.push is a percent
    if q is not None and 0 < q < 100:
        return min(q / 100.0, 0.95), "sim"
    q = _push_q(r.get("push_prob"))
    if q is not None and not r.get("push_est"):
        return q, "stamped"
    q = _push_estimate(r, bm, point)
    return (q, "estimate") if q is not None else (None, "unknown")


def push_prob(r):
    """Push chance (0-1) or None when it cannot even be estimated."""
    return push_info(r)[0]


def stamp_canonical(r):
    """Stamp the ONE shipped probability onto every field that carries it.

    p_cal (calibrated model vs market anchor) is the source. prob,
    true_prob, prob_canonical and p_canonical all mirror it, and ev is
    recomputed from it, so cards, sorting, Kelly, parlays, saved picks
    and grading can never show a second, divergent number. The old
    market/model blend survives only as the labeled diagnostic
    prob_blend (first pre-unify value wins, so refreshes keep it honest).
    """
    p = canonical_prob(r)
    if p is not None:
        pct = round(p * 100, 1)
        old = _pct_prob(r.get("prob"))
        if old is not None and abs(old - p) > 0.0005 and "prob_blend" not in r:
            r["prob_blend"] = round(old * 100, 1)
        if r.get("model_only") and r.get("p_cal") is None:
            # No shipped number exists; stamping the mirrors would make
            # a model-only estimate masquerade as canonical. prob + ev
            # still update so parlay/display math stays honest.
            for k in ("p_canonical", "prob_canonical", "true_prob"):
                r.pop(k, None)
        else:
            r["p_canonical"] = round(p, 4)
            r["prob_canonical"] = pct
            r["true_prob"] = pct
        r["prob"] = pct
        q, src = push_info(r)
        if q is None:
            r.pop("push_prob", None)
            r["push_unknown"] = True
        else:
            r["push_prob"] = round(q, 4)
            r["push_est"] = src == "estimate"
            r.pop("push_unknown", None)
        if r.get("price") is not None:
            try:
                # p is push-conditional: a push refunds, so EV scales by
                # the no-push chance. Unknown q keeps the old number and
                # the push_unknown flag says it is approximate.
                r["ev"] = round((1 - (q or 0.0)) * (p * decimal(r["price"]) - 1) * 100, 1)
            except (TypeError, ValueError):
                pass
    return p


# Prop markets that also come as alternate lines (The Odds API "<market>_alternate").
NO_ALTS = {"player_anytime_td", "player_pass_tds", "batter_hits", "pitcher_strikeouts",
           "batter_total_bases"}


def with_alts(markets):
    return list(markets) + [f"{m}_alternate" for m in markets if m not in NO_ALTS]


# Position groups for defense-vs-position (from ESPN position abbreviations).

# Stat names used in ESPN box scores / game logs, per market. Alternatives are tried in
# order; a "+" alternative only counts when every part of it is there.
_REB = ("totalRebounds", "rebounds")
STAT_KEYS = {
    "Points": ["points", "goals+assists"], "Rebounds": ["rebounds", "totalRebounds"],
    "Assists": ["assists"],
    "3PM": ["threePointFieldGoalsMade-threePointFieldGoalsAttempted", "threePointFieldGoalsMade"],
    "Pts+Reb+Ast": [f"points+{r}+assists" for r in _REB],
    "Pts+Reb": [f"points+{r}" for r in _REB], "Pts+Ast": ["points+assists"],
    "Reb+Ast": [f"{r}+assists" for r in _REB],
    "Blocks": ["blocks"], "Steals": ["steals"], "Turnovers": ["turnovers"],
    "Shots on Goal": ["shotsTotal", "shotsOnGoal", "shots"], "Goals": ["goals"], "Saves": ["saves"],
    "Blocked Shots": ["blockedShots"], "PP Points": ["powerPlayGoals+powerPlayAssists"],
    "Pass Yds": ["passingYards", "passing_yards"], "Rush Yds": ["rushingYards", "rushing_yards"],
    "Rec Yds": ["receivingYards", "receiving_yards"],
    "Receptions": ["receptions"], "Pass TDs": ["passingTouchdowns", "passing_tds"],
    "Completions": ["completions"],
    "Rush+Rec Yds": ["rushingYards+receivingYards", "rushing_yards+receiving_yards",
                     "receivingYards", "rushingYards"],
    "Anytime TD": ["rushingTouchdowns+receivingTouchdowns", "rushing_tds+receiving_tds",
                   "receivingTouchdowns", "rushingTouchdowns"],
    "Hits": ["hits"], "Strikeouts": ["p_strikeouts"], "Total Bases": ["totalBases"],
}


# ---------- helpers ----------
# implied, decimal, fmt_odds, and devig live in pricing.py and are re-exported above.


def sigma_for(mk, sport, line):
    if mk in SIGMA_K:
        return max(0.8, SIGMA_K[mk] * max(line, 0.5) ** 0.5)
    return SIGMA_FIXED.get(mk, {}).get(sport)


def _safe_request_error(exc):
    """Same requests exception type/status, but with the credential
    scrubbed from its message: requests embeds the full URL (apiKey
    included) in HTTPError/ConnectionError strings, and callers show
    str(e) in the app, logs, and failure pushes. response is kept so
    status checks (e.response.status_code) keep working."""
    return type(exc)(redact(exc), response=getattr(exc, "response", None))


@cache(300, max_entries=96, max_bytes=24*1024*1024)
def get(url, **params):
    """Cached for 5 minutes so re-runs don't burn API credits."""
    try:
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        raise _safe_request_error(e) from None
    import sys as _sys
    text = getattr(r, "text", None)
    data = (json.loads(text, object_hook=lambda d: {
        _sys.intern(k): v for k, v in d.items()})
        if text else r.json())
    return data, r.headers.get("x-requests-remaining")


def get_obj(url, **params):
    """get() for feeds that answer with a JSON object (ESPN). An answer of any other shape is
    raised as an error, so the caller's except path handles it like a failed request instead
    of a page crashing on data.get (Scan died this way when the news feed answered oddly)."""
    data, remaining = get(url, **params)
    if not isinstance(data, dict):
        raise ValueError(f"unexpected reply ({type(data).__name__}) from {url.split('?')[0][-60:]}")
    return data, remaining


def evict_cached_odds(event_id=None):
    """Drop cached Odds API event quotes (one game's, or all) without
    nuking the whole get() cache. Refresh used to get.clear() before
    every game, which also threw away the ESPN injuries/news/weather
    responses the next games were about to reuse, so a 9-game refresh
    re-downloaded the league injury report 9 times."""
    def _odds(key):
        url = key[0][0] if key and key[0] else ""
        return "/events/" in url and (event_id is None
                                      or f"/events/{event_id}/" in url)
    get.clear_matching(_odds)


def sb(method, table, params=None, json=None, prefer=None):
    """Tiny Supabase REST client."""
    h = {"apikey": SB_KEY, "Content-Type": "application/json"}
    if SB_KEY.startswith("eyJ"):  # legacy JWT-style keys also go in Authorization
        h["Authorization"] = f"Bearer {SB_KEY}"
    if prefer:
        h["Prefer"] = prefer
    try:
        r = requests.request(method, f"{SB_URL}/rest/v1/{table}", params=params, json=json,
                             headers=h, timeout=20)
    except Exception as exc:
        # Timeouts/connection errors carry no table tag, so a later
        # success could never clear their banner entry (Dec 16 screenshot:
        # boards loaded, "core.read_chunk" warning stuck for an hour).
        exc.db_table = table
        raise
    if r.status_code >= 400:
        # Attach PostgREST status/code/message (never the key) so callers
        # can tell bad-key (401) from table-permission/RLS (403) from
        # missing table/column (404/400) instead of guessing from str(e),
        # which for HTTPError carries none of the response body.
        err = requests.HTTPError(f"Supabase {method} {table} HTTP {r.status_code}", response=r)
        err.status_code = r.status_code
        err.db_table = table
        try:
            body = r.json()
            if isinstance(body, dict):
                err.db_code = body.get("code")
                err.db_message = body.get("message") or body.get("hint") or body.get("details")
        except Exception:
            err.db_code = err.db_message = None
        raise err
    note_success(table)
    if not getattr(r, "text", None):
        return r.json() if getattr(r, "content", None) else None
    # Intern dict keys while parsing: a night of boards is ~500k row
    # dicts, and json.loads otherwise allocates a fresh copy of every
    # key string ("book_lines", "prob", ...) for every row.
    # The json= parameter shadows the json module in here, so use an
    # alias: json.loads on None broke every Supabase read on Dec 17.
    import json as _jsonmod
    import sys as _sys
    return _jsonmod.loads(r.text, object_hook=lambda d: {
        _sys.intern(k): v for k, v in d.items()})


# ---------- settings you can change from the app (stored in Supabase) ----------
_SETTINGS = {"t": 0.0, "v": {}, "gen": 0, "local": {}, "retry_at": 0.0}
SETTINGS_RETRY_S = 5  # after a failed read, serve the last values this long before asking again
_SETTINGS_LOCK = threading.Lock()
# Big snapshot values parked in props_settings (MoneyPuck lines/teams,
# NFL usage, sim CAL, NFL team stats). The bulk settings read used to
# drag every one of them over the wire once a minute per session even
# though the app reads most from CSV seeds and the rest at most daily.
# They are excluded from the bulk read and fetched per key, cached
# 5 minutes; setting_fresh() still bypasses for read-merge-write.
BIG_SETTING_KEYS = frozenset({
    "moneypuck_lines_2026", "moneypuck_teams_2026",
    "nfl_usage_snapshot_v1", "nfl_team_stats_2026", "sim_cal_v1",
    # pull-job-only blobs (shadow state can reach MBs; alert ledger ~220KB):
    # the app never reads them, so they must not ride the per-minute bulk read
    "shadow_trainer_v1", "alert_ledger",
    "history_warehouse_v1", "auto_backfill_5wk_v1",
    "lineup_auto_v1",  # lineup_auto.py: a full slate is a few dozen KB
    "propline_trial_v1",  # propline.py: every line the trial found
    "learned_state_v1",  # learned_state.py: what the last job learned, read once per change
})
_BIG_SETTINGS = {}  # name -> (fetched_at, value)


def _settings_bulk_read():
    params = {"select": "key,value",
              "key": "not.in.(" + ",".join(sorted(BIG_SETTING_KEYS)) + ")"}
    rows = sb("GET", "props_settings", params=params) or []
    # One malformed row (or a non-list payload) used to crash every
    # setting() read app-wide; skip anything that isn't a key/value row.
    return {r["key"]: r.get("value") for r in rows
            if isinstance(r, dict) and isinstance(r.get("key"), str)} \
        if isinstance(rows, list) else {}


def setting(name):
    """A value saved from the app's Settings tab (checked at most once a minute)."""
    if not SB_ON:
        return None
    if name in BIG_SETTING_KEYS:
        hit = _BIG_SETTINGS.get(name)
        if hit and time.time() - hit[0] <= 300:
            return hit[1]
        try:
            rows = sb("GET", "props_settings",
                      params={"select": "value", "key": f"eq.{name}"}) or []
            value = rows[0].get("value") if isinstance(rows, list) and rows \
                and isinstance(rows[0], dict) else None
        except Exception as _exc:
            log_fail("core", _exc)
            return hit[1] if hit else None
        _BIG_SETTINGS[name] = (time.time(), value)
        return value
    if time.time() - _SETTINGS["t"] > 60 and time.time() >= _SETTINGS.get("retry_at", 0.0):
        with _SETTINGS_LOCK:
            gen = _SETTINGS["gen"]
        try:
            fresh = _settings_bulk_read()
            with _SETTINGS_LOCK:
                # A save that landed while the bulk read was in flight is
                # newer than the read: overlay it instead of clobbering.
                if _SETTINGS["gen"] != gen:
                    fresh = {**fresh, **_SETTINGS["local"]}
                _SETTINGS["v"] = fresh
                _SETTINGS["t"] = time.time()
        except Exception as _exc:
            log_fail("core", _exc)
            # Don't stamp t on failure: that served stale settings for a
            # full minute after a transient read error. But don't retry on
            # the very next call either: a board makes thousands of them, and
            # each one waited out the 20s timeout during an outage.
            _SETTINGS["retry_at"] = time.time() + SETTINGS_RETRY_S
    return _SETTINGS["v"].get(name)


def save_setting(name, value):
    # A cached value is not proof that the database still contains it:
    # another app instance/device may have written a newer value since
    # this process loaded its cache. Never suppress an explicit save on
    # that basis. We still update the local cache after a successful
    # write, avoiding the old forced full-settings reread.
    sb("POST", "props_settings", params={"on_conflict": "key"},
       prefer="resolution=merge-duplicates,return=minimal",
       json=[{"key": name, "value": value, "updated_at": datetime.now(timezone.utc).isoformat()}])
    with _SETTINGS_LOCK:
        _SETTINGS["v"][name] = value
        _SETTINGS["local"][name] = value
        _SETTINGS["gen"] += 1
    if name in BIG_SETTING_KEYS:
        _BIG_SETTINGS[name] = (time.time(), value)


def clear_setting(name):
    sb("DELETE", "props_settings", params={"key": f"eq.{name}"})
    with _SETTINGS_LOCK:
        _SETTINGS["v"].pop(name, None)
        _SETTINGS["local"].pop(name, None)
        _SETTINGS["gen"] += 1
    _BIG_SETTINGS.pop(name, None)


# Full-database guard. The free Supabase plan stops at 500 MB and turns
# the database read-only when it is full (Dec 17 2026: 80 minutes, three
# odds pulls missed). The pull pauses new stat loading at DB_PAUSE_MB so
# picks, grading and learning keep room to write.
DB_LIMIT_MB = 500
DB_PAUSE_MB = 440


def db_size_mb():
    """Database size in MB from the props_db_size_mb() function
    (supabase/db_size.sql), or None when it can't be read (function not
    created yet, no Supabase, or an error). None never pauses anything."""
    if not SB_ON:
        return None
    try:
        v = sb("POST", "rpc/props_db_size_mb", json={})
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict):
            v = next(iter(v.values()), None)
        mb = float(v)
        return mb if math.isfinite(mb) and mb >= 0 else None
    except Exception:
        return None


def db_space_check(size_mb=None, pause_mb=None, save=True):
    """{"mb", "limit_mb", "pause_mb", "paused", "at"} for this pull, saved
    as the db_size setting for the status line. paused is True only when
    the size is known and at or past pause_mb."""
    mb = db_size_mb() if size_mb is None else size_mb
    try:
        pause = float(pause_mb if pause_mb is not None
                      else os.environ.get("DB_PAUSE_MB") or DB_PAUSE_MB)
        if not math.isfinite(pause) or pause <= 0:
            raise ValueError
    except (TypeError, ValueError):
        pause = float(DB_PAUSE_MB)
    out = {"at": datetime.now(timezone.utc).isoformat(), "mb": mb,
           "limit_mb": DB_LIMIT_MB, "pause_mb": pause,
           "paused": bool(mb is not None and mb >= pause), "known": mb is not None}
    # Save the unknown state too: without props_db_size_mb() (supabase/db_size.sql,
    # run once by hand) the guard is inert, and that used to be silent. The status
    # line now says so. Unknown never pauses: pausing forever on a missing function
    # would trade a visible warning for a quietly stale app.
    if save:
        try:
            save_setting("db_size", out)
        except Exception as _exc:
            log_fail("core", _exc)
    return out


def setting_fresh(name):
    """setting() without the 60s cache: for read-merge-write saves that
    must not merge over (and clobber) another session's newer value."""
    _BIG_SETTINGS.pop(name, None)
    _SETTINGS["t"] = _SETTINGS["retry_at"] = 0.0
    return setting(name)


def save_setting_if_absent(name, value):
    """Insert only if the key doesn't exist yet; returns the stored
    value either way. Two devices racing to create the remember-me
    secret used to overwrite each other, silently signing the first
    device out; ignore-duplicates makes the first writer win and
    both read back the same secret."""
    sb("POST", "props_settings", params={"on_conflict": "key"},
       prefer="resolution=ignore-duplicates,return=minimal",
       json=[{"key": name, "value": value,
              "updated_at": datetime.now(timezone.utc).isoformat()}])
    return setting_fresh(name)


def odds_key():
    """The Odds API key: the one saved in the app wins, otherwise the one in the server secrets."""
    saved = setting("odds_api_key")
    return saved.strip() if isinstance(saved, str) and saved.strip() else ODDS_KEY


def check_odds_key(key):
    """Test a key with The Odds API's free sports list. Returns (ok, credits left, credits used, message)."""
    try:
        r = requests.get(BASE, params={"apiKey": key}, timeout=15)
    except Exception as e:
        # The raw requests error (pool/proxy/tunnel text) filled the
        # Settings card; the exception type is enough to act on.
        return False, None, None, (f"Couldn't reach The Odds API right now "
                                   f"({type(e).__name__}). Try again in a minute.")
    left, used = r.headers.get("x-requests-remaining"), r.headers.get("x-requests-used")
    if r.status_code == 200:
        return True, left, used, "Key works"
    try:
        msg = r.json().get("message", r.text[:120])
    except ValueError:
        msg = r.text[:120]
    return False, left, used, redact(msg) or f"HTTP {r.status_code}"


# ---------- odds ----------
# Props that books often list as "Yes" only. A one-sided price can't be de-vigged on its own, so
# its markup is measured against books that post both sides of the same prop in this game.
ONE_SIDED_OK = {"player_anytime_td"}
ONE_SIDED_HOLD = 1.12   # assumed markup when no book posts both sides (leans toward "no bet")
ONE_SIDED_W = 0.6       # a one-sided price counts for less than a two-sided one
ONE_SIDED_REFS = 2      # shared props a book needs before its own markup replaces the assumed one


def one_sided_quotes(one_sided, quotes):
    """Fair 'Yes' chances from Yes-only prices. Each book's markup is its implied chance over the
    two-sided consensus on the props both cover in this game (median, kept between 1.0 and 1.35);
    without enough of those, ONE_SIDED_HOLD. Returns quote dicts with their quotes key in _key."""
    ref = {}
    for (mk, desc, side), qs in quotes.items():
        if side == "Yes" and qs:
            ref[(mk, desc)] = sum(q["p"] * q["w"] for q in qs) / sum(q["w"] for q in qs)
    ratios = defaultdict(list)
    for bk, mk, desc, o, _w, _alt in one_sided:
        if (mk, desc) in ref and ref[(mk, desc)] > 0:
            ratios[(bk["key"], mk)].append(implied(o["price"]) / ref[(mk, desc)])
    out = []
    for bk, mk, desc, o, w, alt in one_sided:
        rs = sorted(ratios.get((bk["key"], mk), []))
        hold = min(1.35, max(1.0, rs[len(rs) // 2])) if len(rs) >= ONE_SIDED_REFS else ONE_SIDED_HOLD
        p = min(0.99, implied(o["price"]) / hold)
        out.append({"_key": (mk, desc, "Yes"), "book": bk["key"], "title": bk.get("title") or bk["key"],
                    "point": o.get("point"), "p": p, "price": o["price"], "w": w * ONE_SIDED_W,
                    "alt": alt, "one_sided": True, "link": o.get("link")})
    return out


# A book whose whole feed is off: its number sits far from every other book on
# line after line of the same board. That is a mapping problem (a different
# line or contract, a one-sided or stale price), not an opinion -- no real
# market stays 20 points from ten sportsbooks across fifty players. Graded
# boards, Dec 2026: of 2,451 book x board x market-kind groups with 6+ lines,
# the typical gap from the other books was 0.7 points and 99.5% were under 4.2.
# Polymarket's player props on two NBA boards (Dec 17, 291 Over lines) sat 20
# points under everyone (0.28 where the other books said 0.49), which pulled
# those fair chances down 1.7 points on average and up to 10, and made the
# Under look like value. Its team lines on the same boards matched the books
# to a point. One stale sportsbook board was the only other group past 8.
# Single odd quotes are left alone: dropping those made the fair chance less
# accurate on the same boards.
OFF_MARKET_GAP = 0.08        # median distance from the other books, as a chance
OFF_MARKET_MIN_LINES = 6     # distinct lines the book must be that far off on
LAST_OFF_MARKET = {}         # {(book, kind): [median gap, lines]} from the last analyze()


def off_market_books(quotes):
    """{(book, kind): (median gap, lines)} for books to leave out of this board's fair
    chances, where kind is "prop" (player lines) or "team". A book is out for a kind
    when, over at least OFF_MARKET_MIN_LINES distinct lines that three or more books
    quote at the same number, its chance is typically OFF_MARKET_GAP or more from the
    middle book's. The middle book (the median) is used, not the average, so the odd
    book cannot drag the yardstick toward itself and get its neighbours thrown out."""
    gaps = defaultdict(dict)
    for (mk, desc, side), qs in (quotes or {}).items():
        kind = "prop" if desc else "team"
        by_point = defaultdict(dict)
        for q in qs:
            p = q.get("p")
            if not isinstance(p, (int, float)) or not math.isfinite(p):
                continue
            by_point[q.get("point")].setdefault(q.get("book"), p)
        for point, at in by_point.items():
            if len(at) < 3:
                continue
            vals = sorted(at.values())
            mid = len(vals) // 2
            med = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
            for book, p in at.items():
                # The Over and the Under of one line are mirror images: count the line once.
                line = (mk, desc, point)
                gaps[(book, kind)][line] = max(gaps[(book, kind)].get(line, 0.0), abs(p - med))
    out = {}
    for key, per_line in gaps.items():
        if len(per_line) < OFF_MARKET_MIN_LINES:
            continue
        ds = sorted(per_line.values())
        mid = len(ds) // 2
        med = ds[mid] if len(ds) % 2 else (ds[mid - 1] + ds[mid]) / 2
        if med >= OFF_MARKET_GAP:
            out[key] = (round(med, 4), len(ds))
    return out


def drop_off_market(quotes):
    """quotes without the books off_market_books() flags, each only for the kind of
    market it is off on (Polymarket's team lines matched the books; its props did not).
    The dropped set is kept in LAST_OFF_MARKET for the pull log and the tests."""
    LAST_OFF_MARKET.clear()
    try:
        off = off_market_books(quotes)
    except Exception as _exc:
        log_fail("off-market book check", _exc, optional=True)
        return quotes
    if not off:
        return quotes
    LAST_OFF_MARKET.update(off)
    try:
        import logging
        logging.getLogger("propsai").info(
            "off-market feed left out of the fair chance: %s",
            ", ".join(f"{b} {kind} lines ({gap * 100:.0f} pts from the other books on {n} lines)"
                      for (b, kind), (gap, n) in sorted(off.items())))
    except Exception:
        pass
    out = defaultdict(list)
    for key, qs in quotes.items():
        kind = "prop" if key[1] else "team"
        kept = [q for q in qs if (q.get("book"), kind) not in off]
        if kept:
            out[key] = kept
    return out


LADDER_PRIOR = 3      # lines' worth of the standard spread a ladder's own reading starts from


def ladder_spread(quotes, sport):
    """{(market, player): ratio} of the spread the books price into a player's ladder of lines to
    the standard one (sigma_for). From 3+ different lines: the no-vig Over chance, as a z-score,
    falls by 1/sigma per unit of line, so a weighted straight-line fit gives sigma. The ratio is
    pulled toward 1 by LADDER_PRIOR lines and kept within 0.6 to 1.6."""
    out = {}
    for (mk, desc, side), qs in quotes.items():
        if side != "Over":
            continue
        pts = [(float(q["point"]), N.inv_cdf(min(max(q["p"], 0.03), 0.97)), q["w"])
               for q in qs if q.get("point") is not None]
        lines = {p for p, _, _ in pts}
        if len(lines) < 3:
            continue
        W = sum(w for _, _, w in pts)
        mx = sum(p * w for p, _, w in pts) / W
        mz = sum(z_ * w for _, z_, w in pts) / W
        sxx = sum(w * (p - mx) ** 2 for p, _, w in pts)
        sxz = sum(w * (p - mx) * (z_ - mz) for p, z_, w in pts)
        s0 = sigma_for(mk, sport, max(mx, 0.5))
        if sxx <= 0 or sxz >= 0 or not s0:
            continue
        ratio = min(max(-sxx / sxz / s0, 0.6), 1.6)
        n = len(lines) - 2                      # two lines only set the level and the slope
        out[(mk, desc)] = math.exp(n * math.log(ratio) / (n + LADDER_PRIOR))
    return out


def analyze(event, sport, stale_min):
    """Fair probability for every side at every line, from a weighted no-vig consensus.
    Books quoting a slightly different line are converted to this line. Stale quotes
    are dropped. Returns (rows, stale_count)."""
    if not isinstance(event, dict):
        return [], 0
    try:
        stale_min = float(stale_min)
    except (TypeError, ValueError):
        stale_min = 30.0
    if not math.isfinite(stale_min) or stale_min < 0:
        stale_min = 30.0
    books = [b for b in event.get("bookmakers", []) or [] if isinstance(b, dict)] \
        if isinstance(event.get("bookmakers", []), list) else []
    def _markets(bk):
        ms = bk.get("markets")
        return [m for m in ms if isinstance(m, dict) and m.get("key")] \
            if isinstance(ms, list) else []
    def stamp(bk, m):
        return pricing.instant(m.get("last_update") or bk.get("last_update")) \
            or datetime(2000, 1, 1, tzinfo=timezone.utc)
    fresh = {}
    for bk in books:
        for m in _markets(bk):
            t = stamp(bk, m)
            fresh[m["key"]] = max(fresh.get(m["key"], t), t)

    quotes, stale = defaultdict(list), 0
    one_sided = []  # Yes-only props (most books list just "Yes" for an anytime TD)
    # Absolute cap for live pulls: uniformly old quotes are stale even if they
    # agree with each other. Historical pulls pass a huge stale_min and bypass.
    absolute_cap = None if stale_min is None or stale_min > 10000 else max(60.0, float(stale_min))
    now = datetime.now(timezone.utc)
    try:
        commence = ts(event.get("commence_time"))
    except Exception:
        commence = None
    if not commence or now > commence:
        absolute_cap = None  # historical/fixture pull, not a live PLAY board
    for bk in books:
        if not bk.get("key"):
            continue
        w = book_weight(bk["key"])
        for m in _markets(bk):
            if fresh[m["key"]] - stamp(bk, m) > timedelta(minutes=stale_min):
                stale += 1
                continue
            if absolute_cap is not None and (now - stamp(bk, m)).total_seconds() / 60.0 > absolute_cap:
                stale += 1
                continue
            mkey = m["key"].removesuffix("_alternate")  # alt lines feed the same market
            groups = defaultdict(list)
            for o in [x for x in m.get("outcomes", []) or []
                      if isinstance(x, dict)] if isinstance(m.get("outcomes", []), list) else []:
                # A glitch quote (NaN/inf price, -50 "American" odds, NaN
                # point) must not enter the consensus or be crowned best.
                if not pricing.valid_american(o.get("price")):
                    continue
                if o.get("point") is not None and not (
                        isinstance(o["point"], (int, float))
                        and math.isfinite(o["point"])):
                    continue
                pt = o.get("point")
                gpt = abs(pt) if (m["key"].startswith("spreads") and pt is not None) else pt
                groups[(o.get("description", ""), gpt)].append(o)
            for (desc, _), outs in groups.items():
                if len(outs) == 1 and outs[0].get("name") == "Yes" and mkey in ONE_SIDED_OK:
                    one_sided.append((bk, mkey, desc, {**outs[0], "link": bet_link(outs[0], m, bk)},
                                      w, mkey != m["key"]))
                    continue
                if len(outs) != 2:
                    continue
                for o, p in zip(outs, devig([o["price"] for o in outs])):
                    quotes[(mkey, desc, o["name"])].append(
                        {"book": bk["key"], "title": bk.get("title") or bk["key"], "point": o.get("point"),
                         "p": p, "price": o["price"], "w": w, "alt": mkey != m["key"],
                         "stamp": stamp(bk, m), "link": bet_link(o, m, bk)})
    for q in one_sided_quotes(one_sided, quotes):
        quotes[q.pop("_key")].append(q)
    # A feed that is off on the whole board never reaches the fair chance.
    quotes = drop_off_market(quotes)

    # How far the market thinks this player's stat spreads: read off the books' own ladder of
    # lines (the Over chance falls faster across lines when the spread is narrow).
    sig_r = ladder_spread(quotes, sport)
    sigma_for_ = lambda mk, desc, line: (lambda s0: s0 * sig_r.get((mk, desc), 1.0) if s0 else s0)(
        sigma_for(mk, sport, line))

    # Market projection: every book's over price at every line says where the market thinks
    # the stat lands (line + sigma * z). Averaging those gives one consistent number per player.
    proj = {}
    for (mk, desc, side), qs in quotes.items():
        if side != "Over":
            continue
        num = den = 0.0
        for q in qs:
            if q["point"] is None:
                continue
            sg = sigma_for_(mk, desc, q["point"])
            if not sg:
                continue
            num += (q["point"] + sg * N.inv_cdf(min(max(q["p"], 0.02), 0.98))) * q["w"]
            den += q["w"]
        if den:
            proj[(mk, desc)] = num / den
    main_pt = {}
    for (mk, desc, side), qs in quotes.items():
        cnt = defaultdict(int)
        for q in [q for q in qs if not q["alt"]] or qs:  # the standard market sets the main line
            cnt[q["point"]] += 1
        main_pt[(mk, desc, side)] = max(cnt, key=cnt.get) if cnt else None

    rows = []
    for (mk, desc, side), qs in quotes.items():
        d = -1 if side == "Over" else 1  # higher line hurts Over, helps Under / spread side
        points = {q["point"] for q in qs}
        for P in points:
            per_book = {}
            for q in qs:
                if q["point"] == P:
                    est, wt, dist = q["p"], q["w"], 0
                elif P is not None and q["point"] is not None \
                        and (sigma := sigma_for_(mk, desc, abs(P + q["point"]) / 2)) \
                        and abs(q["point"] - P) <= 0.5 * sigma:
                    z = N.inv_cdf(min(max(q["p"], 0.01), 0.99))
                    est = N.cdf(z + d * (P - q["point"]) / sigma)
                    wt, dist = q["w"] * 0.7, abs(q["point"] - P)
                else:
                    continue
                if q["book"] not in per_book or dist < per_book[q["book"]][2]:
                    per_book[q["book"]] = (est, wt, dist, q)
            exact = [q for q in qs if q["point"] == P and q["book"] not in EXCHANGES
                     and q["book"] not in LINE_SOURCES]
            if sum(1 for b in per_book if b not in LINE_SOURCES) < MIN_BOOKS or not exact:
                continue
            wavg = lambda d: sum(v[0] * v[1] for v in d.values()) / sum(v[1] for v in d.values())
            fair_all = wavg(per_book)
            # Justin rows must beat the Kalshi ask; Kalshi cannot also anchor
            # the consensus those rows are calibrated against.
            try:
                justin = active_profile().get("id") == "justin"
            except Exception:
                justin = False
            no_kalshi = {b: v for b, v in per_book.items() if b != "kalshi"}
            fair = wavg(no_kalshi) if justin and len(no_kalshi) >= 2 else fair_all
            # Sharp consensus: Pinnacle, the other sharp books and the exchanges
            # (minus NOT_SHARP) only (Justin: still no Kalshi, same rule as the anchor). The full
            # consensus already weights them; this is the number without the
            # soft books in it, for the anchor tilt and the game script.
            sharp_bk = {b: v for b, v in per_book.items()
                        if (BOOK_WEIGHT.get(b, 1) > 1 or b in EXCHANGES) and b not in NOT_SHARP
                        and not (justin and b == "kalshi")}
            prob_sharp = wavg(sharp_bk) if sharp_bk else None
            quote_at = max((v[3].get("stamp") for v in per_book.values() if v[3].get("stamp")), default=None)
            # Headline price: the best at a book you can bet at; the best anywhere
            # only when none of yours prices the line (flagged on the row).
            mine = my_books()
            bettable = [q for q in exact if q["book"] in mine] if mine else exact
            best = max(bettable or exact, key=lambda q: q["price"])
            book_bettable = bool(bettable) or not mine
            # Second-best exact price at a DIFFERENT book: how much of the
            # "edge" is one outlier book vs the next price you could get.
            _second = max((q for q in exact if q["book"] != best["book"]),
                          key=lambda q: q["price"], default=None)
            second_gap_pp = (round((implied(_second["price"]) - implied(best["price"])) * 100, 2)
                             if _second else None)
            # Judge the best price against the OTHER books, so an outlier can't vouch for itself.
            # Justin: Kalshi stays out of the EV reference too, as it does out
            # of the anchor; else EV and the shipped chance disagreed.
            others = {b: v for b, v in (no_kalshi if justin and len(no_kalshi) >= 2
                                        else per_book).items() if b != best["book"]}
            fair_ex = wavg(others) if len(others) >= 2 else fair
            raw = [v[0] for v in per_book.values()]
            spread = max(raw) - min(raw)
            prices = {}
            for q in exact:  # every sportsbook's price at this exact line (for parlay pricing)
                prices[q["title"]] = max(q["price"], prices.get(q["title"], -10**6))
            market = MARKET_NAMES.get(mk, mk)
            rows.append({
                "market": market,
                "player/team": desc or side,
                "pick": f"{side} {'' if P is None else (f'+{P}' if mk.startswith('spreads') and P > 0 else P)}".strip(),
                "prob": round(fair * 100, 1),
                "prob_market": round(fair * 100, 1),
                "market_prob": round(fair * 100, 1),
                "prob_consensus": round(fair * 100, 1),
                "prob_sharp": round(prob_sharp * 100, 1) if prob_sharp is not None else None,
                "sharp_books": len(sharp_bk),
                "_quote_at": quote_at.isoformat() if quote_at else None,
                "best_quote_at": best["stamp"].isoformat() if best.get("stamp") else None,
                "second_price": _second["price"] if _second else None,
                "second_book": _second["title"] if _second else None,
                "second_gap_pp": second_gap_pp,
                "best odds": fmt_odds(best["price"]),
                "book": best["title"],
                "book_bettable": book_bettable,
                **({"bet_link": {"url": best["link"], "book": best["title"], "point": P}}
                   if bettable and best.get("link") else {}),
                "ev": round((1 - (push_prob({"market": market, "point": P,
                                            "sport": sport,
                                            "proj": proj.get((mk, desc))
                                            if market not in TEAM_MARKETS else None}) or 0.0))
                            * (fair_ex * decimal(best["price"]) - 1) * 100, 1),
                "books": len(per_book),
                "agreement": "High" if spread < 0.03 else "Medium" if spread < 0.06 else "Low",
                # raw fields for storage / grading
                "selection": desc or side, "side": side, "point": P, "price": best["price"],
                "proj": round(proj[(mk, desc)], 1) if (mk, desc) in proj else None,
                "alt": P != main_pt[(mk, desc, side)],
                # Every exact quote came from a book's alternate market:
                # a ladder rung, never a card headline while a main line
                # exists (combine_cards). A differing main line from one
                # book (Pinnacle 3.5 vs FanDuel 4.5) is alt=True above
                # but alt_only=False, so it can headline.
                "alt_only": all(q["alt"] for q in exact),
                "book_probs": {b: round(v[0], 4) for b, v in per_book.items()},
                "prices": prices, "spread_pp": round(spread * 100, 1), "move_pp": 0.0,
                "one_sided": sum(1 for v in per_book.values() if v[3].get("one_sided")),
                "book_lines": sorted(
                    [{"book": v[3]["title"], "line": v[3]["point"], "price": v[3]["price"],
                      "fair": round(v[0] * 100, 1), "converted": v[2] > 0,
                      "sharp": BOOK_WEIGHT.get(b, 1) > 1} for b, v in per_book.items()],
                    key=lambda x: (x["converted"], -x["price"])),
            })
    return rows, stale


# ---------- everything else that moves a bet ----------
OUT_KEYS_MAX = 20  # names kept per team; 8 cut off some of an NFL team's absences


@cache(900, max_entries=8, max_bytes=6*1024*1024)
def _injuries_raw(espn_path):
    """The league injury payload, fetched once per league per 15 min.
    injuries() used to cache per team-pair, so every game on the slate
    re-downloaded the same league report (and get.clear() between
    refresh games forced it again)."""
    data, _ = get(f"{ESPN}/{espn_path}/injuries")
    return data if isinstance(data, dict) else {}


@cache(900, max_entries=64, max_bytes=1024*1024)
def _roster_injuries(espn_path, team_id):
    """Unavailable players from one team's roster. Raises when ESPN doesn't answer, so a miss isn't kept."""
    data, _ = get_obj(f"{ESPN}/{espn_path}/teams/{team_id}/roster")
    rows = feeds.roster_injuries(data)
    if rows is None:
        raise ValueError("unexpected roster reply")
    return rows


def _team_injuries(espn_path, team):
    """A team's league-report entries, plus the players ESPN's 25-entry limit cut off."""
    rows = team.get("injuries", [])
    if not feeds.injuries_cut_short(team) or not team.get("id"):
        return rows
    try:
        listed = {pkey(i["athlete"]["displayName"]) for i in rows}
        return rows + [i for i in _roster_injuries(espn_path, team["id"])
                       if pkey(i["athlete"]["displayName"]) not in listed]
    except Exception as _exc:
        log_fail("core.roster_injuries", _exc)
        return rows


def injuries(espn_path, team_keys):
    """team_keys: full team names for the game (or nicknames, or empty for every team)."""
    try:
        data = _injuries_raw(espn_path)
        # An empty but valid report means no listed injuries. A missing or
        # malformed payload means the provider did not give us a report at all.
        # Keep those states distinct so a feed outage cannot become a clean bill
        # of health and a fresh-looking injury timestamp.
        if not isinstance(data, dict) or not isinstance(data.get("injuries"), list):
            return None
        out = []
        names = [t.get("displayName", "") for t in data.get("injuries", []) if isinstance(t, dict)]
        keep = set()
        for want in team_keys or ():
            # Exact full-name hits win; only fall back to the nickname when nothing matches in full.
            # Otherwise a Georgia Bulldogs game would pull in every other "Bulldogs" team's injuries.
            exact = {n for n in names if team_full(n) == team_full(want)}
            keep |= exact or {n for n in names if tkey(n) == tkey(want)}
        for team in data.get("injuries", []):
            if team_keys and team.get("displayName", "") not in keep:
                continue
            # Every-team calls skip the rosters: that would be 32 requests.
            for i in _team_injuries(espn_path, team) if team_keys else team.get("injuries", []):
                out.append({"team": team["displayName"],
                            "player": i["athlete"]["displayName"],
                            "status": i.get("status", ""),
                            "detail": i.get("shortComment", "")[:140]})
        return out
    except Exception as _exc:
        log_fail("core", _exc)
        return None


# ESPN scoreboards per (league, day). Grading looked up three days of
# scoreboards for EVERY pick with no reuse (get() is not cached), so a
# 5,000-pick backlog meant ~15,000 requests and never finished. Days at
# least two days back are final and are kept for 6 hours; today, yesterday
# and future days only 30 seconds, so live scores stay fresh.
_ESPN_DAY_MEMO = {}
_ESPN_DAY_LOCK = threading.Lock()
# Counts failed ESPN fetches. Grading compares it before and after a pick:
# a pick that failed because ESPN didn't answer is retried later, never
# voided (a short outage used to void every pick older than 3 days).
_ESPN_FAILS = [0]


class EspnUnavailable(Exception):
    """ESPN didn't answer; try this pick again on a later run."""


def _espn_day_ttl(day, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        d = datetime.strptime(day, "%Y%m%d").date()
    except (TypeError, ValueError):
        return 30
    return 6 * 3600 if d <= now.astimezone(LOCAL_TZ).date() - timedelta(days=2) else 30


# ESPN's college scoreboards list only featured (mostly ranked) games
# unless asked for every Division I game. Without these, ~14 of 15
# college boards a night never matched a result, sat ungraded for 3
# days, and filled the oldest-first grading queue ahead of the NBA
# (Dec 16: 31 college boards queued ahead of that night's first NBA game).
ESPN_DAY_EXTRA = {
    "basketball/mens-college-basketball": {"groups": "50", "limit": "1000"},
    "football/college-football": {"groups": "80", "limit": "1000"},
}


# A scoreboard day that failed is not asked for again for this long. Without it, an ESPN outage
# made every game on a page wait out its own request (thousands a page, 30 s timeout each).
ESPN_DAY_RETRY_S = 60
_ESPN_DAY_MISS = {}
_ESPN_DAY_INFLIGHT = {}


def espn_day(espn_path, day):
    key = (espn_path, day)
    hit = _ESPN_DAY_MEMO.get(key)
    if hit and time.time() - hit[0] <= _espn_day_ttl(day):
        with _ESPN_DAY_LOCK:
            _ESPN_DAY_MEMO[key] = _ESPN_DAY_MEMO.pop(key)  # LRU touch
        return hit[1]
    # One fetch per league-day at a time: the board asks for the same day from many threads at
    # once, and without this a slow or failing ESPN got the same request dozens of times over.
    with _ESPN_DAY_LOCK:
        lock = _ESPN_DAY_INFLIGHT.setdefault(key, threading.Lock())
    with lock:
        hit = _ESPN_DAY_MEMO.get(key)
        if hit and time.time() - hit[0] <= _espn_day_ttl(day):
            return hit[1]
        return _espn_day_fetch(espn_path, day, key)


def _espn_day_fetch(espn_path, day, key):
    miss = _ESPN_DAY_MISS.get(key)
    if miss and time.time() - miss < ESPN_DAY_RETRY_S:
        return []      # failed a moment ago: don't wait on ESPN again for every game on the page
    try:
        data, _ = get(f"{ESPN}/{espn_path}/scoreboard", dates=day, **ESPN_DAY_EXTRA.get(espn_path, {}))
        events = data.get("events", []) if isinstance(data, dict) else []
        if not isinstance(data, dict):
            raise ValueError("ESPN scoreboard: unexpected response")
    except Exception as _exc:
        _ESPN_FAILS[0] += 1
        _ESPN_DAY_MISS[key] = time.time()
        log_fail("core", _exc)
        return []
    _ESPN_DAY_MISS.pop(key, None)
    with _ESPN_DAY_LOCK:
        _ESPN_DAY_MEMO.pop(key, None)
        _ESPN_DAY_MEMO[key] = (time.time(), events)
        # College scoreboards are multi-MB; 400 retained days OOM'd the
        # app. 24 league-days covers grading's +/-1 day for every league.
        while len(_ESPN_DAY_MEMO) > 24:
            _ESPN_DAY_MEMO.pop(next(iter(_ESPN_DAY_MEMO)))
    return events


def espn_match(espn_path, start, home, away):
    """The ESPN game for an odds-feed game. Matches on nicknames, settles
    same-nickname ties by full name, and settles doubleheaders (same teams
    twice in a day) by nearest start time. Searches the ET day either side:
    a game starting after midnight ET may sit in ESPN's prior sports day,
    and grading game 2 on game 1's box score corrupts the record."""
    keys = {tkey(home), tkey(away)}
    want = {team_full(home), team_full(away)}
    hits, seen = [], set()
    for delta in (-1, 0, 1):
        day = (start.astimezone(LOCAL_TZ) + timedelta(days=delta)).strftime("%Y%m%d")
        for e in espn_day(espn_path, day):
            if e.get("id") in seen:
                continue
            seen.add(e.get("id"))
            comp = (e.get("competitions") or [{}])[0]
            try:
                names = [c["team"]["displayName"] for c in comp.get("competitors", [])]
            except Exception:
                continue
            if {tkey(n) for n in names} == keys:
                full_match = {team_full(n) for n in names} == want
                # Nickname-only with full names known both sides and
                # disagreeing is a different team (Georgia vs Mississippi
                # State Bulldogs): grading on its box score corrupts the
                # record, so no match beats a wrong match.
                if not full_match and len(names) == 2 \
                        and all(len(n.split()) >= 2 for n in names) \
                        and len(home.split()) >= 2 and len(away.split()) >= 2:
                    continue
                hits.append((e, comp, full_match))
    if not hits:
        return None, None
    full = [h for h in hits if h[2]]
    pool = full or hits
    def _gap(h):
        try:
            return abs((ts(h[0].get("date")) - start).total_seconds())
        except Exception:
            return float("inf")
    e, comp, _ = min(pool, key=_gap)
    # Nearest start wins a doubleheader, but proximity is required even
    # for a lone hit: doubleheader games sit ~3-7h apart, so the old 6h
    # allowance (and no check at all on a lone hit) could grade game 2
    # on game 1's box score when only game 1 was listed. The odds feed
    # and ESPN agree on start times to minutes; 2h covers delays and
    # timezone slop, and no match beats the wrong game.
    return (e, comp) if _gap((e, comp, _)) <= 2 * 3600 else (None, None)


@cache(45, max_entries=16, max_bytes=6*1024*1024)
def _espn_scoreboard(espn_path, day, extra=()):
    """Raw ESPN scoreboard events for one sports day. Display-only and
    fail-soft: short timeout, failures cached briefly and logged at debug
    so a score outage never trips the data banner or blocks the board.
    Deliberately NOT get(): that caches 5 minutes, too stale for a score.
    extra: ((key, value), ...) widening params (college groups/limit)."""
    try:
        r = requests.get(f"{ESPN}/{espn_path}/scoreboard",
                         params={"dates": day, "limit": 500, **dict(extra)}, timeout=4)
        r.raise_for_status()
        return r.json().get("events", []) or []
    except Exception as _exc:
        log_fail("core.live_scores", _exc, level="debug")
        return []


def live_scores(sport, games, now=None):
    """{game key: score info} for games that are live/final/postponed.

    games: iterable of (key, home_team, away_team, commence_time_iso).
    One ESPN fetch per league per sports day for the whole slate (45s
    cache), never per card, and no fetch at all when every game is still
    comfortably pregame. Pure display: nothing here touches pricing,
    verdicts, or the odds API. Any failure returns {} and cards render
    exactly as they did without scores."""
    now = now or datetime.now(timezone.utc)
    espn_path = (SPORTS.get(sport) or (None, None))[1]
    if not espn_path:
        return {}
    want = []
    for key, home, away, commence in games or []:
        try:
            start = ts(commence) if isinstance(commence, str) else commence
        except Exception:
            continue
        if not home or not away or not start:
            continue
        # Pregame shows tip time as today; a game long over isn't tonight's.
        if start > now + timedelta(minutes=10) or start < now - timedelta(hours=18):
            continue
        want.append((key, home, away, start))
    if not want:
        return {}
    by_day = {}
    for key, home, away, start in want:
        et = start.astimezone(LOCAL_TZ)
        # ESPN's sports day rolls over in the small hours: a 12:30am ET
        # start still sits on the previous day's scoreboard.
        day = (et - timedelta(days=1) if et.hour < 6 else et).strftime("%Y%m%d")
        by_day.setdefault(day, []).append((key, home, away, start))
    out = {}
    for day, day_games in by_day.items():
        try:
            entries = [feeds.parse_score_event(e)
                       for e in _espn_scoreboard(espn_path, day)]
        except Exception as _exc:
            log_fail("core.live_scores", _exc, level="debug")
            continue
        entries = [e for e in entries if e]
        for key, home, away, start in day_games:
            # One bad event/game must not kill the whole slate's scores.
            try:
                info = feeds.score_info(
                    feeds.match_score_event(entries, home, away, start), sport,
                    home=home, away=away)
            except Exception as _exc:
                log_fail("core.live_scores", _exc, level="debug")
                continue
            if info:
                out[key] = info
    return out


@cache(1800, max_entries=96, max_bytes=2*1024*1024)
def weather(city, start_iso):
    """Kickoff-hour forecast from Open-Meteo (free, no key)."""
    try:
        geo, _ = get("https://geocoding-api.open-meteo.com/v1/search", name=city, count=10)
        res = [r for r in geo.get("results", []) if r.get("country_code") in ("US", "CA")]
        if not res:
            return None
        loc = max(res, key=lambda r: r.get("population") or 0)
        f, _ = get("https://api.open-meteo.com/v1/forecast", latitude=loc["latitude"],
                   longitude=loc["longitude"], timezone="UTC", forecast_days=16,
                   hourly="temperature_2m,precipitation_probability,wind_speed_10m,wind_gusts_10m",
                   temperature_unit="fahrenheit", wind_speed_unit="mph")
        h = f["hourly"]
        target = datetime.fromisoformat(start_iso)
        times = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in h["time"]]
        i = min(range(len(times)), key=lambda k: abs(times[k] - target))
        return {"temp_f": round(h["temperature_2m"][i]), "rain_pct": h["precipitation_probability"][i],
                "wind_mph": round(h["wind_speed_10m"][i]), "gust_mph": round(h["wind_gusts_10m"][i])}
    except Exception as _exc:
        log_fail("core", _exc)
        return None

@cache(1800, max_entries=96, max_bytes=2*1024*1024)
def weather_at(lat, lon, start_iso):
    """Kickoff-hour Open-Meteo forecast at exact stadium coords (free, no key)."""
    try:
        f, _ = get("https://api.open-meteo.com/v1/forecast", latitude=lat, longitude=lon,
                   timezone="UTC", forecast_days=16,
                   hourly="temperature_2m,precipitation,precipitation_probability,wind_speed_10m,wind_gusts_10m",
                   temperature_unit="fahrenheit", wind_speed_unit="mph", precipitation_unit="inch")
        return feeds.weather_pick(f.get("hourly") or {}, datetime.fromisoformat(start_iso))
    except Exception as _exc:
        log_fail("core", _exc); return None


@cache(600, max_entries=48, max_bytes=6*1024*1024)
def summary_context(espn_path, espn_id):
    """Lineup + officials crew from ONE ESPN summary fetch (gameInfo carries
    the crew; it was previously fetched and thrown away)."""
    try:
        data, _ = get(f"{ESPN}/{espn_path}/summary", event=espn_id)
        return {"lineup": feeds.parse_lineup_summary(data),
                "officials": usage_feeds.parse_officials(data)}
    except Exception as _exc:
        log_fail("core", _exc); return {"lineup": {}, "officials": []}



def game_weather(sport, info, start_iso):
    """(source, kickoff forecast) for one game's context. Source is "" when weather
    doesn't apply and "dome" indoors; an outdoor game with no forecast is a feed miss."""
    if sport == "NFL":
        home_abbr = next((a for t, a in (info.get("abbr") or {}).items()
                          if (info.get("home_away") or {}).get(t) == "home"), "")
        stad = feeds.NFL_STADIUMS.get(home_abbr)
        if not stad:
            return "", None
        if stad[2] == "fixed" or info.get("indoor") is True:
            return "dome", None
        source = "retractable-unknown" if stad[2] == "retractable" and info.get("indoor") is None else "stadium"
        return source, weather_at(stad[0], stad[1], start_iso)
    if sport in OUTDOOR_SPORTS and info.get("indoor") is False and info.get("city"):
        return "city", weather(info["city"], start_iso)
    return "", None


def game_context(sport, espn_path, games):
    """Venue, indoor/outdoor, records, probable pitchers, weather, back-to-backs, team ids."""
    ctx = {}
    for g in games:
        info = {"venue": "", "indoor": None, "records": {}, "probables": {},
                "weather": None, "b2b": [], "espn_weather": "", "team_ids": []}
        e, comp = espn_match(espn_path, g["_start"], g["home_team"], g["away_team"])
        if comp:
            info["espn_id"] = e.get("id")
            if e.get("date"):
                info["listed"] = ts(e["date"]).astimezone(LOCAL_TZ).strftime("%a %-I:%M %p")
            v = comp.get("venue", {})
            info["venue"] = v.get("fullName", "")
            info["indoor"] = v.get("indoor")
            city = v.get("address", {}).get("city", "")
            info["city"] = city
            for c in comp.get("competitors", []):
                nm = c["team"]["displayName"]
                info["team_ids"].append(c["team"].get("id"))
                info.setdefault("team_map", {})[tkey(nm)] = c["team"].get("id")
                info.setdefault("abbr", {})[tkey(nm)] = c["team"].get("abbreviation", "")
                info.setdefault("home_away", {})[tkey(nm)] = c.get("homeAway", "")
                info.setdefault("logo", {})[tkey(nm)] = c["team"].get("logo", "")
                info.setdefault("color", {})[tkey(nm)] = c["team"].get("color", "")
                if c.get("records"):
                    info["records"][nm] = c["records"][0].get("summary", "")
                if c.get("probables"):
                    ath = c["probables"][0].get("athlete", {})
                    info["probables"][nm] = ath.get("displayName", "")
                    info.setdefault("probable_ids", {})[tkey(nm)] = {"id": str(ath.get("id", "")),
                                                                     "name": ath.get("displayName", "")}
            info["probable_status"] = {tkey(k): v["status"]
                                       for k, v in feeds.parse_probables(comp).items()}
            info["feeds_at"] = datetime.now(timezone.utc).isoformat()
            if sport in ("NBA", "NFL", "NHL", "MLB") and info.get("espn_id"):
                sc = summary_context(espn_path, info["espn_id"])
                info["lineup"] = sc["lineup"]
                info["officials"] = sc["officials"]
            info["espn_weather"] = (e.get("weather") or {}).get("displayValue", "")
            source, info["weather"] = game_weather(sport, info, g["_start"].isoformat())
            if sport == "NFL" and source:
                info["weather_source"] = source
        if sport in B2B_SPORTS:
            history = {tkey(g["home_team"]): [], tkey(g["away_team"]): []}
            for back in range(1, 6):
                day = (g["_start"].astimezone(LOCAL_TZ) - timedelta(days=back)).strftime("%Y%m%d")
                for e2 in espn_day(espn_path, day):
                    comp2 = (e2.get("competitions") or [{}])[0]
                    city2 = ((comp2.get("venue") or {}).get("address") or {}).get("city", "")
                    for c in comp2.get("competitors", []):
                        tk2 = tkey(c["team"]["displayName"])
                        if tk2 in history and e2.get("date"):
                            history[tk2].append((ts(e2["date"]), city2))
            info["rest"] = {tk2: feeds.rest_travel(g["_start"], hist, info.get("city", ""))
                            for tk2, hist in history.items()}
            info["b2b"] = [t for t in (g["home_team"], g["away_team"])
                           if (info["rest"].get(tkey(t)) or {}).get("b2b")]
        ctx[g["id"]] = info
    return ctx


@cache(900, max_entries=32, max_bytes=6*1024*1024)
def news(espn_path, words):
    """Latest ESPN headlines that mention a team or player we're betting on."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/news", limit=50)
    except Exception as _exc:
        log_fail("core", _exc)
        return []
    out = []
    for a in data.get("articles", []):
        text = f"{a.get('headline', '')} {a.get('description', '')}"
        if any(w.lower() in text.lower() for w in words):
            out.append({"headline": a.get("headline", ""), "summary": a.get("description", ""),
                        "published": a.get("published", "")[:16].replace("T", " "),
                        "link": (a.get("links", {}).get("web") or {}).get("href", "")})
    return out[:25]


# ---------- player stats ----------
def stat_value(d, market):
    """Pull a market's stat out of a {statName: value} dict (box score or game log)."""
    for k in STAT_KEYS.get(market, []):
        total, ok = 0.0, True
        for part in k.split("+"):
            v = d.get(part)
            if v is None and part.startswith("p_"):
                v = d.get(part[2:])
            try:
                # "3-7" made-att -> 3, but "-3" rushing yards stays -3:
                # take the first signed number, not the text before a dash.
                _m = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(v))
                part_v = float(_m.group(1)) if _m else float(v)
            except (TypeError, ValueError):
                ok = False  # a missing part would make the sum wrong, so try the next one
                break
            if not math.isfinite(part_v):
                ok = False  # "nan"/"inf" from a feed glitch is missing data, not a stat
                break
            total += part_v
        if ok:
            return total
    return None


@cache(21600, max_entries=32, max_bytes=8*1024*1024)
def roster_info(espn_path, team_id):
    """{player key: {id, pos, head}} for a team (head = ESPN headshot URL)."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/teams/{team_id}/roster")
    except Exception as _exc:
        log_fail("core", _exc)
        return {}
    ath = data.get("athletes", [])
    if ath and "items" in ath[0]:  # NFL / MLB rosters are grouped by position
        ath = [a for grp in ath for a in grp.get("items", [])]
    out, shared = {}, set()
    for a in ath:
        if not isinstance(a, dict):
            continue
        k = pkey(a.get("displayName", ""))
        if not k:
            continue
        if k in out and (out[k]["id"] is None or a.get("id") is None or out[k]["id"] != a.get("id")):
            # Two teammates with one name (Vancouver's two Elias
            # Petterssons): the last one used to win, so one player's
            # props were modeled from the other's game log. A name we
            # can't tell apart gets no log rather than the wrong one.
            shared.add(k)
            continue
        out[k] = {"id": a.get("id"),
                  "pos": (a.get("position") or {}).get("abbreviation", ""),
                  "head": (a.get("headshot") or {}).get("href", "")}
    for k in shared:
        out.pop(k, None)
    return out


def roster(espn_path, team_id):
    return {k: v["id"] for k, v in roster_info(espn_path, team_id).items()}


@cache(10800, max_entries=160, max_bytes=16*1024*1024)
def gamelog(espn_path, athlete_id):
    """Most recent regular-season games, newest first, as {statName: value} dicts."""
    try:
        data, _ = get_obj(f"{ESPN_WEB}/{espn_path}/athletes/{athlete_id}/gamelog")
    except Exception as _exc:
        log_fail("core", _exc)
        return []
    names, evmap, seen, games = data.get("names", []), data.get("events", {}), set(), []
    for stype in data.get("seasonTypes", []):
        if "preseason" in stype.get("displayName", "").lower():
            continue
        for cat in stype.get("categories", []):
            for e in cat.get("events", []):
                if e["eventId"] in seen:
                    continue
                seen.add(e["eventId"])
                meta = evmap.get(e["eventId"], {})
                raw = dict(zip(names, e.get("stats", [])))
                if str(raw.get("minutes", "")) in ("0", "0:00") or not any(
                        str(v) not in ("0", "0.0", "0-0", "--", "", "0:00") for v in raw.values()):
                    continue  # listed but didn't play: not a real miss
                abbr = meta.get("opponent", {}).get("abbreviation", "")
                games.append({"id": e["eventId"], "date": meta.get("gameDate", ""),
                              "opp": f"{meta.get('atVs', '')} {abbr}".strip(),
                              "away": meta.get("atVs") == "@", "opp_abbr": abbr,
                              "stats": dict(zip(names, e.get("stats", [])))})
    games.sort(key=lambda g: g["date"], reverse=True)
    return games  # the whole season, newest first (for home/away and head-to-head splits)


@cache(10800, max_entries=48, max_bytes=8*1024*1024)
def team_games(espn_path, team_id):
    """A team's last 10 finished games, newest first: date, opponent, points for/against."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/teams/{team_id}/schedule")
    except Exception as _exc:
        log_fail("core", _exc)
        return []
    out = []
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        if not comp.get("status", {}).get("type", {}).get("completed"):
            continue
        cs = comp.get("competitors", [])
        me = next((c for c in cs if str(c.get("team", {}).get("id")) == str(team_id)), None)
        opp = next((c for c in cs if c is not me), None)
        if not me or not opp:
            continue
        sc = lambda c: float((c.get("score") or {}).get("value", 0) if isinstance(c.get("score"), dict)
                             else c.get("score") or 0)
        out.append({"id": e.get("id"), "date": e.get("date", ""),
                    "opp_id": str(opp.get("team", {}).get("id", "")),
                    "opp": ("@ " if me.get("homeAway") == "away" else "vs ")
                           + opp.get("team", {}).get("abbreviation", ""),
                    "for": sc(me), "against": sc(opp),
                    "lines_for": _lines(me), "lines_against": _lines(opp)})
    out.sort(key=lambda g: g["date"], reverse=True)
    return out[:10]


def _lines(c):
    """Points per period from an ESPN competitor (empty when ESPN doesn't send them)."""
    out = []
    for x in c.get("linescores") or []:
        v = x.get("value", x.get("displayValue")) if isinstance(x, dict) else x
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            return []
    return out


def add_recent(picks, sport, ctx):
    """Last-10-game results behind each pick: the player's stat, or the team's results."""
    espn = SPORTS[sport][1]
    for r in picks:
        if "recent_games" in r:
            continue
        r["recent_games"], r["recent"] = [], ""
        c = ctx.get(r["event_id"], {})
        if r["market"] in TEAM_MARKETS:
            tmap = c.get("team_map", {})
            period, bm = split_market(r["market"])
            pre = f"{period} " if period else ""

            def scored(g):
                return team_score(g["for"], g["against"], g.get("lines_for"), g.get("lines_against"),
                                  period, sport)
            if bm == "Game Total":
                series = []
                for t in (r["away"], r["home"]):
                    tid = tmap.get(tkey(t))
                    if tid:
                        gs = [(g["opp"], a + b) for g in team_games(espn, tid) if (x := scored(g))[0] is not None
                              for a, b in [x]]
                        if gs:
                            series.append((t.split()[-1] + (f" {period}" if period else ""), gs))
                r["recent_games"] = series
                vals = [v for _, gs in series for _, v in gs]
                line = r["point"]
            elif bm == "Team Total":
                tid = tmap.get(tkey(r["selection"]))
                gs = [(g["opp"], scored(g)[0]) for g in team_games(espn, tid)] if tid else []
                gs = [(o, v) for o, v in gs if v is not None]
                r["recent_games"] = [(r["selection"].split()[-1] + f" {pre}points", gs)] if gs else []
                vals = [v for _, v in gs]
                line = r["point"]
            else:
                tid = tmap.get(tkey(r["side"]))
                gs = [(g["opp"], a - b) for g in team_games(espn, tid) if (x := scored(g))[0] is not None
                      for a, b in [x]] if tid else []
                r["recent_games"] = [(r["side"].split()[-1] + f" {pre}margin", gs)] if gs else []
                vals = [v for _, v in gs]
                line = -(r["point"] or 0)  # margin needed to win / cover
            if vals:
                graded = [v for v in vals if v != line]
                hits = sum(v > line if r["side"] not in ("Under", "No") else v < line for v in graded)
                r["recent_rate"], r["recent_n"] = (hits / len(graded) if graded else None), len(graded)
                r["recent"] = f"L{len(vals)}: {hits}/{len(graded)}"
            continue
        if r["point"] is None:
            continue
        ids = {}
        for tid in c.get("team_ids", []):
            ids.update(roster(espn, tid))
        aid = ids.get(pkey(r["selection"]))
        if not aid:
            continue
        gs = [(g["opp"], stat_value(g["stats"], r["market"])) for g in gamelog(espn, aid)]
        gs = [(o, v) for o, v in gs if v is not None][:10]
        if gs:
            vals = [v for _, v in gs]
            graded = [v for v in vals if v != r["point"]]
            hits = sum(v > r["point"] if r["side"] in ("Over", "Yes") else v < r["point"] for v in graded)
            r["recent"] = f"L{len(vals)}: {hits}/{len(graded)} · avg {sum(vals) / len(vals):.1f}"
            r["recent_rate"], r["recent_n"] = (hits / len(graded) if graded else None), len(graded)
            r["recent_games"] = [(r["market"], gs)]


# ---------- line movement + tracking ----------
def line_moves(rows):
    """Compare each line to the first time we saw it, then save this snapshot.

    Returns {"saved": n_rows, "error": str|None}: a snapshot save failure
    used to be swallowed (log only), so the scheduled pull counted the
    opening/closing capture as done and the heartbeat stayed green while
    CLV history silently had a hole. Callers that persist-after-pull
    (jobs/pull.py) now see and report it; other callers may ignore it.

    Corrupt history/rows are skipped row by row, never fatal to the
    pull: a fair_prob stored as percent (55) used to read as a -5445pp
    move, a naive taken_at crashed the whole comparison, and one
    Kalshi quote missing ask_cents blocked every snapshot in the batch."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    if not SB_ON or not rows:
        return {"saved": 0, "error": None}
    ids = sorted({str(r["event_id"]) for r in rows if r.get("event_id")})
    try:
        hist = _paged_snapshots({
            "select": "event_id,market,selection,side,point,fair_prob,taken_at",
            "event_id": f"in.({','.join(ids)})"}, cap=50000, strict=True) if ids else []
    except Exception as _exc:
        log_fail("core", _exc)
        hist = None  # unknown history: dedupe can't run (see save below)
    lam = _num(MOMENTUM.get("lambda")) or 0.0

    def _fair(v):
        v = _num(v)
        return v if v is not None and 0 < v < 1 else None

    def _key(d):
        return (d.get("event_id"), d.get("market"), d.get("selection"),
                d.get("side"))

    clean_hist = []
    for h in hist or []:
        if not isinstance(h, dict) or _fair(h.get("fair_prob")) is None:
            continue
        try:
            taken = ts(h.get("taken_at"))
        except Exception:
            continue
        clean_hist.append({**h, "fair_prob": _fair(h["fair_prob"]),
                           "point": _num(h.get("point")), "_taken": taken})
    clean_hist.sort(key=lambda h: h["_taken"])
    for r in rows:
        # The pure market number, before any learned adjustment or model blend, so a re-run
        # (refresh_moves) compares and saves the market, not our own opinion of it.
        prob = _num(r.get("_mkt0", r.get("prob")))
        r["_mkt0"] = prob if prob is not None and 0 < prob < 100 else None
        ev = _num(r.get("_ev0", r.get("ev")))
        r["_ev0"] = ev if ev is not None else 0.0
        r["move_adj"] = 0.0
        r["point"] = _num(r.get("point"))
    first_at, first_any, series, last_at = {}, {}, defaultdict(list), {}
    for h in clean_hist:
        k = _key(h)
        first_any.setdefault(k, h)
        first_at.setdefault(k + (h["point"],), h)
        series[k + (h["point"],)].append(h)
        last_at[k + (h["point"],)] = h
    current = defaultdict(set)
    for r in rows:
        current[_key(r)].add(r["point"])
    now = datetime.now(timezone.utc)
    for r in rows:
        if r["_mkt0"] is None:
            continue
        k = _key(r)
        # Recent velocity: last snapshot -> now, pp/hour (display/signals
        # only; momentum learning still uses the opening delta). Duplicate
        # snapshots (same time+fair) collapse first so a double-save can't
        # fake a zero-interval jump.
        pts, seen_pts = [], set()
        for h in series.get(k + (r["point"],), []):
            key = (str(h.get("taken_at")), h["fair_prob"])
            if key in seen_pts:
                continue
            seen_pts.add(key)
            pts.append(h)
        r["snapshots_n"] = len(pts)
        if pts:
            last = pts[-1]
            r["last_snapshot_at"] = last.get("taken_at")
            hrs = (now - last["_taken"]).total_seconds() / 3600.0
            if hrs >= 5 / 60:  # under 5m the rate is noise amplification
                recent = r["_mkt0"] - last["fair_prob"] * 100
                r["recent_move_pp"] = round(recent, 2)
                r["move_velocity_pp_hr"] = round(max(-20.0, min(20.0, recent / hrs)), 2)
        f = first_at.get(k + (r["point"],))
        if f:  # same line as before: did the fair probability move?
            if now - f["_taken"] < timedelta(minutes=10):
                continue
            delta = r["_mkt0"] - f["fair_prob"] * 100
            if abs(delta) >= 1:
                r["move"] = f"Opened {f['fair_prob'] * 100:.0f}% → now {r['_mkt0']:.0f}%"
                r["move_pp"] = round(delta, 1)
            if lam:  # learned: part of an early move tends to keep going until the close
                r["move_adj"] = round(max(-MOMENTUM_CAP_PP, min(MOMENTUM_CAP_PP, lam * delta)), 2)
                if abs(r["move_adj"]) >= 0.1 and r.get("move"):
                    r["move"] += f" (counted {r['move_adj']:+.1f} pts more: early moves tend to carry on)"
            continue
        f = first_any.get(k)
        fp = f["point"] if f else None
        # The line we first saw is gone entirely, so the market moved the number.
        if f and fp is not None and r["point"] is not None and fp not in current[k]:
            r["move"] = f"Line moved {fp:g} → {r['point']:g}"
            # A line moving away from your side means the market is backing it.
            r["move_pp"] = 3.0 if ((r["point"] > fp) == (r["side"] == "Over")) else -3.0
    _saved, _save_error = 0, None
    try:
        snap, _seen_snap = [], set()
        for r in rows:
            if r["_mkt0"] is None or not r.get("event_id"):
                continue
            _sk = (r["event_id"], r.get("market"), r.get("selection"),
                   r.get("side"), r["point"],
                   round(r["_mkt0"] / 100, 4))  # price differed -> dup rows saved
            if _sk in _seen_snap:
                continue
            _seen_snap.add(_sk)
            # Identical fair chance saved <10m ago carries no new info;
            # skipping it keeps duplicate rows out of closing/CLV history.
            _last = last_at.get(_key(r) + (r["point"],))
            _dup = False
            if _last is not None:
                _age_m = (now - _last["_taken"]).total_seconds() / 60.0
                if (0 <= _age_m < 10
                        and abs(_last["fair_prob"] - r["_mkt0"] / 100) < 0.00005):
                    _dup = True  # main row only; a moved Kalshi ask still saves below
            if not _dup:
                snap.append({
                    "sport": r.get("sport"), "event_id": r["event_id"],
                    "market": r.get("market"), "selection": r.get("selection"),
                    "side": r.get("side"), "point": r["point"],
                    "fair_prob": round(r["_mkt0"] / 100, 4),
                    "best_price": r.get("price"), "best_book": r.get("book"),
                    "n_books": r.get("books")})
            kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
            ask = _fair((kq or {}).get("ask"))
            if kq and ask is not None:
                _kk = (r["event_id"], r.get("market"),
                       "Kalshi|" + str(r.get("selection") or ""),
                       r.get("side"), r["point"], round(ask, 4))
                if _kk in _seen_snap:
                    continue
                _seen_snap.add(_kk)
                _klast = last_at.get((r["event_id"], r.get("market"),
                                      "Kalshi|" + str(r.get("selection") or ""),
                                      r.get("side"), r["point"]))
                if _klast is not None:
                    _kage = (now - _klast["_taken"]).total_seconds() / 60.0
                    if 0 <= _kage < 10 and abs(_klast["fair_prob"] - ask) < 0.00005:
                        continue  # unchanged Kalshi ask re-saved every pull
                cents = _num(kq.get("ask_cents"))
                cents = int(round(cents)) if cents is not None \
                    and 1 <= cents <= 99 else int(round(ask * 100))
                # Separate row so the book-consensus CLV is unchanged. best_price is the ask in cents.
                snap.append({
                    "sport": r.get("sport"), "event_id": r["event_id"],
                    "market": r.get("market"),
                    "selection": "Kalshi|" + str(r.get("selection") or ""),
                    "side": r.get("side"), "point": r["point"],
                    "fair_prob": round(ask, 4), "best_price": cents,
                    "best_book": "Kalshi", "n_books": kq.get("depth") or 0})
        if hist is None and snap:
            # History read failed: saving blind duplicates opening/closing
            # rows and reported success, keeping the heartbeat green.
            _save_error = "snapshot history read failed; snapshots skipped"
            snap = []
        if snap:
            sb("POST", "props_snapshots", json=snap, prefer="return=minimal")
            _saved = len(snap)
    except Exception as _exc:
        log_fail("core", _exc)
        _save_error = redact(_exc)
    apply_momentum(rows)
    return {"saved": _saved, "error": _save_error}

MOMENTUM = {"lambda": 0.0, "info": {"adopted": False, "reason": "not run"}}
MOMENTUM_CAP_PP = 3.0  # most a learned line-move adjustment can shift a chance, in points


def apply_momentum(rows):
    """Put each row back on its market number plus the learned line-move adjustment. The model
    blend (apply_checks) runs after this, so it is rebuilt from the adjusted market."""
    for r in rows:
        if not isinstance(r, dict) or _num(r.get("_mkt0")) is None:
            continue
        adj = _num(r.get("move_adj")) or 0.0
        if not adj and r.get("prob") == r["_mkt0"]:
            continue
        r["prob"] = round(min(99.0, max(1.0, r["_mkt0"] + adj)), 1)
        dec = decimal(r.get("price"))
        if dec is not None and dec == dec:
            r["ev"] = round((_num(r.get("_ev0")) or 0.0)
                            + (1 - (push_prob(r) or 0.0))
                            * (r["prob"] - r["_mkt0"]) / 100 * dec * 100, 1)
        r.pop("prob_market", None)


def _pick_payload(r, now_iso):
    k = f"{r['event_id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}"
    return {
        "pick_key": k, "sport": r["sport"], "event_id": r["event_id"], "game": r["game"],
        "home_team": r["home"], "away_team": r["away"], "commence_time": r["commence"],
        "market": r["market"], "selection": r["selection"], "side": r["side"],
        "point": r["point"],
        # None when the ticket line differs from the board line, or the
        # leg is model-only: no shipped probability exists for that bet,
        # and inventing one poisons learning (model_prob still saves).
        "prob": (None if r.get("model_only") and r.get("p_cal") is None
                 and r.get("p_canonical") is None
                 else round(canonical_prob(r), 4) if canonical_prob(r) is not None
                 else round(r["prob"] / 100, 4) if r.get("prob") is not None else None),
        "price": r["price"],
        "book": r["book"], "ev": r["ev"], "alerts": r.get("alerts", ""),
        "book_probs": {**(r.get("book_probs") or {}), **prob_meta(r),
                       **({"kalshi_ask_cents": r["kalshi"]["ask_cents"],
                           "kalshi_ticker": r["kalshi"]["ticker"],
                           "kalshi_action": r["kalshi"].get("action"),
                           "settlement_value_dollars": r["kalshi"].get("settlement_value_dollars"),
                           } if r.get("kalshi") else {})},
        "p_canonical": _finite_prob(r.get("p_canonical")),
        "p_cal": _finite_prob(r.get("p_cal")),
        "raw_sim_prob": _pct_prob((r.get("sim") or {}).get("prob")),
        "cal_key": f"{r.get('sport') or ''}|{r.get('market') or ''}|{r.get('side') or ''}",
        # When this read was pulled, for the leakage guards and the
        # latest-read-wins comparison. Never fabricate it: re-logging a
        # stale saved board with a fresh stamp defeats both. _save_picks
        # stamps genuinely new rows at insertion time.
        "board_pulled_at": r.get("_board_pulled_at") or r.get("board_pulled_at"),
        "verdict": r.get("verdict"),
        "model_prob": _num((r.get("model") or {}).get("prob"), 100),
        "model_checks": {c["key"]: round(float(c["prob"]), 4) for c in r["model"]["checks"]
                         if c.get("key") and _finite_prob(c.get("prob")) is not None}
                        if r.get("model") else None,
        "units": r.get("units"), "team": r.get("team"),
        "market_prob": _num(r.get("market_prob", r.get("prob_market")), 100),
        "sim_prob": _num((r.get("sim") or {}).get("prob"), 100),
        "sim_runs": (r.get("sim") or {}).get("runs")}


def log_picks(picks, refresh=()):
    """Save highlighted picks; refresh rows only update a pick that was
    highlighted before (so a PLAY that downgrades to NO stops counting as
    a PLAY in the record, without flooding props_picks with every board
    row -- whole-board learning already lives in props_outcomes)."""
    if not SB_ON or not (picks or refresh):
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    seen, payload, refresh_keys = set(), [], set()
    for r in picks or []:
        row = _pick_payload(r, now_iso)
        if row["pick_key"] in seen:
            continue
        seen.add(row["pick_key"])
        payload.append(row)
    for r in refresh or []:
        row = _pick_payload(r, now_iso)
        if row["pick_key"] in seen:
            continue
        seen.add(row["pick_key"])
        refresh_keys.add(row["pick_key"])
        payload.append(row)
    try:
        _save_picks(payload, refresh_keys)
    except Exception as e:
        return f"Couldn't save picks: {redact(e)}"


PICK_SIM_COLS = ("market_prob", "sim_prob", "sim_runs",
                 "p_canonical", "p_cal", "raw_sim_prob", "cal_key",
                 "board_pulled_at")


def _existing_picks(keys):
    """{pick_key: row} for saved picks, or None if the lookup failed
    (caller then falls back to insert-only, the old behavior)."""
    out = {}
    keys = sorted(keys)
    for select in ("pick_key,result,verdict,commence_time,board_pulled_at",
                   "pick_key,result,verdict,commence_time"):
        try:
            for i in range(0, len(keys), 40):
                chunk = ",".join('"' + k.replace('"', '') + '"' for k in keys[i:i + 40])
                for r in sb("GET", "props_picks", params={
                        "select": select,
                        "pick_key": f"in.({chunk})"}) or []:
                    out[r["pick_key"]] = r
            return out
        except Exception as _exc:
            status = getattr(getattr(_exc, "response", None), "status_code", None)
            if status != 400 or select.endswith("commence_time"):
                log_fail("core", _exc)
                return None
            out = {}  # older DB without board_pulled_at: retry without it
    return out


def _save_picks(payload, refresh_keys=()):
    """Save picks as the LATEST pre-game read, frozen at tip.

    Insert-only (the old ignore-duplicates) froze each pick at first
    sighting: a morning PLAY that downgraded by tip still counted as a
    PLAY, a HIGH that upgraded never did, and upgrade alerts could never
    fire. Now an ungraded pick whose game hasn't started is updated to
    the newest read; graded rows, HIST/CSV training rows, and anything
    already started are never touched. A brand-new pick is inserted even
    after tip (a placed bet/ticket still needs grading) -- its
    board_pulled_at stamp lets learning exclude it as post-tip.
    A database without the sim columns yet still saves the rest."""
    if not payload:
        return
    existing = _existing_picks([r["pick_key"] for r in payload])
    if existing is None:
        rows = [r for r in payload if r["pick_key"] not in refresh_keys]
        prefer = "resolution=ignore-duplicates,return=minimal"
    else:
        now = datetime.now(timezone.utc)
        rows = []
        for r in payload:
            old = existing.get(r["pick_key"])
            if old is not None:
                if old.get("result") is not None or old.get("verdict") == "HIST":
                    continue  # graded / training row: history, never rewrite
                try:
                    if ts(old.get("commence_time") or r["commence_time"]) <= now:
                        continue  # frozen at tip
                except Exception:
                    continue
                # Latest read wins by PULL TIME, not write order: an older
                # board finishing later (concurrent pull vs refresh, a
                # retry) must not overwrite the newer read, and an
                # unstamped re-log must not overwrite a stamped one.
                old_stamp, new_stamp = old.get("board_pulled_at"), r.get("board_pulled_at")
                old_i, new_i = pricing.instant(old_stamp), pricing.instant(new_stamp)
                if old_stamp and (new_i is None or (old_i is not None and new_i <= old_i)):
                    continue
                if r["pick_key"] in refresh_keys and old.get("verdict") not in ("PLAY", "HIGH"):
                    continue  # refresh only downgrades a former highlight
            elif r["pick_key"] in refresh_keys:
                continue  # refresh rows never create picks
            if not r.get("board_pulled_at"):
                # New row (or unstamped old row): insertion time is the
                # honest stamp, so post-tip inserts stay leakage-visible.
                r = {**r, "board_pulled_at": now.isoformat()}
            rows.append(r)
        prefer = "resolution=merge-duplicates,return=minimal"
    if not rows:
        return
    kw = dict(params={"on_conflict": "pick_key"}, prefer=prefer)
    try:
        sb("POST", "props_picks", json=rows, **kw)
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status != 400:  # an unknown column is a 400; anything else is a real failure
            raise
        # Partial schema: dropping the sim columns on a merge-upsert would
        # update prob/verdict while keeping the OLD p_cal/board_pulled_at,
        # leaving canonical readers on a stale prob forever. Null the
        # mirrors so readers fall back to the new prob; if even those
        # columns don't exist, save inserts only and leave existing rows
        # internally consistent.
        retry = [{**{k: v for k, v in row.items() if k not in PICK_SIM_COLS},
                  "p_cal": None, "p_canonical": None,
                  "board_pulled_at": row.get("board_pulled_at")} for row in rows]
        try:
            sb("POST", "props_picks", json=retry, **kw)
        except Exception as e2:
            if getattr(getattr(e2, "response", None), "status_code", None) != 400:
                raise
            inserts = [{k: v for k, v in row.items() if k not in PICK_SIM_COLS}
                       for row in rows
                       if existing is None or row["pick_key"] not in existing]
            if inserts:
                sb("POST", "props_picks", json=inserts, **kw)


def box_stats(espn_path, espn_event_id):
    """{player key: {statName: value}} from an ESPN box score."""
    try:
        data, _ = get_obj(f"{ESPN}/{espn_path}/summary", event=espn_event_id)
    except Exception as _exc:
        _ESPN_FAILS[0] += 1
        log_fail("core", _exc)
        return {}
    out = defaultdict(dict)
    for team in data.get("boxscore", {}).get("players", []):
        for entry in team.get("statistics", []):
            keys = entry.get("keys") or entry.get("names") or []
            pitching = "earnedRuns" in keys
            for a in entry.get("athletes", []):
                d = out[pkey(a.get("athlete", {}).get("displayName", ""))]
                for k, v in zip(keys, a.get("stats", [])):
                    d[("p_" + k) if pitching else k] = v
                # On the sheet but 0:00, or flagged did-not-play: a void, not a zero.
                d["__played"] = "0" if (a.get("didNotPlay") or not grading.player_played(a, d)) else "1"
    return out


def grade_pending(limit=80, oldest_first=False, min_age_h=4):
    """Auto-grade finished picks from ESPN final scores and box scores.

    Newest first by default, so picks that can never be graded (a player who
    sat out, a postponed game) can't crowd out today's picks once there are
    more of them than the batch size. oldest_first=True works through the
    backlog instead (backfilled days, picks from days the app wasn't opened),
    which newest-first batches never reach."""
    if not SB_ON:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=min_age_h)).isoformat()
    try:
        pend = sb("GET", "props_picks", params={
            "select": "id,sport,home_team,away_team,commence_time,market,selection,side,point,book,book_probs,price",
            "result": "is.null", "commence_time": f"lt.{cutoff}",
            "order": "commence_time.asc" if oldest_first else "commence_time.desc",
            "limit": str(limit)})
    except Exception as _exc:
        log_fail("core", _exc)
        return 0
    graded, boxes, _seen_ids = 0, {}, set()
    give_up = datetime.now(timezone.utc) - timedelta(days=3)
    for p in pend if isinstance(pend, list) else []:
        if not isinstance(p, dict) or p.get("sport") not in SPORTS \
                or p.get("id") is None or p["id"] in _seen_ids:
            continue  # duplicate rows patched/counted twice
        _seen_ids.add(p["id"])
        res, actual = None, None
        fails0 = _ESPN_FAILS[0]
        try:
            espn = SPORTS[p["sport"]][1]
            e, comp = espn_match(espn, ts(p["commence_time"]), p["home_team"], p["away_team"])
            if comp is None and _ESPN_FAILS[0] != fails0:
                raise EspnUnavailable("scoreboard")
            status = ((comp or {}).get("status") or (e or {}).get("status") or {}).get("type", {})
            if comp and status.get("completed"):
                # Keep the actual stat: it was computed then thrown away,
                # so props_picks.actual was always NULL and the Record
                # autopsy's close-to-the-line read could never fire.
                res, actual = grade_one(p, espn, e, comp, boxes)
        except EspnUnavailable:
            continue  # ESPN didn't answer: retry on a later run, never void
        except Exception as ex:
            print("grade_pending failed:", p.get("id"), ex)
        if res is None:
            # Still can't be graded 3 days after the game: mark it void (like a scratched bet) so it stops
            # being retried. Void picks don't count in the record or the learning; you can still edit it.
            try:
                if ts(p["commence_time"]) >= give_up:
                    continue
            except Exception:
                continue  # unparseable start: never void on a guess
            res = "void"
        body = {"result": res, "actual": actual,
                "graded_at": datetime.now(timezone.utc).isoformat()}
        try:
            try:
                sb("PATCH", "props_picks", params={"id": f"eq.{p['id']}"}, json=body)
            except Exception as e:
                # Older DB without the actual column: grade without it
                # rather than leaving the pick ungraded forever.
                if getattr(getattr(e, "response", None), "status_code", None) != 400:
                    raise
                sb("PATCH", "props_picks", params={"id": f"eq.{p['id']}"},
                   json={k: v for k, v in body.items() if k != "actual"})
            graded += 1
        except Exception as _exc:
            log_fail("core", _exc)
            pass
    return graded


def _team_index(sc, name, p):
    """Which of the game's teams a bet's team name means. Full name first; then home/away from the
    odds feed; then the nickname, only if just one team has it."""
    full = [j for j, (n, _, _) in enumerate(sc) if team_full(n) == team_full(name)]
    if len(full) == 1:
        return full[0]
    side = "home" if name == p.get("home_team") else "away" if name == p.get("away_team") else None
    by_side = [j for j, (n, ha, _) in enumerate(sc) if side and ha == side and tkey(n) == tkey(name)]
    if len(by_side) == 1:
        return by_side[0]
    nick = [j for j, (n, _, _) in enumerate(sc) if tkey(n) == tkey(name)]
    return nick[0] if len(nick) == 1 else None


def _kalshi_official_grade(p):
    """Grade a Kalshi bet from official settlement_value_dollars when we have it.

    Sportsbook picks return None so the existing box-score / DNP void path stays.
    """
    if not grading.is_kalshi_bet(p):
        return None
    settle = p.get("settlement_value_dollars")
    bp = p.get("book_probs") if isinstance(p.get("book_probs"), dict) else {}
    if settle is None:
        settle = bp.get("settlement_value_dollars")
    ticker = grading.kalshi_pick_ticker(p)
    if settle is None and ticker:
        try:
            live = kalshi_client.fetch_market(ticker)
        except Exception as exc:
            log_fail("kalshi settlement", exc)
            live = None
        if isinstance(live, dict):
            settle = live.get("settlement_value_dollars")
    if settle is None:
        return None
    graded = grading.kalshi_grade_from_settlement(p, settle)
    return graded


def grade_one(p, espn, e, comp, boxes):
    """(result, actual number) for one bet on a finished game, or (None, None) if it can't be graded.
    The actual number is the stat, the game/team total, or the side's margin. boxes caches box scores by
    ESPN event id, so a whole board costs one box-score call."""
    if not isinstance(p, dict) or not isinstance(comp, dict) or not isinstance(e, dict):
        return None, None
    official = _kalshi_official_grade(p)
    if official is not None:
        return official
    try:
        pt = None if p.get("point") is None else float(p["point"])
    except (TypeError, ValueError):
        return None, None
    if pt is not None and not math.isfinite(pt):
        return None, None
    if p.get("market") in TEAM_MARKETS:
        period, bm = split_market(p["market"])
        sc = []  # (ESPN team name, home/away, points) - a list, so two teams with one nickname both count
        for c in comp.get("competitors") or []:
            if not isinstance(c, dict) or not isinstance(c.get("team"), dict):
                return None, None
            raw = c.get("score")
            try:
                display = float(raw.get("value", 0) if isinstance(raw, dict) else raw or 0)
            except (TypeError, ValueError):
                return None, None
            if not math.isfinite(display):
                return None, None
            if period:
                v = period_points(_lines(c), period, p["sport"])
            else:
                v = display
            sc.append((c["team"].get("displayName") or "", c.get("homeAway", ""), v))
        if any(v is None for _, _, v in sc):
            return None, None  # period scores not posted yet
        # Full-game markets settle on the final score; for the NHL that includes the shootout
        # winner's goal, as books and exchanges count it (grading module note).
        if bm == "Game Total":
            val = actual = sum(v for _, _, v in sc)
            line = pt
        elif bm == "Team Total":
            i = _team_index(sc, p["selection"], p)
            val = actual = None if i is None else sc[i][2]
            line = pt
        else:
            i = _team_index(sc, p["side"], p)
            me = None if i is None else sc[i][2]
            opp = next((v for j, (_, _, v) in enumerate(sc) if j != i), None) if i is not None else None
            if me is None or opp is None:
                return None, None
            val, line = me + (pt or 0), opp
            actual = me - opp
        if val is None or line is None:
            return None, None
    else:
        if e.get("id") not in boxes:
            fails0 = _ESPN_FAILS[0]
            bx = box_stats(espn, e.get("id"))
            if _ESPN_FAILS[0] != fails0:
                raise EspnUnavailable("box score")  # don't cache a failed read for the whole game
            boxes[e.get("id")] = bx
        d = boxes[e.get("id")].get(pkey(p.get("selection"))) \
            if isinstance(boxes.get(e.get("id")), dict) else None
        if d is not None and (d.get("__played") == "0" or not grading.player_played({}, d)):
            official = _kalshi_official_grade(p)
            if official is not None:
                return official
            if grading.is_kalshi_bet(p):
                return None, None  # wait for Kalshi's official settlement, do not sportsbook-void
            return "void", None  # listed, but did not play
        official = _kalshi_official_grade(p)
        if official is not None:
            return official
        val = actual = stat_value(d, p.get("market")) if d else None
        if val is None and d:
            val = actual = grading.football_zero(d, p.get("market"))
        if val is None:
            return None, None  # can't find the player - leave for manual grading
        line = pt if pt is not None else 0.5
    if val is None or line is None or not math.isfinite(val) or not math.isfinite(line):
        return None, None  # a NaN actual is ungraded, never a phantom push
    if p.get("side") in ("Under", "No"):
        res = "win" if val < line else "loss" if val > line else "push"
    else:
        res = "win" if val > line else "loss" if val < line else "push"
    return res, float(actual)


def _num(x, scale=1.0):
    try:
        v = None if x is None else float(x) / scale
    except (TypeError, ValueError):
        return None
    return round(v, 4) if v is not None and math.isfinite(v) else None


# How many ungraded boards one run lists (ids and teams only, no rows).
# Grading used to list exactly max_games, oldest first, so boards ESPN
# couldn't match yet (postponed games, unmatched college games) took
# every slot for 3 days and newer games waited behind them.
GRADE_LIST_LIMIT = 300


def grade_boards(max_games=20, event_id=None, min_age_h=4):
    """After each game finishes, grade EVERY bet on its last pre-game board (not just the picks) and save
    the board's numbers next to the result in props_outcomes. learn() trains on these, so the model's
    check weights, book weights and calibration learn from the whole board instead of only the bets
    it already liked. Returns (games graded, bets saved)."""
    if not SB_ON:
        return 0, 0
    # event_id: grade one game the moment the Live tab sees it final (its
    # outcomes reach learn()/sim_cal hours sooner). The completed check
    # below still guards it; the 4-hour wait is only for the sweep.
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=0 if event_id else min_age_h)).isoformat()
    try:
        # List the boards WITHOUT their rows. An NBA board is ~1 MB of rows,
        # and asking for 20 of them at once timed out in the database every
        # time (Dec 15), so no board was ever graded and learn() had no data.
        boards = sb("GET", "props_board", params={
            "select": "event_id,sport,home_team,away_team,commence_time,pulled_at",
            "graded_at": "is.null", "commence_time": f"lt.{cutoff}",
            **({"event_id": f"eq.{event_id}"} if event_id else {}),
            "order": "commence_time.asc", "limit": str(max(max_games, GRADE_LIST_LIMIT))}) or []
    except Exception as _exc:
        log_fail("core", _exc)
        return 0, 0
    games = saved = loaded = 0
    for b in boards if isinstance(boards, list) else []:
        if not isinstance(b, dict) or not b.get("event_id"):
            continue  # one malformed board row crashed the whole batch
        sport = b.get("sport")
        if sport not in SPORTS:
            continue
        if loaded >= max_games:
            break  # the rest wait for the next run; matching above costs no rows
        espn = SPORTS[sport][1]
        fails0 = _ESPN_FAILS[0]
        try:
            e, comp = espn_match(espn, ts(b["commence_time"]), b["home_team"], b["away_team"])
        except Exception as _exc:
            log_fail("core", _exc)
            continue
        if comp is None and _ESPN_FAILS[0] != fails0:
            continue  # ESPN didn't answer: retry later, don't give up on the board
        status = ((comp or {}).get("status") or (e or {}).get("status") or {}).get("type", {})
        if not comp or not status.get("completed"):
            # Postponed / never found: stop retrying after 3 days.
            if ts(b["commence_time"]) < datetime.now(timezone.utc) - timedelta(days=3):
                try:
                    sb("PATCH", "props_board", params={"event_id": f"eq.{b['event_id']}"},
                       json={"graded_at": datetime.now(timezone.utc).isoformat()})
                except Exception as _exc:
                    log_fail("core", _exc)
                    pass
            continue
        if "rows" not in b:
            try:  # one board's rows at a time
                got = sb("GET", "props_board", params={
                    "select": "rows", "event_id": f"eq.{b['event_id']}", "limit": "1"}) or []
            except Exception as _exc:
                log_fail("core", _exc)
                continue  # try this board again on a later run
            b["rows"] = unpack_board_rows((got[0] or {}).get("rows")) if got and isinstance(got, list) \
                and isinstance(got[0], dict) else []
        loaded += 1  # count only once rows are actually in hand
        boxes, out, seen = {}, [], set()
        game = f"{b['away_team']} @ {b['home_team']}"
        espn_down = False
        try:
            pregame = ts(b["pulled_at"]) <= ts(b["commence_time"])
        except Exception:
            pregame = False  # no proof the prices were from before the start
        _brows = b.get("rows") if isinstance(b.get("rows"), list) else []
        # The board shows one headline per player/market/side (combine_cards);
        # its alt lines are options on that card, and props_picks already
        # logs only the headline. Grade the record the same way: a PLAY/HIGH
        # on a non-headline line is stored as NO, so one ladder is one bet in
        # the hit rate and in every learner that filters on verdict.
        try:
            _heads = {pk({**r, "event_id": b["event_id"]})
                      for r in combine_cards([{**r, "event_id": b["event_id"]}
                                              for r in _brows if isinstance(r, dict)])}
        except Exception as _exc:
            log_fail("core", _exc)
            _heads = None
        for r in _brows:
            if not isinstance(r, dict) or not r.get("market") \
                    or not r.get("selection") or not r.get("side"):
                continue
            if espn_down:
                break
            try:
                # sport: half/quarter/period lines and the NHL shootout rule need it
                p = {"market": r["market"], "selection": r["selection"], "side": r["side"], "point": r.get("point"),
                     "home_team": b["home_team"], "away_team": b["away_team"], "sport": sport}
                k = f"{b['event_id']}|{p['market']}|{p['selection']}|{p['side']}|{p['point']}"
                if k in seen:
                    continue
                seen.add(k)
                res, actual = grade_one(p, espn, e, comp, boxes)
            except EspnUnavailable:
                espn_down = True  # box score didn't load: grade this board on a later run
                break
            except Exception as _exc:
                log_fail("core", _exc)
                continue
            if res is None:
                continue
            m = r.get("model") if isinstance(r.get("model"), dict) else {}
            sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
            try:
                price_v = int(float(r["price"])) if r.get("price") is not None else None
            except (TypeError, ValueError, OverflowError):
                price_v = None  # junk price crashed the batch mid-board
            out.append({
                "pick_key": k, "sport": sport, "event_id": b["event_id"], "game": game,
                "commence_time": b["commence_time"], "market": p["market"], "selection": p["selection"],
                "side": p["side"], "point": _num(p["point"]),
                "prob": round(canonical_prob(r), 4) if canonical_prob(r) is not None else _num(r.get("prob"), 100), "ev": _num(r.get("ev")),
                "market_prob": _num(r.get("market_prob", r.get("prob_market")), 100),
                "true_prob": _num(r.get("true_prob"), 100), "edge_pp": _num(r.get("edge_pp")),
                "price": price_v, "book": r.get("book"),
                "book_probs": {**(r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}), **prob_meta(r),
                               # Paper-only price-first test (price_first.py); no verdict reads it.
                               **price_first.stamp({**r, "price": price_v}, BOOK_WEIGHT,
                                                   stale=signals_mod.stale_flag(r), before_start=pregame)},
                "model_prob": _num(m.get("prob"), 100) if m else None,
                "model_checks": {c["key"]: round(float(c["prob"]), 4) for c in m.get("checks") or []
                                 if c.get("key") and _finite_prob(c.get("prob")) is not None} if m else None,
                "sim_prob": _num(sm.get("prob"), 100), "sim_runs": sm.get("runs"),
                "verdict": ("NO" if _heads is not None and k not in _heads
                            and r.get("verdict") in ("PLAY", "HIGH") else r.get("verdict")),
                "actual": actual, "result": res,
                "graded_at": datetime.now(timezone.utc).isoformat(),
                "board_pulled_at": b.get("pulled_at")})
        if espn_down:
            continue  # nothing saved or marked graded; this board is retried on a later run
        # ESPN sometimes answers 200 with an empty box. Team markets can still
        # grade from the score, but player props are skipped. Closing the board
        # here would stamp graded_at and later trim_graded_boards would drop
        # the rows before those props were ever scored.
        box_blank = (_player_props_unscored(_brows, boxes)
                     and not any(isinstance(row, dict) and row.get("market") not in TEAM_MARKETS
                                 for row in out))
        try:
            for i in range(0, len(out), 500):
                try:
                    sb("POST", "props_outcomes", params={"on_conflict": "pick_key"}, json=out[i:i + 500],
                       prefer="resolution=merge-duplicates,return=minimal")
                except Exception as _e:
                    # Older DB without the ev column (run supabase/schema.sql):
                    # save the rest rather than losing the whole board.
                    if getattr(getattr(_e, "response", None), "status_code", None) != 400:
                        raise
                    sb("POST", "props_outcomes", params={"on_conflict": "pick_key"},
                       json=[{k: v for k, v in row.items() if k not in ("ev", "graded_at")}
                             for row in out[i:i + 500]],
                       prefer="resolution=merge-duplicates,return=minimal")
            if box_blank:
                saved += len(out)
                continue  # leave graded_at unset so a later sweep retries
            sb("PATCH", "props_board", params={"event_id": f"eq.{b['event_id']}"},
               json={"graded_at": datetime.now(timezone.utc).isoformat()})
        except Exception as ex:
            print("grade_boards save failed:", game, ex)
            continue
        games += 1
        saved += len(out)
    return games, saved


def _player_props_unscored(rows, boxes):
    """True when the board has player props and ESPN's box score came back empty."""
    props = [r for r in (rows or []) if isinstance(r, dict) and r.get("market")
             and r.get("selection") and r.get("side")
             and r.get("market") not in TEAM_MARKETS]
    if not props:
        return False
    if not boxes:
        return True
    return all(not bx for bx in boxes.values())


RECHECK_AFTER_H, RECHECK_DAYS, RECHECK_GAMES = 12, 3, 80


def recheck_grades(now=None, max_games=RECHECK_GAMES):
    """Grade recent games a second time, for stats the league corrected later.

    Bets are graded minutes after the final whistle; an assist or rebound is
    sometimes given to someone else the next day. Dec 25 2026: 14 of 39,762
    checked grades had the wrong winner for that reason. Only a changed number
    is written, on the learning row and on the saved pick. A bet is never
    turned into a void here. Returns (games checked, grades changed)."""
    if not SB_ON:
        return 0, 0
    now = now or datetime.now(timezone.utc)
    lo, hi = now - timedelta(days=RECHECK_DAYS), now - timedelta(hours=RECHECK_AFTER_H)
    try:
        boards = sb("GET", "props_board", params={
            "select": "event_id,sport,home_team,away_team,commence_time", "graded_at": "not.is.null",
            "and": f"(commence_time.gte.{lo.isoformat()},commence_time.lte.{hi.isoformat()})",
            "order": "commence_time.desc", "limit": str(max_games)}) or []
    except Exception as _exc:
        log_fail("recheck grades", _exc)
        return 0, 0
    games = changed = 0
    changed_keys = []
    for b in boards if isinstance(boards, list) else []:
        if not isinstance(b, dict) or not b.get("event_id") or b.get("sport") not in SPORTS:
            continue
        try:
            espn = SPORTS[b["sport"]][1]
            e, comp = espn_match(espn, ts(b["commence_time"]), b["home_team"], b["away_team"])
            status = ((comp or {}).get("status") or (e or {}).get("status") or {}).get("type", {})
            if not comp or not status.get("completed"):
                continue
            rows = _paged("props_outcomes", {
                "select": "pick_key,market,selection,side,point,result,actual",
                "event_id": f"eq.{b['event_id']}", "result": "in.(win,loss,push)",
                "order": "pick_key.asc"}, strict=True)
            boxes = {}
            for r in rows:
                old = _num(r.get("actual"))
                if old is None:
                    continue
                res, actual = grade_one({**r, "sport": b["sport"], "home_team": b["home_team"],
                                         "away_team": b["away_team"]}, espn, e, comp, boxes)
                if res not in ("win", "loss", "push") or _num(actual) == old:
                    continue
                body = {"result": res, "actual": actual, "graded_at": now.isoformat()}
                where = {"pick_key": f"eq.{r['pick_key']}"}
                sb("PATCH", "props_picks", params={**where, "result": "in.(win,loss,push)"}, json=body)
                # Last, so a failure above leaves this row to be found again next run.
                sb("PATCH", "props_outcomes", params=where, json=body)
                changed += 1
                if r.get("pick_key"):
                    changed_keys.append(r["pick_key"])
            games += 1
        except EspnUnavailable:
            continue  # a later run tries this game again
        except Exception as _exc:
            log_fail("recheck grades", _exc)
    if changed_keys:
        # Placed bets and tickets were copied from the first grade. A later
        # ESPN correction must rewrite those too, or Record / bankroll / ticket
        # PnL stay on the stale winner.
        try:
            grade_bets(keys=changed_keys)
            grade_tickets(keys=changed_keys)
        except Exception as _exc:
            log_fail("recheck grades", _exc)
    return games, changed


# Saved boards are the biggest thing in the database (an NBA board is
# ~1.6 MB of rows; Dec 16 alone was 27 MB) and Supabase's free plan stops
# at 500 MB. Once a game is graded, every bet on its board is copied into
# props_outcomes, which is what learning reads (calibration, the market
# guard, check/book weights, the sim's CAL refit, the accuracy check).
# Nothing reads a graded board's rows again: load_boards() reads only
# upcoming games, grade_boards() only ungraded ones, and the Live screen
# only boards within 8 hours of tip-off. So a day after the game starts
# (graded by then), the board's rows are cleared. Dec 20 2026: waiting a
# week left ~150 graded boards (111 MB) sitting in the database and hit
# the 440 MB pause. Kept: the board's row itself
# (teams, times, graded_at, ctx) and its raw odds. Boards that were
# closed without any outcomes saved (postponed / never matched) keep
# their rows, since nothing learned from them yet.
TRIM_BOARDS_AFTER_DAYS = 1


def trim_graded_boards(max_boards=200, now=None):
    """Clear the rows of boards graded into props_outcomes over a day ago.
    Returns how many boards were trimmed. Never raises."""
    if not SB_ON:
        return 0
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=TRIM_BOARDS_AFTER_DAYS)).isoformat()
    try:
        boards = sb("GET", "props_board", params={
            "select": "event_id", "graded_at": "not.is.null", "rows": "not.is.null",
            "commence_time": f"lt.{cutoff}", "order": "commence_time.asc",
            "limit": str(max_boards)}) or []
    except Exception as _exc:
        log_fail("core.trim_graded_boards", _exc)
        return 0
    trimmed = 0
    for b in boards:
        eid = b.get("event_id")
        if not eid:
            continue
        try:
            have = sb("GET", "props_outcomes", params={
                "select": "pick_key,market", "event_id": f"eq.{eid}", "limit": "500"}) or []
            if not have:
                continue  # nothing from this board was learned yet: keep it
            player_learned = any(isinstance(row, dict) and row.get("market")
                                 and row.get("market") not in TEAM_MARKETS
                                 for row in have)
            if not player_learned:
                # Team markets can grade from the final score while an empty
                # box leaves player props unscored. Keep the rows until those
                # props land in props_outcomes (or the board had none).
                got = sb("GET", "props_board", params={
                    "select": "rows", "event_id": f"eq.{eid}", "limit": "1"}) or []
                rows = unpack_board_rows((got[0] or {}).get("rows")) if got and isinstance(got, list) \
                    and isinstance(got[0], dict) else []
                if any(isinstance(r, dict) and r.get("market") and r.get("selection")
                       and r.get("side") and r.get("market") not in TEAM_MARKETS
                       for r in (rows if isinstance(rows, list) else [])):
                    continue
            sb("PATCH", "props_board", params={"event_id": f"eq.{eid}", "graded_at": "not.is.null"},
               json={"rows": None}, prefer="return=minimal")
            trimmed += 1
        except Exception as _exc:
            log_fail("core.trim_graded_boards", _exc)
    return trimmed


# ---------- the 5 gates ----------
# 1 Lineup  - player confirmed (questionable = NO BET - PENDING NEWS; NHL goalies must be confirmed)
# 2 Price   - at least +2.5% EV at the best price, and the market isn't moving against it
# 3 Matchup - last 10, home/away split and this season vs tonight's opponent all clear break-even
# 4 Situation - no back-to-back, no bad weather
# 5 Risk    - devil's-advocate list + 0.25x Kelly sizing, capped at 2 units
EV_MIN, KELLY_FRAC, MAX_UNITS = 2.5, 0.25, 2.0
GATES = ["Lineup", "Price", "Matchup", "Situation", "Risk"]
OUT_WORDS = ("out", "doubtful", "suspen", "suspended", "suspension", "injured reserve", "injury reserve", "inactive", "physically unable", "non football injury", "pup", "nfi", "ir")
PENDING_WORDS = ("questionable", "day-to-day", "day to day", "game-time", "game time",
                 "gtd", "pending", "doubtful")


def status_kind(s):
    """Normalize an injury-feed status conservatively.

    Known healthy/available labels are clear. Ruled-out labels block. Explicit
    uncertainty and unfamiliar non-empty labels remain pending instead of
    silently passing the lineup gate.
    """
    s = " ".join(str(s or "").strip().lower().replace("_", " ").replace("-", " ").split())
    if not s:
        return "ok"
    if any(w == s or s.startswith(w + " ") for w in OUT_WORDS):
        return "out"
    if any(w in s for w in PENDING_WORDS):
        return "pending"
    if s in ("active", "available", "healthy", "cleared", "full participation",
             "no injury", "not listed", "probable", "probable to play"):
        return "ok"
    # New or provider-specific status labels should require a human/news check.
    return "pending"


# Fee-adjusted cost of one contract at 1c..99c: the same for every bet.
_KALSHI_COSTS = tuple(pricing.cost_per_contract(c / 100) for c in range(1, 100))


def kalshi_max_cents(p, ev_min=None):
    """Highest Kalshi ask (cents) that still clears the EV gate after the
    taker fee, at the conservative one-contract fee. A probability
    outside (0, 1) -- e.g. 70 meaning percent -- has no cap, not 99c."""
    p = _num(p)
    if p is None or not 0 < p < 1:
        return None
    ev_min = EV_MIN if ev_min is None else _num(ev_min)
    if ev_min is None or ev_min < 0:
        return None
    best = None
    for c, cost in enumerate(_KALSHI_COSTS, 1):
        if cost > 0 and p / cost - 1 >= ev_min / 100:
            best = c
    return best


# Justin's profile is the default. The app's sidebar can switch this, and the
# head-to-head slider overrides h2h_min without editing the profile.
ACTIVE_PROFILE = profiles.DEFAULT
H2H_MIN = None
KALSHI_WARNINGS = []
_KALSHI_LAST_GOOD = {}


def active_profile():
    p = profiles.get(ACTIVE_PROFILE)
    if H2H_MIN is not None:
        p["h2h_min"] = float(H2H_MIN)
    # Sizes are percents of bankroll, so one "unit" is 1% of it. The flat $10
    # made the Kalshi depth cap and fee rounding judge the wrong stake on any
    # bankroll other than $1,000.
    if SB_ON:
        import bankroll
        p["unit_dollars"] = bankroll.parse_config(setting(bankroll.SETTING_KEY))["bankroll"] / 100.0
    return p


def american(dec):
    """Decimal odds -> American string, '' when there is no such price
    (dec <= 1 divided by zero / priced a certainty)."""
    dec = _num(dec)
    if dec is None or dec <= 1:
        return ""
    return f"+{round((dec - 1) * 100)}" if dec >= 2 else f"{round(-100 / (dec - 1))}"


def player_index(espn, c):
    """{player key: (ESPN athlete id, team key, position, headshot)} for both teams."""
    out = {}
    for tk, tid in (c.get("team_map") or {}).items():
        if tid:
            for p, a in roster_info(espn, tid).items():
                out[p] = (a["id"], tk, a["pos"], a["head"])
    return out


def pace_ratio(espn, c, total_line):
    """Pace residual: market total vs the efficiency-expected total.

    >1 = the market expects more scoring than both teams' opponent-
    adjusted efficiency explains, i.e. a faster game. Falls back to
    the raw recent-total comparison when efficiency ratings are thin."""
    lists = [team_games(espn, tid)
             for tid in (c.get("team_map") or {}).values() if tid]
    if not total_line:
        return None
    expected = efficiency_expected_total(lists)
    if expected:
        return total_line / expected
    tots = [g["for"] + g["against"] for lst in lists for g in lst]
    if not tots:
        return None
    return total_line / (sum(tots) / len(tots))


def rate(vals, line, side):
    """Hit rate excluding pushes; No grades like Under, Yes like Over."""
    graded = [v for v in vals or []
              if isinstance(v, (int, float)) and math.isfinite(v) and v != line]
    if not graded:
        return None, 0, 0
    hits = sum(v > line if side not in ("Under", "No") else v < line for v in graded)
    return hits / len(graded), hits, len(graded)


def fetch_logs(espn, ids):
    """Pull many players' game logs at once (each is cached for 3 hours)."""
    import model
    ids = list(ids)
    with ThreadPoolExecutor(8) as ex:
        return dict(zip(ids, ex.map(lambda a: model.season_log(espn, a), ids)))


def one_book_edge(r, p, ev_min):
    """The fail text when the edge rests on one book's price, else None.

    PLAY picks went 18-35 from Dec 12-15 (the app said ~55%), and the ones
    priced at Bovada went 4-15: one book far off the rest was the whole
    "edge", and that book turned out right. So a PLAY also needs the next
    best price at a different book to clear the EV bar. An unreadable
    second price is not a pass: the corroboration simply does not exist,
    and "+nan% EV" is not a reason anyone can act on."""
    second = r.get("second_price") if isinstance(r, dict) else None
    if second is None:
        return None
    p, ev_min = _num(p), _num(ev_min)
    if p is None or not 0 < p < 1 or ev_min is None:
        return "Only one book pays this and the edge cannot be checked"
    if not pricing.valid_american(second):
        return (f"Only {r.get('book')} pays this: the next book's price "
                f"is unreadable, so the edge is uncorroborated")
    q_ = push_prob(r) or 0.0
    ev2 = round((1 - q_) * (p * decimal(second) - 1) * 100, 1)
    if ev2 >= ev_min:
        return None
    return (f"Only {r.get('book')} pays this: at {r.get('second_book') or 'the next book'} "
            f"{fmt_odds(second)} it's {ev2:+.1f}% EV")


def price_gate(r, p, ev_min, bar=""):
    """The Price gate for a row at chance p: ("pass" | "fail", why).

    One function for the first pass and the re-judge on the shipped chance.
    The re-judge used to carry a shorter copy that left out three rules (a
    book you can bet at, the books' own chance clearing the price, the
    minimum lean), so a row they had failed came back as a pass and the
    Standard profile could call it a PLAY."""
    ev, move = _num(r.get("ev")), _num(r.get("move_pp"))
    if not pricing.valid_american(r.get("price")):
        return "fail", "Best price is unreadable"
    if move is not None and move <= -3:
        return "fail", "Market moving against this side"
    if ev is None:
        return "fail", "EV is unreadable at this price"
    if ev < ev_min:
        return "fail", (f"{ev:+.1f}% EV — needs {r.get('price_needed')} or better"
                        + (f" (Kalshi ≤ {r['kalshi_max']}¢)" if r.get("kalshi_max") else "") + bar)
    one = one_book_edge(r, p, ev_min)
    if one:
        return "fail", one
    if r.get("book_bettable") is False:
        return "fail", (f"Best price is at {r.get('book')}, not a book you can bet at "
                        "(Settings → Books you can bet at)")
    clear = books_clear_price(r)
    if clear and not clear[0]:
        return "fail", clear[1]
    lean = lean_short(r)
    if lean:
        return "fail", lean
    return "pass", f"{ev:+.1f}% EV at {r.get('best odds')} ({r.get('book')})" + bar


def apply_checks(rows, sport, ctx, inj, min_prob):
    """Run every row through the 5 gates. Adds gates, verdict, units, risks and form."""
    pull_progress.step("stats")
    espn = SPORTS[sport][1]
    injury_report_available = isinstance(inj, list)
    inj_rows = inj if injury_report_available else []
    status = {pkey(i["player"]): i for i in inj_rows}
    by_team = defaultdict(list)
    for i in inj_rows:
        by_team[tkey(i["team"])].append(i)
    idx = {eid: player_index(espn, ctx.get(eid, {})) for eid in {r["event_id"] for r in rows}}
    # Game logs: every player with a prop, plus teammates who are out or questionable
    # (to split each player's games into "with him" / "without him").
    need = set()
    for r in rows:
        ix = idx[r["event_id"]]
        if r["market"] not in TEAM_MARKETS and pkey(r["selection"]) in ix:
            need.add(ix[pkey(r["selection"])][0])
    for eid, ix in idx.items():
        for i in inj_rows:
            if status_kind(i["status"]) != "ok" and pkey(i["player"]) in ix:
                need.add(ix[pkey(i["player"])][0])
    logs = fetch_logs(espn, need) if need else {}
    import model
    pace_memo = {}
    totals = {r["event_id"]: r["point"] for r in rows if r["market"] == "Game Total" and not r.get("alt")}
    spreads = defaultdict(dict)
    for r in rows:
        if r["market"] == "Spread" and not r.get("alt") and r["point"] is not None:
            spreads[r["event_id"]][tkey(r["side"])] = r["point"]
    usage_key = {"NBA": "minutes", "NCAAB": "minutes", "NHL": "timeOnIcePerGame"}.get(sport)

    def avg_usage(aid):
        vals = [g["nums"].get(usage_key) for g in logs.get(aid, [])[:10]] if usage_key else []
        vals = [v for v in vals if v is not None]
        return sum(vals) / len(vals) if vals else None

    # Teammates back tonight after missing 3+ games (they have props, so they're playing)
    returning = defaultdict(list)
    for eid in {r["event_id"] for r in rows}:
        ix, tm = idx[eid], (ctx.get(eid, {}).get("team_map") or {})
        seen = set()
        for r in rows:
            if r["event_id"] != eid or r["market"] in TEAM_MARKETS or pkey(r["selection"]) in seen:
                continue
            seen.add(pkey(r["selection"]))
            h = ix.get(pkey(r["selection"]))
            if h and h[0] in logs and tm.get(h[1]):
                missed, since = model.absence(logs[h[0]], team_games(espn, tm[h[1]]))
                if missed >= 3 and since == 0:
                    returning[(eid, h[1])].append((r["selection"], logs[h[0]]))

    for r in rows:  # second opinion: the stats model, before the gates use it
        if r["market"] in TEAM_MARKETS or r["point"] is None:
            continue
        c = ctx.get(r["event_id"], {})
        ix = idx[r["event_id"]]
        hit = ix.get(pkey(r["selection"]))
        if not hit or hit[0] not in logs:
            continue
        tk = hit[1]
        opp_tk = next((t for t in (c.get("abbr") or {}) if t != tk), None)
        tm = c.get("team_map") or {}
        clash = nickname_clash(r.get("home"), r.get("away"))
        out_ = lambda team: [] if clash else \
            [i for i in by_team.get(team, []) if status_kind(i["status"]) == "out"]
        # Same-nickname game: both rosters and injury lists share one key, so
        # an opponent's absence read as a teammate's. Leave them out instead.
        mates = [i for i in out_(tk) if pkey(i["player"]) != pkey(r["selection"])]
        key_def = []
        for i in out_(opp_tk):
            o = ix.get(pkey(i["player"]))
            if o:
                key_def.append({"name": i["player"], "pos": o[2], "min": avg_usage(o[0])})
        total, sp = totals.get(r["event_id"]), (None if clash else spreads[r["event_id"]].get(tk))
        team_total = (total - sp) / 2 if total is not None and sp is not None else None
        if r["event_id"] not in pace_memo:
            pace_memo[r["event_id"]] = pace_ratio(espn, c, totals.get(r["event_id"]))
        s_ = status.get(pkey(r["selection"]))
        r["mates_out_n"] = len(mates)  # teammates ruled out tonight (learn.fit_player_bias)
        r["mates_out_keys"] = sorted({pkey(i["player"]) for i in mates})[:OUT_KEYS_MAX]
        r["opp_out_keys"] = sorted({pkey(i["player"]) for i in out_(opp_tk)})[:OUT_KEYS_MAX]
        try:
            r["model"] = model.evaluate(
                sport, hit[0], r["selection"], hit[2], r["market"], r["point"], r["side"],
                games=logs[hit[0]], home=(c.get("home_away") or {}).get(tk) != "away",
                opp_id=tm.get(opp_tk), opp_abbr=(c.get("abbr") or {}).get(opp_tk, ""),
                status=s_["status"] if s_ else None, mates_out=[i["player"] for i in mates],
                opp_out=[i["player"] for i in out_(opp_tk)], weather=c.get("weather"),
                starters=c.get("probable_ids") or {}, team_key=tk, opp_key=opp_tk,
                team_abbr=(c.get("abbr") or {}).get(tk, ""),
                espn_event=c.get("espn_id"), book_line_mu=r.get("proj"), team_total=team_total,
                spread=sp, game_time=r.get("commence"), city=c.get("city"), key_def_out=key_def,
                mate_logs=[logs.get(ix[pkey(i["player"])][0]) for i in mates if pkey(i["player"]) in ix],
                mate_named=[(i["player"], logs.get(ix[pkey(i["player"])][0])) for i in mates
                            if pkey(i["player"]) in ix and logs.get(ix[pkey(i["player"])][0])],
                team_id=tm.get(tk), pace_ratio=pace_memo.get(r["event_id"]),
                returning=[x for x in returning[(r["event_id"], tk)]
                           if pkey(x[0]) != pkey(r["selection"])])
        except Exception as _exc:
            log_fail("core", _exc)
            r["model"] = None
        bw = BLEND_W.get(r.get("sport"), 0.0)
        if r.get("model") and bw:  # learned from results: blend the two opinions
            r.setdefault("prob_market", r["prob"])
            bw *= thin_factor(r["model"].get("n"))  # few games: lean on the market instead
            new = (1 - bw) * r["prob_market"] + bw * r["model"]["prob"]
            r["ev"] = round(r["ev"] + (1 - (push_prob(r) or 0.0)) * (new - r["prob"]) / 100 * decimal(r["price"]) * 100, 1)
            r["prob"] = round(new, 1)

    import teams  # team rating model: spreads, moneylines, totals
    team_memo = {}
    for r in rows:
        if r["market"] not in TEAM_MARKETS or r.get("model") or sport not in teams.SPORT:
            continue
        period, base_mk = split_market(r["market"])
        if r["point"] is None and base_mk != "Moneyline":
            continue
        c = ctx.get(r["event_id"], {})
        tm = c.get("team_map") or {}
        hk, ak = tkey(r.get("home", "")), tkey(r.get("away", ""))
        if hk == ak or not tm.get(hk) or not tm.get(ak):
            continue  # same-nickname game: the per-game maps hold one team only
        if (r["event_id"], "out") not in team_memo:
            ix = idx[r["event_id"]]
            def outs(team_k):
                res_ = []
                last = {g["id"] for g in team_games(espn, tm[team_k])}
                for i in by_team.get(team_k, []):
                    if status_kind(i["status"]) != "out" or pkey(i["player"]) not in ix:
                        continue
                    aid, _, pos, _ = ix[pkey(i["player"])]
                    played = {g["id"] for g in logs.get(aid, [])}
                    share = len(played & last) / len(last) if last else 0
                    res_.append({"name": i["player"], "pos": pos, "min": avg_usage(aid), "recent_share": share})
                return res_
            team_memo[(r["event_id"], "out")] = (outs(hk), outs(ak))
        out_h, out_a = team_memo[(r["event_id"], "out")]
        if (r["event_id"], "starters") not in team_memo:
            pids = c.get("probable_ids") or {}
            try:
                team_memo[(r["event_id"], "starters")] = (
                    teams.starter_shift(sport, r.get("home", ""), pids.get(hk)),
                    teams.starter_shift(sport, r.get("away", ""), pids.get(ak)))
            except Exception as _exc:
                log_fail("core", _exc)
                team_memo[(r["event_id"], "starters")] = (None, None)
        ga_h, ga_a = team_memo[(r["event_id"], "starters")]
        tired = {tkey(t) for t in c.get("b2b", [])}
        try:
            who = r["selection"] if base_mk == "Team Total" else r["side"]
            r["model"] = teams.evaluate(
                sport, base_mk, r["side"], r["point"], home_id=tm[hk], away_id=tm[ak],
                side_is_home=tkey(who) == hk, b2b_home=hk in tired, b2b_away=ak in tired,
                out_home=out_h, out_away=out_a, period=period, ga_home=ga_h, ga_away=ga_a,
                weather=c.get("weather"))
        except Exception as _exc:
            log_fail("core", _exc)
            r["model"] = None

    # Game simulation: 10,000 runs of each game; every bet read off the same game scripts. Bets that are
    # close calls at their price get the game re-run 100,000 times (bsim.common.close_call).
    if sport == "NHL":
        for eid in {r["event_id"] for r in rows}:
            uncertain = len((ctx.get(eid, {}) or {}).get("probables") or {}) < 2
            for r in rows:
                if r["event_id"] == eid:
                    r["goalie_uncertain"] = uncertain
    pull_progress.step("sim")
    import sim
    def team_of(r):
        h = idx[r["event_id"]].get(pkey(r["selection"])) if r["market"] not in TEAM_MARKETS else None
        return h[1] if h else None
    try:
        sim.run(sport, rows, team_of)
    except Exception as _exc:
        log_fail("core", _exc)
        pass
    # NFL / NBA / NHL props: the full-roster simulator (from Betting Sim) replaces the light game-script sim's
    # number. It plays every snap / possession / shift with tonight's actual lineups and is calibrated on
    # 2022-26 stat lines. The light sim's inputs stay on the row, so parlays still replay the same games.
    if sport in RSIM_SPORTS or (sport == "MLB" and MLB_FULL_SIM):
        by_ev = {}
        for r in rows:
            by_ev.setdefault(r["event_id"], []).append(r)
        for rs in by_ev.values():
            try:
                if sport == "MLB":
                    # Plate-appearance sim (bsim/mlb.py) on tonight's probable starters and
                    # lineups; rows it can't place keep the stats model and light sim.
                    from bsim import mlb_props
                    mlb_props.prop_checks(rs, ctx.get(rs[0]["event_id"], {}),
                                          rs[0].get("home", ""), rs[0].get("away", ""))
                    continue
                __import__('bsim.engine', fromlist=['prop_checks']).prop_checks(
                    sport, rs, rs[0].get("home", ""), rs[0].get("away", ""),
                    ctx=ctx.get(rs[0]["event_id"], {}))
            except Exception as _exc:
                log_fail("core", _exc)
                continue
        for r in rows:
            rs_ = r.pop("rsim", None)
            if rs_ and r.get("model") and r["model"].get("kind") != "team":
                # bsim never stamps push; defaulting it to 0.0 claimed a
                # whole line cannot push. Keep the light sim's mass when
                # there is one, else leave it absent (push_info estimates).
                merged = {**(r.get("sim") or {}), **rs_}
                if "push" not in rs_ and (r.get("sim") or {}).get("push") is None:
                    merged.pop("push", None)
                r["sim"] = merged
    for r in rows:
        m, sm = r.get("model"), r.get("sim")
        if not m or not sm or m.get("kind") == "team":
            continue
        full = sm.get("src") == "full rosters"
        # The sim's own number stays in sm["prob"] (saved as sim_prob, so the
        # lean is always learned on the uncorrected sim); the check and the
        # mix use it after its learned Over/Under lean.
        adj = learn_mod.correct_sim(sm["prob"] / 100, r.get("side"), sport, r.get("market"), full)
        adj_pct = round(adj * 100, 1) if adj is not None else sm["prob"]
        lean_pp = round(adj_pct - sm["prob"], 1)
        sm["prob_adj"] = adj_pct
        lean_note = (f" (moved {lean_pp:+.1f} pts for the sim's past "
                     f"{'Under' if (lean_pp > 0) == (r.get('side') not in learn_mod.UNDER_SIDES) else 'Over'} lean)"
                     if abs(lean_pp) >= 0.1 else "")
        m["checks"].append({"key": "sim", "label": "Game simulation" + (" (full rosters)" if full else ""),
                            "prob": adj_pct / 100, "n": sm["runs"],
                            "detail": (f"{sm['runs']:,} simulated games with tonight's lineups: median {sm['median']:g}, "
                                       f"{adj_pct:.0f}% to hit after calibration" if full else
                                       f"{sm['runs']:,} simulated games: median {sm['median']:g}, "
                                       f"hits in {sm['prob']:.0f}% of runs, {adj_pct:.0f}% used") + lean_note
                                      + script_note(r.get("sim_game"))})
        # Same cap as learn.reconstruct_prob: a learned 2x must not leave only the sim.
        w = min(0.95, SIM_W * model.check_w(sport, r.get("market")).get("sim", 1.0))
        m["prob_pre_sim"] = m["prob"]
        m["prob"] = round((1 - w) * m["prob"] + w * adj_pct, 1)

    pull_progress.step("checks")
    order_ladders(rows)
    for r in rows:
        c = ctx.get(r["event_id"], {})
        ix = idx[r["event_id"]]
        gates, risks = {}, []
        team_mk = r["market"] in TEAM_MARKETS
        hit = None if team_mk else ix.get(pkey(r["selection"]))
        bm = base_market(r["market"])
        tk = hit[1] if hit else (tkey(r["side"]) if bm in ("Moneyline", "Spread")
                                 else tkey(r["selection"]) if bm == "Team Total" else None)
        opp_tk = next((t for t in (c.get("abbr") or {}) if t != tk), None) if tk else None
        r["team"] = (c.get("abbr") or {}).get(tk, "") if tk else ""
        r["_officials"] = c.get("officials") or []
        r["head"] = hit[3] if hit else ""
        r["logo"] = (c.get("logo") or {}).get(tk, "") if tk else ""
        r["color"] = (c.get("color") or {}).get(tk, "") if tk else ""
        quest = [i for t in (c.get("abbr") or {}) for i in by_team.get(t, [])
                 if status_kind(i["status"]) == "pending"]
        over = r["side"] in ("Over", "Yes")

        # 1. Lineup / injuries
        if team_mk:
            if not injury_report_available:
                gates["Lineup"] = ("pending", "Injury report unavailable — verify lineup news before playing")
            elif sport == "NHL" and sum(1 for v in (c.get("probable_status") or {}).values()
                                      if v == "confirmed") < 2:
                gates["Lineup"] = ("pending", "Starting goalies not confirmed yet")
            elif quest:
                gates["Lineup"] = ("pending", "Questionable: " + ", ".join(
                    f"{i['player']} ({tkey(i['team']).title()})" for i in quest[:4]))
            else:
                gates["Lineup"] = ("pass", "No questionable players on either team")
        else:
            s_ = status.get(pkey(r["selection"]))
            kind = status_kind(s_["status"]) if s_ else "ok"
            if kind == "out":
                gates["Lineup"] = ("fail", f"Listed {s_['status']}")
            elif lineup_player_unavailable(c.get("lineup"), pkey(r["selection"])):
                gates["Lineup"] = ("fail", "Inactive / did not play in confirmed lineup")
            elif not injury_report_available:
                gates["Lineup"] = ("pending", "Injury report unavailable — verify player status before playing")
            elif kind == "pending":
                gates["Lineup"] = ("pending", f"{s_['status']}: {s_['detail'] or 'waiting on news'}")
            elif r["market"] == "Saves" and not any(
                    pkey(x) == pkey(r["selection"]) and
                    (c.get("probable_status") or {}).get(tk) == "confirmed"
                    for tk, x in ((tkey(k), v) for k, v in (c.get("probables") or {}).items())):
                gates["Lineup"] = ("pending", "Not confirmed as tonight's starting goalie")
            else:
                gates["Lineup"] = ("pass", "Not on the injury report" if not s_ else f"Listed {s_['status']}")

        # Early board: a lean the app has hours before tip has not been real
        # (early_board_note), so a passing Lineup gate waits instead.
        _early = early_board_note(r)
        if _early and gates.get("Lineup", ("pass",))[0] == "pass":
            gates["Lineup"] = ("pending", _early)
        r["early_board"] = bool(_early)

        # 2. Price
        p = r["prob"] / 100
        bump, bar = _ev_bar(r)
        ev_min = EV_MIN + bump
        q_ = push_prob(r) or 0.0
        r["price_needed"] = american((1 + ev_min / (100 * (1 - q_))) / p) \
            if p and q_ < 0.95 else ""
        r["kalshi_max"] = kalshi_max_cents(p, ev_min)
        gates["Price"] = price_gate(r, p, ev_min, bar)

        # 3. Matchup / form
        be = implied(r["price"])
        form = {}
        if hit and r["point"] is not None and hit[0] in logs:
            vals = [(g, v) for g in logs[hit[0]] if (v := stat_value(g["stats"], r["market"])) is not None]
            line, side = r["point"], r["side"]
            l10 = vals[:10]
            form["l5"] = rate([v for _, v in vals[:5]], line, side)
            form["l10"] = rate([v for _, v in l10], line, side)
            # Current season only: stop at the first off-season-sized gap.
            season_vals, prev_d = [], None
            for g_, v_ in vals:
                try:
                    d_ = datetime.fromisoformat(str(g_.get("date", "")).replace("Z", "+00:00"))
                except ValueError:
                    d_ = None
                if prev_d and d_ and (prev_d - d_).days >= 75:
                    break
                season_vals.append(v_)
                if d_:
                    prev_d = d_
            form["season"] = rate(season_vals, line, side)
            away = (c.get("home_away") or {}).get(tk) == "away"
            form["venue"] = rate([v for g, v in vals if g["away"] == away], line, side)
            form["venue_lbl"] = "Away" if away else "Home"
            opp_abbr = (c.get("abbr") or {}).get(opp_tk, "")
            form["h2h"] = rate([v for g, v in vals if opp_abbr and g["opp_abbr"] == opp_abbr], line, side)
            form["opp"] = opp_abbr
            form["avg"] = sum(v for _, v in l10) / len(l10) if l10 else None
            # Teammates out (or questionable): how did he do in games they missed?
            for i in by_team.get(tk, []):
                kind = status_kind(i["status"])
                mate = ix.get(pkey(i["player"]))
                if kind == "ok" or not mate or pkey(i["player"]) == pkey(r["selection"]):
                    continue
                played = {g["id"] for g in logs.get(mate[0], [])}
                if len(played) < 3:
                    continue  # out all season: already priced into every number above
                with_ = [v for g, v in vals if g["id"] in played]
                without = [v for g, v in vals if g["id"] not in played]
                if len(with_) >= 2:
                    rt = rate(with_, line, side)
                    form.setdefault("with", []).append(
                        {"name": i["player"], "kind": kind, "rate": rt[0], "hits": rt[1], "n": rt[2],
                         "avg": sum(with_) / len(with_)})
                if len(without) >= 2:
                    rt = rate(without, line, side)
                    form.setdefault("without", []).append(
                        {"name": i["player"], "kind": kind, "rate": rt[0], "hits": rt[1], "n": rt[2],
                         "avg": sum(without) / len(without)})
            if l10:
                r["recent_rate"], r["recent_n"] = form["l10"][0], form["l10"][2]
                r["recent"] = f"L{len(l10)}: {form['l10'][1]}/{len(l10)} · avg {form['avg']:.1f}"
                r["recent_games"] = [(r["market"], [(g["opp"], v) for g, v in l10])]
                r["l10_marks"] = [(v > line) if side not in ("Under", "No") else (v < line)
                                  for _, v in reversed(l10)]
            mres = r.get("model")
            if mres:
                dfn = next((x for x in mres["checks"] if x["label"].endswith(" defense")), None)
                if dfn:
                    form["defense"] = dfn["detail"]
        elif team_mk and r.get("recent_n"):
            form["l10"] = (r["recent_rate"], round(r["recent_rate"] * r["recent_n"]), r["recent_n"])
            series = [v for _, gs in (r.get("recent_games") or []) for _, v in gs]
            if series and r.get("point") is not None:
                form["l5"] = rate(series[:5], r["point"], r["side"])
        if r["event_id"] not in pace_memo:
            pace_memo[r["event_id"]] = pace_ratio(espn, c, totals.get(r["event_id"]))
        if pace_memo[r["event_id"]] and bm != "Moneyline":
            form["pace"] = pace_memo[r["event_id"]]
        r["form"] = form

        l10, ven, h2h = form.get("l10"), form.get("venue"), form.get("h2h")
        if (not l10 or not l10[2]) and team_mk and r.get("model"):
            mres = r["model"]
            ok = mres["prob"] / 100 >= be - 0.02
            gates["Matchup"] = ("pass" if ok else "fail",
                                f"team model {mres['prob']:.0f}% · projects "
                                + (f"{mres['proj']:g} " + ("points" if bm == "Team Total" else "total")
                                   if bm in ("Game Total", "Team Total") else f"{mres['proj']:+g}")
                                + f" (needs {be:.0%})")
            if mres["prob"] / 100 < be - 0.08:
                risks.append(f"Team model only gives {mres['prob']:.0f}%")
        elif not l10 or not l10[2]:
            gates["Matchup"] = ("na", "No game log to check against")
        else:
            bits = [f"L{l10[2]} {l10[1]}/{l10[2]}"]
            held = []   # the checks that failed, named in the gate text

            def check(passed, label):
                if not passed:
                    held.append(label)
                return passed
            ok = check(l10[0] >= be, bits[0])
            if ven and ven[2]:
                bits.append(f"{form['venue_lbl']} {ven[1]}/{ven[2]}")
                ok &= check(ven[2] < 3 or ven[0] >= be - 0.05, bits[-1])
            if h2h and h2h[2]:
                bits.append(f"vs {form['opp']} {h2h[1]}/{h2h[2]}")
                ok &= check(h2h[2] < 2 or h2h[0] >= 0.34, bits[-1])
            for w in form.get("without", []):
                if w["kind"] == "out":
                    bits.append(f"without {w['name'].split()[-1]} {w['hits']}/{w['n']}")
                    ok &= check(w["n"] < 3 or w["rate"] >= be - 0.05, bits[-1])
                else:
                    risks.append(f"If {w['name']} sits: {w['hits']}/{w['n']}, avg {w['avg']:.1f}")
            mres = r.get("model")
            if mres:
                bits.append(f"model {mres['prob']:.0f}%")
                ok &= check(mres["prob"] / 100 >= be - 0.02, bits[-1])  # the stats model has to clear break-even too
                if mres["prob"] / 100 < be - 0.08:
                    risks.append(f"Stats model only gives {mres['prob']:.0f}% (projects {mres['proj']:g})")
                for n_ in mres["notes"]:
                    if any(w in n_ for w in ("role change", "instead", "bench", "Blowout")):
                        risks.append(n_)
            pc = form.get("pace")
            if pc and bm != "Spread":
                bits.append(f"pace {(pc - 1) * 100:+.0f}%")
                if (pc <= 0.96 and over) or (pc >= 1.04 and not over):
                    risks.append(f"Game total points to a {'slower' if pc < 1 else 'faster'} game "
                                 f"than these teams' average")
            gates["Matchup"] = ("pass" if ok else "fail", " · ".join(bits) + f" (needs {be:.0%})"
                                + (" — held back by " + ", ".join(held) if held and not ok else ""))
            if l10[2] < 5:
                risks.append(f"Small sample: only {l10[2]} games")
            if form.get("avg") is not None and r["point"] and abs(form["avg"] - r["point"]) <= 0.08 * r["point"]:
                risks.append(f"Averaging {form['avg']:.1f}, right at the {r['point']:g} line")
        if r.get("proj") is not None and r["point"] is not None and not team_mk:
            if (over and r["proj"] < r["point"]) or (not over and r["proj"] > r["point"]):
                risks.append(f"Market projects {r['proj']:g} — on the other side of {r['point']:g}")

        # 4. Situation
        tired = {tkey(t) for t in c.get("b2b", [])}
        r["rest_edge"] = 0
        if tk and opp_tk and bm != "Game Total":
            r["rest_edge"] = (opp_tk in tired) - (tk in tired)  # +1: they're on a back-to-back, we're rested
        sit = []
        if tired and (bm == "Game Total" or (tk and tk in tired)):
            sit.append("Back-to-back")
            if "Back-to-back" not in (r.get("alerts") or ""):
                r["alerts"] = " · ".join(x for x in (r.get("alerts"), "😴 Back-to-back") if x)
        rest_info = (c.get("rest") or {}).get(tk) or {}
        if rest_info.get("three_in_four") and bm != "Game Total":
            sit.append("3 games in 4 nights")
            r["alerts"] = " · ".join(x for x in (r.get("alerts"), "😴 3-in-4") if x)
        if rest_info.get("travel_mi") and rest_info["travel_mi"] >= 1500 and rest_info.get("b2b"):
            sit.append(f"{rest_info['travel_mi']:,}mi travel on back-to-back")
        r["rest_days"] = rest_info.get("rest_days")
        sit += [a for a in (r.get("alerts") or "").split(" · ") if a[:1] in ("🌬", "🌧", "🥶")]
        gates["Situation"] = ("fail", ", ".join(sit)) if sit else ("pass", "Rested, no weather issues")

        # 5. Risk + sizing (devil's advocate)
        mates = [i["player"] for i in by_team.get(tk, []) if not team_mk
                 and pkey(i["player"]) != pkey(r["selection"]) and status_kind(i["status"]) != "ok"]
        if mates and not form.get("without"):
            risks.append("Teammates out/questionable (role can change): " + ", ".join(mates[:3]))
        if r["agreement"] == "Low":
            risks.append(f"Books disagree ({r['spread_pp']:.0f} pts apart)")
        if r["books"] < 4:
            risks.append(f"Only {r['books']} books price it")
        if r.get("one_sided") and r["one_sided"] >= r["books"] - 1:
            risks.append(f"{r['one_sided']} of {r['books']} books post only the Yes side, "
                         "so their markup is estimated")
        if r["price"] <= -200:
            risks.append(f"Heavy juice ({r['best odds']}) — one loss erases two wins")
        dd = decimal(r["price"])
        kelly = (p * dd - 1) / (dd - 1) if dd > 1 else 0
        r["units"] = round(min(MAX_UNITS, max(0.0, KELLY_FRAC * kelly * 100)) * 4) / 4
        if r["units"] <= 0:
            gates["Risk"] = ("fail", "Kelly says 0 units at this price")
        else:
            gates["Risk"] = ("pass" if len(risks) <= 1 else "caution",
                             f"{r['units']:g}u (¼ Kelly, max {MAX_UNITS:g}u)")
        r["risks"] = risks
        r["gates"] = gates
        _stamp_profile(r, sport, c, form, logs, hit, espn, ix, tk, team_mk, by_team, avg_usage)
        set_verdict(r, min_prob)
        prof = active_profile()
        if prof["id"] == "justin" and r.get("_profile_stamped"):
            gate_rules.evaluate(r, prof)
            gate_rules.justin_verdict(r)
    # Final monotone pass including canonical probabilities, then re-judge
    # every profile on the unified number (ladder moves can flip Price/Risk).
    order_ladders(rows)
    for r in rows:
        _refresh_price_risk(r)
        stamp_canonical(r)  # old saved boards: prob/ev follow canonical
        _refresh_price_risk(r)
        if r.get("gates"):
            set_verdict(r, min_prob)
    if active_profile()["id"] == "justin":
        for r in rows:
            if r.get("_profile_stamped"):
                gate_rules.evaluate(r, active_profile())
                gate_rules.justin_verdict(r)
        learn_mod.size_rows(rows, active_profile(),
                            headline_keys={pk(r) for r in combine_cards(rows)})


THIN_FULL, THIN_K = 20, 5  # 20+ games = full trust in the stats model's edge


# Plays wait for the game to get close. Graded NBA props (Dec 12-17 2026) by
# how long before tip the board was pulled: inside an hour the app's lean away
# from the books was real (slope +0.40, app 0.2404 vs books 0.2402 Brier) and
# the books-clear picks hit 64% (n=44); 1-3 hours out the app beat the books
# (0.2381 vs 0.2388); 6-12 hours out the lean pointed the wrong way (slope
# -0.41, app 0.2479 vs books 0.2435) and the same picks hit 49% (n=61); 12+
# hours out worse still. An early edge is mostly news the market has not
# priced yet, and it does. So a board pulled more than PLAY_WINDOW_H before
# tip cannot make a PLAY: the Lineup gate reads pending ("wait") until a
# later pull, and Justin's checks carry the same wait.
PLAY_WINDOW_H = 3.0


def hours_to_tip(r):
    """Hours from the board's pull to tip, or None when either stamp is missing."""
    if not isinstance(r, dict):
        return None
    pulled = pricing.instant(r.get("_board_pulled_at") or r.get("board_pulled_at"))
    start = pricing.instant(r.get("commence") or r.get("commence_time"))
    if pulled is None or start is None:
        return None
    return (start - pulled).total_seconds() / 3600.0


def early_board_note(r, window_h=None):
    """The wait message for a board pulled too early, or '' when it is close enough
    to tip (or the stamps are missing)."""
    h = hours_to_tip(r)
    w = PLAY_WINDOW_H if window_h is None else window_h
    if h is None or h <= w:
        return ""
    return (f"Early board: pulled {h:.0f}h before tip. Plays are judged inside {w:g}h, when "
            "lineups and prices have settled (early leans have not held up)")


# Books must clear the price too. Graded boards Dec 12-17 2026 (props with a
# best book price): where the app said +EV but the books' own no-vig chance
# sat under the price's break-even, those bets hit 46% against a 52%
# break-even (n=564) and 45% vs 48% when the books were 3+ points under
# (n=197). Where the books' number cleared the price as well, they hit 55%
# vs a 54% break-even (n=149) -- the only bucket that paid. Team props were
# worse (37% vs 53% when the books were neutral, n=83). An edge the books
# do not see has not been real; a price better than the books' fair number
# is the edge that has. So a PLAY needs the market's chance (the sharp-tilted
# no-vig consensus) at or above what the price needs: the Kalshi cost after
# fees when the bet is a Kalshi contract, else the best price's implied chance.
BOOKS_CLEAR_SLACK = 0.0


MIN_LEAN_PP = 2.5  # profiles.min_lean_pp mirrors this; 0 turns the rule off


def lean_short(r, min_lean=None):
    """'' when the shipped chance beats the market anchor by MIN_LEAN_PP
    points, else the reason it does not. On 60 days of graded boards,
    EV-positive bets with under 2.5 points of lean hit 47% (-10% ROI, 349
    rows) while 2.5-6 points hit 60% (+21%, 99 rows): a soft book's price
    is not an edge, the model disagreeing with the market is. Unknown
    market or chance: '' (nothing to compare; the other gates still run)."""
    if not isinstance(r, dict):
        return ""
    need = _num(min_lean)
    if need is None:
        try:
            need = _num((active_profile() or {}).get("min_lean_pp"))
        except Exception:
            need = None
    if need is None:
        need = MIN_LEAN_PP
    if need <= 0:
        return ""
    p = _finite_prob(r.get("p_cal"))          # a fraction by name
    if p is None:
        p = _pct_prob(r.get("prob"))           # board percent
    m = _pct_prob(r.get("prob_market"))        # board percents
    if m is None:
        m = _pct_prob(r.get("market_prob"))
    if p is None or m is None:
        return ""
    lean = (p - m) * 100
    if lean >= need:
        return ""
    return (f"Only {lean:+.1f} pts over the market (needs +{need:g}) — "
            "the value here is the price, not the read")


def books_clear_price(r):
    """(ok, detail) for the books-clear-the-price rule, or None when the row has
    no market chance or no price to compare."""
    if not isinstance(r, dict):
        return None
    m = _pct_prob(r.get("prob_market"))
    if m is None:
        m = _pct_prob(r.get("market_prob"))
    if m is None:
        return None
    kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
    need, where = None, ""
    if kq and kq.get("ask") is not None:
        c = pricing.cost_per_contract(kq.get("ask"), float(kq.get("contracts_at_stake") or 1.0))
        if c is not None and math.isfinite(c) and 0 < c < 1:
            need, where = c, f"the {int(round(float(kq['ask']) * 100))}¢ Kalshi ask after fees"
    if need is None and r.get("price") is not None and pricing.valid_american(r.get("price")):
        need, where = implied(r["price"]), f"{fmt_odds(r['price'])} at {r.get('book') or 'the best book'}"
    if need is None:
        return None
    # Chances here (market and app) are push-CONDITIONAL (push_info), so the
    # break-even is the price's own implied chance. Dividing by (1 - q)
    # again raised the bar on every whole-number line and blocked +EV
    # spreads/totals near key numbers (Dec 23 2026 review).
    need_adj = min(0.99, need)
    ok = m + BOOKS_CLEAR_SLACK + 1e-9 >= need_adj
    r["books_clear"] = bool(ok)
    r["books_need"] = round(need_adj * 100, 1)
    if ok:
        return True, f"Books' own chance {m:.1%} clears the {need_adj:.1%} {where} needs"
    return False, (f"Books' own chance {m:.1%} is under the {need_adj:.1%} {where} needs: "
                   f"an edge only the app sees hasn't been real")


def script_note(gp):
    """' · game script: model 220 → 225 total with the books (80% market)' for a
    sim_game that was anchored to the market; '' otherwise."""
    if not isinstance(gp, dict) or gp.get("src") != "team model + market":
        return ""
    bits = []
    mt, t, wt = _num(gp.get("model_total")), _num(gp.get("total")), _num(gp.get("w_total"))
    if mt is not None and t is not None and wt is not None:
        bits.append(f"total {mt:.1f} → {t:.1f}")
    mm, mg, wm = _num(gp.get("model_margin")), _num(gp.get("margin")), _num(gp.get("w_margin"))
    if mm is not None and mg is not None and wm is not None:
        bits.append(f"home margin {mm:+.1f} → {mg:+.1f}")
    if not bits:
        return ""
    w = wt if wt is not None else wm
    src = gp.get("total_src") or gp.get("margin_src") or "consensus"
    who = {"sharp": "Pinnacle/exchanges", "moneyline": "the moneyline"}.get(src, "the books")
    return f" · game script: {', '.join(bits)} with {who} ({w:.0%} market)"


def thin_factor(n):
    """How much of the stats model's edge to keep, from the games behind it: 1.0 at 20+ games,
    about 0.83 at 10, 0.63 at 5, 0.46 at 3. Unknown n keeps it all (older saved boards)."""
    if n is None:
        return 1.0
    n = max(0, int(n))
    if n >= THIN_FULL:
        return 1.0
    return (n / (n + THIN_K)) / (THIN_FULL / (THIN_FULL + THIN_K))


def _present(triple):
    return triple if triple and triple[2] else None


def sharp_anchor_prob(r):
    """The sharp number for this row (0-1) or None: the sharp-book consensus from
    analyze (Pinnacle, sharp books, exchanges) plus, when no exchange priced the
    line through the odds feed, Kalshi's own de-vigged quote attached to the row
    (kalshi_client.attach). Justin's rows leave Kalshi out, as the anchor does."""
    if not isinstance(r, dict):
        return None
    try:
        justin = active_profile().get("id") == "justin"
    except Exception:
        justin = False
    parts = []
    sp = _pct_prob(r.get("prob_sharp"))
    try:
        n_sharp = int(r.get("sharp_books") or 0)
    except (TypeError, ValueError):
        n_sharp = 0
    if sp is not None and n_sharp >= 1:
        parts.append((sp, float(n_sharp)))
    kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else None
    kf = _finite_prob((kq or {}).get("fair")) if kq else None
    bp = r.get("book_probs") if isinstance(r.get("book_probs"), dict) else {}
    if kf is not None and not justin and "kalshi" not in bp:
        parts.append((kf, 1.0))
    if not parts:
        return None
    return sum(p * w for p, w in parts) / sum(w for _p, w in parts)


@cache(600, max_entries=8, max_bytes=2 * 1024 * 1024)
def _bp_now(sport):
    """BettingPros' latest picks for this sport (last 30 hours), keyed to our markets."""
    if not SB_ON or not sport:
        return {}
    try:
        mmap = _bp_mod.as_obj(setting(_bp_mod.SETTING_MAP))
        if not mmap.get(sport):
            return {}
        since = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
        # Paged, newest first: PostgREST caps one read at 1000 rows in no set
        # order, so "limit 5000" could silently drop this slate's picks.
        rows = _paged(_bp_mod.TABLE, {
            "select": "sport,market_id,pkey,line,rec_side,prob,bet_rating,fetched_at",
            "sport": f"eq.{sport}", "fetched_at": f"gte.{since}",
            "order": "fetched_at.desc,market_id.asc,pkey.asc,line.asc"}, cap=10000) or []
        return _bp_mod.lookup_index(rows, mmap)
    except Exception as _exc:
        log_fail("bettingpros", _exc, level="debug")
        return {}


def _bp_side_prob(sport, r):
    """BettingPros' chance for this card's side on its exact line, or None."""
    side = r.get("side")
    if side not in ("Over", "Under") or r.get("market") in TEAM_MARKETS:
        return None
    try:
        b = _bp_now(sport).get((sport, r.get("market"), _player_key(r.get("selection") or ""),
                                float(r.get("point"))))
    except (TypeError, ValueError):
        return None
    over = _bp_mod.over_prob(b) if b else None
    if over is None:
        return None
    return round(over if side == "Over" else 1 - over, 4)


def _bp_history_lookup():
    """For learn(): a function giving BettingPros' Over chance published before a graded row's tip."""
    if not SB_ON:
        return None
    mmap = _bp_mod.as_obj(setting(_bp_mod.SETTING_MAP))
    if not mmap:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    rows, off = [], 0
    while True:
        chunk = sb("GET", _bp_mod.TABLE, params={
            "select": "sport,market_id,pkey,line,rec_side,prob,fetched_at",
            "fetched_at": f"gte.{since}", "order": "id", "limit": "1000", "offset": str(off)}) or []
        rows += chunk
        if len(chunk) < 1000 or off > 200000:
            break
        off += 1000
    idx = _bp_mod.history_index(rows, mmap)
    return (lambda row: _bp_mod.over_before(idx, row)) if idx else None


def _stamp_profile(r, sport, c, form, logs, hit, espn, idx, tk, team_mk, by_team, avg_usage):
    """Numbers Justin's checks read. Stored on the row so a saved board can be re-judged."""
    r["_l5"] = _present(form.get("l5"))
    r["_l10"] = _present(form.get("l10"))
    r["_season"] = _present(form.get("season"))
    r["_h2h"] = _present(form.get("h2h"))
    r["_just_back"] = False
    r["_jb_detail"] = ""
    prof = active_profile()
    if hit and hit[0] in logs:
        tid = (c.get("team_map") or {}).get(hit[1])
        if tid:
            import model
            missed, since = model.absence(logs[hit[0]], team_games(espn, tid))
            if missed >= prof["return_miss_min"] and since <= prof["return_since_max"]:
                r["_just_back"] = True
                r["_jb_detail"] = f"Missed {missed} team games, {since} played since"
    mates = []
    if not team_mk and tk:
        star_cut = prof["star_minutes"].get(sport, 24)
        seen = set()
        for w in form.get("without") or []:
            mates.append({"name": w["name"], "rate": w.get("rate"), "hits": w.get("hits"),
                          "n": w.get("n"), "star": False})
            seen.add(w["name"])
        for i in by_team.get(tk, []):
            if status_kind(i["status"]) != "out" or pkey(i["player"]) == pkey(r.get("selection")):
                continue
            mate = idx.get(pkey(i["player"])) if idx else None
            mins = avg_usage(mate[0]) if mate else None
            star = mins is not None and mins >= star_cut
            known = next((m for m in mates if m["name"] == i["player"]), None)
            if known:
                known["star"] = star
            elif star and i["player"] not in seen:
                mates.append({"name": i["player"], "rate": None, "hits": None, "n": 0, "star": True})
    r["_mates"] = mates
    dfn = next((x for x in ((r.get("model") or {}).get("checks") or []) if x.get("key") == "defense"), None)
    r["_def_rank"] = dfn.get("rank") if dfn else None
    r["_def_rank_of"] = dfn.get("rank_of") if dfn else None
    if sport == "NHL" and base_market(r["market"]) == "Moneyline":
        r["_goalies"] = len(c.get("probables") or {}) >= 2
    else:
        r["_goalies"] = None
    raw = _pct_prob((r.get("model") or {}).get("prob"))
    # Pure market anchor: prob_market is set before any model blend and, for
    # Justin rows, excludes Kalshi. Never anchor to blended r["prob"].
    anchor_p = _pct_prob(r.get("prob_consensus"))   # the all-book consensus first
    if anchor_p is None:
        anchor_p = market_anchor(r)
    r["prob_consensus"] = round(anchor_p * 100, 1) if anchor_p is not None else r.get("prob_consensus")
    # Sharp tilt: when Pinnacle / the sharp books / the exchanges priced this
    # line, the anchor moves toward their number (learn.sharp_anchor_w: prior
    # half, learned per sport on graded rows that saved both numbers).
    sharp_p = sharp_anchor_prob(r)
    if anchor_p is not None and sharp_p is not None:
        sw = learn_mod.sharp_anchor_w(sport)
        anchor_p = (1 - sw) * anchor_p + sw * sharp_p
        r["sharp_anchor_w"] = sw
    anchor = round(anchor_p * 100, 1) if anchor_p is not None else r.get("prob")
    r["prob_market"] = anchor
    r["market_prob"] = anchor
    # Anchor calibration (learn.fit_anchor_cal): the books' own number is
    # corrected where graded rows show it is off (rebounds: under-confident)
    # before the model is shrunk toward it. "Books say", the lean rule and
    # the guard keep the raw books' number.
    cal_anchor = learn_mod.anchor_cal(anchor_p, sport, r.get("market"), r.get("side")) \
        if anchor_p is not None else None
    if cal_anchor is not None and abs(cal_anchor - anchor_p) >= 0.0005:
        r["anchor_cal"] = round(cal_anchor * 100, 1)
    else:
        cal_anchor = anchor_p
    if raw is not None:
        r["p_cal"] = learn_mod.calibrated(raw, cal_anchor, sport, r["market"], r.get("side"))
    elif cal_anchor is not None:
        r["p_cal"] = round(min(0.99, max(0.01, cal_anchor)), 4)   # no model: the corrected books
    else:
        r["p_cal"] = None
    if r["p_cal"] is not None and cal_anchor is not None:  # few games: pull toward market
        mkt = cal_anchor
        r["p_cal"] = round(mkt + (r["p_cal"] - mkt) * thin_factor((r.get("model") or {}).get("n")), 4)
    if r["p_cal"] is not None:
        # Full-roster sim share: a learned slice of the chance goes to the
        # sim's own number (learn.fit_sim_share; 0 until graded rows pick
        # one). Before the guard, so the shipped number still stays within
        # the learned distance of the books. The number before it is saved
        # so the fit never sees its own output.
        _sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
        _sim_p = _pct_prob(_sm.get("prob")) if _sm.get("src") == "full rosters" else None
        # The sim's own who's-out / player correction (learn.fit_player_bias on
        # the sim's saved chance), before it is blended in. r["sim"] keeps the
        # sim's raw number, so the next fit never trains on its own output.
        r.pop("sim_adj_prob", None)
        if _sim_p is not None and r.get("market") not in TEAM_MARKETS:
            _sa = learn_mod.player_adjust(_sim_p, sport, r.get("selection"), r.get("market"), r.get("side"),
                                          r.get("mates_out_n"), r.get("mates_out_keys"),
                                          r.get("opp_out_keys"), source="sim")
            if _sa is not None and abs(_sa - _sim_p) >= 0.0005:
                r["sim_adj_prob"] = _sa
                _sim_p = _sa
        _ws = learn_mod.sim_share(sport, r.get("market"))
        r["p_pre_sim_share"] = r["p_cal"]
        if _sim_p is not None and _ws > 0:
            r["p_cal"] = round((1 - _ws) * r["p_cal"] + _ws * _sim_p, 4)
            r["sim_share_w"] = _ws
        # BettingPros share (learn.fit_bp_share; 0 until graded props show it
        # helps): their chance on this exact line is stamped on every card for
        # the fit, and a learned slice of it is blended in. Our number before
        # it is saved so the fit never sees its own output.
        r.pop("bp_prob", None)
        r.pop("bp_share_w", None)
        try:
            _bpp = _bp_side_prob(sport, r)
        except Exception:
            _bpp = None
        r["p_pre_bp_share"] = r["p_cal"]
        if _bpp is not None:
            r["bp_prob"] = _bpp
            _wb = learn_mod.bp_share(sport)
            if _wb > 0:
                r["p_cal"] = round((1 - _wb) * r["p_cal"] + _wb * _bpp, 4)
                r["bp_share_w"] = _wb
        # Line move: the books under-react to their own moves (learn.fit_move_edge);
        # a learned share of the move since the opener, toward this side, is
        # added. Before the guard; the number before it is saved for the fit.
        r["p_pre_move"] = r["p_cal"]
        _mv = _num(r.get("move_pp"))
        if _mv and learn_mod.move_lambda(sport):
            r["p_cal"] = round(learn_mod.move_adjust(r["p_cal"], _mv, sport), 4)
            r["move_edge_w"] = learn_mod.move_lambda(sport)
        # Players and teammates out (learn.fit_player_bias): a held-out-gated
        # offset for this player's market and for how many teammates are out.
        # Before the guard, which still bounds the distance from the books.
        r["p_pre_player"] = r["p_cal"]
        if r.get("market") not in TEAM_MARKETS:
            _pa = learn_mod.player_adjust(r["p_cal"], sport, r.get("selection"), r.get("market"),
                                          r.get("side"), r.get("mates_out_n"), r.get("mates_out_keys"),
                                          r.get("opp_out_keys"))
            if _pa is not None and abs(_pa - r["p_cal"]) >= 0.0005:
                r["player_adj_pp"] = round((_pa - r["p_cal"]) * 100, 1)
                r["p_cal"] = _pa
            else:
                r.pop("player_adj_pp", None)
        # Market guard: graded boards lose when the number strays far from the
        # books, so it is held within the learned (default 5-point) distance
        # of the no-vig market and pulled toward it when results say so. The
        # number before the guard is saved (prob_meta) so the guard is always
        # learned on it, never on its own output.
        r["p_pre_guard"] = r["p_cal"]
        r["p_cal"] = learn_mod.guard(r["p_cal"], anchor_p, sport, r.get("market"))
        # Big-gap fade: when the stats model is far from the books it is
        # usually missing news, so past a learned gap the number goes back
        # toward the books. Learned on the number before the fade.
        r["p_pre_fade"] = r["p_cal"]
        r["p_cal"] = learn_mod.fade(r["p_cal"], anchor_p, raw, sport, r["market"])
        # Calibration nudge: a small learned Over-space shift (3 points at
        # most, off until the newest games agree), kept inside the guard's
        # distance from the books. Learned on the number before the nudge.
        r["p_pre_nudge"] = r["p_cal"]
        _nudged = learn_mod.nudge(r["p_cal"], r.get("side"), sport, r["market"])
        if _nudged is not None and _nudged != r["p_cal"]:
            if anchor_p is not None:
                _cap = learn_mod.guard_spec(sport, r.get("market"))[0]
                _lo, _hi = anchor_p - _cap, anchor_p + _cap
                # Never pushed past the guard; a number already outside it
                # (none should be) is only allowed to come back toward the books.
                _nudged = min(max(_nudged, min(_lo, r["p_cal"])), max(_hi, r["p_cal"]))
            r["p_cal"] = round(_nudged, 4)
        # Safety switch (judge.py): a group that has clearly lost to the books ships
        # their number until newer games clear it. The app's own number is still
        # saved, so the nightly check can see when it is good again.
        r["p_pre_switch"] = r["p_cal"]
        r.pop("switch_on", None)
        if anchor_p is not None and judge.paused(setting, sport, r.get("market")):
            r["p_cal"] = round(anchor_p, 4)
            r["switch_on"] = True
    # Test model (shadow_trainer.py): its pre-game chance rides along in the
    # saved metadata so every graded board bet grades it too. Display and
    # grading only; nothing here reads it back into the live chance.
    try:
        import shadow_trainer
        r["shadow_prob"] = shadow_trainer.board_shadow_prob(sport, r, setting)
    except Exception as _exc:
        r["shadow_prob"] = None
        log_fail("shadow board price", _exc, optional=True)
    # Capture role context from the already-cached player-game logs. The
    # feature builder excludes all games on or after this event's date.
    # This snapshot is stored for shadow evaluation only; live probability
    # and recommendation fields are deliberately not modified.
    r["role_shift_feature"] = None
    try:
        if r.get("market") not in TEAM_MARKETS and r.get("selection"):
            import model as _role_model
            import role_shift as _role_shift
            _role_rows = _role_model._dvp_rows(sport)
            r["role_shift_feature"] = _role_shift.feature_for_pick(
                _role_rows, sport, r.get("selection"), r.get("commence_time"),
                r.get("market"))
    except Exception as _exc:
        r["role_shift_feature"] = None
        log_fail("role-shift feature", _exc, optional=True)
    stamp_canonical(r)
    _refresh_price_risk(r)
    kq = r.get("kalshi")
    if kq and kq.get("ask") is not None:
        prof = active_profile()
        contracts = pricing.contracts_for_stake(
            float(prof.get("unit_dollars") or 10) * float(prof.get("max_units") or 2), kq["ask"])
        margin = float(prof.get("ev_margin") or 0.0) if prof.get("id") == "justin" else 0.0
        kq["model_p"] = r["p_cal"]
        kq["margin"] = margin
        kq["contracts_at_stake"] = round(contracts, 1)
        kq["beats"] = pricing.beats_ask(r["p_cal"], kq["ask"], contracts=contracts, margin=margin) \
            if r["p_cal"] is not None else False
        ev = pricing.ev_pct(r["p_cal"], kq["ask"], contracts=contracts) if r["p_cal"] is not None else None
        kq["ev"] = None if ev is None else round(ev, 1)
        kq["implied"] = pricing.cost_per_contract(kq["ask"], contracts)
    r["_profile_stamped"] = True


def _refresh_price_risk(r):
    """Re-judge the Price and Risk gates on the canonical probability.

    apply_checks first prices gates on the market/model blend; once
    _stamp_profile calibrates p_cal and stamp_canonical unifies prob/ev,
    the gate text, price_needed, Kalshi cap and Kelly units must follow
    the shipped number or PLAY/HIGH would be decided by a probability
    the card no longer shows."""
    gates = r.get("gates")
    p = canonical_prob(r)
    if not isinstance(gates, dict) or not gates or p is None \
            or r.get("price") is None:
        return
    bump, bar = _ev_bar(r)
    ev_min = EV_MIN + bump
    q_ = push_prob(r) or 0.0
    # A push chance near 1 makes the needed price explode toward
    # +millions; that is not a price anyone can shop for.
    r["price_needed"] = american((1 + ev_min / (100 * (1 - q_))) / p) \
        if q_ < 0.95 else ""
    r["kalshi_max"] = kalshi_max_cents(p, ev_min)
    gates["Price"] = price_gate(r, p, ev_min, bar)
    dd = decimal(r["price"])
    kelly = (p * dd - 1) / (dd - 1) if dd is not None and dd == dd and dd > 1 else 0
    r["units"] = round(min(MAX_UNITS, max(0.0, KELLY_FRAC * kelly * 100)) * 4) / 4
    # The ladder pass can move p_cal after _stamp_profile priced the Kalshi
    # fields; beats/ev/model_p must follow the shipped number too.
    kq = r.get("kalshi")
    if isinstance(kq, dict) and kq.get("ask") is not None:
        contracts = _num(kq.get("contracts_at_stake")) or 1.0
        margin = _num(kq.get("margin"))
        margin = margin if margin is not None and margin >= 0 else 0.0
        kq["model_p"] = p
        kq["beats"] = pricing.beats_ask(p, kq["ask"], contracts=contracts,
                                        margin=margin)
        ev_k = pricing.ev_pct(p, kq["ask"], contracts=contracts)
        kq["ev"] = None if ev_k is None else round(ev_k, 1)
        kq["implied"] = pricing.cost_per_contract(kq["ask"], contracts)
    if r["units"] <= 0:
        gates["Risk"] = ("fail", "Kelly says 0 units at this price")
    else:
        gates["Risk"] = ("pass" if len(r.get("risks") or []) <= 1 else "caution",
                         f"{r['units']:g}u (¼ Kelly, max {MAX_UNITS:g}u)")


def edge_of(r):
    """How far his chance clears the price, in points: the calibrated model chance where there is
    one (else the app's chance) minus what the price needs to break even (the Kalshi ask after
    fees when there is one). None without a usable chance or price -- a
    missing probability used to read as 0% and rank as a -52pt edge."""
    if not isinstance(r, dict):
        return None
    p = canonical_prob(r)
    if p is None:
        prob = _num(r.get("prob"))
        p = prob / 100.0 if prob is not None and 0 < prob < 100 else None
    if p is None:
        return None
    kq = r.get("kalshi") if isinstance(r.get("kalshi"), dict) else {}
    be = _num(kq.get("implied")) if kq.get("ask") is not None else None
    if be is None or not 0 < be < 1:
        be = implied(r["price"]) if r.get("price") is not None else None
        be = be if be is not None and be == be and 0 < be < 1 else None
    return None if be is None else round((p - be) * 100, 2)


# ---------- one card per bet ----------
# Justin, Dec 16: the same bet at Pinnacle/Kalshi/FanDuel -- and at
# different lines, e.g. FanDuel Over 4.5 assists vs Pinnacle Over 3.5 --
# is ONE card, and the card displays the option most likely to hit, not
# the best price. Rows are already one per exact line with every book's
# price at that line (analyze), so combining is a grouping of rows by
# game + player/team + market + side. The headline row is used whole:
# its verdict, gates, edge, EV and Kelly are the card's, never mixed
# with another line's numbers. Every other line/book stays on the card
# as an option, and a materially better-value option is labeled as such
# so the most-likely headline never silently steers him to a juiced
# price. Board rows themselves are NOT collapsed: save_board,
# grade_boards and whole-board learning still see every line.
BEST_VALUE_MIN_PP = 2.0   # EV points better than headline before labeling


def card_key(r):
    """Identity of one card: same game, player/team, market and side.
    The line is deliberately not in the key (3.5 and 4.5 combine); the
    side is (Over and Under stay separate cards), and the full market
    name is (a 1H spread never merges with the full-game spread).
    Selection goes through the canonical name key, so a book spelling
    "Doncic" and another spelling it with the accent still combine."""
    r = r if isinstance(r, dict) else {}
    sel = str(r.get("selection") or r.get("player/team") or "")
    if not sel.strip():
        # No selection: fall back to the pick text, never the side --
        # keying on "Over" collapsed every unnamed Over in a game into
        # one card. A row with neither stays its own card.
        sel = str(r.get("pick") or "")
    if not sel.strip():
        sel = f"\x00row{id(r)}"
    # player_key strips digits; keep them so distinct selections that
    # differ only by a number never collapse into one card.
    digits = "".join(ch for ch in sel if ch.isdigit())
    # Game identity: event id when present (int/str spellings unify),
    # else the game label -- two different games that both lost their
    # event id must not merge into one card.
    event = r.get("event_id")
    game = str(event) if event not in (None, "") else \
        " ".join(str(r.get("game") or "").lower().split())
    side = " ".join(str(r.get("side") or "").lower().split())
    side = {"o": "over", "u": "under"}.get(side, side)
    market = " ".join(str(r.get("market") or "").lower().split())
    return (game, market, pkey(sel) + digits, side)



def _option_ev(opt):
    """Best EV (percent) this option offers: sportsbook best price or the
    Kalshi ask after fees, whichever is better. None when neither priced."""
    evs = [v for v in (opt.get("ev"), (opt.get("kalshi") or {}).get("ev"))
           if isinstance(v, (int, float)) and math.isfinite(v)]
    return max(evs) if evs else None


def _option_probs(r, o):
    """The headline card r with its shipped-chance fields set to option o's
    own chance. canonical_prob reads p_cal first, so an option rebuilt from
    {**headline} kept the headline's chance: a second combine_cards pass
    (app pool -> rank_best) gave every line the same chance and picked the
    headline by EV, showing one line's price next to another's chance
    (Dec 23 2026 review)."""
    out = dict(r)
    try:
        op = float(o.get("prob")) if o.get("prob") is not None else None
    except (TypeError, ValueError):
        op = None
    if op is not None and math.isfinite(op) and 0 < op < 100:
        out["p_cal"] = out["p_canonical"] = op / 100.0
        out["prob_canonical"] = out["true_prob"] = op
    else:
        for k in ("p_cal", "p_canonical", "prob_canonical", "true_prob"):
            out.pop(k, None)
    return out


def _card_option(bucket):
    """One line of a combined card, from every row at that exact point
    (accent-variant duplicates merge: book prices union, best price and
    cheapest Kalshi ask win). Malformed prices fail soft per book --
    they are dropped from the book list, never the whole card."""
    rep = bucket["rep"]
    books = sorted(
        ({"book": b, "price": int(p)} for b, p in bucket["prices"].items()
         if pricing.valid_american(p)),
        key=lambda x: -x["price"])
    kq = bucket.get("kalshi") or {}
    kalshi = None
    if isinstance(kq, dict) and isinstance(kq.get("ask_cents"), (int, float)) \
            and math.isfinite(kq["ask_cents"]) and 0 < kq["ask_cents"] < 100:
        kev = kq.get("ev")
        kalshi = {"ask_cents": int(round(kq["ask_cents"])),
                  "depth": kq.get("depth") if isinstance(
                      kq.get("depth"), (int, float))
                  and math.isfinite(kq["depth"]) else None,
                  "ev": float(kev) if isinstance(kev, (int, float))
                  and math.isfinite(kev) else None,
                  "action": str(kq.get("action") or "YES")[:10],
                  # The contract's own team: a NO buy is on the other
                  # team's "to win", and the card names it.
                  "team": str(kq.get("team") or "")[:60],
                  "thin": bool(kq.get("thin"))}
    p = canonical_prob(rep)
    q = push_prob(rep) or 0.0
    ev = rep.get("ev")
    ev = float(ev) if isinstance(ev, (int, float)) and math.isfinite(ev) else None
    # A merged duplicate may carry a better price than the representative
    # row was judged at; EV follows the price actually shown.
    if books and p is not None and books[0]["price"] != rep.get("price"):
        ev = round((1.0 - q) * (p * decimal(books[0]["price"]) - 1) * 100, 1)
    return {
        "point": bucket["point"], "pick": rep.get("pick") or "",
        "side": rep.get("side") or "", "market": rep.get("market") or "",
        "prob": round(p * 100, 1) if p is not None else None,
        "hit_pct": round(p * (1.0 - q) * 100, 1) if p is not None else None,
        "push_pct": round(q * 100, 1) if q else 0.0,
        # A valid price with no book name (older saved rows, rank_best
        # inputs) still prices the option; dropping it made edge_of
        # return None and best-bets ranking fall back to raw chance.
        # An invalid glitch price (-50) still clears to None.
        "price": books[0]["price"] if books else
                 (int(float(rep["price"])) if pricing.valid_american(rep.get("price")) else None),
        "book": books[0]["book"] if books else (rep.get("book") or ""),
        "books": books, "kalshi": kalshi, "ev": ev,
        "verdict": rep.get("verdict"), "alt": bool(rep.get("alt")),
        "alt_only": bucket["alt_only"],
        "steam": bool(signals_mod.steam_flag(rep)),
        "stale": bool(signals_mod.stale_flag(rep)),
        "_rep": rep,
    }


def combine_cards(rows):
    """One card per game + player/team + market + side, across every book
    and every line. Returns headline rows (shallow copies; the board rows
    are untouched) with "options" (every line, most likely first, each
    with every book's price at that line and any Kalshi ask) and
    "best_value" (the option whose EV materially beats the headline's,
    or None) attached.

    Headline = most likely to hit (true hit chance, push-aware), tie
    broken by EV then price. Lines that exist only in a book's alternate
    market never headline while a main-market line exists -- otherwise
    Over 0.5 at -5000 would headline every card. On older saved boards
    without that stamp, a deep alt (92%+ to hit) is likewise skipped
    while a main line exists. If every line is an alt, the most likely
    alt headlines. Idempotent: re-combining combined cards keeps their
    options instead of collapsing them to the headline alone."""
    groups, order = {}, []
    expanded = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        opts = r.get("options")
        if isinstance(opts, list) and opts and all(
                isinstance(o, dict) for o in opts):
            # Already combined: expand every option back to a row so
            # re-combining (even duplicate combined cards) keeps every
            # line instead of collapsing to the headline alone.
            for o in opts:
                expanded.append({**_option_probs(r, o), "point": o.get("point"),
                                 "price": o.get("price"),
                                 "book": o.get("book") or "",
                                 "prices": {b["book"]: b["price"]
                                            for b in o.get("books") or []
                                            if isinstance(b, dict)
                                            and b.get("book")},
                                 "prob": o.get("prob"), "ev": o.get("ev"),
                                 "verdict": o.get("verdict"),
                                 "alt": o.get("alt"),
                                 "alt_only": o.get("alt_only"),
                                 "kalshi": o.get("kalshi"),
                                 "pick": o.get("pick") or r.get("pick"),
                                 # Keep this line's own push chance;
                                 # the headline's model/sim push is for
                                 # a different line.
                                 "push_prob": (o["push_pct"] / 100.0
                                               if isinstance(o.get("push_pct"),
                                                             (int, float))
                                               else None),
                                 "push_est": False,
                                 "model": {k: v for k, v in
                                           (r.get("model") or {}).items()
                                           if k != "push_prob"}
                                 if isinstance(r.get("model"), dict)
                                 else r.get("model"),
                                 "sim": {k: v for k, v in
                                         (r.get("sim") or {}).items()
                                         if k != "push"}
                                 if isinstance(r.get("sim"), dict)
                                 else r.get("sim")})
            continue
        expanded.append(r)
    for r in expanded:
        k = card_key(r)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(r)
    cards = []
    for k in order:
        rs = groups[k]
        buckets = {}
        for r in rs:
            pt = r.get("point")
            if isinstance(pt, bool):
                pt = None
            elif isinstance(pt, str):
                try:
                    pt = float(pt)
                except ValueError:
                    pt = None
            pt = float(pt) if isinstance(pt, (int, float)) and math.isfinite(pt) else None
            b = buckets.setdefault(pt, {"point": pt, "prices": {}, "kalshi": None,
                                        "alt_only": True, "rep": None})
            prices = r.get("prices")
            if isinstance(prices, dict):
                for book, price in prices.items():
                    # A saved board can carry "-105" as a string: valid
                    # per valid_american, but max(str, int) crashed the
                    # whole board. Coerce once, here.
                    if book and pricing.valid_american(price):
                        book = str(book)
                        b["prices"][book] = max(int(float(price)),
                                                b["prices"].get(book, -10 ** 6))
            if r.get("book") and pricing.valid_american(r.get("price")):
                book = str(r["book"])
                b["prices"][book] = max(int(float(r["price"])),
                                        b["prices"].get(book, -10 ** 6))
            kq = r.get("kalshi") or {}
            if isinstance(kq, dict) and isinstance(kq.get("ask_cents"), (int, float)) \
                    and math.isfinite(kq["ask_cents"]) \
                    and 0 < kq["ask_cents"] < 100:
                # Only a real ask competes: a glitch 0-cent ask used to
                # win the bucket, then get dropped, hiding a valid ask.
                if b["kalshi"] is None or kq["ask_cents"] < b["kalshi"]["ask_cents"]:
                    b["kalshi"] = kq
            if not r.get("alt_only"):
                b["alt_only"] = False
            rep = b["rep"]
            n_books = r.get("books")
            n_books = n_books if isinstance(n_books, (int, float)) \
                and math.isfinite(n_books) else 0
            # Representative = a row that actually carries the shipped
            # prob first (a best-price duplicate with no prob used to
            # headline the option as "no chance known"), then price.
            score = (canonical_prob(r) is not None,
                     pricing.valid_american(r.get("price")),
                     int(float(r["price"])) if pricing.valid_american(r.get("price")) else -10 ** 6,
                     n_books)
            if rep is None or score > b["_score"]:
                b["rep"], b["_score"] = r, score
        options = [_card_option(b) for b in buckets.values()]
        options.sort(key=lambda o: (-(o["hit_pct"] if o["hit_pct"] is not None else -1),
                                    -(_option_ev(o) if _option_ev(o) is not None else -1e9),
                                    -(o["price"] if o["price"] is not None else -10 ** 6)))

        def _eligible(o):
            if o["alt_only"]:
                return False
            # Older saved boards have no alt_only stamp; a deep alt line
            # must not headline over the books' main lines there either.
            if o["alt"] and (o["hit_pct"] or 0) >= 92:
                return False
            return True

        headline = next((o for o in options if _eligible(o)), options[0])
        headline["headline"] = True
        # Headline first on the card; the rest stay sorted by hit chance
        # (a deep alt can be likelier than the headline -- it is labeled
        # "alt line" and never silently becomes the displayed bet).
        options = [headline] + [o for o in options if o is not headline]
        card = dict(headline["_rep"])
        # The card always shows the headline option's price/book/EV --
        # including when the price matches but a different book offers
        # it, and clearing a glitch price when no book prices the line.
        card["price"] = headline["price"]
        card["book"] = headline["book"]
        card["best odds"] = fmt_odds(headline["price"]) \
            if headline["price"] is not None else ""
        card["ev"] = headline["ev"]
        head_ev = _option_ev(headline)
        best_value = None
        for o in options:
            if o is headline:
                continue
            ev = _option_ev(o)
            if ev is None or ev <= 0:
                continue
            if head_ev is not None and ev - head_ev < BEST_VALUE_MIN_PP:
                continue
            if best_value is None or ev > best_value["ev_best"]:
                best_value = {**o, "ev_best": ev}
        for o in options:
            o.pop("_rep", None)
        if best_value is not None:
            best_value.pop("_rep", None)
        card["options"] = options
        card["best_value"] = best_value
        card["card_key"] = k
        cards.append(card)
    return cards


def rank_best(rows):
    """Tonight's best bets, best first: PLAY before HIGH, then by edge over the price, not by raw
    chance, so a -800 favourite with no edge doesn't top the list. Cards are combined first
    (one per player/team + market + side, headline = most likely to hit), then one card per
    player (or team) and stat per game: the Over and Under of one prop would otherwise both
    fill the list, and they cannot both be the play."""
    from signals import effective_verdict
    picked = {}
    for r in combine_cards(rows):
        if effective_verdict(r) not in ("PLAY", "HIGH"):
            continue
        e = edge_of(r)
        key = (r.get("event_id"), pkey(r.get("selection") or r.get("side") or ""), base_market(r.get("market") or ""))
        score = (effective_verdict(r) == "PLAY", -1e9 if e is None else e, r.get("prob") or 0)
        if key not in picked or score > picked[key][0]:
            picked[key] = (score, r)
    return [r for _, r in sorted(picked.values(), key=lambda x: x[0], reverse=True)]


@cache(1800, max_entries=2, max_bytes=2 * 1024 * 1024)
def kind_record_live():
    """experience.kind_record over the graded picks, for pick scoring."""
    try:
        import experience
        return experience.kind_record(tier_picks())
    except Exception as _exc:
        log_fail("kind record", _exc)
        return {}


def kind_residual(r, rec=None):
    """How far this bet's KIND (sport, market, side, verdict) has run from
    what the app said for it this season: hit rate minus the average
    chance given, over graded picks. 0 with no record. Clipped to +-0.15."""
    if not isinstance(r, dict) or r.get("verdict") not in ("PLAY", "HIGH"):
        return 0.0
    rec = rec if isinstance(rec, dict) else kind_record_live()
    side = r.get("side")
    sk = side if side in ("Over", "Under", "Yes", "No") else "side"
    x = rec.get((str(r.get("sport") or ""), str(r.get("market") or ""), sk, r["verdict"]))
    if not isinstance(x, dict) or x.get("said") is None or (x.get("n") or 0) < 12:
        return 0.0
    return max(-0.15, min(0.15, float(x["hit"]) - float(x["said"])))


def safe_features_board(r):
    """learn.fit_safest's features from a live board row (percent fields)."""
    if not isinstance(r, dict) or r.get("side") not in ("Over", "Under"):
        return None
    price = _num(r.get("price"))
    if price is None or price == 0 or abs(price) < 100:
        return None
    dec = price / 100.0 if price > 0 else 100.0 / -price
    m = r.get("model") if isinstance(r.get("model"), dict) else {}
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    l10 = None
    for c in m.get("checks") or []:
        if isinstance(c, dict) and c.get("key") == "l10":
            l10 = _pct_prob(c.get("prob"))
    return {"p": canonical_prob(r), "m": _pct_prob(r.get("prob_market")), "mdl": _pct_prob(m.get("prob")),
            "sim": _pct_prob(sm.get("prob")), "price": price, "be": 1 / (1 + dec), "dec": dec, "l10": l10}


def safest_bets(rows):
    """Tonight's headline cards that pass the adopted lowest-loss rule, best
    chance first; [] while no rule is adopted."""
    if not learn_mod.SAFE_RULE:
        return []
    out = [r for r in combine_cards(rows or [])
           if r.get("verdict") not in ("OUT", "PENDING") and learn_mod.safe_rule_ok(safe_features_board(r))]
    return sorted(out, key=lambda r: -(canonical_prob(r) or 0))


PICK_MIN_GAMES = 5      # the stats model must rest on this many of this season's games
PICK_MAX_LEAN = 6.0     # lean over the market counts up to here (past it is fade territory)


def _pick_evidence(r):
    """(score, why, short) for pick_of_the_night, or None when the sim or the
    model did not look at this bet. Everything here is this season's record:
    the model's game count, the season and last-10 hit rates against the
    live line, tonight's simulated game, the market, the price."""
    from signals import effective_verdict
    if not isinstance(r, dict):
        return None
    v = effective_verdict(r)
    if v == "OUT":
        return None
    lg = (r.get("gates") or {}).get("Lineup") if isinstance(r.get("gates"), dict) else None
    if isinstance(lg, (list, tuple)) and lg and lg[0] == "fail":
        return None
    m = r.get("model") if isinstance(r.get("model"), dict) else {}
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    n_games = _num(m.get("n"))
    model_p = _pct_prob(m.get("prob"))
    sim_p = _pct_prob(sm.get("prob"))
    team = m.get("kind") == "team"
    if model_p is None or (not team and (n_games is None or n_games < PICK_MIN_GAMES)):
        return None
    if sim_p is None:
        return None
    p = canonical_prob(r)
    if p is None:
        p = _pct_prob(r.get("prob"))
    if p is None:
        return None
    mkt = _pct_prob(r.get("prob_market"))
    if mkt is None:
        mkt = _pct_prob(r.get("market_prob"))
    price = r.get("price")
    be = _finite_prob(implied(price)) if price is not None else None
    why, score = [], 0.0
    # 1. the read against the market
    if mkt is not None:
        lean = max(-PICK_MAX_LEAN, min(PICK_MAX_LEAN, (p - mkt) * 100))
        score += lean
        why.append(f"App {p:.0%} vs market {mkt:.0%} ({(p - mkt) * 100:+.1f} pts)")
    else:
        why.append(f"App {p:.0%}; no market consensus on this line")
    # 2. model and sim on the same side of the price
    if be is not None:
        over = (model_p > be, sim_p > be)
        if all(over):
            score += 2.0
            agree = "both clear the price"
        elif any(over):
            agree = "split on the price"
        else:
            score -= 3.0
            agree = "neither clears the price"
        what = "team model" if team else f"model ({int(n_games)} games this season)"
        why.append(f"{what.capitalize()} {model_p:.0%} · sim {sim_p:.0%} "
                   f"({sm.get('runs') or 10000:,} runs) · price needs {be:.0%} — {agree}")
    else:
        why.append(f"Model {model_p:.0%} · sim {sim_p:.0%}")
    # 3. this season against the live line
    form = r.get("form") if isinstance(r.get("form"), dict) else {}
    sea = form.get("season")
    if isinstance(sea, (list, tuple)) and len(sea) == 3 and sea[0] is not None and sea[2]:
        rate_, hits, n = sea
        if be is not None:
            score += (rate_ - be) * (n / (n + 5.0)) * 10
        why.append(f"This season: {int(hits)} of {int(n)} {r.get('side', '')} {r.get('point', '')}"
                   .rstrip() + f" ({rate_:.0%})")
    l10 = form.get("l10")
    if isinstance(l10, (list, tuple)) and len(l10) == 3 and l10[0] is not None and l10[2]:
        why.append(f"Last 10: {int(l10[1])} of {int(l10[2])} ({l10[0]:.0%})")
    # 4. how bets of this kind have actually done against what the app said
    kr = kind_residual(r)
    if kr:
        score += 20 * kr          # +-0.15 -> +-3 points of score
        why.append(f"Bets of this kind this season: {'ahead of' if kr > 0 else 'behind'} "
                   f"the app's number by {abs(kr) * 100:.0f} pts")
    # 5. how far from a play
    short = _checks_short(r)
    score -= 1.5 * len(short)
    if v == "PLAY":
        score += 100
    elif v == "HIGH":
        score += 5
    return score, why, short


def _checks_short(r):
    """Labels of the checks that stand between this bet and a PLAY."""
    out = []
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    for g, v_ in gates.items():
        st_ = v_[0] if isinstance(v_, (list, tuple)) and v_ else v_
        if st_ in ("fail", "pending"):
            out.append(str(g))
    for c in r.get("profile_checks") or []:
        if isinstance(c, dict) and c.get("status") in ("fail", "pending") and c.get("blocks", True):
            lab = str(c.get("label") or c.get("key") or "")
            if lab and lab not in out:
                out.append(lab)
    return out


def pick_of_the_night(rows, n=3):
    """Always an answer: the bet tonight's evidence backs most, even when
    nothing clears every check. A PLAY is the pick when there is one.
    Otherwise every headline card (one per player/team + market + side)
    that the sim and the stats model both looked at is scored on this
    season's record (_pick_evidence) and the top n come back, best first,
    as {"row", "score", "why", "short", "forced"}. forced is True when the
    pick is not a PLAY: the card is shown with the checks it missed, never
    as a play."""
    out = []
    seen = set()
    for r in combine_cards(rows or []):
        ev = _pick_evidence(r)
        if ev is None:
            continue
        key = (r.get("event_id"), pkey(r.get("selection") or r.get("side") or ""),
               base_market(r.get("market") or ""))
        score, why, short = ev
        if key in seen:
            continue
        out.append({"row": r, "score": score, "why": why, "short": short,
                    "forced": r.get("verdict") != "PLAY", "_key": key})
    out.sort(key=lambda d: d["score"], reverse=True)
    picked = []
    for d in out:
        if d["_key"] in seen:
            continue
        seen.add(d["_key"])
        d.pop("_key", None)
        picked.append(d)
        if len(picked) >= n:
            break
    return picked


PARLAY_NIGHT_LEGS = 5
PARLAY_NIGHT_POOL = 14   # legs the combo search draws from (C(14,5) = 2,002 slips)


def _night_leg_tier(r):
    """0 PLAY, 1 HIGH, 2 a strong read (pick_of_the_night evidence), else None."""
    from signals import effective_verdict
    if not isinstance(r, dict) or r.get("alerts"):
        return None
    v = effective_verdict(r)
    if v in ("OUT", "PENDING"):
        return None
    lg = (r.get("gates") or {}).get("Lineup") if isinstance(r.get("gates"), dict) else None
    if isinstance(lg, (list, tuple)) and lg and lg[0] != "pass":
        return None
    if r.get("sport") == "NHL" and r.get("market") == "Team Total":
        return None
    if r.get("price") is None or r.get("book_bettable") is False:
        return None
    p = canonical_prob(r)
    if p is None or p < 0.5:
        return None
    if v == "PLAY":
        return 0
    if v == "HIGH":
        return 1
    ev = _pick_evidence(r)
    return 2 if ev is not None and ev[0] > 0 else None


def best_parlay_of_night(rows, n=PARLAY_NIGHT_LEGS, top_k=3, pool_n=PARLAY_NIGHT_POOL):
    """The best n-leg parlays across every league tonight, best first.

    Legs: one headline card per player/team + market + side, one leg per
    game and per player (legs stay independent, so the chance is the
    product and the book pays legs multiplied). PLAYs first, HIGHs next,
    then the strongest reads (_pick_evidence); the pool is the top pool_n
    by (tier, EV, chance). Every n-combination is priced push-correct at
    one book that offers every leg (parlay_detail); ranked by fewest
    read-only legs, then EV at that price, then chance. Returns [{"legs", "detail", "tiers", "ev", "prob"}]
    (at most top_k) or [] when fewer than n games have a usable leg."""
    import itertools
    cards = combine_cards(rows or [])
    scored = []
    for r in cards:
        tier = _night_leg_tier(r)
        if tier is None:
            continue
        ev = _num(r.get("ev")) or 0.0
        p = canonical_prob(r) or 0.0
        scored.append(((tier, -ev, -p), r))
    scored.sort(key=lambda x: x[0])
    # one leg per game and per player in the pool itself, so the top
    # pool_n are n distinct games whenever n distinct games exist
    pool, games, who = [], set(), set()
    for _s, r in scored:
        eid = r.get("event_id")
        wk = (eid, pkey(r.get("selection") or r.get("side") or ""))
        if eid in games or wk in who:
            continue
        pool.append(r)
        games.add(eid)
        who.add(wk)
        if len(pool) >= pool_n:
            break
    if len(pool) < n:
        return []
    best = []
    for combo in itertools.combinations(pool, n):
        try:
            d = parlay_detail(list(combo), sims=0)
        except Exception:
            continue
        if not d or not d.get("book") or not d.get("dec"):
            continue
        ev = d.get("ev")
        if ev is None:
            ev = d["prob"] * d["dec"] - 1
        reads = sum(1 for r in combo if _night_leg_tier(r) == 2)
        best.append((-reads, ev, d["prob"], combo, d))
    if not best:
        return []
    # Vetted legs first (fewest reads that cleared no check), then EV, then chance.
    best.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    out = []
    for _reads, ev, prob, combo, d in best[:top_k]:
        tiers = {"PLAY": 0, "HIGH": 0, "READ": 0}
        for r in combo:
            tiers[("PLAY", "HIGH", "READ")[_night_leg_tier(r)]] += 1
        out.append({"legs": list(combo), "detail": d, "tiers": tiers,
                    "ev": ev, "prob": prob})
    return out


def _pav(xs):
    """The closest non-decreasing sequence to xs (pool adjacent values that are out of order)."""
    blocks = []
    for x in xs:
        blocks.append([x, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, n2 = blocks.pop()
            v1, n1 = blocks.pop()
            blocks.append([(v1 * n1 + v2 * n2) / (n1 + n2), n1 + n2])
    out = []
    for v, n in blocks:
        out += [v] * n
    return out


def order_ladders(rows):
    """Keep each ladder of lines in order. The alt lines of one player's stat (or one team's
    spread or total) are each priced alone, from their own market price and model number, so
    they can come out of order: Over 18.5 at 66% beside Over 17.5 at 63%. The Over can only get
    harder as the line goes up, and the Under and a spread side only easier. Out-of-order
    neighbours are set to their average; lines already in order don't move."""
    ladders = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        pt, pr = _num(r.get("point")), _num(r.get("prob"))
        if pt is None or pr is None:
            continue
        r["point"], r["prob"] = pt, max(0.0, min(100.0, pr))
        key = (str(r.get("event_id")), pkey(str(r.get("selection") or "")),
               str(r.get("market") or "").casefold(), str(r.get("side") or ""))
        ladders.setdefault(key, []).append(r)
    for (_, _, _, side), rs in ladders.items():
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: float(r["point"]))
        sign = -1 if side in ("Over", "Yes") else 1   # Over: chance falls as the line rises
        for get, put in ((lambda r: r["prob"], "prob"),
                         (lambda r: (r.get("model") or {}).get("prob"), "model"),
                         (lambda r: None if r.get("p_cal") is None else r["p_cal"] * 100, "p_cal"),
                         (lambda r: (r.get("sim") or {}).get("prob"), "sim")):
            # Present rungs only: one rung missing p_cal (or NaN) used to
            # skip the whole field and ship a non-monotone ladder
            # (Over 24.5 likelier than Over 22.5).
            present = [(r, max(0.0, min(100.0, get(r)))) for r in rs
                       if isinstance(get(r), (int, float)) and not isinstance(get(r), bool)
                       and math.isfinite(get(r))]
            if len(present) < 2:
                continue
            vals = [v for _, v in present]
            fixed = [sign * v for v in _pav([sign * v for v in vals])]
            for (r, old), new in zip(present, fixed):
                if abs(new - old) < 0.05:
                    continue
                new = round(new, 1)
                if put == "prob":
                    r["ev"] = round(r["ev"] + (1 - (push_prob(r) or 0.0)) * (new - r["prob"]) / 100 * decimal(r["price"]) * 100, 1) \
                        if r.get("ev") is not None and r.get("price") is not None else r.get("ev")
                    r["prob"] = new
                    r["ladder"] = True
                    if r.get("p_cal") is None:
                        # No calibrated source: prob IS canonical, keep mirrors in step.
                        r["p_canonical"] = round(new / 100, 4)
                        r["prob_canonical"] = r["true_prob"] = new
                elif put == "model":
                    r["model"]["prob"] = new
                elif put == "p_cal":
                    r["p_cal"] = round(new / 100.0, 4)
                    stamp_canonical(r)
                elif put == "sim":
                    r["sim"]["prob"] = new


def _past_edge_ceiling(r):
    """True when this bet's edge over the no-vig market is at or past its
    sport's learned ceiling (learn.fit_edge_ceiling): lately, edges that big
    lost to the books, so it can't be a PLAY. Leaves a note on the row. The
    chance itself is never touched."""
    r.pop("edge_ceiling_note", None)
    c = learn_mod.edge_ceiling(r.get("sport"))
    if c is None:
        return False
    p = _num(r.get("prob"))
    m = _num(r.get("prob_market", r.get("market_prob")))
    if p is None or m is None:
        return False
    edge = (p - m) / 100.0
    if edge < c - 1e-9:
        return False
    r["edge_ceiling_note"] = (f"Not a PLAY: {edge * 100:.1f} pts over the books, and lately "
                              f"{r.get('sport') or 'this sport'} bets {c * 100:g}+ pts over "
                              f"won less than the books said")
    return True


def set_verdict(r, min_prob):
    """Standard-profile verdict from the 5 gates. Missing/corrupt gate
    entries are NO, never a KeyError and never a PLAY/HIGH by default:
    HIGH still needs Lineup, Matchup and Situation to actually pass."""
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    st_ = {}
    for k, v in gates.items():
        st_[k] = v[0] if isinstance(v, (list, tuple)) and v else None
    prob, min_prob = _num(r.get("prob")), _num(min_prob)
    # Stamped on every row (Justin's profile reads the note as a check).
    past_ceiling = _past_edge_ceiling(r)
    if st_.get("Lineup") == "pending":
        r["verdict"] = "PENDING"
    elif st_.get("Lineup") == "fail":
        r["verdict"] = "OUT"
    elif all(st_.get(k) == "pass" for k in GATES[:4]) \
            and st_.get("Risk") in ("pass", "caution") \
            and not gate_rules.model_sim_split(r) \
            and not past_ceiling:
        r["verdict"] = "PLAY"
    elif prob is not None and min_prob is not None and prob >= min_prob \
            and st_.get("Lineup") == "pass" \
            and st_.get("Matchup") == "pass" and st_.get("Situation") == "pass":
        r["verdict"] = "HIGH"
    else:
        r["verdict"] = "NO"
    score_bet(r)


# ---------- Vantic-style read ----------
# Same shape as vantic.live's worked example: true % (model) vs the no-vig market consensus = edge;
# EV at the best price; "worth" = fair odds of the true %; conviction 1-10 from the edge plus signals
# that agree (line moving our way, rest advantage, matchup) or disagree; Pass / Lean / Solid / Top.
TIER_UNITS = {"Top play": 2.0, "Solid play": 1.0, "Lean": 0.5, "Pass": 0.0, "Wait on news": 0.0}


def score_bet(r):
    prob = _num(r.get("prob"))
    market = _num(r.get("prob_market", r.get("market_prob", prob)))
    if market is None:
        market = prob if prob is not None else 0.0
    m = r.get("model")
    # One canonical probability: calibrated model when stamped, else the
    # market/model fallback in canonical_prob. No second halfway blend.
    p_can = stamp_canonical(r)
    true = round(p_can * 100, 1) if p_can is not None else (prob or 0.0)
    r["market_prob"], r["true_prob"] = round(market, 1), true
    price = r.get("price")
    imp = implied(price) * 100 if price is not None else None
    imp = imp if imp is not None and imp == imp else None
    r["implied"] = round(imp, 1) if imp is not None else None
    if m or r.get("p_cal") is not None:
        r["edge_kind"], r["edge_pp"] = "model", round(true - market, 1)
    else:  # no model for this market: the edge is the best price vs the fair price
        r["edge_kind"], r["edge_pp"] = "price", round(market - imp, 1) if imp is not None else None
    q_ = push_prob(r) or 0.0
    dec = decimal(price) if price is not None else None
    r["ev_units"] = round((1 - q_) * (true / 100 * dec - 1), 2) \
        if dec is not None and dec == dec else None
    r["worth"] = american(100 / true) if 0 < true < 100 else ""
    gates = r.get("gates") if isinstance(r.get("gates"), dict) else {}
    st_ = {k: (v[0] if isinstance(v, (list, tuple)) and v else None)
           for k, v in gates.items()}
    c = conviction(r["edge_pp"] or 0, gates=st_, n_risks=len(r.get("risks") or []),
                   low_agree=r.get("agreement") == "Low",
                   move_pp=_num(r.get("move_pp")) or 0,
                   rest_edge=_num(r.get("rest_edge")) or 0,
                   ev_units=r["ev_units"])
    r["conviction"] = c
    r["lean"] = lean_word(c, r.get("verdict"))
    r["tier_units"] = TIER_UNITS[r["lean"]]


def conviction(edge_pp, gates=None, n_risks=0, low_agree=False, confidence=None, move_pp=0,
               rest_edge=0, ev_units=None, model_pp=None):
    """1-10. Calibrated to Vantic's example: +4 pts of edge with line move, rest and matchup
    all agreeing and one named risk = 7/10."""
    gates = gates if isinstance(gates, dict) else {}
    if gates.get("Lineup") == "fail":
        return 1
    edge_pp = _num(edge_pp) or 0.0
    move_pp = _num(move_pp) or 0.0
    rest_edge = _num(rest_edge) or 0.0
    n_risks = _num(n_risks) or 0.0
    s = 5 + max(-3.0, min(3.0, edge_pp / 3))             # 9 pts of edge maxes this out
    s += 0.5 if move_pp >= 3 else -1.0 if move_pp <= -3 else 0      # sharp money with / against
    s += 0.5 * max(-2.0, min(2.0, rest_edge))              # opponent on a back-to-back, we're rested
    s += {"pass": 0.5, "fail": -1.0}.get(gates.get("Matchup"), 0)
    s += -1.0 if gates.get("Situation") == "fail" else 0
    if model_pp is not None:                               # Check a prop: model vs the market's own %
        s += 0.5 if model_pp >= 3 else -1.0 if model_pp < -3 else 0
    s += {"High": 0.5, "Low": -0.5}.get(confidence, 0)
    s -= min(2.0, max(0.0, n_risks) * 0.5)
    s -= 1 if low_agree else 0
    if gates.get("Lineup") == "pending":
        s = min(s, 4)
    if ev_units is not None and ev_units <= 0:            # no value at this price: never more than a pass
        s = min(s, 4)
    return int(max(1, min(10, round(s))))


def lean_word(c, verdict=None):
    if verdict == "OUT":
        return "Pass"
    if verdict == "PENDING":
        return "Wait on news"
    if verdict in ("NO", "HIGH"):  # failed one of the 5 gates: never more than a lean
        return "Lean" if c >= 5 else "Pass"
    return "Top play" if c >= 9 else "Solid play" if c >= 7 else "Lean" if c >= 5 else "Pass"


LEAN_COL = {"Top play": "#22c55e", "Solid play": "#2BD47D", "Lean": "#f59e0b",
            "Wait on news": "#a78bfa", "Pass": "#64748b"}


VERDICT = {"PLAY": ("✅ PLAY", "#22c55e"), "HIGH": ("🔥 HIGH %", "#f59e0b"),
           "PENDING": ("⏳ NO BET – PENDING NEWS", "#a78bfa"), "OUT": ("🚫 OUT", "#ef4444"),
           "NO": ("No bet", "#64748b")}
GATE_ICON = {"pass": "✅", "fail": "❌", "pending": "⏳", "caution": "⚠️", "na": "➖"}


# ---------- scan ----------
def add_flags(rows, inj, ctx):
    status = {pkey(i["player"]): i["status"] for i in (inj if isinstance(inj, list) else [])}
    for r in rows:
        flags = []
        s = status.get(pkey(r["player/team"]))
        if s and s.lower() not in ("active", "probable"):
            flags.append(f"🩹 {s}")
        c = ctx.get(r["event_id"], {})
        w = c.get("weather")
        if w and (r["market"] in WEATHER_MARKETS or base_market(r["market"]) in ("Game Total", "Team Total")) \
                and r["side"] == "Over":  # bad weather hurts Overs
            if max(w["wind_mph"], w["gust_mph"] * 0.7) >= 15:
                flags.append(f"🌬️ Wind {w['wind_mph']} mph")
            if (w["rain_pct"] or 0) >= 60:
                flags.append(f"🌧️ Rain {w['rain_pct']}%")
            if r["sport"] == "NFL" and w["temp_f"] <= 25:
                flags.append(f"🥶 {w['temp_f']}°F")
        tired = c.get("b2b", [])
        if tired and (base_market(r["market"]) == "Game Total" or tkey(r["player/team"]) in {tkey(t) for t in tired}):
            flags.append("😴 Back-to-back: " + ", ".join(t.split()[-1] for t in tired))
        if r["agreement"] == "Low":
            flags.append("⚖️ Books disagree")
        if r.get("move_pp", 0) <= -3:
            flags.append("📉 Market moving against")
        r["alerts"] = " · ".join(flags)


# The 10 books that actually post player props (Supabase props_board, Dec 13-18
# 2026: every prop row came from these). The Odds API bills every 10 named
# bookmakers as ONE region, so naming them costs half of regions="us,eu",
# which only added EU books that carry main lines and nothing else.
PROP_BOOKS = ("draftkings", "fanduel", "betmgm", "williamhill_us", "fanatics",
              "betrivers", "bovada", "betonlineag", "pinnacle", "circasports")
EXCHANGE_BOOKS = ("kalshi", "novig", "prophetx", "betopenly", "limitless", "polymarket")
BY_BOOKS = os.environ.get("ODDS_BY_BOOKS", "1") != "0"   # "0" = old regions behaviour


def regions_for(sharp, exchanges):
    """Odds scope tag: plain regions ("us", "us,eu,us_ex") or "books:a,b,..."
    when the named-bookmaker list is cheaper. Saved with each board so a
    scope change forces one full pull instead of mixing book sets. Turn it
    into request params with scope_params()."""
    if BY_BOOKS and sharp:
        return "books:" + ",".join(PROP_BOOKS + (EXCHANGE_BOOKS if exchanges else ()))
    return ",".join(["us"] + (["eu"] if sharp else []) + (["us_ex"] if exchanges else []))


def region_count(sharp, exchanges):
    """Credit multiplier for regions_for(): markets x regions, or markets x
    ceil(named books / 10). (len() of the tag counts CHARACTERS, the old
    bug that inflated every estimate ~2.5x.)"""
    tag = regions_for(sharp, exchanges)
    if tag.startswith("books:"):
        return -(-len(tag[6:].split(",")) // 10)
    return len(tag.split(","))


REUSE_CHOICES = {"45 min": 45, "2 hours": 120, "6 hours": 360, "All day (until the game)": 10 ** 6}


def reuse_min():
    """How old a saved pull can be before the app spends credits on a new one (Settings)."""
    v = setting("reuse_min")
    try:
        n = int(float(v)) if v not in (None, "") else 10 ** 6
    except (TypeError, ValueError, OverflowError):
        return 10 ** 6
    # A corrupted negative/zero window re-pulled (and re-billed) every
    # game on every open; clamp to the offered choices' span.
    return min(max(n, 45), 10 ** 6)


def scan(sport, max_games, sharp, exchanges, stale_min, min_prob=60, force=False):
    """Several games at once. Games with a saved pull (newer than the reuse window) cost nothing;
    only games without one are pulled, and those are saved so opening them later is free too."""
    events = list_events(sport)  # free
    now = datetime.now(timezone.utc)
    upcoming = sorted((g for g in events if ts(g["commence_time"]) > now), key=lambda g: g["commence_time"])
    upcoming = upcoming[:max_games]
    boards = {} if force else load_boards(sport, [g["id"] for g in upcoming] or None)
    window = reuse_min()
    rows, ctx, inj, credits, stale_total, reused, pulled = [], {}, [], None, 0, 0, 0
    oldest = None
    for g in upcoming:
        b = boards.get(g["id"])
        if b and board_age_min(b) <= window:
            reused += 1
        else:
            b = load_game(sport, g, SPORTS[sport][2], sharp, exchanges, stale_min, min_prob,
                          team_props=team_props_on())
            credits = b.get("credits") or credits
            stale_total += b.get("stale") or 0
            pulled += 1
        g["_start"] = ts(g["commence_time"])
        rows += b["rows"]
        ctx.update(b.get("ctx") or {})
        inj += [i for i in (b.get("inj") or []) if i not in inj]
        t = ts(b["pulled"])
        oldest = t if oldest is None or t < oldest else oldest
    players = {r["selection"] for r in rows if r["market"] not in TEAM_MARKETS}
    words = tuple(sorted({t.split()[-1] for g in upcoming for t in (g["home_team"], g["away_team"])}
                         | {p.split()[-1] for p in players if len(p.split()[-1]) > 3}))
    headlines = news(SPORTS[sport][1], words)
    for r in rows:
        if "conviction" not in r and r.get("price") is not None and r.get("prob") is not None:
            score_bet(r)
    when = oldest.astimezone(LOCAL_TZ).strftime("%-I:%M %p ET") if oldest else ""
    return {"pulled": when, "sport": sport, "games": upcoming, "rows": rows, "inj": inj, "credits": credits,
            "ctx": ctx, "news": headlines, "stale": stale_total, "reused": reused, "fresh": pulled}


def filtered(rows, min_ev, min_prob, hide_flagged):
    """Scan lists over combined cards: one card per bet. Value ranks by
    the best EV anywhere on the card (headline or its labeled best-value
    option) so a value alt line is not buried by its most-likely
    headline; Most likely ranks by the headline chance, which is the
    most likely option by construction."""
    pool = [r for r in combine_cards(rows)
            if not (hide_flagged and r.get("alerts"))]
    def _ev(r):
        bv = (r.get("best_value") or {}).get("ev_best")
        return max(r.get("ev") or -1e9, bv if bv is not None else -1e9)
    value = sorted([r for r in pool if _ev(r) >= min_ev], key=lambda r: -_ev(r))
    likely = sorted([r for r in pool if (r.get("prob") or 0) >= min_prob],
                    key=lambda r: -(r.get("prob") or 0))
    return value, likely


def ai_pick_brief(r):
    """One pick as the AI sees it: the app's whole read, not just the market.
    The chance it ships, the books' chance, the stats model and how many of
    this season's games it rests on, the full-roster sim, this season's and
    the last 10 games' hit rate against the live line, the opponent's
    defensive rank for the stat, teammates out, and which checks it failed.
    Everything the AI cannot look up; its job is the news on top of it."""
    if not isinstance(r, dict):
        return {}
    m = r.get("model") if isinstance(r.get("model"), dict) else {}
    sm = r.get("sim") if isinstance(r.get("sim"), dict) else {}
    form = r.get("form") if isinstance(r.get("form"), dict) else {}

    def _rate(key):
        v = form.get(key)
        if isinstance(v, (list, tuple)) and len(v) == 3 and v[0] is not None and v[2]:
            return f"{int(v[1])}/{int(v[2])}"
        return ""
    p = canonical_prob(r)
    mkt = _pct_prob(r.get("prob_market"))
    if mkt is None:
        mkt = _pct_prob(r.get("market_prob"))
    mates = [x.get("name") for x in (r.get("_mates") or []) if isinstance(x, dict) and x.get("name")]
    out = {
        "game": r.get("game", ""), "tip": r.get("time", ""), "market": r.get("market", ""),
        "player": r.get("player/team") or r.get("selection", ""), "pick": r.get("pick", ""),
        "verdict": r.get("verdict", ""),
        "app_chance": f"{p:.0%}" if p is not None else "",
        "books_chance": f"{mkt:.0%}" if mkt is not None else "",
        "best_price": f"{r.get('best odds', '')} ({r.get('book', '')})".strip(),
        "ev": r.get("ev", ""),
        "model": (f"{_pct_prob(m.get('prob')):.0%} on {int(_num(m.get('n')) or 0)} games this season"
                  if _pct_prob(m.get("prob")) is not None else ""),
        "sim": (f"{_pct_prob(sm.get('prob')):.0%} ({sm.get('runs') or 10000:,} runs, {sm.get('src') or 'game script'})"
                if _pct_prob(sm.get("prob")) is not None else ""),
        "season_vs_line": _rate("season"), "last10_vs_line": _rate("l10"),
        "opp_defense_rank": (f"{r['_def_rank']} of {r.get('_def_rank_of') or 30} vs this stat"
                             if r.get("_def_rank") else ""),
        "teammates_out": mates[:5],
        "checks_failed": _checks_short(r),
        "alerts": r.get("alerts", ""), "line_move": r.get("move", ""),
    }
    return {k: v for k, v in out.items() if v not in ("", [], None)}


def ai_vet_pick(r, why=None, forced=False):
    """One pick, one question for Gemini with Google Search: is there news
    from the last 48 hours that breaks this read? Returns short markdown:
    a Keep / Caution / Drop verdict, the news (or 'nothing found'), and
    whether anything contradicts the app's lineup assumptions."""
    brief = ai_pick_brief(r)
    prompt = (
        f"Today is {datetime.now(LOCAL_TZ):%B %d, %Y}. A betting app rates this bet "
        f"{'as a full PLAY (every check passed)' if not forced else 'its forced pick of the night (nothing cleared every check)'}:\n"
        f"{brief}\nWhy the app likes it: {why or []}\n\n"
        "The numbers are already the app's stats model, a full-roster game simulation with tonight's "
        "lineups, and the no-vig market, calibrated on graded results. Do NOT re-derive or second-guess "
        "them. Use Google Search for the last 48 hours only: injury and practice reports, the confirmed "
        "starting lineup / goalie / pitcher, minutes or role changes, beat-reporter news, a line that moved "
        "after news, rest and travel, weather. Answer in at most 6 short lines of markdown:\n"
        "1. **Keep** / **Caution** / **Drop** and one sentence why, news first.\n"
        "2. What you found (with the source and when), or 'No news found that changes it'.\n"
        "3. Anything that contradicts what the app assumed (a starter it counts as in who is out or "
        "questionable, a teammate back it still lists as out, a goalie change) - that is what breaks "
        "the simulation. If nothing, say so.\n"
        "Never invent a report or a stat. Estimates, not guarantees."
    )
    return gemini(prompt)


def ai_breakdown(sport, value, likely, inj, ctx_text, headlines, pick=None, parlay=None):
    """Gemini vets the app's picks with live news. It gets the app's full read
    (ai_pick_brief) so it does not re-derive stats; its job is what the
    model and sim cannot know: who is in, minutes and roles tonight,
    beat-reporter news, line moves after news. pick: pick_of_the_night's
    top entry; parlay: the best 5-leg slip's legs."""
    slim = lambda rs: [ai_pick_brief(r) for r in rs[:16]]
    pick_txt = ""
    if isinstance(pick, dict) and isinstance(pick.get("row"), dict):
        pick_txt = (f"APP PICK OF THE NIGHT ({'a full PLAY' if not pick.get('forced') else 'forced: nothing cleared every check'}): "
                    f"{ai_pick_brief(pick['row'])}\nWhy the app picked it: {pick.get('why') or []}\n\n")
    parlay_txt = ""
    if isinstance(parlay, (list, tuple)) and parlay:
        parlay_txt = f"APP BEST 5-LEG PARLAY LEGS: {[ai_pick_brief(l) for l in parlay[:6]]}\n\n"
    prompt = (
        f"You are a careful {sport} betting analyst. Today is {datetime.now(LOCAL_TZ):%B %d, %Y}.\n"
        "Below are picks from a betting app with the app's full read on each: 'app_chance' is the "
        "chance it ships (a stats model built on this season's game logs, a 10,000-run full-roster "
        "game simulation with tonight's lineups, and the no-vig market, blended and calibrated on "
        "graded results); 'books_chance' is the sharp-weighted no-vig consensus of the books; "
        "'model' and 'sim' are those two pieces alone; 'season_vs_line' and 'last10_vs_line' are the "
        "player's hit rate against tonight's line this season and over the last 10 games; "
        "'opp_defense_rank' is the opponent's rank allowing this stat (1 = toughest); "
        "'teammates_out' is who the app already knows is out; 'checks_failed' are the app's own "
        "checks the pick did not clear (a PLAY cleared every one); 'alerts' and 'line_move' are "
        "automatic flags.\n"
        "Do NOT re-derive or second-guess the stats, the model or the sim: they are already in the "
        "numbers. Your job is what they cannot know. Use Google Search for the last 48 hours: "
        "injury and practice reports, confirmed starting lineups / goalies / pitchers, minutes or "
        "role changes, beat-reporter news, lines that moved after news broke, rest and travel, "
        "weather. Say explicitly when a report contradicts what the app assumed (a starter it "
        "counts as in who is out or questionable, a teammate back that it still lists as out, a "
        "goalie change) because that is exactly what breaks the sim's lineup. If you cannot "
        "verify something, say so; never invent a stat or a report.\n"
        "For each pick: one line, 'Keep' / 'Caution' / 'Drop', then the reason in one sentence, "
        "news first. Then: (1) the ONE bet you would take tonight and why, (2) for the parlay "
        "legs, which single leg you would swap out if any and for what, (3) any line that looks "
        "stale after news. Estimates, not guarantees. Concise markdown.\n\n"
        + pick_txt + parlay_txt
        + f"VALUE PICKS: {slim(value)}\n\nMOST LIKELY PICKS: {slim(likely)}\n\n"
        f"GAME CONTEXT: {ctx_text}\n\nINJURIES: {inj[:80]}\n\n"
        f"RECENT HEADLINES: {[h['headline'] + ' - ' + h['summary'] for h in headlines[:15]]}"
    )
    return gemini(prompt)


_GEMINI_MODELS = None


def gemini_models(client):
    """Model names to try, best first. Google renames and retires Gemini models often, so instead of
    trusting fixed names we ask the API which models this key can use right now (cached per run)."""
    global _GEMINI_MODELS
    if _GEMINI_MODELS is None:
        found = []
        try:
            for mo in client.models.list():
                name = (mo.name or "").replace("models/", "")
                acts = mo.supported_actions or []
                if "generateContent" not in acts or "flash" not in name:
                    continue
                if any(x in name for x in ("preview", "exp", "tts", "image", "live", "audio", "thinking", "8b")):
                    continue
                ver = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
                found.append((-float(ver.group(1)) if ver else 0.0, "lite" in name, name.endswith("latest"), name))
        except Exception as _exc:
            log_fail("core", _exc)
            pass
        found.sort()
        _GEMINI_MODELS = [f[-1] for f in found]
    models = [os.environ.get("GEMINI_MODEL")] + _GEMINI_MODELS[:4] + [
        "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
    return [m for m in dict.fromkeys(models) if m]


def gemini(contents, system=None, search=True):
    """Ask Gemini. contents: a prompt string, or a chat as [(role 'user'|'model', text), ...].

    search=True (the default) tries Google Search grounding, then a plain call.
    search=False stays on the prompt and does not look anything up.
    """
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=GEMINI_KEY)
    if not isinstance(contents, str):
        contents = [types.Content(role=r, parts=[types.Part(text=t)]) for r, t in contents]
    search_cfg = types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())],
        system_instruction=system) if search else None
    plain = types.GenerateContentConfig(system_instruction=system) if system else None
    # Google retires model names now and then. Try the one you set (GEMINI_MODEL secret), then
    # the current ones, and move on whenever a model is gone. Search grounding first, then plain.
    # search=False never builds the search tool, so a prop chat cannot pull outside news.
    configs = (search_cfg, plain) if search else (
        plain if plain is not None else types.GenerateContentConfig(system_instruction=system),)
    err = None
    for m in gemini_models(client):
        for c in configs:
            try:
                resp = client.models.generate_content(model=m, contents=contents, **({"config": c} if c else {}))
                if resp.text:
                    return resp.text
            except Exception as e:
                err = e
                if "NOT_FOUND" in str(e) or "404" in str(e):
                    break  # this model is gone; try the next one
    if err:
        raise err
    return "I couldn't get an answer just now. Try asking again."


def parlay_brief(legs, summary):
    """Everything the app knows about each leg of the parlay, in plain text for the chat."""
    def pct(x):
        return f"{x:.1f}%" if isinstance(x, (int, float)) else "n/a"
    out = []
    for i, l in enumerate(legs, 1):
        pick = l["pick"][len(l["player/team"]):].strip() if l["pick"].startswith(l["player/team"]) else l["pick"]
        m, sm, f = l.get("model") or {}, l.get("sim") or {}, l.get("form") or {}
        bits = [f"Leg {i}: {l['player/team']} {pick} ({l['market']}) - {l['game']}, {l.get('time', '')}",
                f"  best price {l.get('best odds')} at {l.get('book')}; app's chance {pct(l.get('prob'))}; "
                f"market no-vig {pct(l.get('market_prob'))}; edge {l.get('edge_pp', 'n/a')} pts; EV {l.get('ev', 'n/a')}%; "
                f"verdict {l.get('lean') or l.get('verdict') or 'n/a'}"]
        if m:
            bits.append(f"  stats model {pct(m.get('prob'))}, projects {m.get('proj')}, {m.get('confidence', '')} confidence; "
                        "checks: " + "; ".join(f"{c['label']} {c['prob'] * 100:.0f}%" + (f" ({c['detail']})" if c.get('detail') else "")
                                               for c in m.get("checks", [])[:8] if c.get("prob") is not None))
        if sm:
            bits.append(f"  game sim: hits in {pct(sm.get('prob'))} of {sm.get('runs', 0):,} runs, median {sm.get('median')}")
        if l.get("proj") is not None:
            bits.append(f"  market projection {l['proj']}")
        rates = [f"{k.upper()} {v[1]}/{v[2]}" for k, v in f.items() if k in ("l10", "season", "h2h", "venue")
                 and isinstance(v, (list, tuple)) and len(v) == 3 and v[2]]
        if rates or l.get("recent"):
            bits.append("  hit rates: " + (", ".join(rates) or l.get("recent", "")))
        for w in f.get("without", []):
            bits.append(f"  without {w['name']} ({w['kind']}): {w['hits']}/{w['n']}, avg {w['avg']:.1f}")
        if l.get("gates"):
            bits.append("  gates: " + ", ".join(f"{g} {v[0]}" for g, v in l["gates"].items()))
        if l.get("alerts"):
            bits.append(f"  alerts: {l['alerts']}")
        if l.get("move"):
            bits.append(f"  line movement: {l['move']}")
        out.append("\n".join(bits))
    return "\n".join(out) + "\n\nPARLAY: " + summary


def parlay_chat(legs, summary, history, question, sport=""):
    """Answer a question about the legs in the parlay. history: [(role, text), ...] so far."""
    system = (
        f"You are a careful {sport} betting analyst inside the Better Bets AI app. Today is "
        f"{datetime.now(LOCAL_TZ):%A, %B %d, %Y}. The user built the parlay below and is asking about it. "
        "Use the app's numbers for each leg, and use Google Search for anything current: injury and "
        "practice reports, confirmed lineups and starters, minutes or role changes, line moves, and "
        "news from the last 48 hours. Say which facts come from a search and which from the app's data. "
        "Never invent stats; if you can't verify something, say so. Be direct and specific: name the "
        "weakest leg when asked, explain how same-game legs move together, and suggest a swap only "
        "from the user's own legs or the reasons given. These are estimates, not guarantees, and "
        "parlays multiply risk, so say so when it matters, without lecturing. Keep answers short and "
        "readable on a phone, using markdown. The legs may change between messages; always go by the "
        "current list.\n\nCURRENT PARLAY:\n" + parlay_brief(legs, summary))
    return gemini(list(history[-12:]) + [("user", question)], system=system)



# ---------- learning from the track record ----------
BLEND_W = {}       # per sport: how much of the stats model to mix into the market %, learned from results
MIN_BLEND_N = 120  # graded bets a sport needs in the training slice before its mix can move


# Snapshots saved in one batch share a taken_at, so paging needs a full tie-break or a page boundary
# can skip or repeat rows.
# Fetch newest-first so a cap drops the OLDEST snapshots, never the closing
# ones CLV/close-blend learning exists to read; reversed back to chrono.
SNAP_ORDER_DESC = ("taken_at.desc,event_id.desc,market.desc,selection.desc,"
                   "side.desc,point.desc,id.desc")


def _paged_snapshots(params, cap=20000, strict=False):
    rows = _paged("props_snapshots", {**params, "order": SNAP_ORDER_DESC},
                  cap=cap, strict=strict)
    rows.reverse()
    return rows


def _selects(select, cols):
    """True when a PostgREST select string asks for every one of cols."""
    if not isinstance(select, str):
        return False
    have = {c.strip() for c in select.split(",")}
    return all(c in have for c in cols)


def _pgrst_quote(v):
    """A value quoted for a PostgREST logical filter (keys hold '|', '.', spaces, apostrophes)."""
    v = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{v}"'


# How many graded rows the learners read, newest first. props_outcomes grows
# about 4,500 rows a day (Dec 24 2026), so these are rolling windows. The
# scheduled jobs, which price the boards, have the memory for the long one:
# a fit on 100,000 rows peaks near 880 MB, over what the app's server allows.
GRADED_WINDOW = 100000
# The app shares about 1 GB with every open page. On Dec 29 2026 it died in the middle of
# reading a full 60,000-row window while a board was loading; the table had only just grown
# big enough to fill it. The jobs, which price the saved boards, keep the long window.
GRADED_WINDOW_APP = 30000
# Past that, only the sports the biggest one crowded out. The window counts lines,
# and an NBA game brings about 300 of them (alternate lines) against 54 for an NHL
# game, so a window filled mostly by NBA reached back only about three weeks and
# NFL (a slate a week) could never build up the games its learners ask for.
GRADED_OLDER = 40000
GRADED_OLDER_APP = 6000


def graded_window():
    return GRADED_WINDOW if in_scheduled_job() else GRADED_WINDOW_APP


def graded_older():
    return GRADED_OLDER if in_scheduled_job() else GRADED_OLDER_APP


def _older_small_sports(rows, params, cap, slim, quiet_400=False):
    """Graded rows older than a full window, for every sport but the one that filled it."""
    if len(rows) < cap or "commence_time" in params or "sport" in params:
        return []
    n = defaultdict(int)
    for r in rows:
        if r.get("sport"):
            n[r["sport"]] += 1
    oldest = rows[-1].get("commence_time")
    if not n or not oldest:
        return []
    # lte: the window can end partway through games that start together.
    have = {r["pick_key"] for r in rows if r.get("commence_time") == oldest}
    more = _paged("props_outcomes", {**params, "sport": f"neq.{max(n, key=n.get)}",
                                     "commence_time": f"lte.{oldest}"},
                  cap=graded_older(), window=True, slim=slim, quiet_400=quiet_400,
                  quiet_statuses=(403, 404))
    return [r for r in more if r["pick_key"] not in have]


# Saved with every graded row for the record, read back by nothing. Left out of
# the copies held in memory (the database keeps them). A learner that starts
# reading one must take it off this list; tests/test_graded_window.py checks.
_UNREAD_META = frozenset((
    "_meta_officials", "_meta_quote_at", "_meta_best_quote_at", "_meta_second_gap_pp",
    "_meta_spread_pp", "_meta_move_velocity_pp_hr", "_meta_ev", "_meta_books",
    "_meta_sharp_books", "_meta_books_clear", "_meta_books_need", "_meta_pair_shrunk",
    "_meta_p_pre_move", "_meta_kalshi_fair", "_meta_cal_key"))


def _slim_graded(rows):
    """Graded rows with _UNREAD_META dropped and equal text shared. A row took
    about 6 KB of memory, mostly repeated words, so 45,000 of them filled over
    250 MB of a server that starts shedding its caches at 800."""
    same = sys.intern

    def text(v):
        return same(v) if type(v) is str else v
    out = []
    for r in rows:
        if not isinstance(r, dict):
            out.append(r)
            continue
        r = {k: text(v) for k, v in r.items()}
        bp = r.get("book_probs")
        if isinstance(bp, dict):
            bp = {k: text(v) for k, v in bp.items() if k not in _UNREAD_META}
            for k in ("_meta_mates_out_keys", "_meta_opp_out_keys"):
                if isinstance(bp.get(k), list):
                    bp[k] = [text(v) for v in bp[k]]
            r["book_probs"] = bp
        out.append(r)
    return out


PAGE_TRIES = (1000, 500, 250)  # rows asked for on each try of one page
PAGE_RETRY_S = 1.0


def _passing_db_error(exc):
    """True for a failure that usually clears by itself: a 5xx (Postgres
    cancelled a slow read) or no answer at all."""
    if isinstance(exc, (requests.Timeout, requests.ConnectionError)):
        return True
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return isinstance(status, int) and status >= 500


def _read_page(table, page):
    """(rows, page size asked for). A slow read is asked again in smaller
    pieces: one timed-out page used to end the whole read, so learning ran on
    part of the graded results (Dec 24 2026: the sim's fit lost the oldest
    4,000 of 44,000 rows)."""
    for i, size in enumerate(PAGE_TRIES):
        try:
            got = sb("GET", table, params={**page, "limit": str(size)}) or []
            pull_progress.page_read()
            return got, size
        except Exception as exc:
            if i + 1 == len(PAGE_TRIES) or not _passing_db_error(exc):
                raise
            time.sleep(PAGE_RETRY_S * (i + 1))


def _paged(table, params, cap=20000, quiet_400=False, strict=False, quiet_statuses=(),
           window=False, slim=None):
    """Read every row, 1000 at a time. Supabase hands back at most 1000 rows per request whatever
    limit is asked for, so a single read with a big limit silently loses the rest.
    quiet_400: a 400 (a column this database doesn't have yet) is expected, so it isn't logged as a
    failure; the caller tries again without that column. strict: raise on a failed page instead of
    returning the rows read so far, for callers where half the rows would give a wrong answer.
    window: the caller wants only the newest `cap` rows, so reaching it is normal, not a failure.
    slim: applied to each page as it arrives, so the full-size rows are never all held at once."""
    out, seen_ids = [], set()
    # Keyset paging for the graded-rows order: each page starts after the
    # last row of the one before, instead of making the database sort and
    # skip every earlier row. On props_outcomes (25k rows, Dec 20 2026) a
    # page 24 deep took 2,148 ms with an offset and 13 ms this way.
    keyset = (params.get("order") == "commence_time.desc,pick_key.asc" and "or" not in params
              and _selects(params.get("select"), ("commence_time", "pick_key")))
    read = 0  # rows the database has sent, before repeats are dropped
    while len(out) < cap:
        page = {**params, "limit": "1000", "offset": str(read)}
        if keyset and out:
            last = out[-1] if isinstance(out[-1], dict) else {}
            ct, pk = last.get("commence_time"), last.get("pick_key")
            if ct is None or pk is None:
                keyset = False   # a row without a time: offset paging from here, as before
            else:
                page.pop("offset")
                # The "or" alone can't use the time index, so each page re-read every newer
                # row first: 133 ms a page at 46,000 rows deep, 10 ms with this bound (Dec 31 2026).
                page["commence_time"] = [x for x in (params.get("commence_time"), f"lte.{ct}") if x]
                page["or"] = (f"(commence_time.lt.{_pgrst_quote(ct)},"
                              f"and(commence_time.eq.{_pgrst_quote(ct)},pick_key.gt.{_pgrst_quote(pk)}))")
        try:
            got, size = _read_page(table, page)
        except Exception as _exc:
            if "or" in page:
                # The keyset filter itself was refused: never stop at a partial
                # read because of it. Finish with offset paging, as before.
                keyset = False
                log_fail(f"read {table} (keyset paging, using offsets)", _exc, level="debug")
                continue
            if strict:
                raise
            status = getattr(getattr(_exc, "response", None), "status_code", None)
            if not ((quiet_400 and status == 400) or status in quiet_statuses):
                log_fail(f"read {table}", _exc)
            break
        if not isinstance(got, list):
            break
        full_page = len(got) >= size
        read += len(got)
        if slim is not None:
            got = slim(got)
        for r in got:
            # Offset paging under concurrent inserts shifts rows across
            # page boundaries; the same id twice would double-count.
            if isinstance(r, dict) and r.get("id") is not None \
                    and r.get("id") in seen_ids:
                continue
            out.append(r)
            if isinstance(r, dict):
                seen_ids.add(r.get("id"))
        if not full_page:
            break
    if len(out) >= cap and not window:
        # A full last page at the cap means rows may have been left behind.
        # That truncation must be visible, not silent: learning/grading on a
        # quietly-clipped record is how stale samples pass as current ones.
        log_fail(f"read {table} cap",
                 RuntimeError(f"hit the {cap}-row cap ({len(out)} rows read); "
                              "older rows may be truncated"))
    return out


def graded_rows(select, extra=None, optional=()):
    """Every graded bet: the whole-board outcomes (props_outcomes, graded after each game) plus any of your
    picks that aren't on a saved board. One row per bet, newest first.

    optional: columns props_picks may not have yet (older databases). If that read comes back
    empty with them, it is tried again without them, so your saved picks still count."""
    if not SB_ON:
        return []
    full = ",".join(["pick_key", select, *optional])
    if not _selects(full, ("commence_time",)):
        full += ",commence_time"   # needed for keyset paging (see _paged)
    params = {"select": full, "result": "in.(win,loss)", "order": "commence_time.desc,pick_key.asc", **(extra or {})}
    # props_outcomes is RLS-locked like the watchlist: with an anon key (or
    # before its setup SQL) it 403/404s while props_picks reads fine. That
    # must degrade to picks-only, not log a failure on every rerun.
    # The newest graded_window() rows on purpose: a full window is not a failed
    # read, so it must not raise the "prices may be out of date" banner.
    win = {"cap": graded_window(), "window": True, "slim": _slim_graded}
    rows = _paged("props_outcomes", params, quiet_400=bool(optional),
                  quiet_statuses=(403, 404), **win)
    if not rows and optional:
        rows = _paged("props_outcomes", {**params, "select": "pick_key," + select},
                      quiet_statuses=(403, 404), **win)
    rows += _older_small_sports(rows, params, win["cap"], _slim_graded, bool(optional))
    have = {r["pick_key"] for r in rows}
    mine = _paged("props_picks", params, quiet_400=bool(optional), **win)
    if not mine and optional:
        mine = _paged("props_picks", {**params, "select": "pick_key," + select}, **win)
    rows += [r for r in mine if r["pick_key"] not in have]
    # Rows saved with the books but no market anchor (null market_prob):
    # rebuild the anchor from book_probs so the learners, which all need a
    # market number, keep them instead of skipping them.
    if "market_prob" in full and "book_probs" in full:
        bad = 0
        for r in rows:
            if not isinstance(r, dict):
                continue
            if _finite_prob(r.get("market_prob")) is None:
                c = learn_mod.consensus_from_books(r.get("book_probs"))
                if c is not None:
                    r["market_prob"] = round(c, 4)
                    r["market_prob_rebuilt"] = True
            # Scale-corrupted longshots (a 0.7% board prob read as 70% before
            # _pct_prob existed): every book under 2% while the shipped chance
            # is 10x the best book. 7 NCAAB moneylines; each would train the
            # calibrators as "a 50% chance that lost". Dropped from the sample.
            top = learn_mod.best_book_prob(r.get("book_probs"))
            pv = _finite_prob(r.get("prob"))
            if top is not None and top < 0.02 and pv is not None and pv > 10 * top:
                r["corrupt_scale"] = True
                bad += 1
        if bad:
            rows = [r for r in rows if not (isinstance(r, dict) and r.get("corrupt_scale"))]
    # Global time sort (newest first). Outcomes and picks were each sorted,
    # but interleaving them unsorted corrupted every oldest-first refit.
    def _when(r):
        try:
            return ts(r.get("commence_time"))
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)
    rows.sort(key=lambda r: (_when(r), str(r.get("pick_key") or "")), reverse=True)
    return rows


@cache(3600, max_entries=2, max_bytes=12*1024*1024)
def tier_picks():
    """Graded PLAY and HIGH picks (verdict, result, prob only) for the
    record line above Highlighted bets. A few hundred small rows."""
    if not SB_ON:
        return []
    try:
        return _paged("props_picks", {"select": "verdict,result,prob,sport,market,side,price",
                                      "verdict": "in.(PLAY,HIGH)", "result": "in.(win,loss)",
                                      "order": "commence_time.desc,pick_key.asc"}, cap=20000)
    except Exception as _exc:
        log_fail("core", _exc)
        return []


@cache(21600, max_entries=2, max_bytes=12*1024*1024)
def _graded_picks():
    return graded_rows("sport,prob,result,book_probs,model_prob,model_checks,"
                       "event_id,commence_time,market,selection,side,point,price,verdict",
                       optional=("market_prob", "board_pulled_at", "sim_prob", "book"))


@cache(3600, max_entries=1, max_bytes=4*1024*1024)
def rush_under_rows():
    """Graded NFL rushing yards Unders at his books since rush_under.START. Raises on a failed read."""
    mine = my_books()
    titles = ",".join(f'"{b}"' for b, k in price_first.BOOKS.items() if not mine or k in mine)
    if not SB_ON or not titles:
        return []
    return _paged("props_outcomes", {
        "select": "pick_key,event_id,commence_time,market,selection,side,point,price,book,market_prob,result",
        "sport": "eq.NFL", "market": "eq.Rush Yds", "side": "eq.Under", "book": f"in.({titles})",
        "commence_time": f"gte.{rush_under.START}", "order": "commence_time.desc,pick_key.asc"}, strict=True)


@cache(3600, max_entries=1, max_bytes=4*1024*1024)
def price_first_rows():
    """Graded lines stamped by the price-first paper test, every sport. Raises
    on a failed read: half the record would show a wrong result."""
    if not SB_ON:
        return []
    # A week at a time, plain columns before the JSON one: the stamp sits in
    # book_probs, and one scan of every row took 3.7 s at 45,000 rows.
    out, at, now = [], ts(price_first.START), datetime.now(timezone.utc)
    mine = my_books()  # a record at books he can't bet at says nothing about his bets
    titles = ",".join(f'"{b}"' for b, k in price_first.BOOKS.items() if not mine or k in mine)
    if not titles:
        return []
    while at < now:
        end = at + timedelta(days=7)
        out += _paged("props_outcomes", {
            "select": "pick_key,sport,event_id,game,commence_time,market,selection,side,point,price,book,"
                      f"result,ev_price:book_probs->{price_first.STAMP_EV}",
            "and": f"(commence_time.gte.{_pgrst_quote(at.isoformat())},"
                   f"commence_time.lt.{_pgrst_quote(end.isoformat())},"
                   f"price.gte.{-price_first.MAX_PRICE},price.lte.{price_first.MAX_PRICE},book.in.({titles}))",
            f"book_probs->>{price_first.STAMP}": f"eq.{price_first.RULE}",
            "order": "commence_time.desc,pick_key.asc"}, strict=True)
        at = end
    return out


@cache(3600, max_entries=2, max_bytes=12*1024*1024)
def accuracy_rows():
    """Graded bets with the app's and the books' chances, for the nightly
    accuracy check. Never raises: the check is a view, not a gate."""
    try:
        return graded_rows("sport,prob,result,event_id,commence_time", optional=("market_prob",))
    except Exception as _exc:
        log_fail("core", _exc)
        return []


def validation_rows():
    """Whole-board graded outcomes for validation: every graded board row
    (props_outcomes) plus saved picks not on a board, deduped by pick_key
    via graded_rows. This is the unbiased sample -- validating only on
    PLAY/HIGH picks scores the selection, not the probability."""
    rows = graded_rows(
        "sport,market,side,prob,result,book_probs,model_prob,model_checks,verdict,"
        "event_id,commence_time,selection,point,price",
        optional=("market_prob", "board_pulled_at", "ev", "sim_prob"))
    # Boundary rename: DB prob is a fraction, board prob is a percent, and
    # a bare value can't say which. prob_db is read as a fraction by
    # pricing.canonical_prob unconditionally, so validation/backtest/
    # signals never magnitude-guess a graded row.
    for r in rows:
        if "prob" in r:
            r["prob_db"] = r.pop("prob")
    return rows


LINE_HIST_EVENTS = 400  # most recent graded games whose line history learning reads
LINE_HIST_ROWS = 60000  # per 40 games (a batch held 19,000 rows on Dec 24 2026; the busiest game, 1,522)


@cache(21600, max_entries=4, max_bytes=8*1024*1024)
def _line_history(events):
    """{(event_id, market, selection, side, point): [(taken_at, fair chance), ...]}
    from snapshots before each game, oldest first. Timed tuples let closing
    logic enforce a real close (<=90m before start) instead of any last look.
    Kalshi rows are left out (their fair_prob is an ask, not a consensus)."""
    if not SB_ON or not events:
        return {}
    start = dict(events)
    ids = sorted(start)
    num = lambda x: None if x is None else float(x)
    hist = defaultdict(list)
    for i in range(0, len(ids), 40):
        snaps = _paged_snapshots({
            "select": "event_id,market,selection,side,point,fair_prob,taken_at",
            "event_id": f"in.({','.join(ids[i:i + 40])})"}, cap=LINE_HIST_ROWS)
        for s_ in snaps:
            if (s_.get("selection") or "").startswith("Kalshi|") or s_.get("fair_prob") is None:
                continue
            c = start.get(s_["event_id"])
            if c and ts(s_["taken_at"]) >= ts(c):
                continue
            hist[(s_["event_id"], s_["market"], s_["selection"], s_["side"], num(s_["point"]))].append(
                (sys.intern(str(s_["taken_at"])), float(s_["fair_prob"])))   # one pull stamps many lines
        del snaps
    return dict(hist)


def _hist_key(p):
    if not isinstance(p, dict):
        return (None, None, None, None, None)
    return (p.get("event_id"), p.get("market"), p.get("selection"),
            p.get("side"), _num(p.get("point")))


def _hist_vals(h):
    """Fair chances from timed tuples or legacy float history. Corrupt
    values (NaN, percent-scale 55) are dropped, not averaged in."""
    out = []
    for x in h or []:
        v = _num(x[1]) if isinstance(x, (tuple, list)) and len(x) > 1 \
            else _num(x) if not isinstance(x, (tuple, list, dict)) else None
        if v is not None and 0 < v < 1:
            out.append(v)
    return out


def _collapse_snaps(h):
    """Drop duplicate snapshots (same taken_at + value), keep order."""
    out, seen = [], set()
    for x in h or []:
        if isinstance(x, (tuple, list)):
            if len(x) < 2:
                continue
            key = (str(x[0]), _num(x[1]))
        elif isinstance(x, dict):
            key = (str(x.get("taken_at")), _num(x.get("fair_prob")),
                   _num(x.get("best_price")))
        else:
            key = ("legacy", _num(x))
        if key in seen:
            continue
        seen.add(key)
        out.append(x)
    return out


def _close_info(h, commence=None, max_age_min=90):
    """(closing fair chance, age_min or None) or (None, None).

    A SINGLE timed look inside max_age_min of commence counts as a close:
    one pre-game snapshot 30m before tip is real closing evidence, and
    requiring a second look threw away exactly the games the closing-tier
    pull captured once. Legacy float history (no timestamps, old
    tests/saved data) keeps the >=2 rule — without a time we cannot prove
    the look was near the close. Duplicate snapshots collapse first.
    Corrupt values (NaN, percent-scale 55) never qualify as a close."""
    h = _collapse_snaps(h)
    if not h:
        return None, None
    max_age = _num(max_age_min)
    max_age = max_age if max_age is not None and max_age >= 0 else 90
    timed = []
    for x in h:
        if isinstance(x, (tuple, list)) and len(x) >= 2:
            v = _num(x[1])
            if v is not None and 0 < v < 1:
                timed.append((x[0], v))
    if timed:
        if not commence:
            return (timed[-1][1], None) if len(timed) >= 2 else (None, None)
        best = None
        for taken, val in timed:
            try:
                age = (ts(commence) - ts(taken)).total_seconds() / 60.0
            except Exception:
                continue
            if 0 <= age <= max_age and (best is None or age < best[1]):
                best = (val, age)
        return best if best else (None, None)
    vals = _hist_vals(h)
    return (vals[-1], None) if len(vals) >= 2 else (None, None)


def _close_value(h, commence=None, max_age_min=90):
    """Last fair chance that qualifies as a close, or None (see _close_info)."""
    return _close_info(h, commence, max_age_min)[0]


def closing_probs(rows, hist):
    """{pick_key: closing fair chance} for rows with a qualifying close."""
    return {k: v for k, (v, _age) in closing_info(rows, hist).items()}


def attach_closes(rows):
    """Stamp close_prob/close_age_min onto graded rows in place from line
    history (most recent LINE_HIST_EVENTS games). Returns how many rows
    got a qualifying close. Never raises: CLV is diagnostic, and a failed
    history read must not take down Record/backtest."""
    try:
        starts = {}
        for r in rows or []:
            if isinstance(r, dict) and r.get("event_id") \
                    and r.get("commence_time"):
                starts[r["event_id"]] = r["commence_time"]
        # Sort by instant, not spelling: mixed offsets misorder as text.
        recent = sorted(starts.items(),
                        key=lambda kv: pricing.time_key(kv[1]))[-LINE_HIST_EVENTS:]
        info = closing_info(rows, _line_history(tuple(recent)))
        n = 0
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            got = info.get(r.get("pick_key"))
            if got:
                r["close_prob"], r["close_age_min"] = got
                n += 1
        return n
    except Exception as _exc:
        log_fail("attach closes", _exc)
        return 0


CLOSE_SOURCES = {"same line": 0, "other side": 0, "moved line": 0, "none": 0}
_OPPOSITE = {"Over": "Under", "Under": "Over", "Yes": "No", "No": "Yes"}
MOVED_PAIR_MIN = 45  # two lines' looks this close in time share one market state


def _moved_tolerance(point):
    pt = abs(_num(point) or 0.0)
    return max(1.0, 0.15 * pt)


def _close_from_neighbors(p, hist, commence, index=None):
    """(closing fair chance, age, source) when the pick's own line has no close.

    Dec 17 2026: NBA plays had a closing look at their game 129 of 204 times
    but at their own line only 43, because the line had moved. Two honest
    stand-ins, tried in order:
      other side  -- the same line's other side closed: fair chances are
                     no-vig, so this side's close is 1 minus that one.
      moved line  -- a nearby line of the same bet closed. Earlier, both
                     lines were priced in looks within MOVED_PAIR_MIN of each
                     other; the gap between them then is added to the
                     nearby line's close.
    Over/Under and Yes/No only (a team side's other side is another team)."""
    eid, mk, sel, side, pt = _hist_key(p)
    if not eid or side not in _OPPOSITE:
        return None, None, None
    other = hist.get((eid, mk, sel, _OPPOSITE[side], pt))
    v, age = _close_info(other, commence)
    if v is not None:
        return round(1.0 - v, 4), age, "other side"
    if pt is None:
        return None, None, None
    own = [(x[0], _num(x[1])) for x in _collapse_snaps(hist.get(_hist_key(p)))
           if isinstance(x, (tuple, list)) and len(x) >= 2]
    own = [(t, v_) for t, v_ in own if v_ is not None and 0 < v_ < 1]
    if not own:
        return None, None, None
    tol = _moved_tolerance(pt)
    best = None
    if index is None:
        index = _neighbor_index(hist)
    for key, h in index.get((eid, mk, sel, side), ()):
        if key[4] is None or key[4] == pt:
            continue
        if abs(key[4] - pt) > tol:
            continue
        cv, cage = _close_info(h, commence)
        if cv is None:
            continue
        # Same-moment spread between the two lines, from looks taken together.
        shift = None
        for t_o, v_o in own:
            for x in _collapse_snaps(h):
                if not (isinstance(x, (tuple, list)) and len(x) >= 2):
                    continue
                v_n = _num(x[1])
                if v_n is None or not 0 < v_n < 1:
                    continue
                try:
                    gap_min = abs((ts(t_o) - ts(x[0])).total_seconds()) / 60.0
                except Exception:
                    continue
                if gap_min <= MOVED_PAIR_MIN and (shift is None or gap_min < shift[1]):
                    shift = (v_o - v_n, gap_min)
        if shift is None:
            continue
        dist = abs(key[4] - pt)
        if best is None or dist < best[0]:
            best = (dist, min(0.99, max(0.01, cv + shift[0])), cage)
    if best is None:
        return None, None, None
    return round(best[1], 4), best[2], "moved line"


def _neighbor_index(hist):
    """{(event, market, selection, side): [(key, history), ...]}"""
    idx = defaultdict(list)
    for key, h in (hist or {}).items():
        if isinstance(key, tuple) and len(key) == 5:
            idx[key[:4]].append((key, h))
    return idx


def closing_info(rows, hist):
    """{pick_key: (closing fair chance, age_min)} — age feeds CLV buckets.
    When the pick's own line never closed, the other side or a nearby moved
    line stands in (_close_from_neighbors); CLOSE_SOURCES counts which."""
    out = {}
    hist = hist if isinstance(hist, dict) else {}
    for k in CLOSE_SOURCES:
        CLOSE_SOURCES[k] = 0
    index = None
    for p in rows or []:
        if not isinstance(p, dict):
            continue
        v, age = _close_info(hist.get(_hist_key(p)), p.get("commence_time"))
        src = "same line" if v is not None else None
        if v is None:
            try:
                if index is None:
                    index = _neighbor_index(hist)
                v, age, src = _close_from_neighbors(p, hist, p.get("commence_time"), index)
            except Exception as _exc:
                log_fail("close stand-in", _exc, optional=True)
                v, age, src = None, None, None
        CLOSE_SOURCES[src or "none"] += 1
        if v is not None and p.get("pick_key"):
            out[p["pick_key"]] = (v, age)
    return out


def momentum_samples(hist, order):
    """(early move, later move) per line with 3+ looks before the game, in game order."""
    return momentum_samples_grouped(hist, order)[0]


def momentum_samples_grouped(hist, order):
    """(samples, event groups, weights) for learn.fit_momentum.

    Every line in one game moves on the same news, so the fit splits by
    event (no game straddles train/holdout) and each game counts once
    however many of its lines had 3+ looks."""
    by_game = defaultdict(list)
    for key, h in hist.items():
        vals = _hist_vals(h)
        if len(vals) >= 3:
            by_game[key[0]].append(vals)
    samples, groups, weights = [], [], []
    for eid in order:
        lines = by_game.get(eid, [])
        for h in lines:
            mid = h[len(h) // 2]
            samples.append((mid - h[0], h[-1] - mid))
            groups.append(eid)
            weights.append(1.0 / len(lines))
    return samples, groups, weights


# Kinds of same-game link that graded board rows can be sorted into without knowing a
# player's team (the board's graded rows don't store it).
CORR_FIT_KINDS = ("team_sides", "team_totals", "total_and_side", "game_total_player",
                  "player_related", "player_other")
MAX_PAIRS_PER_GAME = 300
MAX_CORR_PAIRS = 20000  # newest pairs per kind that the fit reads (keeps learn() quick)


def corr_pairs(oldest):
    """{kind: [(p1, p2, starting rho, both won)]} from graded rows of the same game, oldest first.
    Two bets on the same market are skipped (alt lines and opposite sides are not parlay links)."""
    return {kind: pairs for kind, (pairs, _g, _w) in corr_pairs_grouped(oldest).items()}


def corr_pairs_grouped(oldest):
    """{kind: (pairs, event groups, weights)} for learn.fit_corr_scale.

    Pairs from one game share legs and outcomes: the fit splits by event
    and each game counts once per kind, however many pairs it produced
    (up to MAX_PAIRS_PER_GAME), instead of one busy game outweighing
    hundreds of quiet ones."""
    by_game = defaultdict(list)
    order = []
    for p in oldest:
        if p.get("result") not in ("win", "loss") or p.get("prob") is None or not p.get("event_id"):
            continue
        if p["event_id"] not in by_game:
            order.append(p["event_id"])
        by_game[p["event_id"]].append(p)
    out = defaultdict(list)
    for eid in order:
        legs, n = by_game[eid], 0
        for i in range(len(legs)):
            for j in range(i + 1, len(legs)):
                a, b = legs[i], legs[j]
                if a["market"] == b["market"] or n >= MAX_PAIRS_PER_GAME:
                    continue
                if a.get("prob") is None or b.get("prob") is None:
                    continue  # a bet you added at your own line: no app chance to pair
                rho, kind = leg_corr_kind(a, b)
                if not rho or kind not in CORR_FIT_KINDS:
                    continue
                pa, pb = float(a["prob"]), float(b["prob"])
                pa, pb = (pa / 100 if pa > 1 else pa), (pb / 100 if pb > 1 else pb)
                out[kind].append(((pa, pb, rho, 1.0 if a["result"] == b["result"] == "win" else 0.0), eid))
                n += 1
    grouped = {}
    for kind, items in out.items():
        per_game = defaultdict(int)
        for _pair, eid in items:
            per_game[eid] += 1
        grouped[kind] = ([pair for pair, _eid in items],
                         [eid for _pair, eid in items],
                         [1.0 / per_game[eid] for _pair, eid in items])
    return grouped


LEARN_REPORT = {"close": {}, "corr": {}, "momentum": {}, "skew": {}, "trials": {}, "clv": {}, "sim_cal": {},
                "refit": {"note": "learn() refits on every process_game() call from globally "
                                   "time-sorted graded rows (newest first; fits read oldest first). "
                                   "Graded picks/line history are cached 6h; other fits rerun."}}
# Per (sport, market): EV points added to the bar when that market's plays keep losing to the
# closing line (learn.market_clv). Empty until a market has enough plays to show it.
EV_BUMP = {}
FLAGGED_RECORD = {}  # how lines shown as value have paid at his books (learn.flagged_record)
PLAY_BUMP = {}  # sport -> extra EV points while its newest PLAYs lose to the books (learn.fit_play_check)


def _ev_bar(r):
    """(extra EV points a play needs, plain note) for this row: the market's
    closing-line bump plus its sport's PLAY results bump. Never negative."""
    sport, market = r.get("sport") or "", r.get("market")
    clv_b = _num(EV_BUMP.get((sport, market), 0.0))
    clv_b = clv_b if clv_b is not None and clv_b > 0 else 0.0
    play_b = _num(PLAY_BUMP.get(sport, 0.0))
    play_b = play_b if play_b is not None and play_b > 0 else 0.0
    bar = ""
    if clv_b:
        sc = MARKET_CLV.get((sport, market)) or {}
        bar += (f" · bar raised +{clv_b:g}%: your {market} plays averaged {sc.get('clv', 0):+.1f} pts "
                f"vs the closing line over {sc.get('n', 0)}")
    if play_b:
        pc = (learn_mod.STATE.get("play_check") or {}).get(sport) or {}
        bar += (f" · bar raised +{play_b:g}%: {sport} PLAYs won {pc.get('wins', 0)} of {pc.get('n', 0)} "
                f"lately, where the books expected {pc.get('expected', 0):.1f}")
    return round(clv_b + play_b, 2), bar
MARKET_CLV = {}


_BLEND_MEMO = {"t": 0.0, "with_close": False}
_BLEND_LOCK = threading.Lock()
BLEND_TTL = 900


def _fit_market_blend(rows, close=None, force=False):
    """Replace the 0.8 line-weight only when a held-out slice of graded bets says so.

    rows: the graded rows learn() already holds, newest first. Without them (or
    when they lack the sim columns, on an older database) they are read here.
    learn() used to pass its rows and have them ignored, so every relearn
    downloaded the whole graded history twice.
    """
        # Sidebar calls this on every Streamlit rerun just to print blend_line;
    # refitting (and re-reading graded rows) each tap is pure waste. A
    # no-close call reuses any fresh fit; a with-close call only reuses a
    # fresh with-close fit, so learn()'s richer fit is never masked.
    with _BLEND_LOCK:
        fresh = time.time() - _BLEND_MEMO["t"] < BLEND_TTL
        if fresh and not force and (_BLEND_MEMO["with_close"] or not close):
            return
        _BLEND_MEMO["t"] = time.time()
        _BLEND_MEMO["with_close"] = bool(close)
    try:
        held = [r for r in rows or [] if isinstance(r, dict) and not r.get("market_prob_rebuilt")]
        if any(r.get("sim_prob") is not None and r.get("market_prob") is not None for r in held):
            rows = held
        else:
            rows = graded_rows("sport,market,result,event_id,selection,side",
                               optional=("market_prob", "sim_prob"))
        close = close or {}
    except Exception as exc:
        log_fail("market blend", exc)
        _BLEND_MEMO["t"] = 0.0  # failed fit must not memo-block the retry
        learn_mod.LAST_BLEND = {"ran": False, "adopted": [], "waiting": [], "kept": []}
        return
    by = defaultdict(list)
    for p in rows or []:
        mkt, sim_p = p.get("market_prob"), p.get("sim_prob")
        if mkt is None or sim_p is None or p.get("result") not in ("win", "loss", "hit"):
            continue
        mkt, sim_p = float(mkt), float(sim_p)
        if mkt > 1:
            mkt /= 100.0
        if sim_p > 1:
            sim_p /= 100.0
        hit = 1.0 if p["result"] in ("win", "hit") else 0.0
        by[(p.get("sport") or "", p.get("market") or "*")].append(
            ((mkt, sim_p, hit, close.get(p.get("pick_key"))), p))
    report = {"ran": True, "adopted": [], "waiting": [], "kept": []}
    for key, pairs in by.items():
        pairs = pairs[::-1]  # graded_rows is newest first; the held-out slice must be the newest
        quads = [q for q, _ in pairs]
        gw = learn_mod.group_weights([r for _, r in pairs])  # one game's lines count once
        groups = [r.get("event_id") or None for _, r in pairs]
        w, info = learn_mod.pick_blend_close(quads, weights=gw, groups=groups)
        if w is None and "need" in (info.get("reason") or ""):
            w, info = learn_mod.pick_blend([q[:3] for q in quads], weights=gw, groups=groups)
        n = info.get("n") or len(quads)
        if w is not None:
            __import__('bsim.engine', fromlist=['BLEND']).BLEND[key] = w
            report["adopted"].append((key[0], key[1], w, n))
        elif "need" in (info.get("reason") or ""):
            report["waiting"].append(key)
        else:
            report["kept"].append(key)
    learn_mod.LAST_BLEND = report


_BLEND_BG = {"running": False}


def fit_market_blend_soon(spawn=None, wait_s=3):
    """The app's relearn, off the page. Since Dec 25 2026 this runs the whole
    learn(), not only the blend: the first game opened after a server start (or
    after new grades) used to sit through about 40 seconds of downloading and
    refitting before its odds were even priced.
    The sidebar's refit was the first part moved here. It reads every graded row (~50 pages
    of 1,000 by Dec 24 2026), and the whole app used to wait for that when a
    server started and every 15 minutes after, to print one line of text.
    Pulls still refit on their own through learn(). True when one started.
    wait_s lets the page that asked finish drawing first."""
    with _BLEND_LOCK:
        if _BLEND_BG["running"] or time.time() - _BLEND_MEMO["t"] < BLEND_TTL:
            return False
        _BLEND_BG["running"] = True

    def work():
        try:
            time.sleep(wait_s)
            rss = rss_mb()
            if rss is not None and rss >= memory_thresholds()[0]:
                return              # no room for the graded history now; a pull still learns on its own
            learn()                 # fits the blend too; nothing to do when no game was graded since
            with _BLEND_LOCK:
                _BLEND_MEMO["t"] = time.time()
        except Exception as _exc:
            log_fail("market blend", _exc)
        finally:
            _BLEND_BG["running"] = False
    if spawn is None:
        threading.Thread(target=work, name="blend-fit", daemon=True).start()
    else:
        spawn(work)
    return True


_LEARN_MEMO = {"t": 0.0, "n": 0}
# A refit costs ~50 s of CPU and ~150 MB on a month of graded props (Dec 20
# 2026 measurement), and it blocked whichever page triggered it every
# LEARN_TTL. Graded data only changes when a grading run lands, so past the
# TTL the app first asks whether anything was graded since the last fit
# (two one-row reads) and refits only if so, or once LEARN_MAX_SKIP passes.
LEARN_MAX_SKIP = 6 * 3600


def _graded_fingerprint():
    """Latest graded_at in props_outcomes and props_picks, or None when it can't be read."""
    if not SB_ON:
        return None
    out = []
    try:
        for table in ("props_outcomes", "props_picks"):
            got = sb("GET", table, params={"select": "graded_at", "graded_at": "not.is.null",
                                           "order": "graded_at.desc", "limit": "1"}) or []
            out.append(got[0].get("graded_at") if got and isinstance(got[0], dict) else None)
    except Exception:
        return None
    return tuple(out)
_LEARN_LOCK = threading.RLock()
LEARN_TTL = 900


def learn(force=False):
    """Memoized learn(): process_game calls this per game and the sidebar
    per rerun, but graded data changes at most when games finish. Refit at
    most every LEARN_TTL seconds unless force=True (explicit retrain after
    a backfill). Lock keeps concurrent Streamlit sessions from refitting
    on top of each other / reading half-cleared weight dicts."""
    with _LEARN_LOCK:
        now = time.time()
        if not force and _LEARN_MEMO["t"] and now - _LEARN_MEMO["t"] < LEARN_TTL:
            return _LEARN_MEMO["n"]
        if not force and not in_scheduled_job():
            # The app reads what the last job learned instead of learning again: about a second
            # and one small download, against minutes and tens of thousands of rows in memory.
            n = _restore_learned(now)
            if n is not None:
                _LEARN_MEMO.update(t=now, n=n, fit_t=now)
                return n
        # Read before fitting, so grades that land mid-fit still trigger the next one.
        fp = _graded_fingerprint()
        if (not force and _LEARN_MEMO["t"] and fp is not None and fp == _LEARN_MEMO.get("fp")
                and now - _LEARN_MEMO.get("fit_t", 0.0) < LEARN_MAX_SKIP):
            _LEARN_MEMO["t"] = now   # nothing new graded: keep what was learned
            return _LEARN_MEMO["n"]
        if force or (_LEARN_MEMO["t"] and fp is not None and fp != _LEARN_MEMO.get("fp")):
            # _graded_picks is kept 6 hours. Refitting on that copy after new games
            # were graded relearned the old rows, then marked the new ones as
            # learned, so they waited up to 6 more hours.
            getattr(_graded_picks, "clear", lambda: None)()
        # A refit clears and rebuilds the learned weights, so it waits for boards
        # being priced to finish. New ones wait for the lock (see _pricing).
        with _PRICING:
            _PRICING.wait_for(lambda: _PRICING_N[0] == 0, timeout=180)
        _t = time.time()
        with pull_progress.learning():
            n = _learn_impl()
        done = time.time()
        if in_scheduled_job():
            print(f"learned from graded rows in {done - _t:.0f}s", flush=True)
            _save_learned(n, fp)
        _LEARN_MEMO.update(t=done, n=n, fp=fp, fit_t=done)
        LEARN_REPORT["learned_by"] = {"where": "here", "rows": n}
        return n


_LEARNED_FROM = {"at": None, "n": 0}


def _save_learned(n, fp):
    """Scheduled jobs: save what this run learned, for the app (learned_state.py). Never raises."""
    try:
        import learned_state as ls
        meta = {"at": datetime.now(timezone.utc).isoformat(), "version": ls.code_version(),
                "n": int(n or 0), "fp": list(fp) if fp else None}
        blob = ls.pack(ls.capture(), meta)
        save_setting(ls.KEY, blob)
        _BIG_SETTINGS.pop(ls.KEY, None)          # the job has no use for its own copy
        save_setting(ls.META, json.dumps({**meta, "bytes": len(blob)}))
        print(f"saved what was learned for the app ({len(blob) // 1024} KB)", flush=True)
        return True
    except Exception as _exc:
        log_fail("save learned state", _exc)
        return False


def _restore_learned(now):
    """The app: load what the last scheduled job learned. Returns how many graded rows it
    learned from, or None when there is nothing this code can use: none saved, saved by other
    code, or more than a day old. Then the app learns for itself, as it always did."""
    try:
        import learned_state as ls
        raw = setting(ls.META)
        meta = json.loads(raw) if isinstance(raw, str) else raw
        version = ls.code_version()
        if not isinstance(meta, dict) or meta.get("version") != version:
            return None
        if not -600 <= now - datetime.fromisoformat(meta["at"]).timestamp() < ls.MAX_AGE_S:
            return None
        if _LEARNED_FROM["at"] == meta["at"]:
            return _LEARNED_FROM["n"]             # already loaded, and still the newest
        _BIG_SETTINGS.pop(ls.KEY, None)
        got = ls.unpack(setting(ls.KEY))
        _BIG_SETTINGS.pop(ls.KEY, None)           # don't keep the packed copy in memory
        if not got or got[0].get("version") != version:
            return None
        # Like a refit, this swaps the learned weights: wait for boards being priced to finish.
        with _PRICING:
            _PRICING.wait_for(lambda: _PRICING_N[0] == 0, timeout=180)
        if not ls.restore(got[1]):
            return None
    except Exception as _exc:
        log_fail("load learned state", _exc)
        return None
    n = int(got[0].get("n") or 0)
    _LEARNED_FROM.update(at=got[0].get("at"), n=n)
    # The two fits a learning run reads from their own saved settings, the same way it does.
    try:
        import sim_cal
        LEARN_REPORT["sim_cal"] = sim_cal.load_from_setting(setting)
    except Exception as _exc:
        log_fail("sim_cal load", _exc)
    try:
        import game_cal
        _how, _specs = game_cal.maybe_refit(sys.modules[__name__], allow_refit=False)
        LEARN_REPORT["game_cal"] = {"how": _how, "applied": dict(game_cal.APPLIED)}
    except Exception as _exc:
        log_fail("game cal", _exc)
    with _BLEND_LOCK:
        _BLEND_MEMO.update(t=time.time(), with_close=True)   # the blend came with it
    LEARN_REPORT["learned_by"] = {"where": "scheduled job", "at": got[0].get("at"), "rows": n}
    return n


def flagged_line():
    """One plain line on how bets shown as value have paid at his books, or ""."""
    rec = FLAGGED_RECORD
    if not rec.get("lines") or rec.get("real") is None:
        return ""
    line = (f"Bets shown at +{learn_mod.FLAGGED_MIN_EV:g}% EV or better at your books: "
            f"{rec['lines']:,} graded over {rec['games']} games. They showed "
            f"{rec['shown'] * 100:+.1f}% on average and returned {rec['real'] * 100:+.1f}% per $1")
    if rec.get("se") is not None:
        line += f" (give or take {1.96 * rec['se'] * 100:.1f})"
    keep = rec.get("keep")
    if keep is None:
        return line + f". Too few games to mark shown EV down yet (needs {learn_mod.FLAGGED_MIN_GAMES})."
    if keep >= 0.995:
        return line + ". The shown EV is inside that range, so it is not marked down."
    return line + f". Shown EV is marked down to {keep * 100:.0f}% of itself next to each bet."


def learned_by_line():
    """Where the app's learning came from this time, or ""."""
    by = LEARN_REPORT.get("learned_by") or {}
    if by.get("where") == "scheduled job":
        return f"Loaded what the scheduled job learned from {by.get('rows', 0):,} graded bets."
    if by.get("where") == "here":
        return f"Learned in the app from {by.get('rows', 0):,} graded bets."
    return ""


def ev_backed(r):
    """" (record backs +1.9%)" for a row whose shown EV the record of past flagged bets marks
    down, else "". The EV itself is never changed: checks, sorting and saved boards read it."""
    keep = FLAGGED_RECORD.get("keep")
    ev = _num(r.get("ev")) if isinstance(r, dict) else None
    if keep is None or ev is None or ev < learn_mod.FLAGGED_MIN_EV or keep >= 0.995:
        return ""
    return f" (record backs {ev * keep:+.1f}%)"


_PRICING = threading.Condition()
_PRICING_N = [0]            # boards being priced right now


def _learn_for_pricing():
    """Learned weights ready to price with. In the app, weights learned in the
    last LEARN_MAX_SKIP hours are used as they are and any newer grades are
    learned in the background; only a server that has learned nothing yet makes
    the page wait. Scheduled jobs, which price most boards, always check first."""
    t = _LEARN_MEMO.get("fit_t") or 0.0
    if in_scheduled_job() or not t or time.time() - t >= LEARN_MAX_SKIP:
        learn()
    else:
        fit_market_blend_soon(wait_s=0)


def _pricing(fn):
    """Keep the learned weights still while fn prices a board."""
    @functools.wraps(fn)
    def run(*a, **k):
        if not _LEARN_MEMO.get("fit_t") or pull_progress.is_learning():
            pull_progress.step("learn")
        with _LEARN_LOCK:
            _learn_for_pricing()
            with _PRICING:
                _PRICING_N[0] += 1
        try:
            return fn(*a, **k)
        finally:
            with _PRICING:
                _PRICING_N[0] -= 1
                _PRICING.notify_all()
    return run


def in_scheduled_job():
    """True inside jobs/pull.py or jobs/grade.py (GitHub Actions or PROPS_JOB=1), not the app."""
    return bool(os.environ.get("GITHUB_ACTIONS")) or str(os.environ.get("PROPS_JOB") or "") == "1"


def _learn_impl():
    """Re-weight books by how accurate their own prices have been, and fit per-market calibration.

    Check weights are chosen on older picks and kept only when they improve the held-out
    picks (see learn.walk_forward). Under that minimum they stay at 1. Calibration does
    not wait for 300 graded picks.
    """
    import model
    try:
        import sim_cal
        LEARN_REPORT["sim_cal"] = sim_cal.load_from_setting(setting)
    except Exception as _exc:
        log_fail("sim_cal load", _exc)
    _t = time.time()
    done = graded = _graded_picks()
    if in_scheduled_job():
        print(f"read {len(graded)} graded rows in {time.time() - _t:.0f}s", flush=True)
    # Post-tip boards must never train production parameters.
    done = [p for p in done
            if not pricing.post_tip(p.get("board_pulled_at"), p.get("commence_time"))]
    oldest = list(reversed(done))
    LEARNED_WEIGHT.clear()
    model.CHECK_W.clear()
    BLEND_W.clear()
    learn_mod.fit(oldest)
    # Market guard and the sim's Over/Under lean: each learned per sport (or
    # market) and kept only when the newest games agree; defaults otherwise.
    try:
        _g, LEARN_REPORT["guard"] = learn_mod.fit_guard(oldest)
    except Exception as _exc:
        log_fail("market guard", _exc)
    try:
        _f, LEARN_REPORT["fade"] = learn_mod.fit_fade(oldest)
        LEARN_REPORT["kinds"] = learn_mod.kind_scores(oldest[-KIND_SCORE_ROWS:])
        LEARN_REPORT["kinds_daily"] = learn_mod.kind_scores_by_day(oldest[-KIND_SCORE_ROWS:])
        LEARN_REPORT["timeline"] = {ch["at"]: ch for ch in learn_mod.change_effects(oldest, TRAINING_CHANGES)}
    except Exception as _exc:
        log_fail("big-gap fade", _exc)
    try:
        _n, LEARN_REPORT["nudge"] = learn_mod.fit_nudge(oldest)
    except Exception as _exc:
        log_fail("calibration nudge", _exc)
    try:
        import sim_cal
        # Only the current full-roster sims' results teach the sim's own lean (see sim_cal).
        _l, LEARN_REPORT["sim_lean"] = learn_mod.fit_sim_lean([r for r in oldest if sim_cal.keep_for_sim_lean(r)])
    except Exception as _exc:
        log_fail("sim lean", _exc)
    # Sharp tilt of the market anchor (Pinnacle / exchanges vs the full consensus).
    try:
        LEARN_REPORT["sharp_anchor"] = {"w": learn_mod.fit_sharp_anchor(oldest),
                                        "info": dict(learn_mod.LAST_SHARP)}
    except Exception as _exc:
        log_fail("sharp anchor", _exc)
    # The lowest-loss rule that still breaks even (learn.fit_safest).
    try:
        learn_mod.fit_safest(oldest)
        LEARN_REPORT["safest"] = dict(learn_mod.LAST_SAFE)
    except Exception as _exc:
        log_fail("safest", _exc)
    # Which blocking checks earn their place (learn.fit_check_value).
    try:
        LEARN_REPORT["check_value"] = {"demoted": {k: sorted(v) for k, v in
                                                   learn_mod.fit_check_value(oldest).items()},
                                       "info": dict(learn_mod.LAST_CHECK_VALUE)}
    except Exception as _exc:
        log_fail("check value", _exc)
    # The books' own number, corrected where graded rows show it is off (learn.fit_anchor_cal).
    try:
        LEARN_REPORT["anchor_cal"] = {"cal": learn_mod.fit_anchor_cal(oldest),
                                      "info": dict(learn_mod.LAST_ANCHOR)}
    except Exception as _exc:
        log_fail("anchor cal", _exc)
    # Line moves the books under-react to (learn.fit_move_edge).
    try:
        LEARN_REPORT["move_edge"] = {"lambda": learn_mod.fit_move_edge(oldest),
                                     "info": dict(learn_mod.LAST_MOVE)}
    except Exception as _exc:
        log_fail("move edge", _exc)
    # Players running hot/cold vs their numbers, and teammates-out spots
    # (learn.fit_player_bias): held out per sport, defaults (no offset) otherwise.
    try:
        LEARN_REPORT["player_bias"] = {"adopted": learn_mod.fit_player_bias(oldest),
                                       "info": dict(learn_mod.LAST_PLAYER),
                                       "top": learn_mod.player_bias_top(),
                                       "absences": learn_mod.absent_bias_top(),
                                       "opp_absences": learn_mod.absent_bias_top(opp=True)}
    except Exception as _exc:
        log_fail("player bias", _exc)
    # The same who's-out / player layers on the full-roster sim's own chance:
    # graded results teach the sim which absences it misprices.
    try:
        LEARN_REPORT["sim_player_bias"] = {"adopted": learn_mod.fit_player_bias(oldest, source="sim"),
                                           "info": dict(learn_mod.LAST_SIM_PLAYER)}
    except Exception as _exc:
        log_fail("sim player bias", _exc)
    # Share of the shipped chance the full-roster sim takes (learn.fit_sim_share).
    try:
        LEARN_REPORT["sim_share"] = {"w": learn_mod.fit_sim_share(oldest),
                                     "info": dict(learn_mod.LAST_SIM_SHARE)}
    except Exception as _exc:
        log_fail("sim share", _exc)
    # Share of the shipped chance given to BettingPros' pick (learn.fit_bp_share).
    try:
        LEARN_REPORT["bp_share"] = {"w": learn_mod.fit_bp_share(oldest, _bp_history_lookup()),
                                    "info": dict(learn_mod.LAST_BP_SHARE)}
    except Exception as _exc:
        log_fail("bettingpros share", _exc)
    # Which context nudges stay in the projection (learn.fit_stack_members).
    try:
        LEARN_REPORT["stack_members"] = {"off": sorted(learn_mod.fit_stack_members(oldest)),
                                         "slopes": dict(learn_mod.LAST_STACK)}
    except Exception as _exc:
        log_fail("stack members", _exc)
    # How much of the app's lean away from the books has been real (validation.edge_realization).
    try:
        import validation as _val
        LEARN_REPORT["edge"] = _val.edge_realization(_val.usable(oldest))
    except Exception as _exc:
        log_fail("edge realization", _exc)
    # Game-script spread of results, home edge, half-life and total level from
    # three seasons of final scores in the warehouse (weekly refit, else the
    # stored or shipped fit). Feeds teams.SPORT and sim.SPORT.
    try:
        import game_cal
        # The 40k-row warehouse read belongs in the scheduled jobs, not in a
        # phone session: the app applies the stored fit and never refits.
        _how, _specs = game_cal.maybe_refit(sys.modules[__name__], allow_refit=in_scheduled_job())
        LEARN_REPORT["game_cal"] = {"how": _how, "applied": dict(game_cal.APPLIED)}
    except Exception as _exc:
        log_fail("game cal", _exc)
    # Line history: the closing line for each graded bet, and how early moves carried on.
    starts = {}
    for p in oldest:
        if p.get("event_id") and p.get("commence_time"):
            starts[p["event_id"]] = p["commence_time"]
    recent = sorted(starts.items(), key=lambda kv: kv[1])[-LINE_HIST_EVENTS:]
    try:
        hist = _line_history(tuple(recent))
    except Exception as exc:
        log_fail("line history", exc)
        hist = {}
    close_info = closing_info(oldest, hist)
    close = {k: v for k, (v, _age) in close_info.items()}
    _ms, _mg, _mw = momentum_samples_grouped(hist, [e for e, _ in recent])
    # Grouped weights are in game units (one game counts once), so the
    # threshold/shrink are game counts too: 60 games to learn from.
    lam, minfo = learn_mod.fit_momentum(_ms, min_n=60, weights=_mw, groups=_mg,
                                        shrink_k=60)
    MOMENTUM["lambda"], MOMENTUM["info"] = (lam or 0.0), minfo
    LEARN_REPORT["momentum"] = minfo
    _fit_market_blend(graded, close)
    # Same-game links: rescale each kind only when graded pairs say the starting guess is off.
    CORR_SCALE.clear()
    LEARN_REPORT["corr"] = {}
    for kind, (pairs, groups, weights) in corr_pairs_grouped(oldest).items():
        # Game-unit weights/threshold: 100 games in the training slice.
        scale, cinfo = learn_mod.fit_corr_scale(
            pairs[-MAX_CORR_PAIRS:], min_n=100,
            weights=weights[-MAX_CORR_PAIRS:], groups=groups[-MAX_CORR_PAIRS:])
        LEARN_REPORT["corr"][kind] = cinfo
        if scale is not None:
            CORR_SCALE[kind] = scale
    weights, _report = learn_mod.walk_forward(oldest, model.BASE_W)
    if weights:
        model.CHECK_W.update(weights)
    # Per sport as well: the sim helps NBA props and has hurt NHL / NFL props
    # in the same weeks, so a pooled multiplier nets them out. A sport gets
    # its own set only when its own held-out slice adopts one.
    model.CHECK_W_SPORT.clear()
    LEARN_REPORT["check_w_sport"] = {}
    _pooled_wf = learn_mod.LAST_WF   # the sidebar reports the pooled fit; per-sport runs must not overwrite it
    for _sp in sorted({str(r.get("sport")) for r in oldest if r.get("sport")}):
        try:
            _w, _rep = learn_mod.walk_forward([r for r in oldest if str(r.get("sport")) == _sp], model.BASE_W)
        except Exception as _exc:
            log_fail("walk_forward " + _sp, _exc)
            continue
        LEARN_REPORT["check_w_sport"][_sp] = {k: _rep.get(k) for k in ("n", "adopted", "reason", "holdout_brier", "base_brier")}
        if _w:
            model.CHECK_W_SPORT[_sp] = dict(_w)
    # Per market too (sport and pooled sets stay the fallbacks): a market's
    # own set only when its own held-out slice adopts one. See model.check_w.
    model.CHECK_W_MKT.clear()
    LEARN_REPORT["check_w_mkt"] = {}
    _by_mkt = {}
    for r in oldest:
        if r.get("sport") and r.get("market"):
            _by_mkt.setdefault((str(r["sport"]), str(r["market"])), []).append(r)
    for _key, _rows in sorted(_by_mkt.items()):
        if len(_rows) < learn_mod.MIN_TRAIN:
            continue
        try:
            _w, _rep = learn_mod.walk_forward(_rows, model.BASE_W)
        except Exception as _exc:
            log_fail("walk_forward " + " ".join(_key), _exc)
            continue
        LEARN_REPORT["check_w_mkt"][" ".join(_key)] = {k: _rep.get(k) for k in ("n", "adopted", "reason", "holdout_brier", "base_brier")}
        if _w and _rep.get("adopted"):
            model.CHECK_W_MKT[_key] = dict(_w)
    learn_mod.LAST_WF = _pooled_wf
    # Curve shape and the trial checks: each turns on only when graded picks say it helps.
    model.SKEW_ON.clear()
    skew_on, LEARN_REPORT["skew"] = learn_mod.fit_skew(oldest, set(model.SKEW_SHIFT))
    model.SKEW_LEARNED.clear()
    model.SKEW_LEARNED.update(skew_on)   # what graded picks chose, before the starting defaults
    for _mk in model.SKEW_DEFAULT:
        # A starting default stays until the market has enough graded picks to decide itself.
        _r = LEARN_REPORT["skew"].get(_mk)
        if not _r or (not _r.get("adopted") and str(_r.get("reason", "")).startswith("need")):
            skew_on.add(_mk)
    model.SKEW_ON.update(skew_on)
    model.TRIAL_ON.clear()
    trial_on, LEARN_REPORT["trials"] = learn_mod.fit_trials(oldest, model.TRIAL_KEYS, model.TRIAL_SHARE)
    model.TRIAL_ON.update(trial_on)
    # Per market too: a market with enough of its own graded picks decides
    # its own trials (on or off); the pooled verdict is the fallback.
    model.TRIAL_ON_MKT.clear()
    LEARN_REPORT["trials_mkt"] = {}
    for _key, _rows in sorted(_by_mkt.items()):
        try:
            _on, _rep = learn_mod.fit_trials(_rows, model.TRIAL_KEYS, model.TRIAL_SHARE)
        except Exception as _exc:
            log_fail("trials " + " ".join(_key), _exc)
            continue
        decided = {k for k, v in _rep.items() if isinstance(v, dict) and "need" not in (v.get("reason") or "")}
        if decided:
            model.TRIAL_ON_MKT[_key] = set(_on) | {k for k in model.TRIAL_ON if k not in decided}
            LEARN_REPORT["trials_mkt"][" ".join(_key)] = {k: _rep[k].get("adopted") for k in decided}
    # Scorecard against the closing line: raise the bar in markets whose plays keep losing to it.
    plays = []
    for p in oldest:
        if p.get("verdict") not in ("PLAY", "HIGH") or p.get("price") is None:
            continue
        cl, age = close_info.get(p.get("pick_key"), (None, None))
        # Include eligible plays without a close so coverage (and
        # zero-close markets) is visible; age feeds close-age buckets.
        plays.append((p.get("sport") or "", p.get("market") or "", cl,
                      implied(p["price"]), age))
    MARKET_CLV.clear()
    MARKET_CLV.update(learn_mod.market_clv(plays))
    EV_BUMP.clear()
    EV_BUMP.update({k: v["bump"] for k, v in MARKET_CLV.items() if v["bump"]})
    try:
        _pb, LEARN_REPORT["play_check"] = learn_mod.fit_play_check(oldest)
        PLAY_BUMP.clear()
        PLAY_BUMP.update(_pb)
    except Exception as _exc:
        log_fail("PLAY results check", _exc)
    try:
        _ec, LEARN_REPORT["edge_ceiling"] = learn_mod.fit_edge_ceiling(oldest)
    except Exception as _exc:
        log_fail("edge ceiling", _exc)
    LEARN_REPORT["clv"] = {f"{s} {m}": v for (s, m), v in MARKET_CLV.items()}
    # How lines shown as value have paid, at books he can bet at. ev_backed() marks a shown EV down by it.
    try:
        _mine = my_books()
        _rec = learn_mod.flagged_record(
            graded, {t for t, k in price_first.BOOKS.items() if not _mine or k in _mine})
        FLAGGED_RECORD.clear()
        FLAGGED_RECORD.update(_rec)
    except Exception as _exc:
        log_fail("flagged record", _exc)
    # How much should the stats model move the market number? Picked per sport on older
    # bets and kept only when the newest bets agree (learn.pick_blend, prior = market only).
    by_sport = defaultdict(list)
    for p in oldest:
        if p.get("model_prob") is None or p.get("result") not in ("win", "loss"):
            continue
        mkt = p.get("market_prob")
        mkt = mkt if mkt is not None else p.get("prob")
        if mkt is None:
            continue  # a bet you added with no book price to compare
        mkt = float(mkt)
        mod = float(p["model_prob"])
        mkt, mod = (mkt / 100 if mkt > 1 else mkt), (mod / 100 if mod > 1 else mod)
        by_sport[p.get("sport") or "?"].append(
            ((mkt, mod, 1.0 if p["result"] == "win" else 0.0, close.get(p.get("pick_key"))), p))
    LEARN_REPORT["close"] = {}
    for sport, items in by_sport.items():
        quads = [q for q, _p in items]
        # One player/market/game counts once (alt lines share the outcome)
        # and no game straddles the train/holdout cut: without both, a
        # single busy slate could adopt a blend weight by itself.
        gw = learn_mod.group_weights([p for _q, p in items])
        groups = [p.get("event_id") or None for _q, p in items]
        # The closing line first: far less noisy than win/loss, so it can decide sooner.
        w_market, _info = learn_mod.pick_blend_close(
            quads, prior=1.0, min_n=MIN_BLEND_N // 2, weights=gw, groups=groups)
        if w_market is None and "need" in (_info.get("reason") or ""):
            w_market, _info = learn_mod.pick_blend(
                [q[:3] for q in quads], prior=1.0, min_n=MIN_BLEND_N,
                weights=gw, groups=groups)
        LEARN_REPORT["close"][sport] = _info
        if w_market is not None and w_market < 1.0:
            BLEND_W[sport] = round(min(0.5, 1.0 - w_market), 2)
    # Book weights: each book against the others on the same bets, checked on the newest ones.
    weights, _binfo = learn_mod.book_weights(oldest)
    LEARNED_WEIGHT.update(weights)
    return len(done)


KIND_SCORE_ROWS = 8000  # newest graded rows scored for the training report
# When each change to how picks are made went live (merge time, UTC), so
# the Training report can show app vs books before and after each one.
TRAINING_CHANGES = (
    ("2026-12-17T03:20:58Z", "big-gap pull back toward the books"),
    ("2026-12-17T03:31:19Z", "Sim calibration from older bets and the PLAY check"),
)


def training_report(get_setting=None):
    """Plain lines for the Record tab's training report. Call after learn().
    [(title, text)]: player and team props scored against the books, what
    learning has switched on, Sim calibration progress and the test model's
    progress toward its 200-game check."""
    get_setting = get_setting or setting
    out = judge.report_lines(get_setting)
    names = {"player": "Player props", "team": "Team props"}
    kinds = LEARN_REPORT.get("kinds") or {}
    for kind in ("player", "team"):
        k = kinds.get(kind)
        if not isinstance(k, dict) or not k.get("n"):
            out.append((names[kind], "No graded bets with the books' number yet."))
            continue
        diff = k["final"] - k["market"]
        verdict = ("The app's number beat the books." if diff < -0.0005 else
                   "The books are still sharper than the app's number." if diff > 0.0005 else
                   "The app's number and the books scored the same.")
        out.append((names[kind], f"{verdict} Score (lower is better) on {k['n']:,} graded bets: "
                    f"app {k['final']:.4f}, books {k['market']:.4f}, stats model alone {k['model']:.4f}."))
    for kind in ("player", "team"):
        days = (LEARN_REPORT.get("kinds_daily") or {}).get(kind) or []
        bits = []
        for day, n, fin, mkt in days[-5:]:
            try:
                label = datetime.strptime(day, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
            except Exception:
                label = day
            d = fin - mkt
            who = ("app ahead" if d < -0.0005 else "books ahead" if d > 0.0005 else "even")
            bits.append(f"{label} {who}" + (f" by {abs(d):.4f}" if who != "even" else "") + f" ({n:,} bets)")
        if bits:
            out.append((f"{names[kind]} by day", "; ".join(bits) + "."))
    for _at, ch in sorted((LEARN_REPORT.get("timeline") or {}).items()):
        try:
            when = datetime.fromisoformat(ch["at"].replace("Z", "+00:00")).astimezone(
                LOCAL_TZ).strftime("%b %d").replace(" 0", " ")
        except Exception:
            when = ch.get("at", "")

        def _side(nv):
            n_, g_ = nv
            if not n_ or g_ is None:
                return "no graded bets yet"
            who = "app ahead" if g_ < -0.0005 else "books ahead" if g_ > 0.0005 else "even"
            return who + (f" by {abs(g_):.4f}" if who != "even" else "") + f" ({n_:,} bets)"
        out.append((f"Since {when}: {ch['label']}",
                    f"Before: {_side(ch['before'])}. After: {_side(ch['after'])}."))
    pc = learn_mod.STATE.get("play_check") or {}
    raised = [f"{s_} +{v['bump']:g} EV pts (PLAYs won {v['wins']} of {v['n']}, books expected {v['expected']:.1f})"
              for s_, v in sorted(pc.items()) if isinstance(v, dict) and v.get("bump")]
    seen = [f"{s_} won {v['wins']} of {v['n']} (books expected {v['expected']:.1f})"
            for s_, v in sorted(pc.items()) if isinstance(v, dict) and not v.get("bump") and v.get("n")]
    out.append(("PLAY check", ("Bar raised: " + "; ".join(raised) + ". It drops back as newer PLAYs win."
                               if raised else "No sport's bar is raised.")
                + (" Last 14 days, others: " + "; ".join(seen) + "." if seen else "")))
    fades = {key: v for key, v in (learn_mod.STATE.get("fade") or {}).items()
             if isinstance(v, dict) and not v.get("off")}
    if fades:
        out.append(("Big-gap pull back", "; ".join(
            f"{key.replace('|', ' ')}: when the stats model is {v['gap'] * 100:g}+ pts from the books, "
            f"keep {round(v['keep'] * 100)}% of the gap"
            for key, v in sorted(fades.items())) + ". The newest graded games showed it helps."))
    else:
        rep = LEARN_REPORT.get("fade") or {}
        waits = [f"{key.replace('|', ' ')} ({v.get('n_train', 0)} of {learn_mod.MIN_FADE_N} graded groups)"
                 for key, v in sorted(rep.items()) if "need" in (v.get("reason") or "")]
        out.append(("Big-gap pull back", "Off: on the newest graded games it didn't help yet."
                    + (" Waiting on more games for " + "; ".join(waits[:4]) + "." if waits else "")))
    try:
        import sim_cal as sim_cal_mod
        rep = sim_cal_mod.load_from_setting(get_setting) or {}
        on = rep.get("adopted_buckets") or []
        bs = rep.get("buckets") if isinstance(rep.get("buckets"), dict) else {}
        need = max(sim_cal_mod.MIN_TRAIN_EFF / 0.7, sim_cal_mod.MIN_HOLDOUT_EFF / 0.3)
        prog = []
        for b, info in sorted(bs.items(), key=lambda kv: str(kv[0])):
            info = info if isinstance(info, dict) else {}
            have = (learn_mod._finite(info.get("train_eff")) or 0) + (learn_mod._finite(info.get("holdout_eff")) or 0)
            prog.append(f"{b} {min(100, round(100 * have / need))}%")
        out.append(("Sim calibration", ("In use for " + ", ".join(on) + ". " if on else "Not in use yet. ")
                    + ("Progress to its first check: " + ", ".join(prog[:6]) + "." if prog
                       else "No graded Sim results with the raw Sim number yet.")))
    except Exception as _exc:
        log_fail("training report sim", _exc, optional=True)
    try:
        import shadow_trainer
        st_ = json.loads(get_setting(shadow_trainer.STATUS_KEY) or "{}")
        per = st_.get("per_league") if isinstance(st_.get("per_league"), dict) else {}
        bits = []
        for lg, v in sorted(per.items()):
            if not isinstance(v, dict):
                continue
            games = int(_num(v.get("graded_shadow_games")) or 0)
            bits.append(f"{lg} {games} of 200 games")
        cur_bits = [f"{lg} {int(_num(v.get('this_season_games')) or 0)}" for lg, v in sorted(per.items())
                    if isinstance(v, dict) and _num(v.get("this_season_games"))]
        season = (" This season's games it has learned from: " + ", ".join(cur_bits) + ".") if cur_bits else ""
        out.append(("Test model", (("Graded on every board bet. " + ", ".join(bits) + ". It joins picks only "
                                    "after it beats the current model over 200+ games and you OK it.")
                                   if bits else "No graded test-model bets yet.") + season))
    except Exception as _exc:
        log_fail("training report test model", _exc, optional=True)
    return out


def shadow_likeliest(rows, n=12, lo=40.0, hi=60.0):
    """The test model's likeliest bets on today's boards, for a labeled
    list on the Record screen. Read-only: it never feeds picks.

    Keeps main lines whose book price is near even (lo..hi percent, so
    the list is not just heavy favorites), one row per bet, sorted by
    the test model's chance. Each row: sport, game, market, selection,
    side, point, test (test model %), live (live %, if any), book
    (market %), edge (test minus book, points)."""
    out, seen = [], set()
    for r in rows or []:
        if not isinstance(r, dict) or r.get("alt"):
            continue
        sp = _finite_prob(r.get("shadow_prob"))
        mk = _num(r.get("market_prob"))
        if sp is None or mk is None:
            continue
        mk = mk / 100.0 if mk > 1 else mk
        if not (lo / 100.0 <= mk <= hi / 100.0):
            continue
        key = (r.get("event_id"), r.get("market"), r.get("selection"), r.get("side"), r.get("point"))
        if key in seen:
            continue
        seen.add(key)
        live = _num(r.get("prob"))
        live = live / 100.0 if live is not None and live > 1 else live
        out.append({
            "sport": r.get("sport") or "", "game": r.get("game") or "",
            "market": r.get("market") or "", "selection": r.get("selection") or "",
            "side": r.get("side") or "", "point": r.get("point"),
            "test": round(sp * 100, 1), "live": None if live is None else round(live * 100, 1),
            "book": round(mk * 100, 1), "edge": round((sp - mk) * 100, 1),
        })
    out.sort(key=lambda d: (-d["test"], -d["edge"]))
    return out[:max(0, int(n))]


def learn_summary():
    """Plain lines on what learn() switched on, for the Record screen. Call after learn()."""
    import model
    out = []
    names = {"permin": "Per-minute rate", "oppadj": "Opponent-adjusted form", "fresh": "This season's form",
             "stack": "Adjustments together"}
    tr = LEARN_REPORT.get("trials") or {}
    on = [names.get(k, k) for k, v in tr.items() if v.get("adopted")]
    wait = [f"{names.get(k, k)} ({v.get('n', 0)} graded)" for k, v in tr.items()
            if not v.get("adopted") and "need" in (v.get("reason") or "")]
    if on:
        out.append(("New checks in use", ", ".join(on) + ". They beat leaving them out on your graded bets."))
    if wait:
        out.append(("New checks still on trial", "; ".join(wait) + ". Each turns on once it has "
                    "enough graded bets and helps."))
    sk = LEARN_REPORT.get("skew") or {}
    sk_on = sorted(k for k, v in sk.items() if v.get("adopted"))
    out.append(("Lopsided curve", ("In use for " + ", ".join(sk_on) + ".") if sk_on else
                "Not switched on yet for any yards or points market; the bell curve is still in use."))
    rec = sorted({v.get("half_life") for v in (learn_mod.RECENCY or {}).values() if v.get("half_life")})
    out.append(("Recent bets", (f"Count more in some markets (half-life {', '.join(f'{h} days' for h in rec)})."
                                if rec else "All graded bets count the same so far.")))
    bumps = sorted(((k, v) for k, v in (LEARN_REPORT.get("clv") or {}).items() if v.get("bump")),
                   key=lambda kv: -kv[1]["bump"])
    if bumps:
        out.append(("Markets that lose to the closing line", "; ".join(
            f"{k}: needs {v['bump']:.1f} more EV points (plays averaged {v['clv']:+.1f} pts vs the close)"
            for k, v in bumps[:6]) + "."))
    else:
        n_clv = sum(v.get("n", 0) for v in (LEARN_REPORT.get("clv") or {}).values())
        elig = sum(v.get("eligible", v.get("n", 0)) for v in (LEARN_REPORT.get("clv") or {}).values())
        cov = f", {n_clv / elig:.0%} coverage" if elig else ""
        zero = sum(1 for v in (LEARN_REPORT.get("clv") or {}).values()
                   if v.get("eligible") and not v.get("n"))
        zero_s = f"; {zero} market(s) have plays but no closing line yet" if zero else ""
        _bk = {}
        for v in (LEARN_REPORT.get("clv") or {}).values():
            for b, bv in (v.get("close_age") or {}).items():
                _bk[b] = _bk.get(b, 0) + bv.get("n", 0)
        age_s = ("; closes by age: " + ", ".join(f"{b} {n}" for b, n in _bk.items() if n)) if _bk else ""
        out.append(("Closing-line scorecard", f"No market has raised its bar ({n_clv} plays with a closing line so far{cov}{zero_s}{age_s})."))
    mo = LEARN_REPORT.get("momentum") or {}
    out.append(("Line moves", f"Early moves carry on: weight {mo['lambda']:.2f}." if mo.get("adopted")
                else "Early line moves don't change the numbers yet."))
    bw = {k: v for k, v in BLEND_W.items() if v}
    if bw:
        out.append(("Stats model vs the market", "; ".join(f"{k}: {round(v * 100)}% stats model"
                                                            for k, v in sorted(bw.items())) + "."))
    g = {k: v for k, v in (learn_mod.STATE.get("guard") or {}).items() if k != "*" and not v.get("kept")}
    if g:
        out.append(("Market guard", "; ".join(
            f"{k}: within {v['cap'] * 100:g} pts of the books"
            + (f", pulled {round((1 - v['k']) * 100)}% toward the books" if v["k"] < 1 else "")
            for k, v in sorted(g.items())) + ". Your graded bets showed it helps."))
    else:
        out.append(("Market guard", f"Every chance stays within {learn_mod.GUARD_CAP * 100:g} pts of the "
                    "books (1 pt for team totals, NBA and NFL half and quarter lines, NHL moneyline, puck "
                    "line and first-period lines, and every NFL game line, where the "
                    "books alone have scored best). A different limit turns on per sport once graded "
                    "games show it helps."))
    lean = {k: v for k, v in (learn_mod.STATE.get("sim_lean") or {}).items() if v}
    if lean:
        out.append(("Sim lean fixed", "; ".join(
            f"{s} {m if m != '*' else 'all stats'}"
            f"{' (full-roster sim)' if src == 'full' else ''}: Overs moved {d * 100:+.1f} pts"
            for (s, m, src), d in sorted(lean.items())) + ". The sim had been off by that much."))
    # Sharp anchor: Pinnacle / exchanges vs the full consensus.
    sw = dict(learn_mod.SHARP_W or {})
    if sw:
        out.append(("Sharp books", "; ".join(f"{k}: anchor {round(v * 100)}% Pinnacle/exchanges"
                                            for k, v in sorted(sw.items())) + ". Learned on your graded bets."))
    else:
        out.append(("Sharp books", f"The market anchor is {round(learn_mod.SHARP_PRIOR_W * 100)}% the sharp books "
                    "(Pinnacle, exchanges) when they price the line; a learned share per sport turns on once "
                    "graded bets pick one."))
    # The lowest-loss rule.
    sf = dict(learn_mod.LAST_SAFE or {})
    if sf.get("adopted"):
        t, h = sf["train"], sf["holdout"]
        out.append(("Lowest-loss rule", f"{learn_mod.safe_rule_text()}: lost {t['loss']:.0%} of {t['n']} bets on older "
                    f"nights ({t['roi']:+.0%} ROI) and {h['loss']:.0%} of {h['n']} on the newest ({h['roi']:+.0%}). "
                    "Its bets are listed on the board."))
    elif sf.get("rule"):
        t, h = sf["train"], sf["holdout"]
        out.append(("Lowest-loss rule", f"Best candidate — {learn_mod.safe_rule_text(sf['rule'])} — lost {t['loss']:.0%} "
                    f"of {t['n']} older bets ({t['roi']:+.0%} ROI) but "
                    + (f"{h['loss']:.0%} of {h['n']} on the newest nights ({h['roi']:+.0%})"
                       if h.get("loss") is not None else "picked none on the newest nights")
                    + f": {sf.get('reason')}. Not surfaced yet."))
    else:
        out.append(("Lowest-loss rule", "Searching for the rule that loses least often without losing money; "
                    + (sf.get("reason") or "needs graded nights") + "."))
    # Blocking checks that graded bets say add nothing.
    cd = {k: sorted(v) for k, v in (learn_mod.CHECK_DEMOTE or {}).items()}
    if cd:
        out.append(("Checks demoted", "; ".join(f"{'all sports' if k == '*' else k}: {', '.join(v)}"
                                                for k, v in sorted(cd.items()))
                    + ". Passing these did no better against the books than failing them, across "
                    "several nights held out — shown on the card, no longer blocking a PLAY."))
    else:
        out.append(("Checks demoted", "Every blocking check still blocks. Each one's pass/fail is saved with "
                    "every graded bet; a check is shown-only once passes stop beating fails across nights."))
    # The books' number, corrected per market where the record says it is off.
    ac = {k: v for k, v in (learn_mod.ANCHOR_CAL or {}).items() if v != (0.0, 1.0)}
    if ac:
        out.append(("Books corrected", "; ".join(
            f"{k.replace('|', ' ')}: " + ("stretched" if v[1] > 1 else "shrunk") + f" x{v[1]:.2f}"
            + (f", tilted {v[0] * 100:+.0f}% toward the Over" if abs(v[0]) >= 0.02 else "")
            for k, v in sorted(ac.items())) + ". The books' own number was off there on your graded bets; "
            "the model is shrunk toward the corrected number."))
    else:
        out.append(("Books corrected", "The model is shrunk toward the books' own number as is; a per-market "
                    "correction turns on where graded bets show the books are off."))
    # Line moves: how much of a move since the opener the books left on the table.
    ml = dict(learn_mod.MOVE_LAMBDA or {})
    if ml:
        out.append(("Line moves", "; ".join(f"{k}: {round(v * 100)}% of a move since the opener is added "
                                            f"(capped at {learn_mod.MOVE_CAP_PP:g} pts)" for k, v in sorted(ml.items()))
                    + ". The books under-react to their own moves on your graded bets."))
    else:
        out.append(("Line moves", "A move since the opener is shown but not counted; a learned share per sport "
                    "turns on once graded bets show the books under-react to it."))
    # Full-roster sim share of the shipped chance.
    ss = dict(learn_mod.SIM_SHARE or {})
    ssm = dict(learn_mod.SIM_SHARE_MKT or {})
    if ss or ssm:
        bits = [f"{k}: {round(v * 100)}%" for k, v in sorted(ss.items())]
        bits += [f"{k[0]} {k[1]}: {round(v * 100)}%" for k, v in sorted(ssm.items())]
        out.append(("Sim share", "Share of the shipped chance that is the full-roster sim — "
                    + "; ".join(bits) + ". Chosen on older graded props, kept because the newest ones agreed; "
                    "a market with its own share overrides its sport's."))
    else:
        out.append(("Sim share", "The full-roster sim feeds the stats model as one check; a learned share of the "
                    "shipped chance per sport turns on once graded props show the sim beats it held out."))
    # BettingPros share.
    bs = dict(learn_mod.BP_SHARE or {})
    bi = dict(learn_mod.LAST_BP_SHARE or {})
    if bs:
        out.append(("BettingPros", "Share of the shipped chance that is BettingPros' pick — "
                    + "; ".join(f"{k}: {round(v * 100)}%" for k, v in sorted(bs.items()))
                    + ". Chosen on older graded props, kept because the newest ones agreed."))
    else:
        n = ", ".join(f"{k} {v.get('rows', 0)}" for k, v in sorted(bi.items())) or "none yet"
        out.append(("BettingPros", "Their pick is shown on cards and saved with each prop, but not counted; "
                    f"a share turns on once graded props show it beats our number held out (graded with their pick: {n})."))
    # Game script: the team model's spread of results and priors from the warehouse.
    gc = LEARN_REPORT.get("game_cal") or {}
    try:
        import game_cal as _gc
        pri = {lg: len(v) for lg, v in _gc.TEAM_PRIORS.items() if v}
    except Exception:
        pri = {}
    if gc.get("how"):
        how = {"refit": "refit this week from", "stored": "from this week's fit of",
               "shipped": "from the shipped fit of"}.get(gc["how"], gc["how"])
        out.append(("Game script", f"Spread of results, home edge and half-life per league {how} three seasons of "
                    f"final scores" + (f"; last-season ratings seed {', '.join(f'{k} ({n} teams)' for k, n in sorted(pri.items()))}"
                                      if pri else "") + ". The sim's game leans on the books' spread and total "
                    f"({round(__import__('sim').MARKET_PRIOR_W * 100)}% market unless a learned weight says otherwise)."))
    # Edge realization: how much of the app's lean away from the books has been real.
    er = (LEARN_REPORT.get("edge") or {}).get("app") or {}
    if er.get("slope") is not None:
        ci = er.get("ci95") or [None, None]
        out.append(("Edge realized", f"{er['slope']:.2f} of the app's lean away from the books has shown up in results "
                    f"(95% CI {ci[0]:.2f} to {ci[1]:.2f}, n={er['n']}). 1.0 = fully real, 0 = none."))
    sm = LEARN_REPORT.get("stack_members") or {}
    off = sm.get("off") if sm else sorted(model.STACK_OFF)
    if off:
        names_ = model.CHECK_NAMES
        per = "; ".join(f"{sp}: {', '.join(names_.get(k, k) for k in sorted(v)) or 'none'}"
                        for sp, v in sorted(model.STACK_OFF_BY_SPORT.items()) if v != set(off))
        out.append(("Context nudges shown only", ", ".join(names_.get(k, k) for k in off)
                    + (f" (own sets -- {per})" if per else "")
                    + ". On your graded bets these moved the number away from what happened, so they no "
                    "longer move the projection; a nudge comes back once its slope turns positive."))
    out.append(("Books must clear the price", "A PLAY needs the books' own no-vig chance at or above what the price "
                "needs (Kalshi after fees, or the best book's implied odds). Picks the books did not back hit 46% "
                "against a 52% break-even; the ones they backed hit 55% vs 54%."))
    return out


# ---------- tonight: game list → one game ----------
@cache(300, max_entries=8, max_bytes=4*1024*1024)
def list_events(sport):
    """Upcoming games. The Odds API's events list is free (0 credits)."""
    data, _ = get(f"{BASE}/{SPORTS[sport][0]}/events", apiKey=odds_key())
    if not isinstance(data, list):
        return []
    return [e for e in data if isinstance(e, dict) and e.get("id")
            and pricing.instant(e.get("commence_time")) is not None]


def tonight_games(events, now=None):
    """Games that haven't started, on tonight's ET sports night (a
    12:30am ET start belongs to the night before, matching Recap);
    if none are left tonight, the next sports night. Malformed feed
    rows are skipped, never crash the slate."""
    now = now or datetime.now(timezone.utc)
    up = []
    for e in events if isinstance(events, list) else []:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        start = pricing.instant(e.get("commence_time"))
        if start is not None and start > now:
            up.append((start, e))
    up.sort(key=lambda x: x[0])
    if not up:
        return None, []
    day = lambda start: feeds.recap_sports_date(start)
    today = feeds.recap_sports_date(now)
    first = today if any(day(s) == today for s, _ in up) else day(up[0][0])
    return first, [e for s, e in up if day(s) == first]


def team_props_on():
    """Off unless turned on in Settings: over Nov 27-Dec 18 2026 the 1H/1Q/
    team-total markets made 6 picks and 0 PLAYs, yet were 6 of the 14
    markets (and credits) on every NBA/NFL board. The sim's game script
    anchors on the main spread/total, not these."""
    v = setting("team_props")
    return v is not None and str(v) in ("1", "true", "True")


def load_game(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=False, save=True, team_props=None):
    """Pull one game's odds and run everything: fair prices, context, the 5 gates. Saves the
    result as this game's board so the home screen and other devices can use it for free."""
    key = SPORTS[sport][0]
    mk = wanted_markets(sport, markets, alts, team_props)
    regions = regions_for(sharp, exchanges)
    ev, credits = get(f"{BASE}/{key}/events/{g['id']}/odds", apiKey=odds_key(),
                      **scope_params(regions), markets=",".join(mk), oddsFormat="american", includeLinks="true")
    if not isinstance(ev, dict):            # an odd reply reads as a game with no prices yet
        ev = {"id": g["id"], "home_team": g.get("home_team"), "away_team": g.get("away_team"),
              "commence_time": g.get("commence_time"), "bookmakers": []}
    raw = slim_raw(ev, regions)
    return process_game(sport, g, ev, credits, markets, stale_min, min_prob, save, raw)


def wanted_markets(sport, markets, alts=False, team_props=None):
    props = with_alts(markets) if alts else list(markets)
    mk = ["h2h", "spreads", "totals"] + props
    if team_props if team_props is not None else team_props_on():
        mk += TEAM_PROPS.get(sport, [])
    return mk


BET_STATE = "ma"        # fills the {state} some books' links carry


def bet_link(outcome, market, book):
    """The deepest https link the feed gave for a price: betslip, then market, then the game."""
    for src in (outcome, market, book):
        url = src.get("link") if isinstance(src, dict) else None
        if isinstance(url, str) and re.match(r"https://[^\s<>\"'()]+$", url) and len(url) < 1000:
            return url.replace("{state}", BET_STATE)
    return None


def row_link(r):
    """This row's bet link, or None when its line or book is no longer the one linked
    (cards copy a row and move its line)."""
    k = r.get("bet_link") if isinstance(r, dict) else None
    if isinstance(k, dict) and k.get("url") and k.get("book") == r.get("book") \
            and k.get("point") == r.get("point"):
        return k["url"]
    return None


def slim_raw(ev, regions):
    """Just the odds analyze() needs, kept with the board so a refresh can re-pull only what moved.
    Links are kept only for books he can bet at: the other books' would double the size."""
    mine = my_books()
    link = lambda o, m, b: ({"link": u} if b["key"] in mine and (u := bet_link(o, m, b)) else {})
    return {"regions": regions, "bookmakers": [
        {"key": b["key"], "title": b["title"], "last_update": b.get("last_update"),
         "markets": [{"key": m["key"], "last_update": m.get("last_update"),
                      "outcomes": [{**{k: o[k] for k in ("name", "description", "price", "point") if k in o},
                                    **link(o, m, b)}
                                   for o in m.get("outcomes", [])]} for m in b.get("markets", [])]}
        for b in (ev or {}).get("bookmakers", [])]}


def load_raw(event_id):
    if not SB_ON:
        return None
    try:
        got = sb("GET", "props_board", params={"select": "raw,pulled_at", "event_id": f"eq.{event_id}"}) or []
    except Exception as _exc:
        log_fail("core", _exc)
        return None
    return (got[0].get("raw"), got[0].get("pulled_at")) if got and got[0].get("raw") else None


def refresh_game(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=False, team_props=None):
    """🔄 that only re-pulls what changed. One 1-credit call says when each book last updated each
    market; only markets that moved since the saved pull (or weren't in it) are pulled again, and
    the rest come from the saved odds. Falls back to a full pull without saved odds."""
    key = SPORTS[sport][0]
    regions = regions_for(sharp, exchanges)
    mk = wanted_markets(sport, markets, alts, team_props)
    saved = load_raw(g["id"])
    if not saved or saved[0].get("regions") != regions:
        gv = load_game(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=alts, team_props=team_props)
        gv["refresh"] = {"full": True, "changed": mk, "kept": []}
        return gv
    raw, pulled_at = saved
    since = ts(pulled_at) - timedelta(minutes=1)
    info, credits = get(f"{BASE}/{key}/events/{g['id']}/markets", apiKey=odds_key(), **scope_params(regions))
    if not isinstance(info, dict) or not any(b.get("markets") for b in info.get("bookmakers") or []):
        # An empty reply is not "nothing moved": it would stamp the old prices
        # as a new pull, and the age limit would then drop every one of them.
        gv = load_game(sport, g, markets, sharp, exchanges, stale_min, min_prob, alts=alts, team_props=team_props)
        gv["refresh"] = {"full": True, "changed": mk, "kept": []}
        return gv
    moved = {m["key"] for b in (info or {}).get("bookmakers", []) for m in b.get("markets", [])
             if m.get("last_update") and ts(m["last_update"]) > since}
    have = {m["key"] for b in raw["bookmakers"] for m in b["markets"]}
    offered = {m["key"] for b in (info or {}).get("bookmakers", []) for m in b.get("markets", [])}
    changed = [m for m in mk if m in moved or (m not in have and m in offered)]
    if changed:
        ev, credits = get(f"{BASE}/{key}/events/{g['id']}/odds", apiKey=odds_key(), **scope_params(regions),
                          markets=",".join(changed), oddsFormat="american", includeLinks="true")
        new = slim_raw(ev, regions)
        books = {b["key"]: dict(b, markets=[m for m in b["markets"] if m["key"] not in changed])
                 for b in raw["bookmakers"]}
        for b in new["bookmakers"]:
            nb = books.setdefault(b["key"], dict(b, markets=[]))
            nb["markets"] += b["markets"]
            nb["last_update"] = b.get("last_update") or nb.get("last_update")
        raw = {"regions": regions, "bookmakers": [b for b in books.values() if b["markets"]]}
    raw["bookmakers"] = [dict(b, markets=[m for m in b["markets"] if m["key"] in mk]) for b in raw["bookmakers"]]
    gv = process_game(sport, g, raw, credits, markets, stale_min, min_prob, True, raw)
    gv["refresh"] = {"full": False, "changed": changed, "kept": [m for m in mk if m not in changed]}
    return gv


@_pricing
def process_game(sport, g, ev, credits, markets, stale_min, min_prob, save, raw=None):
    """Everything after the odds: fair prices, context, the 5 gates, the sim. Uses no credits."""
    pull_progress.step("news")
    espn = SPORTS[sport][1]
    g = dict(g, _start=ts(g["commence_time"]))
    if isinstance(ev, dict) and not ev.get("commence_time"):
        ev = {**ev, "commence_time": g["commence_time"]}
    try:  # Underdog's lines ride along as a low-weight line source (underdog_feed)
        import underdog_feed
        ev = underdog_feed.inject(ev, sport)
    except Exception as _exc:
        log_fail("underdog lines", _exc, optional=True)
    got, stale = analyze(ev, sport, stale_min)
    base = {"game": f"{g['away_team']} @ {g['home_team']}",
            "time": g["_start"].astimezone(LOCAL_TZ).strftime("%a %-I:%M %p"),
            "sport": sport, "event_id": g["id"], "home": g["home_team"],
            "away": g["away_team"], "commence": g["commence_time"]}
    rows = [{**base, **r} for r in got]
    try:
        kalshi_client.attach(rows, kalshi_board(sport), _team_abbr(sport))
    except Exception as exc:
        log_fail("kalshi attach", exc)
    ctx = game_context(sport, espn, [g])
    inj = injuries(espn, tuple(sorted({g["home_team"], g["away_team"]})))
    pulled_now = datetime.now(timezone.utc).isoformat()
    for r in rows:
        r["time"] = ctx.get(g["id"], {}).get("listed") or r["time"]
        r["_board_pulled_at"] = pulled_now
        # Injury list is cached <=15m in core.injuries; stamp pull time so the
        # 60m PLAY cap is absolute rather than relative.
        r["_injury_at"] = pulled_now if isinstance(inj, list) else None
    _snap = line_moves([r for r in rows if not r.get("alt")]) or {}
    add_flags(rows, inj, ctx)
    add_recent([r for r in rows if r["market"] in TEAM_MARKETS], sport, ctx)
    apply_checks(rows, sport, ctx, inj, min_prob)
    # The save result travels with the board: alerting on a PLAY whose
    # save failed re-alerts it every pull (known_verdicts never sees it),
    # so jobs/pull.py must be able to tell "saved" from "save failed".
    # One logged pick per combined card: the headline (most likely to
    # hit) option. Logging every PLAY/HIGH line counted one prop three
    # times in the record. Every other row still refreshes, so a line
    # highlighted before it stopped being the headline (or downgraded)
    # stops counting as a PLAY instead of lingering in the record.
    pull_progress.step("save")
    _cards = combine_cards(rows)
    _headline_pks = {pk(r) for r in _cards}
    save_error = log_picks(
        [r for r in _cards if r["verdict"] in ("PLAY", "HIGH")],
        # Non-headline lines refresh as NO: they are options on the card,
        # not separate highlighted picks, so a previously logged alt-line
        # PLAY downgrades instead of double-counting beside the headline.
        refresh=[r if pk(r) in _headline_pks else {**r, "verdict": "NO"}
                 for r in rows if pk(r) not in _headline_pks
                 or r["verdict"] not in ("PLAY", "HIGH")])
    pulled = datetime.now(timezone.utc)
    gv = {"id": g["id"], "sport": sport, "game": {k: v for k, v in g.items() if k != "_start"},
          "rows": rows, "ctx": ctx, "inj": inj, "credits": credits, "stale": stale,
          "pulled": pulled.isoformat(), "min_prob": min_prob, "markets": tuple(markets), "raw": raw,
          "save_error": save_error,
          "snapshots_saved": _snap.get("saved", 0)}
    if _snap.get("error"):
        gv["save_error"] = "; ".join(
            x for x in (gv["save_error"],
                        f"line snapshots: {_snap['error']}") if x)
    if save and not save_board(gv):
        gv["save_error"] = "; ".join(
            x for x in (gv["save_error"], "board save failed") if x)
    return gv


# ---------- board payload compaction (stored rows v2) ----------
# Lives in board_pack.py; imported at the top of this file.


BOARD_SAVE_TRIES = 2      # each payload (with raw, then without) gets a second try
BOARD_SAVE_WAIT_S = 5


def save_board(gv):
    """Persist the board; True when saved (or when the post-tip guard
    deliberately keeps the last pre-game board), False on failure --
    the failure used to be swallowed, so a pull could report success
    with nothing saved."""
    if not SB_ON:
        return False
    g = gv["game"]
    # A post-tip pull must not overwrite the last pre-game board:
    # grade_boards grades that board into props_outcomes, and an in-play
    # board destroys the closing read (leakage guards then exclude the
    # game from learning entirely).
    try:
        old = sb("GET", "props_board", params={
            "select": "pulled_at,commence_time",
            "event_id": f"eq.{gv['id']}"}) or []
        old_pulled = pricing.instant(old[0].get("pulled_at")) if old else None
        new_pulled = pricing.instant(gv.get("pulled"))
        # Concurrency/idempotency: a slower older pull (or a rerun)
        # must not overwrite a newer board another run already saved.
        if old_pulled is not None and new_pulled is not None \
                and old_pulled >= new_pulled:
            return True
        # No prices came back (books paused, or an empty reply): keep the last
        # board that had some. Its own pull time still shows how old it is.
        if old and not gv.get("rows"):
            return True
        if new_pulled is not None and pricing.instant(g.get("commence_time")) is not None \
                and new_pulled >= pricing.instant(g["commence_time"]) \
                and old_pulled is not None \
                and old_pulled < pricing.instant(g["commence_time"]):
            return True
    except Exception as _exc:
        log_fail("core.save_board", _exc)
    row = {"event_id": gv["id"], "sport": gv["sport"], "game": f"{g['away_team']} @ {g['home_team']}",
           "home_team": g["home_team"], "away_team": g["away_team"],
           "commence_time": g["commence_time"], "pulled_at": gv["pulled"],
           "rows": compress_board_rows(pack_board_rows(
               json.loads(json.dumps(gv["rows"], default=str)))),
           "ctx": json.loads(json.dumps({"ctx": gv["ctx"], "inj": gv["inj"],
                                         "markets": list(gv["markets"])}, default=str))}
    for extra in ([{"raw": gv["raw"]}] if gv.get("raw") else []) + [{}]:  # without raw if that fails
        for attempt in range(BOARD_SAVE_TRIES):
            try:
                sb("POST", "props_board", params={"on_conflict": "event_id"},
                   prefer="resolution=merge-duplicates,return=minimal", json=[{**row, **extra}])
                return True
            except Exception as _exc:
                log_fail("core", _exc)
                # A database timeout while another job is busy (Dec 17,
                # 9:06 PM: the history archive) usually clears in seconds.
                if attempt + 1 < BOARD_SAVE_TRIES:
                    time.sleep(BOARD_SAVE_WAIT_S)
    return False


# Boards are read a few at a time. A night of NBA boards is ~24 MB of
# rows, and asking for all of them in one request ran past the
# database's 8-second limit (Dec 16, 2 PM pull: HTTP 500, NBA skipped).
BOARD_LOAD_CHUNK = 3


# Saved boards already downloaded by this process, still compressed (an NBA
# board is ~0.5 MB here, several MB once opened). A board only changes when a
# new pull saves it with a new pulled_at, and every read checks pulled_at
# first, so an entry can never hide a newer board. Moving between pages used
# to download the same boards again each time; Explore did it on every tap.
BOARD_STORE_BYTES = 24 * 1024 * 1024
_BOARD_STORE = {}   # event_id -> (pulled_at, row, bytes), oldest use first
_BOARD_STORE_LOCK = threading.Lock()


def _board_store_get(eid, pulled):
    if not pulled:
        return None
    with _BOARD_STORE_LOCK:
        hit = _BOARD_STORE.get(eid)
        if not hit or hit[0] != pulled:
            return None
        _BOARD_STORE[eid] = _BOARD_STORE.pop(eid)
        return {**hit[1], "ctx": copy.deepcopy(hit[1].get("ctx"))}


def _board_store_put(b):
    """Keep one downloaded board. Only the compressed format: nothing can edit it in place."""
    rows = b.get("rows") if isinstance(b, dict) else None
    if not (isinstance(rows, dict) and rows.get("v") == 3 and isinstance(rows.get("z"), str)
            and b.get("event_id") and b.get("pulled_at")):
        return
    ctx = copy.deepcopy(b.get("ctx"))
    try:
        size = len(rows["z"]) + 2 * len(json.dumps(ctx, default=str))
    except Exception:
        return
    with _BOARD_STORE_LOCK:
        _BOARD_STORE.pop(b["event_id"], None)
        _BOARD_STORE[b["event_id"]] = (b["pulled_at"], {**b, "ctx": ctx}, size)
        total = sum(v[2] for v in _BOARD_STORE.values())
        while _BOARD_STORE and total > BOARD_STORE_BYTES:
            total -= _BOARD_STORE.pop(next(iter(_BOARD_STORE)))[2]


def _board_store_clear():
    with _BOARD_STORE_LOCK:
        _BOARD_STORE.clear()


_BOARD_LISTS = {}   # (sport, ids, limit) -> (read at, [{event_id, pulled_at}]); used once, by the load that follows


def _board_ids(event_ids):
    return list(dict.fromkeys(str(i) for i in event_ids if i))[:60] if event_ids else None


def _list_boards(sport, event_ids):
    base = {"sport": f"eq.{sport}", "commence_time": f"gt.{datetime.now(timezone.utc).isoformat()}"}
    if event_ids:
        base["event_id"] = f"in.({','.join(event_ids)})"
    return [b for b in sb("GET", "props_board", params={
        "select": "event_id,pulled_at", **base, "order": "commence_time.asc"}) or [] if b.get("event_id")]


def prefetch_boards(wants):
    """Download several leagues' saved boards side by side, so the load_boards()
    calls that follow find them in memory. wants: [(sport, event_ids or None, limit)].
    Boards stay compressed here (about a tenth of their opened size). Never
    raises: anything that fails is simply read again, and reported, by load_boards."""
    if not SB_ON or not wants:
        return
    _rss = rss_mb()
    if _rss is not None and _rss >= memory_thresholds()[0]:
        return   # near the memory limit: let load_boards read them one at a time

    def listing(want):
        sport, event_ids, limit = want
        event_ids = _board_ids(event_ids)
        try:
            got = _list_boards(sport, event_ids)
        except Exception:
            return []
        _BOARD_LISTS[(sport, tuple(event_ids or ()))] = (time.time(), got)
        got = got[:max(1, int(limit))] if limit else got[:60 if event_ids else 20]
        return [b["event_id"] for b in got if _board_store_get(b["event_id"], b.get("pulled_at")) is None]

    def download(chunk):
        try:
            for b in sb("GET", "props_board", params={
                    "select": BOARD_COLS, "event_id": f"in.({','.join(chunk)})"}) or []:
                _board_store_put(b)
        except Exception:
            pass
    with ThreadPoolExecutor(4) as ex:
        need = [i for ids in ex.map(listing, wants) for i in ids]
        list(ex.map(download, [need[i:i + BOARD_LOAD_CHUNK] for i in range(0, len(need), BOARD_LOAD_CHUNK)]))


BOARD_COLS = "event_id,sport,home_team,away_team,commence_time,pulled_at,rows,ctx"


def load_boards(sport, event_ids=None, strict=False, limit=None):
    """Stored boards for upcoming games: {event_id: gv}.

    Lists the matching boards first (ids only), then reads their rows
    BOARD_LOAD_CHUNK at a time; a chunk that fails is retried one board
    at a time. strict: raise if any board still can't be read, so the
    odds pull skips the sport instead of re-buying boards it already has."""
    if not SB_ON:
        return {}
    # Hard caps (OOM prevention): an unscoped call used to load every
    # upcoming board for the sport. Nearest-20 by default; an explicit
    # id list (Tonight's slate) is capped at 60 games.
    if event_ids:
        event_ids = list(dict.fromkeys(str(i) for i in event_ids if i))[:60]
    elif not limit:
        limit = 20
    memory_guard_check()
    try:
        ahead = _BOARD_LISTS.pop((sport, tuple(event_ids or ())), None)
        listed = ahead[1] if ahead and time.time() - ahead[0] < 5 else _list_boards(sport, event_ids)
        ids = [b["event_id"] for b in listed]
    except Exception as _exc:
        log_fail("core", _exc)
        if strict: raise
        return {}
    if limit:
        ids = ids[:max(1, int(limit))]
    order = list(ids)
    stamps = {b["event_id"]: b.get("pulled_at") for b in listed}
    held = {i: b for i in ids if (b := _board_store_get(i, stamps.get(i))) is not None}
    ids = [i for i in ids if i not in held]
    def read(chunk):
        return sb("GET", "props_board", params={
            "select": BOARD_COLS, "event_id": f"in.({','.join(chunk)})"}) or []

    # Chunks read concurrently (max 3 in flight): sequential chunk reads
    # made opening Tonight wait on 3 round-trips of multi-MB boards.
    # Each request is still only BOARD_LOAD_CHUNK boards, so no single
    # query approaches the database statement limit that chunking fixed.
    chunks = [ids[i:i + BOARD_LOAD_CHUNK]
              for i in range(0, len(ids), BOARD_LOAD_CHUNK)]

    def read_chunk(chunk):
        try:
            return read(chunk), None
        except Exception:
            pass  # not logged yet: the one-at-a-time retry usually recovers,
            # and logging here left a stale banner over a loaded board
        rows, failed = [], None
        for eid in chunk:  # one at a time, so one heavy board can't sink the rest
            for attempt in range(2):  # one retry for a transient timeout/5xx
                try:
                    rows += read([eid])
                    break
                except Exception as _exc:
                    status = getattr(_exc, "status_code", None)
                    if attempt == 0 and (status is None or status == 429 or status >= 500):
                        time.sleep(0.4)
                        continue
                    failed = _exc
        if failed is not None:
            log_fail("saved boards", failed)
        return rows, failed

    data, failed = [], None
    # Under memory pressure, read chunks one at a time: 3 concurrent
    # multi-MB board payloads are exactly the transient peak that
    # tipped the app over the limit.
    _rss = rss_mb()
    _workers = 1 if (_rss is not None and _rss >= memory_thresholds()[0]) else 3
    if len(chunks) > 1 and _workers > 1:
        with ThreadPoolExecutor(min(_workers, len(chunks))) as ex:
            results = list(ex.map(read_chunk, chunks))
    else:
        results = [read_chunk(c) for c in chunks]
    for rows, exc in results:
        data += rows
        if exc is not None:
            failed = exc
    for b in data:
        _board_store_put(b)
    if failed is not None and strict:
        raise failed
    data = list(held.values()) + data
    if held:  # keep game-time order when some boards came from memory
        at = {eid: n for n, eid in enumerate(order)}
        data.sort(key=lambda b: at.get(b.get("event_id"), len(at)))
    out = {}
    for b in data:
        extra = b.get("ctx") or {}
        out[b["event_id"]] = {
            "id": b["event_id"], "sport": b["sport"], "rows": unpack_board_rows(b["rows"]),
            "ctx": extra.get("ctx", {}), "inj": extra.get("inj", []), "credits": None, "stale": 0,
            "pulled": b["pulled_at"], "markets": tuple(extra.get("markets", [])), "min_prob": None,
            "game": {"id": b["event_id"], "home_team": b["home_team"], "away_team": b["away_team"],
                     "commence_time": b["commence_time"]}}
    if failed is None:
        clear_where("core.read_chunk", "saved boards")
    trim_memory()
    return out


def board_ages(sport, event_ids):
    """{event_id: {"id", "pulled"}} for saved upcoming boards, without
    their rows: enough for board_age_min() and "is there a board yet".
    Auto-pull used to download every full board (MBs each) only to read
    pulled_at, then threw them away whenever something needed a pull."""
    if not SB_ON or not event_ids:
        return {}
    ids = list(dict.fromkeys(str(i) for i in event_ids if i))[:60]
    got = sb("GET", "props_board", params={
        "select": "event_id,pulled_at", "sport": f"eq.{sport}",
        "event_id": f"in.({','.join(ids)})"}) or []
    return {b["event_id"]: {"id": b["event_id"], "pulled": b["pulled_at"]}
            for b in got if isinstance(b, dict) and b.get("event_id") and b.get("pulled_at")}


def board_age_min(gv):
    return (datetime.now(timezone.utc) - ts(gv["pulled"])).total_seconds() / 60


def refresh_due_games(games, boards, now=None):
    """Tonight games whose saved board is stale enough to re-pull, nearest
    first. Thresholds mirror auto-pull's near-start rules (<=90m out and
    >=20m old; <=3h out and >45m old, the PLAY freshness cap) plus a
    manual-refresh tier for later tonight (>60m old, within 12h) so one
    tap can freshen a whole evening slate. Started games and games with
    no board yet are excluded (missing boards have their own pull)."""
    now = now or datetime.now(timezone.utc)
    due = []
    for g in games or []:
        b = (boards or {}).get(g.get("id"))
        if not b:
            continue
        try:
            mins = (ts(g["commence_time"]) - now).total_seconds() / 60
            age = (now - ts(b["pulled"])).total_seconds() / 60
        except Exception:
            continue
        if mins <= 0:
            continue
        if ((mins <= 90 and age >= 20) or (90 < mins <= 180 and age > 45)
                or (180 < mins <= 720 and age > 60)):
            due.append(g)
    return sorted(due, key=lambda g: g["commence_time"])


_DAY_LIMITS = {}  # sports day -> (read at, {pick_key: units})


def day_stake_limits(day, fresh=False):
    """{pick_key: units} for one sports day (6 AM to 6 AM Eastern) once every
    saved PLAY, in every league, shares the profile's day cap. Read at most
    once a minute. {} (no change to any stake) when the picks can't be read."""
    if not SB_ON:
        return {}
    hit = _DAY_LIMITS.get(day)
    if hit and not fresh and time.time() - hit[0] <= 60:
        return hit[1]
    lo = datetime(day.year, day.month, day.day, 6, tzinfo=LOCAL_TZ)
    hi = lo + timedelta(days=1)
    try:
        plays = _paged("props_picks", {
            "select": "pick_key,units,ev,commence_time", "verdict": "eq.PLAY", "units": "gt.0",
            "and": f"(commence_time.gte.{lo.astimezone(timezone.utc).isoformat()},"
                   f"commence_time.lt.{hi.astimezone(timezone.utc).isoformat()})",
            "order": "pick_key.asc"}, strict=True)
        limits = learn_mod.day_limits(plays, active_profile().get("day_cap"), datetime.now(timezone.utc))
    except Exception as _exc:
        log_fail("daily stake cap", _exc, optional=True)
        limits = {}
    if len(_DAY_LIMITS) > 6:
        _DAY_LIMITS.clear()
    _DAY_LIMITS[day] = (time.time(), limits)
    return limits


def cap_day_units(rows, fresh=False):
    """Trim PLAY stakes to the day cap, in place. The verdict stays PLAY: the
    bet is still good, there is just no room left for it today."""
    asked = set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        r.pop("day_capped", None)
        if r.get("verdict") != "PLAY" or not (_num(r.get("units")) or 0) > 0:
            continue
        start = pricing.instant(r.get("commence") or r.get("commence_time"))
        if start is None:
            continue
        day = (start.astimezone(LOCAL_TZ) - timedelta(hours=6)).date()
        limit = day_stake_limits(day, fresh=fresh and day not in asked).get(pk(r))
        asked.add(day)
        if limit is not None and limit < r["units"]:
            r["units"], r["day_capped"] = limit, True
    return rows


def rejudge(gv, min_prob):
    """Re-apply the profile. Justin's checks are re-run when the board stored their inputs."""
    prof = active_profile()
    for r in gv["rows"]:
        if gv.get("pulled"):
            r.setdefault("_board_pulled_at", gv["pulled"])
            r["_board_pulled_at"] = gv["pulled"]
            r.setdefault("_injury_at", gv["pulled"])
        if r.get("gates"):
            set_verdict(r, min_prob)
        if prof["id"] == "justin" and r.get("_profile_stamped"):
            gates.evaluate(r, prof)
            gates.justin_verdict(r)
        elif prof["id"] != "justin":
            r.pop("profile_checks", None)
    if prof["id"] == "justin":
        learn_mod.size_rows(gv["rows"], prof,
                            headline_keys={pk(r) for r in combine_cards(gv["rows"])})
        cap_day_units(gv["rows"])
    gv["min_prob"] = min_prob
    return gv


def _kalshi_series_of(quote):
    ticker = str((quote or {}).get("series_ticker") or (quote or {}).get("ticker") or "")
    return ticker.split("-")[0]


def _kalshi_mark_stale(quotes):
    out = []
    for q in quotes or []:
        if not isinstance(q, dict):
            continue
        row = dict(q)
        row["stale"] = True
        out.append(row)
    return out


def _kalshi_retain_failed(sport, quotes, failed):
    """Keep last-good quotes for series that failed this pull, marked stale."""
    last = _KALSHI_LAST_GOOD.get(sport) or []
    if not failed or not last:
        return list(quotes or [])
    failed = {str(s) for s in failed}
    kept = [q for q in quotes or [] if _kalshi_series_of(q) not in failed]
    retained = _kalshi_mark_stale(
        [q for q in last if isinstance(q, dict) and _kalshi_series_of(q) in failed])
    return kept + retained


@cache(120, max_entries=8, max_bytes=6*1024*1024)
def kalshi_board(sport):
    """Open Kalshi markets for this sport. Warnings are kept for the stale-data badge.

    A failed or partial refresh never replaces last-good quotes with an empty
    or holey board: retained quotes keep their original timestamp and stale=True.
    """
    global KALSHI_WARNINGS
    last = list(_KALSHI_LAST_GOOD.get(sport) or [])
    try:
        quotes, warnings = kalshi_client.load(sport)
    except Exception as exc:
        log_fail("kalshi board", exc)
        KALSHI_WARNINGS = [redact(exc)]
        if last:
            return _kalshi_mark_stale(last)
        return []
    failed = list(getattr(kalshi_client, "LAST_FAILED_SERIES", None) or [])
    KALSHI_WARNINGS = warnings
    for w in warnings:
        log_fail("kalshi", Exception(w))
    if failed:
        quotes = _kalshi_retain_failed(sport, quotes, failed)
        if not quotes and last:
            quotes = _kalshi_mark_stale(last)
    elif not quotes and last and warnings:
        # Total miss with warnings: keep the last good board instead of caching [].
        quotes = _kalshi_mark_stale(last)
    fresh = [q for q in quotes if isinstance(q, dict) and not q.get("stale")]
    if fresh:
        failed_set = {str(s) for s in failed}
        retained = [q for q in last if isinstance(q, dict) and _kalshi_series_of(q) in failed_set]
        _KALSHI_LAST_GOOD[sport] = fresh + retained
    elif quotes:
        _KALSHI_LAST_GOOD[sport] = last or quotes
    return quotes


def _team_abbr(sport):
    try:
        from bsim.data import TEAMS
        return TEAMS.get(sport) or {}
    except Exception as exc:
        log_fail("team abbreviations", exc)
        return {}



def save_imported_picks(rows):
    """Best-effort insert into props_picks. Returns an error string, or None."""
    if not SB_ON:
        return "Turn on Supabase to save the log. The ROI panel above still works."
    payload = []
    for i, r in enumerate(rows):
        if r.get("result") not in ("win", "loss", "void"):
            continue
        payload.append({
            "pick_key": f"csv|{r.get('date')}|{r.get('sport')}|{r.get('game')}|{r.get('selection')}|{r.get('market')}|{r.get('side')}|{r.get('point')}|{i}",
            "sport": r.get("sport") or "",
            "event_id": "csv",
            "game": r.get("game") or "",
            "home_team": "",
            "away_team": "",
            "commence_time": (r.get("date") or "1970-01-01") + "T00:00:00+00:00",
            "market": r.get("market") or "",
            "selection": r.get("selection") or "",
            "side": r.get("side") or "",
            "point": r.get("point"),
            "prob": None,
            "price": r.get("price"),
            "book": r.get("book") or "",
            "ev": None,
            "verdict": "HIST",
            "result": r.get("result"),
        })
    if not payload:
        return "Nothing settled to save."
    try:
        for i in range(0, len(payload), 400):
            sb("POST", "props_picks", params={"on_conflict": "pick_key"}, json=payload[i:i + 400],
               prefer="resolution=merge-duplicates,return=minimal")
    except Exception as exc:
        log_fail("import picks", exc)
        return f"Couldn't save the log: {redact(exc)}"
    return None


# ---------- parlays (correlation-aware) ----------
def pk(r):
    return f"{r['event_id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}"


def board_rows_for(boards, name, market, nxt=None, team_name=None):
    """{side: row} for this player + market from ONE board game, or None.

    Pinned to the player's next game when nxt (model.next_game dict) is
    known: the opponent must be in the row's game and the board game's
    start must be the nearest to nxt's date (a doubleheader's game 2 and
    tomorrow's rematch must not bleed into tonight's check). A board game
    more than 12h from the next game is a different game, not a match.
    Without nxt, the earliest-starting matching game wins."""
    by_event = {}
    for gv in boards or []:
        for r in (gv or {}).get("rows") or []:
            if r.get("market") != market or r.get("alt"):
                continue
            if pkey(r.get("selection") or "") != pkey(name or ""):
                continue
            by_event.setdefault(r.get("event_id"), {})[r.get("side")] = r
    if not by_event:
        return None
    def start_of(rows):
        r = next(iter(rows.values()))
        try:
            return ts(r.get("commence"))
        except Exception:
            return None
    cands = list(by_event.values())
    if nxt and nxt.get("date"):
        try:
            want = ts(nxt["date"])
        except Exception:
            want = None
        opp = tkey(nxt.get("opp_name") or "")
        if opp:
            cands = [rows for rows in cands
                     if opp in {tkey(next(iter(rows.values())).get("home") or ""),
                                tkey(next(iter(rows.values())).get("away") or "")}]
        if want is not None:
            cands = [rows for rows in cands if start_of(rows) is not None
                     and abs((start_of(rows) - want).total_seconds()) <= 12 * 3600]
            if not cands:
                return None
            return min(cands, key=lambda rows: abs((start_of(rows) - want).total_seconds()))
    if not cands:
        return None
    far = datetime.max.replace(tzinfo=timezone.utc)
    return min(cands, key=lambda rows: start_of(rows) or far)


def conflict(a, b):
    """True if two legs can never both win."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    if str(a.get("event_id")) != str(b.get("event_id")) or a.get("market") != b.get("market"):
        return False
    bm = base_market(a.get("market") or "")
    if bm == "Moneyline":
        return a.get("side") != b.get("side")
    if bm == "Spread":
        pa, pb = _num(a.get("point")), _num(b.get("point"))
        return a.get("side") != b.get("side") and pa is not None and pb is not None \
            and pa + pb <= 0
    if pkey(str(a.get("selection") or "")) != pkey(str(b.get("selection") or "")) \
            or a.get("side") == b.get("side"):
        return False
    over, under = (a, b) if a.get("side") in ("Over", "Yes") else (b, a)
    po, pu = _num(over.get("point")), _num(under.get("point"))
    return po is not None and pu is not None and po >= pu


SCORING = {"Points", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "3PM", "Pass Yds", "Rec Yds", "Rush Yds",
           "Rush+Rec Yds", "Receptions", "Pass TDs", "Completions", "Goals", "Shots on Goal",
           "PP Points", "Anytime TD", "Hits", "Total Bases"}
PASS_CATCH = ({"Pass Yds", "Pass TDs", "Completions"}, {"Rec Yds", "Receptions", "Rush+Rec Yds"})


def _dir(r):
    return -1 if r["side"] in ("Under", "No") else 1


def leg_corr_kind(a, b):
    """(starting correlation, kind) for two legs winning. Positive = they tend to win together.
    Built from how the stats are related. learn() can rescale a kind from graded results."""
    if not isinstance(a, dict) or not isinstance(b, dict) \
            or str(a.get("event_id")) != str(b.get("event_id")):
        return 0.0, None
    a = {**a, "market": a.get("market") or "", "side": a.get("side") or "",
         "selection": a.get("selection") or ""}
    b = {**b, "market": b.get("market") or "", "side": b.get("side") or "",
         "selection": b.get("selection") or ""}
    ta, tb = a["market"] in TEAM_MARKETS, b["market"] in TEAM_MARKETS
    if ta and tb:
        (pa, ba), (pb, bb) = split_market(a["market"]), split_market(b["market"])
        same_p = 1.0 if pa == pb else 0.6
        if {ba, bb} <= {"Moneyline", "Spread"}:
            same = same_side_team(a["side"], b["side"], a.get("home"), a.get("away"))
            return (0.8 if same else -0.8) * same_p, "team_sides"
        if ba in ("Game Total", "Team Total") and bb in ("Game Total", "Team Total"):
            if ba == bb == "Team Total" and not same_side_team(
                    a["selection"], b["selection"], a.get("home"), a.get("away")):
                rho = 0.35  # two different teams' totals share pace, not identity
            else:
                rho = 0.75 if ba == bb else 0.6
            return rho * same_p * _dir(a) * _dir(b), "team_totals"
        if {ba, bb} & {"Team Total"} and {ba, bb} & {"Moneyline", "Spread"}:
            tt, sd_ = (a, b) if ba == "Team Total" else (b, a)
            mine = same_side_team(tt["selection"], sd_["side"], tt.get("home"), tt.get("away"))
            return (0.35 if mine else -0.35) * same_p * _dir(tt), "total_and_side"
        return 0.0, None
    if ta or tb:
        team, pl = (a, b) if ta else (b, a)
        if base_market(team["market"]) == "Team Total":
            mine = _player_on_team(pl, team, team["selection"])
            rho = (0.35 if mine else 0.05) if pl["market"] in SCORING else 0.05
            return rho * _dir(team) * _dir(pl), "team_total_player"
        if base_market(team["market"]) == "Game Total":
            rho = 0.3 if pl["market"] in SCORING else 0.1
            return rho * _dir(team) * _dir(pl), "game_total_player"
        mine = _player_on_team(pl, team, team["side"])
        rho = 0.15 if pl["market"] in SCORING else 0.05
        return (rho if mine else -rho / 2) * _dir(pl), "side_player"
    if pkey(a["selection"]) == pkey(b["selection"]) and a["selection"]:
        ma, mb = a["market"], b["market"]
        related = ma in mb or mb in ma or "+" in ma + mb
        return (0.75 if related else 0.35) * _dir(a) * _dir(b), ("player_related" if related else "player_other")
    teammates = a.get("team") and a.get("team") == b.get("team")
    if teammates and ((a["market"] in PASS_CATCH[0] and b["market"] in PASS_CATCH[1]) or
                      (b["market"] in PASS_CATCH[0] and a["market"] in PASS_CATCH[1])):
        return 0.45 * _dir(a) * _dir(b), "pass_catch"
    if teammates:
        return (-0.08 if a["market"] == b["market"] else 0.03) * _dir(a) * _dir(b), "teammates"
    return 0.08 * _dir(a) * _dir(b), "opponents"  # opponents: shared pace


CORR_SCALE = {}  # kind -> learned multiplier on the starting correlation (1 = unchanged)


def leg_corr(a, b):
    """Correlation between two legs winning (same game only), after any learned rescale."""
    rho, kind = leg_corr_kind(a, b)
    return max(-0.95, min(0.95, rho * CORR_SCALE.get(kind, 1.0))) if rho else 0.0


def _leg_name(r):
    """'Tatum over 24.5 Points' / 'Celtics -4.5' / 'the over 220.5' in plain words."""
    mk, side, pt = r["market"], r["side"], r.get("point")
    period, bm = split_market(mk)
    pre = f" ({period})" if period else ""
    if bm == "Game Total":
        return (f"the game {side.lower()} {pt:g}" if pt is not None else f"the game {side.lower()}") + pre
    if bm == "Team Total":
        return f"{r['selection'].split()[-1]} {side.lower()} {pt:g} points" if pt is not None else r["selection"]
    if bm == "Moneyline":
        return f"{side} to win" + pre
    if bm == "Spread":
        return (f"{side} {'+' if (pt or 0) > 0 else ''}{pt:g}" if pt is not None else f"{side} to cover") + pre
    who = r["selection"].split()[-1] if " " in r["selection"] else r["selection"]
    if side in ("Yes", "No"):
        return f"{who} {'' if side == 'Yes' else 'no '}{mk}"
    return f"{who} {side.lower()} {pt:g} {mk}" if pt is not None else f"{who} {side.lower()} {mk}"


def leg_link(a, b):
    """(correlation, plain-words reason) for two same-game legs, or None when they barely affect
    each other. Mirrors leg_corr so the words match the math."""
    rho = leg_corr(a, b)
    if abs(rho) < 0.1:
        return None
    A, B = _leg_name(a), _leg_name(b)
    up = rho > 0
    ta, tb = a["market"] in TEAM_MARKETS, b["market"] in TEAM_MARKETS
    if ta and tb and {base_market(a["market"]), base_market(b["market"])} & {"Game Total", "Team Total"}:
        why = (f"{A} and {B} both depend on how much scoring there is, so they tend to hit together."
               if up else f"{A} and {B} pull in different directions on the score.")
    elif ta and tb:
        why = (f"{A} and {B} both need the same team to win, so when one hits the other usually does."
               if up else f"{A} and {B} back opposite teams, so one hitting makes the other very unlikely.")
    elif ta or tb:
        team, pl = (a, b) if ta else (b, a)
        T, P = _leg_name(team), _leg_name(pl)
        if base_market(team["market"]) in ("Game Total", "Team Total"):
            if up:
                why = (f"A high-scoring game helps both {T} and {P}." if _dir(team) > 0 else
                       f"A low-scoring game helps both {T} and {P}.")
            else:
                why = (f"{T} needs lots of scoring, but {P} needs a quiet night from him." if _dir(team) > 0 else
                       f"{T} needs a low-scoring game, but {P} needs a big night from him.")
        else:
            why = (f"If the {team['side'].split()[-1]} win, {P.split()[0]} probably played well, so these lean together."
                   if up else f"{P} and {T} pull in different directions.")
    elif a["selection"] == b["selection"]:
        who = A.split()[0]
        why = (f"Same player: if {who} has a big night, both tend to hit. If he has a bad one, both miss."
               if up else f"Same player in opposite directions: a big night from {who} helps one leg and hurts the other.")
    else:
        why = (f"Same team's passer and receiver: {A.split()[0]}'s yards and {B.split()[0]}'s yards rise and fall together."
               if up else f"{A} and {B}: the passing game going one way helps one leg and hurts the other.")
    why = why[0].upper() + why[1:]
    strength = "strongly" if abs(rho) >= 0.5 else "somewhat" if abs(rho) >= 0.25 else "slightly"
    return rho, A, B, why, strength


PARLAY_METHOD = {"last": None}  # "sim" when same-game legs were priced from the game simulation


def parlay_detail(legs, sims=40000, dec=None):
    """Push-correct parlay pricing. Leg probs p are push-CONDITIONAL and
    q is each leg's push chance, so a leg wins outright with w=(1-q)p,
    pushes (refunds that leg, parlay continues at the reduced payout)
    with q, and loses otherwise. Returns a dict:

      prob       P(every leg wins outright) -- the full-payout chance
      indep      prob if legs were independent (product of w)
      prob_cond  P(all hit | no pushes), the old parlay_math number
      p_no_loss  P(no leg loses) = prob + push-and-rest-win mass
      book/dec   best single book and its full decimal payout
      ev         expected profit per unit at dec (push subsets priced at
                 the reduced payout), or None with no price
      fair_dec   full-payout decimal that makes ev zero
      method     "indep" | "sim" | "corr"; push_approx when the joint
                 came from sim/corr and the push correction is the
                 approximation prob_cond * prod(1-q) (the joint sim is
                 not a 3-outcome sim), clamped to the Frechet bounds
      approximate  any q estimated/unknown, a model-only leg, or nested
                 legs reduced to the harder one

    Independent legs are exact: ev = prod(w_i d_i + q_i) - 1. With q=0
    everywhere this is identical to the pre-push math. dec overrides the
    book payout (a ticket's actual parlay odds); push subsets then pay
    dec / prod(d_i for pushed legs)."""
    import hashlib
    import numpy as np
    legs = list(legs or [])
    # Identical/nested legs (Over 20.5 + Over 24.5, same player/market)
    # are one event: the joint chance is the harder leg's chance, not a
    # correlation approximation that understates it (0.577 vs true 0.60).
    # Reduce for probability; the book payout below still prices every leg.
    legs = [l for l in legs if isinstance(l, dict)]
    def _pt(l):
        try:
            v = float(l.get("point"))
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) else None
    reduced = {}
    for l in legs:
        key = (str(l.get("event_id")), str(l.get("market") or "").casefold(),
               pkey(str(l.get("selection") or "")), str(l.get("side") or ""))
        pt = _pt(l)
        if key not in reduced or pt is None:
            reduced.setdefault(key, l)
            if pt is None:
                reduced[key] = l
            continue
        cur = _pt(reduced[key])
        if cur is None:
            continue
        harder = pt > cur if l.get("side") in ("Over", "Yes") else pt < cur
        if harder:
            reduced[key] = l
    legs_p = list(reduced.values()) if len(reduced) < len(legs) else legs
    nested = len(legs_p) < len(legs)
    probs, qs, q_src = [], [], []
    for l in legs_p:
        p = canonical_prob(l)
        if p is None:
            p = (l.get("prob") or 0) / 100
        probs.append(min(max(p, 0.001), 0.999))
        q, src = push_info(l)
        qs.append(q or 0.0)
        q_src.append(src)
    ws = [(1 - q) * p for p, q in zip(probs, qs)]
    if probs and (min(probs) < 0.05 or float(np.prod(probs)) < 0.02):
        sims = max(sims, 100000)
    indep_cond = float(np.prod(probs)) if probs else 1.0
    indep = float(np.prod(ws)) if ws else 1.0
    prob_cond = indep_cond
    method = "indep"
    n = len(legs_p)
    groups = defaultdict(list)
    for l in legs_p:
        groups[l.get("event_id")].append(l)
    same_game = n >= 2 and any(len(g) > 1 for g in groups.values())
    sgp_extra = {}
    if same_game:
        bsim_priced = None
        try:
            import bsim_wire
            bsim_priced = bsim_wire.price_parlay_groups(groups, rows=legs_p)
        except Exception as _exc:
            log_fail("core.parlay_detail.bsim", _exc, level="debug")
            bsim_priced = None
        if isinstance(bsim_priced, dict) and bsim_priced.get("ok"):
            joints = bsim_priced.get("joints") or {}
            prob_cond = 1.0
            for e, g in groups.items():
                if len(g) > 1:
                    prob_cond *= float(joints.get(e, 0.0))
                else:
                    prob_cond *= min(max(canonical_prob(g[0]) or (g[0].get("prob") or 0) / 100,
                                         0.001), 0.999)
            method = "bsim"
            sgp_extra = {
                "joint": bsim_priced.get("joint_prob"),
                "independent": bsim_priced.get("independent_prob"),
                "corr_multiplier": bsim_priced.get("corr_multiplier"),
                "sgp_source": "full-roster trials",
                "max_buy_cents": bsim_priced.get("max_buy_cents"),
                "fair_kalshi_cents": bsim_priced.get("fair_kalshi_cents"),
            }
        else:
            import sim
            sims_ok = {e: sim.joint(g, runs=max(10000, sims))
                       for e, g in groups.items() if len(g) > 1}
            if all(v is not None for v in sims_ok.values()):
                prob_cond = 1.0
                for e, g in groups.items():
                    prob_cond *= sims_ok[e] if len(g) > 1 else \
                        min(max(canonical_prob(g[0]) or (g[0].get("prob") or 0) / 100,
                                0.001), 0.999)
                method = "sim"
                sgp_extra = {"sgp_source": "sim.joint"}
            else:
                method = "corr"
                try:
                    C = np.eye(n)
                    for i in range(n):
                        for j in range(i + 1, n):
                            C[i, j] = C[j, i] = leg_corr(legs_p[i], legs_p[j])
                    w_, V = np.linalg.eigh(C)  # make sure it's a valid correlation matrix
                    C = V @ np.diag(np.clip(w_, 1e-6, None)) @ V.T
                    d_ = np.sqrt(np.diag(C))
                    C = C / np.outer(d_, d_)
                    seed_src = "|".join(str(l.get("event_id")) for l in legs)
                    rng = np.random.default_rng(
                        int(hashlib.sha256(seed_src.encode()).hexdigest()[:8], 16))
                    z = rng.multivariate_normal(np.zeros(n), C, size=sims)
                    cut = np.array([N.inv_cdf(p) for p in probs])
                    prob_cond = float((z < cut).all(axis=1).mean())
                except Exception as _exc:
                    log_fail("core.parlay_detail", _exc, level="debug")
                    prob_cond, method = indep_cond, "indep"
    PARLAY_METHOD["last"] = method
    # Nested reduction keeps the harder leg; if its stored chance is
    # corruptly above the easier leg's, the joint still cannot exceed
    # any original leg (Frechet), easier legs included.
    orig_ps = []
    for l in legs:
        p0 = canonical_prob(l)
        if p0 is None:
            p0 = (_num(l.get("prob")) or 0) / 100
        if math.isfinite(p0):
            orig_ps.append(min(max(p0, 0.0), 1.0))
    if orig_ps:
        prob_cond = min(prob_cond, min(orig_ps))
    # Frechet bounds for the outright-win joint: no correlation story can
    # put it outside [max(0, sum(w)-(n-1)), min(w)].
    if ws:
        lo = max(0.0, sum(ws) - (len(ws) - 1))
        hi = min(ws)
        prob = min(max(prob_cond * float(np.prod([1 - q for q in qs])), lo), hi) \
            if method != "indep" else indep
    else:
        prob = 1.0
    # P(no leg loses): exact under independence; correlated keeps the
    # independent push-and-rest-win mass on top of the joint, clamped to
    # the Frechet bounds of the not-lose events.
    if orig_ps:
        prob = min(prob, min(orig_ps))
    rs = [w + q for w, q in zip(ws, qs)]
    p_no_loss_indep = float(np.prod(rs)) if rs else 1.0
    if method == "indep" or not rs:
        p_no_loss = p_no_loss_indep
    else:
        lo = max(prob, sum(rs) - (len(rs) - 1))
        p_no_loss = min(max(prob + (p_no_loss_indep - indep), lo), min(rs), 1.0)
    def _prices(l):
        p = l.get("prices")
        return p if isinstance(p, dict) else {}
    common = set.intersection(*[set(_prices(l)) for l in legs]) if legs else set()
    best_book, best_dec = None, None
    for b in common:  # a parlay has to be placed at ONE book
        dd = 1.0
        for l in legs:
            d = decimal(_prices(l).get(b))
            if not math.isfinite(d) or d <= 1:
                dd = None
                break
            dd *= d
            if dd > 1e15:  # extreme-leg payout: cap, flag approximate
                dd = 1e15
                break
        if dd is not None and (best_dec is None or dd > best_dec):
            best_book, best_dec = b, dd
    # Per-leg decimals for the reduced legs (push subsets pay the product
    # of the legs that did not push).
    leg_decs = []
    for l in legs_p:
        price = (l.get("prices") or {}).get(best_book) if best_book else None
        if price is None:
            price = l.get("price")
        d = decimal(price) if price is not None else float("nan")
        leg_decs.append(d if math.isfinite(d) and d > 1 else None)
    # Push-subset terms under independence: sum over nonempty S of
    # P(S pushes, rest win) * prod_{i not in S} d_i. Exact for indep;
    # the correlated path keeps these terms and only replaces the
    # full-win mass, which is the labeled approximation.
    push_terms = 0.0
    push_ratio = 0.0   # same subsets as a share of an external dec
    if all(d is not None for d in leg_decs) and n > 0:
        # Exact subset sums in O(n): prod(w*d+q)-prod(w*d) expands to
        # every nonempty push subset; the old 2^n enumeration silently
        # dropped push terms entirely past 12 legs.
        push_terms = float(np.prod([w * d + q for w, d, q in zip(ws, leg_decs, qs)])
                           - np.prod([w * d for w, d in zip(ws, leg_decs)]))
        push_ratio = float(np.prod([w + q / d for w, d, q in zip(ws, leg_decs, qs)])
                           - np.prod(ws))
    # Fair full payout D: ev = D*(prob + push_ratio) - 1 (push subsets
    # pay D / prod(pushed leg decs)). The old (1-push_terms)/prob went
    # negative/None once push_terms >= 1 on many-leg parlays.
    fair_dec = 1.0 / (prob + push_ratio) if prob + push_ratio > 0 else None
    use_dec = dec if dec is not None else best_dec
    ev = None
    if use_dec is not None and math.isfinite(use_dec) and use_dec > 1:
        if dec is not None:
            ev = prob * use_dec + use_dec * push_ratio - 1
        elif method == "indep" and not nested and all(d is not None for d in leg_decs):
            ev = float(np.prod([w * d + q for w, d, q in zip(ws, leg_decs, qs)])) - 1 \
                if ws else 0.0
        else:
            ev = prob * use_dec + push_terms - 1
    return {
        "prob": prob, "indep": indep, "prob_cond": prob_cond,
        "indep_cond": indep_cond, "p_no_loss": p_no_loss,
        "book": best_book, "dec": best_dec, "ev": ev, "fair_dec": fair_dec,
        "method": method,
        "push_approx": method != "indep" and any(q > 0 for q in qs),
        "approximate": bool(nested or (best_dec is not None and best_dec >= 1e15)
                            or any(s in ("estimate", "unknown") for s in q_src)
                            or any(l.get("model_only") for l in legs_p)
                            or (any(q > 0 for q in qs)
                                and any(d is None for d in leg_decs))),
        "push_unknown": any(s == "unknown" for s in q_src),
        "push_est": any(s == "estimate" for s in q_src),
        "model_only": sum(1 for l in legs_p if l.get("model_only")),
        "nested": nested,
        "legs": [{"p": p, "q": q, "w": w, "d": d, "q_source": src}
                 for p, q, w, d, src in zip(probs, qs, ws, leg_decs, q_src)],
        "joint": sgp_extra.get("joint", prob),
        "independent": sgp_extra.get("independent", indep),
        "corr_multiplier": sgp_extra.get(
            "corr_multiplier",
            (prob / indep) if indep else None),
        "sgp_source": sgp_extra.get("sgp_source"),
        "max_buy_cents": sgp_extra.get("max_buy_cents"),
        "fair_kalshi_cents": sgp_extra.get("fair_kalshi_cents"),
    }


def parlay_math(legs, sims=40000):
    """(chance all legs win outright, best single book, its decimal odds,
    chance if independent). Push-correct: a whole-line leg that pushes
    does not pay the full payout, so prob is P(all win), not the old
    push-conditional product. parlay_detail() has EV/fair/no-loss."""
    d = parlay_detail(legs, sims=sims)
    return d["prob"], d["book"], d["dec"], d["indep"]


# ---------- bets you actually placed ----------
def _missing_column(e):
    """PostgREST/Postgres 'column does not exist' -- the seen_*/
    executed_at migration (schema chunk 13) has not run yet."""
    t = str(e).lower()
    return ("pgrst204" in t or "42703" in t or "could not find" in t
            or ("column" in t and ("does not exist" in t or "not exist" in t)))


def place_bet(r, stake, price, book, seen_price=None, seen_book=None):
    """Save a placed single. price/book/stake are the EXECUTION values
    Justin actually got; seen_* is what the app showed. ROI/bankroll/
    tendencies read price (execution); model grading reads the pick."""
    if not SB_ON:
        return "Turn on Supabase to track bets."
    try:
        stake_f, price_i = float(stake), int(price)
    except (TypeError, ValueError):
        return "Stake and odds need to be numbers."
    if not math.isfinite(stake_f) or stake_f <= 0 \
            or not pricing.valid_american(price_i):
        return "Stake and odds look off — check them and save again."
    stake, price = stake_f, price_i
    # Idempotency beyond one session: a double-tap / second device /
    # rerun saving the identical bet inside 2 minutes is a duplicate,
    # not a second bet (the app's same-session guard can't see it).
    try:
        recent = sb("GET", "props_bets", params={
            "select": "price,stake,book,created_at",
            "pick_key": f"eq.{pk(r)}", "order": "created_at.desc",
            "limit": "5"}) or []
        for old in recent:
            at = pricing.instant(old.get("created_at"))
            if at is not None and abs((datetime.now(timezone.utc) - at).total_seconds()) <= 120 \
                    and old.get("price") == price \
                    and abs(float(old.get("stake") or 0) - stake) < 0.005 \
                    and (old.get("book") or None) == (book or None):
                return "This bet was already saved."
    except Exception:
        pass  # lookup failure must not lose a real bet
    # Grading reads the pick, so a bet without one stays open forever. Say so
    # instead of reporting "Saved" (save_ticket already stops here too).
    err = log_picks([r])
    if err:
        return f"Bet not saved, try again. {err}"
    row = {"pick_key": pk(r), "sport": r["sport"], "event_id": r["event_id"], "game": r["game"],
           "commence_time": r["commence"], "market": r["market"], "selection": r["selection"],
           "side": r["side"], "point": r["point"], "price": int(price), "book": book,
           "stake": float(stake),
           "seen_price": int(seen_price) if seen_price else None,
           "seen_book": seen_book or None,
           "executed_at": datetime.now(timezone.utc).isoformat()}
    try:
        try:
            sb("POST", "props_bets", prefer="return=minimal", json=[row])
        except Exception as e:
            if not _missing_column(e):
                raise
            # Pre-migration DB: keep the execution price/book/stake
            # (the numbers his ROI needs); only the seen side waits
            # for schema chunk 13.
            sb("POST", "props_bets", prefer="return=minimal",
               json=[{k: v for k, v in row.items()
                      if k not in ("seen_price", "seen_book", "executed_at")}])
    except Exception as e:
        return f"Couldn't save the bet: {redact(e)}"
    return None


def _restore_lost_picks(bets):
    """Re-create the pick behind a placed bet whose pick never saved, so the
    next grading run can settle it. No verdict or chance is made up: the row
    carries only what the bet itself recorded."""
    rows = {}
    for b in bets or []:
        away, _, home = str(b.get("game") or "").partition(" @ ")
        if not home or b.get("sport") not in SPORTS or not b.get("commence_time") or not b.get("event_id"):
            continue
        rows[b["pick_key"]] = {
            **{k: b.get(k) for k in ("pick_key", "sport", "event_id", "game", "commence_time", "market",
                                     "selection", "side", "point", "price", "book")},
            "home_team": home, "away_team": away}
    if not rows:
        return 0
    try:
        sb("POST", "props_picks", params={"on_conflict": "pick_key"}, json=list(rows.values()),
           prefer="resolution=ignore-duplicates,return=minimal")
        return len(rows)
    except Exception as _exc:
        log_fail("restore lost picks", _exc)
        return 0


def grade_bets(keys=None):
    """Copy each finished pick's result onto the bets placed on it.

    keys: optional pick_keys whose results just changed (stat correction).
    Those bets are rewritten even if they were already graded."""
    if not SB_ON:
        return 0
    want = sorted({k for k in (keys or []) if isinstance(k, str) and k})
    try:
        if want:
            bets = []
            for i in range(0, len(want), 40):
                chunk = ",".join('"' + k.replace('"', '') + '"' for k in want[i:i + 40])
                bets.extend(sb("GET", "props_bets", params={
                    "select": "id,pick_key,sport,event_id,game,commence_time,"
                              "market,selection,side,point,price,book,result",
                    "pick_key": f"in.({chunk})", "order": "id.asc", "limit": "500"}) or [])
        else:
            bets = sb("GET", "props_bets", params={"select": "id,pick_key,sport,event_id,game,commence_time,"
                                                             "market,selection,side,point,price,book",
                                                    "result": "is.null",
                                                    "order": "id.asc", "limit": "500"}) or []
    except Exception as _exc:
        log_fail("core", _exc)
        return 0
    bets = [b for b in bets if isinstance(b, dict) and b.get("id") is not None
            and isinstance(b.get("pick_key"), str)] if isinstance(bets, list) else []
    _seen_b, _uniq_b = set(), []
    for b in bets:
        if b["id"] not in _seen_b:
            _seen_b.add(b["id"]); _uniq_b.append(b)
    bets = _uniq_b
    if not bets:
        return 0
    keys = sorted({b["pick_key"] for b in bets})
    res, missing = {}, set()
    for i in range(0, len(keys), 40):
        chunk = ",".join('"' + k.replace('"', '') + '"' for k in keys[i:i + 40])
        try:
            found = [p for p in sb("GET", "props_picks", params={
                "select": "pick_key,result", "pick_key": f"in.({chunk})"}) or []
                if isinstance(p, dict) and p.get("pick_key")]
        except Exception as _exc:
            log_fail("core", _exc)
            continue
        missing |= set(keys[i:i + 40]) - {p["pick_key"] for p in found}
        for p in found:
            if p.get("result") in ("win", "loss", "push", "void"):
                res[p["pick_key"]] = p["result"]  # junk result copied onto bets
    if not want:
        _restore_lost_picks([b for b in bets if b["pick_key"] in missing])
    n = 0
    for b in bets:
        if b["pick_key"] in res and b.get("result") != res[b["pick_key"]]:
            try:
                sb("PATCH", "props_bets", params={"id": f"eq.{b['id']}"},
                   json={"result": res[b["pick_key"]], "graded_at": datetime.now(timezone.utc).isoformat()})
                n += 1
            except Exception as _exc:
                log_fail("core", _exc)
                pass
    return n


# ---------- saved tickets (parlays from a slip photo or typed) ----------
def save_ticket(rows, sport=None, price=None, stake=None, book=None, source="photo", img_hash=None,
                seen_price=None, seen_book=None):
    """rows: legs as read by Analyze a bet, or a parlay you placed (source="parlay"). Each gradeable leg is saved as a pick (so it's graded
    from box scores and feeds the learning); the ticket keeps the legs together."""
    if not SB_ON:
        return "Turn on Supabase to save tickets."
    rows = [r for r in rows or [] if isinstance(r, dict)
            and r.get("market") and r.get("selection") and r.get("side")]
    if not rows:
        return "No legs to save on that ticket."
    if stake is not None:
        try:
            stake = float(stake)
        except (TypeError, ValueError):
            return "Stake needs to be a number."
        if not math.isfinite(stake) or stake < 0:
            return "Stake looks off — check it and save again."
        stake = stake or None
    if price is not None:
        try:
            price = int(price)
        except (TypeError, ValueError):
            return "Odds need to be American odds like +250."
        if not pricing.valid_american(price) or abs(price) > 10_000_000:
            return "Odds look off — check them and save again."
    picks, legs = [], []
    for r in rows:
        ok = all(r.get(k) for k in ("event_id", "home", "away", "commence", "sport"))
        if ok:
            picks.append(r)
        legs.append({"pick_key": pk(r) if ok else None, "label": r.get("pick") or r.get("selection"),
                     "market": r["market"], "selection": r["selection"], "side": r["side"],
                     "point": r.get("point"),
                     # price = leg price Justin got (slip/quick-add) or
                     # the seen leg price (parlay: only the total is
                     # filled); seen_price = what the app showed.
                     "price": r.get("execution_price") or r.get("price"),
                     # A price you really got, or the board price when you placed it
                     # here. None when neither is known (never an assumed -110).
                     "got": r.get("execution_price") or (r.get("price") if source == "parlay" else None),
                     "seen_price": r.get("seen_price"),
                     "seen_book": r.get("seen_book"),
                     "event_id": r.get("event_id"),
                     "prob": round(canonical_prob(r) * 100, 1) if canonical_prob(r) is not None else r.get("prob"),
                     "game": r.get("game", ""), "commence": r.get("commence"), "sport": r.get("sport")})
    err = log_picks(picks)
    if err:
        return err
    starts = [r["commence"] for r in picks]
    if price is None:
        dec = 1.0
        for r in rows:
            # A misread or glitched leg price (-50, blank, NaN) would turn the
            # whole parlay price into NaN and fail the save; price it at -110.
            d = decimal(r.get("price"))
            dec *= d if math.isfinite(d) and d > 1 else decimal(-110)
            dec = min(dec, 1e9)  # extreme legs: never an int-overflow price
        price = int(round((dec - 1) * 100)) if dec >= 2 else int(round(-100 / (dec - 1)))
    # Duplicate window (see place_bet): identical legs+price+stake
    # saved inside 2 minutes from another session/device/rerun.
    try:
        sig = [(l.get("pick_key"), l.get("label"), l.get("market"),
                l.get("selection"), l.get("side"), l.get("point")) for l in legs]
        recent = sb("GET", "props_tickets", params={
            "select": "legs,price,stake,book,created_at,source",
            "source": f"eq.{source}", "order": "created_at.desc",
            "limit": "20"}) or []
        for old in recent:
            at = pricing.instant(old.get("created_at"))
            old_sig = [(l.get("pick_key"), l.get("label"), l.get("market"),
                        l.get("selection"), l.get("side"), l.get("point"))
                       for l in old.get("legs") or [] if isinstance(l, dict)]
            if at is not None and abs((datetime.now(timezone.utc) - at).total_seconds()) <= 120 \
                    and old_sig == sig and old.get("price") == price \
                    and (old.get("book") or None) == (book or None) \
                    and abs(float(old.get("stake") or 0) - float(stake or 0)) < 0.005:
                return "This slip was already saved."
    except Exception:
        pass
    row = {"sport": sport or (picks[0]["sport"] if picks else None), "source": source, "legs": legs,
           "price": int(price), "stake": float(stake) if stake else None, "book": book,
           "seen_price": int(seen_price) if seen_price else None,
           "seen_book": seen_book or None,
           "executed_at": datetime.now(timezone.utc).isoformat(),
           "first_start": min(starts) if starts else None, "last_start": max(starts) if starts else None,
           "img_hash": img_hash}
    try:
        try:
            sb("POST", "props_tickets", prefer="return=minimal", json=[row])
        except Exception as e:
            if _missing_column(e):
                # Pre-migration DB (schema chunk 13 not run): execution
                # price/book/stake still save; seen_* waits. Per-leg
                # seen prices ride in the legs JSON either way.
                row = {k: v for k, v in row.items()
                       if k not in ("seen_price", "seen_book", "executed_at")}
                try:
                    sb("POST", "props_tickets", prefer="return=minimal", json=[row])
                except Exception as e2:
                    if source in ("photo", "text") or not ("23514" in str(e2) or "check constraint" in str(e2).lower()):
                        raise
                    sb("POST", "props_tickets", prefer="return=minimal", json=[{**row, "source": "text"}])
            elif source in ("photo", "text") or not ("23514" in str(e) or "check constraint" in str(e).lower()):
                # An older table may only allow the slip sources; save it as typed rather than lose it.
                raise
            else:
                sb("POST", "props_tickets", prefer="return=minimal", json=[{**row, "source": "text"}])
    except Exception as e:
        if "duplicate" in str(e).lower() or "409" in str(e):
            return "This slip was already saved."
        return f"Couldn't save the ticket: {redact(e)}"
    _track_bet_games(picks)
    ungraded = sum(1 for l_ in legs if not l_["pick_key"])
    return f"{ungraded} leg(s) couldn't be matched to a game, so they won't be graded." if ungraded else None


def _track_bet_games(rows):
    """Ask for a closing price on games you bet, so the bet can be compared with
    it. Dec 19-25 2026: 4 of 7 tracked NFL games got one, 0 of 9 untracked."""
    import watchlist
    for r in {str(r["event_id"]): r for r in rows}.values():
        if str(r["event_id"]).startswith(("espn-", "model-")):
            continue  # not an odds-feed game: there is nothing to pull
        try:
            watchlist.track_game(sb, r["sport"], {"id": r["event_id"], "away_team": r["away"],
                                                  "home_team": r["home"], "commence_time": r["commence"]})
        except Exception as _exc:
            log_fail("track bet game", _exc, optional=True)


@cache(3600, max_entries=4, max_bytes=256*1024)
def scoreboard_rows(days=14):
    """Graded results added up by the database (supabase/scoreboard.sql)."""
    if not SB_ON:
        return []
    got = sb("POST", "rpc/props_scoreboard", json={"p_days": int(days)})
    return got if isinstance(got, list) else []


def _ticket_outcome(legs, res):
    """Win/loss/push for a ticket from its legs' pick results, or None if still open."""
    lr = {l_["pick_key"]: res.get(l_["pick_key"]) for l_ in legs if l_.get("pick_key")}
    if not lr:
        return None, lr
    vals = list(lr.values())
    # Legs with no pick_key can't be graded here; ignoring them
    # graded a ticket "win" while an unkeyed leg was still live.
    unkeyed = any(not l_.get("pick_key") for l_ in legs)
    if "loss" in vals:
        return "loss", lr
    if None in vals or unkeyed:
        return None, lr
    if all(v in ("push", "void") for v in vals):
        return "push", lr
    if all(v in ("win", "push", "void") for v in vals):
        return "win", lr
    return None, lr  # unknown result string: never guess a win


def grade_tickets(keys=None):
    """A ticket wins when every graded leg wins (pushes drop out), loses on the first lost leg.

    keys: optional pick_keys whose results just changed. Matching tickets are
    re-scored even if they were already graded."""
    if not SB_ON:
        return 0
    want = {k for k in (keys or []) if isinstance(k, str) and k}
    try:
        params = {"select": "id,legs,result", "order": "id.asc", "limit": "300"}
        if not want:
            params["result"] = "is.null"
        tix = sb("GET", "props_tickets", params=params) or []
    except Exception as _exc:
        log_fail("core.grade_tickets", _exc, optional=True)
        return 0
    tix = [t for t in tix if isinstance(t, dict) and t.get("id") is not None
           and isinstance(t.get("legs"), list)] if isinstance(tix, list) else []
    _seen_t, _uniq_t = set(), []
    for t in tix:
        if t["id"] not in _seen_t:
            _seen_t.add(t["id"]); _uniq_t.append(t)
    tix = _uniq_t
    for t in tix:
        t["legs"] = [l_ for l_ in t["legs"] if isinstance(l_, dict)]
    if want:
        tix = [t for t in tix if any(l_.get("pick_key") in want for l_ in t["legs"])]
    keys = sorted({l_["pick_key"] for t in tix for l_ in t["legs"] if l_.get("pick_key")})
    res = {}
    for i in range(0, len(keys), 40):
        chunk = ",".join('"' + k.replace('"', '') + '"' for k in keys[i:i + 40])
        try:
            for p in sb("GET", "props_picks", params={"select": "pick_key,result", "pick_key": f"in.({chunk})",
                                                      "result": "not.is.null"}) or []:
                if isinstance(p, dict) and p.get("pick_key"):
                    res[p["pick_key"]] = p.get("result")
        except Exception as _exc:
            log_fail("core", _exc)
            pass
    n = 0
    for t in tix:
        out, lr = _ticket_outcome(t["legs"], res)
        if not out:
            continue
        if want and t.get("result") == out:
            continue
        try:
            sb("PATCH", "props_tickets", params={"id": f"eq.{t['id']}"},
               json={"result": out, "leg_results": lr, "graded_at": datetime.now(timezone.utc).isoformat()})
            n += 1
        except Exception as _exc:
            log_fail("core", _exc)
            pass
    return n


# ---------- grade on open ----------
# The scheduled Grade bets job is a GitHub cron, and GitHub runs crons late
# or not at all on quiet repos, so placed bets could sit ungraded for days.
# Opening the app now grades finished picks, placed bets and tickets in the
# background, at most once an hour per server process. The page never waits
# on it; the next tap after it lands shows the results (auto_grade_gen()
# bumps so the app knows to drop its cached Record reads).
AUTO_GRADE_EVERY_S = 3600
_AUTO_GRADE = {"at": 0.0, "running": False, "gen": 0, "last": None}
_AUTO_GRADE_LOCK = threading.Lock()


def _auto_grade_work():
    try:
        picks = grade_pending(80) + grade_pending(150, oldest_first=True)
        bets, tickets = grade_bets(), grade_tickets()
        with _AUTO_GRADE_LOCK:
            _AUTO_GRADE["last"] = {"picks": picks, "bets": bets, "tickets": tickets,
                                   "at": datetime.now(timezone.utc).isoformat()}
            if picks or bets or tickets:
                _AUTO_GRADE["gen"] += 1
    except Exception as _exc:
        log_fail("core", _exc)
    finally:
        with _AUTO_GRADE_LOCK:
            _AUTO_GRADE["running"] = False


def auto_grade(now=None, spawn=None):
    """Start a background grade if none ran in the last hour. Returns True
    when one was started. spawn(fn) runs the work (a thread by default;
    tests pass a direct call)."""
    if not SB_ON:
        return False
    t = time.time() if now is None else now
    with _AUTO_GRADE_LOCK:
        if _AUTO_GRADE["running"] or t - _AUTO_GRADE["at"] < AUTO_GRADE_EVERY_S:
            return False
        _AUTO_GRADE["running"] = True
        _AUTO_GRADE["at"] = t
    if spawn is None:
        threading.Thread(target=_auto_grade_work, name="auto-grade", daemon=True).start()
    else:
        spawn(_auto_grade_work)
    return True


def auto_grade_gen():
    """Bumps each time a background grade saved a result."""
    return _AUTO_GRADE["gen"]


TICKETS_ERROR = None  # last classified props_tickets read error, for the tickets section only


def my_tickets():
    """Saved tickets are optional: a blocked/missing props_tickets table
    (RLS with an anon key, setup SQL not run) degrades to no tickets and a
    note in the tickets section -- never the global stale-data banner."""
    global TICKETS_ERROR
    import bankroll
    if not SB_ON:
        TICKETS_ERROR = None
        return []
    try:
        # Paged: a hard 500 limit silently undercounted lifetime
        # record/profit once tickets passed 500.
        rows = _paged("props_tickets",
                      {"select": "*", "order": "created_at.desc,id.desc"},
                      cap=50000, strict=True)
        TICKETS_ERROR = None
        return [bankroll.settle_ticket(t) for t in rows]
    except Exception as _exc:
        status = getattr(_exc, "status_code", None)
        if status == 400:
            # Older table without created_at: retry by id rather than
            # losing every ticket to one missing column.
            try:
                rows = _paged("props_tickets",
                              {"select": "*", "order": "id.desc"},
                              cap=50000, strict=True)
                TICKETS_ERROR = None
                return [bankroll.settle_ticket(t) for t in rows]
            except Exception as _exc2:
                _exc = _exc2
        TICKETS_ERROR = classify_db_error(_exc, what="saved tickets", table="props_tickets", key_kind=key_kind())
        log_fail("core.my_tickets", _exc, optional=True)
        return []


def my_bets():
    if not SB_ON:
        return []
    try:
        return _paged("props_bets", {"select": "*", "order": "created_at.desc,id.desc"}, strict=True)
    except Exception as _exc:
        log_fail("core", _exc)
        return []


def sync_kalshi_bets():
    """Pull Kalshi fills/positions/settlements. Read-only; never places orders."""
    import kalshi_portfolio
    return kalshi_portfolio.sync()


def kalshi_true_fill_clv(bets=None, snapshots=None):
    import kalshi_portfolio
    rows = bets if bets is not None else (kalshi_portfolio.load_store().get("bets") or [])
    client = kalshi_portfolio.ReadOnlyKalshi() if kalshi_portfolio.configured() else None
    return kalshi_portfolio.clv_for_bets(rows, snapshots=snapshots, client=client)


def kalshi_position_advice(positions=None, quotes=None, board_rows=None, live_fairs=None):
    import kalshi_portfolio
    rows = positions if positions is not None else (kalshi_portfolio.load_store().get("positions") or [])
    return kalshi_portfolio.advise_positions(rows, quotes=quotes, board_rows=board_rows,
                                             live_fairs=live_fairs)


# ---------- closing line value ----------
# Snapshot history for finished games never changes, but Record reruns
# on every tap and both CLV reads below re-downloaded every snapshot
# for every graded event each time (chunked 40 events a request, up to
# 50k rows a chunk). Memoize the fetch per event-id set for 10
# minutes; callers treat rows as read-only. A failed fetch is not
# cached, so the next rerun retries instead of serving the failure.
_SNAP_MEMO = {}
_SNAP_MEMO_LOCK = threading.Lock()


def _clv_snapshots(ids, kind):
    """Snapshot rows for these events: kind 'fair' (consensus) or
    'kalshi'. Raises on fetch failure (callers already handle it)."""
    key = (kind, tuple(ids))
    hit = _SNAP_MEMO.get(key)
    if hit and time.time() - hit[0] <= 600:
        return hit[1]
    if kind == "kalshi":
        params0 = {"select": "event_id,market,selection,side,point,best_price,best_book,taken_at",
                   "best_book": "eq.Kalshi"}
    else:
        params0 = {"select": "event_id,market,selection,side,point,fair_prob,taken_at"}
    snaps = []
    for i in range(0, len(ids), 40):
        snaps += _paged_snapshots(
            {**params0, "event_id": f"in.({','.join(ids[i:i + 40])})"},
            cap=50000, strict=True)
    with _SNAP_MEMO_LOCK:
        # Each set can hold tens of thousands of snapshot rows; keep only
        # the fair + Kalshi sets for the current event list.
        for k in [k for k, v in _SNAP_MEMO.items() if time.time() - v[0] > 600]:
            _SNAP_MEMO.pop(k, None)
        _SNAP_MEMO.pop(key, None)
        _SNAP_MEMO[key] = (time.time(), snaps)
        while len(_SNAP_MEMO) > 2:
            _SNAP_MEMO.pop(next(iter(_SNAP_MEMO)))
    return snaps


def _snap_before(hist_rows, commence):
    """Snapshots strictly before commence, oldest first by instant.

    The close is the LAST look before start; trusting list order meant
    an unordered fetch could pick an hours-old look (or skip a real
    close entirely), and a naive/aware stamp pair crashed the read."""
    try:
        start = ts(commence)
    except Exception:
        return []
    out = []
    for s_ in _collapse_snaps(hist_rows):
        if not isinstance(s_, dict):
            continue
        try:
            taken = ts(s_.get("taken_at"))
        except Exception:
            continue
        if taken < start:
            out.append((taken, s_))
    out.sort(key=lambda x: x[0])
    return out


def closing_line_value(done):
    """Compare each pick's price with the last fair price seen before the game started."""
    done = [p for p in (done or []) if isinstance(p, dict)]
    ids = sorted({str(p["event_id"]) for p in done if p.get("event_id")})
    try:
        snaps = _clv_snapshots(ids, "fair") if ids else []
    except Exception as _exc:
        log_fail("core", _exc)
        return None
    hist = defaultdict(list)
    for s_ in snaps or []:
        if isinstance(s_, dict):
            hist[(s_.get("event_id"), s_.get("market"), s_.get("selection"),
                  s_.get("side"), _num(s_.get("point")))].append(s_)
    vals, eligible, stand_in = [], 0, 0
    thist, index = None, None
    for p in done:
        if p.get("price") is None or not p.get("commence_time") \
                or not pricing.valid_american(p["price"]):
            continue
        eligible += 1
        n_before = len(vals)
        h = hist.get((p.get("event_id"), p.get("market"), p.get("selection"),
                      p.get("side"), _num(p.get("point"))), [])
        before = _snap_before(h, p["commence_time"])
        # One timed look <=90m before start IS a close (see _close_info).
        # Walk newest-first for the first usable fair chance inside the
        # window; a corrupt last row must not void a real close, and a
        # percent-scale fair_prob (55) is corrupt, not +5448pp of CLV.
        for taken, s_ in reversed(before):
            age = (ts(p["commence_time"]) - taken).total_seconds() / 60.0
            if age > 90:
                break  # last look too early to call a close
            fair = _num(s_.get("fair_prob"))
            if fair is not None and 0 < fair < 1:
                vals.append((fair - implied(p["price"])) * 100)
                break
        if len(vals) == n_before:
            # No close at this exact line: the other side or a nearby moved
            # line stands in (see _close_from_neighbors).
            if thist is None:
                thist = {k: [(s_.get("taken_at"), s_.get("fair_prob")) for s_ in v
                             if isinstance(s_, dict)] for k, v in hist.items()}
                index = _neighbor_index(thist)
            try:
                fair, _age, _src = _close_from_neighbors(p, thist, p["commence_time"], index)
            except Exception as _exc:
                log_fail("close stand-in", _exc, optional=True)
                fair = None
            if fair is not None:
                vals.append((fair - implied(p["price"])) * 100)
                stand_in += 1
    if not vals:
        return {"avg": None, "beat": None, "n": 0, "eligible": eligible,
                "coverage": 0.0 if eligible else None, "stand_in": 0}
    return {"avg": sum(vals) / len(vals), "beat": sum(v > 0 for v in vals) / len(vals),
            "n": len(vals), "eligible": eligible, "coverage": len(vals) / eligible if eligible else None,
            "stand_in": stand_in}


def execution_clv(bets):
    """CLV vs the price Justin actually got, on his placed singles.

    Same qualifying-close rule as closing_line_value (last fair look
    <=90m before start), but the paid side is the bet's execution
    price -- kept separate from, and labeled apart from, the model
    picks' CLV-vs-seen. Bets carry the fields closing_line_value
    reads, so this is that function over his fills."""
    rows = [b for b in bets or [] if isinstance(b, dict)
            and b.get("price") is not None and b.get("event_id")
            and b.get("commence_time")]
    if not rows:
        return {"avg": None, "beat": None, "n": 0, "eligible": 0, "coverage": None}
    return closing_line_value(rows)


def kalshi_clv(done):
    """Cents of closing-line value versus the Kalshi ask that was available and the closing ask.

    Paid cents come from the pick (book_probs.kalshi_ask_cents) when we logged it, otherwise
    the first Kalshi snapshot. The close is the last Kalshi snapshot before tip.
    """
    done = [p for p in (done or []) if isinstance(p, dict)]
    ids = sorted({str(p["event_id"]) for p in done if p.get("event_id")})
    try:
        snaps = _clv_snapshots(ids, "kalshi") if ids else []
    except Exception as exc:
        log_fail("kalshi clv", exc)
        return None
    hist = defaultdict(list)
    for s_ in snaps or []:
        if not isinstance(s_, dict):
            continue
        sel = s_.get("selection") or ""
        if isinstance(sel, str) and sel.startswith("Kalshi|"):
            sel = sel[len("Kalshi|"):]
        hist[(s_.get("event_id"), s_.get("market"), sel, s_.get("side"),
              _num(s_.get("point")))].append(s_)
    pairs, eligible = [], 0
    for p in done:
        if not p.get("commence_time"):
            continue
        eligible += 1
        h = hist.get((p.get("event_id"), p.get("market"), p.get("selection"),
                      p.get("side"), _num(p.get("point"))), [])
        before = _snap_before(h, p["commence_time"])
        if not before:
            continue
        age = (ts(p["commence_time"]) - before[-1][0]).total_seconds() / 60.0
        if age > 90:
            continue
        bp = p.get("book_probs") if isinstance(p.get("book_probs"), dict) else {}
        paid = learn_mod._cents(bp.get("kalshi_ask_cents"))
        if paid is None and len(before) >= 2:
            paid = learn_mod._cents(before[0][1].get("best_price"))
        if paid is None:
            # Single look and no logged paid ask: paid would equal the
            # close by construction, faking 0 CLV. Skip it. Corrupt
            # cents ("55.5", 0, 150) skip the same way, never crash.
            continue
        close = learn_mod._cents(before[-1][1].get("best_price"))
        if close is None:
            continue
        pairs.append((paid, close))
    return learn_mod.clv_summary(pairs, eligible=eligible)


# ---------- push alerts ----------
NTFY_TOPIC = secret("NTFY_TOPIC")


def notify(title, body, tags="dart", click=""):
    """Phone push through ntfy.sh (free app; subscribe to your topic)."""
    if not NTFY_TOPIC:
        return False
    try:
        resp = requests.post("https://ntfy.sh/", timeout=15, json={
            "topic": NTFY_TOPIC, "title": redact(title), "message": redact(body),
            "tags": tags.split(","),
            "priority": 4, **({"click": click} if click else {})})
        resp.raise_for_status()  # a failed push must not stamp last_alert_at
        return True
    except Exception as _exc:
        log_fail("core", _exc)
        return False


# ---------- historical odds (paid plans) ----------
# Every call costs 10 × markets returned × regions, so the app shows the cost first and caches
# results (in memory for a day, and player line histories in Supabase for good).
HIST = "https://api.the-odds-api.com/v4/historical/sports"
NAME_TO_KEY = {v: k for k, v in MARKET_NAMES.items() if k.startswith(("player_", "batter_", "pitcher_"))}

# Historical odds are a paid-plan feature. A 401/403 from this endpoint
# while live odds work means the plan does not include it (Dec 16
# screenshot: Rangers-Flyers opener button showed the raw URL error).
# Remember that -- in memory and in props_settings -- so the app stops
# offering/retrying historical pulls (and stops spending the attempt)
# instead of erroring on every game. The record is tied to a fingerprint
# of the current key and expires after 30 days, so upgrading the plan
# or swapping the key retries automatically; live odds are untouched.
HIST_UNAVAILABLE_SETTING = "historical_odds_unavailable_v1"
HIST_UNAVAILABLE_DAYS = 30
_HIST_UNAVAILABLE = {}


class HistoricalOddsUnavailable(Exception):
    """Plain-English plan limitation; never carries a URL or key."""

    def __init__(self, status=None):
        self.status = status
        super().__init__(
            "Opening-line history isn't included in your Odds API plan, "
            "so the app can't pull true historical openers. Live odds "
            "are unaffected.")


def _hist_key_fingerprint():
    import hashlib
    return hashlib.sha256(str(odds_key() or "").encode()).hexdigest()[:16]


def historical_unavailable():
    """The remembered plan-limitation record, or None if historical
    pulls may be tried (never failed, key changed, or record expired)."""
    rec = _HIST_UNAVAILABLE.get("rec")
    if not isinstance(rec, dict) and SB_ON:
        try:
            rec = setting(HIST_UNAVAILABLE_SETTING)
        except Exception:
            rec = None
    if not isinstance(rec, dict) or not rec.get("unavailable"):
        return None
    if rec.get("key_fp") != _hist_key_fingerprint():
        return None
    try:
        at = ts(rec.get("at"))
    except Exception:
        return None
    if datetime.now(timezone.utc) - at > timedelta(days=HIST_UNAVAILABLE_DAYS):
        return None
    _HIST_UNAVAILABLE["rec"] = rec
    return rec


def _remember_historical_unavailable(status):
    rec = {"unavailable": True, "status": status,
           "key_fp": _hist_key_fingerprint(),
           "at": datetime.now(timezone.utc).isoformat()}
    _HIST_UNAVAILABLE["rec"] = rec
    if SB_ON:
        try:
            save_setting(HIST_UNAVAILABLE_SETTING, rec)
        except Exception as _exc:
            log_fail("remember historical plan", _exc, optional=True)
    return rec


def _forget_historical_unavailable():
    _HIST_UNAVAILABLE.pop("rec", None)
    if SB_ON:
        try:
            if setting(HIST_UNAVAILABLE_SETTING):
                clear_setting(HIST_UNAVAILABLE_SETTING)
        except Exception as _exc:
            log_fail("clear historical plan", _exc, optional=True)


def historical_preflight():
    """Gate every historical-odds caller checks BEFORE offering a
    button or spending credits: returns the remembered plan-limitation
    record, or None when historical pulls may be tried. hist_get()
    enforces the same check internally, so no caller -- opening
    lines, closing-line history, train-on-past-games, or a future
    one -- can retry a plan-excluded endpoint or surface its raw
    401/URL error."""
    return historical_unavailable()


def saved_opening_snapshot(event_id):
    """Earliest snapshot the app itself saved for this game, as
    {"taken_at": ..., "rows": n}, or None. This is the fallback opener
    when historical odds are not on the plan: line movement already
    measures from the first saved snapshot."""
    if not SB_ON or not event_id:
        return None
    try:
        rows = sb("GET", "props_snapshots", params={
            "select": "taken_at", "event_id": f"eq.{event_id}",
            "order": "taken_at.asc", "limit": "1"}) or []
    except Exception as _exc:
        log_fail("saved opening snapshot", _exc, optional=True)
        return None
    if isinstance(rows, list) and rows and isinstance(rows[0], dict) \
            and rows[0].get("taken_at"):
        return {"taken_at": rows[0]["taken_at"]}
    return None


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@cache(86400, max_entries=16, max_bytes=8*1024*1024)
def hist_get(path, **params):
    rec = historical_unavailable()
    if rec:
        # Known plan limitation: no network call, no credits, no raw error.
        raise HistoricalOddsUnavailable(rec.get("status"))
    try:
        r = requests.get(f"{HIST}/{path}", params={"apiKey": odds_key(), **params}, timeout=40)
        r.raise_for_status()
    except requests.RequestException as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status in (401, 403):
            _remember_historical_unavailable(status)
            raise HistoricalOddsUnavailable(status) from None
        raise _safe_request_error(e) from None
    _forget_historical_unavailable()
    import sys as _sys
    text = getattr(r, "text", None)
    data = (json.loads(text, object_hook=lambda d: {
        _sys.intern(k): v for k, v in d.items()})
        if text else r.json())
    return data, r.headers.get("x-requests-remaining"), r.headers.get("x-requests-last")


def n_regions(sharp, exchanges):
    return region_count(sharp, exchanges)


def save_snapshots(rows, taken_at):
    if not SB_ON or not rows:
        return
    # Rows straight from analyze() (opening lines) haven't been through line_moves, so they have
    # no saved market number yet: their prob is still the pure market.
    payload = [{"sport": r["sport"], "event_id": r["event_id"], "market": r["market"],
                "selection": r["selection"], "side": r["side"], "point": r["point"],
                "fair_prob": round(r.get("_mkt0", r["prob"]) / 100, 4), "best_price": r["price"],
                "best_book": r["book"], "n_books": r["books"], "taken_at": taken_at} for r in rows]
    for i in range(0, len(payload), 500):
        try:
            sb("POST", "props_snapshots", json=payload[i:i + 500], prefer="return=minimal")
        except Exception as _exc:
            log_fail("core", _exc)
            pass


def opening_cost(markets, sharp, exchanges):
    return 10 * (3 + len(markets)) * n_regions(sharp, exchanges)


def opening_lines(sport, g, markets, sharp, exchanges):
    """Pull how the market looked early: main lines about 18 hours before start, props about 6
    hours before (they usually post the morning of the game). Saved as the first snapshots, so
    line movement compares against the true opener."""
    key = SPORTS[sport][0]
    start = ts(g["commence_time"])
    regions = regions_for(sharp, exchanges)
    got, used, left, when = 0, 0, None, None
    plan = [(["h2h", "spreads", "totals"], 18)] + ([(list(markets), 6)] if markets else [])
    for mk, hrs in plan:
        try:
            data, left, last = hist_get(f"{key}/events/{g['id']}/odds", **scope_params(regions), markets=",".join(mk),
                                        oddsFormat="american", date=iso(start - timedelta(hours=hrs)))
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (401, 403):
                raise
            continue
        used += int(float(last or 0))
        ev = data.get("data") or {}
        if not ev.get("bookmakers"):
            continue
        rows, _ = analyze(ev, sport, 100000)
        rows = [{"sport": sport, "event_id": g["id"], **r} for r in rows if not r.get("alt")]
        save_snapshots(rows, data.get("timestamp") or iso(start - timedelta(hours=hrs)))
        got += len(rows)
        when = when or data.get("timestamp")
    return {"rows": got, "used": used, "left": left, "when": when}


def refresh_moves(gv, min_prob):
    """Re-run line movement and the gates on a loaded game (after openers were added)."""
    rows = gv["rows"]
    for r in rows:
        r.pop("move", None)
        r.pop("move_pp", None)
        r.pop("move_adj", None)
        r.pop("recent_move_pp", None)
        r.pop("move_velocity_pp_hr", None)
    line_moves([r for r in rows if not r.get("alt")])
    apply_checks(rows, gv["sport"], gv["ctx"], gv["inj"], min_prob)
    save_board(gv)
    return gv


# ---- a player's closing lines in past games vs what he did
def _closing_line(event, name, market_key):
    """Fair over % and the most common line for one player at one book snapshot."""
    pairs = defaultdict(dict)
    for bk in event.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m["key"].removesuffix("_alternate") != market_key:
                continue
            for o in m.get("outcomes", []):
                if pkey(o.get("description", "")) == pkey(name) and o.get("point") is not None:
                    pairs[(bk["key"], float(o["point"]))][o["name"]] = o["price"]
    lines = defaultdict(list)
    for (book, pt), sides in pairs.items():
        if "Over" in sides and "Under" in sides:
            po, pu = implied(sides["Over"]), implied(sides["Under"])
            lines[pt].append((po / (po + pu), sides["Over"], sides["Under"], book))
    if not lines:
        return None
    pt, qs = max(lines.items(), key=lambda kv: len(kv[1]))
    return {"line": pt, "fair_over": sum(q[0] for q in qs) / len(qs),
            "best_over": max(q[1] for q in qs), "best_under": max(q[2] for q in qs), "books": len(qs)}


def line_history_cost(n_games, regions=1):
    return n_games * (1 + 10 * regions)


def line_history(sport, name, team_name, market, games, n=8, sharp=False):
    """The books' closing line for this player in each of his last n games, next to what he did.
    Cached forever in Supabase; only games not already saved cost credits."""
    import model
    mkey = NAME_TO_KEY.get(market)
    if not mkey:
        return [], 0
    key = SPORTS[sport][0]
    pk_ = pkey(name)
    recent = [g for g in games if model.value(market, g["stats"]) is not None][:n]
    have = {}
    if SB_ON and recent:
        try:
            for h in sb("GET", "props_hist_lines", params={
                    "select": "*", "sport": f"eq.{sport}", "player": f"eq.{pk_}", "market": f"eq.{market}",
                    "game_id": f"in.({','.join(g['id'] for g in recent)})"}) or []:
                have[h["game_id"]] = h
        except Exception as _exc:
            log_fail("core", _exc)
            pass
    out, used, new_rows = [], 0, []
    for g in recent:
        actual = model.value(market, g["stats"])
        h = have.get(g["id"])
        if h is None:
            day = datetime.fromisoformat(g["date"].replace("Z", "+00:00"))
            try:
                evs, _, last = hist_get(f"{key}/events", date=iso(day - timedelta(hours=2)),
                                        commenceTimeFrom=iso(day - timedelta(hours=14)),
                                        commenceTimeTo=iso(day + timedelta(hours=14)))
                used += int(float(last or 0))
                mine = tkey(team_name)
                ev = next((e for e in evs.get("data") or []
                           if mine in (tkey(e["home_team"]), tkey(e["away_team"]))), None)
                found = None
                if ev:
                    data, _, last = hist_get(f"{key}/events/{ev['id']}/odds", markets=mkey,
                                             **scope_params(regions_for(sharp, False)), oddsFormat="american",
                                             date=iso(ts(ev["commence_time"]) - timedelta(minutes=10)))
                    used += int(float(last or 0))
                    found = _closing_line(data.get("data") or {}, name, mkey)
            except requests.HTTPError as e:
                if e.response is not None and e.response.status_code in (401, 403):
                    raise
                found = None
            h = {"sport": sport, "player": pk_, "market": market, "game_id": g["id"], "game_date": g["date"],
                 "opp": g.get("opp", ""), "actual": actual, **(found or {"line": None, "fair_over": None,
                                                                         "best_over": None, "best_under": None,
                                                                         "books": 0})}
            new_rows.append(h)
        out.append(h)
    if new_rows and SB_ON:
        try:
            sb("POST", "props_hist_lines", params={"on_conflict": "sport,player,market,game_id"},
               prefer="resolution=merge-duplicates,return=minimal", json=new_rows)
        except Exception as _exc:
            log_fail("core", _exc)
            pass
    return out, used


# ---- train on past games: closing lines graded against results


def past_games(sport, day):
    """Odds API events that started on this ET date (1 credit)."""
    key = SPORTS[sport][0]
    start = datetime(day.year, day.month, day.day, 6, tzinfo=LOCAL_TZ)
    data, _, _ = hist_get(f"{key}/events", date=iso(start + timedelta(hours=6)),
                          commenceTimeFrom=iso(start), commenceTimeTo=iso(start + timedelta(hours=24)))
    return data.get("data") or []


def backfill_game(sport, ev, markets, sharp, exchanges):
    """Closing prices for one finished game, saved as training picks (verdict HIST, one side per
    line) for grading. Returns (rows saved, credits used)."""
    key = SPORTS[sport][0]
    data, _, last = hist_get(f"{key}/events/{ev['id']}/odds", **scope_params(regions_for(sharp, exchanges)),
                             markets=",".join(markets), oddsFormat="american",
                             date=iso(ts(ev["commence_time"]) - timedelta(minutes=10)))
    used = int(float(last or 0))
    event = data.get("data") or {}
    if not event.get("bookmakers"):
        return 0, used
    rows, _ = analyze(event, sport, 100000)
    keep = [r for r in rows if not r.get("alt") and r["side"] in ("Over", "Yes", ev["home_team"])]
    payload = [{"pick_key": "hist|" + f"{ev['id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}",
                "sport": sport, "event_id": ev["id"], "game": f"{ev['away_team']} @ {ev['home_team']}",
                "home_team": ev["home_team"], "away_team": ev["away_team"], "commence_time": ev["commence_time"],
                "market": r["market"], "selection": r["selection"], "side": r["side"], "point": r["point"],
                "prob": round(r["prob"] / 100, 4), "price": r["price"], "book": r["book"], "ev": r["ev"],
                "book_probs": r["book_probs"], "verdict": "HIST"} for r in keep]
    if payload and SB_ON:
        for i in range(0, len(payload), 300):
            sb("POST", "props_picks", params={"on_conflict": "pick_key"},
               prefer="resolution=ignore-duplicates,return=minimal", json=payload[i:i + 300])
    return len(payload), used


def backfilled_events(sport):
    if not SB_ON:
        return set()
    try:
        rows = _paged("props_picks", {"select": "event_id", "sport": f"eq.{sport}",
                                      "verdict": "eq.HIST", "order": "pick_key.asc"}, cap=100000, strict=True)
    except Exception as _exc:
        log_fail("core", _exc)
        return set()
    # Games the app already graded from its own board teach the same thing, so
    # buying their closing prices again is wasted (Dec 25 2026: all 46 games
    # one run bought were already here).
    try:
        boards = _paged("props_board", {"select": "event_id", "sport": f"eq.{sport}",
                                        "graded_at": "not.is.null", "order": "event_id.asc"}, cap=100000)
    except Exception as _exc:
        log_fail("graded boards list", _exc, optional=True)
        boards = []
    return {r["event_id"] for r in rows + boards if isinstance(r, dict) and r.get("event_id")}
