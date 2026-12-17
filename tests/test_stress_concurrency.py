"""Stress round 2: concurrency/idempotency, duplicates, sports-night
boundaries, credit reserve, malformed ESPN/Odds payloads, partial
Supabase failures, extreme parlays."""
import math
from datetime import datetime, timedelta, timezone

import core
import feeds

NOW = datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)
# Code under test compares against the real clock (frozen at tip, live
# stale cap), so "game hasn't started" must stay in the future: a fixed
# Dec 17 start made these tests fail from 00:00 UTC Dec 17 on.
FUTURE_START = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _leg(i=0, **kw):
    leg = {"event_id": f"e{i}", "market": "Points", "selection": f"P{i}",
           "side": "Over", "point": 20.5, "prob": 60, "price": -110,
           "prices": {"FD": -110}}
    leg.update(kw)
    return leg


def test_save_picks_stamp_compares_instants_not_strings(monkeypatch=None):
    # Older board spelled -05:00 must not overwrite newer UTC read, and
    # a newer -05:00 read must overwrite an older UTC one.
    saved = []
    existing = {}
    core.SB_ON = True
    orig_sb, orig_existing = core.sb, core._existing_picks
    try:
        core.sb = lambda *a, **k: saved.append(k.get("json")) or []
        row = {"pick_key": "k", "commence_time": FUTURE_START,
               "verdict": "PLAY", "board_pulled_at": "2026-12-16T20:00:00+00:00"}
        core._existing_picks = lambda keys: {"k": {
            "result": None, "verdict": "PLAY",
            "commence_time": FUTURE_START,
            "board_pulled_at": "2026-12-16T15:30:00-05:00"}}  # 20:30Z, newer
        core._save_picks([dict(row)])
        assert saved == []
        core._existing_picks = lambda keys: {"k": {
            "result": None, "verdict": "PLAY",
            "commence_time": FUTURE_START,
            "board_pulled_at": "2026-12-16T19:30:00+00:00"}}
        core._save_picks([{**row, "board_pulled_at": "2026-12-16T15:00:00-05:00"}])
        assert len(saved) == 1  # 20:00Z read wins
    finally:
        core.sb, core._existing_picks = orig_sb, orig_existing


def test_save_board_older_pull_never_overwrites_newer():
    calls = []
    orig_sb, orig_on = core.sb, core.SB_ON
    core.SB_ON = True
    def fake(method, table, params=None, json=None, prefer=None):
        calls.append(method)
        if method == "GET":
            return [{"pulled_at": "2026-12-16T20:00:00+00:00",
                     "commence_time": "2026-12-17T00:00:00+00:00"}]
        return []
    core.sb = fake
    gv = {"id": "e1", "sport": "NBA",
          "game": {"away_team": "A", "home_team": "H",
                   "commence_time": "2026-12-17T00:00:00+00:00"},
          "pulled": "2026-12-16T19:00:00+00:00", "rows": [], "ctx": {},
          "inj": [], "markets": [], "raw": None}
    try:
        assert core.save_board(gv) is True
        assert calls == ["GET"]  # no POST: newer board kept
    finally:
        core.sb, core.SB_ON = orig_sb, orig_on


def test_tonight_games_sports_night_and_malformed():
    # 11pm ET Dec 16: a 12:30am ET Dec 17 start is tonight's slate.
    now = datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc)  # 11pm ET
    def ev(eid, start):
        return {"id": eid, "commence_time": start, "home_team": "H", "away_team": "A"}
    day, games = core.tonight_games([
        {"id": "bad"}, "junk", None,
        ev("late", "2026-12-17T05:30:00+00:00"),   # 12:30am ET
        ev("tomorrow", "2026-12-18T00:00:00+00:00"),
        ev("started", "2026-12-17T03:00:00+00:00")], now=now)
    assert [g["id"] for g in games] == ["late"]
    assert str(day) == "2026-12-16"


def test_malformed_odds_and_espn_payloads():
    assert core.analyze(None, "NBA", 30) == ([], 0)
    assert core.analyze({"bookmakers": "junk"}, "NBA", 30) == ([], 0)
    assert core.analyze({"bookmakers": [{"key": "fd"}]}, "NBA", 30) == ([], 0)
    rows, stale = core.analyze({"commence_time": FUTURE_START,
        "bookmakers": [{"key": "fd", "title": "FD", "markets": [
            {"key": "h2h", "last_update": "junk", "outcomes": [
                {"name": "H", "price": -110}, {"name": "A", "price": -110}]}]}]},
        "NBA", 30)
    assert rows == [] and stale == 1
    assert feeds.parse_probables({"competitors": "junk"}) == {}
    assert feeds.parse_lineup_summary({"boxscore": {"players": [{"statistics": "junk"}]}}) == {}
    assert feeds.weather_pick({"time": ["junk"]}, NOW) is None
    assert feeds.weather_pick({"time": [NOW.replace(tzinfo=None).isoformat()],
        "temperature_2m": [float("nan")], "wind_speed_10m": [5]}, NOW) is None
    assert feeds.match_score_event([{"home": {}}], "H", "A", NOW) is None
    assert feeds.recap_markers([], [None, "x"], [None]) == {}
    merged = feeds.merge_recap(
        [{"league": "NBA", "espn_id": "1", "start": datetime(2026, 1, 1),
          "state": "final", "away": "A", "home": "H"}],
        [{"league": "NBA", "espn_id": "2",
          "start": datetime(2026, 1, 1, tzinfo=timezone.utc),
          "state": "final", "away": "B", "home": "C"}])
    assert len(merged) == 2


def test_extreme_parlay_push_terms_and_caps():
    legs = [_leg(i, point=20) for i in range(20)]  # whole line: pushes
    d = core.parlay_detail(legs)
    w, q, dec = d["legs"][0]["w"], d["legs"][0]["q"], d["legs"][0]["d"]
    assert q > 0
    assert abs(d["ev"] - ((w * dec + q) ** 20 - 1)) < 1e-6
    assert d["fair_dec"] is not None and math.isfinite(d["fair_dec"])
    huge = core.parlay_detail([_leg(i, price=100000, prices={"FD": 100000})
                               for i in range(20)])
    assert huge["dec"] <= 1e15 and huge["approximate"]
    nested = core.parlay_detail([_leg(0, point="20.5"), _leg(0, point=24.5)])
    assert nested["nested"]


def test_duplicate_bet_and_ticket_window_and_validation():
    orig_sb, orig_on, orig_log = core.sb, core.SB_ON, core.log_picks
    core.SB_ON = True
    core.log_picks = lambda picks, refresh=(): None
    now_iso = datetime.now(timezone.utc).isoformat()
    posts = []
    def fake(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_bets":
            return [{"price": -110, "stake": 10, "book": "FD",
                     "created_at": now_iso}]
        if method == "GET" and table == "props_tickets":
            return []
        posts.append((table, json))
        return []
    core.sb = fake
    r = {"event_id": "e1", "sport": "NBA", "game": "A @ H", "home": "H",
         "away": "A", "commence": "2026-12-17T00:00:00+00:00",
         "market": "Points", "selection": "P", "side": "Over", "point": 20.5}
    try:
        assert core.place_bet(r, 10, -110, "FD") == "This bet was already saved."
        assert "look off" in core.place_bet(r, float("nan"), -110, "FD")
        assert "numbers" in core.place_bet(r, 10, "junk", "FD")
        assert posts == []
        # ticket duplicate: first save posts, identical second is refused
        saved_rows = []
        def fake2(method, table, params=None, json=None, prefer=None):
            if method == "GET" and table == "props_tickets":
                return saved_rows
            if method == "POST" and table == "props_tickets":
                saved_rows.append({**json[0], "created_at": now_iso})
            return []
        core.sb = fake2
        assert core.save_ticket([dict(r, price=-110)], price=250, stake=10,
                                book="FD", source="parlay") is None
        assert core.save_ticket([dict(r, price=-110)], price=250, stake=10,
                                book="FD", source="parlay") == \
            "This slip was already saved."
        assert len(saved_rows) == 1
    finally:
        core.sb, core.SB_ON, core.log_picks = orig_sb, orig_on, orig_log


def test_paged_dedupes_offset_shift_and_partial_failure():
    pages = [[{"id": i} for i in range(1000)],
             [{"id": 999}] + [{"id": i} for i in range(1000, 1500)]]
    orig_sb = core.sb
    core.sb = lambda *a, **k: pages.pop(0) if pages else []
    try:
        rows = core._paged("t", {})
        assert len(rows) == 1500
        assert len({r["id"] for r in rows}) == 1500
    finally:
        core.sb = orig_sb
