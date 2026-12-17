"""NFL team-stats snapshot uploaded 2026-12-15 (Fantasy Footballers).

32 teams, 13 GP each: points/game, fantasy points/game by position,
plays/game and run/pass split. The source headers do not say whether
the points/fantasy columns are scored or allowed; the values (e.g.
San Francisco 30.5 PTS and 91.0 fantasy/game at the top, Miami 15.5
and Indianapolis 42.5 at the bottom, Pittsburgh 2.5 to QBs) are
consistent with points/fantasy points ALLOWED, but that is an inference
from values, not a label in the file. So the seed keeps neutral column
names and the consumer uses only the unambiguous parts -- pace
(plays/game), pass rate, and points/game as dated context notes. It
never moves a projection and never overrides live data; notes are
suppressed once the snapshot is >21 days old relative to the game.

Storage: props_settings JSON via the scheduled pull's auto-upload
(no new table/SQL), same pattern as moneypuck teams.
"""
import csv
from functools import lru_cache
import json
import math
import os
import re
from datetime import datetime, timezone

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SNAPSHOT_DATE = "2026-12-15"
SEASON = 2026
SETTING_KEY = "nfl_team_stats_2026"

# ESPN/odds abbreviations -> seed team name (for team_key/opp_abbr lookup).
ABBR = {
    "ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons",
    "BAL": "Baltimore Ravens", "BUF": "Buffalo Bills",
    "CAR": "Carolina Panthers", "CHI": "Chicago Bears",
    "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns",
    "DAL": "Dallas Cowboys", "DEN": "Denver Broncos",
    "DET": "Detroit Lions", "GB": "Green Bay Packers",
    "HOU": "Houston Texans", "IND": "Indianapolis Colts",
    "JAX": "Jacksonville Jaguars", "KC": "Kansas City Chiefs",
    "LAC": "Los Angeles Chargers", "LAR": "Los Angeles Rams",
    "LV": "Las Vegas Raiders", "MIA": "Miami Dolphins",
    "MIN": "Minnesota Vikings", "NE": "New England Patriots",
    "NO": "New Orleans Saints", "NYG": "New York Giants",
    "NYJ": "New York Jets", "PHI": "Philadelphia Eagles",
    "PIT": "Pittsburgh Steelers", "SF": "San Francisco 49ers",
    "SEA": "Seattle Seahawks", "TB": "Tampa Bay Buccaneers",
    "TEN": "Tennessee Titans", "WAS": "Washington Commanders",
    "WSH": "Washington Commanders",
}


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


_RANGES = {"plays_per_game": (0, 120), "pass_pct": (0, 100),
           "pts_per_game": (0, 100), "games": (0, 30), "gp": (0, 30)}


@lru_cache(maxsize=4)
def teams(path=None):
    """{team name: row dict with numeric fields} from the clean seed.
    Cached: context_notes called this twice per NFL evaluate(), re-parsing
    the CSV hundreds of times per board. Callers treat rows as read-only."""
    path = path or os.path.join(DATA, "nfl_team_stats_2026.csv")
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            team = str(r.get("team") or "").strip()
            if not team or team in out:
                continue
            row = {"team": team}
            for k, v in r.items():
                if k and k != "team":
                    val = _num(v)
                    lo, hi = _RANGES.get(k, (None, None))
                    row[k] = val if val is None or lo is None or lo <= val <= hi else None
            out[team] = row
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", str(s or "").lower()).strip()


def lookup(key, table=None):
    """Find a team by abbreviation, full name, or nickname/last word."""
    table = table if isinstance(table, dict) else teams()
    if not key or not isinstance(key, (str, int)):
        return None
    k = str(key).strip()
    if k.upper() in ABBR:
        return table.get(ABBR[k.upper()])
    nk = _norm(k)
    for name, row in table.items():
        if _norm(name) == nk or _norm(name).split()[-1] == nk:
            return row
    return None


def league_averages(table=None):
    table = table if isinstance(table, dict) else teams()
    rows = [r for r in table.values() if isinstance(r, dict)]
    def avg(field):
        vals = [v for r in rows if (v := _num(r.get(field))) is not None]
        return sum(vals) / len(vals) if vals else None
    return {"plays_per_game": avg("plays_per_game"),
            "pass_pct": avg("pass_pct"),
            "pts_per_game": avg("pts_per_game")}


def _fresh(game_time=None):
    try:
        snap = datetime.fromisoformat(SNAPSHOT_DATE).replace(tzinfo=timezone.utc)
        when = datetime.now(timezone.utc)
        if game_time:
            when = datetime.fromisoformat(str(game_time).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        return -7 <= (when - snap).days <= 21
    except Exception:
        return False


def context_notes(team_key="", opp_abbr="", market="", game_time=None,
                  team_total=None):
    """Dated pace/pass-rate/points context for an NFL prop; [] if stale
    or the opponent can't be matched. Notes only -- no projection move,
    no scored-vs-allowed claim (see module docstring)."""
    if not _fresh(game_time):
        return []
    opp = lookup(opp_abbr)
    if not opp or opp.get("plays_per_game") is None:
        return []
    avg = league_averages()
    bits = [f"{opp['plays_per_game']:.1f} plays/gm"]
    if avg["plays_per_game"]:
        bits[0] += f" (league {avg['plays_per_game']:.1f})"
    if opp.get("pass_pct") is not None:
        bits.append(f"{opp['pass_pct']:.1f}% pass")
    if opp.get("pts_per_game") is not None:
        bits.append(f"{opp['pts_per_game']:.1f} pts/gm in snapshot")
    note = (f"NFL team snapshot {SNAPSHOT_DATE} vs {opp['team']}: "
            + ", ".join(bits) + " — pace/pass-rate context only; "
            "live team total wins")
    total = _num(team_total)
    if total is not None and 0 <= total <= 100:
        note += f" (book team total {total:.1f})"
    return [note]


def upsert_all(save_setting=None):
    """Store the snapshot in props_settings JSON. Returns team count."""
    table = teams()
    if save_setting is not None:
        save_setting(SETTING_KEY, json.dumps({
            "snapshot_date": SNAPSHOT_DATE, "season": SEASON,
            "source": "uploaded_csv_fantasy_footballers_team_stats_2026",
            "direction": "unlabeled in source; values consistent with "
                         "allowed -- consumer uses pace/pass%/pts only",
            "teams": table}))
    return len(table)


if __name__ == "__main__":
    t = teams()
    print("teams", len(t), "avg", league_averages(t))
