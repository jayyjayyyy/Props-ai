"""NFL Monte Carlo game engine: drive-by-drive scoring plus a box score for every player.
Port of Betting Sim's engine.js, vectorised over runs with numpy."""
import math
import re

import numpy as np

from .common import jsum

_OUT_RE = re.compile(r"^(Out|Doubtful|IR|Inactive|Released|Retired|Practice squad|Exempt)$")


def OUT(s):
    return bool(_OUT_RE.match(s or ""))


def _blend(s, r, gp, RW):
    return (1 - RW) * s + RW * r if gp >= 3 else s


def context(D, g, side, opts):
    me, op = (g["home"], g["away"]) if side == "home" else (g["away"], g["home"])
    T, O, lg = D["teams"][me], D["teams"][op], D["lg"]
    out = opts.get("out") or {}
    is_out = lambda p: out[p["id"]] if p["id"] in out else OUT(p.get("st"))
    pp_of = lambda p: (0 if out[p["id"]] else 1) if p["id"] in out else (1 if not opts.get("qMix") else p.get("pp") or 1)
    roster = D["players"].get(me, [])
    off_p = [p for p in roster if p["side"] == "O"]
    def_p = [p for p in roster if p["side"] == "D"]
    active = [p for p in off_p if not is_out(p)]
    recent = lambda p: p["lw"] >= D["through_week"] - 2
    if T.get("r_off") is not None:
        off_pts = lg["pf"] + T["r_off"]
        opp_allowed = lg["pa"] + (1 if opts.get("DW2") is None else opts["DW2"]) * O["r_def"]
    else:
        K, DW = opts.get("K") or 5, opts.get("DW") or 0.7
        k, ko = T["gp"] / (T["gp"] + K), DW * O["gp"] / (O["gp"] + K)
        off_pts = lg["pf"] + (T["pf"] - lg["pf"]) * k
        opp_allowed = lg["pa"] + (O["pa"] - lg["pa"]) * ko
    pts = lg["pf"] + (off_pts - lg["pf"]) + (opp_allowed - lg["pa"])
    qb_key = lambda p: (p["r_att"] if recent(p) else 0, p["att"])
    qbs = sorted([p for p in off_p if p["pos"] == "QB"], key=qb_key, reverse=True)
    starter = qbs[0] if qbs else None
    inj_pts, notes = 0.0, []
    if starter and is_out(starter) and recent(starter) and starter["r_att"] > 18:
        pen = 4.5 * min(1, starter["sh_att"] / 0.8)
        inj_pts += pen
        notes.append(f"{starter['n']} out: −{pen:.1f} pts")
    lost_scrim = 0.0
    for p in off_p:
        if p["pos"] != "QB" and recent(p):
            lost_scrim += (p.get("sh_scrim") or 0) if is_out(p) else (1 - pp_of(p)) * (p.get("sh_scrim") or 0)
    if lost_scrim > 0.02:
        pen = off_pts * lost_scrim * 0.3
        inj_pts += pen
        notes.append(f"skill players out ({round(lost_scrim * 100)}% of yards): −{pen:.1f}")
    lost_def = 0.0
    for p in D["players"].get(op, []):
        if p["side"] == "D" and (out[p["id"]] if p["id"] in out else OUT(p.get("st"))) and recent(p):
            lost_def += p.get("sh_def") or 0
    def_boost = min(3, opp_allowed * lost_def * 0.25)
    pts += def_boost - inj_pts
    plays = (T["plays"] + O["a_plays"]) / 2
    pass_rate = ((T["pass_att"] / T["plays"]) + (O["a_pass_att"] / O["a_plays"])) / 2
    ypa = (T["pass_yds"] / T["pass_att"]) * ((O["a_pass_yds"] / O["a_pass_att"]) / (lg["a_pass_yds"] / lg["a_pass_att"])) ** 0.6
    ypc = (T["rush_yds"] / T["rush_att"]) * ((O["a_rush_yds"] / O["a_rush_att"]) / (lg["a_rush_yds"] / lg["a_rush_att"])) ** 0.6
    # A team's own passing and rushing efficiency and its pass rate are a few games of noisy
    # numbers: keep `effW` / `prW` of the gap to the league.
    ew, pw = float(opts.get("effW", DEFAULTS["effW"])), float(opts.get("prW", DEFAULTS["prW"]))
    if ew < 1 or pw < 1:
        l_ypa, l_ypc = lg["a_pass_yds"] / lg["a_pass_att"], lg["a_rush_yds"] / lg["a_rush_att"]
        l_pr = lg["a_pass_att"] / lg["a_plays"]
        ypa, ypc = l_ypa + ew * (ypa - l_ypa), l_ypc + ew * (ypc - l_ypc)
        pass_rate = l_pr + pw * (pass_rate - l_pr)
    pass_td_share = min(0.8, max(0.35, ((T["pass_tds"] / max(T["tds_off"], .1)) + (O["a_pass_tds"] / max(O["a_tds_off"], .1))) / 2))
    q_active = [p for p in qbs if not is_out(p)]
    q = q_active[0] if q_active else None
    team_ypa = T["pass_yds"] / T["pass_att"]
    if q and q["att"] >= 15 and q["gp"] >= 2:
        qy = q["pyds"] / (q["att"] * 1.07)
        share = min(1, q["sh_att"] / 0.9)
        diff = (qy - team_ypa) * (1 - share)
        ypa *= 1 + diff / team_ypa
        adj = diff * T["pass_att"] / 15
        if abs(adj) > 0.4:
            notes.append(f"{q['n']} vs team passing baseline: {'+' if adj > 0 else '−'}{abs(adj):.1f} pts")
        pts += adj
    elif starter and is_out(starter):
        ypa *= 0.88
    return {"team": me, "opp": op, "pts": pts, "injPts": inj_pts, "defBoost": def_boost, "notes": notes, "plays": plays,
            "passRate": pass_rate, "ypa": ypa, "ypc": ypc, "passTdShare": pass_td_share, "active": active,
            "qbs": q_active, "roster": roster, "isOut": is_out, "ppOf": pp_of, "offP": off_p, "defP": def_p}


def pos_avg(D):
    if "_pa" in D:
        return D["_pa"]
    a = {}
    for t in D["players"]:
        for p in D["players"][t]:
            if p["side"] != "O" or not p["gp"]:
                continue
            k = "RB" if p["pos"] == "FB" else p["pos"]
            x = a.setdefault(k, {"t": 0, "y": 0, "r": 0, "c": 0, "ry": 0, "ay": 0})
            gp = p["gp"]
            x["ay"] += (p.get("ay") or 0) * gp; x["t"] += (p.get("tgt") or 0) * gp; x["y"] += (p.get("recyds") or 0) * gp
            x["r"] += (p.get("rec") or 0) * gp; x["c"] += (p.get("car") or 0) * gp; x["ry"] += (p.get("ryds") or 0) * gp
    o = {}
    for k, x in a.items():
        o[k] = {"ypt": x["y"] / x["t"] if x["t"] else 7, "cr": x["r"] / x["t"] if x["t"] else 0.65,
                "ypc": x["ry"] / x["c"] if x["c"] else 4.2, "adot": x["ay"] / x["t"] if x["t"] and x["ay"] else None}
    o.setdefault("RB", {"ypt": 6, "cr": 0.77, "ypc": 4.3, "adot": None})
    o.setdefault("WR", {"ypt": 8, "cr": 0.63, "ypc": 5, "adot": None})
    D["_pa"] = o
    return o


def weather_fx(w, roof):
    if roof in ("dome", "closed") or not w:
        return {"tot": 1, "pass": 1, "note": "Indoors: no weather effect" if roof in ("dome", "closed") else ""}
    tot = pss = 1.0
    n = []
    wind = float(w.get("wind") or 0)
    gust = float(w.get("gust") or w.get("gust_mph") or wind)
    eff = max(wind, 0.7 * gust)
    if eff > 10:
        tot *= 1 - 0.012 * (eff - 10); pss *= 1 - 0.015 * (eff - 10)
        n.append(f"{wind:g} mph wind, gusts {gust:g}")
    rain_mm = float(w.get("rain_mm") or (3.0 if w.get("precip") == "rain" else 0.0))
    snow_cm = float(w.get("snow_cm") or (1.0 if w.get("precip") == "snow" else 0.0))
    if rain_mm:
        f = min(1.0, rain_mm / 5.0); tot *= 1 - 0.04 * f; pss *= 1 - 0.06 * f; n.append("rain")
    if snow_cm:
        f = min(1.0, snow_cm / 2.0); tot *= 1 - 0.07 * f; pss *= 1 - 0.10 * f; n.append("snow")
    temp = float(w.get("temp", 60))
    if temp < 32:
        f = min(1.0, (32 - temp) / 20.0); tot *= 1 - 0.03 * f; pss *= 1 - 0.03 * f; n.append(f"{temp:g}°F")
    note = (", ".join(n) + f": scoring ×{tot:.2f}, passing ×{pss:.2f}") if n else "Mild weather: no effect"
    return {"tot": tot, "pass": pss, "note": note}


def _cat(rng, W, mask):
    """Pick a column of W (runs x players) for each run in mask, in proportion to the weights
    (all-zero rows pick the last column, like the original)."""
    idx = np.flatnonzero(mask)
    c = np.cumsum(W[idx], axis=1)
    u = rng.random(len(idx)) * c[:, -1]
    j = (c < u[:, None]).sum(axis=1)
    j = np.where(c[:, -1] > 0, j, W.shape[1] - 1)
    return idx, np.minimum(j, W.shape[1] - 1)


# Set from a walk-forward on 339 games (2025 weeks 6-18, 2026 weeks 6-15), docs/SIM_LEVEL_DEC18.md:
# - othT / othC: a team's listed players (2+ targets, 3+ carries or 8+ passes a game) got 87% of
#   its targets and 91.5% of its carries; the sim gave them all of both.
# - othTd / othRtd: the same for receiving and rushing touchdowns.
# - tgtRate: targets per dropback (sacks, scrambles and throwaways are dropbacks with no target).
# - idle: an active listed player gets nothing that day about 1 time in 20 (7% for a small role,
#   3% for a big one); the sim almost never said so. His targets go to unlisted players.
# - qbExit: the starter throws about 96% of his team's passes over a season, not 99%.
# - vacPos: half as much of an absent player's share goes to his position group as before.
# Dec 19 2026 (same weeks): catchSd 0.6 (from 0.75), one catch's yards were too spread out;
# passing and receiving yards CRPS better in both seasons. anchorPrice: with the market blend on,
# lean toward the books' price along the sim's own spread of scores, not the line number; the
# sim on a closing total called the Under 51% (games went Over 51.3%), now 50.0%.
# Dec 20 2026 (2024-25 fitted, 2026 held out; players who played): shareFix keeps a player's average
# share of targets and carries where it was set (scaling the noisy shares back to one took about
# 4% from a lead back and gave it to the small roles), and idleVoid prices his line on the games he
# plays (a prop is void when he does not). Lead backs' rushing yards went from 6.3% / 6.7% low to
# 0.9% / 1.5% low, receivers with 5.5+ targets from 7-13% low to 3-9% low, CRPS lower in both.
# Dec 20 2026, later (version 5): catchScale 0.96 -> 1.0. Receivers who played caught 2-3 points
# more of their targets than the sim gave them in every target band (7.5+ targets: 64.7% vs
# 61.9%). The 0.96 had been fitted on every listed player, including the ones who never got into
# the game. Receptions CRPS lower in 2024-25 and in the held-out 2026 weeks (1.108 -> 1.104,
# 1.059 -> 1.054); receiving yards do not depend on it. Quarterback completions would then run
# about 4% high (the catches the listed players gain are not all extra completions), so
# cmpScale 0.965 keeps completions where they were. Tried and dropped: concentrating targets on
# the top receivers (fixed the top band, worse pooled on the held-out season) and handing a
# no-show's touches to his teammates (overshot the small roles).
# Version 6 (same day): recentW 0.4 -> 0.2 (a player's last few games counted less against his
# season; CRPS lower in 9 of 11 stat groups on the held-out 2026 weeks, 0.1-0.3 all beat 0.4 in
# both periods) and tgtPowPos: within each position, targets lean toward the top wide receivers
# (1.15) and tight ends (1.1) and away from the top pass-catching backs (0.85). Top receivers'
# catches went from about 6% short to 2% short (2024-25 and 2026), backs with 3.5+ targets from 9%
# to 6% high; pooled CRPS -0.17% fitted, -0.29% held out.
# Version 7: receivers too small to be listed averaged 15.9 yards a catch in the sim and 10.1 in
# the games (2024-26), which put about 5 yards a team-game too many on the quarterback and too few
# on the listed receivers. othYpr 0.92 -> 0.70 of the listed rate, recScale 1.02 for the listed:
# quarterback passing yards +1.1% / +1.8% -> -0.5% / +0.1% (2024-25 / 2026), every receiver band
# about 2 points closer, CRPS level.
# OLD_SHAPE is the set before the Dec 18 pass, kept so scripts can replay it side by side.
OLD_SHAPE = {"othT": 0.0, "othC": 0.0, "othTd": 0.0, "othRtd": 0.0, "tgtRate": 0.9, "rushScale": 0.95, "qbScale": 1,
             "effW": 1.0, "prW": 1.0, "defTd": 0.0, "catchScale": 1.0, "cmpScale": 1.0, "idle": (0.0, 0.0), "vacPos": 0.5,
             "recentW": 0.4, "tgtPowPos": {}, "othYpr": 0.92, "recScale": 1.0,
             "qbExit": 0.028, "catchSd": 0.75, "anchorPrice": False, "shareFix": False, "idleVoid": False}
DEFAULTS = {"othT": 0.13, "othC": 0.085, "othTd": 0.135, "othRtd": 0.05, "tgtRate": 0.9, "rushScale": 0.95, "qbScale": 1,
            "effW": 1.0, "prW": 0.5, "defTd": 0.10, "catchScale": 1.0, "cmpScale": 0.965, "idle": (0.07, 0.03), "vacPos": 0.25,
            "recentW": 0.2, "tgtPowPos": {"WR": 1.15, "TE": 1.1, "RB": 0.85}, "othYpr": 0.70, "recScale": 1.02,
            "qbExit": 0.055, "catchSd": 0.6, "anchorPrice": True, "shareFix": True, "idleVoid": True}
OTH_YPR = 0.92          # an unlisted receiver's yards per catch next to the listed ones' (pre-Dec 20; DEFAULTS["othYpr"])
VERSION = 9             # bumped when the level changes enough that old graded results no longer describe it (7: Dec 20 2026, unlisted yards; 8: Dec 23 2026, anchors to the books' price; 9: Dec 24 2026, TDs follow touches)

def _mean_keeping(share, noise, rounds=3):
    """Weights that keep each player's average share where it was set.

    Shares are multiplied by run-to-run noise and then scaled to add up to one. That scaling
    takes from the big roles and gives to the small ones: a back set at 60% of the carries
    averaged about 57.5% across the runs, a 30% receiver about 28.5%. These weights undo it,
    so the average over the runs is the share that was asked for."""
    share = np.asarray(share, dtype=float)
    w = share.copy()
    if not np.any(share > 0):
        return w
    for _ in range(rounds):
        u = w[:, None] * noise
        tot = u.sum(axis=0)
        got = (u / np.where(tot > 0, tot, 1)).mean(axis=1)
        w = np.where(got > 0, w * share / np.where(got > 0, got, 1), w)
    return w


RUSH_YDS_FLOOR = -10.0   # a rusher's game total essentially never goes below this


def breakaway_prob(carries, bk_rate=0.25):
    """P(one breakaway run) for a back with this many carries, clamped to
    a probability (the unclamped rate exceeds 1 past ~60 carries)."""
    return np.minimum(1.0, bk_rate * np.asarray(carries, dtype=float) / 15.0)


def simulate(D, g, n=10000, seed=None, out=None, weather=None, marketWeight=0, **opts):
    opts = {**opts, "out": out or {}}
    if "qMix" not in opts:
        opts["qMix"] = True
    N = n
    if seed is None:
        from .common import game_seed
        seed = game_seed("NFL", g.get("id"), g.get("home"), g.get("away"), g.get("day"))
    rng = np.random.default_rng(seed)
    RW = float(opts.get("recentW", DEFAULTS["recentW"]))
    TN = opts.get("teamNoise", 0.1)
    UN = opts.get("usageNoise", 0.45)
    RN = opts.get("rushNoise", 6.5)
    BK = opts.get("breakaway", 0.25)
    QBS = opts.get("qbScale", DEFAULTS["qbScale"])
    EX = opts.get("exitP", 0.04)
    RUSHS, RECS = opts.get("rushScale", DEFAULTS["rushScale"]), float(opts.get("recScale", DEFAULTS["recScale"]))
    # Players too minor to be listed still catch passes and take carries (see DEFAULTS).
    OTH_T, OTH_C = float(opts.get("othT", DEFAULTS["othT"])), float(opts.get("othC", DEFAULTS["othC"]))
    OTH_TD, OTH_RTD = float(opts.get("othTd", DEFAULTS["othTd"])), float(opts.get("othRtd", DEFAULTS["othRtd"]))
    TGT_RATE = float(opts.get("tgtRate", DEFAULTS["tgtRate"]))
    YSD = float(opts.get("catchSd", DEFAULTS.get("catchSd", 0.75)))   # spread of one catch's yards (log scale)
    DEF_TD, CATCH = float(opts.get("defTd", DEFAULTS["defTd"])), float(opts.get("catchScale", DEFAULTS["catchScale"]))
    H, A = context(D, g, "home", opts), context(D, g, "away", opts)
    wx = weather_fx(weather, g.get("roof"))
    hfa = opts.get("hfa", 1.6)
    rest_pts = opts.get("rest", 0.2)
    rd = max(-7, min(7, g["hrest"] - g["arest"])) if g.get("hrest") is not None and g.get("arest") is not None else 0
    eh = (H["pts"] + hfa / 2 + rest_pts * rd / 2) * wx["tot"]
    ea = (A["pts"] - hfa / 2 - rest_pts * rd / 2) * wx["tot"]
    ts = opts.get("totShrink", 0.6)
    avg_t = 2 * D["lg"]["pf"] * wx["tot"]
    T0, M0 = eh + ea, eh - ea
    T1 = avg_t + ts * (T0 - avg_t)
    eh, ea = (T1 + M0) / 2, (T1 - M0) / 2
    adj = g.get("adj") or {}
    eh, ea = eh * adj.get("h", 1), ea * adj.get("a", 1)     # home/away splits and head to head
    model_total, model_margin = eh + ea, eh - ea
    em_h, em_a = max(6, eh), max(6, ea)
    w = marketWeight or 0
    if w > 0 and g.get("total") is not None and g.get("spread") is not None:
        T_line, M_line = float(g["total"]), float(g["spread"])
        if opts.get("anchorPrice", DEFAULTS["anchorPrice"]) and not opts.get("_pilot"):
            # Lean toward what the books' price says, along the sim's own spread of scores, not
            # toward the line number itself. NFL totals lean right (a few shootouts), so a sim
            # whose average sits on a 44.5 line still calls the Under about 51%; over 339 games
            # (2025-26) the Over went 51.3%. Same idea as the NHL sim's anchor.
            pilot = simulate(D, {k: v for k, v in g.items() if k not in ("total", "spread")}, n=min(n, 4000),
                             seed=seed + 101, out=out, weather=weather,
                             **{k: v for k, v in opts.items() if k != "out"}, _pilot=True)
            from statistics import NormalDist
            nd = NormalDist()
            tot, mar = pilot["total"].astype(float), pilot["margin"].astype(float)
            for arr, line, fair, key in ((tot, T_line, g.get("fairO"), "T"), (mar, M_line, g.get("fairS"), "M")):
                p_sim = (float(np.mean(arr > line)) + 0.5 * float(np.mean(arr == line)))
                p_sim = min(max(p_sim, 0.02), 0.98)
                fair = min(max(float(fair if fair is not None else 0.5), 0.02), 0.98)
                # moving the sim's own scores by this much makes its chance at the line match the books'
                shift = (nd.inv_cdf(fair) - nd.inv_cdf(p_sim)) * (float(arr.std()) or 1.0)
                if key == "T":
                    T_line = model_total + shift
                else:
                    M_line = model_margin + shift
        Tm = (1 - w) * model_total + w * T_line
        Mm = (1 - w) * model_margin + w * M_line
        eh, ea = (Tm + Mm) / 2, (Tm - Mm) / 2
    drives_exp = ((H["plays"] + A["plays"]) / 2) / 5.6
    sides = [{"c": H, "e": max(6, eh), "key": "home", "yf": math.sqrt(max(6, eh) / em_h)},
             {"c": A, "e": max(6, ea), "key": "away", "yf": math.sqrt(max(6, ea) / em_a)}]
    PA = pos_avg(D)
    for s in sides:
        c, act = s["c"], s["c"]["active"]
        SN = opts.get("snapW", 0.5)
        snap_f = lambda p: (min(2, max(0.5, p["r_snap"] / p["snap"])) ** SN) if p.get("snap") and p.get("r_snap") and SN else 1
        AV = opts.get("airV", 0)
        adot_all = PA["WR"]["adot"] * 0.8 if PA.get("WR") and PA["WR"].get("adot") else 8

        def vol_t(p):
            t = _blend(p.get("tgt") or 0, p.get("r_tgt") or 0, p["gp"], RW)
            if not AV or p.get("ay") is None or p["pos"] in ("RB", "FB", "QB"):
                return t
            return (1 - AV) * t + AV * max(0, _blend(p["ay"], p["ay"] if p.get("r_ay") is None else p["r_ay"], p["gp"], RW)) / adot_all
        tgt_w = [max(0, vol_t(p)) * snap_f(p) for p in act]
        car_w = [max(0, _blend(p.get("car") or 0, p.get("r_car") or 0, p["gp"], RW)) * snap_f(p) for p in act]
        VP = opts.get("vacPos", DEFAULTS["vacPos"])
        if VP > 0:
            recent_out = [p for p in c["offP"] if c["isOut"](p) and p["lw"] >= D["through_week"] - 2 and p["pos"] != "QB"]
            grp_t = lambda p: "RB" if p["pos"] == "FB" else p["pos"]
            grp_c = lambda p: "RB" if p["pos"] in ("RB", "FB") else "X"

            def give(W, gf, val):
                lost = {}
                for p in recent_out:
                    v = max(0, val(p))
                    if v > 0:
                        lost[gf(p)] = lost.get(gf(p), 0) + v
                base = list(W)
                for gname in lost:
                    idx = [j for j, p in enumerate(act) if gf(p) == gname and p["pos"] != "QB"]
                    tot = jsum(base[j] for j in idx)
                    if not tot > 0:
                        continue
                    for j in idx:
                        W[j] += VP * lost[gname] * base[j] / tot
            give(tgt_w, grp_t, lambda p: _blend(p.get("tgt") or 0, p.get("r_tgt") or 0, p["gp"], RW))
            give(car_w, grp_c, lambda p: _blend(p.get("car") or 0, p.get("r_car") or 0, p["gp"], RW))
        TPP = opts.get("tgtPowPos", DEFAULTS["tgtPowPos"]) or {}
        if TPP:
            # Within each position group, a power above 1 hands more of the group's targets to its
            # top players and below 1 spreads them out; the group's total does not change.
            for gname, pw in TPP.items():
                idx = [j for j, p in enumerate(act) if ("RB" if p["pos"] == "FB" else p["pos"]) == gname and tgt_w[j] > 0]
                tot = jsum(tgt_w[j] for j in idx)
                if len(idx) < 2 or not tot > 0 or float(pw) == 1.0:
                    continue
                powd = [tgt_w[j] ** float(pw) for j in idx]
                ps = jsum(powd)
                for j, v in zip(idx, powd):
                    tgt_w[j] = tot * v / ps
        sT, sC = jsum(tgt_w) or 1, jsum(car_w) or 1
        s["tgtSh"] = np.array([x / sT for x in tgt_w])
        s["carSh"] = np.array([x / sC for x in car_w])

        def share_of(f):
            t = jsum((f(q) or 0) for q in act)
            return lambda p: (f(p) or 0) / max(0.05, t)
        rtd_s, rectd_s = share_of(lambda p: p.get("rtd")), share_of(lambda p: p.get("rectd"))
        s["rtdW"] = np.array([0.5 * s["carSh"][i] + 0.5 * rtd_s(p) for i, p in enumerate(act)])
        s["ptdW"] = np.array([0.6 * s["tgtSh"][i] + 0.4 * rectd_s(p) for i, p in enumerate(act)])
        dvp = (D["teams"].get(c["opp"]) or {}).get("dvp") or {}
        DV = opts.get("dvp", 1)
        KT, KR = opts.get("effK", 45), opts.get("carK", 60)
        pk = lambda p: "RB" if p["pos"] == "FB" else p["pos"] if p["pos"] in PA else "WR"
        shr = lambda v, n_, K, avg: (n_ * v + K * avg) / (n_ + K) if K > 0 and avg is not None else v
        DVR = opts.get("dvpRush", 0)
        e_ypt = lambda p: PA[pk(p)]["ypt"]
        e_cr = lambda p: PA[pk(p)]["cr"]
        s["ypt"] = np.array([(shr(p["recyds"] / p["tgt"], p["tgt"] * p["gp"], KT, e_ypt(p)) if (p.get("tgt") or 0) > 0.5
                              else PA[pk(p)]["ypt"] or 7) * (dvp.get("RB" if p["pos"] == "FB" else p["pos"]) or 1) ** DV
                             for p in act])
        s["catch"] = CATCH * np.array([min(0.9, shr(p["rec"] / p["tgt"], p["tgt"] * p["gp"], KT, e_cr(p))) if (p.get("tgt") or 0) > 0.5
                                       else 0.65 for p in act])
        s["pypc"] = np.array([(shr(p["ryds"] / p["car"], p["car"] * p["gp"], KR, None if p["pos"] == "QB" else PA["RB"]["ypc"])
                               if (p.get("car") or 0) > 0.5 else 4.2)
                              * ((dvp.get("RUSH") or 1) ** DVR if p["pos"] in ("RB", "FB") else 1) for p in act])
        team_ypt = float(np.sum(s["tgtSh"] * s["ypt"])) if act else 0
        team_ypc = float(np.sum(s["carSh"] * s["pypc"])) if act else 0
        team_ypt, team_ypc = team_ypt or 7, team_ypc or 4.3
        s["yptScale"] = (c["ypa"] * 1.07 * 1.09) / team_ypt
        s["ypcScale"] = 1.09 * c["ypc"] / team_ypc
        s["qb"] = c["qbs"][0] if c["qbs"] else None
        s["qbIdx"] = act.index(s["qb"]) if s["qb"] in act else -1
        s["pp"] = np.array([c["ppOf"](p) for p in act], dtype=float)

    # ---- the games: drives and scores
    nd = np.maximum(7, np.floor(drives_exp + 0.9 * rng.standard_normal(N) + 0.5))
    shared = rng.standard_normal(N)
    tds = []
    for t, s in enumerate(sides):
        extra = np.where(rng.random(N) < 0.25, 1 if t else -1, 0)
        drives = (nd + extra).astype(np.int64)
        rate = (s["e"] / drives_exp) * np.exp(TN * rng.standard_normal(N) + 0.08 * shared - (TN * TN + 0.0064) / 2)
        pTD, pFG = rate / 8.81, rate / 8.81 * 0.62
        f = np.where(pTD + pFG > 0.8, 0.8 / (pTD + pFG), 1)
        pTD, pFG = pTD * f, pFG * f
        td = rng.binomial(drives, pTD)
        fg = rng.binomial(drives - td, np.minimum(1, pFG / np.maximum(1e-9, 1 - pTD)))
        n6 = rng.binomial(td, 0.04)
        n8 = rng.binomial(td - n6, 0.02 / 0.96)
        sc = 7 * td - n6 + n8 + 3 * fg + 2 * (rng.random(N) < 0.012)
        s["score"] = sc.astype(np.int64)
        tds.append(td)
    tie = sides[0]["score"] == sides[1]["score"]
    decided = tie & (rng.random(N) < 0.88)
    hw = rng.random(N) < sides[0]["e"] / (sides[0]["e"] + sides[1]["e"])
    add = np.where(rng.random(N) < 0.55, 3, 6)
    sides[0]["score"] = sides[0]["score"] + np.where(decided & hw, add, 0)
    sides[1]["score"] = sides[1]["score"] + np.where(decided & ~hw, add, 0)
    # OT touchdown (add==6) gets a scorer below, like regulation TDs.
    ot_td = [decided & hw & (add == 6), decided & ~hw & (add == 6)]
    ties = int(np.count_nonzero(tie & ~decided))
    margin = (sides[0]["score"] - sides[1]["score"]).astype(np.int16)
    total = (sides[0]["score"] + sides[1]["score"]).astype(np.int16)

    # ---- box scores
    for t, s in enumerate(sides):
        c, act, P = s["c"], s["c"]["active"], len(s["c"]["active"])
        lead = s["score"] - sides[1 - t]["score"]
        plays_sim = nd * 5.6 * (1 + 0.04 * rng.standard_normal(N))
        pr = np.clip(c["passRate"] * wx["pass"] ** 0.5 * (1 - 0.006 * lead), 0.4, 0.75)
        dropbacks = plays_sim * pr
        carries = np.maximum(10, plays_sim - dropbacks)
        score_f = np.maximum(0.3, s["score"] / s["e"]) ** 0.35 * s["yf"]
        st = {k: np.zeros((P, N)) for k in ("pyds", "ptd", "ryds", "rec", "recyds", "td", "car", "cmp")}
        if P == 0:
            s["stats"], s["played"] = [], []
            continue
        pp = s["pp"][:, None]
        on = (pp >= 1) | (rng.random((P, N)) < pp)
        a_ = np.exp(UN * rng.standard_normal((P, N)))
        b_ = np.exp(UN * rng.standard_normal((P, N)))
        wT, wC = s["tgtSh"], s["carSh"]
        if opts.get("shareFix", DEFAULTS["shareFix"]):
            wT, wC = _mean_keeping(s["tgtSh"], a_), _mean_keeping(s["carSh"], b_)
        uT = np.where(on, wT[:, None] * a_, 0)
        uC = np.where(on, wC[:, None] * b_, 0)
        # How much of the game each player is actually in for, run by run.
        # Touchdown weights below scale by this too: a player who idles,
        # exits early or sits in a blowout loses targets/carries, and his
        # touchdown share must drop with them instead of staying whole
        # while his touches move to teammates/unlisted players.
        avail = on.astype(float)
        # Starter sitting in blowouts: high-share players lose late usage
        # when leading big (and, less, when trailing big late).
        blow = np.clip((np.abs(lead) - 17) / 14.0, 0, 1)
        if np.any(blow):
            share = np.maximum(s["tgtSh"], s["carSh"])[:, None]
            starter_w = np.clip(share / 0.18, 0, 1)
            sit = 1 - 0.35 * blow[None, :] * starter_w * np.where(lead[None, :] > 0, 1.0, 0.5)
            uT = uT * sit; uC = uC * sit; avail = avail * sit
        exit_p = np.full((P, 1), EX)
        if s["qbIdx"] >= 0:
            exit_p[s["qbIdx"]] = float(opts.get("qbExit", DEFAULTS["qbExit"]))
        ex = on & (rng.random((P, N)) < exit_p) if EX > 0 else np.zeros((P, N), bool)
        frac = rng.random((P, N))
        uT = np.where(ex, uT * frac, uT)
        uC = np.where(ex, uC * frac, uC)
        avail = np.where(ex, avail * frac, avail)
        qbF = np.where(ex[s["qbIdx"]], frac[s["qbIdx"]], 1.0) if s["qbIdx"] >= 0 else np.ones(N)
        sT_ = uT.sum(axis=0); sC_ = uC.sum(axis=0)
        uT = uT / np.where(sT_ > 0, sT_, 1)
        uC = uC / np.where(sC_ > 0, sC_, 1)
        team_tgt = dropbacks * TGT_RATE
        # An active player who gets nothing that day (a role cut, a hidden injury, a game plan):
        # likelier for a small role than a big one. His touches go to unlisted players.
        IH, IL = opts.get("idle", DEFAULTS["idle"])
        if IH > 0:
            role = np.maximum(s["tgtSh"], s["carSh"])
            p_idle = np.clip(IH - (IH - IL) * role / 0.2, IL, IH)
            if s["qbIdx"] >= 0:
                p_idle[s["qbIdx"]] = 0.0
            idle = rng.random((P, N)) < p_idle[:, None]
            idle_t = np.where(idle, uT, 0.0).sum(axis=0)      # share of targets that moves to unlisted players
            uT, uC = np.where(idle, 0.0, uT), np.where(idle, 0.0, uC)
            avail = np.where(idle, 0.0, avail)
        else:
            idle_t, idle = 0.0, None
        team_rec_yds = np.zeros(N)
        team_cmp = np.zeros(N)
        for j in range(P):
            if s["tgtSh"][j] > 0.005:
                tg = rng.poisson(team_tgt * (1 - OTH_T) * uT[j])
                rc = rng.binomial(tg, s["catch"][j])
                per = s["ypt"][j] / s["catch"][j] * s["yptScale"] * RECS * wx["pass"] * score_f
                M = int(rc.max())
                if M:
                    zz = rng.standard_normal((M, N))
                    # yards only for the catches that happened (row by row, the same sums)
                    row, run = np.nonzero(np.arange(M)[:, None] < rc)
                    yy = np.maximum(-3, per[run] * np.exp(YSD * zz[row, run] - YSD * YSD / 2))
                    y = np.bincount(run, weights=yy, minlength=N)
                else:
                    y = np.zeros(N)
                st["rec"][j], st["recyds"][j] = rc, y
                team_rec_yds += y
                team_cmp += rc
            if s["carSh"][j] > 0.005:
                ca = rng.poisson(carries * (1 - OTH_C) * uC[j])
                bk = breakaway_prob(ca, BK)
                y = ca * (s["pypc"][j] * s["ypcScale"] * RUSHS * (0.92 + 0.08 * score_f) - bk * 30 / np.maximum(1, ca)) \
                    + np.sqrt(ca) * RN * rng.standard_normal(N)
                y = y + np.where((ca > 0) & (rng.random(N) < bk), 15 + 30 * rng.random(N), 0)
                st["car"][j], st["ryds"][j] = ca, np.maximum(y, RUSH_YDS_FLOOR)
        if OTH_T > 0 and act:
            # The unlisted receivers' catches and yards still count for the quarterback.
            cr_o = float(np.clip(np.sum(s["tgtSh"] * s["catch"]), 0.4, 0.9))
            per_o = float(opts.get("othYpr", DEFAULTS["othYpr"])) * (team_ypt / cr_o) * s["yptScale"] * RECS * wx["pass"] * score_f
            rc_o = rng.binomial(rng.poisson(team_tgt * (OTH_T + (1 - OTH_T) * idle_t)), cr_o)
            team_rec_yds += np.maximum(0, rc_o * per_o + per_o * 0.87 * np.sqrt(rc_o) * rng.standard_normal(N))
            team_cmp += rc_o
        if s["qbIdx"] >= 0:
            st["pyds"][s["qbIdx"]] = team_rec_yds * QBS * qbF
            st["cmp"][s["qbIdx"]] = np.floor(team_cmp * QBS * qbF * float(opts.get("cmpScale", DEFAULTS["cmpScale"])) + 0.5)
        # touchdowns: passing (to a receiver, and to the QB if he was still in) or rushing
        pass_share = min(0.85, c["passTdShare"] * wx["pass"])
        ptdA = (s["ptdW"][:, None] * avail).T            # N x P
        rtdA = (s["rtdW"][:, None] * avail).T
        # Tie each run's touchdowns to that run's touches: a receiving TD goes in
        # proportion to his TD weight times his catches this run against his
        # average, a rushing TD to his carries the same way. Static weights gave
        # depth players 20-48% of their TDs on nights with no catch or carry and
        # left TD and yards nearly uncorrelated (Dec 24 2026 review). Runs where
        # no listed player touched the ball keep the static weights.
        def _touch_w(static, touches):
            avg = touches.mean(axis=1, keepdims=True)
            rel = np.where(avg > 0, touches / np.where(avg > 0, avg, 1.0), 0.0)
            w = static * rel.T
            return np.where(w.sum(axis=1, keepdims=True) > 0, w, static)
        ptdA = _touch_w(ptdA, st["rec"])
        rtdA = _touch_w(rtdA, st["car"])
        td = tds[t] + ot_td[t].astype(int)
        for q in range(int(td.max())):
            # Returns and defensive scores are touchdowns no passer, runner or receiver gets.
            has = (td > q) & (rng.random(N) >= DEF_TD)
            is_pass = rng.random(N) < pass_share
            # Some touchdowns go to players who are not listed; a passing one still counts for the QB.
            other = rng.random(N) < np.where(is_pass, OTH_TD, OTH_RTD)
            idx, j = _cat(rng, ptdA, has & is_pass & ~other)
            np.add.at(st["td"], (j, idx), 1)
            if s["qbIdx"] >= 0:
                idx = np.concatenate([idx, np.nonzero(has & is_pass & other)[0]])
                qb_in = (qbF[idx] >= 1) | (rng.random(len(idx)) < qbF[idx])
                np.add.at(st["ptd"][s["qbIdx"]], idx[qb_in], 1)
            idx, j = _cat(rng, rtdA, has & ~is_pass & ~other)
            np.add.at(st["td"], (j, idx), 1)
        s["stats"] = [{k: st[k][j] for k in st} for j in range(P)]
        # a player who might not play: his numbers only count in the games he played
        s["played"] = [on[j] if s["pp"][j] < 1 else None for j in range(P)]
        if idle is not None and opts.get("idleVoid", DEFAULTS["idleVoid"]):
            # A prop is void when the player does not play, so his line is priced on the games
            # he took part in. The days he got nothing still moved his touches to other players
            # above; in his own numbers each of those runs takes one of his other games instead
            # (the same one for every stat), so every player keeps one number per run and
            # run-by-run links between players are untouched in the other 93-97% of runs.
            for j in range(P):
                if j == s["qbIdx"]:
                    continue
                gone = np.flatnonzero(idle[j])
                ok = np.flatnonzero(~idle[j] & on[j])
                if len(gone) and len(ok):
                    src = ok[rng.integers(0, len(ok), size=len(gone))]
                    for v in s["stats"][j].values():
                        v[gone] = v[src]
        if not opts.get("keep_full"):
            for j in range(P):
                if s["played"][j] is not None and s["played"][j].any():
                    s["stats"][j] = {k: v[s["played"][j]] for k, v in s["stats"][j].items()}
    return {"N": N, "sides": sides, "margin": margin, "total": total, "ties": ties, "eh": eh, "ea": ea,
            "modelTotal": model_total, "modelMargin": model_margin, "wx": wx, "H": H, "A": A}
