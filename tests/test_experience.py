import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import experience as ex

def row(**kw):
    base = {"player/team": "A Player", "selection": "A Player", "pick": "A Player Over 20.5",
            "market": "Points", "game": "BOS @ NYK", "event_id": "g1", "prob": 62.0,
            "edge_pp": 4.0, "ev": 5.0, "verdict": "PLAY", "price": -110,
            "best odds": "-110", "book": "FanDuel",
            "book_lines": [{"book": "FanDuel", "line": 20.5, "price": -110, "fair": 52, "converted": False, "sharp": False},
                           {"book": "DraftKings", "line": 20.5, "price": -125, "fair": 54, "converted": False, "sharp": False}]}
    base.update(kw); return base

# snapshot: verdict agreement + safest/edge/next/exposure
rows = [row(), row(selection="B", **{"player/team": "B"}, prob=80, edge_pp=1, verdict="HIGH"),
        row(selection="C", **{"player/team": "C"}, prob=90, edge_pp=9, verdict="NO")]
snap = ex.tonight_snapshot(rows, games=[{"away_team": "A", "home_team": "B", "commence_time": "2999-01-01T00:00:00Z"}],
                           exposure_total=50, bankroll=1000)
assert snap["best_play"]["selection"] == "A Player"
assert snap["safest"]["selection"] == "B"  # NO verdict excluded despite 90%
assert snap["biggest_edge"]["selection"] == "A Player"
assert snap["next_game"]["home_team"] == "B" and snap["exposure_pct"] == 5.0

# why: exactly 3 + 1, risk from alerts
w = ex.why_pick(row(alerts="Questionable (ankle)", recent_n=10, recent_rate=0.8, move_pp=4))
assert len(w["reasons"]) == 3 and "Questionable" in w["risk"]

# Sparse rows must not receive fabricated matchup/form/price explanations.
sparse = ex.why_pick(row())
assert len(sparse["reasons"]) == 2
assert all("matchup" not in reason.lower() and "recent form" not in reason.lower()
           for reason in sparse["reasons"])
empty = ex.why_pick(row(prob=None, edge_pp=None, ev=None))
assert empty["reasons"] == []

# Evidence snapshot: describe only fields present; never manufacture a confidence score.
ev = ex.evidence_snapshot(row(books=5, spread_pp=2.4, recent_n=10, recent_rate=0.7,
                              sim_share_w=0.6, sim={"prob": 68},
                              gates={"Lineup": ("pass", ""), "Price": ("pending", "")}))
assert [x["label"] for x in ev["items"]] == [
    "Market coverage", "Recent results", "Full-roster simulation", "Checks"]
assert "7 of 10" in ev["items"][1]["detail"]
assert "60% weight" in ev["items"][2]["detail"]
assert any("pending" in x for x in ev["limitations"])
thin = ex.evidence_snapshot(row(books=2, recent_n=3, recent_rate=1.0))
assert len(thin["limitations"]) == 2
assert ex.evidence_snapshot({}) == {"items": [], "limitations": []}

# slip text
txt = ex.slip_text([row(), row(selection="B", **{"player/team": "B"})], dec=3.0, book="FanDuel", stake=10, prob=0.4, indep=0.5)
assert "2-leg parlay" in txt and "+200" in txt and "$30.00" in txt and "linked" in txt

# line shop warning
shop = ex.line_shop(row(), your_book="DraftKings")
assert shop["best"]["book"] == "FanDuel" and "worse" in shop["warning"]
assert "best price" in ex.line_shop(row(), your_book="FanDuel")["warning"]

# correlation
corr = ex.correlation_summary([row(), row(market="Rebounds")], joint=0.30, indep=0.38)
assert corr["pairs"] and "Linked legs" in corr["warning"]

# autopsy causes
assert ex.autopsy_row({"result": "loss", "alerts": "minutes cut", "prob": 60})["cause"] == "minutes/role"
assert ex.autopsy_row({"result": "loss", "actual": 20, "point": 20.5, "prob": 55, "price": -110})["cause"] == "variance"
assert ex.autopsy_row({"result": "loss", "prob": 50, "price": -200})["cause"] == "price"
a = ex.autopsy([{"result": "loss", "prob": 70}, {"result": "win"}])
assert a["n_losses"] == 1 and len(a["items"]) == 1

# tendencies small sample labeled
bets = [{"sport": "NBA", "market": "Points", "result": "win", "stake": 10, "price": -110}] * 2
t = ex.tendencies(bets)
assert t["n"] == 2 and "too few" in t["by_sport"][0]["read"]
bets = [{"sport": "NHL", "market": "Shots", "result": "loss", "stake": 10, "price": -110}] * 12
t = ex.tendencies(bets)
assert "bleeding" in t["by_market"][0]["read"] and t["by_market"][0]["roi"] == -1.0
print("test_experience ok")


# Nightly accuracy: SQL NULLs and alternate saved market fields must not
# silently drop otherwise scoreable paired rows.
night = "2026-12-22T23:00:00+00:00"
acc = ex.nightly_accuracy([
    {"result": "hit", "prob_db": None, "prob": 60, "market_prob": None,
     "prob_market": 55, "commence_time": night},
    {"result": "loss", "prob_db": 0.40, "prob": 99, "market_prob": None,
     "book_probs": {"_meta_consensus_prob": 0.50}, "commence_time": night},
    # Missing both market and app probability: correctly excluded.
    {"result": "win", "prob_db": None, "prob": None, "commence_time": night},
])
assert len(acc["nights"]) == 1
assert acc["nights"][0]["bets"] == 2
assert acc["nights"][0]["games"] == 1
assert acc["nights"][0]["app"] == 0.16
assert abs(acc["nights"][0]["books"] - 0.22625) < 0.0001
print("nightly_accuracy fallback tests ok")
