"""Dec 18 2026: the learned edge ceiling (a bet far over the books stops being
a PLAY once recent games say such edges lose) and the calibration nudge (a
small, learned Over-space shift on the shipped chance). Both stay off until
the data clearly calls for them, and neither touches what learning reads."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core
import gates
import learn

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def _edge_rows(n_big=300, big_win=0.38, n_mid=300, mid_win=0.52, sport="NBA", days_ago=20,
               edge=0.06):
    rows = []
    start = NOW - timedelta(days=days_ago)
    total = n_big + n_mid
    for i in range(total):
        big = i % 2 == 0 and i // 2 < n_big or i // 2 >= n_mid
        win_rate = big_win if big else mid_win
        k = i // 2
        rows.append({
            "sport": sport, "event_id": f"{sport}-g{i}", "market": "Points", "side": "Over",
            "selection": f"p{i}", "prob": 0.50 + (edge if big else 0.03), "market_prob": 0.50,
            "result": "win" if (k % 50) < round(win_rate * 50) else "loss",
            "commence_time": (start + timedelta(minutes=int(i * days_ago * 1440 / total * 0.95)))
            .isoformat().replace("+00:00", "Z"),
        })
    return rows


def _keep_state(*keys):
    return {k: learn.STATE.get(k) for k in keys}


def _restore(saved):
    for k, v in saved.items():
        learn.STATE[k] = v


def test_edge_ceiling_turns_on_when_big_edges_lose():
    saved = _keep_state("edge_ceiling")
    try:
        out, rep = learn.fit_edge_ceiling(_edge_rows(), now=NOW)
        assert out.get("NBA") == 0.05, rep
        assert rep["NBA"]["adopted"] and rep["NBA"]["ceiling"] == 0.05
        assert learn.edge_ceiling("NBA") == 0.05
    finally:
        _restore(saved)


def test_edge_ceiling_stays_off_when_big_edges_hold_up():
    saved = _keep_state("edge_ceiling")
    try:
        out, rep = learn.fit_edge_ceiling(_edge_rows(big_win=0.52), now=NOW)
        assert out.get("NBA") == 0.0 and not rep["NBA"]["adopted"]
        assert learn.edge_ceiling("NBA") is None
    finally:
        _restore(saved)


def test_edge_ceiling_stays_off_when_the_whole_board_is_off():
    # If the band just under the ceiling loses too, the problem is not edge
    # size, so a ceiling would be the wrong fix.
    saved = _keep_state("edge_ceiling")
    try:
        out, rep = learn.fit_edge_ceiling(_edge_rows(mid_win=0.38), now=NOW)
        assert not rep["NBA"]["adopted"] and learn.edge_ceiling("NBA") is None
    finally:
        _restore(saved)


def test_edge_ceiling_needs_enough_games_and_ages_out():
    saved = _keep_state("edge_ceiling")
    try:
        out, rep = learn.fit_edge_ceiling(_edge_rows(n_big=40, n_mid=40), now=NOW)
        assert "NBA" not in out and "need" in rep["NBA"]["reason"]
        # Games older than the 30-day window are left out, so a ceiling wears off.
        old = [r for r in _edge_rows(days_ago=90)
               if datetime.fromisoformat(r["commence_time"].replace("Z", "+00:00"))
               < NOW - timedelta(days=learn.EDGE_CEIL_DAYS)]
        out, rep = learn.fit_edge_ceiling(old, now=NOW)
        assert out == {} and rep == {}
    finally:
        _restore(saved)


def test_edge_ceiling_reads_percent_and_one_game_counts_once():
    saved = _keep_state("edge_ceiling")
    try:
        rows = _edge_rows()
        for r in rows:
            r["prob"] = r["prob"] * 100
            r["market_prob"] = r["market_prob"] * 100
        assert learn.fit_edge_ceiling(rows, now=NOW)[0].get("NBA") == 0.05
        # Twenty alt lines of one game must not count as twenty games.
        dup = [dict(rows[0], point=p) for p in range(25)]
        out, rep = learn.fit_edge_ceiling(dup * 8, now=NOW)
        assert "NBA" not in out
    finally:
        _restore(saved)


def test_pooled_ceiling_is_borrowed_only_by_sports_without_their_own_answer():
    saved = _keep_state("edge_ceiling")
    try:
        learn.STATE["edge_ceiling"] = {"*": 0.08, "NHL": 0.0}
        assert learn.edge_ceiling("NBA") == 0.08
        assert learn.edge_ceiling("NHL") is None
        learn.STATE["edge_ceiling"] = {"NBA": "junk"}
        assert learn.edge_ceiling("NBA") is None
    finally:
        _restore(saved)


def _play_row(prob=60.0, mkt=50.0):
    return {"sport": "NBA", "market": "Points", "side": "Over", "prob": prob,
            "prob_market": mkt, "price": -110,
            "gates": {k: ("pass", "") for k in core.GATES}}


def test_past_the_ceiling_is_never_a_play_and_says_why():
    saved = _keep_state("edge_ceiling")
    try:
        learn.STATE["edge_ceiling"] = {"NBA": 0.05}
        r = _play_row(60.0, 50.0)
        core.set_verdict(r, 80)
        assert r["verdict"] == "NO" and "Not a PLAY" in r["edge_ceiling_note"]
        r = _play_row(53.0, 50.0)
        core.set_verdict(r, 80)
        assert r["verdict"] == "PLAY" and "edge_ceiling_note" not in r
        # The chance itself is never changed by the ceiling.
        r = _play_row(60.0, 50.0)
        core.set_verdict(r, 80)
        assert r["prob"] == 60.0
        # Justin's profile reads the note as a blocking check.
        checks = {c["key"]: c for c in gates.evaluate(r, {"id": "justin"})}
        assert checks["edge_ceiling"]["status"] == "fail" and checks["edge_ceiling"]["blocks"]
        # Off again: the stale note is cleared on the next verdict.
        learn.STATE["edge_ceiling"] = {}
        core.set_verdict(r, 80)
        assert r["verdict"] == "PLAY" and "edge_ceiling_note" not in r
        assert "edge_ceiling" not in {c["key"] for c in gates.evaluate(r, {"id": "justin"})}
    finally:
        _restore(saved)


def test_learn_wires_in_both_fits():
    src = _src("core.py")
    assert "learn_mod.fit_edge_ceiling(oldest)" in src
    assert "learn_mod.fit_nudge(oldest)" in src
    assert '"_meta_p_pre_nudge": _finite_prob(r.get("p_pre_nudge"))' in src
    assert 'r["p_pre_nudge"] = r["p_cal"]' in src


def _nudge_rows(n=3000, hit=0.45, p=0.50, side="Over", sport="NBA", market="Points"):
    rows = []
    for i in range(n):
        won_over = (i % 100) < round(hit * 100)
        win = won_over if side == "Over" else not won_over
        rows.append({"sport": sport, "market": market, "side": side, "selection": f"p{i}",
                     "event_id": f"g{i}", "prob": p if side == "Over" else 1 - p,
                     "result": "win" if win else "loss"})
    return rows


def test_nudge_learns_a_steady_over_lean_and_caps_it():
    saved = _keep_state("nudge")
    try:
        out, rep = learn.fit_nudge(_nudge_rows(hit=0.45))
        d = out.get(("NBA", "Points"))
        assert d is not None and d < 0, rep
        assert abs(d) <= learn.NUDGE_MAX + 1e-9
        # Over goes down, the matching Under goes up by the same amount.
        assert learn.nudge(0.55, "Over", "NBA", "Points") == round(0.55 + d, 4)
        assert learn.nudge(0.45, "Under", "NBA", "Points") == round(0.45 - d, 4)
        # Team sides without Over/Under never move.
        assert learn.nudge(0.55, "Lakers", "NBA", "Points") == 0.55
    finally:
        _restore(saved)


def test_nudge_stays_off_without_a_clear_lean():
    saved = _keep_state("nudge")
    try:
        out, rep = learn.fit_nudge(_nudge_rows(hit=0.495))
        assert out.get(("NBA", "Points")) in (None, 0.0), rep
        assert learn.nudge_shift("NBA", "Points") == 0.0
        out, rep = learn.fit_nudge(_nudge_rows(n=100, hit=0.40))
        assert not out and "need" in rep["NBA|Points"]["reason"]
    finally:
        _restore(saved)


def test_nudge_learns_on_the_number_before_the_nudge():
    r = {"book_probs": {"_meta_p_pre_nudge": 0.6}, "prob": 0.58}
    assert learn._pre_nudge(r) == 0.6
    assert learn._pre_nudge({"prob": 58.0}) == 0.58
    assert learn._pre_nudge({"prob_db": 0.57, "prob": 99}) == 0.57


def test_nudge_falls_back_to_the_sport_and_ignores_junk():
    saved = _keep_state("nudge")
    try:
        learn.STATE["nudge"] = {("NBA", "*"): -0.02, ("NBA", "Rebounds"): 0.0, ("NHL", "*"): 9}
        assert learn.nudge_shift("NBA", "Points") == -0.02
        assert learn.nudge_shift("NBA", "Rebounds") == 0.0
        assert learn.nudge_shift("NHL", "Goals") == learn.NUDGE_MAX
        assert learn.nudge(None, "Over", "NBA", "Points") is None
    finally:
        _restore(saved)


def test_nudge_stays_inside_the_guard_in_core():
    src = _src("core.py")
    i = src.index('r["p_pre_nudge"] = r["p_cal"]')
    block = src[i:i + 900]
    assert "learn_mod.guard_spec(sport, r.get(\"market\"))[0]" in block and "anchor_p - _cap" in block


def test_edge_ceiling_compares_with_the_band_just_under_it():
    # Each edge is judged against the 2.5 points just under it, so the
    # 3-point bets can't vouch for an 8-point ceiling.
    saved = _keep_state("edge_ceiling")
    try:
        out, rep = learn.fit_edge_ceiling(_edge_rows(big_win=0.52), now=NOW)
        rows = {r["edge"]: r for r in rep["NBA"]["checked"]}
        assert rows[0.05]["mid_n"] >= 250          # the 3-point bets
        assert 250 <= rows[0.08]["mid_n"] <= 350   # only the 6-point bets
        assert rows[0.10]["mid_n"] == 0            # nothing between 7.5 and 10
    finally:
        _restore(saved)


def test_edge_ceiling_needs_bets_just_under_the_edge():
    # Big edges losing with no bets just under them can't show the loss is
    # about edge size, so no ceiling.
    saved = _keep_state("edge_ceiling")
    try:
        rows = [r for r in _edge_rows() if r["prob"] > 0.54]
        out, rep = learn.fit_edge_ceiling(rows, now=NOW)
        assert not rep["NBA"]["adopted"] and learn.edge_ceiling("NBA") is None, rep
        assert rep["NBA"]["checked"][0].get("mid_short")
        # ...and it doesn't count as an answer for the sport, so the pooled
        # ceiling still applies rather than a stored "off".
        assert "NBA" not in out
    finally:
        _restore(saved)


def test_nudge_is_scored_on_what_ships_inside_the_guard():
    # Held-out bets are scored on the nudged number after the guard's cap,
    # the number core ships, not on the raw shift.
    cases = [((0.55, 0.50, 1.0), -0.03, 0.52),
             ((0.54, 0.50, 1.0), 0.03, 0.55),    # capped at books + 5
             ((0.57, 0.50, 1.0), 0.03, 0.57),    # already past: no further
             ((0.57, 0.50, 1.0), -0.03, 0.54),   # may come back toward the books
             ((0.55, None, 1.0), 0.02, 0.57)]    # no market price: plain shift
    for x, d, want in cases:
        assert abs(learn._shipped(x, d, 0.05) - want) < 1e-9, (x, d)
    saved = _keep_state("nudge")
    try:
        rows = _nudge_rows(hit=0.45)
        for r in rows:
            r["market_prob"] = 0.50
        out, rep = learn.fit_nudge(rows)
        assert out.get(("NBA", "Points")) is not None and out[("NBA", "Points")] < 0, rep
    finally:
        _restore(saved)
