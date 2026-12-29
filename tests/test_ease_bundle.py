"""Ease bundle: alert digest/sensitivity, stake ladder, hedge calculator.

- ease.parse_alert_prefs / alert_worthy: Settings -> Phone alerts prefs
  (digest/each/off, PLAY-only, minimum chance) validate safely.
- ease.digest_push: one summary push for a whole pull run.
- pull.send_alerts: digest sends once and marks watchlist hits only on
  success; off sends nothing and marks nothing; each caps and filters.
- ease.stake_ladder: units -> dollars under bankroll caps, clipped
  duplicate rungs dropped, payout/profit at the parlay price.
- ease.hedge_math: equal-profit hedge stake, locked profit, cash-out
  comparison, garbage input -> None.
Run: python tests/test_ease_bundle.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "jobs"))
import bankroll  # noqa: E402
import ease  # noqa: E402
import pull  # noqa: E402
import watchlist  # noqa: E402


def row(verdict="PLAY", prob=72, pick="Over 25.5", who="LeBron James"):
    return {"verdict": verdict, "prob": prob, "pick": pick,
            "player/team": who, "market": "Points", "best odds": "-110",
            "book": "FanDuel", "ev": 4.2, "units": 1.5,
            "game": "Lakers @ Celtics", "time": "7:30 PM"}


# --- alert prefs ---
assert ease.parse_alert_prefs(None) == {"mode": "digest", "level": "high",
                                        "min_prob": 0, "price": True}
assert ease.parse_alert_prefs("garbage")["mode"] == "digest"
assert ease.parse_alert_prefs('{"mode":"off","level":"play","min_prob":65}') == \
    {"mode": "off", "level": "play", "min_prob": 65, "price": True}
assert ease.parse_alert_prefs({"mode": "loud", "min_prob": 500}) == \
    {"mode": "digest", "level": "high", "min_prob": 95, "price": True}
assert ease.parse_alert_prefs({"price": False})["price"] is False
assert ease.parse_alert_prefs({"price": "no"})["price"] is True
# env default level honored until a choice is saved; saved choice wins
assert ease.parse_alert_prefs(None, default_level="play")["level"] == "play"
assert ease.parse_alert_prefs('{"level":"high"}', default_level="play")["level"] == "high"

# --- sensitivity ---
prefs = ease.parse_alert_prefs(None)
assert ease.alert_worthy(row("PLAY", 60), prefs)
assert ease.alert_worthy(row("HIGH", 80), prefs)
assert not ease.alert_worthy(row("NO", 90), prefs)
play_only = ease.parse_alert_prefs({"level": "play"})
assert not ease.alert_worthy(row("HIGH", 80), play_only)
sure = ease.parse_alert_prefs({"min_prob": 70})
assert ease.alert_worthy(row("PLAY", 72), sure)
assert not ease.alert_worthy(row("PLAY", 65), sure)
assert not ease.alert_worthy(row("PLAY", "x"), sure)

# --- digest text ---
assert ease.digest_push([]) is None
title, body = ease.digest_push(
    [row("HIGH", 81, "Over 9.5", "Jokic"), row("PLAY", 72)],
    ["⭐ Watchlist hit: Tatum Over 27.5 Points — now -105 at FanDuel · 68% to hit"])
assert title == "🔔 New bets: 1 PLAY · 1 HIGH % · 1 watchlist hit", title
assert body.index("✅ PLAY") < body.index("🔥 HIGH %")  # PLAY first
assert "LeBron James Over 25.5 Points" in body and "72% to hit" in body
assert "1.5% stake" in body and "Watchlist hit" in body
many = [row("PLAY", 60 + i, f"Over {i}.5", f"P{i}") for i in range(14)]
title, body = ease.digest_push(many)
assert title == "🔔 New bets: 14 PLAY" and body.endswith("+4 more in the app")

# --- pull.send_alerts ---
sent = []
def notify_ok(title, body, tags="dart", click=""):
    sent.append((title, body))
    return True

hit = ({"selection": "Tatum", "side": "Over", "point": 27.5,
        "market": "Points", "target_type": "american", "target_price": -110,
        "game": "Celtics @ Knicks"},
       {**row("HIGH", 68), "best odds": "-105", "game": "Celtics @ Knicks"})
n, marked = pull.send_alerts([row(), row("HIGH", 81)], [hit], prefs, notify_ok)
assert n == 1 and len(sent) == 1 and marked == [hit]  # ONE push for the run
assert "1 PLAY" in sent[0][0] and "watchlist" in sent[0][0]

sent.clear()
n, marked = pull.send_alerts([row()], [hit],
                             ease.parse_alert_prefs({"mode": "off"}), notify_ok)
assert n == 0 and sent == [] and marked == []  # off: hit stays unmarked

n, marked = pull.send_alerts([row()], [hit], prefs, lambda *a, **k: False)
assert n == 0 and marked == []  # failed push must not swallow the hit

sent.clear()
n, marked = pull.send_alerts([row(), row("HIGH", 81), row("PLAY", 55)],
                             [hit], ease.parse_alert_prefs(
                                 {"mode": "each", "level": "play",
                                  "min_prob": 60}), notify_ok)
assert n == 2 and marked == [hit]  # 1 PLAY (HIGH + 55% filtered) + watchlist
assert sent[0][0].startswith("✅ PLAY") and "Watchlist" in sent[1][0]

# watchlist hit_line / pending plumbing (no DB: list_entries stubbed)
assert "⭐ Watchlist hit: Tatum Over 27.5 (Points) @ -110" in watchlist.hit_line(*hit)
orig = watchlist.list_entries
watchlist.list_entries = lambda sb: (_ for _ in ()).throw(RuntimeError("no table"))
assert watchlist.pending_hits(None, []) == []
watchlist.list_entries = orig

# --- stake ladder ---
cfg = bankroll.parse_config(None)  # $1000 bankroll, $10 unit, 5% bet cap
ladder = ease.stake_ladder(cfg, dec=3.5)
assert [r["dollars"] for r in ladder] == [2.5, 5.0, 10.0, 15.0, 20.0, 30.0]
assert ladder[2]["units"] == 1.0 and ladder[2]["payout"] == 35.0
assert ladder[2]["profit"] == 25.0 and abs(ladder[2]["pct"] - 1.0) < 1e-9
# tight caps clip and dedupe: 1% bet cap = $10, so rungs stop growing
tight = bankroll.parse_config({"bankroll": 1000, "unit_dollars": 10,
                               "max_bet_pct": 1, "max_day_pct": 15,
                               "max_game_pct": 10, "max_player_pct": 10})
ladder = ease.stake_ladder(tight)
assert [r["dollars"] for r in ladder] == [2.5, 5.0, 10.0]
assert ladder[-1]["capped"] == "bet" and ladder[-1]["payout"] is None
# day cap nearly used up -> everything clips to what's left / drops
ladder = ease.stake_ladder(cfg, open_exposure=149.0)
assert ladder and ladder[-1]["dollars"] == 1.0 and ladder[-1]["capped"] == "day"
assert ease.stake_ladder(cfg, open_exposure=200.0) == []

# --- hedge math ---
m = ease.hedge_math(10, 250, -110)  # $10 at +250, hedge at -110
assert abs(m["hedge_stake"] - 18.33) < 0.01, m
assert abs(m["locked_profit"] - 6.67) < 0.01, m
assert m["if_orig_wins_no_hedge"] == 25.0
assert m["if_orig_loses_no_hedge"] == -10.0
# locked profit really is the same either way
d1, d2 = bankroll.decimal_odds(250), bankroll.decimal_odds(-110)
assert abs((10 * (d1 - 1) - m["hedge_stake"]) - m["locked_profit"]) < 0.02
assert abs((m["hedge_stake"] * (d2 - 1) - 10) - m["locked_profit"]) < 0.02
m = ease.hedge_math(10, 250, -110, cashout=20)
assert m["cashout_profit"] == 10.0 and "Cashing out" in m["cashout_verdict"]
m = ease.hedge_math(10, 250, -110, cashout=12)
assert "Hedging beats" in m["cashout_verdict"]
assert ease.hedge_math(0, 250, -110) is None
assert ease.hedge_math(10, "x", -110) is None
assert ease.hedge_math(10, 250, None) is None
assert ease.hedge_math("x", 250, -110) is None

# --- app wiring (source-level: app.py needs streamlit) ---
src = open(os.path.join(ROOT, "app.py")).read()
for needle in ("🔔 Phone alerts", "Save alert settings", "alert_prefs_json",
               "💵 Stake ladder", "hedge_ui(dec)", "🛡️ Hedge or cash out?",
               "import ease"):
    assert needle in src, needle
pull_src = open(os.path.join(ROOT, "jobs", "pull.py")).read()
assert "send_alerts(alert_rows" in pull_src  # ledger-filtered rows
assert "collect_alerts(" in pull_src  # save-confirmed collection
assert '[:6]' not in pull_src.split("def pull_one")[1].split("return \"pulled\"")[0]

print("test_ease_bundle: all passed")
