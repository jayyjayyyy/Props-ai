"""Dec 23 2026 third review pass: regression tests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_initial_d_is_not_a_prefix():
    from names import player_key as k
    assert k("D. Mitchell") == "d mitchell"
    assert k("D'Angelo Russell") == k("D Angelo Russell") == "dangelo russell"
    assert k("De'Aaron Fox") == k("De Aaron Fox")
    assert k("Ja\u2019Marr Chase") == k("Ja'Marr Chase") == "jamarr chase"


def test_kalshi_initial_matches_d_names():
    import kalshi_client as kc
    if hasattr(kc, "_player_hit"):
        assert kc._player_hit("D. Mitchell", "Donovan Mitchell")
        assert kc._player_hit("J. Williams", "Jalen Williams")


def test_redact_env_style_keys_and_tokens():
    from logutil import redact
    assert "abc123" not in redact("ODDS_API_KEY=abc123")
    assert "xyz" not in redact("GEMINI_API_KEY: xyz")
    assert "QUJD" not in redact("Authorization: Basic QUJD")
    assert "ghp_" not in redact("ghp_abcdefghijklmnopqrstuvwxyz1234")
    assert redact("key=eq.5") == "key=eq.5"


def test_favorites_fold_accents():
    import quickadd
    assert quickadd._name_key("Luka Dončić") == quickadd._name_key("Luka Doncic")


def test_shadow_team_ratings_use_both_venues():
    import random
    import shadow_trainer as st
    random.seed(1)
    teams = [f"Team {c}" for c in "ABCDEFGHIJ"]
    games = []
    for d in range(60):
        random.shuffle(teams)
        for h, a in [(teams[j], teams[j + 1]) for j in range(0, 10, 2)]:
            games.append({"home_team": h, "away_team": a,
                          "home_score": 140 if h == "Team A" else 110,
                          "away_score": 100 if a == "Team A" else 110,
                          "game_date": f"2026-{1 + d // 28:02d}-{1 + d % 28:02d}"})
    p = st.fit_team_model("NBA", games)
    # Team A averages 120 over both venues; the away-only fit gave ~0.92 (its 100s)
    assert p["att"]["Team A"] > 1.02


def _games(points):
    from datetime import datetime, timedelta
    out = []
    for i, pt in enumerate(points):
        d = (datetime(2026, 12, 20) - timedelta(days=2 * i)).isoformat() + "Z"
        out.append({"id": str(i), "date": d, "opp": "vs X", "opp_id": "9", "home": True, "away": False,
                    "team_id": "1", "team_pts": 110, "opp_pts": 100,
                    "stats": {"points": str(pt), "minutes": "30"}, "nums": {"points": pt, "minutes": 30}})
    return out


def test_defense_check_respects_learned_off():
    import random
    import model
    random.seed(3)
    games = _games([max(0, int(random.gauss(20, 6))) for _ in range(25)])
    old = (model.defense_factor, model.league_allowed, dict(model.STACK_OFF_BY_SPORT))
    model.defense_factor = lambda *a, **k: {"factor": 1.3, "allowed": 26, "baseline": 20,
                                            "games": 20, "source": "logs"}
    model.league_allowed = lambda *a, **k: {}
    try:
        run = lambda: model.evaluate("NBA", 1, "zz nobody", "G", "Points", 20.5, "Over", games=games,
                                     game_time="2026-12-23T00:00:00Z", opp_id="9")
        on = run()
        model.STACK_OFF_BY_SPORT["NBA"] = set(model.STACK_OFF_BY_SPORT.get("NBA") or ()) | {"defense"}
        off = run()
    finally:
        model.defense_factor, model.league_allowed = old[0], old[1]
        model.STACK_OFF_BY_SPORT.clear(); model.STACK_OFF_BY_SPORT.update(old[2])
    assert off["prob"] < on["prob"]
    assert any(c["key"] == "defense" and c.get("off") for c in off["checks"])


def test_thin_log_prior_carries_into_context_checks():
    import model
    games = _games([8, 14, 9, 12, 6, 11])
    old = (model.defense_factor, model.league_allowed)
    model.defense_factor = lambda *a, **k: {"factor": 1.02, "allowed": 26, "baseline": 20,
                                            "games": 20, "source": "logs"}
    model.league_allowed = lambda *a, **k: {}
    try:
        r = model.evaluate("NBA", 1, "lebron james", "G", "Points", 14.5, "Over", games=games,
                           game_time="2026-12-23T00:00:00Z", opp_id="9")
    finally:
        model.defense_factor, model.league_allowed = old
    ck = {c["key"]: c["prob"] for c in r["checks"] if c.get("prob") is not None}
    if "nba_prior" not in ck:
        return  # no prior for this name in this build
    # context checks price off the prior-adjusted projection, not the raw log
    assert abs(ck["defense"] - ck["proj"]) < 0.05 and abs(ck.get("stack", ck["proj"]) - ck["proj"]) < 0.05


if __name__ == "__main__":
    for k_, v in list(globals().items()):
        if k_.startswith("test_"):
            v()
    print("review dec23c tests passed")
