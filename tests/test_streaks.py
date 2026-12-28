"""Streaks page: runs at a line, hit rates, milestones, defense and team tables, and the drawn page."""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import live_scores  # noqa: E402
import streaks as s  # noqa: E402

TEAMS = ["Boston Celtics", "New York Knicks", "Denver Nuggets", "Los Angeles Lakers", "Miami Heat", "Utah Jazz",
         "Chicago Bulls", "Phoenix Suns", "Orlando Magic", "Atlanta Hawks", "Detroit Pistons", "Houston Rockets"]


def _log(who, team, opp, day, pts, home=True, pos="G", **stats):
    return {"espn_event_id": f"{day}-{min(team, opp)}", "game_date": f"2026-12-{day:02d}T00:00:00+00:00",
            "player_key": who.lower(), "player_name": who, "position": pos, "team": team, "team_abbr": team[:3].upper(),
            "opponent": opp, "opponent_abbr": opp[:3].upper(), "home_away": "home" if home else "away",
            "stats": {"points": str(pts), "rebounds": "5", "assists": "4", **stats}}


def _index(points=(10, 30, 12, 26, 27, 25, 28, 31, 26, 29, 27, 26)):
    logs = [_log("Al Ace", TEAMS[0], TEAMS[1 + i % 11], i + 1, p, home=i % 2 == 0) for i, p in enumerate(points)]
    for t, team in enumerate(TEAMS):   # one more scorer per team, so every defense has games
        logs += [_log(f"P {t}", team, TEAMS[(t + d) % 12], d, 10 + (t + d) % 12) for d in range(1, 12)]
    return s.build_index([s.slim_log(r, "NBA") for r in reversed(logs)])


def _row(**kw):
    return {"sport": "NBA", "event_id": "e", "selection": "Al Ace", "market": "Points", "side": "Over", "point": 24.5,
            "price": -110, "book": "FanDuel", "home": TEAMS[0], "away": TEAMS[1], "prob": 56, **kw}


def test_a_run_counts_back_from_the_newest_game_and_skips_pushes():
    assert s.run_at([30, 10, 25, 26], 24.5) == ("Over", 2)
    assert s.run_at([30, 10, 25, 20, 26], 20) == ("Over", 2)
    assert s.run_at([30, 3, 4], 9.5) == ("Under", 2)
    assert s.run_at([], 9.5) == (None, 0)


def test_lines_carry_form_the_price_and_the_opponent():
    x = s.lines([_row()], _index(), "NBA")[0]
    assert x["run"] == 9 and x["l5"] == (5, 5) and x["l10"] == (9, 10) and x["season"] == (10, 12)
    assert x["opp"] == TEAMS[1] and x["home"] is True and x["venue"][1] == 6
    assert round(x["need"], 1) == 52.4 and x["chance"] == 56
    assert dict(x["checks"])["Last 10"] and dict(x["checks"])["App's chance"]
    under = s.lines([_row(side="Under")], _index(), "NBA")[0]
    assert under["run"] == 0 and under["l10"] == (1, 10)
    assert s.lines([_row(alt=True), _row(selection="Nobody"), _row(market="Spread"), _row(sport="NHL"), None], _index(), "NBA") == []


def test_streaks_and_sheets_filter_and_sort():
    rows = [_row(), _row(point=26.5, event_id="f", prob=40), _row(side="Under")]
    items = s.lines(rows, _index(), "NBA")
    assert [x["run"] for x in s.hot(items, least=3)] == [9]
    assert s.hot(items, side="Under") == [] and s.hot(items, stat="Rebounds") == []
    assert len(s.sheet(items, "l10", 90)) == 1 and s.sheet(items, "l10", 100) == []


def test_a_football_player_left_out_of_a_box_group_had_zero():
    g = s.slim_log({"player_key": "rb", "game_date": "2026-12-01", "stats": {"rushingYards": "61"}}, "NFL")
    assert g["v"]["Rush Yds"] == 61 and g["v"]["Receptions"] == 0
    assert s.slim_log({"player_key": "x", "stats": {}}, "NFL") is None
    h = s.slim_log({"player_key": "c", "stats": {"goals": "1", "assists": "2", "shotsTotal": "4"}}, "NHL")
    assert h["v"]["Points"] == 3 and h["v"]["Shots on Goal"] == 4


def test_milestones_count_at_or_over_the_number():
    r = next(r for r in s.milestones(_index(), "NBA", "Points") if r["name"] == "Al Ace")
    assert r["n"] == 12 and dict(r["cells"])[30] == 2 and dict(r["cells"])[10] == 12
    assert s.milestones(_index(), "NBA", "Points", teams=set()) == []
    assert len(s.milestones(_index(), "NBA", "Points", query="ace")) == 1


def test_softest_defense_is_rank_one():
    t = list(s.allowed_table(_index(), "NBA", "Points").values())
    assert t[0]["rank"] == 1 and t[0]["avg"] >= t[-1]["avg"] and len(t) == 12
    assert s.allowed_table(_index(), "NBA", "Points", "C") == {}


def _game(day, h, a, hs, as_, done=True):
    return {"game_date": f"2026-12-{day:02d}T00:00:00+00:00", "completed": done, "home_team": h, "home_abbr": h[:3],
            "home_score": hs, "home_record": "9-9", "away_team": a, "away_abbr": a[:3], "away_score": as_, "away_record": "8-8"}


def test_team_table_and_tonight():
    now = datetime(2026, 12, 12, 17, tzinfo=timezone.utc)
    games = [_game(d, TEAMS[0], TEAMS[1], 110, 100) for d in (2, 4, 6)] + [_game(8, TEAMS[1], TEAMS[0], 90, 95)]
    games.append(_game(13, TEAMS[0], TEAMS[2], 0, 0, done=False))
    best, worst = s.team_table(games, now)
    assert best["team"] == TEAMS[0] and best["run"] == 4 and worst["run"] == -4 and best["l10"] == (4, 0)
    assert best["for_rank"] == 1 and best["against_rank"] == 1 and best["record"] == "9-9"
    assert s.tonight([], games, now)[s.core.tkey(TEAMS[2])] == TEAMS[0]


def _line(eid, market, side, point, prob, actual, home=None, away=None):
    return {"event_id": eid, "commence_time": f"2026-12-{eid:02d}T00:00:00+00:00", "pick_key": f"{eid}{market}{side}{point}",
            "game": f"{away or TEAMS[1]} @ {home or TEAMS[0]}", "market": market, "side": side, "point": str(point),
            "market_prob": str(prob), "actual": str(actual)}


def _covers():
    rows = []
    for d, margin, total in ((2, 5, 230), (4, 3, 215), (6, 10, 221)):   # home wins by 5, 3, 10, laying 3
        rows += [_line(d, "Spread", TEAMS[0], -3, .5, margin), _line(d, "Spread", TEAMS[0], -7.5, .38, margin),
                 _line(d, "Spread", TEAMS[0], -3.5, .48, margin), _line(d, "Spread", TEAMS[1], 3, .5, -margin),
                 _line(d, "Game Total", "Over", 220.5, .5, total), _line(d, "Game Total", "Under", 220.5, .5, total),
                 _line(d, "Game Total", "Over", 222.5, .46, total)]
    return rows


def test_against_the_line_counts_each_game_once():
    home, away = s.cover_table(_covers(), "NBA")
    assert home["team"] == TEAMS[0] and home["ats_rec"] == (2, 0, 1) and away["ats_rec"] == (0, 2, 1)
    assert home["ats_by"] == 3 and away["ats_by"] == -3
    assert home["ou_rec"] == away["ou_rec"] == (2, 1, 0) and abs(home["ou_by"] - 1.5) < 1e-9
    assert s.cover_table(_covers()[:7], "NBA") == []                                   # one game isn't a record
    assert s.cover_table([None, {}, {"game": "x"}, _line(2, "Spread", TEAMS[0], -3, .5, "None")], "NBA") == []


def test_puck_line_ignores_price():
    rows = [_line(d, "Spread", TEAMS[0], p, prob, 1) for d in (2, 4, 6) for p, prob in ((-1.5, .33), (-0.5, .5))]
    home = next(t for t in s.cover_table(rows, "NHL") if t["team"] == TEAMS[0])
    assert home["ats_rec"] == (0, 3, 0)


def test_live_total_leans_on_the_pregame_line():
    p = live_scores.project_total("NBA", 224.5, 70, 0.25)   # a 70-point first quarter
    assert 235 < p["proj"] < 245 and p["miss"] == 16 and p["ahead"] > 13   # "on pace for" would say 280
    even = live_scores.project_total("NBA", 224, 112, 0.5)
    assert abs(even["diff"]) < 1e-6
    for bad in (("NBA", None, 50, .3), ("NBA", 224, 50, None), ("NBA", 224, 224, 1.0), ("MLB", 8, 3, .3)):
        assert live_scores.project_total(*bad) is None


def _page():
    import os, sys
    sys.path.insert(0, os.environ["STREAKS_ROOT"])
    sys.path.insert(0, os.path.join(os.environ["STREAKS_ROOT"], "tests"))
    import test_streaks as t
    import streaks
    streaks.load_covers = lambda sport: (streaks.cover_table(t._covers(), sport), "")
    games = [t._game(d, t.TEAMS[0], t.TEAMS[1], 110, 100) for d in (2, 4, 6)]
    streaks.page("NBA", [t._row()], t._index(), games, on_open=lambda row: None)


def test_every_view_draws():
    from streamlit.testing.v1 import AppTest
    os.environ["STREAKS_ROOT"] = os.path.abspath(ROOT)
    at = AppTest.from_function(_page, default_timeout=30).run()
    assert not at.exception
    assert any("straight Overs" in m.value and "Al Ace" in m.value for m in at.markdown)
    assert any("isn't an edge" in c.value for c in at.caption)
    for view, words in (("Hit rates", "Last 20"), ("Milestones", "30+"), ("Defense", "Allows"), ("Teams", "Game total")):
        at.session_state["sk_view"] = view
        at.run()
        assert not at.exception, view
        assert any(words in m.value for m in at.markdown), view
    at.session_state["sk_team"] = "Against the line"
    at.run()
    assert not at.exception and any("Vs spread" in m.value and "2-0-1" in m.value for m in at.markdown)


def test_no_games_says_so():
    index, results, why = s.load("MLB")
    assert index == {} and results == [] and "NBA, NHL and NFL" in why
