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
