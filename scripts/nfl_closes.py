"""Keep every finished NFL game's book prices, the sim's chance and the result, outside the database.

    python scripts/nfl_closes.py DIR [--start 2026-09-01]

Reads only what the board pulls already saved (props_outcomes and props_snapshots): no odds
credits. DIR may hold an earlier run's file; a saved game is never replaced by a thinner copy
(merge), so games the database later trims stay in the file. Run every morning by
.github/workflows/nfl-closes.yml, which keeps the file on the nfl-closes-data branch.

Writes closes_NFL.jsonl.gz, one finished game per line:
  {"id", "start", "game", "lines": [{...}, ...]}
Each line is one graded bet side:
  m, sel, side, pt        market, player or team, side, line
  book, book_min          books' no-vig chance (0-1) on the last board before kickoff, and how many
                          minutes before kickoff that board was pulled
  price, at               best price on that board and the book offering it
  close, close_min        no-vig chance on the last saved look before kickoff and its age in minutes
                          (None when no look was saved); a real close is close_min <= 90
  close_price, close_at, n_books   best price, its book and the books priced on that look
  model, sim              the stats model's and the sim's chance (0-1) saved with the bet
  actual, result          what happened; win / loss / push
Kalshi rows are left out of the looks: their number is an ask, not a consensus.
"""
import argparse
import gzip
import json
import os
from datetime import date, datetime, timedelta, timezone

import requests

SPORT = "NFL"
RECHECK_DAYS = 4          # results and stat corrections settle within a few days
PAGE = 1000               # Supabase returns at most 1000 rows a request
OUT_COLS = ("id,event_id,game,commence_time,market,selection,side,point,market_prob,price,book,"
            "model_prob,sim_prob,actual,result,board_pulled_at")
SNAP_COLS = "id,event_id,market,selection,side,point,fair_prob,best_price,best_book,n_books,taken_at"


def when(value):
    """An aware datetime from the database's timestamp text, or None."""
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def num(value):
    """A finite float, or None. Booleans are not numbers here."""
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def chance(value):
    v = num(value)
    return v if v is not None and 0 < v < 1 else None


def key(row):
    return (row.get("market"), row.get("selection"), row.get("side"), num(row.get("point")))


def minutes_before(start, taken):
    return round((start - taken).total_seconds() / 60.0, 1)


def build(outcomes, snapshots):
    """{event_id: game record} from graded rows and the saved looks at their lines."""
    # A look counts only if it was taken before that game's kickoff, so keep every look per line.
    by_line = {}
    for s in snapshots:
        if str(s.get("selection") or "").startswith("Kalshi|") or chance(s.get("fair_prob")) is None:
            continue
        t = when(s.get("taken_at"))
        if t is not None:
            by_line.setdefault((s.get("event_id"),) + key(s), []).append((t, s))
    games = {}
    for o in outcomes:
        start = when(o.get("commence_time"))
        if not o.get("event_id") or start is None or o.get("result") not in ("win", "loss", "push"):
            continue
        g = games.setdefault(o["event_id"], {"id": o["event_id"], "start": start.isoformat(),
                                             "game": o.get("game") or "", "lines": []})
        pulled = when(o.get("board_pulled_at"))
        before = [(t, s) for t, s in by_line.get((o["event_id"],) + key(o), []) if t < start]
        last = max(before, key=lambda x: x[0]) if before else None
        g["lines"].append({
            "m": o.get("market"), "sel": o.get("selection"), "side": o.get("side"), "pt": num(o.get("point")),
            "book": chance(o.get("market_prob")),
            "book_min": minutes_before(start, pulled) if pulled and pulled < start else None,
            "price": num(o.get("price")), "at": o.get("book"),
            "close": chance(last[1].get("fair_prob")) if last else None,
            "close_min": minutes_before(start, last[0]) if last else None,
            "close_price": num(last[1].get("best_price")) if last else None,
            "close_at": last[1].get("best_book") if last else None,
            "n_books": last[1].get("n_books") if last else None,
            "model": chance(o.get("model_prob")), "sim": chance(o.get("sim_prob")),
            "actual": num(o.get("actual")), "result": o.get("result")})
    for g in games.values():
        g["lines"].sort(key=lambda x: (str(x["m"]), str(x["sel"]), str(x["side"]), x["pt"] is None, x["pt"] or 0.0))
    return games


def closes(game):
    return sum(1 for x in game.get("lines") or [] if x.get("close") is not None)


def merge(old, new):
    """The new copy of a game, unless it lost lines or closing looks the saved copy has."""
    if not old:
        return new
    if not new or len(new["lines"]) < len(old["lines"]):
        return old
    if len(new["lines"]) == len(old["lines"]) and closes(new) < closes(old):
        return old
    return new


def load(path):
    if not os.path.exists(path):
        return {}
    with gzip.open(path, "rt") as fh:
        return {g["id"]: g for g in map(json.loads, fh)}


def save(path, games):
    done = sorted(games.values(), key=lambda g: (g["start"], g["id"]))
    with gzip.open(path + ".tmp", "wt") as fh:
        for g in done:
            fh.write(json.dumps(g, separators=(",", ":")) + "\n")
    os.replace(path + ".tmp", path)
    return done


def read_all(session, base, table, params):
    """Every row, a page at a time, each page starting after the last id of the one before.
    Raises on a failed page: half the rows would save thinner games."""
    rows, last = [], 0
    while True:
        r = session.get(f"{base}/rest/v1/{table}",
                        params={**params, "id": f"gt.{last}", "order": "id.asc", "limit": str(PAGE)}, timeout=60)
        r.raise_for_status()
        page = r.json()
        if not isinstance(page, list):
            raise ValueError(f"{table}: unexpected reply")
        rows.extend(page)
        if len(page) < PAGE:
            return rows
        last = page[-1]["id"]


def since(saved, start, today=None):
    """Read from a few days before the newest saved game, so corrections and missed nights are picked up."""
    today = today or datetime.now(timezone.utc).date()
    days = [g["start"][:10] for g in saved.values() if g.get("lines")]
    if not days:
        return start
    return max(start, min(today, date.fromisoformat(max(days))) - timedelta(days=RECHECK_DAYS))


def update(folder, start, session=None, base=None):
    path = os.path.join(folder, f"closes_{SPORT}.jsonl.gz")
    saved = load(path)
    base = (base or os.environ["SUPABASE_URL"]).rstrip("/")
    if session is None:
        session = requests.Session()
        token = os.environ["SUPABASE_KEY"]
        session.headers.update({"apikey": token, "Authorization": f"Bearer {token}"})
    first = since(saved, start).isoformat()
    outcomes = read_all(session, base, "props_outcomes",
                        {"select": OUT_COLS, "sport": f"eq.{SPORT}", "commence_time": f"gte.{first}"})
    ids = sorted({o["event_id"] for o in outcomes if o.get("event_id")})
    snapshots = []
    for i in range(0, len(ids), 40):
        snapshots += read_all(session, base, "props_snapshots",
                              {"select": SNAP_COLS, "event_id": f"in.({','.join(ids[i:i + 40])})"})
    for gid, g in build(outcomes, snapshots).items():
        saved[gid] = merge(saved.get(gid), g)
    done = save(path, saved)
    lines = sum(len(g["lines"]) for g in done)
    near = sum(1 for g in done for x in g["lines"] if x.get("close_min") is not None and x["close_min"] <= 90)
    print(SPORT, "read games", len(ids), "| saved games", len(done), "lines", lines,
          "with a look inside 90 min of kickoff", near)
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--start", default="2026-09-01")
    a = ap.parse_args()
    os.makedirs(a.folder, exist_ok=True)
    update(a.folder, date.fromisoformat(a.start))


if __name__ == "__main__":
    main()
