import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import close_shots  # noqa: E402

NOW = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)
LATER = (NOW + timedelta(hours=2)).isoformat()


def _row(pick, prob, gates, verdict="NO", pcs=None, price=-150, need=None, when=LATER):
    g = {k: (v, f"{k} reason · more") for k, v in gates.items()}
    return {"pick": pick, "prob": prob, "verdict": verdict, "gates": g, "price": price,
            "price_needed": need, "commence_time": when, "profile_checks": pcs or []}


ALL = {"Lineup": "pass", "Price": "pass", "Matchup": "pass", "Situation": "pass", "Risk": "pass"}


def test_fewest_misses_first_then_waiting_then_price_fixable():
    rows = [
        _row("two other", 70, {**ALL, "Situation": "fail", "Matchup": "fail"}),
        _row("one price far", 60, {**ALL, "Price": "fail"}, price=-200, need="-140"),
        _row("one price near", 58, {**ALL, "Price": "fail"}, price=-150, need="-140"),
        _row("one other", 75, {**ALL, "Situation": "fail"}),
        _row("waiting", 55, {**ALL, "Lineup": "pending"}, verdict="PENDING"),
    ]
    got = [r["pick"] for r in close_shots.rank(rows, now=NOW)]
    assert got == ["waiting", "one price near", "one price far", "one other", "two other"], got
    near = close_shots.rank(rows, now=NOW)[1]["_close"]
    assert near["kind"] == "price" and 0 < near["gap"] < 3


def test_plays_losers_started_games_outs_and_long_shots_are_left_out():
    rows = [
        _row("play", 70, ALL, verdict="PLAY"),
        _row("under 50", 45, {**ALL, "Price": "fail"}),
        _row("started", 70, {**ALL, "Price": "fail"}, when=(NOW - timedelta(minutes=5)).isoformat()),
        _row("out", 70, {**ALL, "Lineup": "fail"}, verdict="OUT"),
        _row("out but NO", 70, {**ALL, "Lineup": "fail"}),
        _row("keeper", 61, {**ALL, "Matchup": "fail"}),
    ]
    assert [r["pick"] for r in close_shots.rank(rows, now=NOW)] == ["keeper"]


def test_profile_checks_count_once_and_shown_only_checks_do_not():
    pcs = [{"label": "Price", "status": "fail", "blocks": True, "detail": "dup of the gate"},
           {"label": "Model floor", "status": "fail", "blocks": True, "detail": "Calibrated 59% vs 70% floor"},
           {"label": "Last 5", "status": "fail", "blocks": False, "detail": "shown only"}]
    r = _row("x", 62, {**ALL, "Price": "fail"}, pcs=pcs)
    ms = close_shots.misses(r)
    assert [m[0] for m in ms] == ["Price", "Model floor"]
    assert close_shots.kind(ms) == "other"
    kal = _row("k", 62, ALL, pcs=[{"label": "Kalshi ask", "status": "fail", "blocks": True}])
    assert close_shots.kind(close_shots.misses(kal)) == "price"


def test_price_gap_and_short_detail_are_safe_on_odd_values():
    assert close_shots.price_gap({"price": -150, "price_needed": "-140"}) > 0
    assert close_shots.price_gap({"price": 110, "price_needed": "+120"}) > 0
    assert close_shots.price_gap({"price": -130, "price_needed": "-140"}) == 0
    assert close_shots.price_gap({"price": None, "price_needed": "-140"}) is None
    assert close_shots.price_gap({"price": -150, "price_needed": "n/a"}) is None
    assert close_shots.short_detail("needs -139 or better · bar raised") == "needs -139 or better"
    assert close_shots.short_detail("x" * 300).endswith("…")
    assert close_shots.rank([None, "row", {"verdict": "NO", "prob": "nan"}], now=NOW) == []


def test_close_shots_is_a_section_and_routing_is_by_name():
    src = open(os.path.join(ROOT, "app.py")).read()
    nav = src[src.index("PAGES = {"):]
    assert '"🎯 Close shots"' in nav.split("}")[0]  # a view on the Games page
    assert "SECTIONS[1]" not in nav and 'section == "🎯 Close shots":' in nav
    assert "close_shots_tab(sport, min_prob)" in nav


def test_waiting_checks_do_not_count_against_a_close_shot():
    pcs = [{"label": "Close to tip", "status": "pending", "blocks": True, "detail": "Early board"},
           {"label": "Data freshness", "status": "fail", "blocks": True, "detail": "old quote"}]
    r = _row("early", 64, ALL, pcs=pcs)
    ms = close_shots.misses(r)
    assert close_shots.hard(ms) == [] and close_shots.kind(ms) == "wait"
    one = _row("one real", 66, {**ALL, "Matchup": "fail"})
    assert [x["pick"] for x in close_shots.rank([one, r], now=NOW)] == ["early", "one real"]
    many = [_row(f"r{i}", 55 + i / 10, {**ALL, "Price": "fail"}) for i in range(60)]
    assert len(close_shots.rank(many, now=NOW, limit=40)) == 40


def test_header_keeps_last_nights_slate_until_6am_and_empty_board_links_close_shots():
    from zoneinfo import ZoneInfo
    src = open(os.path.join(ROOT, "app.py")).read()
    fn = src[src.index("def slate_night("):src.index("_night = slate_night()")]
    ns = {"datetime": datetime, "timedelta": timedelta, "LOCAL_TZ": ZoneInfo("America/New_York")}
    exec(fn, ns)
    et = ZoneInfo("America/New_York")
    assert ns["slate_night"](datetime(2026, 12, 19, 0, 30, tzinfo=et)).day == 18
    assert ns["slate_night"](datetime(2026, 12, 19, 7, 0, tzinfo=et)).day == 19
    assert '_go_section, args=("🎯 Close shots",)' in src


def test_compact_cards_name_a_few_missed_checks_and_count_the_rest():
    import html
    src = open(os.path.join(ROOT, "app.py")).read()
    import ui_guard
    ns = {"ui_guard": ui_guard, "_esc": html.escape, "ui_panels": None}
    head = src[src.index("ICON_FALLBACK = {"):src.index("def gates_why_html(")]
    pre = src[src.index("GATES = ") if "GATES = " in src else 0:0]
    exec("GATES = ['Lineup', 'Price', 'Matchup', 'Situation', 'Risk']\n"
         "GATE_ICON = {'pass': '✅', 'fail': '❌', 'pending': '⏳', 'caution': '⚠️', 'na': '➖'}\n" + head, ns)
    ns["ui_guard"].render_row = ns["ui_guard"].render_row
    r = {"gates": {"Lineup": ["pass", ""], "Price": ["fail", ""], "Matchup": ["fail", ""],
                   "Situation": ["pass", ""], "Risk": ["fail", ""]},
         "profile_checks": [{"label": f"Check {i}", "status": "fail"} for i in range(8)]
         + [{"label": "Price", "status": "fail"}, {"label": "Close to tip", "status": "pending"}],
         "prob": 60, "pick": "x", "market": "Points"}
    out = ns["gates_html"](r, detail=False)
    assert out.count("g-prof") == 3 and "+6 more" in out and ">❌ Price<" not in out.replace("❌ Price</span>", "", 1)
    assert ns["gates_html"]({**r, "_close": {}}, detail=False) == ""


def test_data_warning_names_feeds_in_plain_words():
    import ui_panels
    assert ui_panels.FEED_NAMES["core._espn_day_fetch"] == "ESPN scores"
    src = open(os.path.join(ROOT, "ui_panels.py")).read()
    assert 'lstrip("_")' in src
    app = open(os.path.join(ROOT, "app.py")).read()
    assert "set yours below / in" not in app
