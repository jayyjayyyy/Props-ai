"""scripts/history_archive.py: every row copied once, summaries right,
verify catches a bad download."""
import gzip
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import history_archive as ha


def _fake_rows():
    rows = []
    for ev in range(30):
        for pid in range(7 if ev != 5 else 25):     # one big event
            rows.append({
                "league": "NBA", "espn_event_id": f"{ev:04d}",
                "player_id": f"{pid:03d}", "player_key": f"p{pid}",
                "player_name": f"P {pid}", "team": "A" if pid % 2 else "B",
                "team_id": "1" if pid % 2 else "2",
                "game_date": "2024-11-0%dT00:00:00+00:00" % (ev % 9 + 1),
                "played": pid != 6, "starter": pid < 2,
                "stats": {"points": pid + ev, "note": "x"},
                "source": "history_sdv_nba_box"})
    return rows


def _fake_get(rows, cap):
    calls = []

    def get(table, params):
        calls.append(params)
        if table != ha.PLAYERS_TABLE or params["league"] != "eq.NBA":
            return []
        sel = rows
        ev = params.get("espn_event_id")
        if ev and ev.startswith("gt."):
            sel = [r for r in sel if r["espn_event_id"] > ev[3:]]
        elif ev and ev.startswith("eq."):
            sel = [r for r in sel if r["espn_event_id"] == ev[3:]]
        pid = params.get("player_id")
        if pid:
            sel = [r for r in sel if r["player_id"] > pid[3:]]
        return sel[:min(cap, int(params["limit"]))]
    return get, calls


def test_iter_rows_gets_every_row_once_whatever_the_cap():
    rows = _fake_rows()
    for cap in (8, 20, 1000):
        get, _ = _fake_get(rows, cap)
        got = list(ha.iter_rows(get, ha.PLAYERS_TABLE, "NBA",
                                "espn_event_id.asc", page=20))
        keys = [(r["espn_event_id"], r["player_id"]) for r in got]
        assert len(keys) == len(set(keys)) == len(rows), cap


def test_export_summaries_and_verify():
    rows = _fake_rows()
    get, _ = _fake_get(rows, 1000)
    out = tempfile.mkdtemp()
    dl = tempfile.mkdtemp()
    try:
        m = ha.export(out, get, log=lambda *_: None)
        assert m["files"]["players_NBA.jsonl.gz"]["rows"] == len(rows)
        assert m["player_rows_by_source"] == {"history_sdv_nba_box": len(rows)}
        with gzip.open(os.path.join(out, "summary_players.jsonl.gz"), "rt") as f:
            summ = {r["player_key"]: r for r in map(json.loads, f)}
        p0 = summ["p0"]
        assert p0["season"] == 2025 and p0["games"] == 30
        assert p0["stats"]["points"]["mean"] == sum(range(30)) / 30
        assert "note" not in p0["stats"]
        assert "p6" not in summ            # never played
        with gzip.open(os.path.join(out, "summary_teams.jsonl.gz"), "rt") as f:
            teams = {r["team_id"]: r for r in map(json.loads, f)}
        assert teams["2"]["games"] == 30
        for name in m["files"]:
            shutil.copy(os.path.join(out, name), dl)
        assert ha.verify(out, dl, log=lambda *_: None) == []
        with gzip.open(os.path.join(dl, "players_NBA.jsonl.gz"), "wt") as f:
            f.write("{}\n")
        assert ha.verify(out, dl, log=lambda *_: None)
    finally:
        shutil.rmtree(out)
        shutil.rmtree(dl)


def test_load_upserts_compact_summaries_once_per_key():
    rows = _fake_rows()
    get, _ = _fake_get(rows, 1000)
    out = tempfile.mkdtemp()
    try:
        ha.export(out, get, log=lambda *_: None)
        sent = []

        def upsert(table, batch, on_conflict):
            assert table == ha.SUMMARY_TABLE and on_conflict == ha.SUMMARY_KEY
            sent.extend(batch)
            return len(batch)
        n = ha.load(out, upsert, batch=4, log=lambda *_: None)
        assert n == len(sent) == 24 + 2      # 24 players who played, 2 teams
        p0 = next(r for r in sent if r["entity_key"] == "p0")
        assert p0["kind"] == "player" and p0["season"] == 2025
        assert p0["stats"]["points"] == [30, sum(range(30)) / 30,
                                         p0["stats"]["points"][2]]
        keys = {(r["league"], r["season"], r["kind"], r["entity_key"])
                for r in sent}
        assert len(keys) == len(sent)
    finally:
        shutil.rmtree(out)
