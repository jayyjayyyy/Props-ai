"""Dec 24 2026 review: one stake per bet, pushes in won parlays, a day cap that
spans games, the same Price rules on the re-judge, bets that always have a pick."""
import importlib.util
import os
import sys
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bankroll  # noqa: E402
import core  # noqa: E402
import experience  # noqa: E402
import learn  # noqa: E402

UTC = timezone.utc


def _swap(**kw):
    old = {k: getattr(core, k) for k in kw}
    for k, v in kw.items():
        setattr(core, k, v)
    return old


def _pull():
    spec = importlib.util.spec_from_file_location("pull_money", os.path.join(ROOT, "jobs", "pull.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_card_and_form_show_one_stake():
    cfg = {"bankroll": 5000, "unit_dollars": 10}
    usd, capped = bankroll.stake_for_kelly(1.5, cfg)
    assert usd == 75.0 and capped is None
    s = experience.bottom_line({"verdict": "PLAY", "prob": 71, "price": -110, "units": 1.5}, usd)
    assert "$75 (1.5% of bankroll)" in s and "$15" not in s
    # The unit size never changes a Kelly stake; the caps still do.
    assert bankroll.stake_for_kelly(1.5, {**cfg, "unit_dollars": 50})[0] == 75.0
    assert bankroll.stake_for_kelly(1.5, {**cfg, "max_bet_pct": 1})[0] == 50.0
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert src.count("suggested_stake(r)") >= 3   # definition, card, save form


def test_unstaked_play_says_so():
    base = {"verdict": "PLAY", "prob": 71, "price": -110}
    assert "stake" not in experience.bottom_line({**base, "units": 0.0, "tier_units": 2.0})
    assert "today's stake limit" in experience.bottom_line({**base, "units": 0.0, "day_capped": True})
    assert "daily limit" in experience.bottom_line({**base, "units": 1.0}, 0.0)


def _ticket(**kw):
    return {"id": 1, "result": "win", "stake": 10, "price": 596, "seen_price": 600,
            "legs": [{"pick_key": k, "price": -110} for k in "abc"],
            "leg_results": {"a": "win", "b": "win", "c": "push"}, **kw}


def test_won_parlay_with_a_push_pays_the_reduced_odds():
    t = bankroll.settle_ticket(_ticket())
    assert t["price"] in (264, 265) and t["paid_price"] == 596     # 3 legs at -110 -> 2 legs
    assert t["seen_price"] < 600 and t["paid_seen_price"] == 600
    assert bankroll.settle_ticket(t) == t                   # never repriced twice
    void = bankroll.settle_ticket(_ticket(leg_results={"a": "win", "b": "void", "c": "push"}))
    assert -111 <= void["price"] <= -109                    # one live leg left


def test_other_tickets_are_untouched():
    for t in (_ticket(leg_results={"a": "win", "b": "win", "c": "win"}), _ticket(result="loss"),
              _ticket(result="push"), _ticket(result=None), _ticket(leg_results=None), _ticket(legs=None)):
        assert bankroll.settle_ticket(t) is t
    assert bankroll.settle_ticket(None) is None


def test_my_tickets_reprices_history():
    old = _swap(SB_ON=True, sb=lambda m, t, params=None, **k: [_ticket()] if params.get("offset") == "0" else [])
    try:
        assert core.my_tickets()[0]["price"] in (264, 265)
    finally:
        _swap(**old)


def test_day_limits_share_one_cap():
    now = datetime(2026, 12, 24, 23, tzinfo=UTC)
    later, started = (now + timedelta(hours=2)).isoformat(), (now - timedelta(hours=1)).isoformat()
    plays = [{"pick_key": f"g{i}", "units": 2.0, "ev": i, "commence_time": later} for i in range(6)]
    out = learn.day_limits(plays, 8, now)
    assert sum(out.values()) == 8 and out["g5"] == 2.0 and out["g0"] == 0.0
    out = learn.day_limits(plays + [{"pick_key": "on", "units": 0.5, "commence_time": started}], 8, now)
    assert out["on"] == 0.5 and sum(out.values()) <= 8
    assert learn.day_limits(plays, float("nan"), now) == {}


def _play(i=0):
    return {"event_id": f"e{i}", "market": "Points", "selection": "A", "side": "Over", "point": 1.5,
            "verdict": "PLAY", "units": 2.0, "commence": "2026-12-25T01:00:00+00:00"}   # 8 PM ET on the 24th


def test_cap_day_units_spans_games_and_is_repeatable():
    rows, seen = [_play(i) for i in range(6)], []

    def fake(method, table, params=None, **k):
        seen.append(params)
        if params.get("offset") != "0":
            return []
        return [{"pick_key": core.pk(r), "units": 2.0, "ev": 5, "commence_time": r["commence"]} for r in rows]
    old = _swap(SB_ON=True, sb=fake, active_profile=lambda: {"id": "justin", "day_cap": 8.0})
    try:
        core._DAY_LIMITS.clear()
        core.cap_day_units(rows)
        assert sum(r["units"] for r in rows) == 8.0
        assert all(r["verdict"] == "PLAY" for r in rows)
        assert sum(bool(r.get("day_capped")) for r in rows) == 2
        assert list(core._DAY_LIMITS) == [date(2026, 12, 24)]
        n = len(seen)
        for r in rows:
            r["units"] = 2.0          # rejudge re-sizes, then caps again
        core.cap_day_units(rows)
        assert sum(r["units"] for r in rows) == 8.0 and len(seen) == n   # cached
    finally:
        _swap(**old)
        core._DAY_LIMITS.clear()


def test_unreadable_picks_leave_stakes_alone():
    def boom(*a, **k):
        raise RuntimeError("down")
    old = _swap(SB_ON=True, sb=boom, active_profile=lambda: {"id": "justin", "day_cap": 8.0})
    try:
        core._DAY_LIMITS.clear()
        assert core.cap_day_units([_play()])[0]["units"] == 2.0
    finally:
        _swap(**old)
        core._DAY_LIMITS.clear()


def _priced(**kw):
    r = {"p_cal": 0.60, "prob": 60.0, "prob_market": 55.0, "price": -110, "ev": 14.5, "best odds": "-110",
         "book": "FD", "second_price": -112, "second_book": "DK", "market": "Points", "sport": "NBA",
         "risks": [], "gates": {"Price": ("pass", ""), "Risk": ("pass", "")}, **kw}
    core._refresh_price_risk(r)
    return r["gates"]["Price"]


def test_rejudge_keeps_every_price_rule():
    assert _priced()[0] == "pass"
    assert _priced(book_bettable=False)[0] == "fail"
    # Same answers as the rules themselves, whichever one speaks first.
    for name in ("books_clear_price", "lean_short"):
        real = getattr(core, name)
        setattr(core, name, (lambda r: (False, "stub says no")) if name == "books_clear_price"
                else (lambda r: "stub says no"))
        try:
            assert _priced() == ("fail", "stub says no"), name
        finally:
            setattr(core, name, real)


ROW = {"sport": "NBA", "event_id": "e1", "game": "A @ B", "home": "B", "away": "A",
       "commence": "2026-12-16T00:00:00Z", "market": "Points", "selection": "X", "side": "Over", "point": 25.5}


def test_bet_is_not_reported_saved_when_its_pick_fails():
    calls = []
    old = _swap(SB_ON=True, sb=lambda m, t, **k: calls.append((m, t)) or [],
                log_picks=lambda rows: "Couldn't save picks: x")
    try:
        err = core.place_bet(ROW, 25, -105, "FanDuel")
        assert "not saved" in err and ("POST", "props_bets") not in calls
        core.log_picks = lambda rows: None
        assert core.place_bet(ROW, 25, -105, "FanDuel") is None and ("POST", "props_bets") in calls
    finally:
        _swap(**old)


def test_orphan_bets_get_their_pick_back():
    posted, patched = [], []
    same = ("sport", "event_id", "game", "market", "selection", "side", "point")
    bets = [{"id": 1, "pick_key": "k1", **{k: ROW[k] for k in same},
             "commence_time": ROW["commence"], "price": -105, "book": "FD"},
            {"id": 2, "pick_key": "k2", "sport": "NBA", "event_id": "e2", "game": "C @ D"}]

    def fake(method, table, params=None, json=None, **k):
        if method == "GET":
            return bets if table == "props_bets" else [{"pick_key": "k2", "result": "win"}]
        (posted if method == "POST" else patched).append((table, json))
    old = _swap(SB_ON=True, sb=fake)
    try:
        assert core.grade_bets() == 1
    finally:
        _swap(**old)
    (table, rows), = posted
    assert table == "props_picks" and [r["pick_key"] for r in rows] == ["k1"]
    assert rows[0]["home_team"] == "B" and rows[0]["away_team"] == "A" and "verdict" not in rows[0]
    assert patched[0][1]["result"] == "win"


def test_settings_outage_does_not_retry_on_every_call():
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("down")
    keep = dict(core._SETTINGS)
    old = _swap(SB_ON=True, sb=boom)
    try:
        core._SETTINGS.update(t=0.0, retry_at=0.0, v={"x": 1})
        assert [core.setting("x") for _ in range(50)] == [1] * 50 and len(calls) == 1
        core.setting_fresh("x")           # an explicit fresh read still asks
        assert len(calls) == 2
    finally:
        _swap(**old)
        core._SETTINGS.clear()
        core._SETTINGS.update(keep)


def test_overnight_pause_is_not_a_missed_run():
    due = _pull()._due_gap
    morning = datetime(2026, 12, 24, 13, 0, tzinfo=UTC)
    assert due(450, morning) == 0                            # last pull 05:30
    assert due(450 + 120, morning) == 120                    # stopped at 03:30: a real miss
    assert due(90, datetime(2026, 12, 24, 20, 0, tzinfo=UTC)) == 90
    assert due(24 * 60, morning) == 24 * 60 - 450
    assert due(None, morning) is None and due(float("inf"), morning) == float("inf")


def test_only_main_can_publish_the_apk():
    y = open(os.path.join(ROOT, ".github", "workflows", "android.yml"), encoding="utf-8").read()
    build, publish = y.split("\n  publish:\n")
    assert "contents: write" not in build and "action-gh-release" not in build
    assert "if: github.ref == 'refs/heads/main' && github.event_name != 'pull_request'" in publish


def _sim_over(market, legs, sport, game):
    import sim
    base = {"event_id": "e", "home": "Boston Celtics", "away": "New York Knicks", "alt": False, "side": "Over"}
    rows = [{**base, "market": "Game Total", "selection": "Over", "point": game[1], "prob": 50.,
             "model": {"kind": "team", "prob": 50, "checks": [],
                       "game": dict(margin=game[0], total=game[1], sd=game[2], tsd=game[3])}}]
    for m, dist, line, p, sd, phi in legs:
        rows.append({**base, "market": m, "selection": "Al Test", "point": line, "prob": p,
                     "model": {"prob": p, "sd": sd, "phi": phi, "dist": dist, "starter": True, "checks": []}})
    sim.run(sport, rows, lambda r: "celtics")
    return next(r["sim"]["prob"] for r in rows if r["market"] == market)


def test_a_second_market_on_the_board_does_not_move_the_first():
    """Points read 4-5 points low with a 3PM line listed, Hits 8 low with Total Bases."""
    pts, fg = ("Points", "normal", 25.5, 52.0, 7.6, 0), ("3PM", "poisson", 2.5, 55.0, 1.9, .116)
    nba = (4.5, 228., 12.5, 19.)
    assert abs(_sim_over("Points", [pts, fg], "NBA", nba) - _sim_over("Points", [pts], "NBA", nba)) < 1.0
    hits, tb = ("Hits", "poisson", .5, 61.0, 1.0, 0.0), ("Total Bases", "poisson", 1.5, 40.0, 1.7, .62)
    mlb = (.4, 8.6, 4.2, 4.4)
    assert abs(_sim_over("Hits", [hits, tb], "MLB", mlb) - _sim_over("Hits", [hits], "MLB", mlb)) < 1.0


def test_code_moved_out_of_core_and_app_is_still_reachable():
    import game_rules
    for name in ("ts", "tkey", "team_full", "same_team", "is_home_side", "pkey", "team_score", "_player_on_team"):
        assert getattr(core, name) is getattr(game_rules, name), name
    app = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert '"game_rules", "board_pack"' in app and '"page_text"' in app   # reloaded after an update


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
