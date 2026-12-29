"""BetScore, splits, correlations, line shopping, parlays, live progress."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import prop_lab as lab  # noqa: E402
import ui_propsmadness as pm  # noqa: E402


def _row(**extra):
    row = {
        "sport": "NBA", "market": "Points", "side": "Over", "point": 24.5,
        "selection": "Jayson Tatum", "player/team": "Jayson Tatum",
        "event_id": "g1", "team": "Boston Celtics", "price": -110, "ev": 4.2,
        "prob": 61, "sim": {"prob": 63}, "model": {"prob": 62},
        "agreement": "High", "spread_pp": 2.0, "home": True,
        "book_lines": [
            {"book": "FanDuel", "line": 24.5, "price": -110, "fair": 52.0},
            {"book": "DraftKings", "line": 25.5, "price": -105, "fair": 51.0},
        ],
        "prices": {"FanDuel": -110, "DraftKings": -105},
    }
    row.update(extra)
    return row


def _games():
    games = []
    for i in range(12):
        games.append({
            "id": f"e{i}",
            "value": 20 + i,
            "home": i % 2 == 0,
            "rest": 0 if i % 4 == 0 else 2,
            "minutes": 22 + i,
            "date": f"2026-01-{i + 1:02d}",
            "opp": "NYK" if i % 3 == 0 else "MIA",
            "h2h": i % 3 == 0,
            "mate": "Jaylen Brown",
            "mate_off": i % 5 == 0,
            "mates": {"Jaylen Brown": i % 5 != 0, "Kristaps Porzingis": i % 3 != 0},
            "season": 2026,
        })
    return games


def test_bet_score_is_deterministic_and_bounded():
    row = _row()
    games = _games()
    a = lab.bet_score(row, hit_l5={"rate": 0.8, "n": 5}, hit_l10={"rate": 0.7, "n": 10},
                      matchup_score=78, games=games, line=24.5)
    b = lab.bet_score(row, hit_l5={"rate": 0.8, "n": 5}, hit_l10={"rate": 0.7, "n": 10},
                      matchup_score=78, games=games, line=24.5)
    assert a["score"] == b["score"]
    assert 1 <= a["score"] <= 100
    assert a["used"] >= 4
    weak = lab.bet_score(_row(ev=-8, prob=42, sim={"prob": 40}, model={"prob": 41},
                              agreement="Low", spread_pp=9),
                         hit_l5={"rate": 0.2, "n": 5}, hit_l10={"rate": 0.3, "n": 10},
                         matchup_score=30, games=games, line=24.5)
    assert weak["score"] < a["score"]


def test_bet_score_skips_missing_signals_instead_of_inventing_them():
    thin = lab.bet_score({"prob": 58}, hit_l5=None, hit_l10=None, matchup_score=None)
    assert thin["score"] is not None
    assert all(p["value"] is None for p in thin["parts"] if p["key"] != "model")
    empty = lab.bet_score({})
    assert empty["score"] is None


def test_historical_accuracy_uses_only_graded_wins_and_losses():
    outcomes = (
        [{"sport": "NBA", "market": "Points", "side": "Over", "result": "win"}] * 52
        + [{"sport": "NBA", "market": "Points", "side": "Over", "result": "loss"}] * 30
        + [{"sport": "NBA", "market": "Points", "side": "Over", "result": "push"}] * 4
        + [{"sport": "NBA", "market": "Rebounds", "side": "Over", "result": "win"}] * 20
        + [{"sport": "NHL", "market": "Points", "side": "Over", "result": "win"}] * 20
    )
    got = lab.market_accuracy(outcomes, "NBA", "Points", "Over")
    assert got["n"] == 82
    assert abs(got["rate"] - 52 / 82) < 1e-9
    assert got["label"] == "NBA Points Overs: 63.4% (n=82)"
    small = lab.market_accuracy(outcomes[:3], "NBA", "Points", "Over")
    assert small["rate"] is None and "small sample" in small["label"]
    missing = lab.market_accuracy([], "NBA", "Points", "Over")
    assert missing["n"] == 0 and "no graded history" in missing["label"]


def test_situational_splits_stack_venue_rest_minutes_and_teammate():
    games = _games()
    home = lab.filter_research_games(games, window="L10", venue="Home")
    assert home and all(g["home"] is True for g in home)
    b2b = lab.filter_research_games(games, window="Season", rest="Back-to-back")
    assert b2b and all(g["rest"] == 0 for g in b2b)
    rested = lab.filter_research_games(games, window="Season", rest="1+ day rest")
    assert rested and all(g["rest"] >= 1 for g in rested)
    mins = lab.filter_research_games(games, window="Season", minutes="30+")
    assert mins and all(g["minutes"] >= 30 for g in mins)
    without = lab.filter_research_games(
        games, window="Season", teammate="Jaylen Brown", teammate_mode="Without")
    assert without and all(g["mates"]["Jaylen Brown"] is False for g in without)
    with_him = lab.filter_research_games(
        games, window="Season", teammate="Jaylen Brown", teammate_mode="With")
    assert with_him and all(g["mates"]["Jaylen Brown"] is True for g in with_him)
    stacked = lab.filter_research_games(
        games, window="L10", venue="Home", rest="1+ day rest", minutes="25+",
        teammate="Kristaps Porzingis", teammate_mode="With")
    assert stacked
    assert all(g["home"] and g["rest"] >= 1 and g["minutes"] >= 25
               and g["mates"]["Kristaps Porzingis"] for g in stacked)
    summary = pm.hit_summary(without, 24.5, "Over")
    text = lab.split_readout(summary, len(without))
    assert "/" in text and "%" in text and "avg" in text


def test_unknown_teammate_games_are_dropped_not_guessed():
    games = [{"value": 30, "home": True, "rest": 1, "minutes": 34, "mates": {}}]
    got = lab.filter_research_games(
        games, window="Season", teammate="Jaylen Brown", teammate_mode="Without")
    assert got == []


def test_correlated_teammates_require_real_overlap():
    player = [{"id": f"e{i}", "value": 30 if i < 6 else 10} for i in range(8)]
    mate_hot = [{"id": f"e{i}", "value": 8 if i < 5 else 2} for i in range(8)]
    mate_thin = [{"id": "e0", "value": 8}, {"id": "e1", "value": 9}]
    pairs = lab.correlated_teammates(
        player, 24.5, "Over",
        [
            {"name": "Jaylen Brown", "market": "Rebounds", "line": 5.5, "side": "Over",
             "games": mate_hot},
            {"name": "Bench", "market": "Assists", "line": 2.5, "side": "Over",
             "games": mate_thin},
        ],
        min_n=4,
    )
    assert len(pairs) == 1
    assert pairs[0]["name"] == "Jaylen Brown"
    assert pairs[0]["n"] >= 4
    assert pairs[0]["hits"] <= pairs[0]["n"]
    html = lab.correlated_html(pairs)
    assert "Jaylen Brown" in html and f"{pairs[0]['hits']}/{pairs[0]['n']}" in html


def test_line_shop_ranks_best_price_and_shows_no_vig_edge():
    table = lab.line_shop_table(_row())
    assert table["quotes"][0]["best"] is True
    prices = [q["price"] for q in table["quotes"]]
    assert prices == sorted(prices, reverse=True)
    assert table["fair_odds"] is not None
    html = lab.line_shop_html(table)
    assert "Book odds comparison" in html and "FanDuel" in html and "BEST" in html


def test_discrepancy_and_middle_flags_need_real_line_gaps():
    same = lab.discrepancy_info(_row(book_lines=[
        {"book": "FanDuel", "line": 24.5, "price": -110, "fair": 52},
        {"book": "DraftKings", "line": 24.5, "price": -108, "fair": 51},
    ]))
    assert same["discrepancy"] is False
    gap = lab.discrepancy_info(_row())
    assert gap["discrepancy"] is True
    assert gap["low"] == 24.5 and gap["high"] == 25.5
    over = _row(side="Over", book_lines=[
        {"book": "FanDuel", "line": 21.5, "price": -110, "fair": 52},
    ])
    under = _row(side="Under", selection="Jayson Tatum", book_lines=[
        {"book": "DraftKings", "line": 22.5, "price": -110, "fair": 52},
    ])
    mid = lab.discrepancy_info(over, under)
    assert mid["middle"] is True
    arb_over = _row(book_lines=[{"book": "FanDuel", "line": 24.5, "price": 120, "fair": 45}])
    arb_under = _row(side="Under", book_lines=[{"book": "DraftKings", "line": 24.5, "price": 120, "fair": 45}])
    arb = lab.discrepancy_info(arb_over, arb_under)
    assert arb["arb"] is True
    assert lab.has_discrepancy_or_ev(_row(ev=-1))
    assert not lab.has_discrepancy_or_ev(_row(ev=-1, book_lines=[
        {"book": "FanDuel", "line": 24.5, "price": -110, "fair": 52}]))


def test_smart_parlay_modes_and_payout_calculator():
    rows = [
        _row(selection="A", event_id="g1", bet_score=90, ev=6, point=20.5, price=-110),
        _row(selection="B", event_id="g1", bet_score=88, ev=5, point=8.5, market="Rebounds", price=-115),
        _row(selection="C", event_id="g2", bet_score=80, ev=4, point=22.5, price=-105),
        _row(selection="D", event_id="g3", bet_score=70, ev=3, point=18.5, price=100),
        _row(selection="E", event_id="g4", bet_score=60, ev=2, point=15.5, price=-120),
    ]
    standard = lab.generate_parlay(rows, n=3, mode="Standard")
    assert len(standard) == 3
    assert len({r["event_id"] for r in standard}) == 3
    assert standard[0]["selection"] == "A"
    sgp = lab.generate_parlay(rows, n=2, mode="SGP")
    assert len(sgp) == 2
    assert len({r["event_id"] for r in sgp}) == 1
    mix = lab.generate_parlay(rows, n=4, mode="SGPx")
    assert len(mix) == 4
    pay = lab.parlay_payout(standard, 10)
    assert pay["ok"] and pay["payout"] > 10
    assert 0 < pay["breakeven"] < 100
    missing = lab.parlay_payout([{"selection": "X"}], 10)
    assert missing["ok"] is False


def test_live_progress_uses_real_box_score_numbers_only():
    over = lab.live_progress(18, 24.5, "Over")
    assert over["label"].startswith("18 of 24.5")
    assert 70 < over["pct"] < 80
    assert lab.live_progress(None, 24.5, "Over") is None
    html = lab.live_progress_html(18, 24.5, "Over")
    assert "pm-livebar" in html and "73%" in html


def test_explore_cards_show_betscore_and_can_sort_by_it():
    rows = pm.sample_slate()
    cards = pm.filter_board(rows, sort="BetScore")
    assert cards and cards[0].get("bet_score") is not None
    scores = [c["bet_score"] for c in cards if c.get("bet_score") is not None]
    assert scores == sorted(scores, reverse=True)
    html = pm.card_html(cards[0])
    assert "BetScore" in html
    assert 'pm-betscore' in html and ' class="lg"' not in html
    research = pm.research_head(cards[0]["row"], cards[0]["line"], cards[0]["hit"],
                                grade=cards[0]["grade"], bet_score=cards[0]["bet_score"])
    assert "pm-betscore" in research and "large" in research
    assert str(cards[0]["bet_score"]) in research
    assert "BetScore" in pm.SORTS
    flagged = pm.filter_board(rows, discrepancy=True)
    assert flagged
    assert all(lab.has_discrepancy_or_ev(c["row"]) for c in flagged)
