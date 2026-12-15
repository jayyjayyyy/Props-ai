"""Five-week stats backfill job (manual / one-off; not on a schedule).

Thin wrapper around backfill_5wk.py so it sits next to jobs/pull.py and
jobs/grade.py. Stats and results only -- no Odds API key, no credits, no
historical odds/CLV. Needs SUPABASE_URL / SUPABASE_KEY unless --dry-run,
and supabase/backfill_5wk.sql run once in the Supabase SQL editor.

  python jobs/backfill.py --dry-run --league NBA --weeks 5
  python jobs/backfill.py --weeks 5
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import backfill_5wk  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(backfill_5wk.main())
