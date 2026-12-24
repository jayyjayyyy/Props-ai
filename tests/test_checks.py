"""Gates, de-vig, Kalshi strikes and fees, grading, calibration, Kelly, CSV import. No network."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core  # noqa: E402
import gates  # noqa: E402
import grading  # noqa: E402
import kalshi_client  # noqa: E402
import learn  # noqa: E402
import pricing  # noqa: E402
import profiles  # noqa: E402


def test_devig_even_money():
    a, b = pricing.devig([-110, -110])
    assert abs(a - 0.5) < 0.01 and abs(b - 0.5) < 0.01
    assert abs(a + b - 1) < 1e-6


def test_devig_takes_more_from_the_longshot():
    fav, dog = pricing.devig([-200, 170])
    # The longshot's implied price is cut by more than the favorite's.
    raw_f, raw_d = pricing.implied(-200), pricing.implied(170)
    assert raw_f - fav < raw_d - dog


def test_kalshi_fee_rounds_up():
    assert pricing.kalshi_fee(0.50) == 0.02          # 1.75¢ rounds up to 2¢
    assert pricing.kalshi_fee(0.08) == 0.01          # 0.515¢ rounds up to 1¢
    assert abs(pricing.cost_per_contract(0.50) - 0.52) < 1e-9
    assert pricing.beats_ask(0.60, 0.50)
    assert not pricing.beats_ask(0.51, 0.50)         # 51% does not clear a 52% all-in cost
    assert round(pricing.ev_pct(0.60, 0.50), 1) > 0


def test_strike_comes_from_the_title_not_the_ticker():
    # Suffix VAN6 means 6+ goals, i.e. over 5.5. The title says so. floor_strike is wrong on purpose.
    m = {
        "ticker": "KXNHLTEAMTOTAL-26DEC14VANSJ-VAN6",
        "event_ticker": "KXNHLTEAMTOTAL-26DEC14VANSJ",
        "title": "Vancouver over 5.5 goals scored",
        "yes_sub_title": "Vancouver over 5.5",
        "floor_strike": 6,
        "yes_ask_dollars": "0.4200",
        "no_ask_dollars": "0.6000",
        "yes_ask_size_fp": "40",
        "yes_bid_size_fp": "800",
    }
    q = kalshi_client.parse_market(m, "NHL", "Team Total", "team")
    assert q["line"] == 5.5
    assert "VAN6" not in str(q["line"])
    # "20+" is over 19.5, not a line of 20 read off the ticker.
    player = {
        "ticker": "KXNBAPTS-26DEC14BKNDET-BKNNCLOWNEY21-20",
        "title": "Noah Clowney: 20+ points",
        "yes_sub_title": "Noah Clowney: 20+",
        "floor_strike": 20,
        "yes_ask_dollars": "0.4000",
        "no_ask_dollars": "0.6200",
        "yes_ask_size_fp": "250",
        "yes_bid_size_fp": "100",
    }
    pq = kalshi_client.parse_market(player, "NBA", "Points", "player")
    assert pq["line"] == 19.5 and pq["player"] == "Noah Clowney"
    assert kalshi_client.line_from_text("4+") == 3.5
    assert kalshi_client.line_from_text("Over 6.5 goals scored") == 6.5


def test_ask_not_mid_and_thin_book():
    m = {
        "ticker": "KXNHLGAME-26DEC14VANSJ-VAN",
        "event_ticker": "KXNHLGAME-26DEC14VANSJ",
        "title": "Vancouver wins",
        "yes_sub_title": "Vancouver",
        "yes_ask_dollars": "0.4000",
        "yes_bid_dollars": "0.3000",
        "no_ask_dollars": "0.7000",
        "yes_ask_size_fp": "40",
        "yes_bid_size_fp": "500",
    }
    q = kalshi_client.parse_market(m, "NHL", "Moneyline", "ml")
    order = kalshi_client._order(q, "YES", q["yes_ask"], q["yes_depth"])
    assert order["ask_cents"] == 40          # the ask, not the 35¢ mid
    assert order["thin"]                     # 40 contracts
    under = kalshi_client._order(q, "NO", q["no_ask"], q["no_depth"])
    assert under["ask_cents"] == 70 and under["depth"] == 500 and not under["thin"]


def test_ticker_teams_match_the_game():
    abbr = {"Vancouver Canucks": "VAN", "San Jose Sharks": "SJS", "Boston Bruins": "BOS",
            "Ottawa Senators": "OTT", "Buffalo Sabres": "BUF"}
    q = {"kind": "total", "team": "", "event_ticker": "KXNHLTOTAL-26DEC14BUFOTT", "ticker": "KXNHLTOTAL-26DEC14BUFOTT-6",
         "market": "Game Total", "line": 5.5}
    row = {"market": "Game Total", "side": "Over", "point": 5.5, "selection": "Over",
           "home": "Ottawa Senators", "away": "Buffalo Sabres"}
    assert kalshi_client._same_game(q, row, abbr)
    other = dict(row, home="Boston Bruins", away="Vancouver Canucks")
    assert not kalshi_client._same_game(q, other, abbr)
    team = {"kind": "team", "team": "Vancouver", "event_ticker": "KXNHLTEAMTOTAL-26DEC14VANSJ",
            "ticker": "KXNHLTEAMTOTAL-26DEC14VANSJ-VAN6", "market": "Team Total", "line": 5.5}
    van = {"market": "Team Total", "side": "Over", "point": 5.5, "selection": "Vancouver Canucks",
           "home": "San Jose Sharks", "away": "Vancouver Canucks"}
    assert kalshi_client._same_game(team, van, abbr)


def test_nhl_team_total_not_in_a_combo():
    legs = [
        {"sport": "NHL", "market": "Team Total", "event_id": "a"},
        {"sport": "NHL", "market": "Moneyline", "event_id": "b"},
    ]
    assert not kalshi_client.combo_allows(legs)
    assert kalshi_client.combo_allows(legs[:1])
    assert kalshi_client.combo_allows([
        {"sport": "NBA", "market": "Team Total"}, {"sport": "NBA", "market": "Moneyline"}])


def test_justin_gates_are_hard():
    p = profiles.get("justin")
    base = {
        "sport": "NBA", "market": "Points", "side": "Over", "point": 22.5, "price": -110,
        "p_cal": 0.74, "selection": "Jayson Tatum",
        "kalshi": {"ticker": "KXNBAPTS-TEST", "action": "YES", "ask": 0.55, "ask_cents": 55,
                   "depth": 400, "thin": False, "implied": pricing.cost_per_contract(0.55), "ev": 10},
        "_l5": (0.80, 4, 5), "_l10": (0.70, 7, 10), "_season": (0.62, 20, 32),
        "_h2h": (0.67, 2, 3), "_def_rank": 18, "_just_back": False, "_mates": [], "_goalies": None,
    }
    checks = {c["key"]: c for c in gates.evaluate(dict(base), p)}
    assert checks["floor"]["status"] == "pass"
    assert checks["kalshi"]["status"] == "pass"
    assert checks["l5"]["status"] == "pass" and checks["l10"]["status"] == "pass"
    assert checks["h2h"]["status"] == "pass"
    low = dict(base, p_cal=0.66)
    assert {c["key"]: c["status"] for c in gates.evaluate(low, p)}["floor"] == "fail"
    # 1 hit in 3 is 33%, which cleared the old 34% bar and does not clear 55%.
    soft = dict(base, _h2h=(1 / 3, 1, 3))
    h2h = {c["key"]: c for c in gates.evaluate(soft, p)}["h2h"]
    assert h2h["status"] == "fail" and "55%" in h2h["detail"]
    # Two meetings is enough to judge; one is not, and it does not block.
    one = dict(base, _h2h=(1.0, 1, 1))
    lone = {c["key"]: c for c in gates.evaluate(one, p)}["h2h"]
    assert lone["status"] == "na" and lone["blocks"] is False
    tough = dict(base, _def_rank=4)
    assert {c["key"]: c["status"] for c in gates.evaluate(tough, p)}["defense"] == "fail"
    baby = dict(base, point=0.5)
    assert {c["key"]: c["status"] for c in gates.evaluate(baby, p)}["baby"] == "fail"
    threes = dict(base, market="3PM")
    assert {c["key"]: c["status"] for c in gates.evaluate(threes, p)}["no_threes"] == "fail"
    back = dict(base, _just_back=True, _jb_detail="Missed 5 team games, 0 played since")
    assert {c["key"]: c["status"] for c in gates.evaluate(back, p)}["return"] == "fail"
    star = dict(base, _mates=[{"name": "Jaylen Brown", "rate": None, "n": 0, "star": True}])
    assert {c["key"]: c["status"] for c in gates.evaluate(star, p)}["mates"] == "fail"
    nhl = dict(base, sport="NHL", market="Points")
    assert {c["key"]: c["status"] for c in gates.evaluate(nhl, p)}["nhl_props"] == "fail"
    ml = dict(base, sport="NHL", market="Moneyline", side="Boston Bruins", point=None, _goalies=False)
    g = {c["key"]: c for c in gates.evaluate(ml, p)}["goalies"]
    assert g["status"] == "pending"
    # A price the model does not clear.
    short = dict(base, kalshi=dict(base["kalshi"], ask=0.80, ask_cents=80,
                                   implied=pricing.cost_per_contract(0.80)))
    assert {c["key"]: c["status"] for c in gates.evaluate(short, p)}["kalshi"] == "fail"
    # L5 has to be strong versus the live line, not merely above 34%.
    cold = dict(base, _l5=(0.40, 2, 5))
    assert {c["key"]: c["status"] for c in gates.evaluate(cold, p)}["l5"] == "fail"


def test_slip_flags_same_player_and_same_game():
    legs = [
        {"event_id": "g1", "selection": "A", "market": "Points", "game": "BOS @ NYK", "sport": "NBA"},
        {"event_id": "g1", "selection": "A", "market": "Assists", "game": "BOS @ NYK", "sport": "NBA"},
        {"event_id": "g1", "selection": "B", "market": "Points", "game": "BOS @ NYK", "sport": "NBA"},
    ]
    kinds = {f["kind"] for f in gates.slip_flags(legs)}
    assert "same_player" in kinds and "same_game" in kinds


def test_shootout_goal_counts_for_every_full_game_market():
    # ESPN shows 4-3 after a shootout. The three periods were 3-3. regulation_score still
    # gives the no-shootout count for the record; settlement uses the final score.
    home = [{"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]
    away = [{"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]
    assert grading.regulation_score(4, home) == 3
    assert grading.regulation_score(3, away) == 3
    # A shootout period stuck on the end is ignored, and the moneyline still uses the displayed score.
    with_so = home + [{"period": 5, "value": 1}]
    assert grading.regulation_score(4, with_so) == 3
    assert grading.counting_score(4, home, "NHL", "Moneyline") == 4
    assert grading.counting_score(4, home, "NHL", "Game Total") == 4
    assert grading.counting_score(4, home, "NHL", "Team Total") == 4 == grading.counting_score(4, home, "NHL", "Spread")
    assert grading.counting_score(112, [], "NBA", "Game Total") == 112


def test_grade_one_shootout_and_dnp():
    comp = {"competitors": [
        {"team": {"displayName": "Boston Bruins"}, "score": "4", "linescores": [
            {"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]},
        {"team": {"displayName": "New York Rangers"}, "score": "3", "linescores": [
            {"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]},
    ]}
    e = {"id": "eh"}
    total = {"market": "Game Total", "selection": "Over", "side": "Over", "point": 6.5, "sport": "NHL"}
    res, actual = core.grade_one(total, "hockey/nhl", e, comp, {})
    assert res == "win" and actual == 7           # the displayed 4-3: books count the shootout winner's goal
    ml = {"market": "Moneyline", "selection": "Boston Bruins", "side": "Boston Bruins", "point": None, "sport": "NHL"}
    res, _ = core.grade_one(ml, "hockey/nhl", e, comp, {})
    assert res == "win"                           # the shootout winner still wins the moneyline
    tt = {"market": "Team Total", "selection": "Boston Bruins", "side": "Over", "point": 3.5, "sport": "NHL"}
    res, actual = core.grade_one(tt, "hockey/nhl", e, comp, {})
    assert res == "win" and actual == 4           # Kalshi team totals credit the shootout winner too
    pl = {"market": "Spread", "selection": "New York Rangers", "side": "New York Rangers", "point": 1.5, "sport": "NHL"}
    res, actual = core.grade_one(pl, "hockey/nhl", e, comp, {})
    assert res == "win" and actual == -1          # lost by the shootout goal, covers +1.5
    boxes = {"e1": {core.pkey("Yves Missi"): {"points": "0", "minutes": "0:00"}}}
    prop = {"market": "Points", "selection": "Yves Missi", "side": "Over", "point": 6.5, "sport": "NBA"}
    res, actual = core.grade_one(prop, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res == "void" and actual is None
    played = {"e1": {core.pkey("Jalen Brunson"): {"points": "31", "minutes": "34:12"}}}
    prop = {"market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5, "sport": "NBA"}
    res, actual = core.grade_one(prop, "basketball/nba", {"id": "e1"}, {"competitors": []}, played)
    assert res == "win" and actual == 31
    assert grading.player_played({"didNotPlay": True}, {"points": "0"}) is False
    assert grading.player_played({}, {"minutes": "28:00", "points": "12"}) is True


def test_calibration_shrinks_small_samples_and_zero_sample():
    learn.STATE["models"] = {}; learn.STATE["sport_models"] = {}; learn.STATE["global_model"] = None
    # Zero graded bets: 20% model / 80% pure market anchor.
    assert abs(learn.calibrated(0.70, 0.52, "NBA", "Points") - (0.2 * 0.70 + 0.8 * 0.52)) < 1e-9
    rows = [{"sport": "NBA", "market": "Points", "model_prob": 0.8, "market_prob": 0.55,
             "result": "win" if i < 3 else "loss"} for i in range(12)]
    learn.fit(rows)
    # 12 is under the Platt minimum, so this bucket only shrinks toward the market.
    spec = learn.STATE["models"][("NBA", "Points")]
    assert spec["kind"] == "shrink" and spec["n"] == 12
    blended = learn.calibrated(0.80, 0.55, "NBA", "Points")
    assert 0.55 < blended < 0.80
    # Platt once the bucket is big enough, and it stays a probability.
    more = [{"sport": "NHL", "market": "Goals", "model_prob": 0.3 + (i % 5) * 0.1,
             "result": "win" if (i % 5) >= 3 else "loss"} for i in range(20)]
    learn.fit(rows + more)
    assert learn.STATE["models"][("NHL", "Goals")]["kind"] == "platt"
    p = learn.calibrated(0.62, 0.50, "NHL", "Goals")
    assert 0.01 <= p <= 0.99
    # Isotonic on a clean step: low predictions miss, high ones hit.
    iso_rows = [{"sport": "NFL", "market": "Pass Yds", "model_prob": 0.3, "result": "loss"} for _ in range(100)]
    iso_rows += [{"sport": "NFL", "market": "Pass Yds", "model_prob": 0.7, "result": "win"} for _ in range(100)]
    learn.fit(iso_rows)
    assert learn.STATE["models"][("NFL", "Pass Yds")]["kind"] == "isotonic"
    lo, hi = learn.calibrated(0.3, None, "NFL", "Pass Yds"), learn.calibrated(0.7, None, "NFL", "Pass Yds")
    assert lo < hi and 0.0 < lo and hi < 1.0   # a clean step is still not a certainty
    # 40 bets is Platt now, not isotonic.
    learn.fit(iso_rows[:20] + iso_rows[100:120])
    assert learn.STATE["models"][("NFL", "Pass Yds")]["kind"] == "platt"
    # The model's share stays at 20% however many bets are graded; only a
    # held-out slice (market_w) moves it.
    assert abs(learn._shrink(0.9, 0.5, 300) - (0.2 * 0.9 + 0.8 * 0.5)) < 1e-9
    assert abs(learn._shrink(0.9, 0.5, 0) - learn._shrink(0.9, 0.5, 5000)) < 1e-12
    assert abs(learn._shrink(0.9, 0.5, 300, market_w=1.0) - 0.5) < 1e-12
    assert abs(learn._shrink(0.9, 0.5, 300, market_w=0.0) - 0.9) < 1e-12
    # ...and when the record shows the market was right, the held-out slice hands it the blend.
    big = [{"sport": "NBA", "market": "Rebounds", "model_prob": 0.9, "market_prob": 0.5,
            "result": "win" if i % 2 else "loss"} for i in range(300)]
    learn.fit(big)
    assert learn.STATE["models"][("NBA", "Rebounds")].get("market_w") == 1.0
    assert abs(learn.calibrated(0.9, 0.5, "NBA", "Rebounds") - 0.5) < 1e-9
    learn.STATE["models"] = {}; learn.STATE["sport_models"] = {}; learn.STATE["global_model"] = None


def test_walk_forward_refuses_a_small_or_in_sample_only_win():
    base = {"l5": 0.5, "l10": 0.5}
    tiny = [{"model_checks": {"l5": 0.8}, "result": "win"} for _ in range(10)]
    w, report = learn.walk_forward(tiny, base, min_train=80)
    assert w is None and report["adopted"] is False
    # Training slice: l5 above 0.5 always hits. Holdout: it always misses. Don't adopt.
    train = [{"model_checks": {"l5": 0.8, "l10": 0.5}, "result": "win"} for _ in range(90)]
    hold = [{"model_checks": {"l5": 0.8, "l10": 0.5}, "result": "loss"} for _ in range(40)]
    w, report = learn.walk_forward(train + hold, base, min_train=80)
    assert w is None and report["adopted"] is False
    assert report["holdout_brier"] >= report["base_brier"] - 1e-9


def test_kelly_uses_fees_depth_and_groups():
    units = learn.quarter_kelly_units(0.60, 0.50)
    # Cost is 0.52, not the raw 0.50, so the stake is smaller than a no-fee 50¢ contract.
    no_fee_odds = 1 / 0.50
    fee_odds = 1 / pricing.cost_per_contract(0.50)
    assert fee_odds < no_fee_odds
    assert units > 0
    # Two same-game legs share one budget: the sum cannot exceed the larger leg's own Kelly.
    prof = profiles.get("justin")
    a = {"event_id": "g", "verdict": "PLAY", "p_cal": 0.70, "kalshi": {"ask": 0.50, "depth": 5000},
         "profile_checks": []}
    b = {"event_id": "g", "verdict": "PLAY", "p_cal": 0.66, "kalshi": {"ask": 0.50, "depth": 5000},
         "profile_checks": []}
    learn.size_rows([a, b], prof)
    assert a["units"] + b["units"] <= max(a["_raw_u"], b["_raw_u"]) + 0.01
    assert a["units"] + b["units"] <= prof["game_cap"]
    thin = {"event_id": "h", "verdict": "PLAY", "p_cal": 0.80,
            "kalshi": {"ask": 0.40, "depth": 1}, "profile_checks": []}
    learn.size_rows([thin], prof)
    assert thin["units"] == 0 or thin["verdict"] == "NO"


def test_clv_is_close_minus_paid():
    assert learn.clv_cents(40, 48) == 8
    assert learn.clv_cents(55, 50) == -5
    s = learn.clv_summary([(40, 48), (55, 50)])
    assert s["n"] == 2 and s["beat"] == 0.5


def test_csv_import_and_roi():
    text = (
        "date,league,game,player,prop,side,line,odds,book,best_bet,result,actual_stat\n"
        "2026-11-30,NBA,BOS @ NYK,Jayson Tatum,Points,Over,27.5,-110,Kalshi,yes,win,31\n"
        "2026-11-30,NBA,BOS @ NYK,Jalen Brunson,Parlay15: Assists,Under,6.5,+100,FanDuel,no,loss,8\n"
        "2026-11-30,NHL,BOS @ NYR,Goalie,Saves,Over,28.5,-120,DK,no,void,DNP/void\n"
        "2026-11-30,NHL,BOS @ NYR,David Pastrnak,Points (G+A),Over,1.5,-130,Kalshi,yes,hit,2\n"
    )
    rows = learn.parse_picks_csv(text)
    assert len(rows) == 4
    assert rows[1]["market"] == "Assists" and rows[1]["result"] == "loss"
    assert rows[2]["result"] == "void"
    assert rows[3]["market"] == "Points" and rows[3]["result"] == "win"
    table = {(r["sport"], r["market"]): r for r in learn.roi_table(rows)}
    assert table[("All", "All")]["bets"] == 3          # void left out
    assert table[("NBA", "Points")]["wins"] == 1
    assert table[("NHL", "Points")]["hit"] == 1


def test_blend_line_names_the_prior_until_a_bucket_qualifies():
    learn.LAST_BLEND = {"ran": False, "adopted": [], "waiting": [], "kept": []}
    assert "0.80" in learn.blend_line()
    learn.LAST_BLEND = {"ran": True, "adopted": [("NBA", "Points", 0.6, 120)], "waiting": [("NHL", "Goals")],
                        "kept": []}
    line = learn.blend_line()
    assert "0.60" in line and "NBA Points" in line and "under 80" in line
    learn.LAST_BLEND = {"ran": False, "adopted": [], "waiting": [], "kept": []}


def test_a_failed_check_is_not_a_play_and_kalshi_price_is_in_cents():
    import ui_panels
    failed = {"verdict": "PLAY", "lean": "Solid play", "conviction": 7,
              "profile_checks": [{"status": "fail", "label": "Defense", "blocks": True}]}
    assert ui_panels.effective_verdict(failed) == "NO"
    pending = {"verdict": "PLAY", "profile_checks": [{"status": "pending", "blocks": True}]}
    assert ui_panels.effective_verdict(pending) == "PENDING"
    clear = {"verdict": "PLAY", "profile_checks": [{"status": "pass", "blocks": True}]}
    assert ui_panels.effective_verdict(clear) == "PLAY"
    line = ui_panels.price_line({"kalshi": {"action": "YES", "ask_cents": 42}, "best odds": "-115", "book": "Kalshi"})
    # Kalshi price lives in the .kx box only (pass 50 slice C): the price
    # line above it stays empty so the ask is not printed twice.
    assert line == ""
    book = ui_panels.price_line({"best odds": "-110", "book": "DraftKings"})
    assert "-110" in book and "DraftKings" in book


def test_demo_board_stays_off_until_asked():
    import demo_board
    assert demo_board.enabled({}, {}) is False
    assert demo_board.enabled({"DEMO": ""}, {}) is False
    assert demo_board.enabled({"DEMO": "1"}, {}) is True
    assert demo_board.enabled({}, {"demo": "1"}) is True
    assert demo_board.enabled({"DEMO": "no"}, {"demo": "0"}) is False
    assert demo_board.board_mode({}, {"demo": "empty"}) == "empty"
    assert demo_board.board_mode({"DEMO": "1"}, {"demo": "empty"}) == "empty"
    assert demo_board.enabled({}, {"demo": "empty"}) is False
    rows = demo_board.sample_rows()
    assert rows[0]["kalshi"]["action"] == "YES" and rows[0]["kalshi"]["thin"]
    assert rows[1]["kalshi"]["action"] == "NO"
    assert any(c.get("status") == "fail" for c in rows[1]["profile_checks"])
    labels, predicted, actual = demo_board.calibration()
    assert len(labels) == len(predicted) == len(actual)




def test_count_stats_are_wider_than_poisson_and_pushes_dont_count():
    import model
    vals = [8, 6, 10, 7, 9, 8, 5, 11, 8, 7]
    # NBA rebounds use the negative binomial: a line well above his average is a bit likelier
    # than a Poisson says, and the same line well below is a bit less likely to clear.
    p_nb, mu = model.model_prob(vals, 12.5, "Over", "Rebounds", sport="NBA")
    p_po, _ = model.model_prob(vals, 12.5, "Over", "Rebounds", sport="NHL")
    assert p_nb > p_po
    # A whole-number line: over and under sum to 1 once the push is taken out.
    o, _ = model.model_prob(vals, 8, "Over", "Rebounds", sport="NBA")
    u, _ = model.model_prob(vals, 8, "Under", "Rebounds", sport="NBA")
    assert abs(o + u - 1) < 1e-9
    # ...and the push is not an Over win: Over 8 is close to Over 8.5, not to Over 7.5.
    o85, _ = model.model_prob(vals, 8.5, "Over", "Rebounds", sport="NBA")
    o75, _ = model.model_prob(vals, 7.5, "Over", "Rebounds", sport="NBA")
    assert o85 < o < o75 and abs(o - o85) < abs(o - o75)
    assert model.hit_rate([8, 9, 7], 8, "Over") == 0.5
    assert abs(model.nb_cdf(50, 8.0, 0.1) - 1) < 1e-6 and model.nb_cdf(3, 8.0, 0) == model.poisson_cdf(3, 8.0)


def test_place_bet_saves_the_parlay_as_a_graded_ticket():
    rows = [{"sport": "NBA", "event_id": "e1", "home": "BOS", "away": "NYK", "commence": "2026-12-15T00:30:00Z",
             "game": "NYK @ BOS", "market": "Points", "selection": "Jalen Brunson", "side": "Over", "point": 25.5,
             "prob": 58.0, "price": -115, "book": "FanDuel", "ev": 2.0, "pick": "Over 25.5"},
            {"sport": "NBA", "event_id": "ud-9", "game": "LAL @ DEN", "market": "Rebounds",
             "selection": "Nikola Jokic", "side": "Over", "point": 12.5, "prob": 61.0, "pick": "Higher 12.5"}]
    calls = []

    def fake_sb(method, table, **kw):
        calls.append((method, table, kw.get("json")))
        if table == "props_tickets" and kw.get("json") and kw["json"][0]["source"] == "parlay":
            raise RuntimeError('400 new row violates check constraint "props_tickets_source_check" (23514)')
        return None
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        err = core.save_ticket(rows, price=264, stake=10, book="FanDuel", source="parlay")
    finally:
        core.sb, core.SB_ON = old
    picks = [c for c in calls if c[1] == "props_picks" and c[0] == "POST"]  # GET = existence lookup
    # POSTs only: save_ticket also GETs recent tickets for its
    # duplicate-save window, which is not a save.
    tix = [c for c in calls if c[1] == "props_tickets" and c[0] == "POST"]
    # The board leg is saved as a pick, so it's graded and feeds the learning; the Underdog leg can't be.
    assert len(picks) == 1 and len(picks[0][2]) == 1 and picks[0][2][0]["selection"] == "Jalen Brunson"
    assert err and err.startswith("1 leg")
    # An older table that only allows slip sources still gets the bet, saved as typed.
    assert [t[2][0]["source"] for t in tix] == ["parlay", "text"]
    t = tix[-1][2][0]
    assert t["price"] == 264 and t["stake"] == 10.0 and len(t["legs"]) == 2
    assert t["legs"][0]["pick_key"] and t["legs"][1]["pick_key"] is None


def test_remember_me_token_is_signed_and_expires():
    import ui_auth
    key, other = b"k" * 32, b"j" * 32
    now = 1_800_000_000
    tok = ui_auth.make_token(key, now)
    exp, sig = tok.split(".")
    assert int(exp) == now + ui_auth.REMEMBER_DAYS * 86400 and len(sig) == 64
    assert ui_auth.token_ok(tok, key, now + 3600)
    assert not ui_auth.token_ok(tok, other, now)                        # another key (new passcode or signed out everywhere)
    assert not ui_auth.token_ok(tok, key, int(exp) + 1)                 # expired
    assert not ui_auth.token_ok(f"{int(exp) + 86400 * 400}.{sig}", key, now)   # expiry edited
    assert not ui_auth.token_ok("", key, now) and not ui_auth.token_ok(tok, None, now)
    assert "1234" not in tok


def test_book_weights_are_paired_shrunk_and_checked_on_newer_bets():
    import random
    rnd = random.Random(4)
    rows = []
    for _ in range(1200):
        true = rnd.uniform(0.3, 0.7)
        y = "win" if rnd.random() < true else "loss"
        noisy = lambda s: min(0.97, max(0.03, true + rnd.gauss(0, s)))
        rows.append({"result": y, "book_probs": {"sharp": noisy(0.01), "a": noisy(0.12), "b": noisy(0.12),
                                                 "c": noisy(0.12), "kalshi_ask_cents": 55}})
    w, info = learn.book_weights(rows)
    assert info["adopted"] and w["sharp"] > 1.1 and all(w[b] < 1 for b in "abc")
    assert "kalshi_ask_cents" not in w
    # Books that are equally good get no weights at all.
    same = [{"result": r["result"], "book_probs": {b: r["book_probs"]["a"] for b in "abc"}} for r in rows]
    w2, info2 = learn.book_weights(same)
    assert w2 == {} and not info2["adopted"]
    # Too few shared bets: nothing moves.
    assert learn.book_weights(rows[:120])[0] == {}


def test_model_mix_is_per_sport_and_only_where_held_out_bets_agree():
    import random
    rnd = random.Random(7)
    rows = []
    for i in range(900):
        true = rnd.uniform(0.35, 0.65)
        y = "win" if rnd.random() < true else "loss"
        mkt = min(0.95, max(0.05, true + rnd.gauss(0, 0.08)))
        rows.append({"sport": "NHL", "prob": mkt, "model_prob": true, "result": y, "book_probs": {}})  # model sharper
        rows.append({"sport": "NBA", "prob": true, "model_prob": min(0.95, max(0.05, true + rnd.gauss(0, 0.15))),
                     "result": y, "book_probs": {}})  # model only adds noise
    saved = (core._graded_picks, core.learn_mod.fit, core._fit_market_blend, core.learn_mod.walk_forward,
             core.load_user_weights)
    core._graded_picks = lambda: list(reversed(rows))
    core.learn_mod.fit = lambda rows: None
    core._fit_market_blend = lambda rows, close=None: None
    core.learn_mod.walk_forward = lambda rows, base: ({}, {})
    core.load_user_weights = lambda: None
    try:
        core.learn(force=True)  # memoized otherwise; mocked data must refit
        mix = dict(core.BLEND_W)
    finally:
        (core._graded_picks, core.learn_mod.fit, core._fit_market_blend, core.learn_mod.walk_forward,
         core.load_user_weights) = saved
        core.BLEND_W.clear()
    assert mix.get("NHL", 0) >= 0.3 and "NBA" not in mix


def test_picks_save_the_sim_and_market_chance_and_older_tables_still_work():
    import requests
    calls = []

    def fake_sb(method, table, **kw):
        if method == "GET":
            return []  # no saved pick yet
        calls.append(kw["json"])
        if len(calls) == 1:
            resp = requests.Response()
            resp.status_code = 400
            raise requests.HTTPError("400 Client Error", response=resp)
    row = {"sport": "NHL", "event_id": "e1", "game": "TOR @ BOS", "home": "BOS", "away": "TOR",
           "commence": "2026-12-15T00:30:00Z", "market": "Shots on Goal", "selection": "Auston Matthews",
           "side": "Over", "point": 3.5, "prob": 57.0, "price": -120, "book": "FanDuel", "ev": 1.5,
           "market_prob": 54.0, "sim": {"prob": 59.0, "runs": 20000}}
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        assert core.log_picks([row]) is None
    finally:
        core.sb, core.SB_ON = old
    first, retry = calls[0][0], calls[1][0]
    assert first["market_prob"] == 0.54 and first["sim_prob"] == 0.59 and first["sim_runs"] == 20000
    assert first["board_pulled_at"]  # stamped, so leakage guards can see it
    # Partial-schema retry drops sim cols but NULLS the canonical mirrors,
    # so readers cannot keep a stale p_cal beside the new prob.
    assert "sim_prob" not in retry and retry["p_cal"] is None and retry["prob"] == 0.57
    assert retry["board_pulled_at"] == first["board_pulled_at"]


def test_nhl_and_nfl_counts_use_their_own_wider_curves():
    import model
    assert model.nb_phi("Shots on Goal", "NHL") == 1 / 10 and model.nb_phi("Receptions", "NFL") == 1 / 15
    assert model.nb_phi("Assists", "NHL") == 1 / 1.5 and model.nb_phi("Assists", "NBA") == 1 / 11.6
    assert model.nb_phi("Pass TDs", "NFL") == 0.0 and model.nb_phi("Shots on Goal", "MLB") == 0.0
    # NHL points are a small count, not a smooth stat: no normal curve with a 1-point floor.
    assert model.is_continuous("Points", "NBA") and not model.is_continuous("Points", "NHL")
    vals = [0, 1, 0, 2, 1, 0, 1, 0, 0, 1, 1, 0]
    p_nhl, mu = model.model_prob(vals, 0.5, "Over", "Points", sport="NHL")
    # Its own curve, widened a little because his average comes from twelve games.
    _, _, phi = model.outcome_spread(vals, "Points", "NHL")
    assert phi > 1 / 3
    expect = 1 - model.nb_cdf(0, mu, phi)
    assert abs(p_nhl - expect) < 1e-9 and 0.4 < p_nhl < 0.55




def _fake_event():
    def bk(key, adj):
        t = "2026-12-15T00:10:00Z"
        return {"key": key, "title": key, "last_update": t, "markets": [
            {"key": "h2h", "last_update": t, "outcomes": [
                {"name": "Boston Celtics", "price": -160 + adj}, {"name": "New York Knicks", "price": 135 - adj}]},
            {"key": "totals", "last_update": t, "outcomes": [
                {"name": "Over", "price": -110, "point": 224.5}, {"name": "Under", "price": -110, "point": 224.5}]},
            {"key": "player_points", "last_update": t, "outcomes": [
                {"name": "Over", "description": "Jalen Brunson", "price": -115 + adj, "point": 26.5},
                {"name": "Under", "description": "Jalen Brunson", "price": -105 - adj, "point": 26.5}]},
        ]}
    g = {"id": "ev1", "sport_key": "basketball_nba", "commence_time": "2026-12-15T01:00:00Z",
         "home_team": "Boston Celtics", "away_team": "New York Knicks"}
    ev = {"id": "ev1", "bookmakers": [bk("fanduel", 0), bk("draftkings", 5), bk("pinnacle", -3), bk("betmgm", 2)]}
    return g, ev


def test_a_game_pull_runs_the_checks_without_crashing_on_your_profile():
    # apply_checks keeps a local dict called `gates`; the profile step must still reach the gates module.
    import requests

    def offline(*a, **k):
        raise requests.ConnectionError("offline in tests")

    saved = (core.SB_ON, core.ACTIVE_PROFILE, requests.get, requests.post, requests.Session.request)
    core.SB_ON, core.ACTIVE_PROFILE = False, "justin"
    requests.get = requests.post = offline
    requests.Session.request = offline
    try:
        g, ev = _fake_event()
        gv = core.process_game("NBA", g, ev, "1000", ["player_points"], 60, 55, False, ev)
        assert gv["rows"]
    finally:
        core.SB_ON, core.ACTIVE_PROFILE, requests.get, requests.post, requests.Session.request = saved


def test_app_imports_what_it_uses_for_saved_analyses():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    assert "hashlib." in src
    assert "import hashlib" in [line.strip() for line in src.splitlines()]


def test_a_changed_helper_file_is_reloaded_so_the_engine_never_runs_an_old_copy():
    # Scan games crashed live on learn.book_weights: core.py was new but learn.py was an old copy.
    import importlib
    import tempfile
    import time
    import freshen
    d = tempfile.mkdtemp()
    path = os.path.join(d, "helper_mod_for_test.py")
    with open(path, "w") as f:
        f.write("def old():\n    return 1\n")
    sys.path.insert(0, d)
    try:
        mod = importlib.import_module("helper_mod_for_test")
        assert freshen.freshen(["helper_mod_for_test"])          # first sight: reloaded once
        assert not freshen.freshen(["helper_mod_for_test"])      # unchanged: left alone
        with open(path, "w") as f:
            f.write("def old():\n    return 1\n\ndef book_weights(rows):\n    return {}, {}\n")
        later = time.time() + 5
        os.utime(path, (later, later))
        assert freshen.freshen(["helper_mod_for_test", "not_loaded_at_all"])
        assert mod.book_weights([]) == ({}, {})                  # same module object, new code
    finally:
        sys.path.remove(d)
        sys.modules.pop("helper_mod_for_test", None)


def test_app_refreshes_every_engine_helper_after_an_update():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    core_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core.py")).read()
    import re as _re
    local = {f[:-3] for f in os.listdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) if f.endswith(".py")}
    used = set(_re.findall(r"^import (\w+)", core_src, _re.M)) & local
    start = src.index("freshen.freshen((")
    end = src.index("changed_only=True", start)
    listed = set(_re.findall(r'"([^"]+)"', src[start:end]))
    assert used <= listed | {"logutil"}, used - listed


def test_missing_optional_pick_columns_do_not_show_as_a_failure():
    # A database without market_prob on props_picks answers 400; that read is retried without it
    # and must not light the "data failed" banner.
    import logutil
    import requests

    class R:
        status_code = 400

    calls = []

    def fake_sb(method, table, params=None, **k):
        calls.append(params["select"])
        if "market_prob" in params["select"] and table == "props_picks":
            raise requests.HTTPError("400", response=R())
        if table == "props_picks":
            return [{"pick_key": "a", "sport": "NBA", "result": "win"}]
        return []

    saved = (core.sb, core.SB_ON)
    core.sb, core.SB_ON = fake_sb, True
    before = len(logutil.FAILURES)
    try:
        rows = core.graded_rows("sport,result", optional=("market_prob",))
    finally:
        core.sb, core.SB_ON = saved
    assert rows and rows[0]["pick_key"] == "a"
    assert len(logutil.FAILURES) == before


def test_a_generic_core_failure_names_the_function():
    import logutil

    def list_events():
        logutil.log_fail("core", ValueError("x"))

    list_events()
    assert logutil.FAILURES[-1]["where"] == "core.list_events"


# ---------- accuracy round 3 ----------
def _td_event():
    now = "2026-12-14T18:00:00Z"

    def book(key, outs):
        return {"key": key, "title": key.title(), "last_update": now,
                "markets": [{"key": "player_anytime_td", "last_update": now, "outcomes": outs}]}
    two = lambda who, y, n: [{"name": "Yes", "description": who, "price": y},
                             {"name": "No", "description": who, "price": n}]
    yes = lambda who, y: [{"name": "Yes", "description": who, "price": y}]
    return {"bookmakers": [
        book("betonlineag", two("Al Back", 150, -190) + two("Bo Wide", 120, -150)),
        book("draftkings", yes("Al Back", 130) + yes("Bo Wide", 100) + yes("Cy Slot", 400)),
        book("fanduel", yes("Al Back", 135) + yes("Bo Wide", 105) + yes("Cy Slot", 420)),
        book("betmgm", yes("Al Back", 140) + yes("Bo Wide", 110) + yes("Cy Slot", 450)),
    ]}


def test_yes_only_anytime_td_prices_now_count():
    rows, _ = core.analyze(_td_event(), "NFL", 60)
    td = {r["selection"]: r for r in rows if r["market"] == "Anytime TD" and r["side"] == "Yes"}
    # Before, only the one two-sided book priced these, so no row passed the 3-book minimum.
    assert "Al Back" in td and td["Al Back"]["books"] == 4
    assert td["Al Back"]["one_sided"] == 3
    # Cy Slot has no two-sided book at all; three Yes-only books still price him.
    assert "Cy Slot" in td and td["Cy Slot"]["books"] == 3
    # The markup comes off: fair is below every Yes-only book's implied chance.
    assert td["Cy Slot"]["prob"] / 100 < pricing.implied(450)


def test_a_yes_only_books_markup_is_measured_against_two_sided_books():
    ev = _td_event()
    books = ev["bookmakers"]
    quotes = {}
    for who, (y, n) in {"Al Back": (150, -190), "Bo Wide": (120, -150)}.items():
        p_yes, _ = pricing.devig([y, n])
        quotes[("player_anytime_td", who, "Yes")] = [{"p": p_yes, "w": 1.0}]
    one = [(books[1], "player_anytime_td", o["description"], o, 1.0, False)
           for o in books[1]["markets"][0]["outcomes"]]
    out = {q["_key"][1]: q for q in core.one_sided_quotes(one, quotes)}
    ratio = pricing.implied(130) / quotes[("player_anytime_td", "Al Back", "Yes")][0]["p"]
    assert 1.0 < ratio < 1.35
    # Cy Slot uses the book's own measured markup (median of its two shared props), not the default.
    assert abs(out["Cy Slot"]["p"] - pricing.implied(400) / core.ONE_SIDED_HOLD) > 1e-4
    assert out["Cy Slot"]["w"] == core.ONE_SIDED_W


def test_thin_data_pulls_the_model_edge_toward_the_market():
    f = core.thin_factor
    assert f(None) == 1.0 and f(20) == 1.0 and f(40) == 1.0
    assert 0.8 < f(10) < 0.86 and 0.6 < f(5) < 0.66 and f(3) < f(5) < f(10)
    assert f(0) == 0.0


def test_closing_line_blend_learns_sooner_and_is_checked_on_results():
    import random
    rnd = random.Random(3)
    rows = []
    for _ in range(140):
        close = rnd.uniform(0.3, 0.7)
        model = close + rnd.gauss(0, 0.01)      # the model sees where the line goes
        market = close + rnd.gauss(0, 0.06)     # the price at pick time does not
        hit = 1.0 if rnd.random() < close else 0.0
        rows.append((market, model, hit, close))
    w, info = learn.pick_blend_close(rows, prior=1.0, min_n=60)
    assert w is not None and w < 0.5, info
    # Plain win/loss on the same 140 bets is too noisy to decide anything yet.
    w2, _ = learn.pick_blend([r[:3] for r in rows], prior=1.0, min_n=120)
    assert w2 is None
    # A model that is just noise is never adopted.
    noise = [(m, rnd.uniform(0.2, 0.8), h, c) for m, _, h, c in rows]
    assert learn.pick_blend_close(noise, prior=1.0, min_n=60)[0] is None


def test_bivariate_normal_matches_a_simulation():
    import numpy as np
    rng = np.random.default_rng(1)
    z = rng.multivariate_normal([0, 0], [[1, -0.6], [-0.6, 1]], size=400000)
    mc = float(((z[:, 0] < 0.4) & (z[:, 1] < -0.2)).mean())
    assert abs(float(learn.bvn_cdf(0.4, -0.2, -0.6)) - mc) < 0.003


def test_same_game_link_scale_is_learned_from_graded_pairs():
    import numpy as np
    from statistics import NormalDist
    rng = np.random.default_rng(5)
    start_rho, true_scale = 0.75, 0.5
    pairs = []
    for _ in range(1500):
        p1, p2 = rng.uniform(0.3, 0.7, 2)
        z = rng.multivariate_normal([0, 0], [[1, start_rho * true_scale], [start_rho * true_scale, 1]])
        y = float(z[0] < NormalDist().inv_cdf(p1) and z[1] < NormalDist().inv_cdf(p2))
        pairs.append((p1, p2, start_rho, y))
    scale, info = learn.fit_corr_scale(pairs)
    assert scale is not None and 0.25 <= scale <= 0.75, info
    assert learn.fit_corr_scale(pairs[:200])[0] is None  # too few pairs: leave the guess alone


def test_learned_link_scale_changes_parlay_math_but_not_other_kinds():
    a = {"event_id": "g", "market": "Points", "selection": "Al Back", "side": "Over", "point": 20.5, "team": "X"}
    b = {"event_id": "g", "market": "Rebounds", "selection": "Al Back", "side": "Over", "point": 6.5, "team": "X"}
    c = {"event_id": "g", "market": "Points", "selection": "Bo Wide", "side": "Over", "point": 10.5, "team": "Y"}
    base_ab, base_ac = core.leg_corr(a, b), core.leg_corr(a, c)
    assert core.leg_corr_kind(a, b) == (0.35, "player_other")
    try:
        core.CORR_SCALE["player_other"] = 0.5
        assert abs(core.leg_corr(a, b) - base_ab * 0.5) < 1e-9
        assert core.leg_corr(a, c) == base_ac
        core.CORR_SCALE["player_other"] = 10
        assert core.leg_corr(a, b) == 0.95      # never past a valid correlation
    finally:
        core.CORR_SCALE.clear()


def test_line_move_momentum_is_learned_and_capped():
    import random
    rnd = random.Random(9)
    samples = []
    for _ in range(400):
        early = rnd.gauss(0, 0.03)
        samples.append((early, 0.35 * early + rnd.gauss(0, 0.01)))
    lam, info = learn.fit_momentum(samples)
    assert lam is not None and 0.2 < lam <= 0.36, info
    flat = [(rnd.gauss(0, 0.03), rnd.gauss(0, 0.02)) for _ in range(400)]
    assert learn.fit_momentum(flat)[0] is None


def test_line_moves_adds_the_learned_carry_and_saves_the_pure_market():
    saved = core.sb, core.SB_ON
    posted = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return [{"event_id": "e", "market": "Points", "selection": "Al", "side": "Over",
                     "point": 20.5, "fair_prob": 0.50, "taken_at": "2026-01-01T00:00:00Z"}]
        posted.extend(json)
        return None
    core.sb, core.SB_ON = fake_sb, True
    core.MOMENTUM["lambda"] = 0.3
    row = {"sport": "NBA", "event_id": "e", "market": "Points", "selection": "Al", "side": "Over",
           "point": 20.5, "prob": 56.0, "ev": 4.0, "price": -110, "book": "X", "books": 5}
    try:
        core.line_moves([row])
        assert row["move_pp"] == 6.0 and abs(row["move_adj"] - 1.8) < 1e-9
        assert row["prob"] == 57.8 and row["ev"] > 4.0
        assert posted[0]["fair_prob"] == 0.56        # the snapshot keeps the market, not our tweak
        first = dict(row)
        row["prob_market"], row["prob"] = row["prob"], 60.0   # the model blend ran afterwards
        core.line_moves([row])                                 # a refresh must not stack it
        assert row["prob"] == first["prob"] and "prob_market" not in row
        assert posted[-1]["fair_prob"] == 0.56
    finally:
        core.sb, core.SB_ON = saved
        core.MOMENTUM["lambda"] = 0.0


def test_closing_probs_and_momentum_samples_read_the_line_history():
    hist = {("e", "Points", "Al", "Over", 20.5): [0.50, 0.53, 0.55],
            ("e", "Points", "Bo", "Over", 9.5): [0.40]}
    rows = [{"pick_key": "k1", "event_id": "e", "market": "Points", "selection": "Al", "side": "Over", "point": 20.5},
            {"pick_key": "k2", "event_id": "e", "market": "Points", "selection": "Bo", "side": "Over", "point": 9.5}]
    assert core.closing_probs(rows, hist) == {"k1": 0.55}   # one look is not a close
    (x, y), = core.momentum_samples(hist, ["e"])
    assert abs(x - 0.03) < 1e-9 and abs(y - 0.02) < 1e-9


def test_same_game_pairs_skip_alt_lines_and_unknown_team_links():
    rows = [
        {"event_id": "g", "market": "Points", "selection": "Al", "side": "Over", "point": 20.5, "prob": 50, "result": "win"},
        {"event_id": "g", "market": "Points", "selection": "Al", "side": "Over", "point": 22.5, "prob": 40, "result": "loss"},
        {"event_id": "g", "market": "Rebounds", "selection": "Al", "side": "Over", "point": 6.5, "prob": 50, "result": "win"},
        {"event_id": "g", "market": "Assists", "selection": "Bo", "side": "Over", "point": 4.5, "prob": 50, "result": "win"},
    ]
    pairs = core.corr_pairs(rows)
    assert set(pairs) == {"player_other"}               # Bo's link needs his team, so it is skipped
    assert len(pairs["player_other"]) == 2               # Points 20.5 and 22.5 each with Rebounds
    assert (0.5, 0.5, 0.35, 1.0) in pairs["player_other"]


# ---------- round 4: curve shape, per-minute, opponent-adjusted, recency, closing-line scorecard ----------

def _nba_games(n=20, pts=None, mins=None, opp=None):
    out = []
    for i in range(n):
        out.append({"id": str(i), "date": f"2026-11-{(28 - i):02d}T00:00Z", "home": i % 2 == 0,
                    "away": i % 2 == 1, "opp_id": (opp(i) if opp else "9"), "opp": "NYK",
                    "stats": {"points": str(pts(i) if pts else 20 + (i % 5) * 2)},
                    "nums": {"minutes": mins(i) if mins else 32.0}})
    return out


def test_incomplete_gamma_and_lopsided_curve():
    import math
    import model
    for x in (0.3, 1.0, 4.0):
        assert abs(model.gamma_p(1.0, x) - (1 - math.exp(-x))) < 1e-9
    # a = 2: P = 1 - e^-x (1 + x)
    assert abs(model.gamma_p(2.0, 3.0) - (1 - math.exp(-3) * 4)) < 1e-9
    assert abs(model.gamma_p(40.0, 35.0) - 0.2236) < 0.01           # continued-fraction branch side
    # Same average and spread as the bell curve, but the middle sits below the average.
    assert model.skew_cdf(50, 50, 30, 5) > 0.55 > model.normal_cdf(50, 50, 30)
    # Nearly symmetric when the spread is small next to the average.
    assert abs(model.skew_cdf(250, 240, 20, 100) - model.normal_cdf(250, 240, 20)) < 0.01


def test_lopsided_curve_is_a_trial_until_results_back_it():
    import model
    saved_on = set(model.SKEW_ON)
    model.SKEW_ON.clear()      # NFL yards start on the lopsided curve (SKEW_DEFAULT); test from the bell
    try:
        _lopsided_trial(model)
    finally:
        model.SKEW_ON.clear()
        model.SKEW_ON.update(saved_on)


def test_nfl_yards_start_on_the_lopsided_curve():
    import model
    assert {"Rec Yds", "Rush Yds", "Rush+Rec Yds"} <= model.SKEW_DEFAULT
    assert "Pass Yds" not in model.SKEW_DEFAULT


def _lopsided_trial(model):
    vals = [10, 95, 22, 61, 15, 40, 120, 33, 18, 70, 25, 48]
    bell, _ = model.model_prob(vals, 39.5, "Under", "Rec Yds", sport="NFL")
    skew, _ = model.model_prob(vals, 39.5, "Under", "Rec Yds", sport="NFL", shape="skew")
    assert skew > bell                              # long right tail: more unders near the average
    assert model.model_prob(vals, 39.5, "Under", "Rec Yds", sport="NFL", shape="normal")[0] == bell
    # Counts and NHL points never get it.
    assert not model.skew_market("Points", "NHL") and not model.skew_market("Receptions", "NFL")
    games = [{"id": str(i), "date": f"2026-11-{(28 - i):02d}T00:00Z", "home": True, "away": False,
              "opp_id": "9", "opp": "BUF", "stats": {"receivingYards": str(v)}, "nums": {}}
             for i, v in enumerate(vals)]
    saved = model.value
    model.value = lambda market, st: float(st["receivingYards"]) if "receivingYards" in st else None
    try:
        off = model.evaluate("NFL", "1", "WR One", "WR", "Rec Yds", 39.5, "Under", games=games)
        model.SKEW_ON.add("Rec Yds")
        on = model.evaluate("NFL", "1", "WR One", "WR", "Rec Yds", 39.5, "Under", games=games)
    finally:
        model.SKEW_ON.clear()
        model.value = saved
    keys_off = {c["key"]: c for c in off["checks"]}
    keys_on = {c["key"]: c for c in on["checks"]}
    assert "skew_trial" in keys_off and keys_off["skew_trial"]["trial"]
    # Evaluate uses calendar recency weights, so compare to weighted model_prob.
    w = model.date_weights([g["date"] for g in games], model.RECENCY_HALF_LIFE["nfl"])
    bell_w, _ = model.model_prob(vals, 39.5, "Under", "Rec Yds", sport="NFL", weights=w)
    skew_w, _ = model.model_prob(vals, 39.5, "Under", "Rec Yds", sport="NFL", shape="skew", weights=w)
    assert abs(keys_off["skew_trial"]["prob"] - skew_w) < 1e-9 and abs(keys_off["proj"]["prob"] - bell_w) < 1e-9
    assert "bell" in keys_on and abs(keys_on["proj"]["prob"] - skew_w) < 1e-9
    assert on["prob"] > off["prob"]


def test_per_minute_check_is_saved_but_only_counts_once_turned_on():
    import model
    # Two short nights (injury exit, foul trouble) with low points; his rate is steady.
    mins = lambda i: 12.0 if i in (1, 4) else 34.0
    pts = lambda i: 7 if i in (1, 4) else 21
    games = _nba_games(pts=pts, mins=mins)
    off = model.evaluate("NBA", "1", "P", "F", "Points", 19.5, "Over", games=games)
    c = {x["key"]: x for x in off["checks"]}["permin_trial"]
    assert c["trial"] and c["prob"] > {x["key"]: x for x in off["checks"]}["proj"]["prob"]
    model.TRIAL_ON.add("permin")
    try:
        on = model.evaluate("NBA", "1", "P", "F", "Points", 19.5, "Over", games=games)
    finally:
        model.TRIAL_ON.clear()
    assert "permin" in {x["key"] for x in on["checks"]} and on["prob"] > off["prob"]
    # The minutes what-if replaces it.
    what_if = model.evaluate("NBA", "1", "P", "F", "Points", 19.5, "Over", games=games, minutes=30)
    assert not any(x["key"].startswith("permin") for x in what_if["checks"])


def test_opponent_adjusted_form_discounts_big_games_against_soft_defenses():
    import model
    soft = {"1": 1.25, "2": 1.25, "3": 1.25, "4": 1.25, "5": 1.25, "6": 1.25, "9": 1.0}
    saved = (model.league_allowed, model.defense_factor)
    model.league_allowed = lambda *a: soft
    model.defense_factor = lambda *a: None
    try:
        # His big games all came against soft defenses (opponents 1-6).
        games = _nba_games(pts=lambda i: 30 if i < 6 else 20, opp=lambda i: str(i + 1) if i < 6 else "9")
        out = model.evaluate("NBA", "1", "P", "F", "Points", 22.5, "Over", games=games, opp_id="9")
    finally:
        model.league_allowed, model.defense_factor = saved
    c = {x["key"]: x for x in out["checks"]}
    assert "oppadj_trial" in c and c["oppadj_trial"]["prob"] < c["proj"]["prob"]


def test_league_allowed_pulls_thin_teams_toward_average():
    import model
    saved = (model.league_events, model._game_allowed)
    games = {f"g{i}": {str(2 * i): 10.0, str(2 * i + 1): 10.0} for i in range(6)}
    games["g0"] = {"0": 20.0, "1": 10.0}          # team 0 gave up twice the usual in its one game
    model.league_events = lambda *a: list(games)
    model._game_allowed = lambda path, kind, eid, grp, mk: games[eid]
    try:
        tbl = model.league_allowed.__wrapped__("x", "nba", "G", "Points")
    finally:
        model.league_events, model._game_allowed = saved
    assert 1.0 < tbl["0"] < 1.3 and tbl["0"] < 20 / (130 / 12)   # shrunk: one game is mostly noise
    assert tbl["1"] < 1.0


def test_skew_and_trial_checks_turn_on_only_when_graded_picks_agree():
    import random
    rnd = random.Random(3)
    rows = []
    for _ in range(400):
        true = rnd.uniform(0.3, 0.7)
        y = "win" if rnd.random() < true else "loss"
        noisy = min(0.95, max(0.05, true + rnd.gauss(0, 0.12)))
        rows.append({"market": "Rec Yds", "result": y,
                     "model_checks": {"proj": noisy, "skew_trial": true}})       # lopsided is sharper
        rows.append({"market": "Pass Yds", "result": y,
                     "model_checks": {"proj": true, "skew_trial": noisy}})       # bell is sharper
    on, rep = learn.fit_skew(rows, {"Rec Yds", "Pass Yds"})
    assert on == {"Rec Yds"} and rep["Pass Yds"]["adopted"] is False
    assert learn.fit_skew(rows[:100], {"Rec Yds"})[0] == set()       # too few picks
    # A pick logged with the lopsided curve already on still counts.
    flipped = [{**r, "model_checks": {"proj": r["model_checks"]["skew_trial"], "bell": r["model_checks"]["proj"]}}
               for r in rows if r["market"] == "Rec Yds"]
    assert learn.fit_skew(flipped, {"Rec Yds"})[0] == {"Rec Yds"}

    trows = []
    for _ in range(4000):
        true = rnd.uniform(0.15, 0.85)
        y = "win" if rnd.random() < true else "loss"
        base = min(0.95, max(0.05, true + rnd.gauss(0, 0.08)))
        trows.append({"result": y, "model_prob": base,
                      "model_checks": {"permin_trial": true, "oppadj_trial": min(0.95, max(0.05, rnd.uniform(0.2, 0.8)))}})
    on, rep = learn.fit_trials(trows, ("permin", "oppadj"), 0.12)
    assert on == {"permin"}, rep
    # Logged while on: the base is worked back out, so it still scores as helping.
    share = 0.12
    on_rows = [{**r, "model_prob": (1 - share) * r["model_prob"] + share * r["model_checks"]["permin_trial"],
                "model_checks": {"permin": r["model_checks"]["permin_trial"]}} for r in trows]
    assert learn.fit_trials(on_rows, ("permin",), share)[0] == {"permin"}
    assert learn.fit_trials(trows[:100], ("permin",), share)[0] == set()


def test_recent_bets_count_more_only_when_the_newest_slice_agrees():
    import random
    rnd = random.Random(5)
    t0 = 1.75e9
    rows = []
    for i in range(700):
        p = rnd.uniform(0.3, 0.7)
        # Older bets: the model ran 15 points cold. The last ~200 days: it is honest.
        true = min(0.95, p + 0.15) if i < 400 else p
        rows.append({"sport": "NBA", "market": "Points", "model_prob": p,
                     "result": "win" if rnd.random() < true else "loss",
                     "commence_time": __import__("datetime").datetime.fromtimestamp(
                         t0 + i * 86400 * 0.6, __import__("datetime").timezone.utc).isoformat()})
    models = learn.fit(rows)
    spec = models[("NBA", "Points")]
    assert spec.get("half_life") in (90, 180), learn.RECENCY
    # Steady history: equal weights stay.
    steady = [{**r, "result": "win" if rnd.random() < r["model_prob"] else "loss"} for r in rows]
    assert "half_life" not in learn.fit(steady)[("NBA", "Points")]
    learn.STATE["models"] = {}
    # Weighted fitting matches the plain fit when every weight is 1.
    ps = [r["model_prob"] for r in rows[:100]]
    ys = [1.0 if r["result"] == "win" else 0.0 for r in rows[:100]]
    assert learn.fit_platt(ps, ys) == learn.fit_platt(ps, ys, weights=[1.0] * 100)
    assert learn.fit_isotonic(ps, ys)(0.5) == learn.fit_isotonic(ps, ys, [1.0] * 100)(0.5)


def test_closing_line_scorecard_raises_the_bar_only_for_markets_that_keep_losing():
    import random
    rnd = random.Random(11)
    plays = [("NBA", "Points", 0.50 + rnd.gauss(-0.02, 0.01), 0.50) for _ in range(60)]      # 2 pts behind
    plays += [("NBA", "Rebounds", 0.50 + rnd.gauss(0.01, 0.01), 0.50) for _ in range(60)]    # ahead
    plays += [("NHL", "Shots on Goal", 0.48, 0.50) for _ in range(20)]                      # too few
    sc = learn.market_clv(plays)
    assert 3.0 <= sc[("NBA", "Points")]["bump"] <= 5.0
    assert sc[("NBA", "Rebounds")]["bump"] == 0 and sc[("NHL", "Shots on Goal")]["bump"] == 0
    assert core.kalshi_max_cents(0.6, ev_min=6.0) < core.kalshi_max_cents(0.6)

    # Wired through learning: plays (PLAY/HIGH) with a closing line seen twice.
    rows, hist = [], {}
    for i in range(50):
        k = (f"e{i}", "Points", f"P{i}", "Over", 20.5)
        hist[k] = [0.50, 0.48]
        rows.append({"pick_key": f"k{i}", "sport": "NBA", "event_id": f"e{i}", "commence_time": f"2026-11-{i % 28 + 1:02d}T00:00:00Z",
                     "market": "Points", "selection": f"P{i}", "side": "Over", "point": 20.5, "price": -110,
                     "verdict": "PLAY", "result": "loss", "prob": 0.52, "book_probs": {}})
    saved = (core._graded_picks, core._line_history, core.learn_mod.fit, core.learn_mod.walk_forward,
             core.load_user_weights)
    core._graded_picks = lambda: list(reversed(rows))
    core._line_history = lambda events: hist
    core.learn_mod.fit = lambda rows: None
    core.learn_mod.walk_forward = lambda rows, base: ({}, {})
    core.load_user_weights = lambda: None
    try:
        core.learn(force=True)  # memoized otherwise; mocked data must refit
        bump = dict(core.EV_BUMP)
    finally:
        (core._graded_picks, core._line_history, core.learn_mod.fit, core.learn_mod.walk_forward,
         core.load_user_weights) = saved
        core.EV_BUMP.clear()
        core.MARKET_CLV.clear()
    # -110 implies 52.4%; the close was 48%: about 4.4 points behind on every play.
    assert bump == {("NBA", "Points"): 5.0}


def test_opening_lines_save_rows_that_never_went_through_line_moves():
    # Rows from analyze() have no saved market number yet (line_moves adds it). Saving the
    # opener used to stop with a KeyError on every game.
    posted = []
    saved = (core.sb, core.SB_ON, core.hist_get, core.regions_for)

    def fake_sb(method, table, params=None, json=None, prefer=None):
        posted.extend(json or [])
    core.sb, core.SB_ON = fake_sb, True
    core.hist_get = lambda path, **kw: ({"data": _td_event(), "timestamp": "2026-12-14T12:00:00Z"}, "500", "10")
    core.regions_for = lambda sharp, exchanges: "us"
    try:
        res = core.opening_lines("NFL", {"id": "ev1", "commence_time": "2026-12-14T18:00:00Z"},
                                 ["player_anytime_td"], False, False)
    finally:
        core.sb, core.SB_ON, core.hist_get, core.regions_for = saved
    assert res["rows"] > 0 and posted
    assert all(0 < p["fair_prob"] < 1 and p["event_id"] == "ev1" for p in posted)
    # A row that did go through line_moves still saves the pure market, not the adjusted one.
    core.sb, core.SB_ON = fake_sb, True
    try:
        posted.clear()
        core.save_snapshots([{"sport": "NBA", "event_id": "e", "market": "Points", "selection": "Al",
                              "side": "Over", "point": 20.5, "prob": 58.0, "_mkt0": 55.0, "price": -110,
                              "book": "X", "books": 5}], "2026-12-14T12:00:00Z")
    finally:
        core.sb, core.SB_ON = saved[0], saved[1]
    assert posted[0]["fair_prob"] == 0.55


def _fake_capped_table(rows):
    """A stand-in for Supabase: at most 1000 rows a request, whatever limit is asked for."""
    calls = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        calls.append(dict(params or {}))
        off = int((params or {}).get("offset", 0))
        lim = min(1000, int((params or {}).get("limit", 1000)))
        ordered = rows
        if "taken_at.desc" in (params or {}).get("order", ""):
            ordered = sorted(rows, key=lambda r: r.get("taken_at", ""), reverse=True)
        elif "taken_at.asc" in (params or {}).get("order", ""):
            ordered = sorted(rows, key=lambda r: r.get("taken_at", ""))
        return ordered[off:off + lim]
    return fake_sb, calls


def test_reads_page_past_supabase_1000_row_cap():
    rows = [{"i": i} for i in range(2500)]
    fake, calls = _fake_capped_table(rows)
    saved = core.sb
    core.sb = fake
    try:
        got = core._paged("props_snapshots", {"select": "*"}, cap=50000)
    finally:
        core.sb = saved
    assert len(got) == 2500 and len(calls) == 3

    def boom(*a, **k):
        raise RuntimeError("down")
    core.sb = boom
    try:
        try:
            core._paged("props_bets", {"select": "*"}, strict=True)
            raise AssertionError("strict read should raise")
        except RuntimeError:
            pass
    finally:
        core.sb = saved


def test_closing_line_uses_the_last_snapshot_even_past_1000_rows():
    # 1500 looks at one line: the close is the 1500th. One capped read used to stop at 1000.
    snaps = [{"event_id": "e1", "market": "Points", "selection": "Al", "side": "Over", "point": 20.5,
              "fair_prob": 0.50 if i < 1499 else 0.60, "taken_at": f"2026-12-14T{10 + i // 600:02d}:{(i // 10) % 60:02d}:{i % 10:02d}Z"}
             for i in range(1500)]
    fake, _ = _fake_capped_table(snaps)
    saved = core.sb
    core.sb = fake
    core._SNAP_MEMO.clear()  # another test may have left event e1's snapshots memoized
    try:
        res = core.closing_line_value([{"event_id": "e1", "market": "Points", "selection": "Al", "side": "Over",
                                        "point": 20.5, "price": -110, "commence_time": "2026-12-14T13:30:00Z"}])  # last look within 90m = a close
    finally:
        core.sb = saved
    # -110 implies 52.4%; a 60% close is about +7.6 points.
    assert res and abs(res["avg"] - (60 - 100 * 110 / 210)) < 0.01


def test_learn_summary_reads_an_empty_report():
    saved = {k: dict(v) for k, v in core.LEARN_REPORT.items()}
    try:
        for v in core.LEARN_REPORT.values():
            v.clear()
        lines = core.learn_summary()
        assert lines and all(isinstance(a, str) and isinstance(b, str) for a, b in lines)
        core.LEARN_REPORT["trials"]["permin"] = {"adopted": True, "n": 400}
        core.LEARN_REPORT["clv"]["NBA Points"] = {"n": 60, "clv": -1.4, "se": 0.5, "bump": 2.8}
        text = " ".join(b for _, b in core.learn_summary())
        assert "Per-minute rate" in text and "2.8 more EV points" in text
    finally:
        for k, v in saved.items():
            core.LEARN_REPORT[k].clear()
            core.LEARN_REPORT[k].update(v)


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
