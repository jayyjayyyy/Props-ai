"""Fifth review pass (Dec 24): fixes pinned against the old behaviour."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_moneypuck_line_is_the_players_own_team_and_unit():
    import moneypuck
    jack = moneypuck.best_line_for("Jack Hughes")      # NJD centre
    quinn = moneypuck.best_line_for("Quinn Hughes")    # MIN defenceman
    luke = moneypuck.best_line_for("Luke Hughes")      # NJD defenceman
    # By surname alone all three got the same defence pairing.
    assert jack["team"] == "NJD" and jack["position"] == "line"
    assert quinn["team"] == "MIN" and quinn["position"] == "pairing"
    assert luke["team"] == "NJD" and luke["position"] == "pairing"
    assert jack["name"] != luke["name"]


def test_moneypuck_shared_full_name_gets_no_borrowed_numbers():
    import moneypuck
    # Two Elias Petterssons (VAN C and VAN D): can't tell whose line or stats.
    assert moneypuck.best_line_for("Elias Pettersson") is None
    notes = moneypuck.context_notes("Elias Pettersson", "Shots on Goal",
                                    game_time="2026-12-20T00:00:00Z")
    assert not any("xG/60" in n or "5on5 line" in n for n in notes)


def test_watchlist_cents_fallback_ignores_glitch_prices():
    import watchlist
    assert watchlist.implied_cents(-50) is None
    assert watchlist.implied_cents(50) is None
    assert watchlist.implied_cents(-110) == 52.4
    entry = {"event_id": "e", "market": "Points", "selection": "A", "side": "Over",
             "point": 20.5, "target_type": "cents", "target_price": 40}
    row = {"event_id": "e", "market": "Points", "selection": "A", "side": "Over",
           "point": 20.5, "price": -50}
    assert not watchlist.target_hit(entry, row)


def test_bp_over_before_uses_only_this_games_pulls():
    import bettingpros
    idx = {("NBA", "Points", "lebron james", 25.5): [
        ("2026-12-18T20:00:00+00:00", 0.70),   # an earlier game, same line
        ("2026-12-21T22:00:00+00:00", 0.40),   # this game's pull
    ]}
    row = {"sport": "NBA", "market": "Points", "selection": "LeBron James",
           "point": 25.5, "commence_time": "2026-12-22T00:30:00Z"}
    assert bettingpros.over_before(idx, row) == 0.40
    only_old = {k: v[:1] for k, v in idx.items()}
    assert bettingpros.over_before(only_old, row) is None


def test_bp_now_reads_every_page_newest_first():
    import core
    seen = []

    def fake_paged(table, params, cap=20000, **kw):
        seen.append((table, params, cap))
        return []

    saved = (core._paged, core.SB_ON, core.setting)
    try:
        core._paged = fake_paged
        core.SB_ON = True
        core.setting = lambda k, *a, **kw: '{"ZZPAGE": {"101": "Receiving Yards"}}'
        core._bp_now("ZZPAGE")
    finally:
        core._paged, core.SB_ON, core.setting = saved
    assert seen and seen[0][1]["order"].startswith("fetched_at.desc")
    assert "limit" not in seen[0][1]
