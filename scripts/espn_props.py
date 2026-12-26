"""Save ESPN's DraftKings prop lines and the final stats for finished games.

    python scripts/espn_props.py DIR [--leagues NBA,NHL,NFL] [--start 2026-09-01]

DIR may already hold an earlier run's files: only recent games and games saved without props are
read, and a saved game is never replaced by an emptier copy (merge). Run every morning by
.github/workflows/espn-props.yml, which keeps the files on the espn-props-data branch.

Writes props_<LEAGUE>.jsonl.gz, one finished game per line:
  {"id", "start", "home", "away", "props": [[athlete, type, line, open_line, price, open_price, updated], ...],
   "box": {athlete: [name, {stat: value}]}, "error"}
props keep ESPN's order: a line's two entries are its two sides, and nothing labels which is which.
"updated" can be after the start. Checked Dec 26 2026 against our own closing lines (110 NBA and NHL
games): the prices are the pre-game close all the same (typical gap 1 point, no sign of the result in
them), and a line's first entry is the Over. NFL lines carry no prices and only 8 games could be
compared. Unofficial feed: check again if ESPN changes it. No odds credits, no database.
"""
import argparse
import gzip
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests

PATH = {"NBA": "basketball/nba", "NHL": "hockey/nhl", "NFL": "football/nfl"}
SITE = "https://site.api.espn.com/apis/site/v2/sports"
CORE = "https://sports.core.api.espn.com/v2/sports"
BOOK = 100   # DraftKings
RECHECK_DAYS = 3   # box scores get corrected for a day or two
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"


def get(url, **params):
    """JSON, or None when ESPN says the page does not exist. Anything else is retried, then raised."""
    for wait in (1, 4, 10, None):
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if wait is None:
                raise
            time.sleep(wait)


def finished_games(league, start):
    out, day, end = {}, start, datetime.now(timezone.utc).date()
    while day <= end:
        for e in (get(f"{SITE}/{PATH[league]}/scoreboard", dates=day.strftime("%Y%m%d"), limit=100) or {}).get("events", []):
            if (e.get("season") or {}).get("type") in (2, 3, 5) and e["status"]["type"].get("completed"):
                side = {c["homeAway"]: c["team"].get("displayName") for c in e["competitions"][0]["competitors"]}
                out[e["id"]] = {"id": e["id"], "start": e["date"], "home": side.get("home"), "away": side.get("away")}
        day += timedelta(days=1)
    return sorted(out.values(), key=lambda g: g["start"])


def props(league, gid):
    sport, lg = PATH[league].split("/")
    url, rows, page = f"{CORE}/{sport}/leagues/{lg}/events/{gid}/competitions/{gid}/odds/{BOOK}/propBets", [], 1
    while True:
        doc = get(url, limit=1000, page=page)
        if doc is None:
            return rows
        for x in doc.get("items", []):
            am = (x.get("odds") or {}).get("american") or {}
            rows.append([((x.get("athlete") or {}).get("$ref") or "").split("?")[0].rsplit("/", 1)[-1], (x.get("type") or {}).get("name"),
                         ((x.get("current") or {}).get("target") or {}).get("value"), ((x.get("open") or {}).get("target") or {}).get("value"),
                         am.get("value"), am.get("open"), x.get("lastUpdated")])
        if page >= (doc.get("pageCount") or 1):
            return rows
        page += 1


def box(league, gid):
    out = {}
    for team in ((get(f"{SITE}/{PATH[league]}/summary", event=gid) or {}).get("boxscore") or {}).get("players", []):
        for group in team.get("statistics", []):
            keys = group.get("keys") or group.get("names") or []
            for a in group.get("athletes", []):
                who = a.get("athlete") or {}
                name, stats = out.setdefault(str(who.get("id")), [who.get("displayName"), {}])
                stats.update({f"{group['name']}.{k}" if league == "NFL" else k: v for k, v in zip(keys, a.get("stats") or [])})
                if a.get("didNotPlay"):
                    stats["didNotPlay"] = True
    return out


def one(league, game):
    try:
        return {**game, "props": props(league, game["id"]), "box": box(league, game["id"]), "error": None}
    except Exception as exc:
        return {**game, "props": [], "box": {}, "error": f"{type(exc).__name__}: {exc}"[:200]}


def merge(old, new):
    """The new copy of a game, except where it lost something the saved copy has."""
    if not old:
        return new
    if new["error"]:
        return old
    return {**new, "props": new["props"] if len(new["props"]) >= len(old["props"]) else old["props"],
            "box": new["box"] or old["box"]}


def load(path):
    if not os.path.exists(path):
        return {}
    with gzip.open(path, "rt") as fh:
        return {g["id"]: g for g in map(json.loads, fh)}


def update(folder, league, start):
    path = os.path.join(folder, f"props_{league}.jsonl.gz")
    saved = load(path)
    recent = datetime.now(timezone.utc).date() - timedelta(days=RECHECK_DAYS)
    whole = [g["start"][:10] for g in saved.values() if g["props"] and g["box"]]
    if whole:   # look back past the newest good game, so missed nights are filled in
        start = max(start, min(recent, date.fromisoformat(max(whole))) - timedelta(days=RECHECK_DAYS))
    games = [g for g in finished_games(league, start)
             if g["start"][:10] >= recent.isoformat() or not (saved.get(g["id"]) or {}).get("props")]
    with ThreadPoolExecutor(4) as pool:
        for g in pool.map(lambda g: one(league, g), games):
            saved[g["id"]] = merge(saved.get(g["id"]), g)
    done = sorted(saved.values(), key=lambda g: (g["start"], g["id"]))
    with gzip.open(path + ".tmp", "wt") as fh:
        for g in done:
            fh.write(json.dumps(g, separators=(",", ":")) + "\n")
    os.replace(path + ".tmp", path)
    print(league, "read", len(games), "| saved games", len(done), "with props", sum(bool(g["props"]) for g in done),
          "failed", sum(bool(g["error"]) for g in done), next((g["error"] for g in done if g["error"]), ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--leagues", default="NBA,NHL,NFL")
    ap.add_argument("--start", default="2026-09-01")
    a = ap.parse_args()
    os.makedirs(a.folder, exist_ok=True)
    for league in a.leagues.split(","):
        update(a.folder, league, date.fromisoformat(a.start))


if __name__ == "__main__":
    main()
