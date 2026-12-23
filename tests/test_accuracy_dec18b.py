"""Dec 18 2026 accuracy round, from six days of graded boards (73 games):

1. A book whose whole feed is off the market on a board (Polymarket's player
   props sat 20 points under every other book) is left out of the fair chance.
2. The stats model's share of the shipped number stays at 20% however many
   bets are graded; only a held-out slice can change it.
3. The sim's calibration refit learns on the Over's chance, so it can see a
   lean toward one side (in the bet's own space the two sides cancel).
"""
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core  # noqa: E402
import learn  # noqa: E402
import sim_cal  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
NOW = datetime.now(timezone.utc)
BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


# ---------- 1. a feed that is off the market ----------

def _quotes(books, lines=8, desc_fmt="Player {}"):
    """quotes dict as analyze() builds it: {(market, player, side): [quote]}.
    books: {book: fn(i) -> Over chance on line i}."""
    out = {}
    for i in range(lines):
        desc = desc_fmt.format(i) if desc_fmt else ""
        for side in ("Over", "Under"):
            qs = []
            for book, fn in books.items():
                p = fn(i)
                qs.append({"book": book, "title": book, "point": 10.5 + i,
                           "p": p if side == "Over" else 1 - p, "price": -110,
                           "w": 1.0, "alt": False})
            out[("player_points", desc, side)] = qs
    return out


BASE_P = [0.50, 0.55, 0.45, 0.60, 0.40, 0.52, 0.48, 0.58]
GOOD = {"fanduel": lambda i: BASE_P[i % 8], "draftkings": lambda i: BASE_P[i % 8] + 0.01,
        "betmgm": lambda i: BASE_P[i % 8] - 0.012, "pinnacle": lambda i: BASE_P[i % 8] + 0.004}


def test_off_market_feed_is_flagged_for_props_only():
    quotes = _quotes({**GOOD, "polymarket": lambda i: BASE_P[i % 8] - 0.22})
    off = core.off_market_books(quotes)
    assert set(off) == {("polymarket", "prop")}
    gap, lines = off[("polymarket", "prop")]
    assert 0.20 < gap < 0.24 and lines == 8          # each line counted once, not once a side
    # The same book matching the others on team lines stays in for those.
    team = _quotes({**GOOD, "polymarket": lambda i: BASE_P[i % 8] + 0.005}, desc_fmt="")
    team = {("totals", "", side): qs for (_mk, _d, side), qs in team.items()}
    assert core.off_market_books({**quotes, **team}) == off


def test_normal_disagreement_and_single_odd_quotes_are_left_alone():
    # Ordinary spread between books (1-2 points) flags nobody.
    assert core.off_market_books(_quotes(GOOD)) == {}
    # One wild quote on one line is not a broken feed: the median gap stays small.
    odd = _quotes({**GOOD, "bovada": lambda i: BASE_P[i % 8] - (0.25 if i == 3 else 0.0)})
    assert core.off_market_books(odd) == {}
    # Off on 5 lines only: under the minimum, so nothing is dropped on thin evidence.
    few = _quotes({**GOOD, "polymarket": lambda i: BASE_P[i % 8] - 0.22}, lines=5)
    assert core.off_market_books(few) == {}
    # 6 points off everywhere is a real (if stale) book, still inside the limit.
    near = _quotes({**GOOD, "coolbet": lambda i: BASE_P[i % 8] + 0.06})
    assert core.off_market_books(near) == {}


def test_median_yardstick_does_not_throw_out_the_neighbours():
    # Three books, one broken: measured against the AVERAGE of the others each good
    # book would sit ~11 points from a mean dragged by the broken one. The median
    # keeps the two that agree and drops only the odd one.
    quotes = _quotes({"fanduel": lambda i: BASE_P[i % 8], "draftkings": lambda i: BASE_P[i % 8] + 0.01,
                      "polymarket": lambda i: BASE_P[i % 8] - 0.22})
    assert set(core.off_market_books(quotes)) == {("polymarket", "prop")}
    # Two books only: nobody can say which one is off, so neither is dropped.
    two = _quotes({"fanduel": lambda i: BASE_P[i % 8], "polymarket": lambda i: BASE_P[i % 8] - 0.22})
    assert core.off_market_books(two) == {}


def test_drop_off_market_removes_only_the_flagged_kind():
    quotes = _quotes({**GOOD, "polymarket": lambda i: BASE_P[i % 8] - 0.22})
    team = {("h2h", "", "A"): [{"book": b, "title": b, "point": None, "p": 0.5, "price": -110,
                                "w": 1.0, "alt": False} for b in list(GOOD) + ["polymarket"]]}
    kept = core.drop_off_market({**quotes, **team})
    assert ("polymarket", "prop") in core.LAST_OFF_MARKET
    for key, qs in kept.items():
        books = {q["book"] for q in qs}
        if key[1]:
            assert "polymarket" not in books and len(books) == 4
        else:
            assert "polymarket" in books and len(books) == 5
    # Nothing off: the same object comes back and the record is cleared.
    clean = _quotes(GOOD)
    assert core.drop_off_market(clean) is clean and core.LAST_OFF_MARKET == {}
    # Garbage in never raises.
    assert core.off_market_books(None) == {}
    assert core.off_market_books({("m", "p", "Over"): [{"book": "x", "point": 1.5, "p": float("nan")}]}) == {}


def _american(p):
    p = min(0.97, p * 1.02)
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def _book(key, over_ps):
    lu = NOW.isoformat()
    outs = []
    for i, p in enumerate(over_ps):
        outs += [{"name": "Over", "description": f"Player {i}", "price": _american(p), "point": 10.5 + i},
                 {"name": "Under", "description": f"Player {i}", "price": _american(1 - p), "point": 10.5 + i}]
    return {"key": key, "title": key, "last_update": lu, "markets": [
        {"key": "player_points", "last_update": lu, "outcomes": outs},
        {"key": "h2h", "last_update": lu, "outcomes": [{"name": "A", "price": -110},
                                                       {"name": "B", "price": -110}]}]}


def test_analyze_fair_chance_ignores_the_off_market_feed():
    def event(with_bad):
        books = [_book("fanduel", BASE_P), _book("draftkings", [p + 0.01 for p in BASE_P]),
                 _book("betmgm", [p - 0.01 for p in BASE_P]), _book("pinnacle", BASE_P)]
        if with_bad:
            books.append(_book("polymarket", [p - 0.24 for p in BASE_P]))
        return {"id": "e1", "home_team": "A", "away_team": "B",
                "commence_time": (NOW + timedelta(hours=3)).isoformat(), "bookmakers": books}
    clean, _ = core.analyze(event(False), "NBA", 30)
    assert core.LAST_OFF_MARKET == {}
    rows, _ = core.analyze(event(True), "NBA", 30)
    assert set(core.LAST_OFF_MARKET) == {("polymarket", "prop")}
    key = lambda r: (r["market"], r["selection"], r["side"], r["point"])
    want = {key(r): r for r in clean if r["market"] == "Points"}
    got = {key(r): r for r in rows if r["market"] == "Points"}
    assert got and set(got) == set(want)
    for k, r in got.items():
        assert "polymarket" not in r["book_probs"] and r["books"] == 4
        assert abs(r["prob"] - want[k]["prob"]) < 1e-9          # same number as without it
    # Its moneyline matched everyone, so it still counts there.
    ml = [r for r in rows if r["market"] == "Moneyline"]
    assert ml and all(r["books"] == 5 and "polymarket" in r["book_probs"] for r in ml)
    # With the check off the same board is pulled 3+ points toward the bad feed.
    saved = core.OFF_MARKET_GAP
    try:
        core.OFF_MARKET_GAP = 9.0
        raw, _ = core.analyze(event(True), "NBA", 30)
    finally:
        core.OFF_MARKET_GAP = saved
    p0 = next(r for r in raw if r["market"] == "Points" and r["selection"] == "Player 0" and r["side"] == "Over")
    assert p0["books"] == 5 and want[key(p0)]["prob"] - p0["prob"] > 3.0


# ---------- 2. the model's share does not grow with the sample ----------

def _reset_learn():
    learn.STATE["models"] = {}
    learn.STATE["sport_models"] = {}
    learn.STATE["global_model"] = None


def test_model_share_is_flat_in_sample_size():
    for n in (0, 1, 30, 200, 5000):
        assert abs(learn._shrink(0.70, 0.50, n) - 0.54) < 1e-12
    # A held-out weight still decides when there is one, at either end.
    assert abs(learn._shrink(0.70, 0.50, 200, market_w=1.0) - 0.50) < 1e-12
    assert abs(learn._shrink(0.70, 0.50, 200, market_w=0.4) - 0.62) < 1e-12
    assert abs(learn._shrink(0.70, 0.50, 200, market_w=0.0) - 0.70) < 1e-12
    # Missing sides still fall through.
    assert learn._shrink(None, 0.5, 100) == 0.5 and learn._shrink(0.7, None, 100) == 0.7


def test_calibrated_keeps_the_books_weight_on_a_big_bucket():
    _reset_learn()
    try:
        # A well-graded bucket whose curve leaves the model's number alone (identity
        # Platt) and no held-out blend: 300 bets used to mean 47% model.
        learn.STATE["models"] = {("NBA", "Points"): {"n": 300, "rows": 300, "kind": "platt",
                                                      "a": 0.0, "b": 1.0, "over_space": True}}
        raw = learn._apply_cal(learn.STATE["models"][("NBA", "Points")], 0.70)
        got = learn.calibrated(0.70, 0.50, "NBA", "Points", "Over")
        assert abs(got - (0.2 * raw + 0.8 * 0.50)) < 1e-9
        assert abs(got - 0.50) < 0.2 * abs(raw - 0.50) + 1e-9      # a fifth of the model's move
        # The Under of the same line is the mirror image.
        under = learn.calibrated(0.30, 0.50, "NBA", "Points", "Under")
        assert abs((1 - under) - got) < 1e-9
    finally:
        _reset_learn()


def test_blend_holdout_is_judged_against_the_shipped_default():
    assert "prior=1 - DEFAULT_MODEL_W" in _src("learn.py")
    assert learn.DEFAULT_MODEL_W == 0.20
    # A model that carries nothing the books do not: the holdout hands the books the
    # whole number, against the 80/20 that ships (not the old 50/50).
    _reset_learn()
    try:
        rng = random.Random(3)
        rows = []
        for i in range(600):
            m = 0.30 + 0.40 * rng.random()
            rows.append({"sport": "NBA", "market": "Assists", "side": "Over", "event_id": f"g{i}",
                         "selection": f"p{i}", "market_prob": round(m, 4),
                         "model_prob": round(min(0.95, max(0.05, m + rng.choice((-0.25, 0.25)))), 4),
                         "result": "win" if rng.random() < m else "loss",
                         "commence_time": (BASE + timedelta(hours=i)).isoformat()})
        learn.fit(rows)
        assert learn.STATE["models"][("NBA", "Assists")].get("market_w", 0) >= 0.9
        # ...and the shipped number then sits on the books.
        assert abs(learn.calibrated(0.75, 0.50, "NBA", "Assists", "Over") - 0.50) < 0.03
    finally:
        _reset_learn()


# ---------- 3. the sim refit sees a lean toward one side ----------

def _sim_rows(n=1500, p_over=0.45, true_over=0.55, seed=11):
    """Both sides of every line, as a graded board saves them. The sim says the
    Over is p_over; it really hits true_over."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        p = min(0.9, max(0.1, p_over + 0.2 * (rng.random() - 0.5)))
        q = sim_cal._sigmoid(sim_cal._logit(p) + sim_cal._logit(true_over) - sim_cal._logit(p_over))
        over_hit = rng.random() < q
        start = BASE + timedelta(hours=i)
        for side, ps, hit in (("Over", p, over_hit), ("Under", 1 - p, not over_hit)):
            rows.append({"sport": "NBA", "market": "Points", "side": side, "selection": f"p{i}",
                         "point": 15.5, "event_id": f"e{i}", "result": "win" if hit else "loss",
                         "commence_time": start.isoformat(),
                         "board_pulled_at": (start - timedelta(hours=2)).isoformat(),
                         "book_probs": {"_meta_raw_sim_prob": round(ps, 4), "_meta_cal_bucket": "pts"}})
    return rows


def test_samples_are_in_over_space():
    rows = _sim_rows(n=3)
    xs = sim_cal.samples(rows)
    assert len(xs) == 6
    by_event = {}
    for _b, _s, p, y, _t, _w, e in xs:
        by_event.setdefault(e, []).append((round(p, 4), y))
    for pairs in by_event.values():
        assert pairs[0] == pairs[1]          # the Under row became the same Over row
    over = next(r for r in rows if r["side"] == "Over")
    p_saved = over["book_probs"]["_meta_raw_sim_prob"]
    assert any(abs(p - p_saved) < 1e-9 for _b, _s, p, _y, _t, _w, e in xs if e == over["event_id"])
    # Yes/No props flip the same way; a row with no Over/Under side has no Over
    # to turn into and stays out of the fit.
    no = dict(rows[1], side="No")
    yes = dict(rows[0], side="Yes")
    spread = dict(rows[1], side="Boston Celtics")
    a, b, c = sim_cal.samples([no]), sim_cal.samples([yes]), sim_cal.samples([spread])
    assert abs(a[0][2] - b[0][2]) < 1e-9 and a[0][3] == b[0][3]
    assert c == []


def test_refit_learns_the_over_lean_it_could_not_see():
    rows = _sim_rows()
    xs = [(p, y, w) for _b, _s, p, y, _t, w, _e in sim_cal.samples(rows)]
    alpha, beta = sim_cal.fit_residual(xs)
    assert alpha > 0.15          # the Over is under-rated and the fit says so
    # The bet's-own-space view of the same rows: mirror images, intercept exactly 0.
    side_space = []
    for r, gw in zip(rows, learn.group_weights(rows)):
        side_space.append((r["book_probs"]["_meta_raw_sim_prob"],
                           1.0 if r["result"] == "win" else 0.0, gw))
    alpha_old, _beta_old = sim_cal.fit_residual(side_space)
    assert abs(alpha_old) < 1e-6
    # End to end: with enough games the bucket adopts a higher Over intercept
    # through the usual gate (same margins as before; nothing was loosened).
    adopted, report = sim_cal.refit(_sim_rows(n=4000, p_over=0.42, true_over=0.58))
    assert "pts" in adopted, report["buckets"].get("pts")
    assert adopted["pts"][0] > sim_cal.DEFAULT_CAL["pts"][0] + 0.05


def test_backtest_applies_the_residual_in_over_space():
    # The walk-forward "sim_cal" candidate must turn an Under into its Over before
    # the Over-space correction, or a positive alpha would raise both sides at once.
    import backtest
    rows = _sim_rows(n=1200, p_over=0.42, true_over=0.58)
    for r in rows:
        p = r["book_probs"]["_meta_raw_sim_prob"]
        r.update({"sim_prob": p, "prob": p, "model_prob": p, "market_prob": 0.5, "price": -110})
    saved = sim_cal._gate
    try:
        # A known Over-space correction (the true lean), so the gate's sample
        # rules are not what is under test here.
        lean = sim_cal._logit(0.58) - sim_cal._logit(0.42)
        sim_cal._gate = lambda xs: (lean, 1.0, {"adopted": True})
        report = backtest.run(rows)
    finally:
        sim_cal._gate = saved
    pooled = report["pooled"]
    assert "sim_cal" in pooled and pooled["sim_cal"]["n"] == pooled["sim"]["n"]
    # Both sides get better. Applied in the bet's own space the Unders would be
    # pushed the wrong way and the pooled score would not move.
    assert pooled["sim_cal"]["brier"] < pooled["sim"]["brier"] - 0.01
    assert pooled["sim_cal"]["log_loss"] < pooled["sim"]["log_loss"] - 0.02


def test_refit_stays_put_when_the_sim_is_level():
    rows = _sim_rows(p_over=0.5, true_over=0.5, seed=5)
    adopted, _report = sim_cal.refit(rows)
    assert "pts" not in adopted


def test_sim_cal_needs_distinct_games_not_just_many_player_rows():
    # 1,000 effective player-stat records can still come from only 20 games.
    # Event-blocking keeps the split clean, but both residual and direct gates
    # must also refuse to treat those 20 games as 1,000 independent outcomes.
    xs = [(0.35 + (i % 20) * 0.015, 1.0 if i % 3 else 0.0, 1.0,
           f"game-{i % 20}") for i in range(1000)]
    alpha, beta, residual = sim_cal._gate(xs)
    assert alpha is None and beta is None
    assert residual["train_eff"] >= sim_cal.MIN_TRAIN_EFF
    assert residual["holdout_eff"] >= sim_cal.MIN_HOLDOUT_EFF
    assert residual["train_games"] < sim_cal.MIN_TRAIN_GAMES
    assert residual["holdout_games"] < sim_cal.MIN_HOLDOUT_GAMES
    assert "distinct training games" in residual["reason"]

    direct, direct_report = sim_cal._gate_direct(xs, sim_cal.DEFAULT_CAL["pts"])
    assert direct is None
    assert direct_report["train_games"] < sim_cal.MIN_TRAIN_GAMES
    assert direct_report["holdout_games"] < sim_cal.MIN_HOLDOUT_GAMES
    assert "distinct training games" in direct_report["reason"]


def test_sim_cal_adoption_margin_clusters_correlated_rows_by_game():
    # Ten props per game share the same game-level calibration shock. The
    # clustered SE must be wider than pretending all 120 rows are independent.
    diffs = [((0.01 if i // 10 < 6 else -0.01), 1.0)
             for i in range(120)]
    row_margin, row_se = sim_cal._adopt_margin(diffs)
    clustered = [(d, w, f"game-{i // 10}") for i, (d, w) in enumerate(diffs)]
    game_margin, game_se = sim_cal._adopt_margin(clustered)
    assert game_se > row_se * 2.5, (row_se, game_se, row_margin, game_margin)
    assert game_margin > row_margin, (row_margin, game_margin)


def test_sim_cal_report_explains_game_and_effective_row_readiness():
    report = {
        "samples": 1200, "raw_samples": 900, "adopted_buckets": [],
        "buckets": {
            "pts": {
                "n_eff": 400, "train_eff": 280, "holdout_eff": 120,
                "train_games": 20, "holdout_games": 8,
                "reason": "need 30 distinct training games / 12 held-out games",
                "direct": {
                    "train_games": 19, "holdout_games": 7,
                    "reason": "direct refit needs more independent games",
                },
            }
        },
    }
    lines = sim_cal.report_lines(report)
    assert "30 train / 12 holdout games" in lines[0]
    assert "games 20/30 train, 8/12 holdout" in lines[1]
    assert "game minimum not met" in lines[1]
    assert "direct games 19/30 train, 7/12 holdout" in lines[2]


def test_sim_cal_reliability_report_uses_weighted_over_space_metrics_and_game_counts():
    xs = [("pts", "NBA", 0.65, 1.0 if i < 4 else 0.0,
           f"2026-11-{i+1:02d}", 1.0, f"game-{i}") for i in range(6)]
    band = next(x for x in sim_cal.reliability_report(xs)["NBA:pts"] if x["range"] == "60-70%")
    assert band["range"] == "60-70%"
    assert band["n"] == 6 and band["games"] == 6 and band["n_eff"] == 6.0
    assert band["predicted"] == 0.65
    assert round(band["observed"], 4) == round(4 / 6, 4)
    assert band["gap"] > 0 and band["brier"] > 0 and band["log_loss"] > 0
    assert band["thin"] is False


def test_sim_cal_reliability_marks_small_game_samples_as_thin():
    xs = [("pts", "NBA", 0.55, 1.0, "", 1.0, f"game-{i % 3}") for i in range(12)]
    band = next(x for x in sim_cal.reliability_report(xs)["NBA:pts"] if x["range"] == "50-60%")
    assert band["games"] == 3 and band["thin"] is True


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("accuracy dec18b tests passed")
