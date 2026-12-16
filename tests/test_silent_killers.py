"""Silent-accuracy-killer fixes: name keys, ET dates, NaN sanitation,
push-conditional probs, one canonical probability, pagination caps that
keep the newest rows, latest-read-by-pull-time, Kalshi alias/fuzzy guards.
Run: python tests/test_silent_killers.py"""
import math
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402
import feeds  # noqa: E402
import gates  # noqa: E402
import kalshi_client as kc  # noqa: E402
import learn  # noqa: E402
import model  # noqa: E402
import pricing  # noqa: E402
import watchlist  # noqa: E402
from bsim import data as bsim_data  # noqa: E402
from bsim.common import norm as bsim_norm, today_et  # noqa: E402
from names import legacy_player_key, player_key  # noqa: E402

FUTURE = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()


def test_player_key_variants():
    pairs = [
        ("Luka Doncic", "Luka Dončić"), ("Nikola Jokic", "Nikola Jokić"),
        ("Kristaps Porzingis", "Kristaps Porziņģis"),
        ("Alperen Sengun", "Alperen Şengün"),
        ("Tim Stutzle", "Tim Stützle"), ("David Pastrnak", "David Pastrňák"),
        ("Shai Gilgeous-Alexander", "Shai Gilgeous Alexander"),
        ("Karl-Anthony Towns", "Karl Anthony Towns"),
        ("D'Angelo Russell", "DAngelo Russell"),
        ("P.J. Washington", "P J Washington"),
        ("J.T. Miller", "JT Miller"), ("De'Aaron Fox", "DeAaron Fox"),
        ("Gary Payton II", "Gary Payton"), ("Marcus Morris Sr.", "Marcus Morris"),
        ("Nic Claxton", "Nicolas Claxton"), ("Mo Bamba", "Mohamed Bamba"),
        ("Cam Johnson", "Cameron Johnson"), ("Mitch Marner", "Mitchell Marner"),
    ]
    for a, b in pairs:
        assert player_key(a) == player_key(b), (a, b, player_key(a), player_key(b))
        assert core.pkey(a) == player_key(a)
        assert bsim_norm(a) == player_key(a), (a, bsim_norm(a), player_key(a))
    assert player_key("Jalen Williams") != player_key("Jaylin Williams")
    assert legacy_player_key("Luka Dončić") == "luka doni"  # transition lookup


def test_lineup_join_uses_player_key():
    s = {"boxscore": {"players": [{"statistics": [{"athletes": [
        {"athlete": {"displayName": "Luka Dončić"}, "starter": True, "active": False},
        {"athlete": {"displayName": "P.J. Washington"}, "starter": True, "active": True},
    ]}]}]}}
    out = feeds.parse_lineup_summary(s)
    assert out[core.pkey("Luka Doncic")]["active"] is False
    assert out[core.pkey("P J Washington")]["active"] is True


def test_rest_days_on_et_dates():
    # Prev Sat 8pm ET, tonight Mon 1pm ET: a rest day, not a back-to-back.
    start = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)      # Mon 1pm ET
    prev = datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)        # Sat 8pm ET
    r = feeds.rest_travel(start, [(prev, "Boston")], "Boston")
    assert r["b2b"] is False and r["rest_days"] == 1, r
    # Prev Sat 1pm ET, tonight Sun 10:30pm ET: a true back-to-back.
    start = datetime(2026, 12, 14, 3, 30, tzinfo=timezone.utc)      # Sun 10:30pm ET
    prev = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)       # Sat 1pm ET
    r = feeds.rest_travel(start, [(prev, "Boston")], "Boston")
    assert r["b2b"] is True, r


def test_bsim_today_is_et():
    from zoneinfo import ZoneInfo
    assert today_et() == datetime.now(ZoneInfo("America/New_York")).date()


def test_kalshi_team_aliases_both_directions():
    # Production table has NY/GS/SA/NO/WSH; tickers use NYK/GSW/SAS/NOP/WAS.
    abbr = bsim_data.TEAMS["NBA"]
    assert abbr["New York Knicks"] == "NY"
    row = {"market": "Points", "side": "Over", "point": 20.5,
           "selection": "Jalen Brunson", "home": "Boston Celtics",
           "away": "New York Knicks", "commence": "2026-12-15T00:30:00Z"}
    q = {"market": "Points", "kind": "player", "player": "Jalen Brunson",
         "line": 20.5, "yes_ask": 0.5, "no_ask": 0.52, "yes_depth": 100,
         "no_depth": 100, "ticker": "T1",
         "event_ticker": "KXNBAPTS-26DEC14BOSNYK", "event_date": "2026-12-14"}
    assert kc.match_quote(row, [q], abbr) is not None
    # Game total has no named-team rescue: ticker codes alone must match.
    trow = dict(row, market="Game Total", selection="Game Total", point=220.5)
    tq = dict(q, market="Game Total", kind="total", player="", line=220.5,
              event_ticker="KXNBATOTAL-26DEC14BOSNYK")
    assert kc.match_quote(trow, [tq], abbr) is not None


def test_kalshi_fuzzy_never_takes_a_different_player():
    abbr = {"Oklahoma City Thunder": "OKC", "Denver Nuggets": "DEN"}
    row = {"market": "Points", "side": "Over", "point": 20.5,
           "selection": "Jalen Williams", "home": "Oklahoma City Thunder",
           "away": "Denver Nuggets", "commence": "2026-12-15T01:00:00Z"}
    q = {"market": "Points", "kind": "player", "player": "Jaylin Williams",
         "line": 20.5, "yes_ask": 0.5, "no_ask": 0.52, "yes_depth": 100,
         "no_depth": 100, "ticker": "T1",
         "event_ticker": "KXNBAPTS-26DEC14OKCDEN", "event_date": "2026-12-14"}
    assert kc.match_quote(row, [q], abbr) is None
    # Abbreviated first name still matches; accented exact matches.
    assert kc._player_hit("J. Williams", "Jaylin Williams")
    assert kc._player_exact("Nikola Jokic", "Nikola Jokić")
    assert not kc._team_hit("Los Angeles", "Los Angeles Lakers")
    assert not kc._team_hit("Los Angeles", "Los Angeles Clippers")
    assert kc._team_hit("Lakers", "Los Angeles Lakers")
    assert kc._team_hit("LA Clippers", "Los Angeles Clippers")
    assert not kc._team_hit("Red Sox", "Chicago White Sox")


def test_nan_and_invalid_prices_fail_closed():
    nan, inf = float("nan"), float("inf")
    assert core.stat_value({"points": "nan"}, "Points") is None
    assert core.stat_value({"points": "inf"}, "Points") is None
    assert model.to_num("nan") is None and model.to_num("inf") is None
    assert core.rate([nan, 25, 26], 20.5, "Over") == (1.0, 2, 2)
    assert model.hit_rate([nan, 25, 26], 20.5, "Over") == 1.0
    p, mu = model.model_prob([nan, 20, 22], 20.5, "Over", "Points", sport="NBA")
    assert math.isfinite(p) and math.isfinite(mu)
    assert pricing.beats_ask(0.6, nan) is False
    assert pricing.kalshi_fee(nan) == 0.0
    assert pricing.ev_pct(inf, 0.5) is None
    assert math.isnan(pricing.implied(-50)) and math.isnan(pricing.decimal(0))
    assert all(math.isnan(x) for x in pricing.devig([nan, -110]))
    # Devig always normalizes, even extreme/arb markets.
    for prices in ([10000, 10000], [10000, -10000], [-110, -110], [150, 150]):
        out = pricing.devig(prices)
        assert abs(sum(out) - 1) < 1e-6, (prices, out)


def test_grade_one_nan_actual_is_ungraded_not_push():
    p = {"market": "Points", "selection": "Al", "side": "Over", "point": 20.5}
    boxes = {"e1": {core.pkey("Al"): {"points": "nan", "__played": "1"}}}
    res, actual = core.grade_one(p, "basketball/nba", {"id": "e1"}, {}, boxes)
    assert res is None and actual is None


def test_one_canonical_prob_everywhere():
    cases = [
        ({"p_cal": 1, "prob": 57}, 0.57),          # certainty is not a PLAY stamp
        ({"p_cal": float("nan"), "p_canonical": 0.62}, 0.62),
        ({"p_cal": 62, "prob": 57}, 0.57),          # percent in a fraction field: reject
        ({"model": {"prob": 57}}, 0.57),            # model-only row, percent scale
        ({"true_prob": 62}, 0.62),
        ({"book_probs": {"_meta_p_cal": 0.61}}, 0.61),
        ({"prob": 150}, None),
    ]
    for row, want in cases:
        assert pricing.canonical_prob(row) == want, row
        assert core.canonical_prob(row) == want, row
        assert gates.canonical_prob(row) == want, row


def test_volume_under_is_push_conditional():
    # lambda == line == 3: push mass is large; 1-p_over counted it as an
    # Under win (64.7% vs true conditional 54.5%).
    games = [{"id": str(i), "date": f"2026-12-{20 - i:02d}T00:00Z",
              "home": True, "opp_id": "9", "opp": "NYK", "away": False,
              "stats": {"threePointFieldGoalsMade-threePointFieldGoalsAttempted": "3-8"},
              "nums": {"minutes": 32.0, "points": 20.0}} for i in range(15)]
    res = model.evaluate("NBA", "1", "Test Player", "F", "3PM", 3.0,
                         "Under", games=games)
    vol = next(c for c in res["checks"] if c["key"] == "volume")
    assert vol["prob"] < 0.60, vol


def test_ladder_monotone_with_missing_rung():
    rows = [
        {"event_id": "e", "selection": "Al", "market": "Points", "side": "Over",
         "point": pt, "prob": pr, "p_cal": pc, "ev": 0.0, "price": -110}
        for pt, pr, pc in ((20.5, 70.0, 0.70), (22.5, 62.5, None), (24.5, 65.0, 0.65))]
    core.order_ladders(rows)
    p_cals = [r["p_cal"] for r in rows if r["p_cal"] is not None]
    assert p_cals[0] >= p_cals[1], rows
    probs = [r["prob"] for r in rows]
    assert probs[0] >= probs[1] >= probs[2], probs


def test_parlay_nested_legs_are_one_event():
    def leg(pt, p):
        return {"event_id": "e1", "market": "Points", "selection": "Al",
                "side": "Over", "point": pt, "prob": p * 100, "p_cal": p,
                "price": -110, "prices": {"Book": -110}}
    prob, book, dec, indep = core.parlay_math([leg(20.5, 0.8), leg(24.5, 0.6)])
    assert abs(prob - 0.6) < 1e-9, prob
    prob2, *_ = core.parlay_math([leg(20.5, 0.7), leg(20.5, 0.7)])
    assert abs(prob2 - 0.7) < 1e-9, prob2


def test_snapshot_cap_keeps_newest():
    rows = [{"event_id": "e1", "market": "Points", "selection": "Al",
             "side": "Over", "point": 20.5, "fair_prob": 0.5,
             "taken_at": f"2026-12-14T{i // 3600:02d}:{(i // 60) % 60:02d}:{i % 60:02d}Z",
             "id": i} for i in range(2500)]
    def fake_sb(method, table, params=None, json=None, prefer=None):
        ordered = sorted(rows, key=lambda r: r["taken_at"],
                         reverse="desc" in (params or {}).get("order", ""))
        off = int((params or {}).get("offset", 0))
        return ordered[off:off + 1000]
    saved = core.sb
    core.sb = fake_sb
    try:
        got = core._paged_snapshots({"select": "*"}, cap=2000)
    finally:
        core.sb = saved
    assert len(got) == 2000
    assert got[-1]["id"] == 2499          # the close survives the cap
    assert got[0]["taken_at"] < got[-1]["taken_at"]  # back to chronological


def test_watchlist_and_tracked_page_past_1000():
    entries = [{"id": i, "event_id": f"e{i}", "active": True} for i in range(1500)]
    def fake_sb(method, table, params=None, json=None, prefer=None):
        off = int((params or {}).get("offset", 0))
        return entries[off:off + 1000]
    assert len(watchlist.list_entries(fake_sb)) == 1500
    clicked, _ = watchlist.tracked_event_id_sets(fake_sb)
    assert len(clicked) == 1500


def test_latest_read_wins_by_pull_time_not_write_order():
    def row(stamp, verdict):
        return {"sport": "NHL", "event_id": "e1", "game": "TOR @ BOS",
                "home": "BOS", "away": "TOR", "commence": FUTURE,
                "market": "Shots on Goal", "selection": "Auston Matthews",
                "side": "Over", "point": 3.5, "prob": 57.0, "price": -120,
                "book": "FanDuel", "ev": 1.5, "verdict": verdict,
                "_board_pulled_at": stamp}
    key = "e1|Shots on Goal|Auston Matthews|Over|3.5"
    existing = {key: {"pick_key": key, "result": None, "verdict": "HIGH",
                      "commence_time": FUTURE,
                      "board_pulled_at": "2026-12-15T20:00:00+00:00"}}
    posts = []
    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return list(existing.values())
        posts.append(json)
    saved = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        core.log_picks([row("2026-12-15T19:00:00+00:00", "PLAY")])   # older read
        assert posts == []
        core.log_picks([row(None, "PLAY")])                          # unstamped re-log
        assert posts == []
        core.log_picks([row("2026-12-15T21:00:00+00:00", "PLAY")])   # newer read
        assert len(posts) == 1 and posts[0][0]["verdict"] == "PLAY"
    finally:
        core.sb, core.SB_ON = saved


def test_espn_match_doubleheader_picks_nearest_start():
    def game(gid, start):
        return {"id": gid, "date": start, "competitions": [{"competitors": [
            {"team": {"displayName": "Boston Red Sox"}, "homeAway": "home"},
            {"team": {"displayName": "New York Yankees"}, "homeAway": "away"}]}]}
    games = [game("g1", "2026-12-14T18:00:00Z"), game("g2", "2026-12-15T01:00:00Z")]
    saved = core.espn_day
    core.espn_day = lambda path, day: games
    try:
        start = datetime(2026, 12, 15, 1, 0, tzinfo=timezone.utc)
        e, comp = core.espn_match("baseball/mlb", start,
                                  "Boston Red Sox", "New York Yankees")
        assert e["id"] == "g2", e
    finally:
        core.espn_day = saved


def test_learn_fit_ignores_calibrated_prob_fallback():
    # Rows with only `prob` (already calibrated output) must not train the
    # calibrator; with no model_prob rows there is nothing to fit.
    rows = [{"result": "win" if i % 2 else "loss", "prob": 0.9,
             "sport": "NBA", "market": "Points", "side": "Over",
             "event_id": f"e{i}", "commence_time": "2026-12-01T00:00:00Z"}
            for i in range(60)]
    models = learn.fit(rows)
    assert not models.get(("NBA", "Points")), models



def _push_leg(q, event="e1", point=20):
    return {"event_id": event, "market": "Points", "selection": "Al",
            "side": "Over", "point": point, "prob": 60.0, "p_cal": 0.60,
            "price": -110, "prices": {"Book": -110}, "push_prob": q,
            "sport": "NBA"}


def test_parlay_push_correct_ev_acceptance():
    # A p=.60 q=.20, B p=.60 q=0, both -110: EV +27.9%. Fair dec is
    # the full payout D that zeroes EV when a push subset pays
    # D / (pushed leg's dec): D = 1 / (.288 + .12/1.909) = 2.850.
    d = core.parlay_detail([_push_leg(0.20), _push_leg(0.0, "e2", 20.5)])
    assert abs(d["ev"] - 0.279) < 0.001, d
    assert abs(d["fair_dec"] - 2.850) < 0.002, d
    at_fair = core.parlay_detail([_push_leg(0.20), _push_leg(0.0, "e2", 20.5)],
                                 dec=d["fair_dec"])
    assert abs(at_fair["ev"]) < 1e-9, at_fair
    assert abs(d["prob"] - 0.288) < 1e-9 and abs(d["p_no_loss"] - 0.408) < 1e-9
    assert d["method"] == "indep" and not d["push_approx"]
    # Both q=.20: EV +24.6%.
    d = core.parlay_detail([_push_leg(0.20), _push_leg(0.20, "e2")])
    assert abs(d["ev"] - 0.246) < 0.001, d
    # q=0 regression: identical to the pre-push math.
    prob, book, dec, indep = core.parlay_math(
        [_push_leg(0.0, "e1", 20.5), _push_leg(0.0, "e2", 20.5)])
    assert abs(prob - 0.36) < 1e-9 and abs(indep - 0.36) < 1e-9 and book == "Book"
    d = core.parlay_detail([_push_leg(0.0, "e1", 20.5), _push_leg(0.0, "e2", 20.5)])
    assert abs(d["ev"] - (0.36 * dec - 1)) < 1e-9
    assert abs(d["fair_dec"] - 1 / 0.36) < 1e-9 and d["p_no_loss"] == d["prob"]


def test_parlay_push_correlated_approx_and_frechet():
    # Same game, no sim inputs: corr path, push correction labeled approx,
    # joint clamped inside the Frechet bounds of the outright-win legs.
    a, b = _push_leg(0.20), _push_leg(0.10)
    b["selection"] = "Bo"
    d = core.parlay_detail([a, b], sims=4000)
    assert d["method"] == "corr" and d["push_approx"], d
    ws = [leg["w"] for leg in d["legs"]]
    assert max(0.0, sum(ws) - 1) - 1e-9 <= d["prob"] <= min(ws) + 1e-9
    assert d["prob"] <= d["p_no_loss"] <= 1.0


def test_stamp_canonical_push_correct_ev():
    r = {"prob": 60.0, "p_cal": 0.60, "price": -110, "market": "Points",
         "point": 20, "sport": "NBA", "push_prob": 0.20}
    core.stamp_canonical(r)
    assert r["push_prob"] == 0.20 and not r["push_est"]
    assert abs(r["ev"] - round(0.8 * (0.60 * core.decimal(-110) - 1) * 100, 1)) < 0.01
    half = {"prob": 60.0, "p_cal": 0.60, "price": -110, "market": "Points",
            "point": 20.5, "sport": "NBA"}
    core.stamp_canonical(half)
    assert half["push_prob"] == 0.0
    assert abs(half["ev"] - round((0.60 * core.decimal(-110) - 1) * 100, 1)) < 0.01


def test_push_info_sources():
    assert core.push_info({"market": "Points", "point": 20.5, "sport": "NBA"}) == (0.0, "zero")
    assert core.push_info({"market": "Moneyline", "point": None, "sport": "NBA"}) == (0.0, "zero")
    assert core.push_info({"market": "Anytime TD", "point": None, "sport": "NFL"}) == (0.0, "zero")
    q, src = core.push_info({"market": "Game Total", "point": 5, "sport": "NHL",
                             "sim": {"push": 20.4}})
    assert src == "sim" and abs(q - 0.204) < 1e-9
    # bsim's old claimed 0.0 on a whole line is unknown, not zero: estimate.
    q, src = core.push_info({"market": "Points", "point": 20, "sport": "NBA",
                             "sim": {"push": 0.0, "src": "full rosters"},
                             "model": {"proj": 20}})
    assert src == "estimate" and 0.03 < q < 0.12
    q, src = core.push_info({"market": "Spread", "point": -3, "sport": "NFL",
                             "model": {"kind": "team", "push_prob": 0.067}})
    assert src == "model" and q == 0.067


def test_teams_push_mass():
    import teams
    p, q = teams.football_cover_push("NFL", 3.0, 13.5, -3)
    assert 0.04 < q < 0.10 and 0 < p < 1          # key number 3 pushes often
    assert teams.football_cover_push("NFL", 3.0, 13.5, -3.5)[1] == 0.0
    grid = teams.score_grid("NHL", 3.0, 2.5, counting=True)
    p, q = teams.count_chance_push(grid, "Game Total", True, "Over", 5)
    assert 0.10 < q < 0.30
    grid_ml = teams.score_grid("NHL", 3.0, 2.5, counting=False)
    assert teams.count_chance_push(grid_ml, "Moneyline", True, "Home", 0)[1] == 0.0


def test_alert_idempotency():
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import pull
    def row(i=0, pulled="2026-12-15T20:00:00+00:00"):
        return {"event_id": "e1", "market": "Points", "selection": f"P{i}",
                "side": "Over", "point": 20.5, "verdict": "PLAY", "prob": 62,
                "pick": "Over 20.5", "player/team": f"P{i}", "best odds": "-110",
                "book": "DK", "ev": 5.0, "game": "A @ B", "time": "7pm",
                "units": 1, "_board_pulled_at": pulled}
    prefs = {"mode": "each", "level": "high", "min_prob": 0}
    sent = []
    def notify(t, b, tags="", click=""):
        sent.append(t)
        return True
    def run(rows, ledger, notify_fn=notify):
        """One pull's alert stage: ledger filter -> send -> record."""
        alert_rows = pull.filter_unalerted(
            rows + pull.pending_alert_rows(ledger), ledger)
        sent_rows = []
        n, _ = pull.send_alerts(alert_rows, [], prefs, notify_fn,
                                sent_rows=sent_rows)
        pull.record_alerts(ledger, alert_rows, sent_rows)
        return n
    r = row()
    after = {core.pk(r): "PLAY"}
    ledger, failures = {}, []
    # Save fails: nothing collected, failure surfaced; next healthy pull
    # collects and alerts exactly once; then the ledger suppresses it.
    assert pull.collect_alerts([r], {}, {}, "db down", failures) == []
    assert failures
    got = pull.collect_alerts([r], {}, after, None, [])
    assert got == [r] and run(got, ledger) == 1 and len(sent) == 1
    assert run([r], ledger) == 0 and len(sent) == 1
    # Notify fails: pending snapshot refires exactly once next pull, even
    # though the saved verdict now suppresses new_alerts.
    sent.clear()
    ledger = {}
    def bad(t, b, tags="", click=""):
        sent.append(t)
        return False
    assert run([r], ledger, bad) == 0
    assert pull.pending_alert_rows(ledger)
    assert run([], ledger) == 1
    assert run([], ledger) == 0
    # No cap: 8 PLAYs -> 8 alerts (each mode).
    rows = [row(i) for i in range(8)]
    after8 = {core.pk(x): "PLAY" for x in rows}
    sent.clear()
    got = pull.collect_alerts(rows, {}, after8, None, [])
    assert len(got) == 8 and run(got, {}) == 8 and len(sent) == 8
    # Unpersisted verdict (after disagrees) defers instead of alerting.
    assert pull.collect_alerts([r], {}, {core.pk(r): "HIGH"}, None, []) == []
    # Unreadable re-read defers too.
    assert pull.collect_alerts([r], {}, None, None, []) == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all silent-killer tests passed")
