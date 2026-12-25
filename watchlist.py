"""Watchlist + price-target alerts, and clicked-game line tracking.

Pure logic (matching, target hits, alert dedupe) has no Streamlit/Supabase
imports so it can be unit-tested directly. Storage helpers take the app's
existing Supabase REST callable (`core.sb`) as an argument, matching how the
rest of the app talks to Supabase (props_picks, props_board, props_settings).

Tables (see supabase/watchlist.sql — run it once in Supabase's SQL editor):
  props_watchlist      one row per starred player/market/prop + target price
  props_tracked_games  games Justin opened; opening snapshot time + closing
                       capture time, so the scheduled pull forces a pre-game
                       (closing) snapshot for clicked/watchlisted games.

Target semantics:
  target_type "american": alert when best odds >= target (e.g. target -110
                          alerts at -110, -105, +120; not at -115).
  target_type "cents":    alert when the Kalshi ask <= target cents (buying
                          cheaper is better). Falls back to the implied cents
                          of the best sportsbook price when no Kalshi quote.
"""
import math
from datetime import datetime, timedelta, timezone

COOLDOWN_HOURS = 12          # don't re-alert the same entry inside this window
IMPROVE_AMERICAN = 10        # ...unless the price improved by this many points
IMPROVE_CENTS = 3            # ...or this many cents


def _num(x):
    try:
        v = None if x is None else float(x)
    except (TypeError, ValueError):
        return None
    return v if v is not None and math.isfinite(v) else None


def row_key(r):
    """Same identity core.pk() uses for a pick."""
    return (r.get("event_id"), r.get("market"), r.get("selection"),
            r.get("side"), _num(r.get("point")))


def entry_key(e):
    return (e.get("event_id"), e.get("market"), e.get("selection"),
            e.get("side"), _num(e.get("point")))


def implied_cents(american):
    """American odds -> implied probability in cents (0-100), or None."""
    a = _num(american)
    # Only a real American price (|odds| >= 100): a -50 feed glitch read
    # as 33c and fired a "cents" target on a price that doesn't exist.
    if a is None or abs(a) < 100:
        return None
    p = (-a) / (-a + 100) if a < 0 else 100 / (a + 100)
    return round(p * 100, 1)


def current_price(entry, row):
    """The price to compare against the entry's target, or None if unknown."""
    if entry.get("target_type") == "cents":
        kalshi = row.get("kalshi") or {}
        if _num(kalshi.get("ask_cents")) is not None:
            return _num(kalshi["ask_cents"])
        return implied_cents(row.get("price"))
    return _num(row.get("price"))


def target_hit(entry, row):
    """True when row is the watched bet and its price meets the target."""
    if entry_key(entry) != row_key(row):
        return False
    target, price = _num(entry.get("target_price")), current_price(entry, row)
    if target is None or price is None:
        return False
    if entry.get("target_type") == "cents":
        # A corrupted target above 100c hits on every pull forever.
        return 0 < target < 100 and 0 < price < 100 and price <= target
    # American odds are never between -100 and +100 (or zero).
    if -100 < target < 100:
        return False
    return price >= target


def _parse_ts(raw):
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _improved(entry, price):
    last = _num(entry.get("last_alert_price"))
    if last is None or price is None:
        return False
    if entry.get("target_type") == "cents":
        return price <= last - IMPROVE_CENTS
    return price >= last + IMPROVE_AMERICAN


def should_alert(entry, row, now=None, cooldown_hours=COOLDOWN_HOURS):
    """Target hit + dedupe: first hit alerts; repeats wait out the cooldown
    unless the price improved materially since the last alert."""
    if not entry.get("active", True) or not target_hit(entry, row):
        return False
    now = now or datetime.now(timezone.utc)
    last_at = _parse_ts(entry.get("last_alert_at"))
    if last_at is None:
        return True
    # A future stamp (clock skew / corrupted row) must not let the
    # improvement bypass re-alert every pull.
    if last_at <= now and _improved(entry, current_price(entry, row)):
        return True
    return now - last_at >= timedelta(hours=cooldown_hours)


def find_alerts(entries, rows, now=None):
    """[(entry, row)] pairs that should alert now, one per entry (best row)."""
    by_key = {}
    for r in rows or []:
        if isinstance(r, dict):
            by_key.setdefault(row_key(r), []).append(r)
    out, seen = [], set()
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        # Duplicate rows for the same bet (add race / manual insert)
        # alerted once per row: one push per bet, not per duplicate.
        ident = entry_key(e)
        if ident in seen:
            continue
        for r in by_key.get(ident, []):
            if isinstance(r, dict) and should_alert(e, r, now=now):
                out.append((e, r))
                seen.add(ident)
                break
    return out


def entry_from_row(row, target_price, target_type="american"):
    """Build a watchlist row (dict for Supabase) from a board row."""
    return {
        "sport": row.get("sport"), "event_id": row.get("event_id"),
        "game": row.get("game"), "commence_time": row.get("commence"),
        "market": row.get("market"), "selection": row.get("selection"),
        "side": row.get("side"), "point": row.get("point"),
        "target_type": target_type, "target_price": target_price,
        "book": row.get("book"), "active": True,
    }


def label(entry):
    pt = entry.get("point")
    pick = f"{entry.get('side', '')} {'' if pt is None else pt:g}".strip() \
        if isinstance(pt, (int, float)) else str(entry.get("side", ""))
    tgt = entry.get("target_price")
    tgt_s = f"{tgt:g}¢" if entry.get("target_type") == "cents" else \
        (f"{tgt:+.0f}" if isinstance(tgt, (int, float)) else str(tgt))
    return f"{entry.get('selection', '')} {pick} ({entry.get('market', '')}) @ {tgt_s}"


# ---------- storage (Supabase REST via core.sb) ----------
def _paged(sb, table, params, cap=20000):
    """Read every row 1000 at a time: PostgREST silently caps a single
    read at 1000, so an unpaged watchlist/tracked read drops entries
    once lifetime rows pass 1000."""
    out = []
    while len(out) < cap:
        got = sb("GET", table, params={**params, "limit": "1000",
                                       "offset": str(len(out))}) or []
        out += got
        if len(got) < 1000:
            break
    return out


def list_entries(sb):
    return _paged(sb, "props_watchlist",
                  {"select": "*", "active": "eq.true",
                   "order": "created_at.desc,id.desc"})


def add_entry(sb, entry):
    """Idempotent add: an existing active entry for the same
    event/market/selection/side/point is returned, not duplicated."""
    try:
        for e in list_entries(sb):
            if entry_key(e) == entry_key(entry):
                return [e]
    except Exception:
        pass  # table missing etc.: let the insert surface the real error
    return sb("POST", "props_watchlist", json=[entry],
              prefer="return=representation")


def remove_entry(sb, entry_id):
    sb("DELETE", "props_watchlist", params={"id": f"eq.{entry_id}"},
       prefer="return=minimal")


def mark_alerted(sb, entry, row, now=None):
    now = now or datetime.now(timezone.utc)
    sb("PATCH", "props_watchlist", params={"id": f"eq.{entry['id']}"},
       prefer="return=minimal",
       json={"last_alert_at": now.isoformat(),
             "last_alert_price": current_price(entry, row)})



def tracked_event_id_sets(sb):
    """(clicked, watchlisted) event ids, kept separate: a game Justin merely
    opened must not burn the 30-minute watchlist pull cadence -- clicked
    games only force a refresh inside the pre-game closing window."""
    clicked, watched = set(), set()
    try:
        # Only recent/upcoming games need a closing snapshot; bounding by
        # commence keeps this read small forever, paging covers the rest.
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        for t in _paged(sb, "props_tracked_games",
                        {"select": "event_id",
                         "commence_time": f"gte.{since}",
                         "order": "commence_time.asc,event_id.asc"}):
            if t.get("event_id"):
                clicked.add(t["event_id"])
    except Exception:
        pass
    try:
        for e in list_entries(sb):
            if e.get("event_id"):
                watched.add(e["event_id"])
    except Exception:
        pass
    return clicked, watched


def pull_due(event_id, mins_to_start, age_min, clicked, watched,
             pregame_min=75, every_min=240, closing_window_min=90, news=None):
    """Whether a props board is due. Watchlisted: 30m cadence. Clicked-only:
    only inside the closing window (<=90m to start, board >=25m old). news:
    {event id: minutes since injury news broke} from news_repull; a board
    pulled before the news is due right away."""
    if age_min is None:
        return mins_to_start <= 12 * 60
    if news:
        import news_repull
        if news_repull.due(event_id, age_min, mins_to_start, news):
            return True
    if mins_to_start <= pregame_min and age_min >= 30:
        return True
    if age_min >= every_min:
        return True
    if event_id in watched and age_min >= 30 and mins_to_start <= 12 * 60:
        return True
    if event_id in clicked and 0 < mins_to_start <= closing_window_min and age_min >= 25:
        return True
    return False


def track_game(sb, sport, game, opening_at=None):
    """Record that Justin opened this game. The first board pull already saved
    opening snapshots via core.line_moves; opening_at marks when that first
    look happened. Upsert keeps the earliest opening time."""
    now = datetime.now(timezone.utc).isoformat()
    sb("POST", "props_tracked_games", params={"on_conflict": "event_id"},
       prefer="resolution=ignore-duplicates,return=minimal",
       json=[{"event_id": game["id"], "sport": sport,
              "game": f"{game.get('away_team', '')} @ {game.get('home_team', '')}",
              "commence_time": game.get("commence_time"),
              "clicked_at": now, "opening_captured_at": opening_at or now}])


def mark_closing(sb, event_id, when=None):
    sb("PATCH", "props_tracked_games", params={"event_id": f"eq.{event_id}"},
       prefer="return=minimal",
       json={"closing_captured_at":
             (when or datetime.now(timezone.utc)).isoformat()})


def _canon_pct(row):
    """Shipped hit chance % for alert text (pricing.canonical_prob)."""
    from pricing import canonical_prob
    p = canonical_prob(row or {})
    return "?" if p is None else f"{p * 100:.0f}"


def hit_line(entry, row):
    """One plain-English line for a watchlist hit (digest or single push)."""
    price = current_price(entry, row)
    price_s = f"{price:g}¢" if entry.get("target_type") == "cents" else \
        (row.get("best odds") or f"{price:+.0f}")
    return (f"⭐ Watchlist hit: {label(entry)} — now {price_s} at "
            f"{row.get('book', '')} · {_canon_pct(row)}% to hit\n"
            f"   {row.get('game', entry.get('game', ''))} · {row.get('time', '')}")


def pending_hits(sb, rows, now=None):
    """[(entry, row)] watchlist hits ready to alert, without sending.

    Lets the scheduled pull fold hits into one digest push and only
    stamp last_alert_at once that push actually went out. Never raises
    — a missing table (SQL not run yet) just means no watchlist yet."""
    try:
        entries = list_entries(sb)
    except Exception:
        return []
    return find_alerts(entries, rows, now=now)


def mark_hits(sb, hits, now=None):
    """Stamp last_alert_at/price for hits whose push went out."""
    for entry, row in hits or []:
        try:
            mark_alerted(sb, entry, row, now=now)
        except Exception:
            pass


def check_and_alert(sb, rows, notify, app_url="", now=None):
    """Scheduled-pull hook: alert (ntfy via core.notify) on watchlist hits.
    Returns the number of alerts sent. Never raises — a missing table (SQL
    not run yet) just means no watchlist yet."""
    sent = 0
    for entry, row in pending_hits(sb, rows, now=now):
        ok = notify(f"⭐ Watchlist hit: {label(entry)}",
                    hit_line(entry, row).split(" — ", 1)[-1],
                    tags="star", click=app_url)
        if ok:
            sent += 1
            mark_hits(sb, [(entry, row)], now=now)
    return sent
