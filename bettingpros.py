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
SETTING_MAP = "bp_market_map_v1"         # {"NBA": {"157": "Rebounds"}, ...}, worked out by matching lines
SETTING_DISCOVERY = "bp_discovery_v1"    # {"NFL": {"101": 37, ...}}: props each id returned when probed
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


def as_obj(v):
    """A saved setting as a dict: props_settings can hand values back as JSON text."""
    if isinstance(v, str):
        import json as _json
        try:
            v = _json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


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
        # One count per (their row, our market): our boards repeat the same
        # player/line across sides, alts and days, and counting repeats let
        # a single their-row clear min_matches on its own (Dec 20 audit).
        matched = {mkt for mkt, line in ours.get((b["sport"], b["pkey"]), [])
                   if abs(line - b["line"]) <= 0.5}
        for mkt in matched:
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


def parse_range(spec):
    """"NFL:95-130,NBA:150-165" -> {"NFL": [95..130], "NBA": [150..165]}; bad parts skipped."""
    out = {}
    for part in (spec or "").split(","):
        if ":" not in part:
            continue
        sport, rng = part.split(":", 1)
        lo, _, hi = rng.partition("-")
        if lo.strip().isdigit() and (hi or lo).strip().isdigit():
            a, b = int(lo), int(hi or lo)
            if 0 < a <= b and b - a <= 60:
                out.setdefault(sport.strip().upper(), []).extend(range(a, b + 1))
    return out


def merge_map(saved, sport, found):
    """Saved market map with this sport's newly matched ids added (strings as keys)."""
    out = {k: dict(v) for k, v in (saved or {}).items() if isinstance(v, dict)}
    out.setdefault(sport, {}).update({str(k): v for k, v in found.items()})
    return out


def lookup_index(rows, market_map):
    """{(sport, our market, pkey, line): latest row} for showing their pick on a card."""
    idx = {}
    for r in rows:
        mkt = (market_map.get(r.get("sport")) or {}).get(str(r.get("market_id")))
        if not mkt or r.get("line") is None:
            continue
        k = (r["sport"], mkt, r.get("pkey"), float(r["line"]))
        if k not in idx or str(r.get("fetched_at")) > str(idx[k].get("fetched_at")):
            idx[k] = r
    return idx


def card_note(card, idx):
    """Short text for a prop card, or "" when BettingPros has nothing on this exact line."""
    try:
        k = (card.get("sport"), card.get("market"), player_key(card.get("selection") or ""),
             float(card.get("point")))
    except (TypeError, ValueError):
        return ""
    b = idx.get(k)
    if not b or b.get("rec_side") not in ("over", "under") or b.get("prob") is None:
        return ""
    side = (card.get("side") or "").lower()
    rec = b["rec_side"]
    stars = f" · {int(b['bet_rating'])}/5" if b.get("bet_rating") is not None else ""
    agree = "agrees" if side == rec else "leans the other way" if side in ("over", "under") else ""
    return (f"BettingPros: {rec.title()} {b['prob'] * 100:.0f}%{stars}"
            + (f" ({agree})" if agree else ""))


def reply_meta(payload, limit=400):
    """The reply's fields other than props (paging hints), as short text, for the discovery log."""
    if not isinstance(payload, dict):
        return ""
    import json as _json
    meta = {k: v for k, v in payload.items() if k != "props"}
    return _json.dumps(meta, default=str)[:limit]


PULL_WINDOW_H = 48  # a pull more than this before tip is for an earlier game
PAGE_SIZE = 100   # the API defaults to 20 a page (its reply echoes limit and page)
MAX_PAGES = 3


def slate_date(now_utc):
    """The day whose games a pull is for, in Eastern time: from 9 PM on, that is tomorrow."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    et = now_utc.astimezone(ZoneInfo("America/New_York"))
    return (et + timedelta(days=1 if et.hour >= 21 else 0)).strftime("%Y-%m-%d")


def fetch(sport, market_id, key, timeout=20, page=None, limit=PAGE_SIZE, date=None):
    """One /v3/props call (market_id None asks without one). Raises on HTTP errors; never logs the key."""
    import requests
    params = {"sport": sport}
    if market_id is not None:
        params["market_id"] = market_id
    if page:
        params["page"] = page
    if limit:
        params["limit"] = limit
    if date:
        params["date"] = date
    r = requests.get(API_URL, params=params, headers={"x-api-key": key}, timeout=timeout)
    if r.status_code >= 400:
        err = requests.HTTPError(f"BettingPros HTTP {r.status_code}", response=r)
        err.status_code = r.status_code
        raise err
    return r.json()


def history_index(rows, market_map):
    """{(sport, our market, pkey, line): [(fetched_at, over chance), ...] oldest first}."""
    idx = {}
    for r in rows:
        mkt = (market_map.get(r.get("sport")) or {}).get(str(r.get("market_id")))
        p = over_prob(r)
        if not mkt or p is None or r.get("line") is None or not r.get("fetched_at"):
            continue
        idx.setdefault((r["sport"], mkt, r.get("pkey"), float(r["line"])), []).append(
            (str(r["fetched_at"]).replace(" ", "T"), p))
    for v in idx.values():
        v.sort()
    return idx


def over_before(idx, row):
    """BettingPros' Over chance on this graded row's exact line, from their last pull before tip."""
    try:
        k = (row.get("sport"), row.get("market"), player_key(row.get("selection") or ""),
             float(row.get("point")))
    except (TypeError, ValueError):
        return None
    tip = str(row.get("commence_time") or "").replace(" ", "T")
    if not tip:
        return None
    from datetime import datetime
    try:
        t_tip = datetime.fromisoformat(tip.replace("Z", "+00:00"))
    except ValueError:
        return None
    from datetime import timedelta, timezone
    if t_tip.tzinfo is None:
        t_tip = t_tip.replace(tzinfo=timezone.utc)
    # Only a pull for THIS game: the same player often has the same line
    # in an earlier game, and with no lower bound that older game's pick
    # stood in for this one in the BP_SHARE fit.
    oldest = t_tip - timedelta(hours=PULL_WINDOW_H)
    best = None
    for at, p in idx.get(k, []):
        try:
            t = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if oldest <= t < t_tip:
            best = p
    return best
