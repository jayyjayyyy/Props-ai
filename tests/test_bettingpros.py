"""BettingPros collection: parsing, budget, market matching, the job and the eval join."""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
os.environ.setdefault("PROPS_JOB", "1")

import bettingpros as bp  # noqa: E402

PAYLOAD = {"props": [
    {"market_id": 157, "participant": {"name": "Jalen Brunson"},
     "over": {"line": 26.5, "odds": -115}, "under": {"line": 26.5, "odds": -105},
     "projection": {"value": 28.4, "diff": 1.9, "recommended_side": "over",
                    "probability": 58, "expected_value": 4.1, "bet_rating": 4}},
    {"market_id": 157, "participant": {"name": "Josh Hart"},
     "over": {"line": 6.5, "odds": 100},
     "projection": {"value": 5.9, "recommended_side": "under", "probability": 0.61}},
    {"market_id": 157, "participant": {"name": "Gated Guy"}, "over": {"line": 10.5, "odds": -110},
     "projection": {"value": None, "recommended_side": None, "probability": None}},
    {"market_id": 157, "participant": {"name": ""}, "over": {"line": 3.5}},
    "junk", {"participant": {"name": "No Market"}, "over": {"line": 1.5}},
]}


def test_parse_props_keeps_good_rows_and_normalizes_probability():
    rows = bp.parse_props(PAYLOAD, "NBA", "2026-12-19T16:17:00+00:00")
    assert [r["player"] for r in rows] == ["Jalen Brunson", "Josh Hart", "Gated Guy"]
    j, h, g = rows
    assert j["prob"] == 0.58 and j["rec_side"] == "over" and j["line"] == 26.5
    assert bp.over_prob(j) == 0.58
    assert abs(bp.over_prob(h) - 0.39) < 1e-9          # Under 61% -> Over 39%
    assert g["prob"] is None and bp.over_prob(g) is None  # Free tier: picks gated
    assert bp.parse_props({"oops": 1}, "NBA", "x") == [] and bp.parse_props(None, "NBA", "x") == []


def test_budget_resets_each_day_and_caps():
    s = bp.budget_spend({}, "2026-12-19", 89)
    assert bp.budget_left(s, "2026-12-19") == 1
    assert bp.budget_left(bp.budget_spend(s, "2026-12-19"), "2026-12-19") == 0
    assert bp.budget_left(s, "2026-12-20") == bp.DAILY_CAP


def test_market_ids_default_and_saved():
    assert bp.market_ids(None, "NBA") == [157]
    assert bp.market_ids(None, "NFL") == []
    assert bp.market_ids({"NFL": [101, "102", "x"]}, "NFL") == [101, 102]


def test_infer_market_map_needs_clear_agreement():
    bp_rows = [{"sport": "NBA", "market_id": 157, "pkey": f"p{i}", "line": 20.5} for i in range(20)]
    bp_rows += [{"sport": "NBA", "market_id": 999, "pkey": f"p{i}", "line": 5.5} for i in range(20)]
    ours = [{"sport": "NBA", "pkey": f"p{i}", "market": "Points", "line": 20.5} for i in range(20)]
    ours += [{"sport": "NBA", "pkey": f"p{i}", "market": "Rebounds", "line": 5.5} for i in range(10)]
    ours += [{"sport": "NBA", "pkey": f"p{i}", "market": "Assists", "line": 5.5} for i in range(10, 20)]
    m = bp.infer_market_map(bp_rows, ours)
    assert m == {157: "Points"}       # 999 splits between two markets: not mapped
    assert bp.infer_market_map(bp_rows[:5], ours) == {}   # too few to trust
    # the real Dec 19 shape: 26 Rebounds, 7 Assists, 6 Points -> Rebounds
    mix = ([("Rebounds", i) for i in range(26)] + [("Assists", i) for i in range(26, 33)]
           + [("Points", i) for i in range(33, 39)])
    rows = [{"sport": "NBA", "market_id": 157, "pkey": f"q{i}", "line": 3.5} for _, i in mix]
    ours2 = [{"sport": "NBA", "pkey": f"q{i}", "market": m, "line": 3.5} for m, i in mix]
    assert bp.infer_market_map(rows, ours2) == {157: "Rebounds"}


def _env(value):
    old = os.environ.pop("BETTINGPROS_API_KEY", None)
    if value:
        os.environ["BETTINGPROS_API_KEY"] = value
    return old


def _restore(old):
    os.environ.pop("BETTINGPROS_API_KEY", None)
    if old:
        os.environ["BETTINGPROS_API_KEY"] = old


def test_job_does_nothing_without_key():
    import bp_pull
    old = _env(None)
    out = bp_pull.run(fetch=lambda *a: 1 / 0, sb=lambda *a, **k: 1 / 0,
                      setting=lambda k: None, save_setting=lambda k, v: None)
    _restore(old)
    assert out["skipped"] == "no key" and out["requests"] == 0


def test_job_saves_rows_and_respects_budget():
    import bp_pull
    old, old_sports = _env("test-not-a-key"), bp_pull.SPORTS
    bp_pull.SPORTS = ["NBA"]
    try:
        _job_checks(bp_pull)
    finally:
        _restore(old)
        bp_pull.SPORTS = old_sports


def _job_checks(bp_pull):
    posts, saved = [], {}
    store = {bp.SETTING_MARKETS: {"NBA": [157, 158]}}
    now = datetime(2026, 12, 19, 16, 17, tzinfo=timezone.utc)
    out = bp_pull.run(now=now, fetch=lambda s, m, k: PAYLOAD,
                      sb=lambda *a, **k: posts.append((a, k)), setting=store.get,
                      save_setting=lambda k, v: saved.__setitem__(k, v))
    assert out["requests"] == 2 and out["saved"] == 6
    assert all(r["slot"] == "2026-12-19T16" for _, k in posts if "json" in k for r in k["json"])
    assert saved[bp.SETTING_BUDGET] == {"day": "2026-12-19", "used": 2}
    # budget gone: no calls
    store[bp.SETTING_BUDGET] = {"day": "2026-12-19", "used": bp.DAILY_CAP}
    out = bp_pull.run(now=now, fetch=lambda *a: 1 / 0, sb=lambda *a, **k: None,
                      setting=store.get, save_setting=lambda k, v: None)
    assert out["requests"] == 0 and "budget" in out["errors"][0]
    # one market failing still saves the others
    calls = iter([RuntimeError("down"), PAYLOAD])
    def flaky(*a):
        x = next(calls)
        if isinstance(x, Exception):
            raise x
        return x
    store.pop(bp.SETTING_BUDGET)
    out = bp_pull.run(now=now, fetch=flaky, sb=lambda *a, **k: None,
                      setting=store.get, save_setting=lambda k, v: None)
    assert out["saved"] == 3 and out["errors"] == ["NBA 157 p1: RuntimeError"]


def test_eval_join_uses_last_fetch_before_tip_only():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import bp_eval
    o = {"event_id": "g1", "sport": "NBA", "market": "Points", "selection": "Jalen Brunson",
         "point": "26.5", "prob": "0.55", "market_prob": "0.52", "result": "win",
         "commence_time": "2026-12-19T23:30:00+00:00"}
    base = {"sport": "NBA", "market_id": 157, "pkey": bp.player_key("Jalen Brunson"), "line": 26.5,
            "rec_side": "over"}
    rows = [dict(base, prob=0.60, fetched_at="2026-12-19T16:17:00+00:00"),
            dict(base, prob=0.70, fetched_at="2026-12-19T21:17:00+00:00"),
            dict(base, prob=0.99, fetched_at="2026-12-20T01:00:00+00:00")]   # after tip: ignored
    pairs = bp_eval.join([o], rows, {157: "Points"})
    assert pairs == [(o, 0.70)]
    assert bp_eval.join([o], rows, {}) == []
    res = bp_eval.score(pairs, n_boot=50)
    assert abs(res["ours"][0] - 0.2025) < 1e-9 and res["ours"][1] == 0
    assert res["bp"][1] < 0   # 0.70 on a win beats 0.55


def test_discovery_range_and_map_merge():
    assert bp.parse_range("NFL:100-103, NBA:156") == {"NFL": [100, 101, 102, 103], "NBA": [156]}
    assert bp.parse_range("NFL:1-500,junk,NFL:x-y") == {}      # too wide / malformed
    assert bp.merge_map({"NBA": {"157": "Rebounds"}}, "NFL", {102: "Pass Yds"}) == {
        "NBA": {"157": "Rebounds"}, "NFL": {"102": "Pass Yds"}}


def test_card_note_matches_exact_line_and_says_if_it_agrees():
    rows = [{"sport": "NFL", "market_id": 102, "pkey": bp.player_key("Joe Burrow"), "line": 245.5,
             "rec_side": "over", "prob": 0.58, "bet_rating": 4, "fetched_at": "2026-12-20T16:00:00"},
            {"sport": "NFL", "market_id": 102, "pkey": bp.player_key("Joe Burrow"), "line": 245.5,
             "rec_side": "under", "prob": 0.52, "bet_rating": 2, "fetched_at": "2026-12-20T11:00:00"}]
    idx = bp.lookup_index(rows, {"NFL": {"102": "Pass Yds"}})
    card = {"sport": "NFL", "market": "Pass Yds", "selection": "Joe Burrow", "point": 245.5, "side": "Over"}
    assert bp.card_note(card, idx) == "BettingPros: Over 58% · 4/5 (agrees)"          # latest fetch wins
    assert "other way" in bp.card_note({**card, "side": "Under"}, idx)
    assert bp.card_note({**card, "point": 249.5}, idx) == ""                           # different line
    assert bp.card_note(card, bp.lookup_index(rows, {})) == ""                         # unmapped id


def test_job_discovery_keeps_ids_that_answer():
    import bp_pull
    old, old_sports = _env("test-not-a-key"), bp_pull.SPORTS
    bp_pull.SPORTS = ["NFL"]
    try:
        store, posts = {}, []
        def fetch(sport, mid, key):
            if mid == 102:
                return {"props": [{"market_id": 102, "participant": {"name": f"QB {i}"},
                                   "over": {"line": 220.5 + i}, "projection": {}} for i in range(8)]}
            return {"props": []}
        out = bp_pull.run(now=datetime(2026, 12, 20, 4, 30, tzinfo=timezone.utc), fetch=fetch,
                          sb=lambda *a, **k: posts.append(a) or [], setting=store.get,
                          save_setting=store.__setitem__, discover="NFL:100-104")
        assert out["requests"] == 5                      # probed once each, not fetched twice
        assert store[bp.SETTING_MARKETS] == {"NFL": [102]}
        assert store[bp.SETTING_DISCOVERY]["NFL"] == {"100": 0, "101": 0, "102": 8, "103": 0, "104": 0}
    finally:
        _restore(old)
        bp_pull.SPORTS = old_sports


def test_settings_saved_as_text_are_read_as_dicts():
    """props_settings handed these back as JSON text on Dec 20; the probe crashed on it."""
    assert bp.as_obj('{"day": "2026-12-20", "used": 37}') == {"day": "2026-12-20", "used": 37}
    assert bp.as_obj("not json") == {} and bp.as_obj(None) == {} and bp.as_obj([1]) == {}
    assert bp.budget_left(bp.as_obj('{"day": "2026-12-20", "used": 89}'), "2026-12-20") == 1
    import bp_pull
    old = _env("test-not-a-key")
    try:
        store = {bp.SETTING_DISCOVERY: '{"NFL": {"100": 20}}', bp.SETTING_MARKETS: '{"NFL": [100]}',
                 bp.SETTING_BUDGET: '{"day": "2026-12-20", "used": 37}'}
        out = bp_pull.run(now=datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc),
                          fetch=lambda s, m, k: {"props": []}, sb=lambda *a, **k: [],
                          setting=store.get, save_setting=store.__setitem__, discover="NFL:103-104")
        assert out["requests"] >= 2
        assert store[bp.SETTING_BUDGET]["used"] == 37 + out["requests"]
    finally:
        _restore(old)


def test_job_pages_until_a_short_page():
    import bp_pull
    old, old_sports = _env("test-not-a-key"), bp_pull.SPORTS
    bp_pull.SPORTS = ["NFL"]
    try:
        pages = []
        def fetch(sport, mid, key, page=None):
            pages.append(page or 1)
            n = 100 if (page or 1) == 1 else 7
            return {"props": [{"market_id": mid, "participant": {"name": f"P{page}-{i}"},
                               "over": {"line": 50.5}, "projection": {}} for i in range(n)]}
        store = {bp.SETTING_MARKETS: {"NFL": [103]}}
        out = bp_pull.run(now=datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc), fetch=fetch,
                          sb=lambda *a, **k: [], setting=store.get, save_setting=store.__setitem__)
        assert pages == [1, 2] and out["requests"] == 2 and out["saved"] == 107
    finally:
        _restore(old)
        bp_pull.SPORTS = old_sports


def test_slate_date_is_eastern_and_rolls_over_at_nine():
    u = lambda h, m=0, d=20: datetime(2026, 12, d, h, m, tzinfo=timezone.utc)
    assert bp.slate_date(u(4, 50)) == "2026-12-20"     # 11:50 PM Sat ET -> Sunday's games
    assert bp.slate_date(u(16, 17)) == "2026-12-20"    # 11 AM Sun
    assert bp.slate_date(u(23, 17)) == "2026-12-20"    # 6 PM Sun: still Sunday night's games
    assert bp.slate_date(u(2, 30, 21)) == "2026-12-21" # 9:30 PM Sun -> Monday


def test_scheduled_nfl_pull_includes_receptions():
    import pull
    assert "player_receptions" in pull.sched_markets("NFL")
