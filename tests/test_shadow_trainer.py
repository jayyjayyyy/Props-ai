"""Shadow trainer: leakage guards, fingerprint trigger, gate, grading."""
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import history_backtest
import shadow_trainer as st
from logutil import shadow_lines


def _games(n=80, season_year=2025, strong="Strong", weak="Weak"):
    games = []
    for i in range(n):
        home, away = (strong, weak) if i % 2 == 0 else (weak, strong)
        hs = 115 if home == strong else 95
        aws = 95 if home == strong else 115
        games.append({
            "league": "NBA", "espn_event_id": str(i),
            "game_date": f"{season_year}-11-{(i % 28) + 1:02d}T12:00:00+00:00",
            "season_year": season_year + 1,
            "home_team": home, "away_team": away,
            "home_score": hs + (i % 5), "away_score": aws - (i % 3),
            "neutral_site": False, "source": "history_sdv_nba_box",
        })
    return games


def _players(n_games=40, season_year=2025):
    rows = []
    for i in range(n_games):
        rows.append({
            "league": "NBA", "espn_event_id": str(i),
            "game_date": f"{season_year}-11-{(i % 28) + 1:02d}T12:00:00+00:00",
            "player_id": "10", "player_key": "a star",
            "player_name": "A Star", "position": "G", "team": "Strong",
            "played": True, "starter": True,
            "stats": {"minutes": 32, "points": 24 + (i % 7),
                      "rebounds": 6, "assists": 5,
                      "threePointFieldGoalsMade": 3},
            "source": "history_sdv_nba_box",
        })
    return rows


def test_team_model_rates_strong_team_and_prices_markets():
    params = st.fit_team_model("NBA", _games())
    assert params and params["att"]["Strong"] > params["att"]["Weak"]
    p = st.team_prob(params, "Strong", "Weak", "Moneyline", "home")
    assert p > 0.8
    p_away = st.team_prob(params, "Strong", "Weak", "Moneyline", "away")
    assert abs(p + p_away - 1) < 0.02
    assert st.team_prob(params, "Strong", "Weak", "Game Total", "over",
                        point=150) > 0.9
    assert st.team_prob(params, "Strong", "Weak", "Team Total", "home",
                        point=100) > 0.5
    # Unknown team: never guess a rating.
    assert st.team_prob(params, "Nope", "Weak", "Moneyline", "home") is None


def test_player_model_opportunity_shrinkage_and_prob():
    model = st.fit_player_model("NBA", _players(60))
    proj = model["Points"]["players"]["a star"]
    assert 20 < proj["mean"] < 32 and proj["sd"] > 1
    assert st.player_prob(model, "Points", "a star", "over", 10) > 0.95
    assert st.player_prob(model, "Points", "a star", "under", 40) > 0.95
    assert st.player_prob(model, "Points", "nobody", "over", 10) is None
    # Too few games: no projection ships.
    assert st.fit_player_model("NBA", _players(4)) is None


def test_player_model_adds_opportunity_and_conditional_variance_components():
    rows = []
    for i in range(60):
        opp = 20 if i % 2 == 0 else 40
        residual = (-3, -1, 0, 1, 3)[i % 5]
        rows.append({
            "league": "NBA", "game_date": "2026-12-01T12:00:00+00:00",
            "player_id": "variance-1", "player_key": "variance player",
            "player_name": "Variance Player", "played": True,
            "stats": {
                "minutes": opp, "points": max(0, round(0.75 * opp + residual)),
                "rebounds": 5, "assists": 4,
                "threePointFieldGoalsMade": 2,
            },
        })
    model = st.fit_player_model("NBA", rows, ref_date="2026-12-01")
    proj = model["Points"]["players"]["variance player"]
    opps = [r["stats"]["minutes"] for r in rows]
    vals = [r["stats"]["points"] for r in rows]
    opp_mu = sum(opps) / len(opps)
    opp_sd = max((sum((o - opp_mu) ** 2 for o in opps) / len(opps)) ** 0.5,
                 0.12 * opp_mu)
    rate = proj["mean"] / proj["opp_mu"]
    residual_var = sum((v - rate * o) ** 2 for o, v in zip(opps, vals)) / len(rows)
    expected_var = max(residual_var, proj["mean"], 0.05) + (rate * opp_sd) ** 2
    assert abs(proj["sd"] ** 2 - expected_var) < 0.15
    # The opportunity variance is additive, not merely a competing floor.
    assert proj["sd"] ** 2 > max(residual_var, proj["mean"], 0.05)


def test_player_model_includes_played_zero_opportunity_games():
    rows = []
    for i in range(60):
        zero = i >= 10
        rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "rb-2", "player_key": "change of pace",
            "player_name": "Change of Pace", "played": True,
            "stats": {
                "carries": 0 if zero else 10,
                "targets": 0 if zero else 5,
                "rushing_yards": 0 if zero else 40,
                "receiving_yards": 0 if zero else 20,
            },
        })
    model = st.fit_player_model("NFL", rows)
    proj = model["Rush+Rec Yds"]["players"]["change of pace"]
    # Ten of sixty played games had no touches. Workload must average those
    # games in instead of conditioning the projection on a touch occurring.
    assert proj["games"] == 60
    assert proj["opp_mu"] < 3.0
    assert proj["mean"] < 12.0


def test_nfl_rush_rec_uses_carries_plus_targets_as_opportunities():
    # nflverse can omit a zero-valued stat column for a player who had no
    # opportunities in that group; retain the known rushing opportunities.
    assert st._opportunity_value({"carries": 10}, ("carries", "targets")) == 10
    assert st._opportunity_value({}, ("carries", "targets")) is None
    rows = []
    for i in range(60):
        rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "rb-1", "player_key": "lead back",
            "player_name": "Lead Back", "played": True,
            "stats": {"carries": 10, "targets": 5,
                      "rushing_yards": 40, "receiving_yards": 20},
        })
    model = st.fit_player_model("NFL", rows)
    proj = model["Rush+Rec Yds"]["players"]["lead back"]
    # The combined market rate is 60 yards / 15 touches = 4.0,
    # not 12.0 yards per target; projected opportunity is also 15.
    assert model["Rush+Rec Yds"]["prior_rate"] == 4.0
    assert proj["opp_mu"] == 15.0
    assert proj["mean"] < 70


def test_walk_forward_uses_only_earlier_seasons():
    games = _games(60, 2023) + _games(60, 2024)
    players = _players(30, 2023) + _players(30, 2024)
    rows = st.walk_forward_history("NBA", games, players, [2024, 2025])
    assert rows
    # Every test row is in the newest season; features cut off before it.
    assert all(r["commence_time"] >= "2024-11" for r in rows)
    assert all(r["feature_cutoff"] < r["commence_time"] for r in rows)
    rep = history_backtest.walk_forward(rows)
    assert rep["leakage_dropped"] == 0
    # History alone has no current/market probs: gate must not pass.
    assert not rep["promotion_gate"]["passed"]
    # One season is not enough to walk forward.
    assert st.walk_forward_history("NBA", games, players, [2025]) == []


def test_training_grade_seasons_and_fingerprint():
    marker = {
        "done": ["NBA:2026", "NBA:2025", "NHL:2026"],
        "progress": {}, "failures": {},
        "reports": {
            "NBA:2026": {"training_grade": True},
            "NBA:2025": {"training_grade": False},
            "NHL:2026": {"training_grade": True},
        },
    }
    grade = st.training_grade_seasons(marker)
    assert grade["NBA"] == [2026]      # failed season excluded
    assert grade["NHL"] == [2026]
    assert grade["NFL"] == []
    assert st.fingerprint("NBA", [2026]) != st.fingerprint("NBA", [2026, 2025])
    assert st.fingerprint("NBA", [2025, 2026]) == \
        st.fingerprint("NBA", [2026, 2025])



def test_walk_forward_skips_missing_stats_but_keeps_verified_zero_opportunity():
    train = _players(60, 2022)
    base_stats = {"minutes": 30, "points": 24, "rebounds": 5,
                  "assists": 4, "threePointFieldGoalsMade": 2}
    test_rows = []
    for event_id, stats in (
        ("valid", dict(base_stats)),
        ("missing", {k: v for k, v in base_stats.items() if k != "points"}),
        ("zero-opportunity", {"minutes": 0, "rebounds": 0, "assists": 0,
                              "threePointFieldGoalsMade": 0}),
    ):
        test_rows.append({
            "league": "NBA", "espn_event_id": event_id,
            "game_date": "2023-11-10T12:00:00+00:00",
            "player_id": "10", "player_key": "a star",
            "player_name": "A Star", "position": "G", "team": "Strong",
            "played": True, "starter": True, "stats": stats,
            "source": "history_sdv_nba_box",
        })

    rows = st.walk_forward_history("NBA", [], train + test_rows, [2023, 2024])
    points = [row for row in rows if row["market"] == "Points"]
    # The missing points field with 30 minutes is incomplete, not a zero.
    # The absent points field with zero minutes is a verified zero.
    assert len(points) == 2
    assert {row["event_id"] for row in points} == {"valid", "zero-opportunity"}


class _FakeDB:
    """In-memory settings + table reads for maybe_run."""

    def __init__(self, marker, games, players, picks):
        self.settings = {"history_warehouse_v1": json.dumps(marker)}
        self.games, self.players, self.picks = games, players, picks
        self.reads = 0

    def get(self, name):
        return self.settings.get(name)

    def save(self, name, value):
        self.settings[name] = value

    def sb(self, method, table, params=None, json=None, prefer=None):
        self.reads += 1
        params = params or {}
        if table == "props_game_results":
            return self.games if params.get("offset") == "0" else []
        if table == "props_player_game_logs":
            return self.players if params.get("offset") == "0" else []
        if table == "props_picks":
            if "pick_key" in params:
                return [{"pick_key": p["pick_key"], "result": p.get("result")}
                        for p in self.picks]
            return [p for p in self.picks if not p.get("result")]
        return []


def _marker():
    return {
        "done": ["NBA:2026", "NBA:2025"], "progress": {}, "failures": {},
        "reports": {"NBA:2026": {"training_grade": True},
                    "NBA:2025": {"training_grade": True}},
    }


def test_maybe_run_refits_once_then_noops_and_shadow_prices():
    games = _games(60, 2024) + _games(60, 2025)
    players = _players(30, 2024) + _players(30, 2025)
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc)
    picks = [{
        "pick_key": "e1|Points|A Star|over|20.5", "sport": "NBA",
        "event_id": "e1", "home_team": "Strong", "away_team": "Weak",
        "commence_time": (now + timedelta(hours=5)).isoformat(),
        "market": "Points", "selection": "A Star", "side": "over",
        "point": 20.5, "prob": 0.55, "market_prob": 0.52,
        "result": None,
    }]
    db = _FakeDB(_marker(), games, players, picks)
    out = st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    assert out["retrained"] == ["NBA"] and out["shadow_made"] == 1
    state = json.loads(db.settings[st.STATE_KEY])
    assert state["seasons"]["NBA"] == [2025, 2026]
    assert state["shadow_picks"][0]["challenger_prob"] > 0.5
    assert state["history_metrics"]["NBA"]["test_rows"] > 0
    status = json.loads(db.settings[st.STATUS_KEY])
    assert status["per_league"]["NBA"]["seasons"] == 2
    assert status["role_shift_shadow"]["groups_n"] == 0
    # Same fingerprint: no refit, no duplicate shadow pick.
    out2 = st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    assert out2["retrained"] == [] and out2["shadow_made"] == 0
    # Pick grades -> shadow row grades with it.
    picks[0]["result"] = "win"
    out3 = st.maybe_run(db.get, db.save, db.sb, budget_s=60, now=now)
    assert out3["shadow_graded"] == 1
    state = json.loads(db.settings[st.STATE_KEY])
    assert state["shadow_picks"][0]["result"] == "win"


def test_gate_needs_200_rows_and_beating_both():
    def rows(n, challenger, current, market):
        return [{
            "league": "NBA", "market": "Points",
            "commence_time": f"2026-01-{(i % 28) + 1:02d}",
            "event_id": str(i), "outcome": i % 2,
            "challenger_prob": challenger if i % 2 else 1 - challenger,
            "current_prob": current if i % 2 else 1 - current,
            "market_prob": market if i % 2 else 1 - market,
        } for i in range(n)]
    small = history_backtest.walk_forward(rows(100, 0.9, 0.5, 0.5))
    assert not small["promotion_gate"]["passed"]
    assert small["sample_strength"] == "not meaningful"
    big = history_backtest.walk_forward(rows(600, 0.99, 0.5, 0.5))
    assert big["promotion_gate"]["passed"]
    loses_to_market = history_backtest.walk_forward(rows(600, 0.6, 0.5, 0.99))
    assert not loses_to_market["promotion_gate"]["passed"]


def test_build_status_surfaces_current_season_fit_coverage():
    state = {
        "seasons": {}, "shadow_picks": [], "history_metrics": {},
        "current": {"NBA": {
            "season": 2027, "games": 120, "player_rows": 2400,
            "fit_version": st.PLAYER_FIT_VERSION,
            "at": "2026-12-24T12:00:00+00:00",
            "team_markets": ["Moneyline", "Spread", "Game Total", "Team Total"],
            "player_markets": {
                "Points": {"players": 180, "player_games": 7200},
                "Assists": {"players": 95, "player_games": 2400},
            },
        }},
    }
    status = st.build_status(state, {}, [])
    nba = status["per_league"]["NBA"]
    assert nba["this_season"] == 2027
    assert nba["this_season_fit_version"] == st.PLAYER_FIT_VERSION
    assert nba["this_season_fit_current"] is True
    assert nba["this_season_games"] == 120
    assert nba["this_season_player_rows"] == 2400
    assert nba["this_season_team_markets"] == [
        "Moneyline", "Spread", "Game Total", "Team Total"]
    assert nba["this_season_player_markets"]["Points"] == {
        "players": 180, "player_games": 7200}


def test_build_status_keeps_promotion_gates_independent_by_market():
    # Points has enough distinct games and a real challenger win; Rebounds
    # is deliberately thin. The large Points sample must not rescue it.
    rows = []
    for market, n in (("Points", 600), ("Rebounds", 100)):
        for i in range(n):
            y = i % 2
            rows.append({
                "league": "NBA", "market": market,
                "commence_time": f"2026-01-{(i % 28) + 1:02d}T18:00:00Z",
                "event_id": f"{market}-{i}", "outcome": y,
                "challenger_prob": 0.99 if y else 0.01,
                "current_prob": 0.70 if y else 0.30,
                "market_prob": 0.65 if y else 0.35,
                "feature_cutoff": "2025-12-01T00:00:00Z",
            })
    status = st.build_status(
        {"seasons": {"NBA": [2024, 2025]}, "shadow_picks": [],
         "history_metrics": {}, "current": {}},
        {"NBA": [2024, 2025]}, rows)
    nba = status["per_league"]["NBA"]
    assert nba["market_reports"]["Points"]["promotion_gate"]["passed"]
    assert not nba["market_reports"]["Rebounds"]["promotion_gate"]["passed"]
    assert nba["promotion_ready_markets"] == ["Points"]
    assert nba["market_reports"]["Points"]["test_games"] == 480
    assert nba["market_reports"]["Rebounds"]["test_rows"] == 80


def test_shadow_lines_plain_english():
    assert shadow_lines(None) == []
    lines = shadow_lines({"per_league": {
        "NBA": {"seasons": 3, "graded_shadow": 412},
        "NHL": {"seasons": 0, "graded_shadow": 0}}})
    assert len(lines) == 1
    assert "NBA learning from 3 seasons" in lines[0]
    assert "412 shadow picks graded" in lines[0]
    assert "live picks unchanged" in lines[0]
    waiting = shadow_lines({"per_league": {}})
    assert "waiting for the first history season" in waiting[0]


def test_shadow_pick_team_markets_and_unknowns():
    params = {"team": st.fit_team_model("NBA", _games()),
              "player": st.fit_player_model("NBA", _players(60))}
    pick = {"sport": "NBA", "market": "Moneyline", "selection": "Strong",
            "side": "home", "point": None, "home_team": "Strong",
            "away_team": "Weak"}
    assert st.shadow_prob_for_pick(params, pick) > 0.8
    pick2 = dict(pick, market="Game Total", selection="Over",
                 side="over", point=150)
    assert st.shadow_prob_for_pick(params, pick2) > 0.9
    pick3 = dict(pick, market="Points", selection="A Star",
                 side="over", point=20.5)
    assert st.shadow_prob_for_pick(params, pick3) > 0.5
    pick4 = dict(pick, selection="Unknown Team")
    assert st.shadow_prob_for_pick(params, pick4) is None



def test_board_shadow_rows_preserves_timestamped_role_feature():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    feature = {
        "v": 1, "eligible": True, "direction": "up",
        "feature_cutoff": "2026-12-21",
        "strength_pct": 24.0, "games_seen": 9,
        "signals": [{"metric": "Minutes", "direction": "up",
                     "change_pct": 24.0}],
    }

    def sb(method, table, params=None, json=None, prefer=None):
        if table != "props_outcomes":
            return []
        return [{
            "pick_key": "nba-points-player-over-20.5",
            "sport": "NBA", "event_id": "event-1", "market": "Points",
            "commence_time": (now - timedelta(days=1)).isoformat(),
            "prob": 0.56, "market_prob": 0.53, "result": "win",
            "board_pulled_at": (now - timedelta(days=1, hours=1)).isoformat(),
            "shadow": "0.59", "role_shift": json_module.dumps(feature),
        }]

    # Avoid shadowing the fake Supabase json argument.
    import json as json_module
    rows = st.board_shadow_rows(sb, now, 1000, clock=lambda: 0.0)
    assert len(rows) == 1
    assert rows[0]["challenger_prob"] == 0.59
    assert rows[0]["role_shift"]["direction"] == "up"
    assert rows[0]["role_shift"]["feature_cutoff"] == "2026-12-21"



def test_role_shift_archive_read_is_bounded_and_filters_to_saved_features():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    feature = {
        "v": 1, "eligible": True, "direction": "up",
        "feature_cutoff": "2026-12-21", "strength_pct": 22.0,
        "games_seen": 9, "signals": [],
    }
    seen = {}

    def sb(method, table, params=None, json=None, prefer=None):
        seen.update(params or {})
        return [{
            "sport": "NBA", "event_id": "e1", "market": "Points",
            "commence_time": "2026-12-22T23:00:00+00:00",
            "prob": 0.55, "market_prob": 0.52, "result": "loss",
            "shadow": "0.57", "role_shift": json_module.dumps(feature),
        }]

    import json as json_module
    rows = st.role_shift_board_rows(sb, now, 1000, clock=lambda: 0.0)
    assert rows[0]["role_shift"]["direction"] == "up"
    assert seen["book_probs->>_meta_role_shift"] == "not.is.null"
    assert "gte." in seen["commence_time"]


def test_build_status_deduplicates_exact_bets_not_same_market_teammates():
    # The board and highlighted stream may contain the same exact pick.
    # Different players in the same game/market can share a rounded
    # challenger probability and must still remain separate observations.
    def live(selection, key):
        return {
            "sport": "NBA", "event_id": "game-1",
            "commence_time": "2026-12-23T19:00:00Z",
            "market": "Points", "selection": selection,
            "side": "over", "point": 20.5,
            "challenger_prob": 0.6123, "current_prob": 0.58,
            "market_prob": 0.55, "made_at": "2026-12-23T18:00:00Z",
            "pick_key": key, "result": "win",
        }
    board = {
        "league": "NBA", "pick_key": "a", "event_id": "game-1",
        "commence_time": "2026-12-23T19:00:00Z",
        "market": "Points", "selection": "Player A",
        "side": "over", "point": 20.5,
        "challenger_prob": 0.6110, "outcome": 1,
        "current_prob": 0.58, "market_prob": 0.55,
        "feature_cutoff": "2026-12-23T18:00:00Z",
    }
    state = {
        "seasons": {"NBA": []}, "history_metrics": {}, "current": {},
        "shadow_picks": [live("Player A", "a"), live("Player B", "b")],
    }
    status = st.build_status({"seasons": {"NBA": []},
                              "history_metrics": {}, "current": {},
                              "shadow_picks": [live("Player A", "a"),
                                               live("Player B", "b")]},
                             {"NBA": []}, [board])
    assert status["per_league"]["NBA"]["graded_shadow"] == 2


def test_board_shadow_rows_retains_exact_pick_identity():
    from datetime import datetime, timezone
    import time
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    def fake_sb(method, table, params):
        assert method == "GET" and table == "props_outcomes"
        assert "selection,side,point" in params["select"]
        return [{
            "sport": "NBA", "pick_key": "pick-1", "event_id": "game-1", "market": "Points",
            "selection": "Player A", "side": "Over", "point": 20.5,
            "commence_time": "2026-12-23T19:00:00Z",
            "prob": 0.58, "market_prob": 0.55, "result": "win",
            "shadow": "0.6123", "board_pulled_at": "2026-12-23T18:00:00Z",
        }]
    rows = st.board_shadow_rows(fake_sb, now, time.monotonic() + 30)
    assert len(rows) == 1
    assert rows[0]["pick_key"] == "pick-1"
    assert rows[0]["selection"] == "Player A"
    assert rows[0]["side"] == "Over"
    assert rows[0]["point"] == 20.5


def test_missing_result_stat_is_not_treated_as_zero_with_opportunity():
    rows = _players(60)
    # A missing points value while minutes are recorded is incomplete data,
    # not a genuine zero-point performance.
    rows[0]["stats"].pop("points")
    model = st.fit_player_model("NBA", rows)
    proj = model["Points"]["players"]["a star"]
    assert proj["games"] == 59
    assert proj["mean"] > 20


def test_missing_result_stat_can_be_zero_when_matching_opportunity_is_zero():
    rows = []
    for i in range(60):
        stats = {"carries": 0, "targets": 0, "receiving_yards": 0}
        if i < 59:
            stats["rushing_yards"] = 0
        rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "rb-zero", "player_key": "zero touch back",
            "player_name": "Zero Touch Back", "played": True,
            "stats": stats,
        })
    # Another player's positive opportunities establish the league rate
    # prior; a zero-opportunity-only league cannot estimate a per-touch rate.
    for i in range(60):
        rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "rb-active", "player_key": "active back",
            "player_name": "Active Back", "played": True,
            "stats": {"carries": 10, "targets": 5,
                      "rushing_yards": 40, "receiving_yards": 20},
        })
    model = st.fit_player_model("NFL", rows)
    # All 60 zero-opportunity games are still usable for workload; the
    # omitted rushing-yards field corresponds to explicitly zero carries.
    zero_proj = model["Rush+Rec Yds"]["players"]["zero touch back"]
    assert zero_proj["games"] == 60
    assert zero_proj["opp_mu"] == 0
    assert zero_proj["mean"] == 0


def test_missing_component_with_positive_opportunity_excludes_combo_row():
    rows = []
    for i in range(60):
        stats = {"carries": 10, "targets": 5,
                 "rushing_yards": 40, "receiving_yards": 20}
        if i == 0:
            stats.pop("receiving_yards")
        rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "rb-combo", "player_key": "combo back",
            "player_name": "Combo Back", "played": True, "stats": stats,
        })
    model = st.fit_player_model("NFL", rows)
    assert model["Rush+Rec Yds"]["players"]["combo back"]["games"] == 59


def test_empty_current_season_fit_retries_without_waiting_a_full_day():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    fit = st.fit_current(
        "NBA", now, load_unit=lambda _unit: ([], [], []), log=lambda _msg: None)
    assert fit["fit_status"] == "insufficient_data"
    assert fit["games"] == 0
    assert fit["player_rows"] == 0

    state = {"current": {"NBA": fit}}
    assert "NBA" not in st.current_due(state, now + timedelta(hours=2))
    assert "NBA" in st.current_due(state, now + timedelta(hours=3))


def test_history_refit_reserves_budget_for_due_current_season_refresh():
    from datetime import datetime, timedelta, timezone

    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    deadline = 240.0
    stale = {"current": {"NBA": {
        "at": (now - timedelta(days=1)).isoformat(),
        "fit_version": st.PLAYER_FIT_VERSION - 1,
        "fit_status": "ready", "team": {}, "player": {},
    }}}
    reserved = st._history_refit_deadline(deadline, stale, now, 240.0)
    assert reserved == deadline - st.CURRENT_MIN_BUDGET_S - 30

    fresh = {"current": {
        league: {"at": now.isoformat(), "fit_version": st.PLAYER_FIT_VERSION,
                 "fit_status": "ready", "team": {}, "player": {}}
        for league in st.CURRENT_LEAGUES
    }}
    assert st._history_refit_deadline(deadline, fresh, now, 240.0) == deadline
    # Small-budget unit tests and short runs should retain their old behavior.
    assert st._history_refit_deadline(deadline, stale, now, 60.0) == deadline


def test_current_due_refits_cached_player_model_after_fit_version_change():
    from datetime import datetime, timedelta, timezone

    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    cached = {
        "at": (now - timedelta(hours=1)).isoformat(),
        "fit_version": st.PLAYER_FIT_VERSION - 1,
        "fit_status": "ready", "team": {"games": 100},
        "player": {"Points": {"players": {}}},
    }
    assert "NBA" in st.current_due({"current": {"NBA": cached}}, now)


def test_partial_current_season_fit_is_marked_for_early_retry():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    fit = {
        "at": now.isoformat(), "fit_status": "partial",
        "team": {"games": 40}, "player": None,
    }
    state = {"current": {"NBA": fit}}
    assert "NBA" in st.current_due(state, now + timedelta(hours=3))


def test_count_player_prob_uses_discrete_poisson_tails():
    model = {"Rebounds": {"count": True, "players": {
        "a star": {"mean": 1.0, "sd": 1.0}}}}
    over = st.player_prob(model, "Rebounds", "a star", "over", 0.5)
    under = st.player_prob(model, "Rebounds", "a star", "under", 0.5)
    assert abs(over - (1 - math.exp(-1))) < 1e-8
    assert abs(under - math.exp(-1)) < 1e-8
    assert abs(over + under - 1.0) < 1e-8


def test_count_player_prob_conditions_out_integer_line_pushes():
    model = {"Goals": {"count": True, "players": {
        "a star": {"mean": 1.0, "sd": 1.0}}}}
    over = st.player_prob(model, "Goals", "a star", "over", 1.0)
    under = st.player_prob(model, "Goals", "a star", "under", 1.0)
    p0, p1 = math.exp(-1), math.exp(-1)
    expected_over = (1 - p0 - p1) / (1 - p1)
    expected_under = p0 / (1 - p1)
    assert abs(over - expected_over) < 1e-8
    assert abs(under - expected_under) < 1e-8
    assert abs(over + under - 1.0) < 1e-8


def test_count_player_prob_uses_negative_binomial_for_overdispersion():
    model = {"Points": {"count": True, "players": {
        "a star": {"mean": 2.0, "sd": 3.0}}}}
    got = st.player_prob(model, "Points", "a star", "over", 5.5)
    assert 0.0 < got < 1.0
    poisson_tail = 1 - sum(math.exp(-2) * 2 ** k / math.factorial(k) for k in range(6))
    assert got > poisson_tail


def test_continuous_player_markets_keep_the_normal_path():
    model = {"Pass Yds": {"count": False, "players": {
        "a star": {"mean": 1.0, "sd": 1.0}}}}
    got = st.player_prob(model, "Pass Yds", "a star", "over", 0.5)
    assert abs(got - (1 - st._N.cdf(-0.5))) < 1e-8


def test_count_market_metadata_is_sport_specific():
    nba = st.fit_player_model("NBA", _players(60))
    nfl_rows = []
    for i in range(60):
        nfl_rows.append({
            "league": "NFL", "game_date": f"2025-09-{(i % 28) + 1:02d}",
            "player_id": "qb", "player_key": "quarterback",
            "player_name": "Quarterback", "played": True,
            "stats": {"attempts": 30, "passing_yards": 250,
                      "passing_tds": 2, "completions": 20},
        })
    nfl = st.fit_player_model("NFL", nfl_rows)
    assert nba["Points"]["count"] is True
    assert nfl["Pass Yds"]["count"] is False
    assert nfl["Pass TDs"]["count"] is True

 
def test_legacy_shadow_state_infers_count_distribution_from_league():
    # Older persisted shadow states lack the new per-market count marker.
    legacy = {"Rebounds": {"players": {
        "a star": {"mean": 1.0, "sd": 1.0}}}}
    got = st.player_prob(legacy, "Rebounds", "a star", "over", 0.5,
                         league="NBA")
    assert abs(got - (1 - math.exp(-1))) < 1e-8

 
def test_near_poisson_negative_binomial_limit_is_numerically_stable():
    mean = 20.0
    sd = math.sqrt(mean + 1e-8)
    got = st._count_prob(mean, sd, "over", 20.5)
    expected = 1 - sum(math.exp(-mean) * mean ** k / math.factorial(k)
                       for k in range(21))
    assert abs(got - expected) < 1e-6
