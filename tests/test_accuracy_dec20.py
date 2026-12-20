"""Dec 20 2026: games are the unit of evidence, and the NFL sim's shares.

1. Learning. One player's ladder counted once, but the players in one game do not win and
   lose on their own. Counted game by game, the graded boards through Dec 19 carried 1.3x to
   2x more noise than the ladder count said, and an NFL "Overs run 3 points high" nudge and a
   "line moves carry on in full" rule had been switched on by one or two held-out games.
2. NFL sim. Scaling the noisy shares back to one took volume from the big roles, and a prop
   was priced with the days a player got nothing mixed in although the bet is void when he
   does not play. Three seasons of real box scores (2024-25 fitted, 2026 held out).

Made-up data, no network."""
import json
import math
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import learn  # noqa: E402
import sim_cal  # noqa: E402
from bsim import dfs, engine, nfl  # noqa: E402


# ---------- 1. the standard error is counted across games ----------

def test_game_se_counts_games_not_rows():
    # 40 games, 25 props each, and every prop in a game misses the same way.
    rng = random.Random(5)
    vals, groups = [], []
    for g in range(40):
        swing = rng.choice((-0.5, 0.5))
        for _ in range(25):
            vals.append(swing)
            groups.append(f"g{g}")
    mean, se, games = learn.game_se(vals, None, groups)
    assert games == 40
    by_row = 0.5 / math.sqrt(len(vals))
    assert se > 4 * by_row                       # 1,000 rows of evidence are really 40
    assert abs(se - 0.5 / math.sqrt(40)) < 0.02
    # Rows with no game id each count as their own game, as before.
    _m, se_free, g_free = learn.game_se(vals, None, None)
    assert g_free == 1000 and abs(se_free - by_row) < 0.002
    assert learn.n_games(["a", "a", "b", None, None, ""]) == 5
    assert learn.game_se([], None, None) == (0.0, 0.0, 0)


def test_game_gate_needs_games_and_a_clear_gain():
    gains = [0.004] * 50 + [-0.001] * 50
    ok, info = learn.game_gate(gains, None, [f"h{i}" for i in range(100)], [f"t{i}" for i in range(200)])
    assert ok and info["games_holdout"] == 100 and info["games_train"] == 200
    # The same gain from 5 held-out games: not yet, and the reason says more games.
    ok, info = learn.game_gate(gains, None, [f"h{i % 5}" for i in range(100)], [f"t{i}" for i in range(200)])
    assert not ok and info["reason"].startswith("need 12 different held-out games")
    ok, info = learn.game_gate(gains, None, [f"h{i}" for i in range(100)], [f"t{i % 20}" for i in range(200)])
    assert not ok and info["reason"].startswith("need 30 different games in the training slice")
    # Enough games, but the gain is a coin flip.
    rng = random.Random(2)
    noise = [rng.gauss(0.0002, 0.05) for _ in range(300)]
    ok, info = learn.game_gate(noise, None, [f"h{i}" for i in range(300)], [f"t{i}" for i in range(300)])
    assert not ok and "noise" in info["reason"]
    # A change that only pulls toward the books needs the games (half as many), not the proof.
    ok, _ = learn.game_gate(noise, None, [f"h{i % 6}" for i in range(300)], [f"t{i % 15}" for i in range(300)],
                            need_gain=False)
    assert ok
    ok, info = learn.game_gate(noise, None, [f"h{i % 5}" for i in range(300)], [f"t{i % 15}" for i in range(300)],
                               need_gain=False)
    assert not ok and info["reason"].startswith("need")


def test_moves_test_is_the_stronger_one():
    """With the candidate's moves supplied, the gate asks whether they pointed the right way."""
    rng = random.Random(9)
    gains, moves = [], []
    for _ in range(1500):
        p0 = rng.uniform(0.35, 0.65)
        d = rng.choice((-0.03, 0.03))
        y = 1.0 if rng.random() < p0 + d else 0.0          # the move is exactly right
        gains.append((p0 - y) ** 2 - (p0 + d - y) ** 2)
        moves.append(d)
    hg, tg = [f"h{i}" for i in range(1500)], [f"t{i}" for i in range(1500)]
    plain, _ = learn.game_gate(gains, None, hg, tg)
    strong, info = learn.game_gate(gains, None, hg, tg, moves=moves)
    assert strong and info["z"] >= learn.GAME_Z
    assert not plain or info["z"] > info["gain"] / info["gain_se"]
    # Moves that carry nothing do not pass, however many there are.
    gains2 = []
    for d in moves:
        p0 = rng.uniform(0.35, 0.65)
        y = 1.0 if rng.random() < p0 else 0.0
        gains2.append((p0 - y) ** 2 - (p0 + d - y) ** 2)
    assert not learn.game_gate(gains2, None, hg, tg, moves=moves)[0]


# ---------- 2. a handful of games cannot switch a lean on ----------

def _slate(n_games, per_game=40, lean=0.0, seed=1, sport="NFL", shootout=0.0):
    """Graded Over rows: every game has per_game players at a 50% line. lean lifts every
    Over; shootout is a per-game swing that lifts or sinks all of a game's Overs together."""
    rng = random.Random(seed)
    rows = []
    for g in range(n_games):
        tilt = rng.choice((-shootout, shootout))
        for k in range(per_game):
            hit = rng.random() < 0.5 + lean + tilt
            rows.append({"sport": sport, "market": "Rec Yds", "side": "Over", "event_id": f"g{g}",
                         "selection": f"p{g}_{k}", "prob": 0.5, "market_prob": 0.5, "model_prob": 0.5,
                         "result": "win" if hit else "loss",
                         "commence_time": f"2026-11-{1 + g % 28:02d}T18:00:00Z",
                         "book_probs": {"_meta_p_pre_nudge": 0.5}})
    return rows


def test_six_games_of_overs_do_not_nudge_a_sport():
    # Six games where everything went Over: 480 ladders, all leaning the same way.
    rows = _slate(6, per_game=80, lean=0.12, seed=3)
    out, rep = learn.fit_nudge(rows)
    assert not any(out.values()), out
    assert "need 30 games" in rep["NFL|*"]["reason"], rep["NFL|*"]
    # The curve for a bucket with that few games cannot favour a side either.
    learn.fit(rows)
    try:
        spec = learn.STATE["models"][("NFL", "Rec Yds")]
        assert spec["games"] == 6 and spec.get("a", 0.0) == 0.0
        assert abs(learn._apply_cal(spec, 0.5) - 0.5) < 1e-12
        assert abs(learn.calibrated(0.5, 0.5, "NFL", "Rec Yds", "Over") - 0.5) < 1e-9
    finally:
        learn.STATE["models"] = {}; learn.STATE["sport_models"] = {}; learn.STATE["global_model"] = None
    learn.STATE.pop("nudge", None)


def test_a_real_lean_over_many_games_still_nudges():
    rows = _slate(240, per_game=30, lean=0.05, seed=4)
    out, rep = learn.fit_nudge(rows)
    try:
        assert out.get(("NFL", "*"), 0) > 0.02, rep["NFL|*"]
        assert rep["NFL|*"]["games_train"] >= learn.MIN_GAMES_TRAIN and rep["NFL|*"]["z"] >= learn.NUDGE_Z
    finally:
        learn.STATE.pop("nudge", None)


def test_game_swings_do_not_pass_for_a_lean():
    """No lean at all, but each game's props swing together (a shootout or a slog). Forty such
    games must not switch a nudge on: the lean is tested game by game on both slices."""
    adopted = 0
    for seed in range(12):
        rows = _slate(40, per_game=40, lean=0.0, seed=100 + seed, shootout=0.12)
        out, _rep = learn.fit_nudge(rows)
        adopted += 1 if any(out.values()) else 0
    learn.STATE.pop("nudge", None)
    assert adopted <= 1, adopted


def test_line_move_rule_needs_games():
    rng = random.Random(8)
    rows = []
    for g in range(6):                                   # six games, 60 moved lines each
        for k in range(60):
            mv = rng.choice((4.0, -4.0))
            y = rng.random() < 0.5 + mv / 100            # in these games the moves were right in full
            rows.append({"sport": "NFL", "side": "Over", "event_id": f"g{g}", "selection": f"p{g}_{k}",
                         "market": "Rec Yds", "result": "win" if y else "loss", "market_prob": 0.5,
                         "commence_time": f"2026-11-{1 + g:02d}T00:00:00Z", "book_probs": {"_meta_move_pp": mv}})
    assert learn.fit_move_edge(rows) == {}
    assert "need" in learn.LAST_MOVE["NFL"]["reason"] or "margin" in learn.LAST_MOVE["NFL"]["reason"]
    learn.MOVE_LAMBDA.clear()


def test_slope_only_curve_has_no_lean():
    rng = random.Random(6)
    ps = [rng.uniform(0.2, 0.8) for _ in range(400)]
    ys = [1.0 if rng.random() < 0.5 + 0.4 * (p - 0.5) + 0.1 else 0.0 for p in ps]     # overconfident, and Overs +10
    a, b = learn.fit_platt(ps, ys)
    a0, b0 = learn.fit_platt(ps, ys, lean=False)
    assert a > 0.2 and a0 == 0.0 and 0.15 <= b0 < 0.8
    spec = learn._fit_cal(ps, ys, [1.0] * len(ps), lean=False)
    assert spec == {"kind": "platt", "a": 0.0, "b": b0}
    assert learn._fit_cal(ps[:10], ys[:10], [1.0] * 10, lean=False) == {"kind": "shrink"}


# ---------- 3. NFL sim: shares and void days ----------

def _fixture():
    with open(os.path.join(os.path.dirname(__file__), "fixtures_nfl_game.json"), encoding="utf-8") as fh:
        f = json.load(fh)
    return f["D"], f["g"]


def test_mean_keeping_weights_undo_the_scaling_loss():
    rng = np.random.default_rng(3)
    share = np.array([0.60, 0.25, 0.10, 0.05])
    noise = np.exp(0.45 * rng.standard_normal((4, 40000)))
    raw = share[:, None] * noise
    got_raw = (raw / raw.sum(axis=0)).mean(axis=1)
    assert got_raw[0] < 0.585 and got_raw[3] > 0.052         # the big role loses, the small one gains
    w = nfl._mean_keeping(share, noise)
    fixed = w[:, None] * noise
    got = (fixed / fixed.sum(axis=0)).mean(axis=1)
    assert np.allclose(got, share, atol=0.002), got
    # A player with no share stays at none, and an empty team does not divide by zero.
    z = nfl._mean_keeping(np.array([0.7, 0.3, 0.0]), noise[:3])
    assert z[2] == 0.0 and np.all(np.isfinite(z))
    assert np.all(nfl._mean_keeping(np.zeros(3), noise[:3]) == 0.0)


def test_lead_roles_get_their_volume_back():
    D, g = _fixture()
    kw = dict(n=12000, seed=11)
    old = nfl.simulate(D, g, **kw, shareFix=False, idleVoid=False)["sides"][0]
    new = nfl.simulate(D, g, **kw)["sides"][0]
    car = lambda s, j: float(np.mean(s["stats"][j]["car"]))
    rec = lambda s, j: float(np.mean(s["stats"][j]["rec"]))
    lead_c = int(np.argmax(new["carSh"]))
    lead_t = int(np.argmax(new["tgtSh"]))
    assert new["carSh"][lead_c] > 0.3 and new["tgtSh"][lead_t] > 0.15
    assert 1.02 < car(new, lead_c) / car(old, lead_c) < 1.12
    assert 1.02 < rec(new, lead_t) / rec(old, lead_t) < 1.12
    # The quarterback, and so the team's passing, does not move.
    q = new["qbIdx"]
    assert abs(float(np.mean(new["stats"][q]["pyds"])) / float(np.mean(old["stats"][q]["pyds"])) - 1) < 0.02
    # Every player still has one number per run, so run-by-run links between players hold.
    assert {len(st["rec"]) for j, st in enumerate(new["stats"]) if new["played"][j] is None} == {12000}


def test_void_days_are_left_out_of_a_players_own_line():
    D, g = _fixture()
    kw = dict(n=12000, seed=11, shareFix=True)
    with_idle = nfl.simulate(D, g, **kw, idleVoid=False)["sides"][0]
    played = nfl.simulate(D, g, **kw)["sides"][0]
    j = int(np.argmax(played["carSh"]))
    zero = lambda s: float(np.mean((s["stats"][j]["car"] == 0) & (s["stats"][j]["rec"] == 0)))
    assert zero(with_idle) > 0.02          # about 3% of his games were "active, got nothing"
    assert zero(played) < 0.01
    # idle off entirely: nothing to leave out, and the switch is a no-op.
    a = nfl.simulate(D, g, n=3000, seed=4, idle=(0.0, 0.0))["sides"][0]
    b = nfl.simulate(D, g, n=3000, seed=4, idle=(0.0, 0.0), idleVoid=False)["sides"][0]
    assert all(np.array_equal(x["rec"], y["rec"]) for x, y in zip(a["stats"], b["stats"]))


def test_nfl_generation_and_leans():
    assert nfl.VERSION == 7 == engine.SIM_VERSION["NFL"] == sim_cal.MIN_SIM_V["NFL"]
    assert nfl.DEFAULTS["shareFix"] and nfl.DEFAULTS["idleVoid"]
    assert not nfl.OLD_SHAPE["shareFix"] and not nfl.OLD_SHAPE["idleVoid"]
    # Players who played beat the fixed sim's median a little more than half the time on catches,
    # receiving and passing yards, a little less than half on rushing yards.
    lean = {k: dfs.CAL[k][0] for k in ("rec", "recyds", "pyds", "ryds")}
    assert min(lean["rec"], lean["recyds"], lean["pyds"]) > 0 > lean["ryds"] and lean["rec"] > lean["recyds"]
    assert {k: list(v) for k, v in sim_cal.DEFAULT_CAL.items()} == {k: list(v) for k, v in dfs.CAL.items()}
    # Slopes were not touched.
    for k in ("rec", "recyds", "pyds", "ryds"):
        assert dfs.CAL[k][1:] == {"rec": [0.445, 0.746], "recyds": [0.436, 0.661], "pyds": [0.681, 0.681],
                                  "ryds": [0.49, 0.623]}[k]


def test_receivers_catch_their_own_rate_and_completions_stay_level():
    D, g = _fixture()
    old = nfl.simulate(D, g, n=12000, seed=11, catchScale=0.96, cmpScale=1.0)["sides"][0]
    new = nfl.simulate(D, g, n=12000, seed=11)["sides"][0]
    rec = lambda s: sum(float(np.mean(st["rec"])) for j, st in enumerate(s["stats"]) if j != s["qbIdx"])
    yds = lambda s: sum(float(np.mean(st["recyds"])) for j, st in enumerate(s["stats"]) if j != s["qbIdx"])
    assert 1.03 < rec(new) / rec(old) < 1.05           # catches: 1.0 / 0.96 of the rate
    assert abs(yds(new) / yds(old) - 1) < 0.02          # receiving yards do not depend on it
    q = new["qbIdx"]
    cmp_new, cmp_old = float(np.mean(new["stats"][q]["cmp"])), float(np.mean(old["stats"][q]["cmp"]))
    assert abs(cmp_new / cmp_old - 1) < 0.015           # completions keep their level


def test_targets_lean_toward_top_receivers_within_each_position():
    D, g = _fixture()
    flat = nfl.simulate(D, g, n=8000, seed=11, tgtPowPos={})["sides"][0]
    new = nfl.simulate(D, g, n=8000, seed=11)["sides"][0]
    act = new["c"]["active"]
    pos = lambda p: "RB" if p["pos"] == "FB" else p["pos"]
    for grp, up in (("WR", True), ("RB", False)):
        idx = [j for j, p in enumerate(act) if pos(p) == grp and flat["tgtSh"][j] > 0]
        top = max(idx, key=lambda j: flat["tgtSh"][j])
        assert (new["tgtSh"][top] > flat["tgtSh"][top]) == up
        # The group's share of the team's targets does not change.
        assert abs(sum(new["tgtSh"][j] for j in idx) - sum(flat["tgtSh"][j] for j in idx)) < 1e-9
    assert nfl.DEFAULTS["recentW"] == 0.2 and nfl.OLD_SHAPE["recentW"] == 0.4


def test_unlisted_receivers_get_fewer_yards_a_catch():
    D, g = _fixture()
    old = nfl.simulate(D, g, n=8000, seed=11, othYpr=0.92, recScale=1.0)["sides"][0]
    new = nfl.simulate(D, g, n=8000, seed=11)["sides"][0]
    q = new["qbIdx"]
    listed = lambda s: sum(float(np.mean(st["recyds"])) for j, st in enumerate(s["stats"]) if j != q)
    qb = lambda s: float(np.mean(s["stats"][q]["pyds"]))
    assert 1.015 < listed(new) / listed(old) < 1.025       # listed receivers +2%
    assert qb(new) < qb(old)                               # the quarterback loses the unlisted excess


def test_receptions_are_a_default_nfl_market():
    import core
    from jobs import pull
    default = core.PROP_MARKETS["NFL"][:core.DEFAULT_PROPS["NFL"]]
    assert "player_receptions" in default and core.MARKET_NAMES["player_receptions"] == "Receptions"
    assert {"player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"} <= set(default)
    assert "player_receptions" in pull.sched_markets("NFL")
    # A saved list that is the old default picks up receptions once; a list someone chose is left alone.
    old = ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_anytime_td"]
    up = core.upgrade_saved_markets("NFL", list(old))
    assert up[:4] == old and "player_receptions" in up
    assert core.upgrade_saved_markets("NFL", up) == up
    mine = ["player_rush_yds"]
    assert core.upgrade_saved_markets("NFL", mine) == mine
    assert core.upgrade_saved_markets("NBA", ["player_points"]) == ["player_points"]
    assert core.upgrade_saved_markets("NFL", None) is None
    # The sim and grading know the market.
    assert dfs.MARKET_KEY["NFL"]["Receptions"] == "rec"
    assert core.STAT_KEYS["Receptions"] == ["receptions"]

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("dec 20 accuracy tests passed")
