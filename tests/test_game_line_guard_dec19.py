"""NHL moneyline / puck line and every NFL game line sit within 1 point of the books by default."""
import learn

_SAVED = learn.STATE.get("guard")


def _restore():
    learn.STATE["guard"] = _SAVED if _SAVED is not None else {}


def _fresh(state=None):
    learn.STATE["guard"] = state or {}


def test_tight_default_for_nhl_and_nfl_game_lines():
    _fresh()
    for sp, mk in [("NHL", "Moneyline"), ("NHL", "Spread"), ("NFL", "Moneyline"),
                   ("NFL", "Spread"), ("NFL", "Game Total"), ("NFL", "Team Total"),
                   ("NFL", "1H Spread"), ("NFL", "1H Moneyline"), ("NFL", "1H Total"),
                   ("NFL", "1Q Spread"), ("NFL", "1Q Total"), ("NHL", "1P Total"),
                   ("NBA", "Team Total"), ("NHL", "Team Total"), ("NBA", "1H Spread"),
                   ("NBA", "1H Total"), ("NBA", "1Q Total"), ("NBA", "1H Moneyline")]:
        assert learn.guard_spec(sp, mk) == (0.01, 1.0, "default")
        assert learn.guard(0.60, 0.50, sp, mk) == 0.51
        assert learn.guard(0.40, 0.50, sp, mk) == 0.49
    # Unchanged elsewhere: NHL totals, NBA game lines, props.
    for sp, mk in [("NHL", "Game Total"), ("NBA", "Spread"), ("NBA", "Game Total"),
                   ("NBA", "Moneyline"), ("NHL", "Points"), ("NFL", "Pass Yds")]:
        assert learn.guard_spec(sp, mk)[0] == learn.GUARD_CAP
    _restore()


def test_tight_market_does_not_borrow_a_wider_sport_cap():
    _fresh({"NFL": {"cap": 0.10, "k": 1.0}, "*": {"cap": 0.07, "k": 1.0}})
    assert learn.guard_spec("NFL", "Spread")[0] == 0.01
    assert learn.guard_spec("NFL", "Pass Yds")[0] == 0.10
    _fresh({"NFL|Spread": {"cap": 0.03, "k": 0.8}})
    assert learn.guard_spec("NFL", "Spread") == (0.03, 0.8, "learned")
    _fresh({"NHL|Moneyline": {"cap": 0.01, "k": 1.0, "kept": True}})
    assert learn.guard_spec("NHL", "Moneyline") == (0.01, 1.0, "default")
    _restore()


def test_fit_guard_judges_a_market_against_its_own_default():
    _fresh()
    rows = []
    for i in range(400):   # the app strays 6 points and the books are right
        rows.append({"result": "win" if i % 2 else "loss", "sport": "NFL", "market": "Spread",
                     "event_id": f"g{i // 2}", "market_prob": 0.5,
                     "book_probs": {"_meta_p_pre_guard": 0.56 if i % 4 < 2 else 0.44}})
    out, rep = learn.fit_guard(rows, min_n=20)
    assert not rep["NFL|Spread"].get("adopted")
    assert out["NFL|Spread"]["cap"] == 0.01 and out["NFL|Spread"]["kept"]
    assert learn.guard_spec("NFL", "Spread")[0] == 0.01
    _restore()
