"""Price-first paper test: the fixed rule, the grading stamp, the read and the report."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import core  # noqa: E402
import learn  # noqa: E402
import price_first as pf  # noqa: E402
from test_board_payload_compact import _row  # noqa: E402

FAIR = {"draftkings": 0.40, "fanduel": 0.52, "betmgm": 0.52, "betrivers": 0.52, "fanatics": 0.52}


def _line(**kw):
    return {"book": "DraftKings", "price": 100, "book_probs": dict(FAIR), **kw}


def test_edge_leaves_out_the_books_own_price():
    assert pf.edge(_line(), {}) == 4.0                       # 0.52 x 2 - 1; DraftKings' 0.40 ignored
    heavy = _line(book_probs={**FAIR, "pinnacle": 0.51})
    assert pf.edge(heavy, {"pinnacle": 4.0}) == 3.0          # weights move the chance


def test_lines_that_must_not_qualify():
    for bad in (_line(book="Bovada"), _line(book_bettable=False), _line(one_sided=1),
                _line(price=300), _line(price=-300), _line(price=50), _line(price=None),
                _line(price=float("nan")), _line(price=120),          # 14% is an old price, not an edge
                _line(price=-105),                                    # under 2.5%
                _line(book_probs=None), None):
        assert pf.edge(bad, {}) is None, bad
    three = {k: v for k, v in FAIR.items() if k != "fanatics"}
    for extra in ({"kalshi": 0.52}, {"underdog": 0.52}, {"_meta_ev": 0.52}, {"kalshi_fair": 0.52}):
        assert pf.edge(_line(book_probs={**three, **extra}), {}) is None, extra
    assert pf.stamp(_line(), {}, stale=True) == {} == pf.stamp(_line(), {}, before_start=False)
    assert pf.stamp(_line(), {}) == {pf.STAMP: pf.RULE, pf.STAMP_EV: 4.0}


def _g(event, sel, ev, result, price=100, market="Points", key=None):
    return {"event_id": event, "market": market, "selection": sel, "ev_price": ev,
            "result": result, "price": price, "pick_key": key or f"{event}|{sel}|{ev}"}


def test_a_ladder_counts_once_and_the_result_never_picks_the_line():
    rows = [_g("e", "A", 3.0, "win"), _g("e", "A", 4.0, "loss"),
            _g("e", "Lakers", 3.0, "win", market="Spread"), _g("e", "Celtics", 5.0, "loss", market="Spread")]
    kept = pf.one_per_bet(rows)
    assert sorted(r["ev_price"] for r in kept) == [4.0, 5.0]
    assert pf.one_per_bet(rows[::-1]) != [] and {r["pick_key"] for r in pf.one_per_bet(rows[::-1])} \
        == {r["pick_key"] for r in kept}


def test_most_likely_keeps_the_same_bets_and_only_changes_the_rung():
    assert abs(pf.fair(100, 4.0) - 0.52) < 1e-9 and abs(pf.fair(-150, 5.0) - 0.63) < 1e-9
    for bad in ((None, 3), (100, None), (50, 3), (float("nan"), 3), (100, 150), (True, 3)):
        assert pf.fair(*bad) is None, bad
    # one bet, two rungs: +120 at 4% (47% to hit) and -150 at 3% (62% to hit)
    rows = [_g("e", "A", 4.0, "loss", 120, key="hi-edge"), _g("e", "A", 3.0, "win", -150, key="likely"),
            _g("e", "B", 3.0, "win", key="b"), _g("e", "C", None, "win", key="no-edge"), None]
    assert {r["pick_key"] for r in pf.one_per_bet(rows)} == {"hi-edge", "b"}
    kept = pf.likeliest_per_bet(rows)
    assert {r["pick_key"] for r in kept} == {"likely", "b"} == {r["pick_key"] for r in pf.likeliest_per_bet(rows[::-1])}
    # same chance: the bigger edge wins, then the lower key; the result is never read
    tie = [_g("e", "A", 3.0, "win", key="z"), _g("e", "A", 3.0, "loss", key="a")]
    assert [r["pick_key"] for r in pf.likeliest_per_bet(tie)] == ["a"]
    assert pf.report(rows, pf.likeliest_per_bet)["wins"] == 2 and pf.report(rows)["wins"] == 1
    assert pf.report(rows, pf.likeliest_per_bet)["n"] == pf.report(rows)["n"] == 2


def test_upcoming_most_likely_order_changes_no_edge():
    game = {"home_team": "H", "away_team": "A", "commence_time": "2099-01-01T00:00:00Z"}
    strong = {k: 0.62 for k in FAIR}
    boards = {"e": {"game": game, "rows": [
        {**_line(price=105), "market": "Points", "selection": "P1", "side": "Over", "point": 1.5},
        {**_line(price=-150, book_probs=strong), "market": "Points", "selection": "P2", "side": "Over", "point": 9.5}]}}
    by_edge = pf.upcoming(boards, {}, lambda r: False)
    by_chance = pf.upcoming(boards, {}, lambda r: False, pf.likeliest_per_bet)
    assert [r["selection"] for r in by_edge] == ["P1", "P2"]
    assert [r["selection"] for r in by_chance] == ["P2", "P1"]
    assert {r["selection"]: r["ev_price"] for r in by_edge} == {r["selection"]: r["ev_price"] for r in by_chance}
    assert all(pf.MIN_EV <= r["ev_price"] < pf.MAX_EV and 0 < r["fair"] < 1 for r in by_chance)
    assert abs(by_chance[0]["fair"] - 0.62) < 1e-3


def test_report_counts_and_verdict():
    assert pf.report([])["n"] == 0 and pf.report([])["status"] == "early"
    r = pf.report([_g("a", "A", 3, "win", 150), _g("a", "B", 3, "loss"), _g("b", "C", 3, "push"),
                   _g("b", "D", 3, None), _g("b", "E", 3, "win", 0)])
    assert (r["n"], r["games"], r["wins"], r["losses"], r["pushes"]) == (3, 2, 1, 1, 1)
    assert r["hit"] == 0.5 and abs(r["units"] - 0.5) < 1e-9 and abs(r["roi"] - 1 / 6) < 1e-9
    assert abs(r["breakeven"] - 0.45) < 1e-9 and r["low"] < r["roi"] < r["high"]

    def many(wins_of_4):
        return pf.report([_g(f"g{i}", str(j), 3, "win" if j < wins_of_4 else "loss")
                          for i in range(120) for j in range(4)])["status"]
    assert (many(3), many(2), many(1)) == ("ahead", "unclear", "behind")
    assert set(pf.STATUS_TEXT) == {"early", "ahead", "unclear", "behind"}


def test_upcoming_skips_stale_rows():
    game = {"home_team": "H", "away_team": "A", "commence_time": "2099-01-01T00:00:00Z"}
    boards = {"e": {"game": game, "rows": [
        {**_line(), "market": "Points", "selection": "P1", "side": "Over", "point": 1.5},
        {**_line(), "market": "Points", "selection": "P2", "side": "Over", "point": 1.5, "old": True}, None]},
        "bad": None}
    out = pf.upcoming(boards, {}, lambda r: bool(r.get("old")))
    assert [(r["selection"], r["game"], r["ev_price"]) for r in out] == [("P1", "A @ H", 4.0)]


def test_tonight_keeps_only_lines_you_can_still_bet():
    now = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
    row = {**_line(), "market": "Points", "side": "Over", "point": 1.5}
    game = lambda t: {"home_team": "H", "away_team": "A", "commence_time": t}
    boards = {"next": {"game": game("2026-12-25T23:00:00Z"),
                       "rows": [{**row, "selection": "P1"}, {**row, "selection": "P2", "verdict": "OUT"}]},
              "started": {"game": game("2026-12-25T17:00:00Z"), "rows": [{**row, "selection": "P3"}]},
              "no time": {"game": game(None), "rows": [{**row, "selection": "P4"}]}, "bad": None}
    out = pf.tonight(boards, {}, lambda r: False, now)
    assert [r["selection"] for r in out] == ["P1"]
    assert out[0]["early"]                      # no pull time saved: never offered as ready
    for pulled, early in (("2026-12-25T19:59:00Z", True), ("2026-12-25T20:01:00Z", False)):
        boards["next"]["pulled"] = pulled
        assert pf.tonight(boards, {}, lambda r: False, now)[0]["early"] is early, pulled


def test_worst_price_is_the_last_one_that_still_qualifies():
    for price, probs in ((100, FAIR), (110, {**FAIR, "fanduel": 0.50, "betmgm": 0.50}),
                         (-130, {k: 0.60 for k in FAIR})):
        ev = pf.edge(_line(price=price, book_probs=probs), {})
        low = pf.worst_price(price, ev)
        assert pf.edge(_line(price=low, book_probs=probs), {}) is not None, (price, low)
        worse = low - 2 if abs(low - 2) >= 100 else -104
        assert pf.edge(_line(price=worse, book_probs=probs), {}) is None, (price, worse)


def _grade(pulled_offset_min):
    good = {**json.loads(json.dumps(_row(1))), **_line(), "ev": 1.0}
    plain = {**json.loads(json.dumps(_row(2))), **_line(book="Bovada"), "ev": 1.0}
    start = datetime.now(timezone.utc) - timedelta(hours=6)
    saved = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and params.get("select") == "rows":
            return [{"rows": [good, plain]}]
        if method == "GET":
            return [{"event_id": "abc123", "sport": "NBA", "home_team": "New York Knicks",
                     "away_team": "Boston Celtics", "commence_time": start.isoformat(),
                     "pulled_at": (start + timedelta(minutes=pulled_offset_min)).isoformat()}]
        if method == "POST":
            saved.extend(json)

    old = core.sb, core.SB_ON, core.espn_match, core.grade_one
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a, **k: ({}, {"status": {"type": {"completed": True}}})
    core.grade_one = lambda *a, **k: ("win", 31)
    try:
        core.grade_boards()
    finally:
        core.sb, core.SB_ON, core.espn_match, core.grade_one = old
    return {o["selection"]: o["book_probs"].get(pf.STAMP) for o in saved}


def test_grading_stamps_only_qualifying_pregame_lines():
    assert _grade(-30) == {"Player 1": pf.RULE, "Player 2": None}
    assert _grade(5) == {"Player 1": None, "Player 2": None}   # pulled after the start


def test_the_read_asks_for_this_rule_only_and_fails_loudly():
    seen, windows = {}, []

    def fake(table, params, **kw):
        seen.update(params, table=table, **kw)
        windows.append(params["and"])
        return []
    old = core._paged, core.SB_ON
    core._paged, core.SB_ON = fake, True
    try:
        getattr(core.price_first_rows, "clear", lambda: None)()
        assert core.price_first_rows() == []
    finally:
        core._paged, core.SB_ON = old
        getattr(core.price_first_rows, "clear", lambda: None)()
    assert seen["table"] == "props_outcomes" and seen["strict"] is True
    assert seen["book_probs->>_meta_price_first"] == "eq.v1"
    assert windows and pf.START[:10] in windows[0] and '"theScore Bet"' in windows[0]
    assert '"BetRivers"' not in windows[0]   # only books he can bet at
    ends = [w.split("commence_time.lt.")[1].split(",")[0] for w in windows]
    assert all(f"commence_time.gte.{e}," in w for e, w in zip(ends, windows[1:]))   # no gap between weeks
    assert core.ts(ends[-1].strip('"')) >= datetime.now(timezone.utc)
    assert "ev_price:book_probs->_meta_price_first_ev" in seen["select"]


def test_novig_and_prophetx_count_half_and_are_not_sharp():
    for b in ("novig", "prophetx"):
        assert core.BOOK_WEIGHT[b] == learn.LIGHT_BOOKS[b] == 0.5
        assert b in core.NOT_SHARP and b in core.EXCHANGES and b not in learn.SHARP_BOOKS
    assert learn.sharp_from_books({"novig": 0.6, "prophetx": 0.6}) is None
    c = learn.consensus_from_books({"betmgm": 0.5, "fanduel": 0.5, "novig": 0.7})
    assert abs(c - 0.54) < 1e-9
    from test_market_script_dec17 import _event
    ev = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -110, -110)],
                 "betmgm": [(27.5, -110, -110)], "novig": [(27.5, -150, 130)]})
    rows, _ = core.analyze(ev, "NBA", 100000)
    over = next(r for r in rows if r["side"] == "Over")
    assert over["prob_sharp"] is None and over["sharp_books"] == 0 and "novig" in over["book_probs"]


if __name__ == "__main__":
    for _name, _fn in list(globals().items()):
        if _name.startswith("test_"):
            _fn()
    print("price first ok")
