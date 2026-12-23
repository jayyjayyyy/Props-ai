"""The history warehouse: old seasons live in a GitHub release, not Supabase.

Dec 20 2026. The free Supabase database is 500 MB, and old-season rows
filled it once already (Dec 17). Old seasons now live as files on the
repo's "warehouse" release, one per league and season:

  games_<LEAGUE>_<SEASON>.jsonl.gz     props_game_results-shaped rows
  players_<LEAGUE>_<SEASON>.jsonl.gz   props_player_game_logs-shaped rows
  avgs_<LEAGUE>.jsonl.gz               per player per season: games, and
                                       {stat: {n, mean, sd, sum}}
  teams_<LEAGUE>.jsonl.gz              per team per season: per-game totals
  manifest.json                        rows, bytes and sha256 of each file

Readers ask for only what they need; a file is downloaded once, checked
against the manifest's sha256 and kept on disk. Supabase keeps the
current season. Built by scripts/warehouse_build.py (workflow "Warehouse").

The repo is private, so a read token is needed: GITHUB_TOKEN / GH_TOKEN in
GitHub Actions, WAREHOUSE_TOKEN (read-only, Contents: read on this repo)
in the app's Streamlit secrets. Without one, every reader returns None and
callers fall back to what they did before.
"""
import gzip
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

REPO = "jayyjayyyy/Props-ai"
TAG = "warehouse"
API = "https://api.github.com"
MANIFEST = "manifest.json"
MANIFEST_TTL = 3600
_LOCK = threading.Lock()
_STATE = {"manifest": None, "manifest_at": 0.0, "assets": {}, "avgs": {}, "error": None}


# The app's markets in each league's season-average stat names. A market
# made of several stats is shown as the sum of their averages.
MARKET_STATS = {
    "NBA": {"Points": ["points"], "Rebounds": ["rebounds"], "Assists": ["assists"],
            "3PM": ["threePointFieldGoalsMade"], "Steals": ["steals"], "Blocks": ["blocks"],
            "Turnovers": ["turnovers"], "Pts+Reb+Ast": ["points", "rebounds", "assists"],
            "Pts+Reb": ["points", "rebounds"], "Pts+Ast": ["points", "assists"],
            "Reb+Ast": ["rebounds", "assists"]},
    "NFL": {"Pass Yds": ["passing_yards"], "Pass TDs": ["passing_tds"], "Completions": ["completions"],
            "Rush Yds": ["rushing_yards"], "Rec Yds": ["receiving_yards"], "Receptions": ["receptions"],
            "Rush+Rec Yds": ["rushing_yards", "receiving_yards"]},
    "NHL": {"Points": ["points"], "Goals": ["goals"], "Assists": ["assists"],
            "Shots on Goal": ["shotsOnGoal"], "Saves": ["p_saves"], "Blocked Shots": ["blockedShots"]},
    "MLB": {"Hits": ["hits"], "Total Bases": ["totalBases"], "Home Runs": ["homeRuns"], "RBIs": ["rbi"],
            "Runs": ["runs"], "Strikeouts": ["p_strikeOuts"]},
    "NCAAB": {"Points": ["points"], "Rebounds": ["rebounds"], "Assists": ["assists"],
              "3PM": ["threePointFieldGoalsMade"], "Pts+Reb+Ast": ["points", "rebounds", "assists"]},
    "NCAAF": {"Pass Yds": ["passingYards"], "Rush Yds": ["rushingYards"], "Rec Yds": ["receivingYards"],
              "Receptions": ["receptions"], "Pass TDs": ["passingTouchdowns"]},
}


def season_label(league, season):
    """2025 -> '2024-25' for leagues whose season spans two years."""
    try:
        s = int(season)
    except (TypeError, ValueError):
        return str(season)
    return f"{s - 1}-{str(s)[2:]}" if str(league).upper() in ("NBA", "NHL", "NCAAB") else str(s)


# More games than one player can play in a season (regular season plus a
# full playoff run): the row mixes two players with the same short name.
MAX_GAMES = {"NBA": 110, "NHL": 110, "NFL": 23, "MLB": 185, "NCAAB": 45, "NCAAF": 16}


def plausible(row, league):
    """False when a season-average row holds more games than one player can play."""
    try:
        return int(row.get("games") or 0) <= MAX_GAMES.get(str(league).upper(), 10**6)
    except (TypeError, ValueError):
        return False


def market_average(row, league, market):
    """(mean, sd or None) of an app market in one season-average row, or None."""
    keys = (MARKET_STATS.get(str(league).upper()) or {}).get(market)
    stats = (row or {}).get("stats") or {}
    if not keys or not all(k in stats for k in keys):
        return None
    mean = sum(float(stats[k].get("mean") or 0) for k in keys)
    sd = float(stats[keys[0]].get("sd") or 0) if len(keys) == 1 else None
    return round(mean, 2), (round(sd, 2) if sd is not None else None)


def repo():
    return (os.environ.get("WAREHOUSE_REPO") or REPO).strip()


def token():
    """A read token: env first (Actions), then the app's Streamlit secrets.
    WAREHOUSE_OFF=1 turns the warehouse off (the test suite sets it, so tests
    never reach the real release through a token the machine happens to have)."""
    if (os.environ.get("WAREHOUSE_OFF") or "").strip() not in ("", "0"):
        return None
    for k in ("WAREHOUSE_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        v = (os.environ.get(k) or "").strip()
        if v:
            return v
    try:
        import streamlit as st
        v = str(st.secrets.get("WAREHOUSE_TOKEN") or "").strip()
        return v or None
    except Exception:
        return None


def cache_dir():
    d = os.environ.get("WAREHOUSE_CACHE") or os.path.join(
        os.path.expanduser("~"), ".cache", "bba-warehouse")
    os.makedirs(d, exist_ok=True)
    return d


def file_name(kind, league, season=None):
    """Asset name for a kind ('games', 'players', 'avgs', 'teams')."""
    league = str(league).upper()
    if kind in ("games", "players"):
        return f"{kind}_{league}_{int(season)}.jsonl.gz"
    return f"{kind}_{league}.jsonl.gz"


def _get(url, accept="application/vnd.github+json", timeout=60):
    tok = token()
    if not tok:
        raise RuntimeError("no warehouse token")
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {tok}", "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "better-bets-warehouse"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(force=False, get=None):
    """The release's manifest ({files: {name: {...}}}), refreshed hourly, or None."""
    get = get or _get
    with _LOCK:
        if (not force and _STATE["manifest"] is not None
                and time.time() - _STATE["manifest_at"] < MANIFEST_TTL):
            return _STATE["manifest"]
        try:
            rel = json.loads(get(f"{API}/repos/{repo()}/releases/tags/{TAG}"))
            assets = {a["name"]: a["id"] for a in rel.get("assets") or [] if a.get("name")}
            if MANIFEST not in assets:
                raise RuntimeError("release has no manifest.json")
            man = json.loads(get(f"{API}/repos/{repo()}/releases/assets/{assets[MANIFEST]}",
                                 accept="application/octet-stream"))
        except Exception as exc:
            _STATE["error"] = f"{type(exc).__name__}: {exc}"[:200]
            _STATE["manifest_at"] = time.time() - MANIFEST_TTL + 300   # retry in 5 min
            return _STATE["manifest"]
        _STATE.update(manifest=man, manifest_at=time.time(), assets=assets, error=None)
        return man


def available():
    """True when the warehouse can be read (token set, manifest loads)."""
    return token() is not None and manifest() is not None


def seasons(kind, league):
    """Seasons the warehouse holds for a league, oldest first."""
    man = manifest() or {}
    out = set()
    for meta in (man.get("files") or {}).values():
        if meta.get("kind") == kind and str(meta.get("league")) == str(league).upper():
            if meta.get("season") is not None:
                out.add(int(meta["season"]))
    return sorted(out)


def local_path(name, get=None):
    """Path to a verified copy of one asset, downloading it if needed; None if unavailable."""
    get = get or _get
    man = manifest(get=get)
    meta = ((man or {}).get("files") or {}).get(name)
    if not meta:
        return None
    path = os.path.join(cache_dir(), name)
    if os.path.exists(path) and _sha256(path) == meta.get("sha256"):
        return path
    aid = _STATE["assets"].get(name)
    if aid is None:
        return None
    tmp = f"{path}.part"
    try:
        data = get(f"{API}/repos/{repo()}/releases/assets/{aid}",
                   accept="application/octet-stream", timeout=180)
        with open(tmp, "wb") as fh:
            fh.write(data)
        if _sha256(tmp) != meta.get("sha256"):
            raise RuntimeError(f"{name}: checksum does not match the manifest")
        os.replace(tmp, path)
        return path
    except Exception as exc:
        _STATE["error"] = f"{type(exc).__name__}: {exc}"[:200]
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None


def iter_rows(name, get=None):
    """Rows of one asset, streamed; nothing when it can't be read."""
    path = local_path(name, get=get)
    if not path:
        return
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def _season_rows(kind, league, season_list, get=None):
    """Rows for every wanted season, or None when ANY season file is
    missing, corrupt or short of its manifest row count. A partial list
    silently truncates training (one bad season file used to drop that
    season and train on the rest); None lets callers fall back whole."""
    if token() is None or manifest(get=get) is None:
        return None
    want = seasons(kind, league) if season_list is None else [int(s) for s in season_list]
    man = manifest(get=get) or {}
    out = []
    for s in want:
        name = file_name(kind, league, s)
        meta = ((man.get("files") or {}).get(name)) or {}
        if not meta:
            _STATE["error"] = f"{name}: not in the warehouse manifest"
            return None
        try:
            rows = list(iter_rows(name, get=get))
        except Exception as exc:
            _STATE["error"] = f"{name}: {type(exc).__name__}: {exc}"[:200]
            return None
        want_rows = meta.get("rows")
        if want_rows is not None and len(rows) != int(want_rows):
            if name not in (_STATE.get("error") or ""):
                _STATE["error"] = f"{name}: {len(rows)} rows, manifest says {want_rows}"
            return None
        out.extend(rows)
    return out


def games(league, season_list=None, get=None):
    """Old-season game rows for a league (all warehouse seasons by default), or None."""
    return _season_rows("games", league, season_list, get=get)


def players(league, season_list=None, keep=None, get=None):
    """Old-season player box rows, optionally filtered by keep(row), or None."""
    rows = _season_rows("players", league, season_list, get=get)
    if rows is None:
        return None
    return [r for r in rows if keep is None or keep(r)]


def season_averages(league, player_key, get=None):
    """Past seasons for one player, newest first: [{season, games, stats}], or None.
    The league's file is read once and indexed by player."""
    league = str(league).upper()
    with _LOCK:
        idx = _STATE["avgs"].get(league)
    if idx is None:
        if token() is None or manifest(get=get) is None:
            return None
        man = manifest(get=get) or {}
        meta = ((man.get("files") or {}).get(file_name("avgs", league))) or {}
        if not meta:
            return None
        idx, alt = {}, {}
        try:
            avg_rows = list(iter_rows(file_name("avgs", league), get=get))
        except Exception as exc:
            _STATE["error"] = f"avgs_{league}: {type(exc).__name__}: {exc}"[:200]
            return None
        if meta.get("rows") is not None and len(avg_rows) != int(meta["rows"]):
            _STATE["error"] = f"avgs_{league}: {len(avg_rows)} rows, manifest says {meta['rows']}"
            return None
        for r in avg_rows:
            k = r.get("player_key")
            if not k:
                continue
            row = {"season": r.get("season"), "games": r.get("games"), "name": r.get("player_name"),
                   "position": r.get("position"), "player_id": r.get("player_id"),
                   "stats": r.get("stats") or {}}
            idx.setdefault(k, []).append(row)
            a = _initial_key(r.get("player_name") or k)
            if a:
                alt.setdefault(a, []).append(row)
        for v in idx.values():
            v.sort(key=lambda x: -(x.get("season") or 0))
        # Some sources (NHL) name players "C. McDavid": index them by first
        # initial + last name too, kept only where that is one player.
        for a, v in alt.items():
            ids = {x.get("player_id") for x in v}
            seasons_ = [x.get("season") for x in v]
            if len(ids) == 1 or len(set(seasons_)) == len(seasons_):
                best = {}
                for x in v:   # one row a season: the one with the most games
                    s_ = x.get("season")
                    if s_ not in best or (x.get("games") or 0) > (best[s_].get("games") or 0):
                        best[s_] = x
                idx.setdefault("\x00" + a, sorted(best.values(), key=lambda x: -(x.get("season") or 0)))
        with _LOCK:
            if len(_STATE["avgs"]) >= 3:     # a few leagues in memory at most
                _STATE["avgs"].pop(next(iter(_STATE["avgs"])))
            _STATE["avgs"][league] = idx
    got = idx.get(player_key)
    if got:
        return got
    # Initial fallback only for an initial-style query ("c mcdavid"): a full
    # name that misses (a rookie, "ace bailey") matched another player with
    # that initial and surname ("amari bailey") and showed his seasons.
    first = str(player_key or "").split()[:1]
    if not first or len(first[0]) != 1:
        return []
    return idx.get("\x00" + (_initial_key(player_key) or ""), [])


def _initial_key(name):
    """'Connor McDavid' / 'C. McDavid' / 'c mcdavid' -> 'c mcdavid'."""
    try:
        from names import player_key as _pk
        parts = _pk(str(name).replace(".", ". ")).split()
    except Exception:
        return None
    if len(parts) < 2:
        if len(parts) == 1 and len(parts[0]) > 2:   # 'cmcdavid' -> 'c mcdavid'
            return f"{parts[0][0]} {parts[0][1:]}"
        return None
    return f"{parts[0][0]} {' '.join(parts[1:])}"


def status():
    """What the Settings screen shows."""
    man = _STATE["manifest"]
    files = (man or {}).get("files") or {}
    return {"token": token() is not None, "loaded": man is not None, "files": len(files),
            "rows": sum(int(m.get("rows") or 0) for m in files.values()),
            "created_at": (man or {}).get("created_at"), "error": _STATE["error"]}
