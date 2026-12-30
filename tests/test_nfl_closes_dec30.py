"""NFL closing-price archive: last look before kickoff, never a thinner copy.
Run: python tests/test_nfl_closes_dec30.py"""
import os
import sys
import tempfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import nfl_closes as nc  # noqa: E402

KICK = "2026-12-28T18:00:00+00:00"


def _o(i, sel="A Back", side="Over", result="win", **kw):
    return {"id": i, "event_id": "g1", "game": "X @ Y", "commence_time": KICK, "market": "Rush Yds",
            "selection": sel, "side": side, "point": 55.5, "market_prob": 0.52, "price": -110,
            "book": "FanDuel", "model_prob": 0.55, "sim_prob": 0.58, "actual": 61, "result": result,
            "board_pulled_at": "2026-12-28T17:30:00+00:00", **kw}


def _s(i, taken, fair, sel="A Back", side="Over", **kw):
    return {"id": i, "event_id": "g1", "market": "Rush Yds", "selection": sel, "side": side, "point": 55.5,
            "fair_prob": fair, "best_price": -108, "best_book": "DraftKings", "n_books": 6,
            "taken_at": taken, **kw}


def test_close_is_the_last_look_before_kickoff():
    snaps = [_s(1, "2026-12-28T12:00:00+00:00", 0.50), _s(2, "2026-12-28T17:15:00+00:00", 0.53),
             _s(3, "2026-12-28T18:05:00+00:00", 0.90)]          # after kickoff: never a close
    line = nc.build([_o(1)], snaps)["g1"]["lines"][0]
    assert line["close"] == 0.53 and line["close_min"] == 45.0
    assert line["close_price"] == -108 and line["close_at"] == "DraftKings" and line["n_books"] == 6
    assert line["book"] == 0.52 and line["book_min"] == 30.0
    assert line["sim"] == 0.58 and line["model"] == 0.55 and line["result"] == "win"


def test_point_matches_whether_text_or_number():
    snaps = [_s(1, "2026-12-28T17:00:00+00:00", 0.51, point="55.5")]
    assert nc.build([_o(1)], snaps)["g1"]["lines"][0]["close"] == 0.51


def test_kalshi_and_garbage_looks_are_skipped():
    snaps = [_s(1, "2026-12-28T17:50:00+00:00", 0.70, sel="Kalshi|A Back"),
             _s(2, "2026-12-28T17:55:00+00:00", float("nan")), _s(3, "2026-12-28T17:56:00+00:00", 55.0),
             _s(4, "not a time", 0.6)]
    line = nc.build([_o(1)], snaps)["g1"]["lines"][0]
    assert line["close"] is None and line["close_min"] is None


def test_ungraded_and_broken_rows_are_left_out():
    rows = [_o(1, result=None), _o(2, commence_time="bad"), _o(3, event_id=None),
            _o(4, market_prob=52.0, sim_prob=float("nan"), board_pulled_at="2026-12-28T19:00:00+00:00")]
    g = nc.build(rows, [])
    assert len(g["g1"]["lines"]) == 1
    line = g["g1"]["lines"][0]
    assert line["book"] is None and line["sim"] is None and line["book_min"] is None


def test_merge_never_keeps_a_thinner_copy():
    full = nc.build([_o(1), _o(2, side="Under", result="loss")],
                    [_s(1, "2026-12-28T17:00:00+00:00", 0.5)])["g1"]
    fewer = nc.build([_o(1)], [])["g1"]
    no_close = nc.build([_o(1), _o(2, side="Under", result="loss")], [])["g1"]
    assert nc.merge(None, fewer) is fewer
    assert nc.merge(full, fewer) is full
    assert nc.merge(full, no_close) is full
    assert nc.merge(no_close, full) is full
    assert nc.merge(full, None) is full


def test_since_looks_back_from_the_newest_saved_game():
    start = date(2026, 9, 1)
    assert nc.since({}, start) == start
    saved = {"g1": {"start": "2026-12-28T18:00:00+00:00", "lines": [{}]}}
    assert nc.since(saved, start, today=date(2026, 12, 30)) == date(2026, 12, 24)
    assert nc.since(saved, start, today=date(2026, 12, 20)) == date(2026, 12, 16)


class _Reply:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        pass

    def json(self):
        return self.rows


class _Session:
    """Serves rows by table, honouring the id keyset and the page limit."""
    def __init__(self, tables):
        self.tables, self.calls = tables, 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        rows = self.tables[url.rsplit("/", 1)[-1]]
        after = int(params["id"].split(".", 1)[1])
        return _Reply([r for r in rows if r["id"] > after][:int(params["limit"])])


def test_update_pages_saves_and_keeps_trimmed_games():
    old_page = nc.PAGE
    nc.PAGE = 2
    try:
        with tempfile.TemporaryDirectory() as d:
            outs = [_o(1), _o(2, side="Under", result="loss"), _o(3, sel="B Back")]
            s = _Session({"props_outcomes": outs, "props_snapshots": [_s(1, "2026-12-28T17:00:00+00:00", 0.5)]})
            done = nc.update(d, date(2026, 9, 1), session=s, base="http://x")
            assert len(done) == 1 and len(done[0]["lines"]) == 3 and s.calls >= 3
            # The database has since been trimmed: the saved game stays whole.
            done = nc.update(d, date(2026, 9, 1), session=_Session({"props_outcomes": [], "props_snapshots": []}),
                             base="http://x")
            assert len(done) == 1 and len(done[0]["lines"]) == 3
            assert nc.closes(nc.load(os.path.join(d, "closes_NFL.jsonl.gz"))["g1"]) == 1
    finally:
        nc.PAGE = old_page


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "ok")
    print("test_nfl_closes_dec30 ok")
