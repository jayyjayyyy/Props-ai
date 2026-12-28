"""Streaks page: hot and cold runs at tonight's lines, hit-rate sheets, milestones, and team tables.

Everything is worked out from box scores the app already stores (props_player_game_logs and
props_game_results) and the saved boards, so it costs no odds credits. The numbers are pure
functions over plain dicts; page() at the bottom draws them.

A streak is not an edge by itself: scripts/streak_check.py ran 41,823 closing NBA and NHL props and hot
runs did not beat the price (SIM_REVIEW.md, Dec 28 2026). So every streak and hit rate here sits next to
what its price needs.
"""
import hashlib
import threading
import time
from datetime import datetime, timedelta, timezone

import core
import model
import ui_propsmadness as pm

LEAGUES = ("NBA", "NHL", "NFL")
STATS = {
    "NBA": ("Points", "Rebounds", "Assists", "3PM", "Pts+Reb+Ast", "Pts+Reb", "Pts+Ast", "Reb+Ast", "Steals", "Blocks"),
    "NHL": ("Shots on Goal", "Points", "Goals", "Assists", "Saves", "Blocked Shots"),
    "NFL": ("Pass Yds", "Rush Yds", "Rec Yds", "Receptions", "Rush+Rec Yds", "Completions", "Pass TDs", "Anytime TD"),
}
# "20+ points" steps for the milestones table.
STEPS = {
    "Points": (10, 15, 20, 25, 30, 35), "Rebounds": (4, 6, 8, 10, 12, 15), "Assists": (2, 4, 6, 8, 10, 12),
    "3PM": (1, 2, 3, 4, 5, 6), "Pts+Reb+Ast": (15, 20, 25, 30, 40, 50), "Pts+Reb": (10, 15, 20, 25, 30, 40),
    "Pts+Ast": (10, 15, 20, 25, 30, 40), "Reb+Ast": (4, 6, 8, 10, 15, 20), "Steals": (1, 2, 3), "Blocks": (1, 2, 3),
    "Shots on Goal": (1, 2, 3, 4, 5, 6), "Goals": (1, 2), "Saves": (20, 25, 30, 35), "Blocked Shots": (1, 2, 3, 4),
    "Pass Yds": (150, 200, 225, 250, 275, 300), "Rush Yds": (25, 40, 50, 60, 75, 100),
    "Rec Yds": (25, 40, 50, 60, 75, 100), "Receptions": (2, 3, 4, 5, 6, 8), "Rush+Rec Yds": (25, 40, 60, 75, 100, 125),
    "Completions": (15, 18, 20, 22, 25, 28), "Pass TDs": (1, 2, 3), "Anytime TD": (1, 2),
}
NHL_POINT_STEPS = (1, 2, 3)
NHL_ASSIST_STEPS = (1, 2)
GROUPS = {"NBA": {"Guards": "G", "Forwards": "F", "Centers": "C"}, "NHL": {"Forwards": "F", "Defensemen": "D"}, "NFL": {}}
MIN_GAMES = {"NBA": 10, "NHL": 10, "NFL": 5}
LOG_CAP = 16000


def steps(sport, stat):
    if sport == "NHL" and stat in ("Points", "Assists"):
        return NHL_POINT_STEPS if stat == "Points" else NHL_ASSIST_STEPS
    return STEPS[stat]


# ---------- stored games ----------
def slim_log(row, sport):
    """One stored box-score line -> the few fields this page reads, or None."""
    if not isinstance(row, dict) or not row.get("player_key"):
        return None
    raw = {model.BOX_RENAME.get(k, k): v for k, v in (row.get("stats") or {}).items()} \
        if isinstance(row.get("stats"), dict) else {}
    if not raw:
        return None
    if sport == "NFL":   # he played, so a group the box score left out is a zero, not a missing game
        for k in model._FOOTBALL_ZERO_KEYS:
            raw.setdefault(k, "0")
    vals = {}
    for stat in STATS[sport]:
        v = model.value(stat, raw)
        if v is not None:
            vals[stat] = v
    if not vals:
        return None
    return {"k": str(row["player_key"]), "n": str(row.get("player_name") or ""), "p": str(row.get("position") or "").upper(),
            "t": str(row.get("team") or ""), "a": str(row.get("team_abbr") or ""),
            "o": str(row.get("opponent") or ""), "oa": str(row.get("opponent_abbr") or ""),
            "e": str(row.get("espn_event_id") or ""), "d": str(row.get("game_date") or ""),
            "h": row.get("home_away") == "home", "v": vals}


def build_index(logs):
    """Slim lines (any order) -> {player key: {name, team, abbr, pos, games oldest first}}."""
    out = {}
    for g in sorted((g for g in logs if g), key=lambda g: g["d"]):
        p = out.setdefault(g["k"], {"games": []})
        p.update(name=g["n"], team=g["t"], abbr=g["a"], pos=g["p"])   # newest game wins: trades
        p["games"].append({k: g[k] for k in ("e", "d", "o", "oa", "h", "v")})
    return out


def _logs(sport):
    return core._paged("props_player_game_logs", {
        "select": "espn_event_id,game_date,player_key,player_name,position,team,team_abbr,opponent,opponent_abbr,"
                  "home_away,stats",
        "league": f"eq.{sport}", "played": "eq.true", "source": "not.like.history*",
        "order": "game_date.desc,espn_event_id.asc,player_key.asc"}, cap=LOG_CAP, window=True, strict=True,
        slim=lambda page: [x for x in (slim_log(r, sport) for r in page) if x])


def _results(sport):
    return core._paged("props_game_results", {
        "select": "espn_event_id,game_date,completed,home_team,home_abbr,home_score,home_record,"
                  "away_team,away_abbr,away_score,away_record",
        "league": f"eq.{sport}", "source": "not.like.history*", "order": "game_date.desc"}, cap=4000, strict=True)


# One read-only copy for everyone using the app, two leagues at most: core.cache would hand each tap
# its own copy of every game.
_MEMO, _LOCK, _TTL = {}, threading.Lock(), 3600
_COVERS = {}


def load(sport):
    """(player index, results, problem in words). Never raises. Read-only: the copy is shared."""
    if sport not in LEAGUES:
        return {}, [], "Streaks cover NBA, NHL and NFL. Pick one of those above."
    if not core.SB_ON:
        return {}, [], "Streaks need the database, and it isn't connected."
    try:
        with _LOCK:
            hit = _MEMO.get(sport)
            if not hit or time.time() - hit[0] > _TTL:
                hit = (time.time(), build_index(_logs(sport)), _results(sport))
                _MEMO.pop(sport, None)
                _MEMO[sport] = hit
                while len(_MEMO) > 2:
                    _MEMO.pop(next(iter(_MEMO)))
        return hit[1], hit[2], ""
    except Exception as exc:
        core.log_fail("streaks.load", exc)
        return {}, [], "Past games couldn't load right now. Try again in a minute."


def load_covers(sport):
    """(team rows against the line, problem in words). Its own read, so the rest of the page never waits on it."""
    if sport not in LEAGUES or not core.SB_ON:
        return [], ""
    try:
        with _LOCK:
            hit = _COVERS.get(sport)
            if not hit or time.time() - hit[0] > _TTL:
                hit = _COVERS[sport] = (time.time(), cover_table(core._paged("props_outcomes", {
                    "select": "event_id,commence_time,pick_key,game,market,side,point,market_prob,actual",
                    "sport": f"eq.{sport}", "market": "in.(Spread,Game Total)",
                    "order": "commence_time.desc,pick_key.asc"}, cap=LOG_CAP, window=True, strict=True), sport))
        return hit[1], ""
    except Exception as exc:
        core.log_fail("streaks.load_covers", exc)
        return [], "Past lines couldn't load right now. Try again in a minute."


def main_lines(rows, sport):
    """Graded spread and total rows -> one main line of each per game, newest game first.

    A board saves several nearby lines. The main one is the closest to a coin flip, taken from one side only
    so a game counts once. Hockey's puck line sits at 1.5 whatever the price, so it has no coin-flip rule."""
    games = {}
    for r in rows or []:
        if not isinstance(r, dict) or " @ " not in str(r.get("game") or ""):
            continue
        away, home = str(r["game"]).split(" @ ", 1)
        pt, p, got = (pm._num(r.get(k)) for k in ("point", "market_prob", "actual"))
        if None in (pt, p, got):
            continue
        off = abs(p - 0.5)
        if r.get("market") == "Spread" and core.tkey(str(r.get("side") or "")) == core.tkey(home):
            slot, off = "spread", (abs(abs(pt) - 1.5) if sport == "NHL" else off)
            if off > (0 if sport == "NHL" else 0.1):
                continue
        elif r.get("market") == "Game Total" and r.get("side") == "Over" and off <= 0.1:
            slot = "total"
        else:
            continue
        g = games.setdefault(r.get("event_id"), {"home": home, "away": away, "at": str(r.get("commence_time") or "")})
        if slot not in g or (off, pt) < g[slot][0]:
            g[slot] = ((off, pt), pt, got)
    return sorted(games.values(), key=lambda g: g["at"], reverse=True)


def cover_table(rows, sport):
    """One row per team: record against the spread and on totals, and how far games land from the line."""
    per = {}
    for g in main_lines(rows, sport):
        for me, sign in ((g["home"], 1), (g["away"], -1)):
            t = per.setdefault(core.tkey(me), {"key": core.tkey(me), "team": me, "ats": [], "ou": [], "first": g["at"]})
            t["first"] = g["at"]   # newest first, so this ends on the oldest
            if "spread" in g:
                _, pt, margin = g["spread"]
                t["ats"].append(sign * (margin + pt))
            if "total" in g:
                _, pt, total = g["total"]
                t["ou"].append(total - pt)
    out = []
    for t in per.values():
        if max(len(t["ats"]), len(t["ou"])) < 3:
            continue
        for k in ("ats", "ou"):
            v = t[k]
            t[k + "_rec"] = (sum(x > 0 for x in v), sum(x < 0 for x in v), sum(x == 0 for x in v))
            t[k + "_by"] = sum(v) / len(v) if v else None
        out.append(t)
    share = lambda r: (r[0] + r[2] / 2) / max(1, sum(r))
    return sorted(out, key=lambda t: (-share(t["ats_rec"]), -(t["ats_by"] or 0), t["team"]))


# ---------- one player against one line ----------
def values(player, stat):
    return [g["v"][stat] for g in (player or {}).get("games", []) if stat in g["v"]]


def run_at(vals, line):
    """(side, length) of the current run at a line, newest first. A push neither helps nor ends it."""
    side, n = None, 0
    for v in reversed(vals):
        if v == line:
            continue
        s = "Over" if v > line else "Under"
        side = side or s
        if s != side:
            break
        n += 1
    return side, n


def rate(vals, line, side):
    """(hits, games) with pushes left out."""
    marks = [pm.result_mark(v, line, side) for v in vals]
    return marks.count("hit"), sum(m in ("hit", "miss") for m in marks)


def _pct(pair):
    return None if not pair or not pair[1] else 100.0 * pair[0] / pair[1]


def _days(iso, now):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (now.astimezone(core.LOCAL_TZ).date() - d.astimezone(core.LOCAL_TZ).date()).days


def _opponent(row, player):
    """Tonight's opponent by full name, from the board's two teams."""
    home, away = (str(row.get(k) or row.get(k + "_team") or "") for k in ("home", "away"))
    if not (home and away) and " @ " in str(row.get("game") or ""):
        away, home = str(row["game"]).split(" @ ", 1)
    mine = core.tkey(player.get("team") or "")
    if not mine:
        return "", None
    if mine == core.tkey(home):
        return away, True
    if mine == core.tkey(away):
        return home, False
    return "", None


def lines(rows, index, sport, allowed=None):
    """Every posted Over/Under with the player's form at that number, one per player, stat and side."""
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or row.get("side") not in ("Over", "Under") or row.get("alt"):
            continue
        if row.get("sport") not in (None, "", sport):
            continue
        stat, line = row.get("market"), pm._num(row.get("point"))
        p = index.get(core.pkey(str(row.get("selection") or "")))
        if stat not in STATS[sport] or line is None or not p:
            continue
        vals = values(p, stat)
        if len(vals) < 5:
            continue
        side = row["side"]
        run_side, n = run_at(vals, line)
        season = pm.board_hit(row, "Season")
        season = (season["hits"], season["n"]) if season.get("source") == "form" and season["n"] >= len(vals) \
            else rate(vals, line, side)
        opp, home = _opponent(row, p)
        venue = rate([g["v"][stat] for g in p["games"] if stat in g["v"] and g["h"] == home], line, side) \
            if home is not None else (0, 0)
        need = pm.breakeven(row)[0]
        chance = pm.final_chance(row)
        rank = ((allowed or {}).get((stat, "")) or {}).get(core.tkey(opp)) if opp else None
        item = {"row": row, "id": pm.row_id(row), "name": p["name"] or str(row.get("selection")), "abbr": p["abbr"],
                "opp": opp, "home": home, "stat": stat, "side": side, "line": line,
                "run": n if run_side == side else 0, "last": [(v, pm.result_mark(v, line, side)) for v in vals[-10:]],
                "l5": rate(vals[-5:], line, side), "l10": rate(vals[-10:], line, side), "l20": rate(vals[-20:], line, side),
                "season": season, "venue": venue, "need": need, "chance": pm._num(chance), "rank": rank}
        item["checks"] = checks(item)
        out.append(item)
    best = {}
    for x in out:   # the same line at two books: keep the better price
        k = (x["id"].split("|")[0], x["name"], x["stat"], x["side"], x["row"].get("event_id"))
        if k not in best or (x["need"] or 101) < (best[k]["need"] or 101):
            best[k] = x
    return list(best.values())


def checks(x):
    """[(label, True/False)] for the things worth lining up. Ones with too little to go on are left out."""
    need, out = x["need"], []
    if need is None:
        return out
    if x["l10"][1] >= 8:
        out.append(("Last 10", _pct(x["l10"]) >= need))
    if x["season"][1] >= 10:
        out.append(("Season", _pct(x["season"]) >= need))
    if x["venue"][1] >= 4:
        out.append(("Home" if x["home"] else "Road", _pct(x["venue"]) >= need))
    if x["rank"]:
        soft = x["rank"]["rank"] <= x["rank"]["of"] / 3
        tough = x["rank"]["rank"] > x["rank"]["of"] * 2 / 3
        if soft or tough:   # a middling defense says nothing either way
            out.append(("Defense", soft if x["side"] == "Over" else tough))
    if x["chance"] is not None:
        out.append(("App's chance", x["chance"] >= need))
    return out


def hot(items, side="All", stat="All", least=3, sort="Longest"):
    got = [x for x in items if x["run"] >= least and side in ("All", x["side"]) and stat in ("All", x["stat"])]
    gap = lambda x: (x["chance"] - x["need"]) if x["chance"] is not None and x["need"] is not None else -999
    if sort == "Best price":
        return sorted(got, key=lambda x: (-gap(x), -x["run"], x["name"]))
    if sort == "Most checks":
        return sorted(got, key=lambda x: (-sum(ok for _, ok in x["checks"]), -x["run"], x["name"]))
    return sorted(got, key=lambda x: (-x["run"], -gap(x), x["name"]))


def sheet(items, window="l10", least=60, stat="All", side="All"):
    full = {"l5": 5, "l10": 8, "l20": 15, "season": 10}[window]
    got = [x for x in items if x[window][1] >= full and _pct(x[window]) >= least
           and stat in ("All", x["stat"]) and side in ("All", x["side"])]
    return sorted(got, key=lambda x: (-_pct(x[window]), -x[window][1], -(_pct(x["season"]) or 0), x["name"]))


def milestones(index, sport, stat, teams=None, query=""):
    """[{name, abbr, n, avg, cells: [(step, hits)]}] for players with enough games, best average first."""
    q, out = (query or "").strip().lower(), []
    for p in index.values():
        if teams is not None and core.tkey(p["team"]) not in teams:
            continue
        if q and q not in f'{p["name"]} {p["team"]} {p["abbr"]}'.lower():
            continue
        vals = values(p, stat)
        if len(vals) < MIN_GAMES[sport] or not any(vals):
            continue
        out.append({"name": p["name"], "abbr": p["abbr"], "n": len(vals), "avg": sum(vals) / len(vals),
                    "cells": [(s, sum(v >= s for v in vals)) for s in steps(sport, stat)]})
    return sorted(out, key=lambda r: (-r["avg"], r["name"]))


# ---------- teams ----------
def _group(sport, pos):
    if sport == "NBA":
        return pos[:1] if pos[:1] in ("G", "F", "C") else ("G" if pos in ("PG", "SG") else "F" if pos in ("SF", "PF") else "")
    if sport == "NHL":
        return "D" if pos == "D" else "" if pos == "G" else "F"
    return ""


def allowed_table(index, sport, stat, grp=""):
    """{team key: {team, abbr, avg, n, rank, of, vs}}: what each defense gives up a game. Rank 1 gives up the most."""
    per = {}
    for p in index.values():
        if grp and _group(sport, p["pos"]) != grp:
            continue
        for g in p["games"]:
            if stat in g["v"] and g["o"]:
                t = per.setdefault(core.tkey(g["o"]), {"team": g["o"], "abbr": g["oa"], "games": {}})
                t["games"][g["e"]] = t["games"].get(g["e"], 0) + g["v"][stat]
    rows = [{"key": k, "team": t["team"], "abbr": t["abbr"], "n": len(t["games"]),
             "avg": sum(t["games"].values()) / len(t["games"])} for k, t in per.items() if len(t["games"]) >= 3]
    if len(rows) < 10:
        return {}
    mean = sum(r["avg"] for r in rows) / len(rows)
    rows.sort(key=lambda r: (-r["avg"], r["team"]))
    return {r["key"]: {**r, "rank": i + 1, "of": len(rows), "vs": 100 * (r["avg"] / mean - 1) if mean else 0.0}
            for i, r in enumerate(rows)}


def team_table(results, now=None):
    """One row per team, best scoring margin first: record, last 10, run, scored and allowed with ranks, rest."""
    now = now or datetime.now(timezone.utc)
    per = {}
    for r in sorted((r for r in results or [] if isinstance(r, dict)), key=lambda r: str(r.get("game_date") or "")):
        for me, them in (("home", "away"), ("away", "home")):
            name = str(r.get(me + "_team") or "")
            if not name:
                continue
            t = per.setdefault(core.tkey(name), {"team": name, "abbr": "", "games": [], "record": ""})
            t["abbr"] = r.get(me + "_abbr") or t["abbr"]
            t["record"] = r.get(me + "_record") or t["record"]
            a, b = pm._num(r.get(me + "_score")), pm._num(r.get(them + "_score"))
            if r.get("completed") is True and a is not None and b is not None:
                t["games"].append((a, b, r.get("game_date")))
    out = []
    for k, t in per.items():
        gs = t["games"]
        if len(gs) < 3:
            continue
        run = 0
        for a, b, _ in reversed(gs):
            s = 1 if a > b else -1 if a < b else 0
            if run and (s > 0) != (run > 0) or not s:
                break
            run += s
        last = gs[-10:]
        out.append({"key": k, "team": t["team"], "abbr": t["abbr"], "record": t["record"], "n": len(gs), "run": run,
                    "l10": (sum(a > b for a, b, _ in last), sum(a < b for a, b, _ in last)),
                    "for": sum(a for a, _, _ in gs) / len(gs), "against": sum(b for _, b, _ in gs) / len(gs),
                    "l10_total": sum(a + b for a, b, _ in last) / len(last), "rest": _days(gs[-1][2], now)})
    for field, best_first in (("for", True), ("against", False)):
        for i, t in enumerate(sorted(out, key=lambda t: t[field], reverse=best_first)):
            t[field + "_rank"] = i + 1
    return sorted(out, key=lambda t: (t["against"] - t["for"], t["team"]))


def tonight(rows, results, now=None):
    """{team key: opponent name} for games on the board or on the schedule in the next day and a half."""
    now = now or datetime.now(timezone.utc)
    out = {}
    pairs = [(str(r.get("home") or r.get("home_team") or ""), str(r.get("away") or r.get("away_team") or ""))
             for r in rows or [] if isinstance(r, dict)]
    for r in results or []:
        if r.get("completed") is True:
            continue
        try:
            at = datetime.fromisoformat(str(r.get("game_date")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if now - timedelta(hours=4) <= at <= now + timedelta(hours=36):
            pairs.append((str(r.get("home_team") or ""), str(r.get("away_team") or "")))
    for h, a in pairs:
        if h and a and h not in ("True", "False"):
            out[core.tkey(h)], out[core.tkey(a)] = a, h
    return out


# ---------- drawing ----------
CSS = """
.sk-card{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 12px;align-items:start;padding:13px 14px !important}
.sk-card .name{font-size:17px;line-height:1.25}.sk-card .sub b{color:#F4F8FF;font-weight:700}
.sk-run{text-align:center;min-width:58px;border-radius:14px;padding:6px 8px;border:1px solid}
.sk-run b{display:block;font:800 26px/1 "Barlow Condensed",sans-serif}.sk-run small{font-size:11px;line-height:1.1}
.sk-run.o{color:#4ADE80;background:rgba(16,232,160,.13);border-color:rgba(16,232,160,.42)}
.sk-run.u{color:#7DD3FC;background:rgba(56,189,248,.12);border-color:rgba(56,189,248,.42)}
.sk-last{grid-column:1/-1;display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:3px}
.sk-last i{font-style:normal;text-align:center;font-size:12.5px;font-weight:700;border-radius:6px;padding:4px 0;color:#C5D2E6;background:#1A2740}
.sk-last i.hit{background:rgba(16,232,160,.20);color:#6EE7A8}.sk-last i.miss{background:rgba(255,77,106,.15);color:#FDA4AF}
.sk-nums{grid-column:1/-1;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px;text-align:center}
.sk-nums b{display:block;font-size:16px;color:#F4F8FF;white-space:nowrap}.sk-nums small{font-size:11.5px;color:#9BAAC2}
.sk-nums .up{color:#4ADE80}.sk-nums .down{color:#FDA4AF}
.sk-chk{grid-column:1/-1;font-size:12.5px;color:#9BAAC2}.sk-chk .y{color:#6EE7A8}.sk-chk .n{color:#FDA4AF}.sk-chk span{white-space:nowrap;margin-right:9px}
.sk-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid rgba(148,178,224,.22);border-radius:16px;background:#0F1930;margin-bottom:10px}
.sk-t{border-collapse:separate;border-spacing:0;width:100%;font-size:13.5px;color:#F4F8FF;font-variant-numeric:tabular-nums}
.sk-t th{font-size:11.5px;color:#9BAAC2;font-weight:600;text-align:center;padding:9px 7px;white-space:nowrap;border-bottom:1px solid rgba(148,178,224,.2)}
.sk-t td{padding:8px 7px;text-align:center;white-space:nowrap;border-bottom:1px solid rgba(148,178,224,.10)}
.sk-t th,.sk-t td{border-left:0 !important;border-right:0 !important;border-top:0 !important}
[class*="st-key-sk_f"] [data-testid="stHorizontalBlock"]{flex-wrap:nowrap !important;gap:8px !important}
[class*="st-key-sk_f"] [data-testid="stColumn"]{min-width:0 !important;flex:1 1 0 !important;width:50% !important}
.sk-t tr:last-child td{border-bottom:0}.sk-t td small{display:block;font-size:11px;color:#9BAAC2;font-weight:400}
.sk-t th:first-child,.sk-t td:first-child{text-align:left;position:sticky;left:0;background:#0F1930;padding-left:12px;white-space:normal;min-width:128px;max-width:168px}
.sk-t td.up{color:#6EE7A8;font-weight:700}.sk-t td.down{color:#FDA4AF}.sk-t td.hl{background:rgba(16,232,160,.10)}
"""


def _esc(v):
    return pm.esc(v)


def _fmt(v):
    return "–" if v is None else f"{v:.0f}%"


def _count(pair):
    return f"{pair[0]}/{pair[1]}" if pair and pair[1] else "–"


def _short(name):
    return str(name or "").split(" ")[-1] if name else ""


def _where(x):
    return f'{"vs" if x["home"] else "@"} {_short(x["opp"])}' if x["opp"] else ""


def card(x):
    row, need, ch = x["row"], x["need"], x["chance"]
    last = "".join(f'<i class="{m or ""}">{pm.fmt_line(v)}</i>' for v, m in x["last"])
    word = "straight Overs" if x["side"] == "Over" else "straight Unders"
    tone = "" if need is None or ch is None else "up" if ch >= need else "down"
    chk = "".join(f'<span><b class="{"y" if ok else "n"}">{"✓" if ok else "✗"}</b> {_esc(lab)}</span>' for lab, ok in x["checks"])
    price = pm.fmt_odds(row.get("price")) or "–"
    return (f'<article class="pm-card sk-card"><div><div class="name">{_esc(x["name"])}</div>'
            f'<div class="sub"><b>{x["side"]} {pm.fmt_line(x["line"])} {_esc(x["stat"])}</b> · {_esc(x["abbr"])} {_esc(_where(x))}</div></div>'
            f'<div class="sk-run {x["side"][0].lower()}"><b>{x["run"]}</b><small>{word}</small></div>'
            f'<div class="sk-last" role="img" aria-label="Last {len(x["last"])} games, oldest first">{last}</div>'
            f'<div class="sk-nums"><div><b>{_esc(price)}</b><small>{_esc(pm.book_name(row.get("book")) or "Price")}</small></div>'
            f'<div><b>{_fmt(need)}</b><small>price needs</small></div>'
            f'<div><b class="{tone}">{_fmt(ch)}</b><small>app’s chance</small></div>'
            f'<div><b>{_fmt(_pct(x["season"]))}</b><small>season {_count(x["season"])}</small></div></div>'
            + (f'<div class="sk-chk">{chk}</div>' if chk else "") + "</article>")


def _table(heads, body):
    return ('<div class="sk-wrap"><table class="sk-t"><thead><tr>' + "".join(f"<th>{h}</th>" for h in heads)
            + "</tr></thead><tbody>" + "".join(body) + "</tbody></table></div>")


def sheet_html(items):
    body = []
    for x in items:
        cells = ""
        for w in ("l5", "l10", "l20", "season"):
            p = _pct(x[w])
            tone = "" if p is None or x["need"] is None else "up" if p >= x["need"] else "down"
            cells += f'<td class="{tone}">{_fmt(p)}<small>{_count(x[w])}</small></td>'
        body.append(f'<tr><td><b>{_esc(x["name"])}</b><small>{x["side"]} {pm.fmt_line(x["line"])} {_esc(x["stat"])}</small></td>'
                    f'<td>{_fmt(x["need"])}<small>{_esc(pm.fmt_odds(x["row"].get("price")) or "")}</small></td>{cells}</tr>')
    return _table(("Prop", "Needs", "Last 5", "Last 10", "Last 20", "Season"), body)


def milestones_html(rows, sport, stat):
    body = []
    for r in rows:
        cells = "".join(f'<td class="{"hl" if h >= .7 * r["n"] else ""}">{100 * h / r["n"]:.0f}%<small>{h} of {r["n"]}</small></td>'
                        for _, h in r["cells"])
        body.append(f'<tr><td><b>{_esc(r["name"])}</b><small>{_esc(r["abbr"])}</small></td><td>{r["avg"]:.1f}</td>{cells}</tr>')
    return _table(("Player", "Avg", *(f"{s}+" for s in steps(sport, stat))), body)


def defense_html(table, playing):
    body = []
    for k, r in table.items():
        foe = f"plays {_short(playing[k])}" if k in playing else ""
        tone = "up" if r["rank"] <= r["of"] / 3 else "down" if r["rank"] > r["of"] * 2 / 3 else ""
        body.append(f'<tr><td><b>{_esc(r["team"])}</b><small>{_esc(foe)}</small></td><td class="{tone}">{r["rank"]}</td>'
                    f'<td>{r["avg"]:.1f}</td><td class="{tone}">{r["vs"]:+.0f}%</td><td>{r["n"]}</td></tr>')
    return _table(("Defense", "Rank", "Allows", "vs average", "Games"), body)


def teams_html(rows, playing):
    body = []
    for t in rows:
        run = f'{"W" if t["run"] > 0 else "L"}{abs(t["run"])}' if t["run"] else "–"
        foe = f"plays {_short(playing[t['key']])}" if t["key"] in playing else ""
        rest = "–" if t["rest"] is None else "played today" if t["rest"] <= 0 else "yesterday" if t["rest"] == 1 else f'{t["rest"]} days ago'
        body.append(f'<tr><td><b>{_esc(t["team"])}</b><small>{_esc(foe)}</small></td><td>{_esc(t["record"] or "–")}</td>'
                    f'<td>{t["l10"][0]}-{t["l10"][1]}</td><td class="{"up" if t["run"] > 0 else "down"}">{run}</td>'
                    f'<td>{t["for"]:.1f}<small>#{t["for_rank"]}</small></td><td>{t["against"]:.1f}<small>#{t["against_rank"]}</small></td>'
                    f'<td>{t["l10_total"]:.1f}</td><td>{rest}</td></tr>')
    return _table(("Team", "Record", "Last 10", "Run", "Scores", "Allows", "Game total", "Last played"), body)


def covers_html(rows, playing, sport):
    rec = lambda r: f"{r[0]}-{r[1]}" + (f"-{r[2]}" if r[2] else "") if sum(r) else "–"
    by = lambda v: "–" if v is None else f"{v:+.1f}"
    tone = lambda v: "" if not v else "up" if v > 0 else "down"
    foe = lambda t: f"plays {_short(playing[t['key']])}" if t["key"] in playing else ""
    body = [f'<tr><td><b>{_esc(t["team"])}</b><small>{_esc(foe(t))}</small></td>'
            f'<td>{rec(t["ats_rec"])}</td><td class="{tone(t["ats_by"])}">{by(t["ats_by"])}</td>'
            f'<td>{rec(t["ou_rec"])}</td><td>{by(t["ou_by"])}</td></tr>' for t in rows]
    return _table(("Team", "Puck line" if sport == "NHL" else "Vs spread", "By", "Over-Under", "Total by"), body)


VIEWS = ("Streaks", "Hit rates", "Milestones", "Defense", "Teams")


def since(index):
    return _day(min((g["d"] for p in index.values() for g in p["games"]), default=""))


def _day(first):
    try:
        return datetime.fromisoformat(first.replace("Z", "+00:00")).astimezone(core.LOCAL_TZ).strftime("%b %-d")
    except ValueError:
        return ""


def page(sport, rows, index, results, problem="", on_open=None):
    """Draw the page. on_open(row) runs when a streak card is tapped."""
    import streamlit as st
    st.markdown("<style>" + CSS + "</style>", unsafe_allow_html=True)
    if problem or not index:
        st.markdown(pm.empty_html("Nothing to show yet", problem or f"No {sport} games are stored yet."), unsafe_allow_html=True)
        return
    view = st.segmented_control("Show", VIEWS, default="Streaks", key="sk_view", required=True,
                                label_visibility="collapsed", width="stretch") or "Streaks"
    stats, start, playing = STATS[sport], since(index), tonight(rows, results)
    if view in ("Streaks", "Hit rates"):
        posted = {r.get("market") for r in rows if isinstance(r, dict)}
        ranks = {(s, ""): allowed_table(index, sport, s) for s in stats if s in posted}
        items = lines(rows, index, sport, ranks)
        if not items:
            st.markdown(pm.empty_html(f"No {sport} lines posted yet",
                                      "This fills in after the next scheduled odds pull. Milestones, Defense and Teams work now."),
                        unsafe_allow_html=True)
            return
        have = ["All"] + [s for s in stats if any(x["stat"] == s for x in items)]
        a, b = st.container(key="sk_f1").columns(2)
        stat = a.selectbox("Stat", have, key=f"sk_stat_{sport}")
        side = b.selectbox("Side", ("All", "Over", "Under"), key="sk_side")
    if view == "Streaks":
        a, b = st.container(key="sk_f2").columns(2)
        least = a.selectbox("At least", (3, 5, 8), key="sk_least", format_func=lambda n: f"{n} in a row")
        sort = b.selectbox("Sort", ("Best price", "Longest", "Most checks"), key="sk_sort")
        got = hot(items, side, stat, least, sort)
        st.caption("A streak alone isn't an edge. On 41,823 real NBA and NHL lines this season, hot runs did not beat the "
                   "price, and neither did ten ways of combining them with minutes, matchups or line moves. Best price "
                   "puts the props where the app's chance is furthest above what the price needs first.")
        if not got:
            st.markdown(pm.empty_html("No streaks match", "Try a shorter run or another stat."), unsafe_allow_html=True)
        shown = got[:30]
        cols = st.columns(2) if shown else []
        for i, x in enumerate(shown):
            kid = hashlib.sha1(x["id"].encode()).hexdigest()[:10]
            with cols[i % 2], st.container(key=f"pmrow_s{kid}"):
                st.markdown(card(x), unsafe_allow_html=True)
                if on_open:
                    st.button(f'Research {x["name"]} {x["stat"]}', key=f"sk_go_{kid}", width="stretch",
                              on_click=on_open, args=(x["row"],))
        if len(got) > len(shown):
            st.caption(f"Showing 30 of {len(got)}. Narrow the filters to see the rest.")
    elif view == "Hit rates":
        a, b = st.container(key="sk_f3").columns(2)
        window = a.selectbox("Sort by", ("l10", "l5", "l20", "season"), key="sk_win",
                             format_func={"l5": "Last 5", "l10": "Last 10", "l20": "Last 20", "season": "Season"}.get)
        least = b.selectbox("Hit at least", (60, 70, 80, 90, 100, 0), key="sk_hit",
                            format_func=lambda n: f"{n}%" if n else "Any")
        got = sheet(items, window, least, stat, side)
        st.caption("Green beats what the price needs, red doesn't. Season counts every game when the board has it, "
                   f"otherwise games since {start}.")
        if got:
            st.markdown(sheet_html(got[:60]), unsafe_allow_html=True)
            if len(got) > 60:
                st.caption(f"Showing 60 of {len(got)}.")
        else:
            st.markdown(pm.empty_html("Nothing hits that often", "Lower the cutoff or pick another stat."), unsafe_allow_html=True)
    elif view == "Milestones":
        a, b = st.container(key="sk_f4").columns(2)
        stat = a.selectbox("Stat", stats, key=f"sk_mstat_{sport}")
        query = b.text_input("Find", key="sk_find", placeholder="Player or team")
        only = st.toggle("Only teams playing tonight", value=bool(playing), key=f"sk_only_{sport}") if playing else False
        got = milestones(index, sport, stat, set(playing) if only else None, query)
        st.caption(f"How often each player reached the number, in games since {start}. At least {MIN_GAMES[sport]} games.")
        if got:
            st.markdown(milestones_html(got[:60], sport, stat), unsafe_allow_html=True)
        else:
            st.markdown(pm.empty_html("No players match", "Try another stat, or turn off the tonight filter."), unsafe_allow_html=True)
    elif view == "Defense":
        a, b = st.container(key="sk_f5").columns(2)
        stat = a.selectbox("Stat", stats, key=f"sk_dstat_{sport}")
        grp = b.selectbox("Against", ("Everyone", *GROUPS[sport]), key=f"sk_grp_{sport}")
        table = allowed_table(index, sport, stat, GROUPS[sport].get(grp, ""))
        st.caption(f"What each defense gives up a game since {start}. Rank 1 gives up the most, so it's the softest for an Over.")
        st.markdown(defense_html(table, playing) if table else pm.empty_html("Not enough games yet", ""), unsafe_allow_html=True)
    elif st.segmented_control("Team table", ("Form", "Against the line"), default="Form", key="sk_team", required=True,
                              label_visibility="collapsed", width="stretch") == "Against the line":
        table, why = load_covers(sport)
        st.caption(("Wins, losses and pushes against the last line the app saved before each game" if sport != "NHL" else
                    "Record on the 1.5-goal puck line, and on totals, from the last lines saved before each game")
                   + (f", since {_day(min(t['first'] for t in table))}" if table else "") + ". By is the average gap between the result and the line. It's a small number of "
                   "games, so read it as a description, not a reason to bet.")
        st.markdown(covers_html(table, playing, sport) if table else
                    pm.empty_html("Not enough graded games yet", why or "Teams show up after three games with a saved line."),
                    unsafe_allow_html=True)
    else:
        table = team_table(results)
        st.caption(f"Scoring, defense and form since {start}, best average margin first. #1 scores the most or allows the "
                   "least. Game total is both teams' average over the last 10.")
        st.markdown(teams_html(table, playing) if table else pm.empty_html("Not enough games yet", ""), unsafe_allow_html=True)
