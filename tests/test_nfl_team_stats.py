"""NFL team-stats snapshot: seed integrity, lookup, dated notes, upload."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import auto_backfill as ab  # noqa: E402
import nfl_team_stats as nts  # noqa: E402

t = nts.teams()
assert len(t) == 32, len(t)
assert all(r["gp"] == 13 for r in t.values())
# run+pass plays == total plays; percentages sum to ~100
for r in t.values():
    assert abs(r["run_plays_per_game"] + r["pass_plays_per_game"]
               - r["plays_per_game"]) < 0.15, r
    assert abs(r["run_pct"] + r["pass_pct"] - 100) < 0.2, r
# spot values from the upload (neutral names: direction unlabeled)
sf = t["San Francisco 49ers"]
assert sf["pts_per_game"] == 30.5 and sf["pass_pct"] == 52.1
assert t["Indianapolis Colts"]["fantasy_all_per_game"] == 42.5

# lookup by abbr / name / nickname
assert nts.lookup("SF")["team"] == "San Francisco 49ers"
assert nts.lookup("WSH")["team"] == "Washington Commanders"
assert nts.lookup("49ers")["team"] == "San Francisco 49ers"
assert nts.lookup("Nope") is None and nts.lookup("") is None

avg = nts.league_averages(t)
assert 58 < avg["plays_per_game"] < 66 and 50 < avg["pass_pct"] < 62

# fresh note: pace/pass/pts only, no scored-vs-allowed claim
notes = nts.context_notes("KC", "SF", "Pass Yds",
                          game_time="2026-12-20T18:00:00Z", team_total=24.5)
assert len(notes) == 1 and "plays/gm" in notes[0] and "% pass" in notes[0]
assert "allowed" not in notes[0] and "scored" not in notes[0]
assert "24.5" in notes[0]
# stale snapshot suppressed; unknown opponent suppressed
assert nts.context_notes("KC", "SF", "Pass Yds",
                         game_time="2027-02-01T18:00:00Z") == []
assert nts.context_notes("KC", "XX", "Pass Yds",
                         game_time="2026-12-20T18:00:00Z") == []

# auto-upload unit wired, runs once via marker, stores settings JSON
assert "prior_nfl_teams" in ab.work_units()
saved = {}
assert nts.upsert_all(save_setting=saved.__setitem__) == 32
payload = json.loads(saved[nts.SETTING_KEY])
assert payload["snapshot_date"] == nts.SNAPSHOT_DATE
assert len(payload["teams"]) == 32
assert "allowed" in payload["direction"]  # inference labeled, not hidden

print("test_nfl_team_stats ok")
