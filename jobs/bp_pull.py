"""Save BettingPros projections (run by .github/workflows/bp-pull.yml a few times a day).

Collection only: rows go to props_bp_projections with the time they were
fetched, so scripts/bp_eval.py can later compare their pre-game numbers
with ours on graded props. Nothing here touches the board or a verdict.

Does nothing until BETTINGPROS_API_KEY is set (GitHub secret). Keeps under
the plan's daily request limit with a counter in props_settings.
Needs SUPABASE_URL, SUPABASE_KEY, BETTINGPROS_API_KEY.
"""
import os
os.environ.setdefault("PROPS_JOB", "1")
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bettingpros as bp  # noqa: E402
import core  # noqa: E402

SPORTS = [s.strip() for s in (os.environ.get("BP_SPORTS") or "NBA,NFL").split(",") if s.strip()]
DISCOVER_MIN_ROWS = 5   # an id that returns fewer props when probed is not worth a request a day
PAUSE_S = float(os.environ.get("BP_PAUSE_S") or 1.5)   # back-to-back calls got errors on Dec 19


def _our_lines(sports, now, sb):
    """(sport, pkey, market, line) we priced: upcoming saved boards plus two weeks of graded props."""
    from names import player_key
    out = []
    lo, hi = (now - timedelta(hours=6)).isoformat(), (now + timedelta(hours=40)).isoformat()
    for sport in sports:
        boards = sb("GET", "props_board", params={
            "select": "rows", "sport": f"eq.{sport}",
            "and": f"(commence_time.gte.{lo},commence_time.lte.{hi})", "limit": "40"}) or []
        for b in boards:
            for r in core.unpack_board_rows((b or {}).get("rows")) or []:
                if isinstance(r, dict) and r.get("point") is not None and r.get("selection"):
                    out.append({"sport": sport, "pkey": player_key(r["selection"]),
                                "market": r.get("market"), "line": r["point"]})
        since = (now - timedelta(days=14)).isoformat()
        got = _all(sb, "props_outcomes", {
            "select": "selection,market,point", "sport": f"eq.{sport}", "side": "eq.Over",
            "commence_time": f"gte.{since}", "order": "commence_time.desc,pick_key.asc"})
        out += [{"sport": sport, "pkey": player_key(g["selection"]), "market": g["market"],
                 "line": g["point"]} for g in got if g.get("point") is not None and g.get("selection")]
    return out


def _all(sb, table, params, cap=40000):
    """Every row of a read. Supabase returns at most 1000 per request, so a
    20,000 limit quietly meant an arbitrary 1,000 (Dec 23 2026 review)."""
    out = []
    while len(out) < cap:
        page = sb("GET", table, params={**params, "limit": "1000", "offset": str(len(out))}) or []
        if not isinstance(page, list):
            break
        out.extend(page)
        if len(page) < 1000:
            break
    return out


def _update_map(sports, now, sb, setting, save_setting):
    """Work out which of our markets each BettingPros id is, from three days of their rows."""
    since = (now - timedelta(days=3)).isoformat()
    ours = _our_lines(sports, now, sb)
    saved = bp.as_obj(setting(bp.SETTING_MAP))
    for sport in sports:
        theirs = _all(sb, bp.TABLE, {
            "select": "sport,market_id,pkey,line", "sport": f"eq.{sport}",
            "fetched_at": f"gte.{since}", "order": "fetched_at.desc,market_id.asc,pkey.asc,line.asc"})
        found = bp.infer_market_map([{**t, "line": float(t["line"])} for t in theirs],
                                    [o for o in ours if o["sport"] == sport])
        if found:
            saved = bp.merge_map(saved, sport, found)
    save_setting(bp.SETTING_MAP, saved)
    return saved


def run(now=None, fetch=bp.fetch, sb=None, setting=None, save_setting=None, discover=None):
    sb = sb or core.sb
    setting = setting or core.setting
    save_setting = save_setting or core.save_setting
    key = bp.api_key()
    if not key:
        print("BETTINGPROS_API_KEY not set: nothing to do")
        return {"saved": 0, "requests": 0, "skipped": "no key"}
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    stamp = now.replace(microsecond=0).isoformat()
    slot = now.strftime("%Y-%m-%dT%H")
    budget = bp.as_obj(setting(bp.SETTING_BUDGET))
    markets = bp.as_obj(setting(bp.SETTING_MARKETS))
    probe = bp.parse_range(os.environ.get("BP_DISCOVER", "") if discover is None else discover)
    saved = calls = 0
    errors = []
    seen = {}

    meta = {}

    day = bp.slate_date(now) if os.environ.get("BP_USE_DATE", "1") != "0" else None
    date_ok = {}   # sport -> False once a dated call came back empty (then ask without it)

    def one(sport, mid, pages=1):
        """Fetch up to `pages` pages of one market; rows saved, or None if the first call failed."""
        nonlocal budget, calls, saved
        got = None
        for page in range(1, pages + 1):
            if bp.budget_left(budget, today) <= 0:
                errors.append("daily request budget used up")
                break
            budget = bp.budget_spend(budget, today)
            if calls and PAUSE_S > 0 and fetch is bp.fetch:
                time.sleep(PAUSE_S)
            calls += 1
            try:
                kw = {} if page == 1 else {"page": page}
                if day and date_ok.get(sport, True) and fetch is bp.fetch:
                    kw["date"] = day
                payload = fetch(sport, mid, key, **kw)
                rows = bp.parse_props(payload, sport, stamp)
                if not rows and page == 1 and "date" in kw and sport not in date_ok:
                    # first dated call empty: the filter may not work that way; ask without it
                    date_ok[sport] = False
                    errors.append(f"{sport}: date filter returned nothing; asking without it")
                    if bp.budget_left(budget, today) <= 0:
                        break
                    budget = bp.budget_spend(budget, today)
                    calls += 1
                    time.sleep(PAUSE_S)
                    kw.pop("date")
                    payload = fetch(sport, mid, key, **kw)
                    rows = bp.parse_props(payload, sport, stamp)
                elif rows and "date" in kw:
                    date_ok[sport] = True
                meta[f"{sport} {mid} p{page}"] = bp.reply_meta(payload)
            except Exception as exc:  # one market failing never stops the rest
                code = getattr(exc, "status_code", None)
                errors.append(f"{sport} {mid} p{page}: {type(exc).__name__}" + (f" {code}" if code else ""))
                meta[f"{sport} {mid} p{page}"] = f"error {code or type(exc).__name__}"
                break
            for r in rows:
                r["slot"] = slot
            try:
                for i in range(0, len(rows), 500):
                    sb("POST", bp.TABLE, params={"on_conflict": "sport,market_id,pkey,line,slot"},
                       json=rows[i:i + 500], prefer="resolution=ignore-duplicates,return=minimal")
            except Exception as exc:  # a save failure must not crash the run:
                # the budget for requests already spent still has to be saved
                errors.append(f"{sport} {mid} save: {type(exc).__name__}")
                meta[f"{sport} {mid} p{page}"] = f"save error {type(exc).__name__}"
                break
            saved += len(rows)
            got = (got or []) + rows
            if len(rows) < 20:   # short page: nothing more (20 is the API's smallest page)
                break
        return got

    # Discovery: probe a range of ids once; keep the ones that answer with props.
    if probe:
        found = bp.as_obj(setting(bp.SETTING_DISCOVERY))
        for sport, ids in probe.items():
            counts = found.setdefault(sport, {})
            for mid in ids:
                rows = one(sport, mid)
                if rows is None:
                    continue
                counts[str(mid)] = len([r for r in rows if r["market_id"] == mid])
                seen.setdefault(sport, set()).add(mid)
            keep = sorted(int(k) for k, n in counts.items() if n >= DISCOVER_MIN_ROWS)
            if keep:
                markets[sport] = sorted(set(bp.market_ids(markets, sport)) | set(keep))
        found["_last_probe"] = {"at": stamp, "replies": meta, "errors": errors[:40]}
        save_setting(bp.SETTING_DISCOVERY, found)
        save_setting(bp.SETTING_MARKETS, markets)

    for sport in SPORTS:
        for mid in bp.market_ids(markets, sport):
            if mid not in seen.get(sport, ()):
                one(sport, mid, pages=bp.MAX_PAGES)
    save_setting(bp.SETTING_BUDGET, budget)
    mapped = {}
    if saved:
        try:
            mapped = _update_map(SPORTS, now, sb, setting, save_setting)
        except Exception as exc:  # the rows are saved; the map is redone next run
            errors.append(f"map: {type(exc).__name__}")
    print(f"BettingPros: {calls} requests, {saved} rows; markets {markets}; map {mapped}"
          + (f"; {'; '.join(errors)}" if errors else ""))
    return {"saved": saved, "requests": calls, "errors": errors, "markets": markets, "map": mapped}


if __name__ == "__main__":
    import sys
    _res = run() or {}
    # Spent requests and saved nothing: show red instead of a green run
    # that quietly did nothing (a missing table, a bad key).
    if _res.get("requests") and not _res.get("saved") and _res.get("errors"):
        sys.exit(1)
