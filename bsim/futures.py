"""Rest-of-season Monte Carlo: standings, playoff berths, seeds, titles.

10,000 trials of the remaining schedule from current wins / losses / OTL /
points and bsim team ratings. Vectorised numpy: game winners are one random
draw per remaining game per trial. Deterministic with `seed`.

Playoff spots sum to the league's playoff count. Title probabilities sum to 1.
A team that has already clinched (or been eliminated) stays at 1 (or 0).
"""
import math

import numpy as np

from .common import FIRST_RUNS, game_seed
from .trials import fair_odds, kalshi_edge

SPORTS = ("NBA", "NHL", "NFL", "MLB")

PLAYOFF_SPOTS = {"NBA": 16, "NHL": 16, "NFL": 14, "MLB": 12}
GAMES_IN_SEASON = {"NBA": 82, "NHL": 82, "NFL": 17, "MLB": 162}

# Conference / division maps using the abbreviations bsim already stores.
NBA_EAST = ("ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DET", "IND", "MIA", "MIL",
            "NY", "ORL", "PHI", "TOR", "WAS")
NBA_WEST = ("DAL", "DEN", "GS", "HOU", "LAC", "LAL", "MEM", "MIN", "NO", "OKC",
            "PHX", "POR", "SA", "SAC", "UTAH")
NBA_DIV = {
    "Atlantic": ("BOS", "BKN", "NY", "PHI", "TOR"),
    "Central": ("CHI", "CLE", "DET", "IND", "MIL"),
    "Southeast": ("ATL", "CHA", "MIA", "ORL", "WAS"),
    "Northwest": ("DEN", "MIN", "OKC", "POR", "UTAH"),
    "Pacific": ("GS", "LAC", "LAL", "PHX", "SAC"),
    "Southwest": ("DAL", "HOU", "MEM", "NO", "SA"),
}

NHL_DIV = {
    "Atlantic": ("BOS", "BUF", "DET", "FLA", "MTL", "OTT", "TBL", "TOR"),
    "Metropolitan": ("CAR", "CBJ", "NJD", "NYI", "NYR", "PHI", "PIT", "WSH"),
    "Central": ("CHI", "COL", "DAL", "MIN", "NSH", "STL", "UTA", "WPG"),
    "Pacific": ("ANA", "CGY", "EDM", "LAK", "SEA", "SJS", "VAN", "VGK"),
}
NHL_EAST = NHL_DIV["Atlantic"] + NHL_DIV["Metropolitan"]
NHL_WEST = NHL_DIV["Central"] + NHL_DIV["Pacific"]

NFL_DIV = {
    "AFC East": ("BUF", "MIA", "NE", "NYJ"),
    "AFC North": ("BAL", "CIN", "CLE", "PIT"),
    "AFC South": ("HOU", "IND", "JAX", "TEN"),
    "AFC West": ("DEN", "KC", "LV", "LAC"),
    "NFC East": ("DAL", "NYG", "PHI", "WAS"),
    "NFC North": ("CHI", "DET", "GB", "MIN"),
    "NFC South": ("ATL", "CAR", "NO", "TB"),
    "NFC West": ("ARI", "LA", "SF", "SEA"),
}
NFL_AFC = NFL_DIV["AFC East"] + NFL_DIV["AFC North"] + NFL_DIV["AFC South"] + NFL_DIV["AFC West"]
NFL_NFC = NFL_DIV["NFC East"] + NFL_DIV["NFC North"] + NFL_DIV["NFC South"] + NFL_DIV["NFC West"]

MLB_DIV = {
    "AL East": ("BAL", "BOS", "NYY", "TB", "TOR"),
    "AL Central": ("CLE", "CWS", "DET", "KC", "MIN"),
    "AL West": ("HOU", "LAA", "ATH", "SEA", "TEX"),
    "NL East": ("ATL", "MIA", "NYM", "PHI", "WSH"),
    "NL Central": ("CHC", "CIN", "MIL", "PIT", "STL"),
    "NL West": ("ARI", "COL", "LAD", "SD", "SF"),
}


def league_teams(sport):
    sport = str(sport).upper()
    if sport == "NBA":
        return list(NBA_EAST + NBA_WEST)
    if sport == "NHL":
        return list(NHL_EAST + NHL_WEST)
    if sport == "NFL":
        return list(NFL_AFC + NFL_NFC)
    if sport == "MLB":
        out = []
        for d in MLB_DIV.values():
            out.extend(d)
        return out
    raise ValueError(sport)


def conferences(sport):
    sport = str(sport).upper()
    if sport == "NBA":
        return {"East": NBA_EAST, "West": NBA_WEST}
    if sport == "NHL":
        return {"East": NHL_EAST, "West": NHL_WEST}
    if sport == "NFL":
        return {"AFC": NFL_AFC, "NFC": NFL_NFC}
    if sport == "MLB":
        al = MLB_DIV["AL East"] + MLB_DIV["AL Central"] + MLB_DIV["AL West"]
        nl = MLB_DIV["NL East"] + MLB_DIV["NL Central"] + MLB_DIV["NL West"]
        return {"AL": al, "NL": nl}
    raise ValueError(sport)


def divisions(sport):
    sport = str(sport).upper()
    return {"NBA": NBA_DIV, "NHL": NHL_DIV, "NFL": NFL_DIV, "MLB": MLB_DIV}[sport]


def _strength_from_ratings(sport, team, ratings, D=None):
    """Scalar team strength: higher is better. Uses bsim ratings when present."""
    sport = str(sport).upper()
    src = None
    if ratings and team in ratings:
        src = ratings[team]
    elif D and team in (D.get("teams") or {}):
        src = D["teams"][team]
    if src is None:
        return 0.0
    if isinstance(src, (int, float)):
        return float(src)
    if sport == "NBA":
        return float(src.get("off") or 0) - float(src.get("def") or 0)
    if sport == "NHL":
        # Shot share and shooting: sf * sh / sa
        return float(src.get("sf") or 1) * float(src.get("sh") or 0.1) / max(float(src.get("sa") or 1), 0.3)
    if sport == "NFL":
        if src.get("r_off") is not None:
            return float(src.get("r_off") or 0) - float(src.get("r_def") or 0)
        return float(src.get("pf") or 0) - float(src.get("pa") or 0)
    if sport == "MLB":
        return float(src.get("strength") or src.get("w") or 0)
    return float(src.get("rating") or 0)


def win_prob_home(sport, home, away, ratings=None, D=None, hfa=None):
    """P(home win) from rating gap. NFL/NBA/MLB: no ties. NHL: regulation+OT win."""
    sport = str(sport).upper()
    sh = _strength_from_ratings(sport, home, ratings, D)
    sa = _strength_from_ratings(sport, away, ratings, D)
    gap = sh - sa
    if sport == "NBA":
        hfa = 2.4 if hfa is None else hfa
        # Ratings are per-possession; scale to a ~12-point game sd.
        margin = gap * 99.0 + hfa
        return float(_norm_sf(0.0, margin, 12.0))
    if sport == "NFL":
        hfa = 1.6 if hfa is None else hfa
        return float(_norm_sf(0.0, gap + hfa, 13.5))
    if sport == "NHL":
        hfa = 0.12 if hfa is None else hfa
        # Strength near 0.10; a 0.02 gap is a solid favourite.
        return float(_norm_sf(0.0, (gap + hfa) * 18.0, 2.2))
    if sport == "MLB":
        hfa = 0.04 if hfa is None else hfa
        return float(min(0.75, max(0.25, 0.5 + gap + hfa)))
    return 0.5


def _norm_sf(x, mu, sd):
    z = (x - mu) / max(sd, 1e-6)
    # Survival of a standard normal via erf.
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _blank_standing():
    return {"w": 0, "l": 0, "t": 0, "otl": 0, "pts": 0, "gp": 0}


def normalize_standings(sport, standings, teams=None):
    sport = str(sport).upper()
    teams = list(teams or league_teams(sport))
    out = {}
    src = standings or {}
    for t in teams:
        row = dict(_blank_standing())
        got = src.get(t) or {}
        if isinstance(got, (tuple, list)) and len(got) >= 2:
            row["w"], row["l"] = int(got[0]), int(got[1])
            if len(got) > 2:
                row["otl"] = int(got[2])
        else:
            row["w"] = int(got.get("w") or got.get("wins") or 0)
            row["l"] = int(got.get("l") or got.get("losses") or 0)
            row["t"] = int(got.get("t") or got.get("ties") or 0)
            row["otl"] = int(got.get("otl") or got.get("ot") or 0)
            if got.get("pts") is not None:
                row["pts"] = int(got["pts"])
            if got.get("points") is not None:
                row["pts"] = int(got["points"])
        row["gp"] = int(got.get("gp") or (row["w"] + row["l"] + row["t"] + row["otl"]))
        if sport == "NHL" and not row["pts"]:
            row["pts"] = 2 * row["w"] + row["otl"]
        if sport == "NFL" and not row["pts"]:
            row["pts"] = row["w"]  # ranking uses wins; pts kept for output
        out[t] = row
    return out


def standings_from_log(sport, log):
    """Build W-L-(OTL) from a bsim log of (day, team, opp, pf, pa) home rows, or game dicts."""
    sport = str(sport).upper()
    teams = league_teams(sport)
    st = {t: _blank_standing() for t in teams}
    if not log:
        return st
    for row in log:
        if isinstance(row, dict):
            home, away = row.get("home"), row.get("away")
            hs, aws = row.get("home_score"), row.get("away_score")
            ot = bool(row.get("ot") or row.get("overtime"))
        elif isinstance(row, (tuple, list)) and len(row) >= 5:
            # bsim NBA/NHL logs store home games as (day, team, opp, pf, pa)
            _, home, away, hs, aws = row[:5]
            ot = False
        else:
            continue
        if home not in st or away not in st or hs is None or aws is None:
            continue
        hs, aws = float(hs), float(aws)
        st[home]["gp"] += 1
        st[away]["gp"] += 1
        if hs > aws:
            st[home]["w"] += 1
            if ot and sport == "NHL":
                st[away]["otl"] += 1
            else:
                st[away]["l"] += 1
        elif aws > hs:
            st[away]["w"] += 1
            if ot and sport == "NHL":
                st[home]["otl"] += 1
            else:
                st[home]["l"] += 1
        else:
            st[home]["t"] += 1
            st[away]["t"] += 1
    if sport == "NHL":
        for t in st:
            st[t]["pts"] = 2 * st[t]["w"] + st[t]["otl"]
    return st


def remaining_from_schedule(schedule, played_ids=None):
    """Upcoming games as {home, away} from bsim D['games'] or a full schedule list."""
    played_ids = set(played_ids or [])
    out = []
    for g in schedule or []:
        if g.get("id") in played_ids:
            continue
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, ""):
            continue
        if g.get("home") and g.get("away"):
            out.append({"home": g["home"], "away": g["away"], "id": g.get("id")})
    return out


def _rank_keys(sport, wins, losses, otl, pts, strength):
    """Higher is better. Tiny strength term breaks ties without changing a real gap."""
    sport = str(sport).upper()
    if sport == "NHL":
        return pts * 1000.0 + wins * 10.0 + strength
    if sport == "NFL":
        gp = np.maximum(wins + losses, 1)
        return (wins + 0.5 * 0) / gp * 1000.0 + wins * 10.0 + strength
    return wins * 1000.0 - losses + strength


def _conference_seeds(sport, teams_idx, rank, n_playoff_conf):
    """Boolean mask (n, n_teams_in_conf) of playoff teams. NFL uses division winners."""
    return rank < n_playoff_conf  # filled by caller with conference ranks


def simulate(sport, standings, remaining, ratings=None, D=None, n=None, seed=7,
             win_totals=None):
    """10k rest-of-season trials.

    standings: {team: {w, l, otl?, pts?}}
    remaining: [{home, away}, ...]
    ratings: optional {team: strength or bsim team dict}; else D['teams']
    """
    sport = str(sport).upper()
    if sport not in SPORTS:
        raise ValueError(f"no futures simulator for {sport}")
    n = FIRST_RUNS if n is None else int(n)
    teams = league_teams(sport)
    # Include any extra clubs that appear on the schedule (relocations / aliases).
    extra = []
    for g in remaining or []:
        for side in (g.get("home"), g.get("away")):
            if side and side not in teams and side not in extra:
                extra.append(side)
    teams = teams + extra
    idx = {t: i for i, t in enumerate(teams)}
    T = len(teams)
    st = normalize_standings(sport, standings, teams)
    w0 = np.array([st[t]["w"] for t in teams], dtype=np.int16)
    l0 = np.array([st[t]["l"] for t in teams], dtype=np.int16)
    otl0 = np.array([st[t]["otl"] for t in teams], dtype=np.int16)
    pts0 = np.array([st[t]["pts"] for t in teams], dtype=np.int16)
    strength = np.array([_strength_from_ratings(sport, t, ratings, D) for t in teams], dtype=float)

    games = [(idx[g["home"]], idx[g["away"]]) for g in (remaining or [])
             if g.get("home") in idx and g.get("away") in idx]
    G = len(games)
    rng = np.random.default_rng(seed if seed is not None else game_seed("FUT", sport, n))

    wins = np.broadcast_to(w0, (n, T)).astype(np.int16).copy()
    losses = np.broadcast_to(l0, (n, T)).astype(np.int16).copy()
    otl = np.broadcast_to(otl0, (n, T)).astype(np.int16).copy()
    pts = np.broadcast_to(pts0, (n, T)).astype(np.int16).copy()

    if G:
        p_home = np.array([win_prob_home(sport, teams[h], teams[a], ratings, D) for h, a in games])
        draws = rng.random((n, G))
        home_win = draws < p_home[None, :]
        # NHL: a share of losses are overtime losses (1 point).
        ot_loss = None
        if sport == "NHL":
            ot_loss = rng.random((n, G)) < 0.23
        for j, (h, a) in enumerate(games):
            hw = home_win[:, j]
            wins[:, h] += hw
            wins[:, a] += ~hw
            losses[:, h] += ~hw
            losses[:, a] += hw
            if sport == "NHL":
                # Loser gets an OTL ~23% of the time.
                home_otl = (~hw) & ot_loss[:, j]
                away_otl = hw & ot_loss[:, j]
                otl[:, h] += home_otl
                otl[:, a] += away_otl
                # Convert those losses to OTL (already counted as losses above; standings
                # typically list L as regulation losses. Keep L as all non-wins, OTL subset.
                pts[:, h] += np.where(hw, 2, np.where(home_otl, 1, 0))
                pts[:, a] += np.where(~hw, 2, np.where(away_otl, 1, 0))

    rank_val = _rank_keys(sport, wins.astype(float), losses.astype(float),
                          otl.astype(float), pts.astype(float), strength[None, :])

    playoff = np.zeros((n, T), dtype=bool)
    seed_no = np.zeros((n, T), dtype=np.int16)
    div_win = np.zeros((n, T), dtype=bool)
    conf_map = conferences(sport)
    div_map = divisions(sport)

    if sport == "NFL":
        for conf_name, conf_teams in conf_map.items():
            conf_idx = [idx[t] for t in conf_teams if t in idx]
            winners = []
            for dname, dteams in div_map.items():
                if not dname.startswith(conf_name):
                    continue
                di = [idx[t] for t in dteams if t in idx]
                if not di:
                    continue
                sub = rank_val[:, di]
                best = np.argmax(sub, axis=1)
                for r in range(n):
                    div_win[r, di[best[r]]] = True
                winners.append((di, best))
            # 4 division winners + 3 wildcards
            for r in range(n):
                dw = [t for t in conf_idx if div_win[r, t]]
                rest = [t for t in conf_idx if t not in dw]
                dw_sorted = sorted(dw, key=lambda t: -rank_val[r, t])
                wc = sorted(rest, key=lambda t: -rank_val[r, t])[:3]
                seeded = dw_sorted + wc
                for s, t in enumerate(seeded, start=1):
                    playoff[r, t] = True
                    seed_no[r, t] = s
    elif sport in ("NBA", "NHL"):
        n_conf = 8
        for conf_teams in conf_map.values():
            ci = [idx[t] for t in conf_teams if t in idx]
            sub = rank_val[:, ci]
            order = np.argsort(-sub, axis=1)
            for r in range(n):
                for s in range(min(n_conf, len(ci))):
                    t = ci[order[r, s]]
                    playoff[r, t] = True
                    seed_no[r, t] = s + 1
        # Division winner flags
        for dteams in div_map.values():
            di = [idx[t] for t in dteams if t in idx]
            if not di:
                continue
            best = np.argmax(rank_val[:, di], axis=1)
            for r in range(n):
                div_win[r, di[best[r]]] = True
    else:  # MLB: 3 division winners + 3 wildcards per league
        for conf_teams in conf_map.values():
            conf_idx = [idx[t] for t in conf_teams if t in idx]
            for dname, dteams in div_map.items():
                di = [idx[t] for t in dteams if t in idx]
                if not di:
                    continue
                # only this league's divisions
                if di[0] not in conf_idx:
                    continue
                best = np.argmax(rank_val[:, di], axis=1)
                for r in range(n):
                    div_win[r, di[best[r]]] = True
            for r in range(n):
                dw = [t for t in conf_idx if div_win[r, t]]
                rest = [t for t in conf_idx if t not in dw]
                dw_sorted = sorted(dw, key=lambda t: -rank_val[r, t])
                wc = sorted(rest, key=lambda t: -rank_val[r, t])[:3]
                seeded = dw_sorted + wc
                for s, t in enumerate(seeded, start=1):
                    playoff[r, t] = True
                    seed_no[r, t] = s

    # Mathematical clinch / elimination from remaining games (independent of MC noise).
    rem_gp = np.zeros(T, dtype=int)
    for h, a in games:
        rem_gp[h] += 1
        rem_gp[a] += 1
    clinched, eliminated = _clinch_elim(sport, teams, st, rem_gp, conf_map, div_map)

    title = _simulate_titles(sport, n, teams, idx, playoff, seed_no, rank_val, ratings, D, rng)

    out_teams = {}
    final_wins = wins.astype(float)
    final_pts = pts.astype(float) if sport == "NHL" else final_wins
    for i, t in enumerate(teams):
        wdist = final_wins[:, i]
        pdist = final_pts[:, i]
        play_p = 1.0 if clinched[i] else 0.0 if eliminated[i] else float(playoff[:, i].mean())
        title_p = float(title[:, i].mean())
        if eliminated[i]:
            title_p = 0.0
        seeds = {}
        for s in range(1, 9):
            seeds[s] = float(np.mean(seed_no[:, i] == s))
        row = {
            "wins": _dist(wdist),
            "points": _dist(pdist),
            "playoff": play_p,
            "division": float(div_win[:, i].mean()) if not eliminated[i] else 0.0,
            "seed": seeds,
            "title": title_p,
            "clinched": bool(clinched[i]),
            "eliminated": bool(eliminated[i]),
            "remaining_games": int(rem_gp[i]),
        }
        if win_totals and t in win_totals:
            line = float(win_totals[t]["line"] if isinstance(win_totals[t], dict) else win_totals[t])
            p_over = float(np.mean(wdist > line))
            priced = fair_odds(p_over if 0 < p_over < 1 else (0.99 if p_over >= 1 else 0.01))
            row["win_total"] = {
                "line": line, "p_over": p_over, "p_under": 1.0 - p_over,
                "fair_american": priced["american"], "fair_decimal": priced["decimal"],
                "fair_kalshi_cents": priced["kalshi_cents"],
            }
            ask = win_totals[t].get("kalshi_ask") if isinstance(win_totals[t], dict) else None
            if ask is not None:
                row["win_total"]["kalshi"] = kalshi_edge(p_over, ask)
        out_teams[t] = row

    playoff_sum = float(sum(out_teams[t]["playoff"] for t in teams if t in league_teams(sport)))
    title_sum = float(sum(out_teams[t]["title"] for t in teams))
    return {
        "sport": sport, "n": n, "seed": seed, "teams": out_teams,
        "playoff_spots": PLAYOFF_SPOTS[sport],
        "playoff_sum": playoff_sum,
        "title_sum": title_sum,
        "n_remaining": G,
    }


def _dist(arr):
    a = np.asarray(arr, dtype=float)
    return {
        "mean": float(a.mean()),
        "p10": float(np.quantile(a, 0.10)),
        "p50": float(np.quantile(a, 0.50)),
        "p90": float(np.quantile(a, 0.90)),
    }


def _clinch_elim(sport, teams, st, rem_gp, conf_map, div_map):
    """Simple magic-number clinch / elimination on current wins (NHL: points)."""
    T = len(teams)
    idx = {t: i for i, t in enumerate(teams)}
    clinched = np.zeros(T, dtype=bool)
    eliminated = np.zeros(T, dtype=bool)
    sport = str(sport).upper()

    def metric(t):
        row = st[t]
        if sport == "NHL":
            return 2 * row["w"] + row["otl"]
        return row["w"] + 0.5 * row["t"]

    def max_metric(t):
        add = rem_gp[idx[t]] * (2 if sport == "NHL" else 1)
        return metric(t) + add

    n_conf = 7 if sport in ("NFL",) else 6 if sport == "MLB" else 8
    for conf_teams in conf_map.values():
        members = [t for t in conf_teams if t in idx]
        for t in members:
            # Eliminated if even maxing out, at least n_conf other teams already have
            # more wins than t can reach.
            ceiling = max_metric(t)
            locked_above = sum(1 for o in members if o != t and metric(o) > ceiling)
            if locked_above >= n_conf:
                eliminated[idx[t]] = True
            # Clinched if at most n_conf-1 other teams can still catch t's current total.
            floor = metric(t)
            can_catch = sum(1 for o in members if o != t and max_metric(o) >= floor)
            if can_catch < n_conf:
                clinched[idx[t]] = True
        _ = div_map
    return clinched, eliminated


def _simulate_titles(sport, n, teams, idx, playoff, seed_no, rank_val, ratings, D, rng):
    """Bracket from the seeded playoff field. Higher seed hosts game 1."""
    T = len(teams)
    title = np.zeros((n, T), dtype=bool)
    p_home = np.full((T, T), 0.5)
    for i, hi in enumerate(teams):
        for j, aj in enumerate(teams):
            if i != j:
                p_home[i, j] = win_prob_home(sport, hi, aj, ratings, D)

    def series_one(a, b, best_of):
        a, b = int(a), int(b)
        if a < 0:
            return b
        if b < 0:
            return a
        need = best_of // 2 + 1
        wa = wb = gme = 0
        while wa < need and wb < need:
            if gme % 2 == 0:
                a_wins = rng.random() < p_home[a, b]
            else:
                a_wins = rng.random() >= p_home[b, a]
            wa += int(a_wins)
            wb += int(not a_wins)
            gme += 1
        return a if wa >= need else b

    conf_champs = []
    n_seeds = 7 if sport == "NFL" else 6 if sport == "MLB" else 8
    for conf_teams in conferences(sport).values():
        seed_team = np.full((n, n_seeds + 1), -1, dtype=np.int16)
        for tname in conf_teams:
            if tname not in idx:
                continue
            ti = idx[tname]
            for s in range(1, n_seeds + 1):
                seed_team[:, s] = np.where(seed_no[:, ti] == s, ti, seed_team[:, s])
        champ = np.full(n, -1, dtype=np.int16)
        for r in range(n):
            seeds = {k: int(seed_team[r, k]) for k in range(1, n_seeds + 1)}
            champ[r] = _conference_champ(sport, seeds, series_one)
        conf_champs.append(champ)

    if len(conf_champs) != 2:
        return title
    a, b = conf_champs
    best_of = 1 if sport == "NFL" else 7
    for r in range(n):
        if a[r] < 0 and b[r] < 0:
            continue
        if a[r] < 0 or b[r] < 0:
            title[r, a[r] if a[r] >= 0 else b[r]] = True
            continue
        home, away = (int(a[r]), int(b[r])) if rank_val[r, a[r]] >= rank_val[r, b[r]] else (int(b[r]), int(a[r]))
        title[r, series_one(home, away, best_of)] = True
    _ = playoff
    return title


def _conference_champ(sport, s, series_one):
    """s maps seed number -> team index (-1 if missing)."""
    sport = str(sport).upper()
    if sport == "NFL":
        if s.get(1, -1) < 0:
            return -1
        q = [
            series_one(s.get(2, -1), s.get(7, -1), 1),
            series_one(s.get(3, -1), s.get(6, -1), 1),
            series_one(s.get(4, -1), s.get(5, -1), 1),
        ]
        seed_of = {s[k]: k for k in s if s[k] >= 0}
        alive = [(1, s[1])] + [(seed_of.get(w, 9), w) for w in q if w >= 0]
        alive.sort()
        if len(alive) == 1:
            return alive[0][1]
        if len(alive) == 2:
            return series_one(alive[0][1], alive[1][1], 1)
        if len(alive) == 3:
            w = series_one(alive[1][1], alive[2][1], 1)
            return series_one(alive[0][1], w, 1)
        w1 = series_one(alive[0][1], alive[3][1], 1)
        w2 = series_one(alive[1][1], alive[2][1], 1)
        return series_one(w1, w2, 1)
    if sport == "MLB":
        if s.get(1, -1) < 0:
            return -1
        w36 = series_one(s.get(3, -1), s.get(6, -1), 3)
        w45 = series_one(s.get(4, -1), s.get(5, -1), 3)
        w1 = series_one(s.get(1, -1), w45, 5)
        w2 = series_one(s.get(2, -1), w36, 5)
        return series_one(w1, w2, 7)
    if s.get(1, -1) < 0:
        return -1
    w18 = series_one(s.get(1, -1), s.get(8, -1), 7)
    w45 = series_one(s.get(4, -1), s.get(5, -1), 7)
    w36 = series_one(s.get(3, -1), s.get(6, -1), 7)
    w27 = series_one(s.get(2, -1), s.get(7, -1), 7)
    return series_one(series_one(w18, w45, 7), series_one(w27, w36, 7), 7)


def price_win_total(result, team, line, side="Over", kalshi_ask=None):
    """Price a win-total from a prior `simulate(..., win_totals=)` call."""
    row = result["teams"][team]
    block = row.get("win_total")
    if not block or abs(block["line"] - float(line)) >= 1e-9:
        raise ValueError("simulate(..., win_totals={team: line}) first so the trial counts exist")
    p_over = block["p_over"]
    side_l = str(side).lower()
    p = p_over if side_l in ("over", "o", "yes") else 1.0 - p_over
    odds = fair_odds(p if 0 < p < 1 else (0.99 if p >= 1 else 0.01))
    if p <= 0:
        odds = {"american": None, "decimal": None, "kalshi_cents": 0}
    elif p >= 1:
        odds = {"american": None, "decimal": 1.0, "kalshi_cents": 100}
    out = {"team": team, "line": float(line), "side": side, "prob": p,
           "fair_american": odds["american"], "fair_decimal": odds["decimal"],
           "fair_kalshi_cents": odds["kalshi_cents"]}
    if kalshi_ask is not None:
        out["kalshi"] = kalshi_edge(p, kalshi_ask)
    return out

