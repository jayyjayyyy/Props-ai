"""Bankroll/exposure tests. Run: python tests/test_bankroll.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bankroll as bk

CFG = bk.parse_config(None)
assert CFG["bankroll"] == 1000 and CFG["unit_dollars"] == 10
cfg = bk.parse_config('{"bankroll": 2000, "unit_dollars": 25, "max_bet_pct": 4}')
assert cfg["bankroll"] == 2000 and cfg["unit_dollars"] == 25 and cfg["max_day_pct"] == 15
assert bk.parse_config("not json")["bankroll"] == 1000
assert bk.parse_config({"bankroll": -5})["bankroll"] == 1000  # invalid ignored

# stake conversion + caps: 2u at $25 = $50, under 4% of $2000 ($80)
assert bk.stake_for_units(2, cfg) == (50.0, None)
assert bk.stake_for_units(10, cfg) == (80.0, "bet")          # per-bet cap
assert bk.stake_for_units(2, cfg, open_exposure=280) == (20.0, "day")  # 15% day cap $300
assert bk.stake_for_units(0, cfg) == (0.0, None)
assert bk.stake_for_units(None, cfg) == (0.0, None)

# profit math
assert bk.profit_for("win", 100, 150) == 150
assert abs(bk.profit_for("win", 110, -110) - 100) < 1e-9
assert bk.profit_for("loss", 50, -110) == -50
assert bk.profit_for("push", 50, -110) == 0

T1 = {"stake": 100, "result": None, "legs": [
    {"game": "A @ B", "selection": "J. Star", "market": "Points"},
    {"game": "A @ B", "selection": "K. Guard", "market": "Assists"}]}
T2 = {"stake": 50, "legs": [{"game": "C @ D", "selection": "J. Star", "market": "Points"}]}
BET = {"stake": 30, "game": "A @ B", "selection": "J. Star", "market": "Rebounds"}
DONE = {"stake": 999, "result": "win", "legs": [{"game": "X @ Y", "selection": "Z", "market": "Points"}]}
items = bk.normalize([T1, T2, DONE], "ticket") + bk.normalize([BET], "bet")
exp = bk.exposure(items)
assert exp["total"] == 180 and exp["count"] == 3          # graded excluded, stake counted once
by_game = {r["name"]: r["dollars"] for r in exp["by_game"]}
assert by_game == {"A @ B": 130.0, "C @ D": 50.0}          # splits sum to total
assert abs(sum(r["dollars"] for r in exp["by_player"]) - 180) < 0.01
by_player = {r["name"]: r["dollars"] for r in exp["by_player"]}
assert by_player["J. Star"] == 130.0                        # 50 (half T1) + 50 + 30

# overlap warnings: game concentration + correlated ticket; clean book is quiet
warns = bk.overlap_warnings(items, CFG)                     # $130 on A@B = 13% > 10%
assert any("one game" in w for w in warns)
assert any("Correlated ticket" in w for w in warns)
assert bk.overlap_warnings(bk.normalize([T2], "ticket"), CFG) == []
over_day = bk.normalize([{"stake": 200, "legs": [{"game": "E @ F", "selection": "Q",
                                                  "market": "Points"}]}], "ticket")
assert any("day cap" in w for w in bk.overlap_warnings(over_day, CFG))

# candidate warnings: only new problems, per-bet cap flagged
cand_legs = [{"game": "A @ B", "selection": "J. Star", "market": "Points"}]
new = bk.candidate_warnings(items, cand_legs, 100, CFG)
assert any("per-bet cap" in w for w in new)                 # $100 > 5% of $1000
assert bk.candidate_warnings([], [{"game": "G @ H", "selection": "R",
                                   "market": "Points"}], 20, CFG) == []

# curve: start 1000, +150 win, -50 loss, push -> 1100, drawdown 50 from 1150 peak
graded = [
    {"stake": 100, "price": 150, "result": "win", "graded_at": "2026-12-10T00:00:00Z"},
    {"stake": 50, "price": -110, "result": "loss", "graded_at": "2026-12-11T00:00:00Z"},
    {"stake": 40, "price": -110, "result": "push", "graded_at": "2026-12-12T00:00:00Z"},
    {"stake": 0, "price": -110, "result": "win", "graded_at": "2026-12-12T01:00:00Z"},
]
curve = bk.bankroll_curve(graded, CFG)
assert curve["current"] == 1100 and curve["profit"] == 100 and curve["n"] == 3
assert curve["max_drawdown"] == 50 and abs(curve["roi"] - 100 / 150) < 1e-9  # push stake refunded, not ROI stake
assert curve["staked"] == 150 and curve["refunded_staked"] == 40
assert curve["points"][0] == ("start", 1000.0) and curve["points"][-1][1] == 1100
empty = bk.bankroll_curve([], CFG)
assert empty["current"] == 1000 and empty["roi"] is None

s = bk.summary(CFG, items, graded)
assert s["exposure"]["total"] == 180 and s["curve"]["current"] == 1100 and s["warnings"]

print("bankroll tests passed")
