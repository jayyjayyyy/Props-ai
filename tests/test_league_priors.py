"""NHL prior / NFL depth upload: parsing, markets, upsert, auto units."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import auto_backfill as ab  # noqa: E402
import league_priors as lp  # noqa: E402


def test_nhl_seed():
    priors, stats = lp.load_nhl()
    assert stats["kept"] > 900 and stats["goalies"] >= 90, stats
    mc = priors["connor mcdavid"]
    assert mc["per_game"]["Points"] > 1.5
    assert mc["per_game"]["Shots on Goal"] > 2
    goalie = next(p for p in priors.values() if p["position"] == "G"
                  and "Saves" in p["per_game"])
    assert goalie["per_game"]["Saves"] > 10
    assert lp.nhl_position_map()["connor mcdavid"] == "C"


def test_nfl_seed_no_passing():
    priors, stats = lp.load_nfl()
    assert stats["kept"] > 1700 and stats["with_injury"] > 200, stats
    for p in priors.values():
        assert not any("Pass" in m or m == "Completions" for m in p["per_game"])
        assert "snapshot_date" in p["totals"]
    rb = next(p for p in priors.values() if "Rush+Rec Yds" in p["per_game"])
    assert abs(rb["per_game"]["Rush+Rec Yds"]
               - rb["per_game"]["Rush Yds"] - rb["per_game"]["Rec Yds"]) < 0.01


def test_upsert_and_units():
    calls = []
    priors, _ = lp.load_nhl()
    n = lp.upsert(priors, upsert_fn=lambda t, rows, c: calls.append((t, len(rows), c)))
    assert n == len(priors) and calls[0][0] == "props_player_priors"
    units = ab.work_units()
    assert units[:4] == ["prior", "prior_nhl", "prior_nfl", "prior_moneypuck"]
    # Existing marker (v1 done incl. old prior) picks up only new units.
    done = [u for u in units if u not in ("prior_nhl", "prior_nfl", "prior_moneypuck")]
    assert ab.next_units({"done": done}) == ["prior_nhl", "prior_nfl", "prior_moneypuck"]


def test_blend_weight():
    assert lp.prior_weight(82, 5) > lp.prior_weight(82, 30) > 0
    assert lp.blend(2.0, 1.0, 82, 5) > 1.0


def test_moneypuck():
    import moneypuck as mp
    assert len(mp.teams()) == 32
    assert len(mp.skaters()) > 700 and len(mp.goalies()) >= 75
    assert len(mp.lines()) > 100
    notes = mp.context_notes("Connor McDavid", "Points", "2026-12-20T00:00:00Z")
    assert notes and "context only" in notes[0]
    assert mp.context_notes("Connor McDavid", "Points", "2027-03-01T00:00:00Z") == []
    calls, saved = [], {}
    n = mp.upsert_all(save_setting=saved.__setitem__,
                      upsert_fn=lambda t, rows, c: calls.append((t, len(rows))))
    assert n > 800 and "moneypuck_teams_2026" in saved


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all league_priors tests passed")
