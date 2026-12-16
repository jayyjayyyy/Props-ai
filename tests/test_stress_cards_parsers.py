"""Stress round 4: combined-card grouping, quick-add paste fuzz,
analyze-slip (Gemini) cleaning, share-card generation, saved
views/favorites corruption, appearance prefs, recap markers."""
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import appearance  # noqa: E402
import core  # noqa: E402
import feeds  # noqa: E402
import quickadd  # noqa: E402
import share  # noqa: E402
import slip  # noqa: E402


def _row(**kw):
    r = {"event_id": "e1", "market": "Points", "selection": "LeBron James",
         "side": "Over", "point": 25.5, "prob": 60, "price": -110,
         "prices": {"FD": -110}, "book": "FD",
         "pick": "LeBron James Over 25.5", "verdict": "HIGH", "ev": 2.0}
    r.update(kw)
    return r


# ---------- 1. combined cards ----------

def test_combine_string_prices_and_malformed_books():
    # Saved boards can carry "-105" as a string; max(str, int) used to
    # crash the whole board render.
    cards = core.combine_cards([
        _row(price="-105", prices={"FD": "-105"}),
        _row(book="DK", price=-110, prices={"DK": -110})])
    assert len(cards) == 1
    assert cards[0]["price"] == -105 and cards[0]["book"] == "FD"
    # Malformed prices containers / counts fail soft, never crash.
    for bad in (_row(prices=[-110]), _row(prices="FD"),
                _row(prices={("FD",): -110}), _row(books="3"),
                _row(point=True), _row(price="-50", prices={"FD": -50})):
        assert len(core.combine_cards([bad, _row(books=2)])) == 1


def test_combine_grouping_keys_normalize():
    # Case/spelling variants of the same bet are one card; Over/Under
    # and different games (even with event ids lost) stay separate.
    assert len(core.combine_cards([_row(side="Over"),
                                   _row(side="over", point=24.5)])) == 1
    assert len(core.combine_cards([_row(market="Points"),
                                   _row(market="points", point=24.5)])) == 1
    assert len(core.combine_cards([_row(event_id=123),
                                   _row(event_id="123", point=24.5)])) == 1
    assert len(core.combine_cards([_row(side="Over"),
                                   _row(side="Under", point=24.5)])) == 2
    assert len(core.combine_cards([
        _row(event_id=None, game="LAL @ BOS"),
        _row(event_id=None, game="NYK @ MIA", point=20.5)])) == 2
    # Unnamed rows key on pick text, not "Over": different picks differ.
    assert len(core.combine_cards([
        _row(selection="", pick="A Over 1.5"),
        _row(selection=None, pick="B Over 2.5", point=2.5)])) == 2


def test_combine_point_string_and_kalshi_glitch():
    cards = core.combine_cards([_row(point="25.5"),
                                _row(point=None, prob=55)])
    assert sorted(o["point"] for o in cards[0]["options"]
                  if o["point"] is not None) == [25.5]
    assert len(cards[0]["options"]) == 2  # "25.5" not merged into None
    # A 0-cent Kalshi glitch must not hide a valid 40-cent ask.
    cards = core.combine_cards([
        _row(kalshi={"ask_cents": 0, "ev": 5}),
        _row(kalshi={"ask_cents": 40, "ev": 5})])
    assert cards[0]["options"][0]["kalshi"]["ask_cents"] == 40


def test_combine_rep_carries_prob_and_headline_syncs():
    # Best-price duplicate with no prob must not headline as unknown.
    cards = core.combine_cards([
        _row(prob=None, price=-100, prices={"FD": -100}),
        _row(prob=70, price=-120, prices={"DK": -120})])
    opt = cards[0]["options"][0]
    assert opt["prob"] == 70.0 and opt["price"] == -100
    # Same price at two books: card book matches the option's book.
    cards = core.combine_cards([_row(book="ZZZ",
                                     prices={"AAA": -110, "ZZZ": -110})])
    assert cards[0]["book"] == cards[0]["options"][0]["book"] == "AAA"
    # No valid price anywhere: glitch price is cleared, not displayed.
    cards = core.combine_cards([_row(price=-50, prices={"FD": -50})])
    assert cards[0]["price"] is None and cards[0]["best odds"] == ""


def test_combine_recombine_keeps_every_line():
    once = core.combine_cards([_row(), _row(point=24.5, prob=70)])
    assert len(once[0]["options"]) == 2
    twice = core.combine_cards(once)
    assert len(twice) == 1 and len(twice[0]["options"]) == 2
    # Duplicate combined cards re-combine without losing lines.
    dup = core.combine_cards(once + once)
    assert len(dup) == 1 and len(dup[0]["options"]) == 2
    assert dup[0]["point"] == 24.5  # most likely still headlines


def test_combine_alt_never_headlines_over_main():
    cards = core.combine_cards([
        _row(point=25.5, prob=60),
        _row(point=10.5, prob=97, price=-5000, prices={"FD": -5000},
             alt=True, alt_only=True)])
    assert cards[0]["point"] == 25.5
    assert len(cards[0]["options"]) == 2


# ---------- 2. quick-add parser ----------

def test_paste_money_lines_are_not_legs_or_stake():
    out = quickadd.parse_paste("$20 to win\nCeltics -3.5")
    assert [l["team"] for l in out["legs"]] == ["Celtics"]
    assert out["stake"] is None  # to-win amount is not the stake
    out = quickadd.parse_paste("bet $10 to win $18\nCeltics -3.5")
    assert out["stake"] == 10.0
    out = quickadd.parse_paste("Stake: $0\nStake: $25\nCeltics ML")
    assert out["stake"] == 25.0
    out = quickadd.parse_paste("Stake: $999,999,999\nCeltics ML")
    assert out["stake"] is None and out["unparsed"]


def test_paste_ambiguous_and_digit_teams():
    assert quickadd.parse_paste("76ers -150")["legs"][0]["market"] == \
        "Moneyline"
    for junk in ("Celtics -3.5 -0", "Tatum 0+ points"):
        out = quickadd.parse_paste(junk)
        assert out["legs"] == [] and out["unparsed"] == [junk]
    out = quickadd.parse_paste("LeBron James over 25.5 points -100000")
    assert out["legs"][0]["odds"] == -100000
    out = quickadd.parse_paste("Celtics ML\nCeltics ML\nCeltics ML")
    assert len(out["legs"]) == 1  # exact duplicates de-duped


def test_paste_huge_and_garbage_input():
    out = quickadd.parse_paste("\n".join(
        f"Player{i} over 1.5 points" for i in range(5000)))
    assert len(out["legs"]) <= 30
    out = quickadd.parse_paste("🏀" * 5000 + "\n\x00\x01 garbage")
    assert out["legs"] == []
    assert quickadd.parse_paste(None)["legs"] == []
    assert quickadd.leg_label(["x"]) == "Bet"
    assert quickadd.leg_label({"player": "X", "market": "Points",
                               "side": "Over", "line": "abc",
                               "odds": "xyz"}) == "X Points Over"


def test_paste_normal_slip_still_reads():
    out = quickadd.parse_paste(
        "LeBron James over 25.5 points -110\nCeltics -3.5 -110\n"
        "Jokic 10+ rebounds -150\nStake: $20")
    assert len(out["legs"]) == 3 and out["stake"] == 20.0
    assert out["legs"][2]["line"] == 9.5


# ---------- 3. analyze slip ----------

def test_slip_norm_market_word_boundaries():
    assert slip.norm_market("unknown market") is None  # not Strikeouts
    assert slip.norm_market("team total") == "Team Total"
    assert slip.norm_market(123) is None
    assert slip.norm_market(["Points"]) is None
    assert slip.norm_market("player points") == "Points"


def test_slip_clean_malformed_legs():
    out = slip.clean({"legs": [
        {"market": 123}, "junk", None,
        {"market": "Points", "sport": ["NBA"], "player": {"a": 1},
         "team": 123, "side": " over ", "line": "inf",
         "odds": 999999999},
        {"market": "Points", "player": "LeBron James", "side": "Over",
         "line": 25.5, "odds": -110},
        {"market": "Points", "player": "LeBron James", "side": "Over",
         "line": 25.5, "odds": -110},  # duplicate
    ], "parlay_odds": "650"})
    assert len(out["legs"]) == 2
    assert out["legs"][0] == {"sport": None, "player": None, "team": None,
                              "market": "Points", "side": "Over",
                              "line": None, "odds": None}
    assert out["parlay_odds"] == 650
    assert len(slip.clean({"legs": [{"market": "Points",
                                     "player": f"P{i}"}
                                    for i in range(500)]})["legs"]) == 30
    assert slip.clean(None) == {"legs": [], "parlay_odds": None}
    assert slip.clean({"legs": {"market": "Points"}})["legs"] == []


def test_slip_text_parse_moneyline_not_spread():
    leg = slip.text_parse("Celtics -150")["legs"][0]
    assert leg["market"] == "Moneyline" and leg["odds"] == -150
    leg = slip.text_parse("Celtics -3.5 -110")["legs"][0]
    assert leg["market"] == "Spread" and leg["line"] == -3.5
    assert slip.text_parse(123)["legs"] == []
    assert slip.text_parse(
        "LeBron James over 25.5 points +10000")["legs"][0]["odds"] == 10000
    assert slip.to_odds("-110.0") == -110
    assert slip.to_odds(True) is None and slip.to_odds(50) is None


# ---------- 4. share card ----------

def _share_font(name, size):
    from PIL import ImageFont
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in (os.path.join(here, "static", "fonts", f"{name}.ttf"),
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def test_share_card_survives_bad_payloads():
    orig = share.FONT
    share.FONT = _share_font
    base = dict(title="LeBron James", pick="Points Over 25.5", prob=60,
                odds="-110", book="FD", game="LAL @ BOS", when="Tonight")
    try:
        assert share.card_png(**base)[:8] == b"\x89PNG\r\n\x1a\n"
        for kw in ({"prob": float("nan")}, {"prob": 150}, {"prob": -20},
                   {"prob": None}, {"prob": "60"}, {"title": None},
                   {"pick": "X" * 5000}, {"odds": "+" + "9" * 500},
                   {"book": None}, {"when": 5}, {"verdict": 5},
                   {"verdict": "PLAY", "units": "2"},
                   {"verdict": "PLAY", "units": float("nan")},
                   {"verdict": "PLAY", "verdict_col": "notacolor"},
                   {"model": "60"}, {"model": float("inf")},
                   {"gates": {"Form": "pass"}},
                   {"gates": [("Form", ["pass"]), (5, "pass"), "ab"]},
                   {"gates": [(f"Gate{i}", "pass") for i in range(30)]},
                   {"l10": "WWL"}, {"head": 123},
                   {"head": "file:///etc/passwd"}):
            png = share.card_png(**{**base, **kw})
            assert png[:8] == b"\x89PNG\r\n\x1a\n", kw
    finally:
        share.FONT = orig


# ---------- 5/6. saved views, favorites, appearance ----------

def test_favorites_corruption():
    assert quickadd.parse_favorites({"players": "LeBron"}) == \
        {"players": [], "teams": []}  # not one pin per letter
    assert quickadd.parse_favorites({"players": 5})["players"] == []
    assert quickadd.parse_favorites(
        {"players": ["LeBron James", 7, None, "LeBron James"]})["players"] \
        == ["LeBron James"]
    assert quickadd.is_favorite("junk", {"players": ["X"]}) is False
    assert quickadd.favorites_first("junk", None) == []


def test_views_corruption_clamped_to_sliders():
    views = quickadd.parse_views([{"name": "v", "settings": {
        "min_prob": 1e308, "h2h_min": -1, "stale_min": True,
        "markets": {f"m{i}": ["x", 5] for i in range(5000)}}}])
    s = views[0]["settings"]
    assert s["min_prob"] == 85 and s["h2h_min"] == 0.40
    assert "stale_min" not in s and len(s["markets"]) == 30
    assert all(v == ["x"] for v in s["markets"].values())
    assert quickadd.parse_views("not json") == []
    assert quickadd.parse_views([{"name": "x", "settings": "junk"}]) == []


def test_appearance_corruption():
    assert appearance.parse_appearance(
        {"theme": ["oled"], "text_size": {"x": 1}}) == ("night", "standard")
    assert appearance.parse_appearance({"theme": "oled",
                                        "text_size": "large"}) == \
        ("oled", "large")
    assert "skel" in appearance.appearance_css(["oled"], None)
    assert appearance.merge_changed({}, {}, [("theme", "oled")]) == \
        (None, {}, False)
    assert "None" not in appearance.skeleton_html(None)
    fb = appearance.BoardFallback()
    assert fb.get(["NBA"], lambda: {"g": 1})[0] == {"g": 1}
    assert fb.last_good(["NBA"]) == {"g": 1}


# ---------- 7. recap markers ----------

_START = datetime(2026, 12, 16, 0, 30, tzinfo=timezone.utc)
_GAME = {"league": "NBA", "away": "New York Knicks",
         "home": "Boston Celtics", "start": _START}
_PICK = {"sport": "NBA", "verdict": "PLAY", "result": "win",
         "home_team": "Boston Celtics", "away_team": "New York Knicks",
         "selection": "Brunson", "side": "Over", "point": 25.5,
         "market": "Points", "commence_time": "2026-12-16T00:30:00Z"}


def test_recap_markers_normal_and_crossed():
    game = dict(_GAME)
    marks = feeds.recap_markers([game], [_PICK], [])
    assert "⭐ PLAY: Brunson Over 25.5 Points — won" in marks[id(game)][0]
    crossed = {**_PICK, "away_team": "Boston Celtics",
               "home_team": "New York Knicks"}
    assert feeds.recap_markers([game], [crossed], [])


def test_recap_markers_wrong_night_and_undated():
    game = dict(_GAME)
    later = {**_PICK, "commence_time": "2026-12-23T00:30:00Z"}
    assert feeds.recap_markers([game], [later], []) == {}
    undated_pick = {k: v for k, v in _PICK.items()
                    if k != "commence_time"}
    assert feeds.recap_markers([game], [undated_pick], []) == {}
    undated_game = {**_GAME, "start": None}
    assert feeds.recap_markers([undated_game], [undated_pick], []) == {}
    # Doubleheader: same teams, same night, two games -> no marker.
    assert feeds.recap_markers([dict(_GAME), dict(_GAME)],
                               [_PICK], []) == {}


def test_recap_markers_malformed_rows():
    game = {**_GAME, "league": "nba"}  # league case must still match
    pick = {**_PICK, "verdict": " play ", "result": " WIN ",
            "selection": "X" * 10000}
    marks = feeds.recap_markers([game], [pick], [pick, pick])
    texts = marks[id(game)]
    assert len(texts) == 2  # one PLAY + one bet, duplicates collapsed
    assert all(len(t) <= 160 and "won" in t for t in texts)
    assert feeds.recap_markers([{**_GAME, "league": ["NBA"]}],
                               [_PICK], []) == {}
    assert feeds.recap_markers("junk", "junk", None) == {}
    # ISO-string start (stored rows) parses instead of crashing.
    game2 = {**_GAME, "start": "2026-12-16T00:30:00Z"}
    assert feeds.recap_markers([game2], [_PICK], [])
    assert feeds.recap_sports_date("garbage") is None
    assert feeds.recap_sports_date(12345) is None
