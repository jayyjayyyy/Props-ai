"""Injury & matchup report for one game, from the simulator (free: no API credits).

Injuries: the game is simulated with tonight's lineup and again with each newly-missing player back in,
so the difference is what his absence does to the total and to each teammate's (and opponent's) numbers.
Questionable players get the reverse: what changes if he sits. Matchups are read off the team ratings."""
import numpy as np

from . import dfs, engine, nfl, nhl, splits
from .common import norm, over_prob

RUNS = 3000
# stats worth reporting per sport and the smallest change (in the stat's own units) worth a line
MOVE = {"NBA": {"pts": 1.0, "reb": 0.6, "ast": 0.5, "fg3m": 0.3},
        "NHL": {"hsog": 0.15, "hpts": 0.06},
        "NFL": {"pyds": 8, "ryds": 6, "recyds": 6, "rec": 0.4}}
LAB = {"pts": "pts", "reb": "reb", "ast": "ast", "fg3m": "3PM", "hsog": "SOG", "hpts": "pts", "pyds": "pass yds",
       "ryds": "rush yds", "recyds": "rec yds", "rec": "rec"}


def _means(R):
    out = {}
    for _, team, p, st in engine.players(R):
        if p.get("goalie"):
            continue
        out[p["id"]] = (p["n"], team, {k: float(np.mean(st[k])) for k in MOVE[R["sport"]] if k in st and len(st[k])})
    return out


def _team_pts(R):
    return float(np.mean(R["sides"][0]["score"])), float(np.mean(R["sides"][1]["score"]))


def _diff(base, alt, sport, skip):
    """Biggest changes from alt -> base: [(name, team, [(label, delta)])]."""
    out = []
    for pid, (n, team, m) in base.items():
        if pid == skip or pid not in alt:
            continue
        ch, score = [], 0.0
        for k, v in m.items():
            d = v - alt[pid][2].get(k, v)
            if abs(d) >= MOVE[sport][k]:
                ch.append((LAB[k], d))
                score = max(score, abs(d) / MOVE[sport][k])
        if ch:
            out.append((score, n, team, ch))
    out.sort(key=lambda x: -x[0])
    return [(n, t, ch) for _, n, t, ch in out[:4]]


def _fresh_outs(sport, D, g):
    """Players who were in the rotation recently and are out tonight (long-term absences are already in
    the team's ratings, so they're left out)."""
    res = []
    for t in (g["away"], g["home"]):
        for p in D["players"].get(t, []):
            if sport == "NBA" and p.get("out") and p["missed"] <= 3 and p["min"] >= 12:
                res.append((t, p, p.get("inj") or "Out"))
            elif sport == "NHL" and p.get("out") and p["missed"] <= 3 and p["toi"] >= 10:
                res.append((t, p, p.get("inj") or "Out"))
            elif sport == "NFL" and p["side"] == "O" and nfl.OUT(p.get("st")) and p["lw"] >= D["through_week"] - 2 \
                    and ((p.get("sh_scrim") or 0) >= 0.06 or (p["pos"] == "QB" and (p.get("r_att") or 0) > 18)):
                res.append((t, p, p.get("st")))
    return sorted(res, key=lambda x: -(x[1].get("min") or x[1].get("toi") or (x[1].get("sh_scrim") or 0) * 100))[:5]


def _questionable(sport, D, g):
    res = []
    for t in (g["away"], g["home"]):
        for p in D["players"].get(t, []):
            if sport in ("NBA", "NHL") and p.get("q") and not p.get("out") and p["missed"] <= 3 and \
                    (p.get("min") or p.get("toi") or 0) >= (14 if sport == "NBA" else 12):
                res.append((t, p, p.get("inj") or "Day-to-day"))
            elif sport == "NFL" and p["side"] == "O" and p.get("st") == "Questionable" \
                    and (p.get("sh_scrim") or 0) >= 0.06:
                res.append((t, p, p["st"]))
    return res[:4]


def _matchups(sport, D, g, R):
    notes = []
    T = D["teams"]
    pct = lambda x: f"{(x - 1) * 100:+.0f}%"
    for me, op in ((g["away"], g["home"]), (g["home"], g["away"])):
        O = T.get(op) or {}
        if sport == "NBA":
            if abs(O.get("def", 0)) >= 0.02:
                notes.append(f"{op}'s defense gives up {abs(O['def']) * 100:.1f} {'more' if O['def'] > 0 else 'fewer'} "
                             f"pts per 100 possessions than average → {me} scoring {'Overs' if O['def'] > 0 else 'Unders'}")
            for k, lab in (("oreb", "rebounds"), ("oast", "assists"), ("o3", "3-pointers")):
                if abs(O.get(k, 1) - 1) >= 0.05:
                    more = O[k] > 1
                    notes.append(f"{op} allows {abs(O[k] - 1) * 100:.0f}% {'more' if more else 'fewer'} {lab} "
                                 f"than average → {me} {lab} lean {'Over' if more else 'Under'}")
        elif sport == "NHL":
            if abs(O.get("sa", 1) - 1) >= 0.05:
                more = O["sa"] > 1
                notes.append(f"{op} allows {abs(O['sa'] - 1) * 100:.0f}% {'more' if more else 'fewer'} shots on goal "
                             f"than average → {me} shots lean {'Over' if more else 'Under'}")
        elif sport == "NFL":
            dv = O.get("dvp") or {}
            for k, lab in (("WR", "WRs"), ("TE", "TEs"), ("RB", "RBs (receiving)"), ("RUSH", "RB rushing")):
                if abs(dv.get(k, 1) - 1) >= 0.06:
                    notes.append(f"{op} allows {pct(dv[k])} yards per {'carry' if k == 'RUSH' else 'target'} to {lab} "
                                 f"→ {me} {lab} {'Overs' if dv[k] > 1 else 'Unders'}")
    if sport == "NBA":
        pace = R.get("poss", 0) / D["lg"]["poss"] if D["lg"].get("poss") else 1
        if abs(pace - 1) >= 0.025:
            notes.append(f"Pace: {R['poss']:.0f} possessions expected ({pct(pace)} vs average) → "
                         f"{'more' if pace > 1 else 'fewer'} counting stats on both sides")
    if sport == "NHL":
        lg_sv = 1 - D["lg"].get("gk", D["lg"]["sh"])  # per shot a goalie faces
        for s in R["sides"]:
            gk = s.get("goalie")
            if gk:
                d = (gk["svp"] - lg_sv) * 1000
                notes.append(f"{s['t']} in goal: {gk['n']} (.{round(gk['svp'] * 1000)} save %, {abs(d):.0f} points "
                             f"{'better' if d >= 0 else 'worse'} than league average) → "
                             f"{'Under' if d > 4 else 'Over' if d < -4 else 'neutral'} for {s['o']}'s goals and points")
    if sport in ("NBA", "NHL"):
        for t, r_ in ((g["home"], g.get("hrest")), (g["away"], g.get("arest"))):
            if r_ == 1:
                notes.append(f"{t} on the second night of a back-to-back → tired legs, "
                             + ("backup goalie more likely" if sport == "NHL" else "starters' minutes can dip"))
    if sport == "NFL":
        wx = R.get("wx") or {}
        if wx.get("note") and "no effect" not in wx["note"] and wx["note"]:
            notes.append(f"Weather: {wx['note']}")
        for c in (R["A"], R["H"]):
            notes += [f"{c['team']}: {n}" for n in c["notes"]]
    return notes


def game_report(sport, D, g, L=None, rows=None, ctx=None, home_name=None, away_name=None):
    L = L or {}
    goalie = None
    if sport == "NHL":
        goalie = nhl.starters_from_context(D, g, ctx, home_name, away_name) or (g or {}).get("goalie_ids")
    line_out, starters, benched = engine.lineup_roles(D, g, ctx)
    R0 = engine.run(sport, D, g, L, n=RUNS, goalie=goalie, out=line_out,
                    starters=starters, benched=benched)
    base, (h0, a0) = _means(R0), _team_pts(R0)
    out_base = {}
    for t in (g["away"], g["home"]):
        for p in D["players"].get(t, []):
            if sport == "NFL":
                out_base[p["id"]] = nfl.OUT(p.get("st"))
            else:
                out_base[p["id"]] = bool(p.get("out"))
    inj = []
    for t, p, status in _fresh_outs(sport, D, g):
        R1 = engine.run(sport, D, g, L, n=RUNS, out={**(line_out or {}), **out_base, p["id"]: False},
                        goalie=goalie, starters=starters, benched=benched)
        h1, a1 = _team_pts(R1)
        inj.append({"team": t, "name": p["n"], "status": status, "total": (h0 + a0) - (h1 + a1),
                    "team_pts": (h0 - h1) if t == g["home"] else (a0 - a1),
                    "moves": _diff(base, _means(R1), sport, p["id"])})
    qs = []
    for t, p, status in _questionable(sport, D, g):
        R1 = engine.run(sport, D, g, L, n=RUNS, out={**(line_out or {}), **out_base, p["id"]: True},
                        goalie=goalie, starters=starters, benched=benched)
        h1, a1 = _team_pts(R1)
        qs.append({"team": t, "name": p["n"], "status": status, "total": (h1 + a1) - (h0 + a0),
                   "team_pts": (h1 - h0) if t == g["home"] else (a1 - a0),
                   "moves": _diff(_means(R1), base, sport, p["id"])})
    # this season's real splits for the same players (box scores, not the sim)
    L_ = D.get("logs")
    if L_:
        ids = {(norm(n), t): pid for t in L_["box"] for pid, n in L_["names"].items()}
        for x in inj + qs:
            pid = ids.get((norm(x["name"]), x["team"]))
            if not pid:
                continue
            ww = [r for r in splits.with_without(sport, L_, x["team"], pid)
                  if abs(r["diff"]) > 0 and r["stat"] not in ("min", "toi")][:3]
            x["real"] = ww
    tl = engine.total_lean(R0)
    # props on the pulled board where the sim and the books disagree, tagged with why
    tags = {}
    for x in inj:
        for n, _, ch in x["moves"]:
            tags.setdefault(norm(n), []).append(f"{x['name']} out")
    for x in qs:
        for n, _, ch in x["moves"]:
            tags.setdefault(norm(n), []).append(f"swings if {x['name']} sits")
    by = {}
    for _, _, p, st in engine.players(R0):
        by.setdefault(norm(p["n"]), st)
    keys = dfs.MARKET_KEY[sport]
    props = []
    for r in rows or []:
        k = keys.get(r["market"])
        if not k or r.get("alt") or r["side"] not in ("Over", "Yes"):
            continue
        st = by.get(norm(r["selection"]))
        a = dfs.arr_for(st, k) if st else None
        if a is None or not len(a):
            continue
        line = 0.5 if r.get("point") is None else float(r["point"])
        p_ = dfs.calibrate(over_prob(a, line), k)
        bk = r.get("prob_market", r["prob"]) / 100
        d = p_ - bk
        if abs(d) >= 0.05 or (tags.get(norm(r["selection"])) and abs(d) >= 0.03):
            props.append({"name": r["selection"], "bet": f"{r['market']} {'Over ' + format(line, 'g') if r['side'] == 'Over' else ''}".strip(),
                          "side": "Over" if d > 0 else "Under", "sim": p_, "books": bk, "diff": d,
                          "why": ", ".join(dict.fromkeys(tags.get(norm(r["selection"]), [])))})
    props.sort(key=lambda x: (not x["why"], -abs(x["diff"])))
    return {"g": g, "proj": (a0, h0), "ph": R0["ph"], "pa": R0["pa"], "tl": tl, "inj": inj, "q": qs,
            "match": _matchups(sport, D, g, R0), "props": props[:8], "has_board": bool(rows)}
