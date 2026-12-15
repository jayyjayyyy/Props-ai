"""Watchlist target/dedupe + signals tests. Run: python tests/test_watchlist.py"""
import os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import signals, watchlist as wl

NOW = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)
ROW = {"event_id": "e1", "market": "Points", "selection": "J. Star",
       "side": "Over", "point": 24.5, "price": -105, "book": "BookA",
       "prob": 55.0, "game": "A @ B", "time": "7:30 PM", "best odds": "-105"}
ENTRY = {"id": 1, "event_id": "e1", "market": "Points", "selection": "J. Star",
         "side": "Over", "point": 24.5, "target_type": "american",
         "target_price": -110, "active": True}

# american target: -105 meets -110 target; -115 does not
assert wl.target_hit(ENTRY, ROW)
assert not wl.target_hit(ENTRY, {**ROW, "price": -115})
assert wl.target_hit(ENTRY, {**ROW, "price": 120})
# wrong prop never hits
assert not wl.target_hit(ENTRY, {**ROW, "point": 25.5})
assert not wl.target_hit(ENTRY, {**ROW, "side": "Under"})
# cents target: Kalshi ask at/under target hits; over does not
cents = {**ENTRY, "target_type": "cents", "target_price": 55}
assert wl.target_hit(cents, {**ROW, "kalshi": {"ask_cents": 54}})
assert not wl.target_hit(cents, {**ROW, "kalshi": {"ask_cents": 58}})
# cents fallback: implied cents of -105 is ~51.2, meets 55
assert wl.target_hit(cents, ROW)
assert wl.implied_cents(-110) == 52.4 and wl.implied_cents(100) == 50.0

# dedupe: first hit alerts, repeat inside cooldown does not,
# material improvement overrides, cooldown expiry re-alerts
assert wl.should_alert(ENTRY, ROW, now=NOW)
recent = {**ENTRY, "last_alert_at": (NOW - timedelta(hours=1)).isoformat(),
          "last_alert_price": -105}
assert not wl.should_alert(recent, ROW, now=NOW)
assert wl.should_alert(recent, {**ROW, "price": -90}, now=NOW)  # +15 improvement
old = {**ENTRY, "last_alert_at": (NOW - timedelta(hours=13)).isoformat(),
       "last_alert_price": -105}
assert wl.should_alert(old, ROW, now=NOW)
assert not wl.should_alert({**ENTRY, "active": False}, ROW, now=NOW)

# find_alerts + check_and_alert with a fake Supabase/notify
sent = []
def fake_sb(method, table, params=None, json=None, prefer=None):
    if method == "GET":
        return [dict(ENTRY)]
    sent.append((method, table, json))
    return None
n = wl.check_and_alert(fake_sb, [ROW], lambda *a, **k: sent.append(("notify", a)) or True,
                       now=NOW)
assert n == 1 and any(s[0] == "notify" for s in sent)
assert any(s[0] == "PATCH" for s in sent)  # last_alert stamped
# missing table -> no crash, no alerts
def boom(*a, **k): raise RuntimeError("no table")
assert wl.check_and_alert(boom, [ROW], lambda *a, **k: True) == 0

# entry_from_row / label parsing
e = wl.entry_from_row({**ROW, "sport": "NBA", "commence": "2026-12-15T00:30:00Z"}, -110)
assert e["selection"] == "J. Star" and e["target_price"] == -110
assert "J. Star Over 24.5" in wl.label(e)

# signals: steam vs stale, digest counts
assert signals.steam_flag({"move_pp": 3.5, "agreement": "High"})
assert not signals.steam_flag({"move_pp": 3.5, "agreement": "Low"})
assert signals.stale_flag({"ev": 9, "agreement": "Low"})
assert not signals.stale_flag({"ev": 9, "agreement": "High", "spread_pp": 2})
d = signals.digest_counts([{"verdict": "PLAY", "move_pp": 4, "agreement": "High"},
                           {"verdict": "HIGH", "ev": 10, "agreement": "Low"}])
assert d == {"priced": 2, "play": 1, "high": 1, "pending": 0, "steam": 1, "stale": 1}
print("watchlist + signals tests passed")
