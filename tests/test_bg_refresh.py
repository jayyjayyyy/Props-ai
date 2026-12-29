"""Background board refresh, best-price pushes and the Kalshi stale window. Offline."""
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import bg_refresh as bg  # noqa: E402
import kalshi_scanner  # noqa: E402
import price_first as pf  # noqa: E402

GAMES = [{"id": f"g{i}"} for i in range(4)]
NOW = datetime(2026, 12, 29, 23, 0, tzinfo=timezone.utc)


def _wait(sport, secs=5):
    end = time.time() + secs
    while bg.active(sport) and time.time() < end:
        time.sleep(0.01)
    assert not bg.active(sport)
    return bg.snapshot(sport)


def test_runs_on_after_the_caller_leaves_and_never_twice():
    gate, pulled = threading.Event(), []

    def pull(g):
        if g["id"] != "g0":
            gate.wait(5)
        pulled.append(g["id"])
        return {"credits": 900}
    job, started = bg.start("T1", GAMES, pull, left=1000, credits_of=lambda gv: gv["credits"])
    assert started
    again, started = bg.start("T1", GAMES, pull, left=1000)
    assert again is job and not started
    end = time.time() + 5
    while bg.pending("T1", "g0") and time.time() < end:
        time.sleep(0.01)
    snap = bg.snapshot("T1")
    seen = bg.mark(snap)
    assert not bg.pending("T1", "g0") and bg.pending("T1", "g3")
    assert bg.newly_ended(snap, None) == {"g0"}
    gate.set()
    snap = _wait("T1")
    assert sorted(pulled) == ["g0", "g1", "g2", "g3"]
    assert bg.newly_ended(snap, seen) == {"g1", "g2", "g3"} and bg.unseen(snap, seen)
    assert not bg.unseen(snap, bg.mark(snap))
    assert bg.result_line(snap).startswith("Refreshed 4 of 4 stale games · 900 credits left")


def test_one_bad_game_does_not_stop_the_rest():
    def pull(g):
        if g["id"] == "g1":
            raise ValueError("secret")
        return {}
    bg.start("T2", GAMES, pull, left=1000, describe=lambda e: "ValueError")
    snap = _wait("T2")
    assert (snap["done"], snap["failed"]) == (3, 1)
    assert "1 failed (ValueError)" in bg.result_line(snap)


def test_stops_at_the_credit_floor():
    def pull(g):
        return {"credits": 505}
    bg.start("T3", GAMES, pull, left=700, floor=500, cost=20, workers=1,
             credits_of=lambda gv: gv["credits"])
    snap = _wait("T3")
    assert (snap["done"], snap["skipped"]) == (1, 3) and "500 credits" in snap["limited"]


def _line(**k):
    return {"event_id": "e", "market": "Points", "selection": "A Player", "side": "Under", "point": 20.5,
            "price": 105, "book": "BetRivers", "ev_price": 4.0, "down_to": -103, "early": False, **k}


def test_best_price_push_once_per_bet_and_never_early():
    title, body, sent = pf.alert_push([_line(), _line(event_id="f", early=True)], {}, NOW)
    assert title.startswith("💲 1 good price ") and "+105 at BetRivers" in body and "test" in body
    assert pf.alert_push([_line(point=21.5)], sent, NOW)[0] is None
    old = {k: (NOW - timedelta(days=3)).isoformat() for k in sent}
    assert pf.alert_push([_line()], old, NOW)[0]
    many = [_line(event_id=str(i)) for i in range(8)]
    assert "+3 more" in pf.alert_push(many, None, NOW)[1]


def test_pushes_wait_for_the_last_pull():
    # The record is prices 10-20 minutes out; lines bet when first seen lost money.
    assert pf.ALERT_MIN <= 45 < pf.WINDOW_H * 60
    src = open(os.path.join(ROOT, "jobs", "pull.py"), encoding="utf-8").read()
    assert "if 0 < mins_to_start <= price_first.ALERT_MIN:" in src


def test_push_is_remembered_only_when_it_went_out():
    import pull
    saved = {}
    real = pull.core.setting_fresh, pull.core.save_setting, pull.price_first.tonight
    pull.core.setting_fresh = lambda k: saved.get(k)
    pull.core.save_setting = saved.__setitem__
    pull.price_first.tonight = lambda *a: [_line()]
    try:
        args = ({"e": {}}, {"mode": "digest"}, NOW)
        assert pull.push_prices(*args, lambda *a, **k: False) == 0 and not saved
        assert pull.push_prices(*args, lambda *a, **k: True) == 1 and saved
        assert pull.push_prices(*args, lambda *a, **k: True) == 0
        saved.clear()
        for prefs in ({"mode": "off"}, {"mode": "digest", "price": False}):
            assert pull.push_prices({"e": {}}, prefs, NOW, lambda *a, **k: True) == 0
    finally:
        pull.core.setting_fresh, pull.core.save_setting, pull.price_first.tonight = real


def test_kalshi_quotes_seconds_apart_are_not_stale():
    q = {"ticker": "A", "line": 1.5}
    late = [{**q, "fetched_at": "2026-12-29T00:20:00+00:00"}, {**q, "fetched_at": "2026-12-29T00:19:55.5Z"}]
    assert not [f for f in kalshi_scanner.scan_quotes(late) if f["kind"] == "stale"]
    late[1]["fetched_at"] = "2026-12-29T00:00:00+00:00"
    assert len([f for f in kalshi_scanner.scan_quotes(late) if f["kind"] == "stale"]) == 1


def test_app_wiring():
    app = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert app.index("\nbg_refresh_sync()") < app.index('\nif section == "🧭 Explore":')


def test_reload_keeps_a_running_job():
    import importlib
    gate = threading.Event()
    bg.start("T4", GAMES[:1], lambda g: gate.wait(5), left=1000)
    importlib.reload(bg)
    assert bg.active("T4")
    gate.set()
    _wait("T4")


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
