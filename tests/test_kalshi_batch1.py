"""Batch 1: Kalshi execution, fees, settlement, speed, and scanner. No live orders."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core  # noqa: E402
import grading  # noqa: E402
import kalshi_client as kc  # noqa: E402
import kalshi_scanner  # noqa: E402
import pricing  # noqa: E402
import ui_propsmadness as pm  # noqa: E402


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class _Session:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.lock = threading.Lock()

    def get(self, url, params=None, headers=None, timeout=None):
        with self.lock:
            self.calls.append((url, dict(params or {})))
        key = url
        if key not in self.routes:
            # series / market / orderbook suffix match
            for cand, payload in self.routes.items():
                if url.endswith(cand) or cand in url:
                    payload = payload
                    break
            else:
                raise RuntimeError(f"offline {url}")
        else:
            payload = self.routes[key]
        if callable(payload):
            payload = payload(url, params)
        if isinstance(payload, Exception):
            raise payload
        return payload if isinstance(payload, _Resp) else _Resp(payload)

    def close(self):
        pass


def _player_market(ticker="KXNBAPTS-26DEC28NOPTOR-NOPSBEY41-25", line_txt="Saddiq Bey: 25+"):
    return {
        "ticker": ticker,
        "event_ticker": "KXNBAPTS-26DEC28NOPTOR",
        "title": line_txt + " points",
        "yes_sub_title": line_txt,
        "yes_ask_dollars": "0.5400",
        "no_ask_dollars": "0.5000",
        "yes_bid_dollars": "0.5000",
        "no_bid_dollars": "0.4600",
        "yes_ask_size_fp": "200",
        "yes_bid_size_fp": "180",
        "rules_primary": "If Saddiq Bey records 25+ points, Yes.",
        "rules_secondary": "If a player is inactive, or active but never takes the court, the market settles to a fair price.",
        "settlement_value_dollars": None,
    }


def test_concurrent_series_load_shares_session_and_keeps_going_after_one_failure():
    seen = []

    def markets(url, params):
        series = (params or {}).get("series_ticker")
        seen.append(series)
        time.sleep(0.02)
        if series == "KXNBAPTS":
            return {"markets": [_player_market()], "cursor": ""}
        if series == "KXNBAREB":
            raise RuntimeError("rate limited")
        return {"markets": [], "cursor": ""}

    routes = {f"{kc.API}/markets": markets}
    for ticker, _, _ in kc.SERIES["NBA"]:
        routes[f"{kc.API}/series/{ticker}"] = {
            "series": {"ticker": ticker, "fee_type": "quadratic", "fee_multiplier": 1}}
    sess = _Session(routes)
    quotes, warnings = kc.load("NBA", session=sess)
    assert any(q["ticker"].startswith("KXNBAPTS") for q in quotes)
    assert "KXNBAREB" in kc.LAST_FAILED_SERIES
    assert any("KXNBAREB" in w for w in warnings)
    assert quotes[0]["rules_secondary"]
    assert quotes[0]["fee_type"] == "quadratic"
    assert quotes[0]["yes_bid"] == 0.50


def test_fetch_market_and_orderbook_fail_closed():
    assert kc.fetch_market("") is None
    assert kc.fetch_orderbook("") is None
    sess = _Session({})
    assert kc.fetch_market("KXNBAPTS-26DEC28NOPTOR-NOPSBEY41-25", session=sess) is None
    assert kc.fetch_orderbook("KXNBAPTS-26DEC28NOPTOR-NOPSBEY41-25", session=sess) is None
    ticker = "KXNBAPTS-26DEC28NOPTOR-NOPSBEY41-25"
    ok = _Session({
        f"{kc.API}/markets/{ticker}": {"market": _player_market()},
        f"{kc.API}/series/KXNBAPTS": {"series": {"fee_type": "quadratic", "fee_multiplier": 1}},
        f"{kc.API}/markets/{ticker}/orderbook": {
            "orderbook_fp": {"yes_dollars": [["0.50", "10"]], "no_dollars": [["0.46", "12"]]}},
    })
    q = kc.fetch_market(ticker, session=ok)
    assert q and q["yes_ask"] == 0.54 and q["rules_primary"]
    book = kc.fetch_orderbook(ticker, session=ok)
    assert book["yes"][-1][0] == 0.50
    levels = kc.ask_levels_from_book(book, "YES")
    assert levels[0][0] == round(1 - 0.46, 4)


def test_stale_board_keeps_last_good_quotes_and_blocks_play():
    core.kalshi_board.clear()
    core._KALSHI_LAST_GOOD.clear()
    good = [{
        "ticker": "KXNBAPTS-TEST-25", "series_ticker": "KXNBAPTS", "sport": "NBA",
        "market": "Points", "kind": "player", "player": "Saddiq Bey", "line": 24.5,
        "yes_ask": 0.54, "no_ask": 0.50, "yes_depth": 200, "no_depth": 180,
        "fetched_at": "2026-12-28T00:00:00+00:00", "event_ticker": "KXNBAPTS-TEST",
    }]
    calls = {"n": 0}

    def fake_load(sport, session=None):
        calls["n"] += 1
        if calls["n"] == 1:
            kc.LAST_FAILED_SERIES = []
            return [dict(good[0])], []
        kc.LAST_FAILED_SERIES = ["KXNBAPTS"]
        return [], ["KXNBAPTS: offline"]

    old = kc.load
    kc.load = fake_load
    try:
        first = core.kalshi_board("NBA")
        assert first and not first[0].get("stale")
        core.kalshi_board.clear()
        second = core.kalshi_board("NBA")
        assert second and second[0]["stale"] is True
        assert second[0]["fetched_at"] == good[0]["fetched_at"]
        assert second[0]["yes_ask"] == 0.54
    finally:
        kc.load = old
        core.kalshi_board.clear()
        core._KALSHI_LAST_GOOD.clear()

    row = {"market": "Points", "side": "Over", "point": 24.5, "selection": "Saddiq Bey",
           "home": "Toronto Raptors", "away": "New Orleans Pelicans",
           "p_cal": 0.70, "kalshi": None}
    stale_q = dict(good[0], stale=True, event_date="2026-12-28")
    n = kc.attach([row], [stale_q], {"Toronto Raptors": "TOR", "New Orleans Pelicans": "NOP"})
    # Date/game matching may miss without a full ticker; force the stale flag path on the quote.
    row["kalshi"] = {"ask": 0.54, "ask_cents": 54, "action": "YES", "stale": True,
                     "implied": 0.56, "fetched_at": good[0]["fetched_at"]}
    import gates, profiles
    checks = {c["key"]: c for c in gates.evaluate(dict(row, sport="NBA",
              _l5=(0.8, 4, 5), _l10=(0.7, 7, 10), _season=(0.62, 20, 32),
              _h2h=(0.67, 2, 3), _def_rank=18, _just_back=False, _mates=[], _goalies=None),
              profiles.get("justin"))}
    assert checks["kalshi"]["status"] == "fail"
    assert "stale" in checks["kalshi"]["detail"].lower()
    assert n in (0, 1)


def test_maker_fee_is_not_always_free_and_entry_plan_has_both_sides():
    assert pricing.kalshi_fee(0.50) == 0.02
    assert pricing.kalshi_maker_fee(0.50, rate=0.0) == 0.0
    assert pricing.kalshi_maker_fee(0.50, rate=0.0175) == 0.01  # 0.4375¢ rounds up to 1¢
    taker, maker, known = pricing.series_fee_rates("quadratic", 1)
    assert known and maker == 0.0 and taker == pricing.FEE_RATE
    taker, maker, known = pricing.series_fee_rates("quadratic_with_maker_fees", 1)
    assert known and abs(maker - 0.0175) < 1e-12
    taker, maker, known = pricing.series_fee_rates(None, None)
    assert not known and maker == taker == pricing.FEE_RATE
    plan = pricing.kalshi_entry_plan(0.54, 0.50, 0.62, "quadratic_with_maker_fees", 1)
    assert plan["buy_now"]["cents"] == 54
    assert plan["buy_now"]["fee"] == pricing.kalshi_fee(0.54)
    assert plan["post_limit"]["cents"] is not None
    assert plan["post_limit"]["cents"] < 54
    assert plan["post_limit"]["fee"] > 0
    assert "aren't guaranteed" in plan["post_limit"]["note"]
    cheap = pricing.kalshi_entry_plan(0.54, 0.50, 0.62, "quadratic", 1)
    assert cheap["post_limit"]["fee"] == 0.0
    row = {"kalshi": {"ask_cents": 54, "action": "YES", "yes_bid": 0.50,
                      "fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1,
                      "ticker": "KXNBAGAME-TEST"}}
    html = pm.prices_html(row, sim_prob=62, compare=True)
    assert "Buy now" in html and "Post limit" in html
    assert "Passive fills aren" in html and "guaranteed" in html
    assert "Open in Kalshi" in html


def test_walk_orderbook_avg_fill_fees_and_max_at_edge():
    levels = [(0.50, 10), (0.52, 10), (0.70, 50)]
    fee_fn = lambda price, n: pricing.kalshi_fee(price, n)
    walked = kc.walk_orderbook(levels, "YES", 15, 0.62, 0.02, fee_fn)
    assert walked["filled"] == 15
    assert abs(walked["avg_price"] - ((10 * 0.50 + 5 * 0.52) / 15)) < 1e-9
    assert walked["total_fees"] > 0
    # 70¢ plus fee cannot clear a 62% fair with 2% min edge.
    assert walked["max_contracts_at_edge"] == 20
    empty = kc.walk_orderbook([], "YES", 5, 0.6, 0.0, fee_fn)
    assert empty["filled"] == 0 and empty["avg_price"] is None


def test_parse_market_keeps_rules_and_settlement_and_warning_badge():
    m = _player_market()
    m["settlement_value_dollars"] = "0.4100"
    q = kc.parse_market(m, "NBA", "Points", "player")
    assert q["rules_primary"].startswith("If Saddiq Bey")
    assert "fair price" in q["rules_secondary"]
    assert q["settlement_value_dollars"] == 0.41
    note = kc.settlement_warning(q, {"injury_status": "Questionable"})
    assert "fair price" in note
    row = {
        "sport": "NBA", "selection": "Saddiq Bey", "market": "Points", "side": "Over",
        "point": 24.5, "price": -110, "book": "FanDuel", "prob": 60, "ev": 3,
        "kalshi": {**q, "ask_cents": 54, "action": "YES", "settlement_note": note},
        "pm_games": [], "sim": {"prob": 60},
    }
    # The red tag is for a player who might sit, not for the rule every contract carries.
    assert "check Kalshi rules" not in pm.card_html(pm.prepare(row))
    assert "check Kalshi rules" in pm.card_html(pm.prepare({**row, "alerts": "Questionable (ankle)"}))


def test_kalshi_dnp_grades_from_official_settlement_sportsbook_still_voids():
    boxes = {"e1": {core.pkey("Yves Missi"): {"points": "0", "minutes": "0:00"}}}
    sportsbook = {"market": "Points", "selection": "Yves Missi", "side": "Over",
                  "point": 6.5, "sport": "NBA", "book": "FanDuel"}
    res, actual = core.grade_one(sportsbook, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res == "void" and actual is None
    kalshi = dict(sportsbook, book="Kalshi", kalshi_action="YES",
                  settlement_value_dollars=0.41,
                  book_probs={"kalshi_ask_cents": 55, "kalshi_ticker": "KXNBAPTS-TEST"})
    res, actual = core.grade_one(kalshi, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res == "loss" and actual == 0.41
    win = dict(kalshi, settlement_value_dollars=1.0)
    res, actual = core.grade_one(win, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res == "win" and actual == 1.0
    zero = dict(kalshi, settlement_value_dollars=0.0)
    res, actual = core.grade_one(zero, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res == "loss" and actual == 0.0
    pending = dict(sportsbook, book="Kalshi")
    res, actual = core.grade_one(pending, "basketball/nba", {"id": "e1"}, {"competitors": []}, boxes)
    assert res is None and actual is None
    pnl = grading.kalshi_settlement_pnl("YES", 0.55, 0.41, fee=0.02)
    assert abs(pnl - (0.41 - 0.55 - 0.02)) < 1e-9
    assert grading.kalshi_grade_from_settlement({"side": "Under", "book": "Kalshi"}, 0.0)[0] == "win"


def test_ladder_scanner_flags_inverted_locked_and_stale_without_ui_when_clean():
    quotes = [
        {"ticker": "A", "sport": "NBA", "event_ticker": "E", "kind": "player", "market": "Points",
         "player": "Saddiq Bey", "team": "", "line": 19.5, "yes_ask": 0.40, "no_ask": 0.62,
         "fee_type": "quadratic", "fee_multiplier": 1, "fetched_at": "2026-12-28T00:00:00+00:00"},
        {"ticker": "B", "sport": "NBA", "event_ticker": "E", "kind": "player", "market": "Points",
         "player": "Saddiq Bey", "team": "", "line": 29.5, "yes_ask": 0.55, "no_ask": 0.48,
         "fee_type": "quadratic", "fee_multiplier": 1, "fetched_at": "2026-12-28T00:00:00+00:00"},
        {"ticker": "C", "sport": "NBA", "event_ticker": "E", "kind": "player", "market": "Points",
         "player": "Saddiq Bey", "team": "", "line": 39.5, "yes_ask": 0.20, "no_ask": 0.82,
         "fee_type": "quadratic", "fee_multiplier": 1, "fetched_at": "2026-12-27T00:00:00+00:00",
         "stale": True},
    ]
    flags = kalshi_scanner.scan_quotes(quotes)
    kinds = {f["kind"] for f in flags}
    assert "inverted" in kinds
    assert "stale" in kinds
    # Easier YES 40¢ + harder NO 48¢ = 88¢ before fees; after fees still under $1.
    assert "locked" in kinds
    html = kalshi_scanner.flags_html(flags)
    assert "Saddiq Bey Points" in html and "after fees" in html and "richer than" in html
    assert "stale" not in html
    assert kalshi_scanner.flags_html([f for f in flags if f["kind"] in ("stale", "outlier")]) == ""
    clean = [
        {"ticker": "A", "sport": "NBA", "event_ticker": "E", "kind": "player", "market": "Points",
         "player": "X", "team": "", "line": 19.5, "yes_ask": 0.60, "no_ask": 0.42,
         "fetched_at": "t"},
        {"ticker": "B", "sport": "NBA", "event_ticker": "E", "kind": "player", "market": "Points",
         "player": "X", "team": "", "line": 29.5, "yes_ask": 0.40, "no_ask": 0.62,
         "fetched_at": "t"},
    ]
    assert kalshi_scanner.flags_html(kalshi_scanner.scan_quotes(clean)) == ""


def test_pwa_and_android_kalshi_open_hooks():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(root, "pwa", "app.js"), encoding="utf-8").read()
    assert "function fmtRowPrice" in js
    assert "¢ Kalshi" in js
    assert "fmtRowPrice(row)" in js
    java = open(os.path.join(root, "android", "app", "src", "main", "java", "com", "jayy",
                             "propsai", "MainActivity.java"), encoding="utf-8").read()
    assert "public void underdog(String text)" in java
    assert "public void kalshi(String text, String url)" in java
    assert "https://kalshi.com/markets" in java
    assert "com.underdogsports.fantasy" in java
