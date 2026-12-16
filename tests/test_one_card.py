"""One card per bet: same game + player/team + market + side combines
across every book AND every line; the headline is the option most
likely to hit (Justin's Dec 16 rule), other options stay listed, and a
materially better-value option is labeled instead of hidden."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core
import ui_panels


def row(point=3.5, prob=71.0, price=-160, book="Pinnacle", side="Over",
        selection="Luka Doncic", market="Assists", verdict="PLAY", ev=None,
        prices=None, kalshi=None, alt=False, alt_only=False, **kw):
    if ev is None:
        ev = round((prob / 100 * core.decimal(price) - 1) * 100, 1)
    r = {
        "event_id": "ev1", "sport": "NBA", "game": "Mavericks @ Celtics",
        "home": "Boston Celtics", "away": "Dallas Mavericks",
        "commence": "2026-12-16T00:30:00Z", "time": "Wed 7:30 PM",
        "market": market, "selection": selection, "player/team": selection,
        "side": side, "point": point,
        "pick": f"{side} {point:g}" if point is not None else side,
        "prob": prob, "p_canonical": prob / 100, "price": price,
        "book": book, "best odds": core.fmt_odds(price), "ev": ev,
        "verdict": verdict, "alt": alt, "alt_only": alt_only,
        "prices": prices if prices is not None else {book: price},
        "book_lines": [{"book": b, "line": point, "price": p,
                        "fair": prob, "converted": False, "sharp": False}
                       for b, p in (prices or {book: price}).items()],
        "books": len(prices or {book: price}), "agreement": "High",
        "alerts": "", "gates": {}, "units": 1.0,
    }
    if kalshi is not None:
        r["kalshi"] = kalshi
    r.update(kw)
    return r


def test_justin_assists_scenario():
    """FanDuel has the better price at Over 4.5; Pinnacle's Over 3.5 is
    more likely to hit. One card, headline = Pinnacle 3.5, FanDuel 4.5
    listed with its chance and labeled best value (its EV beats the
    headline's by more than the materiality bar)."""
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle",
              prices={"Pinnacle": -160, "DraftKings": -165})
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel",
             prices={"FanDuel": 120, "BetMGM": 115})
    cards = core.combine_cards([fd, pin])
    assert len(cards) == 1
    card = cards[0]
    assert card["point"] == 3.5 and card["book"] == "Pinnacle"
    assert card["price"] == -160 and card["prob"] == 71.0
    opts = card["options"]
    assert [o["point"] for o in opts] == [3.5, 4.5]
    assert opts[0]["headline"] and opts[0]["hit_pct"] == 71.0
    assert opts[0]["books"] == [{"book": "Pinnacle", "price": -160},
                                {"book": "DraftKings", "price": -165}]
    assert opts[1]["book"] == "FanDuel" and opts[1]["hit_pct"] == 55.0
    bv = card["best_value"]
    assert bv and bv["point"] == 4.5 and bv["book"] == "FanDuel"
    assert bv["ev_best"] > card["ev"] + core.BEST_VALUE_MIN_PP
    html = ui_panels.options_html(card)
    assert "Most likely to hit:" in html and "Over 3.5 assists" in html
    assert "Pinnacle -160" in html and "71% chance" in html
    assert "Over 4.5 assists" in html and "FanDuel +120" in html
    assert "55% chance" in html and "Best value:" in html


def test_under_mirror_higher_line_most_likely():
    lo = row(point=3.5, prob=38.0, price=150, book="FanDuel", side="Under")
    hi = row(point=4.5, prob=57.0, price=-135, book="Pinnacle", side="Under")
    cards = core.combine_cards([lo, hi])
    assert len(cards) == 1 and cards[0]["point"] == 4.5


def test_opposite_sides_stay_separate():
    over = row(point=3.5, prob=71.0, side="Over")
    under = row(point=3.5, prob=29.0, price=140, side="Under")
    assert len(core.combine_cards([over, under])) == 2


def test_same_line_multi_book_best_price_and_accent_merge():
    a = row(point=24.5, prob=58.0, price=-110, book="FanDuel",
            selection="Luka Doncic", market="Points",
            prices={"FanDuel": -110})
    b = row(point=24.5, prob=58.0, price=-105, book="Pinnacle",
            selection="Luka Dončić", market="Points",
            prices={"Pinnacle": -105, "DraftKings": -112})
    cards = core.combine_cards([a, b])
    assert len(cards) == 1
    card = cards[0]
    assert len(card["options"]) == 1
    assert card["price"] == -105 and card["book"] == "Pinnacle"
    assert [x["book"] for x in card["options"][0]["books"]] == \
        ["Pinnacle", "FanDuel", "DraftKings"]
    # EV follows the merged best price actually shown.
    assert card["ev"] == round((0.58 * core.decimal(-105) - 1) * 100, 1)


def test_whole_line_push_ranking():
    """Over 4 (whole line, 60% conditional, 20% push = 48% true hit)
    must not headline over Over 3.5 at 55% true hit."""
    whole = row(point=4.0, prob=60.0, price=-110, book="FanDuel",
                model={"push_prob": 0.20})
    half = row(point=3.5, prob=55.0, price=-120, book="Pinnacle")
    cards = core.combine_cards([whole, half])
    assert cards[0]["point"] == 3.5
    whole_opt = [o for o in cards[0]["options"] if o["point"] == 4.0][0]
    assert whole_opt["hit_pct"] == 48.0 and whole_opt["push_pct"] == 20.0
    assert "push (refunds)" in ui_panels.options_html(cards[0])


def test_deep_alt_never_headlines():
    main = row(point=4.5, prob=55.0, price=120, book="FanDuel")
    deep = row(point=0.5, prob=97.0, price=-3000, book="FanDuel",
               alt=True, alt_only=True)
    cards = core.combine_cards([deep, main])
    assert cards[0]["point"] == 4.5
    assert [o["point"] for o in cards[0]["options"]] == [4.5, 0.5]
    assert "alt line" in ui_panels.options_html(cards[0])
    # Older saved board without the alt_only stamp: deep-alt guard.
    deep_old = row(point=0.5, prob=97.0, price=-3000, book="FanDuel",
                   alt=True, alt_only=False)
    assert core.combine_cards([deep_old, main])[0]["point"] == 4.5
    # But a differing MAIN line (alt flag only because it is not the
    # modal line) still headlines when most likely.
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle", alt=True)
    assert core.combine_cards([main, pin])[0]["point"] == 3.5


def test_kalshi_option_listed_with_depth():
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle",
              kalshi={"ask_cents": 62, "ask": 0.62, "depth": 1200,
                      "ev": 12.0, "action": "YES"})
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel")
    card = core.combine_cards([fd, pin])[0]
    assert card["options"][0]["kalshi"]["ask_cents"] == 62
    html = ui_panels.options_html(card)
    assert "Kalshi 62¢" in html and "1,200 contracts" in html


def test_malformed_book_row_fails_soft():
    good = row(point=3.5, prob=71.0, price=-160, book="Pinnacle",
               prices={"Pinnacle": -160, "GlitchBook": -50,
                       "NaNBook": float("nan")})
    bad = row(point=4.5, prob=55.0, price=-50, book="GlitchBook",
              prices={"GlitchBook": -50})
    cards = core.combine_cards([bad, good])
    assert len(cards) == 1 and cards[0]["point"] == 3.5
    books = [b["book"] for o in cards[0]["options"] for b in o["books"]]
    assert "GlitchBook" not in books and "NaNBook" not in books


def test_rank_best_and_counts_dedupe():
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle")
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel")
    under = row(point=4.5, prob=45.0, price=110, book="FanDuel",
                side="Under", verdict="HIGH")
    best = core.rank_best([fd, pin, under])
    # One card per prop in Tonight's best (Over headline wins the
    # side-vs-side dedupe as PLAY before HIGH).
    assert len(best) == 1 and best[0]["point"] == 3.5
    import signals
    counts = signals.digest_counts(core.combine_cards([fd, pin, under]))
    assert counts["play"] == 1 and counts["high"] == 1
    assert counts["priced"] == 2


def test_filtered_value_uses_best_value_ev():
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle",
              ev=1.0, verdict="NO")
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel",
             ev=21.0, verdict="PLAY")
    value, likely = core.filtered([fd, pin], min_ev=5, min_prob=60,
                                  hide_flagged=False)
    # The card surfaces in Value on its best-value EV, headline intact.
    assert len(value) == 1 and value[0]["point"] == 3.5
    assert value[0]["best_value"]["point"] == 4.5
    assert len(likely) == 1 and likely[0]["point"] == 3.5


def test_combine_idempotent():
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle")
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel")
    once = core.combine_cards([fd, pin])
    twice = core.combine_cards(once)
    assert len(twice) == 1 and len(twice[0]["options"]) == 2
    # Original board rows untouched (whole-board learning keeps lines).
    assert "options" not in pin and "options" not in fd


def test_alerts_one_per_card_and_headline_switch():
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "jobs", "pull.py")
    spec = importlib.util.spec_from_file_location("pull_onecard", path)
    pull = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pull)
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle")
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel")
    new = pull.new_alerts([fd, pin], before={})
    assert len(new) == 1 and new[0]["point"] == 3.5
    # Headline was 4.5 last pull and already alerted as PLAY; the switch
    # to a 3.5 headline does not re-alert.
    before = {core.pk(fd): "PLAY"}
    assert pull.new_alerts([fd, pin], before=before) == []
    # Upgrade still alerts: known only as HIGH.
    assert len(pull.new_alerts([fd, pin],
                               before={core.pk(fd): "HIGH"})) == 1


def test_sizing_only_headline_staked():
    import learn
    pin = row(point=3.5, prob=71.0, price=-160, book="Pinnacle",
              kalshi={"ask_cents": 62, "ask": 0.62, "depth": 5000})
    fd = row(point=4.5, prob=55.0, price=120, book="FanDuel",
             kalshi={"ask_cents": 50, "ask": 0.50, "depth": 5000})
    rows = [fd, pin]
    headlines = {core.pk(r) for r in core.combine_cards(rows)}
    learn.size_rows(rows, {"id": "justin"}, headline_keys=headlines)
    assert pin["units"] > 0
    assert fd["units"] == 0.0 and fd["verdict"] == "PLAY"  # best-value, unstaked


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("one-card tests passed")
