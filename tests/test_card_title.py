"""Team cards name the team; Kalshi NO buys say what NO means."""
import sys, os, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui_panels

SRC = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()


def _card_title():
    body = SRC[SRC.index("def card_title"):SRC.index("\ndef card(")]
    ns = {"TEAM_MARKETS": {"Moneyline", "Spread", "Game Total", "Team Total"}}
    exec(body, ns)
    return ns["card_title"]


def test_titles():
    t = _card_title()
    assert t({"market": "Moneyline", "player/team": "Boston Celtics", "pick": "Boston Celtics"}) == ("Boston Celtics", "to win")
    assert t({"market": "Spread", "player/team": "Boston Celtics", "pick": "Boston Celtics -3.5"}) == ("Boston Celtics", "Spread -3.5")
    assert t({"market": "Game Total", "player/team": "Over", "pick": "Over 220.5"}) == ("Game Total", "Over 220.5")
    assert t({"market": "Points", "player/team": "Jayson Tatum", "pick": "Jayson Tatum Over 27.5"}) == ("Jayson Tatum", "Over 27.5")


def test_no_on_other_team():
    r = {"market": "Moneyline", "selection": "Boston Celtics",
         "kalshi": {"ask_cents": 61, "action": "NO", "team": "New York Knicks", "depth": 10}}
    h = ui_panels.kalshi_line(r)
    assert "New York Knicks to win" in h and "if Boston Celtics wins" in h


def test_no_on_over():
    r = {"market": "Points", "selection": "Jayson Tatum", "side": "Under", "point": 27.5,
         "kalshi": {"ask_cents": 45, "action": "NO", "depth": 10}}
    h = ui_panels.kalshi_line(r)
    assert "Jayson Tatum points over 27.5" in h and "stays under 27.5" in h


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("card title tests passed")


def test_long_shot_percent_not_rescaled():
    import gates
    r = {"prob_market": 0.7, "prob_sharp": 0.8, "sharp_books": 2}
    assert ui_panels.books_pct(r) == 0.7
    assert "1%" in ui_panels.sharp_note(r, 0.7) or ui_panels.sharp_note(r, 0.7) == ""
    assert "80%" not in ui_panels.sharp_note(r, 0.7)
    assert gates._pct(0.7) == 0.7


if __name__ == "__main__":
    test_long_shot_percent_not_rescaled()


def test_canonical_prob_prefers_board_prob_over_raw_model():
    import pricing
    # Model-only board row: no true_prob mirror; prob/EV hold the shipped number.
    r = {"prob": 62.6, "price": -200, "ev": -6.6, "model": {"prob": 92.1}}
    assert abs(pricing.canonical_prob(r) - 0.626) < 1e-9
    # A row with no prob at all still falls back to the model.
    assert abs(pricing.canonical_prob({"model": {"prob": 55.0}}) - 0.55) < 1e-9
    # Saved (DB) rows keep their fraction reading.
    assert abs(pricing.canonical_prob({"prob": 0.62, "pick_key": "k"}) - 0.62) < 1e-9


if __name__ == "__main__":
    test_canonical_prob_prefers_board_prob_over_raw_model()
