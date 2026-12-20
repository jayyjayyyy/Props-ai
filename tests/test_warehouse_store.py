"""GitHub history warehouse: build splits rows by season, readers download only what they need."""
import gzip
import json
import os
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("PROPS_JOB", "1")

import warehouse_store as ws  # noqa: E402


def _gz(path, rows):
    with gzip.open(path, "wt") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def _archive(d):
    g = [{"league": "NBA", "espn_event_id": str(i), "game_date": f"{2023 + i % 2}-01-1{i % 9}T00:00:00+00:00",
          "season_year": 2023 + i % 2, "completed": True, "home_team_id": "1", "away_team_id": "2",
          "home_score": 100 + i, "away_score": 99, "source": "history_sdv_nba_box"} for i in range(10)]
    p = [{"league": "NBA", "espn_event_id": str(i), "game_date": g[i]["game_date"], "player_key": f"p{i % 3}",
          "player_id": str(i % 3), "stats": {"points": i}, "played": True, "source": "history_sdv_nba_box"}
         for i in range(10)]
    s = [{"league": "NBA", "season": 2024, "player_key": "jalen brunson", "player_name": "Jalen Brunson",
          "games": 77, "stats": {"points": {"n": 77, "mean": 26.0, "sd": 7.0, "sum": 2002.0}}},
         {"league": "NBA", "season": 2025, "player_key": "jalen brunson", "player_name": "Jalen Brunson",
          "games": 65, "stats": {"points": {"n": 65, "mean": 28.7, "sd": 7.5, "sum": 1865.5}}}]
    _gz(os.path.join(d, "games_NBA.jsonl.gz"), g)
    _gz(os.path.join(d, "players_NBA.jsonl.gz"), p)
    _gz(os.path.join(d, "summary_players.jsonl.gz"), s)
    _gz(os.path.join(d, "summary_teams.jsonl.gz"), [])
    return g, p


class _FakeGitHub:
    """Serves a built warehouse dir the way the releases API does."""
    def __init__(self, out):
        self.out = out
        self.names = sorted(os.listdir(out))
        self.calls = []

    def __call__(self, url, accept=None, timeout=None):
        self.calls.append(url)
        if url.endswith(f"/releases/tags/{ws.TAG}"):
            return json.dumps({"assets": [{"name": n, "id": i} for i, n in enumerate(self.names)]}).encode()
        aid = int(url.rsplit("/", 1)[1])
        return open(os.path.join(self.out, self.names[aid]), "rb").read()


def _setup():
    import warehouse_build as wb
    src, out, cache = (tempfile.mkdtemp() for _ in range(3))
    g, p = _archive(src)
    wb.build(src, out, log=lambda *a: None)
    os.environ["WAREHOUSE_CACHE"] = cache
    os.environ["WAREHOUSE_TOKEN"] = "test-not-a-token"
    _ORIG["off"] = os.environ.pop("WAREHOUSE_OFF", None)   # on, against the fake release
    ws._STATE.update(manifest=None, manifest_at=0.0, assets={}, avgs={}, error=None)
    fake = _FakeGitHub(out)
    _ORIG["get"] = ws._get
    ws._get = fake     # every call in these tests goes to the fake, never the real release
    return fake, g, p, out


_ORIG = {}


def _teardown():
    if "get" in _ORIG:
        ws._get = _ORIG.pop("get")
    os.environ.pop("WAREHOUSE_TOKEN", None)
    if _ORIG.get("off") is not None:
        os.environ["WAREHOUSE_OFF"] = _ORIG.pop("off")
    ws._STATE.update(manifest=None, manifest_at=0.0, assets={}, avgs={}, error=None)


def test_build_splits_by_season_and_counts_match():
    fake, g, p, out = _setup()
    try:
        man = json.load(open(os.path.join(out, "manifest.json")))
        assert set(man["files"]) >= {"games_NBA_2023.jsonl.gz", "games_NBA_2024.jsonl.gz",
                                     "players_NBA_2023.jsonl.gz", "avgs_NBA.jsonl.gz"}
        assert sum(m["rows"] for n, m in man["files"].items() if n.startswith("games_")) == len(g)
        assert sum(m["rows"] for n, m in man["files"].items() if n.startswith("players_")) == len(p)
    finally:
        _teardown()


def test_readers_download_once_verify_and_filter():
    fake, g, p, _ = _setup()
    try:
        got = ws.games("NBA", [2023], get=fake)
        assert sorted(r["espn_event_id"] for r in got) == sorted(r["espn_event_id"] for r in g if r["season_year"] == 2023)
        n_calls = len(fake.calls)
        ws.games("NBA", [2023], get=fake)
        assert len(fake.calls) == n_calls          # cached on disk: no new download
        assert ws.seasons("games", "NBA") == [2023, 2024]
        only = ws.players("NBA", keep=lambda r: r["player_key"] == "p1", get=fake)
        assert only and all(r["player_key"] == "p1" for r in only)
        avg = ws.season_averages("NBA", "jalen brunson", get=fake)
        assert [a["season"] for a in avg] == [2025, 2024] and avg[0]["stats"]["points"]["mean"] == 28.7
        assert ws.season_averages("NBA", "nobody", get=fake) == []
    finally:
        _teardown()


def test_corrupt_download_is_rejected():
    fake, _g, _p, out = _setup()
    try:
        real = fake.__call__

        def bad(url, accept=None, timeout=None):
            data = real(url, accept, timeout)
            return data if "/tags/" in url or url.endswith("/" + str(fake.names.index("manifest.json"))) else b"junk"
        assert ws.games("NBA", [2023], get=bad) is None   # partial read: fall back whole
        assert "checksum" in (ws._STATE["error"] or "")
    finally:
        _teardown()


def test_no_token_means_none_so_callers_fall_back():
    _teardown()
    os.environ["WAREHOUSE_OFF"] = "1"
    assert ws.token() is None
    assert ws.games("NBA") is None and ws.players("NBA") is None and ws.season_averages("NBA", "x") is None


def test_game_cal_reads_old_seasons_from_warehouse_and_current_from_supabase():
    import game_cal
    fake, g, _p, _ = _setup()
    try:
        class Core:
            def _paged(self, table, params, cap=None):
                # Supabase still has one old game (a duplicate) and one current-season game
                return [{"league": "NBA", "espn_event_id": "3", "game_date": g[3]["game_date"]},
                        {"league": "NBA", "espn_event_id": "cur1", "game_date": "2026-12-01T00:00:00+00:00"}]
        rows = game_cal.load_rows(Core())
        ids = [r["espn_event_id"] for r in rows]
        assert ids.count("3") == 1 and "cur1" in ids and len(rows) == len(g) + 1
        assert ids[-1] == "cur1"   # oldest first
    finally:
        _teardown()


def test_shadow_trainer_load_uses_warehouse_then_supabase_for_missing_seasons():
    import shadow_trainer as stn
    fake, g, p, _ = _setup()
    orig_db = stn._load_league_db
    asked = []
    stn._load_league_db = lambda sb, league, seasons, deadline, clock=None: (asked.append(seasons) or ([], []))
    try:
        games, players = stn._load_league(None, "NBA", [2023, 2024, 2099], deadline=1e18)
        assert asked == [[2099]]                      # only the season the warehouse lacks
        assert len(games) == len(g) and len(players) == len(p)
        assert games == sorted(games, key=lambda r: r["game_date"])
    finally:
        stn._load_league_db = orig_db
        _teardown()


def test_initial_name_match_and_impossible_seasons():
    assert ws._initial_key("Connor McDavid") == ws._initial_key("C. McDavid") == ws._initial_key("cmcdavid") == "c mcdavid"
    assert ws.plausible({"games": 82}, "NHL") and not ws.plausible({"games": 147}, "NHL")
    assert ws.market_average({"stats": {"points": {"mean": 20, "sd": 5}, "rebounds": {"mean": 8, "sd": 3}}},
                             "NBA", "Pts+Reb") == (28.0, None)
    assert ws.market_average({"stats": {"points": {"mean": 20, "sd": 5}}}, "NBA", "Points") == (20.0, 5.0)
    assert ws.market_average({"stats": {}}, "NBA", "Points") is None
    assert ws.season_label("NBA", 2025) == "2024-25" and ws.season_label("NFL", 2025) == "2025"


def test_warehouse_off_switch():
    old = os.environ.get("WAREHOUSE_OFF")
    os.environ["WAREHOUSE_TOKEN"] = "x"
    try:
        os.environ["WAREHOUSE_OFF"] = "1"
        assert ws.token() is None
        os.environ["WAREHOUSE_OFF"] = "0"
        assert ws.token() == "x"
    finally:
        os.environ.pop("WAREHOUSE_TOKEN", None)
        if old is None:
            os.environ.pop("WAREHOUSE_OFF", None)
        else:
            os.environ["WAREHOUSE_OFF"] = old
