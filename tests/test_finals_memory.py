"""Finals memory: player stat capture per league, tonight sweep,
unblocked rolling refresh, status line, stored-log consumption.
No network, no Supabase."""
import json
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auto_backfill as ab  # noqa: E402
import backfill_5wk as bf  # noqa: E402
import logutil  # noqa: E402

END = date(2026, 12, 15)


def event(eid="1", home_id="2", away_id="18", completed=True):
    return {"id": eid, "date": "2026-12-15T00:30Z",
            "season": {"year": 2026, "type": 2},
            "competitions": [{
                "venue": {"fullName": "Arena"},
                "status": {"type": {"name": "STATUS_FINAL" if completed else "STATUS_SCHEDULED",
                                    "completed": completed}},
                "competitors": [
                    {"homeAway": "home", "score": "112",
                     "team": {"id": home_id, "displayName": "Home", "abbreviation": "HOM"}},
                    {"homeAway": "away", "score": "104",
                     "team": {"id": away_id, "displayName": "Away", "abbreviation": "AWY"}}]}]}


def summary(team_id, keys, athletes):
    return {"boxscore": {"teams": [], "players": [
        {"team": {"id": team_id, "displayName": "T", "abbreviation": "T"},
         "statistics": [{"keys": keys, "athletes": athletes}]}]}}


def athlete(pid, name, stats, starter=True, dnp=False, pos="G"):
    return {"athlete": {"id": pid, "displayName": name,
                        "position": {"abbreviation": pos}},
            "starter": starter, "didNotPlay": dnp, "stats": stats}


# ---- player stat lines: full fields, every league shape ----
def test_player_rows_all_league_shapes():
    game = bf.game_row("NBA", event())
    cases = {
        "NBA": (["minutes", "points", "totalRebounds", "assists"],
                ["34", "28", "9", "7"], "minutes"),
        "NCAAB": (["minutes", "points", "totalRebounds"],
                  ["31", "18", "6"], "minutes"),
        "NHL": (["timeOnIce", "goals", "assists", "shotsTotal"],
                ["21:14", "1", "2", "5"], "timeOnIce"),
        "NFL": (["passingYards", "passingTouchdowns", "interceptions"],
                ["287", "2", "1"], "passingYards"),
        "NCAAF": (["rushingYards", "rushingTouchdowns"],
                  ["121", "2"], "rushingYards"),
        "MLB": (["atBats", "hits", "homeRuns", "RBIs"],
                ["4", "2", "1", "3"], "atBats"),
    }
    for league, (keys, stats, headline) in cases.items():
        doc = {"boxscore": {"teams": [], "players": [
            {"team": {"id": "2", "displayName": "Home", "abbreviation": "HOM"},
             "statistics": [{"keys": keys, "athletes": [
                 athlete("10", "Starter One", stats),
                 athlete("11", "Bench Dnp", ["0"] * len(keys),
                         starter=False, dnp=True)]}]},
            {"team": {"id": "18", "displayName": "Away", "abbreviation": "AWY"},
             "statistics": [{"keys": keys, "athletes": [
                 athlete("20", "Away Star", stats)]}]},
        ]}}
        rows = bf.player_rows(league, game, doc)
        assert len(rows) == 3, (league, rows)
        home = next(r for r in rows if r["player_id"] == "10")
        assert home["starter"] is True and home["played"] is True
        assert home["home_away"] == "home" and home["opponent_abbr"] == "AWY"
        assert home["opponent_id"] == "18" and home["team_id"] == "2"
        assert home["stats"][headline] == stats[keys.index(headline)]
        assert home["position"] == "G" and home["player_key"]
        dnp = next(r for r in rows if r["player_id"] == "11")
        assert dnp["did_not_play"] is True and dnp["played"] is False
        away = next(r for r in rows if r["player_id"] == "20")
        assert away["home_away"] == "away" and away["opponent_abbr"] == "HOM"


def _fetch_factory(boards, summaries, calls):
    def fetch(url, params=None):
        calls.append((url, dict(params or {})))
        if url.endswith("/summary"):
            doc = summaries.get((params or {}).get("event"))
            if isinstance(doc, Exception):
                raise doc
            return doc or {"boxscore": {"teams": [], "players": []}}
        day = (params or {}).get("dates")
        return {"events": boards.get(day, [])}
    return fetch


def test_skip_events_and_bare_upsert_never_blanks_team_stats():
    boards = {"20261215": [event("1"), event("2")]}
    summaries = {"2": summary("2", ["minutes", "points"],
                              [athlete(str(i), f"P{i}", ["30", "10"])
                               for i in range(12)])}
    calls, upserts = [], []
    out = bf.run_backfill(
        leagues=["NBA"], days=1, end=END, delay=0, skip_events={"1"},
        fetch_json=_fetch_factory(boards, summaries, calls),
        upsert=lambda t, rows, c: upserts.append((t, rows, c)) or len(rows),
        log=lambda *a: None)
    assert out["NBA"]["skipped_summaries"] == 1
    assert out["NBA"]["summaries"] == 1 and out["NBA"]["player_rows"] == 12
    assert not any(p.get("event") == "1" for _u, p in calls)
    game_batches = [rows for t, rows, _c in upserts if t == bf.GAMES_TABLE]
    bare = [r for rows in game_batches for r in rows
            if r["espn_event_id"] == "1"]
    assert bare and "team_stats" not in bare[0] and "source" not in bare[0]
    full = [r for rows in game_batches for r in rows
            if r["espn_event_id"] == "2"]
    assert full and "team_stats" in full[0]
    # Idempotent natural keys on every upsert.
    assert all(c in (bf.GAMES_CONFLICT, bf.PLAYERS_CONFLICT)
               for _t, _r, c in upserts)


def test_thin_boxscore_counted_not_fatal_and_summary_failure_bare():
    boards = {"20261215": [event("1"), event("2")]}
    summaries = {"1": summary("2", ["minutes"], [athlete("9", "Only", ["20"])]),
                 "2": RuntimeError("boom")}
    upserts = []
    out = bf.run_backfill(
        leagues=["NBA"], days=1, end=END, delay=0,
        fetch_json=_fetch_factory(boards, summaries, []),
        upsert=lambda t, rows, c: upserts.append((t, rows)) or len(rows),
        log=lambda *a: None)
    assert out["NBA"]["thin_games"] == 1 and out["NBA"]["failures"] == 1
    failed = [r for t, rows in upserts if t == bf.GAMES_TABLE for r in rows
              if r["espn_event_id"] == "2"]
    assert failed and "team_stats" not in failed[0]


def test_stored_completed_ids_requires_player_rows():
    def fake_get(table, params, env=None):
        if table == bf.GAMES_TABLE:
            return [{"espn_event_id": "1"}, {"espn_event_id": "2"}]
        return [{"espn_event_id": "1"}] * 25  # game 2 has no player lines
    old = bf.supabase_get
    bf.supabase_get = fake_get
    try:
        assert bf.stored_completed_ids("NBA", END) == {"1"}
    finally:
        bf.supabase_get = old


def test_stored_counts_parses_content_range():
    class Resp:
        headers = {"Content-Range": "0-0/1234"}
        def read(self):
            return b'[{"game_date": "2026-12-14T00:30Z"}]'
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    old = bf.urllib.request.urlopen
    bf.urllib.request.urlopen = lambda req, timeout=20: Resp()
    try:
        counts = bf.stored_counts(env={"SUPABASE_URL": "https://x.supabase.co",
                                       "SUPABASE_KEY": "k"})
    finally:
        bf.urllib.request.urlopen = old
    assert counts["NBA"] == {"games": 1234, "player_rows": 1234,
                             "latest": "2026-12-14T00:30Z"}
    assert bf.stored_counts(env={}) == {}


# ---- auto_backfill: refresh unblocked, segment caps, sweep, status ----
def _harness(marker, fail_chunks=(), refresh_calls=None, today_summary=None):
    store = {ab.MARKER_KEY: json.dumps(marker)}
    refresh_calls = refresh_calls if refresh_calls is not None else []

    def chunk(league, end):
        unit = f"{league}:{(date(2026, 12, 14) - end).days // 7}"
        return {league: {"games": 3, "player_rows": 30,
                         "failures": 1 if unit in fail_chunks else 0}}

    def refresh(league, end, days=2):
        refresh_calls.append((league, end, days))
        return {league: {"games": 2, "player_rows": 50, "failures": 0}}

    done = ab.maybe_run(
        store.get, store.__setitem__, chunk, lambda unit="prior": 10,
        budget_s=480, today=date(2026, 12, 15), log=lambda *a: None,
        run_refresh=refresh,
        run_today=(lambda today: today_summary) if today_summary else None,
        memory_counts=lambda: {"NBA": {"games": 200, "player_rows": 5200,
                                       "latest": "2026-12-14T00:30Z"}})
    return store, done


def test_refresh_runs_before_backfill_complete():
    # Newest week in for every league, older chunks still failing:
    # finals refresh must not wait for the whole 5 weeks.
    done_units = [u for u in ab.work_units() if u.startswith("prior")] + \
                 [f"{lg}:0" for lg in ab.LEAGUES]
    marker = {"anchor": "2026-12-14", "done": done_units}
    calls = []
    store, done = _harness(marker, fail_chunks={"NBA:1", "NHL:1"},
                           refresh_calls=calls,
                           today_summary={"NBA": {"completed": 4, "failures": 0},
                                          "NHL": {"completed": 0, "failures": 1}})
    # Through == anchor == yesterday, so nothing owed yet; move anchor
    # back and re-run to see refresh fire despite failing old chunks.
    marker2 = {"anchor": "2026-12-10", "done": done_units}
    calls2 = []
    store2, done2 = _harness(marker2, fail_chunks={"NBA:1"},
                             refresh_calls=calls2)
    assert {lg for lg, _e, _d in calls2} == set(ab.LEAGUES)
    assert "refresh:NBA" in done2
    status = json.loads(store[ab.MEMORY_KEY])
    assert status["today_finals"] == {"NBA": 4}
    assert status["counts"]["NBA"]["player_rows"] == 5200
    assert status["backfill_done"] < status["backfill_total"]


def test_catchup_segment_caps_per_league():
    marker = {"anchor": "2026-11-01", "done": ab.work_units()}
    store = {ab.MARKER_KEY: json.dumps(marker),
             ab.REFRESH_KEY: json.dumps({"through": {lg: "2026-11-01"
                                                     for lg in ab.LEAGUES}})}
    calls = []
    ab.maybe_run(store.get, store.__setitem__,
                 lambda lg, end: {lg: {"failures": 0}}, lambda unit="prior": 0,
                 budget_s=480, today=date(2026, 12, 15), log=lambda *a: None,
                 run_refresh=lambda lg, end, days=2: calls.append((lg, days))
                 or {lg: {"games": 1, "failures": 0}})
    days = dict(calls)
    assert days["NCAAB"] <= 4 and days["NCAAF"] <= 8 and days["NBA"] <= 15
    through = json.loads(store[ab.REFRESH_KEY])["through"]
    assert through["NCAAB"] == "2026-11-03"  # advanced one capped piece


def test_status_line_per_league_player_counts_and_lag_warning():
    status = {"backfill_done": 35, "backfill_total": 35,
              "through": {"NBA": "2026-12-14", "NHL": "2026-12-08"},
              "today_finals": {"NBA": 3},
              "counts": {"NBA": {"games": 200, "player_rows": 5200},
                         "NHL": {"games": 180, "player_rows": 7200},
                         "NCAAB": {"games": 900, "player_rows": 21000}}}
    info, warns = logutil.finals_memory_lines(
        status, datetime(2026, 12, 15, 20, tzinfo=timezone.utc))
    line = info[0]
    assert "1,280 finals" in line and "33,400 player stat lines" in line
    assert "NBA 5,200 thru Dec 14" in line
    assert "NCAAB 21,000" in line and "3 finals saved tonight" in line
    assert warns and "NHL" in warns[0]
    assert logutil.finals_memory_lines(None, datetime.now(timezone.utc)) == ([], [])


# ---- consumers read stored player logs ----
def test_season_log_falls_back_to_stored_player_lines():
    import core
    import model
    rows = [{"espn_event_id": "99", "game_date": "2026-12-14T00:30Z",
             "opponent_id": "18", "opponent_abbr": "NY", "home_away": "home",
             "team_id": "2",
             "stats": {"minutes": "34", "points": "28", "totalRebounds": "9"}}]
    old_get, old_on, old_sb = model.get, core.SB_ON, core.sb
    model.get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("espn down"))
    core.SB_ON = True
    core.sb = lambda *a, **k: rows
    try:
        model.season_log.clear()
        games = model.season_log("basketball/nba", "123")
    finally:
        model.get, core.SB_ON, core.sb = old_get, old_on, old_sb
        model.season_log.clear()
    assert len(games) == 1 and games[0]["stored"] is True
    assert games[0]["nums"]["minutes"] == 34 and games[0]["home"] is True
    assert games[0]["opp"] == "vs NY"


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("finals memory tests passed")
