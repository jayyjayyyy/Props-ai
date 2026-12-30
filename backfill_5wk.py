"""Five-week stats backfill: ESPN results + player box scores -> Supabase.

Why this exists
---------------
The stats model (model.py) already pulls each player's ESPN game log live, so
today's picks are not starved of history. What the app does *not* keep is a
persisted copy of recent results: props_outcomes/props_picks only cover games
the app itself boarded, and defense-vs-position / backtests / learning have to
re-fetch ESPN box scores game by game. This job fills that gap for the last
N weeks (default 5) for every supported league:

  props_game_results      one row per game: teams, final score, status,
                          venue, per-period linescores, team box-score stats
  props_player_game_logs  one row per player per game: team/opponent,
                          home/away, starter/DNP, and the full ESPN stat
                          dict (same stat names core.box_stats produces, so
                          core.stat_value / model.value read them as-is)

Stats and results only. This never reads ODDS_API_KEY and spends zero Odds
API credits: historical odds / closing lines / CLV for these games are NOT
backfilled (that is the separate, credit-burning core.backfill_game path,
which stays manual). A row here therefore cannot train the calibration or
check-weight learning by itself -- it is the results half that a future
accuracy/backtest pass joins against boards, picks, or hist lines.

Sources (public ESPN endpoints, no key -- the same ones core.py uses):
  GET {ESPN}/{path}/scoreboard?dates=YYYYMMDD   one call per league per day
  GET {ESPN}/{path}/summary?event=<id>          one call per finished game
Player logs come from the summary box score (all players, both teams, one
call) rather than per-athlete gamelog calls, which would be ~20x the traffic.

Volume / rate limits: 5 weeks is ~35 scoreboard calls per league plus one
summary per finished game (NBA/NHL a few hundred each, NFL/NCAAF fewer,
NCAAB potentially 1,500+). Requests are sequential with a polite delay
(--delay, default 0.25s), retries back off on 429/5xx, and every write is an
idempotent upsert on the natural key, so re-running the same command resumes
safely and never duplicates rows. Run one league at a time if you prefer:
--league NCAAB. A league with no games in the window (MLB in December) is
reported as off-season/empty, not an error.

Setup (once): run supabase/backfill_5wk.sql in the Supabase SQL editor.
Then, with SUPABASE_URL and SUPABASE_KEY in the environment (the same secret
key the odds pull uses; server-side only, never commit it):

  python backfill_5wk.py --dry-run --league NBA --weeks 5   # fetch + count, no writes
  python backfill_5wk.py --weeks 5                          # all leagues, writes
  python jobs/backfill.py --league NHL,NFL --weeks 5        # same, via jobs/

Exit code is 1 if any fetch/upsert failed (rows already written stay; just
re-run the same command -- upserts make it a resume, not a restart).
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ESPN = "https://site.api.espn.com/apis/site/v2/sports"  # same base as core.ESPN
LOCAL_TZ = ZoneInfo("America/New_York")                 # same day boundary as core

# ESPN path per league, mirroring core.SPORTS. Extra scoreboard params widen
# the college boards past ESPN's default top-25/FBS-featured slice: groups=50
# is all of Division I men's basketball, groups=80 is FBS football.
LEAGUES = {
    "NBA": ("basketball/nba", {}),
    "NHL": ("hockey/nhl", {}),
    "NFL": ("football/nfl", {}),
    "NCAAB": ("basketball/mens-college-basketball", {"groups": "50", "limit": "1000"}),
    "NCAAF": ("football/college-football", {"groups": "80", "limit": "1000"}),
    "MLB": ("baseball/mlb", {}),
}
DEFAULT_LEAGUES = list(LEAGUES)  # MLB included; empty in winter is handled, not fatal

GAMES_TABLE = "props_game_results"
PLAYERS_TABLE = "props_player_game_logs"
GAMES_CONFLICT = "league,espn_event_id"
PLAYERS_CONFLICT = "league,espn_event_id,player_id"


# ---------- small pure helpers (mirrors of core.py, kept dependency-free) ----------
def pkey(name):
    """Player match key, identical to core.pkey so rows join to picks/boards."""
    from names import player_key
    return player_key(name)


def window(weeks, end=None, days=None):
    """Inclusive [start, end] covering the last `weeks` * 7 days (or `days`
    days, for the rolling refresh) ending `end` (default: today ET)."""
    raw_n = days if days is not None else (7 * weeks if isinstance(weeks, (int, float)) else None)
    if isinstance(raw_n, bool) or not isinstance(raw_n, (int, float)) \
            or not math.isfinite(raw_n) or not float(raw_n).is_integer() \
            or not 1 <= raw_n <= 366:
        raise ValueError("window must be 1..366 whole days")
    n = int(raw_n)
    if isinstance(end, datetime):
        end = end.date()
    end = end or datetime.now(LOCAL_TZ).date()
    if not isinstance(end, date):
        raise ValueError("window end must be a date")
    return end - timedelta(days=n - 1), end


def parse_leagues(raw):
    """'nba, NHL' -> ['NBA', 'NHL']; unknown names are a hard error, not a skip."""
    if not raw:
        return list(DEFAULT_LEAGUES)
    out = []
    for part in str(raw).replace(";", ",").split(","):
        name = part.strip().upper()
        if not name:
            continue
        if name not in LEAGUES:
            raise ValueError(f"unknown league {name!r}; supported: {', '.join(LEAGUES)}")
        if name not in out:
            out.append(name)
    return out or list(DEFAULT_LEAGUES)


def _num(v):
    """ESPN score/stat value -> float or None. Scores arrive as '112', 112,
    or {'value': 112.0, 'displayValue': '112'} depending on the endpoint."""
    if isinstance(v, dict):
        v = v.get("value", v.get("displayValue"))
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(str(v).strip().split("-")[0])
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v) if math.isfinite(v) else False
    return str(v or "").strip().lower() in ("true", "1", "yes")


def _linescores(competitor):
    out = []
    rows = competitor.get("linescores") if isinstance(competitor, dict) else None
    for x in rows if isinstance(rows, list) else []:
        v = _num(x)
        if v is None or v < 0:
            return []
        out.append(v)
    return out


def _played(stats, did_not_play):
    """Mirror core.box_stats/grading: listed but DNP, 0:00, or an all-zero
    line is a void, not a real zero game."""
    if _bool(did_not_play) or not isinstance(stats, dict):
        return False
    minutes = str(stats.get("minutes", "")).strip()
    if minutes in ("0", "0.0", "0:00", "00:00", "0:00.0", "00:00:00"):
        return False
    for v in stats.values():
        n = _num(v)
        if n is not None and n != 0:
            return True
    return False


# ---------- ESPN payload -> rows ----------
def game_row(league, event, fetched_at=None):
    """One scoreboard event -> props_game_results row, or None if unusable.
    Unfinished games are kept (status/completed say so, scores may be null):
    the window doubles as the recent schedule, rest/back-to-back included."""
    if not isinstance(event, dict) or not event.get("id"):
        return None
    comps = event.get("competitions")
    comp = comps[0] if isinstance(comps, list) and comps and isinstance(comps[0], dict) else {}
    competitors = [c for c in comp.get("competitors") or [] if isinstance(c, dict)] \
        if isinstance(comp.get("competitors"), list) else []
    if len(competitors) < 2:
        return None
    home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away = next((c for c in competitors if c is not home and c.get("homeAway") == "away"),
                next((c for c in competitors if c is not home), None))
    if away is None:
        return None
    status_src = comp.get("status") if isinstance(comp.get("status"), dict) else \
        event.get("status") if isinstance(event.get("status"), dict) else {}
    status = status_src.get("type") if isinstance(status_src.get("type"), dict) else {}
    season = event.get("season") if isinstance(event.get("season"), dict) else {}

    def side(c):
        team = c.get("team") if isinstance(c.get("team"), dict) else {}
        records = c.get("records") if isinstance(c.get("records"), list) else []
        record = records[0] if records and isinstance(records[0], dict) else {}
        score = _num(c.get("score"))
        return {
            "id": str(team.get("id") or ""),
            "name": str(team.get("displayName") or team.get("name") or ""),
            "abbr": str(team.get("abbreviation") or ""),
            "score": score if score is not None and score >= 0 else None,
            "linescores": _linescores(c),
            "record": str(record.get("summary") or ""),
        }

    h, a = side(home), side(away)
    if h["id"] and h["id"] == a["id"]:
        return None  # same team on both sides is a corrupt event, not a final
    venue = comp.get("venue") if isinstance(comp.get("venue"), dict) else {}
    year = _num(season.get("year"))
    return {
        "league": league,
        "espn_event_id": str(event["id"]),
        "game_date": str(event.get("date") or comp.get("date") or ""),
        "season_year": int(year) if year is not None and 1900 <= year <= 2100 else None,
        "season_type": season.get("type") if isinstance(season.get("type"), (int, str)) else None,
        "status": str(status.get("name") or status.get("state") or ""),
        "completed": _bool(status.get("completed")),
        "home_team_id": h["id"], "home_team": h["name"], "home_abbr": h["abbr"],
        "home_score": h["score"], "home_record": h["record"],
        "away_team_id": a["id"], "away_team": a["name"], "away_abbr": a["abbr"],
        "away_score": a["score"], "away_record": a["record"],
        "neutral_site": _bool(comp.get("neutralSite")),
        "conference_game": _bool(comp.get("conferenceCompetition")),
        "venue": str(venue.get("fullName") or ""),
        "linescores": {"home": h["linescores"], "away": a["linescores"]},
        "team_stats": {},
        "source": "espn_scoreboard",
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
    }

def _team_stats(summary, game):
    """boxscore.teams[] -> {home: {stat: displayValue}, away: {...}} matched
    to the game row by team id (falling back to box-score order)."""
    out = {"home": {}, "away": {}}
    box = summary.get("boxscore") if isinstance(summary, dict) else None
    teams = box.get("teams") if isinstance(box, dict) else None
    for i, entry in enumerate(teams if isinstance(teams, list) else []):
        if not isinstance(entry, dict):
            continue
        team = entry.get("team") if isinstance(entry.get("team"), dict) else {}
        tid = str(team.get("id") or "")
        if tid and tid == game.get("home_team_id"):
            side = "home"
        elif tid and tid == game.get("away_team_id"):
            side = "away"
        elif tid and game.get("home_team_id") and game.get("away_team_id"):
            continue  # a third team's stats must not overwrite either side
        else:
            side = "home" if i == 0 else "away"
        stats = {}
        rows = entry.get("statistics") if isinstance(entry.get("statistics"), list) else []
        for st in rows:
            if not isinstance(st, dict):
                continue
            name = str(st.get("name") or st.get("label") or "")
            val = st.get("displayValue", st.get("value", ""))
            if name and isinstance(val, (str, int, float)) and not isinstance(val, bool):
                stats[name] = val
        if stats or not out[side]:
            out[side] = stats
    return out

def player_rows(league, game, summary, fetched_at=None):
    """One summary box score -> props_player_game_logs rows.

    Stat dicts use ESPN's raw names/values exactly like core.box_stats
    (pitching stats get the p_ prefix), so core.stat_value(market) and
    model.value(market, stats) work on a stored row unchanged. A player in
    several stat groups (NFL passing+rushing, MLB batting+pitching) is one
    merged row, matching the (league, event, player) natural key."""
    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat()
    if not isinstance(game, dict) or not isinstance(summary, dict):
        return []
    box = summary.get("boxscore") if isinstance(summary.get("boxscore"), dict) else {}
    team_entries = box.get("players") if isinstance(box.get("players"), list) else []
    by_player = {}
    for team_entry in team_entries:
        if not isinstance(team_entry, dict):
            continue
        team = team_entry.get("team") if isinstance(team_entry.get("team"), dict) else {}
        team_id = str(team.get("id") or "")
        team_name = str(team.get("displayName") or "")
        if team_id and team_id == str(game.get("home_team_id") or ""):
            is_home = True
        elif team_id and team_id == str(game.get("away_team_id") or ""):
            is_home = False
        elif team_name and team_name == game.get("home_team"):
            is_home = True
        elif team_name and team_name == game.get("away_team"):
            is_home = False
        else:
            continue  # unknown/third team: attributing it to away corrupts DvP
        opp = {"id": game.get("away_team_id", "") if is_home else game.get("home_team_id", ""),
               "name": game.get("away_team", "") if is_home else game.get("home_team", ""),
               "abbr": game.get("away_abbr", "") if is_home else game.get("home_abbr", "")}
        groups = team_entry.get("statistics") if isinstance(team_entry.get("statistics"), list) else []
        for group in groups:
            if not isinstance(group, dict):
                continue
            keys = group.get("keys") or group.get("names") or []
            if not isinstance(keys, list):
                continue
            keys = [str(k) for k in keys if isinstance(k, (str, int))]
            pitching = "earnedRuns" in keys  # same test as core.box_stats
            athletes = group.get("athletes") if isinstance(group.get("athletes"), list) else []
            for entry in athletes:
                if not isinstance(entry, dict):
                    continue
                athlete = entry.get("athlete") if isinstance(entry.get("athlete"), dict) else {}
                name = str(athlete.get("displayName") or "").strip()
                if not name:
                    continue
                player_id = str(athlete.get("id") or "") or f"name:{pkey(name)}"
                row = by_player.get(player_id)
                if row is not None and row["team_id"] != team_id:
                    continue  # same id on both teams: keep first, batch key is unique
                if row is None:
                    pos = athlete.get("position") if isinstance(athlete.get("position"), dict) else {}
                    row = by_player[player_id] = {
                        "league": league,
                        "espn_event_id": game.get("espn_event_id", ""),
                        "game_date": game.get("game_date", ""),
                        "player_id": player_id,
                        "player_name": name,
                        "player_key": pkey(name),
                        "position": str(pos.get("abbreviation") or ""),
                        "team_id": team_id,
                        "team": team_name or (game.get("home_team", "") if is_home
                                              else game.get("away_team", "")),
                        "team_abbr": str(team.get("abbreviation") or
                                         (game.get("home_abbr", "") if is_home
                                          else game.get("away_abbr", ""))),
                        "opponent_id": opp["id"], "opponent": opp["name"],
                        "opponent_abbr": opp["abbr"],
                        "home_away": "home" if is_home else "away",
                        "starter": _bool(entry.get("starter")),
                        "did_not_play": _bool(entry.get("didNotPlay")),
                        "played": False,
                        "stats": {},
                        "source": "espn_summary",
                        "fetched_at": fetched_at,
                    }
                row["starter"] = row["starter"] or _bool(entry.get("starter"))
                row["did_not_play"] = row["did_not_play"] and _bool(entry.get("didNotPlay")) \
                    if row["stats"] else _bool(entry.get("didNotPlay"))
                stats = entry.get("stats") if isinstance(entry.get("stats"), list) else []
                for k, v in zip(keys, stats):
                    if isinstance(v, (str, int, float)) and not isinstance(v, bool) \
                            and (not isinstance(v, float) or math.isfinite(v)):
                        row["stats"][("p_" + k) if pitching else k] = v
    for row in by_player.values():
        row["played"] = _played(row["stats"], row["did_not_play"])
    if league == "MLB":
        _add_mlb_sim_lines(by_player, summary)
    return list(by_player.values())


# The MLB sim (bsim/mlb.py) is built from per-game lines the box score lacks (plate
# appearances, doubles, triples, hit by pitch, batters faced, batter side). They are counted
# from the summary's play-by-play (bsim/mlb_espn.py) and stored next to ESPN's own stats with
# an "x_" prefix, so stat_value / model.value never see them.
MLB_X_BAT = ("PA", "AB", "H", "2B", "3B", "HR", "BB", "SO", "HBP")
MLB_X_PIT = ("TBF", "H", "2B", "3B", "HR", "BB", "SO", "HBP", "GS")


def _add_mlb_sim_lines(by_player, summary):
    try:
        from bsim import mlb_espn
        lines = mlb_espn.game_lines(summary)
    except Exception as e:  # never lose the box-score rows over the extra fields
        print(f"  MLB play-by-play lines skipped: {e}")
        return
    for pid, row in by_player.items():
        st = row["stats"]
        b, p = lines["bat"].get(pid), lines["pit"].get(pid)
        if b:
            for k in MLB_X_BAT:
                st[f"x_b{k}"] = int(b.get(k) or 0)
            if b.get("order") is not None:
                st["x_order"] = b["order"]
        if p:
            for k in MLB_X_PIT:
                st[f"x_p{k}"] = int(p.get(k) or 0)
        bats, throws = lines["hands"].get(pid) or (None, None)
        if bats:
            st["x_bats"] = bats
        if throws:
            st["x_throws"] = throws
        if b or p:
            st["x_check"] = len([k for k in lines["check"] if k[0] == pid])

# ---------- HTTP (stdlib only: the job runs anywhere, no pip install) ----------
def http_get_json(url, params=None, timeout=30, retries=3, sleep=time.sleep):
    """GET JSON with bounded retry/backoff. 429/5xx and network errors retry
    (Retry-After honoured, capped); other 4xx fail fast."""
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    retries = int(retries) if isinstance(retries, (int, float)) and math.isfinite(retries) else 3
    retries = max(0, min(retries, 5))
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        timeout = 30
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(full, headers={
                "User-Agent": "BetterBetsAI-backfill/1.0 (stats backfill; contact: repo owner)",
                "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 429 and e.code < 500:
                raise
            try:
                retry_after = float(e.headers.get("Retry-After") or 0)
            except (TypeError, ValueError):
                retry_after = 0  # HTTP-date form: fall back to backoff
            if not math.isfinite(retry_after) or retry_after < 0:
                retry_after = 0
            wait = min(retry_after or 2 ** attempt, 30)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            wait = 2 ** attempt
        if attempt < retries:
            sleep(wait)
    raise last or RuntimeError("request failed")


def supabase_env(env=None):
    env = os.environ if env is None else env
    return (env.get("SUPABASE_URL") or "").rstrip("/"), env.get("SUPABASE_KEY") or ""


def _sb_headers(key, prefer=None):
    h = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):  # legacy JWT-style keys also go in Authorization (core.sb)
        h["Authorization"] = f"Bearer {key}"
    if prefer:
        h["Prefer"] = prefer
    return h


def make_upsert(url, key, timeout=30):
    """Idempotent PostgREST upsert: POST ...?on_conflict=<natural key> with
    merge-duplicates, batched by the caller. Returns rows sent."""
    def upsert(table, rows, on_conflict):
        if not rows:
            return 0
        full = f"{url}/rest/v1/{table}?" + urllib.parse.urlencode({"on_conflict": on_conflict})
        req = urllib.request.Request(
            full, data=json.dumps(rows).encode("utf-8"), method="POST",
            headers=_sb_headers(key, "resolution=merge-duplicates,return=minimal"))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"Supabase upsert {table} HTTP {e.code}: {detail}") from e
        return len(rows)
    return upsert


def supabase_get(table, params, env=None, timeout=30):
    """Read helper for consumers of the backfilled tables (future accuracy /
    backtest passes). Returns [] when Supabase is not configured."""
    url, key = supabase_env(env)
    if not (url and key):
        return []
    full = f"{url}/rest/v1/{table}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers=_sb_headers(key))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "[]")



def supabase_get_all(table, params, env=None, cap=60000, page=1000):
    """Every row of a read, page by page. Supabase returns at most 1000
    rows per request whatever `limit` asks for, so one big-limit read
    silently drops the rest. params needs a stable `order`."""
    out = []
    while len(out) < cap:
        got = supabase_get(table, {**params, "limit": str(page),
                                   "offset": str(len(out))}, env=env)
        if not isinstance(got, list):
            break
        out.extend(got)
        if len(got) < page:
            break
    return out


def stored_completed_ids(league, since, env=None):
    """Event ids already stored as completed WITH player lines, for the
    tonight-finals sweep to skip re-fetching their box scores. A game
    stored completed but missing player rows is NOT skipped, so the
    next sweep retries its box score. Any read failure returns an
    empty set (re-fetch; upserts are idempotent)."""
    try:
        if isinstance(since, datetime):
            since = since.date()
        if isinstance(since, str):
            since = date.fromisoformat(since[:10])
        start = (since - timedelta(days=1)).isoformat()
        # Paged: a single read stops at 1000 rows, so on NCAAB nights (2,000+
        # player rows over two days) most finished games looked unstored and
        # their box scores were fetched and re-upserted every pull.
        games = supabase_get_all(GAMES_TABLE, {
            "select": "espn_event_id", "league": f"eq.{league.upper()}",
            "completed": "eq.true", "game_date": f"gte.{start}",
            "order": "espn_event_id.asc"}, env=env)
        if not games:
            return set()
        players = supabase_get_all(PLAYERS_TABLE, {
            "select": "espn_event_id", "league": f"eq.{league.upper()}",
            "game_date": f"gte.{start}",
            "order": "espn_event_id.asc,player_id.asc"}, env=env)
        if not isinstance(games, list) or not isinstance(players, list):
            return set()
        with_players = {str(r.get("espn_event_id")) for r in players if isinstance(r, dict)}
        return {str(r.get("espn_event_id")) for r in games if isinstance(r, dict)} & with_players
    except Exception:
        return set()


def _count_latest(url, key, table, league, completed_only=False, timeout=20):
    """(row count, latest game_date) for one league via PostgREST
    count=exact + a one-row page. Raises on HTTP error."""
    params = {"select": "game_date", "league": f"eq.{league}",
              "order": "game_date.desc"}
    if completed_only:
        params["completed"] = "eq.true"
    full = f"{url}/rest/v1/{table}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={
        **_sb_headers(key, "count=exact"), "Range": "0-0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        rows = json.loads(resp.read().decode("utf-8") or "[]")
        total = (resp.headers.get("Content-Range") or "").rsplit("/", 1)[-1]
    return (int(total) if total.isdigit() else None,
            (rows[0].get("game_date") if isinstance(rows, list) and rows
             and isinstance(rows[0], dict) else None))


def stored_counts(env=None):
    """Per-league stored finals + player-line counts for the app's
    game-memory status line: {league: {games, player_rows, latest}}.
    {} when Supabase is not configured; per-league failures degrade
    to None counts instead of sinking the whole status."""
    url, key = supabase_env(env)
    if not (url and key):
        return {}
    out = {}
    for league in LEAGUES:
        entry = {"games": None, "player_rows": None, "latest": None}
        try:
            entry["games"], entry["latest"] = _count_latest(
                url, key, GAMES_TABLE, league, completed_only=True)
        except Exception:
            pass
        try:
            entry["player_rows"], _ = _count_latest(
                url, key, PLAYERS_TABLE, league)
        except Exception:
            pass
        out[league] = entry
    return out


# ---------- the backfill itself ----------
# A finished game whose box score yields fewer player rows than this is
# "thin" (ESPN posted a partial/no box score). Counted and logged, not
# a failure: one boxscore-less game must not wedge a league's refresh,
# and the recheck day + tonight sweep keep retrying it.
MIN_PLAYER_ROWS = {"NBA": 10, "NCAAB": 10, "NHL": 24, "NFL": 30,
                   "NCAAF": 30, "MLB": 18}


def run_backfill(leagues=None, weeks=5, end=None, days=None, dry_run=False, include_players=True,
                 max_games=None, delay=0.25, batch_size=500, fetch_json=None,
                 upsert=None, sleep=time.sleep, log=print, skip_events=None, skip_season_types=()):
    """Fetch the window league by league, day by day; upsert as we go so a
    long NCAAB run that dies halfway keeps its progress (re-run to resume).

    fetch_json(url, params) -> dict and upsert(table, rows, on_conflict) are
    injectable for tests. In dry_run mode upsert is never called.
    Returns {league: {games, completed, player_rows, failures, ...}, ...}."""
    if isinstance(leagues, str) or leagues is None:
        leagues = parse_leagues(leagues)
    else:
        raw_leagues = leagues if isinstance(leagues, (list, tuple, set)) else []
        leagues = []
        for x in raw_leagues:
            name = str(x).strip().upper()
            if name not in LEAGUES:
                raise ValueError(f"unknown league {name!r}")
            if name not in leagues:
                leagues.append(name)
        if not leagues:
            raise ValueError("no leagues selected")
    batch_size = int(batch_size) if isinstance(batch_size, (int, float)) \
        and math.isfinite(batch_size) else 500
    batch_size = max(1, min(batch_size, 5000))
    delay = float(delay) if isinstance(delay, (int, float)) and math.isfinite(delay) else 0
    delay = max(0.0, min(delay, 5.0))
    if max_games is not None:
        max_games = max(0, int(max_games)) if isinstance(max_games, (int, float)) \
            and math.isfinite(max_games) else None
    start, end = window(weeks, end, days=days)
    fetch_json = fetch_json or (lambda url, params=None: http_get_json(url, params))
    if not dry_run and upsert is None:
        url, key = supabase_env()
        if not (url and key):
            raise RuntimeError("SUPABASE_URL / SUPABASE_KEY not set "
                               "(or pass --dry-run to fetch without writing)")
        upsert = make_upsert(url, key)

    log(f"backfill {start}..{end} ({days or 7 * weeks}d) leagues={','.join(leagues)} "
        f"{'DRY-RUN (no writes)' if dry_run else 'writing to Supabase'} "
        f"players={'yes' if include_players else 'no'}")
    summary = {}
    for league in leagues:
        path, extra = LEAGUES[league]
        stats = {"games": 0, "completed": 0, "player_rows": 0, "summaries": 0,
                 "failures": 0, "thin_games": 0, "skipped_summaries": 0,
                 "sample_game": None, "sample_player": None}
        summary[league] = stats
        pending_games, pending_players = [], []
        # Games stored without a summary this run (skipped as already
        # captured, summary failed, players off/capped, unfinished):
        # upserted WITHOUT team_stats/source so merge-duplicates cannot
        # blank a previously stored box score with {}.
        pending_games_bare = []
        seen_events = set()  # ESPN occasionally repeats an event across day boards;
        # a duplicate natural key inside one upsert batch would fail the whole batch

        def flush():
            # Clear each list only after its upsert succeeds: a failed
            # player batch must not discard games/players a retry in this
            # same run (or the final flush) can still write idempotently.
            if dry_run:
                pending_games.clear(); pending_games_bare.clear()
                pending_players.clear(); return
            if pending_games:
                upsert(GAMES_TABLE, list(pending_games), GAMES_CONFLICT)
                pending_games.clear()
            if pending_games_bare:
                bare = [{k: v for k, v in g.items()
                         if k not in ("team_stats", "source")}
                        for g in pending_games_bare]
                upsert(GAMES_TABLE, bare, GAMES_CONFLICT)
                pending_games_bare.clear()
            while pending_players:
                batch = pending_players[:batch_size]
                upsert(PLAYERS_TABLE, batch, PLAYERS_CONFLICT)
                del pending_players[:len(batch)]

        day = start
        while day <= end:
            try:
                board = fetch_json(f"{ESPN}/{path}/scoreboard",
                                   {"dates": day.strftime("%Y%m%d"), **extra})
            except Exception as e:  # one bad day must not sink the league
                stats["failures"] += 1
                log(f"  {league} {day} scoreboard FAILED: {e}")
                day += timedelta(days=1)
                continue
            if delay:
                sleep(delay)
            events = board.get("events") if isinstance(board, dict) else None
            if not isinstance(events, list):
                stats["failures"] += 1
                log(f"  {league} {day} scoreboard malformed (no events list)")
                day += timedelta(days=1)
                continue
            day_games = 0
            for event in events:
                try:
                    game = game_row(league, event)
                except Exception as e:
                    stats["failures"] += 1
                    log(f"  {league} {day} event parse FAILED: {e}")
                    continue
                if game is None or game["espn_event_id"] in seen_events:
                    continue
                if str(game["season_type"]) in {str(x) for x in skip_season_types}:
                    continue
                seen_events.add(game["espn_event_id"])
                stats["games"] += 1
                day_games += 1
                if stats["sample_game"] is None:
                    stats["sample_game"] = {k: game[k] for k in (
                        "espn_event_id", "game_date", "away_team", "away_score",
                        "home_team", "home_score", "completed")}
                got_summary = False
                if game["completed"]:
                    stats["completed"] += 1
                    if skip_events and game["espn_event_id"] in skip_events:
                        stats["skipped_summaries"] += 1
                    elif include_players and (max_games is None
                                              or stats["summaries"] < max_games):
                        try:
                            doc = fetch_json(f"{ESPN}/{path}/summary",
                                             {"event": game["espn_event_id"]})
                            if delay:
                                sleep(delay)
                            stats["summaries"] += 1
                            game["team_stats"] = _team_stats(doc, game)
                            game["source"] = "espn_scoreboard+summary"
                            rows = player_rows(league, game, doc)
                            stats["player_rows"] += len(rows)
                            if len(rows) < MIN_PLAYER_ROWS.get(league, 10):
                                stats["thin_games"] += 1
                                log(f"  {league} game {game['espn_event_id']} "
                                    f"thin box score: {len(rows)} player rows "
                                    "(will retry on recheck/sweep)")
                            if rows and stats["sample_player"] is None:
                                r = rows[0]
                                stats["sample_player"] = {
                                    "player_name": r["player_name"], "team_abbr": r["team_abbr"],
                                    "opponent_abbr": r["opponent_abbr"],
                                    "home_away": r["home_away"], "played": r["played"],
                                    "stats": dict(list(r["stats"].items())[:6])}
                            pending_players.extend(rows)
                            got_summary = True
                        except Exception as e:
                            stats["failures"] += 1
                            log(f"  {league} game {game['espn_event_id']} summary FAILED: {e}")
                (pending_games if got_summary else pending_games_bare).append(game)
                if (len(pending_players) >= batch_size
                        or len(pending_games) + len(pending_games_bare) >= batch_size):
                    try:
                        flush()
                    except Exception as e:
                        stats["failures"] += 1
                        log(f"  {league} upsert FAILED (kept pending; re-run to resume): {e}")
            log(f"  {league} {day}: {day_games} games "
                f"(total {stats['games']}, completed {stats['completed']}, "
                f"player rows {stats['player_rows']}, failures {stats['failures']})")
            day += timedelta(days=1)
        try:
            flush()
        except Exception as e:
            stats["failures"] += 1
            log(f"  {league} final upsert FAILED (re-run to resume): {e}")
        if stats["games"] == 0:
            log(f"  {league}: no games in window -- off-season or empty schedule, skipping")
        log(f"{league} done: {stats['games']} games ({stats['completed']} completed), "
            f"{stats['player_rows']} player rows from {stats['summaries']} box scores, "
            f"{stats['failures']} failures")
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Backfill the last N weeks of ESPN results + player box scores "
                    "into Supabase (stats only; no odds, no API credits).")
    ap.add_argument("--weeks", type=int, default=5, help="weeks of history (default 5)")
    ap.add_argument("--league", default="",
                    help="comma list, e.g. NBA,NHL (default: all supported leagues)")
    ap.add_argument("--end", default="",
                    help="last day of the window, YYYY-MM-DD (default: today ET)")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch from ESPN and report counts/samples; write nothing, "
                         "need no Supabase env vars")
    ap.add_argument("--no-players", action="store_true",
                    help="team results/schedules only; skip per-game box scores")
    ap.add_argument("--max-games", type=int, default=None,
                    help="cap box-score fetches per league (smoke tests / samples)")
    ap.add_argument("--delay", type=float, default=0.25,
                    help="seconds between ESPN requests (default 0.25)")
    ap.add_argument("--batch-size", type=int, default=500, help="upsert batch size")
    args = ap.parse_args(argv)
    end = date.fromisoformat(args.end) if args.end else None
    try:
        summary = run_backfill(leagues=args.league or None, weeks=args.weeks, end=end,
                               dry_run=args.dry_run,
                               include_players=not args.no_players,
                               max_games=args.max_games, delay=args.delay,
                               batch_size=args.batch_size)
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    failures = sum(s["failures"] for s in summary.values())
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if not kk.startswith("sample")}
                      for k, v in summary.items()}, indent=2))
    for league, s in summary.items():
        if s["sample_game"]:
            print(f"sample {league} game: {json.dumps(s['sample_game'])}")
        if s["sample_player"]:
            print(f"sample {league} player: {json.dumps(s['sample_player'])}")
    if failures:
        print(f"{failures} failure(s); rows already written are kept -- "
              "re-run the same command to resume (upserts are idempotent).",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
