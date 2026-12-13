"""Matchup adjustments on top of each team's season offense/defense ratings.

The sims already rate every team's offense and defense against the schedule it played, and give the home
team a league-wide home edge. This adds what is specific to tonight's pairing:

- Home/away splits: how this home team scores and defends at home, and how this away team scores and
  defends on the road, compared with their own season averages (beyond the normal league-wide home edge).
- Head to head: how each team scored against this opponent in their meetings this season, compared with
  what their season numbers would expect.

Both are shrunk toward no effect by sample size, so 2 meetings move the number a little, not a lot,
and the combined effect on a team's scoring is capped at +/-8%.

D["log"] holds one row per finished game: (date, home, away, home score, away score)."""

# Games of evidence that count as much as the season-long number (bigger = more shrinking).
K_SPLIT = {"NBA": 30, "NHL": 100, "NFL": 40}
K_H2H = {"NBA": 10, "NHL": 25, "NFL": 8}
CAP = 0.08


def _shrink(ratio, n, k):
    return 1 + (n / (n + k)) * (ratio - 1) if n else 1.0


def neutral():
    return {"h": 1.0, "a": 1.0, "h2h_n": 0, "notes": []}


def factors(D, sport, home, away):
    """Scoring multipliers for the home ('h') and away ('a') team, with plain-words notes."""
    log = D.get("log") or []
    if not log:
        return neutral()
    lh = sum(r[3] for r in log) / len(log)
    la = sum(r[4] for r in log) / len(log)
    P = (lh + la) / 2
    if P <= 0:
        return neutral()
    T = {}
    for d, h, a, hs, as_ in log:
        for t, pf, pa, at_home in ((h, hs, as_, True), (a, as_, hs, False)):
            x = T.setdefault(t, {"pf": 0.0, "pa": 0.0, "n": 0, "hpf": 0.0, "hpa": 0.0, "hn": 0,
                                 "rpf": 0.0, "rpa": 0.0, "rn": 0})
            x["pf"] += pf; x["pa"] += pa; x["n"] += 1
            v = "h" if at_home else "r"
            x[v + "pf"] += pf; x[v + "pa"] += pa; x[v + "n"] += 1
    H, A = T.get(home), T.get(away)
    if not H or not A or not H["n"] or not A["n"]:
        return neutral()
    ks, kh = K_SPLIT.get(sport, 10), K_H2H.get(sport, 3)

    def venue(x, side, key):
        """This team's pf or pa at a venue vs its season average, vs the league's normal home/road gap."""
        n = x[side + "n"]
        if not n or not x[key]:
            return 1.0
        mine = (x[side + key] / n) / (x[key] / x["n"])
        lg_ = (lh if (side == "h") == (key == "pf") else la) / P
        return _shrink(mine / lg_, n, ks)

    h_off, h_def = venue(H, "h", "pf"), venue(H, "h", "pa")     # home team at home
    a_off, a_def = venue(A, "r", "pf"), venue(A, "r", "pa")     # away team on the road
    # meetings this season, from each side's point of view
    meet = [r for r in log if {r[1], r[2]} == {home, away}]
    h_got = h_exp = a_got = a_exp = 0.0
    for d, h, a, hs, as_ in meet:
        sh, sa = (hs, as_) if h == home else (as_, hs)
        h_got += sh; a_got += sa
        h_exp += (H["pf"] / H["n"]) * (A["pa"] / A["n"]) / P
        a_exp += (A["pf"] / A["n"]) * (H["pa"] / H["n"]) / P
    n = len(meet)
    h2h_h = _shrink(h_got / h_exp, n, kh) if n and h_exp else 1.0
    h2h_a = _shrink(a_got / a_exp, n, kh) if n and a_exp else 1.0
    clamp = lambda v: max(1 - CAP, min(1 + CAP, v))
    mh = clamp(h_off * a_def * h2h_h)
    ma = clamp(a_off * h_def * h2h_a)
    pct = lambda v: f"{(v - 1) * 100:+.1f}%"
    notes = [f"{home} at home: offense {pct(h_off)}, defense allows {pct(h_def)} ({H['hn']} home games)",
             f"{away} on the road: offense {pct(a_off)}, defense allows {pct(a_def)} ({A['rn']} road games)"]
    if n:
        rec = ", ".join(f"{r[2]} {r[4]:g} @ {r[1]} {r[3]:g}" for r in meet[-4:])
        notes.append(f"Head to head ({n} this season: {rec}): {home} {pct(h2h_h)}, {away} {pct(h2h_a)}")
    else:
        notes.append("Head to head: no meetings yet this season")
    return {"h": round(mh, 4), "a": round(ma, 4), "h2h_n": n, "notes": notes,
            "parts": {"h_off": h_off, "h_def": h_def, "a_off": a_off, "a_def": a_def, "h2h_h": h2h_h, "h2h_a": h2h_a}}
