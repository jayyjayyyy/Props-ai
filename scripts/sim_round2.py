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


# Sim abbreviations that Kalshi shortens on NHL total tickers.
_KALSHI_ABBR = {"SJS": "SJ", "TBL": "TB", "NJD": "NJ", "LAK": "LA"}
_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def _box_path(*names):
    for name in names:
        path = os.path.join(RAW, name)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(names[0])


def _kalshi_get(url):
    import json
    import urllib.request
    req = urllib.request.Request(url, headers={"accept": "application/json", "User-Agent": "PropsAI"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _pregame_ask(candles):
    """Last yes-ask before the candle that settles the game. None if there is no quiet print."""
    ask = None
    for c in candles:
        price = c.get("price") or {}
        yes = (c.get("yes_ask") or {})
        try:
            close = float(price.get("close"))
            high, low = float(price.get("high")), float(price.get("low"))
            quoted = float(yes.get("close") if yes.get("close") is not None else close)
        except (TypeError, ValueError):
            continue
        if not (0.08 < quoted < 0.92) or high - low > 0.20:
            continue
        ask = quoted
    return ask


def kalshi_quotes(games, strikes_near, limit_rows=80):
    """Pregame yes-ask, plus the taker fee, for each game's strikes nearest `strikes_near`.

    `games` items need day, home, away, gf, event. The fee is pricing.kalshi_fee on the ask,
    so the number scored is what a one-contract taker actually pays.
    """
    import pricing
    from datetime import datetime
    rows = []
    for g in games:
        try:
            data = _kalshi_get("https://api.elections.kalshi.com/trade-api/v2/historical/markets?limit=20&event_ticker="
                               + g["event"])
        except Exception:
            continue
        ms = [m for m in (data.get("markets") or []) if m.get("floor_strike") is not None]
        if not ms:
            continue
        picked = []
        for target in strikes_near:
            m = min(ms, key=lambda x: abs(float(x["floor_strike"]) - target))
            if m not in picked:
                picked.append(m)
        for m in picked:
            open_ts = int(datetime.fromisoformat(m["open_time"].replace("Z", "+00:00")).timestamp())
            close_ts = int(datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp())
            try:
                candles = _kalshi_get(
                    "https://api.elections.kalshi.com/trade-api/v2/historical/markets/"
                    f"{m['ticker']}/candlesticks?start_ts={open_ts - 60}&end_ts={close_ts}&period_interval=60"
                ).get("candlesticks") or []
            except Exception:
                continue
            ask = _pregame_ask(candles)
            if ask is None:
                continue
            fee = pricing.kalshi_fee(ask)
            cost = ask + (fee if fee == fee else 0.0)
            if not 0 < cost < 1:
                continue
            rows.append({**g, "strike": float(m["floor_strike"]), "ask": ask, "cost": cost,
                         "ticker": m["ticker"], "yes": 1.0 if m.get("result") == "yes" else 0.0})
            if len(rows) >= limit_rows:
                return rows
    return rows


def kalshi_closes(limit_rows=80):
    """NHL and NBA game-total asks on days the box scores cover.

    More dates than the original four, and two strikes per game. The price is the
    pregame yes ask plus pricing.kalshi_fee, not the last traded mid.
    """
    import csv as csvmod
    # Every 10th distinct day in the 2025-26 NHL file, plus a late slice, capped.
    days = sorted({r["game_date"][:10] for r in csvmod.DictReader(open(_box_path(
        "nhl_team_box_2026.csv", "team_box_2026.csv"))) if str(r["game_id"])[4:6] == "02"})
    want = set(days[20::14][:8])
    games = []

    def add(path, reg, home_key, abbr_key, score_key, series, near):
        by = {}
        for r in csvmod.DictReader(open(path)):
            if reg and not reg(r):
                continue
            day = r["game_date"][:10]
            if day not in want and series.startswith("KXNHL"):
                continue
            if series.startswith("KXNBA") and day not in want:
                continue
            by.setdefault(r["game_id"], []).append(r)
        out = []
        for pair in by.values():
            if len(pair) != 2:
                continue
            home = next((r for r in pair if r[home_key] == "home"), None)
            away = next((r for r in pair if r[home_key] == "away"), None)
            if not home or not away:
                continue
            day = home["game_date"][:10]
            yy, mon, dd = day[2:4], _MONTHS[int(day[5:7]) - 1], day[8:10]
            ha = _KALSHI_ABBR.get(home[abbr_key], home[abbr_key])
            aa = _KALSHI_ABBR.get(away[abbr_key], away[abbr_key])
            event = f"{series}-{yy}{mon}{dd}{aa}{ha}"
            try:
                gf = float(home[score_key]) + float(away[score_key])
            except (TypeError, ValueError):
                continue
            out.append({"sport": "NHL" if series.startswith("KXNHL") else "NBA", "day": day,
                        "home": home[abbr_key], "away": away[abbr_key], "gf": gf, "event": event,
                        "near": near})
        return out

    nhl_path = _box_path("nhl_team_box_2026.csv", "team_box_2026.csv")
    games += add(nhl_path, lambda r: str(r["game_id"])[4:6] == "02", "home_away", "team_abbrev", "goals",
                 "KXNHLTOTAL", (5.5, 6.5))
    try:
        nba_path = _box_path("nba_team_box_2026.csv", "team_box_2026.csv")
        games += add(nba_path, lambda r: r.get("season_type") == "2", "team_home_away", "team_abbreviation",
                     "team_score", "KXNBATOTAL", (220.5, 230.5))
    except FileNotFoundError:
        pass
    # Group by the strike pair, then fetch. Cap games so a run stays a few minutes.
    rows = []
    by_sport = {}
    for g in games:
        by_sport.setdefault(g["sport"], []).append(g)
    sports = list(by_sport)
    each = max(8, limit_rows // max(1, len(sports)))
    for sport in sports:
        gs = by_sport[sport][:24]
        near = gs[0]["near"] if gs else ()
        rows += kalshi_quotes(gs, near, limit_rows=each)
    return rows[:limit_rows]


def score_kalshi(rows):
    """Sim probability the total clears the strike, against the ask plus the taker fee."""
    out = []
    cache = {}
    nhl_csv = {"skater": open(_box_path("nhl_skater_box_2026.csv", "skater_box_2026.csv")).read(),
               "goalie": open(_box_path("nhl_goalie_box_2026.csv", "goalie_box_2026.csv")).read(),
               "team": open(_box_path("nhl_team_box_2026.csv", "team_box_2026.csv")).read(),
               "sched": open(_box_path("nhl_nhl_schedule_2026.csv", "nhl_schedule_2026.csv")).read(),
               "roster": ""}
    nba_csv = None
    try:
        nba_csv = {"player": open(_box_path("nba_player_box_2026.csv")).read(),
                   "team": open(_box_path("nba_team_box_2026.csv")).read(),
                   "sched": open(_box_path("nba_nba_schedule_2026.csv")).read()}
    except FileNotFoundError:
        nba_csv = None
    for i, row in enumerate(rows):
        key = (row["sport"], row["day"])
        D = cache.get(key)
        if D is None:
            if row["sport"] == "NHL":
                D = nhl.build(nhl_csv, today=row["day"])
            elif nba_csv:
                D = nba.build(nba_csv, today=row["day"])
            else:
                continue
            cache[key] = D
        if row["home"] not in D["teams"] or row["away"] not in D["teams"]:
            continue
        mod = nhl if row["sport"] == "NHL" else nba
        R = mod.simulate(D, {"home": row["home"], "away": row["away"], "hrest": 2, "arest": 2,
                             "neutral": False}, n=400, seed=50 + i)
        p = min(max(float(np.mean(R["total"] > row["strike"])), 1e-3), 1 - 1e-3)
        out.append((row["cost"], p, row["yes"], row["ticker"], row["gf"], row["strike"], row["sport"], row["ask"]))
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

    print("\nKalshi pregame ask plus fee vs the sim. NHL totals at 5.5 and 6.5, NBA at 220.5 and 230.5.")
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
    for sport in ("NHL", "NBA", "ALL"):
        part = scored if sport == "ALL" else [x for x in scored if x[6] == sport]
        if not part:
            continue
        costs = [x[0] for x in part]
        sims = [x[1] for x in part]
        ys = [x[2] for x in part]
        print(f"{sport} n={len(ys)} ask+fee brier {brier(costs, ys):.4f} logloss {logloss(costs, ys):.3f}")
        print(f"{sport} n={len(ys)} sim     brier {brier(sims, ys):.4f} logloss {logloss(sims, ys):.3f}")


if __name__ == "__main__":
    main()
