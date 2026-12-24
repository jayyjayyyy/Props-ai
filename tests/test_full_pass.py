"""Full-pass regressions: CAL sample, freshen, NFL prior gate, sim nesting,
feeds weather, sim_dist NaN, validation leakage, auto_parlay tiers."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import sim_cal, sim_dist, feeds, validation


def test_samples_require_cal_bucket():
    row = {"sport": "NBA", "market": "Points", "result": "win", "side": "Over",
           "event_id": "e1", "commence_time": "2026-12-01T00:00:00Z",
           "board_pulled_at": "2026-11-30T22:00:00Z",
           "selection": "A", "book_probs": {"_meta_raw_sim_prob": 0.6}}
    assert sim_cal.samples([row]) == []  # light-sim row, no bucket
    row["book_probs"]["_meta_cal_bucket"] = "pts"
    assert len(sim_cal.samples([row])) == 1
    # Over-space: an Under row flips both its probability and its result.
    under = {**row, "side": "Under", "result": "loss"}
    (_b, _s, p, y, *_rest), = sim_cal.samples([under])
    assert abs(p - 0.4) < 1e-9 and y == 1.0
    assert sim_cal.samples([{**row, "side": "Boston Celtics"}]) == []  # no O/U side


def test_group_weights_many_players_one_game():
    import learn
    rows = [{"event_id": "e1", "market": "Points", "side": "Over", "selection": f"P{i}"}
            for i in range(20)]
    assert abs(sum(learn.group_weights(rows)) - 20) < 1e-9


def test_sim_dist_nan_and_none_weights():
    mu, var, n, n_eff = sim_dist.moments([100, None, 0, float("nan")],
                                         weights=[1, 100, 1, 1])
    assert mu == 50 and n == 2


def test_weather_pick_null_temp_and_far_target():
    from datetime import datetime, timezone, timedelta
    hourly = {"time": ["2026-12-15T00:00"], "temperature_2m": [None],
              "wind_speed_10m": [10], "wind_gusts_10m": [15],
              "precipitation_probability": [20], "precipitation": [0]}
    t = datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert feeds.weather_pick(hourly, t) is None  # null temp: consumers do arithmetic
    assert feeds.weather_pick(hourly, t + timedelta(days=30)) is None
    assert "Anaheim" in feeds.CITY_COORDS


def test_validation_excludes_post_tip():
    rows = [{"result": "win", "prob": 60, "commence_time": "2026-12-01T00:00:00Z",
             "board_pulled_at": "2026-12-01T01:00:00Z", "pick_key": "a"},
            {"result": "win", "prob": 60, "commence_time": "2026-12-01T00:00:00Z",
             "board_pulled_at": "2026-11-30T23:00:00Z", "pick_key": "b"}]
    assert [r["pick_key"] for r in validation.usable(rows)] == ["b"]


def test_freshen_lists_cover_new_modules():
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()
    for mod in ("feeds", "sim_dist", "league_priors", "moneypuck",
                "nfl_team_stats", "auto_backfill"):
        assert f'"{mod}"' in src.split("from core import")[0]


def test_sim_nested_legs_share_draw():
    import sim
    gp = {"sport": "NBA", "event_id": "e1", "home": "H", "away": "A",
          "margin": 0, "total": 220, "sd": 12, "tsd": 18}
    g = sim.Game(gp, runs=20000, seed=1)
    lp = {"player": "P", "market": "Points", "mu": 25, "sd": 6, "phi": 0.05,
          "dist": "normal", "home": True, "starter": True}
    a = g.stat(lp); b = g.stat(lp)
    assert (a == b).all()
    joint = float(((a > 20.5) & (b > 25.5)).mean())
    assert abs(joint - float((a > 25.5).mean())) < 1e-9


def test_nfl_prior_not_before_snapshot():
    import model
    mu, detail = model.league_prior_mu("NFL", "Nobody", "Rush Yds", 50, 3,
                                       False, "2026-12-01T00:00:00Z")
    assert detail is None and mu == 50
