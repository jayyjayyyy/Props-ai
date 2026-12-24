"""Eighth review pass (Dec 24): fixes pinned against the old behaviour."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_roster_drops_a_name_two_teammates_share():
    import core
    payload = {"athletes": [
        {"id": "1", "displayName": "Elias Pettersson", "position": {"abbreviation": "C"}},
        {"id": "2", "displayName": "Elias Pettersson", "position": {"abbreviation": "D"}},
        {"id": "3", "displayName": "Quinn Hughes", "position": {"abbreviation": "D"}},
    ]}
    saved = core.get_obj
    try:
        core.get_obj = lambda *a, **k: (payload, None)
        info = core.roster_info("hockey/nhl", "zz-dup-test")
    finally:
        core.get_obj = saved
    # The last Pettersson used to win, so the centre's props read the
    # defenceman's game log.
    assert core.pkey("Elias Pettersson") not in info
    assert info[core.pkey("Quinn Hughes")]["id"] == "3"


def test_learn_night_is_the_eastern_slate_date():
    import learn
    assert learn._night("2026-12-24T00:00:00Z") == "2026-12-23"      # 7 PM ET tip
    assert learn._night("2026-12-23 23:00:00+00") == "2026-12-23"    # 6 PM ET tip
    assert learn._night("2026-12-22T01:20:00Z") == "2026-12-21"      # Sunday night football
    assert learn._night(None) == "" and learn._night("junk") == ""


def test_fit_safest_split_keeps_one_eastern_night_together():
    import learn
    seen = []
    saved = learn.safe_features_graded
    try:
        learn.safe_features_graded = lambda r: {"p": 0.6, "dec": 1.9, "tag": r["commence_time"]}
        rows = []
        # Four ET nights; the last has a 6 PM (23:00Z) and a 7 PM (00:00Z next day) tip.
        for d in ("2026-12-18T00:00:00Z", "2026-12-19T00:00:00Z", "2026-12-20T00:00:00Z",
                  "2026-12-21T23:00:00Z", "2026-12-22T00:00:00Z"):
            rows.append({"result": "win", "side": "Over", "commence_time": d})
        orig = learn._safe_ok
        learn._safe_ok = lambda rule, f: seen.append(f["tag"]) or True
        try:
            learn.fit_safest(rows)
        finally:
            learn._safe_ok = orig
    finally:
        learn.safe_features_graded = saved
    assert learn.LAST_SAFE.get("nights") == 4      # UTC dates counted 5, splitting the last night


def test_roster_drops_duplicate_name_when_athlete_ids_are_missing():
    import core
    payload = {"athletes": [
        {"displayName": "Jordan Smith", "position": {"abbreviation": "G"}},
        {"displayName": "Jordan Smith", "position": {"abbreviation": "F"}},
        {"id": "9", "displayName": "Unique Player", "position": {"abbreviation": "C"}},
    ]}
    saved = core.get_obj
    try:
        core.get_obj = lambda *a, **k: (payload, None)
        info = core.roster_info("basketball/nba", "zz-missing-id-test")
    finally:
        core.get_obj = saved
    # Missing IDs cannot prove that duplicate-name entries are the same athlete.
    assert core.pkey("Jordan Smith") not in info
    assert info[core.pkey("Unique Player")]["id"] == "9"
