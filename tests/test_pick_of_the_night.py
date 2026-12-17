"""pick_of_the_night: always an answer. PLAY first; otherwise the headline card
the sim and the model both looked at with the best this-season evidence,
shown as a forced read with the checks it missed."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402


def _row(name, prob, mkt, model_p, sim_p, n=20, season=(0.7, 14, 20), price=-115, verdict="NO",
         gates=None, point=25.5, side="Over", **extra):
    return {"event_id": "e1", "sport": "NBA", "market": "Points", "selection": name,
            "player/team": name, "side": side, "point": point, "pick": f"{side} {point}",
            "prob": prob, "prob_market": mkt, "market_prob": mkt, "price": price, "book": "FanDuel",
            "best odds": str(price), "ev": 3.0, "verdict": verdict, "alt": False, "alt_only": False,
            "model": {"prob": model_p, "n": n, "checks": []}, "sim": {"prob": sim_p, "runs": 10000},
            "form": {"season": season, "l10": (0.6, 6, 10)},
            "gates": gates or {"Lineup": ("pass", "ok"), "Price": ("fail", "short"),
                               "Matchup": ("pass", "ok"), "Situation": ("pass", "ok"), "Risk": ("pass", "ok")},
            **extra}


def test_forced_pick_prefers_the_best_this_season_evidence():
    rows = [
        _row("Thin Sample", 66.0, 58.0, 70.0, 68.0, n=3),            # model on 3 games: skipped
        _row("No Sim", 66.0, 58.0, 70.0, 68.0, sim=None),            # sim did not run: skipped
        _row("Strong", 64.0, 58.0, 66.0, 65.0, n=22, season=(0.75, 15, 20)),
        _row("Weak", 58.0, 57.0, 56.0, 50.0, n=18, season=(0.45, 9, 20)),
        _row("Out", 70.0, 58.0, 72.0, 70.0, verdict="OUT",
             gates={"Lineup": ("fail", "Listed Out")}),
    ]
    rows[1]["sim"] = None
    picks = core.pick_of_the_night(rows)
    assert picks and picks[0]["row"]["selection"] == "Strong" and picks[0]["forced"]
    names = [d["row"]["selection"] for d in picks]
    assert "Thin Sample" not in names and "No Sim" not in names and "Out" not in names
    why = " ".join(picks[0]["why"])
    assert "22 games this season" in why and "15 of 20" in why and "sim 65%" in why
    assert picks[0]["short"] == ["Price"]


def test_a_play_is_the_pick_when_there_is_one():
    rows = [_row("Strong", 64.0, 58.0, 66.0, 65.0),
            _row("Real Play", 60.0, 56.0, 61.0, 60.0, verdict="PLAY",
                 gates={k: ("pass", "ok") for k in ("Lineup", "Price", "Matchup", "Situation", "Risk")})]
    picks = core.pick_of_the_night(rows)
    assert picks[0]["row"]["selection"] == "Real Play" and not picks[0]["forced"]
    assert picks[0]["short"] == []


def test_alt_lines_collapse_to_one_pick_per_player():
    rows = [_row("Ladder", 64.0, 58.0, 66.0, 65.0, point=24.5),
            {**_row("Ladder", 58.0, 52.0, 60.0, 59.0, point=25.5), "alt": True, "alt_only": True}]
    picks = core.pick_of_the_night(rows)
    assert len(picks) == 1 and picks[0]["row"]["point"] == 24.5


def test_empty_and_unlooked_boards_give_no_pick():
    assert core.pick_of_the_night([]) == []
    assert core.pick_of_the_night([{"prob": 60.0}]) == []


if __name__ == "__main__":
    test_forced_pick_prefers_the_best_this_season_evidence()
    test_a_play_is_the_pick_when_there_is_one()
    test_alt_lines_collapse_to_one_pick_per_player()
    test_empty_and_unlooked_boards_give_no_pick()
    print("pick of the night ok")
