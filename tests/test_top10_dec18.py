"""Dec 18 2026 top-10 round: long-shot percent bug, Record profit chart,
Tonight credit line, slip-bar Place bet."""
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402
import logutil  # noqa: E402
import pricing  # noqa: E402
import ui_panels  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _near(a, b):
    return a is not None and abs(a - b) < 1e-9


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


# ---------- 1. long shots: percent fields under 1% ----------

def test_pct_prob_reads_percent_fields_as_percent():
    assert _near(core._pct_prob(0.7), 0.007)         # +9900 long shot: 0.7%, not 70%
    assert _near(core._pct_prob(55.2), 0.552)
    assert core._pct_prob(0) is None
    assert core._pct_prob(100) is None
    assert core._pct_prob(float("nan")) is None
    assert core._pct_prob("x") is None
    assert core._pct_prob(None) is None


def test_market_anchor_long_shot_is_under_one_percent():
    # The Dec 16-17 college moneylines: books had the dog at ~1%, the
    # row stored 0.7 (percent) and the anchor read it as 70%.
    assert _near(core.market_anchor({"prob_market": 0.7}), 0.007)
    assert _near(core.market_anchor({"market_prob": 0.4}), 0.004)
    assert _near(core.market_anchor({"prob": 62.5}), 0.625)
    assert _near(core.market_anchor({"prob_market": None, "market_prob": 48.0}), 0.48)
    assert core.market_anchor({}) is None


def test_long_shot_ev_is_sane_after_fix():
    p = core.market_anchor({"prob_market": 0.7})
    ev = (p * pricing.decimal(9900) - 1) * 100
    assert -40 < ev < 0          # was +6,900% with p read as 0.7


def test_profile_stamp_uses_percent_readers():
    src = _src("core.py")
    body = src[src.index("def _stamp_profile("):src.index("stamp_canonical(r)\n    _refresh_price_risk(r)")]
    assert "anchor_p = market_anchor(r)" in body
    assert 'raw = _pct_prob((r.get("model") or {}).get("prob"))' in body
    assert "_finite_prob(r.get(\"prob_market\"))" not in body


def test_prob_meta_sim_prob_is_percent():
    src = _src("core.py")
    assert 'sim_p = _pct_prob(sim.get("prob"))' in src
    assert '"raw_sim_prob": _pct_prob((r.get("sim") or {}).get("prob"))' in src


# ---------- 6. profit chart ----------

def _pick(day, sport, result, price=-110):
    return {"commence_time": f"{day}T23:30:00+00:00", "sport": sport,
            "result": result, "price": price}


def test_profit_by_day_runs_per_sport_and_carries_flat():
    today = datetime.now(timezone.utc).date()
    d1 = (today - timedelta(days=3)).isoformat()
    d2 = (today - timedelta(days=2)).isoformat()
    rows = [_pick(d1, "NBA", "win", 100), _pick(d1, "NBA", "loss"),
            _pick(d2, "NHL", "win", 150), _pick(d2, "NBA", "push"),
            _pick(d2, "NBA", "void"), {"result": "win"}, "junk"]
    days, series = ui_panels.profit_by_day(rows)
    assert days == [d1, d2]
    assert series["NBA"] == [0.0, 0.0]          # +1 then -1, flat on day 2
    assert series["NHL"] == [0.0, 1.5]


def test_profit_by_day_uses_eastern_game_day():
    # 00:30Z on the 10th is 7:30 PM ET on the 9th.
    today = datetime.now(timezone.utc).date()
    d = today - timedelta(days=5)
    rows = [{"commence_time": f"{d.isoformat()}T00:30:00+00:00", "sport": "NBA",
             "result": "loss", "price": -110}]
    days, _ = ui_panels.profit_by_day(rows)
    assert days == [(d - timedelta(days=1)).isoformat()]


def test_profit_by_day_skips_unpriced_picks_on_both_outcomes_and_empty():
    assert ui_panels.profit_by_day([]) == ([], {})
    d = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    days, series = ui_panels.profit_by_day([_pick(d, "NFL", "win", None),
                                            _pick(d, "NFL", "loss", None),
                                            _pick(d, "NFL", "loss")])
    assert series["NFL"] == [-1.0]


def test_profit_by_day_window_is_60_eastern_dates():
    import ui_panels as _up
    today = datetime.now(_up._et()).date()
    # Noon UTC keeps the Eastern date the same as the UTC date.
    rows = [{"commence_time": f"{(today - timedelta(days=n)).isoformat()}T17:00:00+00:00",
             "sport": "NBA", "result": "loss", "price": -110} for n in (59, 60)]
    days, series = ui_panels.profit_by_day(rows, days=60)
    assert days == [(today - timedelta(days=59)).isoformat()] and series["NBA"] == [-1.0]
    assert ui_panels.profit_by_day(rows[1:], days=60) == ([], {})


def test_record_draws_profit_chart_for_highlights():
    src = _src("app.py")
    assert "ui_panels.profit_by_day(" in src
    assert 'done["verdict"].isin(["PLAY", "HIGH"])' in src
    assert "st.line_chart(_pf" in src


# ---------- 7. credit line on Tonight ----------

def test_credit_line_budget_and_left():
    cov = {"credits_left": 2900, "min_credits": 1500,
           "pace": {"budget": 140, "spent": 60, "resets": "2027-01-01",
                    "reset_day_known": False}}
    line = logutil.credit_line(cov)
    assert line.startswith("🎟️ Odds credits: 2,900 left · today's budget 140, 60 used")
    assert "within 90 minutes skip the daily budget but still need credits above the 1,500 reserve" in line


def test_credit_line_paused_under_floor_and_live_count_wins():
    cov = '{"credits_left": 2000, "min_credits": 1500, "pace": {"resets": "2027-01-01", "reset_day_known": true}}'
    line = logutil.credit_line(cov, credits_left=1268)
    assert "1,268 left" in line
    assert "paused under 1,500 until your plan refills (Jan 1)" in line


def test_credit_line_newer_balance_wins_and_used_matches_it():
    cov = {"at": "2026-12-18T15:00:00+00:00", "credits_left": 1200, "min_credits": 1500,
           "pace": {"budget": 140, "spent": 60, "resets": "2027-01-01"}}
    now = "2026-12-18T16:00:00+00:00"
    # The scheduled pull is newer than the scan: its balance (and pause) show.
    line = logutil.credit_line(cov, credits_left=2000, credits_at="2026-12-18T14:00:00+00:00", now=now)
    assert "1,200 left" in line and "paused under 1,500" in line and "60 used by" not in line
    # The scan is newer: its balance shows, and "used" says where it came from.
    cov["credits_left"] = 2940
    line = logutil.credit_line(cov, credits_left=2900, credits_at="2026-12-18T15:30:00+00:00", now=now)
    assert "2,900 left" in line and "60 used by the last scheduled pull" in line


def test_credit_line_hides_yesterdays_budget():
    cov = {"at": "2026-12-18T04:00:00+00:00", "credits_left": 2900,   # 11 PM ET Dec 17
           "pace": {"budget": 140, "spent": 60}}
    line = logutil.credit_line(cov, now="2026-12-18T14:00:00+00:00")
    assert line == "🎟️ Odds credits: 2,900 left"
    line = logutil.credit_line(cov, now="2026-12-18T04:30:00+00:00")
    assert "today's budget 140, 60 used" in line


def test_credit_line_empty_and_junk():
    assert logutil.credit_line(None) == ""
    assert logutil.credit_line("not json") == ""
    assert logutil.credit_line({"credits_left": "x"}) == ""
    assert logutil.credit_line({}, credits_left="—") == ""


def test_pull_saves_its_floor_and_tonight_shows_line():
    assert 'coverage["min_credits"] = MIN_CREDITS' in _src(os.path.join("jobs", "pull.py"))
    assert "_lu.credit_line(_cov, res.get(\"credits\")," in _src("app.py")
    assert 'credits_at=st.session_state.get("res_at")' in _src("app.py")


# ---------- 8. Place bet from the slip bar ----------

def test_slip_bar_has_place_bet_that_opens_form_first():
    src = _src("app.py")
    bar = src[src.index("def slip_bar("):src.index("CHECK_NAMES = {")]
    assert 'key="slip_place_bet"' in bar and "on_click=_open_place_bet" in bar
    assert "st.session_state.place_bet_first = True" in bar
    tab = src[src.index("def parlay_tab("):src.index("def place_bet_ui(")]
    assert 'st.session_state.pop("place_bet_first", False)' in tab
    # Form shows once: on top when asked, otherwise in its usual place.
    assert len(re.findall(r"place_bet_ui\(legs, dec, book\)", tab)) == 2
    assert "if not place_first:\n        place_bet_ui(legs, dec, book)" in tab
