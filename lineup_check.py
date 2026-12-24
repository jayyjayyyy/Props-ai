"""Live lineup check for Explore and Player Research.

Busts cached injuries, posted lineups, starting goalies, and sim reports,
pulls the current report, and reprices the props on those games with the
simulator's injury and lineup rules. Streamlit-free: the app paints the
result and keeps the new rows in session state, so a cached board is never
written.
"""
import copy
import hashlib
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

BUTTON_LABEL = "Check Team Lineup"
EXPLORE_KEY = "pm_check_lineup"
RESEARCH_KEY = "pm_check_lineup_research"
MAX_GAMES = 12
DEFAULT_RUNS = 2000

SIT = {"out", "ir", "scratched", "suspended", "doubtful"}
_TIME = {"NBA": "min", "NHL": "toi"}


def button_key(scope):
    return RESEARCH_KEY if scope == "research" else EXPLORE_KEY


def failed_result(notice):
    return {
        "ok": False, "demo": False, "notice": notice, "games": [],
        "overlay": {}, "states": {}, "refreshed_at": None, "refreshed_label": "",
    }


def format_refreshed(when=None):
    """Clock time in Eastern, which is the slate clock the rest of the app uses."""
    when = when or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    et = when.astimezone(ET)
    clock = et.strftime("%I:%M %p").lstrip("0")
    return f"{et.strftime('%a')} {clock} ET"


def overlay_rows(rows, overlay):
    """Swap in refreshed copies. Rows with no overlay entry are the same objects."""
    if not isinstance(overlay, dict) or not overlay:
        return list(rows or [])
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            out.append(row)
            continue
        hit = overlay.get(_row_id(row))
        out.append(hit if isinstance(hit, dict) else row)
    return out


def _row_id(row):
    try:
        import ui_propsmadness as pm
        return pm.row_id(row)
    except Exception:
        parts = []
        for key in ("sport", "event_id", "selection", "market", "side", "point"):
            parts.append("" if row.get(key) is None else str(row.get(key)))
        return "|".join(parts)


def _pkey(name):
    try:
        from names import player_key
        return player_key(name)
    except Exception:
        return " ".join(str(name or "").lower().split())


def _same_team(a, b):
    """Match team names without treating shared one-word nicknames as identity.

    Full names and multi-word aliases are safe matches. A one-word alias is
    accepted only when one input is itself that exact nickname; two full team
    names such as Boston Red Sox and Chicago White Sox must never collide.
    """
    aa = " ".join(str(a or "").strip().lower().replace(".", "").split())
    bb = " ".join(str(b or "").strip().lower().replace(".", "").split())
    if not aa or not bb:
        return False
    if aa == bb:
        return True
    try:
        from names import team_match_keys
        a_keys = set(team_match_keys(aa))
        b_keys = set(team_match_keys(bb))
        if any(" " in key for key in a_keys & b_keys):
            return True
        # A bare nickname can match its full team name, but two full names
        # sharing that nickname are deliberately not considered equivalent.
        if len(aa.split()) == 1 and aa in b_keys:
            return True
        if len(bb.split()) == 1 and bb in a_keys:
            return True
        # Same nickname and one city written as the other's initials:
        # "NY Knicks" / "New York Knicks", "OKC Thunder", "GS Warriors".
        wa, wb = aa.split(), bb.split()
        if len(wa) >= 2 and len(wb) >= 2 and wa[-1] == wb[-1]:
            ca, cb = wa[:-1], wb[:-1]
            ini = lambda ws: "".join(w[0] for w in ws)
            extra = {"oklahoma city": {"okc"}, "golden state": {"gsw"}, "new orleans": {"nola"}}
            short = lambda x, full: x == ini(full) or x in extra.get(" ".join(full), ())
            if (len(ca) == 1 and short(ca[0], cb)) or (len(cb) == 1 and short(cb[0], ca)):
                return True
        return False
    except Exception:
        return False
def _side_name(value):
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _sides(row):
    home = _side_name(row.get("home_team"))
    away = _side_name(row.get("away_team"))
    if not home:
        home = _side_name(row.get("home"))
    if not away:
        away = _side_name(row.get("away"))
    game = str(row.get("game") or "")
    if " @ " in game:
        left, right = [part.strip() for part in game.split(" @ ", 1)]
        away = away or left
        home = home or right
    return home, away


def _row_start(row, now):
    for key in ("commence_time", "start", "commence"):
        val = row.get(key)
        if isinstance(val, datetime):
            return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        if isinstance(val, str) and val.strip():
            try:
                parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return now


def _espn_id(row):
    ctx = row.get("ctx") if isinstance(row.get("ctx"), dict) else {}
    eid = ctx.get("espn_id") or row.get("espn_id")
    return str(eid) if eid else ""


def matchups_from_rows(rows, limit=MAX_GAMES):
    """Unique games in the rows, most props first, capped so a click stays short."""
    buckets, counts = {}, {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sport = str(row.get("sport") or "").upper()
        home, away = _sides(row)
        if not sport or not home or not away:
            continue
        key = (sport, home, away, str(row.get("event_id") or ""))
        buckets.setdefault(key, []).append(row)
        counts[key] = counts.get(key, 0) + 1
    ranked = sorted(buckets, key=lambda k: (-counts[k], k))
    return [(key, buckets[key]) for key in ranked[:limit]], max(0, len(ranked) - limit)


def status_bucket(status):
    """Injury text -> ir / suspended / doubtful / out / questionable, or None."""
    s = " ".join(str(status or "").lower().replace("-", " ").replace("_", " ").split())
    if not s:
        return None
    if "injured reserve" in s or s == "ir" or s.startswith("ir "):
        return "ir"
    if "suspen" in s:
        return "suspended"
    if "doubtful" in s:
        return "doubtful"
    if s == "out" or s.startswith("out"):
        return "out"
    if any(w in s for w in ("questionable", "day to day", "game time", "gtd")):
        return "questionable"
    return None


def _lineup_entry(name, lineup):
    if not isinstance(lineup, dict) or not name:
        return {}
    for cand in (_pkey(name), name, str(name).lower()):
        info = lineup.get(cand)
        if isinstance(info, dict):
            return info
    for key, info in lineup.items():
        if isinstance(info, dict) and _pkey(key) == _pkey(name):
            return info
        if isinstance(info, dict) and _pkey(info.get("name") or "") == _pkey(name):
            return info
    return {}


def _injury_for(name, team, injuries):
    key = _pkey(name)
    if not key:
        return None
    for item in injuries or []:
        if not isinstance(item, dict):
            continue
        if _pkey(item.get("player")) != key:
            continue
        if team and item.get("team") and not _same_team(item.get("team"), team):
            continue
        return item
    return None


def classify_player(name, team, injuries, lineup):
    """(bucket, label). A posted active lineup beats a stale injury flag."""
    entry = _lineup_entry(name, lineup)
    inj = _injury_for(name, team, injuries)
    label = str((inj or {}).get("status") or "").strip()
    scratched = bool(entry.get("did_not_play")) or entry.get("active") is False
    if scratched:
        return "scratched", label or "Scratched"
    if entry.get("active") is True:
        if entry.get("starter"):
            return "starter", "Starter"
        return "active", "Active"
    bucket = status_bucket(label)
    if bucket:
        return bucket, label or bucket.title()
    if entry.get("starter"):
        return "starter", "Starter"
    return "unknown", label


def _alert_for(bucket, label):
    if bucket == "scratched":
        return "Late scratch"
    if bucket == "ir":
        return "OUT — Injured Reserve"
    if bucket == "doubtful":
        return "OUT — Doubtful"
    if bucket == "suspended":
        return "OUT — Suspended"
    if bucket == "questionable":
        return label or "Questionable"
    if bucket == "out":
        return "OUT"
    return ""


def _lookup_team(mapping, team):
    if not isinstance(mapping, dict) or not team:
        return None
    if team in mapping:
        return mapping[team]
    for key, val in mapping.items():
        if _same_team(key, team):
            return val
    return None


def goalie_for(team, ctx):
    """Confirmed or probable starter named for this team, if the report has one."""
    ctx = ctx if isinstance(ctx, dict) else {}
    probs = ctx.get("probables") if isinstance(ctx.get("probables"), dict) else {}
    status = ctx.get("probable_status") if isinstance(ctx.get("probable_status"), dict) else {}
    ids = ctx.get("probable_ids") if isinstance(ctx.get("probable_ids"), dict) else {}
    name = _lookup_team(probs, team)
    if isinstance(name, dict):
        name = name.get("name") or name.get("n") or ""
    named = _lookup_team(ids, team)
    if isinstance(named, dict) and not name:
        name = named.get("name") or ""
    st = _lookup_team(status, team) or ""
    if not isinstance(st, str):
        st = str(st or "")
    name = str(name or "").strip()
    if not name and not st:
        return None
    return {"name": name, "status": st.lower()}


def teams_from_summary(summary):
    """{team name: {player_key: lineup entry with a display name}} from an ESPN summary."""
    out = {}
    box = summary.get("boxscore") if isinstance(summary, dict) else None
    blocks = box.get("players") if isinstance(box, dict) else None
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        team = block.get("team") if isinstance(block.get("team"), dict) else {}
        tname = str(team.get("displayName") or "").strip()
        if not tname:
            continue
        bucket = out.setdefault(tname, {})
        for grp in block.get("statistics") or []:
            if not isinstance(grp, dict):
                continue
            for ath in grp.get("athletes") or []:
                if not isinstance(ath, dict):
                    continue
                who = ath.get("athlete") if isinstance(ath.get("athlete"), dict) else {}
                nm = str(who.get("displayName") or "").strip()
                if not nm:
                    continue
                def _b(v):
                    if isinstance(v, bool):
                        return v
                    if isinstance(v, (int, float)):
                        return bool(v)
                    if isinstance(v, str):
                        low = v.strip().lower()
                        if low in ("true", "1", "yes"):
                            return True
                        if low in ("false", "0", "no"):
                            return False
                    return None
                starter, active, dnp = _b(ath.get("starter")), _b(ath.get("active")), _b(ath.get("didNotPlay"))
                if starter is None and active is None and not dnp:
                    continue
                key = _pkey(nm)
                old = bucket.get(key)
                if old:
                    starter = bool(old.get("starter") or starter)
                    active = False if False in (old.get("active"), active) else (
                        True if True in (old.get("active"), active) else None)
                    dnp = bool(old.get("did_not_play") or dnp)
                bucket[key] = {
                    "name": nm, "starter": bool(starter), "active": active,
                    "did_not_play": bool(dnp),
                }
    return out


def _join(names, limit=8):
    names = [str(n) for n in names if str(n or "").strip()]
    if not names:
        return "—"
    if len(names) <= limit:
        return ", ".join(names)
    return ", ".join(names[:limit]) + f" +{len(names) - limit}"


def _change_text(name, was, now):
    if now in SIT and was not in SIT:
        word = {"scratched": "scratched", "ir": "moved to IR", "doubtful": "is doubtful",
                "suspended": "is suspended"}.get(now, "is out")
        return f"{name} {word}"
    if was in SIT and now in ("starter", "active"):
        return f"{name} confirmed {'starting' if now == 'starter' else 'in'}"
    if now == "starter" and was not in ("starter", None):
        return f"{name} confirmed starting"
    return None


def build_game_view(sport, home, away, ctx, previous):
    """One matchup's lineup panel plus the player-state map used to spot changes."""
    ctx = ctx if isinstance(ctx, dict) else {}
    lineup = ctx.get("lineup") if isinstance(ctx.get("lineup"), dict) else {}
    teams_line = ctx.get("lineup_teams") if isinstance(ctx.get("lineup_teams"), dict) else {}
    injuries = [i for i in (ctx.get("injuries") or []) if isinstance(i, dict)]
    states, changes, names = {}, [], {}
    teams = []
    for name in (away, home):
        grouped = teams_line.get(name)
        if not isinstance(grouped, dict):
            grouped = {}
            for key, info in teams_line.items():
                if _same_team(key, name) and isinstance(info, dict):
                    grouped = info
                    break
        seen = set()
        starters, active, outs, questionable = [], [], [], []

        def _take(who, bucket, label):
            key = _pkey(who)
            if not key or key in seen:
                return
            seen.add(key)
            states[key] = bucket
            names[key] = who
            if bucket == "starter":
                starters.append(who)
            elif bucket == "active":
                active.append(who)
            elif bucket == "questionable":
                questionable.append({"name": who, "status": label or "Questionable"})
            elif bucket in SIT:
                outs.append({"name": who, "status": label or bucket.title()})

        for info in grouped.values():
            if not isinstance(info, dict):
                continue
            who = info.get("name") or ""
            bucket, label = classify_player(who, name, injuries, lineup)
            _take(who, bucket, label)
        for inj in injuries:
            if not _same_team(inj.get("team"), name):
                continue
            who = inj.get("player") or ""
            bucket, label = classify_player(who, name, injuries, lineup)
            if bucket in SIT or bucket == "questionable":
                _take(who, bucket, label)
        goalie = goalie_for(name, ctx)
        if goalie and goalie.get("name"):
            states[f"goalie:{_pkey(name)}"] = f"{goalie['name']}|{goalie.get('status') or ''}"
        teams.append({
            "name": name, "starters": starters, "active": active,
            "out": outs, "questionable": questionable, "goalie": goalie,
        })
    placed = set(states)
    unplaced = []
    for key, info in lineup.items():
        if not isinstance(info, dict) or key in placed:
            continue
        who = info.get("name") or key
        bucket, label = classify_player(who, "", injuries, lineup)
        if _pkey(who) in placed:
            continue
        states[_pkey(who)] = bucket
        names[_pkey(who)] = who
        unplaced.append({"name": who, "bucket": bucket, "status": label})
    prev = previous if isinstance(previous, dict) else {}
    for key, now in states.items():
        if key.startswith("goalie:"):
            was = prev.get(key) or ""
            gname, _, gst = str(now).partition("|")
            if gst == "confirmed" and not str(was).endswith("|confirmed"):
                if was:
                    changes.append(f"{gname} confirmed in goal")
            continue
        was = prev.get(key)
        if was is None:
            continue
        who = names.get(key) or key
        text = _change_text(who, was, now)
        if text:
            changes.append(text)
    return {
        "sport": sport, "home": home, "away": away,
        "label": f"{away} @ {home}",
        "teams": teams, "changes": changes[:8],
        "posted": bool(lineup), "unplaced": unplaced,
    }, states


def merge_ctx(old, new):
    """Copy both sides. Empty new values do not wipe a previous lineup on a failed read."""
    out = copy.deepcopy(old) if isinstance(old, dict) else {}
    for key, val in (new or {}).items():
        if val is None:
            continue
        if val == {} or val == []:
            continue
        out[key] = copy.deepcopy(val)
    return out


def _row_team(row, ctx):
    """The row's team as a full name, for matching the injury report.

    Saved boards keep ESPN's abbreviation ("PHI") and the report says
    "Philadelphia Eagles". An abbreviation that can't be resolved returns "",
    which matches on the player's name alone: the report only holds this
    game's two teams.
    """
    team = _side_name(row.get("team"))
    home, away = _sides(row)
    if not team or not home or not away:
        return team
    for full in (home, away):
        if _same_team(full, team):
            return full
    abbrs = ctx.get("abbr") if isinstance(ctx, dict) and isinstance(ctx.get("abbr"), dict) else {}
    for nick, short in abbrs.items():
        if str(short or "").strip().upper() == team.upper():
            for full in (home, away):
                if _same_team(full, nick):
                    return full
    return ""


def stamp_rows(rows, ctx, *, runs=0):
    """Copy rows, attach the fresh context, and sit anyone who is out. Does not mutate inputs."""
    ctx = ctx if isinstance(ctx, dict) else {}
    lineup = ctx.get("lineup") if isinstance(ctx.get("lineup"), dict) else {}
    injuries = ctx.get("injuries") or []
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        copied = copy.deepcopy(row)
        fresh = merge_ctx(copied.get("ctx"), ctx)
        # A fetch that ran replaces the lineup even when nothing is posted yet,
        # so a stale starter flag cannot survive the click. A missing id leaves it.
        for key in ("lineup", "lineup_teams", "injuries", "probables",
                    "probable_status", "probable_ids", "espn_id", "feeds_at"):
            if key in ctx:
                fresh[key] = copy.deepcopy(ctx.get(key))
        copied["ctx"] = fresh
        copied["lineup_posted"] = bool(lineup)
        team = _row_team(copied, fresh)
        name = copied.get("selection") or copied.get("player/team") or ""
        bucket, label = classify_player(name, team, injuries, lineup)
        alert = _alert_for(bucket, label)
        gates = dict(copied.get("gates") or {})
        if bucket in SIT:
            copied["exp_min"] = 0
            copied["late_scratch"] = bucket == "scratched"
            if bucket == "scratched":
                copied["did_not_play"] = True
            if alert:
                copied["alerts"] = alert
            detail = "Inactive in confirmed lineup" if bucket == "scratched" else (label or "Out")
            gates["Lineup"] = ("fail", detail)
            # A player who doesn't play voids the bet either way. An Over at 0%
            # sinks it, which is safe; an Under at 100% read as a sure win and
            # topped the edge sorts, so it gets no chance at all.
            side = str(copied.get("side") or "Over")
            over = side in ("Over", "Yes")
            copied["sim"] = {
                "prob": 0.0 if over else None, "median": 0.0, "void": True,
                "runs": int(runs or 0), "src": "lineup check", "sat": True,
            }
            copied["rsim"] = dict(copied["sim"])
        elif bucket == "questionable":
            if alert:
                copied["alerts"] = alert
            gates["Lineup"] = ("pending", label or "Questionable")
        elif bucket in ("starter", "active"):
            if status_bucket(copied.get("alerts")) or "scratch" in str(copied.get("alerts") or "").lower():
                copied["alerts"] = ""
            copied["late_scratch"] = False
            gates["Lineup"] = ("pass", "Confirmed starter" if bucket == "starter" else "Confirmed active")
        if gates:
            copied["gates"] = gates
        out.append(copied)
    return out


def _cache_file(url):
    try:
        from bsim.data import CACHE
    except Exception:
        return ""
    return os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest())


def bust_live(sports, espn_ids=None, session=None, row_ids=None):
    """Drop lineup, injury, starter, and sim-report caches for these sports.

    Odds quotes and saved board rows are left alone. Returns the cache files removed.
    """
    sports = {str(s or "").upper() for s in (sports or []) if s}
    ids = {str(i) for i in (espn_ids or []) if i}
    removed = []
    if not sports:
        return removed
    try:
        import core
        paths = set()
        for sport in sports:
            spec = core.SPORTS.get(sport)
            if spec and len(spec) > 1:
                paths.add(spec[1])
        if paths and hasattr(core, "_injuries_raw"):
            core._injuries_raw.clear_matching(
                lambda key: bool(key and key[0] and key[0][0] in paths))
            if hasattr(core, "_roster_injuries"):
                core._roster_injuries.clear_matching(
                    lambda key: bool(key and key[0] and key[0][0] in paths))
        if paths and hasattr(core, "summary_context"):
            def _sum(key):
                try:
                    path, eid = key[0][0], str(key[0][1])
                except Exception:
                    return False
                if path not in paths:
                    return False
                return (not ids) or eid in ids
            if ids:
                core.summary_context.clear_matching(_sum)
        if paths and hasattr(core, "get"):
            def _get(key):
                try:
                    url = str(key[0][0])
                except Exception:
                    return False
                if not any(p in url for p in paths):
                    return False
                if "/injuries" in url or "/scoreboard" in url or url.endswith("/roster"):
                    return True
                if "/summary" in url:
                    if not ids:
                        return False
                    kw = dict(key[1]) if len(key) > 1 else {}
                    return str(kw.get("event") or "") in ids
                return False
            core.get.clear_matching(_get)
        for memo_name in ("_ESPN_DAY_MEMO", "_ESPN_DAY_MISS"):
            memo = getattr(core, memo_name, None)
            if not isinstance(memo, dict):
                continue
            for key in list(memo):
                if isinstance(key, tuple) and key and key[0] in paths:
                    memo.pop(key, None)
    except Exception:
        pass
    try:
        from bsim import data
        for sport in sports:
            data._MEM.pop(sport, None)
        from bsim.data import ESPN_INJ, ESPN_PATH
        today = datetime.now(ET).date()
        urls = []
        for sport in sports:
            path = ESPN_PATH.get(sport)
            if not path:
                continue
            urls.append(ESPN_INJ.format(path=path))
            if sport == "NHL":
                for i in range(2):
                    day = (today + timedelta(days=i)).strftime("%Y%m%d")
                    urls.append("https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates=" + day)
        for url in urls:
            path = _cache_file(url)
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                    removed.append(path)
                except OSError:
                    pass
    except Exception:
        pass
    if isinstance(session, dict) or _session_like(session):
        for sport in sports:
            try:
                session.pop(f"memo_rep_{sport}", None)
                session.pop(f"memo_tl_{sport}", None)
            except Exception:
                pass
        _drop_sim_cache(session, row_ids)
    return removed


def _session_like(session):
    return hasattr(session, "get") and hasattr(session, "pop")


def _drop_sim_cache(session, row_ids):
    if not _session_like(session):
        return
    try:
        bag = session.get("pm_sim_cache")
    except Exception:
        return
    if not isinstance(bag, dict):
        return
    ids = {str(i) for i in (row_ids or []) if i}
    if not ids:
        return
    for key in list(bag):
        rid = str(key).split("@", 1)[0]
        if rid in ids:
            bag.pop(key, None)


def _mean(arr):
    try:
        import numpy as np
        if arr is None or len(arr) == 0:
            return None
        return float(np.mean(arr))
    except Exception:
        return None


def with_game_lines(rows, board_rows, home):
    """Rows carrying the board's total, spread and moneyline for the sim.

    Explore shows player props only, so without this a reprice never sees the
    board's own lines and leans on whatever the schedule feed lists. Inputs are
    not changed.
    """
    try:
        from bsim import engine
        lines = engine.lines_from_rows([r for r in board_rows or [] if isinstance(r, dict)
                                        and r.get("market") in ("Game Total", "Spread", "Moneyline")], home)
    except Exception:
        lines = {}
    if not lines:
        return list(rows or [])
    out = []
    for row in rows or []:
        ctx = row.get("ctx") if isinstance(row.get("ctx"), dict) else {}
        out.append({**row, "ctx": {**ctx, "sim_lines": lines}})
    return out


def _saved_weather(rows):
    """The board's saved forecast in the shape the NFL sim reads, or None."""
    for row in rows or []:
        w = (row.get("ctx") or {}).get("weather") if isinstance(row.get("ctx"), dict) else None
        if not isinstance(w, dict) or w.get("wind_mph") is None:
            continue
        try:
            rain = float(w.get("precip_in") or 0) * 25.4 * 4  # an hourly rate over a 4-hour game
            return {"wind": float(w["wind_mph"]), "gust": float(w.get("gust_mph") or w["wind_mph"]),
                    "temp": float(w["temp_f"]) if w.get("temp_f") is not None else 40.0,
                    "rain_mm": round(rain, 2), "precip": "rain" if rain >= 1.5 else "none",
                    "src": "saved forecast"}
        except (TypeError, ValueError):
            continue
    return None


def reprice(sport, rows, home, away, ctx, runs=DEFAULT_RUNS, D=None):
    """Copy the rows and price them with the posted lineup and injury rules.

    Sits out anyone ruled out. Returns (copies, win, note) and does not raise.
    """
    copies = stamp_rows(rows, ctx, runs=runs)
    note = ""
    win = None
    sport = str(sport or "").upper()
    try:
        runs = max(1, int(runs or DEFAULT_RUNS))
    except (TypeError, ValueError):
        runs = DEFAULT_RUNS
    if sport == "MLB":
        return _reprice_mlb(copies, home, away, ctx, runs)
    if sport not in ("NBA", "NHL", "NFL"):
        return copies, None, "Lineup flags updated. This league has no full-roster sim."
    try:
        from bsim import data, dfs, engine
        from bsim.common import median, norm, over_prob
        if D is None:
            D = data.load(sport, fresh=True)
        g = engine.game_for(D, sport, home, away)
        if not g:
            return copies, None, "No matching game in the sim. Lineup flags are updated."
        line_out, starters, benched = engine.lineup_roles(D, g, ctx)
        goalie = None
        if sport == "NHL":
            from bsim import nhl
            goalie = nhl.starters_from_context(D, g, ctx, home, away) or g.get("goalie_ids")
        L = engine.lines_from_rows(copies, home)
        if not L:
            L = dict(next(((r.get("ctx") or {}).get("sim_lines") for r in copies
                           if (r.get("ctx") or {}).get("sim_lines")), None) or {})
        extra = {}
        if sport == "NFL":
            wx = data.nfl_weather(g)
            # No "src" means the forecast didn't load and a mild day was assumed.
            if isinstance(wx, dict) and not wx.get("src"):
                wx = _saved_weather(copies) or wx
            if wx is not None:
                extra["weather"] = wx
        try:
            # The board is priced with the saved calibration, so this has to be too.
            import core
            import sim_cal
            sim_cal.load_from_setting(core.setting)
        except Exception:
            pass
        R = engine.run(sport, D, g, L, n=runs, out=line_out, goalie=goalie,
                       starters=starters, benched=benched, **extra)
        ph = R.get("ph")
        pa = R.get("pa")
        if ph is not None and pa is not None:
            win = {"home_name": home, "away_name": away,
                   "home": round(float(ph) * 100, 1), "away": round(float(pa) * 100, 1)}
        by = {}
        for side in R.get("sides") or []:
            act = side.get("act") if "act" in side else (side.get("c") or {}).get("active") or []
            stats = side.get("stats") or []
            mexp = side.get("mExp")
            for j, player in enumerate(act):
                mins = None
                if mexp is not None and j < len(mexp):
                    mins = float(mexp[j])
                by[norm(player.get("n"))] = (stats[j] if j < len(stats) else None, mins)
            gk = side.get("goalie") if isinstance(side.get("goalie"), dict) else None
            if gk and side.get("gStats"):
                by[norm(gk.get("n"))] = (side.get("gStats"), None)
        keys = dfs.MARKET_KEY.get(sport) or {}
        time_key = _TIME.get(sport)
        for row in copies:
            sim = row.get("sim") if isinstance(row.get("sim"), dict) else {}
            if sim.get("sat"):
                continue
            stat_key = keys.get(row.get("market"))
            found = by.get(norm(row.get("selection")))
            if not found:
                continue
            arr_src, mins = found
            if mins is not None and time_key:
                row["exp_min"] = round(mins, 1)
            arr = dfs.arr_for(arr_src, stat_key) if stat_key and arr_src is not None else None
            if arr is None or not len(arr):
                continue
            line = row.get("point")
            if line is None:
                if row.get("side") not in ("Yes", "No"):
                    continue
                line = 0.5
            raw_over = over_prob(arr, float(line))
            p_over = dfs.calibrate(raw_over, stat_key)
            over_side = row.get("side") in ("Over", "Yes")
            p = p_over if over_side else 1 - p_over
            try:
                import numpy as np
                p10 = float(np.percentile(arr, 10))
                p90 = float(np.percentile(arr, 90))
            except Exception:
                p10 = p90 = None
            priced = {
                "prob": round(p * 100, 1), "median": round(median(arr), 1),
                "runs": int(len(arr)), "src": "lineup check",
                "raw_prob": round((raw_over if over_side else 1 - raw_over) * 100, 2),
            }
            if p10 is not None:
                priced["p10"], priced["p90"] = round(p10, 1), round(p90, 1)
            if mins is not None:
                priced["minutes"] = round(mins, 1)
            row["sim"] = priced
            row["rsim"] = dict(priced)
        return copies, win, note
    except Exception as exc:
        try:
            import core
            core.log_fail("lineup_check.reprice", exc)
        except Exception:
            pass
        return copies, win, "The sim didn't reprice this game. Lineup flags are updated."


def _reprice_mlb(copies, home, away, ctx, runs):
    try:
        from bsim import mlb_props
        n = mlb_props.prop_checks(copies, ctx or {}, home, away, n=runs)
        if not n:
            return copies, None, "MLB sim needs a posted lineup. Flags are updated."
        for row in copies:
            rsim = row.get("rsim") if isinstance(row.get("rsim"), dict) else None
            if rsim and not (isinstance(row.get("sim"), dict) and row["sim"].get("sat")):
                row["sim"] = dict(rsim)
        return copies, None, "MLB plate-appearance sim used the posted lineup."
    except Exception as exc:
        try:
            import core
            core.log_fail("lineup_check.mlb", exc)
        except Exception:
            pass
        return copies, None, "MLB sim didn't reprice. Lineup flags are updated."


def _default_injuries(sport, teams):
    import core
    spec = core.SPORTS.get(sport)
    if not spec:
        return []
    try:
        data = core._injuries_raw(spec[1])
    except Exception as exc:
        core.log_fail("lineup_check.injuries", exc)
        return None
    if not isinstance(data, dict):
        return None
    return core.injuries(spec[1], teams)


def _default_summary(sport, espn_id):
    import core
    import feeds
    if not espn_id:
        return {"lineup": {}, "teams": {}, "missing_id": True}
    spec = core.SPORTS.get(sport)
    if not spec:
        return None
    try:
        data, _ = core.get(f"{core.ESPN}/{spec[1]}/summary", event=str(espn_id))
    except Exception as exc:
        core.log_fail("lineup_check.summary", exc)
        return None
    if not isinstance(data, dict):
        return None
    return {"lineup": feeds.parse_lineup_summary(data), "teams": teams_from_summary(data)}


def _default_event(sport, home, away, start):
    import core
    import feeds
    from names import team_name_key
    spec = core.SPORTS.get(sport)
    if not spec:
        return {"probables": {}, "probable_status": {}, "probable_ids": {}, "espn_id": ""}
    before = core._ESPN_FAILS[0]
    try:
        event, comp = core.espn_match(spec[1], start, home, away)
    except Exception as exc:
        core.log_fail("lineup_check.event", exc)
        return None
    if event is None and core._ESPN_FAILS[0] > before:
        return None
    parsed = feeds.parse_probables(comp) if isinstance(comp, dict) else {}
    probs, status, ids = {}, {}, {}
    for disp, info in (parsed or {}).items():
        if not isinstance(info, dict):
            continue
        probs[disp] = info.get("name") or ""
        tk = team_name_key(disp)
        status[tk] = info.get("status") or ""
        ids[tk] = {"id": info.get("id") or "", "name": info.get("name") or ""}
    return {
        "probables": probs, "probable_status": status, "probable_ids": ids,
        "espn_id": str((event or {}).get("id") or ""),
    }


def check_lineup(rows, *, demo=False, previous=None, session=None,
                 fetch_injuries=None, fetch_summary=None, fetch_event=None,
                 project=None, runs=DEFAULT_RUNS, now=None, bust=True):
    """Refresh the games in ``rows``.

    ``demo`` skips the network. A fetcher that returns None, or raises, becomes
    a notice instead of an exception. ``project`` defaults to :func:`reprice`;
    pass False to stamp lineup flags without running the sim.
    """
    now = now or datetime.now(timezone.utc)
    if demo:
        return {
            "ok": False, "demo": True,
            "notice": "Sample slate — team lineups stay on the card. A live board refreshes from ESPN.",
            "games": [], "overlay": {}, "states": {},
            "refreshed_at": None, "refreshed_label": "",
        }
    groups, extra = matchups_from_rows(rows)
    if not groups:
        return failed_result("No games in this view to check.")
    fetch_injuries = fetch_injuries or _default_injuries
    fetch_summary = fetch_summary or _default_summary
    fetch_event = fetch_event or _default_event
    sports = sorted({key[0] for key, _ in groups})
    known_ids = []
    row_ids = []
    for _, group in groups:
        for row in group:
            eid = _espn_id(row)
            if eid:
                known_ids.append(eid)
            row_ids.append(_row_id(row))
    if bust:
        try:
            bust_live(sports, known_ids, session=session, row_ids=row_ids)
        except Exception as exc:
            try:
                import core
                core.log_fail("lineup_check.bust", exc)
            except Exception:
                pass
    games, overlay, states = [], {}, {}
    notices = []
    any_ok = False
    prev_all = previous if isinstance(previous, dict) else {}
    for (sport, home, away, event_id), group in groups:
        try:
            built = _one_game(
                sport, home, away, event_id, group, prev_all.get(event_id) or prev_all.get(_state_key(sport, home, away, event_id)),
                fetch_injuries, fetch_summary, fetch_event, project, runs, now, bust, session)
        except Exception as exc:
            try:
                import core
                core.log_fail("lineup_check.game", exc)
            except Exception:
                pass
            notices.append(f"Couldn't refresh {away} @ {home}.")
            continue
        if built.get("notice"):
            notices.append(built["notice"])
        if built.get("ok"):
            any_ok = True
        if built.get("game"):
            games.append(built["game"])
        overlay.update(built.get("overlay") or {})
        if built.get("states") is not None:
            states[_state_key(sport, home, away, event_id)] = built["states"]
    if extra:
        notices.append(f"Checked {len(groups)} games. {extra} more are outside this refresh.")
    if not any_ok and not games:
        notice = " ".join(notices) or "Couldn't refresh lineups. The board is unchanged."
        return failed_result(notice)
    label = format_refreshed(now)
    notice = " ".join(notices)
    return {
        "ok": any_ok, "demo": False, "notice": notice, "games": games,
        "overlay": overlay, "states": states,
        "refreshed_at": now.astimezone(timezone.utc).isoformat(),
        "refreshed_label": label,
    }


def _state_key(sport, home, away, event_id):
    return event_id or f"{sport}|{away}|{home}"


def _one_game(sport, home, away, event_id, group, previous,
              fetch_injuries, fetch_summary, fetch_event, project, runs, now, bust, session):
    start = _row_start(group[0], now)
    espn_id = ""
    for row in group:
        espn_id = espn_id or _espn_id(row)
    event = _call(fetch_event, sport, home, away, start)
    if event is None:
        return {"ok": False, "notice": f"Couldn't reach the scoreboard for {away} @ {home}."}
    event = event if isinstance(event, dict) else {}
    espn_id = espn_id or str(event.get("espn_id") or "")
    if bust and espn_id and espn_id not in {_espn_id(r) for r in group}:
        try:
            bust_live([sport], [espn_id], session=session, row_ids=[_row_id(r) for r in group])
        except Exception:
            pass
    injuries = _call(fetch_injuries, sport, (home, away))
    if injuries is None:
        return {"ok": False, "notice": f"Couldn't refresh the injury report for {away} @ {home}."}
    summary = _call(fetch_summary, sport, espn_id) if espn_id else {"lineup": {}, "teams": {}, "missing_id": True}
    if summary is None:
        return {"ok": False, "notice": f"Couldn't refresh the lineup for {away} @ {home}."}
    summary = summary if isinstance(summary, dict) else {}
    ctx = {
        "injuries": injuries or [],
        "probables": event.get("probables") or {},
        "probable_status": event.get("probable_status") or {},
        "probable_ids": event.get("probable_ids") or {},
        "feeds_at": now.astimezone(timezone.utc).isoformat(),
    }
    if espn_id:
        ctx["espn_id"] = espn_id
    # missing_id means we never asked ESPN, so a lineup already on the row stays.
    if not summary.get("missing_id"):
        ctx["lineup"] = summary.get("lineup") or {}
        ctx["lineup_teams"] = summary.get("teams") or {}
    view, states = build_game_view(sport, home, away, ctx, previous if isinstance(previous, dict) else {})
    if project is False:
        copies, win, note = stamp_rows(group, ctx, runs=runs), None, ""
    elif project is None:
        copies, win, note = reprice(sport, group, home, away, ctx, runs=runs)
    else:
        try:
            copies, win, note = project(sport, group, home, away, ctx)
        except Exception as exc:
            try:
                import core
                core.log_fail("lineup_check.project", exc)
            except Exception:
                pass
            copies, win, note = stamp_rows(group, ctx, runs=runs), None, "The sim didn't reprice this game."
    if win:
        view["win"] = win
    if note:
        view["note"] = note
    view["event_id"] = event_id
    overlay = {}
    for row in copies or []:
        if isinstance(row, dict):
            overlay[_row_id(row)] = row
    if _session_like(session):
        _drop_sim_cache(session, list(overlay))
    posted = bool(ctx.get("lineup"))
    goalies = [t.get("goalie") for t in view["teams"] if isinstance(t.get("goalie"), dict) and t["goalie"].get("name")]
    quiet = ""
    # NBA and NFL post a five-man or offense sheet near tip. NHL's check is the goalie.
    if sport in ("NBA", "NFL") and not posted and not injuries and not goalies:
        quiet = f"No lineup or injury report posted yet for {away} @ {home}."
    elif sport in ("NBA", "NFL") and not posted:
        quiet = f"Lineup not posted yet for {away} @ {home}. Injury status is updated."
    elif sport == "NHL" and not goalies and not injuries:
        quiet = f"No starting goalie or injury report posted yet for {away} @ {home}."
    return {"ok": True, "game": view, "overlay": overlay, "states": states, "notice": quiet}


def _call(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        try:
            import core
            core.log_fail("lineup_check.fetch", exc)
        except Exception:
            pass
        return None
