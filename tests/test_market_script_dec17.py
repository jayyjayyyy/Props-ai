"""Dec 17 round: the game script leans on the market (Pinnacle / exchanges /
Kalshi first), the team model's spread of results comes from three seasons of
final scores (game_cal), and Underdog's lines ride in the consensus. Offline."""
import math
import os
import random
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core  # noqa: E402
import game_cal  # noqa: E402
import kalshi_client  # noqa: E402
import learn  # noqa: E402
import sim  # noqa: E402
import teams  # noqa: E402
import underdog_feed  # noqa: E402

HOME, AWAY = "Boston Celtics", "New York Knicks"


def _gp_rows(prob_market=None, prob_sharp=None, sharp_books=0, kalshi_fair=None, spread_pt=-4.5,
             total_pt=226.5):
    gp = {"margin": 2.0, "total": 220.0, "sd": 13.0, "tsd": 19.0}
    base = {"event_id": "e1", "home": HOME, "away": AWAY, "alt": False,
            "model": {"kind": "team", "game": gp, "prob": 50, "checks": []}}
    sp = {**base, "market": "Spread", "selection": HOME, "side": HOME, "point": spread_pt}
    tot = {**base, "market": "Game Total", "selection": "Over", "side": "Over", "point": total_pt}
    for r in (sp, tot):
        if prob_market is not None:
            r["prob_market"] = prob_market
        if prob_sharp is not None:
            r["prob_sharp"] = prob_sharp
            r["sharp_books"] = sharp_books
        if kalshi_fair is not None:
            r["kalshi"] = {"ask": 0.55, "fair": kalshi_fair}
    return [sp, tot]


def test_game_params_blends_toward_market():
    rows = _gp_rows(prob_market=50.0)
    gp = sim.game_params("NBA", rows)
    assert gp["src"] == sim.MARKET_SRC
    assert gp["model_margin"] == 2.0 and gp["model_total"] == 220.0
    assert abs(gp["mkt_margin"] - 4.5) < 1e-6 and abs(gp["mkt_total"] - 226.5) < 1e-6
    w = sim.market_weight("NBA", "Spread")
    assert abs(gp["margin"] - ((1 - w) * 2.0 + w * 4.5)) < 1e-6
    assert abs(gp["total"] - ((1 - w) * 220.0 + w * 226.5)) < 1e-6
    assert gp["margin_src"] == "consensus" and gp["total_src"] == "consensus"
    # SDs are untouched by the anchor.
    assert gp["sd"] == 13.0 and gp["tsd"] == 19.0


def test_game_params_reads_the_shade_off_the_price():
    # A -4.5 spread priced at 60% for the home side implies a bigger margin than 4.5.
    gp60 = sim.game_params("NBA", _gp_rows(prob_market=60.0))
    gp50 = sim.game_params("NBA", _gp_rows(prob_market=50.0))
    assert gp60["mkt_margin"] > gp50["mkt_margin"] + 2
    assert gp60["mkt_total"] > gp50["mkt_total"]


def test_game_params_prefers_sharp_then_kalshi():
    sharp = sim.game_params("NBA", _gp_rows(prob_market=50.0, prob_sharp=58.0, sharp_books=2))
    cons = sim.game_params("NBA", _gp_rows(prob_market=50.0))
    assert sharp["margin_src"] == "sharp" and sharp["mkt_margin"] > cons["mkt_margin"]
    # sharp_books 0 -> the sharp number is ignored, Kalshi's fair quote shares the anchor.
    kal = sim.game_params("NBA", _gp_rows(prob_market=50.0, prob_sharp=58.0, sharp_books=0, kalshi_fair=0.60))
    assert kal["margin_src"] == "consensus"
    assert cons["mkt_margin"] < kal["mkt_margin"] < sim.game_params(
        "NBA", _gp_rows(prob_market=60.0))["mkt_margin"] + 1e-9
    # A sharp book on the line: Kalshi's quote is already in the exchange consensus upstream.
    both = sim.game_params("NBA", _gp_rows(prob_market=50.0, prob_sharp=58.0, sharp_books=1, kalshi_fair=0.90))
    assert abs(both["mkt_margin"] - sharp["mkt_margin"]) < 1e-9


def test_game_params_without_market_numbers_is_the_team_model():
    gp = sim.game_params("NBA", _gp_rows())
    assert gp["src"] == "team model" and gp["margin"] == 2.0 and gp["total"] == 220.0
    assert "mkt_margin" not in gp


def test_market_weight_falls_back_to_prior_and_respects_learned_blend():
    from bsim import engine
    saved = dict(engine.BLEND)
    try:
        engine.BLEND.clear()
        assert sim.market_weight("NBA", "Spread") == engine.MKT == sim.MARKET_PRIOR_W
        engine.BLEND[("NBA", "Game Total")] = 0.3
        assert sim.market_weight("NBA", "Game Total") == 0.3
        assert sim.market_weight("NBA", "Spread") == engine.MKT
    finally:
        engine.BLEND.clear()
        engine.BLEND.update(saved)


def test_sim_run_uses_the_blended_script():
    rows = _gp_rows(prob_market=50.0)
    sim.run("NBA", rows, lambda r: None)
    assert rows[0]["sim_game"]["src"] == sim.MARKET_SRC
    # Home -4.5 at a blended margin ~4 -> close to a coin flip, not the 2-point model's ~42%.
    p_cover = rows[0]["sim"]["prob"]
    assert 42 < p_cover < 52, p_cover
    assert 44 < rows[1]["sim"]["prob"] < 56


# ---------- game_cal ----------
def _synthetic_games(league="NBA", seasons=(2024, 2025, 2026), n_teams=20, hca=2.0, sd=12.0,
                     total=224.0, tsd=18.0, seed=3, persist=0.0):
    rng = random.Random(seed)
    rows = []
    gid = 0
    strength = {f"t{i}": rng.gauss(0, 5) for i in range(n_teams)}
    for s in seasons:
        strength = {t: persist * v + math.sqrt(1 - persist ** 2) * rng.gauss(0, 5) for t, v in strength.items()}
        env = {f"t{i}": rng.gauss(0, 4) for i in range(n_teams)}
        for day in range(60):
            teams_ = list(strength)
            rng.shuffle(teams_)
            for i in range(0, n_teams, 2):
                h, a = teams_[i], teams_[i + 1]
                m = strength[h] - strength[a] + hca + rng.gauss(0, sd)
                t = total + env[h] + env[a] + rng.gauss(0, tsd)
                hs = round((t + m) / 2)
                as_ = round((t - m) / 2)
                gid += 1
                rows.append({"league": league, "espn_event_id": f"{league}:{gid}",
                             "game_date": f"{s - 1}-11-{1 + day // 2:02d} {day % 2}0:00:00+00",
                             "season_year": s, "season_type": 2, "home_team_id": h, "away_team_id": a,
                             "home_score": hs, "away_score": as_, "neutral_site": False, "linescores": {}})
    return rows


def test_game_cal_recovers_home_edge_and_spread():
    rows = _synthetic_games()
    specs = game_cal.fit(rows, leagues=("NBA",))
    s = specs["NBA"]
    assert s["n"] > 1000 and set(s["seasons"]) == {"2024", "2025", "2026"}
    assert abs(s["hca_fit"] - 2.0) < 0.6, s["hca_fit"]
    # Residual spread includes rating noise; after taking the ratings' own se out it sits near 12.
    assert 11.0 < s["sd_fit"] < 13.5, s["sd_fit"]
    assert 16.5 < s["tsd_fit"] < 19.5, s["tsd_fit"]
    # No level bias was planted, and a bias is adopted only when every season agrees.
    assert abs(s["total_bias"]) <= abs(s["total_bias_fit"]) + 1e-9
    assert 0.5 < s["shrink"] < 1.0


def test_game_cal_last_season_prior_when_strength_persists():
    rows = _synthetic_games(persist=0.75, seed=11)
    today = datetime(2025, 12, 5, tzinfo=timezone.utc)   # the 2026 season (dated Nov 2025) is being played
    s = game_cal.fit(rows, leagues=("NBA",), today=today)["NBA"]
    pr = s["prior"]
    assert pr["adopted"] and 0.4 < pr["carry"] < 1.0, pr
    assert pr["from_season"] == 2025 and len(s["team_priors"]) == 20
    # Strengths redrawn every season: nothing to carry, nothing adopted.
    s0 = game_cal.fit(_synthetic_games(persist=0.0, seed=11), leagues=("NBA",), today=today)["NBA"]
    assert not s0["prior"]["adopted"] and s0["team_priors"] == {}
    # Season over for months: the next season starts from the newest one's end ratings.
    s2 = game_cal.fit(rows, leagues=("NBA",), today=datetime(2026, 8, 1, tzinfo=timezone.utc))["NBA"]
    assert s2["prior"]["from_season"] == 2026


def test_teams_rating_regresses_toward_last_season():
    saved_season, saved_priors = teams.season, dict(game_cal.TEAM_PRIORS)
    gl = [{"id": str(i), "date": f"2026-12-{10 + i:02d}", "home": i % 2 == 0, "neutral": True,
           "opp_id": "o", "for": 110.0, "against": 110.0} for i in range(6)]
    teams.season = lambda espn, tid: gl
    try:
        game_cal.TEAM_PRIORS["NBA"] = {}
        r0 = getattr(teams, "_real_rating", teams.rating).__wrapped__("NBA", "h")
        game_cal.TEAM_PRIORS["NBA"] = {"h": 6.0}
        r1 = getattr(teams, "_real_rating", teams.rating).__wrapped__("NBA", "h")
        assert abs(r0["rating"]) < 1e-9 and r1["prior"] == 6.0
        assert 0 < r1["rating"] < 6.0 and abs(r1["rating"] - (1 - r1["shrink"]) * 6.0) < 1e-9
    finally:
        teams.season = saved_season
        game_cal.TEAM_PRIORS.clear()
        game_cal.TEAM_PRIORS.update(saved_priors)


def test_game_cal_total_bias_needs_every_season_to_agree():
    res = [(2024, 0, 0, False, 10, 8, 1.0)] * 200 + [(2025, 0, 0, False, 10, 8, 1.0)] * 200
    st = game_cal._season_stats(res, 0.0)
    assert all(abs(v["tbias"] - 2.0) < 1e-9 for v in st.values())
    mixed = res + [(2026, 0, 0, False, 8, 10, 1.0)] * 200
    st2 = game_cal._season_stats(mixed, 0.0)
    signs = {v["tbias"] > 0 for v in st2.values()}
    assert signs == {True, False}


def test_game_cal_nhl_counting_score_keeps_shootout_goal():
    so = {"home_score": 3, "away_score": 2, "linescores": {"home": [1, 1, 0, 0, 0], "away": [1, 1, 0, 0, 0]}}
    hs, as_, flag = game_cal._nhl_counting(so)
    assert (hs, as_, flag) == (3, 2, True)      # books settle on 3-2; the flag marks the shootout
    reg = {"home_score": 4, "away_score": 2, "linescores": {"home": [1, 1, 2], "away": [1, 1, 0]}}
    assert game_cal._nhl_counting(reg) == (4, 2, False)


def test_game_cal_apply_updates_teams_and_sim():
    saved_t, saved_s = dict(teams.SPORT["NHL"]), sim.SPORT.get("NHL")
    try:
        changed = game_cal.apply({"NHL": {"hca": 0.3, "sd": 2.6, "tsd": 2.35, "half": 30, "total_bias": -0.1}})
        assert changed == ["NHL"]
        assert teams.SPORT["NHL"]["hca"] == 0.3 and teams.SPORT["NHL"]["half"] == 30
        assert sim.SPORT["NHL"] == (2.6, 2.35)
        assert game_cal.APPLIED["NHL"]["total_bias"] == -0.1
        # Junk is ignored, other leagues untouched.
        assert game_cal.apply({"XFL": {"sd": 1}, "NBA": {"sd": "nan", "hca": None}}) == []
    finally:
        teams.SPORT["NHL"] = saved_t
        if saved_s:
            sim.SPORT["NHL"] = saved_s


def test_shipped_fit_is_live_in_teams_and_sim():
    ship = game_cal.fit_defaults()
    for lg in ("NBA", "NCAAB", "NHL"):
        assert teams.SPORT[lg]["sd"] == ship[lg]["sd"]
        assert sim.SPORT[lg] == (ship[lg]["sd"], ship[lg]["tsd"])
    # NCAAB totals read high in every season on record: the level term is on and negative.
    assert teams.SPORT["NCAAB"]["total_bias"] < 0


def test_teams_total_bias_enters_the_projection():
    H = {"rating": 4.0, "margin": 4.0, "sos": 0.0, "n": 30, "env": 228.0, "league_total": 226.0, "pf": 116.0, "pa": 112.0}
    A = {"rating": -1.0, "margin": -1.0, "sos": 0.0, "n": 30, "env": 224.0, "league_total": 226.0, "pf": 112.0, "pa": 113.0}
    saved = (teams.rating, teams.pace, dict(teams.SPORT["NBA"]))
    teams.rating = lambda sport, tid: H if tid == "h" else A
    teams.pace = lambda sport, tid, n=10: None
    try:
        teams.SPORT["NBA"]["total_bias"] = 0.0
        t0 = teams.evaluate("NBA", "Game Total", "Over", 225.5, home_id="h", away_id="a", side_is_home=True)
        teams.SPORT["NBA"]["total_bias"] = -3.0
        t1 = teams.evaluate("NBA", "Game Total", "Over", 225.5, home_id="h", away_id="a", side_is_home=True)
        assert abs((t0["game"]["total"] - t1["game"]["total"]) - 3.0) < 1e-6
        assert any(c["key"] == "level" for c in t1["checks"]) and not any(c["key"] == "level" for c in t0["checks"])
    finally:
        teams.rating, teams.pace = saved[0], saved[1]
        teams.SPORT["NBA"] = saved[2]


def test_maybe_refit_uses_stored_fit_when_fresh_and_shipped_offline():
    class Core:
        SB_ON = False
        store = {}

        def setting(self, k):
            return self.store.get(k)

        def save_setting(self, k, v):
            self.store[k] = v

        def log_fail(self, *a, **k):
            pass
    c = Core()
    saved = dict(teams.SPORT["MLB"])
    try:
        how, specs = game_cal.maybe_refit(c)
        assert how == "shipped" and "MLB" in specs
        import json
        c.store[game_cal.SETTING_KEY] = json.dumps({"at": datetime.now(timezone.utc).isoformat(),
                                                    "specs": {"MLB": {"hca": 0.11, "sd": 4.4, "tsd": 4.5}}})
        how, specs = game_cal.maybe_refit(c)
        assert how == "stored" and teams.SPORT["MLB"]["hca"] == 0.11
    finally:
        teams.SPORT["MLB"] = saved
        sim.SPORT["MLB"] = (saved["sd"], saved["tsd"])


# ---------- sharp consensus, Kalshi fair, Underdog ----------
def _event(books):
    """books: {key: [(line, over_price, under_price)]} for one player's points."""
    bms = []
    for key, qs in books.items():
        outs = []
        for line, o, u in qs:
            outs += [{"name": "Over", "description": "Jayson Tatum", "point": line, "price": o},
                     {"name": "Under", "description": "Jayson Tatum", "point": line, "price": u}]
        bms.append({"key": key, "title": key.title(), "last_update": "2026-12-17T20:00:00Z",
                    "markets": [{"key": "player_points", "last_update": "2026-12-17T20:00:00Z", "outcomes": outs}]})
    return {"id": "e1", "home_team": HOME, "away_team": AWAY, "commence_time": "2099-01-01T00:00:00Z",
            "bookmakers": bms}


def test_analyze_stamps_sharp_consensus():
    ev = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -105, -115)],
                 "betmgm": [(27.5, -110, -110)], "pinnacle": [(27.5, -130, +110)]})
    rows, _ = core.analyze(ev, "NBA", 100000)
    over = next(r for r in rows if r["side"] == "Over" and r["point"] == 27.5)
    assert over["sharp_books"] == 1 and over["prob_sharp"] is not None
    assert over["prob_sharp"] > over["prob_consensus"] > 50   # Pinnacle leans Over harder than the field
    assert over["prob_consensus"] == over["prob_market"]
    soft = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -105, -115)], "betmgm": [(27.5, -110, -110)]})
    r2, _ = core.analyze(soft, "NBA", 100000)
    assert all(r["sharp_books"] == 0 and r["prob_sharp"] is None for r in r2)


def test_underdog_is_a_line_source_not_a_book():
    ev = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -110, -110)],
                 "underdog": [(27.5, -100, -100)]})
    rows, _ = core.analyze(ev, "NBA", 100000)
    assert rows == []   # two real books + Underdog is not three books
    ev = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -110, -110)],
                 "betmgm": [(27.5, -115, -105)], "underdog": [(27.5, +150, -200)]})
    rows, _ = core.analyze(ev, "NBA", 100000)
    over = next(r for r in rows if r["side"] == "Over")
    assert over["book"] != "Underdog" and "Underdog" not in over["prices"]
    assert "underdog" in over["book_probs"] and over["books"] == 4
    # It still moves the consensus (a shaded +150 Over line says the Over is less likely).
    without, _ = core.analyze(_event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -110, -110)],
                                      "betmgm": [(27.5, -115, -105)]}), "NBA", 100000)
    o2 = next(r for r in without if r["side"] == "Over")
    assert over["prob_consensus"] < o2["prob_consensus"]


def test_underdog_feed_builds_a_bookmaker_for_listed_players_only():
    ev = _event({"draftkings": [(27.5, -110, -110)]})
    lines = {"jayson tatum|pts": {"name": "Jayson Tatum", "k": "pts", "line": 28.5, "hi": 1.0, "lo": 1.0},
             "jayson tatum|reb": {"name": "Jayson Tatum", "k": "reb", "line": 8.5, "hi": 0.8, "lo": 1.0},
             "someone else|pts": {"name": "Someone Else", "k": "pts", "line": 10.5, "hi": 1.0, "lo": 1.0}}
    bk = underdog_feed.bookmaker(ev, "NBA", lines)
    assert bk["key"] == "underdog"
    by = {m["key"]: m["outcomes"] for m in bk["markets"]}
    assert set(by) == {"player_points", "player_rebounds"}
    assert all(o["description"] == "Jayson Tatum" for outs in by.values() for o in outs)
    pts = {o["name"]: o for o in by["player_points"]}
    assert pts["Over"]["point"] == 28.5 and pts["Over"]["price"] == -100 and pts["Under"]["price"] == -100
    reb = {o["name"]: o for o in by["player_rebounds"]}
    assert reb["Over"]["price"] < -100 < reb["Under"]["price"]   # Higher pays 0.8x: Over is the likely side
    assert abs(underdog_feed.implied_over(0.8, 1.0) - 1.0 / 1.8) < 1e-9
    assert underdog_feed.implied_over(None, None) == 0.5
    injected = underdog_feed.inject(ev, "NBA", lines)
    assert [b["key"] for b in injected["bookmakers"]] == ["draftkings", "underdog"]
    assert underdog_feed.inject(ev, "NBA", {}) is ev
    os.environ["UD_LINES"] = "0"
    try:
        assert underdog_feed.inject(ev, "NBA", lines) is ev
    finally:
        os.environ.pop("UD_LINES", None)


def test_kalshi_fair_prob_and_attach_field():
    assert kalshi_client.fair_prob(0.55, 0.50, "YES") == round(0.55 / 1.05, 4)
    assert kalshi_client.fair_prob(0.55, 0.50, "NO") == round(0.50 / 1.05, 4)
    assert kalshi_client.fair_prob(0.55, None, "YES") is None
    q = {"ticker": "T", "yes_ask": 0.62, "no_ask": 0.42, "market": "Points", "line": 27.5}
    o = kalshi_client._order(q, "YES", 0.62, 500)
    assert abs(o["fair"] - 0.62 / 1.04) < 1e-4 and o["ask"] == 0.62


def test_sharp_anchor_tilts_the_market_anchor():
    assert learn.sharp_anchor_w("NBA") == learn.SHARP_PRIOR_W
    r = {"prob_consensus": 50.0, "prob_sharp": 60.0, "sharp_books": 2, "book_probs": {"pinnacle": 0.6}}
    assert abs(core.sharp_anchor_prob(r) - 0.60) < 1e-9
    r2 = {"prob_consensus": 50.0, "prob_sharp": None, "sharp_books": 0, "book_probs": {}, "kalshi": {"fair": 0.58}}
    justin = core.active_profile().get("id") == "justin"
    sp = core.sharp_anchor_prob(r2)
    assert (sp is None) if justin else abs(sp - 0.58) < 1e-9
    assert core.sharp_anchor_prob({"prob_consensus": 50.0}) is None


def test_fit_sharp_anchor_learns_only_out_of_sample():
    rng = random.Random(5)
    rows = []
    for i in range(400):
        y = 1 if rng.random() < 0.5 else 0
        sharp = min(0.95, max(0.05, 0.5 + (0.25 if y else -0.25) + rng.gauss(0, 0.08)))
        cons = min(0.95, max(0.05, 0.5 + rng.gauss(0, 0.10)))   # the soft consensus knows nothing
        rows.append({"sport": "NBA", "side": "Over", "result": "win" if y else "loss", "event_id": f"g{i // 2}",
                     "book_probs": {"_meta_consensus_prob": cons, "_meta_sharp_prob": sharp}})
    out = learn.fit_sharp_anchor(rows)
    assert out.get("NBA", 0) >= 0.8 and learn.sharp_anchor_w("NBA") == out["NBA"]
    learn.SHARP_W.clear()
    assert learn.fit_sharp_anchor(rows[:40]) == {} and learn.sharp_anchor_w("NBA") == learn.SHARP_PRIOR_W


def test_edge_realization_recovers_the_real_share_of_the_lean():
    import validation
    rng = random.Random(2)
    rows = []
    for i in range(20000):
        m = rng.uniform(0.3, 0.7)
        edge = rng.gauss(0, 0.05)
        y = 1.0 if rng.random() < m + 0.5 * edge else 0.0
        rows.append({"_p": min(0.99, max(0.01, m + edge)), "_y": y, "market_prob": m,
                     "model_prob": m + 2 * edge, "sport": "NBA"})
    e = validation.edge_realization(rows)
    assert 0.3 < e["app"]["slope"] < 0.7 and e["app"]["ci95"][0] < 0.5 < e["app"]["ci95"][1]
    assert 0.15 < e["model"]["slope"] < 0.35          # the model's lean is twice as wide, half as real
    lines = validation.edge_lines({"edge": e, "edge_by_sport": {"NBA": e}})
    assert any("Edge realized" in l and "about half" in l for l in lines)
    assert validation.edge_realization(rows[:50])["app"]["slope"] is None


def test_fit_sharp_anchor_rebuilds_older_rows_from_book_probs():
    rng = random.Random(9)
    rows = []
    for i in range(800):
        y = 1 if rng.random() < 0.5 else 0
        sharp = min(0.95, max(0.05, 0.5 + (0.2 if y else -0.2) + rng.gauss(0, 0.08)))
        cons = min(0.95, max(0.05, 0.5 + rng.gauss(0, 0.10)))
        rows.append({"sport": "NHL", "side": "Over", "result": "win" if y else "loss", "event_id": f"g{i // 2}",
                     "market_prob": round(cons * 100, 1),
                     "book_probs": {"pinnacle": sharp, "draftkings": cons, "fanduel": cons}})
    out = learn.fit_sharp_anchor(rows)
    assert out.get("NHL", 0) >= 0.7, (out, learn.LAST_SHARP)
    learn.SHARP_W.clear()
    assert learn.sharp_from_books({"pinnacle": 0.6, "kalshi": 0.5, "fanduel": 0.9}) == (0.6 * 3 + 0.5 * 2) / 5
    assert learn.sharp_from_books({"fanduel": 0.9}) is None


def test_pull_defaults_exchanges_on():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pulljob", os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "jobs", "pull.py"))
    src = open(spec.origin).read()
    assert 'env("PULL_EXCHANGES", "1")' in src


def test_books_clear_price_rule():
    import gates
    import profiles
    # -110 needs 52.4%: a 52% market fails, 56% passes; a push share lifts the bar.
    assert core.books_clear_price({"prob_market": 52.0, "price": -110, "market": "Points", "point": 25.5})[0] is False
    r = {"prob_market": 56.0, "price": -110, "market": "Points", "point": 25.5}
    ok, detail = core.books_clear_price(r)
    assert ok and r["books_clear"] and abs(r["books_need"] - 52.4) < 0.1 and "clears" in detail
    # Kalshi contract: the fee-adjusted cost is the bar, not the book price.
    k = {"prob_market": 56.0, "kalshi": {"ask": 0.58, "contracts_at_stake": 20}, "price": -110}
    assert core.books_clear_price(k)[0] is False and k["books_need"] > 58
    assert core.books_clear_price({"prob_market": 70.0, "kalshi": {"ask": 0.58}})[0] is True
    # Nothing to compare -> None, and the profile check reads n/a, not fail.
    assert core.books_clear_price({"prob_market": 56.0}) is None
    assert core.books_clear_price({"price": -110}) is None
    checks = gates.evaluate({"sport": "NBA", "market": "Points", "side": "Over", "point": 25.5,
                             "prob_market": 52.0, "price": -110, "p_cal": 0.6}, profiles.JUSTIN)
    books = next(c for c in checks if c["key"] == "books")
    assert books["status"] == "fail" and books.get("blocks", True)
    checks = gates.evaluate({"sport": "NBA", "market": "Points", "side": "Over", "point": 25.5,
                             "prob_market": 56.0, "price": -110, "p_cal": 0.6}, profiles.STANDARD)
    assert next(c for c in checks if c["key"] == "books")["status"] == "pass"
    checks = gates.evaluate({"sport": "NBA", "market": "Points", "side": "Over", "point": 25.5,
                             "prob_market": 52.0, "price": -110, "p_cal": 0.6}, {**profiles.STANDARD, "books_clear_price": False})
    assert next(c for c in checks if c["key"] == "books")["status"] == "na"
    assert profiles.JUSTIN["books_clear_price"] and profiles.STANDARD["books_clear_price"]


def test_my_books_headline_price():
    saved = dict(core._MY_BOOKS_MEMO)
    try:
        core._MY_BOOKS_MEMO.update(t=1e18, v=["draftkings", "fanduel"])
        ev = _event({"draftkings": [(27.5, -110, -110)], "fanduel": [(27.5, -105, -115)],
                     "betmgm": [(27.5, -110, -110)], "bovada": [(27.5, +140, -180)]})
        rows, _ = core.analyze(ev, "NBA", 100000)
        over = next(r for r in rows if r["side"] == "Over")
        assert over["book"] == "Fanduel" and over["book_bettable"] is True   # Bovada +140 is not yours
        assert "bovada" in over["book_probs"]                                # ...but still in the consensus
        core._MY_BOOKS_MEMO.update(t=1e18, v=["betrivers"])
        rows, _ = core.analyze(ev, "NBA", 100000)
        over = next(r for r in rows if r["side"] == "Over")
        assert over["book"] == "Bovada" and over["book_bettable"] is False  # none of yours: best anywhere, flagged
        core._MY_BOOKS_MEMO.update(t=1e18, v=[])
        rows, _ = core.analyze(ev, "NBA", 100000)
        assert next(r for r in rows if r["side"] == "Over")["book_bettable"] is True
    finally:
        core._MY_BOOKS_MEMO.clear()
        core._MY_BOOKS_MEMO.update(saved)
    assert "bovada" not in core.my_books("justin") and "fanduel" in core.my_books("justin")
    assert core.my_books("standard") == set()


def test_nhl_half_life_and_sog_key():
    import model as _m
    assert _m.RECENCY_HALF_LIFE["nhl"] == 120 and _m.RECENCY_HALF_LIFE["nba"] == 45
    assert core.stat_value({"shotsOnGoal": "4"}, "Shots on Goal") == 4
    assert core.stat_value({"shotsTotal": "3"}, "Shots on Goal") == 3


def test_stack_members_learned_from_slopes():
    import model as _m
    rng = random.Random(4)
    rows = []
    for i in range(3000):
        m = 0.5
        good = rng.gauss(0, 0.08)      # a check whose lean is real
        bad = rng.gauss(0, 0.08)       # a check whose lean points the wrong way
        y = 1.0 if rng.random() < 0.5 + 0.6 * good - 0.5 * bad else 0.0
        rows.append({"sport": "NBA", "market": "Points", "side": "Over", "result": "win" if y else "loss",
                     "market_prob": m, "model_checks": {"luck": 0.5 + good, "defense": 0.5 + bad, "rest": 0.5 + rng.gauss(0, 0.08)}})
    saved = set(_m.STACK_OFF)
    try:
        off = learn.fit_stack_members(rows)
        assert "luck" not in off and "defense" in off and "rest" in off, (off, learn.LAST_STACK)
        assert learn.LAST_STACK["*"]["luck"].get("back_on") and learn.LAST_STACK["*"]["defense"].get("off")
        assert _m.STACK_OFF == off and _m.STACK_OFF_BY_SPORT.get("NBA") == off
        assert _m.stack_off("NBA") == off and _m.stack_off("NHL") == off   # NHL has no rows: shared set
        # Too few rows: the prior holds.
        assert learn.fit_stack_members(rows[:200]) == learn.STACK_PRIOR_OFF
    finally:
        _m.STACK_OFF.clear()
        _m.STACK_OFF.update(saved)
        _m.STACK_OFF_BY_SPORT.clear()


def test_stack_off_checks_are_shown_but_do_not_move_the_number():
    import model as _m
    assert _m.STACK_OFF >= {"luck", "rest", "pace"}
    assert _m.BASE_W["l5"] == 0.06 and _m.BASE_W["venue"] == 0.08 and _m.BASE_W["h2h"] == 0.06
    # scaled() with an off key: weight 0, flagged, not in the stack
    blend, checks, stack = [], [], []
    W = lambda key, w: w
    def scaled(key, label, scale, weight):
        off = key in _m.STACK_OFF
        if key in _m.STACK_KEYS and not off:
            stack.append((label, scale))
        blend.append((0.6, 0.0 if off else W(key, weight)))
        checks.append({"key": key, **({"off": True} if off else {})})
    scaled("luck", "Shooting luck", 1.1, 0.15)
    scaled("defense", "Defense", 1.1, 0.18)
    assert blend == [(0.6, 0.0), (0.6, 0.18)] and stack == [("Defense", 1.1)] and checks[0]["off"]


def test_check_w_per_sport_falls_back_to_pooled():
    import model as _m
    saved, saved_sp = dict(_m.CHECK_W), dict(_m.CHECK_W_SPORT)
    try:
        _m.CHECK_W.clear(); _m.CHECK_W.update({"sim": 1.2})
        _m.CHECK_W_SPORT.clear(); _m.CHECK_W_SPORT["NHL"] = {"sim": 0.5}
        assert _m.check_w("NHL")["sim"] == 0.5 and _m.check_w("NBA")["sim"] == 1.2 and _m.check_w(None)["sim"] == 1.2
        _m.CHECK_W_SPORT["NFL"] = {}
        assert _m.check_w("NFL") is _m.CHECK_W
    finally:
        _m.CHECK_W.clear(); _m.CHECK_W.update(saved)
        _m.CHECK_W_SPORT.clear(); _m.CHECK_W_SPORT.update(saved_sp)


def test_walk_forward_slope_candidate_can_win():
    import model as _m
    rng = random.Random(8)
    rows = []
    for i in range(1200):
        m = 0.5
        sig = rng.gauss(0, 0.08)        # "sim" carries the signal
        noise = rng.gauss(0, 0.08)      # "l10" is noise around the books
        y = 1.0 if rng.random() < m + 0.7 * sig else 0.0
        rows.append({"sport": "NBA", "side": "Over", "market": "Points", "event_id": f"g{i // 3}",
                     "result": "win" if y else "loss", "market_prob": m,
                     "model_checks": {"proj": 0.5 + 0.3 * sig + 0.3 * noise, "l10": 0.5 + noise, "sim": 0.5 + sig}})
    w, rep = learn.walk_forward(rows, _m.BASE_W)
    assert rep.get("candidates", {}).get("slope"), rep
    assert rep["candidates"]["slope"]["sim"] > 1.3 and rep["candidates"]["slope"]["l10"] <= 1.05
    if w:
        assert w["sim"] > w["l10"]


def test_fails_short_counts_distinct_blockers():
    import ui_panels
    r = {"gates": {"Lineup": ("pass", ""), "Price": ("fail", "x"), "Matchup": ("pending", "")},
         "profile_checks": [{"label": "Price", "status": "fail", "blocks": True},
                            {"label": "Books clear the price", "status": "fail", "blocks": True},
                            {"label": "Head to head", "status": "na", "blocks": False}]}
    assert ui_panels.fails_short(r) == 3          # Price (deduped), Matchup pending, Books
    assert ui_panels.fails_short({"gates": {"Price": ("pass", "")}}) == 99
    assert ui_panels.fails_short(None) == 99


def test_app_never_uses_a_bare_model_module_name():
    """app.py reaches the stats model through _model(); a bare `model.X` or
    getattr(model, ...) is a NameError at runtime (it broke Settings -> Model
    weights and Check a prop on Dec 17)."""
    import ast
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    tree = ast.parse(src)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "model":
            bad.append(node.lineno)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "getattr" and node.args \
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "model":
            bad.append(node.lineno)
    assert not bad, bad


def test_early_board_waits_until_the_play_window():
    import gates
    import profiles
    early = {"commence": "2026-12-20T00:00:00Z", "_board_pulled_at": "2026-12-19T14:00:00Z"}
    late = {"commence": "2026-12-20T00:00:00Z", "_board_pulled_at": "2026-12-19T22:30:00Z"}
    assert abs(core.hours_to_tip(early) - 10.0) < 1e-9 and core.early_board_note(early)
    assert core.early_board_note(late) == "" and core.early_board_note({}) == ""
    assert core.early_board_note(early, window_h=12) == ""
    ch = {c["key"]: c for c in gates.evaluate({**early, "sport": "NBA", "market": "Points", "side": "Over",
                                               "point": 25.5, "p_cal": 0.6, "prob_market": 56.0, "price": -110},
                                              profiles.JUSTIN)}
    assert ch["timing"]["status"] == "pending" and ch["timing"]["blocks"]
    ch = {c["key"]: c for c in gates.evaluate({**late, "sport": "NBA", "market": "Points", "side": "Over",
                                               "point": 25.5, "p_cal": 0.6, "prob_market": 56.0, "price": -110},
                                              profiles.JUSTIN)}
    assert ch["timing"]["status"] == "pass"
    assert profiles.JUSTIN["play_window_hours"] == 3.0 == profiles.STANDARD["play_window_hours"]


def test_button_row_keeps_ratios_on_phones():
    """button_row(spec=...) must emit per-column flex-grow for phones, since
    Streamlit gives every column flex 1 1 100% under 640px."""
    import re
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()
    body = src[src.index("def button_row"):src.index("def _model")]
    assert "nth-child" in body and "flex-grow" in body
    assert "</style>" not in body  # the tests split app.py on the main style block
    # Settings rows use it (Recap and Scan moved to the btnrow_ containers).
    assert re.search(r'button_row\("bk_money"', src)


def test_slate_strip_says_unavailable_when_every_feed_failed():
    import ui_panels
    counts = {"NBA": (0, None), "NHL": (0, None)}
    assert "Schedule unavailable" in ui_panels.slate_html(counts, {"NBA", "NHL"})
    # one sport known-empty, one unknown: still a count, not "unavailable"
    assert "0 games" in ui_panels.slate_html(counts, {"NBA"})
    assert "3 games" in ui_panels.slate_html({"NBA": (3, None), "NHL": (0, None)}, {"NHL"})
    assert "0 games" in ui_panels.slate_html(counts)  # old call signature
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()
    assert "return None, None  # schedule unknown" in src
    assert "'—' if sp in unknown_sports else 'off'" in src


def test_lean_check_needs_the_model_over_the_market():
    import gates
    import profiles
    base = {"sport": "NBA", "market": "Points", "side": "Over", "point": 25.5, "price": -110,
            "commence": "2026-12-20T00:00:00Z", "_board_pulled_at": "2026-12-19T22:30:00Z"}
    # price EV only: model 1.5 pts over the market -> blocked
    ch = {c["key"]: c for c in gates.evaluate({**base, "p_cal": 0.575, "prob_market": 56.0}, profiles.JUSTIN)}
    assert ch["lean"]["status"] == "fail" and ch["lean"]["blocks"] and "+1.5" in ch["lean"]["detail"]
    # 4 pts over the market -> pass, on both profiles
    for prof in (profiles.JUSTIN, profiles.STANDARD):
        ch = {c["key"]: c for c in gates.evaluate({**base, "p_cal": 0.60, "prob_market": 56.0}, prof)}
        assert ch["lean"]["status"] == "pass", prof["name"]
    # no market number: not a blocker
    ch = {c["key"]: c for c in gates.evaluate({**base, "p_cal": 0.60}, profiles.JUSTIN)}
    assert ch["lean"]["status"] == "na" and not ch["lean"]["blocks"]
    # off when the profile sets 0
    ch = {c["key"]: c for c in gates.evaluate({**base, "p_cal": 0.575, "prob_market": 56.0},
                                              {**profiles.JUSTIN, "min_lean_pp": 0})}
    assert ch["lean"]["status"] == "na"
    assert profiles.JUSTIN["min_lean_pp"] == 2.5 == profiles.STANDARD["min_lean_pp"]


def test_core_price_gate_needs_the_lean_too():
    # Standard-profile PLAY comes from the core Price gate, not gates.evaluate.
    assert core.lean_short({"p_cal": 0.575, "prob_market": 56.0}) and \
        "+1.5" in core.lean_short({"p_cal": 0.575, "prob_market": 56.0})
    assert core.lean_short({"p_cal": 0.60, "prob_market": 56.0}) == ""
    assert core.lean_short({"prob": 60.0, "market_prob": 56.0}) == ""   # board percents
    assert core.lean_short({"p_cal": 0.60}) == ""                        # nothing to compare
    assert core.lean_short({"p_cal": 0.575, "prob_market": 56.0}, min_lean=0) == ""
    assert core.lean_short({"p_cal": 0.575, "prob_market": 56.0}, min_lean=1.0) == ""


def test_a_longshot_board_prob_is_not_read_as_a_fraction():
    # Alcorn St +9900: books ~0.7%. The board stored prob 0.7 (a percent);
    # the magnitude guess read it as 70% and shipped that as the anchor
    # (EV +6900%). Board percent fields always divide by 100.
    assert abs(core._pct_prob(0.7) - 0.007) < 1e-9
    assert abs(core._pct_prob(99.3) - 0.993) < 1e-9
    assert core._pct_prob(0) is None and core._pct_prob(100) is None and core._pct_prob("x") is None
    r = {"prob": 0.7, "prob_market": 0.7, "prob_consensus": 0.7, "price": 9900, "sport": "NCAAB",
         "market": "Moneyline", "side": "Alcorn St Braves", "selection": "Alcorn St Braves", "model": None}
    bc = core.books_clear_price(r)
    assert bc is not None and not bc[0]  # 0.7% market does not clear +9900's 1% break-even
    assert abs(core.prob_meta(r)["_meta_consensus_prob"] - 0.007) < 1e-9


def test_sim_share_learned_and_applied():
    import learn
    rng = random.Random(7)
    rows = []
    # The shipped number is noise around 0.5; the full-roster sim knows the
    # truth. A sim share must be adopted held-out, only on stamped rows.
    for i in range(900):
        truth = rng.choice([0.35, 0.5, 0.65])
        y = 1.0 if rng.random() < truth else 0.0
        rows.append({"sport": "NBA", "side": "Over", "event_id": f"e{i // 3}", "selection": f"p{i}",
                     "market": "Points", "result": "win" if y else "loss",
                     "commence_time": f"2026-11-{1 + i // 40:02d}T00:00:00Z",
                     "prob": min(0.9, max(0.1, 0.5 + rng.gauss(0, 0.08))), "sim_prob": truth,
                     "book_probs": {"_meta_cal_bucket": "pts"}})
    out = learn.fit_sim_share(rows)
    assert out.get("NBA", 0) >= 0.3 and learn.sim_share("NBA") == out["NBA"] and learn.sim_share("NHL") == 0.0
    # every row is Points: the market picks its own share; a thin market inherits the sport's
    assert ("NBA", "Points") in learn.SIM_SHARE_MKT and learn.sim_share("NBA", "Points") >= 0.3
    assert learn.sim_share("NBA", "Steals") == out["NBA"]
    # a market with enough rows where the sim adds nothing stays at 0, not the sport's share
    flat = [{**r, "market": "Assists", "sim_prob": 0.5} for r in rows]
    learn.fit_sim_share(rows + flat)
    assert learn.sim_share("NBA", "Assists") == 0.0 and learn.sim_share("NBA", "Points") > 0
    for r in rows:
        r["book_probs"] = {}
    learn.SIM_SHARE.clear()
    assert learn.fit_sim_share(rows) == {}   # unstamped rows (the old sim) never train it
    # Application: p_cal moves toward the full-roster sim by the share, and
    # the number before it is stamped for the learner.
    learn.SIM_SHARE["NBA"] = 0.4
    try:
        r = {"p_cal": 0.60, "sim": {"prob": 70.0, "src": "full rosters"}}
        ws = learn.sim_share("NBA")
        pre = r["p_cal"]
        r["p_pre_sim_share"] = pre
        r["p_cal"] = round((1 - ws) * pre + ws * 0.70, 4)
        assert abs(r["p_cal"] - 0.64) < 1e-9
        src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
        assert 'if _sm.get("src") == "full rosters" else None' in src   # light sim never gets the share
        assert '"_meta_p_pre_sim_share"' in src and '"_meta_sim_share_w"' in src
    finally:
        learn.SIM_SHARE.clear()


def test_move_edge_learned_and_applied():
    import learn
    rng = random.Random(11)
    rows = []
    # The market under-reacts to its own moves by half: a +6 move means the
    # side is really 3 pts better than the market says.
    for i in range(9600):
        m = rng.uniform(0.4, 0.6)
        mv = rng.choice([0.0, 0.0, 0.0, 4.0, -4.0, 6.0, -6.0])
        truth = m + 0.5 * mv / 100
        y = 1.0 if rng.random() < truth else 0.0
        rows.append({"sport": "NBA", "side": "Over", "event_id": f"e{i // 4}", "selection": f"p{i}",
                     "market": "Points", "result": "win" if y else "loss", "market_prob": m,
                     "commence_time": f"2026-11-{1 + i // 400:02d}T00:00:00Z",
                     "book_probs": {"_meta_move_pp": mv}})
    out = learn.fit_move_edge(rows)
    assert 0.3 <= out.get("NBA", 0) <= 0.8, learn.LAST_MOVE
    assert learn.move_lambda("NBA") == out["NBA"] and learn.move_lambda("NHL") == 0.0
    lam = out["NBA"]
    assert abs(learn.move_adjust(0.50, 4.0, "NBA") - (0.50 + lam * 0.04)) < 1e-9
    assert learn.move_adjust(0.50, 40.0, "NBA") == 0.53          # capped at 3 pts
    assert learn.move_adjust(0.50, 4.0, "NHL") == 0.50            # no learned share
    assert learn.move_adjust(0.50, None, "NBA") == 0.50
    # Noise moves: nothing adopted, lambda stays 0.
    for r in rows:
        r["result"] = "win" if rng.random() < r["market_prob"] else "loss"
    assert learn.fit_move_edge(rows) == {} and learn.move_lambda("NBA") == 0.0
    src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
    assert '"_meta_p_pre_move"' in src and 'learn_mod.move_adjust(r["p_cal"], _mv, sport)' in src


def test_anchor_cal_learned_per_market_and_applied_in_over_space():
    import learn
    rng = random.Random(5)
    rows = []
    # The books are under-confident on rebounds (truth = stretched logit) and
    # exactly right on points: only rebounds should adopt; points is pinned.
    for i in range(8000):   # a calibration gain is small in Brier terms: ~1,500 held-out rows to clear 2 SE
        m = rng.uniform(0.3, 0.7)
        mk = "Rebounds" if i % 2 else "Points"
        lm = math.log(m / (1 - m))
        truth = 1 / (1 + math.exp(-1.5 * lm)) if mk == "Rebounds" else m
        over = i % 4 < 2
        y_over = 1.0 if rng.random() < truth else 0.0
        rows.append({"sport": "NBA", "market": mk, "side": "Over" if over else "Under",
                     "market_prob": m if over else 1 - m, "result": "win" if (y_over if over else 1 - y_over) else "loss",
                     "event_id": f"e{i // 6}", "selection": f"p{i}", "commence_time": f"2026-{1 + i // 2400:02d}-{1 + (i // 80) % 28:02d}T00:00:00Z"})
    out = learn.fit_anchor_cal(rows)
    assert "NBA|Rebounds" in out and out["NBA|Rebounds"][1] > 1.15, learn.LAST_ANCHOR.get("NBA|Rebounds")
    assert "NBA|Points" not in out and learn.ANCHOR_CAL.get("NBA|Points") == (0.0, 1.0)
    p_over = learn.anchor_cal(0.65, "NBA", "Rebounds", "Over")
    p_under = learn.anchor_cal(0.35, "NBA", "Rebounds", "Under")
    assert p_over > 0.67 and abs(p_over + p_under - 1.0) < 1e-9        # stretched, mirror-consistent
    assert learn.anchor_cal(0.65, "NBA", "Points", "Over") == 0.65          # pinned: the books as is
    assert learn.anchor_cal(0.65, "NHL", "Shots on Goal", "Over") == 0.65    # nothing learned
    assert learn.anchor_cal(None, "NBA", "Rebounds") is None
    learn.ANCHOR_CAL.clear()
    src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
    assert 'learn_mod.anchor_cal(anchor_p, sport, r.get("market"), r.get("side"))' in src
    assert 'r["market_prob"] = anchor' in src   # the raw books' number is what is saved and shown


def test_check_weights_fall_back_market_to_sport_to_pooled():
    import model
    old = dict(model.CHECK_W), dict(model.CHECK_W_SPORT), dict(model.CHECK_W_MKT)
    try:
        model.CHECK_W.clear(); model.CHECK_W.update({"sim": 1.1})
        model.CHECK_W_SPORT.clear(); model.CHECK_W_SPORT.update({"NBA": {"sim": 1.5}})
        model.CHECK_W_MKT.clear(); model.CHECK_W_MKT.update({("NBA", "Pts+Reb+Ast"): {"sim": 2.0, "l5": 0.4}})
        assert model.check_w("NBA", "Pts+Reb+Ast")["sim"] == 2.0
        assert model.check_w("NBA", "Points")["sim"] == 1.5          # no market set: the sport's
        assert model.check_w("NHL", "Points")["sim"] == 1.1          # no sport set: pooled
        assert model.check_w()["sim"] == 1.1
        src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
        assert 'model.check_w(sport, r.get("market")).get("sim", 1.0)' in src
        assert "model.CHECK_W_MKT[_key] = dict(_w)" in src
    finally:
        model.CHECK_W.clear(); model.CHECK_W.update(old[0])
        model.CHECK_W_SPORT.clear(); model.CHECK_W_SPORT.update(old[1])
        model.CHECK_W_MKT.clear(); model.CHECK_W_MKT.update(old[2])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
