"""Code review fixes (Dec 16): pull crash, grade on open, parlay price."""
import ast
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402


def _undefined_names(path):
    """Names a function reads that nothing defines (module, function, args,
    builtins). A tiny stand-in for pyflakes so CI needs no extra package."""
    import builtins
    tree = ast.parse(open(path).read())
    top = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    top |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))}
    top |= {(a.asname or a.name).split(".")[0] for n in ast.walk(tree)
            if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    top |= {a.arg for n in ast.walk(tree) if isinstance(n, ast.arguments)
            for a in n.args + n.kwonlyargs + n.posonlyargs + [x for x in (n.vararg, n.kwarg) if x]}
    top |= {n.name for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name}
    top |= set(dir(builtins)) | {"__file__", "__name__"}
    return sorted({n.id for n in ast.walk(tree)
                   if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in top})


def test_scheduled_jobs_read_no_undefined_names():
    # jobs/pull.py printed len(new) after `new` was removed, which crashed
    # the scheduled pull after the first board it pulled.
    for f in ("jobs/pull.py", "jobs/grade.py"):
        assert _undefined_names(os.path.join(ROOT, f)) == [], f


def test_grade_on_open_runs_at_most_hourly():
    calls = []
    saved = (core.SB_ON, core.grade_pending, core.grade_bets, core.grade_tickets, dict(core._AUTO_GRADE))
    core.SB_ON = True
    core.grade_pending = lambda limit=80, oldest_first=False: calls.append("picks") or 2
    core.grade_bets = lambda: calls.append("bets") or 1
    core.grade_tickets = lambda: calls.append("tickets") or 0
    core._AUTO_GRADE.update(at=0.0, running=False, gen=0, last=None)
    run = lambda fn: fn()
    try:
        assert core.auto_grade(now=10_000, spawn=run)
        assert calls == ["picks", "picks", "bets", "tickets"] and core.auto_grade_gen() == 1
        assert core._AUTO_GRADE["last"]["bets"] == 1
        assert not core.auto_grade(now=10_000 + 1800, spawn=run)   # half an hour later: skip
        assert core.auto_grade(now=10_000 + 3700, spawn=run)       # an hour later: again
        assert core.auto_grade_gen() == 2
        # Nothing graded: the generation stays, so the app keeps its cache.
        core.grade_pending = lambda limit=80, oldest_first=False: 0
        core.grade_bets = lambda: 0
        assert core.auto_grade(now=20_000, spawn=run) and core.auto_grade_gen() == 2
        # A failing grade never leaves it stuck "running".
        core.grade_pending = lambda limit=80, oldest_first=False: 1 / 0
        assert core.auto_grade(now=30_000, spawn=run)
        assert core._AUTO_GRADE["running"] is False
        core.SB_ON = False
        assert not core.auto_grade(now=40_000, spawn=run)
    finally:
        core.SB_ON, core.grade_pending, core.grade_bets, core.grade_tickets, st = saved
        core._AUTO_GRADE.clear()
        core._AUTO_GRADE.update(st)


def test_parlay_with_a_bad_leg_price_still_saves():
    sent = []
    saved = (core.SB_ON, core.sb, core.log_picks)
    core.SB_ON = True
    core.log_picks = lambda picks: None
    core.sb = lambda method, table, **k: sent.append((method, table, k.get("json"))) or []
    legs = [{"market": "Points", "selection": "Al", "side": "Over", "point": 20.5, "price": -50},
            {"market": "Points", "selection": "Bo", "side": "Over", "point": 10.5, "price": +150}]
    try:
        core.save_ticket(legs, sport="NBA", source="parlay")
    finally:
        core.SB_ON, core.sb, core.log_picks = saved
    rows = [j for m, t, j in sent if m == "POST" and t == "props_tickets"]
    assert rows, sent
    price = rows[0][0]["price"]
    # -110 (bad leg) x +150 -> decimal 1.909 * 2.5 = 4.77 -> about +377
    assert isinstance(price, int) and 370 <= price <= 385


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
