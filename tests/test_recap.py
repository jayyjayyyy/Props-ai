"""Recap tab: ESPN/stored normalization, merge, winner, pick markers."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import feeds  # noqa: E402


def _event(state="post", typ="STATUS_FINAL", away_score="101", home_score="98",
           date="2026-12-16T00:30:00Z", eid="401"):
    return {"id": eid, "date": date,
            "status": {"type": {"state": state, "name": typ,
                                "completed": state == "post",
                                "shortDetail": "Final"}},
            "competitions": [{"venue": {"fullName": "TD Garden"},
                              "status": {"type": {"state": state, "name": typ,
                                                  "completed": state == "post",
                                                  "shortDetail": "Final"},
                                         "period": 4, "displayClock": "0.0"},
                              "competitors": [
                                  {"homeAway": "home", "score": home_score,
                                   "team": {"displayName": "Boston Celtics",
                                            "abbreviation": "BOS"},
                                   "records": [{"summary": "20-5"}]},
                                  {"homeAway": "away", "score": away_score,
                                   "team": {"displayName": "New York Knicks",
                                            "abbreviation": "NYK"},
                                   "records": [{"summary": "18-7"}]}]}]}


def test_espn_final_winner_and_records():
    g = feeds.recap_from_espn("NBA", _event())
    assert g["state"] == "final" and g["winner"] == "away"
    assert (g["away_score"], g["home_score"]) == (101, 98)
    assert g["away_record"] == "18-7" and g["venue"] == "TD Garden"
    # 7:30pm ET Dec 15 start (00:30Z Dec 16) is the Dec 15 sports night.
    assert str(feeds.recap_sports_date(g["start"])) == "2026-12-15"


def test_states_live_scheduled_postponed_tie():
    live = feeds.recap_from_espn("NBA", _event(state="in", typ="STATUS_IN_PROGRESS"))
    assert live["state"] == "live" and live["winner"] is None
    pre = feeds.recap_from_espn("NBA", _event(state="pre", typ="STATUS_SCHEDULED",
                                              away_score="0", home_score="0"))
    assert pre["state"] == "scheduled"
    ppd = feeds.recap_from_espn("NHL", _event(state="pre", typ="STATUS_POSTPONED"))
    assert ppd["state"] == "postponed" and ppd["label"] == "Postponed"
    tie = feeds.recap_from_stored({
        "league": "NFL", "espn_event_id": "9", "game_date": "2026-12-13T18:00:00Z",
        "status": "STATUS_FINAL", "completed": True,
        "home_team": "Buffalo Bills", "away_team": "Miami Dolphins",
        "home_score": 20.0, "away_score": 20.0})
    assert tie["state"] == "final" and tie["winner"] is None


def test_merge_prefers_more_finished_and_fills_blanks():
    stored = [feeds.recap_from_stored({
        "league": "NBA", "espn_event_id": "401",
        "game_date": "2026-12-16T00:30:00Z", "status": "STATUS_SCHEDULED",
        "completed": False, "home_team": "Boston Celtics",
        "away_team": "New York Knicks", "home_score": None, "away_score": None,
        "venue": "Stored Arena"})]
    merged = feeds.merge_recap(stored, [feeds.recap_from_espn("NBA", _event())])
    assert len(merged) == 1 and merged[0]["state"] == "final"
    assert merged[0]["winner"] == "away"
    # Stored final survives an ESPN scheduled listing (outage/stale board).
    stored_final = [feeds.recap_from_stored({
        "league": "NBA", "espn_event_id": "401",
        "game_date": "2026-12-16T00:30:00Z", "status": "STATUS_FINAL",
        "completed": True, "home_team": "Boston Celtics",
        "away_team": "New York Knicks", "home_score": 98, "away_score": 101})]
    pre = feeds.recap_from_espn("NBA", _event(state="pre", typ="STATUS_SCHEDULED",
                                              away_score="0", home_score="0"))
    merged = feeds.merge_recap(stored_final, [pre])
    assert len(merged) == 1 and merged[0]["state"] == "final"
    assert merged[0]["away_score"] == 101


def test_summary_counts():
    games = feeds.merge_recap([], [feeds.recap_from_espn("NBA", _event()),
                                   feeds.recap_from_espn(
                                       "NBA", _event(state="in", typ="STATUS_IN_PROGRESS",
                                                     eid="402"))])
    counts = feeds.recap_summary(games)
    assert counts["final"] == 1 and counts["live"] == 1


def test_markers_play_high_and_bet_outcomes():
    game = feeds.recap_from_espn("NBA", _event())
    picks = [{"sport": "NBA", "verdict": "PLAY", "result": "win",
              "home_team": "Boston Celtics", "away_team": "New York Knicks",
              "commence_time": "2026-12-16T00:30:00Z",
              "selection": "Jalen Brunson", "side": "Over", "point": 25.5,
              "market": "Points"},
             {"sport": "NBA", "verdict": "NO", "result": "loss",
              "home_team": "Boston Celtics", "away_team": "New York Knicks",
              "commence_time": "2026-12-16T00:30:00Z",
              "selection": "Ignored", "side": "Under", "point": 1, "market": "Points"},
             # Same teams, different night: must not inherit the marker.
             {"sport": "NBA", "verdict": "HIGH", "result": "loss",
              "home_team": "Boston Celtics", "away_team": "New York Knicks",
              "commence_time": "2026-12-23T00:30:00Z",
              "selection": "Later", "side": "Over", "point": 1, "market": "Points"}]
    bets = [{"sport": "NBA", "result": "loss",
             "game": "New York Knicks @ Boston Celtics",
             "commence_time": "2026-12-16T00:30:00Z",
             "selection": "Boston Celtics", "side": "Moneyline", "market": "Moneyline"}]
    markers = feeds.recap_markers([game], picks, bets)
    text = " | ".join(markers[id(game)])
    assert "⭐ PLAY" in text and "won" in text
    assert "💵 Your bet" in text and "lost" in text
    assert "Ignored" not in text and "Later" not in text


def test_app_wiring():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app = open(os.path.join(root, "app.py")).read() + open(os.path.join(root, "app_style.py")).read()
    assert '"🏁 Recap"' in app and "def recap_tab():" in app
    assert "recap_tab()" in app and "_recap_fetch" in app
    assert "props_game_results" in app and "_espn_scoreboard" in app
    # Even card outline: one border declaration for all sides.
    assert ".rcap {" in app and "border: 1px solid" in app
