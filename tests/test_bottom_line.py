"""Every card gets one plain sentence: what to do and why."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import experience


def test_breakeven():
    assert round(experience._breakeven_pct(-110), 1) == 52.4
    assert experience._breakeven_pct(150) == 40.0
    assert experience._breakeven_pct(None) is None


def test_play_line():
    r = {"verdict": "PLAY", "prob": 71, "price": -110, "units": 1.5}
    s = experience.bottom_line(r, 15)
    assert s.startswith("Model pick, not proven: 71% to hit") and "52%" in s and "$15" in s


def test_skip_names_problem():
    r = {"verdict": "NO", "prob": 60, "price": -110,
         "gates": {"Matchup": ["fail", "tough defense"]}}
    assert experience.bottom_line(r) == "Skip: Matchup: tough defense."


def test_skip_price_short():
    r = {"verdict": "NO", "prob": 50, "price": -110}
    assert "needs 52%" in experience.bottom_line(r)


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("bottom line tests passed")
