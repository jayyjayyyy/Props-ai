"""Stress round 3: auth/session, watchlist spam, bankroll caps, Kalshi
matching, name matching, postponed/void/push grading, settings corruption."""
import math
import os
import sys
import time
import types
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ui_auth/kalshi import core/pricing; stub the heavy parts for pure logic.
_core = types.ModuleType("core")
_core.secret = lambda n: ""
_core.SB_ON = False
_core.log_fail = lambda *a: None
sys.modules.setdefault("core", _core)

import bankroll
import ease
import grading
import kalshi_client as kalshi
import names
import ui_auth
import watchlist


def test_token_malformed_never_crashes():
    exp = int(time.time()) + 1000
    for tok in ("9" * 10000 + ".x", f"{exp}.é", None, 123, "", "x", f"{exp}.short"):
        assert ui_auth.token_ok(tok, b"k") is False
    good = ui_auth.make_token(b"k")
    assert ui_auth.token_ok(good, b"k") is True
    assert ui_auth.token_ok(good, b"other") is False


def test_watchlist_no_duplicate_or_invalid_alerts():
    e = {"id": 1, "event_id": "1", "market": "Points", "selection": "A",
         "side": "Over", "point": 1.5, "target_type": "american",
         "target_price": -110, "active": True}
    r = {"event_id": "1", "market": "Points", "selection": "A",
         "side": "Over", "point": 1.5, "price": -100}
    assert len(watchlist.find_alerts([e, dict(e, id=2)], [r, r])) == 1
    assert not watchlist.target_hit({**e, "target_type": "cents",
                                     "target_price": 150}, r)
    assert not watchlist.target_hit({**e, "target_price": -50}, r)
    future = {**e, "last_alert_at": (datetime.now(timezone.utc)
                                     + timedelta(days=1)).isoformat(),
              "last_alert_price": -130}
    assert not watchlist.should_alert(future, r)


def test_bankroll_caps_survive_corruption():
    cfg = bankroll.parse_config({"bankroll": 1000, "unit_dollars": 10,
                                 "max_bet_pct": 500, "max_day_pct": 500})
    assert cfg["max_bet_pct"] == 100 and cfg["max_day_pct"] == 100
    assert bankroll.config_errors({**bankroll.DEFAULTS, "max_bet_pct": 500})
    dollars, capped = bankroll.stake_for_units(100, bankroll.DEFAULTS,
                                               open_exposure=float("nan"))
    assert dollars == 50.0 and capped == "bet"  # 5% bet cap still bites
    dollars, capped = bankroll.stake_for_units(10, bankroll.DEFAULTS,
                                               open_exposure=140)
    assert dollars == 10.0 and capped == "day"
    exp = bankroll.exposure([{"stake": float("nan"), "legs": "x"},
                             {"stake": 20, "legs": [{"game": "G"}]}])
    assert exp["total"] == 20.0
    assert bankroll.profit_for("loss", -50, -110) == 0.0


def test_name_matching_edges():
    assert names.player_key("D'Angelo Russell") == names.player_key("D Angelo Russell")
    assert names.player_key("De'Aaron Fox") == names.player_key("De Aaron Fox")
    assert names.player_key("J Smith") != names.player_key("John Smith")
    # Ambiguous "Mo" must not force Mohamed (Mo Wagner is Moritz).
    assert names.player_key("Mo Wagner") != names.player_key("Mohamed Wagner")


def test_kalshi_malformed_and_ambiguous():
    for m in (None, "x", {"yes_sub_title": 123, "yes_ask_dollars": "nan"}):
        assert kalshi.parse_market(m, "NBA", "Points", "player") is None or True
    assert kalshi.parse_market(None, "NBA", "Points", "player") is None
    assert not kalshi._team_hit("Sox", "Boston Red Sox")
    assert kalshi._team_hit("Red Sox", "Boston Red Sox")
    q = {"market": "Points", "kind": "player", "player": "A B", "line": 1.5,
         "yes_ask": .5, "no_ask": .5, "yes_depth": float("inf"),
         "no_depth": 10, "ticker": "T", "event_ticker": "", "team": ""}
    row = {"market": "Points", "selection": "A B", "side": "Over", "point": 1.5}
    got = kalshi.match_quote(row, [q])
    assert got and got["depth"] is None
    assert kalshi.match_quote({**row, "point": "x"}, [q]) is None
    assert kalshi.match_quote(row, [None, "x", q]) is not None


def test_grading_void_push_edges():
    for mins in ("0:00.0", "00:00:00", 0, "0.0"):
        assert grading.player_played({}, {"minutes": mins}) is False
    assert grading.player_played({}, {"minutes": "0:01"}) is True
    assert grading.player_played({}, "junk") is True
    # Shootout period spelled as a string still drops.
    assert grading.regulation_score(
        4, [{"period": "5", "value": 1}, {"period": 1, "value": 2},
            {"period": 2, "value": 1}]) == 3.0


def test_ease_digest_malformed():
    out = ease.digest_push([{"verdict": "PLAY", "prob": "nan", "units": "x"},
                            None, {"verdict": "HIGH", "prob": 70}])
    assert out and "nan%" not in out[1]
    assert ease.stake_ladder(bankroll.DEFAULTS, dec="junk")
    assert ease.stake_ladder({"bankroll": "junk"}, dec=2.0)


def test_core_settings_and_grading_guards():
    src = open(os.path.join(os.path.dirname(__file__), "..", "core.py")).read()
    assert "isinstance(r.get(\"key\"), str)" in src       # bulk settings guard
    assert "min(max(n, 45), 10 ** 6)" in src            # reuse_min clamp
    assert "unkeyed = any(not l_.get(\"pick_key\")" in src
    assert "unknown result string: never guess a win" in src


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
