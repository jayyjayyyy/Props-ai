"""finals_audit.py: every finished game this season is saved, once, and the score model hears about it."""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backfill_5wk  # noqa: E402
import finals_audit as fa  # noqa: E402

TODAY = date(2026, 12, 30)


class Core:
    def __init__(self):
        self.s = {}

    def setting_fresh(self, k):
        return self.s.get(k)

    def save_setting(self, k, v):
        self.s[k] = v

    redact = staticmethod(str)


class World:
    """One game a day per league from opening day; `have` is what's saved."""
    def __init__(self, saved_from=date(2026, 11, 11), broken=()):
        self.have = {(lg, d) for lg in fa.OPENS for d in self.days(lg) if d >= saved_from}
        self.broken, self.refits, self.boards, self.t = set(broken), 0, 0, 0.0

    @staticmethod
    def days(lg):
        s = fa.season_start(lg, TODAY)
        return [s + timedelta(days=i) for i in range((TODAY - s).days)]

    def stored(self, lg, since):
        return {d for g, d in self.have if g == lg and d >= since}

    def fetch(self, leagues, days, end, skip_events, skip_season_types, log):
        lg, out = leagues[0], {"completed": 0, "summaries": 0, "failures": 0}
        self.boards += days
        self.t += days
        for i in range(days):
            d = end - timedelta(days=i)
            assert d < TODAY and d >= fa.season_start(lg, TODAY)
            out["completed"] += 1
            if d in skip_events:
                continue
            if (lg, d) in self.broken:
                out["failures"] += 1
            else:
                self.have.add((lg, d))
                out["summaries"] += 1
        return {lg: out}

    def refit(self, core, force=False):
        assert force
        self.refits += 1
        return "refit", {"NBA": {"n": 1}}

    def go(self, core, budget=10**6):
        self.t = 0.0
        return fa.run(core, today=TODAY, budget_s=budget, fetch=self.fetch, stored=self.stored, refit=self.refit,
                      clock=lambda: self.t, log=lambda *a: None)

    def missing(self, lg):
        return [d for d in self.days(lg) if (lg, d) not in self.have]


def test_fills_the_start_of_the_season_once():
    c, w = Core(), World()
    assert w.missing("NFL") and w.missing("NBA")
    out = w.go(c)
    for lg in ("NBA", "NHL", "NFL"):
        assert not w.missing(lg) and out[lg]["done"], lg
    assert w.refits == 1 and "MLB" not in out                  # baseball is over in December
    w.boards = 0
    w.go(c)
    assert w.boards == 3 * fa.RECENT_DAYS and w.refits == 1    # after that, only the recent days


def test_a_missed_game_is_picked_up_the_next_day():
    c, w = Core(), World()
    w.go(c)
    gone = ("NHL", TODAY - timedelta(days=4))
    w.have.discard(gone)
    assert w.go(c)["NHL"]["added"] == 1 and gone in w.have


def test_stops_on_time_and_carries_on():
    c, w = Core(), World()
    assert not w.go(c, budget=45)["NFL"]["done"]
    for _ in range(30):
        w.go(c, budget=45)
    assert not any(w.missing(lg) for lg in ("NBA", "NHL", "NFL")) and w.refits >= 1


def test_a_game_espn_never_has_does_not_block_the_rest():
    bad = ("NBA", date(2026, 10, 22))
    c, w = Core(), World(broken=[bad])
    assert not w.go(c)["NBA"]["done"]                          # tried again next run first
    assert w.go(c)["NBA"]["done"] and w.missing("NBA") == [bad[1]]


def test_nothing_to_add_means_no_refit_and_bad_state_is_survived():
    c, w = Core(), World(saved_from=date(2026, 1, 1))
    c.s[fa.KEY] = "{broken"
    w.go(c)
    assert w.refits == 0
    c.s[fa.KEY] = '{"leagues": {"NBA": {"season": "2025-10-15", "through": "2026-06-01", "done": true}}}'
    assert w.go(c)["NBA"]["through"] == "2026-12-29"           # last season's marker doesn't cover this one


def test_preseason_is_left_out_by_the_fetcher():
    side = lambda i, w: {"homeAway": w, "score": "9", "team": {"id": i, "displayName": i}}
    ev = lambda i, kind: {"id": i, "date": "2026-10-16T23:00Z", "season": {"year": 2027, "type": kind}, "competitions": [
        {"competitors": [side("1", "home"), side("2", "away")], "status": {"type": {"completed": True}}}]}
    wrote = []
    got = backfill_5wk.run_backfill(
        leagues=["NBA"], days=1, end=date(2026, 10, 16), skip_season_types=(1,), include_players=False, delay=0,
        fetch_json=lambda url, params=None: {"events": [ev("pre", 1), ev("real", 2)]},
        upsert=lambda table, rows, key: wrote.extend(r["espn_event_id"] for r in rows), log=lambda *a: None)
    assert got["NBA"]["games"] == 1 and wrote == ["real"]
