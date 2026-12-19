"""Round 5: college games pulled only when watched, the nightly app-vs-books
accuracy check, and the books' chance shown beside the app's."""
import importlib
import os
import sys

import experience
import ui_panels

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))


def _pull(value=None):
    """Reload jobs/pull.py with PULL_WATCH_ONLY set to value (None = unset),
    then put the environment back. Plain functions so run_all.py runs them."""
    old = os.environ.pop("PULL_WATCH_ONLY", None)
    try:
        if value is not None:
            os.environ["PULL_WATCH_ONLY"] = value
        import pull
        return importlib.reload(pull)
    finally:
        os.environ.pop("PULL_WATCH_ONLY", None)
        if old is not None:
            os.environ["PULL_WATCH_ONLY"] = old


def test_college_is_watch_only_by_default():
    pull = _pull()
    assert pull.WATCH_ONLY == {"NCAAB", "NCAAF"}
    games = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    keep, skipped = pull.only_tracked("NCAAB", games, {"b"})
    assert [g["id"] for g in keep] == ["b"] and skipped == 2
    keep, skipped = pull.only_tracked("NBA", games, set())
    assert len(keep) == 3 and skipped == 0


def test_watch_only_can_be_turned_off():
    pull = _pull("none")
    assert pull.WATCH_ONLY == set()
    keep, skipped = pull.only_tracked("NCAAB", [{"id": "a"}], set())
    assert len(keep) == 1 and skipped == 0
    _pull()


def test_empty_variable_keeps_the_default():
    # GitHub passes an unset repo variable as an empty string.
    assert _pull("").WATCH_ONLY == {"NCAAB", "NCAAF"}
    _pull()


def _row(night_utc, prob, mkt, res, ev="g1"):
    return {"commence_time": night_utc, "prob": prob, "market_prob": mkt, "result": res, "event_id": ev}


def test_nightly_accuracy_scores_both_on_the_same_bets():
    rows = [
        # Dec 15 7 PM ET game (00:00 UTC Dec 16) counts as the Dec 15 night.
        _row("2026-12-16T00:00:00Z", 0.70, 0.60, "win"),
        _row("2026-12-16T00:00:00Z", 0.30, 0.40, "loss"),
        _row("2026-12-17T00:30:00Z", 0.80, 0.60, "loss", "g2"),
        _row("2026-12-17T00:30:00Z", 0.55, None, "win", "g2"),  # no books number: left out
        _row("2026-12-17T00:30:00Z", 0.55, 0.50, "push", "g2"),  # not graded win/loss
    ]
    acc = experience.nightly_accuracy(rows)
    by = {n["night"]: n for n in acc["nights"]}
    assert set(by) == {"2026-12-15", "2026-12-16"}
    assert by["2026-12-15"]["bets"] == 2 and by["2026-12-15"]["winner"] == "app"
    assert by["2026-12-16"]["bets"] == 1 and by["2026-12-16"]["winner"] == "books"
    assert acc["nights"][0]["night"] == "2026-12-16"  # newest first
    assert acc["since"] == "2026-12-16"
    assert acc["after"]["bets"] == 1 and acc["before"]["bets"] == 2


def test_nightly_accuracy_reads_percents_and_db_fractions():
    rows = [{"commence_time": "2026-12-14T01:00:00Z", "prob_db": 0.6, "market_prob": 55.0,
             "result": "win", "event_id": "x"}]
    n = experience.nightly_accuracy(rows)["nights"][0]
    assert n["app"] == round(0.4 ** 2, 4) and n["books"] == round(0.45 ** 2, 4)
    assert experience.nightly_accuracy([])["nights"] == []


def test_books_line_shows_the_gap():
    assert ui_panels.books_pct({"prob_market": 64.2}) == 64.2
    assert ui_panels.books_pct({"market_prob": 50.0}) == 50.0
    # Percent fields are never rescaled by size: a 0.7% long shot stays 0.7%.
    assert ui_panels.books_pct({"market_prob": 0.7}) == 0.7
    assert ui_panels.books_pct({}) is None
    h = ui_panels.vs_books_html({"prob": 71.0, "prob_market": 64.0})
    assert "Books say <b>64%</b>" in h and "+7 pts" in h
    assert "same as the app" in ui_panels.vs_books_html({"prob": 50.2, "prob_market": 50.0})
    assert ui_panels.vs_books_html({"prob": 60.0}) == ""
