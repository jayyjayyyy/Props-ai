"""League filter for graded bets: the list and every summary move together."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ui_propsmadness as pm  # noqa: E402


def _bet(sport, result, price=-110, stake=10, selection="A", market="Points"):
    return {
        "sport": sport, "result": result, "price": price, "stake": stake,
        "selection": selection, "market": market, "side": "Over", "point": 10.5,
    }


def _book():
    return [
        _bet("NBA", "win", selection="Tatum"),
        _bet("NHL", "loss", selection="McDavid", market="Points"),
        _bet("NBA", "push", selection="Jokic", market="Rebounds"),
        _bet("NFL", "win", selection="Kelce", market="Receptions", price=120),
        _bet("NBA", "loss", selection="Brown"),
        _bet("MLB", "win", selection="Ohtani", market="Hits", price=150),
    ]


def test_options_lead_with_all_and_only_leagues_that_appear():
    opts = pm.graded_league_options(_book())
    assert opts[0] == "All"
    assert opts[1:5] == ["NBA", "NHL", "NFL", "MLB"]
    assert "NCAAB" not in opts
    assert pm.graded_league_options([]) == ["All"]


def test_filter_keeps_order_and_drops_other_leagues():
    book = _book()
    assert pm.filter_by_league(book, "All") == book
    nba = pm.filter_by_league(book, "NBA")
    assert [b["selection"] for b in nba] == ["Tatum", "Jokic", "Brown"]
    assert pm.filter_by_league(book, "WNBA") == []


def test_mixed_parlay_stays_in_all_only():
    mixed = {"result": "win", "stake": 10, "price": -110,
             "legs": [{"sport": "NBA"}, {"sport": "NHL"}]}
    single = {"result": "loss", "stake": 5, "price": 150,
              "legs": [{"sport": "MLB"}, {"sport": "MLB"}]}
    assert pm.bet_league(mixed) == ""
    assert pm.bet_league(single) == "MLB"
    assert pm.filter_by_league([mixed, single], "NBA") == []
    assert pm.filter_by_league([mixed, single], "MLB") == [single]
    assert pm.filter_by_league([mixed, single], "All") == [mixed, single]


def test_saved_ticket_with_a_top_level_sport_is_judged_by_its_legs():
    mixed = {"sport": "NBA", "result": "win", "stake": 10, "price": 300,
             "legs": [{"sport": "NBA"}, {"sport": "NHL"}]}
    assert pm.bet_league(mixed) == ""
    assert pm.filter_by_league([mixed], "NBA") == []
    assert pm.bet_league(dict(mixed, legs=[{"sport": "NBA"}])) == "NBA"
    # Older tickets saved no sport on the legs.
    assert pm.bet_league(dict(mixed, legs=[{"label": "x"}])) == "NBA"


def test_bankroll_chart_gets_each_bets_profit_not_the_running_total():
    import bankroll
    curve = bankroll.bankroll_curve(
        [{"result": "win", "stake": 10, "price": 100, "created_at": "2026-12-01"},
         {"result": "win", "stake": 20, "price": 100, "created_at": "2026-12-02"},
         {"result": "loss", "stake": 5, "price": 100, "created_at": "2026-12-03"}], {"bankroll": 1000})
    pts = curve["points"]
    assert sum(b[1] - a[1] for a, b in zip(pts, pts[1:])) == curve["profit"] == 25
    app = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    part = app[app.index("def bankroll_record_section"):app.index("def bankroll_record_section") + 2600]
    assert "now[1] - was[1]" in part and 'val - curve["start"]' not in part


def test_filtered_record_win_pct_profit_units_roi_and_curve():
    book = _book()
    everything = pm.tracker_stats(book)
    nba = pm.tracker_stats(pm.filter_by_league(book, "NBA"))
    assert nba["record"] == "1-1-1"
    assert nba["wins"] == 1 and nba["losses"] == 1 and nba["pushes"] == 1
    assert nba["win_pct"] == 0.5
    assert everything["wins"] == 3 and everything["losses"] == 2
    assert nba["profit"] != everything["profit"]
    assert nba["roi"] != everything["roi"]
    assert nba["units"] != everything["units"]
    # Curve is the filtered bets only, oldest first, including the push.
    running, curve = 0.0, []
    graded = [b for b in pm.filter_by_league(book, "NBA")
              if b["result"] in ("win", "loss", "push")]
    for bet in reversed(graded):
        running += pm.bet_profit(bet)
        curve.append(running)
    assert nba["curve"] == curve
    assert len(nba["curve"]) == 3
    assert len(everything["curve"]) == len(book)
    assert nba["by_sport"] and {row["name"] for row in nba["by_sport"]} == {"NBA"}


def test_open_bets_stay_out_of_the_record_but_follow_the_league():
    book = _book() + [_bet("NBA", None, selection="Open"), _bet("NHL", None, selection="Later")]
    book[-2]["result"] = None
    book[-1]["result"] = None
    nba = pm.tracker_stats(pm.filter_by_league(book, "NBA"))
    assert nba["open"] == 1
    assert nba["record"] == "1-1-1"
    html = pm.tracker_html(nba) + pm.graded_list_html(pm.filter_by_league(book, "NBA"))
    assert "Win %" in html and "Units" in html and "1-1-1" in html
    assert "Tatum" in html and "McDavid" not in html and "Open" not in html
    assert "Profit curve" not in html or "pm-spark" in html


def test_pushes_do_not_count_in_win_pct_and_unpriced_wins_skip_units():
    bets = [
        _bet("NBA", "win"),
        _bet("NBA", "win"),
        _bet("NBA", "loss"),
        _bet("NBA", "push"),
        _bet("NBA", "win", price=None),
    ]
    stats = pm.tracker_stats(bets)
    # The unpriced win still counts in the record. It does not invent a unit profit.
    assert stats["record"] == "3-1-1"
    assert stats["win_pct"] == 0.75
    priced = pm.unit_profit(bets[0]) * 2 + pm.unit_profit(bets[2])
    assert stats["units"] == priced
    assert pm.unit_profit(bets[4]) is None


def test_tracker_and_record_read_the_same_filter():
    app = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    assert "import prop_slider" in app
    assert "filter_by_league" in app
    tracker = app[app.index("def _pm_tracker"):app.index("def _pm_page")]
    assert "graded_league_options" in tracker and "pm_trk_league" in tracker
    assert "graded_list_html" in tracker
    record = app[app.index("def track_record"):app.index("def side_label")]
    assert "_graded_league_bar" in record
    assert "bankroll_record_section(_rec_league)" in record
    assert "kinds_section(_rec_league)" in record
    assert "tickets_section(_rec_league)" in record
    assert 'df["sport"]' in record
