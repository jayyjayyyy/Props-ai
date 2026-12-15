"""Fit and test the negative-binomial shape for NHL and NFL count props (see SIM_REVIEW.md, Dec 2026).

Needs public box scores in a folder (default ./data):
  NHL: sportsdataverse nhl_player_boxscores player_box_YEAR.csv  saved as nhl_YEAR.csv
  NFL: nflverse stats_player stats_player_week_YEAR.csv
Run: python3 -I scripts/nb_shape_fit.py [folder]
The shape is picked on the older seasons and scored on the newest one against a plain Poisson
(and, for NHL points, against the normal curve the app used before)."""
import csv
import math
import sys

DL = sys.argv[1] if len(sys.argv) > 1 else "data"
GRID = [0.5, 0.75, 1.0, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30, 50]


def pois_cdf(k, lam):
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    t = math.exp(-lam)
    s = 0.0
    for i in range(k + 1):
        if i:
            t *= lam / i
        s += t
    return min(s, 1.0)


def nb_cdf(k, mu, phi):
    if k < 0:
        return 0.0
    if phi <= 1e-9 or mu <= 0:
        return pois_cdf(k, mu)
    r = 1 / phi
    q = mu / (r + mu)
    t = (1 - q) ** r
    s = t
    for x in range(k):
        t *= (x + r) / (x + 1) * q
        s += t
    return min(s, 1.0)


def ncdf(x, m, sd):
    return 0.5 * (1 + math.erf((x - m) / (sd * math.sqrt(2))))


def wstats(vals):
    w = [0.9 ** i for i in range(len(vals))]
    mu = sum(a * b for a, b in zip(w, vals)) / sum(w)
    var = sum(a * (v - mu) ** 2 for a, v in zip(w, vals)) / sum(w)
    return mu, var


def cases(games_by_player, col, min_mu, min_prev=8):
    """(previous 20 values newest first, line, outcome) for lines below, at and above the average."""
    out = []
    for g in games_by_player.values():
        for i in range(min_prev, len(g)):
            prev = [g[j][col] for j in range(i - 1, max(-1, i - 21), -1)]
            mu, var = wstats(prev)
            if mu < min_mu:
                continue
            base = math.floor(mu)
            step = max(1, round(mu * 0.5))
            for tag, line in (("low", base - step + 0.5), ("mid", base + 0.5), ("high", base + step + 0.5)):
                if line < 0.5:
                    continue
                out.append((tag, prev, line, 1.0 if g[i][col] > line else 0.0))
    return out


def brier(cs, how):
    by = {}
    for tag, prev, line, y in cs:
        p = how(prev, line)
        a = by.setdefault(tag, [0.0, 0])
        a[0] += (p - y) ** 2
        a[1] += 1
    tot = sum(a[0] for a in by.values()) / max(1, sum(a[1] for a in by.values()))
    return tot, {t: a[0] / a[1] for t, a in by.items()}, sum(a[1] for a in by.values())


def p_pois(prev, line):
    mu, _ = wstats(prev)
    return 1 - pois_cdf(int(math.floor(line)), mu)


def p_nb(k):
    def f(prev, line):
        mu, _ = wstats(prev)
        return 1 - nb_cdf(int(math.floor(line)), mu, 1 / k)
    return f


def p_normal(prev, line):
    mu, var = wstats(prev)
    return 1 - ncdf(line, mu, max(math.sqrt(var), 1.0))


def load_nhl(year):
    by = {}
    with open(f"{DL}/nhl_{year}.csv") as f:
        for r in csv.DictReader(f):
            if r.get("toi") in (None, "", "0:00") or r.get("position") == "G":
                continue
            if not str(r.get("game_id", "")).startswith(str(int(year) - 1) + "02"):
                continue  # regular season only
            row = {}
            for c in ("goals", "assists", "points", "shots_on_goal", "blocked_shots"):
                try:
                    row[c] = float(r[c] or 0)
                except ValueError:
                    row[c] = 0.0
            row["d"] = r["game_date"]
            by.setdefault(r["player_id"], []).append(row)
    for g in by.values():
        g.sort(key=lambda x: x["d"])
    return by


def load_nfl(year):
    by = {}
    with open(f"{DL}/stats_player_week_{year}.csv") as f:
        for r in csv.DictReader(f):
            if r["season_type"] != "REG":
                continue
            row = {}
            for c in ("receptions", "passing_tds", "passing_interceptions", "carries", "attempts"):
                try:
                    row[c] = float(r.get(c) or 0)
                except ValueError:
                    row[c] = 0.0
            row["tds"] = sum(float(r.get(c) or 0) for c in ("rushing_tds", "receiving_tds"))
            row["d"] = int(r["week"])
            by.setdefault(r["player_id"], []).append(row)
    for g in by.values():
        g.sort(key=lambda x: x["d"])
    return by


def run(name, train_sets, test, cols):
    print(f"== {name}")
    for market, (col, min_mu, extra) in cols.items():
        tr = [c for s in train_sets for c in cases(s, col, min_mu, 6)]
        te = cases(test, col, min_mu, 6)
        if len(tr) < 500 or len(te) < 200:
            print(f"{market}: too few games ({len(tr)} / {len(te)})")
            continue
        best = min(GRID, key=lambda k: brier(tr, p_nb(k))[0])
        b_p, t_p, n = brier(te, p_pois)
        b_n, t_n, _ = brier(te, p_nb(best))
        line = f"{market:15s} shape={best:<5} test n={n:6d}  poisson={b_p:.4f}  nb={b_n:.4f}"
        line += "  by line: " + " ".join(f"{t}:{t_p[t]:.4f}->{t_n[t]:.4f}" for t in ("low", "mid", "high") if t in t_p)
        if extra:
            line += f"  normal={brier(te, p_normal)[0]:.4f}"
        print(line)


if __name__ == "__main__":
    run("NHL (shape on 2023-24 and 2024-25, scored on 2025-26)", [load_nhl(2024), load_nhl(2025)], load_nhl(2026),
        {"Shots on Goal": ("shots_on_goal", 0.6, False), "Points": ("points", 0.3, True),
         "Goals": ("goals", 0.15, False), "Assists": ("assists", 0.2, False),
         "Blocked Shots": ("blocked_shots", 0.6, False)})
    run("NFL (shape on 2024, scored on 2025)", [load_nfl(2024)], load_nfl(2025),
        {"Receptions": ("receptions", 1.0, False), "Pass TDs": ("passing_tds", 0.6, False),
         "Interceptions": ("passing_interceptions", 0.3, False), "Rush Attempts": ("carries", 3.0, False),
         "Anytime TD": ("tds", 0.2, False)})
