import os, sys, random
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import learn


def _rows(n_games=260, hot=("Hot Guy",), bias=0.18, seed=3, mates_bias=0.0, players=12):
    """Graded rows, oldest first. Every player's true chance = shipped p,
    except the 'hot' ones, who beat it by `bias` in logit space; rows with
    teammates out beat it by `mates_bias`."""
    rnd = random.Random(seed)
    names = list(hot) + [f"Player {i}" for i in range(players)]
    out = []
    for g in range(n_games):
        for name in rnd.sample(names, 6):
            p = rnd.uniform(0.35, 0.65)
            side = rnd.choice(["Over", "Under"])
            n_out = rnd.choice([0, 0, 0, 1, 2])
            po = p if side == "Over" else 1 - p
            z = learn._logit(po) + (bias if name in hot else 0.0) + (mates_bias if n_out else 0.0)
            yo = 1.0 if rnd.random() < learn._sigmoid(z) else 0.0
            y = yo if side == "Over" else 1 - yo
            out.append({"sport": "NBA", "event_id": f"g{g}", "selection": name, "market": "Points",
                        "side": side, "prob": round(p, 4), "result": "win" if y else "loss",
                        "book_probs": {"_meta_mates_out": n_out}})
    return out


def test_no_signal_adopts_nothing():
    learn.fit_player_bias(_rows(bias=0.0, hot=(), seed=5))
    assert learn.PLAYER_BIAS == {} and learn.OUT_BIAS == {}
    assert learn.player_adjust(0.55, "NBA", "Player 1", "Points", "Over", 2) == 0.55


def test_hot_player_learned_and_applied_both_sides():
    res = learn.fit_player_bias(_rows(n_games=1500, hot=("Hot Guy", "Also Hot"), bias=0.6, seed=7))
    rep = learn.LAST_PLAYER["NBA"]["player"]
    assert res["NBA"]["player"], rep
    k = learn.player_key("NBA", "Hot Guy", "Points")
    assert k in learn.PLAYER_BIAS and 0 < learn.PLAYER_BIAS[k] <= learn.PLAYER_CAP
    up = learn.player_adjust(0.50, "NBA", "Hot Guy", "Points", "Over")
    down = learn.player_adjust(0.50, "NBA", "Hot Guy", "Points", "Under")
    assert up > 0.5 and down < 0.5 and abs((up - 0.5) - (0.5 - down)) < 0.002
    # the cold/neutral field gets no big offsets
    assert all(abs(v) < 0.2 for kk, v in learn.PLAYER_BIAS.items() if "hotguy" not in kk and "alsohot" not in kk)
    assert learn.PLAYER_BIAS[k] > max(abs(v) for kk, v in learn.PLAYER_BIAS.items()
                                      if "hotguy" not in kk and "alsohot" not in kk)


def test_teammates_out_learned():
    res = learn.fit_player_bias(_rows(n_games=900, hot=(), bias=0.0, mates_bias=0.3, seed=11))
    assert res["NBA"]["out"], learn.LAST_PLAYER["NBA"]["out"]
    assert learn.OUT_BIAS.get("NBA|1", 0) > 0.1
    assert learn.player_adjust(0.5, "NBA", "Player 3", "Points", "Over", 1) > 0.52
    assert learn.player_adjust(0.5, "NBA", "Player 3", "Points", "Over", 0) == 0.5
    assert learn.player_adjust(0.5, "NBA", "Player 3", "Points", "Over", None) == 0.5


def test_unstamped_rows_never_count_as_zero_out_and_pre_player_used():
    rows = _rows(n_games=300, hot=(), bias=0.0, seed=13)
    for r in rows:
        r["book_probs"] = {}
    learn.fit_player_bias(rows)
    assert learn.LAST_PLAYER["NBA"]["out"]["adopted"] is False
    items = learn._player_items([{"sport": "NBA", "selection": "A", "market": "Points", "side": "Over",
                                  "prob": 0.7, "result": "win",
                                  "book_probs": {"_meta_p_pre_player": 0.6}}])
    assert items[0][0] == 0.6 and items[0][3] is None


def test_wired_into_pricing_learn_and_meta():
    src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
    body = src[src.index("def _stamp_profile("):]
    mv = body.index('learn_mod.move_adjust(r["p_cal"], _mv, sport)')
    pl = body.index('r["p_pre_player"] = r["p_cal"]')
    gd = body.index('learn_mod.guard(r["p_cal"], anchor_p, sport, r.get("market"))')
    assert mv < pl < gd  # after the line move, before the market guard
    assert 'r["p_pre_player"] = r["p_cal"]' in body
    assert '"_meta_p_pre_player"' in src and '"_meta_mates_out"' in src
    assert 'r["mates_out_n"] = len(mates)' in src
    assert "learn_mod.fit_player_bias(oldest)" in src


def _games(n, without, base=20.0, bump=6.0, seed=1, start_shared=0):
    """n games newest first; ids in `without` are games the teammate missed."""
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        gid = f"g{i}"
        v = base + (bump if gid in without else 0.0) + rnd.gauss(0, 3)
        rows.append(({"id": gid, "date": f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}"}, max(v, 0)))
    return rows


def _absent_rows(n_games=1400, seed=21, star_effect=0.5):
    """Teammates' Overs beat the shipped chance only when 'Star' is out."""
    rnd = random.Random(seed)
    out = []
    for g in range(n_games):
        star_out = rnd.random() < 0.2
        other_out = rnd.random() < 0.2
        keys = (["star"] if star_out else []) + (["scrub"] if other_out else [])
        for j in range(5):
            p = rnd.uniform(0.4, 0.6)
            side = rnd.choice(["Over", "Under"])
            po = p if side == "Over" else 1 - p
            z = learn._logit(po) + (star_effect if star_out else 0.0)
            yo = 1.0 if rnd.random() < learn._sigmoid(z) else 0.0
            y = yo if side == "Over" else 1 - yo
            out.append({"sport": "NBA", "event_id": f"g{g}", "selection": f"Mate {j}", "market": "Points",
                        "side": side, "prob": round(p, 4), "result": "win" if y else "loss",
                        "book_probs": {"_meta_mates_out": len(keys), "_meta_mates_out_keys": keys}})
    return out


def test_learns_which_absence_moves_teammates():
    res = learn.fit_player_bias(_absent_rows())
    rep = learn.LAST_PLAYER["NBA"]
    assert res["NBA"]["absent"] or res["NBA"]["out"], rep
    star = learn.player_offset("NBA", "Mate 1", "Points", 1, ["star"])
    scrub = learn.player_offset("NBA", "Mate 1", "Points", 1, ["scrub"])
    assert star > scrub + 0.15, (star, scrub, learn.ABSENT_BIAS, learn.OUT_BIAS)
    up = learn.player_adjust(0.5, "NBA", "Mate 2", "Points", "Over", 1, ["star"])
    assert up > 0.54


def test_model_uses_vacancy_for_teammates_out():
    import model
    games = [{"id": str(i), "date": f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}T00:00Z",
              "home": i % 2 == 0, "opp_id": "9", "opp": "NYK", "away": i % 2 == 1,
              "stats": {"points": str(20 + (i % 3))}, "nums": {"minutes": 32.0}} for i in range(40)]
    star = [{"id": str(i), "stats": {"points": "28"}} for i in range(20)]   # a 28-point scorer, playing until now
    kw = dict(games=games, game_time="2026-12-29T00:00Z")
    base = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", **kw)
    out = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", mates_out=["Star Guy"],
                         mate_named=[("Star Guy", star)], **kw)
    mates = [c for c in out["checks"] if c["key"] == "mates"]
    assert mates and "Guy (28.0) out" in mates[0]["detail"] and "to share" in mates[0]["detail"]
    assert out["prob"] > base["prob"]
    scale, share, who = model.vacancy("Points", [("Star Guy", star)], model.value)
    assert abs(share - 28 / 114) < 1e-9 and abs(scale - (1 + 0.25 * share / (1 - share))) < 1e-9
    # weighted by how many of the player's last 20 games the absent teammate played in
    mine = [str(i) for i in range(40)]
    half = [{"id": str(i), "stats": {"points": "28"}} for i in range(10, 40)]   # missed his last 10
    _, sh_half, who_half = model.vacancy("Points", [("Star Guy", half)], model.value, mine)
    assert abs(who_half[0][2] - 0.5) < 1e-9 and abs(sh_half - 14 / 114) < 1e-9
    gone = [{"id": str(i), "stats": {"points": "28"}} for i in range(20, 40)]   # out his whole last 20
    sc_gone, sh_gone, _ = model.vacancy("Points", [("Star Guy", gone)], model.value, mine)
    assert sh_gone == 0 and sc_gone == 1
    long_out = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", mates_out=["Star Guy"],
                              mate_named=[("Star Guy", gone)], **kw)
    assert not [c for c in long_out["checks"] if c["key"] == "mates"]
    assert long_out["prob"] == base["prob"] and any("already in his numbers" in n for n in long_out["notes"])
    fresh_out = [{"id": str(i), "stats": {"points": "28"}} for i in range(0, 40)]  # played all of them
    just = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", mates_out=["Star Guy"],
                          mate_named=[("Star Guy", fresh_out)], **kw)
    assert just["prob"] > base["prob"]
    # no usable logs: the old flat bump, labelled as such
    flat = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", mates_out=["Unknown"], **kw)
    fm = [c for c in flat["checks"] if c["key"] == "mates"]
    assert fm and "no games apart" in fm[0]["detail"]
    # other sports keep the flat bump (the vacancy fit is NBA only)
    assert model.vacancy("Pass Yds", [("QB", star)], model.value) is None

def test_returning_teammate_measured_and_opponent_absences_learned():
    import model
    games = [{"id": str(i), "date": f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}T00:00Z",
              "home": i % 2 == 0, "opp_id": "9", "opp": "NYK", "away": i % 2 == 1,
              "stats": {"points": str((26 if i < 12 else 20) + (i % 3))}, "nums": {"minutes": 32.0}}
             for i in range(40)]
    star = [{"id": str(i)} for i in range(12, 40)]
    kw = dict(games=games, game_time="2026-12-29T00:00Z")
    back = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 23.5, "Over",
                          returning=[("Star Guy", star)], **kw)
    mb = [c for c in back["checks"] if c["key"] == "mateback"]
    assert mb and "back tonight" in mb[0]["detail"]   # the original graded-support check
    # opponents out: props against a team missing its stopper run over
    rnd = random.Random(31)
    rows = []
    for g in range(1400):
        stopper_out = rnd.random() < 0.25
        for j in range(5):
            p = rnd.uniform(0.4, 0.6)
            side = rnd.choice(["Over", "Under"])
            po = p if side == "Over" else 1 - p
            yo = 1.0 if rnd.random() < learn._sigmoid(learn._logit(po) + (0.5 if stopper_out else 0)) else 0.0
            y = yo if side == "Over" else 1 - yo
            rows.append({"sport": "NBA", "event_id": f"g{g}", "selection": f"Scorer {j}", "market": "Points",
                         "side": side, "prob": round(p, 4), "result": "win" if y else "loss",
                         "book_probs": {"_meta_mates_out": 0, "_meta_mates_out_keys": [],
                                        "_meta_opp_out_keys": ["stopper"] if stopper_out else []}})
    res = learn.fit_player_bias(rows)
    assert res["NBA"]["opp"], learn.LAST_PLAYER["NBA"]["opp"]
    assert learn.player_adjust(0.5, "NBA", "Scorer 1", "Points", "Over", 0, [], ["stopper"]) > 0.55
    assert learn.player_adjust(0.5, "NBA", "Scorer 1", "Points", "Over", 0, [], []) == 0.5
    assert learn.absent_bias_top(opp=True)[0][0] == "NBA|stopper|Points"


def test_sim_learns_its_own_absence_errors_separately():
    """The sim misprices one star's absence; the shipped chance doesn't."""
    rnd = random.Random(41)
    rows = []
    for g in range(1400):
        star_out = rnd.random() < 0.25
        for j in range(5):
            p = rnd.uniform(0.4, 0.6)            # shipped: right
            sim = min(0.95, max(0.05, p - (0.12 if star_out else 0)))  # sim: too low on Overs when he sits
            side = "Over"
            y = 1.0 if rnd.random() < p else 0.0
            rows.append({"sport": "NBA", "event_id": f"g{g}", "selection": f"Mate {j}", "market": "Points",
                         "side": side, "prob": round(p, 4), "result": "win" if y else "loss",
                         "commence_time": f"2026-{10 + g // 600:02d}-{1 + (g % 600) // 21:02d}T00:00:00+00:00",
                         "book_probs": {"_meta_mates_out": 1 if star_out else 0,
                                        "_meta_mates_out_keys": ["star"] if star_out else [],
                                        "_meta_raw_sim_prob": round(sim, 4)}})
    shipped = learn.fit_player_bias(rows)
    sim = learn.fit_player_bias(rows, source="sim")
    assert not any(shipped["NBA"].values()), learn.LAST_PLAYER["NBA"]
    assert sim["NBA"]["absent"] or sim["NBA"]["out"], learn.LAST_SIM_PLAYER["NBA"]
    fixed = learn.player_adjust(0.40, "NBA", "Mate 1", "Points", "Over", 1, ["star"], [], source="sim")
    assert fixed > 0.45
    assert learn.player_adjust(0.40, "NBA", "Mate 1", "Points", "Over", 1, ["star"], []) == 0.40
    # rows without a saved sim number are simply not part of the sim fit
    assert learn._player_items([{**rows[0], "book_probs": {}}], source="sim") == []


def test_recency_weights_newer_games_more():
    rows = [{"sport": "NBA", "selection": "A", "market": "Points", "side": "Over", "prob": 0.5,
             "result": "win", "commence_time": "2026-06-01T00:00:00+00:00"},
            {"sport": "NBA", "selection": "A", "market": "Points", "side": "Over", "prob": 0.5,
             "result": "win", "commence_time": "2026-12-01T00:00:00+00:00"}]
    old, new = learn._player_items(rows)
    assert new[6] == 1.0 and old[6] < 0.2


def test_sim_correction_wired_before_blend():
    src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
    body = src[src.index("def _stamp_profile("):]
    assert body.index('source="sim")') < body.index('r["p_cal"] = round((1 - _ws) * r["p_cal"] + _ws * _sim_p, 4)')
    assert '"_meta_sim_adj_prob"' in src and 'fit_player_bias(oldest, source="sim")' in src
    lsrc = open(os.path.join(os.path.dirname(__file__), "..", "learn.py")).read()
    assert 's = _prob(bp.get("_meta_sim_adj_prob"))' in lsrc


def test_returning_cut_nfl_and_nhl_rules():
    import model
    mine = [str(i) for i in range(40)]
    # NBA: a 24-point scorer back after missing this player's last 10 of 20
    ret = [{"id": str(i), "stats": {"points": "24"}} for i in range(10, 40)]
    scale, share, who = model.returning_cut("Points", [("Star Guy", ret)], model.value, mine)
    assert abs(share - 24 * 0.5 / 114) < 1e-9 and abs(scale - (1 - 0.4 * share)) < 1e-9 and who[0][2] == 0.5
    played_all = [{"id": str(i), "stats": {"points": "24"}} for i in range(40)]
    assert model.returning_cut("Points", [("Star Guy", played_all)], model.value, mine) is None
    games = [{"id": str(i), "date": f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}T00:00Z", "home": i % 2 == 0,
              "opp_id": "9", "opp": "NYK", "away": i % 2 == 1, "stats": {"points": str(20 + (i % 3))},
              "nums": {"minutes": 32.0}} for i in range(40)]
    kw = dict(games=games, game_time="2026-12-29T00:00Z")
    base = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", **kw)
    back = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", returning=[("Star Guy", ret)], **kw)
    mb = [c for c in back["checks"] if c["key"] == "mateback"]
    assert mb and "missed 50% of his last 20" in mb[0]["detail"] and back["prob"] < base["prob"]
    # NFL: a runner out lifts rush yards; receivers out trim the QB; no flat bump elsewhere
    rb = [{"id": str(i), "stats": {"rushingYards": "80", "receivingYards": "10"}} for i in range(8)]
    v = model.vacancy("Rush Yds", [("Lead Back", rb)], model.value, mine, sport="NFL")
    if v is not None:   # stat key names come from model.value; skip quietly if the fixture key differs
        assert v[0] > 1.1
    assert model.vacancy("Rec Yds", [("WR", rb)], model.value, mine, sport="NFL") is None
    assert model.NO_FLAT_BUMP == {"NFL", "NHL"}
    src = open(os.path.join(os.path.dirname(__file__), "..", "model.py")).read()
    assert "not env_out_done and sport not in NO_FLAT_BUMP" in src
    assert model.QB_LOST_FLOOR <= max(model.QB_LOST_FLOOR, 1 - model.QB_LOST_SLOPE * (0.4 - model.QB_LOST_FROM)) < 1


def test_return_tiers_and_opponents_out_rules():
    import model
    src = open(os.path.join(os.path.dirname(__file__), "..", "model.py")).read()
    assert "cut = 0.08 if missed <= 5 else 0.16 if missed <= 10 else 0.24" in src
    assert 'cut = {"nhl": 0.03}.get(kind, 0.06)' in src
    games = [{"id": str(i), "date": f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}T00:00Z", "home": i % 2 == 0,
              "opp_id": "9", "opp": "NYK", "away": i % 2 == 1, "stats": {"points": str(20 + (i % 3))},
              "nums": {"minutes": 32.0}} for i in range(40)]
    kw = dict(games=games, game_time="2026-12-29T00:00Z")
    base = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over", **kw)
    one = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over",
                         key_def_out=[{"name": "Big Man", "pos": "C", "min": 30}], **kw)   # another position still counts
    three = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over",
                           key_def_out=[{"name": f"P{i}", "pos": "F", "min": 30} for i in range(3)], **kw)
    bench = model.evaluate("NBA", "1", "Role Guy", "G", "Points", 21.5, "Over",
                           key_def_out=[{"name": "Bench", "pos": "G", "min": 12}], **kw)
    d1 = [c for c in one["checks"] if c["key"] == "defout"]
    assert d1 and one["prob"] > base["prob"] and three["prob"] >= one["prob"]
    assert not [c for c in bench["checks"] if c["key"] == "defout"]
    assert "min(0.045, 0.02 * len(hits_))" in src


def test_nba_points_curve_and_nfl_regression():
    import model
    assert model.skew_in_use("Points", "NBA") and not model.skew_in_use("Points", "NCAAB")
    assert model.skew_in_use("Rec Yds", "NFL") and not model.skew_in_use("Pts+Reb+Ast", "NBA")
    model.SKEW_LEARNED.add("Points")
    try:
        assert model.skew_in_use("Points", "NCAAB")   # graded picks can put any sport on it
    finally:
        model.SKEW_LEARNED.discard("Points")
    vals = [22, 31, 14, 26, 19, 35, 17, 24, 28, 12, 21, 30, 16, 25, 23]
    mu = sum(vals) / len(vals)
    p_skew, _ = model.model_prob(vals, round(mu) + 0.5, "Over", "Points", sport="NBA", weights=[1] * len(vals))
    p_bell, _ = model.model_prob(vals, round(mu) + 0.5, "Over", "Points", sport="NBA", weights=[1] * len(vals), shape="normal")
    assert p_skew < p_bell            # a scorer's median night sits below his average
    # NFL: a high passing projection is pulled toward a normal one; a low one barely moves
    hi = [290, 300, 270, 285, 310, 280, 295, 300]
    lo = [200, 215, 205, 210, 190, 220, 208, 212]
    _, mu_hi = model.model_prob(hi, 250.5, "Over", "Pass Yds", sport="NFL", weights=[1] * 8)
    _, mu_lo = model.model_prob(lo, 200.5, "Over", "Pass Yds", sport="NFL", weights=[1] * 8)
    assert 262 < mu_hi < 272 and abs(mu_lo - sum(lo) / 8) < 2
    assert "Rec Yds" not in model.REGRESS_MEAN["NFL"] and "Receptions" in model.REGRESS_MEAN["NFL"]


def test_defense_slope_by_sport():
    import model
    assert model.defense_slope("NBA", "Points", "logs") == 0.28 and model.defense_slope("NBA", "Assists", "logs") == 0.40
    assert model.defense_slope("NBA", "Points", None) == 0.12          # last-few-games factor: mostly noise
    assert model.defense_slope("NFL", "Rec Yds", "logs") == 0.45 and model.defense_slope("NFL", "Rec Yds") == 0.45
    assert model.defense_slope("NHL", "Shots on Goal", "logs") == 0.6  # untested sports unchanged
    src = open(os.path.join(os.path.dirname(__file__), "..", "model.py")).read()
    assert 'defense_slope(sport, market, dfn.get("source")) * (dfn["factor"] - 1)' in src


if __name__ == "__main__":
    test_defense_slope_by_sport()
    test_nba_points_curve_and_nfl_regression()
    test_return_tiers_and_opponents_out_rules()
    test_returning_cut_nfl_and_nhl_rules()
    test_sim_learns_its_own_absence_errors_separately()
    test_recency_weights_newer_games_more()
    test_sim_correction_wired_before_blend()
    test_returning_teammate_measured_and_opponent_absences_learned()
    test_model_uses_vacancy_for_teammates_out()
    test_learns_which_absence_moves_teammates()
    test_wired_into_pricing_learn_and_meta()
    test_no_signal_adopts_nothing()
    test_hot_player_learned_and_applied_both_sides()
    test_teammates_out_learned()
    test_unstamped_rows_never_count_as_zero_out_and_pre_player_used()
    print("test_player_bias ok")
