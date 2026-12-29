"""Audit fixes: empty-box grading, live retry, stat-correction reconcile,
chip labels, auto-pull cooldown, HTML escaping, board cache, Polymarket pages."""
import ast
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import live_scores as ls  # noqa: E402
import polymarket_combos as px  # noqa: E402
import ui_guard  # noqa: E402

APP = Path(ROOT, "app.py").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def _app_fn(name, end, extra=None):
    ns = {"ui_guard": ui_guard, "_esc": lambda x: str(x).replace("&", "&amp;").replace(
        "<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"),
          "H": lambda html: " ".join(line.strip() for line in html.splitlines() if line.strip()),
          "LEAN_COL": {"Top play": "#4ade80", "Solid play": "#4ade80"},
          "ring": lambda *a, **k: "<svg></svg>",
          "read_strip": lambda r: "",
          **(extra or {})}
    exec(APP[APP.index(f"def {name}("):APP.index(f"def {end}(")], ns)
    return ns[name]


# ---------- 1. empty box must not close the board ----------

def _board_rows():
    return [
        {"market": "Points", "selection": "Jalen Brunson", "side": "Over",
         "point": 25.5, "prob": 52.0, "price": -110, "book": "fanduel", "verdict": "NO"},
        {"market": "Game Total", "selection": "Over", "side": "Over",
         "point": 210.5, "prob": 51.0, "price": -110, "book": "fanduel", "verdict": "NO"},
    ]


def _grade_boards(box, rows=None, patches=None, saved=None):
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    board = {"event_id": "ev1", "sport": "NBA", "home_team": "Knicks",
             "away_team": "Celtics", "commence_time": start, "pulled_at": start,
             "rows": rows if rows is not None else _board_rows()}
    patches = patches if patches is not None else []
    saved = saved if saved is not None else []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            return [board]
        if method == "POST" and table == "props_outcomes":
            saved.extend(json or [])
        if method == "PATCH" and table == "props_board":
            patches.append(json)
        return None

    comp = {"status": {"type": {"completed": True}}, "competitors": [
        {"team": {"displayName": "Knicks"}, "homeAway": "home", "score": "112"},
        {"team": {"displayName": "Celtics"}, "homeAway": "away", "score": "105"}]}
    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a: ({"id": "e1"}, comp)
    core.box_stats = box
    try:
        return core.grade_boards(), patches, saved
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old


def test_empty_box_does_not_stamp_graded_at():
    (games, n), patches, saved = _grade_boards(lambda *a: {})
    assert games == 0
    assert patches == []  # board stays open for a later sweep
    # Team markets can still land in outcomes; player props must not close the board.
    assert all(row.get("market") in core.TEAM_MARKETS for row in saved)


def test_full_box_still_stamps_graded_at():
    (games, n), patches, saved = _grade_boards(
        lambda *a: {core.pkey("Jalen Brunson"): {"points": "31", "minutes": "34", "__played": "1"}})
    assert games == 1 and n >= 1
    assert patches and patches[0].get("graded_at")
    assert any(row.get("selection") == "Jalen Brunson" for row in saved)


def test_team_only_board_grades_without_a_box():
    rows = [_board_rows()[1]]
    (games, n), patches, saved = _grade_boards(lambda *a: {}, rows=rows)
    assert games == 1 and n == 1
    assert patches and patches[0].get("graded_at")


def test_trim_keeps_rows_until_player_props_are_in_outcomes():
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    patches = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board" and params.get("select") == "event_id":
            return [{"event_id": "partial"}]
        if method == "GET" and table == "props_outcomes":
            return [{"pick_key": "total", "market": "Game Total"}]
        if method == "GET" and table == "props_board":
            return [{"rows": _board_rows()}]
        if method == "PATCH":
            patches.append((table, params, json))
            return None
        raise AssertionError((method, table, params))

    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    try:
        assert core.trim_graded_boards(now=now) == 0
    finally:
        core.sb, core.SB_ON = old
    assert patches == []


def test_player_props_unscored_helper():
    props = _board_rows()
    assert core._player_props_unscored(props, {}) is True
    assert core._player_props_unscored(props, {"e1": {}}) is True
    assert core._player_props_unscored(props, {"e1": {"jalenbrunson": {"points": "31"}}}) is False
    assert core._player_props_unscored([props[1]], {}) is False


# ---------- 2. live grade_now retries soft misses ----------

class _Immediate(threading.Thread):
    def start(self):
        self.run()


def _reset_live_grade():
    ls._GRADED.clear()
    ls._GRADING.clear()
    ls._GRADE_RETRY_AT.clear()


def test_grade_now_does_not_pin_soft_misses():
    _reset_live_grade()
    calls = []
    old = core.SB_ON, core.grade_boards, ls.threading.Thread, ls.GRADE_RETRY_S
    core.SB_ON = True
    core.grade_boards = lambda **k: calls.append(k) or (0, 0)
    ls.threading.Thread = _Immediate
    ls.GRADE_RETRY_S = 60
    try:
        assert ls.grade_now("evt-soft") is True
        assert "evt-soft" not in ls._GRADED
        assert ls.grade_now("evt-soft") is False  # cooldown
        ls._GRADE_RETRY_AT["evt-soft"] = time.time() - 1
        assert ls.grade_now("evt-soft") is True  # retry after cooldown
        assert len(calls) == 2
    finally:
        core.SB_ON, core.grade_boards, ls.threading.Thread, ls.GRADE_RETRY_S = old
        _reset_live_grade()


def test_grade_now_pins_only_after_a_board_closes():
    _reset_live_grade()
    old = core.SB_ON, core.grade_boards, ls.threading.Thread
    core.SB_ON = True
    core.grade_boards = lambda **k: (1, 12)
    ls.threading.Thread = _Immediate
    try:
        assert ls.grade_now("evt-ok") is True
        assert "evt-ok" in ls._GRADED
        assert ls.grade_now("evt-ok") is False
    finally:
        core.SB_ON, core.grade_boards, ls.threading.Thread = old
        _reset_live_grade()


def test_grade_now_retries_after_an_exception():
    _reset_live_grade()
    old = core.SB_ON, core.grade_boards, ls.threading.Thread, ls.GRADE_RETRY_S
    core.SB_ON = True

    def boom(**k):
        raise RuntimeError("espn down")

    core.grade_boards = boom
    ls.threading.Thread = _Immediate
    ls.GRADE_RETRY_S = 60
    try:
        assert ls.grade_now("evt-err") is True
        assert "evt-err" not in ls._GRADED
        assert ls.grade_now("evt-err") is False
    finally:
        core.SB_ON, core.grade_boards, ls.threading.Thread, ls.GRADE_RETRY_S = old
        _reset_live_grade()


# ---------- 3. ESPN corrections reach bets and tickets ----------

def test_recheck_reconciles_placed_bets_and_tickets():
    patches = []
    bets = [{"id": 9, "pick_key": "Ryan Rollins|Over", "result": "loss",
             "sport": "NBA", "event_id": "e1", "game": "A @ H",
             "commence_time": NOW.isoformat(), "market": "Assists",
             "selection": "Ryan Rollins", "side": "Over", "point": 4.5,
             "price": -110, "book": "fd"}]
    tickets = [{"id": 3, "result": "loss", "legs": [
        {"pick_key": "Ryan Rollins|Over"}, {"pick_key": "other|Over"}]}]
    picks = {"Ryan Rollins|Over": "loss", "other|Over": "win"}

    def sb(method, table, params=None, json=None, **k):
        params = params or {}
        if method == "PATCH":
            patches.append((table, dict(params), dict(json or {})))
            if table == "props_picks" and json:
                key = params.get("pick_key", "")[3:]
                picks[key] = json.get("result")
            return None
        if table == "props_board":
            return [{"event_id": "e1", "sport": "NBA", "home_team": "H", "away_team": "A",
                     "commence_time": (NOW - timedelta(days=1)).isoformat()}]
        if table == "props_outcomes":
            return [{"pick_key": "Ryan Rollins|Over", "market": "Assists",
                     "selection": "Ryan Rollins", "side": "Over", "point": 4.5,
                     "result": "loss", "actual": 4}]
        if table == "props_bets":
            return [dict(b) for b in bets]
        if table == "props_tickets":
            return [dict(t) for t in tickets]
        if table == "props_picks":
            chunk = params.get("pick_key", "")
            out = []
            for key, result in picks.items():
                if key in chunk or chunk.startswith("eq."):
                    out.append({"pick_key": key, "result": result})
            return out
        return []

    comp = {"status": {"type": {"completed": True}}, "competitors": []}
    old = core.sb, core.SB_ON, core.espn_match, core.box_stats
    core.sb, core.SB_ON = sb, True
    core.espn_match = lambda *a: ({"id": "9"}, comp)
    core.box_stats = lambda *a: {core.pkey("Ryan Rollins"): {
        "assists": "5", "minutes": "30", "__played": "1"}}
    try:
        games, changed = core.recheck_grades(NOW)
    finally:
        core.sb, core.SB_ON, core.espn_match, core.box_stats = old
    assert (games, changed) == (1, 1)
    bet_patches = [p for p in patches if p[0] == "props_bets"]
    ticket_patches = [p for p in patches if p[0] == "props_tickets"]
    assert bet_patches and bet_patches[0][2]["result"] == "win"
    assert ticket_patches and ticket_patches[0][2]["result"] == "win"


def test_grade_bets_rewrites_a_stale_result_when_keys_are_given():
    patches = []

    def fake(method, table, params=None, json=None, **k):
        if method == "GET" and table == "props_bets":
            return [{"id": 1, "pick_key": "k1", "result": "loss"}]
        if method == "GET" and table == "props_picks":
            return [{"pick_key": "k1", "result": "win"}]
        if method == "PATCH":
            patches.append(json)
        return []

    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake, True
    try:
        assert core.grade_bets(keys=["k1"]) == 1
    finally:
        core.sb, core.SB_ON = old
    assert patches[0]["result"] == "win"


def test_grade_tickets_rescores_an_already_graded_ticket():
    patches = []

    def fake(method, table, params=None, json=None, **k):
        if method == "GET" and table == "props_tickets":
            return [{"id": 4, "result": "win",
                     "legs": [{"pick_key": "a"}, {"pick_key": "b"}]}]
        if method == "GET" and table == "props_picks":
            return [{"pick_key": "a", "result": "loss"},
                    {"pick_key": "b", "result": "win"}]
        if method == "PATCH":
            patches.append(json)
        return []

    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake, True
    try:
        assert core.grade_tickets(keys=["a"]) == 1
    finally:
        core.sb, core.SB_ON = old
    assert patches[0]["result"] == "loss"


# ---------- 4. Tonight chips keep their labels ----------

def test_tonight_chip_labels_are_not_overwritten_by_nav():
    assert 'BOARD_VIEW_LABEL = {"All": "All bets", "🔥 + ✅": "🔥 60%+ and ✅", "✅ only": "✅ Plays"}' in APP
    assert "BOARD_VIEW_LABEL.get(value, value)" in APP
    assert 'VIEW_LABEL = {"🧭 Explore": "Explore"' in APP
    # The nav assignment must not reuse the chip dict name.
    chip_at = APP.index("BOARD_VIEW_LABEL = {")
    nav_at = APP.index('VIEW_LABEL = {"🧭 Explore"')
    assert chip_at < nav_at
    assert '\nVIEW_LABEL = {"All": "All bets"' not in APP


# ---------- 5. auto-pull cooldown ----------

def test_auto_pull_stamps_cooldown_only_after_credit_check_and_success():
    auto = APP.split("def auto_pull(sport")[1].split("# ---------- 🎲 Sim")[0]
    credit_fail = auto.index("couldn't verify API credits left.")
    # A transient credit-check error must return without arming the 15-minute lock.
    fail_block = auto[credit_fail:auto.index("if left < AUTO_FLOOR:")]
    assert "last[sport] = now_" not in fail_block
    assert "return" in fail_block
    # Successful pull stamps only after at least one game landed.
    done_stamp = auto.index("if done:")
    assert auto.index("last[sport] = now_", done_stamp) > done_stamp
    # Nothing-due and a verified credit-floor skip may stamp; the games
    # fetch itself still happens before any stamp.
    assert auto.index("tonight_games(list_events(sport))") < auto.index("last[sport] = now_")


# ---------- 6. HTML escaping ----------

def test_esc_neutralizes_markup():
    esc = _app_fn("_esc", "profit_chart_html")
    assert esc('<img src=x onerror=alert(1)>') == "&lt;img src=x onerror=alert(1)&gt;"
    assert esc('A & B "C"') == "A &amp; B &quot;C&quot;"


def test_leg_card_escapes_pasted_slip_text():
    leg_card = _app_fn("leg_card", "analyze_tab")
    html = leg_card({
        "game": '<script>alert(1)</script>',
        "player/team": 'Tatum"><img src=x>',
        "pick": 'Tatum"><img src=x> Over 27.5',
        "best odds": "<b>-110</b>",
        "market": "Points & more",
        "lean": "Top play",
        "conviction": 8,
        "prob": 61,
        "note": "<svg/onload=alert(1)>",
        "factors": ["<i>hot</i>"],
        "risk_list": ["a < b"],
        "source": "board",
    })
    assert "<script>" not in html
    assert "<img" not in html
    assert "<svg/onload" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;svg/onload=alert(1)&gt;" in html
    assert "Tatum&quot;&gt;&lt;img src=x&gt;" in html
    assert "&lt;b&gt;-110&lt;/b&gt;" in html
    assert "Points &amp; more" in html
    assert "&lt;i&gt;hot&lt;/i&gt;" in html


def test_board_and_parlay_cards_escape_interpolations():
    card = APP[APP.index("def card(r, highlight"):APP.index("\nSHOW_COLS")]
    assert "{_esc(name)}" in card and "{_esc(pick)}" in card
    assert "{_esc(gm)} · {_esc(when)}" in card
    assert '_esc(a)' in card
    analyze = APP[APP.index("def analyze_tab("):APP.index("\ndef _ticket_rows(")]
    assert "{_esc(leg_label(leg))}" in analyze
    assert "Weakest leg: {_esc(" in analyze


# ---------- 7. board cache + Polymarket pagination ----------

def test_session_memo_keeps_tonight_alongside_explore():
    class _State(dict):
        def get(self, key, default=None):
            return dict.get(self, key, default)

    class _St:
        session_state = _State()

    ns = {"st": _St, "ui_guard": ui_guard, "datetime": datetime, "timezone": timezone}
    start = APP.index("def _session_memo(")
    end = APP.index("\ndef _memo_clear(")
    exec(APP[start:end], ns)
    memo = ns["_session_memo"]
    tonight = {"g1": {"rows": [1]}}
    explore_nba = {"e1": {"rows": [2]}}
    explore_nhl = {"e2": {"rows": [3]}}
    assert memo(("boards", "NBA", ("g1",)), 90, lambda: tonight) is tonight
    assert memo(("boards", "NBA", ("limit", 16)), 90, lambda: explore_nba) is explore_nba
    assert memo(("boards", "NHL", ("limit", 16)), 90, lambda: explore_nhl) is explore_nhl
    stored = _St.session_state["_memo"]
    assert ("boards", "NBA", ("g1",)) in stored
    assert ("boards", "NBA", ("limit", 16)) in stored
    # Switching back to Tonight must hit the memo, not re-download.
    hits = []
    assert memo(("boards", "NBA", ("g1",)), 90, lambda: hits.append(1) or {"fresh": True}) is tonight
    assert hits == []


class _Resp:
    def __init__(self, markets, status=200):
        self.status_code = status
        self._markets = markets

    def json(self):
        return {"markets": self._markets}


def test_fetch_markets_pages_past_200_and_flags_the_cap():
    calls = []

    def get(url, params, timeout):
        calls.append(params["offset"])
        offset = params["offset"]
        batch = [{"symbol": f"m{offset + i}", "id": offset + i} for i in range(params["limit"])]
        return _Resp(batch)

    found = px.fetch_markets(get=get, timeout=3, page=100, pages=8, cap=800)
    assert len(found) == 800
    assert calls[0] == 0 and 200 in calls and 700 in calls
    assert px.fetch_markets.truncated is True


def test_fetch_markets_stops_cleanly_under_the_cap():
    def get(url, params, timeout):
        offset = params["offset"]
        if offset >= 250:
            return _Resp([])
        n = 100 if offset < 200 else 50
        return _Resp([{"symbol": f"m{offset + i}"} for i in range(n)])

    found = px.fetch_markets(get=get, timeout=3, page=100, pages=8, cap=800)
    assert len(found) == 250
    assert px.fetch_markets.truncated is False


def test_poly_markets_asks_for_more_than_two_pages_and_surfaces_truncation():
    block = APP[APP.index("def _poly_markets("):APP.index("\ndef polymarket_combo_panel(")]
    assert "pages=8" in block
    assert "pages=2" not in block
    assert "fetch_markets.truncated" in block or 'getattr(polymarket_combos.fetch_markets, "truncated"' in block
    assert "some listings may be missing" in block
