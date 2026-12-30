"""Does Statcast make the MLB sim's props better? A backtest only: the app never imports this.

    python scripts/statcast_trial.py CACHE_DIR [--runs 2000] [--out report.md]

Needs `pip install -r scripts/statcast_requirements.txt` and access to baseballsavant.mlb.com, so
it runs in GitHub Actions (.github/workflows/statcast-trial.yml).

The sim (bsim/mlb.py) builds players from box-score lines. This feeds it the same lines with luck
taken out, and changes nothing else:
  contact  hits by type are blended with what each batted ball's exit speed and launch angle
           usually become
  strikeouts  are blended with what the player's swinging strikes, called strikes and fouls
           usually become
Lineups, starters and results come from the same Statcast files, so no player ids are matched.

THE RULE, written before any of this data was downloaded:
  1. The "usually become" tables are fitted on 2024 only.
  2. The two blend weights are picked on 2025 from WEIGHTS (0 = box score as now).
  3. 2026 is scored once with those weights. Statcast passes only if the average Brier gain over
     Hits, Total Bases and starter Strikeouts has a 95% range above 0 (resampling whole games) and
     no one of the three is clearly worse.
A pass is a reason to try it on live 2027 games next to the current sim, not to switch it on: this
compares the sim with results, not with closing prices. The sim's own settings were tuned on 2025
and 2026 box scores, which leans slightly in the current sim's favour.
"""
import argparse
import os
import sys
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import mlb  # noqa: E402

FIT, TUNE, FINAL = 2024, 2025, 2026
SPAN = {2024: ("03-28", "09-30"), 2025: ("03-27", "09-28"), 2026: ("03-25", "09-28")}
START = {2025: date(2025, 3, 27), 2026: date(2026, 3, 25)}
SCORE_FROM = {2025: date(2025, 5, 1), 2026: date(2026, 5, 1)}   # players need some of this season first
WEIGHTS = (0.0, 0.3, 0.6, 1.0)
MARKETS = ("Hits", "Total Bases", "Strikeouts")
COLS = ["game_pk", "game_date", "game_type", "at_bat_number", "pitch_number", "inning_topbot", "home_team",
        "away_team", "batter", "pitcher", "stand", "p_throws", "events", "description", "type",
        "launch_speed", "launch_angle"]
HITS = {"single": "1B", "double": "2B", "triple": "3B", "home_run": "HR"}
STRIKEOUT = {"strikeout", "strikeout_double_play"}
WALK = {"walk", "intent_walk"}
# Rows with an event that is not the end of a plate appearance.
NOT_PA = ("caught_stealing", "pickoff", "stolen_base", "wild_pitch", "passed_ball", "game_advisory",
          "truncated_pa", "runner_double_play", "other_advance", "ejection")
WHIFF = {"swinging_strike", "swinging_strike_blocked", "foul_tip", "missed_bunt"}
CALLED = {"called_strike"}
FOUL = {"foul", "foul_bunt", "foul_pitchout"}
PARK = {"AZ": "ARI", "ARI": "ARI", "ATH": "ATH", "OAK": "OAK", "ATL": "ATL", "BAL": "BAL", "BOS": "BOS", "CHC": "CHN",
        "CWS": "CHA", "CIN": "CIN", "CLE": "CLE", "COL": "COL", "DET": "DET", "HOU": "HOU", "KC": "KCA",
        "LAA": "ANA", "LAD": "LAN", "MIA": "MIA", "MIL": "MIL", "MIN": "MIN", "NYM": "NYN", "NYY": "NYA",
        "PHI": "PHI", "PIT": "PIT", "SD": "SDN", "SEA": "SEA", "SF": "SFN", "STL": "SLN", "TB": "TBA",
        "TEX": "TEX", "TOR": "TOR", "WSH": "WAS"}


# ---------------------------------------------------------------- data

def season(year, cache):
    """One regular season of pitches, only the columns used here. Kept in cache, never committed."""
    import pandas as pd
    path = os.path.join(cache, f"statcast_{year}.parquet")
    if os.path.exists(path):
        return pd.read_parquet(path)
    from pybaseball import statcast
    a, b = (date.fromisoformat(f"{year}-{x}") for x in SPAN[year])
    parts = []
    while a <= b:
        z = min(b, a + timedelta(days=13))
        df = statcast(a.isoformat(), z.isoformat(), verbose=False)
        if df is None or not len(df):
            raise SystemExit(f"Baseball Savant returned nothing for {a} to {z}")
        parts.append(df[COLS])
        print(year, a, z, len(df), flush=True)
        a = z + timedelta(days=1)
    df = pd.concat(parts, ignore_index=True)
    df = df[df["game_type"] == "R"].drop_duplicates(["game_pk", "at_bat_number", "pitch_number"])
    df["game_date"] = pd.to_datetime(df["game_date"])
    for c in ("launch_speed", "launch_angle"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    df = df.sort_values(["game_date", "game_pk", "at_bat_number", "pitch_number"]).reset_index(drop=True)
    games = df["game_pk"].nunique()
    if games < 2300:
        raise SystemExit(f"{year}: only {games} games came back, expected about 2,430")
    os.makedirs(cache, exist_ok=True)
    df.to_parquet(path)
    return df


def _bin(speed, angle):
    return (int(np.clip((speed - 40) // 4, 0, 19)), int(np.clip((angle + 60) // 6, 0, 24)))


def games_from(df):
    """{game id: {day, home, away, order, sp, bat, pit}} with raw counts per player.

    bat/pit lines hold PA, SO, BB, HBP, 1B, 2B, 3B, HR, pitch counts (whiff, called, foul, pitches)
    and "bip": [(bin or None, result)] for each ball in play."""
    out = {}
    new = lambda: {**{k: 0 for k in ("PA", "SO", "BB", "HBP", "1B", "2B", "3B", "HR", "whiff", "called", "foul", "pitches")}, "bip": []}
    cols = [df[c].tolist() for c in ("game_pk", "game_date", "inning_topbot", "home_team", "away_team", "batter",
                                     "pitcher", "stand", "p_throws", "events", "description", "type",
                                     "launch_speed", "launch_angle")]
    for pk, day, tb, home, away, b, p, stand, throws, ev, desc, typ, ls, la in zip(*cols):
        g = out.get(pk)
        if g is None:
            g = out[pk] = {"id": str(pk), "day": day.date(), "home": home, "away": away, "order": {home: [], away: []},
                           "sp": {}, "bat": {}, "pit": {}, "stand": [], "throws": {}}
        hit_t, field_t = (away, home) if str(tb).startswith("Top") else (home, away)
        b, p = str(int(b)), str(int(p))
        g["sp"].setdefault(field_t, p)
        if b not in g["order"][hit_t]:
            g["order"][hit_t].append(b)
        g["stand"].append((b, stand))
        g["throws"][p] = throws
        bl = g["bat"].setdefault(b, {**new(), "t": hit_t})
        pl = g["pit"].setdefault(p, {**new(), "t": field_t})
        kind = "whiff" if desc in WHIFF else "called" if desc in CALLED else "foul" if desc in FOUL else None
        ev = ev if isinstance(ev, str) and ev else None
        for ln in (bl, pl):
            ln["pitches"] += 1
            if kind:
                ln[kind] += 1
        if ev is None or ev.startswith(NOT_PA):
            continue
        res = HITS.get(ev) or ("SO" if ev in STRIKEOUT else "BB" if ev in WALK else "HBP" if ev == "hit_by_pitch" else "OUT")
        for ln in (bl, pl):
            ln["PA"] += 1
            if res != "OUT":
                ln[res] += 1
            if typ == "X":
                ln["bip"].append((_bin(ls, la) if ls == ls and la == la else None, res))
    return out


def fit(games):
    """The 2024 tables: what each kind of batted ball becomes, and strikeouts from pitch results."""
    kinds = ("1B", "2B", "3B", "HR")
    n, c = np.zeros((20, 25)), np.zeros((20, 25, 4))
    tot = {"bat": defaultdict(lambda: np.zeros(5)), "pit": defaultdict(lambda: np.zeros(5))}
    for g in games.values():
        for ln in g["bat"].values():
            for bn, res in ln["bip"]:
                if bn is not None:
                    n[bn] += 1
                    if res in kinds:
                        c[bn][kinds.index(res)] += 1
        for who in tot:
            for pid, ln in g[who].items():
                tot[who][pid] += [ln["PA"], ln["SO"], ln["whiff"], ln["called"], ln["foul"]]
    base = c.sum((0, 1)) / n.sum()
    table = (c + 5 * base) / (n[..., None] + 5)
    k = {}
    for who, rows in tot.items():
        x = np.array([v for v in rows.values() if v[0] >= 100])
        w = np.sqrt(x[:, 0])
        A = np.column_stack([np.ones(len(x)), x[:, 2:] / x[:, :1]])     # per plate appearance
        k[who] = np.linalg.lstsq(A * w[:, None], x[:, 1] / x[:, 0] * w, rcond=None)[0]
    return {"contact": table, "k": k}


def line(ln, who, tables, w_contact, w_k):
    """A box-score line for bsim.mlb.build, blended with the expected one."""
    kinds = ("1B", "2B", "3B", "HR")
    hits = np.array([ln[x] for x in kinds], float)
    if w_contact:
        exp = np.zeros(4)
        for bn, res in ln["bip"]:
            if bn is not None:
                exp += tables["contact"][bn]
            elif res in kinds:                       # not tracked: keep what happened
                exp[kinds.index(res)] += 1
        hits = (1 - w_contact) * hits + w_contact * exp
    so = float(ln["SO"])
    if w_k:
        a = tables["k"][who]
        so = (1 - w_k) * so + w_k * float(a[0] * ln["PA"] + a[1] * ln["whiff"] + a[2] * ln["called"] + a[3] * ln["foul"])
        so = max(0.0, so)
    return {"PA": ln["PA"], "TBF": ln["PA"], "SO": so, "BB": ln["BB"], "HBP": ln["HBP"], "H": float(hits.sum()),
            "2B": hits[1], "3B": hits[2], "HR": hits[3]}


def logs(games, tables, w_contact, w_k):
    bat, pit = defaultdict(list), defaultdict(list)
    for g in games.values():
        for pid, ln in g["bat"].items():
            if ln["PA"]:
                bat[pid].append((g["day"], ln["t"], line(ln, "bat", tables, w_contact, w_k)))
        for pid, ln in g["pit"].items():
            if ln["PA"]:
                pit[pid].append((g["day"], ln["t"], {**line(ln, "pit", tables, w_contact, w_k),
                                                     "GS": int(g["sp"].get(ln["t"]) == pid)}))
    return dict(bat), dict(pit)


def hands(games):
    seen, throws = defaultdict(set), {}
    for g in games.values():
        for b, s in g["stand"]:
            seen[b].add(s)
        throws.update(g["throws"])
    return {i: ("B" if len(seen.get(i, ())) > 1 else next(iter(seen.get(i) or {"R"})), throws.get(i, "R"))
            for i in set(seen) | set(throws)}


# ---------------------------------------------------------------- scoring

_G = {}


def _init(games, H, todays, L):
    _G.update(games=games, hands=H, todays=todays, logs=L)


def _day(job):
    """One date: every arm plays the same games with the same random numbers."""
    day, season_start, arms, runs = job
    rows = []
    built = {a: mlb.build(*_G["logs"][a], _G["hands"], day, season_start) for a in arms}
    for pk in _G["todays"][day]:
        g = _G["games"][pk]
        if any(len(o) < 9 for o in g["order"].values()) or len(g["sp"]) < 2:
            continue
        spec = {"home": g["home"], "away": g["away"], "park": PARK.get(g["home"], g["home"]), "sp": g["sp"],
                "lineups": {t: o[:9] for t, o in g["order"].items()}}
        R = {a: mlb.simulate(built[a], spec, n=runs, seed=zlib.crc32(g["id"].encode())) for a in arms}
        first = R[arms[0]]
        for k in (0, 1):
            for j, p in enumerate(first["sides"][k]["act"]):
                a = g["bat"].get(p["id"])
                if not a or not a["PA"]:
                    continue
                h = a["1B"] + a["2B"] + a["3B"] + a["HR"]
                tb = h + a["2B"] + 2 * a["3B"] + 3 * a["HR"]
                for mk, st, ln, y in (("Hits", "H", .5, h), ("Hits", "H", 1.5, h), ("Total Bases", "TB", 1.5, tb),
                                      ("Home Runs", "HR", .5, a["HR"])):
                    ps = [float((R[x]["sides"][k]["stats"][j][st] > ln).mean()) for x in arms]
                    rows.append((pk, mk, float(y > ln), ps))
            sp = first["sides"][k]["goalie"]["id"]
            a = g["pit"].get(sp)
            if a and a["PA"]:
                mid = np.floor(first["sides"][k]["gStats"]["K"].mean()) + .5     # the current sim sets the line
                for ln in (mid - 1, mid, mid + 1):
                    if ln > 0:
                        ps = [float((R[x]["sides"][k]["gStats"]["K"] > ln).mean()) for x in arms]
                        rows.append((pk, "Strikeouts", float(a["SO"] > ln), ps))
    return rows


def play(games, tables, H, year, arms, runs, step=1, workers=None):
    todays = defaultdict(list)
    for pk, g in games.items():
        if g["day"].year == year and g["day"] >= SCORE_FROM[year]:
            todays[g["day"]].append(pk)
    L = {a: logs(games, tables, *a) for a in arms}
    jobs = [(d, START[year], arms, runs) for d in sorted(todays)[::step]]
    with ProcessPoolExecutor(workers or os.cpu_count(), initializer=_init, initargs=(games, H, dict(todays), L)) as ex:
        return [r for day in ex.map(_day, jobs) for r in day]


def brier(rows, market, i):
    x = [(r[3][i] - r[2]) ** 2 for r in rows if r[1] == market]
    return float(np.mean(x)) if x else float("nan")


def gain(rows, markets, i, boots=4000):
    """Brier gain of arm i over arm 0 (positive = better), markets weighted equally, 95% range from
    resampling whole games."""
    ids = sorted({r[0] for r in rows})
    at = {g: n for n, g in enumerate(ids)}
    S, N = np.zeros((len(markets), len(ids))), np.zeros((len(markets), len(ids)))
    for pk, mk, y, ps in rows:
        if mk in markets:
            m = markets.index(mk)
            S[m, at[pk]] += (ps[0] - y) ** 2 - (ps[i] - y) ** 2
            N[m, at[pk]] += 1
    est = float((S.sum(1) / N.sum(1)).mean())
    rng = np.random.default_rng(7)
    bs = []
    for _ in range(boots):
        w = np.bincount(rng.integers(0, len(ids), len(ids)), minlength=len(ids))
        bs.append(((S @ w) / (N @ w)).mean())
    lo, hi = np.percentile(bs, [2.5, 97.5])
    return est, float(lo), float(hi)


def verdict(pooled, singles):
    """The rule's third step: pooled range above 0, and no market clearly worse."""
    return pooled[1] > 0 and not any(hi < 0 for _, _, hi in singles)


def pick(rows, arms):
    """Contact weight by Hits + Total Bases, strikeout weight by Strikeouts (ties go to the lower weight)."""
    c = min(range(len(arms)), key=lambda i: brier(rows, "Hits", i) + brier(rows, "Total Bases", i))
    k = min(range(len(arms)), key=lambda i: brier(rows, "Strikeouts", i))
    return arms[c][0], arms[k][1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache")
    ap.add_argument("--runs", type=int, default=2000)
    ap.add_argument("--out", default="statcast_trial.md")
    x = ap.parse_args()
    games = {}
    for y in (FIT, TUNE, FINAL):
        games.update(games_from(season(y, x.cache)))
    H = hands(games)
    of = lambda *ys: {k: g for k, g in games.items() if g["day"].year in ys}
    tables = fit(of(FIT))
    md = ["## Statcast in the MLB sim: backtest", ""]
    say = lambda s="": (md.append(s), print(s, flush=True))

    arms = [(w, w) for w in WEIGHTS]
    rows = play(of(FIT, TUNE), tables, H, TUNE, arms, x.runs, step=2)
    say(f"**Picking the weights on {TUNE}** ({len({r[0] for r in rows}):,} games, every other day from May; Brier, lower is better)")
    say()
    say("| Statcast weight | " + " | ".join(MARKETS) + " | Home Runs |")
    say("|---|" + "---|" * 4)
    for i, w in enumerate(WEIGHTS):
        say(f"| {w} | " + " | ".join(f"{brier(rows, m, i):.5f}" for m in (*MARKETS, "Home Runs")) + " |")
    best = pick(rows, arms)
    say()
    say(f"Picked: contact {best[0]}, strikeouts {best[1]}.")
    say()
    if best == (0.0, 0.0):
        say(f"**Did not pass.** The box score alone was best, so {FINAL} was not scored.")
    else:
        rows = play(games, tables, H, FINAL, [(0.0, 0.0), best], x.runs)
        say(f"**{FINAL}, scored once** ({len({r[0] for r in rows}):,} games from May)")
        say()
        say("| | Lines | Brier now | Brier with Statcast | Gain (95% range) |")
        say("|---|---|---|---|---|")
        singles = []
        for m in (*MARKETS, "Home Runs"):
            g = gain(rows, (m,), 1)
            if m in MARKETS:
                singles.append(g)
            say(f"| {m}{'' if m in MARKETS else ' (not in the rule)'} | {sum(r[1] == m for r in rows):,} | {brier(rows, m, 0):.5f} | "
                f"{brier(rows, m, 1):.5f} | {g[0]:+.5f} ({g[1]:+.5f} to {g[2]:+.5f}) |")
        pooled = gain(rows, MARKETS, 1)
        say(f"| **All three** | | | | {pooled[0]:+.5f} ({pooled[1]:+.5f} to {pooled[2]:+.5f}) |")
        say()
        say("**Passed.** Worth a live trial next to the current sim in 2027." if verdict(pooled, singles)
            else "**Did not pass.** Nothing changes.")
    with open(x.out, "w") as f:
        f.write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
