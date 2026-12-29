"""Burst-polling window and alert deduplication."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import alert_engine  # noqa: E402


NOW = datetime(2026, 12, 29, 0, 0, tzinfo=timezone.utc)


def test_burst_window_is_sixty_to_ninety_minutes_by_default():
    tip_75 = (NOW + timedelta(minutes=75)).isoformat()
    tip_50 = (NOW + timedelta(minutes=50)).isoformat()
    tip_120 = (NOW + timedelta(minutes=120)).isoformat()
    assert alert_engine.in_burst_window(tip_75, NOW) is True
    assert alert_engine.in_burst_window(tip_50, NOW) is False
    assert alert_engine.in_burst_window(tip_120, NOW) is False
    games = [
        {"event_id": "a", "commence_time": tip_75},
        {"event_id": "b", "commence_time": tip_50},
    ]
    due = alert_engine.games_in_burst_window(games, NOW)
    assert [g["event_id"] for g in due] == ["a"]
    assert alert_engine.should_poll_odds_api(games, NOW) is True
    assert alert_engine.should_poll_odds_api([games[1]], NOW) is False


def test_custom_window_and_missing_tip_fail_closed():
    tip = (NOW + timedelta(minutes=40)).isoformat()
    assert alert_engine.in_burst_window(tip, NOW, start_min=45, end_min=30) is True
    assert alert_engine.in_burst_window(None, NOW) is False
    assert alert_engine.in_burst_window("not-a-date", NOW) is False


def test_alert_book_dedupes_until_cooldown_or_better_ev():
    book = alert_engine.AlertBook(cooldown_sec=600)
    alert = {"kind": "ev_spike", "event_id": "g1", "market": "Points",
             "selection": "Tatum", "side": "Over", "point": 27.5, "ev": 3.0}
    assert book.allow(alert, NOW) is True
    assert book.allow(alert, NOW + timedelta(seconds=30)) is False
    better = dict(alert, ev=4.2)
    assert book.allow(better, NOW + timedelta(seconds=40)) is True
    later = NOW + timedelta(seconds=40 + 601)
    assert book.allow(better, later) is True


def test_detect_alerts_finds_ev_discrepancy_and_steam():
    rows = [{
        "event_id": "g1", "sport": "NBA", "market": "Points",
        "selection": "Jayson Tatum", "side": "Over", "point": 24.5,
        "price": -110, "book": "FanDuel", "ev": 4.2, "move_pp": 3.5,
        "agreement": "High",
        "book_lines": [
            {"book": "FanDuel", "line": 24.5, "price": -110},
            {"book": "DraftKings", "line": 26.5, "price": -105},
        ],
    }]
    alerts = alert_engine.detect_alerts(rows)
    kinds = {a["kind"] for a in alerts}
    assert "ev_spike" in kinds
    assert "discrepancy" in kinds or "middle" in kinds
    assert "steam" in kinds
    packed = alert_engine.format_ntfy(alerts[0])
    assert packed["title"] and packed["body"]
