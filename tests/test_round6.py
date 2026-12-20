"""Injury tags, the Over/Under lean, one game counting once, and fresh form. No network."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import learn  # noqa: E402


def _games(n=20, pts=None, start="2026-12-14", gap_after=None, gap_days=120, team=None):
    """Newest first, one game every 2 days; after index gap_after the dates jump back gap_days."""
    out, d = [], datetime.fromisoformat(start)
    for i in range(n):
        if gap_after is not None and i == gap_after + 1:
            d -= timedelta(days=gap_days)
        out.append({"id": str(i), "date": d.strftime("%Y-%m-%dT00:00Z"), "home": i % 2 == 0,
                    "away": i % 2 == 1, "opp_id": "9", "opp": "NYK",
                    "team_id": team(i) if team else "1",
                    "stats": {"points": str(pts(i) if pts else 20 + (i % 5) * 2)},
                    "nums": {"minutes": 32.0}})
        d -= timedelta(days=2)
    return out


def test_injury_tag_moves_the_projection_instead_of_cutting_both_sides():
    import model
    games = _games()
    for line in (21.5, 22.0):
        base_o = model.evaluate("NBA", "1", "P", "F", "Points", line, "Over", games=games)["prob"]
        base_u = model.evaluate("NBA", "1", "P", "F", "Points", line, "Under", games=games)["prob"]
        q_o = model.evaluate("NBA", "1", "P", "F", "Points", line, "Over", games=games, status="Questionable")
        q_u = model.evaluate("NBA", "1", "P", "F", "Points", line, "Under", games=games, status="Questionable")
        d_o = model.evaluate("NBA", "1", "P", "F", "Points", line, "Over", games=games, status="Doubtful")["prob"]
        d_u = model.evaluate("NBA", "1", "P", "F", "Points", line, "Under", games=games, status="Doubtful")["prob"]
        # The Over goes down and the Under goes up, more for Doubtful than for Questionable.
        assert d_o < q_o["prob"] < base_o
        assert base_u < q_u["prob"] < d_u
        # The two sides still add up the way they did without the tag.
        assert abs((q_o["prob"] + q_u["prob"]) - (base_o + base_u)) < 0.2
        assert "Listed Questionable" in q_o["notes"]
        assert any(c["key"] == "tag" for c in q_o["checks"])
    # Probable and Out change nothing (Out is voided if he sits).
    base = model.evaluate("NBA", "1", "P", "F", "Points", 21.5, "Under", games=games)["prob"]
    assert model.evaluate("NBA", "1", "P", "F", "Points", 21.5, "Under", games=games, status="Probable")["prob"] == base


def test_one_game_counts_once_however_many_lines_were_graded():
    rows = [{"event_id": "e1", "market": "Points", "selection": "Al", "side": s, "point": p}
            for p in (18.5, 19.5, 20.5) for s in ("Over", "Under")]
    rows += [{"event_id": "e1", "market": "Rebounds", "selection": "Al", "side": "Over", "point": 8.5},
             {"event_id": "e2", "market": "Spread", "selection": "", "side": "Lakers", "point": -3},
             {"event_id": "e2", "market": "Spread", "selection": "", "side": "Celtics", "point": 3},
             {"market": "Points", "selection": "Al", "side": "Over"}]
    w = learn.group_weights(rows)
    assert all(abs(x - 1 / 6) < 1e-9 for x in w[:6])
    assert w[6] == 1.0 and w[7] == w[8] == 0.5 and w[9] == 1.0
    # 30 games graded at 20 lines each is 30 games of evidence, not 600.
    many = [{"event_id": f"g{g}", "sport": "NBA", "market": "Points", "selection": "Al", "side": "Over",
             "point": 10.5 + k, "model_prob": 0.3 + 0.02 * k, "result": "win" if (g + k) % 2 else "loss"}
            for g in range(30) for k in range(20)]
    learn.fit(many)
    spec = learn.STATE["models"][("NBA", "Points")]
    assert spec["n"] == 30 and spec["rows"] == 600 and spec["kind"] == "platt"
    # ...and under 30 different games a bucket's curve cannot favour Overs or Unders.
    learn.fit([r for r in many if int(r["event_id"][1:]) < 20])
    few = learn.STATE["models"][("NBA", "Points")]
    assert few["games"] == 20 and few["kind"] == "platt" and few["a"] == 0.0      # slope only: no lean to a side
    assert abs(learn._apply_cal(few, 0.5) - 0.5) < 1e-12
    learn.STATE["models"] = {}


def test_a_lean_toward_overs_is_learned_and_undone_for_unders():
    # The model's Over chance is 10 points too high everywhere. Each game was graded on both
    # sides, so taken side by side the errors cancel and the old fit saw nothing to fix.
    rows = []
    for g in range(800):
        p_over = 0.55 if g % 2 else 0.45
        true = p_over - 0.10
        over_won = (g // 2) % 100 < true * 100
        for side, p, won in (("Over", p_over, over_won), ("Under", 1 - p_over, not over_won)):
            rows.append({"event_id": f"g{g}", "sport": "NBA", "market": "Points", "selection": "Al",
                         "side": side, "model_prob": p, "result": "win" if won else "loss"})
    learn.fit(rows)
    spec = learn.STATE["models"][("NBA", "Points")]
    assert spec["over_space"] and spec["kind"] == "isotonic"
    over = learn.calibrated(0.55, None, "NBA", "Points", "Over")
    under = learn.calibrated(0.55, None, "NBA", "Points", "Under")
    assert 0.42 < over < 0.48      # an Over the model calls 55% wins about 45%
    assert 0.62 < under < 0.68     # an Under it calls 55% wins about 65%
    learn.STATE["models"] = {}


def test_fresh_form_counts_last_season_and_old_teams_at_half_weight():
    import model
    # This season he scores 30; last season (after a 120-day gap) he scored 10.
    games = _games(pts=lambda i: 30 if i < 8 else 10, gap_after=7)
    rows = [(g, float(g["stats"]["points"])) for g in games]
    mu_f, n_old, why = model.fresh_mean(rows)
    w = [0.9 ** i for i in range(20)]
    plain = sum(a * v for a, (_, v) in zip(w, rows)) / sum(w)
    assert n_old == 12 and why == "from last season" and mu_f > plain
    # A trade in the same season counts the same way.
    traded = _games(pts=lambda i: 30 if i < 8 else 10, team=lambda i: "1" if i < 8 else "2")
    assert model.fresh_mean([(g, float(g["stats"]["points"])) for g in traded])[2] == "from another team"
    # Too few older games, or none: no trial.
    assert model.fresh_mean([(g, 20.0) for g in _games(gap_after=18)]) is None
    assert model.fresh_mean([(g, 20.0) for g in _games()]) is None
    # It is saved as a trial and only counts once graded results back it.
    off = model.evaluate("NBA", "1", "P", "F", "Points", 21.5, "Over", games=games)
    c = {x["key"]: x for x in off["checks"]}
    assert c["fresh_trial"]["trial"] and c["fresh_trial"]["prob"] > c["proj"]["prob"]
    model.TRIAL_ON.add("fresh")
    try:
        on = model.evaluate("NBA", "1", "P", "F", "Points", 21.5, "Over", games=games)
    finally:
        model.TRIAL_ON.clear()
    assert on["prob"] > off["prob"]
