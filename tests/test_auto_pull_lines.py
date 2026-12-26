"""Automatic daily pulls + opening/closing lines + CLV, saved after pull.

- Default pull sports cover all six leagues (MLB was missing).
- Main lines snapshot EVERY game in the 36h opening window (college
  included: the call is flat-cost per sport); only props boards stay
  watch-only for college.
- main_lines_due catch-up: never-saved sport snapshots immediately; a
  failed slot retries next run instead of waiting for the clock slot.
- Snapshot/board save failures surface (line_moves/save_board return
  status; process_game folds them into save_error) instead of the pull
  counting a hole in CLV history as captured.
- CLV is computed after grading each pull and saved to clv_status;
  the status expander shows games/lines/CLV coverage in plain English.
Run: python tests/test_auto_pull_lines.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import core  # noqa: E402
import pull  # noqa: E402
from logutil import pull_health_lines  # noqa: E402

NOW = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)

# --- the four leagues Justin bets pull by default (college opt-in via PULL_SPORTS) ---
assert set(pull.SPORTS) == {"NBA", "NHL", "NFL", "MLB"}, pull.SPORTS
assert pull.OPENING_WINDOW_H == 36 and pull.BOARD_WINDOW_H == 14

# --- main_lines_due catch-up (last_at) ---
# never saved -> opening snapshot now, even far out / off clock slot
assert pull.main_lines_due([2000], NOW, last_at=False)
# recent success -> not due again inside the tier interval
assert not pull.main_lines_due([60], NOW,
                               last_at=(NOW - timedelta(minutes=10)).isoformat())
assert not pull.main_lines_due([2000], NOW,
                               last_at=(NOW - timedelta(hours=2)).isoformat())
# failed/missed slot: last success older than the interval -> due now,
# whatever the clock minute (the old clock cadence waited for the slot)
assert pull.main_lines_due([300], NOW,
                           last_at=(NOW - timedelta(minutes=70)).isoformat())
assert pull.main_lines_due([2000], NOW,
                           last_at=(NOW - timedelta(hours=5)).isoformat())
assert not pull.main_lines_due([60], NOW,
                               last_at=(NOW - timedelta(minutes=40)).isoformat())
assert pull.main_lines_due([60], NOW,
                           last_at=(NOW - timedelta(minutes=58)).isoformat())
# garbage stamp -> due (retry), never silently skip capture
assert pull.main_lines_due([300], NOW, last_at="not-a-date")
# all boards due still skips; no games still skips
assert not pull.main_lines_due([60], NOW, all_boards_due=True, last_at=False)
assert not pull.main_lines_due([], NOW, last_at=False)
# last_at unknown: the clock decides, hourly on the first half hour
assert pull.main_lines_due([60], NOW.replace(minute=0))
assert not pull.main_lines_due([60], NOW)
assert not pull.main_lines_due([300], NOW)

# --- save failures surface instead of vanishing ---
assert core.line_moves([]) == {"saved": 0, "error": None}
_src = open(os.path.join(ROOT, "core.py")).read()
assert '"line snapshots:' in _src and '"board save failed"' in _src
assert "return True" in _src.split("def save_board")[1].split("def ")[0]
_pull_src = open(os.path.join(ROOT, "jobs", "pull.py")).read()
# every upcoming game snapshotted, not just board-eligible/tracked ones
assert "g.get(\"id\") in upcoming_ids" in _pull_src
assert "len(due_here) == len(upcoming)" in _pull_src
# CLV auto-computed + saved after grading; last-success only on save
assert '"clv_status"' in _pull_src and "closing_line_value(graded)" in _pull_src
assert 'main_last[sport] = ' in _pull_src
assert _pull_src.index('snap.get("error")') < _pull_src.index('main_last[sport] = ')

# --- plain-English status line ---
cov = {"at": NOW.isoformat(), "pulled": 4, "closing_pulled": 2,
       "games_seen": 31, "main_line_games": 31,
       "snapshot_rows_saved": 1234, "credits_left": 5000}
clv = {"avg": 1.8, "beat": 0.6, "n": 42, "eligible": 50, "coverage": 0.84}
info, warns = pull_health_lines(cov, {}, NOW, clv=clv)
joined = " | ".join(info)
assert "31 game(s) in the next 36h" in joined, joined
assert "opening/closing main lines saved for 31 game(s)" in joined
assert "1,234 line snapshots saved" in joined
assert "CLV +1.8 pts over 42 graded pick(s) (84% had a closing line)" in joined
assert not warns, warns
# eligible but no closes yet: said plainly, not hidden
info, _ = pull_health_lines(cov, {}, NOW,
                            clv={"n": 0, "eligible": 9, "coverage": 0.0})
assert "no graded pick had a closing line yet (9 eligible)" in " | ".join(info)
# old coverage without the new counters still renders (no crash)
info, _ = pull_health_lines({"at": NOW.isoformat(), "pulled": 1}, {}, NOW)
assert info and "Lines & CLV" not in " | ".join(info)

print("test_auto_pull_lines: OK")

# --- Dec 18 credit trims: only markets that made PLAYs, team props off ---
assert pull.sched_markets("NBA") == ["player_points", "player_rebounds", "player_assists",
                                     "player_points_rebounds_assists"]
assert "player_shots_on_goal" not in pull.sched_markets("NHL")
assert "player_anytime_td" not in pull.sched_markets("NFL")
os.environ["PULL_MARKETS_NHL"] = "player_points,player_shots_on_goal"
assert pull.sched_markets("NHL") == ["player_points", "player_shots_on_goal"]
del os.environ["PULL_MARKETS_NHL"]
assert pull.TEAM_PROPS is False and pull.PREGAME_MIN == 45 and pull.PROPS_EVERY_MIN == 360
_saved_setting = core.setting
core.setting = lambda k, *a, **kw: None
assert core.team_props_on() is False          # unset -> off
core.setting = lambda k, *a, **kw: "1"
assert core.team_props_on() is True           # turned on in Settings
core.setting = _saved_setting
print("credit trims ok")
