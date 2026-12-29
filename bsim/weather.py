"""NFL weather walk-forward helpers.

Historical nflverse `games.csv` carries `roof`, `temp`, and `wind`. It does
not carry precipitation; rain/snow only appear on the live Open-Meteo path
in `data.nfl_weather`. The shipped simulator already applies `nfl.weather_fx`
(scoring and passing multipliers, plus a pass-rate tilt) whenever a forecast
or a caller-supplied weather dict is present.

This module scores that existing adjustment on held-out weeks. It does not
change the default simulator. A new weather script is wired in only when it
beats the no-weather baseline on Brier and CRPS in the holdout seasons.
"""
import math
from collections import defaultdict
from statistics import NormalDist

from .nfl import weather_fx

ND = NormalDist()


def game_weather(row):
    """Weather dict from an nflverse games.csv row, or None when unknown / indoor."""
    roof = (row.get("roof") or "outdoors").strip().lower()
    if roof in ("dome", "closed"):
        return None, roof
    wind, temp = _nf(row.get("wind")), _nf(row.get("temp"))
    if wind is None or temp is None:
        return None, roof
    return {"wind": wind, "temp": temp, "gust": wind, "precip": "none"}, roof


def _nf(v):
    if v is None or v == "" or v == "NA":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def fx_for_game(row):
    w, roof = game_weather(row)
    indoor = roof in ("dome", "closed")
    fx = weather_fx(w, "dome" if indoor else roof)
    return fx, indoor, w is not None or indoor


def crps_norm(mu, sd, y):
    sd = max(float(sd), 1e-6)
    z = (float(y) - float(mu)) / sd
    return sd * (z * (2 * ND.cdf(z) - 1.0) + 2 * ND.pdf(z) - 1.0 / math.sqrt(math.pi))


def brier_over(mu, sd, y, line):
    if y == line:
        return None
    p = 1.0 - ND.cdf((float(line) - float(mu)) / max(float(sd), 1e-6))
    hit = 1.0 if y > line else 0.0
    return (p - hit) ** 2


def _trail(hist, key, prior, k=6, pk=4):
    xs = [h[key] for h in hist[-k:] if h.get(key) is not None]
    if not xs:
        return prior
    m = sum(xs) / len(xs)
    return (len(xs) * m + pk * prior) / (len(xs) + pk)


def walk_forward_team(games, team_rows, seasons=(2024, 2025, 2026), min_week=4):
    """Walk-forward team pass / rush / points, with and without weather_fx.

    games: iterable of nflverse game dicts
    team_rows: iterable of nflverse team-week dicts
    Each prediction uses only that season's earlier weeks.
    """
    team = {}
    for r in team_rows:
        if (r.get("season_type") or "REG") != "REG":
            continue
        team[(r["game_id"], r["team"])] = r

    rows = []
    for g in games:
        if (g.get("game_type") or "REG") != "REG":
            continue
        if g.get("home_score") in ("", None) or g.get("away_score") in ("", None):
            continue
        season = int(float(g["season"]))
        week = int(float(g["week"]))
        fx, indoor, known = fx_for_game(g)
        wind, temp = _nf(g.get("wind")), _nf(g.get("temp"))
        for club, opp, pf, pa in (
            (g["home_team"], g["away_team"], _nf(g["home_score"]), _nf(g["away_score"])),
            (g["away_team"], g["home_team"], _nf(g["away_score"]), _nf(g["home_score"])),
        ):
            st = team.get((g["game_id"], club))
            if not st:
                continue
            rows.append({
                "season": season, "week": week, "gid": g["game_id"],
                "team": club, "opp": opp, "pf": pf, "pa": pa,
                "pass": _nf(st.get("passing_yards")), "rush": _nf(st.get("rushing_yards")),
                "indoor": indoor, "known": known, "wind": wind, "temp": temp,
                "fx_tot": fx["tot"], "fx_pass": fx["pass"],
            })
    rows.sort(key=lambda r: (r["season"], r["week"], r["gid"], r["team"]))

    by_game = defaultdict(list)
    for r in rows:
        by_game[r["gid"]].append(r)
    order, seen = [], set()
    for r in rows:
        if r["gid"] not in seen:
            order.append(r["gid"])
            seen.add(r["gid"])

    hist, allowed = defaultdict(list), defaultdict(list)
    preds = []
    for gid in order:
        pair = by_game[gid]
        if len(pair) != 2:
            continue
        a, b = pair
        built = []
        for r, opp in ((a, b), (b, a)):
            key, okey = (r["season"], r["team"]), (r["season"], r["opp"])
            base_pass = 0.55 * _trail(hist[key], "pass", 220.0) + 0.45 * _trail(allowed[okey], "pass", 220.0)
            base_rush = 0.55 * _trail(hist[key], "rush", 115.0) + 0.45 * _trail(allowed[okey], "rush", 115.0)
            base_pf = 0.55 * _trail(hist[key], "pf", 22.0) + 0.45 * _trail(allowed[okey], "pa", 22.0)
            built.append({
                **r,
                "base_pass": base_pass, "base_rush": base_rush, "base_pf": base_pf,
                "wx_pass": base_pass * r["fx_pass"],
                "wx_rush": base_rush * (r["fx_tot"] / max(r["fx_pass"] ** 0.5, 0.55)),
                "wx_pf": base_pf * r["fx_tot"],
            })
        preds.extend(built)
        for r, opp in ((a, b), (b, a)):
            hist[(r["season"], r["team"])].append(r)
            allowed[(r["season"], r["team"])].append({"pass": opp["pass"], "rush": opp["rush"], "pa": r["pa"]})

    fit = [r for r in preds if r["season"] in (2023, 2024) and r["week"] >= min_week]
    sd = {
        "pass": _rmse(fit, "pass", "base_pass") or 70.0,
        "rush": _rmse(fit, "rush", "base_rush") or 47.0,
        "pf": _rmse(fit, "pf", "base_pf") or 9.6,
    }
    report = {"sd": sd, "n_preds": len(preds), "slices": {}}
    for season in seasons:
        sub = [r for r in preds if r["season"] == season and r["week"] >= min_week]
        report["slices"][str(season)] = {
            "all": _score_team(sub, sd),
            "weather_moved": _score_team(
                [r for r in sub if abs(r["fx_tot"] - 1) > 1e-9 or abs(r["fx_pass"] - 1) > 1e-9], sd),
            "high_wind": _score_team(
                [r for r in sub if (not r["indoor"]) and r["wind"] is not None and r["wind"] >= 15], sd),
            "cold": _score_team(
                [r for r in sub if (not r["indoor"]) and r["temp"] is not None and r["temp"] <= 32], sd),
        }
    return report


def walk_forward_players(games, player_rows, seasons=(2024, 2025, 2026), min_week=4):
    """QB pass yards, WR/TE receiving yards, RB rush yards vs a trailing mean."""
    gmap = {g["game_id"]: g for g in games}
    rows = []
    for r in player_rows:
        if (r.get("season_type") or "REG") != "REG":
            continue
        g = gmap.get(r.get("game_id") or "")
        if not g or g.get("home_score") in ("", None):
            continue
        fx, indoor, known = fx_for_game(g)
        wind, temp = _nf(g.get("wind")), _nf(g.get("temp"))
        rows.append({
            "season": int(float(r["season"])), "week": int(float(r["week"])),
            "gid": r["game_id"], "pid": r["player_id"], "pos": r.get("position") or "",
            "pyds": _nf(r.get("passing_yards")) or 0.0, "att": _nf(r.get("attempts")) or 0.0,
            "ryds": _nf(r.get("rushing_yards")) or 0.0, "car": _nf(r.get("carries")) or 0.0,
            "recyds": _nf(r.get("receiving_yards")) or 0.0, "tgt": _nf(r.get("targets")) or 0.0,
            "fx_tot": fx["tot"], "fx_pass": fx["pass"], "indoor": indoor, "known": known,
            "wind": wind, "temp": temp,
        })
    rows.sort(key=lambda r: (r["season"], r["week"], r["gid"], r["pid"]))
    hist = defaultdict(list)
    preds = []
    for r in rows:
        h = hist[r["pid"]]
        kind = actual = base = wx = sd = None
        if r["pos"] == "QB" and (r["att"] >= 15 or (h and _trail(h, "att", 0, pk=3) >= 18)):
            kind, actual, sd = "qb_pass", r["pyds"], 70.0
            base = _trail(h, "pyds", 220.0, pk=3)
            wx = base * r["fx_pass"]
        elif r["pos"] in ("WR", "TE") and (r["tgt"] >= 4 or (h and _trail(h, "tgt", 0, pk=3) >= 4.5)):
            kind, actual, sd = "wr_rec", r["recyds"], 28.0
            base = _trail(h, "recyds", 45.0, pk=3)
            wx = base * r["fx_pass"]
        elif r["pos"] in ("RB", "FB") and (r["car"] >= 8 or (h and _trail(h, "car", 0, pk=3) >= 8)):
            kind, actual, sd = "rb_rush", r["ryds"], 28.0
            base = _trail(h, "ryds", 50.0, pk=3)
            wx = base * (r["fx_tot"] / max(r["fx_pass"] ** 0.5, 0.55))
        if kind and h:
            preds.append({**r, "kind": kind, "actual": actual, "base": base, "wx": wx, "sd": sd})
        hist[r["pid"]].append(r)

    report = {"n_preds": len(preds), "slices": {}}
    for season in seasons:
        sub = [p for p in preds if p["season"] == season and p["week"] >= min_week]
        report["slices"][str(season)] = {}
        for kind in ("qb_pass", "wr_rec", "rb_rush"):
            ks = [p for p in sub if p["kind"] == kind]
            report["slices"][str(season)][kind] = {
                "all": _score_player(ks),
                "weather_moved": _score_player(
                    [p for p in ks if abs(p["fx_tot"] - 1) > 1e-9 or abs(p["fx_pass"] - 1) > 1e-9]),
                "high_wind": _score_player(
                    [p for p in ks if (not p["indoor"]) and p["wind"] is not None and p["wind"] >= 15]),
            }
    return report


def _rmse(rows, actual, pred):
    if not rows:
        return None
    return (sum((r[actual] - r[pred]) ** 2 for r in rows) / len(rows)) ** 0.5


def _score_team(sub, sd):
    if len(sub) < 8:
        return {"n": len(sub)}
    out = {"n": len(sub)}
    for name, actual, base, wx, s in (
        ("pass", "pass", "base_pass", "wx_pass", sd["pass"]),
        ("rush", "rush", "base_rush", "wx_rush", sd["rush"]),
        ("pts", "pf", "base_pf", "wx_pf", sd["pf"]),
    ):
        out[name] = _metrics(sub, actual, base, wx, s)
    return out


def _score_player(sub):
    if len(sub) < 20:
        return {"n": len(sub)}
    return {"n": len(sub), **_metrics(sub, "actual", "base", "wx", sub[0]["sd"])}


def _metrics(sub, actual, base, wx, sd):
    n = len(sub)
    mae_b = sum(abs(r[actual] - r[base]) for r in sub) / n
    mae_w = sum(abs(r[actual] - r[wx]) for r in sub) / n
    cr_b = sum(crps_norm(r[base], sd, r[actual]) for r in sub) / n
    cr_w = sum(crps_norm(r[wx], sd, r[actual]) for r in sub) / n
    bb = bw = m = 0
    for r in sub:
        line = math.floor(r[base]) + 0.5
        xb = brier_over(r[base], sd, r[actual], line)
        xw = brier_over(r[wx], sd, r[actual], line)
        if xb is None:
            continue
        bb += xb
        bw += xw
        m += 1
    return {
        "mae_base": mae_b, "mae_wx": mae_w,
        "crps_base": cr_b, "crps_wx": cr_w,
        "brier_base": (bb / m) if m else None,
        "brier_wx": (bw / m) if m else None,
        "n_brier": m,
    }


def beats_holdout(report, seasons=("2024", "2025"), markets=("pass", "pts")):
    """True only when weather improves both Brier and CRPS on every listed holdout."""
    for season in seasons:
        sl = (report.get("slices") or {}).get(str(season), {}).get("all") or {}
        for mkt in markets:
            row = sl.get(mkt) or {}
            if row.get("brier_wx") is None or row.get("crps_wx") is None:
                return False
            if not (row["brier_wx"] < row["brier_base"] and row["crps_wx"] < row["crps_base"]):
                return False
    return True
