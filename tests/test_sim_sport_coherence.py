"""Sport-specific sim coherence: MLB Hits<=Total Bases identity and
pitcher-vs-batter link, NHL saves riding opponent shot volume, NFL
QB-receiver passing link (incl. Anytime TD), basketball overtime
scenario and college foul/bench variance. Synthetic validation;
strengths are priors labeled in sim.py, no learned adoption."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

import sim


def _lp(market, player, mu, home=True, dist="poisson", phi=0.3, sd=None,
        starter=True, point=None):
    if sd is None:
        sd = float(np.sqrt(mu + phi * mu * mu)) if dist == "poisson" else mu * 0.35
    return {"kind": "prop", "market": market, "player": player, "mu": mu,
            "sd": sd, "phi": phi, "dist": dist, "home": home,
            "starter": starter, "minutes_cv": 0.0, "status": None,
            "side": "Over", "point": (mu - 0.5) if point is None else point,
            "skew_shift": None, "had_blowout": True}


def _game(sport, margin=0.0, total=220.0, sd=12.0, tsd=19.0, eid="e"):
    return sim.Game({"sport": sport, "margin": margin, "total": total,
                     "sd": sd, "tsd": tsd, "src": "test", "event_id": eid,
                     "home": "A", "away": "B"}, runs=40000)


def _corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def test_mlb_total_bases_never_below_hits():
    for order in ("hits-first", "tb-first"):
        g = _game("MLB", total=9.0, sd=4.2, tsd=4.4, eid=order)
        hits = _lp("Hits", "batter", 1.1, phi=0.25)
        tb = _lp("Total Bases", "batter", 1.9, phi=0.45)
        g.register([hits, tb])
        if order == "hits-first":
            h, t = g.stat(hits), g.stat(tb)
        else:
            t, h = g.stat(tb), g.stat(hits)
        assert np.all(t >= h), order
        assert abs(float(np.mean(h)) - 1.1) < 0.12, (order, np.mean(h))
        assert abs(float(np.mean(t)) - 1.9) < 0.18, (order, np.mean(t))
        assert _corr(h, t) > 0.55, (order, _corr(h, t))


def test_mlb_pitcher_strikeouts_anticorrelate_opposing_batter():
    g = _game("MLB", total=9.0, sd=4.2, tsd=4.4, eid="pitch")
    k = _lp("Strikeouts", "ace", 7.5, home=True, phi=0.08)
    bat = _lp("Hits", "leadoff", 1.2, home=False, phi=0.25)
    mate = _lp("Hits", "teammate", 1.1, home=True, phi=0.25)
    g.register([k, bat, mate])
    ks, bs, ms = g.stat(k), g.stat(bat), g.stat(mate)
    # Dominant start = opposing lineup quiet; own lineup unaffected-ish.
    assert _corr(ks, bs) < -0.05, _corr(ks, bs)
    assert _corr(ks, ms) > _corr(ks, bs)
    assert abs(float(np.mean(ks)) - 7.5) < 0.35
    assert abs(float(np.mean(bs)) - 1.2) < 0.12


def test_nhl_saves_ride_opponent_shot_volume():
    g = _game("NHL", total=6.0, sd=2.4, tsd=2.3, eid="saves")
    saves = _lp("Saves", "goalie", 28.0, home=True, dist="normal", sd=5.0, phi=0.0)
    sog = _lp("Shots on Goal", "winger", 3.4, home=False, phi=0.15)
    own_sog = _lp("Shots on Goal", "ownwinger", 3.2, home=True, phi=0.15)
    blocks = _lp("Blocked Shots", "dman", 1.8, home=True, phi=0.3)
    g.register([saves, sog, own_sog, blocks])
    sv, so, ow, bl = g.stat(saves), g.stat(sog), g.stat(own_sog), g.stat(blocks)
    # Saves = shots against - goals against: goalie tracks OPPONENT
    # shot volume, and blocks rise with shots against too.
    assert _corr(sv, so) > 0.10, _corr(sv, so)
    assert _corr(sv, so) > _corr(sv, ow)
    assert _corr(bl, so) > 0.015, _corr(bl, so)
    assert abs(float(np.mean(sv)) - 28.0) < 1.2, np.mean(sv)


def test_nfl_qb_receiver_link_includes_anytime_td():
    g = _game("NFL", total=45.0, sd=13.5, tsd=13.5, eid="qbwr")
    qb = _lp("Pass Yds", "qb", 260.0, dist="normal", sd=55.0, phi=0.0)
    wr = _lp("Rec Yds", "wr1", 78.0, dist="normal", sd=38.0, phi=0.0)
    td = _lp("Pass TDs", "qb", 1.9, phi=0.25)
    anytd = _lp("Anytime TD", "wr1", 0.55, phi=0.6)
    opp_wr = _lp("Rec Yds", "oppwr", 70.0, home=False, dist="normal",
                 sd=35.0, phi=0.0)
    g.register([qb, wr, td, anytd, opp_wr])
    q, w, t, a, o = (g.stat(x) for x in (qb, wr, td, anytd, opp_wr))
    assert _corr(q, w) > 0.25, _corr(q, w)
    assert _corr(q, w) > _corr(q, o)
    # Receiver TD usually is a QB pass TD: positive link, partial.
    assert _corr(t, a) > 0.015, _corr(t, a)  # mean ~0.034 over seeds; 0.025 sat inside MC noise
    assert abs(float(np.mean(q)) - 260.0) < 8.0
    assert abs(float(np.mean(w)) - 78.0) < 4.0


def test_basketball_overtime_lifts_both_teams_starters():
    g = _game("NBA", margin=0.0, total=220.0, eid="ot")
    home_star = _lp("Points", "hstar", 26.0, dist="normal", sd=8.0, phi=0.0)
    away_star = _lp("Points", "astar", 24.0, home=False, dist="normal",
                    sd=8.0, phi=0.0)
    g.register([home_star, away_star])
    h, a = g.stat(home_star), g.stat(away_star)
    close = np.abs(g.M) <= 2
    blow = np.abs(g.M) >= 20
    # OT scenario: starters score more in dead-even scripts than in
    # blowouts, on BOTH teams in the same runs.
    assert float(np.mean(h[close])) > float(np.mean(h[blow])) + 0.15
    assert float(np.mean(a[close])) > float(np.mean(a[blow])) + 0.15
    assert abs(float(np.mean(h)) - 26.0) < 1.0   # marginal preserved


def test_college_foul_and_bench_variance_stronger():
    # 5-foul disqualification + shorter rotations: college mixtures
    # carry more short-night variance than NBA, means still 1.
    assert sim.FOUL_MIX["NCAAB"][0] > sim.FOUL_MIX["NBA"][0]
    assert sim.BENCH_MIX["NCAAB"][0] > sim.BENCH_MIX["NBA"][0]
    assert sim.OT_STARTER["NCAAB"] > sim.OT_STARTER["NBA"]
    g = _game("NCAAB", total=145.0, sd=11.0, tsd=17.0, eid="college")
    _pz, pu, _puq = g._player_draws("p")
    for mix in (sim.FOUL_MIX, sim.BENCH_MIX):
        v_col = float(np.var(g._mixture(pu, *mix["NCAAB"])))
        v_nba = float(np.var(g._mixture(pu, *mix["NBA"])))
        assert v_col > v_nba
        assert abs(float(np.mean(g._mixture(pu, *mix["NCAAB"]))) - 1.0) < 0.02
