"""scripts/settings_tuner.py and the settings it may change in model.py."""
import json
import os
import random
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import model  # noqa: E402
import settings_tuner as t  # noqa: E402


def _log(n=50, seed=1, sport="NBA"):
    r = random.Random(seed)
    out = []
    for i in range(n):
        day = f"2026-{12 - i // 28:02d}-{28 - i % 28:02d}T23:00:00+00:00"
        out.append({"id": f"g{i}", "date": day, "home": None, "opp_id": "", "opp": "", "nums": {"minutes": 30 + r.random()},
                    "stats": {"points": r.randint(8, 30), "rebounds": r.randint(1, 12)}})
    return out


def _with(own, fn):
    was, model.TUNED = model.TUNED, own
    try:
        return fn()
    finally:
        model.TUNED = was


def _price(own, market="Rebounds", line=6.5):
    return _with(own, lambda: model.evaluate("NBA", "", "", "", market, line, "Over", games=_log(),
                                             game_time="2026-12-29T23:00:00+00:00"))["prob"]


def test_no_tuned_settings_is_todays_model():
    assert _price({}) == _price({"NBA": t.current("NBA")})
    assert model.setting("NHL", "half_life") == 120 and model.setting("NBA", "games") == 20
    assert model.setting("NBA", "width") == model.setting(None, "pull") == 1.0


def test_every_setting_reaches_the_price():
    for own in ({"half_life": 15}, {"games": 50}, {"width": 1.3}, {"pull": 4}, {"slice": 5}):
        assert any(_price({"NBA": own}, m, ln) != _price({}, m, ln) for m, ln in (("Rebounds", 8.5), ("Points", 24.5))), own


def test_one_sports_settings_leave_the_others_alone():
    assert _price({"NHL": {"games": 50}, "NCAAB": {"width": 1.3}}) == _price({})


def test_bad_settings_file_is_ignored():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.json")
        for raw in ("not json", "[]", '{"NBA": 3}', '{"NBA": {"games": 5000, "width": "wide", "pull": true, "zzz": 1}}'):
            with open(p, "w") as fh:
                fh.write(raw)
            assert model.load_tuned(p) == {}
        with open(p, "w") as fh:
            json.dump({"NHL": {"games": 35.0}}, fh)
        assert model.load_tuned(p) == {"NHL": {"games": 35}}
        assert model.load_tuned(os.path.join(d, "missing.json")) == {}


def _season(n=40):
    """n finished games on n days, one player."""
    day = lambda i: f"2026-{10 + i // 28:02d}-{1 + i % 28:02d}T23:00:00+00:00"
    return {"1": ("al", [t._game("NBA", f"g{i}", day(i), {"points": 10 + i % 9, "minutes": 30}, True, "7") for i in range(n)])}


def test_lines_never_see_the_game_or_later():
    rows = t.season_rows("NBA", "2026", _season(), {})
    assert rows
    for r in rows:
        assert all(g["date"] < r["d"] for g in r["log"]) and r["g"] not in {g["id"] for g in r["log"]}
        assert r["d"] >= "2026-10-31"                                  # opening weeks left out
    log = _season()["1"][1]
    line = t._line("Points", log, 20)
    log[20]["stats"]["points"] = 90
    assert t._line("Points", log, 20) == line                          # his own result can't move his line


def test_offline_and_no_tables_from_today():
    import requests
    import core
    keep = {k: getattr(model, k) for k in ("get", "get_obj", "defense_factor", "league_allowed", "nba_starters", "nfl_usage",
                                           "nhl_usage", "nfl_snaps", "nfl_depth_note", "league_prior_mu") if hasattr(model, k)}
    setting, request = core.setting, requests.sessions.Session.request
    mods = {m: sys.modules.get(m) for m in ("nfl_team_stats", "moneypuck")}
    try:
        t.quiet()
        assert model.defense_factor("x", "nba", "7", "G", "Points") is None and not model.nfl_usage()
        try:
            requests.get("https://example.com")
            raise AssertionError("went online")
        except RuntimeError:
            pass
    finally:
        for k, v in keep.items():
            setattr(model, k, v)
        core.setting, requests.sessions.Session.request = setting, request
        for m, v in mods.items():
            sys.modules.pop(m, None)
            if v is not None:
                sys.modules[m] = v


def test_join_drops_unclear_names():
    g = lambda i, d: {"id": i, "date": d}
    last = {"9": ("a smith", [g("old", "2025")]), "8": ("b jones", [g("x", "2025")]), "7": ("b jones", [g("y", "2025")])}
    this = {"1": ("a smith", [g("new", "2026")]), "2": ("b jones", [g("z", "2026")])}
    out = t.join(this, last)
    assert [x["id"] for x in out["1"]] == ["old", "new"] and [x["id"] for x in out["2"]] == ["z"]
    assert t.key_of("NHL", "Connor Murphy") == t.key_of("NHL", "C. Murphy") != t.key_of("NHL", "R. Murphy")


def test_real_lines_need_both_sides_and_a_result():
    logs = {"1": _season()["1"][1]}
    last = logs["1"][-1]
    doc = {"id": last["id"], "start": last["date"][:16] + "Z", "box": {}, "props": [
        ["1", "Total Points", 9.5, 9.5, "-110", "-110", ""], ["1", "Total Points", 9.5, 9.5, "-110", "-110", ""],
        ["1", "Total Rebounds", 4.5, 4.5, "-110", "-110", ""], ["2", "Total Points", 9.5, 9.5, "-110", "-110", ""]]}
    rows = t.real_rows("NBA", "now", [doc], logs)
    assert len(rows) == 1 and rows[0]["b"] == 0.5 and rows[0]["y"] == int(last["stats"]["points"] > 9.5)


def _fake(edge, games=200, start="2027-01-05", per=20, seed=3):
    """Lines where the challenger's chance is closer to the truth by edge."""
    r, rows = random.Random(seed), []
    for g in range(games):
        for _ in range(per):
            true = r.uniform(.3, .7)
            rows.append({"s": "now", "g": f"{g:04d}", "d": start, "m": "Points", "l": 1.5, "y": int(r.random() < true), "b": true,
                         "now": true + r.choice((-1, 1)) * .08, "new": true + r.choice((-1, 1)) * (.08 - edge)})
    return rows


def _faked(fn):
    was = t.price_all
    t.price_all = lambda sport, settings, rows: [[x["now"] for x in rows]] + [[x["new"] for x in rows]] * (len(settings) - 1)
    try:
        return fn()
    finally:
        t.price_all = was


def _on_trial():
    return {"settings": {**t.current("NBA"), "games": 35}, "base": t.current("NBA"), "words": "w", "since": "2027-01-01",
            "games": 0, "need": 150, "status": "running"}


def test_trial_waits_then_looks_once():
    rows = _fake(.08)
    short = _faked(lambda: t.trial("NBA", _on_trial(), rows[:149 * 20]))
    assert short["status"] == "running" and short["games"] == 149 and "alone" not in short
    old = [{**r, "d": "2026-12-20"} for r in rows]
    assert _faked(lambda: t.trial("NBA", _on_trial(), old))["games"] == 0        # games from before it was frozen
    done = _faked(lambda: t.trial("NBA", _on_trial(), rows))
    assert done["status"] == "passed" and done["alone"]["games"] == 150


def test_trial_rarely_passes_a_setting_that_is_no_better():
    lucky = sum(_faked(lambda: t.trial("NBA", _on_trial(), _fake(0, 150, seed=s)))["status"] == "passed" for s in range(100))
    assert lucky <= 8


def test_find_needs_every_season():
    good = [{**r, "s": s} for s in ("a", "b") for r in _fake(.08, 100)]
    best, table = _faked(lambda: t.find("NBA", good))
    assert best and all(x["qualifies"] for x in table)
    mixed = good + [{**r, "s": "c", "now": r["new"], "new": r["now"]} for r in _fake(.08, 40)]
    assert _faked(lambda: t.find("NBA", mixed))[0] is None


def test_step_moves_through_the_stages():
    state, find = {}, t.find
    own = {**t.current("NBA"), "games": 35}
    seen = []

    def fake_find(sport, rows, tried=()):
        seen.append(list(tried))
        return (None if own in tried else own), []
    t.find = fake_find
    try:
        now = _fake(.08, 60, "2026-12-20") + [{**r, "g": "x" + r["g"], "d": "2026-10-20"} for r in _fake(.08, 60)]
        me = t.step("NBA", state, [1], now, "2026-12-29")
        assert me["trial"]["since"] == "2026-12-30" and me["trial"]["status"] == "running"
        bad = [{**r, "now": r["new"], "new": r["now"]} for r in _fake(.08)] + now
        _faked(lambda: t.step("NBA", state, [1], bad, "2027-02-02"))
        assert me["trial"] is None and me["log"][-1]["status"] == "failed" and seen[-1] == [own]
        n = len(seen)
        t.step("NBA", state, [1], bad, "2027-02-09")
        assert len(seen) == n                                        # not searched again within AGAIN_DAYS
        me["trial"] = {**_on_trial(), "status": "passed", "alone": {"gain": .001, "z": 3}, "mixed": {"gain": 0, "z": 0}}
        assert "waiting for you to merge" in t.report(state, "2027-02-09")
        _with({"NBA": own}, lambda: t.step("NBA", state, [1], bad, "2027-02-10"))
        assert me["log"][-1]["status"] == "merged" and me["trial"] is None
        json.dumps(state)
    finally:
        t.find = find
