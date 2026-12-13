"""NFL data prep: nflverse CSVs -> the simulator's data object (port of Betting Sim's prep.js)."""
import math
import re
from datetime import date

from .common import NAN, num, z, r2, parse_csv, jsum


def _group(arr, key):
    m = {}
    for x in arr:
        m.setdefault(x[key], []).append(x)
    return m


def _jmax(vals, empty=-math.inf):
    vals = list(vals)
    return max(vals) if vals else empty


def _adjust(rows, fk, ak, wf):
    """Opponent-adjusted ratings (points above average): pf = avg + off(team) + def(opponent)."""
    off, dfn = {}, {}
    avg = nw = 0.0
    for r in rows:
        w = wf(r)
        avg += w * (r[fk] + r[ak]) / 2
        nw += w
    avg /= nw
    for r in rows:
        off[r["team"]] = 0.0
        dfn[r["team"]] = 0.0
    for _ in range(30):
        so, sd, ws = {}, {}, {}
        for r in rows:
            if r[fk] != r[fk] or r[ak] != r[ak] or r["opp"] not in dfn:
                continue
            w = wf(r)
            t = r["team"]
            so[t] = so.get(t, 0) + w * (r[fk] - avg - dfn[r["opp"]])
            sd[t] = sd.get(t, 0) + w * (r[ak] - avg - off[r["opp"]])
            ws[t] = ws.get(t, 0) + w
        for t in ws:
            off[t] = so[t] / ws[t]
            dfn[t] = sd[t] / ws[t]
    return {"off": off, "def": dfn, "avg": avg}


def build(csv, season, today=None, po=None):
    """csv: {'player','team','games','roster','injuries','prior'?,'snaps'?} raw text."""
    po = {"a": 0.5, "K": 8, "prior": 0.7, "epaScale": 1, **(po or {})}
    ps = [r for r in parse_csv(csv["player"]) if r.get("season_type") == "REG"]
    ts = [r for r in parse_csv(csv["team"]) if r.get("season_type") == "REG"]
    all_g = parse_csv(csv["games"])
    g = [r for r in all_g if num(r.get("season")) == season]
    lw0 = _jmax((num(r["week"]) for r in g if r["home_score"] != "" and r["game_type"] == "REG"), 0)
    lw0 = max(0, lw0)
    ro = parse_csv(csv["roster"], lambda c, k: num(c[k["week"]]) >= lw0 - 1)
    inj = parse_csv(csv["injuries"])

    played = [r for r in g if r["home_score"] != "" and r["game_type"] == "REG"]
    last_week = _jmax(num(r["week"]) for r in played)
    unplayed = [r for r in g if r["home_score"] == ""]
    up_weeks = sorted({num(r["week"]) for r in unplayed})[:2]
    upcoming = [r for r in unplayed if num(r["week"]) in up_weeks]

    pts = {}
    for r in played:
        pts[f"{r['home_team']}|{num(r['week'])}"] = {"pf": num(r["home_score"]), "pa": num(r["away_score"])}
        pts[f"{r['away_team']}|{num(r['week'])}"] = {"pf": num(r["away_score"]), "pa": num(r["home_score"])}
    cols = ["plays", "pass_yds", "rush_yds", "pass_att", "rush_att", "tds_off", "pass_tds", "epa", "completions"]
    off = []
    for r in ts:
        off.append({
            "team": r["team"], "week": num(r["week"]), "opp": r["opponent_team"],
            "plays": num(r["attempts"]) + num(r["carries"]) + num(r["sacks_suffered"]),
            "pass_yds": num(r["passing_yards"]), "rush_yds": num(r["rushing_yards"]),
            "pass_att": num(r["attempts"]) + num(r["sacks_suffered"]), "rush_att": num(r["carries"]),
            "tds_off": num(r["passing_tds"]) + num(r["rushing_tds"]), "pass_tds": num(r["passing_tds"]),
            "epa": z(num(r.get("passing_epa", ""))) + z(num(r.get("rushing_epa", ""))),
            "completions": num(r["completions"])})
    off_key = {f"{o['team']}|{o['week']}": o for o in off}
    tw = []
    for o in off:
        a = off_key.get(f"{o['opp']}|{o['week']}")
        p = pts.get(f"{o['team']}|{o['week']}")
        if not a or not p:
            continue
        row = {"team": o["team"], "opp": o["opp"], "week": o["week"], "pf": p["pf"], "pa": p["pa"]}
        for c in cols:
            row[c] = o[c]
            row["a_" + c] = a[c]
        tw.append(row)
    teams = {}
    keys = ["pf", "pa", *cols, *["a_" + c for c in cols]]
    for t, rows in _group(tw, "team").items():
        o = {}
        for k in keys:
            s = ws = 0.0
            for r in rows:
                if r[k] != r[k]:
                    continue
                w = 0.82 ** (last_week - r["week"])
                s += r[k] * w
                ws += w
            o[k] = r2(s / ws, 2) if ws else NAN
        o["gp"] = len(rows)
        teams[t] = o
    tl = list(teams)
    lg = {k: r2(jsum(teams[t][k] for t in tl) / len(tl), 2) for k in teams[tl[0]]}

    rw = lambda r: 0.82 ** (last_week - r["week"])
    p_adj = _adjust(tw, "pf", "pa", rw)
    e_adj = _adjust([{**r, "ef": r["epa"], "ea": r["a_epa"]} for r in tw], "ef", "ea", rw)
    prior = None
    if csv.get("prior") and po["prior"] > 0:
        pt = parse_csv(csv["prior"])
        pg = [r for r in all_g if num(r["season"]) == season - 1 and r["game_type"] == "REG" and r["home_score"] != ""]
        ps2 = {}
        for r in pg:
            ps2[f"{r['home_team']}|{num(r['week'])}"] = (num(r["home_score"]), num(r["away_score"]))
            ps2[f"{r['away_team']}|{num(r['week'])}"] = (num(r["away_score"]), num(r["home_score"]))
        rows = []
        for r in pt:
            if r.get("season_type") != "REG":
                continue
            k = ps2.get(f"{r['team']}|{num(r['week'])}")
            if k:
                rows.append({"team": r["team"], "opp": r["opponent_team"], "week": num(r["week"]), "pf": k[0], "pa": k[1]})
        if len(rows) > 100:
            a = _adjust(rows, "pf", "pa", lambda r: 1)
            prior = {"off": {t: po["prior"] * v for t, v in a["off"].items()},
                     "def": {t: po["prior"] * v for t, v in a["def"].items()}}
    rel = lambda x: 0.0 if x is None or x != x else x
    for t in tl:
        T = teams[t]
        k = T["gp"] / (T["gp"] + po["K"])
        cur = lambda side: po["a"] * rel(p_adj[side].get(t)) + (1 - po["a"]) * po["epaScale"] * rel(e_adj[side].get(t))
        def base(side):
            if not prior:
                return 0.0
            key = "LAR" if t == "LA" and t not in prior[side] else t
            return rel(prior[side].get(key))
        T["r_off"] = r2(k * cur("off") + (1 - k) * base("off"), 2)
        T["r_def"] = r2(k * cur("def") + (1 - k) * base("def"), 2)

    # players
    max_ro_week = _jmax((z(num(r["week"])) for r in ro), 0)
    team_of, ro_status, sleeper_of, pfr_of = {}, {}, {}, {}
    for r in ro:
        if num(r["week"]) == max_ro_week and r["gsis_id"] not in team_of:
            team_of[r["gsis_id"]] = r["team"]
            ro_status[r["gsis_id"]] = r["status"]
            if r.get("sleeper_id"):
                sleeper_of[r["gsis_id"]] = r["sleeper_id"]
            if r.get("pfr_id"):
                pfr_of[r["pfr_id"]] = r["gsis_id"]
    inj_week = _jmax((z(num(r["week"])) for r in inj), 0)
    inj_map = {}
    for r in inj:
        if num(r["week"]) == inj_week:
            inj_map[r["gsis_id"]] = (r.get("report_status", ""), r.get("report_primary_injury", ""), r.get("practice_status", ""))

    T = {}
    for r in ps:
        t = T.setdefault(r["team"], {"tgt": 0, "car": 0, "att": 0, "scrim": 0, "tkl": 0, "sck": 0, "pd": 0})
        t["tgt"] += z(num(r["targets"]))
        t["car"] += z(num(r["carries"]))
        t["att"] += z(num(r["attempts"]))
        t["scrim"] += z(num(r["rushing_yards"])) + z(num(r["receiving_yards"]))
        t["tkl"] += z(num(r["def_tackles_solo"])) + 0.5 * z(num(r["def_tackle_assists"]))
        t["sck"] += z(num(r["def_sacks"]))
        t["pd"] += z(num(r["def_pass_defended"]))
    # defense vs position: yards per target allowed to WR / TE / RB vs how it defends passes overall
    dv, lgp = {}, {}
    for r in ps:
        pos = "RB" if r["position"] == "FB" else r["position"]
        if pos not in ("WR", "TE", "RB"):
            continue
        t_, y = num(r["targets"]), num(r["receiving_yards"])
        if not t_ > 0:
            continue
        w = 0.85 ** (last_week - num(r["week"]))
        d = dv.setdefault(r["opponent_team"], {"WR": [0, 0], "TE": [0, 0], "RB": [0, 0], "all": [0, 0]})
        d[pos][0] += w * z(y); d[pos][1] += w * t_; d["all"][0] += w * z(y); d["all"][1] += w * t_
        l_ = lgp.setdefault(pos, [0, 0]); l_[0] += z(y); l_[1] += t_
        la = lgp.setdefault("all", [0, 0]); la[0] += z(y); la[1] += t_
    dr, lr = {}, [0, 0]
    for r in ps:
        if r["position"] not in ("RB", "FB"):
            continue
        c, y = num(r["carries"]), num(r["rushing_yards"])
        if not c > 0:
            continue
        w = 0.85 ** (last_week - num(r["week"]))
        d = dr.setdefault(r["opponent_team"], [0, 0])
        d[0] += w * z(y); d[1] += w * c; lr[0] += z(y); lr[1] += c
    for t in teams:
        d = dr.get(t)
        if not d or not lr[1]:
            continue
        k = d[1] / (d[1] + 150)
        teams[t].setdefault("dvp", {})["RUSH"] = r2(1 + k * ((d[0] / d[1]) / (lr[0] / lr[1]) - 1), 3)
    for t in teams:
        d = dv.get(t)
        if not d:
            continue
        T_ = teams[t].get("dvp") or {}
        for pos in ("WR", "TE", "RB"):
            k = d[pos][1] / (d[pos][1] + 120)
            rel_ = (d[pos][0] / max(1, d[pos][1])) / (d["all"][0] / max(1, d["all"][1]))
            lrel = (lgp[pos][0] / lgp[pos][1]) / (lgp["all"][0] / lgp["all"][1])
            T_[pos] = r2(1 + k * (rel_ / lrel - 1), 3)
        teams[t]["dvp"] = T_
    # snap share (season and last 3 games)
    snap_by = {}
    if csv.get("snaps"):
        for r in parse_csv(csv["snaps"]):
            if r.get("game_type") != "REG":
                continue
            pid = pfr_of.get(r.get("pfr_player_id"))
            if not pid:
                continue
            v = num(r.get("offense_pct"))
            if v != v or v <= 0:
                continue
            snap_by.setdefault(pid, []).append((num(r["week"]), v))

    players = {}
    STAT = {"RES": "IR", "INA": "Inactive", "CUT": "Released", "RET": "Retired", "DEV": "Practice squad", "EXE": "Exempt"}
    for pid, rows_u in _group(ps, "player_id").items():
        rows = sorted(rows_u, key=lambda r: num(r["week"]))
        last = rows_u[-1]
        S = lambda k: jsum(z(num(r[k])) for r in rows)
        gp = len({r["week"] for r in rows})
        a = {"att": S("attempts"), "cmp": S("completions"), "pyds": S("passing_yards"), "ptd": S("passing_tds"),
             "car": S("carries"), "ryds": S("rushing_yards"), "rtd": S("rushing_tds"), "tgt": S("targets"),
             "rec": S("receptions"), "recyds": S("receiving_yards"), "rectd": S("receiving_tds"), "sck": S("def_sacks"),
             "pd": S("def_pass_defended"), "tkl": S("def_tackles_solo") + 0.5 * S("def_tackle_assists"),
             "ay": S("receiving_air_yards"), "lw": max(num(r["week"]) for r in rows)}
        l4 = rows[-4:]

        def M(k):
            v = [num(r[k]) for r in l4]
            v = [x for x in v if x == x]
            return jsum(v) / len(v) if v else 0
        team = team_of.get(pid) or last["team"]
        if team not in teams or not gp:
            continue
        off_role = a["att"] / gp >= 8 or a["car"] / gp >= 3 or a["tgt"] / gp >= 2
        def_role = a["tkl"] / gp >= 2.5 or a["sck"] >= 2 or a["pd"] >= 4
        if not off_role and not def_role:
            continue
        st, injury, prac = inj_map.get(pid, ("", "", ""))
        rs = ro_status.get(pid) or "ACT"
        if STAT.get(rs) and not st:
            st = STAT[rs]
        Tt = T.get(team) or {"tgt": 1, "car": 1, "att": 1, "scrim": 1, "tkl": 1, "sck": 1, "pd": 1}
        p = {"id": pid, "n": last["player_display_name"], "pos": last["position"], "gp": gp, "lw": a["lw"], "st": st,
             "inj": injury, "side": "O" if off_role else "D"}
        if st == "Questionable":
            p["pp"] = 0.51 if re.search("did not", prac, re.I) else 0.67 if re.search("limited", prac, re.I) \
                else 0.73 if re.search("full", prac, re.I) else 0.7
            p["prac"] = re.sub(r" (in|participation in) practice", "", prac, flags=re.I).replace(" Participation", "")
        if sleeper_of.get(pid):
            p["sl"] = sleeper_of[pid]
        sn = snap_by.get(pid)
        if sn and len(sn) >= 2 and off_role:
            sn.sort(key=lambda x: x[0])
            p["snap"] = r2(jsum(v for _, v in sn) / len(sn), 3)
            l3 = sn[-3:]
            p["r_snap"] = r2(jsum(v for _, v in l3) / len(l3), 3)
        if off_role:
            p.update({
                "att": r2(a["att"] / gp, 2), "cmp": r2(a["cmp"] / gp, 2), "pyds": r2(a["pyds"] / gp, 1),
                "ptd": r2(a["ptd"] / gp, 3), "car": r2(a["car"] / gp, 2), "ryds": r2(a["ryds"] / gp, 1),
                "rtd": r2(a["rtd"] / gp, 3), "tgt": r2(a["tgt"] / gp, 2), "rec": r2(a["rec"] / gp, 2),
                "recyds": r2(a["recyds"] / gp, 1), "rectd": r2(a["rectd"] / gp, 3), "ay": r2(a["ay"] / gp, 1),
                "r_ay": r2(M("receiving_air_yards"), 1), "r_pyds": r2(M("passing_yards"), 1),
                "r_ryds": r2(M("rushing_yards"), 1), "r_recyds": r2(M("receiving_yards"), 1),
                "r_rec": r2(M("receptions"), 2), "r_car": r2(M("carries"), 2), "r_tgt": r2(M("targets"), 2),
                "r_att": r2(M("attempts"), 2), "sh_att": r2(a["att"] / max(Tt["att"], 1), 3),
                "sh_scrim": r2((a["ryds"] + a["recyds"]) / max(Tt["scrim"], 1), 3)})
        else:
            p.update({
                "tkl": r2(a["tkl"] / gp, 2), "sck": r2(a["sck"] / gp, 3),
                "sh_def": r2(0.5 * a["tkl"] / max(Tt["tkl"], 1) + 0.3 * a["sck"] / max(Tt["sck"], 1)
                             + 0.2 * a["pd"] / max(Tt["pd"], 1), 3),
                "sh_pd": r2(a["pd"] / max(Tt["pd"], 1), 3), "sh_tk": r2(a["tkl"] / max(Tt["tkl"], 1), 3)})
        players.setdefault(team, []).append(p)
    val = lambda p: p.get("pyds", 0) + p.get("ryds", 0) + p.get("recyds", 0) + 40 * p.get("tkl", 0)
    for t in players:
        players[t].sort(key=lambda x: (x["side"], -val(x)))

    def nz(v):
        if v == "":
            return None
        try:
            return float(v)
        except ValueError:
            return v
    games = [{
        "id": r["game_id"], "wk": num(r["week"]), "day": r["gameday"], "time": r["gametime"], "away": r["away_team"],
        "home": r["home_team"], "spread": nz(r["spread_line"]), "total": nz(r["total_line"]), "aml": nz(r["away_moneyline"]),
        "hml": nz(r["home_moneyline"]), "over": nz(r["over_odds"]), "under": nz(r["under_odds"]),
        "roof": r.get("roof") or "outdoors", "stadium": r.get("stadium") or None, "div": r.get("div_game") == "1",
        "arest": nz(r["away_rest"]), "hrest": nz(r["home_rest"])} for r in upcoming]
    results = {r["game_id"]: (num(r["home_score"]), num(r["away_score"])) for r in played}
    log = sorted((r["gameday"], r["home_team"], r["away_team"], num(r["home_score"]), num(r["away_score"]))
                 for r in played)
    return {"sport": "nfl", "results": results, "log": log, "season": season, "through_week": last_week, "injury_week": inj_week,
            "built": today or date.today().isoformat(), "lg": lg, "teams": teams, "players": players, "games": games}
