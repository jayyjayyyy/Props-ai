"""Does "how did players like him do against this team" beat the price?

    python scripts/similar_players.py DIR      # DIR holds props_NBA.jsonl.gz (espn-props-data branch)

Prop apps show the results of similar players against tonight's opponent. This asks whether that says anything the odds
don't. Written before looking at any result:
  similar     same position group, season average in that stat within 25% (or 1.0), minutes within 6, both before that night
  sample      their games against tonight's opponent earlier this season, 5 or more
  lift        average of (what they did - their own average going in) / that average
  cleared     share of those games that beat tonight's line
  ideas       lift of 8%+ or -8%, and cleared 70%+ or 30%-, bet that way
The first 60% of nights is for finding, the last 40% for confirming, at the close and at the opener. Games are the unit.
Results: SIM_REVIEW.md. Writes nothing. Needs nba_player_box_2027.csv in BSIM_RAW, like streak_signal.py.
"""
import csv
import gzip
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
from closing_line_test import TYPE, actual, implied  # noqa: E402
from streak_signal import RAW, cell, minutes, stats  # noqa: E402

MARKETS = TYPE["NBA"]


def players():
    """{(game, player): (opponent, position group)}"""
    with open(os.path.join(RAW, "nba_player_box_2027.csv"), encoding="utf-8") as fh:
        return {(r["game_id"], r["athlete_id"]): (r["opponent_team_id"], (r.get("athlete_position_abbreviation") or "?")[-1])
                for r in csv.DictReader(fh)}


def similar(faced, who, pos, avg, mins):
    """Earlier games against this team by players like him: [(result, own average going in)]"""
    return [(v, a) for w, p, a, m, v in faced
            if w != who and p == pos and abs(a - avg) <= max(.25 * avg, 1.0) and abs(m - mins) <= 6]


def build(games, info):
    log, mins, faced, close, early = {}, {}, {}, [], []
    for g in sorted(games, key=lambda x: x["start"]):
        sides = {}
        for who, kind, line, open_line, price, open_price, _t in g["props"]:
            if kind in MARKETS and line is not None and open_line is not None:
                sides.setdefault((who, MARKETS[kind], float(line), float(open_line)), []).append((price, open_price))
        for (who, market, line, open_line), px in sides.items():
            past, mp, at = log.get((who, market), []), mins.get(who, []), info.get((g["id"], who))
            if len(px) != 2 or len(past) < 10 or len(mp) < 10 or who not in g["box"] or not at:
                continue
            got = actual(g["box"][who][1], market)
            if got is None:
                continue
            like = similar(faced.get((at[0], market), []), who, at[1], np.mean(past), np.mean(mp))
            lift = np.mean([(v - a) / max(a, 1) for v, a in like]) if len(like) >= 5 else None
            for rows, ln, i in ((close, line, 0), (early, open_line, 1)):
                over, under = implied(px[0][i]), implied(px[1][i])
                if over is None or under is None or not ln % 1:
                    continue
                rows.append({"g": g["id"], "d": g["start"], "m": market, "over": got > ln, "fair": over / (over + under),
                             "po": over, "pu": under, "lift": lift, "n": len(like),
                             "cleared": np.mean([v > ln for v, _a in like]) if lift is not None else None})
        for who, (_n, box) in g["box"].items():
            m, at = minutes(box), info.get((g["id"], who))
            for market in MARKETS.values():
                v = actual(box, market)
                if v is None:
                    continue
                past = log.setdefault((who, market), [])
                if at and len(past) >= 5 and mins.get(who):
                    faced.setdefault((at[0], market), []).append((who, at[1], np.mean(past), np.mean(mins[who]), v))
                past.append(v)
            if m:
                mins.setdefault(who, []).append(m)
    return close, early


IDEAS = {
    "Lift 8%+ either way": lambda r: 0 if r["lift"] is None or abs(r["lift"]) < .08 else np.sign(r["lift"]),
    "Lift 15%+ either way": lambda r: 0 if r["lift"] is None or abs(r["lift"]) < .15 else np.sign(r["lift"]),
    "Cleared 70%+ / 30%-": lambda r: 0 if r["cleared"] is None else 1 if r["cleared"] >= .7 else -1 if r["cleared"] <= .3 else 0,
}


def main():
    with gzip.open(os.path.join(sys.argv[1], "props_NBA.jsonl.gz"), "rt", encoding="utf-8") as fh:
        close, early = build([json.loads(x) for x in fh], players())
    for name, rs in (("CLOSE", close), ("OPENER", early)):
        nights = sorted({r["d"][:10] for r in rs})
        cut = nights[int(len(nights) * .6)]
        first, last = [r for r in rs if r["d"][:10] < cut], [r for r in rs if r["d"][:10] >= cut]
        print(f"{name}: {len(rs)} props, {sum(r['lift'] is not None for r in rs)} with 5+ similar games, split at {cut}")
        for idea, pick in IDEAS.items():
            print(f"  {idea:22}{cell(stats(first, pick))}|{cell(stats(last, pick))}")
        have = [r for r in rs if r["lift"] is not None]
        x, y = np.clip([r["lift"] for r in have], -.5, .5), np.array([r["over"] - r["fair"] for r in have])
        print(f"  correlation of lift with (won - priced): {np.corrcoef(x, y)[0, 1]:+.3f}")


if __name__ == "__main__":
    main()
