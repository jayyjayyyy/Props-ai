"""Round 4: the market guard, the sim's Over/Under lean, and no PLAY when the
stats model and the sim point opposite ways from the books."""
import random

import core
import gates
import learn


def _reset():
    learn.STATE["guard"] = {}
    learn.STATE["sim_lean"] = {}


def _rows(n_games, maker, seed=7):
    rnd = random.Random(seed)
    out = []
    for g in range(n_games):
        for pl in range(4):
            out.append(maker(rnd, g, pl))
    return out


def test_guard_default_caps_five_points_from_market():
    _reset()
    assert learn.guard(0.70, 0.55, "NBA") == 0.60
    assert learn.guard(0.40, 0.55, "NBA") == 0.50
    assert learn.guard(0.57, 0.55, "NBA") == 0.57
    assert learn.guard(None, 0.55, "NBA") is None
    # No market: nothing to cap against, the number passes through.
    assert learn.guard(0.70, None, "NBA") == 0.70


def test_fit_guard_learns_tighter_cap_when_the_model_is_noise():
    """Market is right, the model adds pure noise: the fit should tighten
    the cap (or pull toward the books) and the newest games should agree."""
    _reset()

    def mk(rnd, g, pl):
        m = rnd.uniform(0.35, 0.65)
        p = min(0.95, max(0.05, m + rnd.choice((-1, 1)) * rnd.uniform(0.06, 0.20)))
        y = "win" if rnd.random() < m else "loss"
        return {"sport": "NBA", "event_id": f"g{g}", "market": "Points", "selection": f"p{pl}",
                "side": "Over", "prob": p, "market_prob": m, "result": y,
                "commence_time": f"2026-12-{1 + g // 40:02d}T00:00:{g % 60:02d}Z"}

    rows = _rows(400, mk, seed=8)
    learned, report = learn.fit_guard(rows)
    assert report["NBA"]["adopted"], report["NBA"]
    cap, k, src = learn.guard_spec("NBA")
    assert src == "learned" and (cap < learn.GUARD_CAP or k < 1.0)
    _reset()


def test_guard_learned_per_market_with_sport_fallback():
    """A market with enough of its own rows uses its own guard; one that kept
    the default stays on it rather than borrowing a wider sport cap; thin
    markets inherit the sport's; unknown sports the pooled fit."""
    _reset()
    learn.STATE["guard"] = {"NBA": {"cap": 0.10, "k": 1.0},
                            "NBA|Rebounds": {"cap": 0.15, "k": 1.0},
                            "NBA|Points": {"cap": 0.05, "k": 1.0, "kept": True},
                            "*": {"cap": 0.03, "k": 0.8}}
    assert learn.guard_spec("NBA", "Rebounds") == (0.15, 1.0, "learned")
    assert learn.guard_spec("NBA", "Points") == (learn.GUARD_CAP, 1.0, "default")
    assert learn.guard_spec("NBA", "Steals") == (0.10, 1.0, "learned")   # thin market: the sport's
    assert learn.guard_spec("NBA") == (0.10, 1.0, "learned")
    assert learn.guard_spec("MLB", "Hits") == (0.03, 0.8, "learned")     # pooled
    assert learn.guard(0.70, 0.50, "NBA", "Rebounds") == 0.65
    assert learn.guard(0.70, 0.50, "NBA", "Points") == 0.55
    # fit_guard writes sport|market keys
    def mk(rnd, g, pl):
        m = rnd.uniform(0.35, 0.65)
        p = min(0.95, max(0.05, m + rnd.choice((-1, 1)) * rnd.uniform(0.06, 0.20)))
        y = "win" if rnd.random() < m else "loss"
        return {"sport": "NBA", "event_id": f"g{g}", "market": "Points", "selection": f"p{pl}",
                "side": "Over", "prob": p, "market_prob": m, "result": y,
                "commence_time": f"2026-12-{1 + g // 40:02d}T00:00:{g % 60:02d}Z"}
    _reset()
    learned, report = learn.fit_guard(_rows(400, mk, seed=8))
    assert "NBA|Points" in report and "NBA|Points" in learned
    _reset()


def test_guard_gate_judges_where_the_cap_bites():
    """A market where the number sits on the books 80% of the time and is
    right when it strays 10+ pts: the all-rows mean hides the gain, the
    binding-rows comparison does not. The wider cap must be adopted."""
    _reset()
    rnd = random.Random(21)

    def mk(rnd, g, pl):
        m = rnd.uniform(0.40, 0.60)
        if rnd.random() < 0.8:
            p, truth = m + rnd.uniform(-0.01, 0.01), m
        else:
            d = rnd.choice((-1, 1)) * rnd.uniform(0.10, 0.15)
            p, truth = m + d, m + d                      # the stray is real
        p = min(0.95, max(0.05, p))
        y = "win" if rnd.random() < truth else "loss"
        return {"sport": "NBA", "event_id": f"g{g}", "market": "Rebounds", "selection": f"p{pl}",
                "side": "Over", "prob": p, "market_prob": m, "result": y,
                "commence_time": f"2026-12-{1 + g // 40:02d}T00:00:{g % 60:02d}Z"}

    learned, report = learn.fit_guard(_rows(1500, mk, seed=21))
    rep = report["NBA|Rebounds"]
    assert rep.get("n_binding", 0) >= 20
    assert rep["adopted"] and learned["NBA|Rebounds"]["cap"] > learn.GUARD_CAP, rep
    _reset()


def test_learned_pull_goes_toward_the_books_not_50():
    """Dec 16 board: a learned pull toward 50% turned an 85% favorite the app
    rated 81% into 73%, further from the books and on the other side of them,
    which made the long shot look like value. The pull must go toward the books."""
    _reset()
    learn.STATE["guard"] = {"NBA": {"cap": 0.05, "k": 0.75}}
    assert learn.guard(0.8093, 0.849, "NBA") == round(0.849 + 0.75 * (0.8093 - 0.849), 4)
    assert learn.guard(0.6315, 0.642, "NBA") > 0.6315  # moves toward the 64.2% books
    _reset()


def test_guard_never_moves_away_from_or_across_the_books():
    _reset()
    rnd = random.Random(3)
    for spec in ({"cap": 0.05, "k": 0.4}, {"cap": 0.02, "k": 0.9}, {"cap": 0.10, "k": 1.0}):
        learn.STATE["guard"] = {"NBA": spec}
        for _ in range(2000):
            m, p = rnd.uniform(0.03, 0.97), rnd.uniform(0.02, 0.98)
            g = learn.guard(p, m, "NBA")
            assert abs(g - m) <= abs(p - m) + 1e-4
            assert abs(g - m) <= spec["cap"] + 1e-4
            assert (g - m) * (p - m) >= -1e-8
    _reset()


def test_fit_guard_waits_for_enough_games():
    _reset()
    rows = [{"sport": "NHL", "event_id": "g1", "market": "Points", "selection": "a", "side": "Over",
             "prob": 0.7, "market_prob": 0.5, "result": "win"}]
    _learned, report = learn.fit_guard(rows)
    assert not report["NHL"]["adopted"] and "need" in report["NHL"]["reason"]
    assert learn.guard_spec("NHL")[2] == "default"


def test_fit_guard_reads_the_number_before_the_guard():
    row = {"prob": 0.60, "book_probs": {"_meta_p_pre_guard": 0.72}}
    assert learn._pre_guard(row) == 0.72
    assert learn._pre_guard({"prob": 0.60}) == 0.60


def _lean_rows(shift, sport="NBA", market="Points", n_games=300, seed=3):
    def mk(rnd, g, pl):
        s = rnd.uniform(0.3, 0.7)          # sim's Over chance
        true_over = min(0.97, max(0.03, s + shift))
        over_hit = rnd.random() < true_over
        side = "Over" if pl % 2 == 0 else "Under"
        sim_side = s if side == "Over" else 1 - s
        won = over_hit if side == "Over" else not over_hit
        return {"sport": sport, "event_id": f"g{g}", "market": market, "selection": f"p{pl // 2}",
                "side": side, "sim_prob": round(sim_side * 100, 1), "result": "win" if won else "loss",
                "book_probs": {"_meta_raw_sim_prob": sim_side}}
    return _rows(n_games, mk, seed)


def test_fit_sim_lean_finds_an_under_lean_and_corrects_both_sides():
    _reset()
    learned, report = learn.fit_sim_lean(_lean_rows(0.08, n_games=500))
    d = learned.get(("NBA", "Points", "full"))
    assert d is not None and 0.02 < d <= learn.SIM_LEAN_MAX, report
    over = learn.correct_sim(0.45, "Over", "NBA", "Points", True)
    under = learn.correct_sim(0.55, "Under", "NBA", "Points", True)
    assert over > 0.45 and under < 0.55
    assert abs((over - 0.45) - (0.55 - under)) < 1e-9
    # The light sim is learned separately: nothing learned for it here.
    assert learn.correct_sim(0.45, "Over", "NBA", "Points", False) == 0.45
    _reset()


def test_no_lean_means_no_shift_and_no_borrowing():
    _reset()
    rows = _lean_rows(0.08, market="Rebounds", n_games=500) + _lean_rows(0.0, market="Points", seed=11)
    learned, _report = learn.fit_sim_lean(rows)
    # Points had plenty of bets and no steady lean, so it stays put instead
    # of borrowing the sport-wide shift that Rebounds pushed up.
    assert learned.get(("NBA", "Points", "full")) == 0.0
    assert learn.correct_sim(0.45, "Over", "NBA", "Points", True) == 0.45
    _reset()


def _split_row(pre, sim, mkt):
    return {"prob_market": mkt, "model": {"prob_pre_sim": pre, "prob": pre, "checks": []},
            "sim": {"prob": sim, "prob_adj": sim}, "sport": "NBA", "market": "Points", "side": "Over"}


def test_model_sim_split_detects_opposite_reads():
    assert gates.model_sim_split(_split_row(58.0, 47.0, 52.0))
    assert gates.model_sim_split(_split_row(58.0, 55.0, 52.0)) is None   # same way
    assert gates.model_sim_split(_split_row(58.0, 51.0, 52.0)) is None   # sim barely off
    assert gates.model_sim_split({"prob_market": 52.0}) is None          # no model/sim


def test_split_read_is_never_a_play():
    r = _split_row(58.0, 47.0, 52.0)
    r.update(prob=56.0, gates={k: ("pass", "") for k in core.GATES}, price=-110)
    core.set_verdict(r, 60)
    assert r["verdict"] != "PLAY"
    r2 = _split_row(58.0, 55.0, 52.0)
    r2.update(prob=56.0, gates={k: ("pass", "") for k in core.GATES}, price=-110)
    core.set_verdict(r2, 60)
    assert r2["verdict"] == "PLAY"


def test_justin_profile_gets_a_blocking_agree_check():
    r = _split_row(58.0, 47.0, 52.0)
    checks = gates.evaluate(r, {"id": "standard"})
    agree = next(c for c in checks if c["key"] == "agree")
    assert agree["status"] == "fail" and agree["blocks"]


def test_prob_meta_saves_the_number_before_the_guard():
    r = {"prob": 55.0, "p_cal": 0.55, "p_pre_guard": 0.63, "prob_market": 50.0,
         "sport": "NBA", "market": "Points", "side": "Over"}
    meta = core.prob_meta(r)
    assert meta["_meta_p_pre_guard"] == 0.63


def test_learn_summary_names_the_market_guard():
    _reset()
    lines = dict(core.learn_summary())
    assert "Market guard" in lines and "5 pts" in lines["Market guard"]
    learn.STATE["sim_lean"] = {("NBA", "Points", "full"): 0.05}
    lines = dict(core.learn_summary())
    assert "Overs moved +5.0 pts" in lines["Sim lean fixed"]
    _reset()
