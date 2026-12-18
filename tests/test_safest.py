"""learn.fit_safest: the lowest-loss rule that still breaks even, judged on
the newest nights; core.safest_bets lists tonight's matches only once adopted."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import learn  # noqa: E402


def _graded(nights, holds_up=True, seed=4):
    rnd = random.Random(seed)
    out = []
    for n in range(nights):
        late = n >= int(nights * 0.7)
        for i in range(400):
            price = rnd.choice([-250, -200, -160, -130, -110, 110, 140])
            dec = price / 100 if price > 0 else 100 / -price
            be = 1 / (1 + dec)
            p = min(0.9, max(0.3, be + rnd.uniform(-0.08, 0.12)))
            # bets the app gives 70%+ truly win 78% (beat their ~67% price) unless they stop holding up
            truth = (0.78 if (holds_up or not late) else 0.55) if p >= 0.7 else be
            out.append({"result": "win" if rnd.random() < truth else "loss", "side": "Over", "price": price,
                        "prob": p, "market_prob": be, "model_prob": p, "sim_prob": p,
                        "model_checks": {"l10": 0.6}, "commence_time": f"2026-12-{1 + n:02d}T00:00:00Z"})
    return out


def test_rule_adopted_only_when_the_newest_nights_break_even():
    try:
        rule = learn.fit_safest(_graded(8))
        assert rule and rule["minp"] >= 0.65, learn.LAST_SAFE
        assert learn.LAST_SAFE["adopted"] and learn.LAST_SAFE["holdout"]["roi"] >= 0
        assert "chance" in learn.safe_rule_text()
        assert learn.fit_safest(_graded(8, holds_up=False)) == {}      # held-out nights lose: not surfaced
        assert learn.LAST_SAFE["reason"] == "lost money on the newest nights"
        assert learn.fit_safest(_graded(3)) == {} and "4+" in learn.LAST_SAFE["reason"]
    finally:
        learn.SAFE_RULE.clear(); learn.LAST_SAFE.clear()


def test_safest_bets_match_tonight_only_when_adopted():
    row = {"event_id": "e1", "sport": "NBA", "market": "Points", "selection": "X", "player/team": "X",
           "side": "Over", "point": 20.5, "pick": "Over 20.5", "price": -200, "prob": 74.0, "p_cal": 0.74,
           "prob_market": 68.0, "verdict": "NO", "alt": False, "alt_only": False,
           "model": {"prob": 76.0, "checks": [{"key": "l10", "prob": 70.0}]}, "sim": {"prob": 73.0}}
    try:
        assert core.safest_bets([row]) == []                         # nothing adopted: nothing listed
        learn.SAFE_RULE.update({"minp": 0.7, "lean": None, "agree": True, "minprice": -1000, "l10": 0.6})
        assert [r["selection"] for r in core.safest_bets([row])] == ["X"]
        assert core.safest_bets([{**row, "sim": {"prob": 60.0}}]) == []   # sim below the -200 break-even
        assert core.safest_bets([{**row, "verdict": "OUT"}]) == []
        f = core.safe_features_board(row)
        assert abs(f["be"] - 2 / 3) < 1e-9 and abs(f["l10"] - 0.7) < 1e-9
    finally:
        learn.SAFE_RULE.clear()


if __name__ == "__main__":
    test_rule_adopted_only_when_the_newest_nights_break_even()
    test_safest_bets_match_tonight_only_when_adopted()
    print("safest ok")
