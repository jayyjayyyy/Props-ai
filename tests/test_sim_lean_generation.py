"""Dec 19 2026: the sim's learned Over/Under lean (learn.fit_sim_lean) is learned only on
results priced by the current generation of the full-roster sims."""
import sim_cal


def _row(sport, v=None, pulled="2027-01-10T00:00:00+00:00", full=True):
    bp = {"_meta_raw_sim_prob": 0.5} if full else {}
    if v is not None:
        bp["_meta_sim_v"] = v
    return {"sport": sport, "book_probs": bp, "board_pulled_at": pulled}


def test_old_generation_full_sim_rows_are_left_out():
    assert sim_cal.keep_for_sim_lean(_row("NBA", v=sim_cal.MIN_SIM_V["NBA"]))
    assert not sim_cal.keep_for_sim_lean(_row("NHL", v=sim_cal.MIN_SIM_V["NHL"] - 1))
    # unstamped rows pulled while the old sims ran
    assert not sim_cal.keep_for_sim_lean(_row("NBA", pulled="2026-12-15T00:00:00+00:00"))
    # the light game-script sim did not change, so its rows stay
    assert sim_cal.keep_for_sim_lean(_row("NBA", pulled="2026-12-15T00:00:00+00:00", full=False))
    assert not sim_cal.keep_for_sim_lean(None)


def test_core_fits_the_lean_on_current_rows_only():
    import inspect
    import core
    src = inspect.getsource(core._learn_impl)
    assert "fit_sim_lean([r for r in oldest if sim_cal.keep_for_sim_lean(r)])" in src
