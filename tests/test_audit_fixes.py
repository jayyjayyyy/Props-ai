"""Audit-fix bundle: NaN guards, backfill anchoring/refresh, watchlist
dedupe + cadence, bankroll, Kalshi tiers, model override/prior.
Run: python tests/test_audit_fixes.py"""
import json
import math
import os
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import auto_backfill as ab  # noqa: E402
import bankroll as bk  # noqa: E402
import kalshi_client as kc  # noqa: E402
import learn  # noqa: E402
import validation  # noqa: E402
import watchlist as wl  # noqa: E402

NAN = float("nan")


def test_nan_probabilities_fall_through():
    assert validation._p({"p_canonical": NAN, "p_cal": NAN, "prob": 0.6}) == 0.6
    assert validation._p({"p_canonical": NAN, "book_probs": {"_meta_p_canonical": 0.7},
                          "prob": 0.6}) == 0.7
    assert validation._p({"prob": NAN}) is None
    assert validation.metrics([(NAN, 1), (0.9, 1), (0.1, 0)])["n"] == 2
    rows = [{"sport": "NBA", "market": "Points", "side": "Over", "prob": 0.6,
             "p_canonical": NAN, "model_prob": NAN, "market_prob": NAN,
             "result": "win" if i % 2 else "loss",
             "commence_time": f"2026-01-{(i % 28) + 1:02d}T00:00:00Z",
             "pick_key": f"k{i}"} for i in range(60)]
    rep = validation.walk_forward(rows)
    assert rep["overall"]["n"] > 0 and rep["recalibrated_rows"] == 0
    assert learn.calibrated(NAN, NAN, "NBA", "Points") is None
    assert learn.calibrated(NAN, 0.55, "NBA", "Points") == 0.55
    assert learn.calibrated(0.8, NAN, "NBA", "Points") > 0.5
    learn.fit([{"sport": "NBA", "market": "Points", "side": "Over",
                "model_prob": NAN, "prob": 0.6, "market_prob": NAN,
                "result": "win" if i % 2 else "loss"} for i in range(30)])
    assert math.isfinite(learn.calibrated(0.6, 0.5, "NBA", "Points"))
    learn.STATE.update(models={}, sport_models={}, global_model=None)


def _harness(marker=None, fail=(), budget=100, step=0, refresh=False):
    store = {ab.MARKER_KEY: json.dumps(marker)} if marker else {}
    calls, t = [], [0.0]

    def clock():
        t[0] += step
        return t[0]

    def chunk(league, end):
        unit = f"{league}:{(date(2026, 12, 14) - end).days // 7}"
        calls.append((unit, end))
        return {league: {"games": 1, "player_rows": 1,
                         "failures": 1 if unit in fail else 0}}

    def prior(unit="prior"):
        calls.append((unit, None))
        if unit in fail:
            raise RuntimeError("boom")
        return 591

    def refresh_chunk(league, end, days=2):
        calls.append((f"refresh:{league}", end))
        return {league: {"games": 2, "failures": 1 if f"refresh:{league}" in fail else 0}}

    done = ab.maybe_run(store.get, store.__setitem__, chunk, prior,
                        budget_s=budget, clock=clock, today=date(2026, 12, 15),
                        log=lambda *a: None,
                        run_refresh=refresh_chunk if refresh else None)
    return store, calls, done


def test_backfill_yesterday_anchor_skip_and_budget():
    store, calls, done = _harness()
    m = json.loads(store[ab.MARKER_KEY])
    assert m["anchor"] == "2026-12-14"  # yesterday ET, never today
    assert dict(calls)["NBA:0"] == date(2026, 12, 14)
    assert len(done) == len(ab.work_units())
    # A failed chunk is skipped, the rest still run, failure retries later.
    store, calls, done = _harness(fail={"NBA:0", "prior"})
    assert "NBA:0" not in done and "prior" not in done
    assert "NHL:0" in done and len(done) == len(ab.work_units()) - 2
    # Invalid marker date resets instead of wedging forever.
    store, calls, done = _harness(marker={"anchor": "not-a-date", "done": ab.work_units()})
    assert len(done) == len(ab.work_units())
    # Future/today anchor re-does only the newest week.
    marker = {"anchor": "2026-12-15", "done": ab.work_units()}
    store, calls, done = _harness(marker=marker)
    assert {u for u, _ in calls} == {f"{lg}:0" for lg in ab.LEAGUES}
    assert json.loads(store[ab.MARKER_KEY])["anchor"] == "2026-12-14"
    # Budget is checked before starting a chunk.
    store, calls, done = _harness(budget=0)
    assert calls == [] and done == []


def test_rolling_refresh_daily_marker():
    # Backfill complete through Dec 12; today Dec 15, so the rolling
    # refresh owes each league through yesterday (Dec 14).
    full = {"anchor": "2026-12-12", "done": ab.work_units()}
    store, calls, done = _harness(marker=full, refresh=True,
                                  fail={"refresh:NHL"})
    assert "refresh:NBA" in done and "refresh:NHL" not in done
    assert dict(calls)["refresh:NBA"] == date(2026, 12, 14)
    # Same day again: only the failed league retries.
    store2 = dict(store)
    calls2 = []
    done2 = ab.maybe_run(store2.get, store2.__setitem__,
                         lambda lg, end: {lg: {"failures": 0}},
                         lambda: 0, today=date(2026, 12, 15),
                         log=lambda *a: None,
                         run_refresh=lambda lg, end, days=2: calls2.append(lg) or
                         {lg: {"games": 1, "failures": 0}})
    assert calls2 == ["NHL"] and done2 == ["refresh:NHL"]


def test_watchlist_dedupe_and_cadence():
    entry = {"event_id": "e1", "market": "Points", "selection": "J. Star",
             "side": "Over", "point": 24.5, "active": True}
    posts = []

    def sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return [dict(entry, id=7)]
        posts.append(json)
        return json
    assert wl.add_entry(sb, dict(entry))[0]["id"] == 7 and posts == []
    assert wl.add_entry(sb, {**entry, "point": 25.5}) and len(posts) == 1
    # Clicked-only: no 30m cadence far from start; closing window yes.
    assert not wl.pull_due("e1", 300, 60, {"e1"}, set())
    assert wl.pull_due("e1", 80, 30, {"e1"}, set())
    assert wl.pull_due("e1", 300, 60, set(), {"e1"})  # watchlisted keeps cadence
    assert wl._num(NAN) is None


def test_bankroll_nan_and_zero():
    assert bk.normalize([{"stake": NAN, "game": "A"}]) == []
    assert bk.candidate_warnings([], [{"game": "A", "selection": "X"}], NAN,
                                 bk.parse_config(None)) == []
    errs = bk.config_errors({**bk.DEFAULTS, "bankroll": 0})
    assert errs and "Bankroll" in errs[0]
    assert bk.config_errors({**bk.DEFAULTS, "unit_dollars": NAN})
    assert not bk.is_saved_config(None)
    assert bk.is_saved_config(json.dumps(bk.DEFAULTS))
    assert bk.parse_config({"bankroll": NAN})["bankroll"] == 1000


def _q(**kw):
    base = {"market": "Points", "kind": "player", "player": "John Smith",
            "team": "", "line": 24.5, "yes_ask": 0.55, "no_ask": 0.50,
            "yes_depth": 100, "no_depth": 100, "ticker": "T1"}
    return {**base, **kw}


def test_kalshi_exact_tier_and_team_total_identity():
    row = {"market": "Points", "side": "Over", "point": 24.5,
           "selection": "John Smith", "home": "Boston Celtics",
           "away": "New York Knicks"}
    quotes = [_q(player="J Smith", yes_ask=0.40, ticker="FUZZY"),
              _q(player="John Smith", yes_ask=0.55, ticker="EXACT")]
    assert kc.match_quote(row, quotes)["ticker"] == "EXACT"
    abbr = {"Boston Celtics": "BOS", "New York Knicks": "NYK"}
    trow = {"market": "Team Total", "side": "Over", "point": 110.5,
            "selection": "Boston Celtics", "home": "Boston Celtics",
            "away": "New York Knicks"}
    anon = _q(market="Team Total", kind="team", player="", team="",
              line=110.5, yes_ask=0.40, ticker="KX-26DEC15BOSNYK-A")
    named = _q(market="Team Total", kind="team", player="", team="Celtics",
               line=110.5, yes_ask=0.55, ticker="KX-26DEC15BOSNYK-B")
    got = kc.match_quote(trow, [anon, named], abbr)
    assert got is not None and got["ticker"].endswith("-B")


def test_model_override_weight_and_prior_hook():
    import model
    assert model.BASE_W["override"] == 0.9  # not diluted to 0.12 by stack rebuild
    mu, detail = model.nba_prior_mu("NBA", "Marcus Smart", "Points", 12.0, 5, False)
    assert detail and 12.0 > mu > 579 / 62  # pulled toward 2025 prior
    assert model.nba_prior_mu("NBA", "Marcus Smart", "Points", 12.0, 5, True) == (12.0, None)
    assert model.nba_prior_mu("NBA", "Marcus Smart", "Points", 12.0, 15, False) == (12.0, None)
    assert model.nba_prior_mu("NHL", "Marcus Smart", "Points", 12.0, 5, False) == (12.0, None)
    # Override survives the stack blend rebuild (a big spread's blowout cut
    # triggers the stack; pace is shown only since Dec 17 and does not).
    games = [{"id": str(i), "date": f"2026-12-{(20 - i):02d}T00:00Z",
              "home": i % 2 == 0, "opp_id": "9", "opp": "NYK",
              "away": i % 2 == 1, "stats": {"points": str(20 + (i % 5) * 2)},
              "nums": {"minutes": 32.0}} for i in range(15)]
    base = model.evaluate("NBA", "1", "Test Player", "F", "Points", 23.5,
                          "Over", games=games, spread=-20.0, game_time="2026-12-21T00:00Z")
    more = model.evaluate("NBA", "1", "Test Player", "F", "Points", 23.5,
                          "Over", games=games, spread=-20.0, game_time="2026-12-21T00:00Z", minutes=40)
    assert any(c["key"] == "stack" for c in more["checks"])
    assert more["prob"] > base["prob"] + 3  # 0.9 weight, not diluted to 0.12


def test_core_prob_meta_and_notify_status():
    import core
    r = {"sport": "NBA", "market": "Points", "side": "Over", "prob": 60,
         "p_cal": 0.62, "sim": {"prob": 58, "src": "full rosters", "cal_bucket": "pts"}}
    meta = core.prob_meta(r)
    assert meta["_meta_p_canonical"] == 0.62
    assert meta["_meta_raw_sim_prob"] == 0.58
    assert meta["_meta_cal_key"] == "NBA|Points|Over"
    assert core.canonical_prob({"p_canonical": NAN, "prob": 55}) == 0.55
    # notify: HTTP failure -> False (so last_alert_at is not stamped)
    class Resp:
        def raise_for_status(self):
            raise RuntimeError("500")
    old_topic, old_post = core.NTFY_TOPIC, core.requests.post
    core.NTFY_TOPIC = "topic"
    core.requests.post = lambda *a, **k: Resp()
    try:
        assert core.notify("t", "b") is False
    finally:
        core.NTFY_TOPIC, core.requests.post = old_topic, old_post


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("audit fixes tests passed")
