"""Current-season NHL MoneyPuck-style snapshot uploaded 2026-12-15.

Seeds are slim 'all'-situation rows (teams 32, skaters 826, goalies 81;
lines are 5on5-only in the upload, 1,588). Dated snapshot: context/prior
only, never overrides live ESPN data, suppressed in model notes after
21 days. Storage: skaters/goalies -> props_player_priors (NHL, 2026);
teams + top lines -> props_settings JSON (no new table/SQL).
"""
import csv
import json
import math
import os
import sys
from datetime import datetime, timezone
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backfill_5wk import pkey  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SNAPSHOT_DATE = "2026-12-15"
SEASON = 2026


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _count(v):
    f = _num(v)
    return f if f is not None and f >= 0 else None


def _pct(v):
    f = _num(v)
    return f if f is not None and 0 <= f <= 1 else None


def _games(v):
    f = _num(v)
    return int(f) if f is not None and 0 < f <= 100 and float(f).is_integer() else None


def _read(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def teams():
    out = {}
    for r in _read("moneypuck_teams_2026.csv"):
        team = str(r.get("team") or "").strip()
        if team and team not in out:  # first row wins; dupes are corruption
            out[team] = {**r, "team": team,
                         "xg_pct": _pct(r.get("xGoalsPercentage")),
                         "corsi_pct": _pct(r.get("corsiPercentage"))}
    return out


@lru_cache(maxsize=1)
def skaters():
    out = {}
    for r in _read("moneypuck_skaters_2026.csv"):
        gp, ice = _games(r.get("games_played")), _count(r.get("icetime")) or 0
        if not str(r.get("name") or "").strip() or not gp:
            continue
        def per60(v, ice=ice):
            c = _count(v)
            return round(c * 3600 / ice, 3) if c is not None and ice > 0 else None
        row = {**r, "games": gp, "xg_per60": per60(r.get("I_F_xGoals")),
               "shots_per60": per60(r.get("I_F_shotsOnGoal")),
               "xg": _count(r.get("I_F_xGoals")), "goals": _count(r.get("I_F_goals")),
               "onice_xg_pct": _pct(r.get("onIce_xGoalsPercentage"))}
        old = out.get(pkey(r["name"]))
        if old is None or row["games"] > old["games"]:
            out[pkey(r["name"])] = row
    return out


@lru_cache(maxsize=1)
def goalies():
    out = {}
    for r in _read("moneypuck_goalies_2026.csv"):
        gp = _games(r.get("games_played"))
        if not str(r.get("name") or "").strip() or not gp:
            continue
        xg, ga = _count(r.get("xGoals")), _count(r.get("goals"))
        if xg is None or ga is None:
            continue
        row = {**r, "games": gp, "xg": xg, "goals": ga,
               "gsax": round(xg - ga, 2),
               "gsax_per_game": round((xg - ga) / gp, 3)}
        old = out.get(pkey(r["name"]))
        if old is None or gp > old["games"]:
            out[pkey(r["name"])] = row
    return out


@lru_cache(maxsize=4)
def lines(min_icetime=600):
    floor = _count(min_icetime)
    floor = 600 if floor is None else floor
    rows = []
    for r in _read("moneypuck_lines_2026.csv"):
        ice = _count(r.get("icetime")) or 0
        if ice < floor or not str(r.get("name") or "").strip():
            continue
        rows.append({**r, "icetime_s": ice, "xg_pct": _pct(r.get("xGoalsPercentage"))})
    return sorted(rows, key=lambda r: -r["icetime_s"])


def _name_counts():
    """How many skaters (all situations collapsed) share each full name.
    skaters() keeps one row per name, so two Elias Petterssons on one team
    would otherwise borrow each other's line."""
    counts = {}
    for r in _read("moneypuck_skaters_2026.csv"):
        if str(r.get("situation") or "all") != "all":
            continue
        k = pkey(r.get("name") or "")
        if k:
            counts[k] = counts.get(k, 0) + 1
    return counts


_NAME_COUNTS = None


@lru_cache(maxsize=1)
def _line_index():
    """(team, surname, kind) -> most-used line row, built once. lines() is
    icetime-sorted, so the first row seen per key is the most-used one.
    Keyed by surname alone, Jack Hughes (a NJD centre) was shown Quinn and
    Luke Hughes's defence pairing, and 49 shared surnames crossed teams."""
    idx = {}
    for r in lines():
        kind = str(r.get("position") or "").strip().lower()
        team = str(r.get("team") or "").strip().upper()
        for p in r["name"].split("-"):
            parts = pkey(p).split()
            if parts:
                idx.setdefault((team, parts[-1], kind), r)
    return idx


def best_line_for(name):
    """Most-used 5on5 line (forwards) or pairing (defence) on the player's
    own team that carries his surname, or None when unknown/ambiguous."""
    global _NAME_COUNTS
    key = pkey(name) if name else ""
    sk = skaters().get(key) if key else None
    if not sk:
        return None
    if _NAME_COUNTS is None:
        _NAME_COUNTS = _name_counts()
    if _NAME_COUNTS.get(key, 0) > 1:
        return None  # two players with this exact name: can't tell whose line
    kind = "pairing" if str(sk.get("position") or "").strip().upper() == "D" else "line"
    team = str(sk.get("team") or "").strip().upper()
    return _line_index().get((team, key.split()[-1], kind))


def _prior_rows():
    rows = []
    for key, r in skaters().items():
        gp = r["games"]
        per_game = {}
        for market, field in (("Goals", "I_F_goals"), ("Points", "I_F_points"),
                              ("Shots on Goal", "I_F_shotsOnGoal"),
                              ("Hits", "I_F_hits"),
                              ("Blocked Shots", "shotsBlockedByPlayer")):
            v = _count(r.get(field))
            if v is not None:
                per_game[market] = round(v / gp, 4)
        a = (_count(r.get("I_F_primaryAssists")) or 0) + (_count(r.get("I_F_secondaryAssists")) or 0)
        per_game["Assists"] = round(a / gp, 4)
        rows.append({"league": "NHL", "season": SEASON, "player_name": r["name"],
                     "player_key": key, "team": r["team"], "position": r["position"],
                     "games": gp, "per_game": per_game, "shooting": {},
                     "totals": {"xg": r["xg"], "xg_per60": r["xg_per60"],
                                "shots_per60": r["shots_per60"],
                                "onice_xg_pct": r["onice_xg_pct"],
                                "snapshot_date": SNAPSHOT_DATE},
                     "player_ranking": None, "rank_per_game": None,
                     "source": "uploaded_csv_moneypuck_skaters_2026_all"})
    for key, r in goalies().items():
        rows.append({"league": "NHL", "season": SEASON, "player_name": r["name"],
                     "player_key": key, "team": r["team"], "position": "G",
                     "games": r["games"],
                     "per_game": ({"Saves": round(((_count(r.get("ongoal")) or 0) - r["goals"]) / r["games"], 4)}
                         if (_count(r.get("ongoal")) or 0) >= r["goals"] else {}),
                     "shooting": {},
                     "totals": {"xg_against": r["xg"], "goals_against": r["goals"],
                                "gsax": r["gsax"], "gsax_per_game": r["gsax_per_game"],
                                "snapshot_date": SNAPSHOT_DATE},
                     "player_ranking": None, "rank_per_game": None,
                     "source": "uploaded_csv_moneypuck_goalies_2026_all"})
    return rows


def upsert_all(save_setting=None, upsert_fn=None):
    """Players -> props_player_priors; teams/top-300 lines -> settings JSON.
    Returns player row count. No new table/SQL."""
    rows = [{**r, "fetched_at": datetime.now(timezone.utc).isoformat()}
            for r in _prior_rows()]
    if upsert_fn is None:
        from backfill_5wk import make_upsert, supabase_env
        url, key = supabase_env()
        if not (url and key):
            raise RuntimeError("SUPABASE_URL / SUPABASE_KEY not set")
        upsert_fn = make_upsert(url, key)
    for i in range(0, len(rows), 500):
        upsert_fn("props_player_priors", rows[i:i + 500], "league,season,player_key")
    if save_setting is not None:
        save_setting("moneypuck_teams_2026", json.dumps(
            {"snapshot_date": SNAPSHOT_DATE, "teams": teams()}))
        save_setting("moneypuck_lines_2026", json.dumps(
            {"snapshot_date": SNAPSHOT_DATE, "lines": lines()[:300]}))
    return len(rows)


def context_notes(name, market, game_time=None):
    """Dated context notes for an NHL prop; [] when snapshot is stale."""
    try:
        snap = datetime.fromisoformat(SNAPSHOT_DATE).replace(tzinfo=timezone.utc)
        when = datetime.now(timezone.utc)
        if game_time:
            when = datetime.fromisoformat(str(game_time).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        if not (-7 <= (when - snap).days <= 21):
            return []
    except Exception:
        return []
    notes, key = [], pkey(name)
    sk, gl = skaters().get(key), goalies().get(key)
    global _NAME_COUNTS
    if _NAME_COUNTS is None:
        _NAME_COUNTS = _name_counts()
    if _NAME_COUNTS.get(key, 0) > 1:
        sk = None  # two skaters share this name: the stats could be the other one's
    if gl and market == "Saves":
        notes.append(f"MoneyPuck {SNAPSHOT_DATE}: GSAx {gl['gsax']:+.1f} "
                     f"({gl['gsax_per_game']:+.2f}/gm, {gl['games']} gp) — context only")
    if sk:
        team = teams().get(sk["team"])
        if team and team.get("xg_pct") is not None and team.get("corsi_pct") is not None:
            notes.append(f"MoneyPuck {SNAPSHOT_DATE}: {sk['team']} team xG% "
                         f"{team['xg_pct']:.1%}, Corsi {team['corsi_pct']:.1%} — context only")
        if market in ("Goals", "Points", "Shots on Goal") and sk.get("xg_per60") is not None \
                and sk.get("shots_per60") is not None and sk.get("goals") is not None \
                and sk.get("xg") is not None:
            notes.append(f"MoneyPuck {SNAPSHOT_DATE}: xG/60 {sk['xg_per60']:.2f}, "
                         f"shots/60 {sk['shots_per60']:.1f}, goals {sk['goals']:.0f} vs "
                         f"xG {sk['xg']:.1f} — context only")
        line = best_line_for(name)
        if line and line["xg_pct"] is not None:
            notes.append(f"MoneyPuck 5on5 line {line['name']} xG% {line['xg_pct']:.1%} "
                         f"({line['icetime_s'] / 60:.0f} min) — context only")
    return notes


if __name__ == "__main__":
    print("teams", len(teams()), "skaters", len(skaters()),
          "goalies", len(goalies()), "lines>=600s", len(lines()))
