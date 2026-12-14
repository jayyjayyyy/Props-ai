"""Underdog Flex: every Underdog line the sim covers, called Higher or Lower, and a suggested entry.
Same rules as Betting Sim: calibrated sim blended with the market (sportsbooks + Kalshi), a bar to clear,
at most 2 picks per game, never two picks that work against each other."""

import requests

from . import dfs, engine
from .common import GAME_RUNS, norm, over_prob, median

HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) BetterBetsAI", "Accept": "application/json"}
RANK = {"Strong": 0, "Lean": 1, "Check news": 2}


def pull_underdog(sport):
    err = None
    for u in dfs.UD_URLS:
        try:
            r = requests.get(u.format(sport=sport), headers=HEADERS, timeout=30)
            r.raise_for_status()
            P = dfs.parse_underdog(r.json(), sport)
            P["err"] = (f"no {sport} lines on the board right now" if not P["nsport"] else
                        f"{P['nsport']} {sport} lines, none for stats the sim covers" if not P["n"] else "")
            return P
        except Exception as e:
            err = e
    code = getattr(getattr(err, "response", None), "status_code", None)
    return {"byKey": {}, "n": 0, "err": f"couldn't reach Underdog ({f'HTTP {code}' if code else 'no connection'})"}


def pull_kalshi(sport):
    """Player-prop asks for the Flex scanner. Pages every market; a truncated pull is reported."""
    out, err = [], ""
    try:
        import kalshi_client
        quotes, warnings = kalshi_client.load(sport)
        inv = {name: k for name, k in dfs.MARKET_KEY.get(sport, {}).items()}
        for q in quotes:
            if q.get("kind") != "player" or q.get("line") is None or not q.get("yes_ask"):
                continue
            k = inv.get(q.get("market"))
            if not k:
                continue
            # `p` is the YES ask, not the bid/ask mid. `o` is the line from the title (20+ → 19.5).
            out.append({"t": norm(q.get("player")), "k": k, "o": q["line"], "p": q["yes_ask"], "id": q.get("ticker")})
        err = "; ".join(warnings)
        if not out and not err:
            err = f"no open {sport} player-prop markets"
    except Exception as e:
        code = getattr(getattr(e, "response", None), "status_code", None)
        err = f"couldn't reach Kalshi ({f'HTTP {code}' if code else 'no connection'})"
    return out, err


def _book_at(rows, name, k, sport, arr, line):
    """Sportsbooks' no-vig chance of Over at Underdog's line, from the pulled board (translated by the sim
    when the books hang a different number, never moved more than 15 points)."""
    if not rows:
        return None
    mk = next((m for m, kk in dfs.MARKET_KEY[sport].items() if kk == k), None)
    if not mk:
        return None
    nn = norm(name)
    cand = [r for r in rows if r["market"] == mk and not r.get("alt") and norm(r.get("selection")) == nn
            and r["side"] in ("Over", "Yes")]
    if not cand:
        return None
    r = cand[0]
    l = 0.5 if r.get("point") is None else float(r["point"])
    fo = r.get("prob_market", r["prob"]) / 100
    if abs(l - line) > max(1, 0.15 * abs(line)):
        return None
    t = dfs.sharp_at(arr, l, fo, line, k)
    return {"p": min(fo + 0.15, max(fo - 0.15, t)), "raw": fo, "l": l, "n": r.get("books") or 1,
            "oneSided": r["side"] == "Yes"}


def scan(sport, D, ud, ks, boards, n_pick=6, pays=None, hl=0.58, mw=0.60, n=GAME_RUNS, progress=None):
    """boards: {sim game id: (lines, board rows)}. Returns (found picks, suggested entry, games simulated)."""
    pays = pays or dfs.PAY[n_pick]
    cfg = {"need": dfs.flex_need(n_pick, pays), "hl": hl, "solo": 0.04}
    keys = dfs.KEYS_FOR[sport]
    nxt = {}
    for g in D["games"]:
        for t in (g["home"], g["away"]):
            nxt.setdefault(t, g["id"])
    games = [g for g in engine.slate(sport, D) if any(
        nxt.get(t) == g["id"] and any(ud.get(norm(p["n"]) + "|" + k) for p in D["players"].get(t, []) for k in keys)
        for t in (g["home"], g["away"]))]
    found = []
    for i, g in enumerate(games):
        if progress:
            progress(i, len(games), g)
        L, rows = boards.get(g["id"], ({}, []))
        R = engine.run(sport, D, g, L, n=n)
        for _, team, p, st in engine.players(R):
            if nxt.get(team) != g["id"]:
                continue
            for k in keys:
                u = ud.get(norm(p["n"]) + "|" + k)
                if not u:
                    continue
                arr = dfs.arr_for(st, k)
                if arr is None or not len(arr):
                    continue
                p_raw = over_prob(arr, u["line"])
                p_cal = dfs.calibrate(p_raw, k)
                kz = dfs.kalshi_at(ks, p["n"], k, u["line"]) if ks else None
                bk = _book_at(rows, p["n"], k, sport, arr, u["line"])
                m = dfs.market(bk, kz)
                p_over = p_cal if m is None else (1 - mw) * p_cal + mw * m
                c = dfs.call(p_over, u, m, cfg)
                if c["pick"]:
                    found.append({"g": g, "team": team, "p": p, "k": k, "u": u, "c": c, "pRaw": p_raw, "pCal": p_cal,
                                  "bk": bk, "kz": kz, "med": median(arr), "q": bool(p.get("q")) or p.get("st") == "Questionable",
                                  "inj": p.get("inj") or p.get("st") or "",
                                  "hv": dfs.hit_vec(arr, u["line"], c["side"]), "neg": [], "pos": []})
    found.sort(key=lambda x: (RANK[x["c"]["tier"]], -x["c"]["margin"]))
    r_of = {}
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            a, b = found[i], found[j]
            if a["g"]["id"] != b["g"]["id"] or len(a["hv"]) != len(b["hv"]):
                continue
            r = dfs.corr(a["hv"], b["hv"])
            if r is None:
                continue
            r_of[(i, j)] = r_of[(j, i)] = r
            if a["p"]["id"] == b["p"]["id"]:
                continue
            if r < -0.08:
                a["neg"].append(b["p"]["n"]); b["neg"].append(a["p"]["n"])
            elif r > 0.15:
                a["pos"].append(b["p"]["n"]); b["pos"].append(a["p"]["n"])
    entry = []
    for i, x in enumerate(found):
        if len(entry) >= n_pick:
            break
        if x["c"]["tier"] == "Check news":
            continue
        if sum(1 for e in entry if found[e]["g"]["id"] == x["g"]["id"]) >= 2 or \
                any(found[e]["p"]["id"] == x["p"]["id"] for e in entry) or \
                any(r_of.get((e, i), 0) < -0.05 for e in entry):
            continue
        entry.append(i)
    ent = [found[i] for i in entry]
    ev = dfs.entry_ev([x["c"]["p"] for x in ent], pays) if len(ent) == n_pick else None
    return found, ent, ev, len(games), cfg
