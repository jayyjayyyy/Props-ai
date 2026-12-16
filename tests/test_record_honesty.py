"""Saved-record honesty: picks carry board_pulled_at + actual, refresh to
the latest pre-game read (frozen at tip / once graded), downgrades stop
counting as PLAY, and HIGH->PLAY upgrades alert.
Run: python tests/test_record_honesty.py"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402

FUTURE = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()
PAST = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()


def row(verdict="PLAY", commence=FUTURE, selection="Auston Matthews", **kw):
    r = {"sport": "NHL", "event_id": "e1", "game": "TOR @ BOS", "home": "BOS",
         "away": "TOR", "commence": commence, "market": "Shots on Goal",
         "selection": selection, "side": "Over", "point": 3.5, "prob": 57.0,
         "price": -120, "book": "FanDuel", "ev": 1.5, "verdict": verdict}
    r.update(kw)
    return r


def key(r):
    return f"{r['event_id']}|{r['market']}|{r['selection']}|{r['side']}|{r['point']}"


class FakeSB:
    """existing: {pick_key: saved row}; fail_get simulates lookup failure."""

    def __init__(self, existing=None, fail_get=False, post_400_once=False):
        self.existing = existing or {}
        self.fail_get = fail_get
        self.post_400_once = post_400_once
        self.posts = []    # (prefer, [rows])
        self.patches = []

    def __call__(self, method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_picks":
            if self.fail_get:
                raise RuntimeError("lookup down")
            return list(self.existing.values())
        if method == "POST":
            self.posts.append((prefer, json))
            if self.post_400_once and len(self.posts) == 1:
                import requests
                resp = requests.Response()
                resp.status_code = 400
                raise requests.HTTPError("400", response=resp)
            return None
        if method == "PATCH":
            self.patches.append((table, params, json))
            return None
        return None


def with_sb(fake, fn):
    old = core.sb, core.SB_ON
    core.sb, core.SB_ON = fake, True
    try:
        return fn()
    finally:
        core.sb, core.SB_ON = old


def test_new_pick_stamps_board_pulled_at():
    fake = FakeSB()
    with_sb(fake, lambda: core.log_picks([row(_board_pulled_at="2026-12-15T20:00:00+00:00")]))
    prefer, rows = fake.posts[0]
    assert "merge-duplicates" in prefer
    assert rows[0]["board_pulled_at"] == "2026-12-15T20:00:00+00:00"
    # No stamp on the row: stamped at save time, never left NULL.
    fake = FakeSB()
    with_sb(fake, lambda: core.log_picks([row()]))
    assert fake.posts[0][1][0]["board_pulled_at"]


def test_latest_pregame_read_wins_and_downgrade_counts():
    r = row(verdict="NO", prob=48.0)
    fake = FakeSB({key(r): {"pick_key": key(r), "result": None,
                            "verdict": "PLAY", "commence_time": FUTURE}})
    with_sb(fake, lambda: core.log_picks([], refresh=[r]))
    rows = fake.posts[0][1]
    assert len(rows) == 1 and rows[0]["verdict"] == "NO" and rows[0]["prob"] == 0.48


def test_refresh_never_creates_or_touches_ticket_picks():
    r = row(verdict="NO")
    fake = FakeSB()  # not saved before: refresh must not create it
    with_sb(fake, lambda: core.log_picks([], refresh=[r]))
    assert fake.posts == []
    # Saved as a placed bet/ticket leg (no verdict): refresh leaves it alone.
    fake = FakeSB({key(r): {"pick_key": key(r), "result": None,
                            "verdict": None, "commence_time": FUTURE}})
    with_sb(fake, lambda: core.log_picks([], refresh=[r]))
    assert fake.posts == []


def test_graded_hist_and_started_rows_are_frozen():
    for saved in ({"result": "win", "verdict": "PLAY", "commence_time": FUTURE},
                  {"result": None, "verdict": "HIST", "commence_time": FUTURE},
                  {"result": None, "verdict": "PLAY", "commence_time": PAST}):
        r = row(verdict="PLAY", prob=61.0)
        fake = FakeSB({key(r): {"pick_key": key(r), **saved}})
        with_sb(fake, lambda: core.log_picks([r]))
        assert fake.posts == [], saved


def test_lookup_failure_falls_back_to_insert_only():
    fake = FakeSB(fail_get=True)
    with_sb(fake, lambda: core.log_picks([row()], refresh=[row(verdict="NO",
                                                                 selection="Other Guy")]))
    prefer, rows = fake.posts[0]
    assert "ignore-duplicates" in prefer
    assert len(rows) == 1 and rows[0]["verdict"] == "PLAY"  # refresh dropped


def test_old_db_without_new_columns_still_saves():
    fake = FakeSB(post_400_once=True)
    with_sb(fake, lambda: core.log_picks([row(sim={"prob": 59.0, "runs": 10})]))
    retry = fake.posts[1][1][0]
    # Retry drops sim cols, nulls canonical mirrors (no stale p_cal beside
    # the new prob), and keeps the pull stamp.
    assert "sim_prob" not in retry and retry["p_cal"] is None and retry["board_pulled_at"]
    assert retry["prob"] == 0.57


def test_grade_pending_saves_actual():
    pend = [{"id": 7, "sport": "NHL", "home_team": "BOS", "away_team": "TOR",
             "commence_time": PAST, "market": "Shots on Goal",
             "selection": "Auston Matthews", "side": "Over", "point": 3.5}]
    patches = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET":
            return pend
        if method == "PATCH":
            patches.append(json)
        return None

    comp = {"status": {"type": {"completed": True}}}
    old = core.sb, core.SB_ON, core.espn_match, core.grade_one
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a: ({"id": "x"}, comp)
    core.grade_one = lambda *a: ("win", 5.0)
    try:
        assert core.grade_pending() == 1
    finally:
        core.sb, core.SB_ON, core.espn_match, core.grade_one = old
    assert patches[0]["result"] == "win" and patches[0]["actual"] == 5.0
    assert patches[0]["graded_at"]


def test_grade_boards_stamps_graded_at():
    start = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    board = {"event_id": "ev1", "sport": "NBA", "home_team": "Knicks",
             "away_team": "Celtics", "commence_time": start, "pulled_at": start,
             "rows": [{"market": "Points", "selection": "Jalen Brunson",
                       "side": "Over", "point": 25.5, "prob": 52.0,
                       "price": -110, "book": "fanduel", "verdict": "NO"}]}
    saved = []

    def fake_sb(method, table, params=None, json=None, prefer=None):
        if method == "GET" and table == "props_board":
            return [board]
        if method == "POST" and table == "props_outcomes":
            saved.extend(json)
        return None

    comp = {"status": {"type": {"completed": True}}, "competitors": [
        {"team": {"displayName": "Knicks"}, "score": "112"},
        {"team": {"displayName": "Celtics"}, "score": "105"}]}
    old = core.sb, core.espn_match, core.box_stats, core.SB_ON
    core.sb, core.SB_ON = fake_sb, True
    core.espn_match = lambda *a: ({"id": "e1"}, comp)
    core.box_stats = lambda *a: {core.pkey("Jalen Brunson"): {"points": "31"}}
    try:
        games, n = core.grade_boards()
    finally:
        core.sb, core.espn_match, core.box_stats, core.SB_ON = old
    assert games == 1 and n == 1
    assert saved[0]["actual"] == 31.0 and saved[0]["graded_at"]


def test_upgrade_to_play_alerts_once():
    sys.path.insert(0, os.path.join(ROOT, "jobs"))
    import pull
    play, high = row("PLAY"), row("HIGH", selection="Other Guy")
    before = {key(play): "HIGH", key(high): "HIGH"}
    got = pull.new_alerts([play, high], before, alert_high=True)
    assert got == [play]              # upgrade alerts; repeat HIGH doesn't
    assert pull.new_alerts([play], {key(play): "PLAY"}) == []
    assert pull.new_alerts([play, high], {}, alert_high=True) == [play, high]
    assert pull.new_alerts([high], {}, alert_high=False) == []
    assert pull.new_alerts([play], None) == []  # unknown: never re-send


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all record-honesty tests passed")
