"""Stress: DvP stored logs, prior seeds, feeds, nflverse/MoneyPuck parsing,
backfill chunk resume, finals capture. Corrupt/extreme inputs must degrade,
never crash, double-count, or mark unfinished work done."""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import auto_backfill
import backfill_5wk as bf
import feeds
import league_priors
import model
import moneypuck
import nba_prior
import nfl_team_stats
import usage_feeds as uf

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def _dvp_rows(soft="0", future=False):
    rows = []
    for t in range(12):
        for g in range(4):
            gd = NOW + timedelta(days=30) if future else NOW - timedelta(days=g + 1)
            for p in range(5):
                rows.append({
                    "played": True, "position": "PG", "opponent_id": str(t),
                    "espn_event_id": f"{t}-{g}", "game_date": gd.isoformat(),
                    "player_id": f"p{p}", "player_key": f"p{p}",
                    "player_name": f"P{p}",
                    "stats": {"points": "40" if str(t) == soft else "20",
                              "minutes": "30"}})
    return rows


def test_dvp_duplicates_future_and_corrupt_rows():
    base = model.dvp_from_logs(_dvp_rows(), "nba", "G", "Points", now=NOW)
    assert base and base["teams"]["0"]["factor"] > 1.1
    # Exact duplicate stored rows (paging overlap / double upsert) must not
    # double the soft team's allowed or inflate coverage/games.
    dup = model.dvp_from_logs(_dvp_rows() + _dvp_rows(), "nba", "G", "Points", now=NOW)
    assert dup["teams"]["0"]["allowed"] == base["teams"]["0"]["allowed"]
    assert dup["games_n"] == base["games_n"] and dup["coverage"] == 1.0
    # Future-dated logs are not history and must not defeat freshness.
    assert model.dvp_from_logs(_dvp_rows(future=True), "nba", "G", "Points", now=NOW) is None
    # Corrupt rows degrade instead of crashing the table build.
    rows = _dvp_rows() + [None, "junk", {"stats": []}, {"stats": {"points": "nan"}},
                          {"played": "false", "stats": {"points": "99", "minutes": "30"},
                           "position": "PG", "opponent_id": "0",
                           "espn_event_id": "x", "game_date": NOW.isoformat(),
                           "player_id": "ghost"}]
    tbl = model.dvp_from_logs(rows, "nba", "G", "Points", now=NOW)
    assert tbl and tbl["teams"]["0"]["allowed"] == base["teams"]["0"]["allowed"]
    assert model.dvp_from_logs(None, "nba", "G", "Points", now=NOW) is None
    assert model.value("Total Bases", {"hits": "junk"}) is None


def test_prior_seeds_reject_nonfinite_and_impossible():
    for mod in (league_priors, nba_prior, moneypuck, nfl_team_stats):
        assert mod._num("nan") is None and mod._num("inf") is None
        assert mod._num(True) is None
    # NBA: impossible shooting / fractional games are not a prior.
    assert nba_prior.parse_row({"name": "X", "games": "10.5", "points": "100"}) is None
    row = nba_prior.parse_row({"name": "X", "games": "10", "points": "-5",
                               "fgm": "50", "fga": "40", "fg3m": "60"})
    assert row["per_game"] == {} and row["shooting"]["fg_pct"] is None
    assert nba_prior.blend(float("nan"), 20.0, 50, 10) == 20.0
    assert league_priors.blend(10.0, float("inf"), 50, 10) == 10.0
    assert league_priors.prior_weight(float("inf"), 10) == 0.0
    # NHL seed CSV with corrupt rows: kept rows stay finite/valid.
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "nhl.csv")
        with open(path, "w") as f:
            f.write("name,pos,team,gp,goals,assists,sog\n"
                    "Good One,C,BOS,50,25,25,150\n"
                    "Bad Games,C,BOS,inf,25,25,150\n"
                    "Neg Goals,C,BOS,50,-3,25,150\n")
        priors, stats = league_priors.load_nhl(path)
    assert stats["kept"] == 2
    assert "Goals" not in priors["neg goals"]["per_game"]
    # MoneyPuck/NFL-team range guards.
    assert moneypuck._pct(1.5) is None and moneypuck._count(-1) is None
    table = {"Boston Bruins": {"team": "Boston Bruins", "plays_per_game": float("nan"),
                               "pass_pct": 55.0, "pts_per_game": 20.0}}
    assert nfl_team_stats.league_averages(table)["plays_per_game"] is None
    assert nfl_team_stats.lookup("BOS", table) is None  # not an NFL abbr


def test_feeds_extremes():
    assert feeds.haversine_mi((0, 0), (0, 180)) > 12000  # antipode, no domain error
    assert feeds.haversine_mi((999, 0), (0, 0)) is None
    assert feeds.haversine_mi(("x", 0), (0, 0)) is None
    # Naive/aware mix and duplicate/malformed prev games.
    start = datetime(2026, 12, 16, 0, 30, tzinfo=timezone.utc)
    r = feeds.rest_travel(start, [(datetime(2026, 12, 15, 1, 0), "Boston"),
                                  (datetime(2026, 12, 15, 1, 0), "Boston"),
                                  "junk", (None, "Boston")], "boston")
    assert r["b2b"] and not r["three_in_four"] and r["travel_mi"] == 0
    # Weather: offset timestamps keep their offset; corrupt values -> None.
    w = feeds.weather_pick(
        {"time": ["2026-12-16T20:00:00-05:00"], "temperature_2m": [40],
         "wind_speed_10m": [5], "wind_gusts_10m": [-3],
         "precipitation_probability": [float("nan")], "precipitation": [-1]},
        datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc))
    assert w and w["temp_f"] == 40 and w["rain_pct"] is None and w["precip_in"] is None
    assert w["gust_mph"] == 5
    # Probables/lineups: string booleans and duplicate groups merge safely.
    comp = {"competitors": [{"team": {"displayName": "Boston Bruins"},
                             "probables": [{"athlete": {"id": 1, "displayName": "Goalie"},
                                            "status": {"type": 7}}]}]}
    assert feeds.parse_probables(comp)["Boston Bruins"]["name"] == "Goalie"
    summary = {"boxscore": {"players": [{"statistics": [
        {"athletes": [{"athlete": {"displayName": "A Player"},
                       "starter": "true", "active": "false"}]},
        {"athletes": [{"athlete": {"displayName": "A Player"},
                       "starter": False, "active": True}]}]}]}}
    line = feeds.parse_lineup_summary(summary)
    only = next(iter(line.values()))
    assert only["starter"] is True and only["active"] is False


def test_usage_pbp_traded_pressure_and_corrupt():
    def play(**kw):
        base = {"season_type": "REG", "week": 10, "posteam": "KC",
                "defteam": "BUF", "yardline_100": 10, "pass_attempt": 1,
                "receiver_player_id": "id1", "qb_dropback": 1,
                "sack": 1, "qb_hit": 1}
        base.update(kw)
        return base
    rows = [play(game_id="g1", play_id="p1"), play(game_id="g1", play_id="p1"),  # dupe
            play(game_id="g2", play_id="p2", posteam="BUF", defteam="KC"),
            play(game_id="g3", play_id="p3", posteam="BUF", defteam="KC"),
            play(yardline_100=-5), play(week=99), "junk", None]
    snap = uf.aggregate_pbp(rows, {"id1": "Traded Player"})
    p = snap["players"]["traded player"]
    assert p["rz_looks"] == 3 and p["share"] <= 1.0  # one team's share, not 150%
    assert snap["teams"]["KC"]["pressure_allowed"] == 1.0  # sack+hit = one dropback
    assert uf.parse_officials("junk") == [] and uf.officials_text([{"name": "X", "role": 3}])
    assert uf.rotation_context("303030303030") is None
    assert uf.rotation_context([999] * 8) is None
    assert not uf.snapshot_fresh({"players": {"x": {}}, "at_ts": float("nan")}, 100)
    assert uf.redzone_detail({"players": {"x": {"share": float("nan")}}}, "X") == ""


def test_backfill_malformed_payloads_and_finals():
    # "completed": "false" must never capture an unfinished game as final.
    ev = {"id": "1", "competitions": [{"competitors": [
        {"homeAway": "home", "score": "10", "team": {"id": "1", "displayName": "H"}},
        {"homeAway": "away", "score": "-3", "team": {"id": "2", "displayName": "A"}}],
        "status": {"type": {"completed": "false"}}}]}
    game = bf.game_row("NBA", ev)
    assert game["completed"] is False and game["away_score"] is None
    assert bf.game_row("NBA", {"id": "1", "competitions": {}}) is None
    assert bf.game_row("NBA", None) is None
    same = {"id": "2", "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"id": "1"}}, {"homeAway": "away", "team": {"id": "1"}}]}]}
    assert bf.game_row("NBA", same) is None
    # Unknown/third team box score is dropped, not attributed to away.
    game = {"home_team_id": "1", "away_team_id": "2", "home_team": "H",
            "away_team": "A", "home_abbr": "H", "away_abbr": "A",
            "espn_event_id": "e", "game_date": "2026-12-15"}
    summary = {"boxscore": {"players": [
        {"team": {"id": "99"}, "statistics": [{"keys": ["points"], "athletes": [
            {"athlete": {"id": "p", "displayName": "Ghost"}, "stats": ["5"]}]}]},
        {"team": {"id": "1"}, "statistics": [{"keys": ["points", "minutes"], "athletes": [
            {"athlete": {"id": "q", "displayName": "Real"}, "stats": ["5", "30"],
             "didNotPlay": "false"}]}]}]}}
    rows = bf.player_rows("NBA", game, summary)
    assert [r["player_name"] for r in rows] == ["Real"] and rows[0]["played"]
    assert bf.player_rows("NBA", game, "junk") == []
    assert bf._played({"minutes": "00:00", "points": "0"}, False) is False
    assert bf._played({"points": "nan"}, False) is False
    for bad in (0, -1, float("nan"), 9999):
        try:
            bf.window(5, days=bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_backfill_resume_and_chunk_marker():
    # Malformed board/event counted, league continues; duplicate leagues and
    # bad batch/delay values cannot wedge the run.
    boards = [{"events": [{"id": "1", "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"id": "1", "displayName": "H"}},
        {"homeAway": "away", "team": {"id": "2", "displayName": "A"}}],
        "status": {"type": {"completed": True}}}]}]}, "junk"]
    calls = {"n": 0}
    def fetch(url, params=None):
        if "summary" in url:
            return {"boxscore": {"players": [], "teams": []}}
        calls["n"] += 1
        return boards[calls["n"] - 1]
    written = []
    summary = bf.run_backfill(leagues=["NBA", "NBA"], days=2,
                              end=date(2026, 12, 15), fetch_json=fetch,
                              upsert=lambda t, rows, c: written.append((t, len(rows))),
                              delay=float("nan"), batch_size=0, log=lambda *a: None)
    assert summary["NBA"]["games"] == 1 and summary["NBA"]["failures"] == 1
    assert written  # game row still written despite the malformed day
    # Marker: duplicates/unknown units dropped so progress can't exceed total.
    marker = auto_backfill.parse_marker(
        {"anchor": "2026-12-15", "done": ["NBA:0", "NBA:0", "bogus", 7]})
    assert marker["done"] == ["NBA:0"]
    # Finals sweep: corrupt counts degrade, never crash the pull.
    out = auto_backfill._today_sweep(
        lambda d: {"NBA": {"completed": "x"}, "NHL": {"completed": 3, "failures": "0"}},
        date(2026, 12, 16), lambda *a: None)
    assert out == {"NBA": 0, "NHL": 3}
    # Future through-date resets instead of freezing a league's refresh.
    store = {auto_backfill.REFRESH_KEY: '{"through": {"NBA": "2999-01-01"}}'}
    ran = []
    auto_backfill._rolling_refresh(
        store.get, lambda k, v: store.__setitem__(k, v),
        lambda lg, end, days: ran.append(lg) or {lg: {"games": 1, "failures": 0}},
        date(2026, 12, 15), 480, 0, lambda: 0, lambda *a: None,
        leagues=["NBA"])
    assert ran == ["NBA"]


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all stress data-feed tests passed")
