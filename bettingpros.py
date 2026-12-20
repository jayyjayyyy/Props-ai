"""BettingPros projections, saved beside our own numbers so the learner can test them.

What the API gives (https://www.bettingpros.com/api-data/, checked Dec 19 2026):
GET https://api.bettingpros.com/v3/props?sport=NBA&market_id=157 with an
x-api-key header returns {"props": [...]}, each prop carrying market_id,
participant.name, over.line / over.odds and a projection block (value, diff,
recommended_side, probability, expected_value, bet_rating). Free and Plus
plans allow 100 requests a day, Elite 1,000; on Free the pick fields come
back gated (empty). There is no historical endpoint, so nothing can be
backtested: the only way to learn whether their numbers help is to save
them now and compare once our props are graded (scripts/bp_eval.py).

Market ids: the docs show only 157 as an example and never say which
market an id is. We do not guess. Rows are saved with the raw market_id, and
infer_market_map() works out each id's market by checking which of our
markets carries the same lines for the same players.

Nothing here changes a probability or a verdict. This is collection only.
Pure parsing and matching live here; the network call is fetch().
"""
import math
import os

from names import player_key

API_URL = "https://api.bettingpros.com/v3/props"
SETTING_MARKETS = "bp_market_ids_v1"     # {"NBA": [157, ...], "NFL": [...]}
SETTING_BUDGET = "bp_request_budget_v1"  # {"day": "YYYY-MM-DD", "used": n}
DEFAULT_MARKETS = {"NBA": [157]}         # the one id the docs show
DAILY_CAP = 90                           # under the Free/Plus 100 a day, room for retries
TABLE = "props_bp_projections"


def api_key(env=None):
    env = os.environ if env is None else env
    return (env.get("BETTINGPROS_API_KEY") or "").strip()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _prob(v):
    """Probability as 0-1 whether the API sends 0.57 or 57."""
    f = _num(v)
    if f is None:
        return None
    if f > 1:
        f /= 100.0
    return f if 0 < f < 1 else None


def parse_props(payload, sport, fetched_at):
    """Rows for props_bp_projections from one /v3/props reply. Skips anything malformed."""
    props = payload.get("props") if isinstance(payload, dict) else None
    out = []
    for p in props if isinstance(props, list) else []:
        if not isinstance(p, dict):
            continue
        part = p.get("participant") if isinstance(p.get("participant"), dict) else {}
        name = (part.get("name") or "").strip()
        over = p.get("over") if isinstance(p.get("over"), dict) else {}
        under = p.get("under") if isinstance(p.get("under"), dict) else {}
        proj = p.get("projection") if isinstance(p.get("projection"), dict) else {}
        line = _num(over.get("line"))
        if line is None:
            line = _num(under.get("line"))
        mid = p.get("market_id")
        if not name or line is None or mid is None:
            continue
        side = (proj.get("recommended_side") or "").strip().lower() or None
        out.append({
            "sport": sport,
            "market_id": int(mid) if str(mid).isdigit() else None,
            "player": name,
            "pkey": player_key(name),
            "line": line,
            "over_odds": _num(over.get("odds")),
            "under_odds": _num(under.get("odds")),
            "proj_value": _num(proj.get("value")),
            "proj_diff": _num(proj.get("diff")),
            "rec_side": side if side in ("over", "under") else None,
            "prob": _prob(proj.get("probability")),
            "ev": _num(proj.get("expected_value")),
            "bet_rating": _num(proj.get("bet_rating")),
            "fetched_at": fetched_at,
        })
    return [r for r in out if r["market_id"] is not None]


def over_prob(row):
    """Their chance the Over hits, from the recommended side and its probability."""
    p = row.get("prob")
    if p is None or row.get("rec_side") not in ("over", "under"):
        return None
    return p if row["rec_side"] == "over" else 1 - p


def budget_left(state, today, cap=DAILY_CAP):
    used = state.get("used", 0) if isinstance(state, dict) and state.get("day") == today else 0
    return max(cap - int(used or 0), 0)


def budget_spend(state, today, n=1):
    used = state.get("used", 0) if isinstance(state, dict) and state.get("day") == today else 0
    return {"day": today, "used": int(used or 0) + n}


def market_ids(setting_value, sport):
    """Market ids to ask for: the saved list if there is one, else the documented example."""
    if isinstance(setting_value, dict) and isinstance(setting_value.get(sport), list):
        ids = [int(x) for x in setting_value[sport] if str(x).isdigit()]
        if ids:
            return ids
    return list(DEFAULT_MARKETS.get(sport, []))


def infer_market_map(bp_rows, our_rows, min_matches=15, min_lead=2.0):
    """{market_id: our market name} where their lines agree with ours.

    our_rows: dicts with sport, pkey, market, line from our saved boards. For
    each BettingPros id we count, per our market, how many of their
    (player, line) pairs we also offered at the same line (within half a
    point). An id is mapped only when its top market has at least
    min_matches and at least min_lead times the runner-up. Low lines (2.5,
    3.5) repeat across stats by chance, so a share rule fails on real data:
    the first real pull (Dec 19) matched id 157 to Rebounds 26 times,
    Assists 7, Points 6.
    """
    ours = {}
    for r in our_rows:
        if r.get("line") is None or not r.get("pkey"):
            continue
        ours.setdefault((r.get("sport"), r["pkey"]), []).append((r["market"], float(r["line"])))
    counts = {}
    for b in bp_rows:
        for mkt, line in ours.get((b["sport"], b["pkey"]), []):
            if abs(line - b["line"]) <= 0.5:
                counts.setdefault(b["market_id"], {}).setdefault(mkt, 0)
                counts[b["market_id"]][mkt] += 1
    out = {}
    for mid, by in counts.items():
        ranked = sorted(by.items(), key=lambda kv: -kv[1])
        best, n = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        if n >= min_matches and n >= min_lead * second:
            out[mid] = best
    return out


def fetch(sport, market_id, key, timeout=20):
    """One /v3/props call. Raises on HTTP errors; never logs the key."""
    import requests
    r = requests.get(API_URL, params={"sport": sport, "market_id": market_id},
                     headers={"x-api-key": key}, timeout=timeout)
    if r.status_code >= 400:
        raise requests.HTTPError(f"BettingPros HTTP {r.status_code}", response=r)
    return r.json()
