"""Prior-season NBA baseline from Justin's uploaded ranking CSV.

What the data is (and is not)
-----------------------------
data/nba_prior_2025.csv is a cleaned copy of the CSV Justin uploaded on
2026-12-15 (NBA_Player_Ranking_2026...csv): 591 players, 2025 season
*aggregates* -- games, total points/assists/rebounds/steals/turnovers and
shooting makes/attempts, plus the source's own ranking columns. There are
no dates, opponents, minutes, or per-game logs in it, and this module never
invents any: it only derives per-game rates (total / games) and shooting
splits (makes / attempts) from the aggregates. Blocks were not in the CSV,
so there is no Blocks prior -- absent, not zero. The team column appears to
be the player's current team, not necessarily the team the 2025 totals were
accumulated with, and the ranking formula is the source's, undocumented, so
ranking is preserved for reference but never used in a projection.

Integration level (deliberately not wired into model.py yet)
------------------------------------------------------------
model.season_log already blends last season's ESPN game logs into every
projection, so adding this prior on top today would double-count the prior
season. This module is therefore the importer + storage + documented hook:
load_prior() gives {player_key: prior} keyed exactly like core.pkey, and
prior_for()/blend() implement the shrinkage a future accuracy pass can use
where the game log is thin or missing (rookies with a prior row, a player
ESPN has no log for, a name the roster match missed) -- or as a cross-check
on the ESPN log. Wiring it into probabilities should wait for that pass to
validate it against graded results, like every other check weight.

Shrinkage: the prior counts as up to PRIOR_STRENGTH pseudo-games, scaled
down when the prior itself is a small sample (full strength at 50+ prior
games, proportionally less below that -- 81 of the 591 rows have <=10
games and are mostly noise). Its weight against a current-season rate over
n games is strength / (strength + n): ~50% at 10 current games, ~25% at
30, ~11% at 82 for a full-strength prior.

Storage: `python nba_prior.py --upsert` writes the parsed priors to the
props_player_priors table (supabase/backfill_5wk.sql) with the usual
SUPABASE_URL / SUPABASE_KEY env vars; without --upsert it just prints a
summary. The CSV in the repo is the seed/source of truth either way.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backfill_5wk import pkey  # noqa: E402  (identical to core.pkey)

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "data", "nba_prior_2025.csv")
SEASON = 2025
PRIOR_STRENGTH = 10.0      # pseudo-games a full-sample prior is worth
FULL_STRENGTH_GAMES = 50   # prior games needed for full strength

# Cleaned header -> accepted source headers (the upload's messy export names
# normalise to the same keys: parentheticals and years are stripped).
ALIASES = {
    "name": "name", "team": "team", "pos": "position", "position": "position",
    "player ranking": "player_ranking_2025", "player_ranking_2025": "player_ranking_2025",
    "g": "games", "games": "games",
    "points / gp": "points_per_game", "points_per_game": "points_per_game",
    "pts": "points", "points": "points", "assists": "assists",
    "reb": "rebounds", "rebounds": "rebounds",
    "2fgm": "fg2_made", "fg2_made": "fg2_made", "ftm": "ft_made", "ft_made": "ft_made",
    "fgm": "fg_made", "fg_made": "fg_made", "3fgm": "fg3_made", "fg3_made": "fg3_made",
    "2fga": "fg2_attempted", "fg2_attempted": "fg2_attempted",
    "fga": "fg_attempted", "fg_attempted": "fg_attempted",
    "fta": "ft_attempted", "ft_attempted": "ft_attempted",
    "3fga": "fg3_attempted", "fg3_attempted": "fg3_attempted",
    "turnovers": "turnovers", "stl": "steals", "steals": "steals",
    "player rank / gp": "rank_per_game_2025", "rank_per_game_2025": "rank_per_game_2025",
}
TOTAL_FIELDS = ("points", "assists", "rebounds", "fg2_made", "ft_made", "fg_made",
                "fg3_made", "fg2_attempted", "fg_attempted", "ft_attempted",
                "fg3_attempted", "turnovers", "steals")
# Market names match model.CHECK_MARKETS["NBA"] so a prior drops into the
# same vocabulary as a projection. No Blocks: the CSV has no blocks column.
MARKET_TOTALS = {"Points": ("points",), "Rebounds": ("rebounds",),
                 "Assists": ("assists",), "3PM": ("fg3_made",),
                 "Steals": ("steals",), "Turnovers": ("turnovers",),
                 "Pts+Reb+Ast": ("points", "rebounds", "assists"),
                 "Pts+Reb": ("points", "rebounds"),
                 "Pts+Ast": ("points", "assists"),
                 "Reb+Ast": ("rebounds", "assists")}


def _clean_header(h):
    h = re.sub(r"\([^)]*\)", " ", str(h or ""))          # drop "(2025) (582)" etc.
    h = re.sub(r"\b20\d\d\b", " ", h).strip().lower()
    return re.sub(r"\s+", " ", h)


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pct(made, attempted):
    if made is None or not attempted or made < 0 or attempted < 0 or made > attempted:
        return None
    return round(made / attempted, 4)


def parse_row(raw):
    """One CSV row (either header style) -> prior dict, or None if unusable
    (no name, or games missing/zero -- a rate over 0 games is not a prior)."""
    if not isinstance(raw, dict):
        return None
    row = {}
    for k, v in raw.items():
        canon = ALIASES.get(_clean_header(k)) or ALIASES.get(str(k).strip().lower())
        if canon:
            row[canon] = v
    name = str(row.get("name") or "").strip()
    games = _num(row.get("games"))
    if not name or not games or games <= 0 or games > 200 or not float(games).is_integer():
        return None
    games = int(games)
    totals = {f: (v if v is not None and v >= 0 else None)
              for f, v in ((f, _num(row.get(f))) for f in TOTAL_FIELDS)}
    per_game = {}
    for market, fields in MARKET_TOTALS.items():
        vals = [totals[f] for f in fields]
        if all(v is not None for v in vals):
            per_game[market] = round(sum(vals) / games, 4)
    fga, fta = totals["fg_attempted"], totals["ft_attempted"]
    shooting = {
        "fg_pct": _pct(totals["fg_made"], fga),
        "fg2_pct": _pct(totals["fg2_made"], totals["fg2_attempted"]),
        "fg3_pct": _pct(totals["fg3_made"], totals["fg3_attempted"]),
        "ft_pct": _pct(totals["ft_made"], fta),
        # eFG% and TS% from aggregates only (standard formulas; TS uses the
        # usual 0.44 free-throw possession factor -- an approximation).
        "efg_pct": (round((totals["fg_made"] + 0.5 * totals["fg3_made"]) / fga, 4)
                    if totals["fg_made"] is not None and totals["fg3_made"] is not None
                    and fga and totals["fg_made"] <= fga
                    and totals["fg3_made"] <= totals["fg_made"] else None),
        "ts_pct": (round(totals["points"] / (2 * (fga + 0.44 * fta)), 4)
                   if totals["points"] is not None and fga and fta is not None
                   and totals["fg_made"] is not None and totals["fg_made"] <= fga else None),
        "three_rate": _pct(totals["fg3_attempted"], fga),   # share of shots from 3
        "ft_rate": _pct(fta, fga),                          # FTA per FGA
    }
    return {
        "league": "NBA", "season": SEASON,
        "player_name": name, "player_key": pkey(name),
        "team": str(row.get("team") or "").strip(),
        "position": str(row.get("position") or "").strip(),
        "games": games,
        "per_game": per_game, "shooting": shooting, "totals": totals,
        "player_ranking": _num(row.get("player_ranking_2025")),
        "rank_per_game": _num(row.get("rank_per_game_2025")),
        "source": "uploaded_csv_nba_player_ranking_2025_aggregates",
    }


def load_prior(path=None):
    """{player_key: prior} from the seed CSV (or a fresh upload in either
    header style). Duplicate player_keys keep the row with more games --
    aggregates split across teams would need the source to say so, and
    summing exact duplicates would double-count."""
    priors, _ = load_prior_with_stats(path)
    return priors


def load_prior_with_stats(path=None):
    path = path or DEFAULT_PATH
    stats = {"rows": 0, "kept": 0, "skipped_unusable": 0, "duplicates_dropped": 0,
             "thin_sample_le10g": 0}
    priors = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for raw in csv.DictReader(f):
            stats["rows"] += 1
            prior = parse_row(raw)
            if prior is None:
                stats["skipped_unusable"] += 1
                continue
            old = priors.get(prior["player_key"])
            if old is not None:
                stats["duplicates_dropped"] += 1
                if old["games"] >= prior["games"]:
                    continue
            priors[prior["player_key"]] = prior
    stats["kept"] = len(priors)
    stats["thin_sample_le10g"] = sum(1 for p in priors.values() if p["games"] <= 10)
    return priors, stats


def match_rate(priors, known_names):
    """Share of `known_names` (e.g. current ESPN roster names) that have a
    prior, and share of priors matching a known name. Name matching is by
    player_key only -- there is no canonical player-id list in the repo
    (rosters are fetched live from ESPN), so this is the honest join."""
    known = {pkey(n) for n in known_names if n}
    hit = known & set(priors)
    return {"known": len(known), "known_with_prior": len(hit),
            "known_coverage": round(len(hit) / len(known), 4) if known else None,
            "priors": len(priors), "priors_matched": len(hit),
            "prior_match_rate": round(len(hit) / len(priors), 4) if priors else None}


def prior_strength(prior_games, strength=PRIOR_STRENGTH):
    """Pseudo-games this prior is worth: full strength at 50+ prior games,
    proportionally less for thin samples."""
    pg, st = _num(prior_games), _num(strength)
    if not pg or pg <= 0 or st is None or st < 0:
        return 0.0
    return st * min(1.0, pg / FULL_STRENGTH_GAMES)


def prior_weight(prior_games, current_games, strength=PRIOR_STRENGTH):
    """Weight on the prior vs a current-season rate over `current_games`.
    Decays as current-season evidence accumulates."""
    s = prior_strength(prior_games, strength)
    if s <= 0:
        return 0.0
    return s / (s + max(0.0, _num(current_games) or 0.0)) if s else 0.0


def blend(prior_rate, current_rate, prior_games, current_games,
          strength=PRIOR_STRENGTH):
    """Shrinkage blend of a prior per-game rate with a current-season rate.
    With no current games yet this is the prior; it decays from there."""
    prior_rate, current_rate = _num(prior_rate), _num(current_rate)
    if prior_rate is None:
        return current_rate
    if current_rate is None or not _num(current_games):
        return prior_rate
    w = prior_weight(prior_games, current_games, strength)
    return w * prior_rate + (1 - w) * current_rate


def prior_for(priors, name, market, current_games=0, current_rate=None):
    """Documented hook for a future model pass: (blended_rate, prior_weight)
    for one player/market, or (current_rate, 0.0) when there is no prior.
    Not called by model.py in this PR (see module docstring: double-count)."""
    prior = (priors or {}).get(pkey(name)) if isinstance(priors, dict) else None
    if not isinstance(prior, dict) or market not in (prior.get("per_game") or {}):
        return current_rate, 0.0
    rate = blend(prior["per_game"][market], current_rate,
                 prior["games"], current_games)
    return rate, prior_weight(prior["games"], current_games)


def upsert_priors(priors, upsert=None):
    """Write priors to props_player_priors (idempotent on league/season/
    player_key). Uses SUPABASE_URL / SUPABASE_KEY unless upsert is injected."""
    rows = [{**p, "fetched_at": datetime.now(timezone.utc).isoformat()}
            for p in (priors or {}).values() if isinstance(p, dict)]
    if upsert is None:
        from backfill_5wk import make_upsert, supabase_env
        url, key = supabase_env()
        if not (url and key):
            raise RuntimeError("SUPABASE_URL / SUPABASE_KEY not set")
        upsert = make_upsert(url, key)
    for i in range(0, len(rows), 500):
        upsert("props_player_priors", rows[i:i + 500], "league,season,player_key")
    return len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Inspect (and optionally upsert) the 2025 NBA prior-season "
                    "aggregates. Aggregates only -- no game logs are derived.")
    ap.add_argument("--path", default="", help="CSV path (default: data/nba_prior_2025.csv)")
    ap.add_argument("--upsert", action="store_true",
                    help="also write to props_player_priors in Supabase")
    args = ap.parse_args(argv)
    priors, stats = load_prior_with_stats(args.path or None)
    print(json.dumps(stats, indent=2))
    sample = priors.get("marcus smart") or next(iter(priors.values()), None)
    if sample:
        print("sample:", json.dumps({k: sample[k] for k in
              ("player_name", "team", "position", "games", "per_game", "shooting")}))
    if args.upsert:
        print(f"upserted {upsert_priors(priors)} priors to props_player_priors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
