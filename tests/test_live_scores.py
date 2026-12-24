import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from datetime import datetime
import core
import live_scores as ls


def _comp(state, short, away=("BOS", "24"), home=("NYK", "31"), flip=False, sit=None):
    cs = [{"homeAway": "away", "score": away[1], "winner": False,
           "team": {"abbreviation": away[0], "displayName": away[0] + " Team", "logo": "https://x/a.png"},
           "records": [{"summary": "10-5"}], "linescores": [{"displayValue": "12"}, {"displayValue": "12"}]},
          {"homeAway": "home", "score": home[1], "winner": True,
           "team": {"abbreviation": home[0], "displayName": home[0] + " Team",
                    "logos": [{"href": "https://x/h.png"}]},
           "records": [{"summary": "12-3"}], "linescores": [{"displayValue": "15"}, {"displayValue": "16"}]}]
    if flip:
        cs = cs[::-1]
    c = {"competitors": cs, "status": {"type": {"state": state, "shortDetail": short, "detail": short}}}
    if sit:
        c["situation"] = {"downDistanceText": sit}
    return c


def test_parse_games_sorts_and_orients():
    board = {"events": [
        {"id": "1", "date": "2026-12-19T23:00Z", "competitions": [_comp("post", "Final")]},
        {"id": "2", "date": "2026-12-20T01:00Z", "competitions": [_comp("pre", "8:00 PM")]},
        {"id": "3", "date": "2026-12-20T00:00Z", "competitions": [_comp("in", "Q3 4:12", flip=True, sit="3rd & 4 at NE 32")]},
        {"id": "bad", "competitions": [{"competitors": []}]},
    ]}
    g = ls.parse_games(board)
    assert [x["id"] for x in g] == ["3", "2", "1"]
    live = g[0]
    assert live["away"]["abbr"] == "BOS" and live["home"]["abbr"] == "NYK"  # from homeAway, not order
    assert live["situation"] == "3rd & 4 at NE 32"
    assert live["home"]["logo"] == "https://x/h.png"  # logos[] fallback
    assert g[1]["away"]["score"] == ""  # no score before tip
    assert ls.parse_games({}) == [] and ls.parse_games(None) == []


def test_live_team_search_matches_full_names_and_abbreviations():
    games = [
        {"id": "a", "away": {"name": "Boston Celtics", "abbr": "BOS"},
         "home": {"name": "New York Knicks", "abbr": "NYK"}},
        {"id": "b", "away": {"name": "Los Angeles Lakers", "abbr": "LAL"},
         "home": {"name": "Golden State Warriors", "abbr": "GSW"}},
    ]
    assert [g["id"] for g in ls.search_games(games, "boston")] == ["a"]
    assert [g["id"] for g in ls.search_games(games, "NYK")] == ["a"]
    assert [g["id"] for g in ls.search_games(games, " lAl ")] == ["b"]
    assert ls.search_games(games, "") == games
    assert ls.search_games(games, "not a team") == []


def test_live_status_filters_and_counts_are_consistent():
    games = [
        {"id": "live", "state": "in"},
        {"id": "upcoming", "state": "pre"},
        {"id": "final", "state": "post"},
        {"id": "postponed", "state": "postponed"},
    ]
    assert ls.filter_counts(games) == {
        "All": 4, "Live": 1, "Upcoming": 1, "Final": 2}
    assert [g["id"] for g in ls.filter_games(games, "Live")] == ["live"]
    assert [g["id"] for g in ls.filter_games(games, "Upcoming")] == ["upcoming"]
    assert [g["id"] for g in ls.filter_games(games, "Final")] == [
        "final", "postponed"]
    assert ls.filter_games(games, "All") == games
    assert ls.filter_games(games, "unknown") == games


def test_parse_box_nba_and_nfl_groups():
    summ = {"header": {"competitions": [_comp("in", "Q3 4:12")]},
            "boxscore": {"players": [
                {"team": {"abbreviation": "BOS"}, "statistics": [
                    {"labels": ["MIN", "PTS", "REB"], "totals": ["", "60", "20"], "athletes": [
                        {"athlete": {"shortName": "J. Tatum", "position": {"abbreviation": "F"}}, "stats": ["30", "22", "8"]},
                        {"athlete": {"shortName": "Bench Guy"}, "didNotPlay": True, "reason": "COACH'S DECISION", "stats": []}]}]},
                {"team": {"abbreviation": "NYK"}, "statistics": [
                    {"name": "passing", "text": "New York Passing", "labels": ["C/ATT", "YDS"], "athletes": [
                        {"athlete": {"displayName": "QB One"}, "stats": ["20/30", "250"]}]},
                    {"name": "rushing", "labels": ["CAR", "YDS"], "athletes": []}]}]}}
    b = ls.parse_box(summ)
    assert b["state"] == "in" and b["away"]["abbr"] == "BOS"
    nba = b["teams"][0]["groups"][0]
    assert nba["columns"] == ["Player", "MIN", "PTS", "REB"]
    assert nba["rows"][0] == ["J. Tatum F", "30", "22", "8"]
    assert nba["rows"][1][:2] == ["Bench Guy", "COACH'S DECISION"] and len(nba["rows"][1]) == 4
    assert nba["totals"] == ["Team", "", "60", "20"]
    nfl = b["teams"][1]["groups"]
    assert nfl[0]["title"] == "New York Passing" and nfl[1]["title"] == "Rushing"
    assert nfl[0]["totals"] is None
    empty = ls.parse_box({})
    assert empty["teams"] == [] and empty["away"] is None


def test_period_labels_and_sports_day():
    assert ls.period_labels(5, "NBA") == ["Q1", "Q2", "Q3", "Q4", "OT"]
    assert ls.period_labels(6, "NBA")[-2:] == ["OT1", "OT2"]
    assert ls.period_labels(5, "NFL")[-1] == "OT"
    assert ls.period_labels(4, "NHL") == ["1", "2", "3", "OT"]
    late = datetime(2026, 12, 20, 1, 30, tzinfo=core.LOCAL_TZ)
    assert ls.sports_day(late).day == 19
    assert ls.sports_day(datetime(2026, 12, 20, 9, 0, tzinfo=core.LOCAL_TZ)).day == 20


def _summary(state="in", period=3, clock="6:00"):
    c = _comp(state, "Q3 6:00")
    c["status"]["period"], c["status"]["displayClock"] = period, clock
    c["date"] = "2026-12-20T00:00Z"
    return {"header": {"competitions": [c]}, "boxscore": {"players": [{"team": {"abbreviation": "BOS"}, "statistics": [
        {"keys": ["minutes", "points", "rebounds", "assists", "threePointFieldGoalsMade-threePointFieldGoalsAttempted"],
         "labels": ["MIN", "PTS", "REB", "AST", "3PT"], "athletes": [
            {"athlete": {"displayName": "Jayson Tatum"}, "stats": ["28", "22", "8", "4", "3-7"]},
            {"athlete": {"displayName": "Bench Guy"}, "stats": ["0:00", "0", "0", "0", "0-0"]},
            {"athlete": {"displayName": "Hurt Guy"}, "didNotPlay": True, "reason": "DNP-INJURY", "stats": []}]}]}]}}


def test_box_dict_and_live_props():
    raw = _summary()
    bx = ls.box_dict(raw)
    assert core.stat_value(bx[core.pkey("Jayson Tatum")], "3PM") == 3.0
    box = ls.parse_box(raw)
    assert box["period"] == 3 and box["clock"] == "6:00" and box["start"] is not None
    frac = ls.game_fraction("NBA", box["period"], box["clock"])
    assert abs(frac - 30 / 48) < 1e-9
    rows = [
        {"selection": "Jayson Tatum", "market": "Points", "side": "Over", "point": 26.5, "verdict": "PLAY"},
        {"selection": "Jayson Tatum", "market": "Rebounds", "side": "Over", "point": 6.5},
        {"selection": "Jayson Tatum", "market": "Assists", "side": "Under", "point": 3.5},
        {"selection": "Jayson Tatum", "market": "Pts+Reb+Ast", "side": "Under", "point": 40.5},
        {"selection": "Bench Guy", "market": "Points", "side": "Over", "point": 4.5},
        {"selection": "Hurt Guy", "market": "Points", "side": "Over", "point": 12.5},
        {"selection": "Nobody Here", "market": "Points", "side": "Over", "point": 9.5},
        {"selection": "Boston Celtics", "market": "Moneyline", "side": "Boston Celtics", "point": None},
    ]
    out = {(p["player"], p["market"]): p for p in ls.live_props(rows, bx, "in", frac)}
    assert ("Boston Celtics", "Moneyline") not in out
    pts = out[("Jayson Tatum", "Points")]
    assert pts["now"] == 22 and pts["need"] == 5 and pts["pace"] == 35.2 and pts["tone"] == "on"
    assert out[("Jayson Tatum", "Rebounds")]["status"] == "✅ Hit"
    assert out[("Jayson Tatum", "Assists")]["tone"] == "dead"  # 4 > 3.5 on an Under
    pra = out[("Jayson Tatum", "Pts+Reb+Ast")]
    assert pra["now"] == 34 and pra["need"] == 6 and pra["tone"] == "off"  # pace 54.4 > 40.5
    assert out[("Bench Guy", "Points")]["status"] != "Not playing"  # 0:00 mid-game is not a DNP
    assert out[("Hurt Guy", "Points")]["status"] == "Not playing"
    assert out[("Nobody Here", "Points")]["status"] == "No stat yet"
    order = [p["player"] + p["market"] for p in ls.live_props(rows, bx, "in", frac)]
    assert order[0] == "Jayson TatumPoints"  # PLAY first
    final = {(p["player"], p["market"]): p for p in ls.live_props(rows, bx, "post")}
    assert final[("Jayson Tatum", "Points")]["status"] == "❌ Lost"
    assert final[("Jayson Tatum", "Rebounds")]["status"] == "✅ Won"
    assert final[("Bench Guy", "Points")]["status"] == "Not playing"


def test_game_fraction_and_best_side():
    assert ls.game_fraction("NBA", 1, "12:00") == 0.0
    assert ls.game_fraction("NBA", 5, "3:00") == 1.0
    assert ls.game_fraction("NFL", 2, "7:30") == 0.375
    assert ls.game_fraction("MLB", 5, "") is None
    cards = [{"selection": "A", "market": "Points", "side": "Over", "point": 20.5, "prob": 0.55},
             {"selection": "A", "market": "Points", "side": "Under", "point": 20.5, "prob": 0.45, "verdict": "HIGH"},
             {"selection": "B", "market": "Points", "side": "Over", "point": 10.5, "prob": 0.4},
             {"selection": "B", "market": "Points", "side": "Under", "point": 10.5, "prob": 0.6}]
    best = {(c["selection"], c["side"]) for c in ls.best_side(cards)}
    assert best == {("A", "Under"), ("B", "Under")}


def test_checks_passed_and_three_plus():
    g = {"Lineup": ("pass", ""), "Price": ("fail", ""), "Matchup": ("pass", ""),
         "Situation": ("pass", ""), "Risk": ("caution", "")}
    assert ls.checks_passed({"gates": g}) == 3
    assert ls.checks_passed({"_g": 4, "gates": g}) == 4
    assert ls.checks_passed({}) is None and ls.checks_passed({"gates": {}}) is None
    rows = [{"selection": "A", "market": "Points", "side": "Over", "point": 20.5, "gates": g}]
    out = ls.live_props(rows, {}, "pre")
    assert out[0]["checks"] == 3 and out[0]["status"] == "Not started"
    # best side prefers more checks passed over a slightly higher chance
    cards = [{"selection": "A", "market": "Points", "side": "Over", "point": 20.5, "_p": 0.52, "_g": 2},
             {"selection": "A", "market": "Points", "side": "Under", "point": 20.5, "_p": 0.48, "_g": 4}]
    assert ls.best_side(cards)[0]["side"] == "Under"


def test_summary_minutes_and_new_hits():
    assert ls.minutes_left("NBA", 3, "6:00") == 18
    assert ls.minutes_left("MLB", 3, "") is None
    props = [{"player": "A", "market": "Points", "side": "Over", "line": 20.5, "tone": "hit"},
             {"player": "B", "market": "Points", "side": "Over", "line": 9.5, "tone": "on"},
             {"player": "C", "market": "Points", "side": "Under", "line": 9.5, "tone": "dead"}]
    assert ls.summary_counts(props) == {"hit": 1, "on": 1, "off": 0, "dead": 1, "wait": 0}
    seen = set()
    assert ls.new_hits(props, None) == []
    ls.new_hits(props, seen)  # baseline
    assert ls.new_hits(props, seen) == []
    props[1]["tone"] = "hit"
    fresh = ls.new_hits(props, seen)
    assert [p["player"] for p in fresh] == ["B"] and ls.new_hits(props, seen) == []


def test_sim_bits_scorecard_and_one_game_grading():
    assert ls._sim_bits({"sim": {"prob": 62.0, "median": 24.0}, "model": {"proj": 24.8}}) == \
        {"_sim": 0.62, "_sim_med": 24.0, "_proj": 24.8}
    assert ls._sim_bits({"sim": {"prob": "x"}}) == {}
    raw = _summary(state="post")
    bx = ls.box_dict(raw)
    rows = [
        {"selection": "Jayson Tatum", "market": "Points", "side": "Over", "point": 20.5, "_p": 0.6, "_sim": 0.7, "_proj": 24.0, "_g": 4},
        {"selection": "Jayson Tatum", "market": "Rebounds", "side": "Under", "point": 6.5, "_p": 0.55, "_sim": 0.4, "_proj": 6.0, "_g": 3},
        {"selection": "Jayson Tatum", "market": "Assists", "side": "Over", "point": 3.5, "_p": 0.5, "_g": 1},
        {"selection": "Nobody", "market": "Points", "side": "Over", "point": 3.5, "_p": 0.5},
    ]
    props = ls.live_props(rows, bx, "post")
    pts = [p for p in props if p["market"] == "Points" and p["player"] == "Jayson Tatum"][0]
    assert pts["sim"] == 0.7 and pts["proj"] == 24.0
    sc = ls.scorecard(props)
    # Points 22>20.5 won, Rebounds 8>6.5 Under lost, Assists 4>3.5 won; Nobody has no stat
    assert sc["n"] == 3 and sc["won"] == 2 and sc["three_n"] == 2 and sc["three_won"] == 1
    assert sc["sim_brier"] == (round(((0.7 - 1) ** 2 + (0.4 - 0) ** 2) / 2, 3), 2)
    assert sc["app_brier"] == (round(((0.6 - 1) ** 2 + (0.55 - 0) ** 2) / 2, 3), 2)  # same 2 props
    assert sc["proj_mae"] == 2.0 and sc["proj_n"] == 2
    assert ls.scorecard([]) is None
    # grade_boards(event_id=...) asks for that one board with no 4-hour wait
    seen = {}
    orig_sb, orig_on = core.sb, core.SB_ON
    core.sb = lambda method, table, params=None, **k: seen.update(params or {}) or []
    core.SB_ON = True
    try:
        core.grade_boards(max_games=1, event_id="ev9")
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on
    assert seen.get("event_id") == "eq.ev9"
    from datetime import timezone
    cut = datetime.fromisoformat(seen["commence_time"][3:])
    assert abs((datetime.now(timezone.utc) - cut).total_seconds()) < 60


def test_bets_live_across_games():
    now = datetime(2026, 12, 20, 1, 30, tzinfo=core.LOCAL_TZ)
    def named(c, away, home):  # real names: matching is on team nicknames
        for x in c["competitors"]:
            x["team"]["displayName"] = away if x["homeAway"] == "away" else home
        return c
    board = {"events": [{"id": "3", "date": "2026-12-20T00:00Z",
                         "competitions": [named(_comp("in", "Q3 6:00"), "Boston Celtics", "New York Knicks")]},
                        {"id": "9", "date": "2026-12-20T03:00Z",
                         "competitions": [named(_comp("pre", "10:00 PM", away=("LAL", "0"), home=("DEN", "0")),
                                                "Los Angeles Lakers", "Denver Nuggets")]}]}
    orig = (ls.scoreboard, ls.summary)
    ls.scoreboard = lambda path, day: board
    ls.summary = lambda path, gid: _summary()
    try:
        bets = [{"id": 1, "sport": "NBA", "game": "Boston Celtics @ New York Knicks", "market": "Rebounds",
                 "selection": "Jayson Tatum", "side": "Over", "point": 6.5},
                {"id": 2, "sport": "NBA", "game": "Los Angeles Lakers @ Denver Nuggets", "market": "Points",
                 "selection": "LeBron James", "side": "Over", "point": 24.5},
                {"id": 3, "sport": "NBA", "game": "Nobody @ Nowhere", "market": "Points",
                 "selection": "X", "side": "Over", "point": 1.5}]
        out = ls.bets_live(bets, now)
        assert len(out) == 2
        (g1, p1), (g2, p2) = out
        assert g1["id"] == "3" and p1["tone"] == "hit" and p1["mine"]
        assert g2["state"] == "pre" and p2["status"] == "Not started"
    finally:
        ls.scoreboard, ls.summary = orig


if __name__ == "__main__":
    test_bets_live_across_games()
    test_sim_bits_scorecard_and_one_game_grading()
    test_summary_minutes_and_new_hits()
    test_checks_passed_and_three_plus()
    test_box_dict_and_live_props()
    test_game_fraction_and_best_side()
    test_parse_games_sorts_and_orients()
    test_parse_box_nba_and_nfl_groups()
    test_period_labels_and_sports_day()
    print("test_live_scores ok")


def test_live_box_score_player_search_keeps_team_totals():
    group = {
        "rows": [
            ["Jayson Tatum F", "30", "22"],
            ["Jaylen Brown G", "28", "18"],
            ["Bench Guy", "0:00", "0"],
        ],
        "totals": ["Team", "", "60"],
    }
    assert ls.search_box_rows(group, "tatum") == [["Jayson Tatum F", "30", "22"]]
    assert ls.search_box_rows(group, "JAY") == [
        ["Jayson Tatum F", "30", "22"], ["Jaylen Brown G", "28", "18"]]
    assert ls.search_box_rows(group, "not found") == []
    assert ls.search_box_rows(group, "") == group["rows"]
    assert ls.search_box_rows(group, "bench") == [["Bench Guy", "0:00", "0"]]
    assert ls.search_box_rows(None, "tatum") == []
