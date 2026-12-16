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
import os
import re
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
    n = days if days is not None else 7 * weeks
    if n < 1:
        raise ValueError("window must be at least 1 day")
    end = end or datetime.now(LOCAL_TZ).date()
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
    try:
        return float(str(v).split("-")[0])
    except (TypeError, ValueError):
        return None


def _linescores(competitor):
    out = []
    for x in competitor.get("linescores") or []:
        v = _num(x)
        if v is None:
            return []
        out.append(v)
    return out


def _played(stats, did_not_play):
    """Mirror core.box_stats/grading: listed but DNP, 0:00, or an all-zero
    line is a void, not a real zero game."""
    if did_not_play:
        return False
    if str(stats.get("minutes", "")) in ("0", "0:00"):
        return False
    return any(str(v) not in ("0", "0.0", "0-0", "--", "", "0:00", "None")
               for v in stats.values())


# ---------- ESPN payload -> rows ----------
def game_row(league, event, fetched_at=None):
    """One scoreboard event -> props_game_results row, or None if unusable.
    Unfinished games are kept (status/completed say so, scores may be null):
    the window doubles as the recent schedule, rest/back-to-back included."""
    comp = (event.get("competitions") or [{}])[0]
    competitors = comp.get("competitors") or []
    if not event.get("id") or len(competitors) < 2:
        return None
    home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
    away = next((c for c in competitors if c is not home), competitors[1])
    status = (comp.get("status") or event.get("status") or {}).get("type") or {}
    season = event.get("season") or {}

    def side(c):
        team = c.get("team") or {}
        return {
            "id": str(team.get("id") or ""),
            "name": team.get("displayName") or team.get("name") or "",
            "abbr": team.get("abbreviation") or "",
            "score": _num(c.get("score")),
            "linescores": _linescores(c),
            "record": ((c.get("records") or [{}])[0] or {}).get("summary", ""),
        }

    h, a = side(home), side(away)
    venue = comp.get("venue") or {}
    return {
        "league": league,
        "espn_event_id": str(event["id"]),
        "game_date": event.get("date") or comp.get("date") or "",
        "season_year": season.get("year"),
        "season_type": season.get("type"),
        "status": status.get("name") or status.get("state") or "",
        "completed": bool(status.get("completed")),
        "home_team_id": h["id"], "home_team": h["name"], "home_abbr": h["abbr"],
        "home_score": h["score"], "home_record": h["record"],
        "away_team_id": a["id"], "away_team": a["name"], "away_abbr": a["abbr"],
        "away_score": a["score"], "away_record": a["record"],
        "neutral_site": bool(comp.get("neutralSite")),
        "conference_game": bool(comp.get("conferenceCompetition")),
        "venue": venue.get("fullName") or "",
        "linescores": {"home": h["linescores"], "away": a["linescores"]},
        "team_stats": {},
        "source": "espn_scoreboard",
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
    }


def _team_stats(summary, game):
    """boxscore.teams[] -> {home: {stat: displayValue}, away: {...}} matched
    to the game row by team id (falling back to box-score order)."""
    out = {"home": {}, "away": {}}
    teams = (summary.get("boxscore") or {}).get("teams") or []
    for i, entry in enumerate(teams):
        tid = str((entry.get("team") or {}).get("id") or "")
        side = "home" if tid and tid == game["home_team_id"] else \
            "away" if tid and tid == game["away_team_id"] else \
            ("home" if i == 0 else "away")
        stats = {}
        for s in entry.get("statistics") or []:
            name = s.get("name") or s.get("label") or ""
            if name:
                stats[name] = s.get("displayValue", s.get("value", ""))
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
    by_player = {}
    for team_entry in (summary.get("boxscore") or {}).get("players") or []:
        team = team_entry.get("team") or {}
        team_id = str(team.get("id") or "")
        is_home = team_id == game["home_team_id"]
        opp = {"id": game["away_team_id"] if is_home else game["home_team_id"],
               "name": game["away_team"] if is_home else game["home_team"],
               "abbr": game["away_abbr"] if is_home else game["home_abbr"]}
        for group in team_entry.get("statistics") or []:
            keys = group.get("keys") or group.get("names") or []
            pitching = "earnedRuns" in keys  # same test as core.box_stats
            for entry in group.get("athletes") or []:
                athlete = entry.get("athlete") or {}
                name = athlete.get("displayName") or ""
                if not name:
                    continue
                player_id = str(athlete.get("id") or "") or f"name:{pkey(name)}"
                row = by_player.get(player_id)
                if row is None:
                    row = by_player[player_id] = {
                        "league": league,
                        "espn_event_id": game["espn_event_id"],
                        "game_date": game["game_date"],
                        "player_id": player_id,
                        "player_name": name,
                        "player_key": pkey(name),
                        "position": (athlete.get("position") or {}).get("abbreviation", ""),
                        "team_id": team_id,
                        "team": team.get("displayName") or (game["home_team"] if is_home
                                                            else game["away_team"]),
                        "team_abbr": team.get("abbreviation") or (game["home_abbr"] if is_home
                                                                  else game["away_abbr"]),
                        "opponent_id": opp["id"], "opponent": opp["name"],
                        "opponent_abbr": opp["abbr"],
                        "home_away": "home" if is_home else "away",
                        "starter": bool(entry.get("starter")),
                        "did_not_play": bool(entry.get("didNotPlay")),
                        "played": False,
                        "stats": {},
                        "source": "espn_summary",
                        "fetched_at": fetched_at,
                    }
                row["starter"] = row["starter"] or bool(entry.get("starter"))
                row["did_not_play"] = row["did_not_play"] and bool(entry.get("didNotPlay")) \
                    if row["stats"] else bool(entry.get("didNotPlay"))
                for k, v in zip(keys, entry.get("stats") or []):
                    row["stats"][("p_" + k) if pitching else k] = v
    for row in by_player.values():
        row["played"] = _played(row["stats"], row["did_not_play"])
    return list(by_player.values())


# ---------- HTTP (stdlib only: the job runs anywhere, no pip install) ----------
def http_get_json(url, params=None, timeout=30, retries=3, sleep=time.sleep):
    """GET JSON with bounded retry/backoff. 429/5xx and network errors retry
    (Retry-After honoured, capped); other 4xx fail fast."""
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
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
            wait = min(float(e.headers.get("Retry-After") or 0) or 2 ** attempt, 30)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            wait = 2 ** attempt
        if attempt < retries:
            sleep(wait)
    raise last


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


def load_player_logs(league, player, weeks=5, limit=100, env=None):
    """Stored game logs for one player (name or player_key), newest first.
    Rows carry the same `stats` dict shape model.season_log produces."""
    start, _ = window(weeks)
    # Rows written before the accent-folding key carry the legacy key;
    # match either so stored logs don't vanish during the transition.
    from names import legacy_player_key
    keys = {pkey(player), legacy_player_key(player)}
    params = {"select": "*", "league": f"eq.{league.upper()}",
              "game_date": f"gte.{start.isoformat()}",
              "order": "game_date.desc", "limit": str(limit)}
    if len(keys) == 1:
        params["player_key"] = f"eq.{keys.pop()}"
    else:
        params["or"] = "(" + ",".join(f"player_key.eq.{k}" for k in sorted(keys)) + ")"
    return supabase_get(PLAYERS_TABLE, params, env=env)


def load_team_results(league, team_id, weeks=5, limit=100, env=None):
    """Stored results involving one ESPN team id, newest first."""
    start, _ = window(weeks)
    return supabase_get(GAMES_TABLE, {
        "select": "*", "league": f"eq.{league.upper()}",
        "or": f"(home_team_id.eq.{team_id},away_team_id.eq.{team_id})",
        "game_date": f"gte.{start.isoformat()}",
        "order": "game_date.desc", "limit": str(limit)}, env=env)


def stored_completed_ids(league, since, env=None):
    """Event ids already stored as completed WITH player lines, for the
    tonight-finals sweep to skip re-fetching their box scores. A game
    stored completed but missing player rows is NOT skipped, so the
    next sweep retries its box score. Any read failure returns an
    empty set (re-fetch; upserts are idempotent)."""
    try:
        start = (since - timedelta(days=1)).isoformat()
        games = supabase_get(GAMES_TABLE, {
            "select": "espn_event_id", "league": f"eq.{league.upper()}",
            "completed": "eq.true", "game_date": f"gte.{start}",
            "limit": "5000"}, env=env)
        if not games:
            return set()
        players = supabase_get(PLAYERS_TABLE, {
            "select": "espn_event_id", "league": f"eq.{league.upper()}",
            "game_date": f"gte.{start}", "limit": "50000"}, env=env)
        with_players = {str(r.get("espn_event_id")) for r in players or []}
        return {str(r.get("espn_event_id")) for r in games} & with_players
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
            (rows[0].get("game_date") if rows else None))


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
                 upsert=None, sleep=time.sleep, log=print, skip_events=None):
    """Fetch the window league by league, day by day; upsert as we go so a
    long NCAAB run that dies halfway keeps its progress (re-run to resume).

    fetch_json(url, params) -> dict and upsert(table, rows, on_conflict) are
    injectable for tests. In dry_run mode upsert is never called.
    Returns {league: {games, completed, player_rows, failures, ...}, ...}."""
    leagues = parse_leagues(leagues) if isinstance(leagues, str) or leagues is None \
        else [str(x).upper() for x in leagues]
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
            for i in range(0, len(pending_players), batch_size):
                upsert(PLAYERS_TABLE, pending_players[i:i + batch_size], PLAYERS_CONFLICT)
            pending_players.clear()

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
            events = board.get("events") or []
            day_games = 0
            for event in events:
                game = game_row(league, event)
                if game is None or game["espn_event_id"] in seen_events:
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
                        log(f"  {league} upsert FAILED (re-run to resume): {e}")
                        pending_games.clear(); pending_games_bare.clear()
                        pending_players.clear()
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
