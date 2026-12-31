"""Promo converter, line-movement snapshots, and performance diagnostics."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import wave1  # noqa: E402


def test_bonus_conversion_equalizes_and_reports_percent():
    row = wave1.bonus_conversion(100, 200, -110)
    assert row is not None
    assert row["equalized"] is True
    # +200 bonus: hedge stake = 100 * 2.0 / (1+100/110) wait decimal -110 = 1.9090...
    # hedge = 100 * (3-1) / (1 + 100/110) = 200 / 1.90909 ≈ 104.76
    assert 100 < row["hedge_stake"] < 110
    assert 90 < row["conversion_pct"] < 100
    assert abs(row["bonus_win_profit"] - row["hedge_win_profit"]) < 1e-6


def test_optimal_hedge_picks_the_best_conversion():
    packed = wave1.optimal_hedge_pairing(50, 180, [
        {"book": "A", "price": -150},
        {"book": "B", "price": -110},
        {"book": "C", "price": 105},
    ])
    assert packed["best"]["book"] == "C"
    assert packed["ranked"][0]["conversion_pct"] >= packed["ranked"][-1]["conversion_pct"]


def test_profit_boost_ev_and_kelly_and_novig():
    fair = wave1.no_vig_fair(-110, -110)
    assert fair is not None
    assert abs(fair["prob_a"] - 0.5) < 0.02
    boost = wave1.profit_boost_ev(0.55, -110, 50, bankroll=1000, kelly_mult=0.25)
    assert boost["boosted_decimal"] > wave1.decimal_odds(-110)
    assert boost["ev"] > 0
    assert boost["kelly_stake"] is not None and boost["kelly_stake"] > 0
    dead = wave1.profit_boost_ev(0.40, -110, 10, bankroll=1000)
    assert dead["kelly_fraction"] == 0.0


def test_line_movement_uses_saved_snapshots_and_marks_steam():
    snaps = [
        {"event_id": "g1", "market": "Points", "selection": "Tatum", "side": "Over",
         "point": 26.5, "fair_prob": 0.50, "best_price": -110, "taken_at": "2026-12-01T16:00:00Z"},
        {"event_id": "g1", "market": "Points", "selection": "Tatum", "side": "Over",
         "point": 27.5, "fair_prob": 0.55, "best_price": -115, "taken_at": "2026-12-01T18:00:00Z"},
        {"event_id": "g1", "market": "Points", "selection": "Brown", "side": "Over",
         "point": 4.5, "fair_prob": 0.48, "best_price": -105, "taken_at": "2026-12-01T18:00:00Z"},
    ]
    series = wave1.build_line_movement(snaps, selection="Tatum")
    assert len(series) == 1
    row = series[0]
    assert row["opening"]["point"] == 26.5
    assert row["current"]["point"] == 27.5
    assert row["line_move"] == 1.0
    assert row["steam"] is True
    assert "ticket" not in str(row).lower() or "not stored" in row["note"].lower()
    empty = wave1.build_line_movement([])
    assert empty == []


def test_diagnostics_break_down_book_odds_time_and_stake():
    bets = [
        {"result": "win", "price": -110, "stake": 20, "book": "FanDuel", "sport": "NBA",
         "commence_time": "2026-12-01T00:00:00Z", "created_at": "2026-11-30T23:00:00Z",
         "graded_at": "2026-12-01T03:00:00Z"},
        {"result": "loss", "price": 150, "stake": 10, "book": "DraftKings", "sport": "NHL",
         "commence_time": "2026-12-01T00:00:00Z", "created_at": "2026-11-30T12:00:00Z",
         "graded_at": "2026-12-01T03:10:00Z"},
        {"result": "push", "price": -105, "stake": 15, "book": "FanDuel", "sport": "NBA",
         "commence_time": "2026-12-02T00:00:00Z", "created_at": "2026-12-01T23:40:00Z",
         "graded_at": "2026-12-02T03:00:00Z"},
        {"result": "win", "price": -220, "stake": 60, "book": "FanDuel", "sport": "NFL"},
        {"result": None, "price": -110, "stake": 10, "book": "FanDuel"},
    ]
    diag = wave1.performance_diagnostics(bets)
    assert diag["n"] == 4
    books = {r["name"]: r for r in diag["by_book"]}
    assert books["FanDuel"]["w"] == 2 and books["FanDuel"]["p"] == 1
    assert books["DraftKings"]["l"] == 1
    odds = {r["name"]: r for r in diag["by_odds_band"]}
    assert odds["≤ -200"]["n"] == 1
    assert odds["+111 to +200"]["l"] == 1
    times = {r["name"]: r for r in diag["by_time_before_start"]}
    assert times["30–90 min"]["n"] == 1
    assert times["6 h or more"]["n"] == 1
    assert times["Unknown"]["n"] == 1
    stakes = {r["name"]: r for r in diag["by_stake"]}
    assert stakes["$50 or more"]["n"] == 1
    assert diag["curve"]
    rows = wave1.diagnostics_table_rows(diag["by_book"])
    assert all(r[k] == round(r[k], 2) for r in rows for k in ("Profit", "Units"))
    assert rows[0]["W-L-P"]
