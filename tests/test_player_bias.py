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
    pl = body.index("learn_mod.player_adjust(r[\"p_cal\"]") if False else body.index("learn_mod.player_adjust(")
    gd = body.index('learn_mod.guard(r["p_cal"], anchor_p, sport, r.get("market"))')
    assert mv < pl < gd  # after the line move, before the market guard
    assert 'r["p_pre_player"] = r["p_cal"]' in body
    assert '"_meta_p_pre_player"' in src and '"_meta_mates_out"' in src
    assert 'r["mates_out_n"] = len(mates)' in src
    assert "learn_mod.fit_player_bias(oldest)" in src


if __name__ == "__main__":
    test_wired_into_pricing_learn_and_meta()
    test_no_signal_adopts_nothing()
    test_hot_player_learned_and_applied_both_sides()
    test_teammates_out_learned()
    test_unstamped_rows_never_count_as_zero_out_and_pre_player_used()
    print("test_player_bias ok")
