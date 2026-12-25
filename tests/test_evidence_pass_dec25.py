"""Scoreboard, closing line on slip legs, parlay check, and slips in Live bets."""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import live_scores  # noqa: E402
import scoreboard as sb_  # noqa: E402

NOW = datetime(2026, 12, 25, 23, tzinfo=timezone.utc)


def _r(value, se, games=60, **k):
    return {"section": "value", "sport": "NBA", "label": "1", "lines": 900, "games": games,
            "said": .55, "hit": .5, "value": value, "se": se, **k}


def test_read_needs_enough_games_and_a_clear_result():
    assert sb_.verdict(_r(.10, .02)) == "Winning" and sb_.verdict(_r(-.10, .02)) == "Losing"
    assert sb_.verdict(_r(.05, .02)) == "Can't tell yet"
    assert sb_.verdict(_r(.50, .01, games=17)) == "Too early"
    assert sb_.verdict(_r(.5, None)) == "Too early" and sb_.verdict(_r(None, .1)) == "Too early"


def test_table_filters_league_and_section():
    rows = [_r(.1, .02), _r(.1, .02, sport="NFL"), _r(-.04, .02, section="said", label="70")]
    assert len(sb_.table(rows, "value")) == 2 and len(sb_.table(rows, "value", "NFL")) == 1
    got = sb_.table(rows, "said")[0]
    assert got["App said"] == "70%+" and got["Hit"] == 50


def test_a_chance_that_hits_as_said_reads_on_target():
    assert sb_.said_read(_r(-.004, .007)) == "On target"
    assert sb_.said_read(_r(-.05, .025)) == "Can't tell yet"
    assert sb_.said_read(_r(-.10, .02)) == "Hits less" and sb_.said_read(_r(0, .02, games=5)) == "Too early"


def _ticket(**k):
    leg = {"pick_key": "e1|Points|A|Over|9.5", "sport": "NBA", "event_id": "e1", "market": "Points",
           "selection": "A B", "side": "Over", "point": 9.5, "price": -110, "got": -105,
           "game": "Away X @ Home Y", "commence": (NOW - timedelta(hours=1)).isoformat()}
    return {"id": 3, "book": "FanDuel", "legs": [{**leg, **k}, {**leg, "pick_key": None}]}


def test_only_legs_with_a_real_price_are_compared_to_the_close():
    assert [b["price"] for b in sb_.leg_bets([_ticket()])] == [-105]
    assert sb_.leg_bets([_ticket(got=None)]) == []


def test_parlay_check_warns_only_on_bad_prices():
    legs = [{"p": .55, "label": "A", "event_id": "1"}, {"p": .45, "label": "B", "event_id": "2"}]
    bad = sb_.parlay_check(legs, {"prob": .2475, "ev": .2475 * 3 - 1}, 3.0)
    assert bad["bad"] and bad["weakest"] == "B" and not bad["same_game"]
    assert not sb_.parlay_check(legs, {"prob": .2475, "ev": .2475 * 3.9 - 1}, 3.9)["bad"]
    assert sb_.parlay_check(legs[:1], {}, 3.0) is None
    assert sb_.parlay_check(legs + [{"p": None}], {}, 6.0) == {"known": False, "missing": 1}


def _with_sb(fn, call):
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fn, True
    try:
        return call()
    finally:
        core.sb, core.SB_ON = old


def test_slip_legs_show_in_live_bets():
    def sb(method, table, params=None, **k):
        return [_ticket()] if table == "props_tickets" else []
    got = _with_sb(sb, lambda: live_scores.open_bets(NOW, hours=8))
    assert len(got) == 1 and got[0]["id"] == "t3-0" and got[0]["legs_n"] == 2


def test_slip_legs_from_an_old_game_or_team_market_are_left_out():
    old = (NOW - timedelta(hours=30)).isoformat()
    for t in (_ticket(commence=old), _ticket(market="Moneyline")):
        assert _with_sb(lambda m, table, **k: [t] if table == "props_tickets" else [],
                        lambda: live_scores.open_bets(NOW, hours=8)) == []


def test_saving_a_bet_asks_for_its_closing_price():
    seen = []
    row = {"event_id": "abc", "sport": "NFL", "home": "H", "away": "A", "commence": NOW.isoformat()}

    def sb(method, table, json=None, **k):
        seen.append((table, json[0]["event_id"]))
    _with_sb(sb, lambda: core._track_bet_games([row, dict(row), {**row, "event_id": "espn-1"}]))
    assert seen == [("props_tracked_games", "abc")]


def test_scoreboard_sql_is_private():
    sql = open(os.path.join(ROOT, "supabase", "scoreboard.sql"), encoding="utf-8").read()
    assert "security invoker" in sql and "from public, anon, authenticated" in sql
