"""Ease-of-use bundle: alert digest/sensitivity, stake ladder, hedge math.

Pure logic, no Streamlit/Supabase imports. Alert preferences live in the
existing props_settings table (key "alert_prefs", JSON) via
core.setting()/core.save_setting() — no new table needed.
"""
import json
import math

import bankroll

ALERT_SETTING_KEY = "alert_prefs"
ALERT_DEFAULTS = {"mode": "digest",   # digest | each | off
                  "level": "high",    # high = PLAY + HIGH %, play = PLAY only
                  "min_prob": 0,      # only alert at/above this hit chance %
                  "price": True}      # best prices close to the start (price_first)


def parse_alert_prefs(raw, default_level=None):
    """Settings JSON string / dict / None -> validated alert prefs.

    default_level lets the scheduled pull keep honoring the ALERT_HIGH
    env var until Justin saves a choice in Settings.
    """
    prefs = dict(ALERT_DEFAULTS)
    if default_level in ("high", "play"):
        prefs["level"] = default_level
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    if isinstance(data, dict):
        if data.get("mode") in ("digest", "each", "off"):
            prefs["mode"] = data["mode"]
        if data.get("level") in ("high", "play"):
            prefs["level"] = data["level"]
        try:
            mp = float(data.get("min_prob"))
        except (TypeError, ValueError):
            mp = None
        if mp is not None and math.isfinite(mp):
            prefs["min_prob"] = int(min(95, max(0, mp)))
        if isinstance(data.get("price"), bool):
            prefs["price"] = data["price"]
    return prefs


def alert_prefs_json(prefs):
    return json.dumps(parse_alert_prefs(prefs))


def alert_worthy(row, prefs):
    """Does this new PLAY/HIGH row pass Justin's sensitivity settings?"""
    v = (row or {}).get("verdict")
    if v == "PLAY":
        pass
    elif v == "HIGH" and prefs.get("level") == "high":
        pass
    else:
        return False
    try:
        prob = float(row.get("prob"))
    except (TypeError, ValueError):
        prob = 0.0
    if not math.isfinite(prob):
        prob = 0.0
    return prob >= float(prefs.get("min_prob") or 0)


def _prob(row):
    try:
        p = float((row or {}).get("prob"))
    except (TypeError, ValueError):
        return 0.0
    return p if math.isfinite(p) else 0.0


def alert_line(row):
    """One plain-English line for a PLAY/HIGH row (digest or single push)."""
    who = "" if str(row.get("pick", "")).startswith(str(row.get("player/team", ""))) \
        else f"{row.get('player/team', '')} "
    lab = "✅ PLAY" if row.get("verdict") == "PLAY" else "🔥 HIGH %"
    try:
        _u = float(row.get("units"))
    except (TypeError, ValueError):
        _u = 0.0
    units = f" · {_u:g}% stake" if row.get("verdict") == "PLAY" and math.isfinite(_u) and _u else ""
    try:
        ev = f" · {float(row['ev']):+.1f}% EV"
    except (KeyError, TypeError, ValueError):
        ev = ""
    return (f"{lab}: {who}{row.get('pick', '')} {row.get('market', '')} — "
            f"{_prob(row):.0f}% to hit · {row.get('best odds', '')} "
            f"at {row.get('book', '')}{ev}{units}\n"
            f"   {row.get('game', '')} · {row.get('time', '')}")


def digest_push(rows, watch_lines=(), cap=10):
    """(title, body) for ONE summary push, or None when nothing to send.

    rows: new PLAY/HIGH rows (already sensitivity-filtered).
    watch_lines: pre-formatted watchlist-hit lines.
    """
    rows = sorted([r for r in rows or [] if isinstance(r, dict)],
                  key=lambda r: (r.get("verdict") != "PLAY", -_prob(r)))
    watch_lines = list(watch_lines or [])
    if not rows and not watch_lines:
        return None
    plays = sum(1 for r in rows if r.get("verdict") == "PLAY")
    highs = len(rows) - plays
    bits = []
    if plays:
        bits.append(f"{plays} PLAY")
    if highs:
        bits.append(f"{highs} HIGH %")
    if watch_lines:
        bits.append(f"{len(watch_lines)} watchlist hit"
                    + ("s" if len(watch_lines) > 1 else ""))
    title = "🔔 New bets: " + " · ".join(bits)
    lines = [alert_line(r) for r in rows] + watch_lines
    body = "\n".join(lines[:cap])
    if len(lines) > cap:
        body += f"\n+{len(lines) - cap} more in the app"
    return title, body


def stake_ladder(cfg, dec=None, open_exposure=0.0,
                 units=(0.25, 0.5, 1.0, 1.5, 2.0, 3.0)):
    """Tap-to-fill stake choices: units -> dollars under Justin's caps.

    Each rung: {units, dollars, capped, pct, payout, profit}. Rungs the
    caps clip to the same dollars as the previous rung are dropped (a
    ladder of identical buttons helps nobody); the first clipped rung
    stays, labeled with what clipped it.
    """
    out = []
    for u in units:
        dollars, capped = bankroll.stake_for_units(u, cfg, open_exposure)
        if dollars <= 0:
            continue
        if out and dollars <= out[-1]["dollars"]:
            if capped:  # top kept rung is where the cap bites: label it
                out[-1]["capped"] = capped
            continue
        rung = {"units": float(u), "dollars": dollars, "capped": capped,
                "pct": 100.0 * dollars / bankroll.parse_config(cfg)["bankroll"],
                "payout": None, "profit": None}
        try:
            dec_f = float(dec) if dec else None
        except (TypeError, ValueError):
            dec_f = None
        if dec_f and math.isfinite(dec_f) and dec_f > 1:
            rung["payout"] = round(dollars * dec_f, 2)
            rung["profit"] = round(dollars * (dec_f - 1), 2)
        out.append(rung)
    return out


def hedge_math(stake, orig_price, hedge_price, cashout=None):
    """Equal-profit hedge for a bet already placed.

    stake: dollars on the original bet. orig_price / hedge_price:
    American odds (original bet, and the other side now). cashout:
    optional dollars the book offers to settle now (total you receive).
    Returns None on unusable input, else a dict with the hedge stake
    that locks the same profit either way, that locked profit, the
    no-hedge outcomes, and a plain-English cash-out comparison.
    """
    try:
        stake = float(stake)
    except (TypeError, ValueError):
        return None
    d1 = bankroll.decimal_odds(orig_price)
    d2 = bankroll.decimal_odds(hedge_price)
    if not math.isfinite(stake) or stake <= 0 or not d1 or not d2:
        return None
    hedge_stake = stake * d1 / d2
    locked = hedge_stake * (d2 - 1) - stake  # same either way by construction
    out = {"stake": round(stake, 2),
           "hedge_stake": round(hedge_stake, 2),
           "locked_profit": round(locked, 2),
           "if_orig_wins_no_hedge": round(stake * (d1 - 1), 2),
           "if_orig_loses_no_hedge": round(-stake, 2),
           "cashout": None, "cashout_verdict": None}
    try:
        co = float(cashout) if cashout not in (None, "") else None
    except (TypeError, ValueError):
        co = None
    if co is not None and math.isfinite(co) and co >= 0:
        co_profit = co - stake
        out["cashout"] = round(co, 2)
        out["cashout_profit"] = round(co_profit, 2)
        if co_profit > locked + 0.005:
            out["cashout_verdict"] = (f"Cashing out (${co:,.2f}) beats hedging by "
                                      f"${co_profit - locked:,.2f}.")
        elif locked > co_profit + 0.005:
            out["cashout_verdict"] = (f"Hedging beats the cash-out by "
                                      f"${locked - co_profit:,.2f}.")
        else:
            out["cashout_verdict"] = "Cash-out and hedge pay about the same."
    return out
