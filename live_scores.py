"""Live tab: scores and full player box scores from ESPN's free public feed.

Display only. Nothing here touches pricing, verdicts, grading or the Odds
API (no credits). Fetches are short-cached (12s) so the auto-refreshing tab
never hammers ESPN, and every failure returns an empty result instead of
raising, so a feed hiccup shows a message rather than crashing the page.

Parsing is pure (dict in, dict out) so it is testable offline.
"""
from datetime import datetime, timedelta

import requests

import core

ESPN = core.ESPN


def sports_day(now=None):
    """ESPN's sports day (ET) as a date: a 12:30am game is still 'tonight'."""
    now = (now or datetime.now(core.LOCAL_TZ)).astimezone(core.LOCAL_TZ)
    return (now - timedelta(days=1) if now.hour < 6 else now).date()


@core.cache(12, max_entries=24, max_bytes=6 * 1024 * 1024)
def _fetch(path, params=()):
    try:
        r = requests.get(f"{ESPN}/{path}", params=dict(params), timeout=6)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        core.log_fail("live_scores.fetch", exc, level="debug")
        return {}


def scoreboard(espn_path, day):
    """Raw scoreboard for one day (date). NFL with no date -> current week."""
    params = (("limit", 500),)
    if day is not None:
        params += (("dates", day.strftime("%Y%m%d")),)
    return _fetch(f"{espn_path}/scoreboard", params)


def summary(espn_path, event_id):
    return _fetch(f"{espn_path}/summary", (("event", str(event_id)),))


# ---------------------------------------------------------------- parsing
_ORDER = {"in": 0, "pre": 1, "post": 2}


def _logo(team):
    team = team or {}
    return team.get("logo") or ((team.get("logos") or [{}])[0] or {}).get("href") or ""


def _side(c, state):
    team = c.get("team") or {}
    recs = c.get("records") or []
    return {"abbr": (team.get("abbreviation") or "").strip(),
            "name": team.get("displayName") or team.get("shortDisplayName") or "",
            "logo": _logo(team),
            "record": (recs[0] or {}).get("summary", "") if recs else "",
            "score": "" if state == "pre" else str(c.get("score") or "0"),
            "winner": c.get("winner"),
            "lines": [str(l.get("displayValue", l.get("value", "")))
                      for l in (c.get("linescores") or []) if isinstance(l, dict)]}


def _sides(comp, state):
    cs = [c for c in (comp.get("competitors") or []) if isinstance(c, dict)]
    away = next((c for c in cs if c.get("homeAway") == "away"), None)
    home = next((c for c in cs if c.get("homeAway") == "home"), None)
    if not away or not home:
        return None, None
    return _side(away, state), _side(home, state)


def parse_games(board):
    """Scoreboard JSON -> games sorted live, upcoming, final."""
    out = []
    for e in (board or {}).get("events") or []:
        try:
            comp = (e.get("competitions") or [{}])[0]
            st = ((comp.get("status") or e.get("status") or {}).get("type") or {})
            state = (st.get("state") or "pre").lower()
            away, home = _sides(comp, state)
            if not away:
                continue
            try:
                start = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                start = None
            sit = comp.get("situation") or {}
            out.append({"id": str(e.get("id") or ""), "state": state, "start": start,
                        "short": st.get("shortDetail") or "", "detail": st.get("detail") or "",
                        "away": away, "home": home,
                        "situation": sit.get("downDistanceText") or "" if state == "in" else "",
                        "tv": ((comp.get("broadcasts") or [{}])[0].get("names") or [""])[0]
                        if comp.get("broadcasts") else ""})
        except Exception:
            continue
    far = datetime.max.replace(tzinfo=core.LOCAL_TZ)
    out.sort(key=lambda g: (_ORDER.get(g["state"], 3), g["start"] or far))
    return out


def period_labels(n, sport):
    labs = []
    for i in range(n):
        if sport == "MLB":
            labs.append(str(i + 1))
        elif sport == "NHL":
            labs.append(str(i + 1) if i < 3 else ("OT" if i == 3 else "SO"))
        elif i < 4:
            labs.append(f"Q{i + 1}")
        else:
            labs.append("OT" if n == 5 or sport not in ("NBA", "NCAAB") else f"OT{i - 3}")
    return labs


def parse_box(data):
    """Summary JSON -> {status, away, home, situation, teams:[{abbr, groups}]}.

    Each group is {title, columns, rows, totals}; rows are lists that line up
    with columns (first column is the player). Works for any ESPN sport: NBA
    has one stat group per team, NFL has passing/rushing/receiving/etc."""
    data = data or {}
    try:
        comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    except Exception:
        comp = {}
    st = ((comp.get("status") or {}).get("type") or {})
    state = (st.get("state") or "pre").lower()
    away, home = _sides(comp, state)
    teams = []
    for p in ((data.get("boxscore") or {}).get("players") or []):
        if not isinstance(p, dict):
            continue
        team = p.get("team") or {}
        groups = []
        for g in p.get("statistics") or []:
            if not isinstance(g, dict):
                continue
            labels = [str(x) for x in (g.get("labels") or [])]
            rows = []
            for a in g.get("athletes") or []:
                ath = (a or {}).get("athlete") or {}
                name = ath.get("shortName") or ath.get("displayName") or ""
                pos = ((ath.get("position") or {}).get("abbreviation") or "")
                who = f"{name} {pos}".strip()
                stats = [str(s) for s in (a.get("stats") or [])]
                if a.get("didNotPlay") or not stats:
                    rows.append([who] + [a.get("reason") or "DNP"] + [""] * max(len(labels) - 1, 0))
                else:
                    rows.append([who] + (stats + [""] * len(labels))[:len(labels)])
            name = g.get("text") or (g.get("name") or "Players").replace("_", " ").title()
            totals = [str(t) for t in (g.get("totals") or [])]
            groups.append({"title": name, "columns": ["Player"] + labels, "rows": rows,
                           "totals": (["Team"] + (totals + [""] * len(labels))[:len(labels)])
                           if any(totals) else None})
        teams.append({"abbr": team.get("abbreviation") or team.get("displayName") or "",
                      "groups": groups})
    sit = data.get("situation") or {}
    return {"state": state, "short": st.get("shortDetail") or "",
            "detail": st.get("detail") or st.get("shortDetail") or "",
            "away": away, "home": home, "teams": teams,
            "situation": sit.get("downDistanceText") or "" if state == "in" else ""}
