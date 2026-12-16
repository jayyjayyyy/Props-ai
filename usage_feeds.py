"""Free accuracy-data feeds beyond feeds.py: officials, NFL red-zone/pressure, NBA rotation.

Feasibility, checked Dec 2026:
- Officials ASSIGNMENT is genuinely free: ESPN summary gameInfo.officials,
  already fetched for lineups. Tendencies are NOT: no free historical
  assignment+tendency table was found that is reliable enough to gate on,
  so assignments are display + recorded with each pick (prob_meta) so
  tendencies can be learned from our own graded rows later.
- NFL target share / air yards were already wired (model.nfl_usage,
  nflverse weekly stats). Red-zone usage needs play-by-play: nflverse
  pbp csv.gz is ~19MB gzipped / ~100MB CSV, too heavy for the app's
  evaluate path, so jobs/pull.py aggregates it at most daily into a
  small props_settings snapshot the app only reads. True pressure rate
  (PFF-style) is paywalled; sack+QB-hit per dropback from pbp is the
  free proxy and is labeled as a proxy everywhere it shows.
- NBA minutes projections are paywalled; rotation stability is derived
  from the game logs already pulled (minutes level/volatility/trend),
  alongside the confirmed-starters check that already existed.

Everything here is context/display only: no function returns a scale or
probability, and nothing gates a verdict. Pure parsing/aggregation;
network lives in core.py (officials, via the lineup summary fetch) and
jobs/pull.py (daily pbp snapshot).
"""
import math
import statistics

from names import player_key

SETTING_KEY = "nfl_usage_snapshot_v1"
SNAPSHOT_MAX_AGE_H = 36  # older than this, context is suppressed, not shown stale


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _flag(v):
    return (_num(v) or 0) >= 1


# ---------- officials (ESPN summary gameInfo) ----------

def parse_officials(summary):
    """[{name, role}] from ESPN summary gameInfo.officials, crew order kept.
    Empty when ESPN hasn't posted the crew yet (common days before tip)."""
    out, seen = [], set()
    info = summary.get("gameInfo") if isinstance(summary, dict) else None
    officials = info.get("officials") if isinstance(info, dict) else []
    if not isinstance(officials, list):
        officials = []
    for o in officials:
        if not isinstance(o, dict):
            continue
        name = str(o.get("displayName") or o.get("fullName") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        pos = o.get("position") or {}
        role = ""
        if isinstance(pos, dict):
            role = str(pos.get("displayName") or pos.get("name") or "").strip()
        out.append({"name": name, "role": role})
    return out


def officials_text(officials, sport=""):
    """One plain-English line for the game header, or '' when unposted.
    Names the crew chief/referee first when ESPN labels roles; never
    claims a tendency we haven't measured."""
    crew = [o for o in (officials if isinstance(officials, list) else [])
            if isinstance(o, dict) and isinstance(o.get("name"), str) and o["name"].strip()]
    if not crew:
        return ""
    lead = next((o for o in crew if any(w in str(o.get("role") or "").lower()
                 for w in ("referee", "crew chief", "home plate"))), crew[0])
    word = {"MLB": "Umpires", "NHL": "Officials"}.get(sport, "Referees")
    rest = len(crew) - 1
    return f"🧑‍⚖️ {word}: {lead['name']}" + (f" + {rest} more" if rest else "")


# ---------- NBA rotation stability (from logs already pulled) ----------

def rotation_context(minutes):
    """Minutes level/volatility/trend from recent game logs (newest first).
    Display context only — role_check already scales the projection for
    the trend, so this must not move the number again. None under 6 games."""
    raw = minutes if isinstance(minutes, (list, tuple)) else []
    vals = [v for v in (_num(m) for m in raw) if v is not None and 0 < v <= 65][:15]
    if len(vals) < 6:
        return None
    avg = statistics.fmean(vals)
    sd = statistics.pstdev(vals)
    cv = sd / avg if avg else 0.0
    last3 = statistics.fmean(vals[:3])
    share30 = sum(1 for v in vals if v >= 30) / len(vals)
    volatile = cv >= 0.28
    dipping = last3 <= avg - 4
    if volatile and dipping:
        label = "unstable rotation, minutes dipping"
    elif volatile:
        label = "unstable rotation (minutes swing game to game)"
    elif dipping:
        label = "minutes dipping lately"
    elif share30 >= 0.8:
        label = "locked-in starter minutes"
    else:
        label = "steady rotation"
    return {"avg": round(avg, 1), "sd": round(sd, 1), "cv": round(cv, 3),
            "last3": round(last3, 1), "share30": round(share30, 2),
            "n": len(vals), "volatile": volatile, "dipping": dipping,
            "label": label,
            "detail": f"{avg:.0f} min/gm last {len(vals)} (±{sd:.0f}), "
                      f"last 3 at {last3:.0f} — {label}"}


# ---------- NFL red-zone + pressure proxy (nflverse play-by-play) ----------

def aggregate_pbp(rows, id_to_name):
    """Aggregate pbp dict rows into the small snapshot the app reads.

    rows: iterable of dicts with nflverse pbp column names. id_to_name:
    {gsis player_id: display name} from the weekly stats file (pbp names
    are abbreviated 'J.Allen', which would not join to book names).
    Red zone = yardline_100 <= 20. A look = target or carry there.
    Pressure proxy = (sacks + QB hits) / dropbacks, by offense (allowed)
    and defense (generated). Recent = last 4 weeks present in the file.
    """
    players, teams = {}, {}
    max_week = 0
    plays = []
    seen_plays = set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        season_type = str(r.get("season_type") or "REG").strip().upper()
        if season_type not in ("REG", "POST"):
            continue
        wk_f = _num(r.get("week"))
        if wk_f is None or not float(wk_f).is_integer() or not 1 <= wk_f <= 30:
            continue
        wk = int(wk_f) + (30 if season_type == "POST" else 0)
        play_key = (str(r.get("game_id") or ""), str(r.get("play_id") or ""))
        if all(play_key):
            if play_key in seen_plays:
                continue
            seen_plays.add(play_key)
        max_week = max(max_week, wk)
        plays.append((wk, r))
    recent_from = max_week - 3

    def team(abbr):
        return teams.setdefault(abbr, {"dropbacks": 0, "sacks_allowed": 0,
                                       "hits_allowed": 0, "def_dropbacks": 0,
                                       "def_sacks": 0, "def_hits": 0,
                                       "_pressure_allowed_n": 0,
                                       "_pressure_generated_n": 0,
                                       "rz_looks": 0, "rz_looks_recent": 0})

    def player(pid, abbr):
        name = (id_to_name or {}).get(pid)
        if not name:
            return None
        return players.setdefault(player_key(name),
                                  {"name": name, "team": abbr, "rz_tgt": 0,
                                   "rz_carry": 0, "rz_tgt_recent": 0,
                                   "rz_carry_recent": 0,
                                   "_team_looks": {}, "_team_looks_recent": {}})

    for wk, r in plays:
        off = str(r.get("posteam") or "").strip()
        deff = str(r.get("defteam") or "").strip()
        recent = wk >= recent_from
        if _flag(r.get("qb_dropback")):
            pressured = _flag(r.get("sack")) or _flag(r.get("qb_hit"))
            if off:
                t = team(off)
                t["dropbacks"] += 1
                t["sacks_allowed"] += 1 if _flag(r.get("sack")) else 0
                t["hits_allowed"] += 1 if _flag(r.get("qb_hit")) else 0
                t["_pressure_allowed_n"] += 1 if pressured else 0
            if deff and deff != off:
                t = team(deff)
                t["def_dropbacks"] += 1
                t["def_sacks"] += 1 if _flag(r.get("sack")) else 0
                t["def_hits"] += 1 if _flag(r.get("qb_hit")) else 0
                t["_pressure_generated_n"] += 1 if pressured else 0
        yardline = _num(r.get("yardline_100"))
        if yardline is None or not 0 <= yardline <= 20 or not off:
            continue
        # Two-point tries and kneels are not usage signal.
        if _flag(r.get("two_point_attempt")) or str(r.get("play_type")) == "qb_kneel":
            continue
        pid, kind = None, None
        if _flag(r.get("pass_attempt")) and r.get("receiver_player_id"):
            pid, kind = str(r["receiver_player_id"]), "rz_tgt"
        elif _flag(r.get("rush_attempt")) and r.get("rusher_player_id"):
            pid, kind = str(r["rusher_player_id"]), "rz_carry"
        if not pid:
            continue
        t = team(off)
        t["rz_looks"] += 1
        if recent:
            t["rz_looks_recent"] += 1
        p = player(pid, off)
        if p:
            p["team"] = off
            p[kind] += 1
            p["_team_looks"][off] = p["_team_looks"].get(off, 0) + 1
            if recent:
                p[kind + "_recent"] += 1
                p["_team_looks_recent"][off] = p["_team_looks_recent"].get(off, 0) + 1

    for p in players.values():
        # A traded player's looks span teams; share must use one team's
        # numerator AND denominator or it can exceed 100%.
        team_looks = p.pop("_team_looks", {})
        team_recent = p.pop("_team_looks_recent", {})
        if team_looks:
            p["team"] = max(team_looks, key=team_looks.get)
        t = teams.get(p["team"]) or {}
        looks = p["rz_tgt"] + p["rz_carry"]
        p["rz_looks"] = looks
        team_n = team_looks.get(p["team"], 0)
        team_r = team_recent.get(p["team"], 0)
        p["share"] = round(team_n / t["rz_looks"], 3) if t.get("rz_looks") else None
        p["share_recent"] = (round(team_r / t["rz_looks_recent"], 3)
                             if t.get("rz_looks_recent") else None)
    for t in teams.values():
        # A sack that is also a QB hit is one pressured dropback, not two.
        t["pressure_allowed"] = (round(t.pop("_pressure_allowed_n", 0)
                                       / t["dropbacks"], 3) if t["dropbacks"] else None)
        t["pressure_generated"] = (round(t.pop("_pressure_generated_n", 0)
                                         / t["def_dropbacks"], 3)
                                   if t["def_dropbacks"] else None)
    # Only players with real red-zone involvement keep the snapshot small.
    players = {k: v for k, v in players.items() if v["rz_looks"] >= 2}
    return {"max_week": max_week, "players": players, "teams": teams}


def snapshot_fresh(snapshot, now_ts, max_age_h=SNAPSHOT_MAX_AGE_H):
    """True when the stored snapshot exists and is young enough to show.
    Stale context is worse than none: it reads as current usage."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("players"), dict) \
            or not snapshot["players"]:
        return False
    at, now, age = _num(snapshot.get("at_ts")), _num(now_ts), _num(max_age_h)
    return None not in (at, now, age) and age >= 0 and 0 <= now - at <= age * 3600


def redzone_detail(snapshot, name):
    """Plain-English red-zone line for one player, or '' when unknown/thin."""
    players = snapshot.get("players") if isinstance(snapshot, dict) else None
    p = players.get(player_key(name)) if isinstance(players, dict) else None
    if not isinstance(p, dict) or _num(p.get("share")) is None \
            or not 0 <= p["share"] <= 1:
        return ""
    bits = [f"{p['share']:.0%} of {p['team']} red-zone looks "
            f"({p['rz_tgt']} targets, {p['rz_carry']} carries)"]
    if _num(p.get("share_recent")) is not None and 0 <= p["share_recent"] <= 1:
        bits.append(f"{p['share_recent']:.0%} last 4 weeks")
    return " · ".join(bits)


def pressure_detail(snapshot, team_abbr, opp_abbr):
    """Plain-English pressure-proxy line for a QB, or '' when unknown.
    Labeled a proxy: sacks+QB hits per dropback, not charted pressures."""
    teams = snapshot.get("teams") if isinstance(snapshot, dict) else None
    teams = teams if isinstance(teams, dict) else {}
    mine = teams.get(team_abbr) if isinstance(teams.get(team_abbr), dict) else {}
    opp = teams.get(opp_abbr) if isinstance(teams.get(opp_abbr), dict) else {}
    bits = []
    if _num(opp.get("pressure_generated")) is not None and 0 <= opp["pressure_generated"] <= 1:
        bits.append(f"{opp_abbr} gets a sack/QB hit on "
                    f"{opp['pressure_generated']:.0%} of dropbacks")
    if _num(mine.get("pressure_allowed")) is not None and 0 <= mine["pressure_allowed"] <= 1:
        bits.append(f"{team_abbr} allows it on {mine['pressure_allowed']:.0%}")
    return " · ".join(bits) + " (pressure proxy)" if bits else ""


# ---------- daily snapshot refresh (jobs/pull.py only; never the app path) ----------

def refresh_snapshot(core, now=None):
    """Rebuild the NFL snapshot at most daily. Returns a status string;
    raises on network/parse failure so the caller can log it non-fatally.
    Downloads: weekly stats (id->name map, small) + pbp csv.gz (~19MB),
    streamed and aggregated in one pass, never stored raw."""
    import csv
    import gzip
    import io
    import time
    from datetime import datetime, timezone

    import requests

    now_ts = time.time() if now is None else now
    existing = core.setting(SETTING_KEY)
    if snapshot_fresh(existing, now_ts, max_age_h=20):
        return "fresh"
    dt = datetime.now(timezone.utc)
    season = dt.year if dt.month >= 8 else dt.year - 1
    id_to_name = {}
    for url in (f"https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{season}.csv",
                f"https://github.com/nflverse/nflverse-data/releases/download/player_stats/player_stats_{season}.csv"):
        r = requests.get(url, timeout=40)
        if r.status_code != 200:
            continue
        for row in csv.DictReader(io.StringIO(r.text)):
            pid = row.get("player_id")
            name = row.get("player_display_name") or row.get("player_name")
            if pid and name:
                id_to_name[str(pid)] = name
        if id_to_name:
            break
    if not id_to_name:
        raise RuntimeError("nflverse weekly stats unavailable for id map")
    url = (f"https://github.com/nflverse/nflverse-data/releases/download/pbp/"
           f"play_by_play_{season}.csv.gz")
    keep = {"game_id", "play_id", "season_type", "week", "posteam", "defteam", "yardline_100",
            "play_type", "pass_attempt", "rush_attempt", "receiver_player_id",
            "rusher_player_id", "qb_dropback", "sack", "qb_hit",
            "two_point_attempt"}
    with requests.get(url, timeout=120, stream=True) as r:
        r.raise_for_status()
        text = io.TextIOWrapper(gzip.GzipFile(fileobj=r.raw), encoding="utf-8",
                                errors="replace")
        reader = csv.reader(text)
        header = next(reader)
        idx = {c: header.index(c) for c in keep if c in header}
        if len(idx) < len(keep) - 1:
            raise RuntimeError(f"pbp columns missing: {sorted(keep - set(idx))}")
        rows = ({c: row[i] for c, i in idx.items()} for row in reader if row)
        snap = aggregate_pbp(rows, id_to_name)
    if not snap["players"] or not snap["teams"]:
        raise RuntimeError("pbp aggregate empty; keeping previous snapshot")
    snap.update({"season": season, "at_ts": now_ts,
                 "at": datetime.fromtimestamp(now_ts, timezone.utc).isoformat(),
                 "source": "nflverse pbp (CC BY 4.0)"})
    core.save_setting(SETTING_KEY, snap)
    return f"saved {len(snap['players'])} players, {len(snap['teams'])} teams"
