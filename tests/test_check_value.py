"""learn.fit_check_value: a blocking check is demoted only when bets that
pass it did no better against the books than bets that fail it, held out,
across several nights; gates.evaluate then shows it without blocking."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gates  # noqa: E402
import learn  # noqa: E402
import profiles  # noqa: E402


def _rows(nights, games_per=12, per_game=24, backwards=True, seed=3):
    rnd = random.Random(seed)
    out = []
    for n in range(nights):
        for g in range(games_per):
            eid = f"n{n}g{g}"
            for i in range(per_game):
                m = rnd.uniform(0.4, 0.6)
                d_pass, l_pass = rnd.random() < 0.6, rnd.random() < 0.4
                # "defense": passing it costs 5 pts (backwards); "l10": passing gains 5
                truth = m + ((-0.03 if d_pass else 0.03) if backwards else 0.0) + (0.025 if l_pass else -0.025)
                y = rnd.random() < truth
                out.append({"sport": "NBA", "event_id": eid, "selection": f"p{i}", "market": "Points",
                            "side": "Over", "market_prob": m, "result": "win" if y else "loss",
                            "commence_time": f"2026-12-{1 + n:02d}T00:00:00Z",
                            "book_probs": {"_meta_checks": {"defense": "p" if d_pass else "f",
                                                            "l10": "p" if l_pass else "f",
                                                            "kalshi": "f"}}})
    return out


def test_backwards_check_demoted_across_nights_good_one_kept():
    try:
        out = learn.fit_check_value(_rows(8))
        assert "defense" in out.get("NBA", set()), learn.LAST_CHECK_VALUE["NBA"]["defense"]
        assert "l10" not in out.get("NBA", set())          # passing it helps: keeps blocking
        assert "kalshi" not in learn.LAST_CHECK_VALUE["NBA"]  # never-demote list
        assert learn.demoted_checks("NBA") >= {"defense"} and "l10" not in learn.demoted_checks("NBA")
    finally:
        learn.CHECK_DEMOTE.clear()


def test_one_night_or_no_effect_demotes_nothing():
    try:
        assert learn.fit_check_value(_rows(1, games_per=40)) == {}     # one night: never enough
        assert learn.fit_check_value(_rows(8, backwards=False)) == {}  # no effect: kept
        assert learn.fit_check_value([]) == {} and learn.demoted_checks("NBA") == set()
    finally:
        learn.CHECK_DEMOTE.clear()


def test_evaluate_shows_a_demoted_check_without_blocking():
    r = {"sport": "NBA", "market": "Points", "side": "Over", "point": 25.5, "price": -110,
         "p_cal": 0.62, "prob_market": 58.0, "_def_rank": 3, "_def_rank_of": 30,
         "commence": "2026-12-20T00:00:00Z", "_board_pulled_at": "2026-12-19T22:30:00Z"}
    ch = {c["key"]: c for c in gates.evaluate(dict(r), profiles.JUSTIN)}
    assert ch["defense"]["status"] == "fail" and ch["defense"]["blocks"]
    learn.CHECK_DEMOTE["NBA"] = {"defense"}
    try:
        ch = {c["key"]: c for c in gates.evaluate(dict(r), profiles.JUSTIN)}
        d = ch["defense"]
        assert d["status"] == "fail" and not d["blocks"] and d["demoted"] and "shown only" in d["detail"]
        ch_nhl = {c["key"]: c for c in gates.evaluate({**r, "sport": "NHL"}, profiles.JUSTIN)}
        assert ch_nhl["defense"]["blocks"]                    # demoted for NBA only
    finally:
        learn.CHECK_DEMOTE.clear()


def test_graded_bets_save_their_check_statuses():
    import core
    r = {"profile_checks": [{"key": "defense", "status": "fail", "blocks": True},
                            {"key": "l10", "status": "pass", "blocks": True},
                            {"key": "goalies", "status": "na", "blocks": False},
                            {"key": "mates", "status": "fail", "blocks": False, "demoted": True}]}
    assert core.prob_meta(r)["_meta_checks"] == {"defense": "f", "l10": "p", "mates": "f"}
    assert core.prob_meta({}).get("_meta_checks") is None   # nothing to save: key left out


def test_a_demoted_check_is_not_a_risk_on_the_card():
    import experience
    r = {"prob": 62.0, "profile_checks": [
        {"key": "defense", "label": "Opponent defense", "status": "fail", "detail": "rank 3", "demoted": True},
        {"key": "l10", "label": "Last 10", "status": "fail", "detail": "4/10", "blocks": True}]}
    w = experience.why_pick(r, limit=10)
    assert "Last 10: 4/10" in (w.get("risk") or "") and "Opponent defense" not in " ".join(w["reasons"])


if __name__ == "__main__":
    test_backwards_check_demoted_across_nights_good_one_kept()
    test_one_night_or_no_effect_demotes_nothing()
    test_evaluate_shows_a_demoted_check_without_blocking()
    test_graded_bets_save_their_check_statuses()
    test_a_demoted_check_is_not_a_risk_on_the_card()
    print("check value ok")
