"""Credit cadence + pull-health surface + Record column trim.

- region_count: credit estimates counted characters of "us,eu" (5)
  instead of regions (2), blocking pulls ~2.5x early.
- main_lines_due: far-out main-lines snapshots hourly/4-hourly, closing
  window hourly, skipped when every game gets a board anyway.
- scheduled_every_min: unset/all-day reuse no longer means a 24h board
  cadence (the 11h-old board).
- pull_health_lines: write-only pull_coverage/feeds_snapshot become a
  quiet info line + warnings only for real problems.
- RECORD_PICK_COLS: Record reads named columns, not select=*.
Run: python tests/test_credit_health.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import core  # noqa: E402
import pull  # noqa: E402
from logutil import pull_health_lines  # noqa: E402

# --- region_count ---
assert core.region_count(False, False) == 1
# Sharp on: the 10 prop books are named, which bills as ONE region (was 2 for "us,eu")
assert core.regions_for(True, False).startswith("books:")
assert len(core.PROP_BOOKS) == 10 and "pinnacle" in core.PROP_BOOKS
assert core.region_count(True, False) == 1
assert core.region_count(True, True) == 2       # 16 books -> 2 groups (was 3 regions)
assert core.scope_params(core.regions_for(True, False)) == {"bookmakers": ",".join(core.PROP_BOOKS)}
assert core.scope_params("us") == {"regions": "us"}
assert "regions" not in core.scope_params(core.regions_for(True, True))
# Kill switch restores the old regions behaviour
core.BY_BOOKS = False
assert core.regions_for(True, False) == "us,eu" and core.region_count(True, False) == 2
assert core.region_count(True, True) == 3
assert core.scope_params(core.regions_for(True, False)) == {"regions": "us,eu"}
core.BY_BOOKS = True

# --- main_lines_due ---
def at(hour, minute):
    return datetime(2026, 12, 15, hour, minute, tzinfo=timezone.utc)

# inside 8h: hourly, the last 3 hours too (the closing board saves main lines itself)
assert pull.main_lines_due([60], at(23, 0))
assert not pull.main_lines_due([60], at(23, 30))
assert not pull.main_lines_due([180], at(23, 30))
assert pull.main_lines_due([300], at(20, 0))
assert not pull.main_lines_due([300], at(20, 30))
# >8h: every 4h on the hour
assert pull.main_lines_due([700], at(16, 0))
assert not pull.main_lines_due([700], at(17, 0))
assert not pull.main_lines_due([700], at(16, 30))
# nearest game decides; started games ignored; none -> no spend
assert pull.main_lines_due([700, 90], at(17, 0))
assert not pull.main_lines_due([-10], at(17, 0))
assert not pull.main_lines_due([], at(17, 0))
# every soon game getting a board: board snapshots main markets itself
assert not pull.main_lines_due([60], at(23, 0), all_boards_due=True)

# --- scheduled_every_min ---
assert pull.scheduled_every_min(240, 10 ** 6) == 240   # unset/all-day
assert pull.scheduled_every_min(240, None) == 240
assert pull.scheduled_every_min(240, 360) == 360       # explicit 6h reuse
assert pull.scheduled_every_min(240, 45) == 240        # floor is PROPS_EVERY
assert pull.scheduled_every_min(240, 720) == 720
assert pull.scheduled_every_min(240, 721) == 240
assert pull.scheduled_every_min(120, 10 ** 6) == 120   # env override wins

# --- pull_health_lines ---
NOW = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)
cov = {"at": (NOW - timedelta(minutes=12)).isoformat(), "pulled": 8,
       "closing_pulled": 3, "not_due": 2, "main_lines_skipped": 4,
       "credits_left": 6755, "skipped_credit": 0, "failed": 0,
       "closing_due": 3}
info, warns = pull_health_lines(cov, {"failures": 0}, NOW)
assert len(info) == 1 and "12m ago" in info[0] and "8 boards pulled" in info[0]
assert "3 closing" in info[0] and "6,755 credits left" in info[0]
assert warns == [], warns

bad = {**cov, "skipped_credit": 2, "failed": 1, "closing_pulled": 0}
info, warns = pull_health_lines(bad, {"failures": 2}, NOW)
assert any("skipped" in w and "credits" in w for w in warns)
assert any("failed" in w for w in warns)
assert any("closing board" in w for w in warns)
assert any("2 failure" in w for w in warns)

# stale coverage warns in the cron window, not overnight (by design)
stale = {**cov, "at": (NOW - timedelta(hours=3)).isoformat()}
_, warns = pull_health_lines(stale, None, NOW)
assert any("coverage is 180 min old" in w for w in warns)
morning = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)  # 5am ET
stale_am = {**cov, "at": (morning - timedelta(hours=3)).isoformat()}
_, warns = pull_health_lines(stale_am, None, morning)
assert not any("coverage" in w for w in warns), warns

# garbage / missing settings never crash or warn
assert pull_health_lines(None, None, NOW) == ([], [])
assert pull_health_lines("not json", 42, NOW) == ([], [])
info, warns = pull_health_lines('{"pulled": 1, "credits_left": "x"}', None, NOW)
assert info and "1 board pulled" in info[0] and warns == []

# --- Record column trim (source-level: app.py needs streamlit) ---
src = open(os.path.join(ROOT, "app.py")).read()
assert "RECORD_PICK_COLS" in src
cols = src.split("RECORD_PICK_COLS = (", 1)[1].split(")", 1)[0]
for needed in ("prob", "verdict", "result", "price", "market", "event_id",
               "commence_time", "model_checks", "book_probs", "actual",
               "board_pulled_at", "selection", "side", "point", "id", "game"):
    assert needed in cols, needed
assert '"select": RECORD_PICK_COLS' in src

print("test_credit_health: all passed")
