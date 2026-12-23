"""Exact-line sportsbook price shopping and market movement display tests."""

import ui_propsmadness as pm


def test_sportsbook_quotes_ignore_invalid_prices_and_rank_payouts():
    row = {"prices": {"DraftKings": -110, "FanDuel": 105, "Bad": 50, "Missing": None}}
    quotes = pm.sportsbook_price_rows(row)
    assert [q["book"] for q in quotes] == ["FanDuel", "DraftKings"]
    assert quotes[0]["price"] == 105


def test_line_movement_labels_probability_points_not_player_points():
    html = pm.line_movement_html({
        "move_pp": 2.5, "recent_move_pp": -0.8,
        "move_velocity_pp_hr": 1.1, "snapshots_n": 3,
    })
    assert "+2.5 pp" in html and "-0.8 pp" in html and "+1.1 pp/hr" in html
    assert "market’s fair chance" in html


def test_prices_panel_compares_books_for_the_exact_line():
    row = pm.sample_slate()[0]
    row.update({
        "prices": {"DraftKings": -110, "FanDuel": 105},
        "move_pp": 1.8, "recent_move_pp": 0.4, "snapshots_n": 2,
    })
    html = pm.prices_html(row, compare=True)
    assert "Compare books · same line" in html
    assert "DraftKings" in html and "FanDuel" in html
    assert "Since first seen" in html and "1.8 pp" in html


def test_best_ev_is_available_as_a_board_sort():
    assert "Best EV" in pm.SORTS
