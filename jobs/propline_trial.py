"""PropLine trial job (.github/workflows/propline-trial.yml; see propline.py).

Started by the live monitor when a game is within 45 minutes. Asks PropLine for each sport with a
game that close every 2 minutes for about 8 minutes: one request per sport per poll, however many
games are on. Needs PROPLINE_API_KEY; without it this exits. Paper only.
"""
import os
os.environ.setdefault("PROPS_JOB", "1")
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import requests  # noqa: E402

import core  # noqa: E402
import price_first  # noqa: E402
import pricing  # noqa: E402
import propline  # noqa: E402
import signals  # noqa: E402

URL = "https://api.prop-line.com/v1/sports/{}/odds"
POLLS, EVERY_S = 4, 120


class Stop(Exception):
    """Asking again this run would be pointless (bad key, or over the limit)."""


def fetch(sport, markets, key, get=requests.get):
    params = {"markets": ",".join(markets), "bookmakers": ",".join(propline.ASK_FOR),
              "includePregameOnly": "true", "includeLinks": "true", "max_age": "900"}
    # The key goes in a header, so it can never end up in a logged address.
    r = get(URL.format(propline.SPORTS[sport]), params=params, headers={"X-API-Key": key}, timeout=40)
    if r.status_code in (401, 403, 429):
        raise Stop(f"PropLine answered {r.status_code}")
    if r.status_code != 200:
        raise RuntimeError(f"PropLine answered {r.status_code}")
    missing = r.headers.get("X-PropLine-Missing-Markets")
    if missing:
        print(f"{sport}: PropLine has no {missing[:200]}")
    data = r.json()
    return data if isinstance(data, list) else (data or {}).get("data") or []


def close_games(events, now):
    out = []
    for e in events:
        t = pricing.instant(e.get("commence_time"))
        if t is not None and now < t <= now + timedelta(minutes=price_first.ALERT_MIN):
            out.append(e)
    return out


def poll(sport, close, state, now, key, get=requests.get):
    """One request; records what qualifies. Returns new finds."""
    markets = core.PROP_MARKETS[sport][:core.DEFAULT_PROPS[sport]]
    state["used"]["n"] += 1
    data = fetch(sport, markets, key, get)
    boards, books = {}, {}
    for ev in propline._dicts(data):
        g = propline.match(ev, close)
        if g is None:
            continue
        shaped = propline.to_odds_api(ev, g["id"])
        shaped["commence_time"] = g["commence_time"]
        for b in shaped["bookmakers"]:
            books[b["key"]] = books.get(b["key"], 0) + 1
        rows, _ = core.analyze(shaped, sport, 30)
        boards[g["id"]] = {"game": g, "rows": rows, "pulled": now.isoformat()}
    state["polls"] += 1
    if books:
        state["books"][sport] = books
    found = price_first.tonight(boards, core.BOOK_WEIGHT, signals.stale_flag, now)
    new = propline.record(state, found, sport, now)
    print(f"{sport}: {len(boards)} of {len(close)} games matched, {len(books)} books, "
          f"{len(found)} lines qualify, {new} new")
    return new


def compare(sport, close, state, now):
    """Which finds do the main feed's saved boards show too?"""
    boards = core.load_boards(sport, [g["id"] for g in close])
    propline.mark_ours(state, price_first.tonight(boards, core.BOOK_WEIGHT, signals.stale_flag, now), now)


def settle(state, now):
    due = propline.to_grade(state, now)
    ids = sorted({f["e"] for f in due.values()})
    rows = []
    for i in range(0, len(ids), 40):
        rows += core._paged("props_outcomes", {
            "select": "event_id,market,selection,actual", "actual": "not.is.null",
            "event_id": "in.(" + ",".join(core._pgrst_quote(x) for x in ids[i:i + 40]) + ")",
            "order": "pick_key.asc"}, strict=True)
    return propline.grade(state, rows, now)


def load_state(now):
    """The saved record. Raises on a failed read: carrying on empty would save over every find."""
    got = core.sb("GET", "props_settings", params={"select": "value", "key": f"eq.{propline.STATE_KEY}"})
    if not isinstance(got, list):
        raise RuntimeError("the saved trial couldn't be read")
    return propline.clean_state(got[0].get("value") if got else None, now)


def main(get=requests.get, sleep=time.sleep, clock=lambda: datetime.now(timezone.utc)):
    key = (os.environ.get("PROPLINE_API_KEY") or "").strip()
    if not key or not core.SB_ON:
        print("PropLine trial is off: PROPLINE_API_KEY isn't set." if not key else "Supabase isn't set up.")
        return None
    now = clock()
    state = load_state(now)
    try:
        print("settled:", settle(state, now))
    except Exception as e:
        print("settling failed:", core.redact(e))
    if propline.over(state, now):
        core.save_setting(propline.STATE_KEY, state)
        print(f"The {propline.TRIAL_DAYS}-day trial is over; no more polls.")
        return state
    events, stop = {}, False
    for sport in propline.SPORTS:
        try:
            events[sport] = core.list_events(sport)
        except Exception as e:
            print(f"{sport}: game list failed:", core.redact(e))
    for i in range(POLLS):
        now = clock()
        near = {s: g for s, ev in events.items() if (g := close_games(ev, now))}
        if not near:
            break
        for sport, close in near.items():
            if state["used"]["n"] >= propline.DAY_CAP:
                print("daily request cap reached")
                stop = True
                break
            state["since"] = state["since"] or now.isoformat()
            try:
                poll(sport, close, state, now, key, get)
            except Stop as e:
                print(e)
                stop = True
                break
            except Exception as e:
                print(f"{sport}: poll failed:", core.redact(e))
        if stop or i == POLLS - 1:
            break
        sleep(EVERY_S)
    now = clock()
    for sport, ev in events.items():
        close = close_games(ev, now)
        if close:
            try:
                compare(sport, close, state, now)
            except Exception as e:
                print(f"{sport}: board check failed:", core.redact(e))
    core.save_setting(propline.STATE_KEY, state)
    rep = propline.report(state)
    print(f"finds so far: {rep['found']}, not on the main feed: {rep['found_missed']}, "
          f"graded: {rep['all']['n']}, requests today: {state['used']['n']}")
    return state


if __name__ == "__main__":
    main()
