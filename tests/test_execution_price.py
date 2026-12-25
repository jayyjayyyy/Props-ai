"""Execution-price capture: seen vs got, slippage, graceful pre-migration."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import experience as execution  # noqa: E402


def test_slippage_sign_and_label():
    assert execution.slippage_pp(-110, -110) == 0
    assert execution.slippage_pp(-110, 100) > 2.0      # got better
    assert execution.slippage_pp(-110, -120) < -2.0    # book moved away
    assert execution.slippage_pp(None, -110) is None    # slip photo: no seen
    assert execution.slippage_pp(-110, None) is None
    assert "same price" in execution.label(-110, -110, "FanDuel", "FanDuel")
    assert "better" in execution.label(-110, -105)
    assert execution.label(None, -110) == ""


def test_summary_stake_weighted_and_profit_delta():
    bets = [
        {"seen_price": -110, "price": 100, "stake": 100, "result": "win"},
        {"seen_price": -110, "price": -120, "stake": 10, "result": "loss"},
        {"seen_price": None, "price": -110, "stake": 50, "result": "win"},
    ]
    tickets = [{"seen_price": 650, "price": 600, "stake": 20, "result": "loss"}]
    s = execution.summary(bets, tickets)
    assert s["n"] == 3 and s["beat"] == 1 and s["worse"] == 2
    assert s["avg_pp"] > 0  # the $100 better-price bet outweighs the rest
    # Win paid $100 at +100 vs $90.91 at seen -110; losses pay same.
    assert abs(s["profit_delta"] - (100 - 100 * 100 / 110)) < 0.01
    assert s["exec_roi"] is not None


def test_core_capture_and_pre_migration_retry():
    import core
    calls = []

    def fake_sb(method, table, prefer=None, json=None, params=None):
        calls.append((table, json))
        if any("seen_price" in (row or {}) for row in json or []):
            raise Exception("PGRST204 column seen_price does not exist")
        return None

    old_sb, old_on, old_log = core.sb, core.SB_ON, core.log_picks
    core.sb, core.SB_ON, core.log_picks = fake_sb, True, lambda rows: None
    try:
        r = {"sport": "NBA", "event_id": "e1", "game": "A @ B",
             "commence": "2026-12-16T00:00:00Z", "market": "points",
             "selection": "X", "side": "Over", "point": 25.5}
        # pk() needs its key fields; stub it via a full row if needed.
        try:
            err = core.place_bet(r, 25, -105, "FanDuel",
                                 seen_price=-110, seen_book="DraftKings")
        except Exception:
            r.update({"home": "B", "away": "A", "player/team": "X"})
            err = core.place_bet(r, 25, -105, "FanDuel",
                                 seen_price=-110, seen_book="DraftKings")
        assert err is None
        saved = calls[-1][1][0]
        assert saved["price"] == -105 and saved["book"] == "FanDuel"
        assert saved["stake"] == 25.0 and "seen_price" not in saved

        calls.clear()
        rows = [{"market": "points", "selection": "X", "side": "Over",
                 "point": 25.5, "price": -110, "seen_price": -110,
                 "execution_price": -105, "event_id": "e1",
                 "home": "B", "away": "A", "commence": "2026-12-16T00:00:00Z",
                 "sport": "NBA", "game": "A @ B", "pick": "X Over 25.5"}]
        err = core.save_ticket(rows, price=250, stake=10, book="FanDuel",
                               source="parlay", seen_price=265,
                               seen_book="DraftKings")
        assert err is None, err
        saved = [j for t, j in calls if t == "props_tickets"][-1][0]
        assert saved["price"] == 250 and "seen_price" not in saved
        leg = saved["legs"][0]
        assert leg["price"] == -105 and leg["seen_price"] == -110
        assert leg["event_id"] == "e1"
    finally:
        core.sb, core.SB_ON, core.log_picks = old_sb, old_on, old_log


def test_execution_clv_uses_filled_price():
    import core
    seen = {}

    def fake_clv(rows):
        seen["rows"] = rows
        return {"avg": 1.0, "beat": 0.5, "n": len(rows),
                "eligible": len(rows), "coverage": 1.0}

    old = core.closing_line_value
    core.closing_line_value = fake_clv
    try:
        out = core.execution_clv([
            {"price": -105, "seen_price": -110, "event_id": "e1",
             "commence_time": "2026-12-16T00:00:00Z"},
            {"price": None, "event_id": "e2",
             "commence_time": "2026-12-16T00:00:00Z"},
        ])
        assert out["n"] == 1
        assert seen["rows"][0]["price"] == -105  # filled, not seen
    finally:
        core.closing_line_value = old


def test_tendencies_use_ticket_execution_price():
    import experience
    t = experience.tendencies([], [
        {"sport": "NBA", "result": "win", "stake": 10, "price": 200,
         "seen_price": 250, "legs": []},
        {"sport": "NBA", "result": "loss", "stake": 10, "price": 200,
         "seen_price": 250, "legs": []},
        {"sport": "NBA", "result": "loss", "stake": 10, "price": 200,
         "seen_price": 250, "legs": []},
    ])
    row = [x for x in t["by_market"] if x["name"] == "Parlay / ticket"][0]
    # +20 win, -10, -10 at execution +200 -> ROI 0; seen +250 would differ.
    assert row["roi"] == 0


def test_app_wiring():
    app = open(os.path.join(ROOT, "app.py")).read()
    for needle in ("seen_price=parse_odds", "App saw", "Odds you got",
                   "execution.summary", "You vs the closing line",
                   "Model CLV (vs seen price)"):
        assert needle in app, needle
    schema = open(os.path.join(ROOT, "supabase", "schema.sql")).read()
    assert schema.count("seen_price") >= 4
    chunk = open(os.path.join(
        ROOT, "docs", "schema-chunks", "13-execution-price.sql")).read()
    assert "props_bets" in chunk and "props_tickets" in chunk


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("execution price tests passed")
