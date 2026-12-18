"""Bundle: closing-tier pull priority, single-look close, prob_meta
microstructure, signals v2, countdown, schema contract, memo counting.
Offline, script-style like the other tests."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import core
import experience
import learn
import model
import signals
import pull

NOW = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)


def job(i, mins):
    return {"game": {"id": str(i),
                     "commence_time": (NOW + timedelta(minutes=mins)).isoformat()}}


# --- pull priority: closing first, lower failure/credit can't block closes
order = []
def h1(j, mins):
    order.append(j["game"]["id"])
    return "failed" if j["game"]["id"] == "close1" else "pulled"
c = pull.run_due([job("lower", 600), job("close2", 60), job("close1", 30)],
                 h1, now_fn=lambda: NOW)
assert order == ["close1", "close2", "lower"], order
assert c["closing_due"] == 2 and c["closing_pulled"] == 1 and c["failed"] == 1

# closing credit shortage: cheaper close still tried, lower tier skipped
order = []
def h2(j, mins):
    order.append(j["game"]["id"])
    return "credit" if j["game"]["id"] == "close1" else "pulled"
c = pull.run_due([job("lower", 600), job("close1", 30), job("close2", 60)],
                 h2, now_fn=lambda: NOW)
assert order == ["close1", "close2"], order
assert c["skipped_credit"] == 2 and c["closing_pulled"] == 1

# recompute now: game that starts during earlier pulls is skipped
clock = [NOW]
def h3(j, mins):
    clock[0] += timedelta(minutes=40)
    return "pulled"
c = pull.run_due([job("a", 30), job("b", 35)], h3, now_fn=lambda: clock[0])
assert c["pulled"] == 1 and c["skipped_started"] == 1, c

# --- single timed look <=90m is a close; duplicates collapse; legacy rules
C = "2026-12-15T20:00:00Z"
assert core._close_value([("2026-12-15T19:30:00Z", 0.6)], C) == 0.6
assert core._close_value([("2026-12-15T18:00:00Z", 0.6)], C) is None  # 120m old
assert core._close_value([("2026-12-15T20:30:00Z", 0.6)], C) is None  # after start
assert core._close_info([("2026-12-15T19:30:00Z", 0.6)] * 3, C) == (0.6, 30.0)
assert core._close_value([0.6], C) is None          # legacy untimed: still >=2
assert core._close_value([0.55, 0.6], C) == 0.6
# post-start snapshot doesn't erase the pre-start close
assert core._close_value([("2026-12-15T19:45:00Z", 0.62),
                          ("2026-12-15T20:10:00Z", 0.9)], C) == 0.62

# closing_line_value / kalshi_clv single-look via fake sb
def fake_sb(snaps):
    def sb(method, table, params=None, **kw):
        return snaps
    return sb

snap = [{"event_id": "e1", "market": "Points", "selection": "Al", "side": "Over",
         "point": 20.5, "fair_prob": 0.60, "best_price": 62, "best_book": "Kalshi",
         "taken_at": "2026-12-15T19:30:00Z"}]
saved = core.sb
core.sb = fake_sb(snap * 2)  # duplicate rows collapse to one look
try:
    done = [{"event_id": "e1", "market": "Points", "selection": "Al", "side": "Over",
             "point": 20.5, "price": -110, "commence_time": C,
             "book_probs": {"kalshi_ask_cents": 55}}]
    res = core.closing_line_value(done)
    assert res["n"] == 1 and res["coverage"] == 1.0, res
    kres = core.kalshi_clv(done)
    assert kres["n"] == 1, kres
    # no logged paid ask + single look: no fake 0 CLV
    done[0]["book_probs"] = {}
    assert core.kalshi_clv(done)["n"] == 0
finally:
    core.sb = saved

# --- prob_meta microstructure
meta = core.prob_meta({"prob": 60, "move_pp": 4.0, "move_velocity_pp_hr": 1.5,
                       "spread_pp": 2.0, "agreement": "High", "books": 6, "ev": 9.0,
                       "_quote_at": "2026-12-15T19:00:00Z",
                       "best_quote_at": "2026-12-15T18:59:00Z", "second_gap_pp": 1.2})
for k in ("_meta_move_pp", "_meta_spread_pp", "_meta_agreement", "_meta_books",
          "_meta_ev", "_meta_quote_at", "_meta_best_quote_at", "_meta_steam"):
    assert k in meta, (k, meta)
assert "_meta_stale" not in meta

# --- signals v2 (display only)
assert signals.steam_flag({"move_pp": 4, "agreement": "High"})
assert not signals.steam_flag({"move_pp": 4, "agreement": "High",
                               "recent_move_pp": -1.0, "move_velocity_pp_hr": -3.0})
assert signals.stale_flag({"ev": 9, "agreement": "High", "spread_pp": 1,
                           "second_gap_pp": 5.0})
assert signals.stale_flag({"ev": 9, "agreement": "High", "spread_pp": 1,
                           "_quote_at": "2026-12-15T19:00:00Z",
                           "best_quote_at": "2026-12-15T18:00:00Z"})
assert not signals.stale_flag({"ev": 9, "agreement": "High", "spread_pp": 1,
                               "second_gap_pp": 1.0})
assert "steam" in signals.flag_label({"move_pp": 4, "agreement": "High",
                                      "move_velocity_pp_hr": 2.0})
d = signals.digest_counts([{"verdict": "PLAY", "move_pp": 4, "agreement": "High"},
                           {"verdict": "PLAY", "ev": 9, "agreement": "Low"}])
assert d["steam"] == 1 and d["stale"] == 1

# --- market_clv zero-close markets + close-age buckets
sc = learn.market_clv([("NBA", "Points", None, 0.5),
                       ("NBA", "Rebounds", 0.60, 0.50, 10),
                       ("NBA", "Rebounds", 0.55, 0.50, 60)])
assert sc[("NBA", "Points")]["n"] == 0 and sc[("NBA", "Points")]["clv"] is None
assert sc[("NBA", "Points")]["coverage"] == 0.0
assert sc[("NBA", "Rebounds")]["close_age"]["<=15m"]["n"] == 1
assert sc[("NBA", "Rebounds")]["close_age"]["45-90m"]["n"] == 1

# --- countdown
assert experience.countdown_label(-5) == "started"
assert experience.countdown_label(0) == "starts <1m"
assert experience.countdown_label(30) == "starts in 30m"
assert experience.countdown_label(90) == "starts in 1h 30m"
assert experience.countdown_label(300) == "" and experience.countdown_label(None) == ""

# --- schema contract: 13 tables, idempotent, RLS revoke/grant, preflight
sql = open(os.path.join(os.path.dirname(__file__), "..", "supabase", "schema.sql")).read()
tables = ["props_settings", "props_picks", "props_outcomes", "props_board",
          "props_snapshots", "props_bets", "props_tickets", "props_watchlist",
          "props_tracked_games", "props_hist_lines", "props_game_results",
          "props_player_game_logs", "props_player_priors"]
assert len(tables) == 13
for t in tables:
    assert f"create table if not exists public.{t}" in sql, t
    assert f"alter table public.{t} add column if not exists" in sql, t
    assert f"alter table public.{t} enable row level security" in sql, t
    assert f"revoke all on public.{t} from anon, authenticated" in sql, t
    assert f"grant all on public.{t} to service_role" in sql, t
assert "PREFLIGHT" in sql and "having count(*) > 1" in sql
# The on_conflict unique keys are made only when no unique index covers them yet.
assert "('props_picks', 'props_picks_pick_key_uidx', 'pick_key')" in sql
assert "create unique index if not exists %I on public.%I (%s)" in sql
assert "ev real" in sql  # grade_boards ev column

# --- memo counting: learn + blend + DvP rows fetch once
calls = {"learn": 0}
saved_impl = core._learn_impl
core._learn_impl = lambda: calls.__setitem__("learn", calls["learn"] + 1) or 7
core._LEARN_MEMO.update(t=0.0, n=0)
try:
    assert core.learn() == 7 and core.learn() == 7 and calls["learn"] == 1
    assert core.learn(force=True) == 7 and calls["learn"] == 2
finally:
    core._learn_impl = saved_impl
    core._LEARN_MEMO.update(t=0.0, n=0)

blend_calls = {"n": 0}
saved_rows = core.graded_rows
def counting_rows(*a, **kw):
    blend_calls["n"] += 1
    return []
core.graded_rows = counting_rows
core._BLEND_MEMO.update(t=0.0, with_close=False)
try:
    core._fit_market_blend([])          # sidebar-style, no close
    core._fit_market_blend([])          # rerun: memoized
    assert blend_calls["n"] == 1, blend_calls
    core._fit_market_blend([], close={"k": 0.5})   # richer fit not masked
    assert blend_calls["n"] == 2, blend_calls
    core._fit_market_blend([])          # now reuses with-close fit
    assert blend_calls["n"] == 2, blend_calls
finally:
    core.graded_rows = saved_rows
    core._BLEND_MEMO.update(t=0.0, with_close=False)

dvp_calls = {"n": 0, "order": None}
saved_paged, saved_on = core._paged, core.SB_ON
def counting_paged(table, params, cap=None, **kw):
    dvp_calls["n"] += 1
    dvp_calls["order"] = params.get("order")
    return []
core._paged, core.SB_ON = counting_paged, True
model._DVP_ROWS.clear()
try:
    assert model._dvp_rows("NBA") == [] and model._dvp_rows("NBA") == []
    assert dvp_calls["n"] == 1, dvp_calls
    assert dvp_calls["order"] == "game_date.desc,espn_event_id.asc,player_key.asc"
finally:
    core._paged, core.SB_ON = saved_paged, saved_on
    model._DVP_ROWS.clear()

print("bundle tests passed")
