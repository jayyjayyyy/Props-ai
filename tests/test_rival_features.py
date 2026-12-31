"""Hit rate judged by the price, and the Both sides panel (Dec 31 2026)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import ui_propsmadness as pm  # noqa: E402
from similar_players import similar  # noqa: E402


def row(price=-110, hits=7, prob=60.0, **extra):
    r = {"selection": "Test Player", "sport": "NBA", "market": "Points", "side": "Over", "point": 20.5, "price": price,
         "prob": prob, "prob_market": prob and prob - 1, "form": {"l10": [hits / 10, hits, 10]},
         "gates": {g: ["pass", ""] for g in ("Lineup", "Price", "Matchup", "Situation", "Risk")}}
    r.update(extra)
    return r


def tone(r):
    return pm.hit_tone(pm.prepare(r, "L10"))


def test_color_follows_the_price():
    assert tone(row(price=120, hits=6, prob=55)) == "up"
    assert tone(row(price=-250, hits=6, prob=75)) == "down"


def test_hot_run_on_a_losing_price_is_not_green():
    assert tone(row(price=-150, hits=10, prob=55)) == ""
    assert tone(row(price=-150, hits=10, prob=64)) == "up"


def test_no_price_no_color():
    assert tone(row(price=None)) == ""


def test_sort_by_hit_rate_vs_price():
    assert "Hit rate vs price" in pm.SORTS
    a, b = pm.prepare(row(price=-400, hits=8), "L10"), pm.prepare(row(price=150, hits=7), "L10")
    assert pm.hit_gap(b) > pm.hit_gap(a)


def test_both_sides_says_what_the_price_needs():
    hit, miss = pm.both_sides(row(prob=60), "A")
    assert any("60%" in x and "52%" in x for x in hit) and "The matchup grades A." in hit and miss
    assert any("but this price needs" in x for x in pm.both_sides(row(prob=45))[1])


def test_near_tie_shows_a_decimal():
    text = " ".join(pm.both_sides(row(price=-118, prob=54.0))[1])
    assert "54.0%" in text and "54.1%" in text


def test_hot_run_note_only_where_it_was_measured():
    note = "Hot runs are already in the price"
    said = lambda **kw: any(note in x for x in pm.both_sides(row(hits=9, prob=54, **kw))[1])
    assert said() and not said(side="Under") and not said(sport="NHL") and not said(sport="NFL")


def test_splits_in_plain_words_without_engine_jargon():
    r = row()
    r["gates"]["Matchup"] = ["fail", "L10 7/10 · Home 38/51 · vs SA 0/1 · without Fox 10/40 · model 50% (needs 52%) — held back by without Fox 10/40"]
    r["gates"]["Risk"] = ["caution", "Kelly says 0 units at this price"]
    hit, miss = pm.both_sides(r)
    assert "Hit in 38 of 51 at home." in hit and "Hit in 10 of 40 without Fox." in miss
    assert not any("Kelly" in x or "0 of 1" in x or "held back" in x for x in hit + miss)


def test_injury_tag_first_and_never_on_a_team_bet():
    r = row()
    r["gates"]["Lineup"] = ["caution", "Questionable: Some One (Spurs)"]
    assert pm.both_sides(r)[1][0] == "Questionable: Some One (Spurs)."
    r["market"] = "Moneyline"
    assert not any("Questionable" in x for x in pm.both_sides(r)[1])


def test_panel_escapes_and_disappears_without_a_chance():
    r = row()
    r["gates"]["Lineup"] = ["caution", "Questionable: <b>x</b>"]
    assert "<b>x" not in pm.both_sides_html(r)
    assert pm.both_sides_html(row(prob=None)) == ""


def test_similar_players_leaves_him_out():
    faced = [("me", "G", 20, 30, 25), ("a", "G", 21, 31, 18), ("b", "C", 20, 30, 9), ("c", "G", 40, 30, 9), ("d", "G", 20, 12, 9)]
    assert similar(faced, "me", "G", 20, 30) == [(18, 21)]


def test_kalshi_net_uses_the_chance_the_card_shows():
    r = row(prob=56, kalshi={"ask_cents": 58, "action": "NO"}, sim={"prob": 80})
    net = pm.kalshi_view(r, 56)["net"]
    assert net < 0 and f"Kalshi NO 58¢ · {net:+.1f}% net" in pm.card_html(pm.prepare(r))
    assert not pm.kalshi_plus(r)


def test_good_prices_lead_when_nothing_passes():
    cards = [{"ev": -5, "id": 1}, {"ev": 2, "id": 2}, {"ev": None, "id": 3}, {"ev": 1, "id": 4}]
    good, dear = pm.split_by_price(cards)
    assert [c["id"] for c in good] == [2, 4] and [c["id"] for c in dear] == [1, 3]
