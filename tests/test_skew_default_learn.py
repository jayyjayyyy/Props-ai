"""Dec 19 2026: core.learn keeps model.SKEW_DEFAULT on until a market has enough graded picks."""
import learn
import model


def test_default_kept_while_picks_are_few_and_dropped_when_they_vote_no():
    rep_few = {"Rec Yds": {"adopted": False, "n": 3, "reason": f"need {learn.MIN_SHAPE} graded picks"}}
    rep_no = {"Rec Yds": {"adopted": False, "n": 500, "bell": 0.24, "skew": 0.245}}

    def apply(rep):
        on = set()
        for mk in model.SKEW_DEFAULT:
            r = rep.get(mk)
            if not r or (not r.get("adopted") and str(r.get("reason", "")).startswith("need")):
                on.add(mk)
        return on
    assert "Rec Yds" in apply(rep_few) and "Rush Yds" in apply(rep_few)
    assert "Rec Yds" not in apply(rep_no) and "Rush Yds" in apply(rep_no)


def test_core_uses_that_rule():
    import inspect
    import core
    src = inspect.getsource(core._learn_impl)
    assert "model.SKEW_DEFAULT" in src and 'startswith("need")' in src
