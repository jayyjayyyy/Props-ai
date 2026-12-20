"""Does BettingPros know anything we don't? python scripts/bp_eval.py [SPORT] [DAYS]

Joins graded Over props (props_outcomes) with the last BettingPros
projection fetched before tip (props_bp_projections), working out which of
our markets each BettingPros market id is from matching lines. Then scores,
on the same props:
  ours        our probability (prob)
  books       the no-vig book probability (market_prob)
  bp          BettingPros' chance of the Over
  blend       ours and bp averaged
Brier score, lower is better, with a game-blocked bootstrap 95% interval on
the difference against ours. A blend is worth wiring into the learner only
if its interval sits clearly below zero on a few hundred games.

Needs SUPABASE_URL and SUPABASE_KEY (read only).
"""
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")
import bettingpros as bp  # noqa: E402
from names import player_key  # noqa: E402


def _ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def join(outcomes, bp_rows, market_map):
    """Pairs (outcome row, bp over-prob) using the last bp row fetched before tip."""
    by = {}
    for b in bp_rows:
        mkt = market_map.get(b["market_id"])
        if mkt is None:
            continue
        by.setdefault((b["sport"], mkt, b["pkey"], float(b["line"])), []).append(b)
    out = []
    for o in outcomes:
        cand = by.get((o["sport"], o["market"], player_key(o["selection"]), float(o["point"])), [])
        tip = _ts(o["commence_time"])
        before = [b for b in cand if _ts(b["fetched_at"]) < tip]
        if not before:
            continue
        b = max(before, key=lambda r: _ts(r["fetched_at"]))
        p = bp.over_prob(b)
        if p is not None:
            out.append((o, p))
    return out


def score(pairs, n_boot=1000, seed=1):
    """{name: (brier, diff vs ours, lo, hi)} with games resampled as blocks."""
    preds = {
        "ours": lambda o, p: float(o["prob"]),
        "books": lambda o, p: float(o["market_prob"]) if o.get("market_prob") is not None else None,
        "bp": lambda o, p: p,
        "blend": lambda o, p: (float(o["prob"]) + p) / 2,
    }
    res = {}
    for name, f in preds.items():
        games = {}
        for o, p in pairs:
            q = f(o, p)
            if q is None:
                continue
            y = 1.0 if o["result"] == "win" else 0.0
            base = (float(o["prob"]) - y) ** 2
            games.setdefault(o["event_id"], []).append(((q - y) ** 2, (q - y) ** 2 - base))
        rows = [x for g in games.values() for x in g]
        if not rows:
            continue
        keys = list(games)
        rng = random.Random(seed)
        bs = []
        for _ in range(n_boot):
            pick = [games[rng.choice(keys)] for _ in keys]
            n = sum(len(g) for g in pick)
            bs.append(sum(d for g in pick for _, d in g) / n)
        bs.sort()
        res[name] = (sum(b for b, _ in rows) / len(rows), sum(d for _, d in rows) / len(rows),
                     bs[int(0.025 * n_boot)], bs[int(0.975 * n_boot) - 1], len(rows), len(keys))
    return res


def _read(table, params):
    import core
    out, off = [], 0
    while True:
        chunk = core.sb("GET", table, params={**params, "limit": 1000, "offset": off}) or []
        out += chunk
        if len(chunk) < 1000:
            return out
        off += 1000


def main(sport="NBA", days=30):
    since = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat()
    bp_rows = _read(bp.TABLE, {"sport": f"eq.{sport}", "fetched_at": f"gte.{since}"})
    if not bp_rows:
        print("No BettingPros rows saved yet. Is BETTINGPROS_API_KEY set and the job running?")
        return
    outs = _read("props_outcomes", {
        "sport": f"eq.{sport}", "side": "eq.Over", "result": "in.(win,loss)",
        "commence_time": f"gte.{since}",
        "select": "event_id,sport,market,selection,point,prob,market_prob,result,commence_time"})
    ours = [{"sport": o["sport"], "pkey": player_key(o["selection"]), "market": o["market"],
             "line": o["point"]} for o in outs if o.get("point") is not None]
    mmap = bp.infer_market_map(bp_rows, ours)
    print(f"{sport}: {len(bp_rows)} BettingPros rows, market ids matched: {mmap or 'none yet'}")
    pairs = join([o for o in outs if o.get("point") is not None and o.get("prob") is not None],
                 bp_rows, mmap)
    gated = sum(1 for b in bp_rows if b.get("prob") is None)
    if gated == len(bp_rows):
        print("Every row has no probability: the plan's picks are gated (Free tier). Need Plus or Elite.")
    res = score(pairs)
    if not res:
        print("No graded props matched yet.")
        return
    for name, (brier, d, lo, hi, n, g) in res.items():
        print(f"  {name:6s} Brier {brier:.4f}   vs ours {d:+.4f} [{lo:+.4f}, {hi:+.4f}]   {n} props, {g} games")


if __name__ == "__main__":
    main(*(sys.argv[1:3]))
