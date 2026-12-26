"""Dec 18 2026: main-lines cadence bug (saved stamps read back as text)
and daily odds-credit pacing."""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import core  # noqa: E402
import credit_pace as cp  # noqa: E402
import logutil  # noqa: E402
import pull  # noqa: E402

NOW = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)


def _patch(name, value):
    old = getattr(core, name)
    setattr(core, name, value)
    return old


def test_main_last_read_back_from_json_text():
    stored = json.dumps({"NFL": "2026-12-17T14:40:00+00:00"})
    o1 = _patch("setting", lambda k: stored if k == "main_lines_last" else None)
    o2 = _patch("setting_fresh", lambda k: stored if k == "main_lines_last" else None)
    try:
        assert pull.load_main_last() == {"NFL": "2026-12-17T14:40:00+00:00"}
        assert pull.load_main_last(fresh=True)["NFL"].startswith("2026-12-17")
    finally:
        core.setting, core.setting_fresh = o1, o2


def test_main_last_bad_values_are_empty():
    for raw in (None, "", "not json", "[1, 2]", 5):
        o = _patch("setting", lambda k, raw=raw: raw)
        try:
            assert pull.load_main_last() == {}
        finally:
            core.setting = o


def test_cadence_applies_once_stamp_is_read():
    # NFL game 2 days out, snapshotted 20 minutes ago: not due again.
    stamp = (NOW - timedelta(minutes=20)).isoformat()
    assert pull.main_lines_due([2880], NOW, last_at=stamp) is False
    # Before the fix the stamp was lost (False = never) and it always pulled.
    assert pull.main_lines_due([2880], NOW, last_at=False) is True


def test_next_reset_and_days_left():
    assert cp.next_reset(date(2026, 12, 18), 1) == date(2027, 1, 1)
    assert cp.next_reset(date(2026, 12, 18), 20) == date(2026, 12, 20)
    assert cp.next_reset(date(2026, 12, 20), 20) == date(2027, 1, 20)
    assert cp.next_reset(date(2027, 1, 30), 31) == date(2027, 1, 31)
    assert cp.next_reset(date(2027, 2, 1), 31) == date(2027, 2, 28)
    assert cp.days_left(date(2026, 12, 18), 1) == 14
    assert cp.days_left(date(2026, 12, 31), 1) == 1


def test_roll_starts_day_and_learns_refill():
    st, changed = cp.roll({}, date(2026, 12, 18), 4000)
    assert changed and st == {"day": "2026-12-18", "start_left": 4000}
    st, changed = cp.roll(st, date(2026, 12, 18), 3900)
    assert not changed and st["start_left"] == 4000
    st, changed = cp.roll(st, date(2026, 12, 19), 3500)
    assert changed and st["start_left"] == 3500
    st, changed = cp.roll(st, date(2026, 12, 19), 20000)  # plan refilled
    assert changed and st["start_left"] == 20000 and st["reset_day"] == 19
    assert cp.roll(st, date(2026, 12, 19), None) == (st, False)


def test_budget_and_allows():
    today = date(2026, 12, 18)  # 14 days to Jan 1
    st = {"day": today.isoformat(), "start_left": 1500 + 14 * 100}
    assert cp.budget(st, today, 1500) == 100
    assert cp.allows(st, today, 2900, 30, 1500, 600)          # 0 used + 30
    assert cp.allows(st, today, 2830, 30, 1500, 600)          # 70 used + 30
    assert not cp.allows(st, today, 2829, 30, 1500, 600)      # 71 + 30 > 100
    assert cp.allows(st, today, 2600, 30, 1500, 60)           # last-minute
    assert not cp.allows(st, today, None, 30, 1500, 60)       # unknown balance
    assert cp.allows({}, today, 2600, 30, 1500, 600)          # no state yet
    assert cp.budget({"start_left": 1200}, today, 1500) == 0  # under floor
    assert cp.budget(st, today, 1500, env_reset_day=20) == 700  # 2 days left


def test_as_dict():
    assert cp.as_dict('{"a": 1}') == {"a": 1}
    assert cp.as_dict({"a": 1}) == {"a": 1}
    assert cp.as_dict("[1]") == {} and cp.as_dict("x") == {} and cp.as_dict(None) == {}


def test_run_due_counts_paced_and_keeps_closing():
    now = NOW
    jobs = [{"sport": "NBA", "est": 25, "markets": [], "board": None,
             "game": {"id": "close", "commence_time": (now + timedelta(minutes=45)).isoformat()}},
            {"sport": "NBA", "est": 25, "markets": [], "board": None,
             "game": {"id": "far", "commence_time": (now + timedelta(hours=6)).isoformat()}}]
    seen = []

    def handler(job, mins):
        seen.append(job["game"]["id"])
        return "pulled" if mins <= 90 else "paced"
    cov = pull.run_due(jobs, handler, now_fn=lambda: now)
    assert seen[0] == "close"
    assert cov["pulled"] == 1 and cov["skipped_paced"] == 1 and cov["skipped_credit"] == 0


def test_status_line_shows_budget():
    cov = {"at": NOW.isoformat(), "pulled": 1, "credits_left": 2800, "skipped_paced": 2,
           "pace": {"budget": 100, "spent": 40, "closing_reserve": 30, "resets": "2027-01-01",
                    "reset_day_known": False}}
    info, warns = logutil.pull_health_lines(cov, None, NOW)
    text = " ".join(info)
    assert "Today's odds credit budget: 100, 40 used" in text
    assert "30 kept for tonight's closing lines" in text
    assert "plan resets Jan 1 (assumed)" in text
    assert "2 board(s) held" in text
    assert not any("budget" in w for w in warns)


def _game(sport, hour, est, day=17):
    return sport, datetime(2026, 12, day, hour, 0, tzinfo=timezone.utc), est


def test_closing_reserve_counts_only_tonights_unstarted_games():
    # NOW is 10 AM Eastern, Dec 17.
    tz = core.LOCAL_TZ
    assert cp.closing_reserve([], NOW, tz, 6) == 0
    assert cp.closing_reserve([_game("NBA", 14, 15)], NOW, tz, 6) == 0             # already started
    assert cp.closing_reserve([_game("NBA", 5, 15, day=19)], NOW, tz, 6) == 0      # tomorrow night
    # 7 PM Eastern start: its board, plus main lines in the 5 o'clock and 6 o'clock hours.
    one = [("NBA", datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc), 15)]
    assert cp.closing_reserve(one, NOW, tz, 6) == 15 + 2 * 6
    # A second game at the same time shares the main-lines calls; another sport has its own.
    assert cp.closing_reserve(one * 2, NOW, tz, 6) == 30 + 12
    assert cp.closing_reserve(one + [("NHL", one[0][1], 11)], NOW, tz, 6) == 26 + 24


def test_reserve_holds_early_boards_but_never_closing_ones():
    state = {"day": "2026-12-17", "start_left": 10000, "reset_day": 1}
    today = date(2026, 12, 17)
    room = cp.budget(state, today, 1500)
    assert cp.allows(state, today, 10000, 15, 1500, 400, reserve=room - 15)
    assert not cp.allows(state, today, 10000, 15, 1500, 400, reserve=room - 14)
    assert cp.allows(state, today, 10000, 15, 1500, 60, reserve=10 ** 6)


def test_plan_lasts_to_the_refill_with_the_reserve():
    # Dec 26 2026: 10,931 left, 23 days to go, about 300 credits of closing pulls a night.
    def run(keep):
        left, missed = 10931, 0
        for i in range(23):
            today = date(2026, 12, 26) + timedelta(days=i)
            state = {"day": today.isoformat(), "start_left": left, "reset_day": 18}
            while cp.allows(state, today, left, 15, 1500, 400, reserve=300 if keep else 0) and state["start_left"] - left < 500:
                left -= 15
            if left - 300 >= 1500:
                left -= 300
            else:
                missed += 1
        return missed
    assert run(False) >= 4 and run(True) == 0


def test_tonight_reserve_survives_a_failed_games_list():
    start = (NOW + timedelta(hours=9)).isoformat()

    def events(sport):
        if sport == "NHL":
            raise RuntimeError("down")
        return [{"id": sport, "commence_time": start}] if sport == "NBA" else []
    old = _patch("list_events", events)
    try:
        assert pull.board_est("NBA") == 15
        assert pull.tonight_reserve(set(), NOW) == 15 + 2 * 6
    finally:
        core.list_events = old
