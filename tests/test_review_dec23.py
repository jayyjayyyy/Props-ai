"""Dec 23 2026 full-code review: regression tests for the fixes."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

import core
import grading


# ---- grading: football players on the sheet with no line in the stat's group
def _nfl_grade(market, side, point, line):
    p = {"sport": "NFL", "market": market, "selection": "Austin Ekeler", "side": side,
         "point": point, "home_team": "Washington Commanders", "away_team": "Atlanta Falcons"}
    e, comp = {"id": "401"}, {"competitors": []}
    boxes = {"401": {core.pkey("Austin Ekeler"): {**line, "__played": "1"}}}
    return core.grade_one(p, "football/nfl", e, comp, boxes)


def test_nfl_missing_stat_group_is_zero():
    rush_only = {"rushingYards": "25", "rushingAttempts": "5", "rushingTouchdowns": "0"}
    assert _nfl_grade("Rec Yds", "Over", 10.5, rush_only) == ("loss", 0.0)
    assert _nfl_grade("Rec Yds", "Under", 10.5, rush_only) == ("win", 0.0)
    assert _nfl_grade("Receptions", "Over", 1.5, rush_only) == ("loss", 0.0)
    # Rush+Rec falls back to the rushing part alone, as before
    assert _nfl_grade("Rush+Rec Yds", "Over", 20.5, rush_only) == ("win", 25.0)
    tackle_only = {"soloTackles": "1", "totalTackles": "1"}
    assert _nfl_grade("Anytime TD", "Yes", None, tackle_only) == ("loss", 0.0)


def test_football_zero_needs_a_played_line_and_a_football_market():
    assert grading.football_zero({}, "Rec Yds") is None
    assert grading.football_zero({"__played": "1"}, "Rec Yds") is None
    assert grading.football_zero({"rushingYards": "3", "__played": "0"}, "Rec Yds") is None
    assert grading.football_zero({"rushingYards": "3"}, "Points") is None
    assert grading.football_zero({"rushingYards": "3"}, "Rec Yds") == 0.0


# ---- combine_cards run twice keeps each line's own chance
def _row(point, prob, price):
    return {"sport": "NBA", "event_id": "e1", "game": "A @ B", "market": "Points",
            "selection": "Jayson Tatum", "side": "Over", "point": point, "price": price,
            "book": "fanduel", "prob": prob, "p_cal": prob / 100.0, "p_canonical": prob / 100.0,
            "prob_canonical": prob, "true_prob": prob, "ev": 1.0, "verdict": "NO"}


def test_combine_cards_twice_keeps_option_probs():
    rows = [_row(16.5, 75.0, -300), _row(20.5, 55.0, -110), _row(24.5, 40.0, 150)]
    once = core.combine_cards(rows)
    twice = core.combine_cards(once)
    assert len(once) == len(twice) == 1
    probs = {o["point"]: o["prob"] for o in twice[0]["options"]}
    assert probs == {16.5: 75.0, 20.5: 55.0, 24.5: 40.0}
    assert twice[0]["point"] == once[0]["point"]


# ---- books-clear-the-price: break-even is the price's own chance on whole lines
def test_books_clear_whole_line_breakeven_is_implied():
    r = {"sport": "NFL", "market": "Spread", "side": "Home", "point": -3.0, "price": -110,
         "book": "fanduel", "prob_market": 52.6, "model": {"push_prob": 0.09}}
    core.books_clear_price(r)
    assert abs(r["books_need"] - 52.4) < 0.05


# ---- prob_meta reads percent fields as percent, long shots included
def test_prob_meta_sharp_and_raw_sim_are_percent():
    m = core.prob_meta({"prob_sharp": 0.8, "prob_consensus": 0.9,
                        "sim": {"src": "full rosters", "raw_prob": 0.75, "raw_over_prob": 0.0075}})
    assert abs(m["_meta_sharp_prob"] - 0.008) < 1e-9
    assert abs(m["_meta_sim_raw_true"] - 0.0075) < 1e-9


# ---- NFL full-roster sim gets the books' prices, not just the line numbers
def test_nfl_engine_passes_fair_prices(monkeypatch=None):
    from bsim import engine, nfl
    seen = {}

    def fake_sim(D, g, **kw):
        seen.update(g)
        n = 10
        return {"margin": np.zeros(n), "total": np.full(n, 44.0)}
    old = nfl.simulate
    nfl.simulate = fake_sim
    try:
        engine.run("NFL", {"lg": {}}, {"home": "KC", "away": "BUF", "id": "x"},
                   L={"tot": 44.5, "fairO": 0.58, "spread": 3.0, "fairS": 0.47},
                   use_matchup=False, weather={})
    except Exception:
        pass  # the stub result is thin; only the inputs matter here
    finally:
        nfl.simulate = old
    assert seen.get("fairO") == 0.58 and seen.get("fairS") == 0.47


def test_lines_from_rows_and_odds_carry_spread_price():
    from bsim import engine
    rows = [{"market": "Spread", "side": "KC", "point": -3.0, "prob_market": 47.0, "prob": 47.0},
            {"market": "Game Total", "side": "Over", "point": 44.5, "prob_market": 58.0,
             "prob": 58.0, "price": -130}]
    L = engine.lines_from_rows(rows, "KC")
    assert L["spread"] == 3.0 and abs(L["fairS"] - 0.47) < 1e-9 and abs(L["fairO"] - 0.58) < 1e-9
    ev = {"home_team": "KC", "away_team": "BUF", "bookmakers": [{"markets": [
        {"key": "spreads", "outcomes": [{"name": "KC", "point": -3.0, "price": -120},
                                        {"name": "BUF", "point": 3.0, "price": 100}]}]}]}
    L2 = engine.lines_from_odds(ev)
    assert L2["spread"] == 3.0 and 0.52 < L2["fairS"] < 0.53


# ---- live scoreboard asks ESPN for every college game
def test_live_scoreboard_adds_college_groups():
    import live_scores
    from datetime import date
    got = {}
    old = live_scores._fetch
    live_scores._fetch = lambda path, params: got.update(dict(params)) or {}
    try:
        live_scores.scoreboard("basketball/mens-college-basketball", date(2026, 12, 23))
    finally:
        live_scores._fetch = old
    assert got.get("groups") == "50" and got.get("dates") == "20261223"


# ---- finals sweep reads every stored row, not the first 1000
def test_stored_completed_ids_pages_past_1000():
    import backfill_5wk as bf
    games = [{"espn_event_id": str(i)} for i in range(60)]
    players = [{"espn_event_id": str(i)} for i in range(60) for _ in range(30)]  # 1,800 rows

    def fake_get(table, params, env=None):
        src = games if table == bf.GAMES_TABLE else players
        off, lim = int(params.get("offset", 0)), int(params.get("limit", 1000))
        return src[off:off + min(lim, 1000)]
    old = bf.supabase_get
    bf.supabase_get = fake_get
    try:
        assert bf.stored_completed_ids("NCAAB", "2026-12-23") == {str(i) for i in range(60)}
    finally:
        bf.supabase_get = old


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("review dec23 tests passed")
