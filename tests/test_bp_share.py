"""BettingPros share in the learner: adopted only when it helps held out, never from post-tip pulls."""
import os
import random
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("PROPS_JOB", "1")

import bettingpros as bp  # noqa: E402
import learn  # noqa: E402


def _rows(n_games, bp_good, seed=3):
    """Synthetic graded props around a true chance t: either they are the
    sharper number (bp_good) or we are and theirs only adds scatter."""
    rng = random.Random(seed)
    rows = []
    for g in range(n_games):
        for k in range(6):
            t = rng.uniform(0.3, 0.7)
            if bp_good:   # we are noisy, they are close to the truth
                ours = min(0.95, max(0.05, t + rng.gauss(0, 0.12)))
                theirs = min(0.95, max(0.05, t + rng.gauss(0, 0.03)))
            else:         # we are close to the truth, they only add scatter
                ours = min(0.95, max(0.05, t + rng.gauss(0, 0.02)))
                theirs = min(0.95, max(0.05, t + rng.gauss(0, 0.25)))
            y = rng.random() < t
            rows.append({"sport": "NFL", "event_id": f"g{g}", "side": "Over", "result": "win" if y else "loss",
                         "prob": round(ours, 4), "book_probs": {"_meta_bp_prob": round(theirs, 4),
                                                               "_meta_p_pre_bp_share": round(ours, 4)}})
    return rows


def test_share_adopted_when_bettingpros_is_better():
    out = learn.fit_bp_share(_rows(400, bp_good=True))
    assert 0 < out.get("NFL", 0) <= learn.BP_SHARE_MAX
    assert learn.bp_share("NFL") == out["NFL"]
    assert learn.LAST_BP_SHARE["NFL"]["adopted"]


def test_no_share_when_bettingpros_is_noise_or_data_is_thin():
    assert learn.fit_bp_share(_rows(400, bp_good=False)) == {}
    assert learn.bp_share("NFL") == 0.0
    assert learn.fit_bp_share(_rows(5, bp_good=True)) == {}      # too few graded games
    assert "need" in learn.LAST_BP_SHARE["NFL"]["reason"]


def test_fit_falls_back_to_saved_pulls_and_flips_unders():
    rows = _rows(400, bp_good=True)
    over = {}
    for i, r in enumerate(rows):
        p = r["book_probs"].pop("_meta_bp_prob")
        r.update(selection=f"P{i}", market="Rec Yds", point=50.5, commence_time="2026-12-20T18:00:00+00:00")
        if i % 2:
            r["side"] = "Under"
            r["result"] = "loss" if r["result"] == "win" else "win"
            r["prob"] = round(1 - r["prob"], 4)
            r["book_probs"]["_meta_p_pre_bp_share"] = r["prob"]
        over[r["selection"]] = p          # their Over chance; the fit flips it for Unders
    out = learn.fit_bp_share(rows, bp_lookup=lambda r: over.get(r["selection"]))
    assert out.get("NFL", 0) > 0
    learn.fit_bp_share([])                # reset module state for other tests
    assert learn.BP_SHARE == {}


def test_history_lookup_uses_only_pulls_before_tip():
    mmap = {"NFL": {"105": "Rec Yds"}}
    base = {"sport": "NFL", "market_id": 105, "pkey": bp.player_key("Drake London"), "line": 64.5,
            "rec_side": "over"}
    idx = bp.history_index([dict(base, prob=0.55, fetched_at="2026-12-20 04:22:23+00"),
                            dict(base, prob=0.60, fetched_at="2026-12-20 16:17:00+00"),
                            dict(base, prob=0.90, fetched_at="2026-12-20 19:00:00+00")], mmap)
    row = {"sport": "NFL", "market": "Rec Yds", "selection": "Drake London", "point": "64.5",
           "commence_time": "2026-12-20 18:00:00+00"}
    assert bp.over_before(idx, row) == 0.60
    assert bp.over_before(idx, {**row, "commence_time": "2026-12-20 03:00:00+00"}) is None
    assert bp.over_before(idx, {**row, "point": "60.5"}) is None


def test_core_stamps_their_chance_for_the_cards_side():
    import core
    key = ("NFL", "Rec Yds", bp.player_key("Drake London"), 64.5)
    orig = core._bp_now
    core._bp_now = lambda sport: {key: {"rec_side": "under", "prob": 0.58}}
    try:
        card = {"market": "Rec Yds", "selection": "Drake London", "point": 64.5}
        assert core._bp_side_prob("NFL", {**card, "side": "Over"}) == 0.42
        assert core._bp_side_prob("NFL", {**card, "side": "Under"}) == 0.58
        assert core._bp_side_prob("NFL", {**card, "side": "Over", "point": 70.5}) is None
        assert core._bp_side_prob("NFL", {**card, "side": "Yes"}) is None
    finally:
        core._bp_now = orig
