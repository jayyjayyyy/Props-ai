"""The closing-line test: odds, results, which lines count, and the games-as-the-unit slope."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import numpy as np  # noqa: E402

import closing_line_test as c  # noqa: E402

assert abs(c.implied("-150") - 0.6) < 1e-9 and abs(c.implied("+150") - 0.4) < 1e-9 and c.implied(None) is None

NBA = {"points": "20", "rebounds": "5", "assists": "7", "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "3-9"}
assert [c.actual(NBA, m) for m in ("Points", "3PM", "Pts+Reb+Ast")] == [20, 3, 32]
assert c.actual({**NBA, "didNotPlay": True}, "Points") is None
assert c.actual({"goals": "1", "assists": "1", "shotsTotal": "4"}, "Points") == 2

game = {"id": "9", "start": "2026-12-03T01:00Z", "box": {"1": ["A B", NBA]}, "props": [
    ["1", "Total Points", 19.5, 19.5, "-110", "", ""], ["1", "Total Points", 19.5, 19.5, "-110", "", ""],
    ["1", "Total Rebounds", 5, 5, "-110", "", ""], ["1", "Total Rebounds", 5, 5, "-110", "", ""],   # can push
    ["1", "Total Assists", 6.5, 6.5, "-110", "", ""],                                               # one side only
    ["2", "Total Points", 9.5, 9.5, "-110", "", ""], ["2", "Total Points", 9.5, 9.5, "-110", "", ""]]}   # didn't play
rows = c.graded([game], "NBA", "2026-12-02,2026-12-02")      # 1 AM UTC is the night before in New York
assert [(r["m"], r["y"], r["b"]) for r in rows] == [("Points", 1, 0.5)], rows
assert c.graded([game], "NBA", "2026-12-03,2026-12-03") == []

rng = np.random.default_rng(1)
b = rng.uniform(0.35, 0.65, 6000)
cal = np.clip(b + rng.normal(0, 0.08, 6000), 0.05, 0.95)
noise = [{"b": p, "cal": q, "y": int(rng.random() < p), "g": i // 30} for i, (p, q) in enumerate(zip(b, cal))]
real = [{"b": p, "cal": q, "y": int(rng.random() < q), "g": i // 30} for i, (p, q) in enumerate(zip(b, cal))]
assert c.share(noise)[1] < 0 < c.share(noise)[2], "a sim that knows nothing extra shows no share"
assert c.share(real)[1] > 0.5 and c.share(real)[2] > 0.99, "a sim that is right shows a full share"
print("closing line test ok")
