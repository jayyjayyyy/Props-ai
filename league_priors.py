"""NHL prior + NFL depth/status from Justin's uploaded CSVs (2026-12-15).

NHL: data/nhl_prior_2025.csv is the cleaned stat rows only (1,048 of 4,390
uploaded rows had 2025 stats; the rest were name/position only and are
dropped). Full-season aggregates: per-game rates only, no dates/minutes.
NFL: data/nfl_depth_2026.csv keeps all 1,765 depth rows (rank/pos/status,
injury + return text for 274, partial rush/rec stats, NO passing stats --
so no Pass Yds/TDs/Completions prior is derived). It is a dated snapshot
(SNAPSHOT_DATE); consumers must treat status/injury as stale-prone context,
never overriding live ESPN injuries.

Storage reuses props_player_priors (no new table/SQL): NHL league='NHL'
season=2025, NFL league='NFL' season=2026 with depth/status/injury carried
in totals jsonb. Seed CSVs in repo are source of truth; auto_backfill
upserts them once via the scheduled pull.
"""
import csv
import math
import os
import re
import sys
from datetime import datetime, timezone
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backfill_5wk import pkey  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
NHL_PATH = os.path.join(DATA, "nhl_prior_2025.csv")
NFL_PATH = os.path.join(DATA, "nfl_depth_2026.csv")
SNAPSHOT_DATE = "2026-12-15"
PRIOR_STRENGTH = 10.0
FULL_STRENGTH_GAMES = 50

NHL_MARKETS = {"Goals": ("goals",), "Assists": ("assists",),
               "Points": ("goals", "assists"), "Shots on Goal": ("sog",),
               "Blocked Shots": ("blocks",), "Hits": ("hits",),
               "PP Points": ("ppg", "ppa"), "Saves": ("saves",)}
NFL_MARKETS = {"Rush Yds": ("rush_yds",), "Rec Yds": ("rec_yds",),
               "Receptions": ("receptions",),
               "Rush+Rec Yds": ("rush_yds", "rec_yds")}


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _games(v, cap=200):
    g = _num(v)
    return int(g) if g is not None and 0 < g <= cap and float(g).is_integer() else None


def _clean_header(h):
    h = re.sub(r"\([^)]*\)", " ", str(h or ""))
    h = re.sub(r"\b20\d\d\b", " ", h).strip().lower()
    return re.sub(r"\s+", " ", h)


# Upload-header aliases -> seed fields, so a fresh messy upload parses too.
NHL_ALIASES = {"name": "name", "pos": "pos", "team": "team", "gp": "gp",
               "+/-": "plus_minus", "goals": "goals", "assists": "assists",
               "sog": "sog", "ppg": "ppg", "ppa": "ppa", "h": "hits",
               "bks": "blocks", "gva": "giveaways", "tka": "takeaways",
               "fw": "faceoff_wins", "fol": "faceoff_losses",
               "sho-g": "shootout_goals", "pim": "pim", "w": "wins",
               "l": "losses", "saves": "saves", "so": "shutouts",
               "ga": "goals_against", "otl": "otl", "sa": "shots_against",
               "plus_minus": "plus_minus", "hits": "hits", "blocks": "blocks",
               "giveaways": "giveaways", "takeaways": "takeaways",
               "faceoff_wins": "faceoff_wins", "faceoff_losses": "faceoff_losses",
               "shootout_goals": "shootout_goals", "wins": "wins",
               "losses": "losses", "shutouts": "shutouts",
               "goals_against": "goals_against", "shots_against": "shots_against"}
NFL_ALIASES = {"name": "name", "team": "team", "status": "status",
               "pos category": "pos_category", "pos": "pos", "rank": "rank",
               "gp": "gp", "rush - att": "rush_att", "rush - yds": "rush_yds",
               "rush - tds": "rush_tds", "rec": "receptions", "tgt": "targets",
               "rec - yds": "rec_yds", "rec - tds": "rec_tds",
               "injury": "injury", "return date": "return_date",
               "injury date": "injury_date",
               # seed-CSV headers
               "pos_category": "pos_category", "rush_att": "rush_att",
               "rush_yds": "rush_yds", "rush_tds": "rush_tds",
               "receptions": "receptions", "targets": "targets",
               "rec_yds": "rec_yds", "rec_tds": "rec_tds",
               "return_date": "return_date", "injury_date": "injury_date"}


def _rows(path, aliases):
    with open(path, newline="", encoding="utf-8-sig") as f:
        for raw in csv.DictReader(f):
            row = {}
            for k, v in raw.items():
                canon = aliases.get(_clean_header(k)) or aliases.get(str(k).strip().lower())
                if canon:
                    row[canon] = str(v or "").strip()
            yield row


def _per_game(row, games, markets):
    out = {}
    for market, fields in markets.items():
        vals = [_num(row.get(f)) for f in fields]
        # Counting stats cannot be negative; yardage totals can (rarely).
        if all(v is not None and (v >= 0 or "Yds" in market) for v in vals):
            out[market] = round(sum(vals) / games, 4)
    return out


def load_nhl(path=None):
    """{player_key: prior}; rows without GP/stats dropped, dup keys keep
    the row with more games."""
    priors, stats = {}, {"rows": 0, "kept": 0, "skipped_no_stats": 0,
                         "duplicates_dropped": 0, "goalies": 0}
    for row in _rows(path or NHL_PATH, NHL_ALIASES):
        stats["rows"] += 1
        games = _games(row.get("gp"))
        if not row.get("name") or not games:
            stats["skipped_no_stats"] += 1
            continue
        totals = {k: _num(v) for k, v in row.items()
                  if k not in ("name", "pos", "team", "gp")}
        prior = {"league": "NHL", "season": 2025,
                 "player_name": row["name"], "player_key": pkey(row["name"]),
                 "team": row.get("team", ""), "position": row.get("pos", ""),
                 "games": games,
                 "per_game": _per_game(row, games, NHL_MARKETS),
                 "shooting": {}, "totals": totals,
                 "player_ranking": None, "rank_per_game": None,
                 "source": "uploaded_csv_nhl_stat_leaders_2025_aggregates"}
        old = priors.get(prior["player_key"])
        if old is not None:
            stats["duplicates_dropped"] += 1
            if old["games"] >= prior["games"]:
                continue
        priors[prior["player_key"]] = prior
    stats["kept"] = len(priors)
    stats["goalies"] = sum(1 for p in priors.values() if p["position"] == "G")
    return priors, stats


def load_nfl(path=None):
    """{player_key: depth/prior row}; all depth rows kept. Dup keys keep
    the better (lower) depth rank, then more games."""
    priors, stats = {}, {"rows": 0, "kept": 0, "skipped": 0,
                         "duplicates_dropped": 0, "with_injury": 0}
    for row in _rows(path or NFL_PATH, NFL_ALIASES):
        stats["rows"] += 1
        games = _games(row.get("gp"))
        if not row.get("name") or not games:
            stats["skipped"] += 1
            continue
        totals = {k: _num(row.get(k)) for k in
                  ("rush_att", "rush_yds", "rush_tds", "receptions",
                   "targets", "rec_yds", "rec_tds")}
        totals.update({"depth_rank": _num(row.get("rank")),
                       "status": row.get("status", ""),
                       "pos_category": row.get("pos_category", ""),
                       "injury": row.get("injury", ""),
                       "return_date": row.get("return_date", ""),
                       "injury_date": row.get("injury_date", ""),
                       "snapshot_date": SNAPSHOT_DATE})
        prior = {"league": "NFL", "season": 2026,
                 "player_name": row["name"], "player_key": pkey(row["name"]),
                 "team": row.get("team", ""), "position": row.get("pos", ""),
                 "games": games,
                 "per_game": _per_game(row, games, NFL_MARKETS),
                 "shooting": {}, "totals": totals,
                 "player_ranking": None, "rank_per_game": None,
                 "source": "uploaded_csv_nfl_depth_chart_2026_snapshot"}
        old = priors.get(prior["player_key"])
        if old is not None:
            stats["duplicates_dropped"] += 1
            def rank(p):
                return p["totals"].get("depth_rank") or 99
            if (rank(old), -old["games"]) <= (rank(prior), -prior["games"]):
                continue
        priors[prior["player_key"]] = prior
    stats["kept"] = len(priors)
    stats["with_injury"] = sum(1 for p in priors.values() if p["totals"]["injury"])
    return priors, stats


@lru_cache(maxsize=2)
def nhl_position_map(path=None):
    """{player_key: Pos} from the NHL seed -- helps DvP coverage when stored
    game logs have blank positions."""
    priors, _ = load_nhl(path)
    return {k: p["position"] for k, p in priors.items() if p["position"]}


def prior_weight(prior_games, current_games, strength=PRIOR_STRENGTH):
    pg, cg, st = _num(prior_games), _num(current_games), _num(strength)
    if not pg or pg <= 0 or st is None or st < 0:
        return 0.0
    s = st * min(1.0, pg / FULL_STRENGTH_GAMES)
    return s / (s + max(0.0, cg or 0.0)) if s else 0.0


def blend(prior_rate, current_rate, prior_games, current_games):
    prior_rate, current_rate = _num(prior_rate), _num(current_rate)
    if prior_rate is None:
        return current_rate
    if current_rate is None or not _num(current_games):
        return prior_rate
    w = prior_weight(prior_games, current_games)
    return w * prior_rate + (1 - w) * current_rate


def upsert(priors, upsert_fn=None):
    rows = [{**p, "fetched_at": datetime.now(timezone.utc).isoformat()}
            for p in (priors or {}).values() if isinstance(p, dict)]
    if upsert_fn is None:
        from backfill_5wk import make_upsert, supabase_env
        url, key = supabase_env()
        if not (url and key):
            raise RuntimeError("SUPABASE_URL / SUPABASE_KEY not set")
        upsert_fn = make_upsert(url, key)
    for i in range(0, len(rows), 500):
        upsert_fn("props_player_priors", rows[i:i + 500],
                  "league,season,player_key")
    return len(rows)


def upsert_nhl():
    priors, _ = load_nhl()
    return upsert(priors)


def upsert_nfl():
    priors, _ = load_nfl()
    return upsert(priors)


if __name__ == "__main__":
    import json
    for name, loader in (("NHL", load_nhl), ("NFL", load_nfl)):
        priors, stats = loader()
        print(name, json.dumps(stats))
        sample = next(iter(priors.values()), None)
        if sample:
            print(" sample:", json.dumps({k: sample[k] for k in
                  ("player_name", "team", "position", "games", "per_game")}))
