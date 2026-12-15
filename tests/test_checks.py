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


def test_shootout_goal_does_not_count_for_totals():
    # ESPN shows 4-3 after a shootout. The three periods were 3-3.
    home = [{"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]
    away = [{"period": 1, "value": 1}, {"period": 2, "value": 1}, {"period": 3, "value": 1}]
    assert grading.regulation_score(4, home) == 3
    assert grading.regulation_score(3, away) == 3
    # A shootout period stuck on the end is ignored, and the moneyline still uses the displayed score.
    with_so = home + [{"period": 5, "value": 1}]
    assert grading.regulation_score(4, with_so) == 3
    assert grading.counting_score(4, home, "NHL", "Moneyline") == 4
    assert grading.counting_score(4, home, "NHL", "Game Total") == 3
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
    assert res == "loss" and actual == 6          # 3+3, not the displayed 4+3
    ml = {"market": "Moneyline", "selection": "Boston Bruins", "side": "Boston Bruins", "point": None, "sport": "NHL"}
    res, _ = core.grade_one(ml, "hockey/nhl", e, comp, {})
    assert res == "win"                           # the shootout winner still wins the moneyline
    tt = {"market": "Team Total", "selection": "Boston Bruins", "side": "Over", "point": 3.5, "sport": "NHL"}
    res, actual = core.grade_one(tt, "hockey/nhl", e, comp, {})
    assert res == "loss" and actual == 3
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


def test_calibration_shrinks_small_samples_and_leaves_zero_alone():
    learn.STATE["models"] = {}
    assert learn.calibrated(0.70, 0.52, "NBA", "Points") == 0.70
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
    # The model never gets more than half the market blend from sample size alone...
    assert abs(learn._shrink(0.9, 0.5, 300) - 0.7) < 1e-9
    # ...and when the record shows the market was right, the held-out slice hands it the blend.
    big = [{"sport": "NBA", "market": "Rebounds", "model_prob": 0.9, "market_prob": 0.5,
            "result": "win" if i % 2 else "loss"} for i in range(300)]
    learn.fit(big)
    assert learn.STATE["models"][("NBA", "Rebounds")].get("market_w") == 1.0
    assert abs(learn.calibrated(0.9, 0.5, "NBA", "Rebounds") - 0.5) < 1e-9
    learn.STATE["models"] = {}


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
    assert "42¢" in line and "42%" in line and "-115" not in line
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
        if table == "props_tickets" and kw["json"][0]["source"] == "parlay":
            raise RuntimeError('400 new row violates check constraint "props_tickets_source_check" (23514)')
        return None
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        err = core.save_ticket(rows, price=264, stake=10, book="FanDuel", source="parlay")
    finally:
        core.sb, core.SB_ON = old
    picks = [c for c in calls if c[1] == "props_picks"]
    tix = [c for c in calls if c[1] == "props_tickets"]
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
    core._fit_market_blend = lambda rows: None
    core.learn_mod.walk_forward = lambda rows, base: ({}, {})
    core.load_user_weights = lambda: None
    try:
        core.learn()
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
    assert "sim_prob" not in retry and retry["prob"] == 0.57


def test_nhl_and_nfl_counts_use_their_own_wider_curves():
    import model
    assert model.nb_phi("Shots on Goal", "NHL") == 1 / 10 and model.nb_phi("Receptions", "NFL") == 1 / 15
    assert model.nb_phi("Assists", "NHL") == 1 / 1.5 and model.nb_phi("Assists", "NBA") == 1 / 11.6
    assert model.nb_phi("Pass TDs", "NFL") == 0.0 and model.nb_phi("Shots on Goal", "MLB") == 0.0
    # NHL points are a small count, not a smooth stat: no normal curve with a 1-point floor.
    assert model.is_continuous("Points", "NBA") and not model.is_continuous("Points", "NHL")
    vals = [0, 1, 0, 2, 1, 0, 1, 0, 0, 1, 1, 0]
    p_nhl, mu = model.model_prob(vals, 0.5, "Over", "Points", sport="NHL")
    expect = 1 - model.nb_cdf(0, mu, 1 / 3)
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
    listed = set(_re.findall(r'"(\w+)"', src[src.index("freshen.freshen(("):src.index("freshen.freshen((") + 200]))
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


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
