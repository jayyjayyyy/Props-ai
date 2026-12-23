"""Sim-line hit rates for points, assists, rebounds, and threes.

A lower threshold is never a worse over than a higher one, whether the
chance comes from the trial list or from a saved sim summary.
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import prop_slider as ps  # noqa: E402


def _counts(mu, n=4000, seed=0):
    rng = random.Random(seed)
    return [max(0, int(round(rng.gauss(mu, max(mu, 1) ** 0.5)))) for _ in range(n)]


def _assert_monotone(dist, lo, hi, step=0.5):
    lines = []
    x = lo
    while x <= hi + 1e-9:
        lines.append(round(x, 10))
        x += step
    hits = [ps.over_rate(dist, line) for line in lines]
    assert all(h is not None for h in hits)
    for earlier, later in zip(hits, hits[1:]):
        assert earlier + 1e-12 >= later, (earlier, later)
    assert hits[0] >= hits[-1]


def test_trial_histograms_match_the_raw_runs_and_fall_as_the_line_rises():
    draws = {
        "points": _counts(28, seed=1),
        "assists": _counts(6, seed=2),
        "rebounds": _counts(9, seed=3),
        "threes": _counts(2.4, seed=4),
    }
    at = {}
    for stat_id, values in draws.items():
        label = ps.label_for(stat_id)
        packed = ps.pack_counts(values)
        assert packed["kind"] == "trials"
        assert packed["runs"] == len(values)
        for line in (0.5, 1.5, 3.5, 8.5, 15.5, 24.5, 32.5):
            assert ps.over_rate(packed, line) == ps.over_rate({"trials": values, "kind": "trials"}, line)
        _assert_monotone(packed, 0.5, 40.5)
        mid = packed["median"] or 0
        low = ps.quote(packed, mid - 1, book_line=mid, stat=label)
        high = ps.quote(packed, mid + 3, book_line=mid, stat=label)
        assert low["hit"] >= high["hit"]
        assert low["kind"] == "trials"
        assert "simulated games" in low["label"]
        assert "Not the raw trial list" not in low["label"]
        assert 0 < low["hit"] < 1 and low["fair_text"] != "—"
        at[stat_id] = low["hit"]
    # Each stat used its own runs: a 4.5 line is not the same bet four times.
    assert len({round(p, 4) for p in at.values()}) == 4


def test_half_point_lines_read_the_histogram_exactly():
    values = [0, 1, 1, 2, 3, 5]
    packed = ps.pack_counts(values)
    # Pushes at a whole number stay out of the rate. 2 is a push at line 2.
    assert ps.over_rate(packed, 2) == 2 / 5  # 3 and 5 over; 0, 1, 1 under; 2 pushes
    assert ps.over_rate(packed, 1.5) == 3 / 6  # 2, 3, 5 over; 0, 1, 1 under
    assert ps.over_rate(packed, 2.5) == 2 / 6
    assert ps.over_rate(packed, 1.5) > ps.over_rate(packed, 2) >= ps.over_rate(packed, 2.5)


def test_summary_curve_is_monotone_and_labeled_for_every_stat():
    specs = {
        "Points": {"median": 29, "mean": 28.4, "p10": 18, "p90": 40, "prob": 63.4,
                   "side": "Over", "anchor": 27.5, "runs": 10000},
        "Assists": {"median": 6.0, "p10": 2, "p90": 11, "prob": 58.0,
                    "side": "Over", "anchor": 5.5, "runs": 10000},
        "Rebounds": {"median": 8.0, "p10": 4, "p90": 14, "prob": 54.0,
                     "side": "Over", "anchor": 7.5, "runs": 10000},
        "Threes": {"median": 2.0, "p10": 0, "p90": 5, "prob": 61.0,
                   "side": "Over", "anchor": 1.5, "runs": 10000},
    }
    hits_at_anchor = []
    for label, fields in specs.items():
        dist = dict(fields, kind="summary")
        _assert_monotone(dist, 0.0, 30.0)
        anchor = fields["anchor"]
        at = ps.over_rate(dist, anchor)
        below = ps.over_rate(dist, anchor - 2)
        above = ps.over_rate(dist, anchor + 2)
        assert below >= at >= above
        assert abs(at - fields["prob"] / 100.0) < 0.02
        card = ps.quote(dist, anchor - 1, book_line=anchor, stat=label)
        assert card["kind"] == "summary"
        assert "Not the raw trial list" in card["label"]
        assert "below the book line" in card["versus"]
        html = ps.quote_html(card)
        assert label in html and "Model fair odds" in html and "Sim average" in html
        hits_at_anchor.append(round(at, 4))
    assert len(set(hits_at_anchor)) == 4


def test_summary_passes_through_the_quoted_chance_at_the_posted_line():
    # A rounded median on or beside the line used to throw the curve off its own number.
    for median, prob, side, anchor in ((1, 50, "Over", 0.5), (1, 66.7, "Over", 1),
                                       (29, 51, "Over", 27.5), (29, 35, "Over", 29.5),
                                       (6, 58, "Under", 5.5)):
        for extra in ({}, {"stat": "points", "sport": "NBA"}, {"stat": "assists", "sport": "NHL"}):
            dist = dict({"kind": "summary", "median": median, "prob": prob,
                         "side": side, "anchor": anchor}, **extra)
            want = prob / 100 if side == "Over" else 1 - prob / 100
            assert abs(ps.over_rate(dist, anchor) - want) < 1e-6, dist
            _assert_monotone(dist, 0.0, 40.0)
            assert ps.quote(dist, anchor)["mean"] == median


def test_a_line_far_from_a_coin_flip_still_moves():
    # 51% at 27.5 with a median of 29 once implied a 60-point spread.
    dist = {"kind": "summary", "median": 29, "prob": 51, "side": "Over", "anchor": 27.5,
            "stat": "points", "sport": "NBA"}
    assert ps.over_rate(dist, 15.5) > 0.70
    assert ps.over_rate(dist, 40.5) < 0.30


def test_trials_use_the_sim_cards_calibration_and_summaries_do_not():
    from bsim import dfs
    values = _counts(27, seed=5)
    packed = ps.bundle_from_stats({"pts": values})["points"]
    assert packed["key"] == "pts"
    raw = ps.quote(packed, 22.5)
    card = ps.quote(packed, 22.5, calibrate=dfs.calibrate)
    assert card["hit"] == dfs.calibrate(raw["hit"], "pts") != raw["hit"]
    assert "same as the sim chance" in card["label"]
    hits = [ps.quote(packed, x / 2, calibrate=dfs.calibrate)["hit"] for x in range(1, 100)]
    assert all(a >= b for a, b in zip(hits, hits[1:]))
    saved = {"kind": "summary", "median": 27, "prob": 60, "side": "Over", "anchor": 26.5}
    assert abs(ps.quote(saved, 26.5, calibrate=dfs.calibrate)["hit"] - 0.60) < 1e-6


def test_leagues_only_offer_stats_they_have():
    ids = lambda sport: [s["id"] for s in ps.stats_for(sport) if not ps.is_extra(s["id"])]
    assert ids("NBA") == ["points", "assists", "rebounds", "threes"]
    assert ids("NHL") == ["points", "assists", "saves"]
    assert ids("NFL") == ["receptions", "rec_yds", "rush_yds", "pass_yds"]
    assert ids("MLB") == []


def test_every_prop_the_sims_price_has_a_slider():
    from bsim import dfs
    for sport, markets in dfs.MARKET_KEY.items():
        for market, key in markets.items():
            sid = ps.stat_id_for_market(market)
            assert sid in [s["id"] for s in ps.stats_for(sport)], (sport, market)
            dist = {"kind": "summary", "median": 3, "prob": 55, "side": "Over", "anchor": 2.5,
                    "stat": sid, "sport": sport}
            assert ps._spread_for(dist), market
            if market not in ("Points", "Assists"):
                assert ps.spec_by_id(sid)["keys"][0] in (key, "reb", "fg3m"), market


def test_combo_props_add_up_game_by_game():
    import numpy as np
    from bsim.common import over_prob
    rng = np.random.default_rng(2)
    st = {"pts": rng.poisson(25, 4000), "reb": rng.poisson(8, 4000), "ast": rng.poisson(6, 4000)}
    packed = ps.bundle_from_stats(st)["pra"]
    total = st["pts"] + st["reb"] + st["ast"]
    assert packed["key"] == "pts+reb+ast"
    for line in (30.5, 38.5, 39, 45.5):
        assert ps.over_rate(packed, line) == over_prob(total, line)


def _ml_rows():
    row = lambda market, side, point, prob, alt=False: {
        "market": market, "side": side, "point": point, "prob": prob, "alt": alt}
    return [row("Moneyline", "Chiefs", None, 83.9), row("Moneyline", "Patriots", None, 16.1),
            row("Spread", "Chiefs", -10.5, 50.7), row("Spread", "Patriots", 10.5, 49.3),
            row("Spread", "Chiefs", -7.5, 60.0, True), row("Game Total", "Over", 37, 50)]


def test_moneyline_slider_reads_the_board_at_every_posted_line():
    dist = ps.margin_from_board(_ml_rows(), "Chiefs", "NFL")
    for line, p in ((0, .839), (-7.5, .60), (-10.5, .507)):
        assert abs(ps.margin_rate(dist, line) - p) < 1e-6
    dog = ps.margin_from_board(_ml_rows(), "Patriots", "NFL")
    assert abs(ps.margin_rate(dog, 0) - .161) < 1e-6
    for d, posted in ((dist, -10.5), (dog, 10.5)):
        opts = ps.margin_options("NFL", posted)
        assert 0.0 in opts and posted in opts and 0.5 not in opts and -0.5 not in opts
        hits = [ps.margin_rate(d, x) for x in opts]
        assert all(a >= b for a, b in zip(hits, hits[1:]))
        assert 0 < hits[-1] < hits[0] < 1
    assert ps.margin_from_board([], "Chiefs", "NFL") == {"kind": "none"}
    assert ps.margin_quote({"kind": "none"}, "Chiefs", 0)["hit"] is None


def test_moneyline_slider_from_trials_matches_the_win_chance_on_screen():
    margins = [-7, -3, -1, 0, 1, 3, 3, 7, 10, 14] * 50
    dist = ps.margin_from_trials(margins)
    assert ps.margin_rate(dist, 0) == 6 / 9          # the tie is a push
    assert ps.margin_rate(dist, -3) == 3 / 8         # exactly 3 is a push
    assert ps.margin_rate(dist, 3.5) == 9 / 10
    shown = ps.margin_from_trials(margins, win=0.58)
    assert abs(ps.margin_rate(shown, 0) - 0.58) < 1e-9
    away = ps.margin_from_trials([-m for m in margins], win=0.42)
    assert abs(ps.margin_rate(away, 3.5) + ps.margin_rate(shown, -3.5) - 1) < 1e-9


def test_half_point_spread_is_offered_only_when_posted():
    for posted in (0.5, -0.5):
        opts = ps.margin_options("NFL", posted)
        assert posted in opts and -posted not in opts and 0.0 in opts
    assert 0.5 not in ps.margin_options("NFL", -3.5)
    assert ps.margin_words("Chiefs", 0.5) == "Chiefs win or tie"
    assert ps.margin_words("Chiefs", -0.5) == "Chiefs win by 1 or more"
    # A tie wins +0.5, loses -0.5 and pushes the moneyline.
    d = ps.margin_from_trials([-3] * 40 + [0] * 10 + [3] * 50)
    assert [round(ps.margin_rate(d, x), 4) for x in (0.5, 0, -0.5)] == [0.6, 0.5556, 0.5]


def test_sim_header_and_slider_treat_ties_the_same():
    home, away = ps.win_chances(0.594, 0.400)
    assert abs(home + away - 1) < 1e-9
    d = ps.margin_from_trials([-3] * 400 + [0] * 6 + [3] * 594, win=home)
    assert abs(ps.margin_rate(d, 0) - home) < 1e-9
    assert ps.win_chances(None, 0.4) == ps.win_chances(0, 0) == (0.5, 0.5)


def test_moneyline_card_says_what_has_to_happen():
    assert ps.margin_words("Chiefs", 0) == "Chiefs win"
    assert ps.margin_words("Chiefs", -3.5) == "Chiefs win by 4 or more"
    assert ps.margin_words("Chiefs", 3.5) == "Chiefs win, or lose by 3 or less"
    assert "exactly 3 is a push" in ps.margin_words("Chiefs", -3)
    dist = ps.margin_from_board(_ml_rows(), "Chiefs", "NFL")
    html = ps.quote_html(ps.margin_quote(dist, "Chiefs", 0.0, -625))
    assert "83.9%" in html and "-625" in html and "Moneyline" in html and "Sim average" not in html


def _yards(mu, n=5000, seed=0):
    rng = random.Random(seed)
    return [0.0 if rng.random() < 0.05 else rng.gammavariate(2.2, mu / 2.2) - 3 for _ in range(n)]


def test_yard_bins_read_every_whole_and_half_line_like_the_raw_trials():
    from bsim.common import over_prob
    values = _yards(60, seed=9) + [45.0, 45.5, 45.49, 45.51]
    packed = ps.bundle_from_stats({"recyds": values})["rec_yds"]
    assert packed["key"] == "recyds" and packed["runs"] == len(values)
    assert len(packed["counts"]) < 900
    for half in range(0, 300):
        assert ps.over_rate(packed, half / 2) == over_prob(values, half / 2)
    assert abs(packed["mean"] - sum(values) / len(values)) < 1e-9


def test_nfl_chips_skip_stats_a_player_does_not_have():
    receiver = {"pyds": [0.0] * 50, "ryds": [0.0] * 45 + [6.0] * 5,
                "rec": [3, 5, 6, 4, 5] * 10, "recyds": [40.2, 71.9, 55.0, 12.4, 88.8] * 10}
    main = {k for k in ps.bundle_from_stats(receiver) if not ps.is_extra(k)}
    assert main == {"receptions", "rec_yds"}


def test_yard_slider_moves_a_yard_at_a_time_and_lands_on_the_book_line():
    packed = ps.bundle_from_stats({"pyds": _yards(230, seed=3)})["pass_yds"]
    saved = {"kind": "summary", "median": 236.4, "prob": 52, "side": "Over",
             "anchor": 231.5, "stat": "pass_yds", "sport": "NFL"}
    for dist in (packed, saved, {"kind": "none"}):
        for book in (231.5, 250, None, 0.5):
            lo, hi, step, default = ps.slider_bounds(dist, book, "pass_yds")
            assert step == 1.0 and 0 <= lo <= default <= hi and lo < hi
            assert (default - lo) % 1 == 0 and (hi - lo) % 1 == 0 and hi - lo <= 240
            if book is not None:
                assert default == book
    assert abs(ps.over_rate(saved, 231.5) - 0.52) < 1e-6
    _assert_monotone(saved, 100, 350, step=1)


def _app_function(name, **env):
    import ast
    path = os.path.join(os.path.dirname(__file__), "..", "app.py")
    tree = ast.parse(open(path, encoding="utf-8").read())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module([node], []), path, "exec"), env)
    return env[name]


def test_capture_shares_one_lock_across_reruns_and_ignores_other_sessions():
    import threading
    import types
    engine = types.SimpleNamespace(run=lambda who: {"who": who})
    plain = engine.run
    # Two reruns of app.py are two separate function objects.
    first, second = _app_function("_capture_sim_run"), _app_function("_capture_sim_run")
    seen = {}

    def price():
        engine.run("mine")
        other = threading.Thread(target=lambda: engine.run("theirs"))
        other.start()
        other.join()
        seen["nested"] = second(engine, lambda: engine.run("late"))
        return 1
    n, played = first(engine, price)
    assert n == 1 and seen["nested"][1] is None
    assert played["who"] != "theirs"
    assert engine.run is plain
    assert second(engine, lambda: engine.run("next"))[1] == {"who": "next"}


def test_missing_sim_is_labeled_and_does_not_invent_a_percentage():
    for label in ("Points", "Assists", "Rebounds", "Threes"):
        card = ps.quote({"kind": "none"}, 10.5, book_line=9.5, stat=label)
        assert card["hit"] is None and card["kind"] == "none"
        assert "hasn't been simulated" in card["label"]
        html = ps.quote_html(card)
        assert label in html and "hasn't been simulated" in html
        assert "Model fair odds" not in html


def test_fair_odds_and_book_gap():
    assert ps.format_american(0.5) == "+100"
    assert ps.format_american(0.70).startswith("-")
    assert ps.format_american(0.35).startswith("+")
    assert ps.american(0.70) < ps.american(0.60) < 0 < ps.american(0.40)
    assert ps.versus(24.5, 27.5).startswith("3 below")
    assert "above the book line" in ps.versus(29.5, 27.5)
    assert ps.versus(27.5, 27.5).startswith("Same as the book line")
    assert ps.versus(10, None) == ""


def test_slider_bounds_include_the_book_and_sit_on_a_half_point():
    dist = ps.pack_counts(_counts(22, n=800, seed=7))
    lo, hi, step, default = ps.slider_bounds(dist, book_line=27.5, stat_id="points")
    assert step == 0.5
    assert lo <= 27.5 <= hi
    assert default == 27.5
    assert abs((hi - lo) / step - round((hi - lo) / step)) < 1e-9
    empty = ps.slider_bounds({"kind": "none"}, stat_id="threes")
    assert empty[0] < empty[1] and empty[2] == 0.5


def test_slider_never_starts_at_over_zero():
    quiet = ps.pack_counts([0] * 80 + [1] * 18 + [2] * 2)
    lo, hi, _, default = ps.slider_bounds(quiet, None, "assists")
    assert lo == default == 0.5 and hi > lo
    assert ps.slider_bounds(ps.pack_counts(_counts(22, seed=7)), None, "points")[3] % 1 == 0.5
    under = {"kind": "summary", "median": 32, "prob": 52.9, "side": "Under", "anchor": 33.5}
    assert "52.9% Under at 33.5" in ps.describe(under)


def test_stat_names_map_to_the_four_markets():
    assert ps.stat_id_for_market("Points") == "points"
    assert ps.stat_id_for_market("Assists") == "assists"
    assert ps.stat_id_for_market("Rebounds") == "rebounds"
    assert ps.stat_id_for_market("3PM") == "threes"
    assert ps.stat_id_for_market("Threes") == "threes"
    assert ps.stat_id_for_market("Receptions") == "receptions"
    assert ps.stat_id_for_market("Rec Yds") == "rec_yds"
    assert ps.stat_id_for_market("Rush Yds") == "rush_yds"
    assert ps.stat_id_for_market("Pass Yds") == "pass_yds"
    assert ps.stat_id_for_market("Rush+Rec Yds") == "rush_rec_yds"
    assert ps.stat_id_for_market("Power Play Points") is None
    assert ps.stat_id_for_market("Moneyline") is None
    bundled = ps.bundle_from_stats({
        "pts": [10, 20, 30], "ast": [1, 2, 4], "reb": [5, 6], "fg3m": [0, 1, 3],
    })
    assert {k for k in bundled if not ps.is_extra(k)} == {"points", "assists", "rebounds", "threes"}
    assert bundled["points"]["runs"] == 3


def test_research_slider_is_wired_without_touching_the_simulator():
    root = os.path.join(os.path.dirname(__file__), "..")
    app = open(os.path.join(root, "app.py"), encoding="utf-8").read()
    research = app[app.index("def _pm_research"):app.index("def _pm_tracker")]
    assert research.index("research_head") < research.index("prop_chat.render")
    assert research.index("prop_chat.render") < research.index("chart_html")
    assert "_prop_line_slider" in research
    assert "_slider_specs(row.get(\"sport\")" in research
    sim = app[app.index("def _pm_run_sim"):app.index("def _pm_research")]
    assert 'sport == "MLB"' in sim and "mlb_props" in sim and '"sim": None' in sim
    assert "_capture_sim_run" in sim
    assert "bsim/" not in open(os.path.join(root, "prop_slider.py"), encoding="utf-8").read()



def test_wilson_sampling_interval_is_valid_and_excludes_pushes():
    # One thousand wins, 8,000 losses, and 1,000 pushes: pushes are excluded.
    interval = ps.wilson_interval(1000, 9000)
    assert interval and interval[0] < 1000 / 9000 < interval[1]
    assert interval[0] > 0.08 and interval[1] < 0.15
    assert ps.wilson_interval(0, 100)[0] == 0
    assert ps.wilson_interval(100, 100)[1] == 1
    assert ps.wilson_interval(1, 0) is None
    assert ps.wilson_interval(2, 1) is None


def test_quote_exposes_raw_sampling_interval_separately_from_calibrated_chance():
    dist = ps.pack_counts([1] * 600 + [0] * 400)
    dist["key"] = "pts"
    q = ps.quote(dist, 0.5, calibrate=lambda p, _key: min(0.99, p + 0.05))
    assert q["hit"] == 0.65
    lo, hi = q["sampling_interval"]
    assert lo < 0.60 < hi
    html = ps.quote_html(q)
    assert "Raw sim 95% sampling interval" in html
    assert "sampling noise only; not model uncertainty" in html


def test_summary_quotes_do_not_claim_a_monte_carlo_interval():
    q = ps.quote({"kind": "summary", "median": 20, "prob": 55,
                  "side": "Over", "anchor": 19.5}, 19.5)
    assert q["sampling_interval"] is None
    assert "Raw sim 95% sampling interval" not in ps.quote_html(q)


def test_quote_card_keeps_the_selected_threshold_in_its_heading():
    q = ps.quote({"kind": "summary", "median": 20, "prob": 55,
                  "side": "Over", "anchor": 19.5}, 19.5,
                 book_line=20.5, stat="Points")
    html = ps.quote_html(q)
    assert "Sim line · Points · 19.5" in html
    assert "1 below the book line of 20.5" in html

    # Missing estimates still retain the selected line for context.
    missing = ps.quote({"kind": "none"}, 24.5, stat="Points")
    assert "Sim line · Points · 24.5" in ps.quote_html(missing)


def test_quote_card_labels_estimated_chance_and_model_fair_odds_clearly():
    q = ps.quote({"kind": "summary", "median": 20, "prob": 55,
                  "side": "Over", "anchor": 19.5}, 19.5, stat="Points")
    html = ps.quote_html(q)
    assert "Estimated Over chance" in html
    assert "Model fair odds" in html
    assert "Over 19.5" not in html
