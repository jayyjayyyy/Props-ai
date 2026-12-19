"""ESPN MLB summaries -> the MLB sim's per-game lines (bsim/mlb_espn.py), on four saved games."""
import glob
import gzip
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backfill_5wk  # noqa: E402
from bsim import mlb, mlb_espn  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "espn_mlb")


def _load(name):
    with gzip.open(os.path.join(FIX, name)) as f:
        return json.load(f)


def _summaries():
    return {os.path.basename(p)[8:17]: _load(os.path.basename(p))
            for p in sorted(glob.glob(os.path.join(FIX, "summary_*.json.gz")))}


def test_classify_reads_the_batters_result_not_the_runners():
    assert mlb_espn.classify("Adell homered to center (442 feet), Kwan scored.") == "HR"
    assert mlb_espn.classify("Kwan walked.") == "BB"
    assert mlb_espn.classify("Soto intentionally walked.") == "BB"
    assert mlb_espn.classify("Murakami struck out looking.") == "SO"
    assert mlb_espn.classify("Simpson reached on infield single to shortstop, Hicks to second.") == "1B"
    assert mlb_espn.classify("Ramírez flied out to center, Kwan scored.") == "OUT"
    assert mlb_espn.classify("Lowe hit a sacrifice fly to left, Doyle scored.") == "SF"
    assert mlb_espn.classify("Bell grounded into fielder's choice to second, Kwan out at second.") == "OUT"


def test_every_saved_game_matches_its_box_score():
    for eid, s in _summaries().items():
        L = mlb_espn.game_lines(s)
        assert L["check"] == {}, (eid, L["check"])
        pa = sum(x["PA"] for x in L["bat"].values())
        assert pa == sum(x["TBF"] for x in L["pit"].values()) and 55 <= pa <= 90, (eid, pa)
        assert sum(x["GS"] for x in L["pit"].values() if "GS" in x) == 2, eid
        # Every batter has a side and every pitcher a throwing hand.
        assert all(L["hands"].get(b, (None,))[0] for b in L["bat"]), eid
        assert all((L["hands"].get(p) or (None, None))[1] for p in L["pit"]), eid


def _rows():
    sb = _load("scoreboard_20260915.json.gz")
    rows = []
    for eid, s in _summaries().items():
        ev = [e for e in sb["events"] if e["id"] == eid]
        if ev:
            rows += backfill_5wk.player_rows("MLB", backfill_5wk.game_row("MLB", ev[0]), s)
    return rows, sb


def test_backfill_stores_the_extra_fields_beside_espns():
    rows, _ = _rows()
    bat = [r for r in rows if "x_bPA" in r["stats"]]
    pit = [r for r in rows if "x_pTBF" in r["stats"]]
    assert len(bat) >= 50 and len(pit) >= 15
    r = bat[0]
    assert r["stats"]["atBats"] == str(r["stats"]["x_bAB"])      # ESPN's own field untouched
    assert {"x_b2B", "x_b3B", "x_bHBP", "x_bats"} <= set(r["stats"])
    assert all(isinstance(r["stats"].get(k), int) for k in ("x_bPA", "x_bH"))


def test_stored_rows_build_the_sim_and_play_a_game():
    rows, sb = _rows()
    bat, pit, hands = mlb_espn.logs_from_rows(rows)
    D = mlb.build(bat, pit, hands, date(2026, 9, 16), date(2026, 3, 26))
    ev = [e for e in sb["events"] if e["id"] == "401816943"][0]
    pr = mlb_espn.probables(ev)
    assert pr["home"] == "TB" and pr["away"] == "ATH" and set(pr["sp"]) == {"TB", "ATH"}
    lineups = {t: mlb_espn.usual_lineup(bat, t, date(2026, 9, 16)) for t in (pr["home"], pr["away"])}
    assert all(len(v) == 9 for v in lineups.values())
    g = {"home": pr["home"], "away": pr["away"], "lineups": lineups, "sp": pr["sp"],
         "park": mlb_espn.PARK[pr["home"]]}
    R = mlb.simulate(D, g, n=2000, seed=3)
    assert 6 < float(R["total"].mean()) < 12
    assert set(mlb_espn.PARK.values()) <= set(mlb.tables()["park"]) | {"OAK"}


def test_board_rows_get_a_full_roster_sim_number():
    from bsim import mlb_props
    from core import tkey
    rows, sb = _rows()
    got = mlb_props.load(date(2026, 9, 16), rows=[{**r, "stats": {k: v for k, v in r["stats"].items()}} for r in rows])
    D, names, bat = got
    ev = [e for e in sb["events"] if e["id"] == "401816943"][0]
    comp = ev["competitions"][0]
    ctx = {"abbr": {}, "probable_ids": {}}
    home = away = None
    for c in comp["competitors"]:
        nm = c["team"]["displayName"]
        ctx["abbr"][tkey(nm)] = c["team"]["abbreviation"]
        ath = c["probables"][0]["athlete"]
        ctx["probable_ids"][tkey(nm)] = {"id": ath["id"], "name": ath["displayName"]}
        if c["homeAway"] == "home":
            home = nm
        else:
            away = nm
    sp_name = comp["competitors"][0]["probables"][0]["athlete"]["displayName"]
    lineup = mlb_espn.usual_lineup(bat, "TB", date(2026, 9, 16))
    batter = next(r["player_name"] for r in rows if r["player_id"] == lineup[0])
    board = [{"market": "Hits", "selection": batter, "side": "Over", "point": 0.5, "home": home, "away": away},
             {"market": "Total Bases", "selection": batter, "side": "Under", "point": 1.5},
             {"market": "Strikeouts", "selection": sp_name, "side": "Over", "point": 4.5},
             {"market": "Hits", "selection": "Nobody Here", "side": "Over", "point": 0.5}]
    n = mlb_props.prop_checks(board, ctx, home, away, today=date(2026, 9, 16), n=3000, data=got)
    assert n == 3
    assert 30 < board[0]["rsim"]["prob"] < 85 and board[0]["rsim"]["src"] == "full rosters"
    assert 20 < board[1]["rsim"]["prob"] < 90
    assert 10 < board[2]["rsim"]["prob"] < 95
    assert "rsim" not in board[3]
    # No probable starters: nothing is priced, the board keeps its own numbers.
    assert mlb_props.prop_checks([dict(board[0])], {"abbr": ctx["abbr"]}, home, away,
                                 today=date(2026, 9, 16), n=500, data=got) == 0


def test_season_history_file_loads_and_has_a_full_season():
    from bsim import mlb_props
    rows = mlb_props.history_rows()
    assert len(rows) > 60000
    bat, pit, hands = mlb_espn.logs_from_rows(rows)
    assert len(bat) > 600 and len(pit) > 500
    pa = sum(x[2]["PA"] for v in bat.values() for x in v)
    assert 175000 < pa < 190000
