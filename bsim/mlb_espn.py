"""ESPN MLB game summaries -> the per-game lines the MLB sim is built from.

ESPN's box score lists AB, H, HR, BB and K per batter but not doubles, triples, hit by
pitch or plate appearances, and the pitching lines have no batters faced. The play-by-play
in the same summary has every plate appearance with its batter, pitcher and the batter's
side, so the lines here are counted from it and checked against the box score totals.

    lines = game_lines(summary_json)
    lines["bat"]   {espn athlete id: {"PA", "AB", "H", "2B", "3B", "HR", "BB", "SO", "HBP", "team", "order"}}
    lines["pit"]   {espn athlete id: {"TBF", "H", "2B", "3B", "HR", "BB", "SO", "HBP", "GS", "team"}}
    lines["hands"] {espn athlete id: (bats, throws)}  ("S" switch, "R", "L"; None if not seen)

Fields match bsim.mlb.bat_counts / pit_counts. Pure: no network.
"""
import re

# First result word in a plate appearance's narrative ("Kwan walked.", "Adell homered to
# center (442 feet), Kwan scored."). The earliest match in the text wins, so a runner's
# "scored" or "advanced" later in the sentence never decides the batter's outcome.
_RESULTS = [
    ("SO", r"\bstruck out\b"),
    ("BB", r"\b(?:intentionally )?walked\b"),
    ("HBP", r"\bhit by (?:a )?pitch\b"),
    ("HR", r"\bhomered\b"),
    ("3B", r"\btripled\b"),
    ("2B", r"\bdoubled\b"),
    ("1B", r"\bsingled\b|\b(?:infield|bunt) single\b"),
    ("SH", r"\bsacrifice bunt|\bsacrificed\b|\bbunted .*?\bsacrifice\b"),
    ("SF", r"\bsacrifice fly\b|\bhit a sacrifice fly\b"),
    ("CI", r"\breached on (?:catcher'?s? )?interference\b"),
]
_RES = [(k, re.compile(p, re.I)) for k, p in _RESULTS]
# The pitch that put the ball in play carries its own type for hits and hit by pitch
# ("Simpson reached on infield single" has no "singled"); it wins over the narrative.
_PITCH_RESULT = {"single": "1B", "double": "2B", "triple": "3B", "home-run": "HR",
                 "hit-by-pitch": "HBP"}
# Plays inside a plate appearance that are not its result (pitches and bookkeeping).
_SKIP_SUMMARY = {"P", "A", "I", "C"}


def classify(text):
    """Outcome code of one plate appearance's narrative: SO, BB, HBP, HR, 3B, 2B, 1B, SH,
    SF, CI or OUT (anything else that ends it: outs, fielder's choice, reached on error)."""
    t = str(text or "")
    best, pos = "OUT", len(t) + 1
    for k, rx in _RES:
        m = rx.search(t)
        if m and m.start() < pos:
            best, pos = k, m.start()
    return best


def _parts(p):
    out = {}
    for x in p.get("participants") or []:
        a = (x.get("athlete") or {}).get("id")
        if a is not None and x.get("type"):
            out.setdefault(x["type"], str(a))
    return out


def _side(v):
    a = str((v or {}).get("abbreviation") or (v or {}).get("type") or "")[:1].upper()
    return {"R": "R", "L": "L", "S": "S", "B": "S"}.get(a)


def plate_appearances(summary):
    """[(at-bat id, batter id, pitcher id, batting team id, bats, outcome)] in game order.

    The result play is the last play of the at-bat with the batter as a participant whose
    summaryType is not a pitch / action / inning / change marker. At-bats with no such play
    (the game ended on a pickoff, a runner caught stealing for the third out) are not plate
    appearances and are skipped."""
    plays = summary.get("plays") or []
    order, last, info = [], {}, {}
    for p in plays:
        ab = p.get("atBatId")
        if not ab:
            continue
        parts = _parts(p)
        if ab not in info:
            order.append(ab)
            info[ab] = {}
        rec = info[ab]
        if parts.get("batter"):
            rec.setdefault("batter", parts["batter"])
        if parts.get("pitcher"):
            rec["pitcher"] = parts["pitcher"]   # the pitcher who threw the last pitch
        if p.get("bats"):
            rec["bats"] = _side(p["bats"])
        typ = (p.get("type") or {}).get("type")
        if typ in _PITCH_RESULT:
            rec["pitch_res"] = _PITCH_RESULT[typ]
        if (p.get("team") or {}).get("id") is not None:
            rec.setdefault("team", str(p["team"]["id"]))
        if parts.get("batter") and p.get("summaryType") not in _SKIP_SUMMARY \
                and (p.get("type") or {}).get("type") == "play-result":
            last[ab] = p
    out = []
    for ab in order:
        rec, p = info[ab], last.get(ab)
        if p is None or not rec.get("batter") or not rec.get("pitcher"):
            continue
        out.append((ab, rec["batter"], rec["pitcher"], rec.get("team"), rec.get("bats"),
                    rec.get("pitch_res") or classify(p.get("text"))))
    return out


def _box(summary):
    """Box score rows: {id: {"team", "group" -> {key: value}, "starter", "order", "throws", "pos"}}."""
    rows = {}
    for t in (summary.get("boxscore") or {}).get("players") or []:
        tid = str((t.get("team") or {}).get("id"))
        for g in t.get("statistics") or []:
            keys, kind = g.get("keys") or [], g.get("type")
            for a in g.get("athletes") or []:
                ath = a.get("athlete") or {}
                aid = ath.get("id")
                if aid is None:
                    continue
                r = rows.setdefault(str(aid), {"team": tid, "name": ath.get("displayName")})
                r[kind] = dict(zip(keys, a.get("stats") or []))
                if kind == "batting":
                    r["order"] = a.get("batOrder")
                    r["bat_starter"] = bool(a.get("starter"))
                    r["pos"] = (a.get("position") or {}).get("abbreviation")
                if kind == "pitching":
                    r["throws"] = _side({"abbreviation": ath.get("throws")}) if ath.get("throws") else None
                    r["pit_starter"] = bool(a.get("starter"))
    return rows


def _num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _reconcile(line, box, n_key):
    """Where the play-by-play missed an outcome the box score counts (about 1% of hits, walks
    and strikeouts over the 2026 season, mostly narratives worded some other way), the box
    score wins: those plate appearances were counted as outs. Extra hits of unknown type count
    as singles; plate appearances (batters faced) are never lowered."""
    vals = {f: _num(box.get(k)) for f, k in (("H", "hits"), ("HR", "homeRuns"), ("BB", "walks"),
                                             ("SO", "strikeouts"), ("AB", "atBats"))}
    if vals["HR"] is not None and vals["HR"] > line["HR"]:
        d = vals["HR"] - line["HR"]
        line["HR"] += d
        line["H"] += d
    if vals["H"] is not None and vals["H"] > line["H"]:
        line["H"] = vals["H"]          # the rest are singles: H - 2B - 3B - HR grows
    for f in ("BB", "SO"):
        if vals[f] is not None and vals[f] > line[f]:
            if f == "BB" and "AB" in line:
                line["AB"] = max(0, line["AB"] - (vals[f] - line[f]))
            line[f] = vals[f]
    if "AB" in line and vals["AB"] is not None and vals["AB"] > line["AB"]:
        line["AB"] = vals["AB"]
    used = line["H"] + line["BB"] + line["SO"] + line.get("HBP", 0)
    if used > line[n_key]:
        line[n_key] = used


def game_lines(summary):
    """Per-game batting and pitching lines from one ESPN MLB summary (see the module doc).
    Also "check": box-score totals the play-by-play missed, {(id, field): (box, plays)}."""
    box = _box(summary)
    bat, pit, hands = {}, {}, {}
    for _, b, p, team, bats, res in plate_appearances(summary):
        bl = bat.setdefault(b, {"PA": 0, "AB": 0, "H": 0, "2B": 0, "3B": 0, "HR": 0, "BB": 0, "SO": 0,
                                "HBP": 0, "team": team})
        pl = pit.setdefault(p, {"TBF": 0, "H": 0, "2B": 0, "3B": 0, "HR": 0, "BB": 0, "SO": 0, "HBP": 0})
        for ln in (bl, pl):
            ln["PA" if ln is bl else "TBF"] += 1
        if res not in ("BB", "HBP", "SH", "SF", "CI"):
            bl["AB"] += 1
        hit = {"1B": None, "2B": "2B", "3B": "3B", "HR": "HR"}
        if res in hit:
            for ln in (bl, pl):
                ln["H"] += 1
                if hit[res]:
                    ln[hit[res]] += 1
        elif res in ("BB", "SO", "HBP"):
            for ln in (bl, pl):
                ln[res] += 1
        if bats:
            hands[b] = (bats, (hands.get(b) or (None, None))[1])
    check = {}
    for aid, r in box.items():
        if "batting" in r and aid in bat:
            bl = bat[aid]
            bl["team"] = bl.get("team") or r["team"]
            bl["order"] = r.get("order")
            for f, k in (("AB", "atBats"), ("H", "hits"), ("HR", "homeRuns"), ("BB", "walks"), ("SO", "strikeouts")):
                v = _num(r["batting"].get(k))
                if v is not None and v != bl[f]:
                    check[(aid, f)] = (v, bl[f])
            _reconcile(bl, r["batting"], "PA")
        if "pitching" in r:
            pl = pit.setdefault(aid, {"TBF": 0, "H": 0, "2B": 0, "3B": 0, "HR": 0, "BB": 0, "SO": 0, "HBP": 0})
            pl["team"] = r["team"]
            pl["GS"] = 1 if r.get("pit_starter") else 0
            for f, k in (("H", "hits"), ("HR", "homeRuns"), ("BB", "walks"), ("SO", "strikeouts")):
                v = _num(r["pitching"].get(k))
                if v is not None and v != pl[f]:
                    check[(aid, f)] = (v, pl[f])
            _reconcile(pl, r["pitching"], "TBF")
            if r.get("throws"):
                hands[aid] = ((hands.get(aid) or (None, None))[0], r["throws"])
    for aid in list(pit):
        if "team" not in pit[aid]:
            # Faced batters in the play-by-play but has no pitching line (should not happen).
            pit[aid]["team"] = None
            pit[aid]["GS"] = 0
    return {"bat": bat, "pit": pit, "hands": hands, "check": check,
            "names": {aid: r.get("name") for aid, r in box.items()}}


# ---------------------------------------------------------------- stored rows -> the sim

# ESPN team abbreviation -> the Retrosheet code bsim/mlb_tables.json keys parks by.
PARK = {"ARI": "ARI", "ATH": "ATH", "ATL": "ATL", "BAL": "BAL", "BOS": "BOS", "CHC": "CHN",
        "CHW": "CHA", "CIN": "CIN", "CLE": "CLE", "COL": "COL", "DET": "DET", "HOU": "HOU",
        "KC": "KCA", "LAA": "ANA", "LAD": "LAN", "MIA": "MIA", "MIL": "MIL", "MIN": "MIN",
        "NYM": "NYN", "NYY": "NYA", "OAK": "OAK", "PHI": "PHI", "PIT": "PIT", "SD": "SDN",
        "SEA": "SEA", "SF": "SFN", "STL": "SLN", "TB": "TBA", "TEX": "TEX", "TOR": "TOR",
        "WSH": "WAS"}
_BAT_X = ("PA", "AB", "H", "2B", "3B", "HR", "BB", "SO", "HBP")
_PIT_X = ("TBF", "H", "2B", "3B", "HR", "BB", "SO", "HBP", "GS")


def _day(v):
    from datetime import date, datetime
    if isinstance(v, date):
        return v if not isinstance(v, datetime) else v.date()
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def logs_from_rows(rows):
    """props_player_game_logs MLB rows (with the x_ fields backfill_5wk stores) -> the
    arguments bsim.mlb.build takes: (bat_logs, pit_logs, hands). Rows without the x_ fields
    (stored before they existed) are skipped rather than guessed. Team is the ESPN
    abbreviation; hands use the newest row that has them."""
    bat, pit, hands, seen = {}, {}, {}, {}
    for r in rows or []:
        st = r.get("stats") if isinstance(r.get("stats"), dict) else {}
        d = _day(r.get("game_date"))
        pid = str(r.get("player_id") or "")
        if d is None or not pid:
            continue
        team = r.get("team_abbr") or r.get("team")
        if "x_bPA" in st and int(st.get("x_bPA") or 0) > 0:
            bat.setdefault(pid, []).append((d, team, {k: int(st.get(f"x_b{k}") or 0) for k in _BAT_X}))
        if "x_pTBF" in st and int(st.get("x_pTBF") or 0) > 0:
            pit.setdefault(pid, []).append((d, team, {k: int(st.get(f"x_p{k}") or 0) for k in _PIT_X}))
        if (st.get("x_bats") or st.get("x_throws")) and (pid not in seen or d >= seen[pid]):
            old = hands.get(pid) or (None, None)
            hands[pid] = (st.get("x_bats") or old[0], st.get("x_throws") or old[1])
            seen[pid] = d
    hands = {k: (b or "R", t or "R") for k, (b, t) in hands.items()}
    for logs in (bat, pit):
        for v in logs.values():
            v.sort(key=lambda x: x[0])
    return bat, pit, hands


def probables(scoreboard_event):
    """{"home": abbr, "away": abbr, "sp": {abbr: espn pitcher id}} from one scoreboard event."""
    comp = (scoreboard_event.get("competitions") or [{}])[0]
    out = {"sp": {}}
    for c in comp.get("competitors") or []:
        ab = (c.get("team") or {}).get("abbreviation")
        out[c.get("homeAway")] = ab
        for p in c.get("probables") or []:
            if p.get("abbreviation") == "SP" or p.get("name") == "probableStartingPitcher":
                aid = (p.get("athlete") or {}).get("id") or p.get("playerId")
                if aid is not None:
                    out["sp"][ab] = str(aid)
    return out


def usual_lineup(bat_logs, team, before, last_n=10):
    """The nine batters a team has used most in its last `last_n` games before `before`, in
    their usual batting order, for nights when the real lineup is not posted yet. Uses the
    x_order the backfill stores when present, else plate appearances."""
    games = {}
    for pid, logs in bat_logs.items():
        for d, t, line in logs:
            if t == team and d < before:
                games.setdefault(d, []).append((pid, line))
    days = sorted(games)[-last_n:]
    score = {}
    for d in days:
        for pid, line in games[d]:
            score[pid] = score.get(pid, 0) + line.get("PA", 0)
    nine = sorted(score, key=lambda p: -score[p])[:9]
    return nine
