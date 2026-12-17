"""Full raw copy of the old-season history rows, plus season averages.

Dec 17 2026: the history loader's old-season rows (about 1.29M player
rows) filled the free 500 MB Supabase database and it went read-only.
Before those rows are deleted, this script copies every one of them out
of the database, unchanged, and works out per-player and per-team season
averages so nothing that was learned from them is lost.

    python scripts/history_archive.py export OUT_DIR
    python scripts/history_archive.py verify OUT_DIR DOWNLOAD_DIR
    python scripts/history_archive.py load DOWNLOAD_DIR

export writes, per league:
  players_<LEAGUE>.jsonl.gz  every history_* row of props_player_game_logs
  games_<LEAGUE>.jsonl.gz    every history_* row of props_game_results
and once:
  summary_players.jsonl.gz   games, sum, mean, sd of each stat per
                             (league, season, player)
  summary_teams.jsonl.gz     per-game team totals' mean and sd per
                             (league, season, team), from the player rows
  manifest.json              row counts, bytes and sha256 of every file

verify re-reads the files downloaded back from the GitHub release and
checks each one's sha256, row count and that every line parses.

load upserts the two summary files into props_history_summary as
{stat: [n, mean, sd]} per row (sum is n * mean). export and verify only
read from Supabase. Zero odds credits.
"""
import gzip
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

LEAGUES = ("NBA", "NHL", "MLB", "NFL", "NCAAF", "NCAAB")
PLAYERS_TABLE = "props_player_game_logs"
GAMES_TABLE = "props_game_results"
PAGE = 1000


def season_of_date(league, iso):
    """Same season labels as shadow_trainer.season_of_date."""
    try:
        y, m = int(str(iso)[:4]), int(str(iso)[5:7])
    except (TypeError, ValueError):
        return None
    if league in ("NBA", "NHL", "NCAAB"):
        return y + 1 if m >= 9 else y
    if league in ("NFL", "NCAAF"):
        return y if m >= 8 else y - 1
    return y


def _headers(key):
    h = {"apikey": key, "Accept": "application/json"}
    if key.startswith("eyJ"):
        h["Authorization"] = f"Bearer {key}"
    return h


def make_get(url, key, retries=6, timeout=60, sleep=time.sleep):
    def get(table, params):
        full = f"{url}/rest/v1/{table}?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(retries + 1):
            try:
                req = urllib.request.Request(full, headers=_headers(key))
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8") or "[]")
            except urllib.error.HTTPError as e:
                last = RuntimeError(
                    f"GET {table} HTTP {e.code}: "
                    f"{e.read().decode('utf-8', 'replace')[:200]}")
                if e.code != 429 and e.code < 500:
                    raise last
            except (urllib.error.URLError, TimeoutError, OSError,
                    json.JSONDecodeError) as e:
                last = e
            if attempt < retries:
                sleep(min(2 ** attempt, 30))
        raise last or RuntimeError("request failed")
    return get


def iter_rows(get, table, league, order_cols, page=PAGE):
    """Every history_* row of one league, in primary-key order.

    Keyset paging on espn_event_id: a page's last event may be cut off
    by the row cap, so it is dropped and fetched whole on the next page.
    A page holding a single event is fetched by eq so nothing is lost
    whatever cap the server applies."""
    base = {"select": "*", "league": f"eq.{league}",
            "source": "like.history*", "order": order_cols}
    cursor = None
    while True:
        params = dict(base, limit=str(page))
        if cursor is not None:
            params["espn_event_id"] = f"gt.{cursor}"
        rows = get(table, params)
        if not rows:
            return
        last = rows[-1]["espn_event_id"]
        if all(r["espn_event_id"] == last for r in rows):
            yield from _one_event(get, table, base, last, page)
            cursor = last
            continue
        keep = [r for r in rows if r["espn_event_id"] != last]
        yield from keep
        cursor = keep[-1]["espn_event_id"]


def _one_event(get, table, base, event_id, page):
    """Every row of one event, paged on player_id (game rows have one
    row per event, so a single fetch covers them)."""
    q = dict(base, espn_event_id=f"eq.{event_id}", limit=str(page))
    if table != PLAYERS_TABLE:
        yield from get(table, q)
        return
    q["order"] = "player_id.asc"
    after = None
    while True:
        params = dict(q)
        if after is not None:
            params["player_id"] = f"gt.{after}"
        rows = get(table, params)
        if not rows:
            return
        yield from rows
        after = rows[-1]["player_id"]


class _Moments:
    __slots__ = ("n", "s", "ss")

    def __init__(self):
        self.n, self.s, self.ss = 0, 0.0, 0.0

    def add(self, v):
        self.n += 1
        self.s += v
        self.ss += v * v

    def out(self):
        mean = self.s / self.n
        var = max(0.0, self.ss / self.n - mean * mean)
        return {"n": self.n, "sum": round(self.s, 4), "mean": round(mean, 4),
                "sd": round(math.sqrt(var), 4)}


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


class Summaries:
    """Season averages built while the raw rows stream past."""

    def __init__(self):
        self.players = {}
        self.team_games = defaultdict(lambda: defaultdict(float))
        self.team_meta = {}

    def add(self, row):
        if row.get("played") is False or row.get("did_not_play"):
            return
        league = row.get("league")
        season = season_of_date(league, row.get("game_date"))
        stats = row.get("stats") or {}
        pkey = (league, season, row.get("player_key") or row.get("player_id"))
        p = self.players.get(pkey)
        if p is None:
            p = self.players[pkey] = {
                "games": 0, "starts": 0, "stats": defaultdict(_Moments),
                "player_id": row.get("player_id"),
                "player_name": row.get("player_name"),
                "position": row.get("position"), "teams": set()}
        p["games"] += 1
        p["starts"] += 1 if row.get("starter") else 0
        if row.get("team"):
            p["teams"].add(row["team"])
        tkey = (league, season, row.get("team_id") or row.get("team"))
        self.team_meta.setdefault(tkey, row.get("team"))
        totals = self.team_games[tkey + (row.get("espn_event_id"),)]
        for k, v in stats.items():
            v = _num(v)
            if v is None:
                continue
            p["stats"][k].add(v)
            totals[k] += v

    def player_rows(self):
        for (league, season, key), p in sorted(
                self.players.items(), key=lambda kv: tuple(map(str, kv[0]))):
            yield {"league": league, "season": season, "player_key": key,
                   "player_id": p["player_id"],
                   "player_name": p["player_name"],
                   "position": p["position"], "teams": sorted(p["teams"]),
                   "games": p["games"], "starts": p["starts"],
                   "stats": {k: m.out() for k, m in sorted(p["stats"].items())}}

    def team_rows(self):
        per = defaultdict(lambda: defaultdict(_Moments))
        games = defaultdict(int)
        for (league, season, team, _event), totals in self.team_games.items():
            games[(league, season, team)] += 1
            for k, v in totals.items():
                per[(league, season, team)][k].add(v)
        for key in sorted(games, key=lambda k: tuple(map(str, k))):
            league, season, team = key
            yield {"league": league, "season": season, "team_id": team,
                   "team": self.team_meta.get(key), "games": games[key],
                   "per_game_totals": {k: m.out()
                                       for k, m in sorted(per[key].items())}}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_jsonl(path, rows):
    n = 0
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":"), sort_keys=True))
            f.write("\n")
            n += 1
    return n


def export(out_dir, get, log=print):
    os.makedirs(out_dir, exist_ok=True)
    summ = Summaries()
    files, by_source = {}, defaultdict(int)
    for league in LEAGUES:
        def players():
            for r in iter_rows(get, PLAYERS_TABLE, league,
                               "espn_event_id.asc,player_id.asc"):
                summ.add(r)
                by_source[r.get("source")] += 1
                yield r
        name = f"players_{league}.jsonl.gz"
        files[name] = {"rows": _write_jsonl(os.path.join(out_dir, name),
                                            players())}
        log(f"{name}: {files[name]['rows']} rows")
        name = f"games_{league}.jsonl.gz"
        files[name] = {"rows": _write_jsonl(
            os.path.join(out_dir, name),
            iter_rows(get, GAMES_TABLE, league, "espn_event_id.asc"))}
        log(f"{name}: {files[name]['rows']} rows")
    for name, rows in (("summary_players.jsonl.gz", summ.player_rows()),
                       ("summary_teams.jsonl.gz", summ.team_rows())):
        files[name] = {"rows": _write_jsonl(os.path.join(out_dir, name), rows)}
        log(f"{name}: {files[name]['rows']} rows")
    for name, meta in files.items():
        path = os.path.join(out_dir, name)
        meta["bytes"] = os.path.getsize(path)
        meta["sha256"] = _sha256(path)
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tables": {"players": PLAYERS_TABLE, "games": GAMES_TABLE},
        "filter": "source like 'history%'",
        "player_rows_by_source": dict(sorted(by_source.items())),
        "files": files,
    }
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
    return manifest


def verify(out_dir, dl_dir, log=print):
    """Downloaded copies must match the manifest byte for byte and parse."""
    with open(os.path.join(out_dir, "manifest.json")) as f:
        manifest = json.load(f)
    problems = []
    for name, meta in sorted(manifest["files"].items()):
        path = os.path.join(dl_dir, name)
        if not os.path.exists(path):
            problems.append(f"{name}: missing from the release")
            continue
        if _sha256(path) != meta["sha256"]:
            problems.append(f"{name}: sha256 differs")
            continue
        n = 0
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                json.loads(line)
                n += 1
        if n != meta["rows"]:
            problems.append(f"{name}: {n} rows, manifest says {meta['rows']}")
        else:
            log(f"verified {name}: {n} rows")
    for p in problems:
        log("PROBLEM " + p)
    return problems


SUMMARY_TABLE = "props_history_summary"
SUMMARY_KEY = "league,season,kind,entity_key"


def summary_db_rows(dl_dir):
    """Rows for props_history_summary from the downloaded summary files."""
    for name, kind in (("summary_players.jsonl.gz", "player"),
                       ("summary_teams.jsonl.gz", "team")):
        with gzip.open(os.path.join(dl_dir, name), "rt",
                       encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                stats = r.get("stats") if kind == "player" \
                    else r.get("per_game_totals")
                if kind == "player":
                    key, name_ = r.get("player_key"), r.get("player_name")
                    meta = {"player_id": r.get("player_id"),
                            "position": r.get("position"),
                            "teams": r.get("teams") or []}
                else:
                    key, name_ = r.get("team_id"), r.get("team")
                    meta = None
                yield {"league": r["league"],
                       "season": int(r.get("season") or 0),
                       "kind": kind, "entity_key": str(key or ""),
                       "entity_name": name_, "games": int(r["games"]),
                       "starts": r.get("starts"), "meta": meta,
                       "stats": {k: [v["n"], v["mean"], v["sd"]]
                                 for k, v in (stats or {}).items()}}


def load(dl_dir, upsert, batch=500, log=print):
    sent, buf, seen = 0, [], set()
    for row in summary_db_rows(dl_dir):
        k = (row["league"], row["season"], row["kind"], row["entity_key"])
        if k in seen:      # one upsert batch can't hold a key twice
            continue
        seen.add(k)
        buf.append(row)
        if len(buf) >= batch:
            sent += upsert(SUMMARY_TABLE, buf, SUMMARY_KEY)
            buf = []
    if buf:
        sent += upsert(SUMMARY_TABLE, buf, SUMMARY_KEY)
    log(f"{SUMMARY_TABLE}: {sent} rows upserted")
    return sent


def main(argv):
    if len(argv) >= 3 and argv[1] == "export":
        url = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
        key = os.environ.get("SUPABASE_KEY") or ""
        if not url or not key:
            print("Supabase not configured")
            return 2
        m = export(argv[2], make_get(url, key))
        total = sum(m["player_rows_by_source"].values())
        print(f"player rows archived: {total}")
        return 0 if total else 1
    if len(argv) >= 3 and argv[1] == "load":
        import backfill_5wk
        url, key = backfill_5wk.supabase_env()
        if not url or not key:
            print("Supabase not configured")
            return 2
        return 0 if load(argv[2], backfill_5wk.make_upsert(url, key)) \
            else 1
    if len(argv) >= 4 and argv[1] == "verify":
        return 1 if verify(argv[2], argv[3]) else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
