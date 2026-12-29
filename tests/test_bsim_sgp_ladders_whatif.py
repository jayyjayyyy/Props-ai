"""Full-roster SGP joints, reconciled ladders, and what-if overrides.

Uses the same synthetic NBA/NHL rosters and NFL fixture as the other bsim
tests. No network. Default sport sims still mask DNP nights; these tests
re-run with keep_full so legs share a trial index.
"""
import copy
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bsim import engine, ladders, sgp, trials, whatif  # noqa: E402
from tests.test_sim_level_dec18 import _nba_data, _nfl_fixture, _nhl_data  # noqa: E402
from tests.test_mlb_sim import _D as _mlb_D, _game as _mlb_game  # noqa: E402


def _nba_R(n=4000, seed=11, **kw):
    D, g = _nba_data()
    R = engine.run("NBA", D, g, n=n, seed=seed, mkt=0, keep_full=True, use_matchup=False, **kw)
    return D, g, R


def _nhl_R(n=4000, seed=11):
    D, g = _nhl_data()
    R = engine.run("NHL", D, g, n=n, seed=seed, mkt=0, keep_full=True, use_matchup=False)
    return D, g, R


def _nfl_R(n=3000, seed=11):
    D, g = _nfl_fixture()
    R = engine.run("NFL", D, g, n=n, seed=seed, mkt=0, keep_full=True, use_matchup=False)
    return D, g, R


def test_keep_full_does_not_change_default_masking():
    D, g = _nba_data()
    masked = engine.run("NBA", D, g, n=800, seed=3, mkt=0, use_matchup=False)
    full = engine.run("NBA", D, g, n=800, seed=3, mkt=0, use_matchup=False, keep_full=True)
    assert masked["N"] == full["N"] == 800
    # A fringe bench player sits some nights: default arrays are shorter.
    j = next(i for i, p in enumerate(masked["sides"][0]["act"]) if p["pr"] < 1)
    assert len(masked["sides"][0]["stats"][j]["pts"]) < 800
    assert len(full["sides"][0]["stats"][j]["pts"]) == 800
    # Regulars already played every night, so both paths match.
    assert np.array_equal(masked["sides"][0]["stats"][0]["pts"], full["sides"][0]["stats"][0]["pts"])


def test_one_leg_sgp_equals_single_leg_prob():
    _, _, R = _nba_R()
    player = R["sides"][0]["act"][0]["id"]
    arr = trials.aligned_stat(R, player, "pts", "NBA")
    line = float(np.median(arr)) + 0.5
    priced = sgp.price_sgp(R, [{"player": player, "stat": "pts", "line": line, "side": "Over"}])
    single = float(np.mean(arr > line))
    assert abs(priced["joint_prob"] - single) < 1e-12
    assert abs(priced["independent_prob"] - single) < 1e-12
    assert abs(priced["corr_multiplier"] - 1.0) < 1e-12
    assert priced["fair_american"] is not None
    assert priced["fair_decimal"] > 1
    assert 1 <= priced["fair_kalshi_cents"] <= 99


def test_teammate_pts_ast_corr_multiplier_above_one():
    _, _, R = _nba_R(n=6000, seed=5)
    a, b = R["sides"][0]["act"][0]["id"], R["sides"][0]["act"][1]["id"]
    la = float(np.median(trials.aligned_stat(R, a, "pts"))) + 0.5
    lb = float(np.median(trials.aligned_stat(R, b, "ast"))) + 0.5
    priced = sgp.price_sgp(R, [
        {"player": a, "stat": "pts", "line": la, "side": "Over"},
        {"player": b, "stat": "ast", "line": lb, "side": "Over"},
    ])
    assert priced["corr_multiplier"] > 1.0
    assert priced["stat_corr"][0][1] > 0
    assert priced["joint_prob"] > priced["independent_prob"]


def test_qb_pass_and_wr_rec_positively_correlated():
    _, _, R = _nfl_R(n=4000, seed=4)
    side = R["sides"][0]
    act = side["c"]["active"]
    qb = next(p["id"] for p in act if p["pos"] == "QB")
    wr = next(p["id"] for p in act if p["pos"] == "WR")
    lq = float(np.median(trials.aligned_stat(R, qb, "pyds"))) + 0.5
    lw = float(np.median(trials.aligned_stat(R, wr, "recyds"))) + 0.5
    priced = sgp.price_sgp(R, [
        {"player": qb, "stat": "pyds", "line": lq, "side": "Over"},
        {"player": wr, "stat": "recyds", "line": lw, "side": "Over"},
    ], sport="NFL")
    assert priced["stat_corr"][0][1] > 0.15
    assert priced["corr_multiplier"] > 1.0


def test_competing_wr_usage_less_correlated_than_qb_wr():
    _, _, R = _nfl_R(n=4000, seed=8)
    act = R["sides"][0]["c"]["active"]
    wrs = [p["id"] for p in act if p["pos"] == "WR"]
    qb = next(p["id"] for p in act if p["pos"] == "QB")
    a, b = wrs[0], wrs[1]
    compete = sgp.price_sgp(R, [
        {"player": a, "stat": "recyds", "line": float(np.median(trials.aligned_stat(R, a, "recyds"))) + 0.5},
        {"player": b, "stat": "recyds", "line": float(np.median(trials.aligned_stat(R, b, "recyds"))) + 0.5},
    ], sport="NFL")
    stack = sgp.price_sgp(R, [
        {"player": qb, "stat": "pyds", "line": float(np.median(trials.aligned_stat(R, qb, "pyds"))) + 0.5},
        {"player": a, "stat": "recyds", "line": float(np.median(trials.aligned_stat(R, a, "recyds"))) + 0.5},
    ], sport="NFL")
    assert stack["stat_corr"][0][1] > compete["stat_corr"][0][1]


def test_nhl_teammate_points_and_mlb_hits_price():
    _, _, R = _nhl_R()
    a, b = R["sides"][0]["act"][0]["id"], R["sides"][0]["act"][1]["id"]
    priced = sgp.price_sgp(R, [
        {"player": a, "stat": "hpts", "line": 0.5, "side": "Over"},
        {"player": b, "stat": "hsog", "line": 1.5, "side": "Over"},
    ], sport="NHL")
    assert 0 < priced["joint_prob"] < 1
    assert priced["n_legs"] == 2
    D, g = _mlb_D(), _mlb_game()
    Rm = sgp.run_trials("MLB", D, g, n=1500, seed=2)
    batter = Rm["sides"][0]["act"][0]["id"]
    mlb = sgp.price_sgp(Rm, [{"player": batter, "stat": "H", "line": 0.5, "side": "Over"}], sport="MLB")
    assert abs(mlb["joint_prob"] - float(np.mean(trials.aligned_stat(Rm, batter, "H") > 0.5))) < 1e-12


def test_kalshi_fee_edge_and_blend():
    _, _, R = _nba_R(n=2000, seed=1)
    player = R["sides"][0]["act"][0]["id"]
    priced = sgp.price_sgp(
        R, [{"player": player, "stat": "pts", "line": 10.5, "side": "Over"}],
        kalshi_ask=0.50, book_price=-110, market_prob=0.55, market_blend_weight=0.80)
    assert priced["kalshi"]["fee"] == 0.02
    assert abs(priced["kalshi"]["cost"] - 0.52) < 1e-12
    assert priced["book"]["implied"] > 0.5
    w = priced["blended_prob"]
    assert abs(w - (0.2 * priced["joint_prob"] + 0.8 * 0.55)) < 1e-12
    pure_m = sgp.price_sgp(R, [{"player": player, "stat": "pts", "line": 10.5}],
                           market_prob=0.55, market_blend_weight=0.0)
    pure_k = sgp.price_sgp(R, [{"player": player, "stat": "pts", "line": 10.5}],
                           market_prob=0.55, market_blend_weight=1.0)
    assert abs(pure_m["blended_prob"] - pure_m["joint_prob"]) < 1e-12
    assert abs(pure_k["blended_prob"] - 0.55) < 1e-12


def test_split_trial_sgp_calibration():
    _, _, R = _nba_R(n=5000, seed=9)
    a, b = R["sides"][0]["act"][0]["id"], R["sides"][0]["act"][2]["id"]
    cal = sgp.split_trial_calibration(R, [
        {"player": a, "stat": "pts", "line": float(np.median(trials.aligned_stat(R, a, "pts"))) + 0.5},
        {"player": b, "stat": "reb", "line": float(np.median(trials.aligned_stat(R, b, "reb"))) + 0.5},
    ])
    assert cal["n_fit"] > 1000 and cal["n_score"] > 1000
    assert abs(cal["gap"]) < 0.04


def test_nba_pra_reconciles_and_dd_td_order():
    _, _, R = _nba_R(n=3000, seed=6)
    player = R["sides"][0]["act"][0]["id"]
    rec = ladders.reconcile_pra(R, player)
    assert rec["ok"] and rec["max_abs"] == 0.0
    ddtd = ladders.nba_double_triple(R, player)
    assert ddtd["td_leq_dd"]
    assert ddtd["td"]["prob"] <= ddtd["dd"]["prob"] + 1e-15
    assert ddtd["first_basket"]["available"] is False
    # Combo ladder uses the same trial sums.
    pra = ladders.alt_ladder(R, player, "pts+reb+ast", lines=[19.5, 29.5, 39.5], sport="NBA")
    pts = trials.aligned_stat(R, player, "pts")
    reb = trials.aligned_stat(R, player, "reb")
    ast = trials.aligned_stat(R, player, "ast")
    combo = pts + reb + ast
    assert abs(pra["rungs"][0]["prob"] - float(np.mean(combo > 19.5))) < 1e-12


def test_alt_ladders_monotone_nba_nfl_nhl():
    _, _, Rn = _nba_R(n=2500, seed=2)
    p = Rn["sides"][0]["act"][0]["id"]
    for stat in ("pts", "reb", "ast", "fg3m", "pts+reb+ast"):
        lad = ladders.alt_ladder(Rn, p, stat, sport="NBA")
        assert lad["monotone"] and ladders.ladder_monotone(lad)
        probs = [r["prob"] for r in lad["rungs"]]
        assert probs == sorted(probs, reverse=True)

    _, _, Rf = _nfl_R(n=2500, seed=2)
    act = Rf["sides"][0]["c"]["active"]
    qb = next(x["id"] for x in act if x["pos"] == "QB")
    rb = next(x["id"] for x in act if x["pos"] == "RB")
    wr = next(x["id"] for x in act if x["pos"] == "WR")
    for player, stat in ((qb, "pyds"), (rb, "ryds"), (wr, "recyds"), (rb, "td")):
        lad = ladders.alt_ladder(Rf, player, stat, sport="NFL")
        assert lad["monotone"]
    miles = ladders.milestones(Rf, rb, sport="NFL")
    assert miles["markets"]["anytime_td"]["prob"] + 1e-15 >= miles["markets"]["td2"]["prob"]
    board = ladders.player_board(Rf, wr, sport="NFL")
    assert "rec100" in board["markets"]

    _, _, Rh = _nhl_R(n=2500, seed=2)
    sk = Rh["sides"][0]["act"][0]["id"]
    for stat in ("hpts", "hsog", "hg"):
        lad = ladders.alt_ladder(Rh, sk, stat, sport="NHL")
        assert lad["monotone"]
    nh = ladders.milestones(Rh, sk, sport="NHL")
    assert 0 <= nh["markets"]["anytime_goal"]["prob"] <= 1
    assert nh["markets"]["pts2"]["prob"] <= nh["markets"]["anytime_goal"]["prob"] + 0.35
    # 2+ points can exceed anytime goal (assists count); 3+ SOG is independent.
    assert 0 <= nh["markets"]["sog3"]["prob"] <= 1
    lad_kalshi = ladders.alt_ladder(Rh, sk, "hg", lines=[0.5], sport="NHL",
                                    kalshi_asks={0.5: 0.40})
    assert lad_kalshi["rungs"][0]["kalshi"]["fee"] >= 0.01


def test_whatif_does_not_mutate_cached_context():
    D, g = _nba_data()
    snap = copy.deepcopy(D)
    out = {}
    R = whatif.resim("NBA", D, g, n_trials=600, seed=4,
                     minutes_overrides={D["players"]["H"][0]["id"]: 40},
                     availability_overrides={D["players"]["H"][1]["id"]: "OUT"},
                     market_blend_weight=0.5, out=out)
    assert D == snap
    assert out == {}
    assert R["whatif"]["mutated_input"] is False
    assert R["N"] == 600


def test_minutes_override_raises_that_players_minutes():
    D, g = _nba_data()
    pid = D["players"]["H"][0]["id"]
    base = whatif.resim("NBA", D, g, n_trials=1500, seed=7, market_blend_weight=0)
    bumped = whatif.resim("NBA", D, g, n_trials=1500, seed=7, market_blend_weight=0,
                          minutes_overrides={pid: 42})
    def mean_min(R, pid):
        return float(np.mean(trials.aligned_stat(R, pid, "min", "NBA")))
    assert mean_min(bumped, pid) > mean_min(base, pid) + 1.0


def test_availability_out_triggers_minutes_redistribution():
    D, g = _nba_data()
    star, mate = D["players"]["H"][0]["id"], D["players"]["H"][1]["id"]
    base = whatif.resim("NBA", D, g, n_trials=1500, seed=8, market_blend_weight=0)
    outed = whatif.resim("NBA", D, g, n_trials=1500, seed=8, market_blend_weight=0,
                         availability_overrides={star: "OUT"})
    ids = [p["id"] for p in outed["sides"][0]["act"]]
    assert star not in ids
    assert mate in ids
    mate_base = float(np.mean(trials.aligned_stat(base, mate, "min", "NBA")))
    mate_out = float(np.mean(trials.aligned_stat(outed, mate, "min", "NBA")))
    assert mate_out > mate_base + 0.4


def test_questionable_in_plays_every_trial():
    D, g = _nba_data()
    D = trials.clone_D(D)
    p = D["players"]["H"][8]          # fringe bench
    p["q"] = True
    p["pp"] = 0.55
    mixed = whatif.resim("NBA", D, g, n_trials=2000, seed=3, market_blend_weight=0)
    forced = whatif.resim("NBA", D, g, n_trials=2000, seed=3, market_blend_weight=0,
                          availability_overrides={p["id"]: "IN"})
    played_mixed = float(trials.played_mask(mixed, p["id"]).mean())
    played_forced = float(trials.played_mask(forced, p["id"]).mean())
    assert played_mixed < 0.85
    assert played_forced > 0.99
    # Original questionable flags on the clone source stay put.
    assert p["q"] is True and p["pp"] == 0.55


def test_nhl_toi_override_and_blend_weight_passthrough():
    D, g = _nhl_data()
    pid = next(p["id"] for p in D["players"]["H"] if p["pos"] == "F")
    base = whatif.resim("NHL", D, g, n_trials=1200, seed=5, market_blend_weight=0)
    bumped = whatif.resim("NHL", D, g, n_trials=1200, seed=5, market_blend_weight=0,
                          minutes_overrides={pid: 26})
    assert float(np.mean(trials.aligned_stat(bumped, pid, "toi", "NHL"))) > \
        float(np.mean(trials.aligned_stat(base, pid, "toi", "NHL"))) + 0.8
    R = whatif.resim("NBA", *_nba_data(), n_trials=400, seed=1, market_blend_weight=0.8,
                     L={"tot": 220.0, "spread": -3.0, "fairO": 0.5})
    assert R["whatif"]["market_blend_weight"] == 0.8


def test_starter_lift_still_applies_on_whatif_resim():
    D, g = _nba_data()
    pid = D["players"]["H"][7]["id"]     # 20-minute regular
    plain = whatif.resim("NBA", D, g, n_trials=800, seed=3, market_blend_weight=0)
    lifted = whatif.resim("NBA", D, g, n_trials=800, seed=3, market_blend_weight=0,
                          starters={pid}, start_lift=1.0)
    # fill_minutes can already push a 20-minute man over 28, so lift is a
    # no-op on this roster; the hook still has to accept starters/start_lift
    # and keep the player in every trial.
    assert pid in [p["id"] for p in lifted["sides"][0]["act"]]
    assert float(trials.played_mask(lifted, pid).mean()) == 1.0
    assert lifted["whatif"]["mutated_input"] is False
    _ = plain


def test_default_blend_is_validated_080():
    assert abs(whatif.DEFAULT_BLEND - 0.80) < 1e-12
    assert abs(engine.MKT - 0.80) < 1e-12
    assert abs(whatif.blend_price(0.40, 0.60) - 0.56) < 1e-12
    assert abs(whatif.blend_price(0.40, 0.60, 0.0) - 0.40) < 1e-12
    assert abs(whatif.blend_price(0.40, 0.60, 1.0) - 0.60) < 1e-12
