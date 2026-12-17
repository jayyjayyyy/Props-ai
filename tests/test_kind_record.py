"""experience.kind_record / kind_line: how bets of this kind have done."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import experience  # noqa: E402


def _pick(sport, market, side, verdict, result, price=-110):
    return {"sport": sport, "market": market, "side": side, "verdict": verdict, "result": result, "price": price}


def test_kind_record_groups_and_prices_each_kind():
    rows = [_pick("NBA", "Rebounds", "Under", "HIGH", "win", -150)] * 6 + \
           [_pick("NBA", "Rebounds", "Under", "HIGH", "loss", -150)] * 4 + \
           [_pick("NBA", "Spread", "Boston Celtics", "PLAY", "win", 110)] * 5 + \
           [_pick("NBA", "Spread", "New York Knicks", "PLAY", "loss", -110)] * 3 + \
           [_pick("NHL", "Points", "Over", "PLAY", "win")] * 3          # too few
    rec = experience.kind_record(rows)
    k = ("NBA", "Rebounds", "Under", "HIGH")
    assert rec[k]["w"] == 6 and rec[k]["l"] == 4 and abs(rec[k]["hit"] - 0.6) < 1e-9
    assert abs(rec[k]["roi"] - (6 * (100 / 150) - 4) / 10) < 1e-9
    assert ("NBA", "Spread", "side", "PLAY") in rec                      # team sides pool
    assert ("NHL", "Points", "Over", "PLAY") not in rec                   # under min_n
    line = experience.kind_line(rec, {"sport": "NBA", "market": "Rebounds", "side": "Under", "verdict": "HIGH"})
    assert line.startswith("📒 NBA Rebounds Unders rated HIGH: 6-4 this season (60%, ")
    assert experience.kind_line(rec, {"sport": "NBA", "market": "Rebounds", "side": "Under", "verdict": "NO"}) == ""
    assert experience.kind_line(rec, {"sport": "NHL", "market": "Points", "side": "Over", "verdict": "PLAY"}) == ""
    assert experience.kind_record([]) == {} and experience.kind_line({}, None) == ""


def test_kind_residual_bounded_and_needs_a_record():
    import core
    rows = [{**_pick("NBA", "Pts+Reb+Ast", "Over", "HIGH", "win" if i < 7 else "loss"), "prob": 0.68} for i in range(13)]
    rec = experience.kind_record(rows)
    k = ("NBA", "Pts+Reb+Ast", "Over", "HIGH")
    assert abs(rec[k]["said"] - 0.68) < 1e-9
    r = {"sport": "NBA", "market": "Pts+Reb+Ast", "side": "Over", "verdict": "HIGH"}
    assert abs(core.kind_residual(r, rec) - (7 / 13 - 0.68)) < 1e-9        # behind: negative
    assert core.kind_residual({**r, "verdict": "NO"}, rec) == 0.0
    assert core.kind_residual({**r, "market": "Points"}, rec) == 0.0           # no record
    big = experience.kind_record([{**_pick("NHL", "Assists", "Under", "HIGH", "win"), "prob": 0.5}] * 20)
    assert core.kind_residual({"sport": "NHL", "market": "Assists", "side": "Under", "verdict": "HIGH"}, big) == 0.15


if __name__ == "__main__":
    test_kind_record_groups_and_prices_each_kind()
    test_kind_residual_bounded_and_needs_a_record()
    print("kind record ok")
