"""The nightly check: paired scoring, the safety switch, and a judge that cannot overrule the numbers."""
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import judge

NOW = datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc)   # 9 AM Eastern: Dec 25 is the newest night


def _rows(nights=8, games=8, app=0.0, tonight=None, truth=0.5, sport="NBA", market="Points", seed=1, props=40,
          last="2026-12-25", **extra):
    """Over lines at an even price. app: points the app sits above the books; tonight: same, newest night only."""
    rnd, out = random.Random(seed), []
    end = datetime.fromisoformat(last + "T23:30:00+00:00")
    for n in range(nights):
        start = end - timedelta(days=n)
        add = tonight if tonight is not None and n == 0 else app
        for g in range(games):
            for i in range(props):
                out.append({"pick_key": f"{n}-{g}-{i}-{sport}", "sport": sport, "event_id": f"{sport}{n}-{g}", "market": market,
                            "selection": f"P{i}", "side": "Over", "point": 10.5, "prob": 0.5 + add, "market_prob": 0.5,
                            "result": "win" if rnd.random() < truth else "loss",
                            "commence_time": start.isoformat(),
                            "board_pulled_at": (start - timedelta(hours=3)).isoformat(), **extra})
    return out


def test_harder_night_is_not_a_regression():
    # The books miss by the same amount, so a night of upsets moves both and the gap stays put.
    rows = judge.usable(_rows(app=0.0))
    g = judge.build_report(rows, now=NOW)["groups"]["NBA player"]
    assert g["last_night"]["gap"] == 0 and g["status"] in ("no_clear_change", "not_enough_games")


def test_bad_night_is_flagged_and_drift_needs_no_results():
    rows = judge.usable(_rows(app=0.01, tonight=0.15, games=25))
    rep = judge.build_report(rows, now=NOW)
    g = rep["groups"]["NBA player"]
    assert g["status"] == "regressed" and g["drift"] and rep["verdict"] == "regressed", g
    assert {f["type"] for f in rep["flags"]} == {"regression", "drift"}


def test_one_fluke_game_is_not_a_regression_or_a_pause():
    rows = _rows(app=0.0, nights=14, games=5)
    for r in rows:
        if r["event_id"] == "NBA0-0":
            r["prob"], r["result"] = 0.9, "loss"
    rows = judge.usable(rows)
    assert judge.build_report(rows, now=NOW)["groups"]["NBA player"]["status"] != "regressed"
    assert judge.update_switch({}, rows, NOW)[0] == {}


def test_too_few_games_says_so():
    rep = judge.build_report(judge.usable(_rows(games=2, tonight=0.2)), now=NOW)
    assert rep["verdict"] == "not_enough_games" and rep["flags"] == []


def test_started_and_ungraded_lines_never_count():
    rows = _rows(nights=1, games=1, props=3)
    rows[0]["board_pulled_at"] = rows[0]["commence_time"]
    rows[1]["result"] = "push"
    assert len(judge.usable(rows)) == 1


def test_todays_games_wait_for_tomorrow():
    rows = judge.usable(_rows(nights=2, last="2026-12-26"))
    assert judge.newest_night(rows, NOW) == "2026-12-25"


def test_switch_pauses_a_clear_loser_and_lets_it_back():
    bad = judge.usable(_rows(nights=14, app=0.12))
    state, changes = judge.update_switch({}, bad, NOW)
    assert "NBA player" in state and changes[0][1] == "paused"
    # Same morning again: nothing new to judge, no second message.
    assert judge.update_switch(state, bad, NOW) == (state, [])
    later = NOW + timedelta(days=4)
    # Paused lines ship the books' number (gap 0). The app's own saved number is still bad: stay paused.
    still = judge.usable(_rows(nights=4, last="2026-12-29", p_switch=0.62))
    assert "NBA player" in judge.update_switch(state, still, later)[0]
    good = judge.usable(_rows(nights=4, last="2026-12-29", p_switch=0.5))
    back, changes = judge.update_switch(state, good, later)
    assert back == {} and changes[0][1] == "resumed"


def test_switch_only_touches_its_own_group():
    get = {judge.SWITCH_KEY: json.dumps({"NBA player": {"on": "2026-12-25"}})}.get
    assert judge.paused(get, "NBA", "Points")
    assert not judge.paused(get, "NBA", "Moneyline") and not judge.paused(get, "NHL", "Points")
    assert not judge.paused({}.get, "NBA", "Points") and not judge.paused(lambda k: "{bad", "NBA", "Points")


def test_a_step_that_hurts_is_named():
    rows = judge.usable(_rows(nights=10, app=0.12, p_nudge=0.5, p_fade=0.5))
    rep = judge.build_report(rows, now=NOW)
    assert rep["steps"]["NBA: Calibration nudge"]["status"] == "hurting"
    assert "NBA: Big-gap pull back" not in rep["steps"]   # it moved nothing


def _answer(score=5, **k):
    return {"scores": {r: {"score": score, "why": "ok"} for r in judge.RUBRIC}, "findings": [],
            "summary": "All good.", "next_check": None, **k}


def test_judge_cannot_clear_a_flag_or_invent_numbers():
    rep = judge.build_report(judge.usable(_rows(app=0.01, tonight=0.15, games=25)), now=NOW)
    got = judge.check_judge(_answer(findings=[
        {"where": "NBA player", "type": "note", "text": "Up 40%", "evidence": "groups.NBA player.made_up"},
        {"where": "Lakers", "type": "note", "text": "x", "evidence": "groups.NBA player.change_z"}]), rep)
    assert got["scores"]["against_last_week"]["score"] == 2 and got["summary"] == ""
    assert {(f["where"], f["type"]) for f in got["findings"]} == {("NBA player", "regression"), ("NBA player", "drift")}
    assert all(isinstance(f["value"], float) for f in got["findings"])
    for junk in (None, [], {}, {"scores": {}}, _answer(score="5"), _answer(score=9), _answer(score=True)):
        assert judge.check_judge(junk, rep) is None


def test_ask_judge_reads_gemini_and_survives_failure():
    rep = judge.build_report(judge.usable(_rows()), now=NOW)

    class R:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}
    seen = []

    def post(url, **k):
        seen.append((url, k))
        return R(json.dumps(_answer(score=3)))
    got = judge.ask_judge(rep, key="k", post=post)
    assert got["total"] == 60 and got["summary"] == "All good."
    assert "k" == seen[0][1]["headers"]["x-goog-api-key"] and "key=" not in seen[0][0]
    assert judge.ask_judge(rep, key="k", post=lambda *a, **k: R("not json")) is None
    assert judge.ask_judge(rep, key="", post=post) is None


def _looks(rows, minutes=30, book="FanDuel", skip=()):
    seen = {r["event_id"]: r["commence_time"] for r in rows}
    return [{"id": i, "event_id": e, "best_book": book,
             "taken_at": (datetime.fromisoformat(t) - timedelta(minutes=minutes)).isoformat()}
            for i, (e, t) in enumerate(seen.items()) if e not in skip]


def test_missing_closing_odds_are_flagged():
    rows = judge.usable(_rows(nights=6, games=8))

    def feed(looks):
        rep = judge.build_report(rows, now=NOW, looks=looks)
        return rep["feed"], [f["type"] for f in rep["flags"]], rep
    assert feed(_looks(rows))[:2] == ({"games": 8, "missed": 0}, [])
    assert feed(_looks(rows, skip=("NBA0-0",)))[:2] == ({"games": 8, "missed": 1}, [])       # one late scratch of a pull
    # Too early, after the start, or only an exchange ask: none of them is a closing line.
    for looks in ([], _looks(rows, minutes=120), _looks(rows, minutes=-5), _looks(rows, book="Kalshi")):
        got, flags, rep = feed(looks)
        assert got["missed"] == 8 and flags == ["closing_missed"] and rep["verdict"] == "watch"
    fixed = judge.check_judge(_answer(), rep)
    assert fixed["findings"][0]["value"] == 8 and fixed["summary"] == ""
    assert judge.build_report(rows, now=NOW)["feed"] is None      # not read: say nothing


class _Core:
    def __init__(self, rows):
        self.rows, self.saved, self.sent, self.looks = rows, {}, [], _looks(rows)

    def _paged(self, table, params, cap=0, strict=False):
        assert strict
        if table == "props_snapshots":
            return self.looks
        assert table == "props_outcomes"
        return self.rows

    def setting_fresh(self, k):
        return self.saved.get(k)

    def save_setting(self, k, v):
        self.saved[k] = v

    def notify(self, title, body, tags=""):
        self.sent.append(body)


def test_run_saves_pushes_once_and_shows_on_the_record_tab():
    key = os.environ.pop("GEMINI_API_KEY", None)
    try:
        core = _Core(_rows(nights=14, app=0.12))
        rep = judge.run(core, NOW)
        assert rep["verdict"] == "regressed" and "NBA player" in rep["switch"] and rep["judge"] is None
        assert len(core.sent) == 1 and "Paused" in core.sent[0]
        judge.run(core, NOW + timedelta(hours=3))   # the noon run
        assert len(core.sent) == 1
        lines = judge.report_lines(core.saved.get)
        assert lines[0] == ("Nightly check, Dec 25", "Something got worse.")
        assert ("NBA player props", judge.FLAG_TEXT["paused"]) in lines
        assert judge.report_lines({}.get) == [] and judge.report_lines(lambda k: '{"night": 5}') == []
    finally:
        if key is not None:
            os.environ["GEMINI_API_KEY"] = key


def test_wired_into_pricing_saving_and_the_morning_job():
    root = os.path.join(os.path.dirname(__file__), "..")
    core = open(os.path.join(root, "core.py")).read()
    body = core[core.index("def _stamp_profile("):]
    assert body.index("_nudged, 4)") < body.index('r["p_pre_switch"] = r["p_cal"]') \
        < body.index('judge.paused(setting, sport, r.get("market"))') < body.index("stamp_canonical(r)\n    _refresh")
    assert '"_meta_p_pre_switch"' in core and "judge.report_lines(get_setting)" in core
    assert "judge.run(core)" in open(os.path.join(root, "jobs", "grade.py")).read()
    for col in judge.SELECT.split("book_probs->")[1:]:
        assert f'"{col.split(",")[0]}"' in core   # every stamp read here is one core saves


def test_a_paused_card_ships_the_books_number_and_saves_its_own():
    import core
    real = core.setting

    def price(on):
        core.setting = lambda k: json.dumps({"NBA player": {"on": "2026-12-25"}}) if on and k == judge.SWITCH_KEY else None
        r = {"sport": "NBA", "market": "Points", "selection": "A B", "side": "Over", "point": 20.5, "prob": 56.0,
             "prob_market": 52.0, "prob_consensus": 52.0, "price": -110, "books": 6, "event_id": "e", "game": "X @ Y",
             "model": {"prob": 66.0, "n": 30, "checks": []}, "commence_time": "2026-12-27T00:00:00Z",
             "home_team": "Y", "away_team": "X"}
        core._stamp_profile(r, "NBA", {}, {}, {}, {}, {}, {}, {}, set(), {}, {})
        return r, core.prob_meta(r)
    try:
        r, meta = price(False)
        own = r["p_cal"]
        assert own > 0.52 and "_meta_p_pre_switch" not in meta
        r, meta = price(True)
        assert r["prob"] == 52.0 and r["ev"] < 0 and meta["_meta_p_pre_switch"] == own
    finally:
        core.setting = real
