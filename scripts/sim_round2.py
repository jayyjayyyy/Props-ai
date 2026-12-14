"""Walk-forward for position shooting, power-play tilt, role minutes, and Kalshi closes.

Not part of CI. Reads /tmp/bsim_raw. Prints Brier and log loss before and after.
"""
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bsim import nba, nhl  # noqa: E402

RAW = os.environ.get("BSIM_RAW", "/tmp/bsim_raw")
CUTS = {
    "2024": ("2024-01-15", "2024-03-01"),
    "2025": ("2025-01-15", "2025-03-01"),
    "2026": ("2026-01-15", "2026-03-01"),
}


def read(name):
    with open(os.path.join(RAW, name)) as f:
        return f.read()


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys)


def logloss(ps, ys):
    ps = [min(max(p, 1e-3), 1 - 1e-3) for p in ps]
    return -sum(y * math.log(p) + (1 - y) * math.log(1 - p) for p, y in zip(ps, ys)) / len(ys)


def pack(ps, ys):
    if not ys:
        return None
    return {"n": len(ys), "brier": brier(ps, ys), "logloss": logloss(ps, ys)}


def nhl_slice(year, cut, n_games=8):
    csv = {"skater": read(f"skater_box_{year}.csv"), "goalie": read(f"goalie_box_{year}.csv"),
           "team": read(f"nhl_team_box_{year}.csv"), "sched": read(f"nhl_schedule_{year}.csv"), "roster": ""}
    D = nhl.build(csv, today=cut)
    end = (datetime.fromisoformat(cut) + timedelta(days=18)).date().isoformat()
    import csv as csvmod
    tb = list(csvmod.DictReader(open(os.path.join(RAW, f"nhl_team_box_{year}.csv"))))
    by = defaultdict(list)
    for r in tb:
        if str(r["game_id"])[4:6] != "02":
            continue
        day = r["game_date"][:10]
        if cut <= day < end:
            by[r["game_id"]].append(r)
    games = []
    for gid, pair in by.items():
        if len(pair) != 2:
            continue
        home = next((r for r in pair if r["home_away"] == "home"), None)
        away = next((r for r in pair if r["home_away"] == "away"), None)
        if not home or not away:
            continue
        if home["team_abbrev"] not in D["teams"] or away["team_abbrev"] not in D["teams"]:
            continue
        games.append({"id": gid, "home": home["team_abbrev"], "away": away["team_abbrev"],
                      "hrest": 2, "arest": 2,
                      "gf": float(home["goals"]) + float(away["goals"])})
        if len(games) >= n_games:
            break
    actual = {}
    sk = csvmod.DictReader(open(os.path.join(RAW, f"skater_box_{year}.csv")))
    want = {g["id"] for g in games}
    for r in sk:
        if r["game_id"] not in want:
            continue
        try:
            actual[(r["game_id"], r["player_id"])] = float(r["goals"] or 0)
        except ValueError:
            continue
    return D, games, actual


def score_nhl(D, games, actual, **kw):
    bags = {k: ([], []) for k in ("all", "F", "D", "total")}
    for i, g in enumerate(games):
        R = nhl.simulate(D, g, n=200, seed=30 + i, **kw)
        line = math.floor(R["eh"] + R["ea"]) + 0.5
        p = min(max(float(np.mean(R["total"] > line)), 1e-3), 1 - 1e-3)
        bags["total"][0].append(p)
        bags["total"][1].append(1.0 if g["gf"] > line else 0.0)
        for si, abbr in ((0, "home"), (1, "away")):
            s = R["sides"][si]
            for j, pley in enumerate(s["act"]):
                got = actual.get((g["id"], pley["id"]))
                if got is None:
                    continue
                ph = min(max(float(np.mean(s["hg"][j] > 0)), 1e-3), 1 - 1e-3)
                y = 1.0 if got > 0 else 0.0
                pos = pley["pos"] if pley["pos"] in ("F", "D") else "F"
                for key in ("all", pos):
                    bags[key][0].append(ph)
                    bags[key][1].append(y)
    return {k: pack(a, b) for k, (a, b) in bags.items()}


def nba_slice(year, cut, n_games=6):
    csv = {"player": read(f"player_box_{year}.csv"), "team": read(f"nba_team_box_{year}.csv"),
           "sched": read(f"nba_schedule_{year}.csv")}
    D = nba.build(csv, today=cut)
    end = (datetime.fromisoformat(cut) + timedelta(days=14)).date().isoformat()
    import csv as csvmod
    rows = []
    for r in csvmod.DictReader(open(os.path.join(RAW, f"player_box_{year}.csv"))):
        if r.get("season_type") != "2":
            continue
        day = (r.get("game_date") or "")[:10]
        if cut <= day < end:
            rows.append(r)
    by = defaultdict(list)
    for r in rows:
        by[r["game_id"]].append(r)
    # starters on the built roster
    stars = {}
    for team, plist in D["players"].items():
        for p in plist:
            if p.get("st") and p.get("min", 0) >= 28 and p.get("missed", 9) <= 6:
                stars.setdefault(team, []).append(p)
    games = []
    actual = {}
    for gid, plist in by.items():
        if not plist:
            continue
        home = next((r["team_abbreviation"] for r in plist if r.get("home_away") == "home"), None)
        away = next((r["team_abbreviation"] for r in plist if r.get("home_away") == "away"), None)
        if not home or not away or home not in D["teams"] or away not in D["teams"]:
            continue
        played = {}
        for r in plist:
            if r.get("did_not_play") == "true":
                played[r["athlete_id"]] = None
            else:
                try:
                    played[r["athlete_id"]] = float(r["points"] or 0)
                except ValueError:
                    continue
        out = {}
        for team in (home, away):
            for p in stars.get(team, []):
                if played.get(p["id"]) is None:
                    out[p["id"]] = True
        if not out:
            continue
        games.append({"id": gid, "home": home, "away": away, "hrest": 2, "arest": 2, "out": out})
        for pid, pts in played.items():
            if pts is not None:
                actual[(gid, pid)] = pts
        if len(games) >= n_games:
            break
    return D, games, actual


def score_nba(D, games, actual, **kw):
    ps, ys = [], []
    for i, g in enumerate(games):
        R = nba.simulate(D, {"home": g["home"], "away": g["away"], "hrest": 2, "arest": 2},
                         n=200, seed=40 + i, out=g["out"], **kw)
        for s in R["sides"]:
            for j, p in enumerate(s["act"]):
                got = actual.get((g["id"], p["id"]))
                if got is None:
                    continue
                line = (p.get("avg") or {}).get("pts")
                if not line or line < 8:
                    continue
                ph = min(max(float(np.mean(s["stats"][j]["pts"] > line)), 1e-3), 1 - 1e-3)
                ps.append(ph)
                ys.append(1.0 if got > line else 0.0)
    return pack(ps, ys)


def show(label, before, after, keys):
    print(f"\n{label}")
    print(f"{'window':22} {'bucket':8} {'n':6} {'brier':22} {'logloss':22}")
    for name, a, b in zip(keys, before, after):
        for bucket in a:
            if not a[bucket] or not b.get(bucket):
                continue
            aa, bb = a[bucket], b[bucket]
            mark = "better" if bb["brier"] < aa["brier"] - 1e-4 else "worse" if bb["brier"] > aa["brier"] + 1e-4 else "tie"
            print(f"{name:22} {bucket:8} {aa['n']:6} {aa['brier']:.4f}->{bb['brier']:.4f} {mark:6}  "
                  f"{aa['logloss']:.3f}->{bb['logloss']:.3f}")


def kalshi_closes(limit_games=24):
    """Pregame Kalshi mid for NHL totals on days we also have box scores.

    The public history list starts at the newest settled markets (2026-27), which
    this machine's box scores do not cover. Looking up the event for a known game
    (away team, then home team) reaches the 2025-26 season.
    """
    import csv as csvmod
    import json
    import urllib.request
    from datetime import datetime
    from kalshi_client import _SHORT

    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

    def get(url):
        req = urllib.request.Request(url, headers={"accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def kcode(abbr):
        return _SHORT.get(abbr, abbr)

    want_days = {"2026-01-15", "2026-01-16", "2026-03-01", "2026-03-02", "2025-03-01", "2025-01-15"}
    games = []
    by = {}
    for r in csvmod.DictReader(open(os.path.join(RAW, "nhl_team_box_2026.csv"))):
        day = r["game_date"][:10]
        if day not in want_days or str(r["game_id"])[4:6] != "02":
            continue
        by.setdefault(r["game_id"], []).append(r)
    for gid, pair in by.items():
        if len(pair) != 2:
            continue
        home = next(r for r in pair if r["home_away"] == "home")
        away = next(r for r in pair if r["home_away"] == "away")
        day = home["game_date"][:10]
        yy, mon, dd = day[2:4], months[int(day[5:7]) - 1], day[8:10]
        event = f"KXNHLTOTAL-{yy}{mon}{dd}{kcode(away['team_abbrev'])}{kcode(home['team_abbrev'])}"
        games.append({"day": day, "home": home["team_abbrev"], "away": away["team_abbrev"],
                      "gf": float(home["goals"]) + float(away["goals"]), "event": event})
    rows = []
    for g in games:
        data = get("https://api.elections.kalshi.com/trade-api/v2/historical/markets?limit=20&event_ticker="
                   + g["event"])
        ms = [m for m in (data.get("markets") or []) if m.get("floor_strike") is not None]
        if not ms:
            continue
        m = min(ms, key=lambda x: abs(float(x["floor_strike"]) - 6.0))
        open_ts = int(datetime.fromisoformat(m["open_time"].replace("Z", "+00:00")).timestamp())
        close_ts = int(datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp())
        try:
            candles = get(
                "https://api.elections.kalshi.com/trade-api/v2/historical/markets/"
                f"{m['ticker']}/candlesticks?start_ts={open_ts - 60}&end_ts={close_ts}&period_interval=60"
            ).get("candlesticks") or []
        except Exception:
            continue
        mid = None
        for c in candles:
            price = c.get("price") or {}
            try:
                close, high, low = float(price.get("close")), float(price.get("high")), float(price.get("low"))
            except (TypeError, ValueError):
                continue
            # Skip the candle where the game ends and the price runs to 0 or 1.
            if not (0.08 < close < 0.92) or high - low > 0.20:
                continue
            mid = close
        if mid is None:
            continue
        rows.append({**g, "strike": float(m["floor_strike"]), "mid": mid, "ticker": m["ticker"],
                     "yes": 1.0 if m.get("result") == "yes" else 0.0})
        if len(rows) >= limit_games:
            break
    return rows


def score_kalshi(rows):
    """Sim probability the total clears the strike, against the Kalshi pregame mid."""
    out = []
    cache = {}
    csv = {"skater": read("skater_box_2026.csv"), "goalie": read("goalie_box_2026.csv"),
           "team": read("nhl_team_box_2026.csv"), "sched": read("nhl_schedule_2026.csv"), "roster": ""}
    for i, row in enumerate(rows):
        D = cache.get(row["day"])
        if D is None:
            D = cache[row["day"]] = nhl.build(csv, today=row["day"])
        if row["home"] not in D["teams"] or row["away"] not in D["teams"]:
            continue
        R = nhl.simulate(D, {"home": row["home"], "away": row["away"], "hrest": 2, "arest": 2},
                         n=300, seed=50 + i)
        p = min(max(float(np.mean(R["total"] > row["strike"])), 1e-3), 1 - 1e-3)
        out.append((row["mid"], p, row["yes"], row["ticker"], row["gf"], row["strike"]))
    return out


def main():
    print("NHL anytime goal and game total. off = shared 9.5% prior. on = position prior from games before the cut.")
    names, off, on = [], [], []
    built = []
    for year, cuts in CUTS.items():
        for cut in cuts:
            D, games, actual = nhl_slice(year, cut)
            if len(games) < 4:
                print("skip", year, cut, len(games))
                continue
            built.append((f"{year} {cut}", D, games, actual))
            names.append(f"{year} {cut}")
            off.append(score_nhl(D, games, actual, posSh=False))
            on.append(score_nhl(D, games, actual, posSh=True))
    show("position prior", off, on, names)

    print("\nKalshi pregame mid vs the sim, NHL game totals.")
    try:
        rows = kalshi_closes()
    except Exception as exc:
        print("kalshi fetch failed:", exc)
        return
    print("quotes", len(rows))
    scored = score_kalshi(rows)
    if not scored:
        print("no comparable games")
        return
    mids = [x[0] for x in scored]
    sims = [x[1] for x in scored]
    ys = [x[2] for x in scored]
    print(f"n={len(ys)} market brier {brier(mids, ys):.4f} logloss {logloss(mids, ys):.3f}")
    print(f"n={len(ys)} sim    brier {brier(sims, ys):.4f} logloss {logloss(sims, ys):.3f}")
    for mid, sim, y, ticker, gf, strike in scored:
        print(f"  {ticker} close {mid:.2f} sim {sim:.2f} goals {gf:.0f} line {strike} hit {int(y)}")


if __name__ == "__main__":
    main()
