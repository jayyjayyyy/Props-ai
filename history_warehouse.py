"""Free multi-season historical stats warehouse (reference data only).

Justin asked for past seasons for every league as reference data for the
AI, with accuracy testing as an acceptance gate. This module ingests
completed seasons from free season files / public APIs into the SAME
Supabase tables the 5-week backfill already uses
(props_game_results / props_player_game_logs), so no new SQL is needed:

  NBA    SportsDataverse ESPN player/team box season files (ESPN ids)
  NCAAB  SportsDataverse ESPN player/team box season files (ESPN ids)
  NCAAF  SportsDataverse ESPN player/team box + schedule files (ESPN ids)
  NHL    SportsDataverse (fastRhockey) skater/goalie/team box + schedule
         files (NHL league ids, namespaced "nhl:<game_id>")
  NFL    nflverse weekly player stats + games file (GSIS player ids,
         ESPN event id when the games file carries one)
  MLB    MLB Stats API schedule + per-game box scores (MLBAM ids,
         namespaced "mlb:<gamePk>" / "mlbam:<person id>")

It piggybacks on the scheduled odds pull like auto_backfill: each pull
spends a bounded budget on the next unfinished league-season (MLB is
chunked by month because box scores are per game), progress and the
per-season accuracy report live in props_settings, and a failure is
logged and retried next pull -- never fatal to the pull, never spends
Odds API credits.

IMPORTANT: this is reference/training data. Nothing here feeds live
pick probabilities. A season only becomes training-grade when its
accuracy report passes the gates in validate_season(); the walk-forward
harness in history_backtest.py decides whether history actually helps
before any model change ships.

Accuracy gate per league-season (validate_season):
  game count inside the expected range, zero duplicate natural keys
  after de-duplication (source duplicates counted, not hidden), blank
  player-id rows counted and excluded, >=99% of player rows join to a
  game row, player-stat sums reconcile to team totals/final score
  (NHL shootout winner goal is a known +1 exception), sanity ranges
  (minutes, negative counting stats, dates inside the season window,
  no future-dated completed games). Failing seasons are stored but
  flagged not-training-grade in the status Justin sees.
"""
import csv
import io
import json
import os
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

from names import player_key

SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
NFLV = "https://github.com/nflverse/nflverse-data/releases/download"
MLB_API = "https://statsapi.mlb.com/api/v1"

MARKER_KEY = "history_warehouse_v1"
STATUS_KEY = "history_warehouse"
GAMES_TABLE = "props_game_results"
PLAYERS_TABLE = "props_player_game_logs"
GAMES_CONFLICT = "league,espn_event_id"
PLAYERS_CONFLICT = "league,espn_event_id,player_id"

# Completed seasons only (the rolling 5-week refresh owns the current
# season). Basketball/hockey seasons are named by their ending year,
# football/baseball by their starting year, matching the source files.
SEASONS = {
    "NBA": [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019],
    "NHL": [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019],
    "NFL": [2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018],
    "NCAAF": [2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018],
    "NCAAB": [2026, 2025, 2024, 2023, 2022, 2021],
    "MLB": [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019],
}
LEAGUES = ["NBA", "NHL", "NFL", "NCAAF", "NCAAB", "MLB"]
MLB_MONTHS = [3, 4, 5, 6, 7, 8, 9, 10, 11]

# Expected completed-game ranges per season (regular + playoffs where
# the source includes them). COVID-shortened seasons get their own
# ranges so a correct short season is not flagged as missing games.
EXPECTED_GAMES = {
    "NBA": (1250, 1420), "NHL": (1320, 1480), "NFL": (260, 300),
    "NCAAF": (820, 1050), "NCAAB": (5800, 6800), "MLB": (2380, 2560),
}
EXPECTED_OVERRIDES = {
    ("NBA", 2020): (1000, 1250), ("NBA", 2021): (1050, 1280),
    ("NHL", 2020): (1000, 1250), ("NHL", 2021): (850, 1050),
    ("NFL", 2018): (250, 285), ("NFL", 2019): (250, 285),
    ("NFL", 2020): (250, 290),
    ("NCAAF", 2020): (550, 900),
    ("NCAAB", 2021): (4000, 5000),  # COVID-shortened: 4,283 games
    ("MLB", 2020): (850, 1020),
}
# Season date windows (inclusive) for the sanity check.
SEASON_WINDOW = {
    "NBA": ((9, 1), (8, 31)), "NCAAB": ((10, 1), (5, 31)),
    "NHL": ((9, 1), (8, 31)), "NFL": ((8, 1), (3, 31)),
    "NCAAF": ((8, 1), (2, 28)), "MLB": ((2, 1), (11, 30)),
}


def work_units():
    """League-season units, most recent season of every league first so
    the most useful history lands earliest. MLB splits by month."""
    units = []
    depth = max(len(v) for v in SEASONS.values())
    for i in range(depth):
        for league in LEAGUES:
            if i >= len(SEASONS[league]):
                continue
            season = SEASONS[league][i]
            if league == "MLB":
                units += [f"MLB:{season}:{m:02d}" for m in MLB_MONTHS]
            else:
                units.append(f"{league}:{season}")
    return units


def season_of(unit):
    parts = unit.split(":")
    return parts[0], int(parts[1])


# ---------- small helpers ----------

def _num(v):
    try:
        if v in ("", None, "NA", "NaN"):
            return None
        n = float(str(v).replace("+", ""))
        # "nan"/"inf" in any case from a CSV is missing data, not a stat:
        # NaN kept here crashed _int and passed sanity checks silently.
        return n if n == n and abs(n) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None else None


def _truthy(v):
    return str(v).strip().lower() in ("true", "1", "t", "yes")


def _date_iso(v):
    """Source date/datetime -> ISO timestamptz string (date-only becomes
    noon UTC so the ET calendar day never shifts)."""
    s = str(v or "").strip()
    if not s:
        return ""
    if len(s) == 10:
        return s + "T12:00:00+00:00"
    return s.replace(" ", "T")


def _game(league, event_id, game_date, season, season_type, home, away,
          source, venue="", neutral=False, conference=False,
          team_stats=None):
    return {
        "league": league, "espn_event_id": str(event_id),
        "game_date": _date_iso(game_date), "season_year": season,
        "season_type": season_type, "status": "final", "completed": True,
        "home_team_id": str(home.get("id") or ""),
        "home_team": home.get("name") or "",
        "home_abbr": home.get("abbr") or "",
        "home_score": home.get("score"), "home_record": "",
        "away_team_id": str(away.get("id") or ""),
        "away_team": away.get("name") or "",
        "away_abbr": away.get("abbr") or "",
        "away_score": away.get("score"), "away_record": "",
        "neutral_site": bool(neutral), "conference_game": bool(conference),
        "venue": venue or "", "linescores": {},
        "team_stats": team_stats or {}, "source": source,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def _player(league, event_id, game_date, player_id, name, position,
            team, opponent, home_away, starter, did_not_play, played,
            stats, source):
    return {
        "league": league, "espn_event_id": str(event_id),
        "game_date": _date_iso(game_date), "player_id": str(player_id),
        "player_name": name or "", "player_key": player_key(name or ""),
        "position": position or "",
        "team_id": str(team.get("id") or ""), "team": team.get("name") or "",
        "team_abbr": team.get("abbr") or "",
        "opponent_id": str(opponent.get("id") or ""),
        "opponent": opponent.get("name") or "",
        "opponent_abbr": opponent.get("abbr") or "",
        "home_away": home_away or "", "starter": bool(starter),
        "did_not_play": bool(did_not_play), "played": bool(played),
        "stats": stats, "source": source,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def _clean_stats(mapping):
    """{stat: raw} -> {stat: number} dropping blanks; keeps legit
    negatives (plus/minus, rushing yards)."""
    out = {}
    for k, v in mapping.items():
        n = _num(v)
        if n is not None:
            out[k] = int(n) if float(n).is_integer() else n
    return out


# ---------- parsers: source rows -> (games, players, notes) ----------

_BBALL_STATS = {
    "minutes": "minutes", "points": "points", "rebounds": "rebounds",
    "offensive_rebounds": "offensiveRebounds",
    "defensive_rebounds": "defensiveRebounds", "assists": "assists",
    "steals": "steals", "blocks": "blocks", "turnovers": "turnovers",
    "fouls": "fouls", "plus_minus": "plusMinus",
    "field_goals_made": "fieldGoalsMade",
    "field_goals_attempted": "fieldGoalsAttempted",
    "three_point_field_goals_made": "threePointFieldGoalsMade",
    "three_point_field_goals_attempted": "threePointFieldGoalsAttempted",
    "free_throws_made": "freeThrowsMade",
    "free_throws_attempted": "freeThrowsAttempted",
}


def parse_basketball(league, player_rows, team_rows, season):
    """NBA/NCAAB SportsDataverse ESPN box files. Player rows carry
    opponent + home/away + team score; team rows give the final score
    and team totals used for reconciliation."""
    source = f"history_sdv_{league.lower()}_box"
    games, seen_games = [], {}
    for r in team_rows:
        gid = str(r.get("game_id") or "")
        if not gid:
            continue
        side = {
            "id": r.get("team_id"), "name": r.get("team_display_name"),
            "abbr": r.get("team_abbreviation"), "score": _num(r.get("team_score")),
        }
        opp = {
            "id": r.get("opponent_team_id"),
            "name": r.get("opponent_team_display_name"),
            "abbr": r.get("opponent_team_abbreviation"),
            "score": _num(r.get("opponent_team_score")),
        }
        if gid in seen_games:
            continue
        home, away = (side, opp) if r.get("team_home_away") == "home" else (opp, side)
        stats = {"home": {}, "away": {}}
        stats["home" if r.get("team_home_away") == "home" else "away"] = _clean_stats({
            "assists": r.get("assists"), "totalRebounds": r.get("total_rebounds"),
            "steals": r.get("steals"), "blocks": r.get("blocks"),
            "turnovers": r.get("turnovers"),
            "fieldGoalsMade": r.get("field_goals_made"),
            "fieldGoalsAttempted": r.get("field_goals_attempted"),
            "threePointFieldGoalsMade": r.get("three_point_field_goals_made"),
            "freeThrowsMade": r.get("free_throws_made"),
        })
        g = _game(league, gid, r.get("game_date_time") or r.get("game_date"),
                  season, _int(r.get("season_type")), home, away, source,
                  team_stats=stats)
        seen_games[gid] = g
        games.append(g)
    players, blank_id = [], 0
    for r in player_rows:
        if not r.get("athlete_id") or not r.get("athlete_display_name"):
            blank_id += 1
            continue
        stats = _clean_stats({dst: r.get(src) for src, dst in _BBALL_STATS.items()})
        dnp = _truthy(r.get("did_not_play"))
        players.append(_player(
            league, r.get("game_id"),
            r.get("game_date_time") or r.get("game_date"),
            r.get("athlete_id"), r.get("athlete_display_name"),
            r.get("athlete_position_abbreviation"),
            {"id": r.get("team_id"), "name": r.get("team_display_name"),
             "abbr": r.get("team_abbreviation")},
            {"id": r.get("opponent_team_id"),
             "name": r.get("opponent_team_display_name"),
             "abbr": r.get("opponent_team_abbreviation")},
            r.get("home_away"), _truthy(r.get("starter")), dnp,
            not dnp and (stats.get("minutes") or 0) > 0, stats, source))
    return games, players, {"blank_player_id_rows": blank_id}


def parse_nhl(skater_rows, goalie_rows, team_rows, schedule_rows, season):
    source = "history_sdv_nhl_box"
    sched = {str(r.get("game_id")): r for r in schedule_rows}
    games, seen = [], set()
    team_by_game = defaultdict(dict)
    for r in team_rows:
        team_by_game[str(r.get("game_id"))][r.get("home_away")] = r
    for gid, sides in team_by_game.items():
        if gid in seen or "home" not in sides or "away" not in sides:
            continue
        seen.add(gid)
        s = sched.get(gid) or {}

        def side(ha):
            r = sides[ha]
            return {"id": r.get("team_id"),
                    "name": s.get(f"{ha}_team_name") or r.get("team_name"),
                    "abbr": r.get("team_abbrev"), "score": _num(r.get("goals"))}

        def tstats(ha):
            r = sides[ha]
            return _clean_stats({
                "shotsOnGoal": r.get("shots_on_goal"), "hits": r.get("hits"),
                "blockedShots": r.get("blocked_shots"),
                "powerPlayGoals": r.get("power_play_goals"),
                "saves": r.get("saves"), "penaltyMinutes": r.get("pim")})

        games.append(_game(
            "NHL", f"nhl:{gid}", s.get("game_date") or sides["home"].get("game_date"),
            season, 3 if (s.get("game_type") == "P") else 2,
            side("home"), side("away"), source, venue=s.get("venue") or "",
            team_stats={"home": tstats("home"), "away": tstats("away")}))
    opp = {}
    for gid, sides in team_by_game.items():
        for ha, other in (("home", "away"), ("away", "home")):
            if ha in sides and other in sides:
                opp[(gid, str(sides[ha].get("team_id")))] = {
                    "id": sides[other].get("team_id"),
                    "name": sides[other].get("team_name"),
                    "abbr": sides[other].get("team_abbrev")}
    players, blank_id = [], 0
    for r in skater_rows:
        if not r.get("player_id") or not r.get("player_name"):
            blank_id += 1
            continue
        stats = _clean_stats({
            "goals": r.get("goals"), "assists": r.get("assists"),
            "points": r.get("points"), "plusMinus": r.get("plus_minus"),
            "penaltyMinutes": r.get("pim"), "hits": r.get("hits"),
            "powerPlayGoals": r.get("power_play_goals"),
            "shotsOnGoal": r.get("shots_on_goal"),
            "blockedShots": r.get("blocked_shots"),
            "giveaways": r.get("giveaways"), "takeaways": r.get("takeaways"),
            "shifts": r.get("shifts")})
        toi = str(r.get("toi") or "")
        if ":" in toi:
            mm, ss = toi.split(":", 1)
            stats["timeOnIceMinutes"] = round((_num(mm) or 0) + (_num(ss) or 0) / 60, 2)
        players.append(_player(
            "NHL", f"nhl:{r.get('game_id')}", r.get("game_date"),
            r.get("player_id"), r.get("player_name"), r.get("position"),
            {"id": r.get("team_id"), "name": "", "abbr": r.get("team_abbrev")},
            opp.get((str(r.get("game_id")), str(r.get("team_id"))), {}),
            r.get("home_away"), False, False,
            (stats.get("timeOnIceMinutes") or 0) > 0, stats, source))
    for r in goalie_rows:
        if not r.get("player_id") or not r.get("player_name"):
            blank_id += 1
            continue
        stats = _clean_stats({
            "p_saves": r.get("saves"), "p_shotsAgainst": r.get("shots_against"),
            "p_goalsAgainst": r.get("goals_against"),
            "p_savePct": r.get("save_pctg"), "penaltyMinutes": r.get("pim")})
        toi = str(r.get("toi") or "")
        if ":" in toi:
            mm, ss = toi.split(":", 1)
            stats["timeOnIceMinutes"] = round((_num(mm) or 0) + (_num(ss) or 0) / 60, 2)
        players.append(_player(
            "NHL", f"nhl:{r.get('game_id')}", r.get("game_date"),
            r.get("player_id"), r.get("player_name"), "G",
            {"id": r.get("team_id"), "name": "", "abbr": r.get("team_abbrev")},
            opp.get((str(r.get("game_id")), str(r.get("team_id"))), {}),
            r.get("home_away"), _truthy(r.get("starter")), False,
            (stats.get("timeOnIceMinutes") or 0) > 0, stats, source))
    return games, players, {"blank_player_id_rows": blank_id}


_NFL_STATS = [
    "completions", "attempts", "passing_yards", "passing_tds",
    "passing_interceptions", "passing_air_yards", "carries",
    "rushing_yards", "rushing_tds", "receptions", "targets",
    "receiving_yards", "receiving_tds", "receiving_air_yards",
    "target_share", "air_yards_share", "wopr", "def_tackles_solo",
    "def_sacks", "def_interceptions", "fg_made", "fg_att", "pat_made",
    "pat_att", "special_teams_tds",
]


def parse_nfl(player_rows, game_rows, season):
    source = "history_nflverse"
    games, by_id = [], {}
    for r in game_rows:
        if _int(r.get("season")) != season:
            continue
        if r.get("home_score") in ("", None) or r.get("away_score") in ("", None):
            continue  # unplayed/future row in the all-seasons games file
        event_id = str(r.get("espn") or "") or f"nfl:{r.get('game_id')}"
        g = _game(
            "NFL", event_id, r.get("gameday"), season,
            3 if r.get("game_type") != "REG" else 2,
            {"id": r.get("home_team"), "name": r.get("home_team"),
             "abbr": r.get("home_team"), "score": _num(r.get("home_score"))},
            {"id": r.get("away_team"), "name": r.get("away_team"),
             "abbr": r.get("away_team"), "score": _num(r.get("away_score"))},
            source, venue=r.get("stadium") or "",
            neutral=(r.get("location") == "Neutral"),
            conference=_truthy(r.get("div_game")),
            team_stats={"nflverse_game_id": r.get("game_id"),
                        "week": _int(r.get("week")),
                        "game_type": r.get("game_type")})
        games.append(g)
        by_id[str(r.get("game_id"))] = g
    players, blank_id = [], 0
    for r in player_rows:
        if not r.get("player_id") or not (r.get("player_display_name") or r.get("player_name")):
            blank_id += 1
            continue
        g = by_id.get(str(r.get("game_id")))
        if g is None:
            continue
        home_away = "home" if r.get("team") == g["home_abbr"] else "away"
        stats = _clean_stats({k: r.get(k) for k in _NFL_STATS})
        stats["touchdowns"] = int((stats.get("rushing_tds") or 0)
                                   + (stats.get("receiving_tds") or 0)
                                   + (stats.get("special_teams_tds") or 0))
        players.append(_player(
            "NFL", g["espn_event_id"], g["game_date"], r.get("player_id"),
            r.get("player_display_name") or r.get("player_name"),
            r.get("position"),
            {"id": r.get("team"), "name": r.get("team"), "abbr": r.get("team")},
            {"id": r.get("opponent_team"), "name": r.get("opponent_team"),
             "abbr": r.get("opponent_team")},
            home_away, False, False, bool(stats), stats, source))
    return games, players, {"blank_player_id_rows": blank_id}


def _split_pair(v):
    """'11/17' or '7-12' -> (11, 17)."""
    s = str(v or "")
    for sep in ("/", "-"):
        if sep in s:
            a, _, b = s.partition(sep)
            return _num(a), _num(b)
    return None, None


def parse_ncaaf(player_rows, team_rows, schedule_rows, season):
    """Player file is one row per player-game-category; merge categories
    into one row per player-game (the natural key)."""
    source = "history_sdv_ncaaf_box"
    games, by_id = [], {}
    for r in schedule_rows:
        if r.get("home_score") in ("", None) or r.get("away_score") in ("", None):
            continue
        g = _game(
            "NCAAF", r.get("game_id"), r.get("game_date"), season,
            _int(r.get("season_type")),
            {"id": r.get("home_id"), "name": r.get("home_team"),
             "abbr": r.get("home_abbreviation"), "score": _num(r.get("home_score"))},
            {"id": r.get("away_id"), "name": r.get("away_team"),
             "abbr": r.get("away_abbreviation"), "score": _num(r.get("away_score"))},
            source, venue=r.get("venue") or "",
            neutral=_truthy(r.get("neutral_site")),
            conference=_truthy(r.get("conference_competition")),
            team_stats={"week": _int(r.get("week"))})
        games.append(g)
        by_id[str(r.get("game_id"))] = g
    team_side = {}
    for r in team_rows:
        team_side[(str(r.get("game_id")), str(r.get("team_id")))] = r
        g = by_id.get(str(r.get("game_id")))
        if g is not None:
            side = "home" if r.get("home_away") == "home" else "away"
            g["team_stats"][side] = _clean_stats({
                "totalYards": r.get("totalYards"),
                "netPassingYards": r.get("netPassingYards"),
                "rushingYards": r.get("rushingYards"),
                "rushingAttempts": r.get("rushingAttempts"),
                "firstDowns": r.get("firstDowns"),
                "turnovers": r.get("turnovers")})
    merged, blank_id = {}, 0
    for r in player_rows:
        if not r.get("athlete_id") or not r.get("athlete_name"):
            blank_id += 1
            continue
        g = by_id.get(str(r.get("game_id")))
        if g is None:
            continue
        key = (str(r.get("game_id")), str(r.get("athlete_id")))
        row = merged.get(key)
        if row is None:
            t = team_side.get((str(r.get("game_id")), str(r.get("team_id")))) or {}
            home_away = t.get("home_away") or (
                "home" if str(r.get("team_id")) == g["home_team_id"] else "away")
            opp = ({"id": g["away_team_id"], "name": g["away_team"],
                    "abbr": g["away_abbr"]} if home_away == "home" else
                   {"id": g["home_team_id"], "name": g["home_team"],
                    "abbr": g["home_abbr"]})
            row = merged[key] = _player(
                "NCAAF", r.get("game_id"), g["game_date"], r.get("athlete_id"),
                r.get("athlete_name"), "",
                {"id": r.get("team_id"), "name": t.get("team_name") or "",
                 "abbr": t.get("team_abbreviation") or ""},
                opp, home_away, False, False, True, {}, source)
        comp, att = _split_pair(r.get("completions/passingAttempts"))
        fgm, fga = _split_pair(r.get("fieldGoalsMade/fieldGoalAttempts"))
        xpm, xpa = _split_pair(r.get("extraPointsMade/extraPointAttempts"))
        row["stats"].update(_clean_stats({
            "completions": comp, "passingAttempts": att,
            "passingYards": r.get("passingYards"),
            "passingTouchdowns": r.get("passingTouchdowns"),
            "interceptions": r.get("interceptions"),
            "rushingAttempts": r.get("rushingAttempts"),
            "rushingYards": r.get("rushingYards"),
            "rushingTouchdowns": r.get("rushingTouchdowns"),
            "longRushing": r.get("longRushing"),
            "receptions": r.get("receptions"),
            "receivingYards": r.get("receivingYards"),
            "receivingTouchdowns": r.get("receivingTouchdowns"),
            "longReception": r.get("longReception"),
            "fumbles": r.get("fumbles"), "fumblesLost": r.get("fumblesLost"),
            "fieldGoalsMade": fgm, "fieldGoalAttempts": fga,
            "extraPointsMade": xpm, "extraPointAttempts": xpa,
            "totalKickingPoints": r.get("totalKickingPoints"),
            "totalTackles": r.get("totalTackles"),
            "soloTackles": r.get("soloTackles"), "sacks": r.get("sacks"),
            "passesDefended": r.get("passesDefended"),
            "defensiveTouchdowns": r.get("defensiveTouchdowns")}))
    players = list(merged.values())
    for row in players:
        s = row["stats"]
        s["touchdowns"] = int((s.get("rushingTouchdowns") or 0)
                              + (s.get("receivingTouchdowns") or 0)
                              + (s.get("defensiveTouchdowns") or 0))
        row["played"] = bool(s)
    return games, players, {"blank_player_id_rows": blank_id}


def parse_mlb_schedule(payload, season, month):
    """Final regular-season + postseason games in one month."""
    out = []
    for day in (payload or {}).get("dates") or []:
        for g in day.get("games") or []:
            if g.get("gameType") not in ("R", "F", "D", "L", "W"):
                continue
            status = g.get("status") or {}
            if status.get("abstractGameState") != "Final":
                continue
            # Postponed/cancelled games also read abstractGameState
            # "Final" but carry no score; the rescheduled game is a
            # separate entry with the same gamePk. Keep only played
            # finals so the natural key stays unique.
            if status.get("detailedState") in ("Postponed", "Cancelled",
                                               "Canceled"):
                continue
            teams = g.get("teams") or {}
            if ((teams.get("home") or {}).get("score") is None
                    or (teams.get("away") or {}).get("score") is None):
                continue
            official = g.get("officialDate") or ""
            if int(official[5:7] or 0) != month:
                continue
            out.append(g)
    return out


def parse_mlb_game(g, box, season):
    source = "history_mlb_statsapi"
    teams = g.get("teams") or {}

    def side(ha):
        t = (teams.get(ha) or {}).get("team") or {}
        return {"id": f"mlb:{t.get('id')}", "name": t.get("name"),
                "abbr": "", "score": _num((teams.get(ha) or {}).get("score"))}

    game = _game("MLB", f"mlb:{g.get('gamePk')}", g.get("gameDate"), season,
                 2 if g.get("gameType") == "R" else 3,
                 side("home"), side("away"), source,
                 venue=(g.get("venue") or {}).get("name") or "")
    players, blank_id = [], 0
    for ha, other in (("home", "away"), ("away", "home")):
        entry = ((box or {}).get("teams") or {}).get(ha) or {}
        team = entry.get("team") or {}
        game["team_stats"][ha] = _clean_stats({
            "hits": ((entry.get("teamStats") or {}).get("batting") or {}).get("hits"),
            "runs": ((entry.get("teamStats") or {}).get("batting") or {}).get("runs"),
            "homeRuns": ((entry.get("teamStats") or {}).get("batting") or {}).get("homeRuns"),
            "strikeOuts": ((entry.get("teamStats") or {}).get("pitching") or {}).get("strikeOuts")})
        batting_order = {pid: i for i, pid in enumerate(entry.get("battingOrder") or [])}
        for pid_key, p in (entry.get("players") or {}).items():
            person = p.get("person") or {}
            if not person.get("id") or not person.get("fullName"):
                blank_id += 1
                continue
            bat = (p.get("stats") or {}).get("batting") or {}
            pit = (p.get("stats") or {}).get("pitching") or {}
            if not bat and not pit:
                continue  # bench/bullpen listed but did not appear
            stats = _clean_stats({
                "atBats": bat.get("atBats"), "hits": bat.get("hits"),
                "runs": bat.get("runs"), "rbi": bat.get("rbi"),
                "homeRuns": bat.get("homeRuns"), "doubles": bat.get("doubles"),
                "triples": bat.get("triples"),
                "baseOnBalls": bat.get("baseOnBalls"),
                "strikeOuts": bat.get("strikeOuts"),
                "stolenBases": bat.get("stolenBases"),
                "plateAppearances": bat.get("plateAppearances"),
                "totalBases": bat.get("totalBases"),
                "p_strikeOuts": pit.get("strikeOuts"),
                "p_earnedRuns": pit.get("earnedRuns"),
                "p_hits": pit.get("hits"), "p_runs": pit.get("runs"),
                "p_baseOnBalls": pit.get("baseOnBalls"),
                "p_homeRuns": pit.get("homeRuns"),
                "p_battersFaced": pit.get("battersFaced"),
                "p_numberOfPitches": pit.get("numberOfPitches"),
                "p_outs": pit.get("outs")})
            if pit.get("inningsPitched") not in ("", None):
                stats["p_inningsPitched"] = str(pit["inningsPitched"])
            order = batting_order.get(person["id"])
            if order is not None:
                stats["battingOrder"] = order + 1
            players.append(_player(
                "MLB", game["espn_event_id"], game["game_date"],
                f"mlbam:{person['id']}", person.get("fullName"),
                (p.get("position") or {}).get("abbreviation"),
                {"id": f"mlb:{team.get('id')}", "name": team.get("name"),
                 "abbr": team.get("abbreviation") or ""},
                {"id": game[f"{other}_team_id"], "name": game[f"{other}_team"],
                 "abbr": ""},
                ha, order is not None and order < 9, False,
                bool(bat.get("plateAppearances") or pit.get("battersFaced")),
                stats, source))
    return game, players, {"blank_player_id_rows": blank_id}


# ---------- accuracy validation ----------

_RECON = {
    # league -> (player stat, game score field) summed per team-game
    "NBA": ("points", "score"), "NCAAB": ("points", "score"),
    "NHL": ("goals", "score"), "MLB": ("runs", "score"),
}
# Yardage and plus/minus can legitimately be negative; counting stats
# (points, rebounds, goals, hits...) cannot.
_NEGATIVE_OK = {"plusMinus", "rushing_yards", "receiving_yards",
                "passing_yards", "passing_air_yards",
                "receiving_air_yards", "air_yards_share", "wopr",
                "rushingYards", "receivingYards", "passingYards",
                "longRushing", "longReception", "def_sack_yards"}
# Basketball minutes include overtime; NHL time on ice includes a
# goalie playing a full OT game (~65-70 min in the playoffs).
_MAX_MINUTES = {"NBA": 75, "NCAAB": 70, "NHL": 115}  # NHL: multi-OT playoff goalies


def _season_window_ok(league, season, iso):
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return False
    (sm, sd), (em, ed) = SEASON_WINDOW[league]
    if league in ("NBA", "NCAAB", "NHL"):  # season named by ending year
        start, end = date(season - 1, sm, sd), date(season, em, ed)
    else:
        start, end = date(season, sm, sd), date(season + 1, em, ed)
    return start <= d <= end


def validate_season(league, season, games, players, notes=None, today=None):
    """Accuracy report for one league-season. Pure; never raises on bad
    rows -- it counts them. training_grade is the acceptance gate."""
    notes = notes or {}
    today = today or date.today()
    game_keys = [g["espn_event_id"] for g in games]
    player_keys = [(p["espn_event_id"], p["player_id"]) for p in players]
    dup_games = len(game_keys) - len(set(game_keys))
    dup_players = len(player_keys) - len(set(player_keys))
    game_ids = set(game_keys)
    joined = sum(1 for p in players if p["espn_event_id"] in game_ids)
    blank_required = sum(
        1 for p in players
        if not p["player_id"] or not p["player_name"] or not p["game_date"])
    name_only = sum(1 for p in players
                    if str(p["player_id"]).startswith("name:"))
    # Reconciliation: player sums vs final score per team-game.
    recon_checked = recon_exceptions = recon_known = 0
    if league in _RECON:
        stat, _ = _RECON[league]
        sums = defaultdict(float)
        for p in players:
            sums[(p["espn_event_id"], p["team_id"])] += p["stats"].get(stat) or 0
        for g in games:
            for ha in ("home", "away"):
                score = g[f"{ha}_score"]
                if score is None:
                    continue
                recon_checked += 1
                diff = score - sums.get((g["espn_event_id"],
                                         g[f"{ha}_team_id"]), 0)
                if abs(diff) > 0.01:
                    # NHL: shootout winner goal counts in the score but
                    # is not credited to a skater. Known, counted apart.
                    if league == "NHL" and diff == 1:
                        recon_known += 1
                    else:
                        recon_exceptions += 1
    # Sanity ranges.
    sanity = Counter()
    for g in games:
        if not _season_window_ok(league, season, g["game_date"]):
            sanity["game_date_outside_season"] += 1
        try:
            if date.fromisoformat(str(g["game_date"])[:10]) > today and g["completed"]:
                sanity["future_dated_completed"] += 1
        except ValueError:
            sanity["bad_game_date"] += 1
        if g["home_score"] is None or g["away_score"] is None:
            sanity["missing_final_score"] += 1
    for p in players:
        mins = p["stats"].get("minutes") or p["stats"].get("timeOnIceMinutes")
        if mins is not None and league in _MAX_MINUTES and mins > _MAX_MINUTES[league]:
            sanity["minutes_over_max"] += 1
        for k, v in p["stats"].items():
            if isinstance(v, (int, float)) and v < 0 and k not in _NEGATIVE_OK:
                sanity["negative_counting_stat"] += 1
                break
    lo, hi = EXPECTED_OVERRIDES.get((league, season), EXPECTED_GAMES[league])
    reasons = []
    if not lo <= len(games) <= hi:
        reasons.append(f"games {len(games)} outside expected {lo}-{hi}")
    if dup_games or dup_players:
        reasons.append(f"duplicate keys games={dup_games} players={dup_players}")
    if players and joined / len(players) < 0.99:
        reasons.append(f"player-game join rate {joined / len(players):.1%} < 99%")
    if recon_checked and recon_exceptions / recon_checked > 0.02:
        reasons.append(
            f"reconciliation exceptions {recon_exceptions}/{recon_checked} > 2%")
    sanity_total = sum(sanity.values())
    if sanity_total > max(10, 0.001 * max(1, len(players))):
        reasons.append(f"sanity violations {sanity_total}")
    if not players:
        reasons.append("no player rows")
    return {
        "league": league, "season": season, "games": len(games),
        "expected_games": [lo, hi], "player_rows": len(players),
        "duplicate_game_keys": dup_games,
        "duplicate_player_keys": dup_players,
        "blank_player_id_rows_excluded": notes.get("blank_player_id_rows", 0),
        "blank_required_fields": blank_required,
        "name_only_rows": name_only,
        "join_rate": round(joined / len(players), 4) if players else None,
        "recon_checked_team_games": recon_checked,
        "recon_exceptions": recon_exceptions,
        "recon_known_exceptions": recon_known,
        "sanity_violations": dict(sanity),
        "training_grade": not reasons,
        "not_training_grade_reasons": reasons,
    }


def dedupe(games, players):
    """Last row wins per natural key; returns (games, players, counts).
    Source duplicates are reported by validate_season BEFORE this runs
    in the unit pipeline, so de-duplication never hides them."""
    g = {x["espn_event_id"]: x for x in games}
    p = {(x["espn_event_id"], x["player_id"]): x for x in players}
    return list(g.values()), list(p.values())


# ---------- fetching (injectable for tests) ----------

def fetch_text(url, timeout=120):
    req = urllib.request.Request(url, headers={
        "User-Agent": "BetterBetsAI-history/1.0 (free stats warehouse)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_json(url, timeout=60):
    req = urllib.request.Request(url, headers={
        "User-Agent": "BetterBetsAI-history/1.0 (free stats warehouse)",
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _csv_rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def load_unit(unit, fetch_text_fn=fetch_text, fetch_json_fn=fetch_json):
    """Download + parse one non-MLB unit -> (games, players, notes)."""
    league, season = season_of(unit)
    if league in ("NBA", "NCAAB"):
        tag = ("espn_nba" if league == "NBA"
               else "espn_mens_college_basketball")
        players = _csv_rows(fetch_text_fn(
            f"{SDV}/{tag}_player_boxscores/player_box_{season}.csv"))
        teams = _csv_rows(fetch_text_fn(
            f"{SDV}/{tag}_team_boxscores/team_box_{season}.csv"))
        return parse_basketball(league, players, teams, season)
    if league == "NHL":
        skaters = _csv_rows(fetch_text_fn(
            f"{SDV}/nhl_skater_boxscores/skater_box_{season}.csv"))
        goalies = _csv_rows(fetch_text_fn(
            f"{SDV}/nhl_goalie_boxscores/goalie_box_{season}.csv"))
        teams = _csv_rows(fetch_text_fn(
            f"{SDV}/nhl_team_boxscores/team_box_{season}.csv"))
        sched = _csv_rows(fetch_text_fn(
            f"{SDV}/nhl_schedules/nhl_schedule_{season}.csv"))
        return parse_nhl(skaters, goalies, teams, sched, season)
    if league == "NFL":
        players = _csv_rows(fetch_text_fn(
            f"{NFLV}/stats_player/stats_player_week_{season}.csv"))
        games = _csv_rows(fetch_text_fn(
            "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"))
        return parse_nfl(players, games, season)
    if league == "NCAAF":
        players = _csv_rows(fetch_text_fn(
            f"{SDV}/espn_cfb_player_box/player_box_{season}.csv"))
        teams = _csv_rows(fetch_text_fn(
            f"{SDV}/espn_cfb_team_box/team_box_{season}.csv"))
        sched = _csv_rows(fetch_text_fn(
            f"{SDV}/espn_cfb_schedules/cfb_schedule_{season}.csv"))
        return parse_ncaaf(players, teams, sched, season)
    raise ValueError(f"load_unit does not handle {unit} (MLB is chunked)")


# ---------- chunked runner ----------

def _upsert_batches(upsert, table, rows, conflict, offset, deadline,
                    clock, batch=500):
    """Upsert rows[offset:] until the deadline; returns new offset.
    Raises on upsert failure with the offset already advanced past
    successful batches via the exception's `offset` attribute."""
    while offset < len(rows):
        if clock() >= deadline:
            break
        chunk = rows[offset:offset + batch]
        try:
            upsert(table, chunk, conflict)
        except Exception as e:
            e.offset = offset
            raise
        offset += len(chunk)
    return offset


def run_unit(unit, upsert, progress, deadline, clock=time.monotonic,
             fetch_text_fn=fetch_text, fetch_json_fn=fetch_json, log=print):
    """Process one unit within the deadline. Returns
    (done: bool, progress: dict, report: dict|None). Idempotent:
    re-running a finished or partial unit upserts the same natural
    keys and changes no counts."""
    league, season = season_of(unit)
    if league == "MLB":
        return _run_mlb_unit(unit, upsert, progress, deadline, clock,
                             fetch_json_fn, log)
    games, players, notes = load_unit(unit, fetch_text_fn, fetch_json_fn)
    report = validate_season(league, season, games, players, notes)
    games, players = dedupe(games, players)
    offset = int((progress or {}).get("offset") or 0)
    if offset == 0:
        _upsert_batches(upsert, GAMES_TABLE, games, GAMES_CONFLICT, 0,
                        deadline, clock)
    try:
        offset = _upsert_batches(upsert, PLAYERS_TABLE, players,
                                 PLAYERS_CONFLICT, offset, deadline, clock)
    except Exception as e:
        return False, {"offset": getattr(e, "offset", offset)}, report
    done = offset >= len(players)
    log(f"history {unit}: {len(games)} games, {offset}/{len(players)} "
        f"player rows, training-grade={report['training_grade']}"
        + ("" if done else " (resumes next pull)"))
    return done, {"offset": offset}, report


def _run_mlb_unit(unit, upsert, progress, deadline, clock, fetch_json_fn, log):
    _league, season = season_of(unit)
    month = int(unit.split(":")[2])
    payload = fetch_json_fn(
        f"{MLB_API}/schedule?sportId=1&season={season}&gameType=R,F,D,L,W")
    games = parse_mlb_schedule(payload, season, month)
    progress = dict(progress or {})
    offset = int(progress.get("offset") or 0)
    retry = list(progress.get("retry") or [])
    by_pk = {g["gamePk"]: g for g in games}
    queue = [by_pk[pk] for pk in retry if pk in by_pk] + games[offset:]
    report_games, report_players, blank = [], [], 0
    failures = []
    processed = 0
    for g in queue:
        if clock() >= deadline:
            break
        try:
            box = fetch_json_fn(f"{MLB_API}/game/{g['gamePk']}/boxscore")
            game, players, notes = parse_mlb_game(g, box, season)
            upsert(GAMES_TABLE, [game], GAMES_CONFLICT)
            if players:
                upsert(PLAYERS_TABLE, players, PLAYERS_CONFLICT)
            report_games.append(game)
            report_players += players
            blank += notes["blank_player_id_rows"]
        except Exception as e:
            failures.append(g["gamePk"])
            log(f"history {unit}: game {g['gamePk']} failed ({e}); will retry")
        processed += 1
    # Advance the month offset past everything attempted from the main
    # queue; failures move to the retry list so they are never skipped.
    main_attempted = max(0, processed - len(retry))
    new_offset = min(len(games), offset + main_attempted)
    new_retry = failures + [pk for pk in retry if pk not in by_pk]
    done = new_offset >= len(games) and not new_retry
    report = None
    if report_games:
        # Month slice: validate shape/reconciliation, not season counts.
        report = validate_season("MLB", season, report_games, report_players,
                                 {"blank_player_id_rows": blank})
        report["month_slice"] = month
        report["games_in_month"] = len(games)
    log(f"history {unit}: {new_offset}/{len(games)} games"
        + (f", {len(new_retry)} to retry" if new_retry else ""))
    return done, {"offset": new_offset, "retry": new_retry}, report


def _parse_marker(raw):
    try:
        m = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except (ValueError, TypeError):
        m = {}
    if not isinstance(m, dict):
        m = {}
    return {
        "done": [str(u) for u in m.get("done") or []],
        "progress": m.get("progress") if isinstance(m.get("progress"), dict) else {},
        "reports": m.get("reports") if isinstance(m.get("reports"), dict) else {},
        "failures": m.get("failures") if isinstance(m.get("failures"), dict) else {},
    }


def status_from_marker(marker):
    """Plain-English-ready coverage summary for the app banner."""
    units = work_units()
    done = set(marker["done"])
    per_league = {}
    for league in LEAGUES:
        seasons = SEASONS[league]
        league_units = [u for u in units if u.startswith(league + ":")]
        seasons_done = 0
        for season in seasons:
            season_units = [u for u in league_units
                            if season_of(u)[1] == season]
            if season_units and all(u in done for u in season_units):
                seasons_done += 1
        reports = [r for u, r in marker["reports"].items()
                   if u.startswith(league + ":") and isinstance(r, dict)]
        # MLB reports are month slices; count games/players once per unit.
        per_league[league] = {
            "seasons_done": seasons_done,
            "seasons_total": len(seasons),
            "units_done": sum(1 for u in league_units if u in done),
            "units_total": len(league_units),
            "games": sum(r.get("games") or 0 for r in reports),
            "player_rows": sum(r.get("player_rows") or 0 for r in reports),
            "recon_exceptions": sum(r.get("recon_exceptions") or 0
                                    for r in reports),
            "not_training_grade": [
                u for u, r in marker["reports"].items()
                if u.startswith(league + ":") and isinstance(r, dict)
                and not r.get("training_grade")
                and "month_slice" not in r],
        }
    return {
        "at": datetime.now(timezone.utc).isoformat(),
        "units_done": sum(1 for u in units if u in done),
        "units_total": len(units),
        "complete": all(u in done for u in units),
        "per_league": per_league,
        "failures": marker["failures"],
    }


def maybe_run(get_setting, save_setting, upsert, budget_s=300,
              clock=time.monotonic, log=print,
              fetch_text_fn=fetch_text, fetch_json_fn=fetch_json):
    """Run unfinished units until the budget is spent. Never raises."""
    completed = []
    consecutive_failures = 0
    try:
        marker = _parse_marker(get_setting(MARKER_KEY))
        deadline = clock() + budget_s
        for unit in work_units():
            if unit in marker["done"]:
                continue
            if clock() >= deadline:
                log(f"history: budget spent before {unit}; resumes next pull")
                break
            try:
                done, progress, report = run_unit(
                    unit, upsert, marker["progress"].get(unit), deadline,
                    clock, fetch_text_fn, fetch_json_fn, log)
            except Exception as e:
                marker["failures"][unit] = marker["failures"].get(unit, 0) + 1
                log(f"history {unit}: failed ({e}); will retry next pull")
                _save(get_setting, save_setting, marker, log)
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    # Source or Supabase is down: stop instead of
                    # failing (and saving the marker) once per unit
                    # for every remaining league-season this pull.
                    log("history: 3 units failed in a row; stopping "
                        "until the next pull")
                    break
                continue
            consecutive_failures = 0
            marker["progress"][unit] = progress
            if report is not None:
                # Keep the fullest report per unit (a resumed slice must
                # not shrink the season's accuracy record).
                old = marker["reports"].get(unit) or {}
                if (report.get("player_rows") or 0) >= (old.get("player_rows") or 0):
                    marker["reports"][unit] = report
            if done:
                marker["done"].append(unit)
                marker["failures"].pop(unit, None)
                completed.append(unit)
            _save(get_setting, save_setting, marker, log)
            if not done:
                break  # budget spent mid-unit; next pull resumes it
        status = status_from_marker(marker)
        if status["complete"]:
            log("history warehouse: all league-seasons loaded")
    except Exception as e:
        log(f"history warehouse: skipped ({e})")
    return completed


def _save(get_setting, save_setting, marker, log):
    try:
        save_setting(MARKER_KEY, json.dumps(marker))
        save_setting(STATUS_KEY, json.dumps(status_from_marker(marker)))
    except Exception as e:
        log(f"history: marker save failed ({e}); upserts are idempotent "
            "and will re-run next pull")


def warehouse_enabled(env=None):
    """True only when HISTORY_WAREHOUSE is explicitly switched on."""
    env = os.environ if env is None else env
    flag = str(env.get("HISTORY_WAREHOUSE") or "").strip().lower()
    return flag in ("on", "1", "true", "yes")


def run_from_pull(core, log=print):
    """Wire maybe_run to the pull's Supabase secrets. Zero odds credits.

    Off unless HISTORY_WAREHOUSE=on: on Dec 17 2026 the old-season rows
    filled the free 500 MB database and Supabase made it read-only, which
    stopped every pull. The rows were archived to a GitHub release
    (scripts/history_archive.py) and deleted, so loading more seasons
    is now an explicit choice."""
    if not warehouse_enabled():
        log("history warehouse: off (set HISTORY_WAREHOUSE=on to load "
            "more seasons); skipped")
        return []
    import backfill_5wk
    try:
        budget = float(os.environ.get("HISTORY_BUDGET_MIN") or 5) * 60
        if budget <= 0:
            raise ValueError
    except ValueError:
        log("history: invalid HISTORY_BUDGET_MIN; using 5 min")
        budget = 300.0
    url, key = backfill_5wk.supabase_env()
    if not url or not key:
        log("history warehouse: Supabase not configured; skipped")
        return []
    upsert = backfill_5wk.make_upsert(url, key)
    return maybe_run(core.setting, core.save_setting, upsert,
                     budget_s=budget, log=log)


# ---------- spot-check against ESPN (independent source) ----------

_ESPN_PATH = {"NBA": "basketball/nba", "NCAAB": "basketball/mens-college-basketball",
              "NCAAF": "football/college-football", "NFL": "football/nfl"}


def spot_check_espn(league, games, sample=5, fetch_json_fn=fetch_json):
    """Compare sampled stored games to ESPN's summary header: teams and
    final score must match exactly. Only for leagues whose event id is
    an ESPN id. Returns {checked, mismatches: [...]}."""
    path = _ESPN_PATH.get(league)
    if not path:
        return {"checked": 0, "mismatches": [],
                "note": f"{league} ids are not ESPN ids; source-total "
                        "reconciliation is the check"}
    candidates = [g for g in games if str(g["espn_event_id"]).isdigit()]
    if len(candidates) > sample:
        step = len(candidates) / sample
        candidates = [candidates[int(i * step)] for i in range(sample)]
    mismatches = []
    for g in candidates:
        url = (f"https://site.api.espn.com/apis/site/v2/sports/{path}"
               f"/summary?event={g['espn_event_id']}")
        try:
            data = fetch_json_fn(url)
            comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
            scores = {}
            for c in comp.get("competitors") or []:
                scores[c.get("homeAway")] = _num(c.get("score"))
            if (scores.get("home") != g["home_score"]
                    or scores.get("away") != g["away_score"]):
                mismatches.append({
                    "event_id": g["espn_event_id"],
                    "stored": [g["away_score"], g["home_score"]],
                    "espn": [scores.get("away"), scores.get("home")]})
        except Exception as e:
            mismatches.append({"event_id": g["espn_event_id"],
                               "error": str(e)[:160]})
    return {"checked": len(candidates), "mismatches": mismatches}


def main(argv=None):
    """Manual validation report: python history_warehouse.py NBA:2026
    [--spot-check 5]. Downloads the season file, prints the accuracy
    report, writes nothing."""
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("unit", help="league-season, e.g. NBA:2026 (MLB:2026:04)")
    ap.add_argument("--spot-check", type=int, default=0)
    args = ap.parse_args(argv)
    league, season = season_of(args.unit)
    if league == "MLB":
        month = int(args.unit.split(":")[2])
        payload = fetch_json(
            f"{MLB_API}/schedule?sportId=1&season={season}&gameType=R,F,D,L,W")
        sched = parse_mlb_schedule(payload, season, month)
        games, players, blank = [], [], 0
        for g in sched:
            box = fetch_json(f"{MLB_API}/game/{g['gamePk']}/boxscore")
            game, rows, notes = parse_mlb_game(g, box, season)
            games.append(game)
            players += rows
            blank += notes["blank_player_id_rows"]
        report = validate_season(league, season, games, players,
                                 {"blank_player_id_rows": blank})
        report["month_slice"] = month
    else:
        games, players, notes = load_unit(args.unit)
        report = validate_season(league, season, games, players, notes)
    if args.spot_check:
        report["espn_spot_check"] = spot_check_espn(
            league, games, sample=args.spot_check)
    print(json.dumps(report, indent=2))
    return 0 if report["training_grade"] or "month_slice" in report else 1


if __name__ == "__main__":
    raise SystemExit(main())
