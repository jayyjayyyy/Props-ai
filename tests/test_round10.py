"""Round 10: team shooting luck pulled harder toward the league, and the hockey backtest tool."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bsim import nhl  # noqa: E402
import nhl_backtest as bt  # noqa: E402

HDR = ("home_away,team_id,team_abbrev,team_name,goals,shots_on_goal,pim,hits,blocked_shots,giveaways,"
       "takeaways,power_play_goals,faceoff_win_pctg,saves,save_pctg,goals_against,game_id,season,game_date")


def _team_csv(n=40):
    rows = [HDR]
    for i in range(n):
        gid, d = f"2025020{i:03d}", f"2025-{10 + i // 28:02d}-{1 + i % 28:02d}"
        # HOT scores on 14% of its shots, COLD on 8%; both take 30 shots.
        rows.append(f"home,1,HOT,Hot,{4 if i % 2 else 5},30,8,0,0,0,0,1,50,0,0,0,{gid},2025,{d}")
        rows.append(f"away,2,CLD,Cold,{2 if i % 2 else 3},30,8,0,0,0,0,1,50,0,0,0,{gid},2025,{d}")
    return "\n".join(rows) + "\n"


def test_team_shooting_is_pulled_most_of_the_way_to_the_league():
    csv = {"team": _team_csv(), "skater": "player_id,game_id,game_date\n", "goalie": "player_id,game_id,game_date\n",
           "sched": "game_id,game_type\n"}
    loose = nhl.build(csv, today="2026-01-01", sh_prior=400)
    tight = nhl.build(csv, today="2026-01-01")
    lg = tight["lg"]["sh"]
    gap = lambda D: D["teams"]["HOT"]["sh"] - lg
    assert nhl.TEAM_SH_PRIOR == 2000
    assert 0 < gap(tight) < 0.6 * gap(loose)
    # 1,200 shots in, a hot team keeps well under half its edge.
    raw = sum(4 if i % 2 else 5 for i in range(40)) / 1200 - lg
    assert gap(tight) < 0.45 * raw


def test_backtest_windows_and_scores():
    csv = {"team": _team_csv(60)}
    w = list(bt.windows(csv, days=14, start_after=30))
    assert w and all(g["home"]["game_date"] >= d for d, gs in w for g in gs)
    rows = [(0.7, True, 6.0, 7, 0.6, 0.45), (0.4, False, 5.5, 4, 0.5, 0.35),
            (0.6, False, 6.2, 6, 0.55, 0.4), (0.55, True, 6.0, 5, 0.52, 0.38)]
    s = bt.score(rows)
    assert s["games"] == 4 and abs(s["brier"] - (0.09 + 0.16 + 0.36 + 0.2025) / 4) < 1e-9
    assert s["home_win_real"] == 0.5 and "fav0.60-1.00" in s
