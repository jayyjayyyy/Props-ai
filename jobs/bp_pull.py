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
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bettingpros as bp  # noqa: E402
import core  # noqa: E402

SPORTS = [s.strip() for s in (os.environ.get("BP_SPORTS") or "NBA,NFL").split(",") if s.strip()]


def run(now=None, fetch=bp.fetch, sb=None, setting=None, save_setting=None):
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
    budget = setting(bp.SETTING_BUDGET) or {}
    markets = setting(bp.SETTING_MARKETS)
    saved = calls = 0
    errors = []
    for sport in SPORTS:
        for mid in bp.market_ids(markets, sport):
            if bp.budget_left(budget, today) <= 0:
                errors.append("daily request budget used up")
                break
            budget = bp.budget_spend(budget, today)
            calls += 1
            try:
                rows = bp.parse_props(fetch(sport, mid, key), sport, stamp)
            except Exception as exc:  # one market failing never stops the rest
                errors.append(f"{sport} {mid}: {type(exc).__name__}")
                continue
            for r in rows:
                r["slot"] = slot
            for i in range(0, len(rows), 500):
                sb("POST", bp.TABLE, params={"on_conflict": "sport,market_id,pkey,line,slot"},
                   json=rows[i:i + 500], prefer="resolution=ignore-duplicates,return=minimal")
            saved += len(rows)
    save_setting(bp.SETTING_BUDGET, budget)
    print(f"BettingPros: {calls} requests, {saved} rows" + (f"; {'; '.join(errors)}" if errors else ""))
    return {"saved": saved, "requests": calls, "errors": errors}


if __name__ == "__main__":
    run()
