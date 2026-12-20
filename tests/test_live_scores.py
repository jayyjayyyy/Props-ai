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


if __name__ == "__main__":
    test_parse_games_sorts_and_orients()
    test_parse_box_nba_and_nfl_groups()
    test_period_labels_and_sports_day()
    print("test_live_scores ok")
