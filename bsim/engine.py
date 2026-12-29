"""One entry point for all three simulators, plus the glue to Better Bets: lines from a pulled board or an
Odds API response, win chances blended with the market, and the full-roster check on each player prop."""
import numpy as np

from . import data, dfs, matchup, nba, nfl, nhl
from .common import GAME_RUNS, DEEP_RUNS, FIRST_RUNS, am_to_prob, close_call, game_seed, norm, over_prob, median

SPORTS = ("NFL", "NBA", "NHL")
# Prior: how far a total leans on the posted line when one is there. A walk-forward
# against a trailing league average (not a Kalshi line) prefers trusting the model
# more than this. The prior stays until graded bets with both a market price and a
# sim price say otherwise, out of sample. See learn.pick_blend.
MKT = 0.8
BLEND = {}         # (sport, market) -> weight on the market, filled from graded results
LEAN = 0.04        # a total is a Lean when the sim beats the books' chance by this much


def market_weight(sport, market="Game Total"):
    for key in ((sport, market), (sport, "*"), ("*", "*")):
        if key in BLEND:
            return BLEND[key]
    return MKT


def start_of(g):
    """Kickoff / puck drop as an aware datetime (NFL lists Eastern date + time)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    if g.get("at"):
        try:
            return datetime.fromisoformat(str(g["at"]).replace("Z", "+00:00"))
        except ValueError:
            pass
    t = str(g.get("time") or "13:00")
    try:
        return datetime.fromisoformat(f"{g['day']}T{t}").replace(tzinfo=ZoneInfo("America/New_York"))
    except Exception:
        return datetime.now(timezone.utc)


def slate(sport, D):
    """The games you'd load right now: not started yet, on the next game day (NFL: the next week)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    now = datetime.now(timezone.utc)
    up = [g for g in D["games"] if start_of(g) > now]
    if not up:
        return []
    if sport == "NFL":
        wk = min(g["wk"] for g in up)
        return [g for g in up if g["wk"] == wk]
    day = min(start_of(g).astimezone(ZoneInfo("America/New_York")).date() for g in up)
    return [g for g in up if start_of(g).astimezone(ZoneInfo("America/New_York")).date() == day]


def game_for(D, sport, home_name, away_name):
    h, a = data.abbr(sport, home_name), data.abbr(sport, away_name)
    return next((g for g in D["games"] if g["home"] == h and g["away"] == a), None)


def lines_from_rows(rows, home_name):
    """Main total / spread / moneyline (books' no-vig chances) from a Better Bets board. Free: already pulled."""
    L = {}
    for r in rows:
        if r.get("alt") or r.get("point") is None and r["market"] != "Moneyline":
            continue
        if r["market"] == "Game Total" and r["side"] == "Over":
            L["tot"], L["fairO"], L["over"] = float(r["point"]), r.get("prob_market", r["prob"]) / 100, r.get("price")
        elif r["market"] == "Game Total" and r["side"] == "Under":
            L["under"] = r.get("price")
        elif r["market"] == "Spread" and r["side"] == home_name:
            L["spread"] = -float(r["point"])
            # the books' no-vig chance the home side covers (NFL anchors to it)
            fs = r.get("prob_market", r.get("prob"))
            if fs is not None:
                L["fairS"] = float(fs) / 100
        elif r["market"] == "Moneyline":
            if r["side"] == home_name:
                L["fairH"], L["hml"] = r.get("prob_market", r["prob"]) / 100, r.get("price")
            else:
                L["aml"] = r.get("price")
    return L


def lines_from_odds(ev):
    """Main lines from one Odds API event with h2h / spreads / totals: consensus no-vig chances, best prices."""
    imp = lambda am: -am / (-am + 100) if am < 0 else 100 / (am + 100)
    L, fh, n, tot, sp, spf = {}, 0.0, 0, {}, {}, {}
    for b in ev.get("bookmakers") or []:
        for m in b.get("markets") or []:
            oc = m.get("outcomes") or []
            if m["key"] == "h2h":
                h = next((o for o in oc if o["name"] == ev["home_team"]), None)
                a = next((o for o in oc if o["name"] == ev["away_team"]), None)
                if h and a:
                    fh += imp(h["price"]) / (imp(h["price"]) + imp(a["price"])); n += 1
                    L["hml"] = max(L.get("hml", -10 ** 6), h["price"]); L["aml"] = max(L.get("aml", -10 ** 6), a["price"])
            elif m["key"] == "totals":
                o = next((x for x in oc if x["name"] == "Over"), None)
                u = next((x for x in oc if x["name"] == "Under"), None)
                if o and u and o.get("point") == u.get("point"):
                    tot.setdefault(o["point"], []).append((o["price"], u["price"]))
            elif m["key"] == "spreads":
                h = next((o for o in oc if o["name"] == ev["home_team"]), None)
                a = next((o for o in oc if o["name"] == ev["away_team"]), None)
                if h and h.get("point") is not None:
                    sp[-h["point"]] = sp.get(-h["point"], 0) + 1
                    if a and a.get("price") is not None and h.get("price") is not None:
                        spf.setdefault(-h["point"], []).append((h["price"], a["price"]))
    if n:
        L["fairH"] = fh / n
    if tot:
        pt = max(tot, key=lambda p: (len(tot[p]), -abs(p)))
        qs = tot[pt]
        L["tot"] = float(pt)
        L["fairO"] = sum(imp(o) / (imp(o) + imp(u)) for o, u in qs) / len(qs)
        L["over"], L["under"] = max(o for o, _ in qs), max(u for _, u in qs)
    if sp:
        L["spread"] = float(max(sp, key=lambda k: sp[k]))
        qs = spf.get(L["spread"]) or []
        if qs:
            L["fairS"] = sum(imp(h) / (imp(h) + imp(a)) for h, a in qs) / len(qs)
    return L


def lineup_roles(D, g, ctx):
    """Posted ESPN lineup -> (out map, starter ids, confirmed-bench ids).

    A player the lineup lists inactive or did-not-play is out. One it lists
    active is in, which overrides a stale injury flag. Starters and the
    confirmed bench are separate so minutes can move once the lineup is up.
    Returns Nones when nothing has been posted.
    """
    lineup = (ctx or {}).get("lineup") or {}
    if not isinstance(lineup, dict) or not lineup or not g:
        return None, None, None
    from names import player_key
    out, starters, benched = {}, set(), set()
    for t in (g.get("home"), g.get("away")):
        for p in (D.get("players") or {}).get(t) or []:
            info = lineup.get(player_key(p.get("n") or ""))
            if not isinstance(info, dict):
                continue
            pid = p.get("id")
            if info.get("active") is False or info.get("did_not_play"):
                out[pid] = True
                continue
            if info.get("active") is True:
                out[pid] = False
            if info.get("starter"):
                starters.add(pid)
            elif info.get("active") is True:
                benched.add(pid)
    if not out and not starters and not benched:
        return None, None, None
    return out or None, starters or None, benched or None


def run(sport, D, g, L=None, n=8000, mkt=None, out=None, goalie=None, weather=None, seed=None,
        use_matchup=True, starters=None, benched=None, start_lift=None, keep_full=False):
    """Simulate one game. L: lines (tot / spread / fairH...). Returns the sim result with win chances added."""
    if seed is None:
        seed = game_seed(sport, g.get("id"), g.get("home"), g.get("away"), g.get("day"), g.get("at"))
    if mkt is None:
        mkt = market_weight(sport, "Game Total")
    L = L or {}
    mu = matchup.factors(D, sport, g["home"], g["away"]) if use_matchup else matchup.neutral()
    g = {**g, "adj": mu}
    if sport == "NFL":
        g2 = {**g, **({"total": L["tot"]} if L.get("tot") is not None else {}),
              **({"spread": L["spread"]} if L.get("spread") is not None else {})}
        # The books' no-vig chances at those lines: nfl.simulate leans the
        # sim toward the PRICE, and without these it leaned toward 50% at
        # the line number whatever the juice said (Dec 23 2026 review).
        if L.get("tot") is not None and L.get("fairO") is not None:
            g2["fairO"] = L["fairO"]
        if L.get("spread") is not None and L.get("fairS") is not None:
            g2["fairS"] = L["fairS"]
        wx = weather if weather is not None else data.nfl_weather(g)
        R = nfl.simulate(D, g2, n=n, seed=seed, out=out, weather=wx, marketWeight=mkt, qMix=True,
                         keep_full=keep_full)
        hw, aw = float(np.mean(R["margin"] > 0)), float(np.mean(R["margin"] < 0))
        v = L.get("fairH")
        if v is None:
            ih, ia = am_to_prob(g.get("hml")), am_to_prob(g.get("aml"))
            v = ih / (ih + ia) if ih is not None and ia is not None else None
        if v is not None:
            t = hw + aw
            hw = (1 - mkt) * hw + mkt * v * t
            aw = t - hw
        R["ph"], R["pa"] = hw, aw
    else:
        g2 = {**g}
        if L.get("tot") is not None:
            g2["total"] = L["tot"]
            if L.get("fairO") is not None:
                g2["fairO"] = L["fairO"]        # the books' no-vig chance of the Over at that line
        if sport == "NBA" and L.get("spread") is not None:
            g2["spread"] = L["spread"]
        has = L.get("tot") is not None and (sport == "NHL" or L.get("spread") is not None)
        mod = nba if sport == "NBA" else nhl
        if sport == "NHL" and not goalie:
            goalie = g2.get("goalie_ids") or None
        if sport == "NHL":
            kw = {"goalie": goalie, "qMix": True, "keep_full": keep_full}
        else:
            kw = {"qMix": True, "keep_full": keep_full}
            if starters:
                kw["starters"] = starters
            if benched:
                kw["benched"] = benched
            if start_lift:
                kw["startLift"] = start_lift
        R = mod.simulate(D, g2, n=n, seed=seed, out=out, mw=mkt if has else 0, **kw)
        hw, aw = int(np.sum(R["margin"] > 0)), int(np.sum(R["margin"] < 0))
        ph = hw / (hw + aw) if hw + aw else 0.5
        if L.get("fairH") is not None:
            ph = (1 - mkt) * ph + mkt * L["fairH"]
        R["ph"], R["pa"] = ph, 1 - ph
    R["sport"], R["g"], R["L"] = sport, g, L
    R["runs"], R["matchup"] = n, mu
    return R


def players(R):
    """[(side index, team, player, stats dict)] for every player in the sim, goalies included (NHL saves)."""
    out = []
    for i, s in enumerate(R["sides"]):
        act = s.get("act") if "act" in s else s["c"]["active"]
        team = s.get("t") or s["c"]["team"]
        for j, p in enumerate(act):
            out.append((i, team, p, s["stats"][j]))
        if s.get("gStats") and s.get("goalie"):
            out.append((i, team, {**s["goalie"], "pos": "G", "goalie": True}, s["gStats"]))
    return out


def total_lean(R):
    """The books' total vs the sim: chance of Over, the books' chance, and a Lean when they differ by 4+ points."""
    L = R["L"]
    tot = L.get("tot")
    if tot is None and R["sport"] == "NFL":
        tot = R["g"].get("total")
    if tot is None:
        return None
    pO = over_prob(R["total"], tot)
    fair = L.get("fairO", 0.5) if L.get("fairO") is not None else 0.5
    e = pO - fair
    return {"tot": tot, "pO": pO, "fairO": fair, "edge": e, "side": "Over" if e >= 0 else "Under",
            "lean": abs(e) >= LEAN, "proj": float(np.mean(R["total"]))}


def run_adaptive(sport, D, g, L=None, **kw):
    """Run the standard 50k full-game simulation. R['runs'] records the actual count."""
    return run(sport, D, g, L, n=GAME_RUNS, **kw)


# Which generation of each sport's simulator priced a row (saved with the bet, so the
# calibration refit can leave out results graded on an older generation).
SIM_VERSION = {"NBA": getattr(nba, "VERSION", 1), "NHL": getattr(nhl, "VERSION", 1),
               "NFL": getattr(nfl, "VERSION", 1)}


# ---- Better Bets: the full-roster sim as a check on every player prop the board has
def prop_checks(sport, rows, home_name, away_name, n=FIRST_RUNS, deep=DEEP_RUNS, ctx=None):
    """Adds r['rsim'] = {prob (this bet's side, %), median, runs} for player props the sim covers.
    Board pulls run FIRST_RUNS (10k) per game; if any prop is a close call at its price
    (common.close_call), the game is re-run DEEP_RUNS (100k) and those props are priced off
    the deeper run. The interactive Sim tab uses GAME_RUNS (50k) by default. The Sim tab still plays GAME_RUNS via run_adaptive.
    Returns the number of rows it priced."""
    if sport not in SPORTS:
        return 0
    keys = dfs.MARKET_KEY[sport]
    if not any(r["market"] in keys for r in rows):
        return 0
    D = data.load(sport)
    g = game_for(D, sport, home_name, away_name)
    if not g:
        return 0
    L = lines_from_rows(rows, home_name)
    line_out, starters, benched = lineup_roles(D, g, ctx)
    goalie = None
    if sport == "NHL":
        # ESPN's confirmed/probable starter, mapped onto the sim's goalie id.
        # Falls through to the goalie_ids stamped at load when the board has none.
        goalie = nhl.starters_from_context(D, g, ctx, home_name, away_name) or g.get("goalie_ids")

    def price(R, todo):
        by = {}
        for _, _, p, st in players(R):
            by.setdefault(norm(p["n"]), st)
        priced = []
        for r in todo:
            k = keys.get(r["market"])
            if not k or r["market"] in ("Moneyline",):
                continue
            st = by.get(norm(r.get("selection")))
            arr = dfs.arr_for(st, k) if st else None
            if arr is None or not len(arr):
                continue
            line = r.get("point")
            if line is None:
                if r["side"] not in ("Yes", "No"):
                    continue
                line = 0.5
            raw_over = over_prob(arr, float(line))
            p_over = dfs.calibrate(raw_over, k)
            over_side = r["side"] in ("Over", "Yes")
            p = p_over if over_side else 1 - p_over
            raw_side = raw_over if over_side else 1 - raw_over
            # Stamp the true pre-CAL raw (side % + over-space 0-1) and the
            # CAL bucket: prob_meta persists them so sim_cal can refit CAL
            # directly in over-space. Without these the refit starves --
            # it requires the saved bucket and never sees a usable row.
            r["rsim"] = {"prob": round(p * 100, 1), "median": round(median(arr), 1), "runs": int(len(arr)),
                         "src": "full rosters",
                         "raw_prob": round(raw_side * 100, 2),
                         "raw_over_prob": round(float(raw_over), 4),
                         "cal_bucket": k, "v": SIM_VERSION.get(sport, 1)}
            priced.append(r)
        return priced

    priced = price(run(sport, D, g, L, n=n, out=line_out, goalie=goalie,
                       starters=starters, benched=benched), rows)
    close = [r for r in priced if close_call(r["rsim"]["prob"] / 100, r.get("price"))]
    if close and deep > n:
        # The game was played again anyway, so every prop reads off it: pricing only the close
        # calls left one player's ladder split between two different sets of runs.
        price(run(sport, D, g, L, n=deep, out=line_out, goalie=goalie,
                  starters=starters, benched=benched), rows)
    return len(priced)
