"""Regression tests for competitor-inspired Explore filters and player comparisons."""

import ui_propsmadness as pm


def test_venue_and_rest_filters_require_known_context():
    rows = [
        {"selection": "Home player", "sport": "NBA", "home": True, "rest_days": 2,
         "market": "Points", "side": "Over", "point": 10, "prob": 60,
         "l10_marks": ["hit"] * 8 + ["miss"] * 2},
        {"selection": "Away player", "sport": "NBA", "home": False, "rest_days": 0,
         "market": "Points", "side": "Over", "point": 10, "prob": 60,
         "l10_marks": ["hit"] * 8 + ["miss"] * 2},
        {"selection": "Unknown player", "sport": "NBA", "market": "Points", "side": "Over",
         "point": 10, "prob": 60, "l10_marks": ["hit"] * 8 + ["miss"] * 2},
    ]
    assert [c["row"]["selection"] for c in pm.filter_board(rows, venue="Home")] == ["Home player"]
    assert [c["row"]["selection"] for c in pm.filter_board(rows, rest="0D")] == ["Away player"]
    assert [c["row"]["selection"] for c in pm.filter_board(rows, rest="2D")] == ["Home player"]


def test_venue_and_rest_filters_count_as_active_filters():
    assert pm.active_filter_count() == 0
    assert pm.active_filter_count(venue="Away", rest="3D+") == 2


def test_best_ev_sort_orders_highest_positive_ev_first():
    rows = [
        {"selection": "Low EV", "sport": "NBA", "market": "Points", "side": "Over",
         "point": 10, "price": -110, "ev": 1.2, "prob": 60, "l10_marks": ["hit"] * 7 + ["miss"] * 3},
        {"selection": "High EV", "sport": "NBA", "market": "Points", "side": "Over",
         "point": 10, "price": -110, "ev": 8.5, "prob": 60, "l10_marks": ["hit"] * 7 + ["miss"] * 3},
    ]
    cards = pm.filter_board(rows, sort="Best EV")
    assert [c["row"]["selection"] for c in cards] == ["High EV", "Low EV"]


def test_rest_filter_parses_numeric_strings_and_rejects_invalid_negative_days():
    rows = [
        {"selection": "String rest", "sport": "NBA", "rest": "2", "market": "Points",
         "side": "Over", "point": 10, "prob": 60, "l10_marks": ["hit"] * 8 + ["miss"] * 2},
        {"selection": "Bad rest", "sport": "NBA", "rest_days": -1, "market": "Points",
         "side": "Over", "point": 10, "prob": 60, "l10_marks": ["hit"] * 8 + ["miss"] * 2},
    ]
    cards = pm.filter_board(rows, rest="2D")
    assert [c["row"]["selection"] for c in cards] == ["String rest"]


def test_same_game_peer_comparisons_only_include_matching_market_and_side():
    base = dict(pm.sample_slate()[0])
    base.update({"event_id": "peer-test-game", "selection": "Current Player",
                 "player/team": "Current Player", "market": "Points", "side": "Over"})
    peer = dict(base)
    peer.update({"selection": "Comparable Player", "player/team": "Comparable Player",
                 "point": (pm._num(base.get("point")) or 10) + 2})
    wrong_market = dict(peer, market="Rebounds")
    wrong_side = dict(peer, side="Under")
    peers = pm.same_game_peers(
        [base, peer, wrong_market, wrong_side], base, window="L10", limit=4)
    assert [p["name"] for p in peers] == ["Comparable Player"]
    item = peers[0]["prepared"]
    assert item["row"]["event_id"] == base["event_id"]
    assert item["row"]["market"] == base["market"]
    assert item["row"]["side"] == base["side"]
    html = pm.peer_compare_html(peers)
    assert "Other players" in html and "Comparable Player" in html
    assert "<script" not in html
