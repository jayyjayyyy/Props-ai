"""Test model round (Dec 17 2026): team and player name matching, period
lines, Anytime TD, this season's games, and the likeliest-bets list.
None of this feeds live picks."""
import math
from datetime import datetime, timedelta, timezone

import core
import shadow_trainer as st


def _team(att, dfn=None):
    return {"league_avg": 3.0, "home_edge": 1.03,
            "att": dict(att), "def": dict(dfn or {k: 1.0 for k in att}),
            "margin_sd": 2.3, "total_sd": 2.3, "margin_total_corr": 0.0}


# ---------- team names ----------

def test_team_names_spelling_and_city_only():
    p = _team({"St. Louis Blues": 1.0, "Boston": 1.1, "Boston Bruins": 0.9,
               "NY Rangers Rangers": 1.0, "Utah": 1.0})
    assert st.team_names(p, "St Louis Blues") == ["St. Louis Blues"]
    assert set(st.team_names(p, "Boston Bruins")) == {"Boston Bruins", "Boston"}
    assert st.team_names(p, "New York Rangers") == ["NY Rangers Rangers"]
    assert st.team_names(p, "Utah Mammoth") == ["Utah"]
    assert st.team_names(p, "Nobody FC") == []


def test_team_names_city_shared_by_two_teams_is_not_guessed():
    p = _team({"New York": 1.0, "New York Rangers": 1.0, "New York Islanders": 1.0})
    assert st.team_names(p, "New York Rangers") == ["New York Rangers"]


def test_team_rating_combines_split_entries():
    p = _team({"Boston": 1.21, "Boston Bruins": 1.0})
    a, _d = st.team_rating(p, "Boston Bruins")
    assert abs(a - 1.1) < 1e-9
    assert st.team_rating(p, "Unknown") is None


def test_unify_team_names_in_one_fit():
    canon = st._unify_team_names({"Boston", "Boston Bruins", "Toronto Maple Leafs"})
    assert canon["Boston"] == "Boston Bruins"
    assert canon["Toronto Maple Leafs"] == "Toronto Maple Leafs"


def _games(teams, n_rounds, start="2026-10-01", extra=()):
    out, d0 = [], datetime.fromisoformat(start)
    i = 0
    for r in range(n_rounds):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                i += 1
                out.append({"home_team": h, "away_team": a,
                            "home_score": 3 + (i % 3), "away_score": 2 + (i % 2),
                            "game_date": (d0 + timedelta(days=i % 60)).date().isoformat()})
    return out + list(extra)


def test_fit_drops_exhibition_teams():
    teams = ["A Aces", "B Bees", "C Cats", "D Dogs", "E Eels"]
    star = [{"home_team": "Team Shaq", "away_team": "A Aces", "home_score": 150,
             "away_score": 140, "game_date": "2026-10-20"}]
    fit = st.fit_team_model("NHL", _games(teams, 3, extra=star))
    assert fit and "Team Shaq" not in fit["att"]
    assert fit["team_games"]["A Aces"] == 24  # the exhibition game isn't counted


# ---------- players ----------

def _pm(players):
    return {"prior_rate": 0.1, "players": players, "ref_date": "2026-06-01"}


def test_player_initials_match():
    m = _pm({"afox": {"name": "A. Fox", "mean": 0.8, "sd": 0.9, "games": 70},
             "dstrome": {"name": "D. Strome", "mean": 0.6, "sd": 0.8, "games": 60}})
    assert st.player_proj(m, "adam fox")["mean"] == 0.8
    assert st.player_proj(m, "dylan strome")["mean"] == 0.6
    assert st.player_proj(m, "bob fox") is None


def test_full_stored_names_do_not_match_by_initial():
    m = _pm({"adam fox": {"name": "Adam Fox", "mean": 0.8, "sd": 0.9, "games": 70}})
    assert st.player_proj(m, "alex fox") is None
    assert st.player_proj(m, "adam fox")["mean"] == 0.8


def test_player_initials_same_name_two_keys_combine():
    m = _pm({"afox": {"name": "A. Fox", "mean": 1.0, "sd": 1.0, "games": 30},
             "a fox": {"name": "A.Fox", "mean": 2.0, "sd": 1.0, "games": 10}})
    assert abs(st.player_proj(m, "adam fox")["mean"] - 1.25) < 1e-9


def test_player_initials_different_names_are_not_guessed():
    m = _pm({"afox": {"name": "A. Fox", "mean": 1.0, "sd": 1.0, "games": 30},
             "afoxx": {"name": "A. Foxx", "mean": 2.0, "sd": 1.0, "games": 10},
             "a fox jr": {"name": "A. Fox Jr", "mean": 2.0, "sd": 1.0, "games": 10}})
    assert st.player_proj(m, "adam fox") is None


def test_anytime_td():
    pm = {"Anytime TD": _pm({"joe back": {"name": "Joe Back", "mean": 0.5,
                                          "sd": 0.7, "games": 12}})}
    p = st.anytime_prob(pm, "Anytime TD", "joe back", "yes")
    assert abs(p - (1 - math.exp(-0.5))) < 1e-9
    assert abs(st.anytime_prob(pm, "Anytime TD", "joe back", "no") - math.exp(-0.5)) < 1e-9
    pick = {"sport": "NFL", "market": "Anytime TD", "selection": "Joe Back", "side": "Yes"}
    assert abs(st.shadow_prob_for_pick({"player": pm}, pick) - p) < 1e-9


# ---------- period lines ----------

def test_period_params_scale():
    t = _team({"A": 1.0, "B": 1.0})
    t.update(league_avg=110.0, margin_sd=12.0, total_sd=18.0)
    h = st.period_params(t, "NBA", "1H")
    assert h["league_avg"] == 55.0
    assert abs(h["margin_sd"] - 12.0 * math.sqrt(0.5)) < 1e-9
    assert st.period_params(t, "NBA", "1P") is None


def test_period_picks_priced():
    t = _team({"Away Team": 1.0, "Home Team": 1.0})
    t.update(league_avg=110.0, margin_sd=12.0, total_sd=18.0)
    p = st.shadow_prob_for_pick({"team": t}, {
        "sport": "NBA", "market": "1H Total", "side": "Over", "point": 220.5,
        "home_team": "Home Team", "away_team": "Away Team"})
    assert p is not None and p < 0.05 + 0.01  # half a game won't reach a full-game total
    ml = st.shadow_prob_for_pick({"team": t}, {
        "sport": "NBA", "market": "1Q Moneyline", "side": "Home Team",
        "home_team": "Home Team", "away_team": "Away Team"})
    full = st.shadow_prob_for_pick({"team": t}, {
        "sport": "NBA", "market": "Moneyline", "side": "Home Team",
        "home_team": "Home Team", "away_team": "Away Team"})
    assert ml is not None and 0.5 < ml < full  # a quarter is closer to a coin flip


def test_nhl_period_total_counts_goals():
    t = _team({"Away Team": 1.0, "Home Team": 1.0})
    over = st.shadow_prob_for_pick({"team": t}, {
        "sport": "NHL", "market": "1P Total", "side": "Over", "point": 1.5,
        "home_team": "Home Team", "away_team": "Away Team"})
    under = st.shadow_prob_for_pick({"team": t}, {
        "sport": "NHL", "market": "1P Total", "side": "Under", "point": "1.5",
        "home_team": "Home Team", "away_team": "Away Team"})
    eh, ea = st.expected_scores(st.period_params(t, "NHL", "1P"), "Home Team", "Away Team")
    lam = eh + ea
    assert abs(over - (1 - math.exp(-lam) * (1 + lam))) < 1e-9
    assert abs(over + under - 1) < 1e-9
    assert st.shadow_prob_for_pick({"team": t}, {
        "sport": "NHL", "market": "1P Total", "side": "Over", "point": 1.5,
        "home_team": "Home Team", "away_team": "Nobody"}) is None


def test_poisson_push_left_out():
    p = st.poisson_over(2.0, 2, "over")
    q = st.poisson_over(2.0, 2, "under")
    assert abs(p + q - 1) < 1e-9


# ---------- this season's games ----------

def test_merge_team_blends_by_games():
    hist = _team({"Boston Bruins": 1.2, "Toronto Maple Leafs": 1.0})
    hist["ref_date"] = "2026-12-01"
    cur = _team({"Boston Bruins": 0.8, "Seattle Kraken": 1.1})
    cur.update(team_games={"Boston Bruins": 20, "Seattle Kraken": 20}, games=30)
    out = st.merge_team("NHL", hist, cur, "2026-12-01")
    w = st.HIST_TEAM_GAMES["NHL"]
    want = math.exp((w * math.log(1.2) + 20 * math.log(0.8)) / (w + 20))
    assert abs(out["att"]["Boston Bruins"] - want) < 1e-3
    assert out["att"]["Toronto Maple Leafs"] == 1.0
    assert out["att"]["Seattle Kraken"] == 1.1


def test_merge_team_absorbs_old_spellings():
    hist = _team({"Boston": 1.2, "St. Louis Blues": 1.0})
    hist["ref_date"] = "2026-12-01"
    cur = _team({"Boston Bruins": 1.2, "St Louis Blues": 1.0})
    cur.update(team_games={"Boston Bruins": 10, "St Louis Blues": 10}, games=10)
    out = st.merge_team("NHL", hist, cur, "2026-12-01")
    assert "Boston" not in out["att"] and "St. Louis Blues" not in out["att"]
    assert abs(out["att"]["Boston Bruins"] - 1.2) < 1e-3


def test_merge_team_nfl_full_name_gets_the_blend():
    hist = _team({"KC": 1.2, "Kansas City Chiefs": 1.2, "BUF": 1.0, "Buffalo Bills": 1.0})
    hist["ref_date"] = "2026-12-01"
    cur = _team({"KC": 0.8, "Kansas City Chiefs": 0.8, "BUF": 1.0, "Buffalo Bills": 1.0})
    cur.update(team_games={"KC": 6, "BUF": 6}, games=6)
    out = st.merge_team("NFL", hist, cur, "2026-12-01")
    assert 0.8 < out["att"]["KC"] < 1.2
    assert out["att"]["Kansas City Chiefs"] == out["att"]["KC"]


def test_merge_player_shared_initials_skip_history():
    hist = {"Points": _pm({"saho": {"name": "S. Aho", "mean": 1.0, "sd": 1.0,
                                    "games": 80, "eff_games": 80}})}
    cur = {"Points": {"prior_rate": 0.1, "ref_date": "2026-12-16", "players": {
        "sebastian aho": {"name": "Sebastian Aho", "mean": 0.9, "sd": 0.9, "games": 25},
        "sam aho": {"name": "Sam Aho", "mean": 0.2, "sd": 0.4, "games": 25}}}}
    players = st.merge_player("NHL", hist, cur, "2026-06-01")["Points"]["players"]
    assert players["sebastian aho"]["mean"] == 0.9 and players["sam aho"]["mean"] == 0.2


def test_merge_player_joins_key_spellings():
    hist = {"Points": _pm({"cmcdavid": {"name": "C. McDavid", "mean": 1.5, "sd": 1.0, "games": 50},
                           "c mcdavid": {"name": "C. McDavid", "mean": 1.5, "sd": 1.0, "games": 50}})}
    cur = {"Points": {"prior_rate": 0.1, "ref_date": "2026-12-16", "players": {
        "c mcdavid": {"name": "C. McDavid", "mean": 1.0, "sd": 1.0, "games": 30}}}}
    players = st.merge_player("NHL", hist, cur, "2026-06-01")["Points"]["players"]
    assert "cmcdavid" not in players and 1.0 < players["c mcdavid"]["mean"] < 1.5
    assert st.player_proj({"players": players}, "connor mcdavid") is players["c mcdavid"]


def test_merge_player_blends_and_replaces_initial_entry():
    hist = {"Points": _pm({"afox": {"name": "A. Fox", "mean": 1.0, "sd": 1.0,
                                    "games": 80, "eff_games": 80}})}
    cur = {"Points": {"prior_rate": 0.1, "ref_date": "2026-12-16",
                      "players": {"adam fox": {"name": "Adam Fox", "mean": 0.5,
                                               "sd": 0.7, "games": 25}}}}
    out = st.merge_player("NHL", hist, cur, "2026-06-01")
    players = out["Points"]["players"]
    assert "afox" not in players
    cap = st.HIST_PLAYER_GAMES["NHL"]
    assert abs(players["adam fox"]["mean"] - (cap * 1.0 + 25 * 0.5) / (cap + 25)) < 1e-3


def test_effective_params_skips_season_already_in_history():
    hist = {"team": _team({"A": 1.0}), "player": None}
    cur = {"season": 2026, "team": _team({"A": 2.0}), "player": None,
           "games": 10, "at": "x"}
    cur["team"]["team_games"] = {"A": 10}
    state = st._parse_state({"params": {"NHL": hist}, "current": {"NHL": cur},
                             "seasons": {"NHL": [2025]}})
    assert st.effective_params(state, "2026-12-01")["NHL"]["team"]["att"]["A"] > 1.0
    state["seasons"]["NHL"] = [2025, 2026]
    assert st.effective_params(state, "2026-12-01")["NHL"]["team"]["att"]["A"] == 1.0


def test_effective_params_without_current_is_history():
    hist = {"team": _team({"A": 1.0}), "player": None}
    state = st._parse_state({"params": {"NHL": hist}})
    assert st.effective_params(state)["NHL"] is hist


def test_current_due():
    now = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)
    fresh = (now - timedelta(hours=2)).isoformat()
    old = (now - timedelta(hours=30)).isoformat()
    state = {"current": {
        "NBA": {"at": fresh, "fit_version": st.PLAYER_FIT_VERSION},
        "NHL": {"at": old, "fit_version": st.PLAYER_FIT_VERSION},
        "NFL": {"at": old, "fit_version": st.PLAYER_FIT_VERSION,
                "tried_at": fresh, "error": "x"},
        "NCAAB": {"fit_version": st.PLAYER_FIT_VERSION,
                  "tried_at": (now - timedelta(hours=4)).isoformat(), "error": "x"},
    }}
    due = st.current_due(state, now)
    assert "NBA" not in due and "NFL" not in due
    assert due[:2] == ["NCAAF", "NHL"]  # never tried first, then oldest
    assert "NCAAB" in due


def _fake_units(league_season):
    teams = ["A Aces", "B Bees", "C Cats", "D Dogs", "E Eels"]
    games = _games(teams, 3)
    players = []
    for g in games:
        players.append({"player_key": "adam fox", "player_name": "Adam Fox", "played": True,
                        "game_date": g["game_date"],
                        "stats": {"points": 1, "shotsOnGoal": 3, "assists": 1, "goals": 0,
                                  "blockedShots": 1, "timeOnIceMinutes": 22}})
        players.append({"player_key": "zed one", "player_name": "Zed One", "played": True,
                        "game_date": g["game_date"],
                        "stats": {"points": 0, "shotsOnGoal": 1, "assists": 0, "goals": 0,
                                  "blockedShots": 0, "timeOnIceMinutes": 12}})
    games.append({"home_team": "A Aces", "away_team": "B Bees", "home_score": None,
                  "away_score": None, "game_date": "2026-12-20"})
    return games, players, []


def test_fit_current_with_fake_download():
    now = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)
    e = st.fit_current("NHL", now, load_unit=_fake_units, log=lambda *_: None)
    assert e["season"] == 2027 and e["games"] == 60 and not e.get("error")
    assert e["team"] and "A Aces" in e["team"]["att"]
    assert "adam fox" in e["player"]["Points"]["players"]


def test_fit_current_error_path():
    def boom(_u):
        raise RuntimeError("download failed")
    now = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)
    e = st.fit_current("NHL", now, load_unit=boom, log=lambda *_: None)
    assert e["error"].startswith("download failed") and "team" not in e


def _run(state, fit, now):
    saved = {}
    orig = st.fit_current
    st.fit_current = fit
    try:
        import json
        st.maybe_run(lambda k: json.dumps(state) if k == st.STATE_KEY else None,
                     lambda k, v: saved.__setitem__(k, v),
                     lambda *a, **k: [], budget_s=600, log=lambda *_: None, now=now)
    finally:
        st.fit_current = orig
    return saved


def test_maybe_run_saves_this_season_and_keeps_good_fit_on_error():
    import json
    now = datetime(2026, 12, 17, 15, tzinfo=timezone.utc)
    stamp = (now - timedelta(hours=30)).isoformat()
    others = {lg: {"at": now.isoformat(), "season": 1,
                   "fit_version": st.PLAYER_FIT_VERSION}
              for lg in st.CURRENT_LEAGUES}
    good = {"at": stamp, "season": 2027, "fit_version": st.PLAYER_FIT_VERSION,
            "games": 10, "team": _team({"A": 1.0}), "player": None}
    state = {"current": dict(others, NHL=good)}

    def failing(league, now_, log=print):
        return {"tried_at": now_.isoformat(), "season": 2027, "error": "offline"}
    saved = _run(state, failing, now)
    cur = json.loads(saved[st.STATE_KEY])["current"]["NHL"]
    assert cur["error"] == "offline" and cur["team"] and cur["at"] == stamp
    status = json.loads(saved[st.STATUS_KEY])
    assert status["per_league"]["NHL"]["this_season_error"] == "offline"

    def ok(league, now_, log=print):
        return {"at": now_.isoformat(), "season": 2027, "games": 12,
                "team": _team({"A": 1.1}), "player": None}
    saved = _run(state, ok, now)
    cur = json.loads(saved[st.STATE_KEY])["current"]["NHL"]
    assert cur["games"] == 12 and "error" not in cur

    def thin(league, now_, log=print):
        return {"at": now_.isoformat(), "season": 2027, "games": 0,
                "team": None, "player": None}
    saved = _run(state, thin, now)
    cur = json.loads(saved[st.STATE_KEY])["current"]["NHL"]
    assert cur["team"] and cur["at"] == stamp and cur["error"].startswith("incomplete")


# ---------- the likeliest-bets list ----------

def test_shadow_likeliest():
    rows = [
        {"sport": "NBA", "game": "A @ B", "market": "Points", "selection": "Joe", "side": "Over",
         "point": 20.5, "shadow_prob": 0.62, "market_prob": 50.0, "prob": 55.0},
        {"sport": "NBA", "game": "A @ B", "market": "Points", "selection": "Joe", "side": "Over",
         "point": 20.5, "shadow_prob": 0.62, "market_prob": 50.0},  # same bet twice
        {"sport": "NBA", "market": "Moneyline", "selection": "B", "side": "B",
         "shadow_prob": 0.9, "market_prob": 85.0},  # heavy favorite: left out
        {"sport": "NBA", "market": "Points", "selection": "Al", "side": "Over", "point": 30.5,
         "shadow_prob": 0.8, "market_prob": 0.5, "alt": True},  # alt line: left out
        {"sport": "NHL", "market": "Points", "selection": "Kim", "side": "Under", "point": 0.5,
         "shadow_prob": 0.58, "market_prob": 0.45},
        {"sport": "NHL", "market": "Points", "selection": "Lee", "side": "Over", "point": 0.5},
        "not a row",
    ]
    top = core.shadow_likeliest(rows)
    assert [d["selection"] for d in top] == ["Joe", "Kim"]
    assert top[0]["test"] == 62.0 and top[0]["live"] == 55.0 and top[0]["book"] == 50.0
    assert top[1]["live"] is None and top[1]["edge"] == 13.0
    assert core.shadow_likeliest(rows, n=1) == top[:1]
    assert core.shadow_likeliest(None) == []


def test_training_report_mentions_this_season():
    import json
    status = {"per_league": {"NHL": {"graded_shadow_games": 3, "this_season_games": 550}}}
    lines = dict(core.training_report(
        get_setting=lambda k: json.dumps(status) if k == st.STATUS_KEY else None))
    assert "NHL 550" in lines["Test model"]


def _nhl_rows(key, pid, name, n, pts, start="2026-10-10"):
    d0 = datetime.fromisoformat(start)
    return [{"player_key": key, "player_id": pid, "player_name": name, "played": True,
             "game_date": (d0 + timedelta(days=i)).date().isoformat(),
             "stats": {"goals": 0, "assists": pts, "points": pts, "shotsOnGoal": 2,
                       "blockedShots": 1, "timeOnIceMinutes": 15}}
            for i in range(n)]


def test_fit_player_model_leaves_out_key_shared_by_two_ids():
    rows = (_nhl_rows("s aho", "1", "S. Aho", 20, 1)
            + _nhl_rows("s aho", "2", "S. Aho", 20, 0)
            + _nhl_rows("c mcdavid", "3", "C. McDavid", 20, 2))
    fit = st.fit_player_model("NHL", rows, min_games=5)
    for market in fit.values():
        assert "s aho" not in market["players"]
        assert market["ambiguous"] == ["saho"]
    assert "c mcdavid" in fit["Points"]["players"]


def test_fit_player_model_key_goes_to_player_with_nearly_all_games():
    rows = (_nhl_rows("s aho", "1", "S. Aho", 40, 1)
            + _nhl_rows("s aho", "2", "S. Aho", 2, 0)
            + _nhl_rows("c mcdavid", "3", "C. McDavid", 20, 2))
    fit = st.fit_player_model("NHL", rows, min_games=5)
    p = fit["Points"]["players"]["s aho"]
    assert p["games"] == 40 and "ambiguous" not in fit["Points"]


def test_fit_player_model_one_id_is_not_ambiguous():
    rows = _nhl_rows("s aho", "1", "S. Aho", 30, 1) + _nhl_rows("c mcdavid", "3", "C. McDavid", 30, 2)
    fit = st.fit_player_model("NHL", rows, min_games=5)
    assert "s aho" in fit["Points"]["players"] and "ambiguous" not in fit["Points"]


def test_merge_player_drops_history_for_ambiguous_name():
    hist = {"Points": _pm({"saho": {"name": "S. Aho", "mean": 1.0, "sd": 1.0,
                                    "games": 80, "eff_games": 80}})}
    cur = {"Points": {"prior_rate": 0.1, "ref_date": "2026-12-16", "ambiguous": ["saho"],
                      "players": {"c mcdavid": {"name": "C. McDavid", "mean": 1.2,
                                                "sd": 1.0, "games": 25}}}}
    players = st.merge_player("NHL", hist, cur, "2026-06-01")["Points"]["players"]
    assert "saho" not in players
    assert st.player_proj({"players": players}, "Sebastian Aho") is None


def test_bounded_returns_fallback_when_slow():
    import time as _t
    fb = {"error": "slow"}
    assert st._bounded(lambda: {"ok": 1}, 5, fb) == {"ok": 1}
    t0 = _t.monotonic()
    assert st._bounded(lambda: _t.sleep(3) or {"ok": 1}, 1, fb) is fb
    assert _t.monotonic() - t0 < 2.5


def test_bounded_turns_exception_into_error():
    def boom():
        raise RuntimeError("bad file")
    out = st._bounded(boom, 5, {"tried_at": "x", "error": "slow"})
    assert out["tried_at"] == "x" and "bad file" in out["error"]


def test_current_download_uses_short_timeout():
    seen = {}
    orig_load, orig_fetch = st.hw.load_unit, st.hw.fetch_text

    def fake_fetch(url, timeout=120):
        seen["timeout"] = timeout
        return ""

    def fake_load(unit, fetch_text_fn=None):
        fetch_text_fn("https://example.invalid/x.csv")
        return [], [], []
    try:
        st.hw.fetch_text, st.hw.load_unit = fake_fetch, fake_load
        st._load_current("NHL:2026")
    finally:
        st.hw.load_unit, st.hw.fetch_text = orig_load, orig_fetch
    assert seen["timeout"] == st.CURRENT_FETCH_TIMEOUT_S
