"""Pre-tipoff burst polling, alert detection, and deduplication.

The Odds API is only consulted inside the configurable pre-tip window so
credits last. Free Kalshi / Polymarket quotes can be polled continuously.
Alerts reuse the same +EV, discrepancy, and steam ideas as the board.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

DEFAULT_WINDOW_START_MIN = 90
DEFAULT_WINDOW_END_MIN = 60
DEFAULT_COOLDOWN_SEC = 30 * 60
EV_SPIKE = 2.5
STEAM_PP = 3.0


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if n != n or abs(n) == float("inf"):
        return None
    return n


def parse_when(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def minutes_to_tip(commence, now=None):
    start = parse_when(commence)
    now = now or datetime.now(timezone.utc)
    if start is None:
        return None
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return (start - now).total_seconds() / 60.0


def in_burst_window(commence, now=None, start_min=DEFAULT_WINDOW_START_MIN,
                    end_min=DEFAULT_WINDOW_END_MIN):
    """True when tip is between end_min and start_min minutes away.

    Default 60–90: poll The Odds API from 90 minutes out until 60 minutes
    out. After 60 minutes the scheduled pull / live monitor already cover
    the close, so this worker stops spending credits.
    """
    try:
        start_min = float(start_min)
        end_min = float(end_min)
    except (TypeError, ValueError):
        start_min, end_min = DEFAULT_WINDOW_START_MIN, DEFAULT_WINDOW_END_MIN
    if end_min > start_min:
        start_min, end_min = end_min, start_min
    mins = minutes_to_tip(commence, now)
    if mins is None:
        return False
    return end_min <= mins <= start_min


def games_in_burst_window(games, now=None, start_min=DEFAULT_WINDOW_START_MIN,
                          end_min=DEFAULT_WINDOW_END_MIN):
    out = []
    for game in games or []:
        if not isinstance(game, dict):
            continue
        commence = game.get("commence_time") or game.get("start") or game.get("commence")
        if in_burst_window(commence, now, start_min, end_min):
            out.append(game)
    return out


def should_poll_odds_api(games, now=None, start_min=DEFAULT_WINDOW_START_MIN,
                         end_min=DEFAULT_WINDOW_END_MIN):
    return bool(games_in_burst_window(games, now, start_min, end_min))


def alert_key(alert):
    alert = alert if isinstance(alert, dict) else {}
    return "|".join(str(alert.get(k) or "") for k in (
        "kind", "event_id", "market", "selection", "side", "point"))


class AlertBook:
    """Deduplicate alerts. The same key stays quiet until cooldown or a better EV."""

    def __init__(self, cooldown_sec=DEFAULT_COOLDOWN_SEC):
        self.cooldown_sec = float(cooldown_sec)
        self._seen = {}

    def allow(self, alert, now=None):
        now = now or datetime.now(timezone.utc)
        key = alert_key(alert)
        prev = self._seen.get(key)
        ev = _num((alert or {}).get("ev"))
        if prev is None:
            self._seen[key] = {"at": now, "ev": ev}
            return True
        age = (now - prev["at"]).total_seconds()
        better = ev is not None and prev.get("ev") is not None and ev >= prev["ev"] + 1.0
        if age >= self.cooldown_sec or better:
            self._seen[key] = {"at": now, "ev": ev}
            return True
        return False

    def filter(self, alerts, now=None):
        return [a for a in (alerts or []) if self.allow(a, now)]


def _row_label(row):
    player = row.get("selection") or row.get("player/team") or ""
    side = row.get("side") or ""
    point = row.get("point")
    market = row.get("market") or ""
    line = "" if point is None else f" {point:g}" if isinstance(point, (int, float)) else f" {point}"
    return f"{player} {side}{line} {market}".strip()


def detect_alerts(rows, min_ev=EV_SPIKE):
    """+EV spikes, line discrepancies/middles, and steam from board rows."""
    alerts = []
    try:
        import prop_lab
    except Exception:
        prop_lab = None
    try:
        import signals
    except Exception:
        signals = None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        ev = _num(row.get("ev"))
        base = {
            "event_id": row.get("event_id") or "",
            "sport": row.get("sport") or "",
            "market": row.get("market") or "",
            "selection": row.get("selection") or row.get("player/team") or "",
            "side": row.get("side") or "",
            "point": row.get("point"),
            "price": row.get("price"),
            "book": row.get("book") or "",
            "ev": ev,
            "label": _row_label(row),
        }
        if ev is not None and ev >= float(min_ev):
            alerts.append({**base, "kind": "ev_spike",
                           "title": "+EV spike",
                           "body": f"{base['label']} · {ev:+.1f}% EV at {base['book'] or 'best book'}"})
        info = None
        if prop_lab is not None:
            try:
                info = prop_lab.discrepancy_info(row)
            except Exception:
                info = None
        if info and (info.get("discrepancy") or info.get("middle") or info.get("arb")):
            kind = "middle" if info.get("middle") else "arb" if info.get("arb") else "discrepancy"
            alerts.append({**base, "kind": kind,
                           "title": "Line discrepancy" if kind == "discrepancy" else kind.title(),
                           "body": f"{base['label']} · {info.get('label') or kind}"})
        steam = False
        if signals is not None:
            try:
                steam = bool(signals.steam_flag(row))
            except Exception:
                steam = False
        move = _num(row.get("move_pp"))
        if steam or (move is not None and move >= STEAM_PP):
            alerts.append({**base, "kind": "steam",
                           "title": "Steam move",
                           "body": f"{base['label']} · fair chance moved {move:+.1f} pp"
                           if move is not None else f"{base['label']} · steam"})
    return alerts


def format_ntfy(alert):
    alert = alert if isinstance(alert, dict) else {}
    title = alert.get("title") or "Better Bets alert"
    body = alert.get("body") or alert.get("label") or ""
    tags = {
        "ev_spike": "chart_with_upwards_trend",
        "discrepancy": "warning",
        "middle": "warning",
        "arb": "moneybag",
        "steam": "dash",
    }.get(alert.get("kind"), "dart")
    return {"title": title, "body": body, "tags": tags}


def next_odds_poll_at(games, now=None, start_min=DEFAULT_WINDOW_START_MIN):
    """When the next game enters the burst window, or None if none upcoming."""
    now = now or datetime.now(timezone.utc)
    soonest = None
    for game in games or []:
        start = parse_when((game or {}).get("commence_time") or (game or {}).get("start"))
        if start is None:
            continue
        enter = start - timedelta(minutes=float(start_min))
        if enter <= now:
            if minutes_to_tip(start, now) is not None and minutes_to_tip(start, now) >= 0:
                return now
            continue
        if soonest is None or enter < soonest:
            soonest = enter
    return soonest
